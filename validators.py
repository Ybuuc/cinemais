"""Проверяемые правила полей. Значения не очищаются молча."""

import re
from collections.abc import Mapping
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

# Ограничения полей (вынесены из «магических чисел»).
NAME_MIN_LENGTH = 2
NAME_MAX_LENGTH = 100
MIN_LETTERS_PER_NAME_PART = 2
MIN_SHOW_YEAR = 2000
MAX_SHOW_YEAR = 2099
MAX_INT_ID = 2_147_483_647  # максимальное значение INTEGER в SQLite/32-бит
MAX_PASSWORD_LENGTH = 64

_CYR = "А-Яа-яЁёӘәҒғҚқҢңӨөҰұҮүҺһІі"
_LATIN_NAME = r"[A-Za-z]+(?:[-'][A-Za-z]+)*(?: [A-Za-z]+(?:[-'][A-Za-z]+)*)*"
_CYR_WORD = rf"[{_CYR}]+(?:[-'][{_CYR}]+)*"
_CYR_NAME = rf"{_CYR_WORD}(?: {_CYR_WORD})*"

_USERNAME_MESSAGE = (
    "Логин: 3–30 таңба, бірінші таңба — латын әрпі; "
    "тек латын әріптері, сандар және _. Бос орынға болмайды."
)
_NAME_FORMAT_MESSAGE = (
    "Аты-жөні: бір әліпбидегі әріптер; сөз арасында бір бос орын, дефис не апостроф. "
    "Сандар, аралас әліпби және артық бос орын қабылданбайды."
)


class ValidationError(ValueError):
    """Ошибка проверки пользовательского ввода (сообщение показывается пользователю)."""


def username(value: str) -> str:
    """Проверить логин и вернуть его в нижнем регистре."""
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{2,29}", value):
        raise ValidationError(_USERNAME_MESSAGE)
    return value.lower()


def person_name(value: str, latin_only: bool = False) -> str:
    """Проверить имя: один алфавит, одиночные пробелы, дефис/апостроф между буквами."""
    # Names may contain single internal spaces, hyphens and apostrophes.
    too_short_or_long = not NAME_MIN_LENGTH <= len(value) <= NAME_MAX_LENGTH
    if too_short_or_long or sum(c.isalpha() for c in value) < NAME_MIN_LENGTH:
        raise ValidationError("Аты-жөні: 2–100 таңба, кемінде екі әріп қажет.")
    if not re.fullmatch(_LATIN_NAME, value) and (latin_only or not re.fullmatch(_CYR_NAME, value)):
        raise ValidationError(_NAME_FORMAT_MESSAGE)
    return value


def password(value: str, confirmation: str) -> str:
    """Проверить пароль (8–64 печатных ASCII, буква и цифра) и совпадение с подтверждением."""
    if (
        not re.fullmatch(rf"[!-~]{{8,{MAX_PASSWORD_LENGTH}}}", value)
        or not re.search(r"[A-Za-z]", value)
        or not re.search(r"[0-9]", value)
    ):
        raise ValidationError(
            "Құпиясөз: 8–64 ASCII таңба, кемінде бір латын әрпі мен сан; бос орынсыз."
        )
    if value != confirmation:
        raise ValidationError("Құпиясөздер сәйкес келмейді.")
    return value


def integer(value: str, low: int, high: int) -> int:
    """Разобрать неотрицательное целое из строки и проверить диапазон."""
    if not re.fullmatch(r"[0-9]{1,10}", value):
        raise ValidationError("Бүтін сан енгізіңіз.")
    number = int(value)
    if not low <= number <= high:
        raise ValidationError(f"Мән {low}–{high} аралығында болуы тиіс.")
    return number


def text(value: str, low: int, high: int) -> str:
    """Проверить длину и отсутствие управляющих символов и пробелов по краям."""
    if (
        not low <= len(value) <= high
        or value != value.strip()
        or any(not c.isprintable() for c in value)
    ):
        raise ValidationError(
            f"Мәтін: {low}–{high} таңба, шетінде бос орын және басқару таңбалары болмауы тиіс."
        )
    return value


def price(value: str) -> float:
    """Проверить цену билета: 1–100000, не более двух знаков после точки."""
    if not re.fullmatch(r"[0-9]{1,6}(?:\.[0-9]{1,2})?", value):
        raise ValidationError("Баға: 1–100000 ₸, ең көбі екі ондық таңба.")
    try:
        amount = Decimal(value)
    except InvalidOperation:
        raise ValidationError("Баға жарамсыз.") from None
    if not Decimal("1") <= amount <= Decimal("100000"):
        raise ValidationError("Баға: 1–100000 ₸.")
    return float(amount)


def show_datetime(day: str, time: str) -> datetime:
    """Разобрать дату (YYYY-MM-DD) и время (HH:MM) сеанса."""
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", day) or not re.fullmatch(
        r"[0-9]{2}:[0-9]{2}", time
    ):
        raise ValidationError("Күн немесе уақыт пішімі жарамсыз.")
    try:
        parsed = datetime.strptime(f"{day} {time}", "%Y-%m-%d %H:%M")
    except ValueError:
        raise ValidationError("Мұндай күн немесе уақыт жоқ.") from None
    if not MIN_SHOW_YEAR <= parsed.year <= MAX_SHOW_YEAR:
        raise ValidationError("Мұндай күн немесе уақыт жоқ.")
    return parsed


def card_number(value: str) -> str:
    """Принять 16 цифр подряд или четыре группы по четыре цифры."""
    pattern = r"(?:[0-9]{16}|[0-9]{4}(?: [0-9]{4}){3})"

    if not re.fullmatch(pattern, value):
        raise ValidationError(
            "Карта нөмірін 16 цифрмен енгізіңіз. "
            "Мысалы: 4000 0000 1111 2222. "
            "Әріптер мен басқа таңбаларға болмайды."
        )

    return value.replace(" ", "")


def expiry(value: str, today: date | None = None) -> str:
    """Проверить формат MM/YY и что срок карты не истёк."""
    if not re.fullmatch(r"(0[1-9]|1[0-2])/[0-9]{2}", value):
        raise ValidationError("Карта мерзімі MM/YY пішімінде болуы тиіс.")
    today = today or date.today()
    month, year = int(value[:2]), 2000 + int(value[3:])
    if (year, month) < (today.year, today.month):
        raise ValidationError("Картаның мерзімі өтіп кеткен.")
    return value


def payment(data: Mapping[str, str]) -> tuple[str, str]:
    """Проверить реквизиты тестовой оплаты и вернуть (номер карты, статус).

    Это локальная имитация без обращения в банк: статус всегда ``SUCCESS``.
    """
    # Проверяем формат номера.
    number = card_number(data.get("card_number", ""))

    # Любое корректно написанное имя.
    # Разрешены поддерживаемые кириллические или латинские имена.
    person_name(data.get("cardholder", ""))

    # Любой неистёкший срок MM/YY.
    expiry(data.get("expiry", ""))

    # Любые три цифры. Значение не сравнивается с образцом.
    cvv = data.get("cvv", "")

    if not re.fullmatch(r"[0-9]{3}", cvv):
        raise ValidationError("CVV өрісіне үш цифр енгізіңіз. Мысалы: 527.")

    return number, "SUCCESS"


def full_name(value: str) -> str:
    """Проверить ФИО: минимум два слова, в каждом не менее двух букв."""
    # Сначала проверяем символы, алфавит и лишние пробелы.
    value = person_name(value)

    parts = value.split(" ")

    if len(parts) < MIN_LETTERS_PER_NAME_PART:
        raise ValidationError(
            "Тегі мен атыңызды бір бос орынмен бөліп енгізіңіз. Мысалы: Ораз Димаш."
        )

    if any(sum(ch.isalpha() for ch in part) < MIN_LETTERS_PER_NAME_PART for part in parts):
        raise ValidationError("Тегі мен атының әрқайсысында кемінде екі әріп болуы тиіс.")

    return value
