from contextlib import contextmanager
import re
import sqlite3
from pathlib import Path
from typing import Iterable, Iterator

from cryptography.fernet import Fernet, InvalidToken

from samad_reserver.domain import (
    Credentials,
    DiningHall,
    Meal,
    MealPreference,
    PendingMealChange,
    UserProfile,
)


class CredentialDecryptionError(RuntimeError):
    """Raised when stored credentials cannot be decrypted with the configured key."""


class UserRepository:
    def __init__(self, database_path: str | Path, encryption_key: str) -> None:
        self.database_path = str(database_path)
        try:
            self._cipher = Fernet(encryption_key.encode("ascii"))
        except (ValueError, UnicodeEncodeError) as error:
            raise ValueError("CREDENTIAL_ENCRYPTION_KEY must be a valid Fernet key") from error

        if self.database_path != ":memory:":
            Path(self.database_path).parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.database_path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def _initialize(self) -> None:
        with self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    telegram_user_id INTEGER PRIMARY KEY,
                    university TEXT NOT NULL,
                    username TEXT,
                    password_ciphertext BLOB,
                    weekly_run_time TEXT NOT NULL DEFAULT '08:00',
                    weekly_enabled INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS meal_preferences (
                    telegram_user_id INTEGER NOT NULL REFERENCES users(telegram_user_id) ON DELETE CASCADE,
                    weekday INTEGER NOT NULL CHECK (weekday BETWEEN 0 AND 6),
                    meal TEXT NOT NULL CHECK (meal IN ('breakfast', 'lunch', 'dinner')),
                    dining_hall TEXT NOT NULL,
                    PRIMARY KEY (telegram_user_id, weekday, meal)
                );
                CREATE TABLE IF NOT EXISTS remembered_halls (
                    telegram_user_id INTEGER NOT NULL REFERENCES users(telegram_user_id) ON DELETE CASCADE,
                    weekday INTEGER NOT NULL CHECK (weekday BETWEEN 0 AND 6),
                    meal TEXT NOT NULL CHECK (meal IN ('breakfast', 'lunch', 'dinner')),
                    dining_hall TEXT NOT NULL,
                    PRIMARY KEY (telegram_user_id, weekday, meal)
                );
                CREATE TABLE IF NOT EXISTS cached_dining_halls (
                    telegram_user_id INTEGER NOT NULL REFERENCES users(telegram_user_id) ON DELETE CASCADE,
                    portal_value TEXT NOT NULL,
                    raw_label TEXT NOT NULL,
                    display_label TEXT NOT NULL,
                    sort_order INTEGER NOT NULL,
                    PRIMARY KEY (telegram_user_id, portal_value)
                );
                CREATE TABLE IF NOT EXISTS pending_meal_changes (
                    telegram_user_id INTEGER NOT NULL REFERENCES users(telegram_user_id) ON DELETE CASCADE,
                    week_start TEXT NOT NULL,
                    weekday INTEGER NOT NULL CHECK (weekday BETWEEN 0 AND 4),
                    meal TEXT NOT NULL CHECK (meal IN ('lunch', 'dinner')),
                    action TEXT NOT NULL CHECK (action IN ('reserve', 'unreserve')),
                    dining_hall_value TEXT NOT NULL,
                    dining_hall_raw_label TEXT NOT NULL,
                    dining_hall_label TEXT NOT NULL,
                    food_value TEXT NOT NULL,
                    food_raw_label TEXT NOT NULL,
                    food_label TEXT NOT NULL,
                    price_toman INTEGER CHECK (price_toman IS NULL OR price_toman >= 0),
                    PRIMARY KEY (telegram_user_id, week_start, weekday, meal)
                );
                CREATE TABLE IF NOT EXISTS reservation_runs (
                    run_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    telegram_user_id INTEGER NOT NULL REFERENCES users(telegram_user_id) ON DELETE CASCADE,
                    started_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    status TEXT NOT NULL,
                    summary TEXT NOT NULL
                );
                """
            )
            connection.execute(
                """
                INSERT OR IGNORE INTO remembered_halls (
                    telegram_user_id, weekday, meal, dining_hall
                )
                SELECT telegram_user_id, weekday, meal, dining_hall
                FROM meal_preferences
                """
            )

    @staticmethod
    def _validate_user_id(telegram_user_id: int) -> None:
        if isinstance(telegram_user_id, bool) or telegram_user_id <= 0:
            raise ValueError("telegram user ID must be a positive integer")

    def save_credentials(
        self,
        telegram_user_id: int,
        username: str,
        password: str,
        university: str,
    ) -> None:
        self._validate_user_id(telegram_user_id)
        username = username.strip()
        university = university.strip()
        if not username:
            raise ValueError("username must not be empty")
        if not password:
            raise ValueError("password must not be empty")
        if not university:
            raise ValueError("university must not be empty")

        ciphertext = self._cipher.encrypt(password.encode("utf-8"))
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO users (telegram_user_id, university, username, password_ciphertext)
                VALUES (?, ?, ?, ?)
                ON CONFLICT (telegram_user_id) DO UPDATE SET
                    university = excluded.university,
                    username = excluded.username,
                    password_ciphertext = excluded.password_ciphertext
                """,
                (telegram_user_id, university, username, ciphertext),
            )

    def ensure_user(self, telegram_user_id: int, university: str) -> None:
        self._validate_user_id(telegram_user_id)
        university = university.strip()
        if not university:
            raise ValueError("university must not be empty")
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO users (telegram_user_id, university)
                VALUES (?, ?)
                ON CONFLICT (telegram_user_id) DO NOTHING
                """,
                (telegram_user_id, university),
            )

    def remove_credentials(self, telegram_user_id: int) -> None:
        self._validate_user_id(telegram_user_id)
        with self._connect() as connection:
            result = connection.execute(
                """
                UPDATE users
                SET username = NULL, password_ciphertext = NULL, weekly_enabled = 0
                WHERE telegram_user_id = ?
                """,
                (telegram_user_id,),
            )
        if result.rowcount == 0:
            raise LookupError("user is not configured")

    def get_credentials(self, telegram_user_id: int) -> Credentials | None:
        self._validate_user_id(telegram_user_id)
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT username, password_ciphertext
                FROM users
                WHERE telegram_user_id = ?
                """,
                (telegram_user_id,),
            ).fetchone()
        if row is None or row["username"] is None or row["password_ciphertext"] is None:
            return None

        try:
            password = self._cipher.decrypt(row["password_ciphertext"]).decode("utf-8")
        except (InvalidToken, UnicodeDecodeError) as error:
            raise CredentialDecryptionError(
                "Could not decrypt saved credentials; verify the configured encryption key"
            ) from error
        return Credentials(username=row["username"], password=password)

    def get_profile(self, telegram_user_id: int) -> UserProfile | None:
        self._validate_user_id(telegram_user_id)
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT telegram_user_id, university, username, weekly_run_time, weekly_enabled
                FROM users
                WHERE telegram_user_id = ?
                """,
                (telegram_user_id,),
            ).fetchone()
        if row is None:
            return None
        return UserProfile(
            telegram_user_id=row["telegram_user_id"],
            university=row["university"],
            username=row["username"],
            weekly_run_time=row["weekly_run_time"],
            weekly_enabled=bool(row["weekly_enabled"]),
        )

    def update_university(self, telegram_user_id: int, university: str) -> None:
        self._validate_user_id(telegram_user_id)
        university = university.strip()
        if not university:
            raise ValueError("university must not be empty")
        with self._connect() as connection:
            result = connection.execute(
                "UPDATE users SET university = ? WHERE telegram_user_id = ?",
                (university, telegram_user_id),
            )
        if result.rowcount == 0:
            raise LookupError("user is not configured")

    def replace_preferences(
        self,
        telegram_user_id: int,
        preferences: Iterable[MealPreference],
    ) -> None:
        self._validate_user_id(telegram_user_id)
        items = list(preferences)
        slots = [(item.weekday, item.meal) for item in items]
        if len(slots) != len(set(slots)):
            raise ValueError("duplicate weekday and meal preference")

        with self._connect() as connection:
            user = connection.execute(
                "SELECT 1 FROM users WHERE telegram_user_id = ?",
                (telegram_user_id,),
            ).fetchone()
            if user is None:
                raise LookupError("user is not configured")
            connection.execute(
                "DELETE FROM meal_preferences WHERE telegram_user_id = ?",
                (telegram_user_id,),
            )
            connection.executemany(
                """
                INSERT INTO meal_preferences (telegram_user_id, weekday, meal, dining_hall)
                VALUES (?, ?, ?, ?)
                """,
                [
                    (telegram_user_id, item.weekday, item.meal.value, item.dining_hall)
                    for item in items
                ],
            )
            connection.executemany(
                """
                INSERT INTO remembered_halls (telegram_user_id, weekday, meal, dining_hall)
                VALUES (?, ?, ?, ?)
                ON CONFLICT (telegram_user_id, weekday, meal) DO UPDATE SET
                    dining_hall = excluded.dining_hall
                """,
                [
                    (telegram_user_id, item.weekday, item.meal.value, item.dining_hall)
                    for item in items
                ],
            )

    def get_preferences(self, telegram_user_id: int) -> list[MealPreference]:
        self._validate_user_id(telegram_user_id)
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT weekday, meal, dining_hall
                FROM meal_preferences
                WHERE telegram_user_id = ?
                ORDER BY weekday, meal
                """,
                (telegram_user_id,),
            ).fetchall()
        return [
            MealPreference(
                weekday=row["weekday"],
                meal=Meal(row["meal"]),
                dining_hall=row["dining_hall"],
            )
            for row in rows
        ]

    def has_cached_halls(self, telegram_user_id: int) -> bool:
        self._validate_user_id(telegram_user_id)
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT 1
                FROM cached_dining_halls
                WHERE telegram_user_id = ?
                LIMIT 1
                """,
                (telegram_user_id,),
            ).fetchone()
        return row is not None

    def get_cached_halls(self, telegram_user_id: int) -> list[DiningHall]:
        self._validate_user_id(telegram_user_id)
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT portal_value, raw_label, display_label
                FROM cached_dining_halls
                WHERE telegram_user_id = ?
                ORDER BY sort_order, portal_value
                """,
                (telegram_user_id,),
            ).fetchall()
        return [
            DiningHall(
                portal_value=row["portal_value"],
                raw_label=row["raw_label"],
                display_label=row["display_label"],
            )
            for row in rows
        ]

    def replace_cached_halls(
        self,
        telegram_user_id: int,
        halls: Iterable[DiningHall],
    ) -> None:
        self._validate_user_id(telegram_user_id)
        items = list(halls)
        if not items:
            raise ValueError("dining hall catalog must not be empty")
        portal_values = [hall.portal_value for hall in items]
        if len(portal_values) != len(set(portal_values)):
            raise ValueError("duplicate portal dining hall value")

        with self._connect() as connection:
            user = connection.execute(
                "SELECT 1 FROM users WHERE telegram_user_id = ?",
                (telegram_user_id,),
            ).fetchone()
            if user is None:
                raise LookupError("user is not configured")
            connection.execute(
                "DELETE FROM cached_dining_halls WHERE telegram_user_id = ?",
                (telegram_user_id,),
            )
            connection.executemany(
                """
                INSERT INTO cached_dining_halls (
                    telegram_user_id, portal_value, raw_label, display_label, sort_order
                )
                VALUES (?, ?, ?, ?, ?)
                """,
                [
                    (
                        telegram_user_id,
                        hall.portal_value,
                        hall.raw_label,
                        hall.display_label,
                        index,
                    )
                    for index, hall in enumerate(items)
                ],
            )

    def set_pending_meal_change(
        self,
        telegram_user_id: int,
        change: PendingMealChange,
    ) -> None:
        self._validate_user_id(telegram_user_id)
        with self._connect() as connection:
            user = connection.execute(
                "SELECT 1 FROM users WHERE telegram_user_id = ?",
                (telegram_user_id,),
            ).fetchone()
            if user is None:
                raise LookupError("user is not configured")
            connection.execute(
                """
                INSERT INTO pending_meal_changes (
                    telegram_user_id, week_start, weekday, meal, action,
                    dining_hall_value, dining_hall_raw_label, dining_hall_label,
                    food_value, food_raw_label, food_label, price_toman
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (telegram_user_id, week_start, weekday, meal) DO UPDATE SET
                    action = excluded.action,
                    dining_hall_value = excluded.dining_hall_value,
                    dining_hall_raw_label = excluded.dining_hall_raw_label,
                    dining_hall_label = excluded.dining_hall_label,
                    food_value = excluded.food_value,
                    food_raw_label = excluded.food_raw_label,
                    food_label = excluded.food_label,
                    price_toman = excluded.price_toman
                """,
                (
                    telegram_user_id,
                    change.week_start,
                    change.weekday,
                    change.meal.value,
                    change.action.value,
                    change.dining_hall_value,
                    change.dining_hall_raw_label,
                    change.dining_hall_label,
                    change.food_value,
                    change.food_raw_label,
                    change.food_label,
                    change.price_toman,
                ),
            )

    def get_pending_meal_changes(
        self,
        telegram_user_id: int,
    ) -> list[PendingMealChange]:
        self._validate_user_id(telegram_user_id)
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT week_start, weekday, meal, action,
                       dining_hall_value, dining_hall_raw_label, dining_hall_label,
                       food_value, food_raw_label, food_label, price_toman
                FROM pending_meal_changes
                WHERE telegram_user_id = ?
                ORDER BY week_start, weekday, meal
                """,
                (telegram_user_id,),
            ).fetchall()
        return [
            PendingMealChange(
                week_start=row["week_start"],
                weekday=row["weekday"],
                meal=Meal(row["meal"]),
                action=row["action"],
                dining_hall_value=row["dining_hall_value"],
                dining_hall_raw_label=row["dining_hall_raw_label"],
                dining_hall_label=row["dining_hall_label"],
                food_value=row["food_value"],
                food_raw_label=row["food_raw_label"],
                food_label=row["food_label"],
                price_toman=row["price_toman"],
            )
            for row in rows
        ]

    def remove_pending_meal_change(
        self,
        telegram_user_id: int,
        change: PendingMealChange,
    ) -> bool:
        self._validate_user_id(telegram_user_id)
        with self._connect() as connection:
            result = connection.execute(
                """
                DELETE FROM pending_meal_changes
                WHERE telegram_user_id = ?
                  AND week_start = ? AND weekday = ? AND meal = ? AND action = ?
                  AND dining_hall_value = ? AND dining_hall_raw_label = ?
                  AND dining_hall_label = ? AND food_value = ? AND food_raw_label = ?
                  AND food_label = ? AND price_toman IS ?
                """,
                (
                    telegram_user_id,
                    change.week_start,
                    change.weekday,
                    change.meal.value,
                    change.action.value,
                    change.dining_hall_value,
                    change.dining_hall_raw_label,
                    change.dining_hall_label,
                    change.food_value,
                    change.food_raw_label,
                    change.food_label,
                    change.price_toman,
                ),
            )
        return result.rowcount > 0

    def clear_pending_meal_changes(self, telegram_user_id: int) -> int:
        self._validate_user_id(telegram_user_id)
        with self._connect() as connection:
            result = connection.execute(
                "DELETE FROM pending_meal_changes WHERE telegram_user_id = ?",
                (telegram_user_id,),
            )
        return result.rowcount

    def set_remembered_hall(
        self,
        telegram_user_id: int,
        weekday: int,
        meal: Meal,
        dining_hall: str,
    ) -> None:
        self._validate_user_id(telegram_user_id)
        preference = MealPreference(weekday, meal, dining_hall)
        with self._connect() as connection:
            user = connection.execute(
                "SELECT 1 FROM users WHERE telegram_user_id = ?",
                (telegram_user_id,),
            ).fetchone()
            if user is None:
                raise LookupError("user is not configured")
            connection.execute(
                """
                INSERT INTO remembered_halls (telegram_user_id, weekday, meal, dining_hall)
                VALUES (?, ?, ?, ?)
                ON CONFLICT (telegram_user_id, weekday, meal) DO UPDATE SET
                    dining_hall = excluded.dining_hall
                """,
                (
                    telegram_user_id,
                    preference.weekday,
                    preference.meal.value,
                    preference.dining_hall,
                ),
            )

    def get_remembered_hall(
        self,
        telegram_user_id: int,
        weekday: int,
        meal: Meal,
    ) -> str | None:
        self._validate_user_id(telegram_user_id)
        preference = MealPreference(weekday, meal, "_")
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT dining_hall
                FROM remembered_halls
                WHERE telegram_user_id = ? AND weekday = ? AND meal = ?
                """,
                (telegram_user_id, preference.weekday, preference.meal.value),
            ).fetchone()
        return row["dining_hall"] if row is not None else None

    def update_schedule(
        self,
        telegram_user_id: int,
        weekly_run_time: str,
        weekly_enabled: bool,
    ) -> None:
        self._validate_user_id(telegram_user_id)
        if re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", weekly_run_time) is None:
            raise ValueError("weekly run time must use 24-hour HH:MM format")
        with self._connect() as connection:
            result = connection.execute(
                """
                UPDATE users
                SET weekly_run_time = ?, weekly_enabled = ?
                WHERE telegram_user_id = ?
                """,
                (weekly_run_time, int(weekly_enabled), telegram_user_id),
            )
        if result.rowcount == 0:
            raise LookupError("user is not configured")

    def list_scheduled_profiles(self) -> list[UserProfile]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT telegram_user_id, university, username, weekly_run_time, weekly_enabled
                FROM users
                WHERE weekly_enabled = 1
                ORDER BY telegram_user_id
                """
            ).fetchall()
        return [
            UserProfile(
                telegram_user_id=row["telegram_user_id"],
                university=row["university"],
                username=row["username"],
                weekly_run_time=row["weekly_run_time"],
                weekly_enabled=bool(row["weekly_enabled"]),
            )
            for row in rows
        ]

    def record_run(self, telegram_user_id: int, status: str, summary: str) -> None:
        self._validate_user_id(telegram_user_id)
        if not status.strip() or not summary.strip():
            raise ValueError("run status and summary must not be empty")
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO reservation_runs (telegram_user_id, status, summary)
                VALUES (?, ?, ?)
                """,
                (telegram_user_id, status.strip(), summary.strip()),
            )

    def remove_user(self, telegram_user_id: int) -> None:
        self._validate_user_id(telegram_user_id)
        with self._connect() as connection:
            connection.execute(
                "DELETE FROM users WHERE telegram_user_id = ?",
                (telegram_user_id,),
            )
