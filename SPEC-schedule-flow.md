# Spec: Weekly Meal Schedule Grid (Deferred)

## Objective

Future work: render the user's selected foods as a three-column inline-button grid: day, Lunch, and Dinner. Food labels include the dining hall in parentheses when already reserved and a check mark; unreserved foods have a cross mark. Changes are staged and submitted together with Reserve.

## Tech Stack

Python 3.11+, pyTelegramBotAPI, existing schedule runner, `MealPreference`, and the future portal-data provider.

## Commands

- Tests: `python -m unittest discover -s tests -v`
- Syntax: `python -m compileall -q src tests`
- Lint/build: no repository command is configured.

## Project Structure

- `src/samad_reserver/telegram_bot.py`: future grid, food/hall callbacks, staged user instructions, and Reserve action.
- `src/samad_reserver/service.py` and `src/samad_reserver/samad_automation.py`: future batched reservation integration.
- `tests/test_telegram_bot.py`: future grid and staged-action tests.

## Code Style

Use compact callback IDs and explicit typed state. Do not execute reservation/cancellation from an individual food-button callback.

## Testing Strategy

Future tests cover day/meal row rendering, reserved/unreserved labels, staged toggles, all-at-once Reserve submission, and unchanged scheduled execution semantics.

## Boundaries

- Always: Use Saturday-Wednesday and Lunch/Dinner as the grid axes; stage choices until Reserve or the existing scheduled run; retain the weekly scheduler behavior unless separately approved.
- Ask first: Change automatic run timing or expand the day/meal grid.
- Never: Add an HH:MM prompt to this grid or perform one portal login per selected meal.

## Success Criteria

- The grid uses a header row `- | Lunch | Dinner`, followed by Saturday through Wednesday.
- Reserved items display their hall in parentheses and a check mark; unreserved items display a cross mark.
- Food selection stages reserve/unreserve instructions; one Reserve action applies the batch.
- This module is deferred; no schedule actions or live food fetch are implemented in the current iteration.

## Open Questions

None.
