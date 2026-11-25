import pytest

from onboarding_agent import cleaners as C


@pytest.mark.parametrize("value,dayfirst,expected", [
    ("1990-04-03", None, "1990-04-03"),
    ("03/04/1990", True, "1990-04-03"),
    ("03/04/1990", False, "1990-03-04"),
    ("03/04/1990", None, None),            # truly ambiguous: never guess
    ("25/12/1988", None, "1988-12-25"),    # only day-first makes sense
    ("12/25/1988", None, "1988-12-25"),    # only month-first makes sense
    ("14.02.91", True, "1991-02-14"),      # 2-digit year, 31-99 -> 1900s
    ("09/12/11", True, "2011-12-09"),      # 2-digit year, 00-30 -> 2000s
    ("7 Jan 1979", None, "1979-01-07"),
    ("03-Apr-1990", None, "1990-04-03"),
    ("Jan 7, 1979", None, "1979-01-07"),
    ("19900403", None, "1990-04-03"),
    ("2011-12-09 12:50:00", None, "2011-12-09"),
    ("31/02/1990", True, None),            # no such day
    ("N/A", None, None),
])
def test_parse_date(value, dayfirst, expected):
    assert C.parse_date(value, dayfirst) == expected


@pytest.mark.parametrize("value,kwargs,expected", [
    ("£1,234.50", {}, 1234.5),
    ("1,234.50 GBP", {}, 1234.5),
    ("1.234,50", {}, 1234.5),
    ("12,50", {}, 12.5),
    ("1,234", {}, 1234.0),
    ("123450", {"cents": True}, 1234.5),
    ("(12.00)", {}, -12.0),
    ("abc", {}, None),
    ("-", {}, None),
])
def test_parse_money(value, kwargs, expected):
    assert C.parse_money(value, **kwargs) == expected


@pytest.mark.parametrize("value,country,expected", [
    ("+44 7700 900123", None, "+447700900123"),
    ("0044-7700-900123", None, "+447700900123"),
    ("+44 (7700) 900123", None, "+447700900123"),
    ("07700 900123", "GB", "+447700900123"),
    ("07700 900123", None, None),          # national number, unknown country: don't guess
    ("unknown", "GB", None),
])
def test_normalize_phone(value, country, expected):
    assert C.normalize_phone(value, country) == expected


def test_small_normalizers():
    assert C.normalize_country("U.K.") == "GB"
    assert C.normalize_country("EIRE") == "IE"
    assert C.normalize_country("usa") == "US"
    assert C.normalize_country("Narnia") is None
    assert C.normalize_name("  shah, PRIYA ") == "Priya Shah"
    assert C.join_name(" priya", "SHAH ") == "Priya Shah"
    assert C.normalize_email(" PRIYA@Mail.COM ") == "priya@mail.com"
    assert C.normalize_id("CUST-12346", "C") == "C12346"
    assert C.normalize_id("12346.0", "C") == "C12346"
    assert C.parse_bool("opted in") is True and C.parse_bool("N") is False and C.parse_bool("maybe") is None
    assert C.normalize_currency("£") == "GBP" and C.normalize_status("VOID") == "cancelled"
    assert C.is_null(" n/a ") and not C.is_null("0")
