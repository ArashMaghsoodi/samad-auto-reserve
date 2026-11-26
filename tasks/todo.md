# Tasks: Telegram Menu Shell and Credential Setup

## Task 1: Persisting remembered dining halls

**Description:** Add idempotent storage for each user's last selected hall per weekday/meal, independently from active preferences. Active preference writes update remembered halls; preference removal leaves remembered values intact.

**Acceptance criteria:**
- [x] Existing databases gain the new table without data loss.
- [x] Remembered halls are isolated by user, weekday, and meal.
- [x] Saving active preferences updates remembered halls; removing an active preference preserves its remembered hall.
- [x] User deletion cascades to remembered halls.

**Verification:**
- [x] Run focused storage tests: `python -m unittest discover -s tests -p test_storage.py -v`.
- [x] Run syntax check: `python -m compileall -q src tests`.

**Dependencies:** None.

**Files likely touched:**
- `src/samad_reserver/storage.py`
- `tests/test_storage.py`

**Estimated scope:** Small.

## Task 2: Adding the inline main menu

**Description:** Add an inline main menu opened by `/start`, compact callbacks, callback acknowledgement, menu navigation, and button entry points for current actions. Keep legacy handlers functional but stop advertising operational commands.

**Acceptance criteria:**
- [x] `/start` returns a welcome message with inline keyboard buttons.
- [x] Current non-schedule actions reachable from the menu are routed through callbacks.
- [x] Menu actions remain private-chat-only and callbacks are acknowledged.
- [x] `set_my_commands` advertises only `/start` and `/help`.

**Verification:**
- [x] Run focused Telegram tests: `python -m unittest discover -s tests -p test_telegram_bot.py -v`.

**Dependencies:** None.

**Files likely touched:**
- `src/samad_reserver/telegram_bot.py`
- `tests/test_telegram_bot.py`

**Estimated scope:** Medium.

## Task 3: Connecting credential setup to the menu

**Description:** Let users enter the existing credential setup flow from a button, cancel via an inline action, and return to the menu after completion without changing security behavior.

**Acceptance criteria:**
- [x] Credential setup is reachable from the inline menu.
- [x] Username/password states and encrypted persistence remain unchanged.
- [x] Password message deletion and failure notification remain intact.
- [x] Cancel clears transient credential state and returns a menu affordance.

**Verification:**
- [x] Run focused Telegram tests: `python -m unittest discover -s tests -p test_telegram_bot.py -v`.

**Dependencies:** Task 2.

**Files likely touched:**
- `src/samad_reserver/telegram_bot.py`
- `tests/test_telegram_bot.py`

**Estimated scope:** Small.

## Task 4: Updating menu documentation

**Description:** Update user-facing setup and command documentation to explain the inline menu, compatibility commands, and deferred food-grid functionality.

**Acceptance criteria:**
- [x] README accurately describes menu entry points and credential privacy behavior.
- [x] README does not claim the deferred Sat-Wed grid or live food fetching is implemented.

**Verification:**
- [x] Manually review the README diff.

**Dependencies:** Tasks 2 and 3.

**Files likely touched:**
- `README.md`

**Estimated scope:** Small.

## Checkpoint: Complete

- [x] Focused storage and Telegram tests pass.
- [x] Full suite is checked; the existing login-navigation test failure is reported rather than hidden.
- [x] Syntax check passes and no unrelated files are changed.
