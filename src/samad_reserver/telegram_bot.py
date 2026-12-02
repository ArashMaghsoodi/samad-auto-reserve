import hmac
import logging
import re
import sqlite3
import threading
from datetime import date, datetime, timedelta
from typing import Callable, Protocol
from zoneinfo import ZoneInfo

import telebot
from telebot.apihelper import ApiException
from telebot.types import (
    BotCommand,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from samad_reserver.config import Settings
from samad_reserver.domain import (
    Meal,
    MealAction,
    MealPreference,
    PendingMealChange,
    PortalMeal,
    Weekday,
)
from samad_reserver.errors import InsufficientBalanceError, ReservationError
from samad_reserver.storage import UserRepository

LOGGER = logging.getLogger(__name__)

_WEEKDAY_ALIASES = {
    "saturday": Weekday.SATURDAY,
    "sat": Weekday.SATURDAY,
    "sunday": Weekday.SUNDAY,
    "sun": Weekday.SUNDAY,
    "monday": Weekday.MONDAY,
    "mon": Weekday.MONDAY,
    "tuesday": Weekday.TUESDAY,
    "tue": Weekday.TUESDAY,
    "tues": Weekday.TUESDAY,
    "wednesday": Weekday.WEDNESDAY,
    "wed": Weekday.WEDNESDAY,
    "thursday": Weekday.THURSDAY,
    "thu": Weekday.THURSDAY,
    "thur": Weekday.THURSDAY,
    "thurs": Weekday.THURSDAY,
    "friday": Weekday.FRIDAY,
    "fri": Weekday.FRIDAY,
    "سه شنبه": Weekday.TUESDAY,
    "چهار شنبه": Weekday.WEDNESDAY,
    "پنج شنبه": Weekday.THURSDAY,
}

_MEAL_ALIASES = {
    "breakfast": Meal.BREAKFAST,
    "صبحانه": Meal.BREAKFAST,
    "lunch": Meal.LUNCH,
    "ناهار": Meal.LUNCH,
    "dinner": Meal.DINNER,
    "شام": Meal.DINNER,
}


def _normalize(value: str) -> str:
    normalized = value.strip().casefold().replace("ي", "ی").replace("ك", "ک")
    return " ".join(normalized.replace("\u200c", " ").split())


def _parse_weekday_prefix(tokens: list[str]) -> tuple[Weekday, int]:
    normalized_tokens = [_normalize(token) for token in tokens]
    candidates = {
        tuple(_normalize(weekday.persian_label).split()): weekday
        for weekday in Weekday
    }
    candidates.update(
        {
            tuple(_normalize(alias).split()): weekday
            for alias, weekday in _WEEKDAY_ALIASES.items()
        }
    )
    candidates.update({(str(index),): Weekday(index) for index in range(7)})

    for candidate, weekday in sorted(
        candidates.items(),
        key=lambda item: len(item[0]),
        reverse=True,
    ):
        if tuple(normalized_tokens[: len(candidate)]) == candidate:
            return weekday, len(candidate)
    raise ValueError("weekday must be Saturday-Friday or a number from 0 to 6")


def parse_weekday(value: str) -> Weekday:
    normalized = _normalize(value)
    if normalized.isdecimal():
        try:
            return Weekday(int(normalized))
        except ValueError as error:
            raise ValueError("weekday must be Saturday-Friday or a number from 0 to 6") from error
    for weekday in Weekday:
        if normalized == _normalize(weekday.persian_label):
            return weekday
    weekday = _WEEKDAY_ALIASES.get(normalized)
    if weekday is None:
        raise ValueError("weekday must be Saturday-Friday or a number from 0 to 6")
    return weekday


def parse_meal(value: str) -> Meal:
    meal = _MEAL_ALIASES.get(_normalize(value))
    if meal is None:
        raise ValueError("meal must be breakfast, lunch, or dinner")
    return meal


def parse_meal_preference_command(command: str) -> MealPreference:
    command_parts = command.strip().split(maxsplit=1)
    if (
        len(command_parts) != 2
        or command_parts[0].split("@", maxsplit=1)[0] != "/setmeal"
    ):
        raise ValueError("usage: /setmeal <weekday> <meal> <exact dining hall name>")
    arguments = command_parts[1]
    token_matches = list(re.finditer(r"\S+", arguments))
    tokens = [match.group() for match in token_matches]
    weekday, weekday_token_count = _parse_weekday_prefix(tokens)
    meal_token_index = weekday_token_count
    if len(tokens) <= meal_token_index + 1:
        raise ValueError("usage: /setmeal <weekday> <meal> <exact dining hall name>")
    meal = parse_meal(tokens[meal_token_index])
    dining_hall = arguments[token_matches[meal_token_index + 1].start() :].strip()
    return MealPreference(
        weekday=int(weekday),
        meal=meal,
        dining_hall=dining_hall,
    )


def parse_clear_meal_command(command: str) -> tuple[int, Meal]:
    command_parts = command.strip().split(maxsplit=1)
    if (
        len(command_parts) != 2
        or command_parts[0].split("@", maxsplit=1)[0] != "/clearmeal"
    ):
        raise ValueError("usage: /clearmeal <weekday> <meal>")
    tokens = command_parts[1].split()
    weekday, weekday_token_count = _parse_weekday_prefix(tokens)
    if len(tokens) != weekday_token_count + 1:
        raise ValueError("usage: /clearmeal <weekday> <meal>")
    return int(weekday), parse_meal(tokens[weekday_token_count])


class ReservationService(Protocol):
    def run_for_user(self, telegram_user_id: int) -> str: ...

    def check_balance_for_user(self, telegram_user_id: int) -> str: ...

    def load_meals_for_user(
        self,
        telegram_user_id: int,
        week_start: str,
        refresh_halls: bool = False,
    ) -> list[PortalMeal]: ...

    def apply_pending_meal_changes_for_user(self, telegram_user_id: int) -> str: ...


class TelegramBot:
    def __init__(
        self,
        settings: Settings,
        repository: UserRepository,
        reservation_service: ReservationService | None,
        on_schedule_changed: Callable[[], None] | None = None,
        api: telebot.TeleBot | None = None,
    ) -> None:
        self.settings = settings
        self.repository = repository
        self.reservation_service = reservation_service
        self.on_schedule_changed = on_schedule_changed
        self.api = api or telebot.TeleBot(settings.telegram_bot_token)
        self._states: dict[int, str] = {}
        self._meal_grids: dict[int, dict[str, list[PortalMeal]]] = {}
        self._usernames: dict[int, str] = {}
        self._verbose_pin_failures: dict[int, int] = {}
        self._verbose_pin_locked_users: set[int] = set()
        self._state_lock = threading.Lock()
        self._verbose_enabled = False
        self._previous_package_log_level: int | None = None
        self._register_handlers()

    def _register_handlers(self) -> None:
        self.api.callback_query_handler(
            func=lambda callback: True,
        )(self._handle_callback)
        self.api.message_handler(commands=["start"])(self._handle_start)
        self.api.message_handler(commands=["help"])(self._handle_help)
        self.api.message_handler(commands=["verbose"])(self._handle_verbose)
        self.api.message_handler(commands=["credentials"])(self._handle_credentials)
        self.api.message_handler(commands=["cancel"])(self._handle_cancel)
        self.api.message_handler(commands=["university"])(self._handle_university)
        self.api.message_handler(commands=["setmeal"])(self._handle_set_meal)
        self.api.message_handler(commands=["clearmeal"])(self._handle_clear_meal)
        self.api.message_handler(commands=["preferences"])(self._handle_preferences)
        self.api.message_handler(commands=["schedule"])(self._handle_schedule)
        self.api.message_handler(commands=["forget"])(self._handle_forget)
        self.api.message_handler(commands=["balance"])(self._handle_balance)
        self.api.message_handler(commands=["run"])(self._handle_run)
        self.api.message_handler(
            func=lambda message: self._get_state(message.from_user.id) is not None,
            content_types=["text"],
        )(self._handle_pending_text)

    @staticmethod
    def _user_id(message: telebot.types.Message) -> int:
        return message.from_user.id

    def _require_private(self, message: telebot.types.Message) -> bool:
        if message.chat.type == "private":
            return True
        self.api.send_message(
            message.chat.id,
            "For privacy, use this bot only in a private chat.",
        )
        return False

    def _get_state(self, user_id: int) -> str | None:
        with self._state_lock:
            return self._states.get(user_id)

    def _set_state(self, user_id: int, state: str | None) -> None:
        with self._state_lock:
            if state is None:
                self._states.pop(user_id, None)
            else:
                self._states[user_id] = state

    def _ensure_user(self, user_id: int) -> None:
        self.repository.ensure_user(user_id, self.settings.default_university)

    def _main_menu_markup(self) -> InlineKeyboardMarkup:
        markup = InlineKeyboardMarkup(row_width=2)
        markup.row(
            InlineKeyboardButton("🪪 Set credentials", callback_data="menu:credentials"),
            InlineKeyboardButton("💰 Check balance", callback_data="menu:balance"),
        )
        markup.row(
            InlineKeyboardButton("▶️ Run now", callback_data="menu:run"),
            InlineKeyboardButton("⚙️ Preferences", callback_data="menu:preferences"),
        )
        markup.row(InlineKeyboardButton("❓ Help", callback_data="menu:help"))
        if self.settings.verbose_pin is not None:
            markup.row(
                InlineKeyboardButton("🛠️ Diagnostics", callback_data="menu:verbose")
            )
        return markup

    @staticmethod
    def _preferences_menu_markup() -> InlineKeyboardMarkup:
        markup = InlineKeyboardMarkup(row_width=1)
        markup.row(
            InlineKeyboardButton(
                "🍽️ Meal preferences",
                callback_data="preferences:meals",
            )
        )
        markup.row(
            InlineKeyboardButton(
                "⏰ Scheduled run",
                callback_data="preferences:schedule",
            )
        )
        markup.row(
            InlineKeyboardButton(
                "🗑️ Forget credentials",
                callback_data="menu:forget",
            )
        )
        markup.row(
            InlineKeyboardButton(
                "⬅️ Back to main menu",
                callback_data="menu:home",
            )
        )
        return markup

    @staticmethod
    def _preferences_back_markup() -> InlineKeyboardMarkup:
        markup = InlineKeyboardMarkup()
        markup.row(
            InlineKeyboardButton(
                "⬅️ Back to preferences",
                callback_data="menu:preferences",
            )
        )
        return markup

    @staticmethod
    def _cancel_markup() -> InlineKeyboardMarkup:
        markup = InlineKeyboardMarkup()
        markup.add(InlineKeyboardButton("❌ Cancel", callback_data="setup:cancel"))
        return markup

    def _send_or_edit_message(
        self,
        chat_id: int,
        text: str,
        reply_markup: InlineKeyboardMarkup,
        message: telebot.types.Message | None = None,
    ) -> None:
        if message is not None:
            self.api.edit_message_text(
                text,
                chat_id=chat_id,
                message_id=message.message_id,
                reply_markup=reply_markup,
            )
            return
        self.api.send_message(
            chat_id,
            text,
            reply_markup=reply_markup,
        )

    def _send_main_menu(
        self,
        chat_id: int,
        text: str = "Choose an option below.",
        message: telebot.types.Message | None = None,
    ) -> None:
        self._send_or_edit_message(
            chat_id,
            text,
            self._main_menu_markup(),
            message,
        )

    def _handle_callback(self, callback: telebot.types.CallbackQuery) -> None:
        self.api.answer_callback_query(callback.id)
        message = callback.message
        if message is None or not self._require_private(message):
            return

        chat_id = message.chat.id
        user_id = callback.from_user.id
        action = callback.data or ""
        if action == "menu:home":
            self._send_main_menu(chat_id, message=message)
        elif action == "menu:preferences":
            self._send_or_edit_message(
                chat_id,
                "⚙️ Preferences",
                self._preferences_menu_markup(),
                message,
            )
        elif action == "preferences:meals":
            self._show_meal_preferences(message, user_id)
        elif action == "preferences:schedule":
            self._show_schedule_settings(message, user_id)
        elif action.startswith("grid:"):
            self._handle_meal_grid_callback(message, user_id, action)
        elif action == "menu:credentials":
            self._begin_credentials_setup(chat_id, user_id, message)
        elif action == "menu:balance":
            self._run_service_action(
                message,
                check_balance=True,
                user_id=user_id,
                callback_message=message,
            )
        elif action == "menu:run":
            self._run_service_action(
                message,
                check_balance=False,
                user_id=user_id,
                callback_message=message,
            )
        elif action == "menu:forget":
            confirmation = InlineKeyboardMarkup()
            confirmation.row(
                InlineKeyboardButton(
                    "🗑️ Remove credentials",
                    callback_data="menu:forget:confirm",
                ),
                InlineKeyboardButton("↩️ Keep credentials", callback_data="menu:preferences"),
            )
            self._send_or_edit_message(
                chat_id,
                "Remove saved credentials and disable automatic reservations?",
                confirmation,
                message,
            )
        elif action == "menu:forget:confirm":
            self._forget_credentials(chat_id, user_id, message)
        elif action == "menu:help":
            self._send_help(chat_id, message)
        elif action == "menu:university":
            self._send_main_menu(
                chat_id,
                "University selection is fixed: the legacy portal is for Shahid Rajaee University.",
                message,
            )
        elif action == "menu:verbose":
            self._begin_verbose_setup(chat_id, user_id, message)
        elif action == "setup:cancel":
            self._cancel_user_setup(chat_id, user_id, message)
        else:
            self._send_main_menu(
                chat_id,
                "That menu option expired. Choose an option below.",
                message,
            )

    def _show_meal_preferences(
        self,
        message: telebot.types.Message,
        user_id: int,
    ) -> None:
        if self.reservation_service is None:
            self._send_or_edit_message(
                message.chat.id,
                "Meal catalog loading is not available.",
                self._preferences_back_markup(),
                message,
            )
            return
        self._load_meal_grid(
            message,
            user_id,
            self._current_week_start(),
        )

    @staticmethod
    def _current_week_start() -> str:
        today = datetime.now(ZoneInfo("Asia/Tehran")).date()
        return (today - timedelta(days=(today.weekday() - 5) % 7)).isoformat()

    @staticmethod
    def _validate_grid_week(week_start: str) -> date:
        try:
            parsed = date.fromisoformat(week_start)
        except (TypeError, ValueError) as error:
            raise ValueError("week must be an ISO Saturday date") from error
        if parsed.isoformat() != week_start or parsed.weekday() != 5:
            raise ValueError("week must be an ISO Saturday date")
        return parsed

    def _load_meal_grid(
        self,
        message: telebot.types.Message,
        user_id: int,
        week_start: str,
        refresh_halls: bool = False,
    ) -> None:
        try:
            self._validate_grid_week(week_start)
        except ValueError:
            self._send_or_edit_message(
                message.chat.id,
                "That week selection is invalid. Open Meal preferences again.",
                self._preferences_back_markup(),
                message,
            )
            return
        if self.reservation_service is None:
            self._send_or_edit_message(
                message.chat.id,
                "Meal catalog loading is not available.",
                self._preferences_back_markup(),
                message,
            )
            return

        has_cached_halls = self.repository.has_cached_halls(user_id)
        fetch_halls = refresh_halls or not has_cached_halls
        progress = (
            "⏳ Fetching halls and meals..."
            if fetch_halls
            else "⏳ Fetching meals..."
        )
        self._send_or_edit_message(
            message.chat.id,
            progress,
            InlineKeyboardMarkup(),
            message,
        )
        try:
            meals = self.reservation_service.load_meals_for_user(
                user_id,
                week_start,
                refresh_halls=refresh_halls,
            )
        except ReservationError as error:
            LOGGER.warning(
                "Could not load meal catalog for Telegram user %s: %s",
                user_id,
                error,
            )
            self._send_or_edit_message(
                message.chat.id,
                f"Could not load meals: {error}",
                self._preferences_back_markup(),
                message,
            )
            return
        except sqlite3.Error:
            LOGGER.exception("Meal catalog storage failed for Telegram user %s", user_id)
            self._send_or_edit_message(
                message.chat.id,
                "Could not read or update local data. Please try again.",
                self._preferences_back_markup(),
                message,
            )
            return

        self._meal_grids.setdefault(user_id, {})[week_start] = meals
        self._render_meal_grid(message, user_id, week_start)

    def _render_meal_grid(
        self,
        message: telebot.types.Message,
        user_id: int,
        week_start: str,
        notice: str = "",
    ) -> None:
        meals = self._meal_grids.get(user_id, {}).get(week_start)
        if meals is None:
            self._send_or_edit_message(
                message.chat.id,
                "This meal view expired. Open Meal preferences to refresh it.",
                self._preferences_back_markup(),
                message,
            )
            return

        pending = self.repository.get_pending_meal_changes(user_id)
        text = (
            f"{notice}\n\n" if notice else ""
        ) + f"🍽️ Meal preferences — week starting {week_start}"
        if not meals:
            text += "\n\nNo meals are available for this week."
        markup = self._meal_grid_markup(week_start, meals, pending)
        self._send_or_edit_message(message.chat.id, text, markup, message)

    def _meal_grid_markup(
        self,
        week_start: str,
        meals: list[PortalMeal],
        pending: list[PendingMealChange],
    ) -> InlineKeyboardMarkup:
        markup = InlineKeyboardMarkup(row_width=3)
        markup.row(
            InlineKeyboardButton("📅 Day", callback_data="grid:noop"),
            InlineKeyboardButton("🍱 Lunch", callback_data="grid:noop"),
            InlineKeyboardButton("🌙 Dinner", callback_data="grid:noop"),
        )
        for weekday in range(5):
            markup.row(
                InlineKeyboardButton(
                    Weekday(weekday).persian_label,
                    callback_data="grid:noop",
                ),
                *[
                    self._meal_grid_cell_button(week_start, weekday, meal, meals, pending)
                    for meal in (Meal.LUNCH, Meal.DINNER)
                ],
            )
        markup.row(
            InlineKeyboardButton(
                "🔄 Refresh halls",
                callback_data=f"grid:refresh-halls:{week_start}",
            )
        )
        markup.row(
            InlineKeyboardButton(
                f"✅ Reserve ({len(pending)})",
                callback_data="grid:reserve",
            ),
            InlineKeyboardButton(
                "❌ Cancel changes",
                callback_data="grid:cancel",
            ),
        )
        markup.row(
            InlineKeyboardButton(
                "⬅️ Preferences",
                callback_data="menu:preferences",
            )
        )
        markup.row(
            InlineKeyboardButton(
                "⬅️ Previous",
                callback_data=f"grid:previous:{week_start}",
            ),
            InlineKeyboardButton(
                "🗓️ Current week",
                callback_data="grid:current",
            ),
            InlineKeyboardButton(
                "Next ➡️",
                callback_data=f"grid:next:{week_start}",
            ),
        )
        return markup

    def _meal_grid_cell_button(
        self,
        week_start: str,
        weekday: int,
        meal: Meal,
        meals: list[PortalMeal],
        pending: list[PendingMealChange],
    ) -> InlineKeyboardButton:
        slot = [
            item
            for item in meals
            if item.weekday == weekday and item.meal == meal
        ]
        staged = next(
            (
                item
                for item in pending
                if item.week_start == week_start
                and item.weekday == weekday
                and item.meal == meal
            ),
            None,
        )
        token = meal.value
        if staged is not None:
            prefix = "🟡" if staged.action is MealAction.RESERVE else "🟠"
            label = f"{prefix} {staged.food_label} · {staged.dining_hall_label}"
            callback = f"grid:undo:{week_start}:{weekday}:{token}"
        else:
            reserved = [item for item in slot if item.reserved]
            if len(reserved) == 1:
                booked = reserved[0]
                label = f"✅ {booked.food_label} · {booked.dining_hall_label}"
                callback = f"grid:unreserve:{week_start}:{weekday}:{token}"
            elif len(reserved) > 1:
                label = "⚠️ Multiple bookings"
                callback = "grid:noop"
            elif any(item.available for item in slot):
                dishes = list(
                    dict.fromkeys(
                        item.food_label
                        for item in slot
                        if item.available and not item.reserved
                    )
                )
                label = (
                    f"🍽️ {dishes[0]}"
                    if len(dishes) == 1
                    else f"🍽️ {len(dishes)} dishes"
                )
                callback = f"grid:dishes:{week_start}:{weekday}:{token}"
            else:
                label = "— Unavailable"
                callback = "grid:noop"
        return InlineKeyboardButton(
            self._truncate_button_label(label),
            callback_data=callback,
        )

    @staticmethod
    def _truncate_button_label(label: str) -> str:
        if len(label) <= 64:
            return label
        return label[:61].rstrip() + "…"

    def _handle_meal_grid_callback(
        self,
        message: telebot.types.Message,
        user_id: int,
        action: str,
    ) -> None:
        parts = action.split(":")
        if action == "grid:noop":
            return
        if action == "grid:current":
            self._load_meal_grid(message, user_id, self._current_week_start())
            return
        if action == "grid:reserve":
            self._apply_staged_meal_changes(message, user_id)
            return
        if action == "grid:cancel":
            self.repository.clear_pending_meal_changes(user_id)
            self._send_grid_notice(message, user_id, "Pending changes cancelled.")
            return
        if len(parts) == 3 and parts[1] in {
            "previous",
            "next",
            "refresh-halls",
        }:
            try:
                current = self._validate_grid_week(parts[2])
            except ValueError:
                self._send_grid_notice(message, user_id, "That week selection expired.")
                return
            if parts[1] == "refresh-halls":
                self._load_meal_grid(
                    message,
                    user_id,
                    current.isoformat(),
                    refresh_halls=True,
                )
                return
            direction = -7 if parts[1] == "previous" else 7
            target = current + timedelta(days=direction)
            self._load_meal_grid(message, user_id, target.isoformat())
            return
        if len(parts) == 3 and parts[1] == "back":
            self._render_meal_grid(message, user_id, parts[2])
            return
        if len(parts) == 5 and parts[1] in {"dishes", "unreserve", "undo"}:
            week_start, weekday_text, meal_text = parts[2:]
            try:
                self._validate_grid_week(week_start)
                weekday = int(weekday_text)
                if weekday not in range(5):
                    raise ValueError("invalid weekday")
                meal = Meal(meal_text)
                if meal not in {Meal.LUNCH, Meal.DINNER}:
                    raise ValueError("invalid meal")
            except ValueError:
                self._send_grid_notice(message, user_id, "That meal selection expired.")
                return

            meals = self._meal_grids.get(user_id, {}).get(week_start)
            if meals is None:
                self._load_meal_grid(message, user_id, week_start)
                return
            if parts[1] == "dishes":
                self._show_grid_dishes(message, user_id, week_start, weekday, meal, meals)
            elif parts[1] == "unreserve":
                self._stage_unreservation(
                    message,
                    user_id,
                    week_start,
                    weekday,
                    meal,
                    meals,
                )
            else:
                self._undo_pending_change(message, user_id, week_start, weekday, meal)
            return
        if len(parts) == 7 and parts[1] == "hall":
            week_start, weekday_text, meal_text, dish_index_text, hall_index_text = parts[2:]
            try:
                self._validate_grid_week(week_start)
                weekday = int(weekday_text)
                dish_index = int(dish_index_text)
                hall_index = int(hall_index_text)
                meal = Meal(meal_text)
                if weekday not in range(5) or meal not in {Meal.LUNCH, Meal.DINNER}:
                    raise ValueError("invalid meal slot")
            except ValueError:
                self._send_grid_notice(message, user_id, "That dining-hall choice expired.")
                return
            meals = self._meal_grids.get(user_id, {}).get(week_start)
            if meals is None:
                self._load_meal_grid(message, user_id, week_start)
                return
            self._stage_reservation(
                message,
                user_id,
                week_start,
                weekday,
                meal,
                dish_index,
                hall_index,
                meals,
            )
            return
        if len(parts) == 6 and parts[1] == "dish":
            week_start, weekday_text, meal_text, index_text = parts[2:6]
            try:
                self._validate_grid_week(week_start)
                weekday = int(weekday_text)
                index = int(index_text)
                meal = Meal(meal_text)
                if weekday not in range(5) or meal not in {Meal.LUNCH, Meal.DINNER}:
                    raise ValueError("invalid meal slot")
            except ValueError:
                self._send_grid_notice(message, user_id, "That meal choice expired.")
                return
            meals = self._meal_grids.get(user_id, {}).get(week_start)
            if meals is None:
                self._load_meal_grid(message, user_id, week_start)
                return
            self._show_grid_halls(
                message,
                user_id,
                week_start,
                weekday,
                meal,
                index,
                meals,
            )
            return

        self._send_grid_notice(message, user_id, "That meal option expired.")

    def _send_grid_notice(
        self,
        message: telebot.types.Message,
        user_id: int,
        notice: str,
    ) -> None:
        current_week = self._current_week_start()
        if current_week not in self._meal_grids.get(user_id, {}):
            cached_weeks = self._meal_grids.get(user_id, {})
            if not cached_weeks:
                self._send_or_edit_message(
                    message.chat.id,
                    notice,
                    self._preferences_back_markup(),
                    message,
                )
                return
            current_week = next(reversed(cached_weeks))
        meals = self._meal_grids[user_id][current_week]
        pending = self.repository.get_pending_meal_changes(user_id)
        markup = self._meal_grid_markup(current_week, meals, pending)
        self._send_or_edit_message(
            message.chat.id,
            f"{notice}\n\n🍽️ Meal preferences — week starting {current_week}",
            markup,
            message,
        )

    def _apply_staged_meal_changes(
        self,
        message: telebot.types.Message,
        user_id: int,
    ) -> None:
        changes = self.repository.get_pending_meal_changes(user_id)
        if not changes:
            self._send_grid_notice(message, user_id, "There are no pending changes.")
            return
        if self.reservation_service is None:
            self._send_grid_notice(
                message,
                user_id,
                "Reservation automation is not available.",
            )
            return

        self._send_or_edit_message(
            message.chat.id,
            f"⏳ Checking balance and applying {len(changes)} staged changes...",
            InlineKeyboardMarkup(),
            message,
        )
        try:
            summary = self.reservation_service.apply_pending_meal_changes_for_user(user_id)
        except InsufficientBalanceError as error:
            summary = (
                "اعتبار شما کم است، لطفاً شارژ کنید. "
                f"هزینه لازم: {error.required_toman:,} تومان؛ "
                f"اعتبار فعلی: {error.balance_toman:,} تومان."
            )
            self._render_after_batch(message, user_id, summary, refresh=False)
            return
        except ReservationError as error:
            LOGGER.warning(
                "Could not apply staged meal changes for Telegram user %s: %s",
                user_id,
                error,
            )
            self._render_after_batch(
                message,
                user_id,
                f"Could not apply staged changes: {error}",
                refresh=False,
            )
            return
        except sqlite3.Error:
            LOGGER.exception("Staged meal-change storage failed for Telegram user %s", user_id)
            self._render_after_batch(
                message,
                user_id,
                "Could not read or update local data. Please try again.",
                refresh=False,
            )
            return
        self._render_after_batch(message, user_id, summary, refresh=True)

    def _render_after_batch(
        self,
        message: telebot.types.Message,
        user_id: int,
        notice: str,
        refresh: bool,
    ) -> None:
        week_start = self._visible_grid_week(user_id)
        if refresh and self.reservation_service is not None:
            try:
                meals = self.reservation_service.load_meals_for_user(
                    user_id,
                    week_start,
                )
            except (ReservationError, sqlite3.Error) as error:
                LOGGER.warning(
                    "Could not refresh the meal grid for Telegram user %s: %s",
                    user_id,
                    error,
                )
                notice += "\n\nThe grid could not be refreshed; use Refresh halls to retry."
            else:
                self._meal_grids.setdefault(user_id, {})[week_start] = meals
        if week_start in self._meal_grids.get(user_id, {}):
            self._render_meal_grid(message, user_id, week_start, notice)
            return
        self._send_or_edit_message(
            message.chat.id,
            notice,
            self._preferences_back_markup(),
            message,
        )

    def _visible_grid_week(self, user_id: int) -> str:
        current_week = self._current_week_start()
        cached_weeks = self._meal_grids.get(user_id, {})
        if current_week in cached_weeks:
            return current_week
        if cached_weeks:
            return next(reversed(cached_weeks))
        return current_week

    def _show_grid_dishes(
        self,
        message: telebot.types.Message,
        user_id: int,
        week_start: str,
        weekday: int,
        meal: Meal,
        meals: list[PortalMeal],
    ) -> None:
        available = self._available_slot_meals(meals, weekday, meal)
        dishes = list(dict.fromkeys(item.food_label for item in available))
        if not dishes:
            self._send_grid_notice(message, user_id, "No dishes are available for this meal.")
            return
        markup = InlineKeyboardMarkup(row_width=1)
        for index, dish in enumerate(dishes):
            markup.add(
                InlineKeyboardButton(
                    self._truncate_button_label(f"🍽️ {dish}"),
                    callback_data=f"grid:dish:{week_start}:{weekday}:{meal.value}:{index}",
                )
            )
        markup.add(
            InlineKeyboardButton(
                "⬅️ Back to meals",
                callback_data=f"grid:back:{week_start}",
            )
        )
        self._send_or_edit_message(
            message.chat.id,
            f"{Weekday(weekday).persian_label} {meal.persian_label}: choose a dish",
            markup,
            message,
        )

    def _show_grid_halls(
        self,
        message: telebot.types.Message,
        user_id: int,
        week_start: str,
        weekday: int,
        meal: Meal,
        dish_index: int,
        meals: list[PortalMeal],
    ) -> None:
        available = self._available_slot_meals(meals, weekday, meal)
        dishes = list(dict.fromkeys(item.food_label for item in available))
        if dish_index not in range(len(dishes)):
            self._send_grid_notice(message, user_id, "That dish choice expired.")
            return
        dish = dishes[dish_index]
        hall_meals = list(
            {
                item.dining_hall_value: item
                for item in available
                if item.food_label == dish
            }.values()
        )
        remembered_hall = self.repository.get_remembered_hall(user_id, weekday, meal)
        hall_meals.sort(
            key=lambda item: (
                item.dining_hall_label != remembered_hall,
                item.dining_hall_label.casefold(),
            )
        )
        markup = InlineKeyboardMarkup(row_width=1)
        for index, item in enumerate(hall_meals):
            markup.add(
                InlineKeyboardButton(
                    self._truncate_button_label(f"🏫 {item.dining_hall_label}"),
                    callback_data=(
                        f"grid:hall:{week_start}:{weekday}:{meal.value}:"
                        f"{dish_index}:{index}"
                    ),
                )
            )
        markup.add(
            InlineKeyboardButton(
                "⬅️ Back to dishes",
                callback_data=f"grid:dishes:{week_start}:{weekday}:{meal.value}",
            )
        )
        self._send_or_edit_message(
            message.chat.id,
            f"{dish}\nChoose a dining hall:",
            markup,
            message,
        )

    @staticmethod
    def _available_slot_meals(
        meals: list[PortalMeal],
        weekday: int,
        meal: Meal,
    ) -> list[PortalMeal]:
        return [
            item
            for item in meals
            if item.weekday == weekday
            and item.meal == meal
            and item.available
            and not item.reserved
        ]

    def _stage_reservation(
        self,
        message: telebot.types.Message,
        user_id: int,
        week_start: str,
        weekday: int,
        meal: Meal,
        dish_index: int,
        hall_index: int,
        meals: list[PortalMeal],
    ) -> None:
        available = self._available_slot_meals(meals, weekday, meal)
        dishes = list(dict.fromkeys(item.food_label for item in available))
        if dish_index not in range(len(dishes)):
            self._send_grid_notice(message, user_id, "That dish choice expired.")
            return
        dish = dishes[dish_index]
        hall_meals = list(
            {
                item.dining_hall_value: item
                for item in available
                if item.food_label == dish
            }.values()
        )
        remembered_hall = self.repository.get_remembered_hall(user_id, weekday, meal)
        hall_meals.sort(
            key=lambda item: (
                item.dining_hall_label != remembered_hall,
                item.dining_hall_label.casefold(),
            )
        )
        if hall_index not in range(len(hall_meals)):
            self._send_grid_notice(message, user_id, "That dining-hall choice expired.")
            return
        selected = hall_meals[hall_index]
        if selected.price_toman is None:
            self._send_grid_notice(
                message,
                user_id,
                "The portal did not provide a price; this reservation was not staged.",
            )
            return
        change = PendingMealChange(
            week_start=week_start,
            weekday=weekday,
            meal=meal,
            action=MealAction.RESERVE,
            dining_hall_value=selected.dining_hall_value,
            dining_hall_raw_label=selected.dining_hall_raw_label,
            dining_hall_label=selected.dining_hall_label,
            food_value=selected.food_value,
            food_raw_label=selected.food_raw_label,
            food_label=selected.food_label,
            price_toman=selected.price_toman,
        )
        self.repository.set_pending_meal_change(user_id, change)
        self.repository.set_remembered_hall(
            user_id,
            weekday,
            meal,
            selected.dining_hall_label,
        )
        self._render_meal_grid(message, user_id, week_start)

    def _stage_unreservation(
        self,
        message: telebot.types.Message,
        user_id: int,
        week_start: str,
        weekday: int,
        meal: Meal,
        meals: list[PortalMeal],
    ) -> None:
        reserved = [
            item
            for item in meals
            if item.weekday == weekday and item.meal == meal and item.reserved
        ]
        if len(reserved) != 1:
            self._send_grid_notice(
                message,
                user_id,
                "Could not identify exactly one confirmed reservation to cancel.",
            )
            return
        selected = reserved[0]
        change = PendingMealChange(
            week_start=week_start,
            weekday=weekday,
            meal=meal,
            action=MealAction.UNRESERVE,
            dining_hall_value=selected.dining_hall_value,
            dining_hall_raw_label=selected.dining_hall_raw_label,
            dining_hall_label=selected.dining_hall_label,
            food_value=selected.food_value,
            food_raw_label=selected.food_raw_label,
            food_label=selected.food_label,
        )
        self.repository.set_pending_meal_change(user_id, change)
        self._render_meal_grid(message, user_id, week_start)

    def _undo_pending_change(
        self,
        message: telebot.types.Message,
        user_id: int,
        week_start: str,
        weekday: int,
        meal: Meal,
    ) -> None:
        change = next(
            (
                item
                for item in self.repository.get_pending_meal_changes(user_id)
                if item.week_start == week_start
                and item.weekday == weekday
                and item.meal == meal
            ),
            None,
        )
        if change is not None:
            self.repository.remove_pending_meal_change(user_id, change)
        self._render_meal_grid(message, user_id, week_start)

    def _show_schedule_settings(
        self,
        message: telebot.types.Message,
        user_id: int,
    ) -> None:
        profile = self.repository.get_profile(user_id)
        if profile is None:
            text = "⏰ No schedule is configured yet. Use /start first."
        elif profile.weekly_enabled:
            text = (
                "⏰ Scheduled run is enabled for Saturdays at "
                f"{profile.weekly_run_time} Tehran time."
            )
        else:
            text = "⏸️ The scheduled run is disabled."
        text += "\n\nUse /schedule HH:MM to update it or /schedule off to disable it."
        self._send_or_edit_message(
            message.chat.id,
            text,
            self._preferences_back_markup(),
            message,
        )

    @staticmethod
    def _command_arguments(message: telebot.types.Message) -> str:
        parts = (message.text or "").split(maxsplit=1)
        return parts[1].strip() if len(parts) == 2 else ""

    def _handle_start(self, message: telebot.types.Message) -> None:
        if not self._require_private(message):
            return
        try:
            self._ensure_user(self._user_id(message))
        except sqlite3.Error:
            LOGGER.exception("Could not initialize Telegram user %s", self._user_id(message))
            self.api.send_message(message.chat.id, "Setup failed. Please try again later.")
            return
        self._send_main_menu(
            message.chat.id,
            "Welcome to Samad Auto Reserve. Choose an option below.",
        )

    def _handle_help(self, message: telebot.types.Message) -> None:
        if not self._require_private(message):
            return
        self._send_help(message.chat.id)

    def _send_help(
        self,
        chat_id: int,
        message: telebot.types.Message | None = None,
    ) -> None:
        self._send_or_edit_message(
            chat_id,
            "Use Preferences → Meal preferences to review live meals and stage reservations. "
            "Use Reserve to apply staged changes or Cancel changes to discard them. "
            "Scheduled-run preferences remain available through /schedule.",
            self._main_menu_markup(),
            message,
        )

    def _handle_credentials(self, message: telebot.types.Message) -> None:
        if not self._require_private(message):
            return
        self._begin_credentials_setup(message.chat.id, self._user_id(message))

    def _begin_credentials_setup(
        self,
        chat_id: int,
        user_id: int,
        callback_message: telebot.types.Message | None = None,
    ) -> None:
        try:
            self._ensure_user(user_id)
        except sqlite3.Error:
            LOGGER.exception("Could not initialize Telegram user %s", user_id)
            self._send_main_menu(
                chat_id,
                "Setup failed. Please try again later.",
                callback_message,
            )
            return
        with self._state_lock:
            self._usernames.pop(user_id, None)
            self._states[user_id] = "username"
        self._send_or_edit_message(
            chat_id,
            "Security notice: Telegram bot chats are not end-to-end encrypted. "
            "Continue only if you accept Telegram's chat privacy limits. "
            "Your password will be encrypted in local storage, and the password message "
            "will be deleted on a best-effort basis.\n\nSend your Samad username or student ID.",
            self._cancel_markup(),
            callback_message,
        )

    def _handle_cancel(self, message: telebot.types.Message) -> None:
        if not self._require_private(message):
            return
        self._cancel_user_setup(message.chat.id, self._user_id(message))

    def _cancel_user_setup(
        self,
        chat_id: int,
        user_id: int,
        callback_message: telebot.types.Message | None = None,
    ) -> None:
        with self._state_lock:
            had_state = self._states.pop(user_id, None) is not None
            self._usernames.pop(user_id, None)
        self._send_main_menu(
            chat_id,
            "Setup cancelled." if had_state else "There is no active setup to cancel.",
            callback_message,
        )

    def _handle_pending_text(self, message: telebot.types.Message) -> None:
        user_id = self._user_id(message)
        state = self._get_state(user_id)
        if state is None:
            return
        if not self._require_private(message):
            if state in {"password", "verbose_pin"}:
                self._delete_sensitive_message(
                    message,
                    "password" if state == "password" else "verbose PIN",
                )
            return

        text = message.text or ""
        if state == "verbose_pin":
            self._handle_verbose_pin(message, text)
            return
        if text.startswith("/"):
            self.api.send_message(
                message.chat.id,
                "Send the requested plain-text value or use the Cancel button.",
                reply_markup=self._cancel_markup(),
            )
            return
        if state == "username":
            username = text.strip()
            if not username:
                self.api.send_message(
                    message.chat.id,
                    "Username cannot be empty. Try again.",
                    reply_markup=self._cancel_markup(),
                )
                return
            with self._state_lock:
                self._usernames[user_id] = username
                self._states[user_id] = "password"
            self.api.send_message(
                message.chat.id,
                "Now send your Samad password.",
                reply_markup=self._cancel_markup(),
            )
            return
        if state == "password":
            self._save_password(message, text)

    def _handle_verbose(self, message: Message) -> None:
        if not self._require_private(message):
            return
        self._begin_verbose_setup(message.chat.id, self._user_id(message))

    def _begin_verbose_setup(
        self,
        chat_id: int,
        user_id: int,
        callback_message: telebot.types.Message | None = None,
    ) -> None:
        if self.settings.verbose_pin is None:
            self._send_main_menu(
                chat_id,
                "Verbose diagnostics are not configured. Set VERBOSE_PIN to four digits in .env.",
                callback_message,
            )
            return
        with self._state_lock:
            is_locked = user_id in self._verbose_pin_locked_users
            if not is_locked:
                self._states[user_id] = "verbose_pin"
        if is_locked:
            self._send_main_menu(
                chat_id,
                "Verbose PIN attempts are locked until the bot restarts.",
                callback_message,
            )
            return
        self._send_or_edit_message(
            chat_id,
            "Enter the 4-digit diagnostics PIN. Use the Cancel button to cancel.",
            self._cancel_markup(),
            callback_message,
        )

    def _handle_verbose_pin(
        self,
        message: Message,
        entered_pin: str,
    ) -> None:
        user_id = self._user_id(message)
        self._delete_sensitive_message(message, "verbose PIN")
        if not re.fullmatch(r"[0-9]{4}", entered_pin):
            matches = False
        else:
            matches = hmac.compare_digest(
                entered_pin,
                self.settings.verbose_pin or "",
            )

        locked_out = False
        with self._state_lock:
            if user_id in self._verbose_pin_locked_users:
                self._states.pop(user_id, None)
                locked_out = True
            if matches:
                self._states.pop(user_id, None)
                self._verbose_pin_failures.pop(user_id, None)
            elif not locked_out:
                failures = self._verbose_pin_failures.get(user_id, 0) + 1
                self._verbose_pin_failures[user_id] = failures
                if failures >= 5:
                    self._states.pop(user_id, None)
                    self._verbose_pin_locked_users.add(user_id)
                    locked_out = True

        if locked_out and matches:
            self.api.send_message(
                message.chat.id,
                "Verbose PIN attempts are locked until the bot restarts.",
            )
            return

        if not matches:
            if locked_out:
                self.api.send_message(
                    message.chat.id,
                    "Too many incorrect PIN attempts. Diagnostics are locked until the bot restarts.",
                )
            else:
                self.api.send_message(
                    message.chat.id,
                    "Incorrect PIN. Try again or use /cancel.",
                )
            return

        self._set_verbose_logging(not self._verbose_enabled)
        state = "enabled" if self._verbose_enabled else "disabled"
        LOGGER.info(
            "Verbose diagnostics %s by Telegram user %s",
            state,
            user_id,
        )
        self.api.send_message(
            message.chat.id,
            "Verbose diagnostics "
            + state
            + ". Sensitive values and URL query strings are not logged.",
        )

    def _set_verbose_logging(self, enabled: bool) -> None:
        package_logger = logging.getLogger("samad_reserver")
        if enabled:
            if self._previous_package_log_level is None:
                self._previous_package_log_level = package_logger.level
            package_logger.setLevel(logging.DEBUG)
            self._verbose_enabled = True
            return

        if self._previous_package_log_level is not None:
            package_logger.setLevel(self._previous_package_log_level)
            self._previous_package_log_level = None
        self._verbose_enabled = False

    def _save_password(self, message: telebot.types.Message, password: str) -> None:
        user_id = self._user_id(message)
        with self._state_lock:
            username = self._usernames.pop(user_id, None)
            self._states.pop(user_id, None)

        saved = False
        try:
            if not password.strip():
                self._send_main_menu(
                    message.chat.id,
                    "Password cannot be empty. Start credential setup again from the menu.",
                )
                return
            profile = self.repository.get_profile(user_id)
            university = profile.university if profile else self.settings.default_university
            self.repository.save_credentials(user_id, username or "", password, university)
            saved = True
        except (ValueError, sqlite3.Error):
            LOGGER.exception("Could not save credentials for Telegram user %s", user_id)
            self._send_main_menu(
                message.chat.id,
                "Could not save credentials. Please try again.",
            )
        finally:
            deleted = self._delete_password_message(message)

        if saved and deleted:
            self._send_main_menu(message.chat.id, "Credentials saved securely.")
        elif saved:
            self._send_main_menu(
                message.chat.id,
                "Credentials were saved, but Telegram could not delete the password message. "
                "Please delete it manually from this chat.",
            )

    def _delete_password_message(self, message: Message) -> bool:
        return self._delete_sensitive_message(message, "password")

    def _delete_sensitive_message(
        self,
        message: Message,
        description: str,
    ) -> bool:
        try:
            return bool(self.api.delete_message(message.chat.id, message.message_id))
        except ApiException:
            LOGGER.warning(
                "Could not delete %s message for Telegram user %s",
                description,
                self._user_id(message),
            )
            return False

    def _handle_university(self, message: telebot.types.Message) -> None:
        if not self._require_private(message):
            return
        self.api.send_message(
            message.chat.id,
            "University selection is fixed: the legacy portal is for Shahid Rajaee University.",
        )

    def _handle_set_meal(self, message: telebot.types.Message) -> None:
        if not self._require_private(message):
            return
        try:
            preference = parse_meal_preference_command(message.text or "")
            user_id = self._user_id(message)
            self._ensure_user(user_id)
            current = {
                (item.weekday, item.meal): item
                for item in self.repository.get_preferences(user_id)
            }
            current[(preference.weekday, preference.meal)] = preference
            self.repository.replace_preferences(user_id, current.values())
        except (ValueError, sqlite3.Error):
            LOGGER.exception("Could not update meal preference for Telegram user %s", self._user_id(message))
            self.api.send_message(
                message.chat.id,
                "Could not update the preference. Usage: /setmeal <weekday> <meal> <exact dining hall name>",
            )
            return
        self.api.send_message(
            message.chat.id,
            f"Set {Weekday(preference.weekday).persian_label} "
            f"{preference.meal.persian_label} to {preference.dining_hall}.",
        )

    def _handle_clear_meal(self, message: telebot.types.Message) -> None:
        if not self._require_private(message):
            return
        try:
            weekday, meal = parse_clear_meal_command(message.text or "")
            user_id = self._user_id(message)
            preferences = [
                item
                for item in self.repository.get_preferences(user_id)
                if (item.weekday, item.meal) != (weekday, meal)
            ]
            self.repository.replace_preferences(user_id, preferences)
        except (ValueError, LookupError, sqlite3.Error):
            self.api.send_message(
                message.chat.id,
                "Could not clear the preference. Usage: /clearmeal <weekday> <meal>",
            )
            return
        self.api.send_message(
            message.chat.id,
            f"Cleared {Weekday(weekday).persian_label} {meal.persian_label}.",
        )

    def _handle_preferences(self, message: telebot.types.Message) -> None:
        if not self._require_private(message):
            return
        preferences = self.repository.get_preferences(self._user_id(message))
        if not preferences:
            self.api.send_message(
                message.chat.id,
                "No meals configured. Use /setmeal <weekday> <meal> <exact dining hall name>.",
            )
            return
        lines = [
            f"{Weekday(item.weekday).persian_label} {item.meal.persian_label}: {item.dining_hall}"
            for item in preferences
        ]
        self.api.send_message(message.chat.id, "Weekly preferences:\n" + "\n".join(lines))

    def _handle_schedule(self, message: telebot.types.Message) -> None:
        if not self._require_private(message):
            return
        user_id = self._user_id(message)
        profile = self.repository.get_profile(user_id)
        if profile is None:
            self.api.send_message(message.chat.id, "Use /start before configuring your schedule.")
            return
        value = self._command_arguments(message)
        enabled = value.casefold() != "off"
        run_time = profile.weekly_run_time if not enabled else value
        if enabled and not value:
            self.api.send_message(message.chat.id, "Usage: /schedule HH:MM or /schedule off")
            return
        try:
            self.repository.update_schedule(user_id, run_time, enabled)
        except (ValueError, LookupError, sqlite3.Error):
            self.api.send_message(message.chat.id, "Use a 24-hour time such as /schedule 07:30.")
            return
        if self.on_schedule_changed is not None:
            self.on_schedule_changed()
        self.api.send_message(
            message.chat.id,
            f"Weekly Saturday run enabled for {run_time} Tehran time."
            if enabled
            else "Automatic weekly runs are disabled.",
        )

    def _handle_forget(self, message: telebot.types.Message) -> None:
        if not self._require_private(message):
            return
        self._forget_credentials(message.chat.id, self._user_id(message))

    def _forget_credentials(
        self,
        chat_id: int,
        user_id: int,
        callback_message: telebot.types.Message | None = None,
    ) -> None:
        with self._state_lock:
            self._states.pop(user_id, None)
            self._usernames.pop(user_id, None)
        try:
            self.repository.remove_credentials(user_id)
        except (LookupError, sqlite3.Error):
            self._send_main_menu(
                chat_id,
                "No saved credentials were found.",
                callback_message,
            )
            return
        if self.on_schedule_changed is not None:
            self.on_schedule_changed()
        self._send_main_menu(
            chat_id,
            "Saved credentials removed and automatic reservations disabled.",
            callback_message,
        )

    def _handle_balance(self, message: telebot.types.Message) -> None:
        self._run_service_action(message, check_balance=True)

    def _handle_run(self, message: telebot.types.Message) -> None:
        self._run_service_action(message, check_balance=False)

    def _run_service_action(
        self,
        message: telebot.types.Message,
        check_balance: bool,
        user_id: int | None = None,
        callback_message: telebot.types.Message | None = None,
    ) -> None:
        if not self._require_private(message):
            return
        user_id = self._user_id(message) if user_id is None else user_id
        if callback_message is not None:
            self._send_or_edit_message(
                message.chat.id,
                "⏳ Checking balance..." if check_balance else "⏳ Running reservations...",
                InlineKeyboardMarkup(),
                callback_message,
            )
        if self.reservation_service is None:
            self._send_main_menu(
                message.chat.id,
                "Reservation automation is not available.",
                callback_message,
            )
            return
        try:
            if check_balance:
                result = self.reservation_service.check_balance_for_user(user_id)
            else:
                result = self.reservation_service.run_for_user(user_id)
        except InsufficientBalanceError as error:
            LOGGER.warning(
                "Insufficient Samad balance for Telegram user %s",
                user_id,
            )
            self._send_main_menu(
                message.chat.id,
                "اعتبار شما کم است، لطفاً شارژ کنید. "
                f"هزینه لازم: {error.required_toman:,} تومان؛ "
                f"اعتبار فعلی: {error.balance_toman:,} تومان.",
                callback_message,
            )
            return
        except ReservationError as error:
            LOGGER.exception("Samad operation failed for Telegram user %s", user_id)
            self._send_main_menu(message.chat.id, str(error), callback_message)
            return
        except sqlite3.Error:
            LOGGER.exception("Samad operation storage failed for Telegram user %s", user_id)
            self._send_main_menu(
                message.chat.id,
                "Could not read or update local data. Please try again.",
                callback_message,
            )
            return
        self._send_main_menu(message.chat.id, result, callback_message)

    def start_polling(self) -> None:
        self.api.set_my_commands(
            [
                BotCommand("start", "Start setup"),
                BotCommand("help", "Show help"),
            ]
        )
        self.api.infinity_polling(skip_pending=True)

    def stop_polling(self) -> None:
        self.api.stop_polling()
