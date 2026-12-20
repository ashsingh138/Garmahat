"""Offline checks with mocked AWS clients. Run from the repo root: python tests/check_phase2.py ."""
import sys, types, json, os, re, io
from unittest.mock import MagicMock
root=sys.argv[1]
asl=json.load(open(root+"/statemachine/garmahat.asl.json",encoding="utf-8")); S=asl["States"]
t=set([asl["StartAt"]])
for n,s in S.items():
    if "Next" in s: t.add(s["Next"])
    if "Default" in s: t.add(s["Default"])
    for c in s.get("Choices",[])+s.get("Catch",[]): t.add(c["Next"])
assert t<=set(S) and set(S)<=t, (t^set(S))
tpl=open(root+"/template.yaml",encoding="utf-8").read()
for name in set(re.findall(r"\$\{(\w+)\}", open(root+"/statemachine/garmahat.asl.json",encoding="utf-8").read())):
    assert re.search(r"^\s+"+name+":", tpl, re.M), name
# the failure state must never be reachable after the request is assigned
after=set(); stack=["PrepareDelivery"]
while stack:
    n=stack.pop()
    if n in after: continue
    after.add(n); s=S[n]
    for c in s.get("Choices",[])+s.get("Catch",[]): stack.append(c["Next"])
    for k in ("Next","Default"):
        if k in s: stack.append(s[k])
assert "NotifyFailure" not in after, after
class CE(Exception):
    def __init__(s, code, reasons=None): s.response={"Error":{"Code":code},"CancellationReasons":reasons or []}
boto3=types.ModuleType("boto3"); boto3.client=lambda *a,**k: MagicMock()
bc=types.ModuleType("botocore"); ex=types.ModuleType("botocore.exceptions"); ex.ClientError=CE
cfg=types.ModuleType("botocore.config"); cfg.Config=lambda **k: None
sys.modules.update({"boto3":boto3,"botocore":bc,"botocore.exceptions":ex,"botocore.config":cfg})
sys.path.insert(0, root+"/src")
for k,v in dict(REQUESTS_TABLE="r",VOLUNTEERS_TABLE="v",OFFERS_TABLE="o",BOT_TOKEN_PARAM="b",OFFER_TIMEOUT_SECONDS="60",DELIVERY_TIMEOUT_SECONDS="21600").items(): os.environ[k]=v
from common import telegram, messages, offer_actions as oa
from handlers import await_delivery as ad, notify_reporter as nr, find_volunteers as fv
log=[]; nr.dynamodb.get_item.return_value={"Item":{"reporter_chat_id":{"N":"1"}}}
telegram.send_message=lambda c,t,b=None: (log.append(("send",c,t,b)) or 55)
telegram.edit_message_text=lambda c,m,t: log.append(("edit",c,m,t))
telegram.answer_callback_query=lambda i: None
telegram.send_audio=lambda c,a,f,caption="",title="": log.append(("audio",c,a,f,caption))

# timeouts reach the workflow
fv.dynamodb.query.return_value={"Items":[]}
r=fv.handler({"request_id":"q","chat_id":1,"extraction":{"area":"x","people_count":1}},None)
assert r["delivery_timeout"]==21600 and r["delivery_sf_timeout"]==21630

# await_delivery: stores token, short id in button
ad.handler({"delivery_id":"dd11ee22","volunteer_chat_id":5,"request_id":"q","volunteer_name":"रवि","token":"TOK2","delivery_timeout":600,
            "extraction":{"area":"A","landmark":"B"}},None)
item=ad.dynamodb.put_item.call_args.kwargs["Item"]
assert item["kind"]["S"]=="DELIVERY" and item["task_token"]["S"]=="TOK2" and item["status"]["S"]=="OPEN"
sent=[e for e in log if e[0]=="send"][-1]; assert sent[3][0][0]["callback_data"]=="v:dd11ee22" and "TOK2" not in json.dumps(sent,ensure_ascii=False)

# Delivered tap
D={"offer_id":{"S":"dd11ee22"},"kind":{"S":"DELIVERY"},"request_id":{"S":"q"},"volunteer_chat_id":{"N":"5"},"volunteer_name":{"S":"रवि"},"task_token":{"S":"TOK2"},"text":{"S":"t"},"status":{"S":"OPEN"}}
oa.dynamodb.get_item.return_value={"Item":D}
def cb(data,uid=5): return {"id":"c","from":{"id":uid},"data":data,"message":{"message_id":9,"chat":{"id":5}}}
oa.handle_callback(cb("v:dd11ee22"))
items=oa.dynamodb.transact_write_items.call_args.kwargs["TransactItems"]; assert len(items)==2
assert "expires_at > :now" in items[0]["Update"]["ConditionExpression"] and ":assigned" in items[1]["Update"]["ConditionExpression"] and "volunteer_chat_id = :v" in items[1]["Update"]["ConditionExpression"]
assert json.loads(oa.stepfunctions.send_task_success.call_args.kwargs["output"])=={"decision":"DELIVERED","volunteer_name":"रवि"}
assert messages.DELIVERY_RECORDED in log[-1][3]
# someone else, wrong kind, already delivered/expired
oa.stepfunctions.send_task_success.reset_mock(); oa.dynamodb.transact_write_items.reset_mock()
oa.handle_callback(cb("v:dd11ee22",uid=9)); assert not oa.dynamodb.transact_write_items.called
oa.handle_callback(cb("a:dd11ee22")); assert not oa.dynamodb.transact_write_items.called   # accept on a delivery item
oa.dynamodb.get_item.return_value={"Item":{**D,"kind":{"S":"OFFER"}}}
oa.handle_callback(cb("v:dd11ee22")); assert not oa.dynamodb.transact_write_items.called   # delivered on an offer item
oa.dynamodb.get_item.return_value={"Item":D}
oa.dynamodb.transact_write_items.side_effect=CE("TransactionCanceledException",[{"Code":"ConditionalCheckFailed"},{"Code":"None"}])
log.clear(); oa.handle_callback(cb("v:dd11ee22"))
assert not oa.stepfunctions.send_task_success.called and messages.DELIVERY_NO_LONGER_OPEN in log[-1][3]
oa.dynamodb.transact_write_items.side_effect=None

# reporter: Polly voice
nr.polly.synthesize_speech.return_value={"AudioStream":io.BytesIO(b"MP3DATA")}
log.clear(); nr.handler({"notice":"DELIVERED","request_id":"q","chat_id":1,"volunteer_name":"रवि"},None)
kw=nr.polly.synthesize_speech.call_args.kwargs
assert kw["VoiceId"]=="Kajal" and kw["Engine"]=="neural" and kw["LanguageCode"]=="hi-IN" and kw["OutputFormat"]=="mp3" and "रवि" in kw["Text"]
assert log[-2][0]=="audio" and log[-2][2]==b"MP3DATA"   # the arrival question comes after the voice
# Polly fails -> same words as text, error logged, never a fake voice
nr.polly.synthesize_speech.side_effect=RuntimeError("polly down"); log.clear()
nr.handler({"notice":"DELIVERED","request_id":"q","chat_id":1,"volunteer_name":"रवि"},None)
assert log[-2][0]=="send" and messages.VOICE_UNAVAILABLE in log[-2][2] and "रवि" in log[-2][2]
nr.polly.synthesize_speech.side_effect=None
# unconfirmed: only from ASSIGNED
log.clear(); nr.handler({"notice":"DELIVERY_UNCONFIRMED","request_id":"q","chat_id":1,"error":{"Error":"States.Timeout"}},None)
v=nr.dynamodb.update_item.call_args.kwargs["ExpressionAttributeValues"]; assert v[":expected"]["S"]=="ASSIGNED" and log[-1][2]==messages.DELIVERY_UNCONFIRMED

# telegram multipart upload body
telegram_real=__import__("importlib").reload(telegram)
captured={}
telegram_real._bot_token=lambda: "T"
telegram_real._open=lambda req,what,timeout=10: (captured.update(req=req,t=timeout) or b'{"ok":true,"result":{}}')
telegram_real.send_audio(1,b"\xff\xfbAUDIO","a.mp3",caption="कैप्शन",title="x")
req=captured["req"]; body=req.data
assert req.headers["Content-type"].startswith("multipart/form-data; boundary=") and b'name="audio"; filename="a.mp3"' in body and b"\xff\xfbAUDIO" in body
assert "कैप्शन".encode() in body and b'name="chat_id"' in body and captured["t"]>10
print("PHASE 4 CHECKS OK")

