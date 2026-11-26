# Spec: Credential Menu Flow

## Objective

Let users start or cancel credential setup from the inline menu, enter their Samad username and password in private chat, and preserve secure storage and password-message deletion behavior.

## Tech Stack

Python 3.11+, pyTelegramBotAPI, `UserRepository`, existing encrypted credential storage, and unittest.

## Commands

- Tests: `python -m unittest discover -s tests -v`
- Syntax: `python -m compileall -q src tests`
- Lint/build: no repository command is configured.

## Project Structure

- `src/samad_reserver/telegram_bot.py`: guided prompts, callback actions, and pending input states.
- `src/samad_reserver/storage.py`: existing credential persistence; no credential schema change.
- `tests/test_telegram_bot.py`: credential callback and text-entry tests.

## Code Style

Reuse `TelegramBot` state helpers and repository methods. Keep credentials out of callback data, logs, and confirmation messages; continue best-effort deletion of password messages.

## Testing Strategy

Verify menu initiation, username/password transitions, private-chat rejection, cancellation, encrypted save, and password-message deletion failure messaging.

## Boundaries

- Always: Show the Telegram privacy warning before accepting credentials; require private chat; persist passwords only through the encrypted repository.
- Ask first: Change the credential storage model or privacy warning policy.
- Never: Log or echo passwords, or accept credentials through group chats.

## Success Criteria

- Users can start, complete, and cancel credential setup from buttons.
- Saving a password retains current encryption and best-effort message deletion behavior.
- The user is told when Telegram cannot delete the password message.

## Open Questions

None.
