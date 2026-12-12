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
ROW = "CLASSE;12.345.123/0001-12;;2026-11-01;999999999999999.99;1.123456789012;10.00;0.00;0.00;10"


@pytest.fixture(scope="module")
def postgres_dsn():
    dsn = os.environ.get("CVM_TEST_POSTGRES_DSN")
    if not dsn:
        pytest.skip("Set CVM_TEST_POSTGRES_DSN to a disposable PostgreSQL database")

    with psycopg.connect(dsn) as conn:
        database, reports, state = conn.execute(
            """SELECT current_database(), to_regclass('silver.daily_fund_report'),
                      to_regclass('operations.daily_fund_report_load_state')"""
        ).fetchone()
        assert database.endswith("_test") and reports is None and state is None, (
            "Use a fresh, disposable database whose name ends in _test"
        )
        for script in sorted(
            (Path(__file__).resolve().parents[1] / "sql").glob("[0-9][0-9][0-9]_*.sql")
        ):
            conn.execute(script.read_text())

    return dsn


def test_monthly_publication_and_rollback(
    postgres_dsn, local_settings, monkeypatch, requests_mock
):
    """Reflect committed revisions in Silver and Gold and preserve both after rollback."""
    from cvm_funds.pipeline import download, run

    dsn = postgres_dsn
    clock = Mock(wraps=datetime)
    clock.now.return_value = datetime(2026, 12, 1)
    monkeypatch.setattr(download, "datetime", clock)
    monkeypatch.setattr(run.DB, "connect", lambda self: psycopg.connect(dsn))

    base_url = local_settings.cvm.base_url

    def serve(month, *rows, member_month=None):
        name = f"inf_diario_fi_{month}"
        member_name = f"inf_diario_fi_{member_month}" if member_month else name
        buffer = BytesIO()
        with ZipFile(buffer, "w") as archive:
            archive.writestr(f"{member_name}.csv", "\n".join((HEADER, *rows)) + "\n")
        requests_mock.get(
            f"{base_url}/dados/FI/DOC/INF_DIARIO/DADOS/{name}.zip",
            content=buffer.getvalue(),
        )

    def snapshot():
        with psycopg.connect(dsn) as conn:
            rows = conn.execute(
                "SELECT dt_comptc, vl_quota, vl_total FROM silver.daily_fund_report ORDER BY dt_comptc"
            ).fetchall()
            state = conn.execute(
                "SELECT report_month, source_sha256, row_count "
                "FROM operations.daily_fund_report_load_state ORDER BY report_month"
            ).fetchall()
            metrics = conn.execute(
                "SELECT report_month, net_inflow, net_assets, net_assets_as_of, reported_days "
                "FROM gold.monthly_fund_metrics ORDER BY report_month"
            ).fetchall()
        return rows, state, metrics

    # Publish two months and verify that each has its own load state.
    november = date(2026, 11, 1)
    october = date(2026, 10, 1)
    oct_row = ROW.replace("2026-11-01", "2026-10-01")
    serve("202610", oct_row)
    serve("202611", ROW, ROW.replace("2026-11-01", "2026-11-02"))
    run.run_informe_diario("202610", "202611", local_settings)
    first_rows, first_state, first_metrics = snapshot()
    assert [day for day, _, _ in first_rows] == [october, november, date(2026, 11, 2)]
    assert [(month, count) for month, _, count in first_state] == [
        (october, 1),
        (november, 2),
    ]
    assert first_metrics == [
        (october, Decimal("0.00"), Decimal("10.00"), october, 1),
        (november, Decimal("0.00"), Decimal("10.00"), date(2026, 11, 2), 2),
    ]

    # Rerun with unchanged sources and fail if the parser runs again.
    def unexpected_processing(*args, **kwargs):
        pytest.fail("An unchanged hash must skip the parser")

    with monkeypatch.context() as patch:
        patch.setattr(run.ReportParser, "process_file", unexpected_processing)
        run.run_informe_diario("202610", "202611", local_settings)
    assert snapshot() == (first_rows, first_state, first_metrics)

    # Replace November with one revised row that has no portfolio value and reports a redemption.
    corrected = (
        "CLASSE;12.345.123/0001-12;;2026-11-01;;2.123456789012;12.50;0.25;1.00;10"
    )
    serve("202611", corrected)
    run.run_informe_diario("202611", "202611", local_settings)
    corrected_rows, corrected_state, corrected_metrics = snapshot()
    assert corrected_rows == [
        first_rows[0],
        (november, Decimal("2.123456789012"), None),
    ]
    assert corrected_state[0] == first_state[0]
    assert corrected_state[1][1] != first_state[1][1]
    assert corrected_state[1][2] == 1
    assert corrected_metrics == [
        first_metrics[0],
        (november, Decimal("-0.75"), Decimal("12.50"), november, 1),
    ]

    # Fail November's hash update after COPY to verify rollback for November alone.
    original_update = run.DB.update_month_hash
    monkeypatch.setattr(
        run.DB,
        "update_month_hash",
        lambda self, conn, month, digest, count: original_update(
            self, conn, month, b"invalid" if month == november else digest, count
        ),
    )
    serve("202610", oct_row.replace("1.123456789012", "3.123456789012"))
    serve("202611", ROW)
    with pytest.raises(run.MonthlyLoadError, match=r"202611 \(CheckViolation\)"):
        run.run_informe_diario("202610", "202611", local_settings)

    rows, state, metrics = snapshot()
    assert rows == [
        (october, Decimal("3.123456789012"), first_rows[0][2]),
        corrected_rows[1],
    ]
    assert state[0][1] != corrected_state[0][1]
    assert state[1] == corrected_state[1]
    assert metrics == corrected_metrics

    # A bad archive fails the batch while a valid neighboring month still commits.
    serve("202610", oct_row.replace("1.123456789012", "4.123456789012"))
    requests_mock.get(
        f"{base_url}/dados/FI/DOC/INF_DIARIO/DADOS/inf_diario_fi_202611.zip",
        content=b"corrupt archive",
    )
    with pytest.raises(run.MonthlyLoadError, match=r"202611 \(BadZipFile\)"):
        run.run_informe_diario("202610", "202611", local_settings)
    after_corrupt = snapshot()
    assert after_corrupt[0][0][1] == Decimal("4.123456789012")
    assert after_corrupt[1][0][1] != state[0][1]
    assert after_corrupt[0][1] == rows[1]
    assert after_corrupt[1][1] == state[1]

    # A November ZIP must not redirect the replacement to October.
    serve("202611", oct_row, member_month="202610")
    with pytest.raises(run.MonthlyLoadError, match=r"202611 \(ValueError\)"):
        run.run_informe_diario("202611", "202611", local_settings)
    assert snapshot() == after_corrupt


def test_gold_metrics_and_ranking(postgres_dsn):
    """Aggregate each eligible CNPJ by month and assign tied inflows the same rank."""
    first_fund = "11.111.111/0001-11"
    second_fund = "22.222.222/0001-22"
    third_fund = "33.333.333/0001-33"
    ambiguous_fund = "44.444.444/0001-44"
    subclass_only_fund = "55.555.555/0001-55"
    october = date(2025, 10, 1)
    november = date(2025, 11, 1)
    first_day = date(2025, 10, 2)
    last_day = date(2025, 10, 31)
    observations = [
        # CNPJ, type, subclass, report date, net assets, subscriptions, redemptions.
        (first_fund, "FUNDO", None, first_day, "1000.00", "80.10", "20.00"),
        (first_fund, "CLASSE", None, last_day, "980.00", "0.00", "20.05"),
        (first_fund, "CLASSE", "0001", last_day, "500.00", "500.00", "0.00"),
        (first_fund, "CLASSE", None, november, "990.00", "0.00", "1.00"),
        (second_fund, "CLASSE", None, first_day, "200.00", "40.05", "0.00"),
        (third_fund, "CLASSE", None, first_day, "300.00", "39.99", "0.00"),
        (ambiguous_fund, "FUNDO", None, first_day, "100.00", "100.00", "0.00"),
        (ambiguous_fund, "CLASSE", None, first_day, "200.00", "200.00", "0.00"),
        (ambiguous_fund, "CLASSE", None, last_day, "300.00", "300.00", "0.00"),
        (ambiguous_fund, "CLASSE", None, november, "100.00", "0.00", "2.00"),
        (subclass_only_fund, "CLASSE", "0001", last_day, "500.00", "500.00", "0.00"),
    ]

    with psycopg.connect(postgres_dsn) as conn, conn.transaction(force_rollback=True):
        with conn.cursor() as cursor:
            cursor.executemany(
                """
                INSERT INTO silver.daily_fund_report (
                    cnpj_fundo_classe, tp_fundo_classe, id_subclasse, dt_comptc,
                    vl_patrim_liq, captc_dia, resg_dia, vl_total, vl_quota, nr_cotst, processed_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, 0, 0, 0, CURRENT_DATE)
                """,
                observations,
            )
        metrics = conn.execute(
            """
            SELECT report_month, tp_fundo_classe, net_inflow, net_assets, net_assets_as_of, reported_days
            FROM gold.monthly_fund_metrics
            WHERE cnpj_fundo_classe = %s
            ORDER BY report_month
            """,
            (first_fund,),
        ).fetchall()
        ranking = conn.execute(
            """
            SELECT report_month, cnpj_fundo_classe, inflow_rank
            FROM gold.monthly_net_inflow_ranking
            WHERE report_month IN (%s, %s)
            ORDER BY report_month, inflow_rank, cnpj_fundo_classe
            """,
            (october, november),
        ).fetchall()

    assert metrics == [
        (october, "CLASSE", Decimal("40.05"), Decimal("980.00"), last_day, 2),
        (november, "CLASSE", Decimal("-1.00"), Decimal("990.00"), november, 1),
    ]
    assert ranking == [
        (october, first_fund, 1),
        (october, second_fund, 1),
        (october, third_fund, 2),
        (november, first_fund, 1),
        (november, ambiguous_fund, 2),
    ]
