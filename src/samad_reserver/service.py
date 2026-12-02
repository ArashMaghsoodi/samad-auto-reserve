import logging
import threading
from typing import Protocol

from samad_reserver.domain import (
    Credentials,
    DiningHall,
    MealPreference,
    PendingMealChange,
    PortalMeal,
)
from samad_reserver.errors import InsufficientBalanceError, ReservationError
from samad_reserver.reservation import BatchMealChangeReport, ReservationReport
from samad_reserver.storage import UserRepository

LOGGER = logging.getLogger(__name__)


class ReservationAutomation(Protocol):
    def reserve_week(
        self,
        credentials: Credentials,
        preferences: list[MealPreference],
    ) -> ReservationReport: ...

    def check_balance(self, credentials: Credentials) -> int: ...

    def fetch_dining_halls(self, credentials: Credentials) -> list[DiningHall]: ...

    def fetch_week_meals(
        self,
        credentials: Credentials,
        halls: list[DiningHall],
        week_start: str,
    ) -> list[PortalMeal]: ...

    def apply_pending_meal_changes(
        self,
        credentials: Credentials,
        changes: list[PendingMealChange],
    ) -> BatchMealChangeReport: ...


class ReservationService:
    def __init__(
        self,
        repository: UserRepository,
        automation: ReservationAutomation,
    ) -> None:
        self.repository = repository
        self.automation = automation
        self._locks: dict[int, threading.Lock] = {}
        self._locks_guard = threading.Lock()

    def _user_lock(self, telegram_user_id: int) -> threading.Lock:
        with self._locks_guard:
            return self._locks.setdefault(telegram_user_id, threading.Lock())

    def _user_context(
        self,
        telegram_user_id: int,
    ) -> tuple[Credentials, list[MealPreference]]:
        credentials = self._user_credentials(telegram_user_id)
        return (
            credentials,
            self.repository.get_preferences(telegram_user_id),
        )

    def _user_credentials(self, telegram_user_id: int) -> Credentials:
        profile = self.repository.get_profile(telegram_user_id)
        if profile is None:
            raise ReservationError("Use /start to configure your account first")
        credentials = self.repository.get_credentials(telegram_user_id)
        if credentials is None:
            raise ReservationError("Set your Samad credentials first with /credentials")
        return credentials

    def load_meals_for_user(
        self,
        telegram_user_id: int,
        week_start: str,
        refresh_halls: bool = False,
    ) -> list[PortalMeal]:
        LOGGER.debug(
            "Starting meal catalog load for Telegram user %s (refresh_halls=%s)",
            telegram_user_id,
            refresh_halls,
        )
        lock = self._user_lock(telegram_user_id)
        if not lock.acquire(blocking=False):
            raise ReservationError("A Samad operation is already running for this account")
        try:
            credentials = self._user_credentials(telegram_user_id)
            halls = self.repository.get_cached_halls(telegram_user_id)
            if refresh_halls or not halls:
                halls = self.automation.fetch_dining_halls(credentials)
                try:
                    self.repository.replace_cached_halls(telegram_user_id, halls)
                except ValueError as error:
                    raise ReservationError(
                        "Samad returned an invalid dining-hall catalog"
                    ) from error
            meals = self.automation.fetch_week_meals(credentials, halls, week_start)
            LOGGER.debug(
                "Loaded %d meals from %d dining halls for Telegram user %s",
                len(meals),
                len(halls),
                telegram_user_id,
            )
            return meals
        finally:
            lock.release()

    def apply_pending_meal_changes_for_user(self, telegram_user_id: int) -> str:
        LOGGER.debug(
            "Starting staged meal-change batch for Telegram user %s",
            telegram_user_id,
        )
        lock = self._user_lock(telegram_user_id)
        if not lock.acquire(blocking=False):
            raise ReservationError("A Samad operation is already running for this account")
        try:
            credentials = self._user_credentials(telegram_user_id)
            changes = self.repository.get_pending_meal_changes(telegram_user_id)
            if not changes:
                return "There are no pending meal changes."
            try:
                report = self.automation.apply_pending_meal_changes(credentials, changes)
            except InsufficientBalanceError as error:
                summary = (
                    f"اعتبار شما کم است، لطفاً شارژ کنید. "
                    f"هزینه لازم: {error.required_toman:,} تومان؛ "
                    f"اعتبار فعلی: {error.balance_toman:,} تومان."
                )
                self.repository.record_run(
                    telegram_user_id,
                    "insufficient_balance",
                    summary,
                )
                raise
            except ReservationError as error:
                self.repository.record_run(
                    telegram_user_id,
                    "failed",
                    f"Staged reservation batch failed: {error}",
                )
                raise

            for change in report.confirmed_changes:
                self.repository.remove_pending_meal_change(telegram_user_id, change)
            summary = report.to_message()
            self.repository.record_run(
                telegram_user_id,
                report.run_status,
                summary,
            )
            LOGGER.debug(
                "Staged meal-change batch completed for Telegram user %s status=%s",
                telegram_user_id,
                report.run_status,
            )
            return summary
        finally:
            lock.release()

    def run_for_user(self, telegram_user_id: int) -> str:
        LOGGER.debug("Starting reservation service run for Telegram user %s", telegram_user_id)
        lock = self._user_lock(telegram_user_id)
        if not lock.acquire(blocking=False):
            raise ReservationError("A Samad operation is already running for this account")
        try:
            credentials, preferences = self._user_context(telegram_user_id)
            LOGGER.debug(
                "Loaded %d meal preferences for Telegram user %s",
                len(preferences),
                telegram_user_id,
            )
            try:
                report = self.automation.reserve_week(credentials, preferences)
            except InsufficientBalanceError as error:
                summary = (
                    f"اعتبار شما کم است، لطفاً شارژ کنید. "
                    f"هزینه لازم: {error.required_toman:,} تومان؛ "
                    f"اعتبار فعلی: {error.balance_toman:,} تومان."
                )
                self.repository.record_run(
                    telegram_user_id,
                    "insufficient_balance",
                    summary,
                )
                raise
            except ReservationError as error:
                self.repository.record_run(
                    telegram_user_id,
                    "failed",
                    f"Reservation run failed: {error}",
                )
                raise

            summary = report.to_message()
            self.repository.record_run(telegram_user_id, report.run_status, summary)
            LOGGER.debug(
                "Reservation service run completed for Telegram user %s status=%s",
                telegram_user_id,
                report.run_status,
            )
            return summary
        finally:
            lock.release()

    def check_balance_for_user(self, telegram_user_id: int) -> str:
        LOGGER.debug("Starting wallet balance service check for Telegram user %s", telegram_user_id)
        lock = self._user_lock(telegram_user_id)
        if not lock.acquire(blocking=False):
            raise ReservationError("A Samad operation is already running for this account")
        try:
            profile = self.repository.get_profile(telegram_user_id)
            if profile is None:
                raise ReservationError("Use /start to configure your account first")
            credentials = self.repository.get_credentials(telegram_user_id)
            if credentials is None:
                raise ReservationError("Set your Samad credentials first with /credentials")
            balance = self.automation.check_balance(credentials)
            if not isinstance(balance, int) or isinstance(balance, bool) or balance < 0:
                raise ReservationError("Samad returned an invalid wallet balance")
            LOGGER.debug("Wallet balance service check completed for Telegram user %s", telegram_user_id)
            return f"اعتبار فعلی شما: {balance:,} تومان"
        finally:
            lock.release()
