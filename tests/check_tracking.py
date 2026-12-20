"""Offline checks for delivery verification. Run from the repo root: python tests/check_tracking.py ."""
import os, sys, time, types
from unittest.mock import MagicMock

root = sys.argv[1]
class CE(Exception):
    def __init__(s, code): s.response = {"Error": {"Code": code}}
boto3 = types.ModuleType("boto3"); boto3.client = lambda *a, **k: MagicMock()
bc = types.ModuleType("botocore"); ex = types.ModuleType("botocore.exceptions"); ex.ClientError = CE
sys.modules.update({"boto3": boto3, "botocore": bc, "botocore.exceptions": ex})
sys.path.insert(0, root + "/src")
os.environ.update(REQUESTS_TABLE="r", VOLUNTEERS_TABLE="v", COORDINATOR_CHAT_ID="42")
from common import messages, telegram, tracking
from handlers import dashboard_api as da

sent, edits = [], []
telegram.send_message = lambda c, t, b=None: sent.append((c, t, b))
telegram.edit_message_text = lambda c, m, t: edits.append(t)
telegram.answer_callback_query = lambda i: None
db = tracking.dynamodb
now = int(time.time())

assert tracking.distance_metres(28.5, 77.3, 28.5, 77.3) == 0
assert 1100 < tracking.distance_metres(28.50, 77.3, 28.51, 77.3) < 1130

# a volunteer who is not on a task is not tracked
db.update_item.side_effect = CE("ConditionalCheckFailedException")
assert not tracking.save_volunteer_location(1, {"latitude": 1, "longitude": 2})
db.update_item.side_effect = None

# delivery: position deleted, distance recorded
db.update_item.side_effect = [
    {"Attributes": {"last_latitude": {"N": "28.51"}, "last_longitude": {"N": "77.3"}, "location_at": {"N": str(now)}}},
    {"Attributes": {"latitude": {"N": "28.5"}, "longitude": {"N": "77.3"}}}, {}]
tracking.finish_task({"N": "1"}, {"S": "q"})
assert 1100 < int(db.update_item.call_args.kwargs["ExpressionAttributeValues"][":m"]["N"]) < 1130
db.update_item.side_effect = None

# reporter says no -> coordinator told, and only then the reporter hears so
def tap(data): return {"id": "c", "data": data, "from": {"id": 7}, "message": {"chat": {"id": 7}, "message_id": 3}}
db.update_item.return_value = {"Attributes": {"area": {"S": "A"}}}
tracking.handle_confirmation(tap("n:req-1"))
assert sent[-1][0] == 42 and edits[-1] == messages.CONFIRM_NO + messages.COORDINATOR_TOLD
assert "reporter_chat_id = :chat" in db.update_item.call_args.kwargs["ConditionExpression"]
tracking.handle_confirmation(tap("y:req-1")); assert edits[-1] == messages.CONFIRM_YES
db.update_item.side_effect = CE("ConditionalCheckFailedException")
tracking.handle_confirmation(tap("y:req-1")); assert edits[-1] == messages.CONFIRM_CLOSED

# what the panel shows
def check(**extra): return da._tracking({"status": {"S": "DELIVERED"}, **extra}, {})["check"]
assert check() == "claimed"
assert check(reporter_confirmed={"S": "yes"}) == "confirmed"
assert check(reporter_confirmed={"S": "no"}) == "check"
assert check(delivery_distance_m={"N": "2000"}) == "check"
row = da._tracking(
    {"status": {"S": "ASSIGNED"}, "volunteer_chat_id": {"N": "1"}, "assigned_at": {"N": str(now - 60)},
     "latitude": {"N": "28.5"}, "longitude": {"N": "77.3"}},
    {"1": {"last_latitude": {"N": "28.51"}, "last_longitude": {"N": "77.3"}, "location_at": {"N": str(now)}}})
assert row["volunteer_map_url"] and 1100 < row["distance_m"] < 1130
print("TRACKING CHECKS OK")
