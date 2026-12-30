"""Opt-in EMHASS transport and local evidence collection."""

from __future__ import annotations

import asyncio
import ipaddress
import json
import re
import time
from collections import Counter
from collections.abc import Mapping
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

import aiohttp
import voluptuous as vol

from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from . import emhass_energy, emhass_loop
from . import emhass_shared as shared
from . import emhass_validation as check
from .emhass_history import History
from .engine.emhass_plan_compare import Outcome, Plan, Scope, Slot, _finite, compare
from .engine.emhass_plan_packet import _utc_epoch, plan_from_packets, plan_slots, supported

KEY = "daikin_cycle_ml_emhass_connections"
LIMIT = 2_000_000
RUN = "/api/v1/last-run"
PLAN = "/api/v1/plan"
SOLVE = "/action/dayahead-optim"


# The names EMHASS itself treats as local: public DNS does not hand them out.
LOCAL = (".localhost", ".local", ".lan", ".home", ".home.arpa", ".internal", ".localdomain")


def local(host: str) -> bool:
    """Plain HTTP shows the token to the network, so it may only stay inside the home (#1896)."""
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        if "." in host:
            return host.endswith(LOCAL)
        return not re.fullmatch(r"\d+|0x[0-9a-f]*", host)     # a number is a public IP address in disguise
    return not ip.is_global and not ip.is_multicast


def _origin(value: str) -> str:
    url = urlsplit(value)
    if (
        not url.hostname
        or not (url.scheme == "https" or (url.scheme == "http" and local(url.hostname)))
        or url.username is not None
        or url.path not in ("", "/")
        or url.port == 0
        or url.netloc.endswith(":")
        or any(c in value for c in ("?", "#", "\\", "%"))
        or not value.isprintable()
        or " " in value
    ):
        raise vol.Invalid("Use a bare HTTPS origin, or HTTP inside your own network")
    return f"{url.scheme}://{url.netloc}"


def _mapping(cfg: dict[str, Any]) -> dict[str, Any]:
    if type(cfg["load_index"]) is not int or type(cfg["step_seconds"]) is not int:
        raise vol.Invalid("Load and step must be integers")
    if cfg["sync"] and (
        cfg["load_index"] != 0 or cfg["step_seconds"] != 1800 or not cfg["isolated_optimizer"]
    ):
        raise vol.Invalid("Automatic sync requires a dedicated 30-minute, load 0 instance")
    sensors = [cfg[k] for k in ("meter", "baseline", "witness") if k in cfg]
    if len(set(sensors)) != len(sensors):
        raise vol.Invalid("Evidence sources must be independent")
    return cfg


CONTROLS = ("proactive", "execute_dhw", "follow_room", "fewer_starts", "use_inputs")
CONNECTION = vol.All(
    vol.Schema(
        {
            vol.Required("origin"): vol.All(str, _origin),
            vol.Required("token"): vol.All(str, vol.Length(min=16), vol.Match(r"^[!-~]+\Z")),
            vol.Required("revision"): vol.All(str, vol.Length(min=1, max=128), vol.Match(r"^\S+$")),
            vol.Required("load_index"): vol.All(int, vol.Range(min=0, max=1023)),
            vol.Required("step_seconds"): vol.In([300, 600, 900, 1800, 3600]),
            vol.Required("meter"): cv.entity_id,
            vol.Optional("counter_id"): vol.All(str, vol.Length(min=1, max=128)),
            vol.Required("dedicated_meter_confirmed"): vol.All(bool, vol.Equal(True)),
            vol.Optional("heating_only_meter", default=False): bool,
            vol.Optional("sync", default=False): bool,
            vol.Optional("isolated_optimizer", default=False): bool,
            vol.Inclusive("baseline", "study"): cv.entity_id,
            vol.Inclusive("witness", "study"): cv.entity_id,
        }
    ),
    _mapping,
)


async def request(
    hass: HomeAssistant, cfg: dict[str, Any], path: str, body: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Never follow a redirect, log a response, or pass HA credentials."""
    session = async_get_clientsession(hass)
    async with session.request(
        "GET" if body is None else "POST",
        cfg["origin"] + path,
        headers={"Authorization": "Bearer " + cfg["token"], "Cache-Control": "no-cache"},
        allow_redirects=False,
        json=body,
        timeout=aiohttp.ClientTimeout(total=30),
    ) as response:
        if response.status != 200:
            raise ValueError("EMHASS request failed")
        raw = bytearray()
        async for part in response.content.iter_chunked(65536):
            raw.extend(part)
            if len(raw) > LIMIT:
                raise ValueError("oversized response")
        if body is not None and not path.startswith(check.DRY):
            return {}  # /action returns text. Verify the run independently below.
        result = json.loads(raw)
        if not isinstance(result, dict):
            raise ValueError("invalid envelope")
        return result


class MappingChanged(ValueError):
    """The reviewed shared configuration no longer matches the server."""


class Bridge:
    """One enabled HA entity owns this bounded, volatile observation window."""

    def __init__(self, hass: HomeAssistant, entry: str, cfg: dict[str, Any]) -> None:
        self.hass = hass
        self.cfg = cfg
        self.scope = Scope(entry, cfg["load_index"], cfg["revision"])
        self.step = int(cfg["step_seconds"])
        self.counter: tuple[float, float, Any] | None = None
        self.history = History(hass,entry,self.scope.revision,self.step)
        self.api_connected = False
        self.next_sync = 0.0
        self.synced_at: float | None = None
        self.latest: Plan | None = None
        self.heating: dict[float,float] = {}
        self.directives: dict[float, dict[str, float]] = {}
        self.energy: dict[float, tuple[float, ...]] = {}
        # An immutable receipt identity: rows from an in-flight capture are
        # not attested by the coordinator's previously published report.
        self.energy_report: dict[str, Any] | None = None
        self.frozen: dict[float, tuple[Plan, Slot]] = {}
        self.readings: dict[float, tuple[float, float]] = {}
        self.baselines: dict[float, tuple[float, float, str]] = {}
        self.verified: set[float] = set()
        self.conflicts: set[float] = set()
        self.last_clock = 0.0
        self.lock = asyncio.Lock()
        self.restored=False
        self.closed = False
        self.comparison_scope = self._meter_scope(None)
        self.validation="inactive"
        self.action: str | None = None
        self.feedback = emhass_loop.Feedback()
        self.forecast_cost: Any=None

    def _meter_scope(self, config: dict[str, Any] | None) -> str:
        """Prove plan coverage without inferring actual operating mode."""
        if self.cfg.get("heating_only_meter") is True:
            return "heating_only"
        info = self.cfg.get("shared", {})
        if config is not None and info.get("mode") in ("monitor", "enrich"):
            try:
                # The caller has verified the saved configuration fingerprint.
                # Detect an existing tank even when model enrichment is off.
                bound = shared.discover(config, dhw=True)
                mapping = info["mapping"]
                if (
                    bound["load_index"] == self.scope.load_index
                    and bound["step_seconds"] == self.step
                    and all(bound[k] == mapping[k] for k in ("source", "house", "other_hp_loads"))
                ):
                    return "whole_pump"
            except (KeyError, TypeError, ValueError, AttributeError):
                pass
        return "unverified"

    def _require_open(self) -> None:
        if self.closed:
            raise ValueError("unloaded")

    async def _request_live(self, path: str, *args: Any) -> dict[str, Any]:
        self._require_open()
        result = await request(self.hass, self.cfg, path, *args)
        self._require_open()
        return result

    async def capture(self, topology: Any, config: Any=None) -> None:
        self.energy_report = None
        cfg = self.cfg
        before = await self._request_live(RUN)
        started = time.time()
        sync = cfg["sync"] and topology is not None and started >= self.next_sync
        if sync:
            if (
                not supported(before)
                or before.get("status") not in ("ok", "no-run", "infeasible", "error")
            ):
                raise ValueError("wrong server version")
            self.next_sync = started + self.step
            await self._request_live(
                SOLVE,
                {
                    "heat_topology": topology,
                    "optimization_time_step": 30,
                    "delta_forecast_daily": 1,
                    "continual_publish": False,
                },
            )
        packet = await self._request_live(PLAN)
        run = await self._request_live(RUN)
        now = time.time()
        # A reachable API can legitimately have no usable plan yet.
        self.api_connected = supported(run, packet)
        plan = plan_from_packets(
            packet, run, scope=self.scope, capture_ts=now, step_seconds=self.step
        )
        if (
            len(plan.slots) < 2
            or not plan.slots[0].start.is_integer()
            or now - plan.generated_ts > 86400
            or (not sync and before != run)
        ):
            raise ValueError("stale or racing response")
        if sync:
            # EMHASS requests one calendar day, which can have 46 or 50
            # half-hours in this installation's timezone. Prefer the later
            # timestamp when an endpoint folds or falls within a gap.
            first = plan.slots[0].start
            local_end = datetime.fromtimestamp(first, self.history.zone) + timedelta(days=1)
            wall_end = max(local_end.replace(fold=fold).timestamp() for fold in (0, 1))
            civil_slots = int((wall_end - first) // self.step)
            if (
                plan.generated_ts < int(started)
                or run["action"] != "dayahead-optim"
                or before.get("timestamp") == run["timestamp"]
                or len(plan.slots) not in (48, civil_slots)
            ):
                raise ValueError("unconfirmed runtime sync")

        if "shared" in cfg:
            self.validation="unverified"
            passive = cfg["shared"]["mode"] == "monitor"
            # RUN/PLAN/RUN proves the run identity, not its mapping. The
            # server config must still be the reviewed one after retrieval.
            current = await self._request_live(shared.CONFIG)
            if shared.fingerprint(current) != cfg["shared"]["digest"]:
                raise MappingChanged("changed mapping")
            if passive:
                if not check.monitor(config,cfg["shared"]["mapping"],packet["plan"]):
                    raise ValueError("unverified thermal columns")
                self.validation="monitored"
            else:
                # Read the authorization proof after the additional network
                # await; keep its original immediate state/revision check.
                proof = await check.store(self.hass, self.scope.entry).async_load() or {}
                self._require_open()
                state=self.hass.data.get(check.STATE,{}).get(self.scope.entry,"pending")
                self.validation=state
                if state!="pending" or not check.matches(proof,cfg,run,packet["plan"]):
                    raise ValueError("unmatched live plan")
                check.require_shared_compressor_capacity(config, cfg["shared"], packet["plan"])
                self.validation="matched"
                self.forecast_cost=proof.get("forecast_cost")
        # A pump meter covers every electrical output of the same source.
        # Space heating alone is relevant to the native room-temperature trim.
        heating_plan = plan
        heating = {slot.start: slot.power_w for slot in plan.slots}
        comparison_scope = self._meter_scope(config)
        for index in cfg.get("shared", {}).get("mapping", {}).get("other_hp_loads", []):
            extra = plan_slots(packet, load_index=index, step_seconds=self.step)
            plan = replace(plan, slots=tuple(
                replace(slot, power_w=slot.power_w + other.power_w)
                for slot, other in zip(plan.slots, extra, strict=True)
            ))
        mapping = cfg.get("shared", {}).get("mapping", {})
        directives = emhass_loop.directives(packet["plan"], mapping, list(heating))
        energy = emhass_energy.rows(packet["plan"], mapping, list(heating))
        old = self.latest
        if old is not None and plan.generated_ts <= old.generated_ts:
            if (old.generated_ts != plan.generated_ts or old.slots != plan.slots or self.heating != heating
                    or self.directives != directives or self.energy != energy):
                raise ValueError("ambiguous or regressed plan")
            return
        if sync:
            self.synced_at = plan.generated_ts
        old_phase = self.grid_phase
        self.heating = heating
        self.comparison_scope = comparison_scope
        self.directives = directives
        self.energy = energy
        self.action = run["action"]
        self.latest = plan
        if self.grid_phase != old_phase:
            self.history.reset_sample()
        # Freeze the last pre-issued run separately at each boundary. Never
        # replace an in-progress interval, or retain superseded future rows.
        self.frozen = {k: v for k, v in self.frozen.items() if k < now}
        open_end = max((slot.end for _, slot in self.frozen.values()), default=now)
        # Keep the full upcoming plan visible for all meters. For a meter
        # that physically excludes DHW, only the space load is comparable.
        measured_plan = heating_plan if comparison_scope == "heating_only" else plan
        for slot in measured_plan.slots:
            if slot.start >= max(now, open_end):
                self.frozen[slot.start] = (measured_plan, slot)

    @property
    def grid_phase(self) -> int:
        return int(self.latest.slots[0].start % self.step) if self.latest else 0

    def evidence(self, role: str, now: float) -> tuple[float, float, Mapping[str, Any], float]:
        """Only explicit UTC intervals from the bound HA producer are admissible."""
        state = self.hass.states.get(self.cfg[role])
        if state is None:
            raise ValueError("missing evidence")
        a = state.attributes
        start = _utc_epoch(a["start"])
        end = _utc_epoch(a["end"])
        if (
            end != start + self.step
            or not start.is_integer()
            or a["entry_id"] != self.scope.entry
            or a["revision"] != self.scope.revision
            or a["meter"] != self.cfg["meter"]
            or type(a["load_index"]) is not int
            or a["load_index"] != self.scope.load_index
            or a["unit_of_measurement"] != "kWh"
            or a.get("restored")
            or not now - 86400 <= start <= now + 86400
        ):
            raise ValueError("unverified evidence")
        stamp = state.last_updated.timestamp()
        if stamp > now or (role != "baseline" and stamp < end):
            raise ValueError("premature or future evidence")
        if a["complete"] is not True or a["reset"] is not False:
            if (
                role == "meter"
                and (start in self.readings or start in self.history.rows)
                and (a["complete"] is False or a["reset"] is True)
            ):
                # A correction from the mapped interval producer invalidates
                # both exact pairing and its historical reference value.
                self.conflicts.add(start)
                if self.history.rows.pop(int(start), None) is not None:
                    self.history.dirty = True
            # An explicit correction from the same bound study/run retracts
            # old confirmation. Unavailable or unrelated reports do not.
            if (
                role == "witness"
                and start in self.verified
                and (a["complete"] is False or a["reset"] is True)
                and a.get("study") == self.baselines[start][2]
                and _utc_epoch(a.get("generated_at")) == self.frozen[start][0].generated_ts
            ):
                self.verified.discard(start)
            raise ValueError("unverified evidence")
        value = float(state.state)
        if not 0 <= value <= 1000:
            raise ValueError("invalid interval energy")
        return start, value, a, stamp

    def meter(self, now: float) -> tuple[float, float, float]:
        """Accept explicit interval readings or exact, monotone hardware boundaries."""
        if "counter_id" not in self.cfg:
            start, value, _, reported_at = self.evidence("meter", now)
            return start, value, reported_at
        entity = self.cfg["meter"]
        record = er.async_get(self.hass).async_get(entity)
        state = self.hass.states.get(entity)
        previous = self.counter
        if (
            state is None
            or record is None
            or record.disabled
            or record.unique_id != self.cfg["counter_id"]
            or record.platform in ("daikin_cycle_ml", "integration", "utility_meter", "template")
            or state.attributes.get("state_class") != "total_increasing"
            or state.attributes.get("device_class") != "energy"
            or state.attributes.get("restored")
        ):
            self.counter = None
            raise ValueError("unverified dedicated counter")
        try:
            value = float(state.state) / {"Wh": 1000, "kWh": 1}[state.attributes["unit_of_measurement"]]
            stamp = _utc_epoch(state.attributes["sample_utc"]) if "sample_utc" in state.attributes else None
        except (KeyError, TypeError, ValueError, OverflowError):
            self.counter = None
            raise
        reset = state.attributes.get("last_reset")
        if stamp is None:
            self.counter = None
            self.history.sample(state.last_reported.timestamp(), value, reset, now, self.grid_phase)
            raise ValueError("HA report time supports estimates only")
        if not (
            0 <= value < 1e12
            and now - self.step <= stamp <= now
            and stamp <= state.last_updated.timestamp() <= now
        ):
            self.counter = None
            raise ValueError("invalid boundary")
        if stamp not in self.frozen and stamp - self.step not in self.frozen:
            # Ignore a first boundary on the incoming grid that would cut
            # through the old grid's outstanding interval.
            if stamp % self.step != self.grid_phase:
                self.counter = None
                raise ValueError("outside active plan boundaries")
            if any(start < stamp < slot.end for start, (_, slot) in self.frozen.items()):
                if previous is not None and (value < previous[1] or reset != previous[2]):
                    self.counter = None
                raise ValueError("outside active plan boundaries")
        self.counter = (stamp, value, reset)
        if previous is None or previous == self.counter:
            raise ValueError("waiting for next boundary")
        start, first, epoch = previous
        if start + self.step != stamp or reset != epoch or not 0 <= value - first <= 1000:
            self.conflicts.add(stamp - self.step)
            if stamp <= start:
                self.counter = None
                self.conflicts.add(start - self.step)
            raise ValueError("counter reset or gap")
        return start, value - first, stamp

    def observe(self, now: float) -> None:
        if "baseline" in self.cfg:
            try:
                start, base, a, _ = self.evidence("baseline", now)
                price, study = a["eur_per_kwh"], a["study"]
                if (
                    now < start
                    and (start % self.step == self.grid_phase or start in self.frozen)
                    and a["independent"] is True
                    and _finite(price)
                    and -10 <= price <= 10
                    and isinstance(study, str)
                    and 0 < len(study) <= 128
                ):
                    self.baselines.setdefault(start, (base, price, study))
            except (KeyError, TypeError, ValueError, OverflowError):
                pass
        try:
            start, value, stamp = self.meter(now)
            remembered = self.history.rows.get(int(start))
            if remembered is not None and remembered[1] and remembered[0] != value:
                self.conflicts.add(start)
            if start not in self.conflicts:
                self.history.add(start,value,True)
            if start in self.frozen:
                sample = (value, stamp)
                if self.readings.setdefault(start, sample)[0] != value:
                    self.conflicts.add(start)
        except (KeyError, TypeError, ValueError, OverflowError):
            pass
        try:
            if self.comparison_scope != "unverified" and self.baselines:
                start, observed, proof, _ = self.evidence("witness", now)
                if start not in self.readings or start not in self.baselines:
                    return
                if (
                    proof["study"] != self.baselines[start][2]
                    or _utc_epoch(proof["generated_at"]) != self.frozen[start][0].generated_ts
                ):
                    return
                self.verified.discard(start)
                if (
                    abs(observed - self.readings[start][0]) < 1e-8
                    and proof["executed"] is True
                    and proof["exclusive"] is True
                    and proof["matched_conditions"] is True
                    and proof["comfort_met"] is True
                    and proof["tariff_verified"] is True
                    and _finite(proof["eur_per_kwh"])
                    and proof["eur_per_kwh"] == self.baselines[start][1]
                ):
                    self.verified.add(start)
        except (KeyError, TypeError, ValueError, OverflowError):
            return

    def report(self, now: float) -> dict[str, Any]:
        """Count each slot once, preserving its original capture and generation."""
        rolled_back = now < self.last_clock
        if rolled_back:
            self.baselines.clear()
            self.frozen.clear()
            self.conflicts.clear()
            self.counter = self.latest = None
            self.history.reset_sample()
            self.synced_at = None
        self.frozen = {
            k: v for k, v in self.frozen.items() if k >= now - 86400 and v[0].captured_ts <= now
        }
        self.baselines = {k: v for k, v in self.baselines.items() if k >= now - 86400}
        self.readings = {k: v for k, v in self.readings.items() if k in self.frozen}
        self.verified.intersection_update(self.frozen)
        # Keep conflicts for all admissible measurement intervals, including
        # history collected before a prospective plan was available.
        self.conflicts = {k for k in self.conflicts if k >= now - 86400}
        self.last_clock = now
        if not rolled_back:
            self.observe(now)
        for key in self.conflicts:
            if self.history.rows.pop(int(key),None) is not None:
                self.history.dirty = True
        planned = paired = studies = 0
        comparable = self.comparison_scope != "unverified"
        series: list[dict[str, Any]] = []
        expected = actual = error = saved = euros = 0.0
        for start, (plan, slot) in self.frozen.items():
            if slot.end > now:
                continue
            planned += 1
            reading = self.history.rows.get(int(start))
            series.append({"start":start,"plan":slot.power_w*self.step/3600000 if comparable else None,
                "meter":reading[0] if reading else None, "exact":bool(reading and reading[1]),
                "reference":self.history.reference(start)})
            if not comparable or start not in self.readings or start in self.conflicts:
                continue
            kwh = self.readings[start][0]
            row = Outcome(self.scope, start, slot.end, kwh, True, True)
            result = compare(plan, [row], as_of=now)
            if result.paired_slots != 1:
                continue
            paired += 1
            expected += result.planned_paired_kwh or 0
            actual += kwh
            error += result.energy_mae_kwh_per_slot or 0
            if start in self.verified:
                baseline, price, _ = self.baselines[start]
                saved += baseline - kwh
                euros += (baseline - kwh) * price
                studies += 1
        matched = [r for r in series if r["reference"] is not None and r["meter"] is not None]
        return {
            "series":series,
            "mapping": {"entry_id": self.scope.entry, "revision": self.scope.revision,
                        "meter": self.cfg["meter"], "load_index": self.scope.load_index,
                        "step_seconds": self.step},
            "comparison_scope": self.comparison_scope,
            "reference_slots":len(matched),
            "reference_delta_kwh":sum(r["reference"]-r["meter"] for r in matched) if matched else None,
            "as_of": now,
            "planned_slots": planned,
            "paired_slots": paired,
            "coverage": paired / planned if planned else None,
            "planned_paired_kwh": expected if paired else None,
            "observed_paired_kwh": actual if paired else None,
            "energy_mae_kwh_per_slot": error / paired if paired else None,
            "verified_slots": studies,
            "saved_kwh": saved if studies else None,
            "saved_eur": euros if studies else None,
            "savings_status": "matched_study" if studies else "insufficient_evidence",
        }

    def restore_history(self, now: float) -> None:
        """Recover pre-issued UTC rows, never commands, authority, or savings evidence."""
        self.restored=True
        counts = Counter(row[0] for row in self.history.plans)
        for start,watts,generated,captured in self.history.plans:
            if not (float(start).is_integer() and counts[start] == 1
                    and now-86400<=start<=now and generated<=captured<=start and 0<=watts<=1_000_000):
                continue
            slot=Slot(start,start+self.step,watts)
            plan=Plan(self.scope,generated,captured,True,(slot,))
            self.frozen[start]=(plan,slot)
            reading=self.history.rows.get(int(start))
            if reading and reading[1] and slot.end<=now:
                self.readings[start]=(reading[0],slot.end)

    async def update(self, topology: Any) -> dict[str, Any]:
        async with self.lock:
            self.energy_report = None
            self.api_connected = False
            status = "captured"
            shared_status = "inactive"
            self.validation="inactive"
            self.forecast_cost=None
            config=None
            try:
                async with asyncio.timeout(45):
                    if "shared" in self.cfg:
                        shared_status = "unavailable"
                        config = await self._request_live(shared.CONFIG)
                        if shared.fingerprint(config) != self.cfg["shared"]["digest"]:
                            raise MappingChanged("changed mapping")
                        shared_status = "ready"
                        if not self.restored:
                            self.comparison_scope = self._meter_scope(config)
                            self.restore_history(time.time())
                    await self.capture(topology, config)
            except MappingChanged:
                status = "unavailable"
                shared_status = "changed"
                self.frozen.clear()
                self.baselines.clear()
                self.counter = self.latest = None
                self.energy = {}
                self.comparison_scope = self._meter_scope(None)
                self.history.reset_sample()
            except (
                IndexError,
                aiohttp.ClientError,
                TimeoutError,
                ValueError,
                KeyError,
                TypeError,
                OverflowError,
                RecursionError,
                OSError,
            ):
                status = "unavailable"
                if shared_status=="ready" and self.validation not in ("inactive","matched","monitored"):
                    self.frozen={t:v for t,v in self.frozen.items() if v[1].end<=time.time()}
                    self.latest=None
            now = time.time()
            totals = self.report(now)
            if "shared" in self.cfg:
                snapshot=[[start,slot.power_w,p.generated_ts,p.captured_ts] for start,(p,slot) in self.frozen.items() if start not in self.conflicts]
                if snapshot!=self.history.plans:
                    self.history.plans=snapshot
                    self.history.dirty=True
            try:
                await self.history.flush()
            except (OSError, RuntimeError):
                # A failed local checkpoint must not leave the previous
                # captured report eligible for native control.
                status = "unavailable"
                self.forecast_cost = None
            upcoming = [
                {"start_utc": slot.start, "end_utc": slot.end, "watts": slot.power_w,
                 "heating_watts": self.heating[slot.start], **self.directives.get(slot.start, {})}
                for slot in (self.latest.slots if self.latest else ())
                if slot.end > now
            ]
            info = self.cfg.get("shared", {})
            mapping = info.get("mapping", {})
            report = {
                "action": self.action if status == "captured" else None,
                "setup": {
                    "restricted": bool(info.get("nco")),
                    "tank": "tank" in mapping,
                    "profile": bool(info.get("profile")),
                    "other_loads": mapping.get("other_hp_loads", []),
                },
                "plan": upcoming if status == "captured" else [],
                "status": status,
                "api_connected": self.api_connected,
                "shared_status": shared_status,
                "validation":self.validation,
                "forecast_cost":self.forecast_cost,
                "shared_mode": self.cfg.get("shared",{}).get("mode"),
                "last_sync": self.synced_at,
                "generated": self.latest.generated_ts if self.latest else None,
                "sync_enabled": self.cfg["sync"],
                **totals,
            }
            if any(mapping.get(key) for key in CONTROLS):
                report["control"] = {key: bool(mapping.get(key)) for key in CONTROLS}
            if info.get("power"):
                self.feedback.observe(self.hass, self.cfg, report, time.time())
            if status == "captured" and self.latest is not None and not self.closed:
                self.energy_report = report
            return report
