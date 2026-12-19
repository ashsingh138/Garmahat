"""Offline checks with mocked AWS clients. Run from the repo root: python tests/check_phase2.py ."""
import sys, types, json, os
from unittest.mock import MagicMock
class CE(Exception):
    def __init__(s, code): s.response={"Error":{"Code":code}}
boto3=types.ModuleType("boto3"); boto3.client=lambda *a,**k: MagicMock()
bc=types.ModuleType("botocore"); ex=types.ModuleType("botocore.exceptions"); ex.ClientError=CE
cfg=types.ModuleType("botocore.config"); cfg.Config=lambda **k: None
sys.modules.update({"boto3":boto3,"botocore":bc,"botocore.exceptions":ex,"botocore.config":cfg})
sys.path.insert(0, sys.argv[1] + "/src")
for k,v in dict(WEBHOOK_SECRET_PARAM="s",SEEN_UPDATES_TABLE="t",REQUESTS_TABLE="r",STATE_MACHINE_ARN="arn",BOT_TOKEN_PARAM="b",AUDIO_BUCKET="b",BEDROCK_MODEL_ID="m").items(): os.environ[k]=v
from handlers import webhook, extract_details as ed, reply_to_reporter as rr
from common import telegram, messages
import time
telegram._parameter_cache.update({"s":("SECRET",time.time()+1e6),"b":("TOKEN",time.time()+1e6)})
sent=[]; telegram.send_message=lambda c,t: sent.append((c,t))

# --- extraction guards ---
T="मेट्रो स्टेशन के पास सेक्टर 15 में दो लोग सो रहे हैं"
d=ed.clean_details({"area":"सेक्टर 15","area_quote":"सेक्टर 15","landmark":"मेट्रो स्टेशन","people_count":2,"urgency":"high"},T)
assert d=={"area":"सेक्टर 15","landmark":"मेट्रो स्टेशन","people_count":2,"urgency":"high"}, d
assert ed.clean_details({"area":"Rohini","area_quote":"रोहिणी","urgency":"x","people_count":True},T)["area"] is None   # invented quote
assert ed.clean_details({"area":"Rohini","area_quote":None},T)["area"] is None
d=ed.clean_details({"area":None,"people_count":500,"urgency":"x"},T); assert d["people_count"] is None and d["urgency"]=="unknown"
assert ed.parse_json_object('```json\n{"a": 1}\n```')=={"a":1}
try: ed.parse_json_object("no json"); assert False
except ValueError: pass

# --- extract outcome ---
ed.s3.get_object.return_value={"Body":__import__("io").BytesIO(json.dumps({"results":{"transcripts":[{"transcript":T}]}}).encode())}
ed.dynamodb.update_item.return_value={"Attributes":{"transcripts":{"L":[{"S":T}]}}}
ed.bedrock.converse.return_value={"output":{"message":{"content":[{"text":'{"area":"सेक्टर 15","area_quote":"सेक्टर 15","landmark":null,"people_count":2,"urgency":"medium"}'}]}}}
assert ed.handler({"request_id":"r","chat_id":1,"job_name":"j"},None)["outcome"]=="COMPLETE"
ed.bedrock.converse.return_value={"output":{"message":{"content":[{"text":'{"area":null,"area_quote":null}'}]}}}
assert ed.handler({"request_id":"r","chat_id":1,"text":"hi"},None)["outcome"]=="ASK_AREA"
ed.dynamodb.update_item.return_value={"Attributes":{"transcripts":{"L":[{"S":"x"}]},"clarify_attempts":{"N":"2"}}}
assert ed.handler({"request_id":"r","chat_id":1,"text":"hi"},None)["outcome"]=="GIVE_UP"

# --- reply lambda ---
rr.handler({"request_id":"r","chat_id":1,"outcome":"COMPLETE","extraction":{"area":"A","landmark":None,"people_count":None,"urgency":"high"}},None)
expr=rr.dynamodb.update_item.call_args.kwargs["UpdateExpression"]; assert "REMOVE awaiting_chat_id, landmark, people_count" in expr, expr
rr.handler({"request_id":"r","chat_id":1,"outcome":"ASK_AREA","extraction":{}},None); assert sent[-1][1]==messages.ASK_AREA
rr.handler({"request_id":"r","chat_id":1,"outcome":"GIVE_UP","extraction":{}},None); assert sent[-1][1]==messages.AREA_UNKNOWN_GIVE_UP
assert ": A\n" in messages.details_saved("A",None,2,"high")

# --- webhook ---
def ev(body): return {"headers":{"x-telegram-bot-api-secret-token":"SECRET"},"body":json.dumps(body)}
def vmsg(uid): return {"update_id":uid,"message":{"chat":{"id":9,"type":"private"},"voice":{"file_id":"f","duration":5}}}
def tmsg(uid,t): return {"update_id":uid,"message":{"chat":{"id":9,"type":"private"},"text":t}}
w=webhook
w.dynamodb.query.return_value={"Items":[]}
sent.clear()
assert w.handler(ev(vmsg(10)),None)["statusCode"]==200
a=w.stepfunctions.start_execution.call_args.kwargs; assert a["name"]=="req-10" and json.loads(a["input"])["job_name"]=="req-10"
# text with nothing waiting -> ask for voice, no workflow
w.stepfunctions.start_execution.reset_mock()
w.handler(ev(tmsg(11,"सेक्टर 15")),None); assert sent[-1][1]==messages.ASK_FOR_VOICE and not w.stepfunctions.start_execution.called
# text answer to waiting request
w.dynamodb.query.return_value={"Items":[{"request_id":{"S":"req-10"},"created_at":{"N":"1"}}]}
w.handler(ev(tmsg(12,"सेक्टर 15")),None)
a=w.stepfunctions.start_execution.call_args.kwargs; i=json.loads(a["input"])
assert a["name"]=="req-10-f12" and i["request_id"]=="req-10" and i["text"]=="सेक्टर 15"
assert sent[-1][1]==messages.FOLLOWUP_RECEIVED
# lost the claim race -> treated as a new report, not a follow-up
w.dynamodb.update_item.side_effect=CE("ConditionalCheckFailedException")
w.stepfunctions.start_execution.reset_mock(); w.handler(ev(tmsg(13,"x")),None); assert not w.stepfunctions.start_execution.called
w.dynamodb.update_item.side_effect=None
# start fails after claim -> claim released, 500
w.stepfunctions.start_execution.side_effect=RuntimeError("boom")
w.dynamodb.update_item.reset_mock()
assert w.handler(ev(tmsg(14,"x")),None)["statusCode"]==500
assert "awaiting_chat_id" in w.dynamodb.update_item.call_args.kwargs["UpdateExpression"]
print("ALL OK")
