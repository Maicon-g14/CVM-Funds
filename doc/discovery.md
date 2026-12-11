# Data Discovery

## Research questions

- Which Brazilian investment fund classes record the highest net inflows in each month?
- How do their net assets change over time?

## Source and coverage

The CVM's Daily Fund Report provides daily observations of subscriptions, redemptions, net assets, unit values, and investor counts. The v1 pipeline ingests monthly archives from January 2021 onward. [CVM dataset and data dictionary](https://dados.cvm.gov.br/dataset/fi-doc-inf_diario)

The archive month refers to the observation dates. The current month's archive can already contain partial data. The CVM updates the current and previous months Monday through Saturday and the ten preceding months weekly, subject to delays. That revision schedule explains why the pipeline checks a rolling window even after it has loaded a month. [CVM publication policy](https://dados.cvm.gov.br/dataset/fi-doc-inf_diario)

## Findings and pipeline decisions

- **Daily grain.** Silver identifies each observation by report date (`DT_COMPTC`), fund or class CNPJ, subclass ID, and fund type. The report date drives analysis and monthly replacement. Collection and processing dates describe when the pipeline handled the data.
- **Historical CSV formats.** The parser maps `TP_FUNDO` and `CNPJ_FUNDO` to `TP_FUNDO_CLASSE` and `CNPJ_FUNDO_CLASSE`. It adds a null `ID_SUBCLASSE` when the source omits the column. It keeps identifiers as text and monetary values as exact decimals through Parquet and PostgreSQL. [CSV parser](../src/cvm_funds/pipeline/load.py) · [PostgreSQL schema](../sql/002_create_tables.sql)
- **Validation before publication.** The parser drops identical rows and Pandera rejects repeated business keys that survive deduplication. Before writing the Parquet, the parser checks that every report date belongs to the expected month. This keeps the incoming rows aligned with the month the database load replaces. [Silver validation](../src/cvm_funds/validation/silver.py) · [CSV parser](../src/cvm_funds/pipeline/load.py)
- **Monthly revisions.** The pipeline hashes each extracted CSV with SHA-256 and compares it with the last successful load for that month. An unchanged hash skips processing. When the hash changes, the pipeline writes the Parquet, then replaces the month's rows and updates its load state in one PostgreSQL transaction. Replacing the month removes rows the source has withdrawn. A rollback preserves the previous database rows and hash. [Pipeline](../src/cvm_funds/pipeline/run.py) · [Database load](../src/cvm_funds/pipeline/db.py)

### Historical validation findings

- **June 2025.** One report omitted the portfolio value (`VL_TOTAL`) but recorded a redemption of BRL 54,005,267.81. Silver stores the missing portfolio value as `NULL` and preserves the redemption. Gold uses subscriptions, redemptions, and net assets to calculate its metrics. [PostgreSQL migration](../sql/004_allow_null_vl_total.sql)
- **September 2024, January 2025, and February 2025.** The inspected archives contained 3, 1, and 10 conflicting daily keys, respectively. The rows disagree on unit value and net assets, and some also disagree on portfolio value. The CSVs provide no row-level version to resolve the conflicts. Silver rejects each affected month and preserves its previous load when one exists. On a first load, those months remain absent from Gold until the source provides valid reports.

## Gold metrics

- **Monthly net inflows.** Sum daily subscriptions (`CAPTC_DIA`) minus daily redemptions (`RESG_DIA`) per CNPJ and reporting month. For example, two daily net inflows of `+60` and `-20` give a monthly total of `+40` if those are the only observations for the month.
- **Monthly net assets.** Take `VL_PATRIM_LIQ` from the last available daily observation for each CNPJ in the month. If the two daily balances are `1,000` and `980`, the monthly view shows `980`. The view exposes the observation date and number of reported days. Dates can differ across funds, and missing months leave gaps in the series.
- **Monthly ranking.** Rank the observed net inflows in descending order. Ties share a position. The current month's ranking uses the days available so far.

Gold uses Silver rows with a null subclass ID, covering legacy funds and directly reported classes. It excludes entities reported exclusively through subclasses and compares individual CNPJs. [Gold views](../sql/003_create_gold_views.sql)

If a CNPJ has multiple non-subclass reports on the same day, Gold excludes that CNPJ for the entire month. Use this query to identify the affected reports.

```sql
SELECT date_trunc('month', dt_comptc::timestamp)::date AS report_month,
       cnpj_fundo_classe,
       dt_comptc,
       array_agg(tp_fundo_classe ORDER BY tp_fundo_classe) AS reported_types
FROM silver.daily_fund_report
WHERE id_subclasse IS NULL
GROUP BY dt_comptc, cnpj_fundo_classe
HAVING count(*) > 1
ORDER BY report_month, cnpj_fundo_classe, dt_comptc;
```
