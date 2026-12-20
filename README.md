# Garmahat (गर्महाट)

**Someone sees a person sleeping in the cold but does not know whom to tell. Garmahat tells the right volunteer.**

A reporter sends a **Hindi voice note** to a Telegram bot. Garmahat understands it, finds a volunteer in that area who has blankets, asks them with **Accept / Decline** buttons, asks the next volunteer if there is no answer, and tells the reporter with a **Hindi voice message** when the blankets are delivered. If nobody can come, it says so honestly.

Built for **Winter Hacks (AWS), 17–20 December 2026**. Built by **Team The Invincibles** (Ashutosh Singh, Anu Kumari). All code in this repository was written during the event.

---

## How it works (user's view)

| Who | What they do | What they get |
|---|---|---|
| Reporter | Sends a Hindi voice note: where, and a nearby landmark | "Received", then a summary of what was understood, then "a volunteer is coming" |
| Reporter (area unclear) | Answers a question by text or voice | The bot never guesses the area: it asks, up to 2 times, then says it cannot help |
| Volunteer | `/volunteer रवि, सेक्टर 15, 5` (name, area, blankets) | A saved record. They can send it again to update it |
| Volunteer | Taps **स्वीकार करें / मना करें** on an offer | Blankets are reserved for them on accept |
| Volunteer | Taps **कंबल पहुँचा दिया** | The reporter gets a Hindi voice message (MP3) |
| Anyone with the key | Opens the web dashboard | Admin panel: ongoing work, coverage and demand per area, volunteers and their stock, deliveries, all requests |

Offers are sent one volunteer at a time (most blankets first). No answer within the timeout (60 seconds in the demo) counts as a decline.

---

## Architecture

```mermaid
flowchart LR
  R["Reporter<br/>(Telegram)"] -->|"Hindi voice note"| TG["Telegram"]
  V["Volunteer<br/>(Telegram)"] <-->|"Accept / Delivered buttons"| TG
  TG -->|"webhook + secret header"| APIGW["API Gateway<br/>(HTTP API)"]
  APIGW --> WH["Webhook Lambda<br/>verify, dedupe, route"]
  WH -->|"StartExecution"| SFN["Step Functions<br/>request workflow"]
  WH -->|"button tap: DynamoDB transaction<br/>+ SendTaskSuccess"| SFN
  WH <--> DDB[("DynamoDB<br/>requests, volunteers,<br/>offers, seen updates")]
  SFN --> L["Workflow Lambdas"]
  L <--> DDB
  L --> S3[("S3<br/>voice notes, transcripts")]
  SFN -->|"start / get job"| TR["Amazon Transcribe<br/>hi-IN"]
  TR --> S3
  L -->|"Converse API"| BR["Amazon Bedrock<br/>area, landmark, count, urgency"]
  L -->|"SynthesizeSpeech"| PO["Amazon Polly<br/>Hindi voice"]
  L -->|"messages"| TG
  SSM["SSM Parameter Store<br/>bot token, secrets"] -.-> WH
  SSM -.-> L
  AMP["AWS Amplify<br/>dashboard page"] -->|"GET /dashboard + key"| APIGW
  APIGW --> DASH["Dashboard Lambda<br/>read only"]
  DASH --> DDB
```

### The request workflow (Step Functions)

```mermaid
flowchart TD
  A["Voice note or typed answer"] --> B["SaveAudio -> S3"]
  B --> C["Transcribe hi-IN (poll, max 3 min)"]
  C --> D["ExtractDetails (Bedrock)"]
  A -->|"typed answer"| D
  D --> E{"Area clear?"}
  E -->|"no, fewer than 2 questions asked"| F["Ask the reporter, wait for the next message"]
  E -->|"no, asked twice"| G["Tell the reporter honestly, stop"]
  E -->|"yes"| H["Save details, reply in Hindi"]
  H --> I{"Open request for the same<br/>area and landmark?"}
  I -->|"yes"| J["Merge into the older request, tell the reporter"]
  I -->|"no"| K["Find volunteers: same area, enough blankets"]
  K --> L{"Any candidate?"}
  L -->|"no"| M["Tell the reporter: nobody could come (112)"]
  L -->|"yes"| N["Ask one volunteer (waitForTaskToken, timeout)"]
  N -->|"decline / timeout / unreachable"| O{"More candidates?"}
  O -->|"yes"| N
  O -->|"no"| M
  N -->|"accept (DynamoDB transaction)"| P["Tell reporters: a volunteer is coming"]
  P --> Q["Wait for Delivered (waitForTaskToken)"]
  Q -->|"tapped"| R["Polly Hindi MP3 to every reporter"]
  Q -->|"timeout"| S["Tell reporters: delivery not confirmed"]
```

The definition is in [statemachine/garmahat.asl.json](statemachine/garmahat.asl.json).

---

## AWS services used

| Service | Used for |
|---|---|
| **API Gateway (HTTP API)** | Telegram webhook (`POST /webhook`) and the dashboard data (`GET /dashboard`) |
| **AWS Lambda** (Python 3.12, arm64) | 12 functions, each with its own least-privilege IAM role |
| **AWS Step Functions** | The request workflow, with `waitForTaskToken` for offers and for delivery |
| **Amazon S3** | Voice notes and transcripts (private, encrypted, deleted after 7 days) |
| **Amazon Transcribe** | Hindi (`hi-IN`) speech to text from Telegram's OGG/Opus audio |
| **Amazon Bedrock** | Turns the transcript into JSON: area, landmark, people count, urgency (model ID is a stack parameter) |
| **Amazon Polly** | Hindi voice (Kajal, neural) for the delivery message, sent as MP3 |
| **Amazon DynamoDB** | Requests, volunteers, offers (task tokens), seen Telegram updates; conditional writes and transactions |
| **AWS Systems Manager Parameter Store** | Bot token, webhook secret and dashboard key (SecureString). Nothing secret is in the code or the repo |
| **AWS Amplify Hosting** | The static dashboard page |
| **AWS SAM / CloudFormation, IAM, CloudWatch Logs** | Infrastructure as code, permissions, logs |

---

## AI in the product

| Service | Role |
|---|---|
| **Amazon Transcribe** | Converts the Hindi voice note to text |
| **Amazon Bedrock** | Extracts area, landmark, people count and urgency. Deployed with Amazon Nova Lite (`apac.amazon.nova-lite-v1:0`); the model is set by `BedrockModelId` |
| **Amazon Polly** | Speaks the Hindi delivery message |

The model output is checked before it is used: anything not stated must be `null`, and the words that name the area must appear in the transcript. Otherwise the bot asks the reporter. The transcript is treated as untrusted input. The prompt is in [src/handlers/extract_details.py](src/handlers/extract_details.py).

---

## Design principles

| Principle | Implementation |
|---|---|
| Never guess the area | Prompt rule, quote check in code, then a question to the reporter. After 2 unanswered questions the bot gives up and says so |
| Only one volunteer gets a request, stock never below zero | **Accept is one DynamoDB transaction** with three conditions: the offer is open and not expired, the request is unassigned, `blankets >= needed`. All or nothing |
| Token in the button | Only a short 8-character id goes into the button. The Step Functions task token stays in DynamoDB |
| Telegram webhook security | Secret header checked in constant time. Repeated `update_id`s are ignored. A failed update is forgotten so Telegram can retry it |
| Secrets | Bot token, webhook secret and dashboard key live in SSM Parameter Store. Errors never contain the token |
| Least privilege | Each Lambda has its own policy listing only the calls it needs ([template.yaml](template.yaml)) |
| No fake success | Every failure is logged and the user is told. If Polly fails, the same words are sent as text and the message says so. If a delivery is never confirmed, the reporter is told that |
| Location | Optional: the reporter taps a button to share it. A volunteer receives it only after accepting; the admin panel shows a map link only while the request is open |
| No faces or photos | Only voice notes, text and an optional location are handled. Voice notes expire from S3 after 7 days. The demo uses sample data |

---

## Repository layout

```
template.yaml              SAM template: all AWS resources and permissions
statemachine/              Step Functions definition
src/handlers/              One file per Lambda
src/common/                Telegram helper, Hindi messages, volunteers, offer actions, area matching
scripts/set_webhook.py     Register the Telegram webhook (reads secrets from SSM)
scripts/deploy_dashboard.py  Upload the dashboard to Amplify Hosting
dashboard/index.html       Static dashboard page
```

---

## Deploy it yourself

You need: an AWS account with Bedrock access in `ap-south-1`, the AWS CLI, the SAM CLI, Python 3.12+ with `boto3`, and a Telegram bot from @BotFather. Commands are for PowerShell.

1. **Log in** and check the account:
   ```powershell
   aws login --profile garmahat
   $env:AWS_PROFILE = "garmahat"
   aws sts get-caller-identity
   ```
2. **Store the secrets.** Paste the bot token with a right-click, not Ctrl+V:
   ```powershell
   $token = Read-Host "Paste bot token"
   aws ssm put-parameter --region ap-south-1 --name /garmahat/telegram_bot_token --type SecureString --value $token
   $secret = python -c "import secrets; print(secrets.token_urlsafe(32))"
   aws ssm put-parameter --region ap-south-1 --name /garmahat/telegram_webhook_secret --type SecureString --value $secret
   $key = python -c "import secrets; print(secrets.token_urlsafe(24))"
   aws ssm put-parameter --region ap-south-1 --name /garmahat/dashboard_key --type SecureString --value $key
   ```
3. **Deploy:**
   ```powershell
   sam build
   sam deploy --guided
   ```
   Parameters:

   | Parameter | Default | Meaning |
   |---|---|---|
   | `BedrockModelId` | `anthropic.claude-haiku-4-5-20251001-v1:0` | Model or inference profile ID. In India you may need the profile ID, for example `in.anthropic.claude-haiku-4-5-20251001-v1:0` |
   | `ExtractionMode` | `bedrock` | `demo` returns fixed sample details and tells the reporter so. For testing only |
   | `OfferTimeoutSeconds` | `60` | Time a volunteer has to answer an offer |
   | `DeliveryTimeoutSeconds` | `21600` | Time to confirm a delivery (6 hours). Use `300` for a quick demo |
   | `PollyVoiceId` | `Kajal` | Polly neural voice |
   | `BotTokenParam`, `WebhookSecretParam`, `DashboardKeyParam` | `/garmahat/...` | Names of the SSM parameters |

4. **Register the webhook** with the `WebhookUrl` from the stack outputs:
   ```powershell
   python scripts/set_webhook.py "https://xxxx.execute-api.ap-south-1.amazonaws.com/webhook"
   ```
5. **Deploy the dashboard:**
   ```powershell
   python scripts/deploy_dashboard.py
   ```
   Open the printed address. It shows a home page about the project; click **Admin login** and enter your dashboard key. The script writes the API address into the page, and the key is never stored in it.

---

## Try it

Use three Telegram accounts and sample data.

1. **Register volunteers:** `/volunteer रवि, सेक्टर 15, 5` from one account and `/volunteer सीमा, सेक्टर 15, 3` from another.
2. **Report:** from the third account, send a Hindi voice note: "सेक्टर 15 में मेट्रो स्टेशन के पास दो बुज़ुर्ग ठंड में सो रहे हैं।"
3. **Handoff:** the volunteer with the most blankets is asked first. Decline, or let the offer time out, and the next volunteer is asked.
4. **Accept:** the reporter is told that a volunteer is coming, and the dashboard shows the updated stock.
5. **Deliver:** tap the delivery button. The reporter receives a Hindi voice message and is asked to confirm.
6. **Unclear area:** send "यहाँ कोई ठंड में सो रहा है।" and the bot asks which area.
7. **Duplicate report:** report the same area and landmark while the first request is open. It is joined to that request.
8. **No volunteer:** report an area with no registered volunteer. The reporter is told honestly and given 112.

---

## Known limits

- **Bedrock access:** extraction depends on Bedrock being enabled for the AWS account. While it is not, the system can run in `demo` mode, which uses fixed sample details and says so to the reporter. It does not analyse the voice note.
- **Area names:** matching works on normalised text ("सेक्टर 15" = "सेक्टर १५" = "सेक्टर पंद्रह" = "सेक्टर फिफ्टीन"; numbers above 99 are not converted). The same place written in Hindi and in English letters will not match. Use consistent names when registering volunteers.
- **Location:** sharing works from the Telegram phone app, after the voice note. It helps the volunteer find the place; matching still uses the area name.
- **Delivery checks:** the volunteer may share a live location (optional, deleted on delivery); the distance to the reported place is noted; the reporter is asked whether the blankets arrived, and a "no" alerts the coordinator. None of these is proof on its own.
- **Coordinator:** when no volunteer is found, the report (with the location, if shared) is sent to one Telegram account set by `CoordinatorChatId` (the person sends `/myid` to the bot to get it). The reporter is told only if the alert was delivered.
- **Volunteers:** one Telegram account is one volunteer; registering again replaces the record. `/add 10` adds blankets to the stock.
- **Stock:** blankets are reserved when a volunteer accepts. They are not returned if the delivery never happens.
- **Merging:** two reports made at nearly the same instant, before either is saved, can both survive. A merged report does not raise the number of blankets already reserved.
- **Late delivery:** a Delivered tap after the delivery timeout is refused, to keep the records consistent with what the reporter was told.
- **Dashboard:** a read-only page protected by one shared key. It is meant for the demo.
- **Telegram only**, private chats only, one language (Hindi).

---

## Testing and status

**Automated checks** run with mocked AWS clients, so no account is needed. Run from the repository root:

```powershell
foreach ($p in 2,3,4,5) { python tests/check_phase$p.py . }
python tests/check_location.py .
python tests/check_tracking.py .
```

They cover: the secret header and repeated updates, the area quote guard, clarification limits, volunteer matching, the Accept transaction (one winner, stock never below zero, expired offers refused), the Delivered transaction, Polly fallback, merging rules, the privacy of the dashboard API, and that the workflow state machine has no unreachable states and never routes an assigned request to the failure state.

**Tested end to end on AWS and Telegram:** the full path from a Hindi voice note through Transcribe, Bedrock extraction (Amazon Nova Lite), Accept, Delivered and the Polly voice reply. Also `/volunteer`, the stock subtraction on accept, the honest "no volunteer" message with the coordinator alert, the location pin sent to the volunteer, and the admin panel with the volunteer's distance.

**Covered by automated checks, not yet tested on the live deployment:** duplicate merging and the question asked when the area is unclear.

---

## Commands

| Command | Meaning |
|---|---|
| `/start` | Welcome message |
| `/volunteer name, area, blankets` | Register or update yourself as a volunteer |
| `/add N` | Add blankets to your stock |
| `/myid` | Show your chat ID, used to set the coordinator |
| (voice note) | Report someone sleeping in the cold |
