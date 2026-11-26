# Capability Map: Telegram Menu-Based Setup

| Module id | Responsibility | Scope | Depends on |
|---|---|---|---|
| `menu-shell` | Inline main menu, callback navigation, back/cancel, menu entry points | Current | — |
| `credentials-flow` | Guided, private-chat credential setup and removal using existing encrypted storage | Current | `menu-shell` |
| `preference-memory` | Preserve each weekday/meal's last selected hall independently from active preferences | Current | — |
| `meal-preferences-flow` | Sat-Wed lunch/dinner grid, food selection, hall selection, review, and removal | Deferred; portal data integration is a later task | `menu-shell`, `preference-memory` |
| `schedule-grid` | Show meal choices and reservation status, stage reserve/unreserve instructions, and submit them together | Deferred; portal data integration is a later task | `menu-shell`, `preference-memory` |

Build order: `menu-shell` and `preference-memory` → `credentials-flow` → deferred meal/schedule flows.

Module specifications: [SPEC-menu-shell.md](./SPEC-menu-shell.md), [SPEC-credentials-flow.md](./SPEC-credentials-flow.md), [SPEC-preference-memory.md](./SPEC-preference-memory.md), [SPEC-meal-preferences-flow.md](./SPEC-meal-preferences-flow.md), [SPEC-schedule-flow.md](./SPEC-schedule-flow.md).
