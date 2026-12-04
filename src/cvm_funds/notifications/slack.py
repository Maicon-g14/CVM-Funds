import requests


class SlackNotifier:
    def __init__(self, webhook_url: str):
        self.webhook_url = webhook_url

    def send_message(self, message: str) -> None:
        response = requests.post(
            self.webhook_url,
            json={"text": message},
            timeout=10
        )
        response.raise_for_status()

    def notify_failure(self, pipeline: str, stage: str, error: str) -> None:
        self.send_message(
            f":red_circle: *Pipeline failed*\n"
            f"*Pipeline:* {pipeline}\n"
            f"*Stage:* {stage}\n"
            f"*Error:* `{error}`"
        )

    def notify_success(
        self,
        pipeline: str,
        message: str = "Execution completed successfully."
    ) -> None:
        self.send_message(
            f":large_green_circle: *Pipeline completed*\n"
            f"*Pipeline:* {pipeline}\n"
            f"*Details:* {message}"
        )
