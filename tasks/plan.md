# Implementation Plan: Telegram Menu Shell and Credential Setup

## Overview

Add a private-chat inline menu for current bot actions, provide credential setup through that menu, and add durable storage for a remembered dining hall per user/day/meal. The Sat-Wed food grid, live portal menu/hall fetching, staged reservation toggles, and scheduler changes remain deferred.

## Architecture Decisions

- Use pyTelegramBotAPI inline callback buttons and retain existing slash handlers for compatibility; advertise only `/start` and `/help`.
- Reuse existing credential state transitions, encryption, privacy warning, and best-effort password-message deletion.
- Keep remembered halls in a separate SQLite table from active meal preferences. Upserting an active preference remembers its hall; removing an active preference does not erase the remembered choice.
- Do not add portal scraping, new schedule behavior, or a food-grid placeholder in this iteration.

## Task List

### Phase 1: Preference Memory
- [ ] Task 1: Persist remembered dining halls independently from active preferences.

### Phase 2: Menu and Credentials
- [ ] Task 2: Add the inline main menu and callback navigation for current actions.
- [ ] Task 3: Connect credential setup, cancellation, and completion to the menu.
- [ ] Task 4: Update README guidance for the menu-first interface and deferred grid.

### Checkpoint: Review
- [ ] Focused storage and Telegram tests pass.
- [ ] Full suite is checked, accounting for the previously observed unrelated login-test failure.
- [ ] No credential or user-entered values appear in callback data or logs.

## Risks and Mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| Old user databases need the new remembered-halls table | Medium | Create it idempotently during repository initialization; do not rewrite or drop existing tables. |
| Callback actions may be replayed or used outside private chats | Medium | Validate callback origin/user context, answer callbacks, and apply the existing private-chat guard. |
| Sensitive password messages may resist deletion | High | Retain current best-effort deletion and explicit user warning when deletion fails. |
| Deferred meal-grid features could be mistaken as part of this release | Low | Keep them explicitly out of current menus and document the deferral. |

## Open Questions

None. The user approved preserving legacy command handlers and deferring grid/portal-fetch/scheduler changes.
