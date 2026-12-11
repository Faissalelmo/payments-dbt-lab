"""Money: contract C2, C8 (G4), C9 to C14. Ported from payment-data-qa-lab/tests/test_money.py.
Amounts are recalculated in Python with Decimal (a test oracle), independently of the SQL.
Tests for findings P3, P4, P5 and P6 were strict expected failures there: they must pass here."""
import hashlib
from decimal import ROUND_HALF_EVEN, Decimal

import duckdb
import pytest

from gen import generate
from pytests.conftest import DAY, EXPONENT, dbt_build, payment, rows

BREAK_OF = {"not_settled_by_bank": "missing in bank", "bank_amount_off_by_one": "amount differs",
            "settled_but_unknown": "missing in our data", "settled_but_failed": "bank settled a failed payment"}
MARTS = ("fct_payments", "fct_rejected_rows", "fct_settlement", "fct_recon_breaks", "fct_fraud_flags")


def expected_minor(amount, currency):
    return int(Decimal(amount).scaleb(EXPONENT[currency]))


def expected_eur_cents(amount, currency, fx):
    return int((Decimal(amount) * Decimal(fx[currency]) * 100).quantize(Decimal(1), ROUND_HALF_EVEN))


@pytest.fixture(scope="module")
def clean_with_raw(con, raw_rows):
    raw = {r["payment_id"]: r for r in raw_rows}
    return [(r, raw[r["payment_id"]]) for r in rows(con, "SELECT payment_id, currency, amount_minor, amount_eur_cents FROM marts.fct_payments")]


def test_c9_minor_units_are_exact(clean_with_raw):
    wrong = [(c["payment_id"], r["amount"], r["currency"], c["amount_minor"]) for c, r in clean_with_raw
             if c["amount_minor"] != expected_minor(r["amount"], r["currency"])]
    assert wrong == []


def test_c10_euro_cents_are_rounded_half_to_even(clean_with_raw, fx):
    """FIXED P3: the first pipeline was 1 cent too high on 58 rows."""
    wrong = [(c["payment_id"], r["amount"], r["currency"], c["amount_eur_cents"], expected_eur_cents(r["amount"], r["currency"], fx))
             for c, r in clean_with_raw if c["amount_eur_cents"] != expected_eur_cents(r["amount"], r["currency"], fx)]
    assert wrong == [], f"{len(wrong)} rows differ, for example {wrong[:3]}"


def test_c10_the_day_has_rows_at_an_exact_half_cent(clean_with_raw, fx):
    """The rounding test above is only meaningful if some rows end in exactly half a cent."""
    halves = [r for _, r in clean_with_raw if (Decimal(r["amount"]) * Decimal(fx[r["currency"]]) * 100) % 1 == Decimal("0.5")]
    assert len(halves) > 50


def test_c12_reconciliation_finds_exactly_the_planted_differences(con, key):
    want = {(i, BREAK_OF[name]) for name in BREAK_OF for i in key["defects"][name]["ids"]}
    got = {(r["payment_id"], r["kind"]) for r in rows(con, "SELECT payment_id, kind FROM marts.fct_recon_breaks")}
    assert got == want, {"missed": want - got, "extra": got - want}


def test_c12_amount_break_shows_both_amounts(con):
    for r in rows(con, "SELECT * FROM marts.fct_recon_breaks WHERE kind = 'amount differs'"):
        assert r["expected_minor"] - r["bank_minor"] == 1, r


def test_c14_matched_totals_are_equal_per_currency(con):
    got = rows(con, """
        WITH m AS (SELECT c.currency, CASE WHEN c.payment_type = 'refund' THEN -c.amount_minor ELSE c.amount_minor END AS ours, s.gross_minor
                   FROM marts.fct_payments c JOIN marts.fct_settlement s USING (load_day, payment_id)
                   WHERE c.day = ? AND c.status = 'succeeded'
                     AND c.payment_id NOT IN (SELECT payment_id FROM marts.fct_recon_breaks))
        SELECT currency, sum(ours) AS ours, sum(gross_minor) AS bank FROM m GROUP BY currency""", DAY)
    assert got and all(r["ours"] == r["bank"] for r in got), got


def test_c13_wrong_bank_fee_is_reported(run_files):
    """FIXED P4: the bank's fee was never checked."""
    con = run_files([payment("pay_0000000000f1", amount="100.00"), payment("pay_0000000000f2", amount="100.00")],
                    [{"bank_ref": "B1", "payment_id": "pay_0000000000f1", "currency": "EUR", "gross_minor": 10000, "fee_minor": 165, "net_minor": 9835},
                     {"bank_ref": "B2", "payment_id": "pay_0000000000f2", "currency": "EUR", "gross_minor": 10000, "fee_minor": 999, "net_minor": 9001}])
    got = rows(con, "SELECT payment_id, kind FROM marts.fct_recon_breaks")
    assert got == [{"payment_id": "pay_0000000000f2", "kind": "fee differs"}], got


def test_c8_g4_only_the_refund_that_goes_over_is_rejected(run_files):
    """FIXED P5: all refunds of the payment were rejected."""
    con = run_files([payment("pay_0000000000a1", amount="100.00"),
                     payment("pay_0000000000a2", created_at="2026-12-07T11:00:00Z", amount="60.00", type_="refund", original="pay_0000000000a1"),
                     payment("pay_0000000000a3", created_at="2026-12-07T12:00:00Z", amount="50.00", type_="refund", original="pay_0000000000a1")])
    assert rows(con, "SELECT payment_id, reason FROM marts.fct_rejected_rows") == [{"payment_id": "pay_0000000000a3", "reason": "refund larger than payment"}]


def test_c8_refunds_that_add_up_exactly_are_accepted(run_files):
    con = run_files([payment("pay_0000000000b1", amount="100.00"),
                     payment("pay_0000000000b2", created_at="2026-12-07T11:00:00Z", amount="60.00", type_="refund", original="pay_0000000000b1"),
                     payment("pay_0000000000b3", created_at="2026-12-07T12:00:00Z", amount="40.00", type_="refund", original="pay_0000000000b1")])
    assert rows(con, "SELECT count(*) AS n FROM marts.fct_rejected_rows") == [{"n": 0}]


def fingerprint(path, day=None):
    c = duckdb.connect(str(path), read_only=True)
    out = {}
    for t in MARTS:
        where = f"WHERE load_day = DATE '{day}'" if day else ""
        data = sorted(map(str, c.execute(f"SELECT * FROM marts.{t} {where}").fetchall()))
        out[t] = (len(data), hashlib.sha256("\n".join(data).encode()).hexdigest()[:16])
    c.close()
    return out


def test_c2_running_the_day_again_changes_nothing(raw_dir, tmp_path):
    db = tmp_path / "w.duckdb"
    dbt_build(db, raw_dir, DAY)
    first = fingerprint(db)
    dbt_build(db, raw_dir, DAY)
    assert fingerprint(db) == first


@pytest.fixture(scope="module")
def two_days(raw_dir, tmp_path_factory):
    """Day 1 (the generated day) and a smaller day 2 from another seed, in one raw folder."""
    raw = tmp_path_factory.mktemp("two_days")
    import shutil
    shutil.copytree(raw_dir / DAY, raw / DAY)
    generate.write("2026-12-08", 3000, 8, raw / "2026-12-08")
    return raw


def test_c2_rerun_after_the_next_day_changes_nothing_for_the_day(two_days, tmp_path):
    """FIXED P6: after the next day was loaded, re-running a day added 3 'missing in bank' breaks to it."""
    db = tmp_path / "w.duckdb"
    dbt_build(db, two_days, DAY)
    dbt_build(db, two_days, "2026-12-08")
    before = fingerprint(db)
    dbt_build(db, two_days, DAY)
    assert fingerprint(db) == before


def test_incremental_loads_equal_a_full_rebuild(two_days, tmp_path):
    """Loading day by day (incremental) gives the same tables as one full rebuild of every day."""
    day_by_day, full = tmp_path / "a.duckdb", tmp_path / "b.duckdb"
    dbt_build(day_by_day, two_days, DAY)
    dbt_build(day_by_day, two_days, "2026-12-08")
    dbt_build(full, two_days, "*", full_refresh=True)
    assert fingerprint(day_by_day) == fingerprint(full)


def test_a_day_load_leaves_other_days_untouched(two_days, tmp_path):
    db = tmp_path / "w.duckdb"
    dbt_build(db, two_days, DAY)
    day1 = fingerprint(db, DAY)
    dbt_build(db, two_days, "2026-12-08")
    assert fingerprint(db, DAY) == day1 and fingerprint(db, "2026-12-08")["fct_payments"][0] > 0


def test_c8_refunds_count_across_days(tmp_path):
    """A refund in a later file is checked against the payment and the refunds already loaded."""
    from pytests.conftest import write_day
    raw = tmp_path / "raw"
    write_day(raw, DAY, [payment("pay_0000000000d1", amount="100.00"),
                         payment("pay_0000000000d2", created_at="2026-12-07T11:00:00Z", amount="70.00", type_="refund", original="pay_0000000000d1")])
    write_day(raw, "2026-12-08", [payment("pay_0000000000d3", created_at="2026-12-08T09:00:00Z", amount="30.00", type_="refund", original="pay_0000000000d1"),
                                  payment("pay_0000000000d4", created_at="2026-12-08T10:00:00Z", amount="0.01", type_="refund", original="pay_0000000000d1")])
    db = tmp_path / "w.duckdb"
    dbt_build(db, raw, DAY)
    dbt_build(db, raw, "2026-12-08")
    con = duckdb.connect(str(db), read_only=True)
    assert rows(con, "SELECT payment_id, reason FROM marts.fct_rejected_rows") == [{"payment_id": "pay_0000000000d4", "reason": "refund larger than payment"}]
    con.close()
