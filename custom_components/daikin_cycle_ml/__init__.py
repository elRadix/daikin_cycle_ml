"""Daikin Cycle ML - Home Assistant custom integration."""
from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from collections.abc import Callable, Coroutine
from typing import Any, cast

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import HomeAssistant
from homeassistant.helpers.event import async_call_later
import voluptuous as vol

from .emhass_bridge import CONNECTION, KEY

from .api import CopHourlyView
from .config_flow import NEEDS_MANUAL_RELOAD
from .const import DB_FILENAME as DB_FILENAME
from .const import DB_FILENAME_TEMPLATE as DB_FILENAME_TEMPLATE
from .const import DOMAIN as DOMAIN
from .const import GOOD_CYCLE_MIN_SCORE as GOOD_CYCLE_MIN_SCORE
from .const import VERSION as VERSION
from .control import async_setup_control, tracker_of
from .coordinator import DaikinCycleMLConfigEntry, DaikinCycleMLCoordinator
from .engine.quality_scorer import score_cycle as _score_cycle
from .frontend import async_register_frontend
from .repairs import (
    clear_datasheet_load_failed,
    clear_entry_repairs,
    raise_datasheet_load_failed,
)
from .planner_automation import async_register_planner_automation, async_watch_trim
from .services import async_register_services
from .storage.reports import report_zone
from .storage.db import CycleDB
from .storage.migration import async_migrate_legacy_db

_LOGGER = logging.getLogger(__name__)
DB_TASK_RETRY_S = 300

PLATFORMS: list[str] = ["sensor", "binary_sensor"]



CONFIG_SCHEMA = vol.Schema({
    vol.Optional(DOMAIN): vol.Schema({vol.Required("emhass"): {str: CONNECTION}}),
}, extra=vol.ALLOW_EXTRA)


async def async_setup(hass: HomeAssistant, _config: dict[str, Any]) -> bool:
    """Register integration-wide services + HTTP view once per HA."""
    hass.data[KEY] = _config.get(DOMAIN, {}).get("emhass", {})
    await async_register_services(hass)
    async_register_planner_automation(hass)
    await async_register_frontend(hass)
    _VIEW_FLAG = f"{DOMAIN}_view_registered"
    if not hass.data.get(_VIEW_FLAG):  # pragma: no branch
        try:
            hass.http.register_view(CopHourlyView(hass))
            hass.data[_VIEW_FLAG] = True
        except Exception:
            _LOGGER.exception("cop_hourly view registration failed")
    return True


def _sqlite_startup_lock(hass: HomeAssistant) -> asyncio.Lock:
    """Serialize orphan sweeps and the opening stage of per-entry databases."""
    return cast(asyncio.Lock, hass.data.setdefault(f"{DOMAIN}_sqlite_startup", asyncio.Lock()))


async def _async_close_database(db: CycleDB) -> None:
    try:
        await db.async_close()
    except Exception:
        _LOGGER.exception("Failed closing Cycle DB")


async def _async_setup_database(
    hass: HomeAssistant,
    coordinator: DaikinCycleMLCoordinator,
    entry: ConfigEntry | None = None,
) -> None:
    """Open + initialize SQLite DB, attach to coordinator (best-effort)."""
    if entry is not None:
        migration = await async_migrate_legacy_db(hass, entry)
        if migration.status == "error":
            _LOGGER.warning(
                "legacy DB migration error: %s", migration.error
            )
        elif migration.status == "multi":
            _LOGGER.info(
                "legacy DB assigned to %s",
                migration.assigned_entry_id,
            )
    if entry is None:
        db_path = Path(hass.config.config_dir) / ".storage" / DB_FILENAME
    else:
        db_path = (
            Path(hass.config.config_dir)
            / ".storage"
            / DB_FILENAME_TEMPLATE.format(entry_id=entry.entry_id)
        )
    db: CycleDB | None = None
    try:
        await hass.async_add_executor_job(
            lambda: db_path.parent.mkdir(
                parents=True, exist_ok=True
            )
        )
        db = CycleDB(db_path, journal_mode="wal", report_tz=report_zone(hass))
        if entry is None:
            await db.async_open()
        else:
            async with _sqlite_startup_lock(hass):
                await db.async_open()
        coordinator._startup_mark("db_open")
        await db.async_initialize()
        coordinator._startup_mark("db_initialized")
        try:
            migrated = await db.async_migrate_features_to_v11()
            if migrated > 0:
                _LOGGER.info(
                    'Migrated %d legacy feature vectors to 11-dim',
                    migrated,
                )
            coordinator._migration_error = None
        except Exception as err:
            _LOGGER.exception('feature vector migration failed')
            coordinator._migration_error = str(err)
        try:
            await db.async_migrate_features_to_v12()
        except Exception as err:
            _LOGGER.exception('v12 migration failed')
            if coordinator._migration_error is None:  # pragma: no branch
                coordinator._migration_error = str(err)
        try:
            await db.async_migrate_cop_samples_to_v13()
        except Exception as err:
            _LOGGER.exception('v13 migration failed')
            if coordinator._migration_error is None:  # pragma: no branch
                coordinator._migration_error = str(err)
        try:
            await db.async_migrate_to_v14()
        except Exception as err:
            _LOGGER.exception('v14 migration failed')
            if coordinator._migration_error is None:  # pragma: no branch
                coordinator._migration_error = str(err)
        try:
            await db.async_migrate_cop_samples_mode_default_v15()
        except Exception as err:
            _LOGGER.exception('v15 mode-default migration failed')
            if coordinator._migration_error is None:  # pragma: no branch
                coordinator._migration_error = str(err)
        # v1.12.2 (#112, #114): data migration — reclassify unknown-mode
        # cycles with valid compressor data, backfill thermal_kw_avg
        # from features.vector_json[11], rebuild affected DS days.
        # Runs AFTER v11-v15 so vector_json is guaranteed 12-dim.
        # Non-critical: failure degrades gracefully (no _migration_error),
        # since data-only fix — cycle inserts keep working regardless.
        try:
            v17 = await db.async_migrate_to_v17()
            _LOGGER.info("v17 data migration: %s", v17)
        except Exception:
            _LOGGER.exception('v17 data migration failed')
        # v1.12.4 (#116, #130): DHW backfill v18 migration.
        # Non-critical: failure degrades gracefully (no _migration_error).
        try:
            v18 = await db.async_migrate_to_v18()
            _LOGGER.info("v18 data migration: %s", v18)
        except Exception:
            _LOGGER.exception('v18 data migration failed')
        try:
            v133b = await db.async_migrate_to_v1_12_5_sample_count_fix()
            _LOGGER.info("v1.12.5 sample_count fix: %s", v133b)
        except Exception:
            _LOGGER.exception('v1.12.5 sample_count fix migration failed')
        try:
            v19 = await db.async_migrate_to_v19()
            await db.async_migrate_to_v20()
            await db.async_migrate_to_v21()
            await db.async_migrate_to_v22()
            await db.async_migrate_to_v23()
            await db.async_migrate_to_v24()
            await db.async_migrate_to_v25()
            await db.async_migrate_to_v26()  # v1.19.7 #12
            await db.async_migrate_to_v27()  # v1.19.7 #260/#261
            await db.async_migrate_to_v28()  # v1.19.9 #123
            await db.async_migrate_to_v29()  # v1.20.1 #292 R709+R710
            await db.async_migrate_to_v30()  # #408 legacy COP outliers + daily min/max
            await db.async_migrate_to_v31()  # #415 stale cop_hourly rows
            await db.async_migrate_to_v32()  # #419 runs lost on restart
            await db.async_migrate_to_v33()  # #436 daily_summary.runs
            await db.async_migrate_to_v34()  # #473 sample heat / power / speed
            await db.async_migrate_to_v35()  # #605 cop_hourly cut at the window edge
            await db.async_migrate_to_v38()  # #1222 COP sample power provenance
            coordinator._startup_mark("db_migrated")
            _LOGGER.info("v19 thermal rebuild: %s", v19)
        except Exception:
            _LOGGER.exception('v19 thermal rebuild migration failed')
        try:
            coordinator._db_integrity_ok = await db.async_integrity_check()
        except Exception:
            coordinator._db_integrity_ok = False
            _LOGGER.debug('initial integrity check failed', exc_info=True)
        coordinator.db = db
        db = None  # Ownership transfers to the entry setup attempt.
        coordinator._startup_mark("db_ready")
        _LOGGER.info("Cycle DB ready at %s", db_path)
    except Exception:
        _LOGGER.exception("Failed to initialize Cycle DB at %s", db_path)
        coordinator.db = None
    finally:
        if db is not None:
            # Await cleanup even when initialization was cancelled, and
            # let it finish if another cancellation arrives during close.
            await asyncio.shield(_async_close_database(db))


async def _async_rescore_quality(coordinator: Any) -> None:
    """#421: one-time rescore of stored cycles (proportional penalties)."""
    try:
        await coordinator.async_rescore_history()
    except Exception:
        _LOGGER.exception("quality rescore at startup failed")


async def _async_hydrate_store(
    coordinator: DaikinCycleMLCoordinator,
) -> int:
    """v1.4.2: preload recent cycles. Never raises."""
    if coordinator.db is None:
        return 0
    try:
        rows = await coordinator.db.async_fetch_recent_cycles_for_hydration()
    except Exception:
        _LOGGER.exception("CycleStore hydration failed")
        return 0
    if not isinstance(rows, list):
        return 0
    n = coordinator.store.hydrate_from_rows(
        rows, good_threshold=GOOD_CYCLE_MIN_SCORE
    )
    _LOGGER.info("Hydrated %d cycles from DB", n)
    return n


async def _async_backfill_quality(
    coordinator: DaikinCycleMLCoordinator,
) -> int:
    """v1.4.2: backfill NULL quality scores. Never raises."""
    if coordinator.db is None:
        return 0

    def _scorer(rec: dict[str, Any]) -> int:
        return _score_cycle(rec, getattr(coordinator, "options", None))

    try:
        result = await coordinator.db.async_backfill_quality_scores(_scorer)
    except Exception:
        _LOGGER.exception("quality_score backfill failed")
        return 0
    n = result if isinstance(result, int) else 0
    _LOGGER.info("Backfilled %d quality scores", n)
    return n




async def _async_cleanup_orphan_dbs(hass: HomeAssistant) -> None:
    """v1.17.2: remove 0-byte orphan daikin_cycle_ml_*.db files.

    Pre-v1.10.0 shared-DB migration left empty placeholder files
    behind after entry removal. Best-effort, runs on every setup,
    never raises.
    """
    storage = Path(hass.config.config_dir) / ".storage"

    def _scan(protected: set[str]) -> list[str]:
        cleaned: list[str] = []
        for f in storage.glob("daikin_cycle_ml_*.db"):
            if f.name in protected:
                continue
            try:
                if f.stat().st_size != 0:
                    continue
                # v1.19.8: WAL-sidecar guard -- never delete an active DB.
                # A 0-byte .db with a non-empty .db-wal or any .db-shm
                # means SQLite is mid-initialization or in active use.
                wal = f.with_name(f.name + "-wal")
                if wal.exists() and wal.stat().st_size > 0:
                    continue
                shm = f.with_name(f.name + "-shm")
                if shm.exists():
                    continue
                f.unlink()
                cleaned.append(f.name)
            except OSError:  # pragma: no cover
                pass
        return cleaned

    async def _sweep() -> None:
        try:
            async with _sqlite_startup_lock(hass):
                # Include unloaded, disabled and starting entries, not just
                # runtime coordinators. The registry belongs to the event loop.
                protected = {
                    DB_FILENAME_TEMPLATE.format(entry_id=entry.entry_id)
                    for entry in hass.config_entries.async_entries(DOMAIN)
                }
                cleaned = await hass.async_add_executor_job(_scan, protected)
            if cleaned:
                _LOGGER.info("Cleaned up 0-byte orphan DB files: %s", cleaned)
        except Exception:  # pragma: no cover
            _LOGGER.debug("Orphan DB cleanup failed", exc_info=True)

    # Keep the startup lock until the worker really finishes; cancelling
    # its caller does not stop filesystem operations in the executor.
    await asyncio.shield(_sweep())


async def _async_options_updated(
    hass: HomeAssistant, entry: ConfigEntry,
) -> None:
    """#286: reload coordinator when user changes options.

    Without this listener, `coordinator.options` (a snapshot at setup)
    drifts from `entry.options` after OptionsFlow saves. Cycle-321
    evidence: a stale 60/5.0 fingerprint scored a cycle at 50 while
    the configured 45/4.0 would have scored 100. Reload rebuilds the
    coordinator with fresh options and all dependent thresholds.
    """
    await hass.config_entries.async_reload(entry.entry_id)


def _maybe_register_options_listener(
    entry: ConfigEntry,
) -> None:
    """#311: register update_listener only when OptionsFlow fallback is active.

    OptionsFlowWithReload (HA >= 2024.x) auto-reloads on save, so the
    manual listener is redundant and on HA 2026.11.1+ actually raises
    ValueError in async_finish_flow. The listener is preserved for the
    older OptionsFlow fallback to fix #286 (stale coordinator.options).
    """
    if not NEEDS_MANUAL_RELOAD:
        return
    entry.async_on_unload(
        entry.add_update_listener(_async_options_updated)
    )


async def async_setup_entry(hass: HomeAssistant, entry: DaikinCycleMLConfigEntry) -> bool:
    """Set up Daikin Cycle ML from a config entry."""
    await _async_cleanup_orphan_dbs(hass)
    coordinator = DaikinCycleMLCoordinator(hass, entry)
    _maybe_register_options_listener(entry)
    try:
        await coordinator.async_reload_user_datasheets()
        clear_datasheet_load_failed(hass, entry.entry_id)
    except Exception as err:
        _LOGGER.exception("user datasheet store load failed")
        raise_datasheet_load_failed(hass, entry.entry_id, str(err))
    await _async_setup_database(hass, coordinator, entry)
    coordinator._startup_mark("database")
    try:
        # v1.19.8 #262: heal stale daily_summary from pre-fix merge bug.
        # Runs on every startup (7 rollup queries, ~<100ms, idempotent).
        if coordinator.db is not None:  # pragma: no branch - set by _async_setup_database
            try:
                _n = await coordinator.db.async_backfill_daily_summary_recent(
                    days=7
                )
                _LOGGER.info(
                    "daily-summary backfill: %d days re-rolled", _n
                )
            except Exception:
                _LOGGER.exception("daily-summary backfill at startup failed")
        await _async_backfill_quality(coordinator)
        coordinator._startup_mark("daily_and_quality")
        await _async_rescore_quality(coordinator)  # #421 proportional penalties
        coordinator._startup_mark("rescored")
        await _async_hydrate_store(coordinator)
        coordinator._startup_mark("hydrated")
        try:
            await coordinator.async_setup_alert_persistence()
        except Exception:
            _LOGGER.exception('Failed to setup alert persistence')
        await coordinator.async_config_entry_first_refresh()
        coordinator._startup_mark("first_refresh_done")
    except (Exception, asyncio.CancelledError):
        await asyncio.shield(_async_rollback_entry_setup(coordinator))
        raise
    entry.runtime_data = coordinator
    try:
        await _async_finish_entry_setup(hass, coordinator, entry)
        coordinator._startup_mark("setup_done")
    except (Exception, asyncio.CancelledError):
        # HA executes registered unload callbacks, but does not call
        # async_unload_entry when setup fails after the first refresh.
        object.__delattr__(entry, "runtime_data")
        await asyncio.shield(_async_rollback_entry_setup(coordinator))
        raise
    return True


async def _async_rollback_entry_setup(coordinator: DaikinCycleMLCoordinator) -> None:
    """Stop jobs owned by a failed setup and release only its open database."""
    from .dhw_usage import async_stop_dhw_usage  # noqa: PLC0415
    _cancel_coordinator_timers(coordinator)
    await async_stop_dhw_usage(coordinator)
    await coordinator._async_stop_bounded_refreshes()
    tracker = tracker_of(coordinator)
    if tracker is not None:
        try:
            await tracker.async_unload()
        except Exception:
            _LOGGER.exception("Failed to remove control tracker after setup failure")
    db = coordinator.db
    coordinator.db = None
    if db is not None:
        await _async_close_database(db)


async def _async_finish_entry_setup(
    hass: HomeAssistant, coordinator: DaikinCycleMLCoordinator, entry: DaikinCycleMLConfigEntry,
) -> None:
    """Attach the entry's jobs and platforms after its first successful refresh."""
    entry.async_on_unload(
        hass.bus.async_listen_once(
            EVENT_HOMEASSISTANT_STOP,
            coordinator._async_handle_shutdown,
        )
    )
    try:
        await coordinator.async_setup_maintenance()
    except Exception:
        _LOGGER.exception('Failed to setup maintenance hook')
    try:
        await coordinator.async_setup_baseline_persistence()
    except Exception:
        _LOGGER.exception('Failed to setup baseline persistence')
    try:
        await coordinator.async_setup_kmeans()
    except Exception:
        _LOGGER.exception('Failed to setup kmeans scheduler')
    try:
        await coordinator.async_setup_kmeans_backfill(entry)
    except Exception:
        _LOGGER.exception('Failed to setup kmeans backfill')
    try:
        await coordinator.async_setup_status_updates()
    except Exception:
        _LOGGER.exception('Failed to setup status updates')
    try:
        await coordinator.async_setup_stooklijn()
    except Exception:
        _LOGGER.exception('Failed to setup stooklijn scheduler')
    try:
        await async_setup_control(hass, coordinator, entry.entry_id)  # #574
    except Exception:
        _LOGGER.exception('Failed to setup blueprint control tracking')
    await _async_setup_energy(hass, coordinator, entry)  # #658
    from .dhw_usage import async_setup_dhw_usage  # noqa: PLC0415
    await _async_setup_db_task(hass, coordinator, entry, async_setup_dhw_usage, "hot-water tank measurement")  # #651
    coordinator._startup_mark("dhw_ready")
    from .boiler_meter import async_setup_boiler_meter  # noqa: PLC0415
    entry.async_on_unload(await async_setup_boiler_meter(hass, coordinator, entry.entry_id))  # #644
    from .curve_advice import async_setup_curve_advice  # noqa: PLC0415
    await _async_setup_db_task(hass, coordinator, entry, async_setup_curve_advice, "two-point curve advice")  # #660
    from .savings_tracker import async_setup_savings  # noqa: PLC0415
    await _async_setup_db_task(hass, coordinator, entry, async_setup_savings, "savings")  # #639
    from .solar_tracker import async_setup_solar  # noqa: PLC0415
    await _async_setup_db_task(hass, coordinator, entry, async_setup_solar, "green share")  # #641
    from .plan_builder import async_setup_plan  # noqa: PLC0415
    await _async_setup_db_task(hass, coordinator, entry, async_setup_plan, "day plan")  # #652
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    coordinator._startup_mark("platforms_ready")
    try:
        async_watch_trim(hass, entry)
        from .native_offset_shadow import setup as setup_offset_shadow

        setup_offset_shadow(hass, entry)
        if (tracker := tracker_of(coordinator)) is not None:
            from .native_runtime import watch
            watch(hass, entry, tracker)
    except (Exception, asyncio.CancelledError):
        # The platforms already own entities and coordinator listeners. Remove
        # them before the outer rollback closes their backing database.
        await asyncio.shield(_async_rollback_forwarded_platforms(hass, entry))
        raise
    _LOGGER.info(
        "Daikin Cycle ML %s setup for entry %s", VERSION, entry.entry_id
    )


async def _async_rollback_forwarded_platforms(
    hass: HomeAssistant, entry: DaikinCycleMLConfigEntry,
) -> None:
    try:
        if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
            raise RuntimeError("platform unload refused")
    except Exception:
        _LOGGER.exception("Failed to unload forwarded platforms after setup failure")


async def _async_setup_energy(hass: HomeAssistant, coordinator: Any, entry: Any) -> None:
    """#658: the energy auto-detect; a failure leaves it empty, setup goes on."""
    from homeassistant.exceptions import HomeAssistantError  # noqa: PLC0415
    from .energy_setup import async_setup_energy  # noqa: PLC0415
    try:
        entry.async_on_unload(await async_setup_energy(hass, coordinator))
    except (HomeAssistantError, OSError, ValueError) as err:
        _LOGGER.warning("energy auto-detect failed: %s", err)


async def _async_setup_db_task(hass: HomeAssistant, coordinator: Any, entry: Any,
                                setup: Callable[[HomeAssistant, Any], Coroutine[Any, Any, Callable[[], None] | None]],
                                what: str) -> None:
    """A periodic task on the database (#651 tank, #660 curve, #639 savings):
    a database error leaves it off for now, setup goes on and tries it again
    until it starts (each of them starts its timers last)."""
    from .dhw_usage import DB_ERRORS  # noqa: PLC0415
    from .storage.db import DatabaseClosed  # noqa: PLC0415
    stop: Callable[[], None] | None = None
    failed = unloaded = False

    async def start(_now: Any = None) -> None:
        nonlocal stop, failed
        stop = None
        try:
            stop = await setup(hass, coordinator)
        except (*DB_ERRORS, DatabaseClosed) as err:
            if unloaded:
                return
            _LOGGER.log(logging.DEBUG if failed else logging.WARNING,
                        "%s not started, next try in %s minutes: %s", what, DB_TASK_RETRY_S // 60, err)
            failed = True
            stop = async_call_later(hass, DB_TASK_RETRY_S, start)
            return
        if unloaded:
            unload()
        elif failed:
            _LOGGER.info("%s started", what)

    def unload() -> None:
        nonlocal unloaded
        unloaded = True
        if stop is not None:
            stop()

    entry.async_on_unload(unload)
    await start()


def _cancel_coordinator_timers(coordinator: DaikinCycleMLCoordinator) -> None:
    """Cancel scheduled callbacks registered directly by this coordinator."""
    for _attr in (
        "_maintenance_unsub",
        "_baseline_save_unsub",
        "_kmeans_unsub",
        "_status_update_unsub",
        "_stooklijn_unsub",
        "_alert_save_unsub",
    ):
        _unsub = getattr(coordinator, _attr, None)
        if _unsub is not None:
            try:
                _unsub()
            except Exception:  # pragma: no cover
                _LOGGER.exception('Failed to unsub %s', _attr)
            setattr(coordinator, _attr, None)


async def async_unload_entry(hass: HomeAssistant, entry: DaikinCycleMLConfigEntry) -> bool:
    """Unload a config entry."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if not unloaded:
        return False
    coordinator = getattr(entry, "runtime_data", None)
    if coordinator is not None:
        from .dhw_usage import async_stop_dhw_usage  # noqa: PLC0415
        await async_stop_dhw_usage(coordinator)
        await coordinator._async_stop_bounded_refreshes()
        try:
            await coordinator._async_flush_accumulators()
        except Exception:  # pragma: no cover
            _LOGGER.exception('Failed to flush accumulators on unload')
        try:
            await coordinator._async_persist_last_alert_sent()
        except Exception:  # pragma: no cover
            _LOGGER.exception('Failed to flush alert persistence on unload')
        _control = tracker_of(coordinator)  # #574
        if _control is not None:
            await _control.async_unload()
        _cancel_coordinator_timers(coordinator)
    db = getattr(coordinator, "db", None) if coordinator is not None else None
    if db is not None:
        await _async_close_database(db)
    _LOGGER.info("Daikin Cycle ML unloaded entry %s", entry.entry_id)
    return True


async def async_remove_entry(
    hass: HomeAssistant, entry: ConfigEntry
) -> None:
    """Delete per-entry SQLite DB when the config entry is removed.

    Fixes pre-existing orphan bug: prior to v1.10.0 the shared DB was
    left on disk after entry removal. Now each entry cleans up its own
    file. Legacy `.legacy-<ts>` and backup files are preserved - those
    are user artifacts, not integration state.

    Never raises. Log-and-continue on OSError.

    #646 §1: first puts back every value a blueprint held on the heat pump.
    """
    clear_entry_repairs(hass, entry.entry_id)
    from .control import async_release_removed_entry
    released = await async_release_removed_entry(hass, entry.entry_id)
    from .entry_files import async_remove_stores, remove_database
    await async_remove_stores(hass, entry.entry_id, control=all(row.get("ok") for row in released))
    from .emhass_history import history_store
    from . import emhass_validation as preview
    from .emhass_setup import store

    # Legacy YAML connections also persist history, without a wizard marker.
    for make_store in (store, history_store, preview.store):
        try:
            async with preview.lock(hass,entry.entry_id):
                hass.data.setdefault(preview.STATE,{})[entry.entry_id]="inactive"
                await make_store(hass, entry.entry_id).async_remove()
        except OSError:
            _LOGGER.exception("failed to remove EMHASS storage for entry %s", entry.entry_id)
    try:
        from .storage.migration import _per_entry_db_path

        db_path = _per_entry_db_path(hass, entry.entry_id)
        try:
            await hass.async_add_executor_job(remove_database, db_path)
        except OSError:
            _LOGGER.exception(
                "failed to delete per-entry DB %s on entry removal", db_path
            )
            return
        _LOGGER.info(
            "per-entry DB %s deleted (entry %s removed)",
            db_path,
            entry.entry_id,
        )
    finally:
        # v1.19.8 #236: also clean 0-byte orphans on entry removal.
        await _async_cleanup_orphan_dbs(hass)
