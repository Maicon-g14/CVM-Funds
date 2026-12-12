from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile


def extract_archive(archive_path: Path, dest_folder: Path) -> Path:
    expected_name = f"{archive_path.stem}.csv"

    with ZipFile(archive_path) as archive:
        files = [entry.filename for entry in archive.infolist() if not entry.is_dir()]
        if files != [expected_name]:
            raise ValueError(
                f"{archive_path.name}: expected one file named {expected_name}"
            )

        dest_folder.mkdir(parents=True, exist_ok=True)
        # A CRC error can surface on the last read. Replace the CSV only after extraction.
        with TemporaryDirectory(dir=dest_folder) as staging:
            csv_path = Path(archive.extract(expected_name, staging))
            if not csv_path.stat().st_size:
                raise ValueError(f"{expected_name} is empty")
            return csv_path.replace(dest_folder / expected_name)
