"""Offline checks with mocked AWS clients. Run from the repo root: python tests/check_phase5.py ."""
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
assert "merge-index" in tpl and "DashboardApiUrl" in tpl and "CorsConfiguration" in tpl
class CE(Exception):
    def __init__(s, code): s.response={"Error":{"Code":code}}
boto3=types.ModuleType("boto3"); boto3.client=lambda *a,**k: MagicMock()
bc=types.ModuleType("botocore"); ex=types.ModuleType("botocore.exceptions"); ex.ClientError=CE
cfg=types.ModuleType("botocore.config"); cfg.Config=lambda **k: None
sys.modules.update({"boto3":boto3,"botocore":bc,"botocore.exceptions":ex,"botocore.config":cfg})
sys.path.insert(0, root+"/src")
for k,v in dict(REQUESTS_TABLE="r",VOLUNTEERS_TABLE="v",OFFERS_TABLE="o",BOT_TOKEN_PARAM="b",DASHBOARD_KEY_PARAM="dk").items(): os.environ[k]=v
from common import telegram, messages
from common.areas import merge_key
from handlers import merge_duplicates as md, notify_reporter as nr, dashboard_api as da, reply_to_reporter as rr
import time
now=int(time.time())

# merge_key: same place -> same key; no landmark -> no key
assert merge_key("सेक्टर 15","मेट्रो स्टेशन")==merge_key("सेक्टर १५"," मेट्रो-स्टेशन ")
assert merge_key("सेक्टर 15",None) is None and merge_key("सेक्टर 15"," - ") is None
rr.handler({"request_id":"q","chat_id":1,"outcome":"COMPLETE","extraction":{"area":"A","landmark":"B","people_count":2,"urgency":"high"}},None) if False else None
telegram.send_message=lambda c,t,b=None: None
rr.handler({"request_id":"q","chat_id":1,"outcome":"COMPLETE","extraction":{"area":"A","landmark":"B","people_count":2,"urgency":"high"}},None)
call=rr.dynamodb.update_item.call_args.kwargs; assert "merge_key = :merge_key" in call["UpdateExpression"] and call["ExpressionAttributeValues"][":merge_key"]["S"]=="a|b"
rr.handler({"request_id":"q","chat_id":1,"outcome":"COMPLETE","extraction":{"area":"A","landmark":None,"people_count":2,"urgency":"high"}},None)
assert "merge_key" in rr.dynamodb.update_item.call_args.kwargs["UpdateExpression"].split("REMOVE")[1]

# ---- merge_duplicates ----
def item(rid, created, status="SEARCHING"): return {"request_id":{"S":rid},"created_at":{"N":str(created)},"status":{"S":status}}
EV={"request_id":"req-5","chat_id":9,"extraction":{"people_count":4}}
def setup(mine_created, found):
    md.dynamodb.get_item.return_value={"Item":{**item("req-5",mine_created),"merge_key":{"S":"a|b"}}}
    md.dynamodb.query.return_value={"Items":found}
    md.dynamodb.update_item.reset_mock(); md.dynamodb.update_item.side_effect=None
setup(now,[item("req-1",now-100),item("req-5",now),item("req-9",now+50)])
r=md.handler(EV,None)
assert r["merged"] and r["merged_into"]=="req-1" and r["primary_status"]=="SEARCHING"      # older wins; newer one is ignored
calls=[c.kwargs for c in md.dynamodb.update_item.call_args_list]
assert "ADD reporter_chat_ids :chat" in calls[0]["UpdateExpression"] and calls[0]["ExpressionAttributeValues"][":chat"]=={"NS":["9"]}
assert "people_count < :n" in calls[1]["ConditionExpression"]                              # larger count wins, never added
assert calls[2]["Key"]["request_id"]["S"]=="req-5" and "REMOVE merge_key" in calls[2]["UpdateExpression"]
# the older request never merges into the newer one
setup(now-100,[item("req-1",now-100),item("req-5",now)]); md.dynamodb.get_item.return_value={"Item":{**item("req-1",now-100),"merge_key":{"S":"a|b"}}}
assert not md.handler({**EV,"request_id":"req-1"},None)["merged"]
# closed, too old, or other-status requests are not used
setup(now,[item("req-1",now-100,"DELIVERED"),item("req-2",now-100,"UNFULFILLED"),item("req-3",now-100,"MERGED"),item("req-4",now-7*3600)])
assert not md.handler(EV,None)["merged"] and not md.dynamodb.update_item.called
# no landmark -> never merges, no query
md.dynamodb.get_item.return_value={"Item":item("req-5",now)}; md.dynamodb.query.reset_mock()
assert not md.handler(EV,None)["merged"] and not md.dynamodb.query.called
# primary closed during the merge -> try the next, else carry on as a new request
setup(now,[item("req-1",now-300),item("req-2",now-200)])
md.dynamodb.update_item.side_effect=[CE("ConditionalCheckFailedException"), None, None, None]
r=md.handler(EV,None); assert r["merged_into"]=="req-2"
setup(now,[item("req-1",now-300)]); md.dynamodb.update_item.side_effect=CE("ConditionalCheckFailedException")
assert not md.handler(EV,None)["merged"]

# ---- everyone who joined is told; one failed send does not stop the others ----
sent=[]
nr.dynamodb.get_item.return_value={"Item":{"reporter_chat_id":{"N":"1"},"reporter_chat_ids":{"NS":["2","1"]}}}
telegram.send_message=lambda c,t,b=None: sent.append((c,t))
nr.handler({"notice":"ASSIGNED","request_id":"q","chat_id":1,"volunteer_name":"रवि"},None)
assert [c for c,_ in sent]==[1,2]
sent.clear()
def flaky(c,t,b=None):
    if c==1: raise telegram.TelegramError("blocked")
    sent.append((c,t))
telegram.send_message=flaky
nr.handler({"notice":"UNFULFILLED","request_id":"q","chat_id":1},None); assert [c for c,_ in sent]==[2]
def dead(c,t,b=None): raise telegram.TelegramError("down")
telegram.send_message=dead
try: nr.handler({"notice":"UNFULFILLED","request_id":"q","chat_id":1},None); assert False
except telegram.TelegramError: pass     # nobody told -> workflow retries
audio=[]; telegram.send_audio=lambda c,a,f,caption="",title="": audio.append(c)
nr.polly.synthesize_speech.return_value={"AudioStream":io.BytesIO(b"X")}
nr.handler({"notice":"DELIVERED","request_id":"q","chat_id":1,"volunteer_name":"रवि"},None)
assert audio==[1,2] and nr.polly.synthesize_speech.call_count==1      # one voice, sent to both
sent.clear(); telegram.send_message=lambda c,t,b=None: sent.append((c,t))
nr.handler({"notice":"MERGED","request_id":"q","chat_id":9,"primary_status":"ASSIGNED"},None); assert sent==[(9,messages.MERGED_WHILE_ASSIGNED)]
nr.handler({"notice":"MERGED","request_id":"q","chat_id":9,"primary_status":"SEARCHING"},None); assert sent[-1]==(9,messages.MERGED_WHILE_SEARCHING)

# ---- coordinator: told when nobody is found; reporter told only if the alert arrived ----
nr.dynamodb.get_item.return_value={"Item":{"reporter_chat_id":{"N":"1"},"area":{"S":"सेक्टर 62"},"people_count":{"N":"1"}}}
os.environ["COORDINATOR_CHAT_ID"]="42"; sent.clear()
nr.handler({"notice":"UNFULFILLED","request_id":"q","chat_id":1},None)
assert sent[0][0]==42 and "सेक्टर 62" in sent[0][1] and sent[1]==(1,messages.NO_VOLUNTEER+messages.COORDINATOR_TOLD)
def no_coordinator(c,t,b=None):
    if c==42: raise telegram.TelegramError("blocked")
    sent.append((c,t))
telegram.send_message=no_coordinator; sent.clear()
nr.handler({"notice":"UNFULFILLED","request_id":"q","chat_id":1},None); assert sent==[(1,messages.NO_VOLUNTEER)]
del os.environ["COORDINATOR_CHAT_ID"]

# ---- dashboard ----
telegram._parameter_cache["dk"]=("KEY",time.time()+1e6)
def call(key): return da.handler({"headers":({"x-dashboard-key":key} if key is not None else {})},None)
assert call(None)["statusCode"]==401 and call("nope")["statusCode"]==401
da.dynamodb.scan.side_effect=[
 {"Items":[{"request_id":{"S":"req-1"},"status":{"S":"ASSIGNED"},"area":{"S":"सेक्टर 15"},"created_at":{"N":"5"},"reporter_chat_id":{"N":"777"},"task_token":{"S":"SECRET"},
            "volunteer_name":{"S":"रवि कुमार"},"people_count":{"N":"2"},"merged_reports":{"N":"1"},"transcripts":{"L":[{"S":"private words"}]}},
           {"request_id":{"S":"req-2"},"status":{"S":"MERGED"},"created_at":{"N":"9"}}]},
 {"Items":[{"area_key":{"S":"सेक्टर15"},"area":{"S":"सेक्टर 15"},"blankets":{"N":"3"},"chat_id":{"N":"555"},"name":{"S":"रवि"}},
           {"area_key":{"S":"सेक्टर15"},"area":{"S":"सेक्टर 15"},"blankets":{"N":"2"},"chat_id":{"N":"556"},"name":{"S":"सीमा"}}]}]
r=call("KEY"); assert r["statusCode"]==200; raw=r["body"]; body=json.loads(raw)
assert body["summary"]["assigned"]==1 and body["summary"]["merged"]==1 and [x["id"] for x in body["requests"]]==["req-2","req-1"]
assert body["areas"][0]=={"area":"सेक्टर 15","volunteers":2,"blankets":5,"requests":1,"open":1,"delivered":0}
assert [v["name"] for v in body["volunteers"]]==["रवि","सीमा"] and body["totals"]["blankets"]==5
assert body["requests"][1]["volunteer"]=="रवि" and body["requests"][1]["extra_reports"]==1
for secret in ("777","SECRET","private words","555","556","कुमार"): assert secret not in raw, secret    # nothing private leaves the API
# missing key setup -> honest 500, not an open door
telegram._parameter_cache.clear(); telegram._ssm.get_parameter.side_effect=RuntimeError("ParameterNotFound")
assert call("KEY")["statusCode"]==500
print("PHASE 5 CHECKS OK")
