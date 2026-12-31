"""How days are written, in Spanish. The app doesn't depend on the language of the computer."""

from datetime import date, datetime

MONTHS = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre",
          "octubre", "noviembre", "diciembre")
WEEKDAYS = ("Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo")


def short_date(day: str) -> str:
    """Like "3 ene", from a day written as YYYY-MM-DD."""
    booked = date.fromisoformat(day)
    return f"{booked.day} {MONTHS[booked.month - 1][:3]}"


def full_date(day: str) -> str:
    return f"{short_date(day)} {day[:4]}"


def moment(when: datetime) -> str:
    """In this computer's time."""
    day = "hoy" if when.date() == date.today() else f"el {short_date(when.date().isoformat())}"
    return f"{day} a {'la' if when.hour == 1 else 'las'} {when:%H:%M}"


def day_name(day: str) -> str:
    return f"{WEEKDAYS[date.fromisoformat(day).weekday()]} {short_date(day)}"


def month_name(day: str) -> str:
    """Like "enero de 2026"."""
    booked = date.fromisoformat(day)
    return f"{MONTHS[booked.month - 1]} de {booked.year}"


def month_title(day: date) -> str:
    """Only the month, to start a title."""
    return MONTHS[day.month - 1].capitalize()
