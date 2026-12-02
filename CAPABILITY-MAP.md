# Capability Map: Telegram Meal Grid and Reservations

| Module id | Responsibility | Scope | Depends on |
|---|---|---|---|
| `menu-shell` | Inline main menu, callback navigation, back/cancel, menu entry points | Current | — |
| `credentials-flow` | Guided, private-chat credential setup and removal using existing encrypted storage | Current | `menu-shell` |
| `preference-memory` | Preserve each weekday/meal's last selected hall independently from active preferences | Current | — |
| `portal-catalog` | Fetch and persist a user's dining halls; fetch week-specific meals and reservation states; normalize display labels while preserving exact portal values | Active | — |
| `meal-grid` | Preferences submenu grid, dish/hall selection, week navigation, and persisted staged changes | Active | `menu-shell`, `preference-memory`, `portal-catalog` |
| `batch-reservation` | Revalidate and apply staged reservations/unreservations across browsed weeks only after explicit confirmation | Active | `portal-catalog`, `meal-grid` |

Build order: existing `menu-shell` and `preference-memory` → `portal-catalog` → `meal-grid` → `batch-reservation`.

Module specifications: [SPEC-menu-shell.md](./SPEC-menu-shell.md), [SPEC-credentials-flow.md](./SPEC-credentials-flow.md), [SPEC-preference-memory.md](./SPEC-preference-memory.md), [SPEC-portal-catalog.md](./SPEC-portal-catalog.md), [SPEC-meal-preferences-flow.md](./SPEC-meal-preferences-flow.md), [SPEC-batch-reservation.md](./SPEC-batch-reservation.md).

The legacy scheduled-run behavior remains unchanged. The meal grid is a separate manual, staged workflow.
