
import os
from datetime import date
from itertools import cycle
from pathlib import Path

import requests
from joblib import Parallel, delayed
from loguru import logger
from tenacity import (
    retry,
    retry_if_exception,
    stop_after_attempt,
    wait_random_exponential,
)
from tqdm import tqdm

from src.cvm_funds.settings import settings


def should_retry(exception: BaseException) -> bool:
    # timeout/conectivity errors
    if isinstance(exception, (
        requests.exceptions.Timeout,
        requests.exceptions.ConnectionError,
    )):
        return True

    # HTTP errors
    if isinstance(exception, requests.exceptions.HTTPError):
        status_code = exception.response.status_code

        return status_code == 429 or 500 <= status_code <= 599

    return False

def log_retry(retry_state) -> None:
    logger.warning(
        "Fetch failed {} (attempt {}/{}). URL: {}. Retrying in {:.2f}s. Error: {}",
        retry_state.fn.__name__,
        retry_state.attempt_number,
        retry_state.stop.max_attempt_number,
        retry_state.kwargs.get("url"),
        retry_state.next_action.sleep,
        retry_state.outcome.exception(),
    )

def log_retry_exhausted(retry_state) -> None:
    exception = retry_state.outcome.exception()

    logger.error(
        "Fetch failed for {} after {} attempts. Last error: {}",
        retry_state.fn.__name__,
        retry_state.attempt_number,
        exception,
    )

    raise exception

class Downloader:
    def __init__(self, store_folder: str | None = None):
        self.headers = {}
        self.store_folder = settings.storage.bronze / f"collected_at={date.today():%Y-%m-%d}"
        os.makedirs(self.store_folder, exist_ok=True)

    @retry(
            stop=stop_after_attempt(5),
            wait=wait_random_exponential(multiplier=1, max=30),
            reraise=True,        # to show exception at the end of the log
            before_sleep=log_retry,
            retry=retry_if_exception(should_retry),
            retry_error_callback=log_retry_exhausted
    )
    def _fetch_url(self, url: str, proxy: str | None) -> requests.Response:
        proxies = {"http": proxy, "https": proxy} if proxy else None
        logger.debug(f"Fetching {url=} with {proxy=}")

        res = requests.get(
            url, 
            headers=self.headers,
            timeout=30,
            allow_redirects=True,
            proxies=proxies
        )
        res.raise_for_status()

        return res

    def download_file(self, url: str, proxy: str | None = None, subfolder: str | None = None) -> Path:
        res = self._fetch_url(url, proxy)
        path = self.store_folder

        if subfolder:
            path /= Path(subfolder)
            os.makedirs(path, exist_ok=True)

        file_path = path / Path(url).name
        with open(file_path, "wb") as f:
            f.write(res.content)

        return file_path

    def download_with_concurrency(
            self, 
            urls: list[str], 
            proxies: list[str] | None = None, 
            subfolder: str | None = None
        ) -> list[Path]:
        n_jobs = settings.pipeline.workers

        if proxies:
            n_jobs = min(n_jobs, len(proxies))
            p_cycle = cycle(proxies)
            proxies_list = [next(p_cycle) for _ in urls]
        else:
            proxies_list = [None for _ in urls]
        
        return Parallel(n_jobs=n_jobs, backend="threading")(
            delayed(self.download_file)(url, proxy, subfolder) for url, proxy in tqdm(zip(urls, proxies_list), total=len(urls), desc="Downloading files")
        ) # type: ignore
