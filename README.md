# CVM Fund Reports Pipeline

This Python pipeline loads daily investment fund reports from Brazil's Comissão de Valores Mobiliários (CVM) into PostgreSQL. It keeps the monthly source ZIPs in Bronze, validates the extracted CSVs with Pandera, and stages exact decimal values in Parquet before loading the Silver table. Gold views expose monthly fund metrics and net inflow rankings.

## Analytical results

**Which fund or class recorded the highest monthly net inflow?** In the saved November 2026 analysis, CNPJ `07.593.972/0001-86` ranked first with BRL 40.10 billion in net inflows. Gold compares legacy funds and directly reported classes. It excludes reports available only at subclass level. [View the ranking and net assets chart](gold_analysis.ipynb)

In June 2025, one report omitted its portfolio value but recorded a BRL 54 million redemption. Silver preserves that redemption and stores the missing value as `NULL`. [Data discovery and validation decisions](doc/discovery.md)

## Architecture

```mermaid
flowchart LR
    A[CVM monthly ZIP] --> B[Bronze ZIP]
    B --> C[Extract CSV]
    C --> D{New or revised?}
    D -->|No| E[Skip month]
    D -->|Yes| F[Normalize and validate]
    F --> G[Staging Parquet]
    G --> H[(PostgreSQL Silver)]
    H --> I[Gold views]
    I --> J[Jupyter analysis]
```

Each Silver row represents one daily observation, identified by report date, fund or class CNPJ (Brazilian entity identifier), subclass ID, and fund type. Older reports may omit the subclass ID.

## Design decisions

| Decision | Reason |
| --- | --- |
| Process one month at a time | Limit memory use during backfills and isolate failures by month. |
| Compare the CSV's SHA-256 with the last successful load | Skip unchanged reports even if the ZIP was repackaged. |
| Replace the month and update its hash in one transaction | Remove withdrawn records and preserve the previous publication if the revision fails. |
| Use decimal types from CSV conversion through PostgreSQL | Preserve financial precision across storage formats. |
| Query Gold through SQL views | Make committed revisions visible on the next query. |

## Quick start with Docker Compose

Run these commands from the repository root.

```sh
test -e .env || cp .env.example .env
mkdir -p data/bronze data/postgres
```

Set `DB__NAME`, `DB__USER`, and `DB__PASSWORD` in `.env`. Set `NOTIFY__WEBHOOK_URL` if you want Slack alerts. Slack delivery failures produce a warning and the pipeline determines the exit status. Keep credentials and webhooks in environment variables or in the local `.env` file, which Git ignores.

```sh
docker compose run --build --rm app --from-date 202611 --to-date 202611
```

The command waits for PostgreSQL, runs one pipeline invocation, and removes the application container when it exits. The downloaded ZIPs stay in `./data/bronze` on the host. Extracted CSVs, staging Parquets, and diagnostics are discarded with the application container. PostgreSQL stays running and stores its data in `./data/postgres`. The application connects to `postgres:5432` within the Compose network. `DB__PORT` controls the port published on the host.

The application runs as UID and GID 1000. If your Linux user has different IDs, run the command with `--user "$(id -u):$(id -g)"` before `app` so it can write to your `data/bronze` directory.

To check the rolling window, run the pipeline without date options.

```sh
docker compose run --rm app
```

With neither date option, the pipeline attempts to download the current month and the previous 11 months, as configured by `pipeline.restatement_period` in `config.yaml`. The current month's ZIP can contain partial data. If it returns HTTP 404, the pipeline processes the previous months and applies any revisions it finds. Supported history begins in January 2021.

Use six digits (`YYYYMM`) for each date. A start month alone runs through the current month. An end month alone starts in January 2021. Both bounds are inclusive. Explicit requests require every ZIP in the supported interval.

Run one pipeline invocation at a time against a database, including manual backfills. If a downloaded archive is invalid or contains the wrong month's CSV, the pipeline keeps that month's previous publication, processes the other downloaded months, and exits with a summary of the failed months.

### Verify the database load

Check the latest published hash and compare November's recorded row count with the Silver table.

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

## Querying Gold

If you use an existing database, check the [Gold migration instructions](#create-gold-views) first.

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

To execute the notebook without a browser (for example, in WSL), run the following
from the repository root. Open the resulting HTML on any machine with a browser.

```sh
mkdir -p data
uv run --group notebook jupyter nbconvert --execute --to html \
  --output-dir data gold_analysis.ipynb
```

The command writes `data/gold_analysis.html`.

## Running locally

Use Python 3.13 and [uv](https://docs.astral.sh/uv/). In `.env`, set `DB__HOST=localhost` and use the published `DB__PORT` (5432 by default).

```sh
uv sync --locked
docker compose up -d --wait postgres
uv run cvm-funds --from-date 202611 --to-date 202611
```

### Artifacts and standalone CSV processing

- New Bronze runs keep ZIPs under `data/bronze/collected_at=YYYY-MM-DD/zip/`. A workspace used with the previous layout may still contain old extracted CSVs under `data/bronze/`.
- Extracted CSVs go to `data/extracted/collected_at=YYYY-MM-DD/`. Each validated month produces a staging file at `data/silver/processed_at=YYYY-MM-DD/cvm_funds_YYYYMM.parquet` before its rows are loaded into Silver in PostgreSQL.
- Pandera validation failures produce a CSV in `data/diagnostics/`. For conversion failures before Pandera runs, the log identifies the file, column, and record.

To process a local CSV, choose a storage root (here `data`) and pass the CSV path and expected report month to the parser. This runs the Silver stage, which validates the CSV, checks that its dates belong to the expected month, and writes the Parquet file.

```sh
uv run python -c '
from datetime import datetime
from pathlib import Path
from sys import argv
from cvm_funds.pipeline.load import ReportParser
print(ReportParser(Path("data")).process_file(Path(argv[1]), datetime.strptime(argv[2], "%Y%m").date()))
' data/extracted/collected_at=YYYY-MM-DD/inf_diario_fi_202611.csv 202611
```

## Testing

CI checks formatting, linting, types and tests. Run the static checks from the repository root.

```sh
uv run --locked ruff format --check src tests
uv run --locked ruff check src tests
uv run --locked mypy src
```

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

## Troubleshooting

- **Missing months in Gold.** Check the load state and the failed months in the run summary. The [historical validation findings](doc/discovery.md#historical-validation-findings) describe known conflicts and the [Gold rules](doc/discovery.md#gold-metrics) explain which reports qualify.
- **Validation errors.** Use `--verbose` to see the diagnostic CSV path. To keep the files after a Compose run, replace `--rm` with `--name cvm-debug`. Copy the reports with `docker cp cvm-debug:/app/data/diagnostics ./data/`.
- **A corrected ZIP is available.** Retry a single month with matching `--from-date` and `--to-date` values. The pipeline compares the extracted CSV against the last successful hash.

## Database migrations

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

### Create Gold views

For an existing PostgreSQL volume that already has the Silver tables, apply the Gold DDL once. New volumes apply it during initialization.

```sh
docker compose exec postgres sh -c '
  psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1 --single-transaction \
    -f /docker-entrypoint-initdb.d/003_create_gold_views.sql
'
```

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

Set `DB__NAME=cvm_restored` in `.env`, run `docker compose up -d --wait postgres`, and verify the Silver counts and Gold queries above. Keep the original named volume until you have verified the restored database. Choose a different restore name if `cvm_restored` is already in use.
