# Spec: Remembered Dining-Hall Preference

## Objective

Persist the last selected dining hall independently of whether that weekday/meal is currently active. This supports disabling a slot and restoring it later without losing the selected hall.

## Tech Stack

Python 3.11+, SQLite, existing `UserRepository` and domain types, and unittest. No dependency changes.

## Commands

- Tests: `python -m unittest discover -s tests -v`
- Syntax: `python -m compileall -q src tests`
- Lint/build: no repository command is configured.

## Project Structure

- `src/samad_reserver/storage.py`: idempotent table initialization and typed read/write methods.
- `tests/test_storage.py`: persistence and compatibility tests.

## Code Style

Follow existing repository validation, parameterized SQL, transactions, and SQLite foreign-key conventions.

## Testing Strategy

Verify remembered halls survive removing an active preference, remain isolated by user/day/meal, update when a new active preference is saved, and cascade when a user is removed. Existing databases must initialize without data loss.

## Boundaries

- Always: Keep active reservation preferences and remembered hall choices separate; preserve old data and existing `get_preferences` behavior.
- Ask first: Change stored schedule semantics or add unrelated schema fields.
- Never: Delete a remembered hall merely because its active preference was removed.

## Success Criteria

- Existing databases gain remembered-hall storage via idempotent initialization.
- Adding an active preference also remembers its hall.
- Removing an active preference leaves the remembered hall available for a later re-selection.
- No bot UI or reservation behavior consumes the new storage in this iteration.

## Open Questions

None.
