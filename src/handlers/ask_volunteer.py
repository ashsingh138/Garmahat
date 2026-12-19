"""Workflow step: send one volunteer Accept / Decline buttons, then wait for the answer.

The workflow uses waitForTaskToken, so this Lambda only sends the message. The task token is
saved in DynamoDB under a short offer id; only that id goes into the button (Telegram allows 64 bytes).
"""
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

KEEP_OFFER_SECONDS = 24 * 3600  # DynamoDB TTL removes old offers (and their tokens) after this


def handler(event, context):
    offer_id = event["offer_id"]
    volunteer_chat_id = int(event["volunteer_chat_id"])
    details = event["extraction"]
    now = int(time.time())

    volunteer = dynamodb.get_item(
        TableName=os.environ["VOLUNTEERS_TABLE"], Key={"chat_id": {"N": str(volunteer_chat_id)}}
    )["Item"]
    text = messages.volunteer_offer(details["area"], details["landmark"], details["people_count"], event["blankets_needed"])

    # Save the offer first, so a very fast button tap always finds it.
    dynamodb.put_item(
        TableName=os.environ["OFFERS_TABLE"],
        Item={
            "offer_id": {"S": offer_id},
            "request_id": {"S": event["request_id"]},
            "volunteer_chat_id": {"N": str(volunteer_chat_id)},
            "volunteer_name": volunteer["name"],
            "blankets_needed": {"N": str(event["blankets_needed"])},
            "task_token": {"S": event["token"]},
            "text": {"S": text},
            "status": {"S": "OPEN"},
            "expires_at": {"N": str(now + int(event["offer_timeout"]))},
            "delete_at": {"N": str(now + KEEP_OFFER_SECONDS)},
        },
        ConditionExpression="attribute_not_exists(offer_id)",
    )

    buttons = [[
        {"text": messages.BUTTON_ACCEPT, "callback_data": f"a:{offer_id}"},
        {"text": messages.BUTTON_DECLINE, "callback_data": f"d:{offer_id}"},
    ]]
    try:
        message_id = telegram.send_message(volunteer_chat_id, text, buttons)
    except telegram.TelegramError:
        # For example the volunteer blocked the bot. Do not wait for them: move on to the next one.
        logger.exception("Could not reach volunteer %s for offer %s", volunteer_chat_id, offer_id)
        _skip_unreachable_volunteer(offer_id, event["token"])
        return

    dynamodb.update_item(
        TableName=os.environ["OFFERS_TABLE"],
        Key={"offer_id": {"S": offer_id}},
        UpdateExpression="SET message_id = :id",
        ExpressionAttributeValues={":id": {"N": str(message_id)}},
    )


def _skip_unreachable_volunteer(offer_id: str, task_token: str) -> None:
    try:
        dynamodb.update_item(
            TableName=os.environ["OFFERS_TABLE"],
            Key={"offer_id": {"S": offer_id}},
            UpdateExpression="SET #s = :new",
            ConditionExpression="#s = :open",
            ExpressionAttributeNames={"#s": "status"},
            ExpressionAttributeValues={":new": {"S": "UNREACHABLE"}, ":open": {"S": "OPEN"}},
        )
    except ClientError as error:
        if error.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
    stepfunctions.send_task_success(taskToken=task_token, output=json.dumps({"decision": "UNREACHABLE"}))
