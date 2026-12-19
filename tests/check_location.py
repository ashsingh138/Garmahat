"""Offline checks for location sharing. Run from the repo root: python tests/check_location.py ."""
import os, sys, types
from unittest.mock import MagicMock

root = sys.argv[1]
class CE(Exception):
    def __init__(s, code): s.response = {"Error": {"Code": code}}
boto3 = types.ModuleType("boto3"); boto3.client = lambda *a, **k: MagicMock()
bc = types.ModuleType("botocore"); ex = types.ModuleType("botocore.exceptions"); ex.ClientError = CE
sys.modules.update({"boto3": boto3, "botocore": bc, "botocore.exceptions": ex})
sys.path.insert(0, root + "/src")
os.environ["REQUESTS_TABLE"] = "r"
from common import location, messages, telegram

pins = []
telegram.send_location = lambda c, lat, lon: pins.append((c, lat, lon))
here = {"latitude": 28.5, "longitude": 77.3}
db = location.dynamodb

def newest(status, **extra):
    db.query.return_value = {"Items": [{"request_id": {"S": "req-1"}, "status": {"S": status}, **extra}]}

# no open request -> nothing is written
db.query.return_value = {"Items": []}
assert location.save_location(1, here) == messages.LOCATION_NO_REQUEST and not db.update_item.called
newest("DELIVERED")
assert location.save_location(1, here) == messages.LOCATION_NO_REQUEST and not db.update_item.called

# saved while searching -> no pin yet
newest("SEARCHING")
db.update_item.return_value = {"Attributes": {"status": {"S": "SEARCHING"}, "latitude": {"N": "28.5"}, "longitude": {"N": "77.3"}}}
assert location.save_location(1, here) == messages.LOCATION_SAVED and pins == []

# already assigned -> the volunteer gets the pin
db.update_item.return_value = {"Attributes": {"status": {"S": "ASSIGNED"}, "volunteer_chat_id": {"N": "7"},
                                              "latitude": {"N": "28.5"}, "longitude": {"N": "77.3"}}}
location.save_location(1, here)
assert pins == [(7, 28.5, 77.3)]

# merged report -> the older request is updated, without overwriting its location
newest("MERGED", merged_into={"S": "req-0"})
location.save_location(1, here)
call = db.update_item.call_args.kwargs
assert call["Key"]["request_id"]["S"] == "req-0" and "if_not_exists" in call["UpdateExpression"]

# request closed in between -> honest answer
newest("SEARCHING")
db.update_item.side_effect = CE("ConditionalCheckFailedException")
assert location.save_location(1, here) == messages.LOCATION_NO_REQUEST
print("LOCATION CHECKS OK")
