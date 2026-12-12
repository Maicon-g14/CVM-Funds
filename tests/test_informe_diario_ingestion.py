from datetime import datetime
from unittest.mock import Mock
from zipfile import BadZipFile, ZipFile

import pytest
from requests import HTTPError


@pytest.fixture
def download_module(monkeypatch):
    from cvm_funds.pipeline import download

    clock = Mock(wraps=datetime)
    monkeypatch.setattr(download, "datetime", clock)
    return download


@pytest.mark.parametrize("day", [1, 2])
def test_default_window_includes_current_month(download_module, day):
    """Select the same twelve calendar months on the first and second day."""
    download_module.datetime.now.return_value = datetime(2026, 12, day, 15, 30)

    assert download_module.get_report_months(restatement_period=12) == [
        "202601",
        "202602",
        "202603",
        "202604",
        "202605",
        "202606",
        "202607",
        "202608",
        "202609",
        "202610",
        "202611",
        "202612",
    ]


def test_default_window_stays_within_supported_history(download_module):
    """Start no earlier than the first supported month."""
    download_module.datetime.now.return_value = datetime(2021, 3, 1)

    assert download_module.get_report_months(restatement_period=12) == [
        "202101",
        "202102",
        "202103",
    ]


@pytest.mark.parametrize("current_status", [200, 404])
def test_default_download_allows_current_month_to_be_missing(
    download_module, local_settings, requests_mock, current_status
):
    """Download the previous months even when the current ZIP is unpublished."""
    download_module.datetime.now.return_value = datetime(2026, 12, 1)
    months = [f"2026{month:02d}" for month in range(1, 13)]
    urls = download_module.build_urls(months, local_settings.cvm.base_url)
    for url in urls[:-1]:
        requests_mock.get(url, content=b"historical ZIP")
    requests_mock.get(urls[-1], status_code=current_status, content=b"current ZIP")

    paths = download_module.download_files(None, None, local_settings)

    expected_months = months if current_status == 200 else months[:-1]
    assert [path.name for path in paths] == [
        f"inf_diario_fi_{month}.zip" for month in expected_months
    ]
    assert all(path.is_file() for path in paths)
    assert [request.url for request in requests_mock.request_history] == urls


@pytest.mark.parametrize(
    ("failed_month", "status_code"),
    [("202601", 404), ("202612", 403)],
    ids=["historical-404", "current-403"],
)
def test_default_download_propagates_other_http_failures(
    download_module, local_settings, requests_mock, failed_month, status_code
):
    """Keep failing for missing historical ZIPs and other current-month errors."""
    download_module.datetime.now.return_value = datetime(2026, 12, 1)
    for month in (f"2026{number:02d}" for number in range(1, 13)):
        (url,) = download_module.build_urls([month], local_settings.cvm.base_url)
        requests_mock.get(
            url, status_code=status_code if month == failed_month else 200
        )

    with pytest.raises(HTTPError, match=str(status_code)):
        download_module.download_files(None, None, local_settings)


def test_explicit_download_fails_if_current_month_is_missing(
    download_module, local_settings, requests_mock
):
    """Require every ZIP in an explicitly requested interval."""
    download_module.datetime.now.return_value = datetime(2026, 12, 1)
    november, december = download_module.build_urls(
        ["202611", "202612"], local_settings.cvm.base_url
    )
    requests_mock.get(november)
    requests_mock.get(december, status_code=404)

    with pytest.raises(HTTPError, match="404"):
        download_module.download_files("202611", "202612", local_settings)

    assert [request.url for request in requests_mock.request_history] == [
        november,
        december,
    ]


def test_default_download_fails_if_no_zip_was_downloaded(
    download_module, local_settings, requests_mock
):
    """Fail when the current month is unavailable and no earlier month is supported."""
    download_module.datetime.now.return_value = datetime(2021, 1, 2)
    (url,) = download_module.build_urls(["202101"], local_settings.cvm.base_url)
    requests_mock.get(url, status_code=404)

    with pytest.raises(ValueError, match="No files were downloaded"):
        download_module.download_files(None, None, local_settings)


def test_retries_temporary_download_failure(tmp_path, requests_mock, monkeypatch):
    """Retry a temporary HTTP failure and save the successful response."""
    from cvm_funds.adapters.downloader import Downloader

    url = "https://example.invalid/inf_diario_fi_202611.zip"
    requests_mock.get(url, [{"status_code": 503}, {"content": b"monthly ZIP"}])
    monkeypatch.setattr(Downloader.download_file.retry, "sleep", lambda seconds: None)

    path = Downloader(tmp_path, workers=1).download_file(url=url, headers={})

    assert requests_mock.call_count == 2
    assert path.read_bytes() == b"monthly ZIP"


def test_empty_zip_fails_extraction(tmp_path):
    """Fail when a valid ZIP contains no files to process."""
    from cvm_funds.pipeline.extract import extract_archive

    path = tmp_path / "empty.zip"
    with ZipFile(path, "w"):
        pass

    with pytest.raises(ValueError, match="expected one file named empty.csv"):
        extract_archive(path, tmp_path / "extracted")


def test_crc_error_preserves_previous_csv(tmp_path):
    """A corrupt member must not leave a partially extracted CSV behind."""
    from cvm_funds.pipeline.extract import extract_archive

    path = tmp_path / "inf_diario_fi_202611.zip"
    previous = path.with_suffix(".csv")
    previous.write_bytes(b"previous")
    with ZipFile(path, "w") as archive:
        archive.writestr(previous.name, b"x" * 200_000 + b"last byte")
    path.write_bytes(path.read_bytes().replace(b"last byte", b"last bite"))

    with pytest.raises(BadZipFile, match="CRC"):
        extract_archive(path, tmp_path)

    assert previous.read_bytes() == b"previous"
    assert set(tmp_path.iterdir()) == {path, previous}
