# Spec: Automatic Schedule Grid (Deferred)

## Objective

Future work: render the user's automatically scheduled food selections and reservation status as a three-column grid. This remains separate from the active manual meal-selection and staged-reservation flow specified in `SPEC-meal-preferences-flow.md` and `SPEC-batch-reservation.md`.

## Tech Stack

Python 3.11+, pyTelegramBotAPI, existing schedule runner, `MealPreference`, and the future portal-data provider.

## Commands

- Tests: `python -m unittest discover -s tests -v`
- Syntax: `python -m compileall -q src tests`
- Lint/build: no repository command is configured.

## Project Structure

- `src/samad_reserver/telegram_bot.py`: future automatic-schedule grid.
- `src/samad_reserver/service.py` and `src/samad_reserver/samad_automation.py`: existing scheduled reservation execution, unchanged by the active manual flow.
- `tests/test_telegram_bot.py`: future scheduled-grid tests.

## Code Style

Use compact callback IDs and explicit typed state. Do not change scheduled execution semantics as part of the manual meal-grid work.

## Testing Strategy

Future tests cover scheduled day/meal row rendering and unchanged automatic execution semantics. Manual grid and batch submission behavior is covered by the active meal-grid and batch-reservation specs.

## Boundaries

- Always: Retain the weekly scheduler behavior unless separately approved.
- Ask first: Change automatic run timing or expand the day/meal grid.
- Never: Add an HH:MM prompt to this grid or perform one portal login per selected meal.

## Success Criteria

- Automatic scheduled-reservation behavior remains unchanged by the manual meal grid.
- This automatic-schedule visualization remains deferred.

## Open Questions

None.
