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


def zip_dashboard(api_url: str) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        # The API address is not a secret; the key is never written into the page.
        page = DASHBOARD_FILE.read_text(encoding="utf-8").replace("__API_URL__", api_url)
        archive.writestr("index.html", page)
    return buffer.getvalue()


def main() -> None:
    amplify = boto3.client("amplify", region_name=REGION)
    app = find_or_create_app(amplify)
    outputs = boto3.client("cloudformation", region_name=REGION).describe_stacks(StackName=STACK_NAME)["Stacks"][0]["Outputs"]
    api_url = next(o["OutputValue"] for o in outputs if o["OutputKey"] == "DashboardApiUrl")

    deployment = amplify.create_deployment(appId=app["appId"], branchName=BRANCH)
    upload = urllib.request.Request(deployment["zipUploadUrl"], data=zip_dashboard(api_url), method="PUT")
    with urllib.request.urlopen(upload, timeout=60):
        pass
    amplify.start_deployment(appId=app["appId"], branchName=BRANCH, jobId=deployment["jobId"])

    site = f"https://{BRANCH}.{app['defaultDomain']}"
    print(f"Dashboard site: {site}")
    print("Open it, click Admin login and enter your dashboard key.")


if __name__ == "__main__":
    main()
