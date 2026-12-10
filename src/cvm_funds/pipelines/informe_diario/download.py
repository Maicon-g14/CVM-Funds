from datetime import datetime
from pathlib import Path

import pandas as pd
from dateutil.relativedelta import relativedelta
from loguru import logger
from requests import HTTPError

from cvm_funds.adapters.downloader import Downloader
from cvm_funds.settings import settings


def gen_date_ranges(from_str: str | None = None, to_str: str | None = None) -> list[str]:
    """
    Generates a list of date ranges based on the provided start and end dates.

    Args:
        from_str (str | None): The start date in 'YYYYMM' format.
        to_str (str | None): The end date in 'YYYYMM' format.
    """
    earliest_supported = datetime.strptime("202101", "%Y%m")
    curr_date = datetime.now()
    from_date = earliest_supported
    to_date = curr_date

    try:
        if not from_str and not to_str:
            to_date = curr_date.replace(day=1)
            from_date = to_date - relativedelta(months=settings.pipeline.restatement_period - 1)

        if to_str:
            to_date = datetime.strptime(to_str, "%Y%m")

        if from_str:
            from_date = datetime.strptime(from_str, "%Y%m")
        
        if to_date < from_date:
            raise ValueError("Invalid date range: --to date must be greater than or equal to --from date.")

        if from_date > curr_date or to_date < earliest_supported:
            raise ValueError(f"Invalid date range: select a date range between {earliest_supported.strftime('%Y%m')} and {curr_date.strftime('%Y%m')}.")

    except ValueError:
        logger.error(f"Error parsing --from {from_str} --to {to_str} dates")
        raise

    if from_date < earliest_supported:
        logger.warning(f"Adjusting --from to earliest supported date {earliest_supported.strftime('%Y%m')}.")
        from_date = earliest_supported

    if to_date > curr_date:
        logger.warning(f"Adjusting --to to current date {curr_date.strftime('%Y%m')}.")
        to_date = curr_date
    
    date_ranges = pd.date_range(from_date, to_date, freq='MS').strftime("%Y%m").tolist()

    return date_ranges

def mount_urls(date_ranges: list[str]) -> list[str]:
    """
    Mounts URLs based on the provided date ranges.

    Args:
        date_ranges (list[str]): A list of date ranges in 'YYYYMM' format.
    """
    urls = [
        f"{settings.cvm.base_url}/dados/FI/DOC/INF_DIARIO/DADOS/inf_diario_fi_{date}.zip"
        for date in date_ranges
    ]
    return urls

def download_files(from_date: str | None, to_date: str | None) -> list[Path]:
    date_ranges = gen_date_ranges(from_date, to_date)
    urls = mount_urls(date_ranges)
    current_url = urls.pop() if not from_date and not to_date and urls else None

    d = Downloader()
    paths = d.download_with_concurrency(urls, subfolder="zip/")

    if current_url:
        try:
            paths.append(d.download_file(current_url, subfolder="zip/"))
        except HTTPError as exc:
            if exc.response is None or exc.response.status_code != 404:
                raise
            logger.info("Current month's CVM file is not available yet!")

    if not paths:
        raise ValueError("No files were downloaded!")

    return paths
