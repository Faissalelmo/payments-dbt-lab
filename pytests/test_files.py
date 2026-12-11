"""File changes: contract C19, C20. Ported from payment-data-qa-lab/tests/test_files.py.
Tests for finding P8 (values loaded into the wrong columns) were strict expected failures there: they must pass here."""
import csv

import duckdb
import pytest

from gen import generate
from pytests.conftest import DAY, FIELDS, BuildFailed, dbt_build, payment, rows

ROWS = [payment("pay_00000000c001", amount="10.00", card="card_00000000c1"),
        payment("pay_00000000c002", amount="25.50", currency="USD", card="card_00000000c2", card_country="US", ip_country="FR")]


def write_raw(tmp_path, header, data, newline="\n", bom=False, quote=csv.QUOTE_MINIMAL):
    raw = tmp_path / "raw"
    d = raw / DAY
    d.mkdir(parents=True, exist_ok=True)
    with open(d / "payments.csv", "w", newline="", encoding="utf-8-sig" if bom else "utf-8") as f:
        w = csv.writer(f, lineterminator=newline, quoting=quote)
        w.writerow(header)
        for r in data:
            w.writerow([r.get(h, "") for h in header])
    (d / "settlement.csv").write_text("bank_ref,payment_id,currency,gross_minor,fee_minor,net_minor\n", encoding="utf-8")
    (d / "fx_rates.csv").write_text("currency,eur_per_unit\n" + "".join(f"{c},{r}\n" for c, r in generate.EUR_PER_UNIT.items()), encoding="utf-8")
    return raw


def load(tmp_path, raw):
    db = tmp_path / "w.duckdb"
    try:
        dbt_build(db, raw, DAY)
    except BuildFailed as e:  # a clear stop is allowed by C19
        return "stopped", str(e)
    con = duckdb.connect(str(db), read_only=True)
    out = rows(con, "SELECT payment_id, card_id, currency, amount_minor, card_country, ip_country FROM marts.fct_payments ORDER BY payment_id")
    con.close()
    return "loaded", out


EXPECTED = [{"payment_id": "pay_00000000c001", "card_id": "card_00000000c1", "currency": "EUR", "amount_minor": 1000, "card_country": "FR", "ip_country": "FR"},
            {"payment_id": "pay_00000000c002", "card_id": "card_00000000c2", "currency": "USD", "amount_minor": 2550, "card_country": "US", "ip_country": "FR"}]


def test_agreed_columns_load_correctly(tmp_path):
    assert load(tmp_path, write_raw(tmp_path, FIELDS, ROWS)) == ("loaded", EXPECTED)


def test_c19_swapped_columns_are_read_by_name(tmp_path):
    """FIXED P8: card and internet country were silently exchanged."""
    header = FIELDS.copy()
    i, j = header.index("card_country"), header.index("ip_country")
    header[i], header[j] = header[j], header[i]
    assert load(tmp_path, write_raw(tmp_path, header, ROWS)) == ("loaded", EXPECTED)


def test_c19_extra_column_is_ignored(tmp_path):
    assert load(tmp_path, write_raw(tmp_path, FIELDS + ["risk_score"], ROWS)) == ("loaded", EXPECTED)


@pytest.mark.parametrize("change", ["missing column", "renamed column"])
def test_c19_missing_or_renamed_column_stops_the_load(change, tmp_path):
    """FIXED P8 (renamed): every card country loaded as empty and rule R2 silently stopped working."""
    header = FIELDS.copy()
    if change == "missing column":
        header.remove("ip_country")
    else:
        header[header.index("card_country")] = "issuer_country"
    status, message = load(tmp_path, write_raw(tmp_path, header, ROWS))
    assert status == "stopped" and "missing_columns" in message, message


@pytest.mark.parametrize("variant", ["windows line endings", "byte order mark", "every field quoted"])
def test_c20_harmless_variations_load_the_same(variant, tmp_path):
    kw = {"windows line endings": {"newline": "\r\n"}, "byte order mark": {"bom": True},
          "every field quoted": {"quote": csv.QUOTE_ALL}}[variant]
    assert load(tmp_path, write_raw(tmp_path, FIELDS, ROWS, **kw)) == ("loaded", EXPECTED)


def test_c20_header_only_file_loads_nothing_without_error(tmp_path):
    assert load(tmp_path, write_raw(tmp_path, FIELDS, [])) == ("loaded", [])
