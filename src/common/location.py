"""A reporter shares a Telegram location. It is saved on their open request, and the volunteer
who accepted gets it as a map pin. Area matching still uses the area name."""
import logging
import os
import time

import boto3
from botocore.exceptions import ClientError

from common import messages, telegram

logger = logging.getLogger(__name__)

dynamodb = boto3.client("dynamodb")

OPEN_STATUSES = ["RECEIVED", "AUDIO_SAVED", "PROCESSING", "NEEDS_AREA", "DETAILS_SAVED", "SEARCHING", "ASSIGNED"]
MAX_REQUEST_AGE_SECONDS = 6 * 3600  # an old request is not "this" report any more


def save_location(chat_id: int, location: dict) -> str:
    """Save the location and return the Hindi reply for the reporter."""
    request = _newest_request(chat_id)
    if not request:
        return messages.LOCATION_NO_REQUEST

    merged = request["status"]["S"] == "MERGED"
    target_id = request["merged_into"]["S"] if merged else request["request_id"]["S"]
    # A merged report only fills in a missing location; a reporter may correct their own.
    lat, lon = ("if_not_exists(latitude, :lat)", "if_not_exists(longitude, :lon)") if merged else (":lat", ":lon")
    states = {f":s{i}": {"S": status} for i, status in enumerate(OPEN_STATUSES)}
    try:
        updated = dynamodb.update_item(
            TableName=os.environ["REQUESTS_TABLE"],
            Key={"request_id": {"S": target_id}},
            UpdateExpression=f"SET latitude = {lat}, longitude = {lon}",
            ConditionExpression=f"#s IN ({', '.join(states)})",
            ExpressionAttributeNames={"#s": "status"},
            ExpressionAttributeValues={
                ":lat": {"N": str(location["latitude"])},
                ":lon": {"N": str(location["longitude"])},
                **states,
            },
            ReturnValues="ALL_NEW",
        )["Attributes"]
    except ClientError as error:
        if error.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
        return messages.LOCATION_NO_REQUEST

    # Someone is already on the way: send them the pin now.
    if updated["status"]["S"] == "ASSIGNED" and "volunteer_chat_id" in updated:
        send_pin(int(updated["volunteer_chat_id"]["N"]), updated)
    return messages.LOCATION_SAVED


def send_pin(chat_id: int, request: dict) -> None:
    """Send the request's location, if it has one. A failed pin must not stop the delivery."""
    if "latitude" not in request or "longitude" not in request:
        return
    try:
        telegram.send_location(chat_id, float(request["latitude"]["N"]), float(request["longitude"]["N"]))
    except telegram.TelegramError:
        logger.exception("Could not send the location to chat %s", chat_id)


def _newest_request(chat_id: int):
    """The reporter's latest request that can still use a location."""
    found = dynamodb.query(
        TableName=os.environ["REQUESTS_TABLE"],
        IndexName="reporter-index",
        KeyConditionExpression="reporter_chat_id = :chat AND created_at > :since",
        ExpressionAttributeValues={
            ":chat": {"N": str(chat_id)},
            ":since": {"N": str(int(time.time()) - MAX_REQUEST_AGE_SECONDS)},
        },
        ScanIndexForward=False,
        Limit=5,
    )
    for item in found["Items"]:
        if item["status"]["S"] in OPEN_STATUSES + ["MERGED"]:
            return item
    return None
