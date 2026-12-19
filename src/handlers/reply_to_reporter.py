"""Workflow step: save what we understood and answer the reporter in Hindi."""
import logging
import os

import boto3

from common import messages, telegram
from common.areas import merge_key

logger = logging.getLogger()
logger.setLevel(logging.INFO)

dynamodb = boto3.client("dynamodb")


def handler(event, context):
    outcome = event["outcome"]
    if outcome == "COMPLETE":
        _save_details(event)
    elif outcome == "ASK_AREA":
        _wait_for_area(event)
    elif outcome == "GIVE_UP":
        _set_status(event["request_id"], "NO_AREA")
        telegram.send_message(event["chat_id"], messages.AREA_UNKNOWN_GIVE_UP)
    else:
        raise ValueError(f"Unknown outcome: {outcome}")
    return event  # the workflow keeps using this data (for example to look for volunteers)


def _save_details(event: dict) -> None:
    details = event["extraction"]
    values = {":status": {"S": "DETAILS_SAVED"}, ":area": {"S": details["area"]}, ":urgency": {"S": details["urgency"]}}
    sets = ["#status = :status", "area = :area", "urgency = :urgency"]
    removes = ["awaiting_chat_id"]

    # Optional fields: write them when known, clear them when not (a follow-up may fill them in).
    if details["landmark"]:
        sets.append("landmark = :landmark")
        values[":landmark"] = {"S": details["landmark"]}
    else:
        removes.append("landmark")
    if details["people_count"]:
        sets.append("people_count = :people")
        values[":people"] = {"N": str(details["people_count"])}
    else:
        removes.append("people_count")

    # Lets a later report of the same place find this request (see merge_duplicates).
    key = merge_key(details["area"], details["landmark"])
    if key:
        sets.append("merge_key = :merge_key")
        values[":merge_key"] = {"S": key}
    else:
        removes.append("merge_key")

    dynamodb.update_item(
        TableName=os.environ["REQUESTS_TABLE"],
        Key={"request_id": {"S": event["request_id"]}},
        UpdateExpression=f"SET {', '.join(sets)} REMOVE {', '.join(removes)}",
        ExpressionAttributeNames={"#status": "status"},
        ExpressionAttributeValues=values,
    )
    telegram.send_message(
        event["chat_id"],
        messages.details_saved(
            details["area"], details["landmark"], details["people_count"], details["urgency"], details.get("demo", False)
        ),
    )


def _wait_for_area(event: dict) -> None:
    """Mark the request as waiting. The webhook links the reporter's next message to it."""
    dynamodb.update_item(
        TableName=os.environ["REQUESTS_TABLE"],
        Key={"request_id": {"S": event["request_id"]}},
        UpdateExpression="SET #status = :status, awaiting_chat_id = :chat "
        "ADD clarify_attempts :one",
        ExpressionAttributeNames={"#status": "status"},
        ExpressionAttributeValues={
            ":status": {"S": "NEEDS_AREA"},
            ":chat": {"N": str(event["chat_id"])},
            ":one": {"N": "1"},
        },
    )
    telegram.send_message(event["chat_id"], messages.ASK_AREA)


def _set_status(request_id: str, status: str) -> None:
    dynamodb.update_item(
        TableName=os.environ["REQUESTS_TABLE"],
        Key={"request_id": {"S": request_id}},
        UpdateExpression="SET #status = :status REMOVE awaiting_chat_id",
        ExpressionAttributeNames={"#status": "status"},
        ExpressionAttributeValues={":status": {"S": status}},
    )
