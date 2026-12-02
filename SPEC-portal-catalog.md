# Spec: Portal Hall and Meal Catalog

## Objective

Provide the menu flow with a per-user cached list of dining halls and freshly fetched meals and reservation states for a selected week. The portal uses a hall selector followed by “تایید و ادامه” to open `https://food.sru.ac.ir/nurture/user/multi/reserve/reserve.rose`. Display names must be normalized without losing the exact portal values required for selection.

## Tech Stack

Python 3.11+, Playwright sync API, existing secure `SamadAutomation` login/request protections, SQLite-backed `UserRepository`, and unittest.

## Commands

- Tests: `python -m unittest discover -s tests -v`
- Focused portal tests: `python -m unittest discover -s tests -p test_legacy_portal.py -v`
- Syntax: `python -m compileall -q src tests`
- Lint/build: no repository command is configured.

## Project Structure

- `src/samad_reserver/samad_automation.py`: authenticated hall enumeration, week selection, table parsing, and current reservation-state reads.
- `src/samad_reserver/storage.py`: per-user hall cache and typed catalog persistence.
- `src/samad_reserver/domain.py`: portal hall/menu models, exact portal identifiers, display labels, week keys, and cell state.
- `tests/test_legacy_portal.py`: local DOM/Playwright tests for hall and meal parsing, week controls, normalization, and ambiguity failures.
- `tests/test_storage.py`: cache persistence, account isolation, and replacement behavior.

## Code Style

Keep the secure login/request guard and use explicit locators with uniqueness/visibility checks. Keep source text/IDs for portal actions separate from labels shown to the user.

```python
PortalMeal(
    week_start=week_start,
    weekday=weekday,
    meal=meal,
    portal_hall_value=option_value,
    portal_food_value=food_value,
    display_hall=normalize_hall_label(raw_hall),
    display_food=normalize_food_label(raw_food),
    reserved=is_checked,
)
```

## Testing Strategy

Use unittest and local Playwright pages/route fixtures; never sign in to a real account during automated tests. Test option extraction, table parsing, current/next/previous week navigation, checked/available/unavailable states, Persian/Arabic digits, normalization examples, retained exact raw values, missing dinner for the named hall, ambiguous page controls, and explicit failures on portal shape changes. No tests may click a live portal confirmation control.

## Boundaries

- Always: Use existing secure authenticated navigation; persist the hall list per Telegram user and reuse it across restarts; fetch meal/reservation state on each grid entry and week change; expose a manual refresh-halls action; fetch the common menu once where possible while checking actual hall-specific availability/reservation state; normalize only display labels; retain exact portal values for form selection; recognize that `سلف مرکزی برادران - 1` has no dinner.
- Ask first: Change cross-hall menu assumptions, add dependencies, or share catalog data across users.
- Never: Guess a hall or meal when matching is ambiguous; use visible display labels as substitutes for stable portal identifiers; silently treat an unavailable or unreadable cell as an open slot.

## Success Criteria

- First access with no cached hall list shows “Fetching halls and meals...” without menu buttons while the catalog is loaded.
- Later access shows “Fetching meals...” without menu buttons while fresh week data is loaded.
- Hall and meal labels match the user's supplied examples after normalization, while exact raw portal values remain available for selecting the correct option.
- Hall cache is per-user and survives process restarts; week meal/state data is refreshed when opened or navigated to.
- The user can explicitly refresh the cached hall list without losing pending staged changes.
- Unsupported or ambiguous portal page structures fail explicitly without staging or submitting a booking.

## Open Questions

None. The user confirmed that meals are common across halls except for the missing dinner at `سلف مرکزی برادران - 1`.
