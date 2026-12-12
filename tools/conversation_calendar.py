"""Civil Solar Hijri dates using Nowruz anchors from .NET PersianCalendar, 1300–1500."""
from datetime import date, timedelta

# March day of Nowruz, encoded as A=19, B=20, C=21, D=22.
_ANCHORS = "CDDCCDDCCCDCCCDCCCDCCCDCCCDCCCDCCCDCCCDCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCBCCCBCCCBCCCBCCCBCCCBCCCBCCCBCCCBBCCBBCCBBCCBBCCBBCCBBCCBBCCBBCCBBBCBBBCBBBCBBBCBBBCBBBCBBBCBBBCBBBBBBBBCCCCCCCCCCCCCCCCCCCCCCC"
MONTHS = "فروردین اردیبهشت خرداد تیر مرداد شهریور مهر آبان آذر دی بهمن اسفند".split()


def new_year(year):
    if not 1300 <= year <= 1501:
        raise ValueError("Persian year outside verified range.")
    return date(year + 621, 3, 19 + ord(_ANCHORS[year-1300]) - ord("A"))


def civil_date(year, month=1, day=1):
    if year > 1500 or not 1 <= month <= 12:
        raise ValueError("Unsupported Persian date.")
    start = new_year(year)
    days = 31 if month <= 6 else 30
    if month == 12:
        days = (new_year(year+1)-start).days - 336
    if not 1 <= day <= days:
        raise ValueError("Invalid Persian day.")
    offset = min(month-1, 6)*31 + max(month-7, 0)*30
    return start + timedelta(days=offset + day - 1)
