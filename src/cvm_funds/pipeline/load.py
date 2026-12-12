from datetime import date
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc
from loguru import logger

from cvm_funds.pipeline.contract import SILVER_DTYPES
from cvm_funds.validation.silver import validate_silver


def cast_csv_column(
    values: pd.Series, dtype: pd.ArrowDtype, file_path: Path
) -> pd.Series:
    data_type = dtype.pyarrow_dtype
    raw = pa.array(values, type=pa.string())

    try:
        converted = pc.cast(raw, data_type, safe=True)
        return pd.Series(converted, index=values.index, dtype=dtype)

    except pa.ArrowInvalid:
        # Arrow reports the failed cast without identifying the CSV record.
        conversion_errors = []
        for index, value in zip(values.index, raw, strict=True):
            try:
                value.cast(data_type, safe=True)
            except pa.ArrowInvalid as exc:
                conversion_errors.append(exc)
                logger.error(
                    f"{file_path}: column {values.name}, record {index + 1}: "
                    f"cannot convert {value.as_py()!r} to {data_type}"
                )

        raise ExceptionGroup(
            f"Error in column conversion on {file_path}", conversion_errors
        )


class ReportParser:
    def __init__(self, storage_root: Path) -> None:
        self.diagnostics_dir = storage_root / "diagnostics"
        self.store_folder = (
            storage_root / "silver" / f"processed_at={date.today():%Y-%m-%d}"
        )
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
            raise ValueError(
                f"{file_path}: duplicate columns after normalizing the header - {list(df.columns)}"
            )

        # Older reports predate subclasses. Keep the same key columns for every year.
        if "ID_SUBCLASSE" not in df:
            df["ID_SUBCLASSE"] = pd.Series(pd.NA, index=df.index, dtype="string")

        for column_name, dtype in SILVER_DTYPES.items():
            df[column_name] = cast_csv_column(df[column_name], dtype, file_path)

        # Pandera rejects conflicting business keys after identical rows are removed.
        df = df.drop_duplicates()
        df["PROCESSED_AT"] = date.today()
        return df

    def process_file(self, file_path: Path, report_month: date) -> Path:
        df = validate_silver(self.load_csv(file_path), self.diagnostics_dir)
        min_boundary = df["DT_COMPTC"].min().replace(day=1)
        max_boundary = df["DT_COMPTC"].max().replace(day=1)

        if min_boundary != max_boundary:
            raise ValueError(f"{file_path}: expected only one report month per file")
        if report_month != min_boundary:
            raise ValueError(
                f"{file_path}: {report_month=} differs from intra-file month {min_boundary}"
            )

        output_path = self.store_folder / f"cvm_funds_{report_month:%Y%m}.parquet"
        df.to_parquet(output_path, engine="pyarrow", index=False)
        logger.debug(f"Stored {len(df)} rows to {output_path}")

        return output_path
