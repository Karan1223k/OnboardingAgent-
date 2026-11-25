"""The helper library: small, well-tested functions that turn ONE messy value into ONE clean value.

Every function follows the same rule: if it can't be sure, it returns None (missing) instead of
guessing. Guessing is how silent errors happen.

Used by: the no-AI baseline, the oracle (perfect cleaner used for testing), and, in Chunk 2,
the AI-written cleaning code.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date

# ---------------------------------------------------------------------------
# Missing values
# ---------------------------------------------------------------------------

# Ways people write "missing" in exports. Compared case-insensitively after trimming spaces.
NULL_TOKENS = {
    "", "n/a", "na", "n.a.", "null", "none", "nan", "nil", "-", "--", "?", "unknown",
    "missing", "#n/a", "not available", "(blank)",
}


def is_null(value) -> bool:
    """True for real missing values (None/NaN) and fake ones like 'N/A', '-', 'unknown'."""
    if value is None:
        return True
    if isinstance(value, float) and value != value:  # NaN
        return True
    return str(value).strip().lower() in NULL_TOKENS


def _text(value) -> str | None:
    """Trimmed string, or None if the value means 'missing'."""
    if is_null(value):
        return None
    return re.sub(r"\s+", " ", str(value).strip())


# ---------------------------------------------------------------------------
# Dates
# ---------------------------------------------------------------------------

MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6, "jul": 7, "aug": 8,
    "sep": 9, "sept": 9, "oct": 10, "nov": 11, "dec": 12,
}
MONTH_ABBR = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

_TIME_SUFFIX = re.compile(r"[ T]\d{1,2}:\d{2}(:\d{2}(\.\d+)?)?\s*(am|pm|z)?$", re.I)
_YMD = re.compile(r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})$")           # 1990-04-03, 1990/04/03
_XXY = re.compile(r"^(\d{1,2})[-/.](\d{1,2})[-/.](\d{2}|\d{4})$")     # 03/04/1990, 3.4.90
_COMPACT = re.compile(r"^(\d{4})(\d{2})(\d{2})$")                     # 19900403
_D_MON_Y = re.compile(r"^(\d{1,2})[ -]([A-Za-z]{3,9})\.?[ ,-]+(\d{4})$")  # 3 Apr 1990, 03-Apr-1990
_MON_D_Y = re.compile(r"^([A-Za-z]{3,9})\.? (\d{1,2}),? (\d{4})$")         # Apr 3, 1990


def _year(y: str) -> int:
    """4-digit year as is. 2-digit year: 00-30 -> 2000s, 31-99 -> 1900s (fits this project's data)."""
    n = int(y)
    if len(y) == 4:
        return n
    return 2000 + n if n <= 30 else 1900 + n


def _make(y: int, m: int, d: int) -> str | None:
    try:
        return date(y, m, d).isoformat()
    except ValueError:
        return None


def parse_date(value, dayfirst: bool | None = None) -> str | None:
    """Turn a messy date into 'YYYY-MM-DD', or None.

    `dayfirst` only matters for dates like 03/04/1990, where the pattern alone can't tell
    day from month:
      - True  -> read as day/month/year
      - False -> read as month/day/year
      - None  -> decide from the value itself (25/12/1990 can only be day-first);
                 if it's truly ambiguous, return None rather than guess.
    """
    s = _text(value)
    if s is None:
        return None
    s = _TIME_SUFFIX.sub("", s).strip()

    if m := _YMD.match(s):
        return _make(int(m[1]), int(m[2]), int(m[3]))
    if m := _COMPACT.match(s):
        return _make(int(m[1]), int(m[2]), int(m[3]))
    if m := _XXY.match(s):
        a, b, y = int(m[1]), int(m[2]), _year(m[3])
        if dayfirst is None:
            if a > 12 and b <= 12:
                dayfirst = True
            elif b > 12 and a <= 12:
                dayfirst = False
            elif a == b:  # 05/05/1990 reads the same either way
                dayfirst = True
            else:
                return None  # truly ambiguous: never guess
        return _make(y, b, a) if dayfirst else _make(y, a, b)
    if m := _D_MON_Y.match(s):
        mon = MONTHS.get(m[2][:4].lower()) or MONTHS.get(m[2][:3].lower())
        return _make(int(m[3]), mon, int(m[1])) if mon else None
    if m := _MON_D_Y.match(s):
        mon = MONTHS.get(m[1][:4].lower()) or MONTHS.get(m[1][:3].lower())
        return _make(int(m[3]), mon, int(m[2])) if mon else None
    return None


def looks_like_date(value) -> bool:
    """True if the value is a date under at least one reading (used by the profiler)."""
    return parse_date(value, dayfirst=True) is not None or parse_date(value, dayfirst=False) is not None


# ---------------------------------------------------------------------------
# Money and numbers
# ---------------------------------------------------------------------------

_CURRENCY_BITS = re.compile(r"[£€$¥]|\b(gbp|eur|usd|us\$|eur|pounds?|euros?|dollars?)\b", re.I)


def parse_money(value, cents: bool = False, decimal_comma: bool | None = None) -> float | None:
    """Turn '£1,234.50', '1.234,50 EUR', '(12.00)' or '123450' (cents) into a number.

    - cents=True divides by 100 (for columns stored in minor units).
    - decimal_comma=None works it out: '1.234,50' and '12,50' use a decimal comma;
      '1,234.50' and '1,234' use a thousands comma.
    """
    s = _text(value)
    if s is None:
        return None
    negative = s.startswith("(") and s.endswith(")") or s.startswith("-")
    s = _CURRENCY_BITS.sub("", s).strip("() -+").replace(" ", "").replace("'", "")
    if not s or not re.fullmatch(r"[\d.,]+", s):
        return None

    if decimal_comma is None:
        if "," in s and "." in s:
            decimal_comma = s.rfind(",") > s.rfind(".")
        elif "," in s:
            decimal_comma = bool(re.search(r",\d{1,2}$", s)) and s.count(",") == 1
        else:
            decimal_comma = False
    if decimal_comma:
        s = s.replace(".", "").replace(",", ".")
    else:
        s = s.replace(",", "")
    if s.count(".") > 1:
        return None
    try:
        n = float(s)
    except ValueError:
        return None
    if cents:
        n /= 100
    return round(-n if negative else n, 2)


def parse_number(value) -> float | None:
    """A plain number (no currency guessing beyond what parse_money does)."""
    return parse_money(value)


# ---------------------------------------------------------------------------
# Yes / no
# ---------------------------------------------------------------------------

TRUE_TOKENS = {"y", "yes", "true", "t", "1", "on", "opted in", "opt-in", "subscribed"}
FALSE_TOKENS = {"n", "no", "false", "f", "0", "off", "opted out", "opt-out", "unsubscribed"}


def parse_bool(value) -> bool | None:
    s = _text(value)
    if s is None:
        return None
    s = s.lower()
    if s in TRUE_TOKENS:
        return True
    if s in FALSE_TOKENS:
        return False
    return None


# ---------------------------------------------------------------------------
# Countries
# ---------------------------------------------------------------------------

# ISO code -> (name, ISO3, phone calling code, extra aliases)
COUNTRIES: dict[str, tuple[str, str, str, tuple[str, ...]]] = {
    "GB": ("United Kingdom", "GBR", "44", ("uk", "u.k.", "great britain", "britain", "england")),
    "IE": ("Ireland", "IRL", "353", ("eire", "republic of ireland")),
    "FR": ("France", "FRA", "33", ()),
    "DE": ("Germany", "DEU", "49", ("deutschland",)),
    "ES": ("Spain", "ESP", "34", ("espana",)),
    "NL": ("Netherlands", "NLD", "31", ("holland", "the netherlands")),
    "BE": ("Belgium", "BEL", "32", ()),
    "CH": ("Switzerland", "CHE", "41", ()),
    "PT": ("Portugal", "PRT", "351", ()),
    "AU": ("Australia", "AUS", "61", ()),
    "NO": ("Norway", "NOR", "47", ()),
    "IT": ("Italy", "ITA", "39", ()),
    "FI": ("Finland", "FIN", "358", ()),
    "CY": ("Cyprus", "CYP", "357", ()),
    "SE": ("Sweden", "SWE", "46", ()),
    "AT": ("Austria", "AUT", "43", ()),
    "DK": ("Denmark", "DNK", "45", ()),
    "JP": ("Japan", "JPN", "81", ()),
    "PL": ("Poland", "POL", "48", ()),
    "IL": ("Israel", "ISR", "972", ()),
    "US": ("United States", "USA", "1", ("usa", "u.s.a.", "u.s.", "united states of america", "america")),
    "HK": ("Hong Kong", "HKG", "852", ()),
    "SG": ("Singapore", "SGP", "65", ()),
    "IS": ("Iceland", "ISL", "354", ()),
    "CA": ("Canada", "CAN", "1", ()),
    "GR": ("Greece", "GRC", "30", ()),
    "MT": ("Malta", "MLT", "356", ()),
    "AE": ("United Arab Emirates", "ARE", "971", ("uae", "u.a.e.")),
    "ZA": ("South Africa", "ZAF", "27", ("rsa",)),
    "LB": ("Lebanon", "LBN", "961", ()),
    "LT": ("Lithuania", "LTU", "370", ()),
    "BR": ("Brazil", "BRA", "55", ("brasil",)),
    "CZ": ("Czech Republic", "CZE", "420", ("czechia",)),
    "BH": ("Bahrain", "BHR", "973", ()),
    "SA": ("Saudi Arabia", "SAU", "966", ()),
    "NG": ("Nigeria", "NGA", "234", ()),
    "KR": ("South Korea", "KOR", "82", ("korea", "republic of korea")),
    "TH": ("Thailand", "THA", "66", ()),
    "BM": ("Bermuda", "BMU", "1", ()),
}

_COUNTRY_LOOKUP: dict[str, str] = {}
for _code, (_name, _iso3, _cc, _aliases) in COUNTRIES.items():
    for _alias in (_code, _iso3, _name, *_aliases):
        _COUNTRY_LOOKUP[_alias.lower()] = _code


def normalize_country(value) -> str | None:
    """'United Kingdom', 'U.K.', 'gbr', 'gb' -> 'GB'. Unknown -> None."""
    s = _text(value)
    if s is None:
        return None
    s = s.lower()
    return _COUNTRY_LOOKUP.get(s) or _COUNTRY_LOOKUP.get(s.replace(".", ""))


def calling_code(country_code: str | None) -> str | None:
    return COUNTRIES[country_code][2] if country_code in COUNTRIES else None


# ---------------------------------------------------------------------------
# Phones, emails, names, ids, simple categories
# ---------------------------------------------------------------------------

def normalize_phone(value, country_code: str | None = None) -> str | None:
    """Any common phone style -> E.164 ('+447700900123').

    '+44 7700 900123', '0044-7700-900123' and '+44 (7700) 900123' work on their own.
    A national number like '07700 900123' needs the customer's country to add '+44'.
    """
    s = _text(value)
    if s is None:
        return None
    digits = re.sub(r"\D", "", s)
    if s.startswith("+"):
        pass
    elif digits.startswith("00"):
        digits = digits[2:]
    elif digits.startswith("0") and calling_code(country_code):
        digits = calling_code(country_code) + digits[1:]
    else:
        return None  # no country prefix and we can't tell which country: don't guess
    if not 8 <= len(digits) <= 15 or digits.startswith("0"):
        return None
    return "+" + digits


EMAIL_RE = re.compile(r"^[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}$")


def normalize_email(value) -> str | None:
    s = _text(value)
    if s is None:
        return None
    s = s.replace(" ", "").lower()
    return s if EMAIL_RE.match(s) else None


def normalize_name(value) -> str | None:
    """'  shah, PRIYA ' -> 'Priya Shah'. Names are stored in Title Case."""
    s = _text(value)
    if s is None:
        return None
    if s.count(",") == 1:  # "Last, First"
        last, first = (p.strip() for p in s.split(","))
        s = f"{first} {last}".strip()
    return s.title()


def join_name(first, last) -> str | None:
    """Combine first + last name columns into one full name."""
    parts = [p for p in (_text(first), _text(last)) if p]
    return normalize_name(" ".join(parts)) if parts else None


def normalize_id(value, prefix: str) -> str | None:
    """'12346', 'CUST-12346', 'c12346', '12346.0' -> 'C12346' (with prefix 'C')."""
    s = _text(value)
    if s is None:
        return None
    s = re.sub(r"\.0+$", "", s)  # ids that went through Excel/float: 12346.0
    digits = re.findall(r"\d+", s)
    if len(digits) != 1:
        return None
    return f"{prefix}{int(digits[0])}"


CURRENCY_ALIASES = {
    "GBP": {"gbp", "£", "pound", "pounds", "sterling", "gb pound", "pound sterling"},
    "EUR": {"eur", "€", "euro", "euros"},
    "USD": {"usd", "$", "us$", "dollar", "dollars", "us dollar"},
}


def normalize_currency(value) -> str | None:
    s = _text(value)
    if s is None:
        return None
    s = s.lower()
    for code, aliases in CURRENCY_ALIASES.items():
        if s in aliases:
            return code
    return None


STATUS_ALIASES = {
    "completed": {"completed", "complete", "done", "fulfilled", "paid", "ok"},
    "cancelled": {"cancelled", "canceled", "cancel", "void", "voided", "refunded"},
}


def normalize_status(value) -> str | None:
    s = _text(value)
    if s is None:
        return None
    s = s.lower()
    for status, aliases in STATUS_ALIASES.items():
        if s in aliases:
            return status
    return None


def ascii_fold(s: str) -> str:
    """'José' -> 'Jose' (used when building email addresses)."""
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
