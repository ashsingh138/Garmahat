"""Small Telegram Bot API helper. The bot token is read from SSM, never from code."""
import json
import logging
import os
import time
import urllib.error
import urllib.request

import boto3

logger = logging.getLogger(__name__)

_ssm = boto3.client("ssm")
PARAMETER_CACHE_SECONDS = 300
_parameter_cache: dict[str, tuple[str, float]] = {}


class TelegramError(Exception):
    """Raised when Telegram rejects a call. The message never contains the token."""


def get_parameter(name: str) -> str:
    """Read a SecureString from SSM, cached for a few minutes so changed secrets are picked up."""
    cached = _parameter_cache.get(name)
    if cached and time.time() - cached[1] < PARAMETER_CACHE_SECONDS:
        return cached[0]
    response = _ssm.get_parameter(Name=name, WithDecryption=True)
    value = response["Parameter"]["Value"]
    _parameter_cache[name] = (value, time.time())
    return value


def _bot_token() -> str:
    return get_parameter(os.environ["BOT_TOKEN_PARAM"])


def _open(request: urllib.request.Request, what: str) -> bytes:
    # "from None" hides the original error, because its text can include the URL (and token).
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.read()
    except urllib.error.HTTPError as error:
        raise TelegramError(f"{what} failed with HTTP {error.code}") from None
    except urllib.error.URLError as error:
        raise TelegramError(f"{what} failed: {error.reason}") from None


def _call(method: str, payload: dict) -> dict:
    request = urllib.request.Request(
        f"https://api.telegram.org/bot{_bot_token()}/{method}",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    body = json.loads(_open(request, method))
    if not body.get("ok"):
        raise TelegramError(f"{method} was rejected: {body.get('description')}")
    return body["result"]


def send_message(chat_id: int, text: str) -> None:
    _call("sendMessage", {"chat_id": chat_id, "text": text})


def download_file(file_id: str) -> bytes:
    """Download a file (for example a voice note) that a user sent to the bot."""
    file_path = _call("getFile", {"file_id": file_id})["file_path"]
    request = urllib.request.Request(f"https://api.telegram.org/file/bot{_bot_token()}/{file_path}")
    return _open(request, "file download")
