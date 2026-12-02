# Spec: Telegram Meal Preferences Grid

## Objective

Show the portal's weekly meal choices in Telegram under Preferences → Meal preferences. Users can inspect the Saturday-Wednesday Lunch/Dinner grid, choose a dish and dining hall, and stage reserve/unreserve changes. Changes remain pending until the user selects Reserve or cancels them.

## Tech Stack

Python 3.11+, pyTelegramBotAPI, existing `Meal`, `Weekday`, `UserRepository`, and the `portal-catalog` capability.

## Commands

- Tests: `python -m unittest discover -s tests -v`
- Syntax: `python -m compileall -q src tests`
- Lint/build: no repository command is configured.

## Project Structure

- `src/samad_reserver/telegram_bot.py`: weekday/meal/food menus and callback routing.
- `src/samad_reserver/storage.py`: active preferences, remembered halls, and persisted pending actions.
- `src/samad_reserver/domain.py`: typed portal meals, week keys, and staged actions.
- `tests/test_telegram_bot.py` and `tests/test_storage.py`: grid navigation, action staging, and persistence tests.

## Code Style

Reuse typed domain values and repository methods. Callback payloads contain compact stable keys, not meal labels, hall names, or credentials. Portal raw values remain separate from normalized display labels.

```python
markup.row(
   InlineKeyboardButton("⬅️", callback_data="grid:previous"),
   InlineKeyboardButton(week_label, callback_data="grid:current"),
   InlineKeyboardButton("➡️", callback_data="grid:next"),
)
```

## Testing Strategy

Use unittest and Playwright's local browser/test doubles only; tests must not use a real Samad account or submit bookings. Cover callback identity/privacy, 3-column Sat-Wed layout, current/previous/next week navigation, dish→hall selection, display formatting, saved hall reuse, persisted pending changes, and cancel behavior. Test portal parsing and exact retained raw identifiers in `portal-catalog` tests.

## Boundaries

- Always: Show only Saturday-Wednesday and Lunch/Dinner; provide a manual refresh-halls action; put the previous/current-week/next controls in the final inline-keyboard row; show the current confirmed booking and hall with a check mark, or an unreserved marker; preserve remembered halls; persist staged changes per user until Reserve or Cancel; submit no portal changes from a grid, dish, or hall selection callback.
- Ask first: Change the grid axes, cross-hall menu assumption, or staged-change semantics.
- Never: Put portal raw values or user data in callback data; report a staged action as completed before the portal confirms it.

## Success Criteria

- Preferences → Meal preferences opens the 3-column grid after fetching required data and displays fetch progress with menu buttons removed.
- The user can refresh the dining-hall cache from the grid without clearing pending staged changes.
- Tapping an unreserved cell opens available dishes for that day/meal; selecting a dish opens halls that offer it; selecting a hall stages a reservation.
- Tapping a reserved cell stages an unreserve and retains its remembered hall.
- Staged choices survive bot restarts and week navigation; Cancel removes pending changes without changing portal bookings.
- The final keyboard row contains previous-week, current-week, and next-week controls.
- The meal names remain the same across halls except that `سلف مرکزی برادران - 1` has no dinner; the UI reflects actual hall availability.

## Open Questions

None. The user approved persistent staged actions and one Reserve action across all browsed weeks; partial portal failures must be reported.
