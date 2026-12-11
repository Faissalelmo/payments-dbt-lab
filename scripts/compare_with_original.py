"""Builds the same day with the first pipeline (payment-data-qa-lab/pipeline/run.py) and with this dbt project, and
writes every difference to reports/compare_with_original.json. Each difference should be one of the 8 fixed findings.

    python scripts/compare_with_original.py --original ../payment-data-qa-lab
"""
import argparse
import importlib.util
import json
import pathlib
import sys
import tempfile
import time

import duckdb

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from pytests.conftest import dbt_build  # noqa: E402

DAY = "2026-12-07"


def load_original(path):
    spec = importlib.util.spec_from_file_location("original_pipeline", pathlib.Path(path) / "pipeline" / "run.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def q(con, sql):
    return con.execute(sql).fetchall()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--original", default=str(ROOT.parent / "payment-data-qa-lab"))
    ap.add_argument("--raw", default=str(ROOT / "data" / "raw"))
    a = ap.parse_args()
    raw = pathlib.Path(a.raw)
    tmp = pathlib.Path(tempfile.mkdtemp())

    original = load_original(a.original)
    t = time.perf_counter()
    original.run(DAY, tmp / "original.duckdb", raw / DAY)
    original_s = time.perf_counter() - t
    t = time.perf_counter()
    dbt_build(tmp / "dbt.duckdb", raw, DAY)
    dbt_s = time.perf_counter() - t

    con = duckdb.connect()
    con.execute(f"ATTACH '{(tmp / 'original.duckdb').as_posix()}' AS o (READ_ONLY)")
    con.execute(f"ATTACH '{(tmp / 'dbt.duckdb').as_posix()}' AS d (READ_ONLY)")

    out = {"day": DAY, "seconds": {"original_pipeline": round(original_s, 1), "dbt_build_with_tests": round(dbt_s, 1)}}
    out["rows"] = {
        "raw": [q(con, "SELECT count(*) FROM o.raw_payments")[0][0], q(con, "SELECT count(*) FROM d.staging.stg_payments")[0][0]],
        "clean": [q(con, "SELECT count(*) FROM o.clean_payments")[0][0], q(con, "SELECT count(*) FROM d.marts.fct_payments")[0][0]],
        "rejected": [q(con, "SELECT count(*) FROM o.rejected")[0][0], q(con, "SELECT count(*) FROM d.marts.fct_rejected_rows")[0][0]],
    }
    out["same_rejected_rows_and_reasons"] = q(con, """
        SELECT count(*) = 0 FROM (
            (SELECT payment_id, reason FROM o.rejected EXCEPT ALL SELECT payment_id, reason FROM d.marts.fct_rejected_rows)
            UNION ALL
            (SELECT payment_id, reason FROM d.marts.fct_rejected_rows EXCEPT ALL SELECT payment_id, reason FROM o.rejected))""")[0][0]
    # P3: euro rounding
    diffs = q(con, """
        SELECT o.amount_eur_cents - d.amount_eur_cents AS diff, count(*) FROM o.clean_payments o
        JOIN d.marts.fct_payments d USING (payment_id)
        WHERE o.amount_eur_cents <> d.amount_eur_cents OR o.amount_minor <> d.amount_minor GROUP BY 1 ORDER BY 1""")
    out["P3_euro_cents_differ"] = {f"original minus dbt = {k:+d} cent": n for k, n in diffs}
    out["same_minor_units"] = q(con, """SELECT count(*) = 0 FROM o.clean_payments o JOIN d.marts.fct_payments d USING (payment_id)
                                        WHERE o.amount_minor <> d.amount_minor""")[0][0]
    # reconciliation
    out["recon_breaks"] = {
        "original": dict(q(con, "SELECT kind, count(*) FROM o.recon_breaks GROUP BY 1 ORDER BY 1")),
        "dbt": dict(q(con, "SELECT kind, count(*) FROM d.marts.fct_recon_breaks GROUP BY 1 ORDER BY 1")),
    }
    # P7: fraud flags
    out["fraud_flags"] = {
        "original": dict(q(con, "SELECT rule, count(*) FROM o.fraud_flags GROUP BY 1 ORDER BY 1")),
        "dbt": dict(q(con, "SELECT rule, count(*) FROM d.marts.fct_fraud_flags GROUP BY 1 ORDER BY 1")),
        "flagged_by_original_but_not_dbt": q(con, """SELECT count(*) FROM (SELECT payment_id, rule FROM o.fraud_flags
                                                     EXCEPT SELECT payment_id, rule FROM d.marts.fct_fraud_flags)""")[0][0],
    }
    key = json.loads((raw / DAY / "answer_key.json").read_text(encoding="utf-8"))
    fraud = {i for d in key["fraud"].values() for i in d["ids"]}
    for side, table in (("original", "o.fraud_flags"), ("dbt", "d.marts.fct_fraud_flags")):
        flagged = {r[0] for r in q(con, f"SELECT DISTINCT payment_id FROM {table}")}
        out["fraud_flags"][f"{side}_recall_precision"] = {
            "fraud_payments_caught": f"{len(fraud & flagged)} of {len(fraud)}",
            "recall": round(len(fraud & flagged) / len(fraud), 3),
            "precision": round(len(fraud & flagged) / len(flagged), 3)}
    con.close()

    (ROOT / "reports").mkdir(exist_ok=True)
    (ROOT / "reports" / "compare_with_original.json").write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
