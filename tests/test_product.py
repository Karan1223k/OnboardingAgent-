"""Chunk 3: onboard -> approve -> load -> recipe -> next month (and drift)."""

import sqlite3

import pytest

import onboarding_agent.product as product
from onboarding_agent.datagen.messifier import make_client, make_next_month
from onboarding_agent.recipes import apply_recipe, check_drift
from onboarding_agent.common import read_json


@pytest.fixture
def world(pool, tmp_path, monkeypatch):
    monkeypatch.setattr(product, "DB", tmp_path / "warehouse.db")
    monkeypatch.setattr(product, "RECIPES", tmp_path / "recipes")
    monkeypatch.setattr(product, "ROOT", tmp_path)
    c, o = pool
    d = tmp_path / "client_files"
    make_client(c, o, d, "client_77", "dev", 2, seed=77, n_customers=150, n_orders=500)
    return c, o, d, tmp_path


def _oracle_like_onboard(world, monkeypatch):
    """Onboard with the mock AI but answers that make the data pass: we test the product flow, not the AI."""
    c, o, d, tmp = world
    said = []
    result = product.onboard(d, "acme", backend="mock", ask=lambda p: "", say=said.append, auto_approve=True)
    return result, said


def test_onboard_writes_report_and_only_loads_valid_data(world, monkeypatch):
    c, o, d, tmp = world
    result, said = _oracle_like_onboard(world, monkeypatch)
    run_dir = tmp / "outputs" / "onboard" / "acme"
    reports = list(run_dir.rglob("report.html"))
    assert reports and "Data onboarding report" in reports[0].read_text()
    db = tmp / "warehouse.db"
    if result["loaded"]:
        con = sqlite3.connect(db)
        assert con.execute("SELECT COUNT(*) FROM customers WHERE client_id='acme'").fetchone()[0] > 0
        assert (tmp / "recipes" / "acme" / "recipe.json").exists()
    else:
        assert not db.exists()                         # failed checks -> nothing loaded
        assert any("can't be loaded" in s for s in said)


def test_loader_is_all_or_nothing(tmp_path, pool):
    from onboarding_agent.loader import load
    c, o = pool
    db = tmp_path / "w.db"
    load("acme", {"customers": c, "orders": o}, db, validation_passed=True)
    load("acme", {"customers": c.head(10), "orders": o.head(10)}, db, validation_passed=True)   # replaces, not appends
    con = sqlite3.connect(db)
    assert con.execute("SELECT COUNT(*) FROM customers").fetchone()[0] == 10
    with pytest.raises(ValueError):
        load("acme", {"customers": c, "orders": o}, db, validation_passed=False)
    broken = {"customers": c.head(5), "orders": o.head(5).drop(columns=["status"])}            # fails halfway
    with pytest.raises(Exception):
        load("acme", broken, db, validation_passed=True)
    assert con.execute("SELECT COUNT(*) FROM customers").fetchone()[0] == 10                   # rolled back


def test_recipe_next_month_and_drift(world, tmp_path):
    from onboarding_agent.ai.agent import run_ai
    from onboarding_agent.ai.llm import MockLLM
    from onboarding_agent.recipes import save_recipe
    from onboarding_agent.systems import read_messy
    c, o, d, tmp = world
    run_ai(d, tmp / "run", MockLLM(), "agent")
    rd = save_recipe(tmp / "run", read_messy(d), tmp / "recipe", "client_77")

    nm = tmp / "next"
    make_next_month(c, o, d, nm, n_customers=150, n_orders=500)
    assert check_drift(read_json(rd / "recipe.json"), read_messy(nm)) == []        # same client, same format
    st = apply_recipe(rd, read_messy(nm), tmp / "out_next")
    assert st["status"] in ("passed", "failed_validation") and st["ai_calls"] == 0

    nd = tmp / "next_drift"
    make_next_month(c, o, d, nd, drift=True, n_customers=150, n_orders=500)
    st = apply_recipe(rd, read_messy(nd), tmp / "out_drift")
    assert st["status"] == "drift_detected" and st["drift"]
