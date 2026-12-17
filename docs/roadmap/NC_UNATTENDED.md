# Unattended Comfort Trim

Native control starts **Off**. Unattended Act can change equipment while
the dashboard is closed. It covers the main heating zone of Comfort Trim
1.9.3 with a fixed manual room target. No field installation has been
qualified by the [offline tests](NC_OFFLINE_VALIDATION.md).

## Qualify one installation

Follow the [commissioning guide](NC_COMMISSIONING.md), including readiness,
write limits and local recovery checks.
Ask always requires operator approval. Check the actual data path for the
registered feedback sensor on the same device before starting.

| Installation | Required independent measurement |
| --- | --- |
| P1/P2 | Main heating deviation in K with working climate control and bridge write reserve |
| ESPAltherma v2 | Separate readback of the absolute LWT target in °C with verified RAM-only writes |
| Onecta | Measured weather-dependent offset in K, independent of the writable number |

The supplied diagnostics alone qualify none of these. HA cannot prove that
a sensor measures the equipment independently. Leave unattended operation
off if the sensor echoes commands, only reports changes or lacks a known
association with this unit. ESPAltherma v1 remains read-only.

Use **Control** in Planner & Control to review automatic checks and
select Act. The first permitted adjustment checks readback as part of
normal operation. No test adjustment or separate card is required.

## Optional supervised enrollment through the older card

1. Complete a supervised Act adjustment and return. For **each** change,
   wait for a separate report of the same reading at least one second
   after the transition, then physically verify the value before confirming.
2. Check that the original automation is back on. Within ten minutes of
   confirming the return, use the same administrator account and loaded
   session. Confirm the recurring reports are independent, select
   **Enable unattended Act** and accept the prompt. If the option is
   missing, check both reporting sequences before arranging another trial.
3. Monitor the first cycles locally. The card polls status every 15 seconds
   while enrolled. Closing it does not stop HA. Keep a means of checking
   and restoring the equipment if HA or the bridge fails.

## What runs automatically

While waiting for the first eligible proposal, the original stays on.
HA checks the administrator, saved and loaded configuration, device,
feedback route, limits, baseline, readiness, telemetry, overrides and
write reserve. On handoff it disables the original and verifies ownership.
The original stays disabled between native cycles. Idle means that native
control is waiting for another eligible decision.

Each cycle starts at the commissioned baseline. HA requests one step of
at most 1 K and checks the actuator and independent measurement. Both the
adjustment and return need a post-command transition followed by a separate
report at least one second later. The report must be at most 30 seconds old.
After 120 seconds without confirmation the command is uncertain.

When the room reaches or crosses the deadband, the installed cooldown
elapses or control is stopped, HA checks whether it can return to baseline.
A return needs fresh evidence and its own short-lived permission. The
deadline triggers a check and cannot guarantee a physical return. HA
requires confirmation before starting another cycle.

## Stop and recovery

Select **Stop automatic control** in Planner or **Stop unattended control** on the older card to prevent new adjustments. Loss of
administrator rights also initiates stopping. Verify the physical baseline,
the absence of pending commands and the restored original automation.
Enabling again requires another supervised trial.

An idle enrollment persists across reloads subject to fresh checks.
A restart with an open command, conflicting writer or lost feedback can
leave the adjustment in place and the original disabled. If blocked,
inspect the reason on the card. Do not retry an uncertain command, erase
storage or turn on competing controllers.

1. Stop unattended control. Check for delayed or queued commands on the
   device and bridge. Wait for them to finish.
2. If automatic return is blocked, reconcile the value locally. Verify on
   the equipment that the original value is stable. Keep the original
   automation off while a command remains open.
3. For an open command, select **Verify local recovery** in Planner or
   **Verify an already completed local return** on the older card
   and enter the measured original value. This records the manual recovery
   without writing to equipment. HA requires matching readings and fresh
   feedback after stop. It rechecks ownership before restoring the original.
4. If verification fails, keep control stopped and investigate the binding,
   saved automation, measurement and outstanding commands. Check the
   original automation in HA before leaving the installation.

## When a new step can wait

Before proposing a new adjustment and again at selection, the controller
checks fresh tank reserve and scheduled or planned reheating during the
cooldown window. Low reserve or an overlap defers the adjustment. A valid
measured heat arrival forecast can also defer it if even the conservative
end of the room temperature range reaches the target deadband within that
window. The next evaluation checks permission and limits again.

Without a usable forecast the measured control path still applies.
A forecast cannot grant control, raise a limit or delay a required return.
The simulated tests establish decision behavior only. Measuring comfort
and energy outcomes requires observations from the installation.
