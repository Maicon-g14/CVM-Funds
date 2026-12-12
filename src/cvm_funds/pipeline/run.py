import hashlib
from datetime import date, datetime
from pathlib import Path

from loguru import logger
from tqdm import tqdm

from cvm_funds.pipeline.db import DB
from cvm_funds.pipeline.download import download_files
from cvm_funds.pipeline.extract import extract_archive
from cvm_funds.pipeline.load import ReportParser
from cvm_funds.settings import Settings


class MonthlyLoadError(RuntimeError):
    """Summary of the failed months in a run."""


def calculate_file_hash(file_path: Path) -> bytes:
    with file_path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").digest()


def run_informe_diario(
    from_date: str | None, to_date: str | None, settings: Settings
) -> None:
    db = DB(settings.db)
    zip_paths = download_files(from_date, to_date, settings)
    parser = ReportParser(settings.storage.root)
    extract_dir = (
        settings.storage.root / "extracted" / f"collected_at={date.today():%Y-%m-%d}"
    )
    published = 0
    failures: list[str] = []

    for archive_path in tqdm(zip_paths, desc="Updating files"):
        month = archive_path.stem.rsplit("_", 1)[-1]
        try:
            report_month = datetime.strptime(month, "%Y%m").date()
            csv_path = extract_archive(archive_path, extract_dir)
            source_hash = calculate_file_hash(csv_path)
            if db.get_month_hash(report_month) == source_hash:
                logger.debug("Skipping unchanged month {}", month)
                continue

            parquet_path = parser.process_file(csv_path, report_month)
            # Commit the monthly snapshot and its hash together so retries see a consistent state.
            with db.connect() as conn:
                row_count = db.add_or_replace_month(conn, report_month, parquet_path)
                db.update_month_hash(conn, report_month, source_hash, row_count)

            published += 1
            logger.info(f"Published {row_count:,} rows for {month}")

        # A month can fail independently. Keep only summaries so tracebacks release their data.
        except Exception as exc:  # noqa: BLE001
            logger.exception(f"Failed to process {archive_path.name}")
            failures.append(f"{month} ({type(exc).__name__})")

    skipped = len(zip_paths) - published - len(failures)
    logger.info(
        f"Processed {len(zip_paths)} months. Published {published}, skipped {skipped}, failed {len(failures)}."
    )
    if failures:
        raise MonthlyLoadError("Failed months: " + ", ".join(failures))
