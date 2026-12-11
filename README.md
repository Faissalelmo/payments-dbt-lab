# Payments dbt lab

![Model layers and measured results](docs/overview.svg)

A nightly **card payment pipeline built with dbt** (dbt-core and DuckDB). It loads the processor's file, rejects bad rows with a reason, keeps money exact to the cent in 8 currencies, reconciles with the bank's settlement file, checks the bank's fee, and flags fraud.

It is the second half of [payment-data-qa-lab](https://github.com/Faissalelmo/payment-data-qa-lab). There, a first pipeline written in plain SQL was tested against a data contract, and 89 tests found **8 real bugs**. Here the same pipeline is rebuilt the dbt way from the same spec, every bug is fixed, and each fix has a test that runs on every build.

- **The data is fictional**: generated with a fixed seed by `gen/generate.py` (copied from the QA lab). One day has about 20,000 payments with planted faults, fraud and look-alikes, all listed in an answer key.
- **Status:** `dbt build` passes all 51 nodes: 2 seeds, 12 models, 31 data tests, 6 unit tests. The ported test suite: **78 passed**, including the 18 tests that were strict expected failures against the first pipeline. One million payments build, with every data test, in **24 s**.

## What changed, measured on the same day
`scripts/compare_with_original.py` builds day 2026-12-07 with both pipelines ([reports/compare_with_original.json](reports/compare_with_original.json)):

| | First pipeline | dbt |
|---|---|---|
| Clean / rejected rows | 20,711 / 143 | the same rows, same reasons |
| Euro cents (rounding half to even) | 58 rows 1 cent too high | exact on every row |
| Planted fraud payments flagged | 43 of 87 (49%) | **87 of 87** |
| Alarms that are real fraud | 91.5% | 95.6% (the rest are planted look-alikes at exactly 500 EUR, flagged by the contract) |
| Bank fee checked | no | yes: `fee differs`, `net differs` |
| Columns of a file swapped or renamed | values silently loaded into the wrong columns | read by name; a missing or renamed column stops the build |
| Re-running a day after the next one | 3 extra breaks | identical |

[docs/findings_fixed.md](docs/findings_fixed.md) maps each finding to its fix and to the tests that guard it. It also records a **new bug** found while building this project: unstable line numbers on multi-threaded reads, caught by the ported rerun test.

## The dbt project
```
seeds/          currencies (ISO 4217 decimals), file_columns (the agreed columns of each file)
models/
  staging/      sources read straight from the CSV files by DuckDB, by column name
                stg_file_headers   header of each file vs the agreed columns: a missing column stops the build
                stg_payments, stg_settlement, stg_fx_rates
  intermediate/ int_payments_checked   row checks: duplicates, card, currency, amount, timestamp
                int_refunds_checked    refunds vs their payment, in time order, across loaded days
                int_payments_decided   every row once: clean or rejected with a reason; euro value
  marts/        incremental by load day, with enforced contracts (column names and types)
                fct_payments, fct_rejected_rows, fct_settlement, fct_recon_breaks, fct_fraud_flags
macros/         plain-amount and timestamp rules, the bank fee formula, the day-replacing pre-hook
tests/          generic (unique_combination, list_is_empty, is_positive) and singular tests
                (every row clean or rejected, totals equal per currency, refunds never above their payment)
```
- **Incremental loads:** `--vars "{day: 2026-12-08}"` loads one day. Running a day again replaces it and never double counts. Loading day by day gives the same tables as one full rebuild (tested).
- **Data tests** check the contract on real output, for example: raw rows = clean rows + rejected rows, matched totals equal the bank's per currency, refunds never exceed their payment, and the accepted values and relationships hold.
- **Unit tests** (dbt 1.8+ `unit_tests`) pin each bug fix on handmade rows: `1e3`, a timestamp without an offset, 58.50 CHF at half a cent, a wrong bank fee, refunds that go over, a whole fraud burst.
- **Ported pytest suite** (`pytests/`): the QA lab's tests run against the dbt output, with its Python oracle for money and fraud rules and its answer key.
- **Docs:** `dbt docs generate` builds the lineage graph and the description of every model and column. CI uploads the static site.

## Run it
```powershell
py -3.12 -m venv .venv; .venv\Scripts\activate; pip install -r requirements.txt
python gen/generate.py --day 2026-12-07         # data/raw/2026-12-07/ (not committed: same seed = same files)
dbt build                                        # every day folder found; about 12 s
dbt build --vars "{day: 2026-12-07}"             # one day, incremental
pytest -q                                        # ported tests, about 5 minutes (each handmade case is a dbt build)
pytest -q -m volume                              # 1 million payments
python scripts/compare_with_original.py          # needs ../payment-data-qa-lab
dbt docs generate; dbt docs serve                # lineage and docs
```
dbt-core 1.12 (dbt Core v1), dbt-duckdb 1.11, DuckDB 2.0, Python 3.12.

Built with an AI coding assistant.
