from datetime import datetime

import numpy as np
from pandera import Check, Date
from pandera.errors import SchemaErrors
from pandera.pandas import Column, DataFrameSchema, DateTime

from cvm_funds.settings import settings

cnpj_regex = r"^\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}$"

funds_schema = DataFrameSchema(
    columns={
        "TP_FUNDO_CLASSE": Column(str, checks=Check.str_length(min_value=1)),
        "CNPJ_FUNDO_CLASSE": Column(str, checks=Check.str_matches(cnpj_regex)),
        "ID_SUBCLASSE": Column(str, nullable=True),
        "DT_COMPTC": Column(DateTime),
        "VL_TOTAL": Column(float, checks=Check(np.isfinite, name="finite")),
        "VL_QUOTA": Column(float, checks=Check(np.isfinite, name="finite")),
        "VL_PATRIM_LIQ": Column(float, checks=Check(np.isfinite, name="finite")),
        "CAPTC_DIA": Column(float, checks=Check.ge(0)),
        "RESG_DIA": Column(float, checks=Check.ge(0)),
        "NR_COTST": Column(int, checks=Check.ge(0)),
        "PROCESSED_AT": Column(Date)
    },
    strict=True,
    unique_column_names=True,
    unique=[
        "TP_FUNDO_CLASSE",
        "CNPJ_FUNDO_CLASSE",
        "ID_SUBCLASSE",
        "DT_COMPTC",
        "PROCESSED_AT",
    ],
    report_duplicates="all",
)


def validate_silver(df):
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