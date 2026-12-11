# CVM Fund Reports Pipeline

This Python pipeline loads daily investment fund reports from Brazil's Comissão de Valores Mobiliários (CVM) into PostgreSQL. It keeps the monthly source ZIPs in Bronze, validates the extracted CSVs with Pandera, and stages exact decimal values in Parquet before loading the Silver table. Gold views expose monthly fund metrics and net inflow rankings.

Each Silver row represents one daily observation, identified by report date, fund or class CNPJ (Brazilian entity identifier), subclass ID, and fund type. Older reports may omit the subclass ID.

[Data discovery](doc/discovery.md) covers the CVM source, the pipeline's data decisions, and the Gold metrics.

## Run with Docker Compose

Run these commands from the repository root.

```sh
test -e .env || cp .env.example .env
mkdir -p data/bronze data/postgres
```

Set `DB__NAME`, `DB__USER`, `DB__PASSWORD`, and `NOTIFY__WEBHOOK_URL` in `.env`. The CLI attempts to send a Slack alert on failure even when success notifications are disabled. Use a valid webhook to avoid a second exception during failure handling. Keep credentials and webhooks in environment variables or in the local `.env` file, which Git ignores.

```sh
docker compose run --build --rm app --from-date 202611 --to-date 202611
```

The command waits for PostgreSQL, runs one pipeline invocation, and removes the application container when it exits. The downloaded ZIPs stay in `./data/bronze` on the host. Extracted CSVs, staging Parquets, and diagnostics are discarded with the application container. PostgreSQL stays running and stores its data in `./data/postgres`. The application connects to `postgres:5432` within the Compose network. `DB__PORT` controls the port published on the host.

The application runs as UID and GID 1000. If your Linux user has different IDs, run the command with `--user "$(id -u):$(id -g)"` before `app` so it can write to your `data/bronze` directory.

```sh
docker compose run --rm app
```

With neither date option, the pipeline attempts to download the current month and the previous 11 months, as configured by `pipeline.restatement_period` in `config.yaml`. The current month's ZIP can contain partial data. If it returns HTTP 404, the pipeline processes the previous months and applies any revisions it finds. Supported history begins in January 2021.

### Run Python on the host

Use Python 3.13 and [uv](https://docs.astral.sh/uv/). In `.env`, set `DB__HOST=localhost` and use the published `DB__PORT` (5432 by default).

```sh
uv sync --locked
docker compose up -d --wait postgres
uv run cvm-funds --from-date 202611 --to-date 202611
```

### Initialize an existing database

PostgreSQL runs the scripts in `sql/` when it initializes an empty data directory. If the database already exists and the Silver tables are missing, apply the scripts explicitly.

```sh
docker compose exec postgres sh -c '
  psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1 --single-transaction \
    -f /docker-entrypoint-initdb.d/001_create_schemas.sql \
    -f /docker-entrypoint-initdb.d/002_create_tables.sql \
    -f /docker-entrypoint-initdb.d/004_allow_null_vl_total.sql
'
```

These scripts create missing database objects. Use a versioned migration to change an existing table.

### Allow missing portfolio values in an existing database

If the database was initialized before migration 004, apply it before retrying the June 2025 report. A newly initialized database already has this change.

```sh
docker compose exec -T postgres sh -c '
  psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1 --single-transaction \
    -f /docker-entrypoint-initdb.d/004_allow_null_vl_total.sql
'
docker compose run --build --rm app --from-date 202506 --to-date 202506
```

### Migrate from the previous named volume

Export the source database while the old PostgreSQL container is still using its named volume. If you already switched mounts, use the previous Compose configuration to start the source again.

```sh
mkdir -p data/backups
docker compose exec -T postgres sh -c 'pg_dump -Fc -U "$POSTGRES_USER" -d "$POSTGRES_DB"' > data/backups/cvm_funds.dump
```

Switch to the new Compose configuration and start PostgreSQL with an empty `data/postgres` directory. Restore into a new database so the initialization scripts and the dump can each create their own objects.

```sh
docker compose up -d --wait postgres
docker compose exec -T postgres sh -c 'createdb -U "$POSTGRES_USER" cvm_restored'
docker compose exec -T postgres sh -c '
  pg_restore --single-transaction --no-owner --no-privileges \
    -U "$POSTGRES_USER" -d cvm_restored
' < data/backups/cvm_funds.dump
```

Set `DB__NAME=cvm_restored` in `.env`, run `docker compose up -d --wait postgres`, and verify the Silver counts and Gold queries below. Keep the original named volume until you have verified the restored database. Choose a different restore name if `cvm_restored` is already in use.

## Artifacts and standalone CSV processing

- New Bronze runs keep ZIPs under `data/bronze/collected_at=YYYY-MM-DD/zip/`. A workspace used with the previous layout may still contain old extracted CSVs under `data/bronze/`.
- Extracted CSVs go to `data/extracted/collected_at=YYYY-MM-DD/`. Each validated month produces a staging file at `data/silver/processed_at=YYYY-MM-DD/cvm_funds_YYYYMM.parquet` before its rows are loaded into Silver in PostgreSQL.
- Pandera validation failures produce a CSV in `data/diagnostics/`. For conversion failures before Pandera runs, the log identifies the file, column, and record.

When running Python directly on the host or in a Dev Container with the repository mounted, these working files remain in the workspace. To inspect files from the Compose app, run it with `--name cvm-debug` in place of `--rm`, then copy the files you need with `docker cp`.

To process a local CSV, pass its path and expected report month to the parser. This runs the Silver stage, which validates the CSV, checks that its dates belong to the expected month, and writes the Parquet file.

```sh
uv run python -c '
from datetime import datetime
from pathlib import Path
from sys import argv
from cvm_funds.pipeline.load import ParseData
print(ParseData().process_file(Path(argv[1]), datetime.strptime(argv[2], "%Y%m").date()))
' data/extracted/collected_at=YYYY-MM-DD/inf_diario_fi_202611.csv 202611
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

## Query Gold metrics

For an existing PostgreSQL volume that already has the Silver tables, apply the Gold DDL once. New volumes apply it during initialization.

```sh
docker compose exec postgres sh -c '
  psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1 --single-transaction \
    -f /docker-entrypoint-initdb.d/003_create_gold_views.sql
'
```

After loading November 2026, query the first ten ranking positions. Equal net inflows share a rank, so the query can return more than ten rows.

```sql
SELECT inflow_rank, cnpj_fundo_classe, tp_fundo_classe, net_inflow, net_assets, net_assets_as_of
FROM gold.monthly_net_inflow_ranking
WHERE report_month = DATE '2026-11-01' AND inflow_rank <= 10
ORDER BY inflow_rank, cnpj_fundo_classe;
```

For a monthly history, replace the example CNPJ with one from the ranking and set the interval to months you have loaded.

```sql
SELECT report_month, net_inflow, net_assets, net_assets_as_of, reported_days
FROM gold.monthly_fund_metrics
WHERE cnpj_fundo_classe = '11.111.111/0001-11'
  AND report_month >= DATE '2026-01-01'
  AND report_month < DATE '2026-12-01'
ORDER BY report_month;
```

The views include the current month as soon as it has observations. Its flows and rankings may still be partial. Committed Silver revisions are visible on the next query. See the [Gold data rules](doc/discovery.md#gold-metrics) for coverage and exclusions.

### Explore Gold in Jupyter

Open [Gold Analysis](gold_analysis.ipynb) to explore the monthly ranking and chart the reported net assets for one CNPJ. Start PostgreSQL and load at least one reporting month. Set `DB__HOST=localhost` and `DB__PORT` to the published port in `.env` so the notebook can connect from the host.

From the repository root, launch JupyterLab with the optional notebook dependencies:

```sh
uv run --group notebook jupyter lab
```

Open `gold_analysis.ipynb` and run all cells. The example selects November 2026 and the first CNPJ in its ranking. Change the parameters at the top to use a different month or CNPJ. Load several months to see how the balance changes over time.

## Tests

Run the local suite with `uv run --locked pytest -q`. The PostgreSQL tests skip when `CVM_TEST_POSTGRES_DSN` is unset. CI runs the full suite against PostgreSQL 18. To run it locally, use a fresh, disposable database whose name ends in `_test`. The integration tests apply the DDL and check monthly loads, rollback, and Gold metrics.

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
