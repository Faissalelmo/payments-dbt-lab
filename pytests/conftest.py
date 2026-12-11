"""Shared set-up: the generated day built by `dbt build` into a fresh database, the answer key, and a helper that
builds handmade files. The tests are ported from payment-data-qa-lab, where they found 8 bugs in the first pipeline.

dbt runs in-process (dbtRunner); each build gets its own DuckDB file and raw folder."""
import csv
import json
import os
import pathlib
import sys

import duckdb
import pytest
from dbt.cli.main import dbtRunner

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from gen import generate  # noqa: E402

DAY = "2026-12-07"
RAW = ROOT / "data" / "raw"
EXPONENT = generate.EXPONENT
FIELDS = generate.FIELDS
SETTLEMENT_FIELDS = ["bank_ref", "payment_id", "currency", "gross_minor", "fee_minor", "net_minor"]


class BuildFailed(Exception):
    pass


def release_duckdb():
    """dbt-duckdb keeps its database open between in-process runs; close it so the tests can open the file."""
    from dbt.adapters.duckdb.connections import DuckDBConnectionManager as M
    with M._LOCK:
        if M._ENV is not None:
            M._ENV.close()
            M._ENV = None


def dbt_build(db_path, raw_dir, day=DAY, full_refresh=False, select=None):
    """Runs dbt build (data tests included, unit tests excluded: they run in CI's plain dbt build)."""
    os.environ["DBT_DUCKDB_PATH"] = str(db_path)
    args = ["build", "--project-dir", str(ROOT), "--profiles-dir", str(ROOT), "--quiet",
            "--exclude-resource-type", "unit_test",
            "--vars", json.dumps({"raw_dir": pathlib.Path(raw_dir).as_posix(), "day": day})]
    if full_refresh:
        args.append("--full-refresh")
    if select:
        args += ["--select", select]
    try:
        res = dbtRunner().invoke(args)
    finally:
        release_duckdb()
    if not res.success:
        failed = [f"{r.node.name}: {r.status} {r.message}" for r in (res.result or []) if str(r.status) in ("error", "fail")]
        raise BuildFailed(failed or str(res.exception))
    return res


@pytest.fixture(scope="session")
def raw_dir():
    if not (RAW / DAY / "answer_key.json").exists():
        generate.write(DAY, 20000, 7, RAW / DAY)
    return RAW


@pytest.fixture(scope="session")
def db(raw_dir, tmp_path_factory):
    path = tmp_path_factory.mktemp("warehouse") / "w.duckdb"
    dbt_build(path, raw_dir, DAY)
    return path


@pytest.fixture(scope="session")
def con(db):
    c = duckdb.connect(str(db), read_only=True)
    yield c
    c.close()


@pytest.fixture(scope="session")
def key(raw_dir):
    return json.loads((raw_dir / DAY / "answer_key.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def raw_rows(raw_dir):
    with open(raw_dir / DAY / "payments.csv", encoding="utf-8") as f:
        return list(csv.DictReader(f))


@pytest.fixture(scope="session")
def fx(raw_dir):
    with open(raw_dir / DAY / "fx_rates.csv", encoding="utf-8") as f:
        return {r["currency"]: r["eur_per_unit"] for r in csv.DictReader(f)}


def rows(con, sql, *params):
    cur = con.execute(sql, list(params))
    names = [d[0] for d in cur.description]
    return [dict(zip(names, r)) for r in cur.fetchall()]


def payment(pid, created_at="2026-12-07T10:00:00Z", amount="10.00", currency="EUR", card="card_aaaaaaaaaa",
            merchant="mer_0001", card_country="FR", ip_country="FR", type_="payment", original="", status="succeeded"):
    """One handmade payments.csv row."""
    return {"payment_id": pid, "created_at": created_at, "merchant_id": merchant, "card_id": card,
            "card_country": card_country, "ip_country": ip_country, "amount": amount, "currency": currency,
            "type": type_, "original_payment_id": original, "status": status}


def write_day(raw, day, payments, settlement=()):
    d = raw / day
    d.mkdir(parents=True, exist_ok=True)
    with open(d / "payments.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, FIELDS)
        w.writeheader()
        w.writerows(payments)
    with open(d / "settlement.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, SETTLEMENT_FIELDS)
        w.writeheader()
        w.writerows(settlement)
    (d / "fx_rates.csv").write_text("currency,eur_per_unit\n" + "".join(f"{c},{r}\n" for c, r in generate.EUR_PER_UNIT.items()),
                                    encoding="utf-8")
    return d


@pytest.fixture
def run_files(tmp_path):
    """Builds handmade rows with dbt; returns an open read-only connection."""
    def go(payments, settlement=(), day=DAY):
        raw = tmp_path / "raw"
        write_day(raw, day, payments, settlement)
        db = tmp_path / "w.duckdb"
        dbt_build(db, raw, day)
        return duckdb.connect(str(db), read_only=True)
    return go
