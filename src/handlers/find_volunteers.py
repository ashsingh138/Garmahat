"""Workflow step: list volunteers in the area who have enough blankets."""
import logging
import os

import boto3

from common.areas import normalize_area

logger = logging.getLogger()
logger.setLevel(logging.INFO)

dynamodb = boto3.client("dynamodb")

MAX_CANDIDATES = 10
EXTRA_SECONDS_FOR_WORKFLOW = 30  # the workflow waits a little longer than the offer is valid


def handler(event, context):
    request_id = event["request_id"]
    details = event["extraction"]
    blankets_needed = details["people_count"] or 1  # one blanket per person; one if the count is unknown

    dynamodb.update_item(
        TableName=os.environ["REQUESTS_TABLE"],
        Key={"request_id": {"S": request_id}},
        UpdateExpression="SET #status = :status, blankets_needed = :needed",
        ExpressionAttributeNames={"#status": "status"},
        ExpressionAttributeValues={":status": {"S": "SEARCHING"}, ":needed": {"N": str(blankets_needed)}},
    )

    candidates = _find_candidates(details["area"], blankets_needed)
    offer_timeout = int(os.environ["OFFER_TIMEOUT_SECONDS"])
    delivery_timeout = int(os.environ["DELIVERY_TIMEOUT_SECONDS"])
    logger.info("Request %s needs %d blankets; %d candidate(s)", request_id, blankets_needed, len(candidates))

    return {
        **event,
        "blankets_needed": blankets_needed,
        "candidates": candidates,
        "candidate_count": len(candidates),
        "cursor": {"index": 0},
        "offer_timeout": offer_timeout,
        "sf_timeout": offer_timeout + EXTRA_SECONDS_FOR_WORKFLOW,
        "delivery_timeout": delivery_timeout,
        "delivery_sf_timeout": delivery_timeout + EXTRA_SECONDS_FOR_WORKFLOW,
    }


def _find_candidates(area: str, blankets_needed: int) -> list:
    response = dynamodb.query(
        TableName=os.environ["VOLUNTEERS_TABLE"],
        IndexName="area-index",
        KeyConditionExpression="area_key = :area",
        ExpressionAttributeValues={":area": {"S": normalize_area(area)}},
    )
    enough_stock = [item for item in response["Items"] if int(item["blankets"]["N"]) >= blankets_needed]
    enough_stock.sort(key=lambda item: int(item["blankets"]["N"]), reverse=True)  # most stock first
    return [int(item["chat_id"]["N"]) for item in enough_stock[:MAX_CANDIDATES]]
