import shutil
from datetime import date
from pathlib import Path

from loguru import logger
from tqdm import tqdm

from cvm_funds.settings import settings


def extract_archives(compressed_paths: list[Path]) -> list[Path]:
    dest_folder = settings.storage.root / "extracted" / f"collected_at={date.today():%Y-%m-%d}"
    dest_folder.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(dest_folder)

    if not compressed_paths:
        raise ValueError("No files to extract were given")

    for p in tqdm(compressed_paths, desc="Extracting files"):
        logger.debug(f"Extracting {p}")
        
        try:
            shutil.unpack_archive(p, extract_dir=dest_folder)

        except (shutil.ReadError, FileNotFoundError) as e:
            logger.error(f"Failed to extract {p}: {e}")
    
    ext_files = list(dest_folder.glob("*"))    
    if not ext_files:
        raise ValueError("No files were extracted")
    
    logger.info(f"Compressed raw files were extracted to {dest_folder}")

    return ext_files
