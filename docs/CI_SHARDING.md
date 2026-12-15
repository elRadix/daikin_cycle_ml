# Beta CI sharding

The required check remains `coverage`. Beta code PRs use four pytest runners.
Each runner collects the same suite, then runs a disjoint set of whole test
files. The required check verifies every collected test was attempted exactly
once (including an ordinary pytest skip), rejects missing or invalid coverage
artifacts, and enforces 100% combined statement and branch coverage. The per-test
timeout and whole-file xdist scheduling are unchanged.

Main and scheduled runs retain the single-run coverage path. Docs-only PRs still
run the Markdown-reading tests. Both paths use the same required check.

## Benchmark and tune

Dispatch **CI** on beta (or the draft's `feature/beta-ci-shards-1055` branch)
with **Beta benchmark: pytest runners** set to **1**, **2** or **4**. Use the same revision and compare at least three runs
per mode. Record time from creation to completion, queue time before the
critical job, slowest shard time, aggregation time, total runner-minutes and
failure/timeout rate. The reference run spent 337 seconds in pytest and 360
seconds in its coverage job. A two- or three-minute workflow is a target, not a
guarantee. Roll out to main only after checking the measured beta data.

The first run uses collected item counts as an estimate; the old duration
baseline does not contain per-file timings. After a successful representative
run, review the **ci-file-durations** artifact and save its
`ci_file_durations.json` as `tests/ci_file_durations.json` on beta. It records
per-file setup, call and teardown milliseconds, not overall wall time.
A missing entry gets a deterministic 100 ms per collected case estimate.
The initial checked-in weights came from hosted run 49553243784. The hybrid
fixture was omitted from those weights because its clock changed afterward.
Refresh weights when the slowest shard consistently dominates. Never remove a
file or case from the suite to improve the timing.
