import shutil
from datetime import date
from pathlib import Path

from loguru import logger
from tqdm import tqdm

from cvm_funds.settings import settings


def extract_archives(compressed_paths: Path | list[Path]) -> list[Path]:
    dest_folder = settings.storage.bronze / f"collected_at={date.today():%Y-%m-%d}/extracted/"
    dest_folder.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(dest_folder)

    compressed_paths = [compressed_paths] if isinstance(compressed_paths, Path) else compressed_paths

    for p in tqdm(compressed_paths, desc="Extracting files"):
        logger.debug(f"Extracting {p}")
        
        try:
            shutil.unpack_archive(p, extract_dir=dest_folder)

        except (shutil.ReadError, FileNotFoundError) as e:
            logger.error(f"Failed to extract {p}: {e}")
    
    logger.info(f"Compressed raw files were extracted to {dest_folder}")

    return list(dest_folder.glob("*"))
