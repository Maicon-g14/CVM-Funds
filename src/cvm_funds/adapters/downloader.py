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


def should_retry(exception: BaseException) -> bool:
    if isinstance(
        exception,
        (
            requests.exceptions.Timeout,
            requests.exceptions.ConnectionError,
        ),
    ):
        return True

    if (
        isinstance(exception, requests.exceptions.HTTPError)
        and exception.response is not None
    ):
        status_code = exception.response.status_code

        return status_code == 429 or 500 <= status_code <= 599

    return False


def log_retry(retry_state) -> None:
    logger.warning(
        "Fetch failed {} (attempt {}). URL: {}. Retrying in {:.2f}s. Error: {}",
        retry_state.fn.__name__,
        retry_state.attempt_number,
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
    def __init__(self, store_folder: Path, workers: int) -> None:
        self.workers = workers
        self.store_folder = store_folder
        self.store_folder.mkdir(parents=True, exist_ok=True)

    @retry(
        stop=stop_after_attempt(5),
        wait=wait_random_exponential(multiplier=1, max=30),
        reraise=True,
        before_sleep=log_retry,
        retry=retry_if_exception(should_retry),
        retry_error_callback=log_retry_exhausted,
    )
    def download_file(self, url: str, headers: dict) -> Path:
        logger.debug(f"Fetching {url}")
        response = requests.get(url, headers=headers, timeout=30)
        response.raise_for_status()

        file_path = self.store_folder / Path(url).name
        file_path.write_bytes(response.content)
        return file_path

    def download_with_concurrency(self, urls: list[str], headers: dict) -> list[Path]:
        return Parallel(n_jobs=self.workers, backend="threading")(
            delayed(self.download_file)(url=url, headers=headers)
            for url in tqdm(urls, desc="Downloading files")
        )
