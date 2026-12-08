from datetime import date
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc
from loguru import logger
from tqdm import tqdm

from cvm_funds.pipelines.informe_diario.contract import SILVER_DTYPES
from cvm_funds.settings import settings
from cvm_funds.validation.silver import validate_silver


def cast_csv_column(values: pd.Series, dtype: pd.ArrowDtype, file_path: Path) -> pd.Series:
    data_type = dtype.pyarrow_dtype
    raw = pa.array(values, type=pa.string())

    try:
        converted = pc.cast(raw, data_type, safe=True)
        return pd.Series(converted, index=values.index, dtype=dtype)
    
    except pa.ArrowInvalid:
        # to locate the bad values
        e_group = []
        for index, value in zip(values.index, raw, strict=True):
            try:
                value.cast(data_type, safe=True)
            except pa.ArrowInvalid as exc:
                e_group.append(exc)
                logger.error(
                    f"{file_path}: column {values.name}, record {index + 1}: "
                    f"cannot convert {value.as_py()!r} to {data_type}"
                )
        
        raise ExceptionGroup(f"Error in column conversion on {file_path}", e_group)


class ParseData:
    def __init__(self) -> None:
        self.default_load_path = settings.storage.bronze / f"collected_at={date.today():%Y-%m-%d}"
        self.store_folder = settings.storage.silver / f"processed_at={date.today():%Y-%m-%d}"
        self.store_folder.mkdir(parents=True, exist_ok=True)

    def load_csv(self, file_path: Path) -> pd.DataFrame:
        column_mapping = {
            "CNPJ_FUNDO": "CNPJ_FUNDO_CLASSE",
            "TP_FUNDO": "TP_FUNDO_CLASSE",
        }

        df = pd.read_csv(
            file_path,
            sep=";",
            encoding="latin-1",
            quotechar="'",
            dtype="string",
            keep_default_na=False,
            na_values=[""],
        ).rename(columns=column_mapping)

        if df.empty:
            raise ValueError(f"{file_path}: no informe diário records")
        if df.columns.has_duplicates:
            raise ValueError(f"{file_path}: duplicate columns after normalizing the header - {list(df.columns)}")

        if "ID_SUBCLASSE" not in df:
            df["ID_SUBCLASSE"] = pd.Series(pd.NA, index=df.index, dtype="string")

        for column_name, dtype in SILVER_DTYPES.items():
            df[column_name] = cast_csv_column(df[column_name], dtype, file_path)

        df = df.drop_duplicates()
        df["PROCESSED_AT"] = date.today()
        return df

    def load_data(self, files_path: list[Path] | None = None) -> list[Path]:
        processed_paths = []
        if not files_path:
            files_path = list(self.default_load_path.glob("*.csv"))

        logger.debug(f"Files to parse: {files_path}")
        
        for file_path in tqdm(files_path, desc="Parsing files"):
            df = validate_silver(self.load_csv(file_path))
            
            if df["DT_COMPTC"].max().replace(day=1) != df["DT_COMPTC"].min().replace(day=1):
                raise ValueError(f"{file_path}: expected only one report month per file")

            output_path = self.store_folder / f"cvm_funds_{report_month:%Y%m}.parquet"
            df.to_parquet(output_path, engine="pyarrow", index=False)
            logger.debug(f"Stored {len(df)} rows to {output_path}")
            processed_paths.append(output_path)

        return processed_paths
