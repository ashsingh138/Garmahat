"""Checks that a delivery really happened:
- the volunteer may share a Telegram live location, shown to the coordinator while they are on the way;
- at delivery we note how far they were from the reported place;
- the reporter is asked whether the blankets arrived.
"""
import logging
import math
import os
import time

import boto3
from botocore.exceptions import ClientError

from common import messages, telegram

logger = logging.getLogger(__name__)

dynamodb = boto3.client("dynamodb")

FRESH_LOCATION_SECONDS = 600  # an older position says nothing about where the delivery happened


def distance_metres(lat1: float, lon1: float, lat2: float, lon2: float) -> int:
    """Straight-line distance (not road distance)."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return round(2 * 6_371_000 * math.asin(math.sqrt(a)))


def save_volunteer_location(chat_id: int, location: dict) -> bool:
    """Keep the latest position, only for a volunteer who is on a task (set when they accept)."""
    try:
        dynamodb.update_item(
            TableName=os.environ["VOLUNTEERS_TABLE"],
            Key={"chat_id": {"N": str(chat_id)}},
            UpdateExpression="SET last_latitude = :lat, last_longitude = :lon, location_at = :now",
            ConditionExpression="on_task_until > :now",
            ExpressionAttributeValues={
                ":lat": {"N": str(location["latitude"])},
                ":lon": {"N": str(location["longitude"])},
                ":now": {"N": str(int(time.time()))},
            },
        )
    except ClientError as error:
        if error.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
        return False
    return True


def finish_task(volunteer_key: dict, request_key: dict) -> None:
    """Delete the volunteer's position and record the distance to the place. Never blocks a delivery."""
    try:
        old = dynamodb.update_item(
            TableName=os.environ["VOLUNTEERS_TABLE"],
            Key={"chat_id": volunteer_key},
            UpdateExpression="REMOVE on_task_until, last_latitude, last_longitude, location_at",
            ReturnValues="ALL_OLD",
        ).get("Attributes", {})
        if "last_latitude" not in old or time.time() - int(old["location_at"]["N"]) > FRESH_LOCATION_SECONDS:
            return
        request = dynamodb.update_item(
            TableName=os.environ["REQUESTS_TABLE"],
            Key={"request_id": request_key},
            UpdateExpression="SET delivery_checked_at = :now",
            ExpressionAttributeValues={":now": {"N": str(int(time.time()))}},
            ReturnValues="ALL_NEW",
        )["Attributes"]
        if "latitude" not in request:
            return
        metres = distance_metres(
            float(old["last_latitude"]["N"]), float(old["last_longitude"]["N"]),
            float(request["latitude"]["N"]), float(request["longitude"]["N"]),
        )
        dynamodb.update_item(
            TableName=os.environ["REQUESTS_TABLE"],
            Key={"request_id": request_key},
            UpdateExpression="SET delivery_distance_m = :m",
            ExpressionAttributeValues={":m": {"N": str(metres)}},
        )
    except ClientError:
        logger.exception("Could not finish location tracking")


def ask_reporter(chat_id: int, request_id: str) -> None:
    buttons = [[
        {"text": messages.BUTTON_YES, "callback_data": f"y:{request_id}"},
        {"text": messages.BUTTON_NO, "callback_data": f"n:{request_id}"},
    ]]
    telegram.send_message(chat_id, messages.ASK_CONFIRM, buttons)


def handle_confirmation(callback: dict) -> None:
    """The reporter tapped Yes or No. Only a reporter of that request may answer, and only once."""
    try:
        telegram.answer_callback_query(callback["id"])
    except Exception:
        logger.exception("Could not answer callback query")
    answer, _, request_id = callback["data"].partition(":")
    message = callback.get("message")
    if not message:
        return
    chat = str(callback["from"]["id"])
    try:
        request = dynamodb.update_item(
            TableName=os.environ["REQUESTS_TABLE"],
            Key={"request_id": {"S": request_id}},
            UpdateExpression="SET reporter_confirmed = :answer",
            ConditionExpression="#s = :delivered AND attribute_not_exists(reporter_confirmed) "
            "AND (reporter_chat_id = :chat OR contains(reporter_chat_ids, :chat_text))",
            ExpressionAttributeNames={"#s": "status"},
            ExpressionAttributeValues={
                ":answer": {"S": "yes" if answer == "y" else "no"},
                ":delivered": {"S": "DELIVERED"},
                ":chat": {"N": chat},
                ":chat_text": {"S": chat},
            },
            ReturnValues="ALL_NEW",
        )["Attributes"]
    except ClientError as error:
        if error.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
        reply = messages.CONFIRM_CLOSED
    else:
        reply = messages.CONFIRM_YES if answer == "y" else messages.CONFIRM_NO
        if answer == "n" and _tell_coordinator(request):
            reply += messages.COORDINATOR_TOLD
    telegram.edit_message_text(message["chat"]["id"], message["message_id"], reply)


def _tell_coordinator(request: dict) -> bool:
    coordinator = os.environ.get("COORDINATOR_CHAT_ID", "")
    if not coordinator:
        return False
    try:
        telegram.send_message(
            int(coordinator),
            messages.complaint_alert(
                request.get("area", {}).get("S"),
                request.get("landmark", {}).get("S"),
                request.get("volunteer_name", {}).get("S"),
            ),
        )
    except telegram.TelegramError:
        logger.exception("Could not alert the coordinator")
        return False
    return True
