"""Register the Telegram webhook (run once after `sam deploy`).

Usage: python scripts/set_webhook.py <WebhookUrl from the stack outputs>
Reads the bot token and webhook secret from SSM, so nothing secret is typed or stored in a file.
"""
import json
import re
import sys
import urllib.error
import urllib.request

import boto3

REGION = "ap-south-1"
BOT_TOKEN_PARAM = "/garmahat/telegram_bot_token"
WEBHOOK_SECRET_PARAM = "/garmahat/telegram_webhook_secret"


def read_parameter(ssm, name: str) -> str:
    try:
        return ssm.get_parameter(Name=name, WithDecryption=True)["Parameter"]["Value"]
    except ssm.exceptions.ParameterNotFound:
        sys.exit(f"SSM parameter {name} not found in {REGION}. Create it first (see the SSM step).")


def main() -> None:
    if len(sys.argv) != 2 or not sys.argv[1].startswith("https://"):
        sys.exit("Usage: python scripts/set_webhook.py https://<api-url>/webhook")

    ssm = boto3.client("ssm", region_name=REGION)
    token = read_parameter(ssm, BOT_TOKEN_PARAM)
    if not re.fullmatch(r"\d+:[A-Za-z0-9_-]{30,}", token):
        sys.exit(f"{BOT_TOKEN_PARAM} does not look like a bot token (expected 123456:ABC...). Store it again.")
    payload = {
        "url": sys.argv[1],
        "secret_token": read_parameter(ssm, WEBHOOK_SECRET_PARAM),
        "allowed_updates": ["message", "edited_message", "callback_query"],
    }
    request = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/setWebhook",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            body = json.load(response)
    except urllib.error.HTTPError as error:
        sys.exit(f"setWebhook failed with HTTP {error.code}")
    print(body.get("description", body))
    if not body.get("ok"):
        sys.exit(1)


if __name__ == "__main__":
    main()
