from pandera import Check, Date
from pandera.pandas import Column, DataFrameSchema, DateTime

cnpj_regex = r"^\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}$"

def unique_subset(columns):
    return Check(
        lambda df: ~df.duplicated(subset=columns).any(),
        error=f"Duplicated rows based on {columns=}"
    )

funds_schema = DataFrameSchema(
    columns={
        "TP_FUNDO_CLASSE": Column(str, nullable=False),
        "CNPJ_FUNDO_CLASSE": Column(str, nullable=False, checks=Check.str_matches(cnpj_regex)),
        "ID_SUBCLASSE": Column(str, nullable=False, required=False),
        "DT_COMPTC": Column(DateTime, nullable=False),
        "VL_TOTAL": Column(float, nullable=False),
        "VL_QUOTA": Column(float, nullable=False),
        "VL_PATRIM_LIQ": Column(float, nullable=False),
        "CAPTC_DIA": Column(float, nullable=False, checks=Check.ge(0)),
        "RESG_DIA": Column(float, nullable=False, checks=Check.ge(0)),
        "NR_COTST": Column(int, nullable=False, checks=Check.ge(0)),
        "PROCESSED_AT": Column(Date, nullable=False)
    },
    strict=True,
    unique_column_names=True,
    checks=[
        unique_subset(["TP_FUNDO_CLASSE", "CNPJ_FUNDO_CLASSE", "ID_SUBCLASSE", "DT_COMPTC", "PROCESSED_AT"])
    ]
)


def validate_silver(df):
    return funds_schema.validate(df, lazy=True)