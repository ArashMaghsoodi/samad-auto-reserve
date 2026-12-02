from contextlib import closing
import sqlite3
import tempfile
import unittest
from pathlib import Path

from cryptography.fernet import Fernet

from samad_reserver.domain import (
    DiningHall,
    Meal,
    MealAction,
    MealPreference,
    PendingMealChange,
    PortalMeal,
)
from samad_reserver.storage import CredentialDecryptionError, UserRepository


class UserRepositoryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temp_dir.name) / "users.sqlite3"
        self.repository = UserRepository(
            self.database_path,
            Fernet.generate_key().decode("ascii"),
        )

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_credentials_round_trip_without_plaintext_in_database(self) -> None:
        self.repository.save_credentials(123, "student-id", "samad-password", "University")

        credentials = self.repository.get_credentials(123)
        with closing(sqlite3.connect(self.database_path)) as connection:
            stored_value = connection.execute(
                "SELECT password_ciphertext FROM users WHERE telegram_user_id = ?",
                (123,),
            ).fetchone()[0]

        self.assertEqual(credentials.username, "student-id")
        self.assertEqual(credentials.password, "samad-password")
        self.assertNotIn(b"samad-password", stored_value)

    def test_preferences_are_scoped_to_user_and_replace_atomically(self) -> None:
        self.repository.save_credentials(123, "one", "password-one", "University")
        self.repository.save_credentials(456, "two", "password-two", "University")
        initial = [MealPreference(0, Meal.LUNCH, "Central Brothers")]
        self.repository.replace_preferences(123, initial)

        with self.assertRaisesRegex(ValueError, "duplicate weekday and meal"):
            self.repository.replace_preferences(
                123,
                [
                    MealPreference(1, Meal.DINNER, "Hafez"),
                    MealPreference(1, Meal.DINNER, "Central Brothers"),
                ],
            )

        self.assertEqual(self.repository.get_preferences(123), initial)
        self.assertEqual(self.repository.get_preferences(456), [])

    def test_remembered_hall_survives_deactivating_a_preference(self) -> None:
        self.repository.ensure_user(123, "University")
        self.repository.replace_preferences(
            123,
            [MealPreference(0, Meal.LUNCH, "Central Brothers")],
        )

        self.repository.replace_preferences(123, [])

        self.assertEqual(self.repository.get_preferences(123), [])
        self.assertEqual(
            self.repository.get_remembered_hall(123, 0, Meal.LUNCH),
            "Central Brothers",
        )

    def test_remembered_halls_are_scoped_by_user_day_and_meal(self) -> None:
        self.repository.ensure_user(123, "University")
        self.repository.ensure_user(456, "University")
        self.repository.set_remembered_hall(123, 0, Meal.LUNCH, "Central Brothers")
        self.repository.set_remembered_hall(123, 0, Meal.DINNER, "Hafez")
        self.repository.set_remembered_hall(456, 0, Meal.LUNCH, "Central Sisters")

        self.assertEqual(
            self.repository.get_remembered_hall(123, 0, Meal.LUNCH),
            "Central Brothers",
        )
        self.assertEqual(
            self.repository.get_remembered_hall(123, 0, Meal.DINNER),
            "Hafez",
        )
        self.assertEqual(
            self.repository.get_remembered_hall(456, 0, Meal.LUNCH),
            "Central Sisters",
        )
        self.assertIsNone(self.repository.get_remembered_hall(456, 0, Meal.DINNER))

    def test_remembered_halls_cascade_when_user_is_removed(self) -> None:
        self.repository.ensure_user(123, "University")
        self.repository.set_remembered_hall(123, 0, Meal.LUNCH, "Central Brothers")

        self.repository.remove_user(123)

        self.assertIsNone(self.repository.get_remembered_hall(123, 0, Meal.LUNCH))

    def test_existing_active_preferences_seed_remembered_halls(self) -> None:
        preference = MealPreference(2, Meal.DINNER, "Hafez")
        self.repository.ensure_user(123, "University")
        self.repository.replace_preferences(123, [preference])
        with closing(sqlite3.connect(self.database_path)) as connection:
            connection.execute("DROP TABLE remembered_halls")
            connection.execute("DROP TABLE cached_dining_halls")
            connection.execute("DROP TABLE pending_meal_changes")
            connection.commit()

        upgraded_repository = UserRepository(
            self.database_path,
            Fernet.generate_key().decode("ascii"),
        )

        self.assertEqual(upgraded_repository.get_preferences(123), [preference])
        self.assertEqual(
            upgraded_repository.get_remembered_hall(123, 2, Meal.DINNER),
            "Hafez",
        )
        self.assertFalse(upgraded_repository.has_cached_halls(123))
        self.assertEqual(upgraded_repository.get_pending_meal_changes(123), [])

    def test_cached_halls_persist_and_are_scoped_by_user(self) -> None:
        self.repository.ensure_user(123, "University")
        self.repository.ensure_user(456, "University")
        halls = [
            DiningHall("hall-1", "سلف مرکزی برادران - 1", "سلف مرکزی برادران"),
            DiningHall("hall-2", "حافظ - ۳", "حافظ"),
        ]

        self.repository.replace_cached_halls(123, halls)
        upgraded_repository = UserRepository(
            self.database_path,
            Fernet.generate_key().decode("ascii"),
        )

        self.assertEqual(upgraded_repository.get_cached_halls(123), halls)
        self.assertTrue(upgraded_repository.has_cached_halls(123))
        self.assertFalse(upgraded_repository.has_cached_halls(456))

    def test_pending_meal_changes_persist_and_can_be_removed_individually(self) -> None:
        self.repository.ensure_user(123, "University")
        self.repository.ensure_user(456, "University")
        change = PendingMealChange(
            week_start="2026-11-28",
            weekday=0,
            meal=Meal.LUNCH,
            action=MealAction.RESERVE,
            dining_hall_value="hall-2",
            dining_hall_raw_label="حافظ - ۳",
            dining_hall_label="حافظ",
            food_value="food-17",
            food_raw_label="نوع 1 پرهزینه | خوراک سالاد الویه |",
            food_label="خوراک سالاد الویه",
            price_toman=35_000,
        )
        self.repository.set_pending_meal_change(123, change)
        second_change = PendingMealChange(
            week_start="2026-11-28",
            weekday=1,
            meal=Meal.DINNER,
            action=MealAction.UNRESERVE,
            dining_hall_value="hall-1",
            dining_hall_raw_label="سلف مرکزی برادران - 1",
            dining_hall_label="سلف مرکزی برادران",
            food_value="food-21",
            food_raw_label="چلو خورشت قیمه سیب زمینی",
            food_label="چلو خورشت قیمه سیب زمینی",
        )
        self.repository.set_pending_meal_change(123, second_change)

        upgraded_repository = UserRepository(
            self.database_path,
            Fernet.generate_key().decode("ascii"),
        )
        self.assertEqual(
            upgraded_repository.get_pending_meal_changes(123),
            [change, second_change],
        )
        self.assertEqual(upgraded_repository.get_pending_meal_changes(456), [])
        replacement = PendingMealChange(
            week_start="2026-11-28",
            weekday=0,
            meal=Meal.LUNCH,
            action=MealAction.RESERVE,
            dining_hall_value="hall-1",
            dining_hall_raw_label="سلف مرکزی برادران - 1",
            dining_hall_label="سلف مرکزی برادران",
            food_value="food-18",
            food_raw_label="چلو خورشت قیمه سیب زمینی",
            food_label="چلو خورشت قیمه سیب زمینی",
            price_toman=40_000,
        )
        upgraded_repository.set_pending_meal_change(123, replacement)
        self.assertFalse(
            upgraded_repository.remove_pending_meal_change(123, change)
        )
        self.assertEqual(
            upgraded_repository.get_pending_meal_changes(123)[0],
            replacement,
        )
        self.assertTrue(
            upgraded_repository.remove_pending_meal_change(
                123,
                replacement,
            )
        )
        self.assertEqual(
            len(upgraded_repository.get_pending_meal_changes(123)),
            1,
        )

    def test_portal_meals_and_pending_changes_require_valid_bookable_week_slots(self) -> None:
        with self.assertRaisesRegex(ValueError, "Saturday"):
            PortalMeal(
                week_start="2026-11-27",
                weekday=0,
                meal=Meal.LUNCH,
                dining_hall_value="hall-1",
                dining_hall_raw_label="Hall",
                dining_hall_label="Hall",
                food_value="food-1",
                food_raw_label="Dish",
                food_label="Dish",
                available=True,
                reserved=False,
            )
        with self.assertRaisesRegex(ValueError, "Lunch or Dinner"):
            PendingMealChange(
                week_start="2026-11-28",
                weekday=0,
                meal=Meal.BREAKFAST,
                action=MealAction.RESERVE,
                dining_hall_value="hall-1",
                dining_hall_raw_label="Hall",
                dining_hall_label="Hall",
                food_value="food-1",
                food_raw_label="Dish",
                food_label="Dish",
            )

    def test_rejects_invalid_weekday_and_empty_dining_hall(self) -> None:
        with self.assertRaisesRegex(ValueError, "weekday"):
            MealPreference(7, Meal.LUNCH, "Hall")
        with self.assertRaisesRegex(ValueError, "weekday"):
            MealPreference("0", Meal.LUNCH, "Hall")
        with self.assertRaisesRegex(ValueError, "dining hall"):
            MealPreference(0, Meal.LUNCH, "  ")

    def test_wrong_encryption_key_fails_explicitly(self) -> None:
        self.repository.save_credentials(123, "student-id", "samad-password", "University")
        other_repository = UserRepository(
            self.database_path,
            Fernet.generate_key().decode("ascii"),
        )

        with self.assertRaisesRegex(CredentialDecryptionError, "verify the configured encryption key"):
            other_repository.get_credentials(123)

    def test_weekly_schedule_requires_a_valid_time(self) -> None:
        self.repository.save_credentials(123, "student-id", "password", "University")
        with self.assertRaisesRegex(ValueError, "HH:MM"):
            self.repository.update_schedule(123, "25:90", True)

        self.repository.update_schedule(123, "07:30", True)

        profile = self.repository.list_scheduled_profiles()[0]
        self.assertEqual(profile.telegram_user_id, 123)
        self.assertEqual(profile.weekly_run_time, "07:30")
        self.assertTrue(profile.weekly_enabled)

    def test_can_initialize_user_before_credentials_and_remove_password(self) -> None:
        self.repository.ensure_user(123, "Default University")
        profile = self.repository.get_profile(123)
        self.assertEqual(profile.university, "Default University")
        self.assertIsNone(self.repository.get_credentials(123))

        self.repository.save_credentials(123, "student-id", "password", "Default University")
        self.repository.update_schedule(123, "08:00", True)
        self.repository.remove_credentials(123)

        self.assertIsNone(self.repository.get_credentials(123))
        self.assertFalse(self.repository.get_profile(123).weekly_enabled)


if __name__ == "__main__":
    unittest.main()
