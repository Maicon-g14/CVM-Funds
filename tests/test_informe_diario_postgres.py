import os
from datetime import date, datetime
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock
from zipfile import ZipFile

import psycopg
import pytest

HEADER = (
    "TP_FUNDO_CLASSE;CNPJ_FUNDO_CLASSE;ID_SUBCLASSE;DT_COMPTC;VL_TOTAL;"
    "VL_QUOTA;VL_PATRIM_LIQ;CAPTC_DIA;RESG_DIA;NR_COTST"
)
ROW = "CLASSE;12.345.123/0001-12;0001;2026-11-01;999999999999999.99;1.123456789012;10.00;0.00;0.00;10"


def test_monthly_publication_and_rollback(local_settings, monkeypatch, requests_mock):
    """Keep report rows and their source hash consistent across monthly loads."""
    from cvm_funds.pipelines.informe_diario import download, run

    dsn = os.environ.get("CVM_TEST_POSTGRES_DSN")
    if not dsn:
        pytest.skip("Set CVM_TEST_POSTGRES_DSN to a disposable PostgreSQL database")

    clock = Mock(wraps=datetime)
    clock.now.return_value = datetime(2026, 12, 1)
    monkeypatch.setattr(download, "datetime", clock)

    with psycopg.connect(dsn) as conn:
        database, reports, state = conn.execute(
            """SELECT current_database(), to_regclass('silver.daily_fund_report'),
                      to_regclass('operations.daily_fund_report_load_state')"""
        ).fetchone()
        assert database.endswith("_test") and reports is None and state is None, (
            "Use a fresh, disposable database whose name ends in _test"
        )
        for script in sorted((Path(__file__).resolve().parents[1] / "sql").glob("00[12]_*.sql")):
            conn.execute(script.read_text())

    monkeypatch.setattr(run.DB, "connect", lambda self: psycopg.connect(dsn))

    def serve(month, *rows):
        name = f"inf_diario_fi_{month}"
        buffer = BytesIO()
        with ZipFile(buffer, "w") as archive:
            archive.writestr(f"{name}.csv", "\n".join((HEADER, *rows)) + "\n")
        requests_mock.get(
            f"{run.settings.cvm.base_url}/dados/FI/DOC/INF_DIARIO/DADOS/{name}.zip",
            content=buffer.getvalue(),
        )

    def snapshot():
        with psycopg.connect(dsn) as conn:
            rows = conn.execute(
                "SELECT dt_comptc, vl_quota FROM silver.daily_fund_report ORDER BY dt_comptc"
            ).fetchall()
            state = conn.execute(
                "SELECT report_month, source_sha256, row_count "
                "FROM operations.daily_fund_report_load_state ORDER BY report_month"
            ).fetchall()
        return rows, state

    # Publish two months and verify that each has its own load state.
    november = date(2026, 11, 1)
    october = date(2026, 10, 1)
    oct_row = ROW.replace("2026-11-01", "2026-10-01")
    serve("202610", oct_row)
    serve("202611", ROW, ROW.replace("2026-11-01", "2026-11-02"))
    run.run_informe_diario("202610", "202611")
    first_rows, first_state = snapshot()
    assert [day for day, _ in first_rows] == [october, november, date(2026, 11, 2)]
    assert [(month, count) for month, _, count in first_state] == [(october, 1), (november, 2)]

    # Rerun with unchanged sources and fail if the parser runs again.
    def unexpected_processing(*args, **kwargs):
        pytest.fail("An unchanged hash must skip the parser")

    with monkeypatch.context() as patch:
        patch.setattr(run.ParseData, "process_file", unexpected_processing)
        run.run_informe_diario("202610", "202611")
    assert snapshot() == (first_rows, first_state)

    # Replace November and verify that the row removed at the source disappears.
    corrected = ROW.replace("1.123456789012", "2.123456789012")
    serve("202611", corrected)
    run.run_informe_diario("202611", "202611")
    corrected_rows, corrected_state = snapshot()
    assert corrected_rows == [first_rows[0], (november, Decimal("2.123456789012"))]
    assert corrected_state[0] == first_state[0]
    assert corrected_state[1][1] != first_state[1][1]
    assert corrected_state[1][2] == 1

    # Fail November's hash update after COPY to verify rollback for November alone.
    original_update = run.DB.update_month_hash
    monkeypatch.setattr(
        run.DB, "update_month_hash",
        lambda self, conn, month, digest, count: original_update(
            self, conn, month, b"invalid" if month == november else digest, count
        ),
    )
    serve("202610", oct_row.replace("1.123456789012", "3.123456789012"))
    serve("202611", ROW)
    with pytest.raises(ExceptionGroup) as exc_info:
        run.run_informe_diario("202610", "202611")

    assert any(isinstance(error, psycopg.errors.CheckViolation) for error in exc_info.value.exceptions)
    rows, state = snapshot()
    assert rows == [(october, Decimal("3.123456789012")), corrected_rows[1]]
    assert state[0][1] != corrected_state[0][1]
    assert state[1] == corrected_state[1]
