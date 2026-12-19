"""Workflow step: give the volunteer a "Delivered" button, then wait for the tap (waitForTaskToken).

Like the offers, the task token stays in DynamoDB and only a short id goes into the button.
"""
import logging
import os
import time

import boto3

from common import location, messages, telegram

logger = logging.getLogger()
logger.setLevel(logging.INFO)

dynamodb = boto3.client("dynamodb")

KEEP_SECONDS_AFTER_EXPIRY = 24 * 3600  # DynamoDB TTL removes the item (and its token) later


def handler(event, context):
    delivery_id = event["delivery_id"]
    volunteer_chat_id = int(event["volunteer_chat_id"])
    details = event["extraction"]
    now = int(time.time())
    expires_at = now + int(event["delivery_timeout"])
    text = messages.delivery_prompt(details["area"], details["landmark"])

    # Save first, so a very fast button tap always finds the item.
    dynamodb.put_item(
        TableName=os.environ["OFFERS_TABLE"],
        Item={
            "offer_id": {"S": delivery_id},
            "kind": {"S": "DELIVERY"},
            "request_id": {"S": event["request_id"]},
            "volunteer_chat_id": {"N": str(volunteer_chat_id)},
            "volunteer_name": {"S": event["volunteer_name"]},
            "task_token": {"S": event["token"]},
            "text": {"S": text},
            "status": {"S": "OPEN"},
            "expires_at": {"N": str(expires_at)},
            "delete_at": {"N": str(expires_at + KEEP_SECONDS_AFTER_EXPIRY)},
        },
        ConditionExpression="attribute_not_exists(offer_id)",
    )

    # The volunteer has accepted, so they may now see where to go.
    request = dynamodb.get_item(
        TableName=os.environ["REQUESTS_TABLE"], Key={"request_id": {"S": event["request_id"]}}, ConsistentRead=True
    ).get("Item", {})
    location.send_pin(volunteer_chat_id, request)

    buttons = [[{"text": messages.BUTTON_DELIVERED, "callback_data": f"v:{delivery_id}"}]]
    message_id = telegram.send_message(volunteer_chat_id, text, buttons)
    dynamodb.update_item(
        TableName=os.environ["OFFERS_TABLE"],
        Key={"offer_id": {"S": delivery_id}},
        UpdateExpression="SET message_id = :id",
        ExpressionAttributeValues={":id": {"N": str(message_id)}},
    )
