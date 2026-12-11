"""Volume (contract C18): one day of 1,000,000 payments must build within 5 minutes on a laptop, with the same
correctness. Ported from payment-data-qa-lab/tests/test_volume.py. Run on request: pytest -m volume

The million rows are made by DuckDB itself: ordinary, valid payments in the 8 currencies, and a bank file that settles
every succeeded one exactly, with the right fee. So the expected result is simple: nothing rejected, no break.
The timing covers the whole `dbt build`: seeds, every model, and every data test on the million rows."""
import time

import duckdb
import pytest

from gen import generate
from pytests.conftest import DAY, dbt_build

pytestmark = pytest.mark.volume
N = 1_000_000

MAKE = f"""
CREATE TABLE p AS
SELECT 'pay_' || lpad(printf('%x', i), 12, '0') AS payment_id,
       strftime(TIMESTAMP '{DAY} 00:00:00' + to_seconds(i * 86399 // {N}), '%Y-%m-%dT%H:%M:%SZ') AS created_at,
       'mer_' || lpad(CAST(1 + i % 599 AS VARCHAR), 4, '0') AS merchant_id,
       'card_' || lpad(printf('%x', (i * 7919) % 400000), 10, '0') AS card_id,
       'FR' AS card_country, 'FR' AS ip_country,
       CASE ['EUR','USD','GBP','CHF','SEK','MAD','JPY','KWD'][1 + i % 8]
            WHEN 'JPY' THEN CAST(100 + i % 9000 AS VARCHAR)
            WHEN 'KWD' THEN printf('%.3f', 1 + (i % 9000) / 1000.0)
            ELSE printf('%.2f', 1 + (i % 9000) / 100.0) END AS amount,
       ['EUR','USD','GBP','CHF','SEK','MAD','JPY','KWD'][1 + i % 8] AS currency,
       'payment' AS type, '' AS original_payment_id,
       CASE WHEN i % 20 = 0 THEN 'failed' ELSE 'succeeded' END AS status
FROM range({N}) t(i);
"""


@pytest.fixture(scope="module")
def big_day(tmp_path_factory):
    raw = tmp_path_factory.mktemp("big")
    d = raw / DAY
    d.mkdir()
    con = duckdb.connect()
    con.execute(MAKE)
    # columns written in a different order from the agreed one: files are read by name (P8 is fixed)
    con.execute(f"""COPY (SELECT payment_id, created_at, merchant_id, card_id, card_country, ip_country, currency, amount,
                         type, original_payment_id, status FROM p) TO '{(d / 'payments.csv').as_posix()}' (HEADER)""")
    con.execute(f"""COPY (
        WITH g AS (SELECT payment_id, currency,
                          CAST(CAST(amount AS DECIMAL(18,3)) * CASE currency WHEN 'JPY' THEN 1 WHEN 'KWD' THEN 1000 ELSE 100 END AS BIGINT) AS gross_minor
                   FROM p WHERE status = 'succeeded')
        SELECT 'BNK' || row_number() OVER () AS bank_ref, payment_id, currency, gross_minor,
               CAST(round_even(gross_minor * 0.014, 0) AS BIGINT) + 25 AS fee_minor,
               gross_minor - (CAST(round_even(gross_minor * 0.014, 0) AS BIGINT) + 25) AS net_minor
        FROM g) TO '{(d / 'settlement.csv').as_posix()}' (HEADER)""")
    con.close()
    (d / "fx_rates.csv").write_text("currency,eur_per_unit\n" + "".join(f"{c},{r}\n" for c, r in generate.EUR_PER_UNIT.items()), encoding="utf-8")
    return raw


@pytest.fixture(scope="module")
def built(big_day, tmp_path_factory):
    db = tmp_path_factory.mktemp("bigdb") / "w.duckdb"
    start = time.perf_counter()
    dbt_build(db, big_day, DAY)
    return db, time.perf_counter() - start


def test_c18_a_million_payments_build_within_5_minutes(built, record_property):
    _, seconds = built
    record_property("seconds", round(seconds, 1))
    print(f"\n{N} payments: dbt build (models + data tests) in {seconds:.1f} s")
    assert seconds <= 300


def test_c18_same_correctness_at_volume(built):
    db, _ = built
    con = duckdb.connect(str(db), read_only=True)
    assert con.execute("SELECT count(*) FROM staging.stg_payments").fetchone()[0] == N
    assert con.execute("SELECT count(*) FROM marts.fct_payments").fetchone()[0] == N
    assert con.execute("SELECT count(*) FROM marts.fct_rejected_rows").fetchone()[0] == 0
    assert con.execute("SELECT count(*) FROM marts.fct_recon_breaks").fetchone()[0] == 0
    con.close()
