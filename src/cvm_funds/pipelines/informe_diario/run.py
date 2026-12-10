
import hashlib
from datetime import datetime
from pathlib import Path

from loguru import logger
from tqdm import tqdm

from cvm_funds.pipelines.informe_diario.db import DB
from cvm_funds.pipelines.informe_diario.download import download_files
from cvm_funds.pipelines.informe_diario.extract import extract_archives
from cvm_funds.pipelines.informe_diario.load import ParseData
from cvm_funds.settings import settings


def extract_hash(fp: Path) -> bytes:
    with open(fp, "rb") as f:
        fhash = hashlib.file_digest(f, "sha256").digest()       # read files by chunks
        logger.debug(f"{fp.stem} produced {fhash}")

    return fhash


def run_informe_diario(from_date: str | None, to_date: str | None):
    excs = []
    zip_paths = download_files(from_date, to_date)
    csv_paths = extract_archives(zip_paths)
    db = DB(settings.db)

    for p in tqdm(csv_paths, desc="Updating files"):
        try:
            local_hash = extract_hash(p)
            local_report_month = datetime.strptime(p.stem.rsplit("_", 1)[-1], "%Y%m").date()        
            db_hash = db.get_month_hash(local_report_month)

            if db_hash == local_hash:
                logger.debug(f"Skipping {db_hash}")
                continue

            parser = ParseData()
            parquet_path = parser.process_file(p, local_report_month)
            
            logger.success(f"Parquet data successfully generated on {parquet_path}")

            with db.connect() as conn:
                row_count = db.add_or_replace_month(conn, local_report_month, parquet_path)
                db.update_month_hash(conn, local_report_month, local_hash, row_count)

        except Exception as exc:
            logger.error(f"Failed to process file {p} - {exc}")
            exc.add_note(f"File: {p}")
            excs.append(exc)

    if excs:
        raise ExceptionGroup("One or more files have failed to be processed", excs)
    