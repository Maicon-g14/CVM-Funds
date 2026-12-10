# Data Discovery

## Research questions

- Which Brazilian investment fund classes record the highest net inflows in each month?
- How does their net asset value change over time?

## Source and coverage

The CVM's Daily Fund Report provides daily observations of subscriptions, redemptions, net assets, unit values, and investor counts. The v1 pipeline ingests monthly archives from January 2021 onward. [CVM dataset and data dictionary](https://dados.cvm.gov.br/dataset/fi-doc-inf_diario)

The archive month refers to the observation dates. The current month's archive can already contain partial data. The CVM updates the current and previous months Monday through Saturday and the ten preceding months weekly, subject to delays. That revision schedule explains why the pipeline checks a rolling window even after it has loaded a month. [CVM publication policy](https://dados.cvm.gov.br/dataset/fi-doc-inf_diario)

## Findings and pipeline decisions

- **Daily grain.** Silver identifies each observation by report date (`DT_COMPTC`), fund or class CNPJ, subclass ID, and fund type. The report date drives analysis and monthly replacement. Collection and processing dates describe when the pipeline handled the data.
- **Historical CSV formats.** The parser maps `TP_FUNDO` and `CNPJ_FUNDO` to `TP_FUNDO_CLASSE` and `CNPJ_FUNDO_CLASSE`. It adds a null `ID_SUBCLASSE` when the source omits the column. It keeps identifiers as text and monetary values as exact decimals through Parquet and PostgreSQL. [CSV parser](../src/cvm_funds/pipelines/informe_diario/load.py) · [PostgreSQL schema](../sql/002_create_tables.sql)
- **Validation before publication.** The parser drops identical rows and Pandera rejects repeated business keys that survive deduplication. Before writing the Parquet, the parser checks that every report date belongs to the expected month. This keeps the incoming rows aligned with the month the database load replaces. [Silver validation](../src/cvm_funds/validation/silver.py) · [CSV parser](../src/cvm_funds/pipelines/informe_diario/load.py)
- **Monthly revisions.** The pipeline hashes each extracted CSV with SHA-256 and compares it with the last successful load for that month. An unchanged hash skips processing. When the hash changes, the pipeline writes the Parquet, then replaces the month's rows and updates its load state in one PostgreSQL transaction. Replacing the month removes rows the source has withdrawn. A rollback preserves the previous database rows and hash. [Pipeline](../src/cvm_funds/pipelines/informe_diario/run.py) · [Database load](../src/cvm_funds/pipelines/informe_diario/db.py)

## Proposed Gold metrics

- **Monthly net inflows.** Sum daily subscriptions (`CAPTC_DIA`) minus daily redemptions (`RESG_DIA`) at the chosen reporting grain. For example, two daily net inflows of `+60` and `-20` give a monthly total of `+40` if those are the only observations for the month.
- **Monthly net assets.** Use a point-in-time observation of `VL_PATRIM_LIQ`. If the two daily balances are `1,000` and `980`, then `980` is the last reported balance and a candidate for the monthly snapshot.

### Open decisions

- Does the ranking compare individual reported classes or group them by fund category? Check whether class-level and subclass-level rows overlap before aggregating.
- Should the current month appear in the ranking while its data is partial?
- Should net assets be compared on a common closing date or use the last available observation for each entity? Decide how to handle missing and stale observations.
