# Implementation progress

| Phase | Status | Notes |
| --- | --- | --- |
| 1. Security and config | Done | `.env` configuration and examples, pinned dependencies, and admin-only masked NID display; migrations check and all 10 tests passed. |
| 2. Stock management | Done | Added stock fields and migration, stock-aware cart/checkout with transactional locking and conditional decrements, idempotent cancellation restoration, seller low-stock display, and coverage; migrations check and all 16 tests passed. |
| 3. AI service layer | Done | Added mock/Gemini/Anthropic generation, missing-key fallback, retry/timeout, JSON validation, smoke command, and offline tests; migration check, all 20 tests, and smoke test passed. |
| 4. Banglish chat order extraction | Done | Added nullable-buyer/source migration, shared atomic order service, seller-approved extraction/review flow, seller and stock validation, 31 synthetic Banglish samples with 100% mock score; migration check and all 26 tests passed. |
| 5. Facebook post generator | Done | Added product-scoped mock/real AI post drafting, language/tone controls, editable/copy/save UI, hashtag count enforcement, and graceful failure; migration check and all 28 tests passed. |
| 6. Reply suggestions | Done | Added seller-only last-10-message suggestions, DB-backed 20/hour per-seller throttling, language/stock-aware mock replies, unsafe-promise guard, and no-auto-send coverage; migration check and all 32 tests passed. |
| 7. Bangla UI | Done | Added locale middleware, POST language switching, Bengali translations for seller, product, chat-order, checkout, order, and messaging workflows, Bengali font fallbacks, and language-switch coverage; translations compiled, migration check passed, and all 33 tests passed. |
| 8. Inbound messaging and simulator | Done | Added signature-verified WhatsApp webhook verification/ingestion, seller-scoped inbound inbox, locally recorded replies, simulator, and extraction handoff; added migration 0009, compiled new Bengali strings, migration check passed, and all 41 tests passed. Outbound WhatsApp delivery intentionally remains unimplemented and fails closed if enabled. |
| 9. Demo-ready polish | Done | Added dashboard metrics, development-only `seed_demo`, deployment/demo documentation, WhiteNoise production static handling, and OpenAI provider support while keeping mock fallback offline. Migration check clean, Bengali catalog compiled, AI smoke test passed, extraction evaluation passed 31/31 (100%), and full suite passed (46 tests). |

All nine phases are complete. Each phase was committed after its migration check and test suite passed; Phase 9's final verification is recorded in `FINAL_REPORT.md`.
