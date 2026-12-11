"""Data quality: contract C1, C3 to C8, C11. Ported from payment-data-qa-lab/tests/test_quality.py.
Tests marked FIXED were strict expected failures there (findings P1, P2): they must pass here."""
import datetime as dt

import pytest

from pytests.conftest import DAY, EXPONENT, payment, rows

REASON = {
    "conflicting_duplicate": "conflicting duplicate", "unknown_currency": "unknown currency",
    "too_many_decimals": "too many decimals", "negative_amount": "amount not positive", "missing_card": "missing card",
    "refund_of_unknown_payment": "refund of unknown payment", "refund_larger_than_payment": "refund larger than payment",
}


def test_c1_every_row_ends_up_clean_or_rejected_once(con):
    raw = con.execute("SELECT count(*) FROM staging.stg_payments").fetchone()[0]
    clean = con.execute("SELECT count(*) FROM marts.fct_payments").fetchone()[0]
    rejected = con.execute("SELECT count(*) FROM marts.fct_rejected_rows").fetchone()[0]
    assert raw == clean + rejected, (raw, clean, rejected)


def test_c1_no_payment_id_is_clean_twice(con):
    assert con.execute("SELECT count(*) - count(DISTINCT payment_id) FROM marts.fct_payments").fetchone()[0] == 0


@pytest.mark.parametrize("fault", list(REASON))
def test_planted_fault_is_rejected_with_the_right_reason(fault, con, key):
    ids = key["defects"][fault]["ids"]
    got = rows(con, "SELECT payment_id, reason FROM marts.fct_rejected_rows WHERE payment_id IN (SELECT unnest(?))", ids)
    assert {r["payment_id"] for r in got} == set(ids), "some planted rows were not rejected"
    assert {r["reason"] for r in got} == {REASON[fault]}, got
    clean = con.execute("SELECT count(*) FROM marts.fct_payments WHERE payment_id IN (SELECT unnest(?))", [ids]).fetchone()[0]
    assert clean == 0


def test_c7_exact_duplicate_keeps_one_copy(con, key):
    ids = key["defects"]["exact_duplicate"]["ids"]
    assert con.execute("SELECT count(*) FROM marts.fct_payments WHERE payment_id IN (SELECT unnest(?))", [ids]).fetchone()[0] == len(ids)
    reasons = rows(con, "SELECT reason, count(*) AS n FROM marts.fct_rejected_rows WHERE payment_id IN (SELECT unnest(?)) GROUP BY reason", ids)
    assert reasons == [{"reason": "duplicate", "n": len(ids)}]


def test_nothing_is_rejected_that_was_not_planted(con, key):
    planted = {i for d in key["defects"].values() for i in d["ids"]}
    extra = rows(con, "SELECT payment_id, reason FROM marts.fct_rejected_rows WHERE payment_id NOT IN (SELECT unnest(?))", list(planted))
    assert extra == []


def test_c11_day_is_the_utc_date_of_the_moment(con, raw_rows):
    """Recomputed in Python from the raw text, for every clean row."""
    stored = {r["payment_id"]: (r["day"], r["created_at_utc"]) for r in rows(con, "SELECT payment_id, day, created_at_utc FROM marts.fct_payments")}
    wrong = []
    for r in raw_rows:
        if r["payment_id"] in stored:
            utc = dt.datetime.fromisoformat(r["created_at"]).astimezone(dt.timezone.utc)
            if stored[r["payment_id"]] != (utc.date(), utc.replace(tzinfo=None)):
                wrong.append((r["payment_id"], r["created_at"], stored[r["payment_id"]]))
    assert wrong == []


def test_g8_rows_of_another_day_keep_their_own_day(con, key):
    got = {r["payment_id"]: r["day"].isoformat() for r in rows(con, "SELECT payment_id, day FROM marts.fct_payments WHERE payment_id IN (SELECT unnest(?))", list(key["other_day"]))}
    assert got == key["other_day"]


def test_local_date_that_differs_from_utc_still_belongs_to_the_day(con, key):
    ids = key["bait"]["local_date_differs_utc_inside_day"]["ids"]
    days = {r["day"].isoformat() for r in rows(con, "SELECT day FROM marts.fct_payments WHERE payment_id IN (SELECT unnest(?))", ids)}
    assert days == {DAY}


# ---------- handmade files ----------

FIXED_P1 = ("1e3", "1E-2", " 12.50", "+5.00", "12.", ".50")   # accepted by the first pipeline (P1)


@pytest.mark.parametrize("amount", [*FIXED_P1, "12,50", "0.00", "١٢"])
def test_c5_g6_amount_must_be_plain_digits(amount, run_files):
    con = run_files([payment("pay_000000000001", amount=amount)])
    got = rows(con, "SELECT reason FROM marts.fct_rejected_rows")
    assert len(got) == 1 and got[0]["reason"] is not None, f"amount {amount!r} was accepted: {rows(con, 'SELECT * FROM marts.fct_payments')}"


@pytest.mark.parametrize("created_at", ["2026-12-07T10:00:00", "2026-12-07 10:00",   # accepted by the first pipeline (P2)
                                        "07/12/2026 10:00", "2026-12-07T25:00:00Z"])
def test_c6_g5_timestamp_needs_an_offset_and_must_be_valid(created_at, run_files):
    con = run_files([payment("pay_000000000002", created_at=created_at)])
    assert rows(con, "SELECT count(*) AS n FROM marts.fct_payments")[0]["n"] == 0, rows(con, "SELECT created_at_utc FROM marts.fct_payments")


@pytest.mark.parametrize("currency", ["eur", "EURO", "", "XXX"])
def test_c4_currency_must_be_one_of_the_8_uppercase_codes(currency, run_files):
    con = run_files([payment("pay_000000000003", currency=currency)])
    assert rows(con, "SELECT reason FROM marts.fct_rejected_rows") == [{"reason": "unknown currency"}]


@pytest.mark.parametrize("currency,amount", [("JPY", "1250"), ("KWD", "1.250"), ("EUR", "12.5"), ("EUR", "12")])
def test_c5_allowed_number_of_decimals_is_accepted(currency, amount, run_files):
    con = run_files([payment("pay_000000000004", currency=currency, amount=amount)])
    assert rows(con, "SELECT amount_minor FROM marts.fct_payments") == [{"amount_minor": int(float(amount) * 10 ** EXPONENT[currency] + 0.5)}]


def test_c8_refund_in_another_currency_is_rejected(run_files):
    con = run_files([payment("pay_00000000000a", amount="50.00"),
                     payment("pay_00000000000b", amount="20.00", currency="USD", type_="refund", original="pay_00000000000a")])
    assert rows(con, "SELECT payment_id, reason FROM marts.fct_rejected_rows") == [{"payment_id": "pay_00000000000b", "reason": "refund in another currency"}]


def test_line_no_is_the_row_line_in_the_file(con, raw_rows):
    """line_no lets someone find a rejected row in the file: it must be the real line (1 = first data line)."""
    got = {r["line_no"]: (r["payment_id"], r["amount"]) for r in rows(con, "SELECT line_no, payment_id, amount FROM staging.stg_payments")}
    want = {i: (r["payment_id"], r["amount"]) for i, r in enumerate(raw_rows, 1)}
    assert got == want
