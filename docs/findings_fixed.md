# The 8 findings, fixed in dbt

The first pipeline (`payment-data-qa-lab/pipeline/run.py`) was tested in [payment-data-qa-lab](https://github.com/Faissalelmo/payment-data-qa-lab), and 89 tests found 8 real bugs (P1 to P8). This project rebuilds that pipeline in dbt from the same spec and data contract. Each finding is fixed, and the fix is guarded twice:
- inside dbt, by a unit test or a data test that runs on every `dbt build`;
- outside dbt, by the original lab's test, ported to `pytests/`. It was a strict expected failure there, and it passes here.

| Id | Finding in the first pipeline | Fix in dbt | dbt guard | Ported test |
|---|---|---|---|---|
| P1 | Amount text read loosely: `1e3` booked as 1,000.00 EUR | Plain digits only, by regular expression (`is_plain_amount` macro) | unit test `amount_text_must_be_plain_digits` | `test_c5_g6_amount_must_be_plain_digits` |
| P2 | Timestamp without an offset read as UTC | An offset is required (`has_utc_offset` macro) | unit test `timestamp_needs_an_offset` | `test_c6_g5_timestamp_needs_an_offset_and_must_be_valid` |
| P3 | Euro cents rounded half away from zero (58 rows 1 cent too high) | `round_even` | unit test `euro_cents_are_rounded_half_to_even` | `test_c10_euro_cents_are_rounded_half_to_even` |
| P4 | Bank fee never checked | `fee differs` and `net differs` breaks (`expected_fee_minor` macro) | unit test `a_wrong_bank_fee_is_a_break` | `test_c13_wrong_bank_fee_is_reported` |
| P5 | All refunds rejected when together they exceed the payment | Running total in time order: only the refund that goes over is rejected | unit test `only_the_refund_that_goes_over_is_rejected`, data test `assert_refunds_never_exceed_their_payment` | `test_c8_g4_only_the_refund_that_goes_over_is_rejected` |
| P6 | A day's reconciliation changed after the next day was loaded | Reconciliation uses only the rows of that day's own file | incremental models keyed by load day | `test_c2_rerun_after_the_next_day_changes_nothing_for_the_day` |
| P7 | R1 and R3 flagged only part of each burst | Every payment inside a qualifying window is flagged | unit test `fraud_rules_flag_the_whole_burst` | `test_rule_flags_exactly_what_the_contract_says` |
| P8 | Columns read by position: swapped columns exchanged values, a renamed column loaded as empty | Files read by column name; the header is checked against the agreed columns, and a missing or renamed column stops the build | data test on `stg_file_headers.missing_columns` | `test_c19_swapped_columns_are_read_by_name`, `test_c19_missing_or_renamed_column_stops_the_load` |

## Measured on the same day (`reports/compare_with_original.json`)
The script `scripts/compare_with_original.py` builds day 2026-12-07 (20,854 rows) with both pipelines and compares the tables:
- Same 20,711 clean rows and the same 143 rejected rows with the same reasons, and the same minor units on every row.
- 58 rows differ in euro cents, each by 1 cent: the P3 fix.
- The same 20 reconciliation breaks. The generated bank file has no fee errors, so P4 adds none here. Its unit test and ported test show it working.
- Fraud flags: R1 15 → 47 payments, R3 13 → 25 (P7). Planted fraud payments caught: 43 of 87 → **87 of 87**. Share of alarms that are real fraud: 91.5% → 95.6%. The other 4 alarms are the planted look-alikes at exactly 500.00 EUR, which the contract says to flag.

## A new bug, found while building this
A first version numbered the rows of each file with `row_number() OVER (PARTITION BY filename)`. DuckDB reads a CSV file on several threads, so that numbering was not stable. Running the same day twice gave the same rejected rows with different line numbers. The ported rerun test (`test_c2_running_the_day_again_changes_nothing`) caught it. The rows are now numbered in read order, and `test_line_no_is_the_row_line_in_the_file` checks every line number against the file.

## Decisions beyond the first pipeline
- A currency with no FX rate for the day is rejected (`no fx rate for the currency`). The first pipeline's inner join would have dropped the row silently.
- Rows with an unknown `type` or `status`, and payments that carry an `original_payment_id`, are rejected. The spec allows neither.
- An extra column in a file is ignored with a warning. A missing or renamed column stops the build (contract C19 allows either reading by name or stopping).
