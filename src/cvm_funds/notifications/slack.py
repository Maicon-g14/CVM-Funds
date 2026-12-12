import requests
from loguru import logger


class SlackNotifier:
    def __init__(self, webhook_url: str) -> None:
        self.webhook_url = webhook_url

    def send_message(self, message: str) -> None:
        if not self.webhook_url:
            logger.warning("Slack webhook URL not configured! Skipping message...")
            return

        try:
            response = requests.post(
                self.webhook_url, json={"text": message}, timeout=10
            )
            response.raise_for_status()
        except requests.RequestException as exc:
            # Request exception messages can contain the secret webhook URL.
            logger.warning(f"Slack notification failed ({type(exc).__name__})")

    def notify_failure(self, pipeline: str, error: str) -> None:
        self.send_message(
            f":red_circle: *Pipeline failed*\n"
            f"*Pipeline:* {pipeline}\n"
            f"*Error:* `{error}`"
        )

    def notify_success(
        self, pipeline: str, message: str = "Execution completed successfully."
    ) -> None:
        self.send_message(
            f":large_green_circle: *Pipeline completed*\n"
            f"*Pipeline:* {pipeline}\n"
            f"*Details:* {message}"
        )
