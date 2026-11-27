# Postmortem: Atlas fleet battery drain after firmware 4.2.1 (INC-2026-031)

- **Status:** Closed
- **Severity:** SEV-1
- **Authors:** Fleet Software team, Customer Support
- **Incident window:** 2026-03-03 to 2026-03-17

## Summary

Firmware **4.2.1** for Atlas robots was rolled out to all customer fleets on **March 3, 2026**.
It contained a regression in the power manager: the lidar units no longer entered low-power sleep
while a robot was idle at a staging point. Idle power draw roughly tripled. Robots that spent long
periods idle drained their batteries far faster than expected, and several fleets had robots stop
mid-aisle with depleted batteries.

Both Atlas-R1 and Atlas-R2 were affected. Atlas-R2 was hit harder because heavy-payload sites keep
robots idle at pallet staging areas for longer stretches.

## Impact

- Customers reported robots stranded with empty batteries, blocking aisles.
- Throughput losses at affected sites during the incident window.
- A large spike in battery-related support tickets (see the support dashboard / warehouse for exact
  counts; filter on firmware version 4.2.1 and category "battery").

## Timeline (UTC)

- 2026-03-03 - Firmware 4.2.1 released to all fleets.
- 2026-03-06 - First customer reports of unusually short battery life.
- 2026-03-10 - Support escalates; incident declared SEV-1.
- 2026-03-12 - Root cause identified in the power manager's idle state machine.
- 2026-03-17 - Fleets rolled back to firmware 4.1.3. Incident mitigated.
- 2026-04-02 - Firmware 4.2.2 released with the fix and a regression test.

## Root cause

A refactor of the power manager moved the lidar sleep call behind a feature flag that defaulted to
off in production builds. Our hardware-in-the-loop tests only measured power during motion, so idle
draw was never checked.

A contributing factor was the fleet scheduler's low-battery threshold. The scheduler only sends a
robot to charge when its state of charge falls below `LOW_BATTERY_THRESHOLD`, which was **15%** at
the time. With the faster drain, 15% did not leave enough margin for robots to reach a Dock Station,
especially Atlas-R2 units carrying pallets.

## What went well

- Rollback tooling worked; all fleets were on 4.1.3 within six hours of the decision.
- Support's ticket tagging (category + firmware version) made the blast radius easy to measure.

## Action items

1. Add idle-power measurements to hardware-in-the-loop tests. (Done in 4.2.2)
2. Remove the feature flag around lidar sleep. (Done in 4.2.2)
3. **Raise the fleet scheduler's low-battery threshold to 25%** so robots always have margin to
   reach a charger, even under abnormal drain. (Owner: Fleet Software)
4. Staged rollouts: release firmware to 5% of fleets for 72 hours before a full rollout. (Owner: Release Eng)
5. Alert on fleet-wide battery drain rate anomalies. (Owner: SRE)
