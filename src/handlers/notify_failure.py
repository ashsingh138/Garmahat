"""Workflow step: log the error, mark the request failed, and tell the reporter."""
import logging
import os

import boto3

from common import messages, telegram

logger = logging.getLogger()
logger.setLevel(logging.INFO)

dynamodb = boto3.client("dynamodb")


def handler(event, context):
    request_id = event["request_id"]
    logger.error("Request %s failed: %s", request_id, event.get("error"))

    dynamodb.update_item(
        TableName=os.environ["REQUESTS_TABLE"],
        Key={"request_id": {"S": request_id}},
        UpdateExpression="SET #status = :status",
        ExpressionAttributeNames={"#status": "status"},
        ExpressionAttributeValues={":status": {"S": "FAILED"}},
    )
    telegram.send_message(event["chat_id"], messages.PROCESSING_FAILED)
