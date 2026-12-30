"""Durable recovery must not be cleared by a pre-effect or repeated observation."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from dataclasses import replace

import pytest

from custom_components.daikin_cycle_ml.native_fleet import PREFIX
from custom_components.daikin_cycle_ml.native_journal import digest, encode
from custom_components.daikin_cycle_ml.native_profiles import CURVE, HOT, ROOM, SCHEDULE, SUN
from tests.test_1940_native_lifecycle import Port


def row(site):
    with closing(sqlite3.connect(site.journal.path)) as conn:
        return conn.execute(
            "SELECT value_json FROM model_state WHERE key=?", (PREFIX + site.feature,)
        ).fetchone()[0]


@pytest.mark.parametrize(
    "route,feature,older",
    [
        ("solar-cloud", SUN, "pre-effect"),
        ("room-cloud", ROOM, "pre-effect"),
        ("tank-esp", HOT, "generation"),
        ("quiet-hybrid", SCHEDULE, "pre-confirmation"),
        ("tank-cloud-schedule", HOT, "pre-effect"),
        ("curve-hybrid", CURVE, "generation"),
        ("tank-p1p2", HOT, "generation"),
    ],
)
async def test_recovery_after_manual_override_cannot_accept_stale_original(
    hass, tmp_path, route, feature, older
):
    site = await hass.async_add_executor_job(Port, hass, tmp_path / "native.db", route, feature)
    step = site.expected[0]
    generation = site.live.generation
    assert await site.run() == "sending"
    sent = site.now
    site.report(site.values_after(step))
    assert await site.run() == "confirmed"
    confirmed = site.now
    edited = list(site.live.conditions.readings)
    edited[site.live.conditions.targets.index(step.entity)] = (
        "manual"
        if isinstance(step.after, str)
        else 42
        if isinstance(step.after, (float, int))
        else {"operator": "changed"}
    )
    site.report(edited)
    assert await site.run() == "manual_takeover"
    await hass.async_add_executor_job(site.profile, "stop_function")
    original_row = await hass.async_add_executor_job(row, site)
    original = json.loads(json.loads(original_row)[1])
    assert original["sent"] == sent and original["generation"] == generation
    assert original["phase"] == "recovery" and original["changes"]
    # The outer 120-second window and route identity are still qualified, but
    # one half of the durable chronology proof is missing.
    site.report(
        site.initial,
        stamp=sent if older == "pre-effect" else confirmed if older == "pre-confirmation" else None,
    )
    if older == "generation":
        site.live = replace(site.live, generation=generation)
    assert await site.run(rollback=True, stopping=True) == "recovery_required"
    assert await hass.async_add_executor_job(row, site) == original_row
    assert await hass.async_add_executor_job(site.own) and len(site.calls) == 1
    site.report(site.initial)
    assert await site.run() == "stopped"
    assert not await hass.async_add_executor_job(site.own) and len(site.calls) == 1
    assert "permit" not in (await hass.async_add_executor_job(site.profile))["profiles"][feature]


@pytest.mark.parametrize("missing", ["sent", "generation"])
async def test_incomplete_persisted_recovery_chronology_fails_closed(hass, tmp_path, missing):
    site = await hass.async_add_executor_job(Port, hass, tmp_path / "native.db", "solar-cloud", SUN)
    step = site.expected[0]
    assert await site.run() == "sending"
    site.report(site.values_after(step))
    assert await site.run() == "confirmed"
    site.report([4.0])
    assert await site.run() == "manual_takeover"
    await hass.async_add_executor_job(site.profile, "stop_function")

    def incomplete():
        # An older/corrupt journal may have a structurally valid checksum
        # but no recorded marker. Without one it cannot establish chronology.
        previous = json.loads(json.loads(row(site))[1])
        previous[missing] = 0
        text = encode(previous)
        with closing(sqlite3.connect(site.journal.path)) as conn, conn:
            conn.execute(
                "UPDATE model_state SET value_json=? WHERE key=?",
                (encode([digest(text), text]), PREFIX + SUN),
            )

    await hass.async_add_executor_job(incomplete)
    old = await hass.async_add_executor_job(row, site)
    site.report(site.initial)
    assert await site.run(rollback=True, stopping=True) == "recovery_required"
    assert await hass.async_add_executor_job(row, site) == old and len(site.calls) == 1
    assert (await hass.async_add_executor_job(site.profile))["profiles"][SUN]["permit"]["stopping"]
