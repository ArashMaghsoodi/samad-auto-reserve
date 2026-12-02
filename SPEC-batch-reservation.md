# Spec: Staged Batch Reservations

## Objective

Apply the meal grid's persisted pending reserve/unreserve changes only after the user explicitly selects Reserve. A single action may include changes across browsed weeks. Since the portal requires week/hall navigation and submits one form at a time, the operation is sequential rather than atomic; completed and failed items must be reported accurately.

## Tech Stack

Python 3.11+, existing Playwright portal automation, `ReservationService`, SQLite-backed `UserRepository`, `MealAvailability`/reservation reporting patterns, and unittest.

## Commands

- Tests: `python -m unittest discover -s tests -v`
- Focused tests: `python -m unittest discover -s tests -p test_service.py -v`
- Syntax: `python -m compileall -q src tests`
- Lint/build: no repository command is configured.

## Project Structure

- `src/samad_reserver/samad_automation.py`: revalidate and submit staged changes grouped by week and hall.
- `src/samad_reserver/service.py`: serialize portal work per user, validate credentials, record result summaries, and clear only confirmed staged items.
- `src/samad_reserver/storage.py`: persist staged actions, retrieve them in deterministic order, and remove only applied/cancelled actions.
- `src/samad_reserver/telegram_bot.py`: Reserve/Cancel callbacks and progress/results on the existing menu message.
- `tests/test_legacy_portal.py`, `tests/test_service.py`, `tests/test_storage.py`, `tests/test_telegram_bot.py`: isolated tests of browser controls, account locking, persistence, and callbacks.

## Code Style

Treat pending actions as desired state, not commands to blindly replay. Re-read the live slot before mutation; skip already-satisfied desired state, and report each confirmed result.

```python
if live_state.matches(staged_action):
    return ReservationOutcome(..., status="already_applied")
apply_staged_action(page, staged_action)
verify_portal_state(page, staged_action)
```

## Testing Strategy

Use deterministic fakes for service/storage and local Playwright DOM fixtures for portal submission. No test may submit a booking to the live Samad portal. Test balance preflight before side effects, idempotent retries, reservation and unreservation verification, one login for a batch, grouping by week and hall, partial failures, retention of unapplied actions, callback identity/privacy, and Cancel's no-portal-side-effect behavior.

## Boundaries

- Always: Require an explicit Reserve click; persist changes per Telegram user until applied or cancelled; preserve staged changes across week navigation and bot restarts; use one operation lock per user; revalidate live hall, meal, availability, reservation state, and price; perform a balance preflight before new bookings; verify each result; report partial success; clear only confirmed actions.
- Ask first: Change the one-Reserve-across-weeks behavior or reservation/unreservation semantics.
- Never: Submit from a meal/hall selection callback; claim an atomic cross-week transaction; blindly replay stale checkbox state; change existing scheduled-run behavior in this feature.

## Success Criteria

- Reserve applies all staged weeks in one user action using the portal's actual week/hall form controls.
- The service checks total required balance before the first new booking and makes no booking if the preflight is insufficient.
- Repeated Reserve after a partial failure does not duplicate already confirmed changes.
- Confirmed actions are removed from pending storage; failed or unattempted actions remain staged and are reported.
- Cancel clears pending changes only and performs no portal reservation/cancellation.
- The existing scheduled reservation workflow remains unchanged.

## Open Questions

None. The user approved one Reserve action across browsed weeks and persistent staged changes.
