from contextlib import closing
import sqlite3
import tempfile
import threading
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
from samad_reserver.errors import InsufficientBalanceError, ReservationError
from samad_reserver.reservation import (
    BatchMealChangeReport,
    MealChangeOutcome,
    ReservationOutcome,
    ReservationReport,
)
from samad_reserver.service import ReservationService
from samad_reserver.storage import UserRepository


class FakeAutomation:
    def __init__(self) -> None:
        self.report = ReservationReport(
            balance_toman=50_000,
            required_toman=30_000,
            outcomes=[
                ReservationOutcome(
                    weekday=0,
                    meal=Meal.LUNCH,
                    dining_hall="Central Brothers",
                    status="reserved",
                )
            ],
        )
        self.balance = 50_000
        self.block_reservations = False
        self.reservation_started = threading.Event()
        self.release_reservation = threading.Event()
        self.halls = [DiningHall("hall-1", "Hall 1", "Hall 1")]
        self.meals = [
            PortalMeal(
                week_start="2026-11-28",
                weekday=0,
                meal=Meal.LUNCH,
                dining_hall_value="hall-1",
                dining_hall_raw_label="Hall 1",
                dining_hall_label="Hall 1",
                food_value="meal-1",
                food_raw_label="Soup",
                food_label="Soup",
                available=True,
                reserved=False,
                price_toman=35_000,
            )
        ]
        self.fetch_halls_calls = 0
        self.fetch_meals_calls = []
        self.batch_report = None

    def reserve_week(self, credentials, preferences):
        self.reservation_started.set()
        if self.block_reservations:
            self.release_reservation.wait(timeout=5)
        return self.report

    def check_balance(self, credentials):
        return self.balance

    def fetch_dining_halls(self, credentials):
        self.fetch_halls_calls += 1
        return self.halls

    def fetch_week_meals(self, credentials, halls, week_start):
        self.fetch_meals_calls.append((halls, week_start))
        return self.meals

    def apply_pending_meal_changes(self, credentials, changes):
        return self.batch_report


class ReservationServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temp_dir.name) / "users.sqlite3"
        self.repository = UserRepository(
            self.database_path,
            Fernet.generate_key().decode("ascii"),
        )
        self.repository.save_credentials(123, "student-id", "password", "University")
        self.repository.replace_preferences(
            123,
            [MealPreference(0, Meal.LUNCH, "Central Brothers")],
        )
        self.automation = FakeAutomation()
        self.service = ReservationService(self.repository, self.automation)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_runs_configured_preferences_and_records_summary(self) -> None:
        summary = self.service.run_for_user(123)
        with closing(sqlite3.connect(self.database_path)) as connection:
            saved_run = connection.execute(
                "SELECT status, summary FROM reservation_runs WHERE telegram_user_id = ?",
                (123,),
            ).fetchone()

        self.assertIn("Central Brothers", summary)
        self.assertIn("رزرو شد", summary)
        self.assertEqual(saved_run[0], "completed")
        self.assertEqual(saved_run[1], summary)

    def test_verbose_logs_service_progress_without_credential_values(self) -> None:
        with self.assertLogs("samad_reserver.service", level="DEBUG") as logs:
            self.service.run_for_user(123)

        output = "\n".join(logs.output)
        self.assertIn("Starting reservation service run", output)
        self.assertIn("Loaded 1 meal preferences", output)
        self.assertIn("status=completed", output)
        self.assertNotIn("password", output)
        self.assertNotIn("student-id", output)

    def test_low_balance_is_recorded_and_reported_as_a_specific_error(self) -> None:
        self.automation.report = None

        class InsufficientAutomation(FakeAutomation):
            def reserve_week(self, credentials, preferences):
                raise InsufficientBalanceError(60_000, 50_000)

        service = ReservationService(self.repository, InsufficientAutomation())
        with self.assertRaises(InsufficientBalanceError):
            service.run_for_user(123)
        with closing(sqlite3.connect(self.database_path)) as connection:
            status = connection.execute(
                "SELECT status FROM reservation_runs WHERE telegram_user_id = ?",
                (123,),
            ).fetchone()[0]
        self.assertEqual(status, "insufficient_balance")

    def test_concurrent_runs_for_one_user_are_rejected(self) -> None:
        self.automation.block_reservations = True
        background_errors: list[Exception] = []

        def first_run() -> None:
            try:
                self.service.run_for_user(123)
            except Exception as error:
                background_errors.append(error)

        thread = threading.Thread(target=first_run)
        thread.start()
        self.assertTrue(self.automation.reservation_started.wait(timeout=2))

        with self.assertRaisesRegex(ReservationError, "already running"):
            self.service.run_for_user(123)

        self.automation.release_reservation.set()
        thread.join(timeout=3)
        self.assertFalse(thread.is_alive())
        self.assertEqual(background_errors, [])

    def test_fetches_and_caches_halls_before_loading_the_meal_grid(self) -> None:
        meals = self.service.load_meals_for_user(123, "2026-11-28")

        self.assertEqual(meals, self.automation.meals)
        self.assertEqual(self.repository.get_cached_halls(123), self.automation.halls)
        self.assertEqual(self.automation.fetch_halls_calls, 1)
        self.assertEqual(
            self.automation.fetch_meals_calls,
            [(self.automation.halls, "2026-11-28")],
        )

    def test_reuses_cached_halls_and_refresh_preserves_pending_changes(self) -> None:
        self.repository.replace_cached_halls(
            123,
            [DiningHall("hall-old", "Old Hall", "Old Hall")],
        )
        pending = PendingMealChange(
            week_start="2026-11-28",
            weekday=0,
            meal=Meal.LUNCH,
            action=MealAction.RESERVE,
            dining_hall_value="hall-old",
            dining_hall_raw_label="Old Hall",
            dining_hall_label="Old Hall",
            food_value="meal-old",
            food_raw_label="Old Soup",
            food_label="Old Soup",
            price_toman=35_000,
        )
        self.repository.set_pending_meal_change(123, pending)

        self.service.load_meals_for_user(123, "2026-11-28")
        self.assertEqual(self.automation.fetch_halls_calls, 0)

        self.automation.halls = [DiningHall("hall-new", "New Hall", "New Hall")]
        self.service.load_meals_for_user(
            123,
            "2026-11-28",
            refresh_halls=True,
        )

        self.assertEqual(self.automation.fetch_halls_calls, 1)
        self.assertEqual(self.repository.get_cached_halls(123), self.automation.halls)
        self.assertEqual(self.repository.get_pending_meal_changes(123), [pending])
        self.assertEqual(len(self.automation.fetch_meals_calls), 2)

    def test_batch_run_clears_only_changes_confirmed_by_portal_automation(self) -> None:
        confirmed = PendingMealChange(
            week_start="2026-11-28",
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
        failed = PendingMealChange(
            week_start="2026-11-28",
            weekday=1,
            meal=Meal.DINNER,
            action=MealAction.UNRESERVE,
            dining_hall_value="hall-1",
            dining_hall_raw_label="Hall 1",
            dining_hall_label="Hall 1",
            food_value="meal-2",
            food_raw_label="Salad",
            food_label="Salad",
        )
        self.repository.set_pending_meal_change(123, confirmed)
        self.repository.set_pending_meal_change(123, failed)
        self.automation.batch_report = BatchMealChangeReport(
            balance_toman=50_000,
            required_toman=35_000,
            outcomes=[
                MealChangeOutcome(confirmed, "reserved"),
                MealChangeOutcome(failed, "failed", "Portal did not confirm the change"),
            ],
        )

        summary = self.service.apply_pending_meal_changes_for_user(123)

        self.assertIn("رزرو شد: 1", summary)
        self.assertIn("خطا", summary)
        self.assertEqual(self.repository.get_pending_meal_changes(123), [failed])


if __name__ == "__main__":
    unittest.main()
