from datetime import date
from decimal import Decimal

import pyarrow.parquet as pq
import pytest
from loguru import logger
from pandera.errors import SchemaErrors

HEADER = (
    "TP_FUNDO_CLASSE;CNPJ_FUNDO_CLASSE;ID_SUBCLASSE;DT_COMPTC;VL_TOTAL;"
    "VL_QUOTA;VL_PATRIM_LIQ;CAPTC_DIA;RESG_DIA;NR_COTST"
)
ROW = "CLASSE;12.345.123/0001-12;0001;2026-11-01;999999999999999.99;1.123456789012;10.00;0.00;0.00;10"


@pytest.fixture
def loader(tmp_path):
    """Create a parser that writes under the temporary storage root."""
    from cvm_funds.pipeline.load import ReportParser

    return ReportParser(tmp_path / "data")


def test_round_trip_preserves_decimals_and_identifiers(tmp_path, monkeypatch):
    """Preserve decimals and identifiers from both CSV formats and drop identical rows."""
    from cvm_funds.pipeline.load import ReportParser

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DB__HOST", "localhost")
    for key in ("DB__NAME", "DB__USER", "DB__PASSWORD"):
        monkeypatch.delenv(key, raising=False)
    loader = ReportParser(tmp_path / "data")
    recent = tmp_path / "recent.csv"
    recent.write_text(f"{HEADER}\n{ROW}\n{ROW}\n", encoding="latin-1")
    historical = tmp_path / "historical.csv"
    header = HEADER.replace(
        "TP_FUNDO_CLASSE;CNPJ_FUNDO_CLASSE;ID_SUBCLASSE", "TP_FUNDO;CNPJ_FUNDO"
    )
    row = ROW.replace(
        "12.345.123/0001-12;0001;2026-11-01", "01.234.567/0001-12;2021-01-04"
    )
    historical.write_text(f"{header}\n{row}\n", encoding="latin-1")

    recent_path = loader.process_file(recent, date(2026, 11, 1))
    historical_path = loader.process_file(historical, date(2021, 1, 1))
    assert recent_path.name == "cvm_funds_202611.parquet"
    assert historical_path.name == "cvm_funds_202101.parquet"

    recent_result = pq.read_table(recent_path).to_pydict()
    historical_result = pq.read_table(historical_path).to_pydict()
    assert (
        recent_result["VL_TOTAL"]
        == historical_result["VL_TOTAL"]
        == [Decimal("999999999999999.99")]
    )
    assert (
        recent_result["VL_QUOTA"]
        == historical_result["VL_QUOTA"]
        == [Decimal("1.123456789012")]
    )
    assert recent_result["CNPJ_FUNDO_CLASSE"] == ["12.345.123/0001-12"]
    assert historical_result["CNPJ_FUNDO_CLASSE"] == ["01.234.567/0001-12"]
    assert recent_result["ID_SUBCLASSE"] == ["0001"]
    assert historical_result["ID_SUBCLASSE"] == [None]
    assert recent_result["DT_COMPTC"] == [date(2026, 11, 1)]
    assert historical_result["DT_COMPTC"] == [date(2021, 1, 4)]


@pytest.mark.parametrize(
    ("original", "invalid"),
    [
        pytest.param("999999999999999.99", "1000000000000000.00", id="total-overflow"),
        pytest.param("999999999999999.99", "1.001", id="total-extra-decimal-place"),
        pytest.param(
            "1.123456789012", "1.1234567890123", id="quota-extra-decimal-place"
        ),
        pytest.param("1.123456789012", "inf", id="infinite-quota"),
        pytest.param("2026-11-01", "2026-11-31", id="invalid-calendar-date"),
    ],
)
def test_rejects_invalid_raw_value_with_context(tmp_path, loader, original, invalid):
    """Log the source file and raw value when CSV conversion fails."""
    path = tmp_path / "invalid.csv"
    path.write_text(f"{HEADER}\n{ROW.replace(original, invalid)}\n", encoding="latin-1")

    messages = []
    sink = logger.add(messages.append, level="ERROR")
    try:
        with pytest.raises(ExceptionGroup, match=path.name):
            loader.process_file(path, date(2026, 11, 1))
    finally:
        logger.remove(sink)

    assert any(path.name in message and invalid in message for message in messages)


def test_conflicting_duplicate_preserves_previous_parquet(tmp_path, loader):
    """Report both conflicting rows and keep the previous Parquet for that month."""
    december = tmp_path / "december.csv"
    row = ROW.replace(";0001;", ";;").replace("2026-11-01", "2026-12-01")
    december.write_text(f"{HEADER}\n{row}\n", encoding="latin-1")
    december_path = loader.process_file(december, date(2026, 12, 1))
    saved = december_path.read_bytes()

    conflicting = tmp_path / "conflicting.csv"
    other = row.replace("1.123456789012", "2.123456789012")
    conflicting.write_text(f"{HEADER}\n{row}\n{other}\n", encoding="latin-1")

    with pytest.raises(SchemaErrors):
        loader.process_file(conflicting, date(2026, 12, 1))

    assert december_path.read_bytes() == saved
    reports = list((tmp_path / "data" / "diagnostics").glob("*.csv"))
    assert len(reports) == 1
    report = reports[0].read_text()
    assert "multiple_fields_uniqueness" in report
    assert "2026-12-01" in report
    assert "1.123456789012" in report
    assert "2.123456789012" in report


@pytest.mark.parametrize(
    ("row", "column"),
    [
        pytest.param(
            ROW.replace(";0001;", ";0123456789012345;"),
            "ID_SUBCLASSE",
            id="subclass-id-too-long",
        ),
        pytest.param(
            ROW.replace("12.345.123/0001-12", "012.345.123/0001-12"),
            "CNPJ_FUNDO_CLASSE",
            id="invalid-cnpj",
        ),
        pytest.param(
            ROW.replace("CLASSE;", "A" * 21 + ";"),
            "TP_FUNDO_CLASSE",
            id="fund-type-too-long",
        ),
        pytest.param(
            ROW.removesuffix(";10") + ";10000000000",
            "NR_COTST",
            id="investor-count-above-limit",
        ),
        pytest.param(
            ROW.replace(";10.00;0.00;", ";10.00;-0.01;"),
            "CAPTC_DIA",
            id="negative-subscriptions",
        ),
    ],
)
def test_reports_values_outside_the_silver_contract(tmp_path, loader, row, column):
    """Reject values that parse but violate the Silver contract."""
    path = tmp_path / "invalid.csv"
    path.write_text(f"{HEADER}\n{row}\n", encoding="latin-1")

    with pytest.raises(SchemaErrors) as error:
        loader.process_file(path, date(2026, 11, 1))

    assert set(error.value.failure_cases["column"]) == {column}


def test_pandera_rejects_float_measure_without_coercing_it(tmp_path, loader):
    """Reject a float in a column that must preserve exact decimal values."""
    from cvm_funds.validation.silver import validate_silver

    path = tmp_path / "valid.csv"
    path.write_text(f"{HEADER}\n{ROW}\n", encoding="latin-1")
    df = loader.load_csv(path)
    df["VL_TOTAL"] = df["VL_TOTAL"].astype("float64")

    with pytest.raises(SchemaErrors, match="float64") as error:
        validate_silver(df, loader.diagnostics_dir)

    assert error.value.failure_cases["column"].tolist() == ["VL_TOTAL"]


def test_calculate_file_hash_returns_sha256_bytes(tmp_path):
    """Return the binary SHA-256 digest for known file contents."""
    from cvm_funds.pipeline.run import calculate_file_hash

    path = tmp_path / "sample.txt"
    path.write_bytes(b"abc")
    expected = bytes.fromhex(
        "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    )

    assert calculate_file_hash(path) == expected


def test_rejects_wrong_report_month_before_writing(tmp_path, loader):
    """Reject a CSV whose data belongs to a different month than requested."""
    path = tmp_path / "report.csv"
    path.write_text(f"{HEADER}\n{ROW}\n", encoding="latin-1")

    with pytest.raises(ValueError, match="differs from intra-file month"):
        loader.process_file(path, date(2026, 12, 1))

    assert not list(loader.store_folder.glob("*.parquet"))


def test_rejects_multiple_competences_in_one_csv(tmp_path, loader):
    """Require a single report month per CSV before naming the Parquet."""
    path = tmp_path / "mixed.csv"
    other_month = ROW.replace("2026-11-01", "2026-12-01")
    path.write_text(f"{HEADER}\n{ROW}\n{other_month}\n", encoding="latin-1")

    with pytest.raises(ValueError, match="only one report month"):
        loader.process_file(path, date(2026, 11, 1))
