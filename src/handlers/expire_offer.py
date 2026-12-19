"""Workflow step: the volunteer did not answer in time. Close the offer and update their message."""
import logging
import os

import boto3
from botocore.exceptions import ClientError

from common import messages, telegram

logger = logging.getLogger()
logger.setLevel(logging.INFO)

dynamodb = boto3.client("dynamodb")


def handler(event, context):
    offer_id = event["offer_id"]
    try:
        response = dynamodb.update_item(
            TableName=os.environ["OFFERS_TABLE"],
            Key={"offer_id": {"S": offer_id}},
            UpdateExpression="SET #s = :expired",
            ConditionExpression="#s = :open",
            ExpressionAttributeNames={"#s": "status"},
            ExpressionAttributeValues={":expired": {"S": "EXPIRED"}, ":open": {"S": "OPEN"}},
            ReturnValues="ALL_NEW",
        )
    except ClientError as error:
        if error.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return  # already answered or never created: nothing to close
        raise

    offer = response["Attributes"]
    logger.info("Offer %s expired", offer_id)
    if "message_id" in offer:
        try:  # removes the buttons so a late tap is not offered
            telegram.edit_message_text(
                int(offer["volunteer_chat_id"]["N"]), int(offer["message_id"]["N"]),
                offer["text"]["S"] + "\n\n" + messages.OFFER_EXPIRED,
            )
        except telegram.TelegramError:
            logger.exception("Could not update the expired offer message")
