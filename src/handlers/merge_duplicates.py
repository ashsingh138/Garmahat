"""Workflow step: if the same place was already reported and is still open, join that request.

Rules (nothing is guessed):
- Same area AND same landmark. A report without a landmark is never merged.
- The OLDER request is always the one that continues, so two reports made at the same
  moment cannot both survive or both disappear.
- Reports of the same group are not added up: the larger people count wins.
"""
import logging
import os
import time

import boto3
from botocore.exceptions import ClientError

logger = logging.getLogger()
logger.setLevel(logging.INFO)

dynamodb = boto3.client("dynamodb")

OPEN_STATUSES = ("DETAILS_SAVED", "SEARCHING", "ASSIGNED")
MERGE_WINDOW_SECONDS = 6 * 3600  # an old request that is still open is probably not the same night


def handler(event, context):
    request_id = event["request_id"]
    mine = dynamodb.get_item(
        TableName=os.environ["REQUESTS_TABLE"], Key={"request_id": {"S": request_id}}, ConsistentRead=True
    ).get("Item", {})
    key = mine.get("merge_key", {}).get("S")
    if not key:
        return {**event, "merged": False}

    my_order = (int(mine["created_at"]["N"]), request_id)
    now = int(time.time())
    found = dynamodb.query(
        TableName=os.environ["REQUESTS_TABLE"],
        IndexName="merge-index",
        KeyConditionExpression="merge_key = :key",
        ExpressionAttributeValues={":key": {"S": key}},
    )
    older_open = sorted(
        (item for item in found["Items"] if _is_older_and_open(item, my_order, now)),
        key=lambda item: (int(item["created_at"]["N"]), item["request_id"]["S"]),
    )

    for primary in older_open:
        primary_id = primary["request_id"]["S"]
        if _join(primary_id, event["chat_id"], event["extraction"].get("people_count")):
            _mark_merged(request_id, primary_id)
            _copy_location(mine, primary_id)
            logger.info("Request %s merged into %s", request_id, primary_id)
            return {**event, "merged": True, "merged_into": primary_id, "primary_status": primary["status"]["S"]}
    return {**event, "merged": False}


def _is_older_and_open(item: dict, my_order: tuple, now: int) -> bool:
    order = (int(item["created_at"]["N"]), item["request_id"]["S"])
    return order < my_order and item["status"]["S"] in OPEN_STATUSES and now - order[0] <= MERGE_WINDOW_SECONDS


def _join(primary_id: str, chat_id: int, people_count) -> bool:
    """Add this reporter to the older request. Returns False if that request closed in the meantime."""
    statuses = {f":s{i}": {"S": status} for i, status in enumerate(OPEN_STATUSES)}
    try:
        dynamodb.update_item(
            TableName=os.environ["REQUESTS_TABLE"],
            Key={"request_id": {"S": primary_id}},
            UpdateExpression="ADD reporter_chat_ids :chat, merged_reports :one",
            ConditionExpression=f"#s IN ({', '.join(statuses)})",
            ExpressionAttributeNames={"#s": "status"},
            ExpressionAttributeValues={**statuses, ":chat": {"NS": [str(chat_id)]}, ":one": {"N": "1"}},
        )
    except ClientError as error:
        if error.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return False
        raise

    if people_count:
        try:  # the larger count wins
            dynamodb.update_item(
                TableName=os.environ["REQUESTS_TABLE"],
                Key={"request_id": {"S": primary_id}},
                UpdateExpression="SET people_count = :n",
                ConditionExpression="attribute_not_exists(people_count) OR people_count < :n",
                ExpressionAttributeValues={":n": {"N": str(people_count)}},
            )
        except ClientError as error:
            if error.response["Error"]["Code"] != "ConditionalCheckFailedException":
                raise
    return True


def _copy_location(mine: dict, primary_id: str) -> None:
    """Keep a shared location when the older request has none."""
    if "latitude" not in mine or "longitude" not in mine:
        return
    dynamodb.update_item(
        TableName=os.environ["REQUESTS_TABLE"],
        Key={"request_id": {"S": primary_id}},
        UpdateExpression="SET latitude = if_not_exists(latitude, :lat), longitude = if_not_exists(longitude, :lon)",
        ExpressionAttributeValues={":lat": mine["latitude"], ":lon": mine["longitude"]},
    )


def _mark_merged(request_id: str, primary_id: str) -> None:
    dynamodb.update_item(
        TableName=os.environ["REQUESTS_TABLE"],
        Key={"request_id": {"S": request_id}},
        UpdateExpression="SET #s = :merged, merged_into = :primary REMOVE merge_key",  # others stop merging into it
        ExpressionAttributeNames={"#s": "status"},
        ExpressionAttributeValues={":merged": {"S": "MERGED"}, ":primary": {"S": primary_id}},
    )
