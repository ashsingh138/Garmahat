# Garmahat (गर्महाट)

**Someone sees a person sleeping in the cold but does not know whom to tell. Garmahat tells the right volunteer.**

A passer-by sends a **Hindi voice note** to a Telegram bot. Garmahat understands it, finds a volunteer in that area who has blankets, asks them with **Accept / Decline** buttons, moves to the next volunteer if needed, and tells the reporter with a **Hindi voice message** when the blankets are delivered. If nobody can come, it says so honestly and alerts a coordinator.

No app to install and no form to fill: reporters and volunteers only need Telegram.

- **Live site:** <https://main.d3fr759hf87dgd.amplifyapp.com> (the home page is public; the admin panel needs a key)
- **Built for:** Winter Hacks (AWS / WeMakeDevs), 17–20 December 2026. All code in this repository was written during the event.
- **Team:** The Invincibles (Ashutosh Singh, Anu Kumari)

---

## Contents

[Features](#features) · [User journey](#user-journey) · [Architecture](#architecture) · [AWS services](#aws-services) · [AI in the product](#ai-in-the-product) · [Data model](#data-model) · [Security, privacy and reliability](#security-privacy-and-reliability) · [Deployment](#deployment) · [Try it](#try-it) · [Testing](#testing) · [Known limits](#known-limits) · [Roadmap](#roadmap)

---

## Features

### For the reporter
- Report by **Hindi voice note** (up to 2 minutes).
- A Hindi summary of what was understood: area, landmark, number of people, urgency.
- If the area is unclear, the bot **asks instead of guessing** (answer by voice or text, at most 2 questions).
- Optional **location sharing**, so the volunteer gets a map pin.
- Updates when a volunteer is coming and when the blankets are delivered (**Hindi voice message**).
- A **Yes / No confirmation** that the blankets actually arrived.

### For the volunteer
- Register with one message: `/volunteer name, area, blankets`.
- Add stock later with `/add N`.
- Receive one offer at a time with **Accept / Decline** buttons.
- After accepting: the reported spot as a map pin and a **Delivered** button.
- Optionally share a **live location** while on the way.

### For the coordinator
- A Telegram **alert when no volunteer is found**, or when a reporter says the blankets did not arrive.
- A web **admin panel**, refreshed every 10 seconds, in Hindi or English, with dark and light themes:
  - totals: volunteers, blankets in stock, people helped and waiting, average delivery time;
  - requests by stage: open, assigned, delivered, unfulfilled, merged, failed;
  - coverage and demand per area, including areas with requests but no volunteer;
  - volunteers with their stock, active tasks and deliveries;
  - map links for ongoing requests, the volunteer's latest position and the distance to the spot;
  - a delivery check: confirmed, claimed, or needs checking.

### Matching and handoff
- Volunteers in the same area with enough blankets, **most blankets first**.
- A decline or no answer within the offer timeout moves to the next volunteer.
- **Duplicate reports** of the same area and landmark within 6 hours are joined into one request.
- Area names match across spellings: "सेक्टर 62", "सेक्टर ६२", "सेक्टर बासठ" and "सेक्टर सिक्सटी टू".

---

## User journey

| Who | What they do | What they get |
|---|---|---|
| Reporter | Sends a voice note, optionally a location | "Received", a summary, then "a volunteer is coming" |
| Volunteer | Taps **स्वीकार करें** (accept) or **मना करें** (decline) | On accept, blankets are reserved and the spot is sent |
| Volunteer | Taps **कंबल पहुँचा दिया** (delivered) | Delivery is recorded |
| Reporter | Listens to the voice message and taps Yes or No | Their answer is recorded |
| Coordinator | Watches the panel and Telegram alerts | Sees what needs a human |

---

## Architecture

```mermaid
flowchart LR
  R["Reporter<br/>(Telegram)"] <-->|"voice note, location, replies"| TG["Telegram"]
  V["Volunteer<br/>(Telegram)"] <-->|"offers, buttons, live location"| TG
  TG -->|"webhook + secret header"| APIGW["API Gateway<br/>(HTTP API)"]
  APIGW --> WH["Webhook Lambda<br/>verify, dedupe, route"]
  WH -->|"StartExecution"| SFN["Step Functions<br/>request workflow"]
  WH -->|"accept / delivered<br/>+ SendTaskSuccess"| SFN
  WH <--> DDB[("DynamoDB<br/>requests, volunteers,<br/>offers, seen updates")]
  SFN --> L["Workflow Lambdas"]
  L <--> DDB
  L --> S3[("S3<br/>voice notes, transcripts")]
  SFN -->|"start / get job"| TR["Amazon Transcribe<br/>hi-IN"]
  TR --> S3
  L -->|"Converse API"| BR["Amazon Bedrock<br/>Nova Lite"]
  L -->|"SynthesizeSpeech"| PO["Amazon Polly<br/>Hindi voice"]
  L -->|"messages"| TG
  SSM["SSM Parameter Store<br/>token, secrets, key"] -.-> WH
  SSM -.-> L
  AMP["AWS Amplify<br/>home page + admin panel"] -->|"GET /dashboard + key"| APIGW
  APIGW --> DASH["Dashboard Lambda<br/>read only"]
  DASH --> DDB
```

### Request workflow (Step Functions)

```mermaid
flowchart TD
  A["Voice note"] --> B["Save audio to S3"]
  B --> C["Transcribe hi-IN (poll, max 3 min)"]
  C --> D["Extract details (Bedrock)"]
  T["Typed answer"] --> D
  D --> E{"Area clear?"}
  E -->|"no, fewer than 2 questions asked"| F["Ask the reporter"]
  E -->|"no, asked twice"| G["Tell the reporter honestly, stop"]
  E -->|"yes"| H["Save details, reply in Hindi"]
  H --> I{"Open request for the same<br/>area and landmark?"}
  I -->|"yes"| J["Merge and tell the reporter"]
  I -->|"no"| K["Find volunteers: same area, enough blankets"]
  K --> L{"Any candidate?"}
  L -->|"no"| M["Tell the reporter (112),<br/>alert the coordinator"]
  L -->|"yes"| N["Ask one volunteer (waitForTaskToken)"]
  N -->|"decline / timeout / unreachable"| O{"More candidates?"}
  O -->|"yes"| N
  O -->|"no"| M
  N -->|"accept (DynamoDB transaction)"| P["Tell reporters a volunteer is coming"]
  P --> Q["Wait for Delivered (waitForTaskToken)"]
  Q -->|"tapped"| R["Polly voice message, ask to confirm"]
  Q -->|"timeout"| S["Tell reporters: delivery not confirmed"]
```

Definition: [statemachine/garmahat.asl.json](statemachine/garmahat.asl.json).

---

## AWS services

| Service | How it is used |
|---|---|
| **API Gateway (HTTP API)** | `POST /webhook` for Telegram and `GET /dashboard` for the panel, with throttling |
| **AWS Lambda** (Python 3.12, arm64) | 12 functions, each with its own IAM policy |
| **AWS Step Functions** | The request workflow; `waitForTaskToken` pauses it until a volunteer answers or delivers |
| **Amazon S3** | Voice notes and transcripts: private, encrypted, deleted after 7 days |
| **Amazon Transcribe** | Hindi (`hi-IN`) speech to text from Telegram's OGG/Opus audio |
| **Amazon Bedrock** | Extracts structured details from the transcript (Amazon Nova Lite) |
| **Amazon Polly** | Hindi neural voice (Kajal) for the delivery message |
| **Amazon DynamoDB** | On-demand tables with conditional writes, transactions, indexes and TTL |
| **AWS Systems Manager Parameter Store** | Bot token, webhook secret and dashboard key as SecureStrings |
| **AWS Amplify Hosting** | The home page and admin panel |
| **AWS SAM / CloudFormation, IAM, CloudWatch Logs** | Infrastructure as code, permissions, logs |

---

## AI in the product

| Service | Role |
|---|---|
| **Amazon Transcribe** | Converts the Hindi voice note to text |
| **Amazon Bedrock** (`apac.amazon.nova-lite-v1:0`) | Returns area, landmark, people count and urgency as JSON |
| **Amazon Polly** | Speaks the Hindi delivery message |

The model output is checked before use: anything not stated must be `null`, and the words that name the area must appear in the transcript, otherwise the bot asks the reporter. The transcript is treated as untrusted input. The model is a stack parameter (`BedrockModelId`). Prompt: [src/handlers/extract_details.py](src/handlers/extract_details.py).

---

## Data model

| Table | Key | Indexes and expiry | Holds |
|---|---|---|---|
| Requests | `request_id` | `awaiting-index`, `merge-index`, `reporter-index` | Status, details, reporter, assigned volunteer, location, confirmation |
| Volunteers | `chat_id` | `area-index` | Name, area, blanket stock, position while on a task |
| Offers | `offer_id` | TTL | One question to one volunteer, with its Step Functions task token |
| Seen updates | `update_id` | TTL, 24 hours | Telegram updates already handled |

---

## Security, privacy and reliability

| Area | Implementation |
|---|---|
| Secrets | Kept in SSM Parameter Store; none in the code or repository. Errors never contain the bot token |
| Webhook | Secret header compared in constant time; repeated updates ignored; a failed update is retried |
| Least privilege | Each Lambda has its own policy listing only the calls it needs ([template.yaml](template.yaml)) |
| No double assignment | **Accept is one DynamoDB transaction**: offer open, request unassigned, enough blankets. Stock never goes below zero |
| Buttons | Carry only a short id; the task token stays in DynamoDB. Only the person who was asked can answer |
| Dashboard | Read only, protected by a key. No chat ids, tokens or transcripts; volunteer first names only |
| Location | Optional. A volunteer receives the spot only after accepting. The volunteer's position is deleted on delivery |
| Photos | None. Only voice notes, text and optional location. Audio and transcripts expire after 7 days |
| Honest failures | Errors are logged and the user is told. If Polly fails, the message is sent as text and says so |

---

## Repository layout

```
template.yaml                 SAM template: all AWS resources and permissions
statemachine/                 Step Functions definition
src/handlers/                 One file per Lambda
src/common/                   Telegram helper, Hindi messages, volunteers, offers, areas, location, tracking
scripts/set_webhook.py        Registers the Telegram webhook (reads secrets from SSM)
scripts/deploy_dashboard.py   Uploads the dashboard to Amplify Hosting
dashboard/index.html          Home page and admin panel
tests/                        Automated checks with mocked AWS clients
```

---

## Deployment

**You need:** an AWS account with Bedrock model access in `ap-south-1`, the AWS CLI, the SAM CLI, Python 3.12+ with `boto3`, and a Telegram bot from @BotFather. Commands are for PowerShell.

**1. Log in** (the profile name is your choice)
```powershell
aws login --profile garmahat2
$env:AWS_PROFILE = "garmahat2"
aws sts get-caller-identity
```

**2. Store the secrets.** Paste the bot token with a right-click.
```powershell
$token = Read-Host "Paste bot token"
aws ssm put-parameter --region ap-south-1 --name /garmahat/telegram_bot_token --type SecureString --value $token
$secret = python -c "import secrets; print(secrets.token_urlsafe(32))"
aws ssm put-parameter --region ap-south-1 --name /garmahat/telegram_webhook_secret --type SecureString --value $secret
$key = python -c "import secrets; print(secrets.token_urlsafe(24))"
aws ssm put-parameter --region ap-south-1 --name /garmahat/dashboard_key --type SecureString --value $key
```

**3. Build and deploy**
```powershell
sam build
sam deploy --stack-name garmahat --region ap-south-1 --resolve-s3 --capabilities CAPABILITY_IAM
```

Add `--parameter-overrides Name=value` to change a setting:

| Parameter | Default | Meaning |
|---|---|---|
| `BedrockModelId` | `apac.amazon.nova-lite-v1:0` | Bedrock model or inference profile |
| `OfferTimeoutSeconds` | `60` | Time a volunteer has to answer an offer |
| `DeliveryTimeoutSeconds` | `21600` | Time to confirm a delivery (6 hours) |
| `CoordinatorChatId` | empty | Telegram chat that receives alerts; get the ID with `/myid` |
| `PollyVoiceId` | `Kajal` | Polly neural voice |
| `BotTokenParam`, `WebhookSecretParam`, `DashboardKeyParam` | `/garmahat/...` | Names of the SSM parameters |

**4. Register the webhook** with the `WebhookUrl` from the stack outputs
```powershell
python scripts/set_webhook.py "https://<api-id>.execute-api.ap-south-1.amazonaws.com/webhook"
```

**5. Publish the dashboard**
```powershell
python scripts/deploy_dashboard.py
```
Open the printed address, click **Admin login** and enter your dashboard key. The script writes the API address into the page; the key is never stored in it.

---

## Try it

Use three Telegram accounts and sample data.

1. **Register:** `/volunteer रवि, सेक्टर 62, 5` from one account and `/volunteer सीमा, सेक्टर 62, 10` from another.
2. **Report:** from the third account, send a voice note: "सेक्टर बासठ में मंदिर के पास दो बुज़ुर्ग ठंड में सो रहे हैं।" Then share a location from the phone app.
3. **Handoff:** सीमा is asked first (more blankets). Decline, and रवि is asked.
4. **Accept:** रवि receives the pin; the reporter is told that help is coming.
5. **Track:** share a live location as रवि and open the admin panel.
6. **Deliver:** tap the delivery button. The reporter hears the voice message and confirms.
7. **Unclear area:** send "यहाँ कोई ठंड में सो रहा है।" The bot asks which area.
8. **Duplicate:** repeat a report while the first is open. It joins the existing request.
9. **No volunteer:** report "सेक्टर नब्बे". The reporter is told honestly and the coordinator is alerted.

### Bot commands

| Command | Meaning |
|---|---|
| `/start` | Welcome message |
| `/volunteer name, area, blankets` | Register or update yourself as a volunteer |
| `/add N` | Add blankets to your stock |
| `/myid` | Show your chat ID, used to set the coordinator |

---

## Testing

Automated checks run with mocked AWS clients, so no account is needed:

```powershell
foreach ($p in 2,3,4,5) { python tests/check_phase$p.py . }
python tests/check_location.py .
python tests/check_tracking.py .
```

They cover the webhook secret and repeated updates, the area quote guard, clarification limits, volunteer matching, the Accept and Delivered transactions, the Polly fallback, merging rules, location and tracking, dashboard privacy, and the structure of the state machine.

**Tested end to end on AWS and Telegram:** voice note to Transcribe to Bedrock, volunteer registration, Accept and Delivered, the Polly voice reply, stock updates, location pin, the coordinator alert when no volunteer exists, and the volunteer's distance on the admin panel.

**Covered by automated checks, not yet tested on the live deployment:** duplicate merging and the question asked when the area is unclear.

---

## Known limits

- **Telegram only**, private chats, Hindi conversation.
- **Area matching is by name.** The same place in Hindi and in English letters will not match, and number words above 99 are not converted. Location is used for directions and checks, not for matching.
- **Location** can be shared only from the Telegram phone app. A live location is started by the volunteer.
- **One Telegram account is one volunteer;** registering again replaces the record.
- **Stock** is reserved on accept and is not returned if the delivery never happens.
- **Delivery checks** (reporter confirmation and distance) are signals, not proof.
- **Merging:** two reports saved at nearly the same instant can both survive.
- **Late delivery:** a Delivered tap after the timeout is refused.
- **Retention:** request and volunteer records stay in DynamoDB until deleted.
- **Dashboard** uses one shared key; it is not a full user login system.

---

## Roadmap

- Volunteer verification through NGOs
- On / off duty and a "can't go" button
- Individual coordinator logins and data retention rules
- Matching by distance
- WhatsApp and more languages
