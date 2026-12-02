# Implementation Plan: Telegram Meal Grid and Reservations

## Overview

Extend the approved Telegram inline menu with a live Sat-Wed Lunch/Dinner grid backed by a per-user portal hall cache. Users can inspect meals and reservation status, stage desired changes across weeks, then explicitly submit or cancel those changes. The existing automatic weekly scheduler remains unchanged.

## Architecture Decisions

- Keep the existing secure Playwright login and request protections; expose portal catalog and staged-reservation operations through the existing automation/service/repository boundaries.
- Persist hall catalog entries and pending actions per Telegram user. Refresh meal/reservation state when entering the grid or changing weeks; provide a separate manual hall refresh.
- Keep exact portal option values and raw meal labels for portal operations. Normalize labels only for Telegram display.
- Use one Reserve action for all browsed weeks. Portal submission remains sequential, so verify and report each result; clear only confirmed actions.
- Retain the current menu implementation and all uncommitted changes. Do not commit or push unless explicitly requested.

## Task List

### Completed Foundation
- [x] Tasks 1-4: Remembered-hall persistence, inline menu, credentials flow, and menu documentation.

### Phase 1: Portal Catalog
- [x] Task 5: Persisting portal hall data and staged actions.
- [x] Task 6: Fetching and normalizing portal halls, meals, and reservation states.
- [x] Task 7: Loading fresh catalog data through the menu with progress feedback.

### Checkpoint: Catalog
- [x] Storage, parser, service, and focused Telegram tests pass.
- [x] Catalog displays normalized labels but retains exact portal values.
- [x] No portal reservation is submitted by catalog loading.

### Phase 2: Meal Grid and Staging
- [x] Task 8: Rendering week navigation and staging dish/hall choices.

### Phase 3: Batch Submission
- [x] Task 9: Applying staged changes through the portal.
- [x] Task 10: Serializing batches and reconciling persisted pending actions.
- [x] Task 11: Wiring Reserve and Cancel actions into the menu.

### Checkpoint: Reservation Flow
- [x] Local tests prove reserve/unreserve verification, partial-result handling, and idempotent retries.
- [x] Cancel clears staged changes without portal side effects.
- [x] Automatic scheduled-run behavior remains unchanged.

### Phase 4: Documentation and Final Verification
- [x] Task 12: Document the meal grid, caching, staging, and reservation behavior.

### Checkpoint: Complete
- [x] Focused and full test suites checked; 116 of 117 tests pass, with the known login-navigation test failure reported.
- [x] Syntax and whitespace checks pass.
- [x] No live portal reservation was used for testing.
- [x] All feature changes remain uncommitted.

## Risks and Mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| Legacy portal markup or week controls differ from screenshots | High | Use current locators/patterns, explicit uniqueness checks, local DOM fixtures, and fail closed on ambiguous structure. |
| Display normalization could collapse distinct portal values | High | Preserve raw values/IDs and use normalized text only as presentation; test supplied examples and ambiguity cases. |
| Multi-week portal submissions cannot be atomic | High | Preflight total balance, submit sequentially, verify each slot, report partial success, and retain unapplied actions. |
| Stale staged changes could repeat a portal operation | High | Re-read live state before each mutation and treat already-satisfied desired state as completed without resubmitting. |
| Portal test could accidentally create a real reservation | High | Test only with mocks/local Playwright DOM and never use a real account or portal confirmation endpoint in tests. |
| Cached hall list becomes stale | Medium | Add an explicit refresh-halls action while preserving pending changes. |
| Existing `samad_automation.py` contains a known unrelated login test failure | Medium | Keep this feature scoped; track/report existing failures, do not modify login behavior unless this change causes a regression. |

## Open Questions

None. The user approved the capability map, common menu across halls (except missing dinner at `سلف مرکزی برادران - 1`), dish→hall selection, persisted staged changes, one Reserve action across browsed weeks, and the final previous/current/next navigation row.
