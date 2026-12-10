# CVM Funds Scraper

Python pipeline that loads Brazil's CVM daily investment fund reports into PostgreSQL. It downloads monthly ZIP archives, keeps the source files in Bronze, validates each CSV with Pandera, and writes Silver Parquet files with exact decimal values. Each database load replaces the records for one reporting month.

## Run locally

Use Python 3.13, [uv](https://docs.astral.sh/uv/), and Docker Compose. Run these commands from the repository root.

```sh
uv sync --locked
test -e .env || cp .env.example .env
```

Set `DB__NAME`, `DB__USER`, and `DB__PASSWORD` in `.env`. When Python runs on the host and PostgreSQL runs in Compose, set `DB__HOST=localhost` and use the published `DB__PORT` (5432 by default). Set `NOTIFY__WEBHOOK_URL` to your Slack webhook if you use notifications. The current settings model requires this field even when success notifications are disabled. Keep credentials and webhooks in environment variables or in the local `.env` file, which Git ignores.

```sh
docker compose up -d --wait postgres
docker compose exec postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "\dt silver.*" -c "\dt operations.*"'
uv run cvm-funds --from-date 202611 --to-date 202611
```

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

To process a local CSV, pass its path to the parser. This runs only the Silver stage, which validates the CSV and writes the Parquet file.

```sh
uv run python -c '
from pathlib import Path
from sys import argv
from cvm_funds.pipelines.informe_diario.load import ParseData
print(ParseData().process_file(Path(argv[1])))
' data/bronze/collected_at=YYYY-MM-DD/extracted/inf_diario_fi_202611.csv
```

## Verify the database load

Each row in `operations.daily_fund_report_load_state` stores the SHA-256 of the CSV from the **last successful load** for that reporting month. If the hash matches, the pipeline skips the month. If the CVM republishes a changed file, the pipeline replaces the month's rows, which removes any records dropped from the source. The pipeline writes the data and the hash in the same transaction.

```sql
SELECT report_month, encode(source_sha256, 'hex') AS sha256, row_count, loaded_at
FROM operations.daily_fund_report_load_state
ORDER BY report_month;

SELECT count(*) AS row_count, min(dt_comptc), max(dt_comptc)
FROM silver.daily_fund_report
WHERE dt_comptc >= DATE '2026-11-01' AND dt_comptc < DATE '2026-12-01';
```

## Tests

Run the local suite with `uv run --locked pytest -q`. For the integration test, use a fresh, disposable PostgreSQL 18 database with a name ending in `_test`. The test applies the DDL and checks the first load, an unchanged rerun, a revised report, and rollback.

```sh
docker run --rm -d --name cvm-postgres-test \
  -p 127.0.0.1:55432:5432 \
  -e POSTGRES_DB=cvm_funds_test -e POSTGRES_PASSWORD=fixture postgres:18
docker exec cvm-postgres-test pg_isready -h 127.0.0.1 -U postgres -d cvm_funds_test
CVM_TEST_POSTGRES_DSN=postgresql://postgres:fixture@127.0.0.1:55432/cvm_funds_test \
  uv run --locked pytest -q
docker stop cvm-postgres-test
```

Run pytest once PostgreSQL accepts connections. Start a fresh container to repeat the integration test.
