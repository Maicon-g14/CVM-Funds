from datetime import date
from pathlib import Path

import pandas as pd
from joblib import Parallel, delayed
from loguru import logger
from tqdm import tqdm

from cvm_funds.settings import settings
from cvm_funds.validation.silver import validate_silver


class ParseData:
    def __init__(self) -> None:
        self.default_load_path = settings.storage.bronze / f"collected_at={date.today():%Y-%m-%d}"
        self.store_folder = settings.storage.silver / f"processed_at={date.today():%Y-%m-%d}"
        self.store_folder.mkdir(parents=True, exist_ok=True)

    def load_csv(self, file_path: Path) -> pd.DataFrame:
        df = pd.read_csv(file_path, sep=";", encoding="latin-1", quotechar="'")

        column_mapping = {
            "CNPJ_FUNDO": "CNPJ_FUNDO_CLASSE",
            "TP_FUNDO": "TP_FUNDO_CLASSE",
        }

        ren_df = df.rename(columns=column_mapping)

        if "ID_SUBCLASSE" not in ren_df.columns:
            ren_df["ID_SUBCLASSE"] = pd.Series(pd.NA, index=ren_df.index, dtype="string")

        if ren_df.columns.has_duplicates:
            logger.debug(f"{list(df.columns)} renamed to {list(ren_df.columns)} from {file_path}")
            raise ValueError(f"Duplicated column names found: {list(ren_df.columns)} in {file_path}")

        return ren_df

    def load_data(self, files_path: list[Path] | None = None) -> Path:
        if not files_path:
            files_path = list(self.default_load_path.glob("*.csv"))

        logger.debug(f"Files to parse: {files_path}")
        
        dfs = Parallel(n_jobs=-1, backend="threading")(
            delayed(self.load_csv)(p) for p in tqdm(files_path, desc="Parsing files")
        )

        df = pd.concat(dfs).reset_index(drop=True)
        logger.debug(f"{len(df)} lines were parsed")

        df["DT_COMPTC"] = pd.to_datetime(df["DT_COMPTC"], errors="raise")
        df["PROCESSED_AT"] = date.today()

        df.drop_duplicates(inplace=True)    # there are rows entirely duplicated

        validate_silver(df)

        file_path = self.store_folder / "cvm_funds.parquet"
        df.to_parquet(file_path, index=False, engine="pyarrow")

        return file_path
