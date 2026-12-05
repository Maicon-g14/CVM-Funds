from typing import Annotated

import typer
from loguru import logger

from cvm_funds.logging import configure_logging
from cvm_funds.notifications.slack import SlackNotifier
from cvm_funds.pipelines.informe_diario.run import run_informe_diario
from cvm_funds.settings import settings

app = typer.Typer()
notifier = SlackNotifier(settings.notify.webhook_url)

@app.command()
def cli(
        from_date: Annotated[
            str | None, typer.Option(
                help="Optional. Date in format YYYYMM (like 202512)",
                rich_help_panel="Custom period"
            )
        ] = None, 
        to_date: Annotated[
            str | None, typer.Option(
                help="Optional. Date in format YYYYMM (like 202512)",
                rich_help_panel="Custom period"
            )
        ] = None, 
        verbose: bool = False
    ):
    """
    An ETL pipeline for CVM investment fund data.
    It downloads and reprocesses the last N months worth of data
    (declared on ./config.yaml)
    
    A custom period can be set with from-date/to-date arguments
    """
    try:
        configure_logging(verbose)
        logger.debug("Starting on DEBUG mode")
        
        run_informe_diario(from_date, to_date)

        if settings.notify.notify_on_success:
            notifier.notify_success(
                pipeline="CVM Funds"
            )
        
    except Exception as e:
        notifier.notify_failure(
            pipeline="CVM Funds",
            error=str(e)[:500]
        )

        raise

if __name__ == "__main__":
    app()