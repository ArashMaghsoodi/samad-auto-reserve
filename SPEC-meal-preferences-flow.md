# Spec: Meal Preferences Menu Flow (Deferred)

## Objective

Future work: show a Saturday-Wednesday grid with three columns (day, Lunch, Dinner). Food items and reservation status will be supplied by a later portal-data integration; scraping is outside the current iteration.

## Tech Stack

Python 3.11+, pyTelegramBotAPI, existing `Meal`, `Weekday`, and `UserRepository` models, plus the future portal-data provider.

## Commands

- Tests: `python -m unittest discover -s tests -v`
- Syntax: `python -m compileall -q src tests`
- Lint/build: no repository command is configured.

## Project Structure

- `src/samad_reserver/telegram_bot.py`: future weekday/meal/food menus.
- `src/samad_reserver/storage.py`: active preferences and remembered hall choices.
- `tests/test_telegram_bot.py` and `tests/test_storage.py`: future menu and persistence tests.

## Code Style

Reuse typed domain values and repository methods. Callback payloads identify stable indices/keys, not full food or hall names.

## Testing Strategy

Future tests cover the three-column grid, Sat-Wed visibility, food-to-hall transition, exact hall persistence, and reusing a remembered hall. Live dashboard fetch behavior will be separately specified and tested.

## Boundaries

- Always: Keep inactive meal slots' last selected hall; preserve one active preference per weekday/meal; exclude placeholder hall choices when portal integration is added.
- Ask first: Change the Sat-Wed day set or meal/hall semantics.
- Never: Book or cancel immediately from a food-item tap; changes are staged until the user selects Reserve.

## Success Criteria

- Tapping an unreserved food opens its dining-hall choices and stages the selected hall for that weekday/meal.
- Tapping a reserved food stages an unreserve while keeping the remembered hall.
- Re-enabling a slot uses its remembered hall.
- This module is deferred; no food/hall scraping or food-grid actions are implemented in the current iteration.

## Open Questions

None.
