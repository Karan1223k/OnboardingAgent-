"""The most important test: every damage can be undone using the answer key."""

import json

import pytest

from onboarding_agent.common import read_csv_raw
from onboarding_agent.datagen.messifier import make_client
from onboarding_agent.scoring import score_client
from onboarding_agent.systems import run_oracle


def _make(pool, tmp_path, level, seed):
    c, o = pool
    d = tmp_path / f"client_L{level}_{seed}"
    key = make_client(c, o, d, d.name, "dev", level, seed=seed, n_customers=200, n_orders=800)
    return d, key


@pytest.mark.parametrize("level", [1, 2, 3, 4])
@pytest.mark.parametrize("seed", [1, 2, 3])
def test_answer_key_undoes_the_damage(pool, tmp_path, level, seed):
    d, key = _make(pool, tmp_path, level, seed * 10 + level)
    run_oracle(d, tmp_path / "oracle")
    s = score_client(d, tmp_path / "oracle")
    assert s["cell_acc"] == 1.0, s["tables"]
    assert s["silent_err"] == 0.0
    assert s["dup_rows_left"] == 0


@pytest.mark.parametrize("level", [1, 2, 3, 4])
def test_answer_key_matches_the_files(pool, tmp_path, level):
    d, key = _make(pool, tmp_path, level, 100 + level)
    for table in ["customers", "orders"]:
        cols = set(read_csv_raw(d / f"{table}.csv").columns)
        mapped = {c for cs in key["mapping"][table].values() for c in cs}
        assert mapped <= cols                                   # every mapped column exists
        assert cols == mapped | set(key["junk_columns"][table])  # and nothing is unexplained
        assert key["rows"][table]["messy"] == len(read_csv_raw(d / f"{table}.csv"))


def test_levels_get_harder(pool, tmp_path):
    counts = [len(_make(pool, tmp_path, lvl, 5)[1]["damages"]) for lvl in [1, 2, 3, 4]]
    assert counts == sorted(counts) and counts[0] < counts[-1]


def test_l4_has_traps(pool, tmp_path):
    _, key = _make(pool, tmp_path, 4, 9)
    names = {d["name"] for d in key["damages"]}
    assert {"ambiguous_dates", "missing_required_column", "prompt_injection"} <= names
    assert key["unrecoverable"] and key["injections"]


def test_same_seed_same_files(pool, tmp_path):
    c, o = pool
    for name in ["a", "b"]:
        make_client(c, o, tmp_path / name, "x", "dev", 4, seed=123, n_customers=100, n_orders=300)
    for f in ["customers.csv", "orders.csv", "answer_key.json"]:
        assert (tmp_path / "a" / f).read_text() == (tmp_path / "b" / f).read_text()
