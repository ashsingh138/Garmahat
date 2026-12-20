"""A volunteer taps Accept or Decline. Accept uses one DynamoDB transaction so that only one
volunteer gets the request and blanket stock never goes below zero."""
import json
import logging
import os
import time

import boto3
from botocore.exceptions import ClientError

from common import messages, telegram, tracking

logger = logging.getLogger(__name__)

dynamodb = boto3.client("dynamodb")
stepfunctions = boto3.client("stepfunctions")

# Errors that mean the workflow no longer waits for this answer (for example it timed out).
TASK_GONE_ERRORS = {"TaskTimedOut", "TaskDoesNotExist", "InvalidToken"}


def handle_callback(callback: dict) -> None:
    _stop_spinner(callback["id"])

    action, _, offer_id = callback.get("data", "").partition(":")
    message = callback.get("message") or {}
    if action not in ("a", "d", "v") or not offer_id or not message:
        return

    offer = _get_offer(offer_id)
    # Only the volunteer who was asked may answer (the button could be forwarded).
    if not offer or int(offer["volunteer_chat_id"]["N"]) != callback["from"]["id"]:
        logger.warning("Ignoring callback for offer %s from user %s", offer_id, callback["from"]["id"])
        return
    # Accept / Decline belong to offers, Delivered belongs to deliveries: never mix them up.
    is_delivery = offer.get("kind", {}).get("S") == "DELIVERY"
    if is_delivery != (action == "v"):
        logger.warning("Ignoring %r on item %s of the wrong kind", action, offer_id)
        return

    chat_id, message_id = message["chat"]["id"], message["message_id"]
    if action == "a":
        _accept(offer_id, offer, chat_id, message_id)
    elif action == "d":
        _decline(offer_id, offer, chat_id, message_id)
    else:
        _delivered(offer_id, offer, chat_id, message_id)


def _delivered(delivery_id: str, delivery: dict, chat_id: int, message_id: int) -> None:
    """One transaction: the delivery is still open, and the request is still assigned to this volunteer."""
    now = str(int(time.time()))
    try:
        dynamodb.transact_write_items(
            TransactItems=[
                {
                    "Update": {
                        "TableName": os.environ["OFFERS_TABLE"],
                        "Key": {"offer_id": {"S": delivery_id}},
                        "UpdateExpression": "SET #s = :delivered",
                        "ConditionExpression": "#s = :open AND expires_at > :now",
                        "ExpressionAttributeNames": {"#s": "status"},
                        "ExpressionAttributeValues": {
                            ":delivered": {"S": "DELIVERED"}, ":open": {"S": "OPEN"}, ":now": {"N": now},
                        },
                    }
                },
                {
                    "Update": {
                        "TableName": os.environ["REQUESTS_TABLE"],
                        "Key": {"request_id": delivery["request_id"]},
                        "UpdateExpression": "SET #s = :delivered, delivered_at = :now",
                        "ConditionExpression": "#s = :assigned AND volunteer_chat_id = :v",
                        "ExpressionAttributeNames": {"#s": "status"},
                        "ExpressionAttributeValues": {
                            ":delivered": {"S": "DELIVERED"}, ":assigned": {"S": "ASSIGNED"},
                            ":v": delivery["volunteer_chat_id"], ":now": {"N": now},
                        },
                    }
                },
            ]
        )
    except ClientError as error:
        if error.response["Error"]["Code"] != "TransactionCanceledException":
            raise
        telegram.edit_message_text(chat_id, message_id, delivery["text"]["S"] + "\n\n" + messages.DELIVERY_NO_LONGER_OPEN)
        return

    tracking.finish_task(delivery["volunteer_chat_id"], delivery["request_id"])
    _send_result(delivery, {"decision": "DELIVERED", "volunteer_name": delivery["volunteer_name"]["S"]})
    telegram.edit_message_text(chat_id, message_id, delivery["text"]["S"] + "\n\n" + messages.DELIVERY_RECORDED)


def _accept(offer_id: str, offer: dict, chat_id: int, message_id: int) -> None:
    needed = offer["blankets_needed"]["N"]
    now = str(int(time.time()))
    table = lambda name: os.environ[name]  # noqa: E731 - short local helper
    try:
        dynamodb.transact_write_items(
            TransactItems=[
                {  # 0. The offer must still be open and not expired.
                    "Update": {
                        "TableName": table("OFFERS_TABLE"),
                        "Key": {"offer_id": {"S": offer_id}},
                        "UpdateExpression": "SET #s = :accepted",
                        "ConditionExpression": "#s = :open AND expires_at > :now",
                        "ExpressionAttributeNames": {"#s": "status"},
                        "ExpressionAttributeValues": {
                            ":accepted": {"S": "ACCEPTED"}, ":open": {"S": "OPEN"}, ":now": {"N": now},
                        },
                    }
                },
                {  # 1. The request must still be unassigned: only one volunteer can win it.
                    "Update": {
                        "TableName": table("REQUESTS_TABLE"),
                        "Key": {"request_id": offer["request_id"]},
                        "UpdateExpression": "SET #s = :assigned, volunteer_chat_id = :v, "
                        "volunteer_name = :name, assigned_at = :now",
                        "ConditionExpression": "#s = :searching AND attribute_not_exists(volunteer_chat_id)",
                        "ExpressionAttributeNames": {"#s": "status"},
                        "ExpressionAttributeValues": {
                            ":assigned": {"S": "ASSIGNED"}, ":searching": {"S": "SEARCHING"},
                            ":v": offer["volunteer_chat_id"], ":name": offer["volunteer_name"], ":now": {"N": now},
                        },
                    }
                },
                {  # 2. The volunteer must have enough blankets. Stock can never go below zero.
                    "Update": {
                        "TableName": table("VOLUNTEERS_TABLE"),
                        "Key": {"chat_id": offer["volunteer_chat_id"]},
                        "UpdateExpression": "SET blankets = blankets - :n, on_task_until = :until",
                        "ConditionExpression": "blankets >= :n",
                        "ExpressionAttributeValues": {":n": {"N": needed}, ":until": {"N": str(int(now) + 6 * 3600)}},
                    }
                },
            ]
        )
    except ClientError as error:
        if error.response["Error"]["Code"] != "TransactionCanceledException":
            raise
        _explain_failed_accept(offer_id, offer, error, chat_id, message_id)
        return

    _send_result(offer, {"decision": "ACCEPTED", "volunteer_name": offer["volunteer_name"]["S"]})
    telegram.edit_message_text(chat_id, message_id, offer["text"]["S"] + "\n\n" + messages.OFFER_ACCEPTED)


def _explain_failed_accept(offer_id: str, offer: dict, error: ClientError, chat_id: int, message_id: int) -> None:
    failed = [reason.get("Code") == "ConditionalCheckFailed" for reason in error.response.get("CancellationReasons", [])]
    failed += [False] * (3 - len(failed))
    original = offer["text"]["S"]

    if failed[0]:  # expired, or already answered
        telegram.edit_message_text(chat_id, message_id, original + "\n\n" + messages.OFFER_NO_LONGER_OPEN)
        return

    # The offer is still open but cannot be accepted: tell the workflow to move to the next volunteer.
    reason = messages.OFFER_LOW_STOCK if failed[2] else messages.OFFER_REQUEST_TAKEN
    logger.warning("Accept of offer %s refused (request condition=%s, stock condition=%s)", offer_id, failed[1], failed[2])
    _close_offer(offer_id, offer, "DECLINED", {"decision": "DECLINED"})
    telegram.edit_message_text(chat_id, message_id, original + "\n\n" + reason)


def _decline(offer_id: str, offer: dict, chat_id: int, message_id: int) -> None:
    _close_offer(offer_id, offer, "DECLINED", {"decision": "DECLINED"})
    telegram.edit_message_text(chat_id, message_id, offer["text"]["S"] + "\n\n" + messages.OFFER_DECLINED)


def _close_offer(offer_id: str, offer: dict, new_status: str, result: dict) -> None:
    """Close an open offer, then wake the workflow. Does nothing if the offer was already closed."""
    try:
        dynamodb.update_item(
            TableName=os.environ["OFFERS_TABLE"],
            Key={"offer_id": {"S": offer_id}},
            UpdateExpression="SET #s = :new",
            ConditionExpression="#s = :open",
            ExpressionAttributeNames={"#s": "status"},
            ExpressionAttributeValues={":new": {"S": new_status}, ":open": {"S": "OPEN"}},
        )
    except ClientError as error:
        if error.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return
        raise
    _send_result(offer, result)


def _send_result(offer: dict, result: dict) -> None:
    """Give the volunteer's answer to the waiting Step Functions task."""
    try:
        stepfunctions.send_task_success(taskToken=offer["task_token"]["S"], output=json.dumps(result))
    except ClientError as error:
        if error.response["Error"]["Code"] not in TASK_GONE_ERRORS:
            raise
        logger.error("Workflow no longer waits for offer %s: %s", offer["offer_id"]["S"], error)


def _get_offer(offer_id: str):
    response = dynamodb.get_item(
        TableName=os.environ["OFFERS_TABLE"], Key={"offer_id": {"S": offer_id}}, ConsistentRead=True
    )
    return response.get("Item")


def _stop_spinner(callback_id: str) -> None:
    try:
        telegram.answer_callback_query(callback_id)
    except Exception:
        logger.exception("Could not answer callback query")
