# Spec: Telegram Menu Shell

## Objective

Make `/start` open an inline-button menu and let users reach current bot actions without needing operational slash commands. This iteration wires credential setup and the menu shell; food-grid interactions are deferred until portal data integration.

## Tech Stack

Python 3.11+, pyTelegramBotAPI (`telebot`), current `TelegramBot`, SQLite-backed repository, and existing unittest suite. No dependency changes are planned.

## Commands

- Tests: `python -m unittest discover -s tests -v`
- Syntax: `python -m compileall -q src tests`
- Lint/build: no repository command is configured.

## Project Structure

- `src/samad_reserver/telegram_bot.py`: inline menus, callback routing, and interaction state.
- `tests/test_telegram_bot.py`: menu and callback behavior.

## Code Style

Follow current typed Python methods and `unittest` conventions. Use `telebot.types.InlineKeyboardMarkup`; keep callback data compact and non-sensitive.

## Testing Strategy

Test that `/start` sends the main inline menu, callback handlers acknowledge callbacks, and private-chat restrictions apply to menu actions. Run the full repository test suite.

## Boundaries

- Always: Keep `/start` as the entry point; retain existing command handlers for backward compatibility; keep callbacks private-chat-only and provide cancel/back navigation.
- Ask first: Add dependencies, change persistence/schema outside the approved remembered-hall support, or remove legacy command compatibility.
- Never: Put credentials or user-entered values in callback data or logs.

## Success Criteria

- `/start` replies with a welcome message and a usable inline menu.
- Menu navigation supports credentials and current non-schedule actions.
- The Telegram command list no longer advertises operational commands; they remain functional for compatibility.
- The schedule grid and live food/hall data are not represented as working features in this iteration.

## Open Questions

None. Assumption: “glass buttons” means Telegram inline keyboard buttons attached below bot messages.
