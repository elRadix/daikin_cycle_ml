# Adoption Observatory

How many Home Assistant installations report Daikin Cycle ML, which versions
they run and how that changes over time (#1105). Everything comes from public
aggregate sources. DCM itself sends nothing: no telemetry, no registration, no
server, no external database and no cost.

Dashboard: <https://elradix.github.io/daikin_cycle_ml/adoption/>

## What the numbers mean

- **Reporting installations**: Home Assistant installations that share
  analytics and have DCM installed. Not people, heat pumps, every installed
  copy or new installs. Installations without analytics are not counted.
- **Changes** are net changes of that count. A +3 can be five new reporters
  and two that stopped reporting. It is not acquisition or churn.
- **Stable / beta / unknown**: the share of reporters per channel. A version
  that is not a valid version string counts as unknown.
- **Latest release uptake**: reporters on the newest stable release among
  the stable reporters, and the same for beta. The denominator is shown.
- **Days to 10 / 25 / 50 %**: days from publication until a release reached
  that share of all reporters. Daily aggregates cannot identify individual
  upgrades or show that a release caused a change. A release published before
  the first observation is marked "before history".
- **Windows** (1, 7, 30, 90, 365 days, all): the base is the newest
  observation at or before the window start, at most a tenth of the window
  older (at least one day). Without such an observation the window is
  unavailable, never estimated.
- **Unusual changes** (for review): a day-to-day change of at least 5
  installations and 20 %. They often come from the source, not from users.
- **Ecosystem**: a curated cohort of Daikin custom integrations
  (`analytics/cohort.json`), ranked with ties (1, 2, 2, 4). A domain that
  leaves the source is "missing", not zero. Other domains with "daikin" in
  their name are listed separately as discovered. Installations may use
  several integrations: this is not market share or a quality comparison.
- **GitHub**: stars, forks, open and closed issues (pull requests excluded),
  human contributors (bots: type Bot or a login ending in `[bot]`), release
  downloads per asset. Downloads, stars and clones are engagement, not
  installations. A download counter that goes down counts as a reset.
- **Traffic** (optional): views and clones of the last 14 days. Unique
  visitors are never summed across days.

## Sources

| Source | URL | Notes |
|---|---|---|
| Home Assistant Analytics | `https://analytics.home-assistant.io/custom_integrations.json` | One request per run. The retrieval time is recorded; the source's own measurement time is unknown. ETag, Age and Last-Modified are kept. |
| GitHub REST API | `api.github.com/repos/elRadix/daikin_cycle_ml` (+ search, contributors, releases) | The workflow token. Drafts are excluded. |
| GitHub traffic | `.../traffic/views`, `.../traffic/clones` | Only with the optional secret below. |

A DCM entry whose version counts do not add up to the total is quarantined
(`quarantine/<date>-ha.json`) and kept out of history.

## Where the data lives

History is on the `adoption-data` branch, never on main or beta, so it
survives releases and never triggers a Marketplace release.

| Path | Contents |
|---|---|
| `snapshots/YYYY/YYYY-MM-DD.json` | One observation per day (about 1.5 KB) |
| `github/releases.json` | Release catalog by id, asset names, deleted releases kept |
| `github/traffic.json` | Traffic by date (newest reading of a day wins) |
| `status.json` | Last attempt and success, consecutive failures, source states |
| `latest.json` | The computed summary |
| `tables/*.csv` | history, versions, ecosystem, github |
| `badges/*.svg` | README badges |
| `reports/YYYY-Www.md` | Weekly report |

A snapshot has `schema` (1), `date`, `provenance` (automated or manual),
`retrieved_utc`, `first_retrieved_utc`, `revisions`, `ha` (status, domain
total and versions, cohort, cohort_missing, discovered, freshness) and
`github` (status, counts, `assets` id -> downloads, errors, traffic_status).

The first observations were captured by hand and are marked `manual`
(`analytics/baseline/`): 15 December 2026 (exact time unknown), 17 December
13:45:57 UTC and 18 December 13:39:57 UTC, all 40 installations. For 17 and
18 December the time is the source's own `last_updated`
(`source_updated_utc`); the retrieval time is unknown. An earlier capture
without a timestamp is not used. No other history is reconstructed.

## Corrections

- A same-day re-run updates the day and counts `revisions`. If the new
  attempt failed, the earlier good reading of that day is kept.
- A manual observation is never overwritten by a run. Correct it by editing
  the file on `adoption-data` in a commit that explains why.
- A wrong automated day: fix the snapshot file by hand in a commit with the
  reason. Never delete days to smooth a chart.

## Workflow

`.github/workflows/adoption-analytics.yml` runs daily at 05:23 UTC and on
demand (Actions -> Adoption analytics -> Run workflow). It runs only on main:
GitHub schedules workflows from the default branch only. It collects,
commits the data to `adoption-data` (three push attempts) and deploys the
site to Pages. It never tags, releases or writes to main or beta. All
actions are pinned to a commit.

## One-time setup (maintainer)

1. Settings -> Pages -> Build and deployment -> Source: **GitHub Actions**.
   A Pages deployment replaces the whole site of the repository. The
   workflow deploys only when the source is GitHub Actions and publishes the
   dashboard under `/adoption/` without anything at the site root. If the
   repository later gets another Pages site, publish both from one
   deployment or move the dashboard; until then the workflow skips the
   deployment with a notice.
2. Optional traffic: create a fine-grained token for this repository only
   with **Administration: read-only**, and save it as the repository secret
   `ADOPTION_TRAFFIC_TOKEN`. Without it everything else works.
3. Run the workflow once by hand. The README badges appear after this run.

## Local run

    python -m analytics collect --data /tmp/adoption-data
    python -m analytics build --data /tmp/adoption-data --site /tmp/site
    python -m http.server -d /tmp/site 8000

Then open <http://localhost:8000/adoption/>. Python 3.13+, standard library
only. Tests: `tests/test_1105_adoption_sources.py` and
`tests/test_1105_adoption_history.py`.

## Maintenance and recovery

- A failed run shows a red banner on the dashboard and a "stale" badge after
  three days without a trusted observation.
- A stale `.lock` (older than an hour) is removed by the next run.
- The `adoption-data` branch is the only copy of the history. To rebuild the
  site from it, run `build` on a checkout of that branch.

## Limits, privacy and cost

Only public aggregate figures. No personal data, no tracking on the
dashboard, no third-party scripts. GitHub Actions minutes for a public
repository and Pages are free.
