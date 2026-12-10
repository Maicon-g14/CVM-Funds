# CVM Fund Reports Pipeline

This Python pipeline loads daily investment fund reports from Brazil's Comissão de Valores Mobiliários (CVM) into PostgreSQL. It keeps the monthly source ZIPs and extracted CSVs in Bronze, validates each CSV with Pandera, and writes Silver Parquet files with exact decimal values. Gold analytics are planned.

Each Silver row represents one daily observation, identified by report date, fund or class CNPJ (Brazilian entity identifier), subclass ID, and fund type. Older reports may omit the subclass ID.

[Data discovery](doc/discovery.md) covers the CVM source, the pipeline's data decisions, and the proposed Gold metrics.

## Run locally

Use Python 3.13, [uv](https://docs.astral.sh/uv/), and Docker Compose. Run these commands from the repository root.

```sh
uv sync --locked
test -e .env || cp .env.example .env
```

Set `DB__NAME`, `DB__USER`, and `DB__PASSWORD` in `.env`. When Python runs on the host and PostgreSQL runs in Compose, set `DB__HOST=localhost` and use the published `DB__PORT` (5432 by default). Settings require `NOTIFY__WEBHOOK_URL`. The CLI attempts to send a Slack alert on failure even when success notifications are disabled. Use a valid webhook to avoid a second exception during failure handling. Keep credentials and webhooks in environment variables or in the local `.env` file, which Git ignores.

```sh
docker compose up -d --wait postgres
docker compose exec postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "\dt silver.*" -c "\dt operations.*"'
uv run cvm-funds --from-date 202611 --to-date 202611
```

With neither date option, the pipeline attempts to download the current month and the previous 11 months, as configured by `pipeline.restatement_period` in `config.yaml`. The current month's ZIP can contain partial data. If it returns HTTP 404, the pipeline processes the previous months and applies any revisions it finds. Supported history begins in January 2021.

PostgreSQL runs the scripts in `sql/` when it initializes an empty volume. If the volume is already initialized and the tables are missing, apply the scripts explicitly.

```sh
docker compose exec postgres sh -c '
  psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1 --single-transaction \
    -f /docker-entrypoint-initdb.d/001_create_schemas.sql \
    -f /docker-entrypoint-initdb.d/002_create_tables.sql
'
```

These scripts create missing database objects. Use a versioned migration to change an existing table.

## Artifacts and standalone CSV processing

- ZIP archives and extracted CSVs are stored in `data/bronze/collected_at=YYYY-MM-DD/zip/` and `data/bronze/collected_at=YYYY-MM-DD/extracted/`.
- Each validated month produces a file at `data/silver/processed_at=YYYY-MM-DD/cvm_funds_YYYYMM.parquet`.
- Pandera validation failures produce a CSV in `data/diagnostics/`. For conversion failures before Pandera runs, the log identifies the file, column, and record.

To process a local CSV, pass its path and expected report month to the parser. This runs the Silver stage, which validates the CSV, checks that its dates belong to the expected month, and writes the Parquet file.

```sh
uv run python -c '
from datetime import datetime
from pathlib import Path
from sys import argv
from cvm_funds.pipelines.informe_diario.load import ParseData
print(ParseData().process_file(Path(argv[1]), datetime.strptime(argv[2], "%Y%m").date()))
' data/bronze/collected_at=YYYY-MM-DD/extracted/inf_diario_fi_202611.csv 202611
```

## Verify the database load

Each row in `operations.daily_fund_report_load_state` stores the SHA-256 of the CSV from the **last successful load** for that reporting month. If the hash matches, the pipeline skips the month. If the CVM republishes a changed file, the pipeline replaces the month's rows, which removes any records dropped from the source. The pipeline writes the data and the hash in the same transaction.

```sql
SELECT report_month, encode(source_sha256, 'hex') AS sha256, row_count, loaded_at
FROM operations.daily_fund_report_load_state
ORDER BY report_month;

WITH actual AS (
    SELECT count(*) AS actual_rows
    FROM silver.daily_fund_report
    WHERE dt_comptc >= DATE '2026-11-01' AND dt_comptc < DATE '2026-12-01'
)
SELECT state.report_month, state.row_count AS recorded_rows, actual.actual_rows,
       state.row_count = actual.actual_rows AS counts_match
FROM operations.daily_fund_report_load_state AS state
CROSS JOIN actual
WHERE state.report_month = DATE '2026-11-01';
```

## Tests

Run the local suite with `uv run --locked pytest -q`. The PostgreSQL test skips when `CVM_TEST_POSTGRES_DSN` is unset. CI runs the full suite against PostgreSQL 18. To run it locally, use a fresh, disposable database whose name ends in `_test`. The integration test applies the DDL and checks the first load, an unchanged rerun, a revised report, and rollback.

```sh
docker run --rm -d --name cvm-postgres-test \
  -p 127.0.0.1:55432:5432 \
  -e POSTGRES_DB=cvm_funds_test -e POSTGRES_PASSWORD=fixture postgres:18
timeout 60s sh -c '
  until docker exec cvm-postgres-test pg_isready -h 127.0.0.1 -U postgres -d cvm_funds_test; do
    sleep 1
  done
' && CVM_TEST_POSTGRES_DSN=postgresql://postgres:fixture@127.0.0.1:55432/cvm_funds_test \
  uv run --locked pytest -q
docker stop cvm-postgres-test
```

Start a fresh container to repeat the integration test. The readiness example uses GNU `timeout`.
