from onboarding_agent.common import read_csv_raw
from onboarding_agent.datagen.messifier import make_client
from onboarding_agent.scoring import mapping_accuracy, score_client
from onboarding_agent.systems import fuzzy_mapping, run_baseline


def test_truth_scores_perfectly(pool, tmp_path):
    c, o = pool
    d = tmp_path / "client"
    make_client(c, o, d, "x", "dev", 3, seed=1, n_customers=150, n_orders=600)
    s = score_client(d, d / "truth")          # the truth itself as the "output"
    assert s["cell_acc"] == 1.0 and s["row_match"] == 1.0


def test_wrong_values_are_silent_errors(pool, tmp_path):
    c, o = pool
    d = tmp_path / "client"
    make_client(c, o, d, "x", "dev", 1, seed=2, n_customers=150, n_orders=600)
    out = tmp_path / "out"
    out.mkdir()
    cust = read_csv_raw(d / "truth" / "customers.csv")
    cust.loc[:9, "country_code"] = "ZZ"       # 10 wrong values
    cust.loc[10:19, "full_name"] = ""         # 10 blanks
    cust.to_csv(out / "customers.csv", index=False)
    read_csv_raw(d / "truth" / "orders.csv").to_csv(out / "orders.csv", index=False)
    t = score_client(d, out)["tables"]["customers"]
    assert t["silent"] == 10 and t["blank"] == 10


def test_mapping_accuracy():
    key = {"customers": {"full_name": ["CUST_NM"], "email": ["Mail"], "signup_date": []}}
    assert mapping_accuracy({"customers": {"full_name": ["CUST_NM"], "email": [], "signup_date": []}}, key) == round(2 / 3, 4)


def test_fuzzy_mapping_is_one_to_one():
    m = fuzzy_mapping(["Customer ID", "Customer Name", "E-mail"], ["customer_id", "full_name", "email"])
    used = [c for cs in m.values() for c in cs]
    assert len(used) == len(set(used)) and m["email"] == ["E-mail"]


def test_baseline_runs_and_is_worse_than_perfect(pool, tmp_path):
    c, o = pool
    d = tmp_path / "client"
    make_client(c, o, d, "x", "dev", 4, seed=3, n_customers=150, n_orders=600)
    run_baseline(d, tmp_path / "base")
    assert score_client(d, tmp_path / "base")["cell_acc"] < 1.0
