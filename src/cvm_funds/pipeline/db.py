from datetime import date
from pathlib import Path

import psycopg
import pyarrow.parquet as pq
from dateutil.relativedelta import relativedelta

from cvm_funds.adapters.postgres import Postgres


class DB(Postgres):
    def get_month_hash(self, report_month: date) -> bytes | None:
        row = self.fetch_one(
            """
            SELECT source_sha256
            FROM operations.daily_fund_report_load_state
            WHERE report_month = %s
            """,
            (report_month,),
        )

        return row[0] if row else None

    def add_or_replace_month(
        self, conn: psycopg.Connection, report_month: date, parquet_path: Path
    ) -> int:
        next_month = report_month + relativedelta(months=1)

        with pq.ParquetFile(parquet_path) as parquet:
            # Replacing the full monthly snapshot removes records withdrawn by the CVM.
            conn.execute(
                """
                DELETE FROM silver.daily_fund_report
                WHERE dt_comptc >= %s AND dt_comptc < %s
                """,
                (report_month, next_month),
            )

            with (
                conn.cursor() as cursor,
                cursor.copy("""
                COPY silver.daily_fund_report (
                    tp_fundo_classe, cnpj_fundo_classe, id_subclasse, dt_comptc,
                    vl_total, vl_quota, vl_patrim_liq, captc_dia, resg_dia,
                    nr_cotst, processed_at
                ) FROM STDIN
            """) as copy,
            ):
                for batch in parquet.iter_batches(batch_size=10_000):
                    for row in batch.to_pylist():
                        copy.write_row(
                            (
                                row["TP_FUNDO_CLASSE"],
                                row["CNPJ_FUNDO_CLASSE"],
                                row["ID_SUBCLASSE"],
                                row["DT_COMPTC"],
                                row["VL_TOTAL"],
                                row["VL_QUOTA"],
                                row["VL_PATRIM_LIQ"],
                                row["CAPTC_DIA"],
                                row["RESG_DIA"],
                                row["NR_COTST"],
                                row["PROCESSED_AT"],
                            )
                        )

            return parquet.metadata.num_rows

    def update_month_hash(
        self,
        conn: psycopg.Connection,
        report_month: date,
        source_hash: bytes,
        row_count: int,
    ) -> None:
        conn.execute(
            """
            INSERT INTO operations.daily_fund_report_load_state (
                report_month, source_sha256, row_count, loaded_at
            )
            VALUES (%s, %s, %s, now())
            ON CONFLICT (report_month) DO UPDATE SET
                source_sha256 = EXCLUDED.source_sha256,
                row_count = EXCLUDED.row_count,
                loaded_at = EXCLUDED.loaded_at
            """,
            (report_month, source_hash, row_count),
        )
