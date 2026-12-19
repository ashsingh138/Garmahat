"""Workflow step: download the voice note from Telegram and save it in S3."""
import logging
import os

import boto3

from common import telegram

logger = logging.getLogger()
logger.setLevel(logging.INFO)

s3 = boto3.client("s3")
dynamodb = boto3.client("dynamodb")


def handler(event, context):
    request_id = event["request_id"]
    # job_name is unique per voice note, so a follow-up answer never overwrites the first one.
    audio_key = f"audio/{event['job_name']}.ogg"

    audio_bytes = telegram.download_file(event["file_id"])
    s3.put_object(
        Bucket=os.environ["AUDIO_BUCKET"],
        Key=audio_key,
        Body=audio_bytes,
        ContentType="audio/ogg",
    )

    dynamodb.update_item(
        TableName=os.environ["REQUESTS_TABLE"],
        Key={"request_id": {"S": request_id}},
        UpdateExpression="SET #status = :status, audio_key = :key",
        ExpressionAttributeNames={"#status": "status"},
        ExpressionAttributeValues={":status": {"S": "AUDIO_SAVED"}, ":key": {"S": audio_key}},
    )
    logger.info("Saved %s (%d bytes)", audio_key, len(audio_bytes))
    return {**event, "audio_key": audio_key}
