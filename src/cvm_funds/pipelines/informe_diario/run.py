
import hashlib
from pathlib import Path

from loguru import logger

from cvm_funds.pipelines.informe_diario.download import download_files
from cvm_funds.pipelines.informe_diario.extract import extract_archives
from cvm_funds.pipelines.informe_diario.load import ParseData


def extract_hash(file_paths: Path | list[Path]) -> str:
    paths = [file_paths] if isinstance(file_paths, Path) else file_paths
    hashes = ""

    for p in sorted(paths):
        with open(p, "rb") as f:
            fhash = hashlib.file_digest(f, "md5").hexdigest()       # read files by chunks

        logger.debug(f"{p} produced {fhash}")
        hashes += fhash
    
    return hashlib.md5(hashes.encode()).hexdigest()

def run_informe_diario(from_date: str | None, to_date: str | None):
    zip_paths = download_files(from_date, to_date)
    csv_paths = extract_archives(zip_paths)

    if not from_date and not to_date:
        # fetch hash from db
        db_hash = ""
        logger.debug(f"DB hash: {db_hash}")
        
        new_hash = extract_hash(csv_paths)
        logger.debug(f"Produced hash: {new_hash}")

        if new_hash == db_hash:
            logger.success("No new files were identified")
            return

    p = ParseData()
    parquet_path = p.load_data(csv_paths)
    
    logger.success(f"Parquet data successfully generated on {parquet_path}")
    