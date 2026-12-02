from dataclasses import dataclass
from datetime import date
from enum import Enum, IntEnum


class Weekday(IntEnum):
    SATURDAY = 0
    SUNDAY = 1
    MONDAY = 2
    TUESDAY = 3
    WEDNESDAY = 4
    THURSDAY = 5
    FRIDAY = 6

    @property
    def persian_label(self) -> str:
        return (
            "شنبه",
            "یکشنبه",
            "دوشنبه",
            "سه‌شنبه",
            "چهارشنبه",
            "پنجشنبه",
            "جمعه",
        )[self.value]


class Meal(str, Enum):
    BREAKFAST = "breakfast"
    LUNCH = "lunch"
    DINNER = "dinner"

    @property
    def persian_label(self) -> str:
        return {
            Meal.BREAKFAST: "صبحانه",
            Meal.LUNCH: "ناهار",
            Meal.DINNER: "شام",
        }[self]


class MealAction(str, Enum):
    RESERVE = "reserve"
    UNRESERVE = "unreserve"


def _validate_portal_week_slot(week_start: str, weekday: int, meal: Meal) -> None:
    try:
        parsed_week_start = date.fromisoformat(week_start)
    except (TypeError, ValueError) as error:
        raise ValueError("week_start must be an ISO date for a Saturday") from error
    if parsed_week_start.isoformat() != week_start or parsed_week_start.weekday() != 5:
        raise ValueError("week_start must be an ISO date for a Saturday")
    if (
        not isinstance(weekday, int)
        or isinstance(weekday, bool)
        or not 0 <= weekday <= 4
    ):
        raise ValueError("portal weekday must be an integer from 0 (Saturday) to 4 (Wednesday)")
    if not isinstance(meal, Meal):
        try:
            meal = Meal(meal)
        except ValueError as error:
            raise ValueError("meal must be Lunch or Dinner") from error
    if meal not in {Meal.LUNCH, Meal.DINNER}:
        raise ValueError("meal must be Lunch or Dinner")


@dataclass(frozen=True)
class DiningHall:
    portal_value: str
    raw_label: str
    display_label: str

    def __post_init__(self) -> None:
        if not isinstance(self.portal_value, str) or not self.portal_value.strip():
            raise ValueError("portal hall value must not be empty")
        if not isinstance(self.raw_label, str) or not self.raw_label.strip():
            raise ValueError("raw hall label must not be empty")
        if not isinstance(self.display_label, str):
            raise ValueError("display hall label must not be empty")
        display_label = self.display_label.strip()
        if not display_label:
            raise ValueError("display hall label must not be empty")
        object.__setattr__(self, "display_label", display_label)


@dataclass(frozen=True)
class PortalMeal:
    week_start: str
    weekday: int
    meal: Meal
    dining_hall_value: str
    dining_hall_raw_label: str
    dining_hall_label: str
    food_value: str
    food_raw_label: str
    food_label: str
    available: bool
    reserved: bool
    price_toman: int | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.meal, Meal):
            try:
                object.__setattr__(self, "meal", Meal(self.meal))
            except ValueError as error:
                raise ValueError("meal must be Lunch or Dinner") from error
        _validate_portal_week_slot(self.week_start, self.weekday, self.meal)
        for field_name in (
            "dining_hall_value",
            "dining_hall_raw_label",
            "dining_hall_label",
            "food_value",
            "food_raw_label",
            "food_label",
        ):
            value = getattr(self, field_name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field_name} must not be empty")
        if not isinstance(self.available, bool) or not isinstance(self.reserved, bool):
            raise ValueError("available and reserved must be booleans")
        if self.price_toman is not None and (
            not isinstance(self.price_toman, int)
            or isinstance(self.price_toman, bool)
            or self.price_toman < 0
        ):
            raise ValueError("price_toman must be a non-negative integer or None")


@dataclass(frozen=True)
class PendingMealChange:
    week_start: str
    weekday: int
    meal: Meal
    action: MealAction
    dining_hall_value: str
    dining_hall_raw_label: str
    dining_hall_label: str
    food_value: str
    food_raw_label: str
    food_label: str
    price_toman: int | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.meal, Meal):
            try:
                object.__setattr__(self, "meal", Meal(self.meal))
            except ValueError as error:
                raise ValueError("meal must be Lunch or Dinner") from error
        _validate_portal_week_slot(self.week_start, self.weekday, self.meal)
        if not isinstance(self.action, MealAction):
            try:
                object.__setattr__(self, "action", MealAction(self.action))
            except ValueError as error:
                raise ValueError("action must be reserve or unreserve") from error
        for field_name in (
            "dining_hall_value",
            "dining_hall_raw_label",
            "dining_hall_label",
            "food_value",
            "food_raw_label",
            "food_label",
        ):
            value = getattr(self, field_name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field_name} must not be empty")
        if self.price_toman is not None and (
            not isinstance(self.price_toman, int)
            or isinstance(self.price_toman, bool)
            or self.price_toman < 0
        ):
            raise ValueError("price_toman must be a non-negative integer or None")


@dataclass(frozen=True)
class MealPreference:
    weekday: int
    meal: Meal
    dining_hall: str

    def __post_init__(self) -> None:
        if (
            not isinstance(self.weekday, int)
            or isinstance(self.weekday, bool)
            or not 0 <= self.weekday <= 6
        ):
            raise ValueError("weekday must be an integer from 0 (Saturday) to 6 (Friday)")
        if not isinstance(self.meal, Meal):
            try:
                object.__setattr__(self, "meal", Meal(self.meal))
            except ValueError as error:
                raise ValueError("meal must be breakfast, lunch, or dinner") from error
        normalized_hall = self.dining_hall.strip()
        if not normalized_hall:
            raise ValueError("dining hall must not be empty")
        object.__setattr__(self, "dining_hall", normalized_hall)


@dataclass(frozen=True)
class Credentials:
    username: str
    password: str


@dataclass(frozen=True)
class UserProfile:
    telegram_user_id: int
    university: str
    username: str | None
    weekly_run_time: str
    weekly_enabled: bool
