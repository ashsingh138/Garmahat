"""The /volunteer command: parse "name, area, blankets" and save it."""
import os
import time

import boto3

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
    dynamodb.put_item(
        TableName=os.environ["VOLUNTEERS_TABLE"],
        Item={
            "chat_id": {"N": str(chat_id)},  # a Telegram user can only change their own record
            "name": {"S": name},
            "area": {"S": area},
            "area_key": {"S": normalize_area(area)},
            "blankets": {"N": str(blankets)},
            "updated_at": {"N": str(int(time.time()))},
        },
    )
    return messages.volunteer_saved(name, area, blankets)
