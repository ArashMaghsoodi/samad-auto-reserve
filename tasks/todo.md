# Tasks: Telegram Meal Grid and Reservations

## Completed Foundation

- [x] Persist remembered halls independently from active meal preferences.
- [x] Add the inline main menu and connect the credential setup/cancel flow.
- [x] Update menu documentation and retain compatibility commands.

## Task 5: Persisting portal catalog and staged actions

**Description:** Add typed models and per-user SQLite persistence for cached portal halls and pending reserve/unreserve desired states. Pending entries include week, weekday, meal, exact hall/food identifiers, and normalized display labels where needed.

**Acceptance criteria:**
- [x] Existing databases gain idempotent catalog and pending-action storage without losing existing data.
- [x] Hall catalogs and staged actions are isolated by Telegram user and persist across repository restarts.
- [x] Pending actions can be replaced, listed deterministically, and cleared individually or per user without touching meal preferences.

**Verification:**
- [x] Run `python -m unittest discover -s tests -p test_storage.py -v`.
- [x] Cover migration, user isolation, persistence, replacement, and clear behavior.

**Dependencies:** None.

**Files likely touched:**
- `src/samad_reserver/domain.py`
- `src/samad_reserver/storage.py`
- `tests/test_storage.py`

**Estimated scope:** Medium.

## Task 6: Fetching and normalizing portal catalog data

**Status:** Complete. The feature tests pass; the full suite retains one known login-navigation test failure.

**Description:** Use the existing secure Playwright flow to enumerate hall options, navigate the current/previous/next week controls, read meal cells and reservation states, and normalize display labels while preserving exact portal values. Handle the known no-dinner hall explicitly.

**Acceptance criteria:**
- [x] Hall labels such as `حافظ - ۳` display as `حافظ`; meal labels match the supplied normalization examples.
- [x] Exact portal option values/raw labels remain available for later form selection.
- [x] Available, reserved, and unavailable states are distinguished; a hall without a dinner checkbox is not presented as bookable.

**Verification:**
- [x] Run `python -m unittest discover -s tests -p test_legacy_portal.py -v`; all feature tests pass, with the known `test_does_not_evaluate_the_old_page_after_login_navigation` failure.
- [x] Use local DOM fixtures for parser/control behavior; no live reservation was submitted.

**Dependencies:** Task 5.

**Files likely touched:**
- `src/samad_reserver/domain.py`
- `src/samad_reserver/samad_automation.py`
- `tests/test_legacy_portal.py`

**Estimated scope:** Medium.

## Task 7: Loading fresh catalog data from Telegram

**Description:** Connect the Preferences → Meal preferences entry point to catalog loading. Show “Fetching halls and meals...” when no cached hall list exists, otherwise “Fetching meals...”; remove inline buttons while work runs, refresh hall inventory on explicit request, then display the loaded grid.

**Acceptance criteria:**
- [x] The menu uses the specified first-load and subsequent-load progress text and no inline keyboard during fetch.
- [x] The hall cache is reused on later entries; meal/reservation state is freshly fetched.
- [x] Manual hall refresh updates the cache without clearing staged user actions.

**Verification:**
- [x] Run focused service and Telegram tests.
- [x] Cover no-catalog, cached-catalog, refresh, fetch error, and callback-user identity.

**Dependencies:** Task 6.

**Files likely touched:**
- `src/samad_reserver/service.py`
- `src/samad_reserver/telegram_bot.py`
- `tests/test_service.py`
- `tests/test_telegram_bot.py`

**Estimated scope:** Medium.

## Checkpoint: Catalog

- [x] Storage, parser, service, and focused Telegram tests pass.
- [x] Catalog displays normalized labels but retains exact portal values.
- [x] No portal reservation is submitted by catalog loading.

## Task 8: Rendering week navigation and staging dish/hall choices

**Description:** Render the Sat-Wed three-column grid under Meal preferences, provide dish→hall selection, show confirmed and pending states, and persist user choices without submitting them.

**Acceptance criteria:**
- [x] The grid has weekday, Lunch, and Dinner columns and the final keyboard row is ⬅️ / week / ➡️; the center button returns to the current week.
- [x] An unreserved cell opens dish options then hall options; selecting a hall stages a reserve and updates remembered hall.
- [x] A reserved cell stages an unreserve; staging survives week navigation and bot restarts.

**Verification:**
- [x] Run focused storage and Telegram tests.
- [x] Cover empty slots, reserved slots, missing dinner, selected-hall persistence, callback identity, and navigation.

**Dependencies:** Tasks 5 and 7.

**Files likely touched:**
- `src/samad_reserver/telegram_bot.py`
- `src/samad_reserver/storage.py`
- `tests/test_telegram_bot.py`
- `tests/test_storage.py`

**Estimated scope:** Medium.

## Task 9: Applying staged changes through the portal

**Description:** Add a portal automation operation that applies desired state grouped by week and hall, revalidates live availability/booking state and price, submits via the portal's confirmation control, then verifies each result.

**Acceptance criteria:**
- [x] A staged desired state already true on the portal is reported as already applied and is not resubmitted.
- [x] New reservations and unreservations use the selected week/hall and are verified after submit.
- [x] A failure stops unsafe follow-on mutations and returns precise per-action outcomes.

**Verification:**
- [x] Run `python -m unittest discover -s tests -p test_legacy_portal.py -v`; the known login-navigation test is the only failure.
- [x] Verify only local fixtures/mocks are used; no live confirmation was submitted.

**Dependencies:** Task 6.

**Files likely touched:**
- `src/samad_reserver/domain.py`
- `src/samad_reserver/samad_automation.py`
- `tests/test_legacy_portal.py`

**Estimated scope:** Medium.

## Task 10: Serializing batches and reconciling staged actions

**Description:** Add a service operation that acquires the per-user lock, verifies credentials, preflights total balance before new bookings, calls portal automation once for the batch, records results, and clears only verified actions.

**Acceptance criteria:**
- [x] Concurrent portal operations for one user are rejected.
- [x] Insufficient balance causes no reservation submission.
- [x] Confirmed actions are removed; failed/unattempted actions remain staged and can safely be retried.

**Verification:**
- [x] Run `python -m unittest discover -s tests -p test_service.py -v`.
- [x] Run focused storage tests for selective pending-action reconciliation.

**Dependencies:** Tasks 5 and 9.

**Files likely touched:**
- `src/samad_reserver/service.py`
- `src/samad_reserver/storage.py`
- `tests/test_service.py`
- `tests/test_storage.py`

**Estimated scope:** Medium.

## Task 11: Wiring Reserve and Cancel actions

**Description:** Add Reserve and Cancel callbacks to the grid. Reserve shows progress and the final/partial result in the current menu message; Cancel clears pending state only.

**Acceptance criteria:**
- [x] Reserve applies all pending weeks from one explicit action and reports successes and failures.
- [x] Cancel clears pending actions without invoking portal automation.
- [x] The existing scheduled-run path remains unchanged.

**Verification:**
- [x] Run `python -m unittest discover -s tests -p test_telegram_bot.py -v`.
- [x] Cover progress state, completion, partial failure, cancellation, and private-chat enforcement.

**Dependencies:** Tasks 8 and 10.

**Files likely touched:**
- `src/samad_reserver/telegram_bot.py`
- `tests/test_telegram_bot.py`

**Estimated scope:** Small.

## Checkpoint: Reservation Flow

- [ ] Local tests prove reserve/unreserve verification, partial-result handling, and idempotent retries.
- [ ] Cancel clears staged changes without portal side effects.
- [ ] Automatic scheduled-run behavior remains unchanged.

## Task 12: Documenting meal grid behavior

**Description:** Update the README to document the Preferences meal grid, cached halls/manual refresh, week navigation, staged changes, Reserve/Cancel semantics, and the unchanged automatic schedule.

**Acceptance criteria:**
- [x] README accurately describes the implemented menu flow and safety boundaries.
- [x] README distinguishes manual staged reservations from scheduled runs.

**Verification:**
- [x] Manually review the README diff.

**Dependencies:** Task 11.

**Files likely touched:**
- `README.md`

**Estimated scope:** Small.

## Checkpoint: Complete

- [x] Focused and full test suites checked; 116 of 117 tests pass, with only the known login-navigation test failing.
- [x] Syntax and whitespace checks pass.
- [x] No live portal reservation was used for testing.
- [x] All feature changes remain uncommitted.
