"""Offline checks with mocked AWS clients. Run from the repo root: python tests/check_phase2.py ."""
import sys, types, json, os, re, time, io
from unittest.mock import MagicMock
root=sys.argv[1]
# ---- state machine: every Next/Default/Catch target exists, every state reachable ----
asl=json.load(open(root+"/statemachine/garmahat.asl.json",encoding="utf-8")); S=asl["States"]
targets=set([asl["StartAt"]])
for n,s in S.items():
    for k in ("Next",): 
        if k in s: targets.add(s[k])
    if "Default" in s: targets.add(s["Default"])
    for c in s.get("Choices",[]): targets.add(c["Next"])
    for c in s.get("Catch",[]): targets.add(c["Next"])
assert targets<=set(S), targets-set(S)
assert set(S)<=targets, set(S)-targets
# ---- template: every ${Substitution} used in the ASL is defined ----
tpl=open(root+"/template.yaml",encoding="utf-8").read()
for name in set(re.findall(r"\$\{(\w+)\}", open(root+"/statemachine/garmahat.asl.json",encoding="utf-8").read())):
    assert re.search(r"^\s+"+name+":", tpl, re.M), "missing substitution "+name
# ---- stubs ----
class CE(Exception):
    def __init__(s, code, reasons=None): s.response={"Error":{"Code":code},"CancellationReasons":reasons or []}
boto3=types.ModuleType("boto3"); boto3.client=lambda *a,**k: MagicMock()
bc=types.ModuleType("botocore"); ex=types.ModuleType("botocore.exceptions"); ex.ClientError=CE
cfg=types.ModuleType("botocore.config"); cfg.Config=lambda **k: None
sys.modules.update({"boto3":boto3,"botocore":bc,"botocore.exceptions":ex,"botocore.config":cfg})
sys.path.insert(0, root+"/src")
for k,v in dict(WEBHOOK_SECRET_PARAM="s",SEEN_UPDATES_TABLE="t",REQUESTS_TABLE="r",VOLUNTEERS_TABLE="v",OFFERS_TABLE="o",STATE_MACHINE_ARN="arn",BOT_TOKEN_PARAM="b",AUDIO_BUCKET="b",OFFER_TIMEOUT_SECONDS="60",DELIVERY_TIMEOUT_SECONDS="21600").items(): os.environ[k]=v
from common import telegram, messages, offer_actions as oa, volunteers as vol
from common.areas import normalize_area
from handlers import find_volunteers as fv, ask_volunteer as av, expire_offer as eo, notify_reporter as nr
log=[]; nr.dynamodb.get_item.return_value={"Item":{"reporter_chat_id":{"N":"1"}}}
telegram.send_message=lambda c,t,b=None: (log.append(("send",c,t,b)) or 77)
telegram.edit_message_text=lambda c,m,t: log.append(("edit",c,m,t))
telegram.answer_callback_query=lambda i: log.append(("ack",i))

# areas
assert normalize_area("सेक्टर 15")==normalize_area("सेक्टर १५")==normalize_area(" सेक्टर-15 ")
assert normalize_area("Sector 15")==normalize_area("sector15")
# /volunteer parsing
assert vol.parse_registration("/volunteer रवि, सेक्टर 15, 5")==("रवि","सेक्टर 15",5)
assert vol.parse_registration("/volunteer@GarmahatBot Ravi، Sector 15، 0")==("Ravi","Sector 15",0)
for bad in ["/volunteer","/volunteer a, b","/volunteer a, b, x","/volunteer a, b, -3","/volunteer a, , 3","/volunteer a, b, 9999"]:
    assert vol.parse_registration(bad) is None, bad
assert vol.handle_volunteer_command(5,"/volunteer x")==messages.VOLUNTEER_USAGE
vol.handle_volunteer_command(5,"/volunteer रवि, सेक्टर १५, 5")
item=vol.dynamodb.put_item.call_args.kwargs["Item"]; assert item["area_key"]["S"]=="सेक्टर15" and item["chat_id"]["N"]=="5"

# find volunteers: strict stock filter, most stock first, cap
def V(cid,n): return {"chat_id":{"N":str(cid)},"blankets":{"N":str(n)}}
fv.dynamodb.query.return_value={"Items":[V(1,2),V(2,9),V(3,5),V(4,1)]}
r=fv.handler({"request_id":"q","chat_id":1,"extraction":{"area":"सेक्टर 15","people_count":3}},None)
assert r["candidates"]==[2,3] and r["candidate_count"]==2 and r["blankets_needed"]==3 and r["sf_timeout"]==90 and r["cursor"]=={"index":0}
r=fv.handler({"request_id":"q","chat_id":1,"extraction":{"area":"x","people_count":None}},None); assert r["blankets_needed"]==1
fv.dynamodb.query.return_value={"Items":[]}
assert fv.handler({"request_id":"q","chat_id":1,"extraction":{"area":"x","people_count":2}},None)["candidate_count"]==0

# ask volunteer: stores token, sends only short id in buttons
av.dynamodb.get_item.return_value={"Item":{"name":{"S":"रवि"}}}
log.clear()
av.handler({"offer_id":"ab12cd34","volunteer_chat_id":5,"request_id":"q","blankets_needed":2,"token":"SECRET-TOKEN","offer_timeout":60,
            "extraction":{"area":"A","landmark":None,"people_count":2}},None)
put=av.dynamodb.put_item.call_args.kwargs["Item"]; assert put["task_token"]["S"]=="SECRET-TOKEN" and put["status"]["S"]=="OPEN"
buttons=[e for e in log if e[0]=="send"][0][3][0]
assert [b["callback_data"] for b in buttons]==["a:ab12cd34","d:ab12cd34"] and all(len(b["callback_data"].encode())<=64 for b in buttons)
assert "SECRET-TOKEN" not in json.dumps(log, ensure_ascii=False)
# unreachable volunteer -> skipped, workflow told
def boom(c,t,b=None): raise telegram.TelegramError("blocked")
telegram.send_message=boom; av.stepfunctions.send_task_success.reset_mock()
av.handler({"offer_id":"zz","volunteer_chat_id":5,"request_id":"q","blankets_needed":2,"token":"T","offer_timeout":60,"extraction":{"area":"A","landmark":None,"people_count":2}},None)
assert json.loads(av.stepfunctions.send_task_success.call_args.kwargs["output"])["decision"]=="UNREACHABLE"
telegram.send_message=lambda c,t,b=None: (log.append(("send",c,t,b)) or 77)

# ---- callbacks ----
OFFER={"offer_id":{"S":"o1"},"request_id":{"S":"q"},"volunteer_chat_id":{"N":"5"},"volunteer_name":{"S":"रवि"},
       "blankets_needed":{"N":"2"},"task_token":{"S":"TOK"},"text":{"S":"offer text"},"status":{"S":"OPEN"}}
oa.dynamodb.get_item.return_value={"Item":OFFER}
def cb(data,uid=5): return {"id":"cbid","from":{"id":uid},"data":data,"message":{"message_id":9,"chat":{"id":5}}}
# accept: one transaction, three conditional updates
oa.handle_callback(cb("a:o1"))
items=oa.dynamodb.transact_write_items.call_args.kwargs["TransactItems"]
assert len(items)==3
assert "blankets >= :n" in items[2]["Update"]["ConditionExpression"] and "SET blankets = blankets - :n, on_task_until = :until"==items[2]["Update"]["UpdateExpression"]
assert "attribute_not_exists(volunteer_chat_id)" in items[1]["Update"]["ConditionExpression"]
assert "expires_at > :now" in items[0]["Update"]["ConditionExpression"]
out=json.loads(oa.stepfunctions.send_task_success.call_args.kwargs["output"]); assert out=={"decision":"ACCEPTED","volunteer_name":"रवि"}
# someone else's tap is ignored
oa.stepfunctions.send_task_success.reset_mock(); oa.dynamodb.transact_write_items.reset_mock()
oa.handle_callback(cb("a:o1",uid=999)); assert not oa.dynamodb.transact_write_items.called and not oa.stepfunctions.send_task_success.called
# offer expired/answered -> refused, workflow untouched
oa.dynamodb.transact_write_items.side_effect=CE("TransactionCanceledException",[{"Code":"ConditionalCheckFailed"},{"Code":"None"},{"Code":"None"}])
log.clear(); oa.handle_callback(cb("a:o1"))
assert not oa.stepfunctions.send_task_success.called and messages.OFFER_NO_LONGER_OPEN in log[-1][3]
# request already taken -> volunteer told, workflow moves on
oa.dynamodb.transact_write_items.side_effect=CE("TransactionCanceledException",[{"Code":"None"},{"Code":"ConditionalCheckFailed"},{"Code":"None"}])
log.clear(); oa.handle_callback(cb("a:o1"))
assert json.loads(oa.stepfunctions.send_task_success.call_args.kwargs["output"])["decision"]=="DECLINED" and messages.OFFER_REQUEST_TAKEN in log[-1][3]
# not enough stock -> refused, workflow moves on
oa.stepfunctions.send_task_success.reset_mock()
oa.dynamodb.transact_write_items.side_effect=CE("TransactionCanceledException",[{"Code":"None"},{"Code":"None"},{"Code":"ConditionalCheckFailed"}])
log.clear(); oa.handle_callback(cb("a:o1"))
assert oa.stepfunctions.send_task_success.called and messages.OFFER_LOW_STOCK in log[-1][3]
oa.dynamodb.transact_write_items.side_effect=None
# decline
oa.stepfunctions.send_task_success.reset_mock(); log.clear(); oa.handle_callback(cb("d:o1"))
assert json.loads(oa.stepfunctions.send_task_success.call_args.kwargs["output"])["decision"]=="DECLINED"
# decline after the offer was already closed -> no second wake-up
oa.stepfunctions.send_task_success.reset_mock(); oa.dynamodb.update_item.side_effect=CE("ConditionalCheckFailedException")
oa.handle_callback(cb("d:o1")); assert not oa.stepfunctions.send_task_success.called
oa.dynamodb.update_item.side_effect=None
# workflow already timed out -> no crash
oa.stepfunctions.send_task_success.side_effect=CE("TaskTimedOut"); oa.handle_callback(cb("d:o1"))
oa.stepfunctions.send_task_success.side_effect=None
# garbage data
oa.handle_callback(cb("zzz")); oa.handle_callback(cb("a:"))

# expire offer
eo.dynamodb.update_item.return_value={"Attributes":{"volunteer_chat_id":{"N":"5"},"message_id":{"N":"9"},"text":{"S":"t"}}}
log.clear(); eo.handler({"offer_id":"o1"},None); assert log[-1][0]=="edit" and messages.OFFER_EXPIRED in log[-1][3]
eo.dynamodb.update_item.side_effect=CE("ConditionalCheckFailedException"); log.clear(); eo.handler({"offer_id":"o1"},None); assert not log

# reporter notices
log.clear(); nr.handler({"notice":"ASSIGNED","request_id":"q","chat_id":1,"volunteer_name":"रवि"},None); assert "रवि" in log[-1][2]
nr.handler({"notice":"UNFULFILLED","request_id":"q","chat_id":1},None); assert log[-1][2]==messages.NO_VOLUNTEER
assert "SEARCHING" in json.dumps(nr.dynamodb.update_item.call_args.kwargs["ExpressionAttributeValues"])
print("PHASE 3 CHECKS OK")

