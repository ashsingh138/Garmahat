"""Telegram webhook: verify the secret, ignore repeats, start the workflow, reply fast."""
import hmac
import json
import logging
import os
import time

import boto3
from botocore.exceptions import ClientError

from common import messages, telegram

logger = logging.getLogger()
logger.setLevel(logging.INFO)

dynamodb = boto3.client("dynamodb")
stepfunctions = boto3.client("stepfunctions")

MAX_VOICE_SECONDS = 120
SEEN_UPDATE_TTL_SECONDS = 24 * 3600


def handler(event, context):
    if not _secret_is_valid(event):
        logger.warning("Rejected request with a missing or wrong secret header")
        return _reply(403)

    try:
        update = json.loads(event.get("body") or "{}")
        update_id = int(update["update_id"])
    except (ValueError, KeyError, TypeError):
        return _reply(400)

    if not _mark_update_seen(update_id):
        logger.info("Ignoring repeated update %s", update_id)
        return _reply(200)

    try:
        _handle_update(update_id, update)
    except Exception:
        # Forget the update and return 500, so Telegram sends it again.
        logger.exception("Failed to handle update %s", update_id)
        _forget_update(update_id)
        return _reply(500)
    return _reply(200)


def _secret_is_valid(event) -> bool:
    sent = (event.get("headers") or {}).get("x-telegram-bot-api-secret-token", "")
    expected = telegram.get_parameter(os.environ["WEBHOOK_SECRET_PARAM"])
    return hmac.compare_digest(sent.encode(), expected.encode())


def _mark_update_seen(update_id: int) -> bool:
    """Return True the first time we see this update_id, False for a repeat."""
    try:
        dynamodb.put_item(
            TableName=os.environ["SEEN_UPDATES_TABLE"],
            Item={
                "update_id": {"N": str(update_id)},
                "expires_at": {"N": str(int(time.time()) + SEEN_UPDATE_TTL_SECONDS)},
            },
            ConditionExpression="attribute_not_exists(update_id)",
        )
        return True
    except ClientError as error:
        if error.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return False
        raise


def _forget_update(update_id: int) -> None:
    try:
        dynamodb.delete_item(
            TableName=os.environ["SEEN_UPDATES_TABLE"],
            Key={"update_id": {"N": str(update_id)}},
        )
    except ClientError:
        logger.exception("Could not forget update %s", update_id)


def _handle_update(update_id: int, update: dict) -> None:
    message = update.get("message")
    if not message or message["chat"]["type"] != "private":
        return  # Phase 1 only handles private messages

    chat_id = message["chat"]["id"]
    voice = message.get("voice")
    text = message.get("text", "")

    if voice:
        _handle_voice_note(update_id, chat_id, voice)
    elif text.startswith("/start"):
        telegram.send_message(chat_id, messages.WELCOME)
    elif text.startswith("/volunteer"):
        telegram.send_message(chat_id, messages.VOLUNTEER_NOT_READY)
    else:
        telegram.send_message(chat_id, messages.ASK_FOR_VOICE)


def _handle_voice_note(update_id: int, chat_id: int, voice: dict) -> None:
    if voice.get("duration", 0) > MAX_VOICE_SECONDS:
        telegram.send_message(chat_id, messages.VOICE_TOO_LONG)
        return

    request_id = f"req-{update_id}"
    _create_request(request_id, chat_id, voice)
    _start_workflow(request_id, chat_id, voice["file_id"])
    # Reply last, so we never say "received" if we could not start the work.
    telegram.send_message(chat_id, messages.VOICE_RECEIVED)


def _create_request(request_id: str, chat_id: int, voice: dict) -> None:
    try:
        dynamodb.put_item(
            TableName=os.environ["REQUESTS_TABLE"],
            Item={
                "request_id": {"S": request_id},
                "reporter_chat_id": {"N": str(chat_id)},
                "status": {"S": "RECEIVED"},
                "created_at": {"N": str(int(time.time()))},
            },
            ConditionExpression="attribute_not_exists(request_id)",
        )
    except ClientError as error:
        # Already created by an earlier try of the same update: fine.
        if error.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise


def _start_workflow(request_id: str, chat_id: int, file_id: str) -> None:
    # Using the request_id as the execution name means a retry cannot start a second run.
    stepfunctions.start_execution(
        stateMachineArn=os.environ["STATE_MACHINE_ARN"],
        name=request_id,
        input=json.dumps({"request_id": request_id, "chat_id": chat_id, "file_id": file_id}),
    )


def _reply(status_code: int) -> dict:
    return {"statusCode": status_code, "body": ""}
