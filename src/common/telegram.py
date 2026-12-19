"""Small Telegram Bot API helper. The bot token is read from SSM, never from code."""
import json
import logging
import os
import time
import uuid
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


def _open(request: urllib.request.Request, what: str, timeout: int = 10) -> bytes:
    # "from None" hides the original error, because its text can include the URL (and token).
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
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


def send_message(chat_id: int, text: str, buttons: list | None = None) -> int:
    """Send a message. `buttons` is a list of rows of {"text", "callback_data"}. Returns the message id."""
    payload = {"chat_id": chat_id, "text": text}
    if buttons:
        payload["reply_markup"] = {"inline_keyboard": buttons}
    return _call("sendMessage", payload)["message_id"]


def send_with_keyboard(chat_id: int, text: str, reply_markup: dict) -> None:
    """Send a message that shows or removes the keyboard at the bottom of the chat."""
    _call("sendMessage", {"chat_id": chat_id, "text": text, "reply_markup": reply_markup})


def send_location(chat_id: int, latitude: float, longitude: float) -> None:
    _call("sendLocation", {"chat_id": chat_id, "latitude": latitude, "longitude": longitude})


def edit_message_text(chat_id: int, message_id: int, text: str) -> None:
    """Replace a message text. Leaving out reply_markup removes its buttons."""
    _call("editMessageText", {"chat_id": chat_id, "message_id": message_id, "text": text})


def answer_callback_query(callback_query_id: str) -> None:
    """Tell Telegram the button tap was received (stops the loading spinner)."""
    _call("answerCallbackQuery", {"callback_query_id": callback_query_id})


def download_file(file_id: str) -> bytes:
    """Download a file (for example a voice note) that a user sent to the bot."""
    file_path = _call("getFile", {"file_id": file_id})["file_path"]
    request = urllib.request.Request(f"https://api.telegram.org/file/bot{_bot_token()}/{file_path}")
    return _open(request, "file download")


def send_audio(chat_id: int, audio: bytes, filename: str, caption: str = "", title: str = "") -> None:
    """Send an MP3 file. Telegram wants a multipart form for uploads."""
    fields = {"chat_id": str(chat_id), "caption": caption, "title": title}
    boundary = uuid.uuid4().hex
    body = b""
    for name, value in fields.items():
        if value:
            body += f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
    body += (
        f'--{boundary}\r\nContent-Disposition: form-data; name="audio"; filename="{filename}"\r\n'
        "Content-Type: audio/mpeg\r\n\r\n"
    ).encode()
    body += audio + f"\r\n--{boundary}--\r\n".encode()

    request = urllib.request.Request(
        f"https://api.telegram.org/bot{_bot_token()}/sendAudio",
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    result = json.loads(_open(request, "sendAudio", timeout=25))
    if not result.get("ok"):
        raise TelegramError(f"sendAudio was rejected: {result.get('description')}")
