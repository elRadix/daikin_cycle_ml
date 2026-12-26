# Hot-water cylinder cooling comparison

The Planner's Hot water tab compares the rate of cooling from the same
verified primary tank probe. It does not change heating schedules, tank
setpoints, backup heating, disinfection, or reserve. It does not use a
bathroom humidity sensor.

![Planner cylinder cooling comparison in Dutch, synthetic data](images/hot-water/standing-loss-nl.png)

*Illustrated example with synthetic data; not a reading from an installed heat pump.*

## How it learns

- Configure the actual tank volume and ensure the primary probe is a
  registered, live source. Old Recorder holds and hourly reconstructions
  are not accepted: prior snapshots do not establish the exact probe and
  source identity throughout the history.
- After startup, interruption, a detected draw, reheating, or a changing
  source, the learner waits until conditions settle. It uses non-overlapping
  three-hour windows of fresh matched reports, with no gaps longer than two
  minutes, no detected draw/reheat/defrost/backup-heater/booster activity,
  no abrupt temperature change, and a reasonably consistent cooling slope.
- Each window belongs to a 5 K band of mean tank temperature. One window per
  UTC day per band counts. Seven such days create a frozen median reference
  for that band; this may take substantially longer than seven days. The
  next comparable day is a test, not part of its own reference. A changed
  probe, source route, or tank volume starts new learning.
- The threshold must exceed both 0.15 K/h and 50% of the reference, and also
  three times the median absolute deviation if that is larger. Three
  independent elevated days trigger the prompt. Recovery takes two normal
  observations; an extended evidence gap requires a new run of evidence.
  The reference never learns a suspected excess as normal.
- The reference coverage and latest comparable window duration are shown
  separately; the percentage change is absent when the reference is zero.

## What it means

The comparison uses actual temperature reports, but uniform tank energy is
not measured by a single probe. A 24-hour heat-equivalent estimate uses
nominal volume and water heat capacity, not an electricity meter. Ambient
temperature at the tank is not known and is not borrowed from an indoor or
outdoor sensor. No detected draw or reheat does not prove that none
occurred: unreported small draws, stratification, circulation, auxiliary
heating and tank-room temperature can change the observed slope.
Missing auxiliary status therefore limits interpretation. This is a
screening prompt, not proof of insulation failure or a universal fault
threshold. Investigate unintended use, circulation schedules, pipe
insulation and the tank-room temperature. Never change disinfection or
safety protections based on this estimate.

## Optional message

Under Configuring Daikin Cycle ML > Notifications > Content and language
(also exposed in Planner Settings), enable **Repeated cylinder cooling
alerts**. It is off by default. Component-health alerts must also be enabled.
The general Notifications > Delivery settings, including persistent alerts
and the configured push destination, apply; this is not the native
controller message target. Quiet hours defer messages. Only current
repeated elevated evidence allows a message. The episode is marked locally
before handoff, so a restart does not duplicate it. Delivery is not proof
of receipt; the card remains the source for the current comparison.
