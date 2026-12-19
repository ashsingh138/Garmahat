"""Upload dashboard/index.html to AWS Amplify Hosting (no Git needed).

Usage: python scripts/deploy_dashboard.py
Uses your current AWS profile and region. Prints the dashboard URL when done.
"""
import io
import urllib.request
import zipfile
from pathlib import Path

import boto3

REGION = "ap-south-1"
APP_NAME = "garmahat-dashboard"
BRANCH = "main"
STACK_NAME = "garmahat"
DASHBOARD_FILE = Path(__file__).resolve().parent.parent / "dashboard" / "index.html"


def find_or_create_app(amplify) -> dict:
    for app in amplify.list_apps()["apps"]:
        if app["name"] == APP_NAME:
            return app
    app = amplify.create_app(name=APP_NAME)["app"]
    amplify.create_branch(appId=app["appId"], branchName=BRANCH)
    return app


def zip_dashboard() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.write(DASHBOARD_FILE, "index.html")
    return buffer.getvalue()


def main() -> None:
    amplify = boto3.client("amplify", region_name=REGION)
    app = find_or_create_app(amplify)

    deployment = amplify.create_deployment(appId=app["appId"], branchName=BRANCH)
    upload = urllib.request.Request(deployment["zipUploadUrl"], data=zip_dashboard(), method="PUT")
    with urllib.request.urlopen(upload, timeout=60):
        pass
    amplify.start_deployment(appId=app["appId"], branchName=BRANCH, jobId=deployment["jobId"])

    outputs = boto3.client("cloudformation", region_name=REGION).describe_stacks(StackName=STACK_NAME)["Stacks"][0]["Outputs"]
    api_url = next(o["OutputValue"] for o in outputs if o["OutputKey"] == "DashboardApiUrl")
    site = f"https://{BRANCH}.{app['defaultDomain']}"
    print(f"Dashboard site: {site}")
    print(f"Open it once with:  {site}/?api={api_url}&key=<your dashboard key>")


if __name__ == "__main__":
    main()
