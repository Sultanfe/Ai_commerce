# Implementation decisions

- Keep the existing Django 6.1.3 application and SQLite database; pin direct runtime and deployment dependencies in `requirements.txt`.
- Load `.env` opportunistically with `python-dotenv`; missing values use local-only development defaults so a clean checkout can start without credentials.
- Default AI provider is `mock`; OpenAI, Gemini, and Anthropic are supported when explicitly configured. Real provider selection without a corresponding key falls back to the mock provider and emits a warning without logging credentials or customer content.
- `generate_text(system, user)` returns response text as a string; `generate_json(system, user)` returns a validated JSON object (a Python dict). Feature-specific offline mock handlers are registered and activated explicitly by each feature.
- Treat stock as authoritative in the database, and create orders through one transaction-guarded service path for both web checkout and seller-entered orders.
- AI output and inbound customer text are untrusted. AI-generated content is editable and is never sent or turned into an order without an explicit seller action.
- Extracted quantities default to one and are capped at 20; if a requested quantity exceeds database stock, the draft is reduced to available stock and the discrepancy is surfaced for seller review. Invalid or other-seller products remain unmatched and cannot be submitted.
- Chat-order phones must normalize to a Bangladesh mobile number (`01[3-9]` plus eight digits); missing or invalid details stay editable and must be corrected by the seller before confirmation.
- Facebook drafts store the chosen language and editable final text; the requested tone is only a generation control and is not part of the persisted post record. Draft output is never published.
- Reply-suggestion limits use database-backed per-seller usage rows (counting attempts in the preceding hour) so the 20-per-hour cap is not tied to one application worker's in-memory cache.
- Use Meta's documented webhook verification query parameters, `X-Hub-Signature-256` HMAC-SHA256 validation, and WhatsApp Cloud API incoming text-message payload shape. Do not enable outbound WhatsApp sending by default.
- Route verified inbound WhatsApp messages to the seller named by `DEMO_SELLER_USERNAME`; reject missing/invalid signatures and fail explicitly if that seller is not configured. Limit webhook bodies to 1 MiB and stored message/reply text to 4,000 characters.
- Simulator messages use the same seller-owned `InboundMessage` inbox and order-review path without contacting Meta. Outbound WhatsApp delivery is intentionally not implemented; disabled-mode replies are stored locally, and enabling the flag fails closed with HTTP 501 rather than implying delivery.
- Seller dashboard "today's revenue" is the net seller settlement on today's non-cancelled, paid orders; "pending payments" is the outstanding seller settlement amount for pending/review payments, excluding cancelled orders; low-stock stats count active products at three units or fewer.
- `seed_demo` is development-only (`DEBUG=True`), idempotently refreshes eight named products and six simulator messages, and resets the configured demo seller to a clearly fake password so the printed credentials are reproducible.
- Demo users, passwords, products, inbox messages, and extraction evaluation samples are synthetic development fixtures, not production credentials or real seller data.
