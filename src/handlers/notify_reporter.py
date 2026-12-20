"""Workflow step: tell the reporter(s) how the request ended.

Reports of the same place are merged into one request (see merge_duplicates), so the outcome goes
to every reporter who joined it.
"""
import logging
import os

import boto3

from common import location, messages, telegram, tracking

logger = logging.getLogger()
logger.setLevel(logging.INFO)

dynamodb = boto3.client("dynamodb")
polly = boto3.client("polly")


def handler(event, context):
    notice = event["notice"]
    request_id = event["request_id"]

    if notice == "MERGED":  # only the reporter whose report was merged
        text = messages.MERGED_WHILE_ASSIGNED if event["primary_status"] == "ASSIGNED" else messages.MERGED_WHILE_SEARCHING
        telegram.send_message(event["chat_id"], text)
    elif notice == "ASSIGNED":
        _tell_everyone(request_id, event["chat_id"], messages.reporter_assigned(event["volunteer_name"]))
    elif notice == "UNFULFILLED":
        _set_status(request_id, "UNFULFILLED", only_if="SEARCHING")  # never overwrite an accepted request
        # Say that the coordinator knows only if the alert really reached them.
        told = _alert_coordinator(request_id)
        _tell_everyone(request_id, event["chat_id"], messages.NO_VOLUNTEER + (messages.COORDINATOR_TOLD if told else ""))
    elif notice == "DELIVERED":
        _send_delivery_voice(request_id, event["chat_id"], event["volunteer_name"])
        try:  # a failed question must not make the step repeat and resend the voice message
            _for_each_reporter(request_id, event["chat_id"], lambda reporter: tracking.ask_reporter(reporter, request_id))
        except Exception:
            logger.exception("Could not ask for confirmation of %s", request_id)
    elif notice == "DELIVERY_UNCONFIRMED":
        logger.warning("Request %s: delivery not confirmed (%s)", request_id, event.get("error"))
        _set_status(request_id, "DELIVERY_UNCONFIRMED", only_if="ASSIGNED")
        _tell_everyone(request_id, event["chat_id"], messages.DELIVERY_UNCONFIRMED)
    else:
        raise ValueError(f"Unknown notice: {notice}")


def _alert_coordinator(request_id: str) -> bool:
    """Pass an unmatched report to a person, so it is not simply lost. True if it was delivered."""
    coordinator = os.environ.get("COORDINATOR_CHAT_ID", "")
    if not coordinator:
        return False
    try:
        request = dynamodb.get_item(
            TableName=os.environ["REQUESTS_TABLE"], Key={"request_id": {"S": request_id}}, ConsistentRead=True
        ).get("Item", {})
        telegram.send_message(
            int(coordinator),
            messages.coordinator_alert(
                request.get("area", {}).get("S"),
                request.get("landmark", {}).get("S"),
                request.get("people_count", {}).get("N"),
                request.get("urgency", {}).get("S"),
            ),
        )
    except Exception:
        logger.exception("Could not alert the coordinator about %s", request_id)
        return False
    location.send_pin(int(coordinator), request)
    return True


def _send_delivery_voice(request_id: str, chat_id: int, volunteer_name: str) -> None:
    """Polly reads the thank-you in Hindi and we send it as an MP3. If that fails, send the same words as text."""
    text = messages.delivered_text(volunteer_name)
    try:
        speech = polly.synthesize_speech(
            Text=text,
            OutputFormat="mp3",
            VoiceId=os.environ.get("POLLY_VOICE_ID", "Kajal"),
            Engine="neural",
            LanguageCode="hi-IN",
        )
        audio = speech["AudioStream"].read()
    except Exception:
        logger.exception("Polly failed; sending text instead")
        _tell_everyone(request_id, chat_id, text + "\n" + messages.VOICE_UNAVAILABLE)
        return

    _for_each_reporter(
        request_id, chat_id,
        lambda reporter: telegram.send_audio(reporter, audio, "garmahat.mp3", caption=text, title="गर्महाट"),
    )


def _tell_everyone(request_id: str, fallback_chat_id: int, text: str) -> None:
    _for_each_reporter(request_id, fallback_chat_id, lambda reporter: telegram.send_message(reporter, text))


def _for_each_reporter(request_id: str, fallback_chat_id: int, send) -> None:
    """Send to every reporter of this request. One failure must not stop the others."""
    reporters = _reporters(request_id, fallback_chat_id)
    failures = []
    for reporter in reporters:
        try:
            send(reporter)
        except Exception as error:
            logger.exception("Could not reach reporter %s", reporter)
            failures.append(error)
    if len(failures) == len(reporters):  # nobody was told: let the workflow retry
        raise failures[-1]


def _reporters(request_id: str, fallback_chat_id: int) -> list:
    item = dynamodb.get_item(
        TableName=os.environ["REQUESTS_TABLE"],
        Key={"request_id": {"S": request_id}},
        ProjectionExpression="reporter_chat_id, reporter_chat_ids",
    ).get("Item", {})
    chat_ids = {int(value) for value in item.get("reporter_chat_ids", {}).get("NS", [])}
    chat_ids.add(int(item.get("reporter_chat_id", {}).get("N", fallback_chat_id)))
    return sorted(chat_ids)


def _set_status(request_id: str, status: str, only_if: str) -> None:
    dynamodb.update_item(
        TableName=os.environ["REQUESTS_TABLE"],
        Key={"request_id": {"S": request_id}},
        UpdateExpression="SET #status = :status",
        ConditionExpression="#status = :expected",
        ExpressionAttributeNames={"#status": "status"},
        ExpressionAttributeValues={":status": {"S": status}, ":expected": {"S": only_if}},
    )
