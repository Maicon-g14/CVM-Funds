from datetime import date, datetime
from pathlib import Path

import pandas as pd
from dateutil.relativedelta import relativedelta
from loguru import logger
from requests import HTTPError

from cvm_funds.adapters.downloader import Downloader
from cvm_funds.settings import Settings

CVM_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:142.0) Gecko/20100101 Firefox/142.0",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-GB,en;q=0.5",
    "Accept-Encoding": "gzip, deflate, br, zstd",
    "Referer": "https://dados.cvm.gov.br/",
    "DNT": "1",
    "Sec-GPC": "1",
    "Connection": "keep-alive",
    "Upgrade-Insecure-Requests": "1",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "same-origin",
    "Sec-Fetch-User": "?1",
    "Priority": "u=0, i",
    "Pragma": "no-cache",
    "Cache-Control": "no-cache",
    "TE": "trailers",
}


def get_report_months(
    restatement_period: int, from_str: str | None = None, to_str: str | None = None
) -> list[str]:
    """Return inclusive YYYYMM months within the supported history.

    With one bound, the other defaults to January 2021 or the current month.
    Only an unbounded request uses restatement_period, including the current month.
    Anchor the window on day one so pandas' month-start frequency includes
    the first month even when the pipeline runs mid-month.
    """
    earliest_supported = datetime.strptime("202101", "%Y%m")
    curr_date = datetime.now()
    from_date = earliest_supported
    to_date = curr_date

    try:
        if not from_str and not to_str:
            to_date = curr_date.replace(day=1)
            from_date = to_date - relativedelta(months=restatement_period - 1)

        if to_str:
            to_date = datetime.strptime(to_str, "%Y%m")

        if from_str:
            from_date = datetime.strptime(from_str, "%Y%m")

        if to_date < from_date:
            raise ValueError(
                "Invalid date range: --to-date must be greater than or equal to --from-date."
            )

        if from_date > curr_date or to_date < earliest_supported:
            raise ValueError(
                f"Invalid date range: select a date range between {earliest_supported.strftime('%Y%m')} and {curr_date.strftime('%Y%m')}."
            )

    except ValueError:
        logger.error(f"Error parsing --from-date {from_str} --to-date {to_str} dates")
        raise

    if from_date < earliest_supported:
        logger.warning(
            f"Adjusting --from-date to earliest supported date {earliest_supported.strftime('%Y%m')}."
        )
        from_date = earliest_supported

    if to_date > curr_date:
        logger.warning(
            f"Adjusting --to-date to current date {curr_date.strftime('%Y%m')}."
        )
        to_date = curr_date

    date_ranges = pd.date_range(from_date, to_date, freq="MS").strftime("%Y%m").tolist()

    return date_ranges


def build_urls(date_ranges: list[str], base_url: str) -> list[str]:
    """Build one CVM archive URL per reporting month."""
    return [
        f"{base_url}/dados/FI/DOC/INF_DIARIO/DADOS/inf_diario_fi_{date}.zip"
        for date in date_ranges
    ]


def download_files(
    from_date: str | None, to_date: str | None, settings: Settings
) -> list[Path]:
    date_ranges = get_report_months(
        settings.pipeline.restatement_period, from_date, to_date
    )
    urls = build_urls(date_ranges, settings.cvm.base_url)
    current_url = urls.pop() if not from_date and not to_date and urls else None

    zip_dir = settings.storage.bronze / f"collected_at={date.today():%Y-%m-%d}" / "zip"
    downloader = Downloader(zip_dir, settings.pipeline.workers)
    paths = downloader.download_with_concurrency(urls, CVM_HEADERS)

    if current_url:
        try:
            paths.append(downloader.download_file(url=current_url, headers=CVM_HEADERS))
        except HTTPError as exc:
            if exc.response is None or exc.response.status_code != 404:
                raise
            logger.info("Current month's CVM file is not available yet!")

    if not paths:
        raise ValueError("No files were downloaded!")

    return paths
