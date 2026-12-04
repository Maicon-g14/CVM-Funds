import typer
from loguru import logger

from cvm_funds.logging import configure_logging
from cvm_funds.pipelines.informe_diario.run import run_informe_diario

app = typer.Typer()

@app.command()
def cli(from_date: str | None = None, to_date: str | None = None, verbose: bool = False):
    try:
        configure_logging(verbose)
        logger.debug("Starting on DEBUG mode")
        
        run_informe_diario(from_date, to_date)
    except Exception as e:
        # to-do: email send
        logger.debug("to-do: email send")
        raise

if __name__ == "__main__":
    app()