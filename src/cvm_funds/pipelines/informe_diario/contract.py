import pandas as pd
import pyarrow as pa

SILVER_DTYPES = {
    "DT_COMPTC": pd.ArrowDtype(pa.date32()),
    "VL_TOTAL": pd.ArrowDtype(pa.decimal128(17, 2)),
    "VL_QUOTA": pd.ArrowDtype(pa.decimal128(27, 12)),
    "VL_PATRIM_LIQ": pd.ArrowDtype(pa.decimal128(17, 2)),
    "CAPTC_DIA": pd.ArrowDtype(pa.decimal128(17, 2)),
    "RESG_DIA": pd.ArrowDtype(pa.decimal128(17, 2)),
    "NR_COTST": pd.ArrowDtype(pa.int64()),
}
