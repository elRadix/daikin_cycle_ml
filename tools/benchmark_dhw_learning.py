"""Reproducible morning forecasts and replay latency. Run via python -m tools.benchmark_dhw_learning."""

from datetime import UTC, date, timedelta
from random import Random
from statistics import median
from time import perf_counter

from custom_components.daikin_cycle_ml.engine import dhw_learning as v

MONDAY = date(2026, 12, 7)


def simulate(case: str, seed: int) -> v.History:
    rng = Random(seed)
    days: v.History = {}
    for d in range(56):
        minute = 435
        if case in ("jitter", "two_jitter"):
            minute += rng.randint(-40, 40)
        if (case == "shift" and d >= 42) or (case == "temporary" and 42 <= d < 49):
            minute += 90
        am = [minute] if case != "occasional" or rng.random() < 0.35 else []
        if case in ("two", "two_jitter"):
            am.append(minute + 60)
        days[MONDAY + timedelta(days=d - 49)] = [(m, 1.2) for m in am + [1140]]
    return days


def evaluate(case: str) -> None:
    scores: list[list[v.Score]] = [[], []]
    # Deterministic routines give the same answer across all seeds.
    seeds = 100 if case in ("jitter", "occasional", "two_jitter") else 1
    for seed in range(seeds):
        days = simulate(case, seed)
        history = {d: events for d, events in days.items() if d < MONDAY}
        learner = v.Learner()
        for i in range(7):
            day = MONDAY + timedelta(days=i)
            active = learner.update(history, day, UTC, 230)
            for log, prediction in zip(scores, [v.baseline(day, history), active["week"][0]]):
                # Exclude the constant evening event from the accuracy figures.
                log.append(
                    v.match(
                        [x for x in prediction if x[0] < 720], [x for x in days[day] if x[0] < 720]
                    )[0]
                )
            history[day] = days[day]
    for name, log in zip(("weekly", "selected"), scores):
        print(case, name, v.metrics(log), flush=True)


def timing() -> None:
    history = {d: rows for d, rows in simulate("two_jitter", 0).items() if d < MONDAY}
    learner = v.Learner()
    for cold in (True, False):
        times = []
        for _ in range(100):
            if cold:
                learner = v.Learner()
            start = perf_counter()
            learner.update(history, MONDAY, UTC, 230)
            times.append((perf_counter() - start) * 1000)
        print("cold" if cold else "unchanged", median(times), "ms")


if __name__ == "__main__":
    for scenario in ("fixed", "jitter", "occasional", "shift", "two", "temporary", "two_jitter"):
        evaluate(scenario)
    timing()
