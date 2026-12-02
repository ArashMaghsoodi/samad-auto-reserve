import unittest
import logging
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock

import telebot
from cryptography.fernet import Fernet

from samad_reserver.config import Settings
from samad_reserver.domain import (
    DiningHall,
    Meal,
    MealAction,
    MealPreference,
    PendingMealChange,
    PortalMeal,
)
from samad_reserver.errors import InsufficientBalanceError, ReservationError
from samad_reserver.storage import UserRepository
from samad_reserver.telegram_bot import (
    TelegramBot,
    parse_clear_meal_command,
    parse_meal_preference_command,
)


class TelegramCommandTests(unittest.TestCase):
    def test_start_displays_inline_menu_and_credentials_callback_starts_setup(self) -> None:
        with TemporaryDirectory() as temp_dir:
            repository = UserRepository(
                Path(temp_dir) / "users.sqlite3",
                Fernet.generate_key().decode("ascii"),
            )
            api = telebot.TeleBot("123456:ABCdefFakeTokenForTests")
            api.send_message = Mock()
            api.answer_callback_query = Mock()
            api.edit_message_text = Mock()
            api.delete_message = Mock(return_value=True)
            settings = Settings(
                telegram_bot_token="123456:ABCdefFakeTokenForTests",
                credential_encryption_key=Fernet.generate_key().decode("ascii"),
                database_path=str(Path(temp_dir) / "unused.sqlite3"),
                samad_base_url="https://food.sru.ac.ir",
                default_university="دانشگاه شهید رجایی",
                browser_headless=True,
            )
            controller = TelegramBot(settings, repository, reservation_service=None, api=api)
            private_chat = SimpleNamespace(id=50, type="private")
            user = SimpleNamespace(id=123)

            controller._handle_start(SimpleNamespace(chat=private_chat, from_user=user))

            markup = api.send_message.call_args.kwargs["reply_markup"]
            callback_data = {
                button.callback_data
                for row in markup.keyboard
                for button in row
            }
            self.assertIn("menu:credentials", callback_data)
            self.assertIn("menu:balance", callback_data)
            self.assertIn("menu:run", callback_data)
            self.assertIn("menu:preferences", callback_data)
            self.assertNotIn("menu:university", callback_data)
            self.assertNotIn("menu:forget", callback_data)
            labels = {
                button.text
                for row in markup.keyboard
                for button in row
            }
            self.assertEqual(
                labels,
                {
                    "🪪 Set credentials",
                    "💰 Check balance",
                    "▶️ Run now",
                    "⚙️ Preferences",
                    "❓ Help",
                },
            )
            self.assertEqual(
                [button.text for button in markup.keyboard[-1]],
                ["❓ Help"],
            )

            api.send_message.reset_mock()
            controller._handle_callback(
                SimpleNamespace(
                    id="callback-1",
                    data="menu:credentials",
                    message=SimpleNamespace(chat=private_chat, message_id=7),
                    from_user=user,
                )
            )

            self.assertEqual(controller._get_state(123), "username")
            self.assertIn(
                "not end-to-end encrypted",
                api.edit_message_text.call_args.args[0],
            )
            self.assertEqual(api.edit_message_text.call_args.kwargs["message_id"], 7)
            api.send_message.assert_not_called()
            api.answer_callback_query.assert_called_once_with("callback-1")

    def test_menu_callback_uses_the_clicking_users_id_for_balance(self) -> None:
        with TemporaryDirectory() as temp_dir:
            repository = UserRepository(
                Path(temp_dir) / "users.sqlite3",
                Fernet.generate_key().decode("ascii"),
            )
            api = telebot.TeleBot("123456:ABCdefFakeTokenForTests")
            api.send_message = Mock()
            api.answer_callback_query = Mock()
            api.edit_message_text = Mock()
            settings = Settings(
                telegram_bot_token="123456:ABCdefFakeTokenForTests",
                credential_encryption_key=Fernet.generate_key().decode("ascii"),
                database_path=str(Path(temp_dir) / "unused.sqlite3"),
                samad_base_url="https://food.sru.ac.ir",
                default_university="دانشگاه شهید رجایی",
                browser_headless=True,
            )
            service = SimpleNamespace(
                run_for_user=Mock(),
                check_balance_for_user=Mock(return_value="اعتبار فعلی شما: ۲۲۰,۰۰۰ تومان"),
            )
            controller = TelegramBot(settings, repository, service, api=api)
            callback = SimpleNamespace(
                id="callback-2",
                data="menu:balance",
                from_user=SimpleNamespace(id=123),
                message=SimpleNamespace(
                    chat=SimpleNamespace(id=50, type="private"),
                    message_id=8,
                    from_user=SimpleNamespace(id=999),
                ),
            )

            controller._handle_callback(callback)

            service.check_balance_for_user.assert_called_once_with(123)
            edited_texts = [
                call.args[0] for call in api.edit_message_text.call_args_list
            ]
            self.assertIn("Checking balance", edited_texts[0])
            self.assertIn("۲۲۰,۰۰۰", edited_texts[-1])
            self.assertEqual(
                api.edit_message_text.call_args_list[0].kwargs["reply_markup"].to_dict(),
                {"inline_keyboard": []},
            )
            self.assertEqual(api.edit_message_text.call_args.kwargs["message_id"], 8)
            api.send_message.assert_not_called()

            api.edit_message_text.reset_mock()
            service.run_for_user.return_value = "Reservations completed."
            callback.data = "menu:run"
            controller._handle_callback(callback)

            run_texts = [
                call.args[0] for call in api.edit_message_text.call_args_list
            ]
            self.assertIn("Running reservations", run_texts[0])
            self.assertIn("Reservations completed.", run_texts[-1])
            api.send_message.assert_not_called()

    def test_menu_callback_rejects_group_chat(self) -> None:
        with TemporaryDirectory() as temp_dir:
            repository = UserRepository(
                Path(temp_dir) / "users.sqlite3",
                Fernet.generate_key().decode("ascii"),
            )
            api = telebot.TeleBot("123456:ABCdefFakeTokenForTests")
            api.send_message = Mock()
            api.answer_callback_query = Mock()
            settings = Settings(
                telegram_bot_token="123456:ABCdefFakeTokenForTests",
                credential_encryption_key=Fernet.generate_key().decode("ascii"),
                database_path=str(Path(temp_dir) / "unused.sqlite3"),
                samad_base_url="https://food.sru.ac.ir",
                default_university="دانشگاه شهید رجایی",
                browser_headless=True,
            )
            controller = TelegramBot(settings, repository, None, api=api)
            callback = SimpleNamespace(
                id="callback-3",
                data="menu:credentials",
                from_user=SimpleNamespace(id=123),
                message=SimpleNamespace(
                    chat=SimpleNamespace(id=-50, type="group"),
                    message_id=9,
                ),
            )

            controller._handle_callback(callback)

            self.assertIsNone(controller._get_state(123))
            self.assertIn("private chat", api.send_message.call_args.args[1])
            api.answer_callback_query.assert_called_once_with("callback-3")

    def test_preferences_menu_edits_the_message_and_shows_meal_and_schedule_settings(self) -> None:
        with TemporaryDirectory() as temp_dir:
            repository = UserRepository(
                Path(temp_dir) / "users.sqlite3",
                Fernet.generate_key().decode("ascii"),
            )
            repository.ensure_user(123, "University")
            repository.replace_preferences(
                123,
                [MealPreference(0, Meal.LUNCH, "Central Brothers")],
            )
            repository.update_schedule(123, "07:30", True)
            api = telebot.TeleBot("123456:ABCdefFakeTokenForTests")
            api.send_message = Mock()
            api.answer_callback_query = Mock()
            api.edit_message_text = Mock()
            settings = Settings(
                telegram_bot_token="123456:ABCdefFakeTokenForTests",
                credential_encryption_key=Fernet.generate_key().decode("ascii"),
                database_path=str(Path(temp_dir) / "unused.sqlite3"),
                samad_base_url="https://food.sru.ac.ir",
                default_university="دانشگاه شهید رجایی",
                browser_headless=True,
            )
            controller = TelegramBot(settings, repository, None, api=api)
            chat = SimpleNamespace(id=50, type="private")
            user = SimpleNamespace(id=123)
            menu_message = SimpleNamespace(chat=chat, message_id=11)

            controller._handle_callback(
                SimpleNamespace(
                    id="callback-preferences",
                    data="menu:preferences",
                    message=menu_message,
                    from_user=user,
                )
            )
            preferences_markup = api.edit_message_text.call_args.kwargs["reply_markup"]
            self.assertEqual(
                {
                    button.text
                    for row in preferences_markup.keyboard
                    for button in row
                },
                {
                    "🍽️ Meal preferences",
                    "⏰ Scheduled run",
                    "🗑️ Forget credentials",
                    "⬅️ Back to main menu",
                },
            )
            preference_actions = {
                button.callback_data
                for row in preferences_markup.keyboard
                for button in row
            }
            self.assertEqual(
                preference_actions,
                {
                    "preferences:meals",
                    "preferences:schedule",
                    "menu:forget",
                    "menu:home",
                },
            )

            controller._handle_callback(
                SimpleNamespace(
                    id="callback-meals",
                    data="preferences:meals",
                    message=menu_message,
                    from_user=user,
                )
            )
            self.assertIn(
                "not available",
                api.edit_message_text.call_args.args[0].casefold(),
            )

            controller._handle_callback(
                SimpleNamespace(
                    id="callback-schedule",
                    data="preferences:schedule",
                    message=menu_message,
                    from_user=user,
                )
            )
            self.assertIn("07:30", api.edit_message_text.call_args.args[0])

            controller._handle_callback(
                SimpleNamespace(
                    id="callback-forget",
                    data="menu:forget",
                    message=menu_message,
                    from_user=user,
                )
            )
            confirmation_markup = api.edit_message_text.call_args.kwargs["reply_markup"]
            self.assertEqual(
                {
                    button.text
                    for row in confirmation_markup.keyboard
                    for button in row
                },
                {"🗑️ Remove credentials", "↩️ Keep credentials"},
            )
            api.send_message.assert_not_called()

    def test_meal_preferences_loads_grid_with_progress_and_edits_existing_message(self) -> None:
        with TemporaryDirectory() as temp_dir:
            repository = UserRepository(
                Path(temp_dir) / "users.sqlite3",
                Fernet.generate_key().decode("ascii"),
            )
            repository.ensure_user(123, "University")
            api = telebot.TeleBot("123456:ABCdefFakeTokenForTests")
            api.send_message = Mock()
            api.answer_callback_query = Mock()
            api.edit_message_text = Mock()
            settings = Settings(
                telegram_bot_token="123456:ABCdefFakeTokenForTests",
                credential_encryption_key=Fernet.generate_key().decode("ascii"),
                database_path=str(Path(temp_dir) / "unused.sqlite3"),
                samad_base_url="https://food.sru.ac.ir",
                default_university="دانشگاه شهید رجایی",
                browser_headless=True,
            )
            meals = [
                PortalMeal(
                    week_start="2026-11-28",
                    weekday=0,
                    meal=Meal.LUNCH,
                    dining_hall_value="hall-1",
                    dining_hall_raw_label="حافظ - ۳",
                    dining_hall_label="حافظ",
                    food_value="meal-1",
                    food_raw_label="چلو خورشت قیمه سیب زمینی",
                    food_label="چلو خورشت قیمه سیب زمینی",
                    available=True,
                    reserved=False,
                    price_toman=35_000,
                )
            ]
            service = SimpleNamespace(load_meals_for_user=Mock(return_value=meals))
            controller = TelegramBot(settings, repository, service, api=api)
            controller._current_week_start = lambda: "2026-11-28"
            callback_message = SimpleNamespace(
                chat=SimpleNamespace(id=50, type="private"),
                message_id=15,
            )

            controller._handle_callback(
                SimpleNamespace(
                    id="callback-grid",
                    data="preferences:meals",
                    message=callback_message,
                    from_user=SimpleNamespace(id=123),
                )
            )

            service.load_meals_for_user.assert_called_once_with(
                123,
                "2026-11-28",
                refresh_halls=False,
            )
            edited_calls = api.edit_message_text.call_args_list
            self.assertEqual(len(edited_calls), 2)
            self.assertIn("fetching halls and meals", edited_calls[0].args[0].casefold())
            self.assertEqual(
                edited_calls[0].kwargs["reply_markup"].to_dict(),
                {"inline_keyboard": []},
            )
            grid_button_texts = [
                button.text
                for row in edited_calls[1].kwargs["reply_markup"].keyboard
                for button in row
            ]
            self.assertTrue(
                any("چلو خورشت قیمه سیب زمینی" in label for label in grid_button_texts)
            )
            grid_markup = edited_calls[1].kwargs["reply_markup"]
            self.assertTrue(all(len(row) == 3 for row in grid_markup.keyboard[:6]))
            self.assertEqual(grid_markup.keyboard[1][2].text, "— Unavailable")
            self.assertEqual(edited_calls[1].kwargs["message_id"], 15)
            self.assertEqual(edited_calls[1].kwargs["chat_id"], 50)
            self.assertEqual(len(edited_calls[1].kwargs["reply_markup"].keyboard[-1]), 3)
            self.assertTrue(
                all(
                    "hall-1" not in button.callback_data
                    and "meal-1" not in button.callback_data
                    for row in edited_calls[1].kwargs["reply_markup"].keyboard
                    for button in row
                    if button.callback_data
                )
            )
            api.send_message.assert_not_called()

    def test_meal_catalog_failure_replaces_progress_with_recoverable_error(self) -> None:
        with TemporaryDirectory() as temp_dir:
            repository = UserRepository(
                Path(temp_dir) / "users.sqlite3",
                Fernet.generate_key().decode("ascii"),
            )
            repository.ensure_user(123, "University")
            api = telebot.TeleBot("123456:ABCdefFakeTokenForTests")
            api.send_message = Mock()
            api.answer_callback_query = Mock()
            api.edit_message_text = Mock()
            settings = Settings(
                telegram_bot_token="123456:ABCdefFakeTokenForTests",
                credential_encryption_key=Fernet.generate_key().decode("ascii"),
                database_path=str(Path(temp_dir) / "unused.sqlite3"),
                samad_base_url="https://food.sru.ac.ir",
                default_university="دانشگاه شهید رجایی",
                browser_headless=True,
            )
            service = SimpleNamespace(
                load_meals_for_user=Mock(
                    side_effect=ReservationError("The portal is unavailable.")
                )
            )
            controller = TelegramBot(settings, repository, service, api=api)
            controller._current_week_start = lambda: "2026-11-28"
            menu_message = SimpleNamespace(
                chat=SimpleNamespace(id=50, type="private"),
                message_id=15,
            )

            controller._handle_callback(
                SimpleNamespace(
                    id="callback-grid",
                    data="preferences:meals",
                    message=menu_message,
                    from_user=SimpleNamespace(id=123),
                )
            )

            self.assertEqual(len(api.edit_message_text.call_args_list), 2)
            error_call = api.edit_message_text.call_args_list[1]
            self.assertIn("Could not load meals", error_call.args[0])
            self.assertIn("portal is unavailable", error_call.args[0])
            self.assertEqual(error_call.kwargs["message_id"], 15)
            self.assertTrue(error_call.kwargs["reply_markup"].keyboard)
            api.send_message.assert_not_called()

    def test_selecting_dish_and_hall_stages_reservation_without_raw_callback_values(self) -> None:
        with TemporaryDirectory() as temp_dir:
            repository = UserRepository(
                Path(temp_dir) / "users.sqlite3",
                Fernet.generate_key().decode("ascii"),
            )
            repository.ensure_user(123, "University")
            api = telebot.TeleBot("123456:ABCdefFakeTokenForTests")
            api.send_message = Mock()
            api.answer_callback_query = Mock()
            api.edit_message_text = Mock()
            settings = Settings(
                telegram_bot_token="123456:ABCdefFakeTokenForTests",
                credential_encryption_key=Fernet.generate_key().decode("ascii"),
                database_path=str(Path(temp_dir) / "unused.sqlite3"),
                samad_base_url="https://food.sru.ac.ir",
                default_university="دانشگاه شهید رجایی",
                browser_headless=True,
            )
            week_start = "2026-11-28"
            meals = [
                PortalMeal(
                    week_start=week_start,
                    weekday=0,
                    meal=Meal.LUNCH,
                    dining_hall_value="hall-1",
                    dining_hall_raw_label="حافظ - ۳",
                    dining_hall_label="حافظ",
                    food_value="meal-1",
                    food_raw_label="چلو خورشت قیمه سیب زمینی",
                    food_label="چلو خورشت قیمه سیب زمینی",
                    available=True,
                    reserved=False,
                    price_toman=35_000,
                ),
                PortalMeal(
                    week_start=week_start,
                    weekday=0,
                    meal=Meal.LUNCH,
                    dining_hall_value="hall-2",
                    dining_hall_raw_label="سلف مرکزی برادران",
                    dining_hall_label="سلف مرکزی برادران",
                    food_value="meal-2",
                    food_raw_label="چلو خورشت قیمه سیب زمینی",
                    food_label="چلو خورشت قیمه سیب زمینی",
                    available=True,
                    reserved=False,
                    price_toman=35_000,
                ),
            ]
            repository.replace_cached_halls(
                123,
                [
                    DiningHall("hall-1", "حافظ - ۳", "حافظ"),
                    DiningHall("hall-2", "سلف مرکزی برادران", "سلف مرکزی برادران"),
                ],
            )
            repository.set_remembered_hall(
                123,
                0,
                Meal.LUNCH,
                "سلف مرکزی برادران",
            )
            service = SimpleNamespace(load_meals_for_user=Mock(return_value=meals))
            controller = TelegramBot(settings, repository, service, api=api)
            controller._current_week_start = lambda: week_start
            menu_message = SimpleNamespace(
                chat=SimpleNamespace(id=50, type="private"),
                message_id=16,
            )
            user = SimpleNamespace(id=123)

            controller._handle_callback(
                SimpleNamespace(
                    id="callback-grid",
                    data="preferences:meals",
                    message=menu_message,
                    from_user=user,
                )
            )
            controller._handle_callback(
                SimpleNamespace(
                    id="callback-dishes",
                    data=f"grid:dishes:{week_start}:0:lunch",
                    message=menu_message,
                    from_user=user,
                )
            )
            dish_markup = api.edit_message_text.call_args.kwargs["reply_markup"]
            self.assertTrue(
                any(
                    "چلو خورشت قیمه سیب زمینی" in button.text
                    for row in dish_markup.keyboard
                    for button in row
                )
            )

            controller._handle_callback(
                SimpleNamespace(
                    id="callback-dish",
                    data=f"grid:dish:{week_start}:0:lunch:0",
                    message=menu_message,
                    from_user=user,
                )
            )
            hall_markup = api.edit_message_text.call_args.kwargs["reply_markup"]
            hall_callbacks = [
                button.callback_data
                for row in hall_markup.keyboard
                for button in row
            ]
            self.assertEqual(
                [value for value in hall_callbacks if value.startswith("grid:hall:")],
                [
                    f"grid:hall:{week_start}:0:lunch:0:0",
                    f"grid:hall:{week_start}:0:lunch:0:1",
                ],
            )
            self.assertNotIn("hall-1", " ".join(hall_callbacks))
            self.assertNotIn("meal-1", " ".join(hall_callbacks))

            controller._handle_callback(
                SimpleNamespace(
                    id="callback-hall",
                    data=f"grid:hall:{week_start}:0:lunch:0:0",
                    message=menu_message,
                    from_user=user,
                )
            )

            self.assertEqual(
                repository.get_pending_meal_changes(123),
                [
                    PendingMealChange(
                        week_start=week_start,
                        weekday=0,
                        meal=Meal.LUNCH,
                        action=MealAction.RESERVE,
                        dining_hall_value="hall-2",
                        dining_hall_raw_label="سلف مرکزی برادران",
                        dining_hall_label="سلف مرکزی برادران",
                        food_value="meal-2",
                        food_raw_label="چلو خورشت قیمه سیب زمینی",
                        food_label="چلو خورشت قیمه سیب زمینی",
                        price_toman=35_000,
                    )
                ],
            )
            self.assertEqual(
                repository.get_remembered_hall(123, 0, Meal.LUNCH),
                "سلف مرکزی برادران",
            )

    def test_tapping_reserved_meal_stages_unreservation_and_undo_removes_it(self) -> None:
        with TemporaryDirectory() as temp_dir:
            repository = UserRepository(
                Path(temp_dir) / "users.sqlite3",
                Fernet.generate_key().decode("ascii"),
            )
            repository.ensure_user(123, "University")
            api = telebot.TeleBot("123456:ABCdefFakeTokenForTests")
            api.send_message = Mock()
            api.answer_callback_query = Mock()
            api.edit_message_text = Mock()
            settings = Settings(
                telegram_bot_token="123456:ABCdefFakeTokenForTests",
                credential_encryption_key=Fernet.generate_key().decode("ascii"),
                database_path=str(Path(temp_dir) / "unused.sqlite3"),
                samad_base_url="https://food.sru.ac.ir",
                default_university="دانشگاه شهید رجایی",
                browser_headless=True,
            )
            week_start = "2026-11-28"
            reserved = PortalMeal(
                week_start=week_start,
                weekday=0,
                meal=Meal.DINNER,
                dining_hall_value="hall-1",
                dining_hall_raw_label="حافظ - ۳",
                dining_hall_label="حافظ",
                food_value="meal-1",
                food_raw_label="خوراک سالاد الویه",
                food_label="خوراک سالاد الویه",
                available=True,
                reserved=True,
            )
            service = SimpleNamespace(load_meals_for_user=Mock(return_value=[reserved]))
            controller = TelegramBot(settings, repository, service, api=api)
            controller._current_week_start = lambda: week_start
            menu_message = SimpleNamespace(
                chat=SimpleNamespace(id=50, type="private"),
                message_id=17,
            )
            user = SimpleNamespace(id=123)

            controller._handle_callback(
                SimpleNamespace(
                    id="callback-grid",
                    data="preferences:meals",
                    message=menu_message,
                    from_user=user,
                )
            )
            controller._handle_callback(
                SimpleNamespace(
                    id="callback-unreserve",
                    data=f"grid:unreserve:{week_start}:0:dinner",
                    message=menu_message,
                    from_user=user,
                )
            )
            self.assertEqual(
                repository.get_pending_meal_changes(123)[0].action,
                MealAction.UNRESERVE,
            )

            controller._handle_callback(
                SimpleNamespace(
                    id="callback-undo",
                    data=f"grid:undo:{week_start}:0:dinner",
                    message=menu_message,
                    from_user=user,
                )
            )

            self.assertEqual(repository.get_pending_meal_changes(123), [])

    def test_cancel_changes_clears_staging_without_calling_reservation_service(self) -> None:
        with TemporaryDirectory() as temp_dir:
            repository = UserRepository(
                Path(temp_dir) / "users.sqlite3",
                Fernet.generate_key().decode("ascii"),
            )
            repository.ensure_user(123, "University")
            week_start = "2026-11-28"
            repository.set_pending_meal_change(
                123,
                PendingMealChange(
                    week_start=week_start,
                    weekday=0,
                    meal=Meal.LUNCH,
                    action=MealAction.RESERVE,
                    dining_hall_value="hall-1",
                    dining_hall_raw_label="حافظ - ۳",
                    dining_hall_label="حافظ",
                    food_value="meal-1",
                    food_raw_label="چلو خورشت قیمه سیب زمینی",
                    food_label="چلو خورشت قیمه سیب زمینی",
                    price_toman=35_000,
                ),
            )
            api = telebot.TeleBot("123456:ABCdefFakeTokenForTests")
            api.send_message = Mock()
            api.answer_callback_query = Mock()
            api.edit_message_text = Mock()
            settings = Settings(
                telegram_bot_token="123456:ABCdefFakeTokenForTests",
                credential_encryption_key=Fernet.generate_key().decode("ascii"),
                database_path=str(Path(temp_dir) / "unused.sqlite3"),
                samad_base_url="https://food.sru.ac.ir",
                default_university="دانشگاه شهید رجایی",
                browser_headless=True,
            )
            service = SimpleNamespace(
                apply_pending_meal_changes_for_user=Mock()
            )
            controller = TelegramBot(settings, repository, service, api=api)
            controller._current_week_start = lambda: week_start
            controller._meal_grids[123] = {week_start: []}
            menu_message = SimpleNamespace(
                chat=SimpleNamespace(id=50, type="private"),
                message_id=19,
            )

            controller._handle_callback(
                SimpleNamespace(
                    id="callback-cancel",
                    data="grid:cancel",
                    message=menu_message,
                    from_user=SimpleNamespace(id=123),
                )
            )

            self.assertEqual(repository.get_pending_meal_changes(123), [])
            service.apply_pending_meal_changes_for_user.assert_not_called()
            self.assertIn(
                "Pending changes cancelled",
                api.edit_message_text.call_args.args[0],
            )

    def test_cached_meal_entry_and_manual_hall_refresh_show_distinct_progress(self) -> None:
        with TemporaryDirectory() as temp_dir:
            repository = UserRepository(
                Path(temp_dir) / "users.sqlite3",
                Fernet.generate_key().decode("ascii"),
            )
            repository.ensure_user(123, "University")
            repository.replace_cached_halls(
                123,
                [DiningHall("hall-1", "Hall 1", "Hall 1")],
            )
            api = telebot.TeleBot("123456:ABCdefFakeTokenForTests")
            api.send_message = Mock()
            api.answer_callback_query = Mock()
            api.edit_message_text = Mock()
            settings = Settings(
                telegram_bot_token="123456:ABCdefFakeTokenForTests",
                credential_encryption_key=Fernet.generate_key().decode("ascii"),
                database_path=str(Path(temp_dir) / "unused.sqlite3"),
                samad_base_url="https://food.sru.ac.ir",
                default_university="دانشگاه شهید رجایی",
                browser_headless=True,
            )
            week_start = "2026-11-28"
            service = SimpleNamespace(load_meals_for_user=Mock(return_value=[]))
            controller = TelegramBot(settings, repository, service, api=api)
            controller._current_week_start = lambda: week_start
            menu_message = SimpleNamespace(
                chat=SimpleNamespace(id=50, type="private"),
                message_id=18,
            )
            user = SimpleNamespace(id=123)

            controller._handle_callback(
                SimpleNamespace(
                    id="callback-grid",
                    data="preferences:meals",
                    message=menu_message,
                    from_user=user,
                )
            )
            controller._handle_callback(
                SimpleNamespace(
                    id="callback-refresh",
                    data=f"grid:refresh-halls:{week_start}",
                    message=menu_message,
                    from_user=user,
                )
            )

            self.assertEqual(
                [
                    call.kwargs["refresh_halls"]
                    for call in service.load_meals_for_user.call_args_list
                ],
                [False, True],
            )
            progress_texts = [
                call.args[0]
                for call in api.edit_message_text.call_args_list
                if call.args[0].startswith("⏳")
            ]
            self.assertEqual(
                progress_texts,
                ["⏳ Fetching meals...", "⏳ Fetching halls and meals..."],
            )
            progress_markups = [
                call.kwargs["reply_markup"].to_dict()
                for call in api.edit_message_text.call_args_list
                if call.args[0].startswith("⏳")
            ]
            self.assertEqual(
                progress_markups,
                [{"inline_keyboard": []}, {"inline_keyboard": []}],
            )

    def test_reserve_button_shows_progress_then_batch_result_on_same_message(self) -> None:
        with TemporaryDirectory() as temp_dir:
            repository = UserRepository(
                Path(temp_dir) / "users.sqlite3",
                Fernet.generate_key().decode("ascii"),
            )
            repository.ensure_user(123, "University")
            week_start = "2026-11-28"
            pending = PendingMealChange(
                week_start=week_start,
                weekday=0,
                meal=Meal.LUNCH,
                action=MealAction.RESERVE,
                dining_hall_value="hall-1",
                dining_hall_raw_label="Hall 1",
                dining_hall_label="Hall 1",
                food_value="meal-1",
                food_raw_label="Soup",
                food_label="Soup",
                price_toman=35_000,
            )
            repository.set_pending_meal_change(123, pending)
            api = telebot.TeleBot("123456:ABCdefFakeTokenForTests")
            api.send_message = Mock()
            api.answer_callback_query = Mock()
            api.edit_message_text = Mock()
            settings = Settings(
                telegram_bot_token="123456:ABCdefFakeTokenForTests",
                credential_encryption_key=Fernet.generate_key().decode("ascii"),
                database_path=str(Path(temp_dir) / "unused.sqlite3"),
                samad_base_url="https://food.sru.ac.ir",
                default_university="دانشگاه شهید رجایی",
                browser_headless=True,
            )
            reserved = PortalMeal(
                week_start=week_start,
                weekday=0,
                meal=Meal.LUNCH,
                dining_hall_value="hall-1",
                dining_hall_raw_label="Hall 1",
                dining_hall_label="Hall 1",
                food_value="meal-1",
                food_raw_label="Soup",
                food_label="Soup",
                available=True,
                reserved=True,
            )

            def apply_batch(user_id: int) -> str:
                self.assertEqual(user_id, 123)
                repository.clear_pending_meal_changes(user_id)
                return "Batch finished: one reservation confirmed."

            service = SimpleNamespace(
                apply_pending_meal_changes_for_user=Mock(side_effect=apply_batch),
                load_meals_for_user=Mock(return_value=[reserved]),
            )
            controller = TelegramBot(settings, repository, service, api=api)
            controller._current_week_start = lambda: week_start
            controller._meal_grids[123] = {week_start: []}
            menu_message = SimpleNamespace(
                chat=SimpleNamespace(id=50, type="private"),
                message_id=19,
            )

            controller._handle_callback(
                SimpleNamespace(
                    id="callback-reserve",
                    data="grid:reserve",
                    message=menu_message,
                    from_user=SimpleNamespace(id=123),
                )
            )

            edited_calls = api.edit_message_text.call_args_list
            self.assertIn("applying 1 staged changes", edited_calls[0].args[0])
            self.assertEqual(
                edited_calls[0].kwargs["reply_markup"].to_dict(),
                {"inline_keyboard": []},
            )
            self.assertIn("Batch finished", edited_calls[-1].args[0])
            self.assertEqual(edited_calls[-1].kwargs["message_id"], 19)
            self.assertEqual(len(edited_calls[-1].kwargs["reply_markup"].keyboard[-1]), 3)
            self.assertEqual(repository.get_pending_meal_changes(123), [])
            api.send_message.assert_not_called()

    def test_manual_run_reports_insufficient_balance_in_persian(self) -> None:
        with TemporaryDirectory() as temp_dir:
            repository = UserRepository(
                Path(temp_dir) / "users.sqlite3",
                Fernet.generate_key().decode("ascii"),
            )
            api = telebot.TeleBot("123456:ABCdefFakeTokenForTests")
            api.send_message = Mock()
            settings = Settings(
                telegram_bot_token="123456:ABCdefFakeTokenForTests",
                credential_encryption_key=Fernet.generate_key().decode("ascii"),
                database_path=str(Path(temp_dir) / "unused.sqlite3"),
                samad_base_url="https://food.sru.ac.ir",
                default_university="دانشگاه شهید رجایی",
                browser_headless=True,
            )
            service = SimpleNamespace(
                run_for_user=Mock(
                    side_effect=InsufficientBalanceError(60_000, 50_000)
                ),
                check_balance_for_user=Mock(),
            )
            controller = TelegramBot(settings, repository, service, api=api)
            message = SimpleNamespace(
                chat=SimpleNamespace(id=50, type="private"),
                from_user=SimpleNamespace(id=123),
            )

            controller._handle_run(message)

            sent_text = api.send_message.call_args.args[1]
            self.assertIn("اعتبار شما کم است", sent_text)
            self.assertIn("60,000", sent_text)
            self.assertIn("50,000", sent_text)

    def test_parses_english_meal_preference_with_multiword_place(self) -> None:
        preference = parse_meal_preference_command(
            "/setmeal saturday lunch Central Brothers Self"
        )

        self.assertEqual(preference, MealPreference(0, Meal.LUNCH, "Central Brothers Self"))

    def test_parses_persian_weekday_and_meal(self) -> None:
        preference = parse_meal_preference_command("/setmeal شنبه ناهار سلف مرکزی برادران")

        self.assertEqual(preference, MealPreference(0, Meal.LUNCH, "سلف مرکزی برادران"))

    def test_parses_multiword_persian_weekday_and_preserves_dining_hall_name(self) -> None:
        preference = parse_meal_preference_command(
            "/setmeal سه شنبه ناهار سلف مرکزی برادران"
        )

        self.assertEqual(preference, MealPreference(3, Meal.LUNCH, "سلف مرکزی برادران"))

    def test_parses_multiword_persian_weekday_for_clear_meal(self) -> None:
        self.assertEqual(
            parse_clear_meal_command("/clearmeal سه شنبه شام"),
            (3, Meal.DINNER),
        )

    def test_rejects_unknown_day_or_missing_place(self) -> None:
        with self.assertRaisesRegex(ValueError, "weekday"):
            parse_meal_preference_command("/setmeal someday lunch Hall")
        with self.assertRaisesRegex(ValueError, "usage"):
            parse_meal_preference_command("/setmeal saturday lunch")

    def test_parses_clear_meal_command(self) -> None:
        self.assertEqual(
            parse_clear_meal_command("/clearmeal friday dinner"),
            (6, Meal.DINNER),
        )

    def test_password_is_saved_and_incoming_message_deleted(self) -> None:
        with TemporaryDirectory() as temp_dir:
            repository = UserRepository(
                Path(temp_dir) / "users.sqlite3",
                Fernet.generate_key().decode("ascii"),
            )
            api = telebot.TeleBot("123456:ABCdefFakeTokenForTests")
            api.send_message = Mock()
            api.delete_message = Mock()
            settings = Settings(
                telegram_bot_token="123456:ABCdefFakeTokenForTests",
                credential_encryption_key=Fernet.generate_key().decode("ascii"),
                database_path=str(Path(temp_dir) / "unused.sqlite3"),
                samad_base_url="https://food.sru.ac.ir",
                default_university="دانشگاه شهید رجایی",
                browser_headless=True,
            )
            controller = TelegramBot(settings, repository, reservation_service=None, api=api)
            private_chat = SimpleNamespace(id=50, type="private")
            user = SimpleNamespace(id=123)

            controller._handle_credentials(
                SimpleNamespace(chat=private_chat, from_user=user)
            )
            controller._handle_pending_text(
                SimpleNamespace(
                    chat=private_chat,
                    from_user=user,
                    text="student-id",
                    message_id=1,
                )
            )
            password_message = SimpleNamespace(
                chat=private_chat,
                from_user=user,
                text="sensitive-password",
                message_id=2,
            )
            controller._handle_pending_text(password_message)

            self.assertEqual(
                repository.get_credentials(123).password,
                "sensitive-password",
            )
            api.delete_message.assert_called_once_with(50, 2)
            self.assertIn(
                "menu:credentials",
                {
                    button.callback_data
                    for row in api.send_message.call_args.kwargs["reply_markup"].keyboard
                    for button in row
                },
            )

    def test_credentials_menu_flow_can_cancel_from_the_password_prompt(self) -> None:
        with TemporaryDirectory() as temp_dir:
            repository = UserRepository(
                Path(temp_dir) / "users.sqlite3",
                Fernet.generate_key().decode("ascii"),
            )
            api = telebot.TeleBot("123456:ABCdefFakeTokenForTests")
            api.send_message = Mock()
            api.answer_callback_query = Mock()
            api.edit_message_text = Mock()
            settings = Settings(
                telegram_bot_token="123456:ABCdefFakeTokenForTests",
                credential_encryption_key=Fernet.generate_key().decode("ascii"),
                database_path=str(Path(temp_dir) / "unused.sqlite3"),
                samad_base_url="https://food.sru.ac.ir",
                default_university="دانشگاه شهید رجایی",
                browser_headless=True,
            )
            controller = TelegramBot(settings, repository, None, api=api)
            chat = SimpleNamespace(id=50, type="private")
            user = SimpleNamespace(id=123)

            controller._handle_callback(
                SimpleNamespace(
                    id="callback-4",
                    data="menu:credentials",
                    message=SimpleNamespace(chat=chat, message_id=10),
                    from_user=user,
                )
            )
            controller._handle_pending_text(
                SimpleNamespace(chat=chat, from_user=user, text="student-id")
            )

            prompt_markup = api.send_message.call_args.kwargs["reply_markup"]
            self.assertEqual(
                prompt_markup.keyboard[0][0].callback_data,
                "setup:cancel",
            )
            controller._handle_callback(
                SimpleNamespace(
                    id="callback-5",
                    data="setup:cancel",
                    message=SimpleNamespace(chat=chat, message_id=10),
                    from_user=user,
                )
            )

            self.assertIsNone(controller._get_state(123))
            self.assertIsNone(repository.get_credentials(123))
            self.assertIn(
                "Setup cancelled",
                api.edit_message_text.call_args.args[0],
            )

    def test_credentials_cannot_be_submitted_from_group_chats(self) -> None:
        with TemporaryDirectory() as temp_dir:
            repository = UserRepository(
                Path(temp_dir) / "users.sqlite3",
                Fernet.generate_key().decode("ascii"),
            )
            api = telebot.TeleBot("123456:ABCdefFakeTokenForTests")
            api.send_message = Mock()
            api.delete_message = Mock()
            settings = Settings(
                telegram_bot_token="123456:ABCdefFakeTokenForTests",
                credential_encryption_key=Fernet.generate_key().decode("ascii"),
                database_path=str(Path(temp_dir) / "unused.sqlite3"),
                samad_base_url="https://food.sru.ac.ir",
                default_university="دانشگاه شهید رجایی",
                browser_headless=True,
            )
            controller = TelegramBot(settings, repository, reservation_service=None, api=api)
            group_chat = SimpleNamespace(id=-50, type="group")
            user = SimpleNamespace(id=123)

            controller._handle_credentials(
                SimpleNamespace(chat=group_chat, from_user=user)
            )

            self.assertIsNone(repository.get_credentials(123))
            self.assertNotIn(123, controller._states)
            api.send_message.assert_called_once()

    def test_password_sent_in_group_is_not_stored(self) -> None:
        with TemporaryDirectory() as temp_dir:
            repository = UserRepository(
                Path(temp_dir) / "users.sqlite3",
                Fernet.generate_key().decode("ascii"),
            )
            api = telebot.TeleBot("123456:ABCdefFakeTokenForTests")
            api.send_message = Mock()
            api.delete_message = Mock()
            settings = Settings(
                telegram_bot_token="123456:ABCdefFakeTokenForTests",
                credential_encryption_key=Fernet.generate_key().decode("ascii"),
                database_path=str(Path(temp_dir) / "unused.sqlite3"),
                samad_base_url="https://food.sru.ac.ir",
                default_university="دانشگاه شهید رجایی",
                browser_headless=True,
            )
            controller = TelegramBot(settings, repository, reservation_service=None, api=api)
            private_chat = SimpleNamespace(id=50, type="private")
            group_chat = SimpleNamespace(id=-50, type="group")
            user = SimpleNamespace(id=123)
            controller._handle_credentials(
                SimpleNamespace(chat=private_chat, from_user=user)
            )
            controller._handle_pending_text(
                SimpleNamespace(chat=private_chat, from_user=user, text="student-id")
            )

            group_password = SimpleNamespace(
                chat=group_chat,
                from_user=user,
                text="sensitive-password",
                message_id=3,
            )
            controller._handle_pending_text(group_password)

            self.assertIsNone(repository.get_credentials(123))
            api.delete_message.assert_called_once_with(-50, 3)

    def test_setmeal_handler_keeps_distinct_meal_place_choices(self) -> None:
        with TemporaryDirectory() as temp_dir:
            repository = UserRepository(
                Path(temp_dir) / "users.sqlite3",
                Fernet.generate_key().decode("ascii"),
            )
            api = telebot.TeleBot("123456:ABCdefFakeTokenForTests")
            api.send_message = Mock()
            settings = Settings(
                telegram_bot_token="123456:ABCdefFakeTokenForTests",
                credential_encryption_key=Fernet.generate_key().decode("ascii"),
                database_path=str(Path(temp_dir) / "unused.sqlite3"),
                samad_base_url="https://food.sru.ac.ir",
                default_university="دانشگاه شهید رجایی",
                browser_headless=True,
            )
            controller = TelegramBot(settings, repository, reservation_service=None, api=api)
            private_chat = SimpleNamespace(id=50, type="private")
            user = SimpleNamespace(id=123)

            controller._handle_set_meal(
                SimpleNamespace(
                    chat=private_chat,
                    from_user=user,
                    text="/setmeal saturday lunch سلف مرکزی برادران",
                )
            )
            controller._handle_set_meal(
                SimpleNamespace(
                    chat=private_chat,
                    from_user=user,
                    text="/setmeal saturday dinner حافظ",
                )
            )

            self.assertEqual(
                repository.get_preferences(123),
                [
                    MealPreference(0, Meal.DINNER, "حافظ"),
                    MealPreference(0, Meal.LUNCH, "سلف مرکزی برادران"),
                ],
            )

    def test_verbose_command_requests_pin_then_enables_debug_logging(self) -> None:
        with TemporaryDirectory() as temp_dir:
            repository = UserRepository(
                Path(temp_dir) / "users.sqlite3",
                Fernet.generate_key().decode("ascii"),
            )
            api = telebot.TeleBot("123456:ABCdefFakeTokenForTests")
            api.send_message = Mock()
            api.delete_message = Mock()
            settings = Settings(
                telegram_bot_token="123456:ABCdefFakeTokenForTests",
                credential_encryption_key=Fernet.generate_key().decode("ascii"),
                database_path=str(Path(temp_dir) / "unused.sqlite3"),
                samad_base_url="https://food.sru.ac.ir",
                default_university="دانشگاه شهید رجایی",
                browser_headless=True,
                verbose_pin="0427",
            )
            controller = TelegramBot(settings, repository, reservation_service=None, api=api)
            private_chat = SimpleNamespace(id=50, type="private")
            user = SimpleNamespace(id=123)
            command = SimpleNamespace(chat=private_chat, from_user=user)

            controller._handle_verbose(command)

            self.assertEqual(controller._get_state(123), "verbose_pin")
            self.assertIn("PIN", api.send_message.call_args.args[1])

            controller._handle_pending_text(
                SimpleNamespace(
                    chat=private_chat,
                    from_user=user,
                    text="0427",
                    message_id=9,
                )
            )

            self.assertEqual(logging.getLogger("samad_reserver").level, logging.DEBUG)
            self.assertIsNone(controller._get_state(123))
            api.delete_message.assert_called_once_with(50, 9)
            self.assertNotIn("0427", api.send_message.call_args.args[1])

            controller._handle_verbose(command)
            controller._handle_pending_text(
                SimpleNamespace(
                    chat=private_chat,
                    from_user=user,
                    text="0427",
                    message_id=11,
                )
            )

            self.assertNotEqual(
                logging.getLogger("samad_reserver").level,
                logging.DEBUG,
            )
            self.assertEqual(api.delete_message.call_count, 2)
            controller._set_verbose_logging(False)

    def test_verbose_command_rejects_wrong_pin_without_enabling_debug(self) -> None:
        with TemporaryDirectory() as temp_dir:
            repository = UserRepository(
                Path(temp_dir) / "users.sqlite3",
                Fernet.generate_key().decode("ascii"),
            )
            api = telebot.TeleBot("123456:ABCdefFakeTokenForTests")
            api.send_message = Mock()
            api.delete_message = Mock()
            settings = Settings(
                telegram_bot_token="123456:ABCdefFakeTokenForTests",
                credential_encryption_key=Fernet.generate_key().decode("ascii"),
                database_path=str(Path(temp_dir) / "unused.sqlite3"),
                samad_base_url="https://food.sru.ac.ir",
                default_university="دانشگاه شهید رجایی",
                browser_headless=True,
                verbose_pin="0427",
            )
            controller = TelegramBot(settings, repository, reservation_service=None, api=api)
            private_chat = SimpleNamespace(id=50, type="private")
            user = SimpleNamespace(id=123)

            controller._handle_verbose(
                SimpleNamespace(chat=private_chat, from_user=user)
            )
            controller._handle_pending_text(
                SimpleNamespace(
                    chat=private_chat,
                    from_user=user,
                    text="9999",
                    message_id=10,
                )
            )

            self.assertNotEqual(logging.getLogger("samad_reserver").level, logging.DEBUG)
            self.assertEqual(controller._get_state(123), "verbose_pin")
            api.delete_message.assert_called_once_with(50, 10)
            self.assertNotIn("9999", api.send_message.call_args.args[1])

    def test_verbose_command_is_disabled_when_pin_is_not_configured(self) -> None:
        with TemporaryDirectory() as temp_dir:
            repository = UserRepository(
                Path(temp_dir) / "users.sqlite3",
                Fernet.generate_key().decode("ascii"),
            )
            api = telebot.TeleBot("123456:ABCdefFakeTokenForTests")
            api.send_message = Mock()
            settings = Settings(
                telegram_bot_token="123456:ABCdefFakeTokenForTests",
                credential_encryption_key=Fernet.generate_key().decode("ascii"),
                database_path=str(Path(temp_dir) / "unused.sqlite3"),
                samad_base_url="https://food.sru.ac.ir",
                default_university="دانشگاه شهید رجایی",
                browser_headless=True,
            )
            controller = TelegramBot(settings, repository, reservation_service=None, api=api)

            controller._handle_verbose(
                SimpleNamespace(
                    chat=SimpleNamespace(id=50, type="private"),
                    from_user=SimpleNamespace(id=123),
                )
            )

            self.assertIsNone(controller._get_state(123))
            self.assertIn("not configured", api.send_message.call_args.args[1])

    def test_verbose_pin_locks_after_five_incorrect_attempts(self) -> None:
        with TemporaryDirectory() as temp_dir:
            repository = UserRepository(
                Path(temp_dir) / "users.sqlite3",
                Fernet.generate_key().decode("ascii"),
            )
            api = telebot.TeleBot("123456:ABCdefFakeTokenForTests")
            api.send_message = Mock()
            api.delete_message = Mock()
            settings = Settings(
                telegram_bot_token="123456:ABCdefFakeTokenForTests",
                credential_encryption_key=Fernet.generate_key().decode("ascii"),
                database_path=str(Path(temp_dir) / "unused.sqlite3"),
                samad_base_url="https://food.sru.ac.ir",
                default_university="دانشگاه شهید رجایی",
                browser_headless=True,
                verbose_pin="0427",
            )
            controller = TelegramBot(settings, repository, reservation_service=None, api=api)
            private_chat = SimpleNamespace(id=50, type="private")
            user = SimpleNamespace(id=123)

            controller._handle_verbose(
                SimpleNamespace(chat=private_chat, from_user=user)
            )
            for attempt in range(5):
                controller._handle_pending_text(
                    SimpleNamespace(
                        chat=private_chat,
                        from_user=user,
                        text="9999",
                        message_id=20 + attempt,
                    )
                )

            self.assertIsNone(controller._get_state(123))
            self.assertIn(123, controller._verbose_pin_locked_users)
            self.assertIn("locked", api.send_message.call_args.args[1].lower())
            self.assertEqual(api.delete_message.call_count, 5)

    def test_start_polling_advertises_only_entry_commands(self) -> None:
        with TemporaryDirectory() as temp_dir:
            repository = UserRepository(
                Path(temp_dir) / "users.sqlite3",
                Fernet.generate_key().decode("ascii"),
            )
            api = telebot.TeleBot("123456:ABCdefFakeTokenForTests")
            api.set_my_commands = Mock()
            api.infinity_polling = Mock()
            settings = Settings(
                telegram_bot_token="123456:ABCdefFakeTokenForTests",
                credential_encryption_key=Fernet.generate_key().decode("ascii"),
                database_path=str(Path(temp_dir) / "unused.sqlite3"),
                samad_base_url="https://food.sru.ac.ir",
                default_university="دانشگاه شهید رجایی",
                browser_headless=True,
            )
            controller = TelegramBot(settings, repository, reservation_service=None, api=api)

            controller.start_polling()

            commands = api.set_my_commands.call_args.args[0]
            self.assertEqual(
                [command.command for command in commands],
                ["start", "help"],
            )


if __name__ == "__main__":
    unittest.main()
