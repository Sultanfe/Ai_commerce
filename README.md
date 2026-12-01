# Forma — AI assistant for independent sellers

Forma helps home-based sellers in Bangladesh manage product inquiries from Facebook and WhatsApp. It turns Bangla, Banglish, or English customer messages into editable order drafts while keeping the seller in control.

## Human-in-the-loop by design

- AI drafts; the seller reviews, edits, and confirms.
- AI never creates an order or sends a customer reply on its own.
- Product prices and stock are read from the database, never trusted from customer text or AI output.
- Orders are created only after seller confirmation; checkout and order creation re-check and decrement stock transactionally.
- Generated Facebook posts and reply suggestions are drafts. No post or reply is automatically published or sent.

Seller order transitions are constrained: pending → confirmed → shipped → delivered (payment must be collected first); delivered → returned restores stock once. Pending and confirmed orders may be cancelled; returned and cancelled orders are terminal. Payment may be marked collected while an order is pending, confirmed, or shipped.

## Features

- Seller and buyer accounts, product listings, stock-aware cart and checkout, order tracking, and seller payouts.
- Seller order management with filtered orders, validated status transitions, payment collection, returns, and demo-only simulated courier tracking.
- Offline mock AI by default; optional OpenAI, Gemini, or Anthropic generation.
- Banglish order extraction with a seller-editable review and confirmation step.
- Deterministic live-comment parsing by seller product code, with editable review before creating each order.
- Editable Facebook post drafts and safe reply suggestions.
- Bengali/English language switcher and translated seller/order workflows.
- WhatsApp webhook verification and signed text-message ingestion, seller inbox, and local simulator.
- Demo data seeding and a synthetic extraction evaluation set.

## Architecture

```mermaid
flowchart LR
    Customer[Customer message] -->|WhatsApp webhook or simulator| Inbox[Seller inbound inbox]
    Inbox --> Extract[AI extraction draft]
    Catalog[(Seller product catalog)] --> Extract
    Extract --> Review[Seller reviews and edits]
    Review -->|Explicit confirmation| Orders[(Order service and database)]
    Orders --> Stock[(Authoritative stock and prices)]
    Seller[Seller] --> Live[Live comments parser]
    Live --> Review
    Seller --> Drafts[Post and reply drafts]
    Drafts -->|Seller edits and acts| Customer
    AI[Mock / Gemini / Anthropic] --> Extract
    AI --> Drafts
```

## Setup

Requirements: Python 3.14 (Django 6.1.3), Git, and Windows PowerShell for the commands below.

```powershell
py -3.14 -m venv env
.\env\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
python manage.py migrate
python manage.py runserver
```

The app starts without an API key or Meta account. `.env.example` contains safe placeholders; replace `SECRET_KEY` before exposing the app outside local development. Do not commit `.env`.

To load the demo seller and fixtures, run:

```powershell
python manage.py seed_demo
```

The command prints the demo username and the fake demo password `DemoOnly-Change-Me-123!`. It refreshes that configured demo account's password and fixtures on each run. In development it runs with `DEBUG=True`; in production it requires the explicit `ALLOW_DEMO_SEED=True` setting. Never use the fake password for a real account.

## Environment variables

| Variable | Purpose | Local default |
| --- | --- | --- |
| `SECRET_KEY` | Django signing key; use a random private value outside local development | Local-only placeholder |
| `DEBUG` | Django debug mode | `True` |
| `ALLOWED_HOSTS` | Comma-separated allowed host names | `localhost,127.0.0.1` |
| `AI_PROVIDER` | `mock`, `openai`, `gemini`, or `anthropic` | `mock` |
| `AI_MODEL` | Model identifier supported by the selected provider | `gpt-4o-mini` |
| `OPENAI_API_KEY` | OpenAI API key | Empty |
| `GEMINI_API_KEY` | Gemini API key | Empty |
| `ANTHROPIC_API_KEY` | Anthropic API key | Empty |
| `WHATSAPP_VERIFY_TOKEN` | Secret used for Meta webhook verification | Local demo token |
| `WHATSAPP_APP_SECRET` | Meta app secret used for webhook signature verification | Empty |
| `WHATSAPP_SEND_ENABLED` | Outbound WhatsApp sending switch; keep disabled | `False` |
| `DEMO_SELLER_USERNAME` | Seller account that receives verified WhatsApp messages | `demo-seller` |
| `ALLOW_DEMO_SEED` | Explicitly allow the demo fixture command with `DEBUG=False` | `False` |

### Mock and real AI modes

Mock is deterministic, offline, and used by the automated tests. If a real provider is selected without its API key, the app logs a warning and uses the mock provider. To use OpenAI, set `AI_PROVIDER=openai`, an account-supported model identifier, and `OPENAI_API_KEY` in `.env`, then restart the app. For example:

```dotenv
AI_PROVIDER=openai
AI_MODEL=gpt-4o-mini
OPENAI_API_KEY=your-private-key
```

Gemini and Anthropic are also available by configuring their provider, model identifier, and API key. Keep real keys in `.env` or the deployment environment, never in `.env.example`, source control, tests, or logs. Real AI calls send the prompt and relevant customer text to the provider you selected.

Run a provider check with:

```powershell
python manage.py ai_smoke_test
```

## WhatsApp and simulator

The `/webhooks/whatsapp/` endpoint implements Meta's verification handshake, verifies `X-Hub-Signature-256`, and stores incoming text messages for the active seller named by `DEMO_SELLER_USERNAME`. Configure the matching callback URL, verify token, and app secret in your Meta app to use live inbound messages. Meta production access and business approval may be required.

No Meta account is needed for local development: use **Simulator** from the seller dashboard to add fake WhatsApp/Facebook messages to the same seller inbox and order-extraction flow.

Replies are recorded locally while `WHATSAPP_SEND_ENABLED=False`. Outbound WhatsApp Cloud API delivery is not implemented; setting the flag to `True` fails closed with HTTP 501 for WhatsApp messages rather than claiming that a reply was sent.

## Demo walkthrough

1. Run `python manage.py seed_demo` and sign in with the printed development credentials.
2. Open **Chat inbox** and select **Extract order** on one of the six synthetic Banglish messages.
3. Review the customer details and products; correct any mismatches and click **Confirm and create order**.
4. Open **Simulator** to add a fake message, or add/edit a product and generate a Facebook post draft.
5. Switch between English and বাংলা with the POST language controls. Confirmed orders use database prices and decrement stock.
6. For live selling, set a unique live code on each product, paste one comment per line into **Live selling hub**, review the parsed rows, and explicitly confirm.

Evaluate the offline extractor against the included sample set:

```powershell
python manage.py evaluate_extraction
```

The evaluation samples are synthetic and are not a substitute for real seller messages.

Run the app tests and check migrations with:

```powershell
python manage.py makemigrations --check
python manage.py test
```

If gettext tools are unavailable in another environment, compile Bengali translations with:

```powershell
python manage.py compilemessages -l bn
```

## Deployment notes

- Set `DEBUG=False`, a private random `SECRET_KEY`, and production `ALLOWED_HOSTS`; keep credentials in the deployment environment, not source control.
- Configure a production database and HTTPS before accepting real customer data. SQLite is the local default.
- WhiteNoise middleware and compressed static storage are configured. Collect static assets and run Gunicorn on a supported deployment platform:

  ```powershell
  python manage.py collectstatic --noinput
  gunicorn project.wsgi:application
  ```

- Run `seed_demo` in production only for an explicitly enabled demo service. Review Django's deployment checklist with `python manage.py check --deploy`.

### Render free-tier demo deployment

The free-tier filesystem is ephemeral. This demo deployment deliberately runs migrations and refreshes the demo fixtures on each start; SQLite data and uploaded media are not durable and may be reset after a restart or redeploy. Eight small placeholder images are committed under `demo_assets/`; `seed_demo` copies them into media storage whenever they are missing.

Use these Render commands:

```sh
# Build command
python -m pip install -r requirements.txt && python manage.py collectstatic --noinput

# Start command (demo deployment only)
python manage.py migrate && python manage.py seed_demo && gunicorn project.wsgi:application --bind 0.0.0.0:$PORT
```

Set these web-service environment variables in Render:

```dotenv
SECRET_KEY=<private-random-value>
DEBUG=False
ALLOWED_HOSTS=<your-service>.onrender.com
AI_PROVIDER=mock
DEMO_SELLER_USERNAME=forma-demo
ALLOW_DEMO_SEED=True
WHATSAPP_SEND_ENABLED=False
```

`WHATSAPP_VERIFY_TOKEN` and `WHATSAPP_APP_SECRET` are needed only to configure a real inbound webhook; OpenAI/Gemini/Anthropic keys are optional when using mock AI. `ALLOW_DEMO_SEED=True` enables a known fake demo login and should be used only for a public demo with synthetic data. Do not enable it for a private production store. For durable commerce, use a managed database and object storage for product uploads.

## Known limitations

- Live WhatsApp inbound requires Meta configuration and any applicable production approval. Facebook inbound is currently available through the simulator, not a live webhook.
- Outbound WhatsApp sending is intentionally not implemented; replies are saved locally while sending is off.
- Live comments, tracking IDs, and courier booking in the live hub/order page are simulated/local only; no live-stream, courier, or tracking API is connected.
- AI output is always a draft and requires seller review. Mock behavior is for offline development, not a substitute for provider evaluation.
- The extraction evaluation corpus is synthetic, in part Banglish, and does not represent every seller's vocabulary or regional dialect.
- The webhook routes incoming messages to one configured seller (`DEMO_SELLER_USERNAME`); this is not a multi-tenant Meta account-routing system.
- Render free-tier SQLite and media storage are ephemeral; the documented start command recreates demo records and placeholder image files, not persistent customer data.
