"""Workflow step: log the error, mark the request failed, and tell the reporter."""
import json
import logging
import os

import boto3

from common import messages, telegram

logger = logging.getLogger()
logger.setLevel(logging.INFO)

dynamodb = boto3.client("dynamodb")


def handler(event, context):
    request_id = event["request_id"]
    logger.error(
        "Request %s failed: %s | transcribe job: %s",
        request_id,
        json.dumps(event.get("error"), default=str),
        json.dumps(event.get("job"), default=str),
    )

    # REMOVE awaiting_chat_id so a failed request can never capture the reporter's next message.
    dynamodb.update_item(
        TableName=os.environ["REQUESTS_TABLE"],
        Key={"request_id": {"S": request_id}},
        UpdateExpression="SET #status = :status REMOVE awaiting_chat_id",
        ExpressionAttributeNames={"#status": "status"},
        ExpressionAttributeValues={":status": {"S": "FAILED"}},
    )
    telegram.send_message(event["chat_id"], messages.PROCESSING_FAILED)
