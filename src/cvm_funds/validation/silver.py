from datetime import datetime

import pandas as pd
from pandera.errors import SchemaErrors
from pandera.pandas import Check, Column, DataFrameSchema, Date

from cvm_funds.pipelines.informe_diario.contract import SILVER_DTYPES
from cvm_funds.settings import settings

cnpj_regex = r"^\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}$"

funds_schema = DataFrameSchema(
    columns={
        "TP_FUNDO_CLASSE": Column(str, checks=Check.str_length(min_value=1, max_value=20)),
        "CNPJ_FUNDO_CLASSE": Column(str, checks=Check.str_matches(cnpj_regex)),
        "ID_SUBCLASSE": Column(str, nullable=True, checks=Check.str_length(max_value=15)),
        "DT_COMPTC": Column(SILVER_DTYPES["DT_COMPTC"]),
        "VL_TOTAL": Column(SILVER_DTYPES["VL_TOTAL"]),
        "VL_QUOTA": Column(SILVER_DTYPES["VL_QUOTA"]),
        "VL_PATRIM_LIQ": Column(SILVER_DTYPES["VL_PATRIM_LIQ"]),
        "CAPTC_DIA": Column(SILVER_DTYPES["CAPTC_DIA"], checks=Check.ge(0)),
        "RESG_DIA": Column(SILVER_DTYPES["RESG_DIA"], checks=Check.ge(0)),
        "NR_COTST": Column(
            SILVER_DTYPES["NR_COTST"],
            checks=Check.in_range(0, 9_999_999_999),
        ),
        "PROCESSED_AT": Column(Date),
    },
    strict=True,
    unique_column_names=True,
    unique=[
        "DT_COMPTC",
        "CNPJ_FUNDO_CLASSE",
        "ID_SUBCLASSE",
        "TP_FUNDO_CLASSE",
    ],
    report_duplicates="all",
)


def validate_silver(df: pd.DataFrame) -> pd.DataFrame:
    try:
        return funds_schema.validate(df, lazy=True)
    except SchemaErrors as e:
        report_path = settings.storage.root / "diagnostics"
        report_path.mkdir(parents=True, exist_ok=True)
        
        timestamp = datetime.now().strftime("%Y%m%dT%H%M%S_%f")
        report_path /= f"silver_failure_{timestamp}.csv"

        cases = e.failure_cases.rename(columns={"index": "row_index"})
        failed_index = df.index.intersection(cases["row_index"].dropna())
        failed_rows = df.loc[failed_index].add_prefix("row_")

        report = cases.merge(
            failed_rows,
            how="left",
            left_on="row_index",
            right_index=True,
        )

        report.to_csv(report_path, index=False)
        raise
