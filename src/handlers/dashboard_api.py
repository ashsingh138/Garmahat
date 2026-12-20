"""Read-only data for the admin dashboard.

Protected by a key from SSM (header x-dashboard-key). It never returns chat ids, task tokens or
transcripts, and only first names of volunteers. A map link is given only for requests still open.
"""
import hmac
import json
import logging
import os
import time

import boto3

from common import telegram
from common.areas import normalize_area
from common.tracking import distance_metres

logger = logging.getLogger()
logger.setLevel(logging.INFO)

dynamodb = boto3.client("dynamodb")

MAX_ITEMS_READ = 1000
MAX_REQUESTS_SHOWN = 100

# Which dashboard column each request status belongs to.
STATUS_GROUP = {
    "RECEIVED": "open", "AUDIO_SAVED": "open", "PROCESSING": "open", "NEEDS_AREA": "open",
    "DETAILS_SAVED": "open", "SEARCHING": "open",
    "ASSIGNED": "assigned",
    "DELIVERED": "delivered",
    "UNFULFILLED": "unfulfilled", "DELIVERY_UNCONFIRMED": "unfulfilled",
    "MERGED": "merged",
    "FAILED": "failed", "NO_AREA": "failed",
}
GROUPS = ["open", "assigned", "delivered", "unfulfilled", "merged", "failed"]
ONGOING = ("open", "assigned")
FAR_METRES = 500  # delivered further than this from the reported place: please check


def handler(event, context):
    sent_key = (event.get("headers") or {}).get("x-dashboard-key", "")
    try:
        expected_key = telegram.get_parameter(os.environ["DASHBOARD_KEY_PARAM"])
    except Exception:
        logger.exception("Dashboard key is not set up in SSM")
        return _json(500, {"error": "dashboard key is not configured"})
    if not hmac.compare_digest(sent_key.encode(), expected_key.encode()):
        return _json(401, {"error": "wrong or missing key"})

    items = _read_all(os.environ["REQUESTS_TABLE"])
    volunteers = _read_all(os.environ["VOLUNTEERS_TABLE"])
    by_chat = {v["chat_id"]["N"]: v for v in volunteers}
    requests = [{**_request_row(item), **_tracking(item, by_chat)} for item in items]
    requests.sort(key=lambda row: row["created_at"], reverse=True)
    summary = {group: 0 for group in GROUPS}
    for row in requests:
        summary[row["group"]] += 1

    return _json(200, {
        "summary": summary,
        "totals": _totals(items, volunteers),
        "requests": requests[:MAX_REQUESTS_SHOWN],
        "volunteers": _volunteer_rows(volunteers, items),
        "areas": _areas(volunteers, requests),
    })


def _read_all(table: str) -> list:
    """Scan a (small) table. Capped, so a huge table cannot make the dashboard slow."""
    items, start_key = [], None
    while len(items) < MAX_ITEMS_READ:
        page = dynamodb.scan(TableName=table, **({"ExclusiveStartKey": start_key} if start_key else {}))
        items += page["Items"]
        start_key = page.get("LastEvaluatedKey")
        if not start_key:
            break
    return items


def _request_row(item: dict) -> dict:
    status = item.get("status", {}).get("S", "")
    group = STATUS_GROUP.get(status, "open")
    map_url = None
    if group in ONGOING and "latitude" in item and "longitude" in item:
        map_url = f"https://www.google.com/maps?q={float(item['latitude']['N'])},{float(item['longitude']['N'])}"
    return {
        "id": item["request_id"]["S"],
        "status": status,
        "group": group,
        "area": item.get("area", {}).get("S"),
        "landmark": item.get("landmark", {}).get("S"),
        "people_count": _number(item, "people_count"),
        "urgency": item.get("urgency", {}).get("S"),
        "created_at": _number(item, "created_at") or 0,
        "assigned_at": _number(item, "assigned_at"),
        "delivered_at": _number(item, "delivered_at"),
        "extra_reports": _number(item, "merged_reports") or 0,
        "volunteer": _first_name(item.get("volunteer_name", {}).get("S", "")),
        "map_url": map_url,
        "merged_into": item.get("merged_into", {}).get("S"),
    }


def _tracking(item: dict, volunteers: dict) -> dict:
    """Where the assigned volunteer is, and how far a finished delivery can be trusted."""
    status = item.get("status", {}).get("S")
    row = {"check": None, "volunteer_map_url": None, "location_age_min": None, "distance_m": None}
    if status == "DELIVERED":
        confirmed = item.get("reporter_confirmed", {}).get("S")
        distance = _number(item, "delivery_distance_m")
        row["distance_m"] = distance
        if confirmed == "no" or (distance is not None and distance > FAR_METRES and confirmed != "yes"):
            row["check"] = "check"
        else:
            row["check"] = "confirmed" if confirmed == "yes" else "claimed"
    elif status == "ASSIGNED":
        volunteer = volunteers.get(item.get("volunteer_chat_id", {}).get("N"), {})
        # Only a position sent after this task was accepted belongs to it.
        if "last_latitude" in volunteer and int(volunteer["location_at"]["N"]) >= (_number(item, "assigned_at") or 0):
            lat, lon = float(volunteer["last_latitude"]["N"]), float(volunteer["last_longitude"]["N"])
            row["volunteer_map_url"] = f"https://www.google.com/maps?q={lat},{lon}"
            row["location_age_min"] = max(0, round((time.time() - int(volunteer["location_at"]["N"])) / 60))
            if "latitude" in item:
                row["distance_m"] = distance_metres(lat, lon, float(item["latitude"]["N"]), float(item["longitude"]["N"]))
    return row


def _totals(items: list, volunteers: list) -> dict:
    delivered = [item for item in items if item.get("status", {}).get("S") == "DELIVERED"]
    waiting = [item for item in items if STATUS_GROUP.get(item.get("status", {}).get("S"), "open") in ONGOING]
    times = [int(i["delivered_at"]["N"]) - int(i["created_at"]["N"]) for i in delivered if "delivered_at" in i]
    return {
        "volunteers": len(volunteers),
        "blankets": sum(int(v["blankets"]["N"]) for v in volunteers),
        "people_helped": sum(_number(i, "people_count") or 0 for i in delivered),
        "people_waiting": sum(_number(i, "people_count") or 0 for i in waiting),
        "avg_delivery_minutes": round(sum(times) / len(times) / 60) if times else None,
    }


def _volunteer_rows(volunteers: list, items: list) -> list:
    rows = []
    for volunteer in volunteers:
        # Match the name too: an account that registered someone else must not inherit their deliveries.
        mine = [
            i for i in items
            if i.get("volunteer_chat_id") == volunteer["chat_id"] and i.get("volunteer_name") == volunteer.get("name")
        ]
        statuses = [i.get("status", {}).get("S") for i in mine]
        rows.append({
            "name": _first_name(volunteer.get("name", {}).get("S", "")),
            "area": volunteer["area"]["S"],
            "blankets": int(volunteer["blankets"]["N"]),
            "active": statuses.count("ASSIGNED"),
            "delivered": statuses.count("DELIVERED"),
        })
    return sorted(rows, key=lambda row: (row["area"], row["name"] or ""))


def _areas(volunteers: list, requests: list) -> list:
    """Coverage and demand per area, including areas with requests but no volunteer."""
    areas = {}

    def entry(key: str, name: str) -> dict:
        return areas.setdefault(key, {"area": name, "volunteers": 0, "blankets": 0, "requests": 0, "open": 0, "delivered": 0})

    for volunteer in volunteers:
        row = entry(volunteer["area_key"]["S"], volunteer["area"]["S"])
        row["volunteers"] += 1
        row["blankets"] += int(volunteer["blankets"]["N"])
    for request in requests:
        if not request["area"] or request["group"] == "merged":  # merged reports are not extra demand
            continue
        row = entry(normalize_area(request["area"]), request["area"])
        row["requests"] += 1
        row["open"] += request["group"] in ONGOING
        row["delivered"] += request["group"] == "delivered"
    return sorted(areas.values(), key=lambda row: (-row["open"], -row["requests"], row["area"]))


def _first_name(name: str):
    return name.split(" ")[0] or None


def _number(item: dict, name: str):
    value = item.get(name, {}).get("N")
    return int(value) if value is not None else None


def _json(status_code: int, body: dict) -> dict:
    return {
        "statusCode": status_code,
        "headers": {"Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store"},
        "body": json.dumps(body, ensure_ascii=False),
    }
