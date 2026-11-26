import pandas as pd

from onboarding_agent.common import load_schema
from onboarding_agent.validator import validate


def _good(pool):
    c, o = pool
    return {"customers": c.copy(), "orders": o.copy()}


def _checks(report):
    return {(i.table, i.column, i.check) for i in report.errors}


def test_clean_truth_passes(pool):
    r = validate(_good(pool), load_schema())
    assert r.passed, r.to_text()


def test_catches_bad_values(pool):
    t = _good(pool)
    c, o = t["customers"], t["orders"]
    c.loc[0, "date_of_birth"] = "03/04/1990"         # wrong format
    c.loc[1, "date_of_birth"] = "2090-01-01"         # out of range
    c.loc[2, "email"] = "not-an-email"
    c.loc[3, "country_code"] = "United Kingdom"
    c.loc[4, "full_name"] = ""                       # required
    o.loc[0, "currency"] = "£"
    o.loc[1, "amount"] = "-5.00"
    o.loc[2, "customer_id"] = "C99999999"            # customer doesn't exist
    t["customers"] = pd.concat([c, c.iloc[[5]]])     # duplicate id
    r = validate(t, load_schema())
    found = _checks(r)
    for expected in [
        ("customers", "date_of_birth", "type"), ("customers", "date_of_birth", "range"),
        ("customers", "email", "type"), ("customers", "country_code", "type"),
        ("customers", "full_name", "required"), ("customers", "customer_id", "unique"),
        ("orders", "currency", "allowed"), ("orders", "amount", "range"),
        ("orders", "customer_id", "foreign_key"),
    ]:
        assert expected in found, (expected, r.to_text())
    assert "Examples: '03/04/1990'" in r.to_text()


def test_missing_column_and_row_accounting(pool):
    t = _good(pool)
    t["orders"] = t["orders"].drop(columns=["status"])
    acc = {"orders": {"rows_in": len(t["orders"]) + 10, "rows_out": len(t["orders"]), "dropped": {"duplicate": 4}}}
    found = _checks(validate(t, load_schema(), acc))
    assert ("orders", "status", "missing_column") in found
    assert ("orders", "*", "row_accounting") in found       # 6 rows vanished without a reason


def test_dropping_everything_or_too_much_fails(pool):
    """Lesson from dev client_04: the AI 'passed' by dropping every row, with a reason for each."""
    c, o = pool
    empty = {"customers": c.iloc[0:0], "orders": o.iloc[0:0]}
    acc = {"customers": {"rows_in": len(c), "rows_out": 0, "dropped": {"missing id": len(c)}},
           "orders": {"rows_in": len(o), "rows_out": 0, "dropped": {"missing id": len(o)}}}
    found = _checks(validate(empty, load_schema(), acc))
    assert ("customers", "*", "empty_output") in found and ("orders", "*", "empty_output") in found

    t = _good(pool)
    n = len(t["customers"])
    acc = {"customers": {"rows_in": n + 50, "rows_out": n, "dropped": {"bad date": 50}}}
    assert ("customers", "*", "too_many_dropped") in _checks(validate(t, load_schema(), acc))
    acc = {"customers": {"rows_in": n + 50, "rows_out": n, "dropped": {"duplicate": 50}}}   # duplicates are fine
    assert validate(t, load_schema(), acc).passed
