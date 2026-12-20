"""Telegram webhook: verify the secret, ignore repeats, start the workflow, reply fast."""
import hmac
import json
import logging
import os
import time

import boto3
from botocore.exceptions import ClientError

from common import location, messages, offer_actions, telegram, tracking, volunteers

logger = logging.getLogger()
logger.setLevel(logging.INFO)

dynamodb = boto3.client("dynamodb")
stepfunctions = boto3.client("stepfunctions")

MAX_VOICE_SECONDS = 120
MAX_TEXT_CHARS = 500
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
    if "callback_query" in update:
        callback = update["callback_query"]
        if callback.get("data", "").startswith(("y:", "n:")):
            tracking.handle_confirmation(callback)
        else:
            offer_actions.handle_callback(callback)
        return

    # A live location arrives first as a message, then as silent edits of that message.
    edited = update.get("edited_message")
    if edited:
        if edited["chat"]["type"] == "private" and edited.get("location"):
            tracking.save_volunteer_location(edited["chat"]["id"], edited["location"])
        return

    message = update.get("message")
    if not message or message["chat"]["type"] != "private":
        return  # only private chats for now

    chat_id = message["chat"]["id"]
    voice = message.get("voice")
    text = (message.get("text") or "").strip()

    if voice:
        _handle_voice_note(update_id, chat_id, voice)
    elif message.get("location", {}).get("live_period"):  # a volunteer on the way
        tracking.save_volunteer_location(chat_id, message["location"])
    elif message.get("location"):
        reply = location.save_location(chat_id, message["location"])
        telegram.send_with_keyboard(chat_id, reply, messages.NO_KEYBOARD)
    elif text.startswith("/start"):
        telegram.send_message(chat_id, messages.WELCOME)
    elif text.startswith("/myid"):  # used once, to set up the coordinator
        telegram.send_message(chat_id, messages.your_chat_id(chat_id))
    elif text.startswith("/add"):
        telegram.send_message(chat_id, volunteers.handle_add_command(chat_id, text))
    elif text.startswith("/volunteer"):
        telegram.send_message(chat_id, volunteers.handle_volunteer_command(chat_id, text))
    elif text.startswith("/") or not text:
        telegram.send_message(chat_id, messages.ASK_FOR_VOICE)
    else:
        _handle_text_answer(update_id, chat_id, text[:MAX_TEXT_CHARS])


def _handle_voice_note(update_id: int, chat_id: int, voice: dict) -> None:
    if voice.get("duration", 0) > MAX_VOICE_SECONDS:
        telegram.send_message(chat_id, messages.VOICE_TOO_LONG)
        return

    # A voice note is either the answer to our "which area?" question or a brand new report.
    waiting_request_id = _claim_request_waiting_for_area(chat_id)
    workflow_input = {"chat_id": chat_id, "file_id": voice["file_id"]}
    if waiting_request_id:
        _start_followup(update_id, waiting_request_id, workflow_input)
        _acknowledge(chat_id, messages.FOLLOWUP_RECEIVED)
    else:
        request_id = f"req-{update_id}"
        _create_request(request_id, chat_id)
        _start_workflow(request_id, request_id, workflow_input)
        # Reply after starting, so we never say "received" if we could not start the work.
        _acknowledge(chat_id, messages.VOICE_RECEIVED + messages.LOCATION_HINT, messages.LOCATION_KEYBOARD)


def _handle_text_answer(update_id: int, chat_id: int, text: str) -> None:
    """Typed text only makes sense as an answer to our question."""
    waiting_request_id = _claim_request_waiting_for_area(chat_id)
    if not waiting_request_id:
        telegram.send_message(chat_id, messages.ASK_FOR_VOICE)
        return
    _start_followup(update_id, waiting_request_id, {"chat_id": chat_id, "text": text})
    _acknowledge(chat_id, messages.FOLLOWUP_RECEIVED)


def _start_followup(update_id: int, request_id: str, workflow_input: dict) -> None:
    try:
        _start_workflow(request_id, f"{request_id}-f{update_id}", workflow_input)
    except Exception:
        _release_claim(request_id, workflow_input["chat_id"])
        raise


def _acknowledge(chat_id: int, text: str, keyboard: dict | None = None) -> None:
    """The work has started, so a failed acknowledgement must not make Telegram resend the update."""
    try:
        if keyboard:
            telegram.send_with_keyboard(chat_id, text, keyboard)
        else:
            telegram.send_message(chat_id, text)
    except Exception:
        logger.exception("Could not send acknowledgement to chat %s", chat_id)


def _claim_request_waiting_for_area(chat_id: int):
    """Find this reporter's request that asked for the area, and claim it so only one update uses it."""
    found = dynamodb.query(
        TableName=os.environ["REQUESTS_TABLE"],
        IndexName="awaiting-index",
        KeyConditionExpression="awaiting_chat_id = :chat",
        ExpressionAttributeValues={":chat": {"N": str(chat_id)}},
    )
    newest_first = sorted(found["Items"], key=lambda item: int(item["created_at"]["N"]), reverse=True)
    for item in newest_first:
        request_id = item["request_id"]["S"]
        try:
            dynamodb.update_item(
                TableName=os.environ["REQUESTS_TABLE"],
                Key={"request_id": {"S": request_id}},
                UpdateExpression="SET #status = :processing REMOVE awaiting_chat_id",
                ConditionExpression="#status = :waiting",
                ExpressionAttributeNames={"#status": "status"},
                ExpressionAttributeValues={":processing": {"S": "PROCESSING"}, ":waiting": {"S": "NEEDS_AREA"}},
            )
            return request_id
        except ClientError as error:
            if error.response["Error"]["Code"] != "ConditionalCheckFailedException":
                raise
    return None


def _release_claim(request_id: str, chat_id: int) -> None:
    """Undo a claim when we could not start the workflow, so the reporter can answer again."""
    try:
        dynamodb.update_item(
            TableName=os.environ["REQUESTS_TABLE"],
            Key={"request_id": {"S": request_id}},
            UpdateExpression="SET #status = :waiting, awaiting_chat_id = :chat",
            ExpressionAttributeNames={"#status": "status"},
            ExpressionAttributeValues={":waiting": {"S": "NEEDS_AREA"}, ":chat": {"N": str(chat_id)}},
        )
    except ClientError:
        logger.exception("Could not release claim on %s", request_id)


def _create_request(request_id: str, chat_id: int) -> None:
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


def _start_workflow(request_id: str, execution_name: str, workflow_input: dict) -> None:
    # Naming the execution means a Telegram retry cannot start a second run.
    stepfunctions.start_execution(
        stateMachineArn=os.environ["STATE_MACHINE_ARN"],
        name=execution_name,
        input=json.dumps({**workflow_input, "request_id": request_id, "job_name": execution_name}),
    )


def _reply(status_code: int) -> dict:
    return {"statusCode": status_code, "body": ""}
