"""Volunteer commands: /volunteer registers (one per Telegram account), /add adds blankets."""
import os
import time

import boto3
from botocore.exceptions import ClientError

from common import messages
from common.areas import normalize_area

dynamodb = boto3.client("dynamodb")

MAX_NAME_CHARS = 50
MAX_AREA_CHARS = 60
MAX_BLANKETS = 500


def parse_registration(text: str):
    """Return (name, area, blankets) from '/volunteer name, area, blankets', or None if invalid."""
    arguments = text.split(None, 1)[1] if len(text.split(None, 1)) > 1 else ""
    parts = [part.strip() for part in arguments.replace("،", ",").split(",")]
    if len(parts) != 3 or not all(parts) or not parts[2].isdigit():
        return None
    name, area, blankets = parts[0], parts[1], int(parts[2])
    if len(name) > MAX_NAME_CHARS or len(area) > MAX_AREA_CHARS or blankets > MAX_BLANKETS:
        return None
    return name, area, blankets


def handle_volunteer_command(chat_id: int, text: str) -> str:
    """Save the volunteer and return the Hindi reply. Re-sending the command updates the record."""
    parsed = parse_registration(text)
    if not parsed:
        return messages.VOLUNTEER_USAGE
    name, area, blankets = parsed
    saved = dynamodb.put_item(
        TableName=os.environ["VOLUNTEERS_TABLE"],
        Item={
            "chat_id": {"N": str(chat_id)},  # a Telegram user can only change their own record
            "name": {"S": name},
            "area": {"S": area},
            "area_key": {"S": normalize_area(area)},
            "blankets": {"N": str(blankets)},
            "updated_at": {"N": str(int(time.time()))},
        },
        ReturnValues="ALL_OLD",
    )
    reply = messages.volunteer_saved(name, area, blankets)
    old = saved.get("Attributes")
    # One account holds one volunteer, so say clearly when another person's record was replaced.
    if isinstance(old, dict) and old["name"]["S"] != name:
        reply += "\n\n" + messages.volunteer_replaced(old["name"]["S"], old["area"]["S"], old["blankets"]["N"])
    return reply


def handle_add_command(chat_id: int, text: str) -> str:
    """'/add 10' adds to the stock in one atomic step, so an Accept at the same moment is not lost."""
    parts = text.split()
    if len(parts) != 2 or not parts[1].isdecimal() or not 0 < int(parts[1]) <= MAX_BLANKETS:
        return messages.ADD_USAGE
    added = int(parts[1])
    try:
        updated = dynamodb.update_item(
            TableName=os.environ["VOLUNTEERS_TABLE"],
            Key={"chat_id": {"N": str(chat_id)}},
            UpdateExpression="SET blankets = blankets + :n, updated_at = :now",
            ConditionExpression="attribute_exists(chat_id) AND blankets <= :limit",
            ExpressionAttributeValues={
                ":n": {"N": str(added)},
                ":limit": {"N": str(MAX_BLANKETS - added)},
                ":now": {"N": str(int(time.time()))},
            },
            ReturnValues="ALL_NEW",
        )["Attributes"]
    except ClientError as error:
        if error.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
        return messages.ADD_REFUSED
    return messages.stock_added(updated["name"]["S"], added, updated["blankets"]["N"])
