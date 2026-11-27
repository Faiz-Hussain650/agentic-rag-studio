# Customer Support Runbook

Owned by Customer Support. Applies to all products.

## Severity levels and response targets

| Severity | Definition | First response | Target resolution |
|----------|------------|----------------|-------------------|
| Critical | Fleet or line down, safety risk | 30 minutes, 24/7 | 8 hours |
| High | Major degradation, workaround exists | 2 hours | 2 business days |
| Medium | Partial issue, limited impact | 1 business day | 5 business days |
| Low | Question or cosmetic issue | 2 business days | Best effort |

## Ticket tagging

Every ticket must be tagged with:

- **Product SKU** (AR1, AR2, HC1, IV1, DS1)
- **Category**: navigation, connectivity, hardware, software, battery or other
- **Firmware version** running on the affected unit at the time of the report

Tags feed the support analytics in the data warehouse (`support_tickets` table), which product and
engineering use to spot regressions.

## Escalation

1. Tier 1 triages and reproduces using fleet logs.
2. Tier 2 (product specialists) handles anything needing configuration changes.
3. Engineering on-call is paged for Critical tickets, or when five or more tickets with the same
   category and firmware version arrive within 24 hours - this usually signals a regression.

## Battery issues checklist

- Check the robot's state-of-charge history in the fleet dashboard.
- Confirm the firmware version and whether a release went out recently.
- Check the scheduler's low-battery threshold for the site.
- Inspect the Dock Station contacts for wear or debris.
