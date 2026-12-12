import re
from typing import Annotated

import typer
from loguru import logger

from cvm_funds.logging import configure_logging
from cvm_funds.notifications.slack import SlackNotifier
from cvm_funds.pipeline.run import MonthlyLoadError, run_informe_diario
from cvm_funds.settings import Settings

app = typer.Typer(pretty_exceptions_show_locals=False)


def validate_month(value: str | None) -> str | None:
    if value is not None and not re.fullmatch(r"[0-9]{6}", value):
        raise typer.BadParameter("Use six digits in YYYYMM format, e.g. 202611.")
    return value


@app.command()
def cli(
    from_date: Annotated[
        str | None,
        typer.Option(
            callback=validate_month,
            help="First month in YYYYMM format.",
            rich_help_panel="Custom period",
        ),
    ] = None,
    to_date: Annotated[
        str | None,
        typer.Option(
            callback=validate_month,
            help="Last month in YYYYMM format.",
            rich_help_panel="Custom period",
        ),
    ] = None,
    verbose: bool = False,
) -> None:
    """
    Load daily investment fund reports from the CVM.

    By default, download the current month and the preceding months in the
    window configured by pipeline.restatement_period in config.yaml.
    In the default window, skip the current month's ZIP if it returns HTTP 404.
    Set --from-date or --to-date to request a custom period.
    """
    configure_logging(verbose)
    logger.debug("Starting on DEBUG mode")
    settings = Settings()
    notifier = SlackNotifier(settings.notify.webhook_url.get_secret_value())

    try:
        run_informe_diario(from_date, to_date, settings)
    except Exception as exc:
        reason = str(exc) if isinstance(exc, MonthlyLoadError) else type(exc).__name__
        notifier.notify_failure(pipeline="CVM Funds", error=reason)
        raise

    if settings.notify.notify_on_success:
        notifier.notify_success(pipeline="CVM Funds")
    logger.success("Done!")


if __name__ == "__main__":
    app()
