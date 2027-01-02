# Flare

Voice-first environmental incident reporting for communities. A caller dials a US local number, describes what they observed to a Twilio ConversationRelay voice agent, confirms a read-back summary, and the report is stored as `PENDING_REVIEW` for a human reviewer. Flare never presents a report as verified and never merges reports automatically.

## Architecture

```text
Caller → Twilio Voice → ConversationRelay (STT/TTS + turn handling)
       → FastAPI WebSocket (/twilio/relay)
       → Agent (OpenAI-compatible LLM + validated tools, or deterministic local fallback)
       → PostgreSQL + PostGIS (incidents, call sessions, relations, review audit)
       → Reviewer API + React/TypeScript reviewer UI (/review)
```

| Layer | Choice |
|---|---|
| Backend | Python 3.12+, FastAPI, SQLAlchemy 2, Alembic, psycopg3, GeoAlchemy2 |
| Data | PostgreSQL 16 + PostGIS 3.4 |
| Agent | `OpenAICompatibleAgent` when `LLM_API_KEY` is set; `HeuristicAgent` otherwise |
| Related incidents | Deterministic local lexical embeddings (`hashed-words-v1`, 384-d) + PostGIS proximity |
| Reviewer UI | React 19 + TypeScript + Vite, plain CSS + Tailwind utilities (served from FastAPI at `/review`) |
| Reviewer voice assist (optional) | ElevenLabs Siren TTS + Scribe STT, plus Groq/deterministic summaries and Q&A over the selected report |

## Repository layout

```text
backend/
  app/
    agent/          # prompts, tools, heuristic + OpenAI-compatible agents
    api/            # auth and reviewer endpoints
    voice/          # Twilio Voice webhook + ConversationRelay WebSocket
    alembic/        # migrations (initial schema)
    config.py       # env settings
    db.py           # engine/session
    models.py       # ORM models
    schemas.py      # Pydantic schemas and status mappings
    security.py     # Twilio signature, bearer tokens, caller hashing
    services.py     # sessions, incidents, review, relations
    intelligence.py # embeddings and related-incident scoring
    reviewer_assist.py # read-only summary/correlate + grounded Q&A for reviewers
    voice/elevenlabs.py # server-side Scribe token + cached Siren TTS (optional)
    main.py         # app wiring + CSP + /review static mount
  tests/            # tools, heuristic, security, API, relay flow, voice assist
  Dockerfile
frontend/           # reviewer UI (login, queue, detail, review actions)
  src/components/elevenlabs-ui/ # vendored ElevenLabs UI components (MIT)
  src/VoiceAssist.tsx # optional voice assistant panel (lazy-loaded)
  public/elevenlabs-worklets/ # self-hosted Scribe audio worklet (strict CSP)
scripts/            # local ConversationRelay call simulator
.github/workflows/  # CI: backend lint + tests, frontend build
docker-compose.yml
```

## Quickstart (local dev)

Prerequisites: `uv`, Node 24+, PostgreSQL 16 + PostGIS (or Podman/Docker).

```bash
# 1. Database
podman run -d --name flare-db \
  -e POSTGRES_USER=flare -e POSTGRES_PASSWORD=flare_dev -e POSTGRES_DB=flare \
  -p 127.0.0.1:55432:5432 docker.io/postgis/postgis:16-3.4

# 2. Environment
cp .env.example .env    # adjust values as needed

# 3. Backend
cd backend
uv sync
uv run alembic -c alembic.ini upgrade head
uv run uvicorn app.main:app --reload --port 8000

# 4. Frontend (separate terminal)
cd frontend
npm install
npm run dev             # http://localhost:5173/review/ (proxies /api to :8000)
```

Without `LLM_API_KEY`, the deterministic `HeuristicAgent` runs the same validated tools and asks one question at a time. For the production-style single-server setup, `npm run build` outputs `frontend/dist`, which `backend/app/main.py` mounts at `/review`.

### Try a call without Twilio

With the backend running and `TWILIO_VALIDATE_SIGNATURE=false` (default when no auth token is set):

```bash
uv run --project backend python scripts/simulate_call.py
# or interactive:
uv run --project backend python scripts/simulate_call.py --interactive
```

The script plays a caller through the ConversationRelay protocol (`setup`, `prompt`, `interrupt`).

### Reviewer UI

Open `http://127.0.0.1:8000/review/` (after `npm run build`) or `http://localhost:5173/review/` in dev. Sign in with `REVIEWER_EMAIL` / `REVIEWER_PASSWORD`. Pending reports show the caller's transcript, extracted fields, missing information, candidate related reports, and actions: **Verify**, **Needs info**, **Reject** with a note.

Each report detail also has a read-only **Voice assist** panel. It can summarize the report, check related reports, answer a typed or spoken question grounded in the report, and read answers aloud with the ElevenLabs Siren voice. Summaries and typed questions use the configured LLM (Groq by default) with deterministic fallbacks; correlations are deterministic. Reviewers can dictate into the note field and insert an answer into the note. Spoken Siren audio is cached in-process by voice, model and exact answer text (64-entry LRU), so replaying the same answer skips the ElevenLabs call. The assistant never changes a report's status; the reviewer still presses **Verify**, **Needs info**, or **Reject**. When `ELEVENLABS_API_KEY` is empty, the panel shows an explicit disabled notice, microphone/play controls stay disabled, and text actions still work (with Groq summaries/questions if `LLM_API_KEY` is set).

## Environment

All variables are documented in `.env.example`. Key ones:

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | PostgreSQL DSN (`postgresql+psycopg://…`) |
| `PUBLIC_BASE_URL` | Public HTTPS origin Twilio calls; used for TwiML WebSocket URL and signature checks |
| `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_PHONE_NUMBER` | Twilio credentials |
| `TWILIO_VALIDATE_SIGNATURE` | Verify `X-Twilio-Signature` on the voice webhook and relay socket |
| `TWILIO_TTS_PROVIDER`, `TWILIO_TTS_VOICE` | ConversationRelay TTS voice; defaults to ElevenLabs Siren on v4 (`eXpIbVcVbLo8ZJQDlDnl-v4`) |
| `WELCOME_GREETING` | Optional override for the static greeting played when a call connects |
| `ELEVENLABS_API_KEY` | Optional reviewer voice assistant key (Siren TTS + Scribe STT); empty disables voice controls with a clear notice |
| `ELEVENLABS_VOICE_ID`, `ELEVENLABS_TTS_MODEL`, `ELEVENLABS_STT_MODEL` | Optional voice/model overrides; default Siren `eXpIbVcVbLo8ZJQDlDnl`, `eleven_flash_v2_5`, `scribe_v2_realtime` |
| `LLM_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL`, `LLM_TIMEOUT_SECONDS`, `LLM_MODE` | OpenAI-compatible inference for the call agent and reviewer summaries/questions; empty uses deterministic call/summary fallbacks and disables AI Q&A |
| `REVIEWER_EMAIL`, `REVIEWER_PASSWORD`, `REVIEWER_TOKEN_SECRET`, `REVIEWER_TOKEN_TTL_SECONDS` | Single-reviewer auth |
| `CALLER_HASH_SECRET` | Separate HMAC key for caller phone hashes (never reuse the token secret) |
| `DATA_RETENTION_DAYS` | Retention window for `scripts/purge_old_data.py` (default 90) |
| `RELATED_SIMILARITY_THRESHOLD`, `RELATED_NEARBY_KM` | Relation suggestion thresholds |

## Twilio setup

1. Expose the API over HTTPS with WebSocket support (e.g. a tunnel in development) and set `PUBLIC_BASE_URL` to that origin.
2. In Twilio Console, point the phone number's **A call comes in** webhook to `https://<host>/twilio/voice` (HTTP POST).
3. Fill `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_PHONE_NUMBER`.
4. Call the number. `<ConversationRelay>` is configured with `interruptible="any"`, `welcomeGreeting`, `applicationReconnect="true"`, domain `hints`, and the ElevenLabs Siren voice (`ttsProvider="ElevenLabs"`, `voice="eXpIbVcVbLo8ZJQDlDnl-v4"`). Set `TWILIO_TTS_VOICE` to change voices.

The voice webhook validates the Twilio signature, returns TwiML, and the relay socket handles `setup`, `prompt`, `interrupt` and close events. Interrupted assistant turns are cancelled and any already-spoken partial text is stored with `interrupted: true`. Retries reuse the proposal idempotency key, so a caller can never create duplicate incidents from the same confirmed summary.

## Costs & free tiers

Pricing below is for the **US** and was checked on January 2, 2027. Providers change prices and free-tier limits; verify the linked pages and your provider consoles before buying credits.

| Component | Published price | Free tier | Notes |
|---|---|---|---|
| Twilio US local number | **$1.15 / month** | First month free after upgrading; trial numbers are shared and cannot be kept | Toll-free is $2.15/month. No SMS/10DLC registration is needed for this project |
| Twilio inbound US local voice | **$0.0085 / minute** | 75 trial voice minutes; 75 post-upgrade voice minutes | Outbound US local is $0.0140/min. Trial accounts cannot use `<ConversationRelay>` |
| Twilio ConversationRelay | **$0.07 / minute** plus the voice leg | 30 post-upgrade ConversationRelay units | Twilio handles real-time STT/TTS in the call. If your Console also meters premium TTS characters, Twilio lists Generative TTS at $0.0130/100 characters |
| ElevenLabs reviewer TTS (Siren, `eleven_flash_v2_5`) | **$0.04 / 1,000 characters** | Free API plan includes 20,000 Turbo-class characters/month (10,000 v4/v3 characters) | Used only by the reviewer Voice assist panel (`ELEVENLABS_API_KEY`). The Twilio call uses Twilio's ElevenLabs integration, not this key. Free cannot access Voice Library voices through the API and has no commercial license; if Siren is not free-eligible, budget **Starter $6/month** (often $1 first month) |
| ElevenLabs Scribe realtime STT (reviewer dictation) | **$0.22 / hour** | 2.5 hours realtime/month on Free | Billed per second with no minimum |
| Groq `openai/gpt-oss-20b` | **$0.17 / 1M input tokens**, **$0.36 / 1M output tokens** | Free limits: **10 RPM, 100 requests/day, 8K TPM, 200K tokens/day** | No monthly fee on Developer plan; paid limits are higher. If no key or a call fails, Flare falls back to deterministic summaries/call logic |
| Public HTTPS/WSS + Postgres (demo) | Free tunnel + local Postgres = **$0** | Cloudflare Tunnel/ngrok free tier; managed Postgres free tiers exist | Hosted reviewer access may need a free-tier PaaS or a small VPS (~$5–$7/month; provider-dependent) |

### Example hackathon spend

Assumes inbound US local calls of **2 minutes** each and paid rates after any free units:

- **One 2-minute call:** $0.017 voice leg + $0.14 ConversationRelay = **$0.16** (plus the $1.15/month number, free the first month after upgrade).
- **30 two-minute calls (60 minutes):** $0.51 voice + $4.20 ConversationRelay = **$4.71**, plus $1.15 number = **$5.86** (first-month number discount: **$4.71**).
- **Reviewer voice sample (50 answers × ~400 characters):** 20,000 characters × $0.04/1k = **$0.80** TTS; 20 minutes of Scribe realtime = **$0.07**. Both fit inside the Free plan quotas if Siren is free-eligible.
- **Groq sample (60 calls × 10 turns × ~2,000 input + 200 output tokens):** ~1.2M input + 0.12M output ≈ **$0.25** paid; the Free plan's 100 requests/day cap is easy to hit while rehearsing, so use deterministic fallback or the Developer plan for a busy demo day.
- **Practical budget:** **$0–$5** if Twilio's first-month/free units, ElevenLabs Free and Groq Free cover the demo; **~$6–$12** if you pay for an ElevenLabs Starter month and modest overages. Keep a card on file for Twilio; the trial cannot run ConversationRelay.
- **Hackathon promo code:** Twilio Voice AI Hackathon entrants can request one **$25 Twilio promo code** (request by January 22, 2027, 12:00 pm PT; code expires January 25, 2027, 5:00 pm PT). It applies only to Twilio services and requires an active account in good standing; credits are subject to Twilio Credit Terms and availability. It covers the demo estimate above with headroom, but request early and do not rely on it arriving before testing.

Sources: [Twilio US voice pricing](https://www.twilio.com/en-us/voice/pricing/us), [Twilio trial allocations](https://www.twilio.com/docs/usage/trials), [Twilio trial TwiML restrictions](https://www.twilio.com/docs/usage/trials/try-out-voice), [ConversationRelay pricing](https://www.twilio.com/en-us/products/conversational-ai/pricing), [ElevenLabs API pricing](https://elevenlabs.io/pricing/api), [Groq rate limits](https://console.groq.com/docs/rate-limits), [Groq model pricing](https://console.groq.com/docs/models), [hackathon promo code rules](https://twilio.devpost.com/rules).

## API

| Method | Path | Auth | Purpose |
|---|---|---|---|
| `GET` | `/health` | none | Liveness check |
| `POST` | `/twilio/voice` | Twilio signature | TwiML `<ConversationRelay>` |
| `WS` | `/twilio/relay` | Twilio signature (when enabled) | ConversationRelay protocol |
| `POST` | `/api/auth/login` | none | Reviewer login → bearer token (rate-limited) |
| `POST` | `/api/auth/logout` | reviewer | Revoke the current bearer token |
| `GET` | `/api/incidents` | reviewer | List reports, optional `?status=` |
| `POST` | `/api/incidents` | reviewer | Create a report directly |
| `GET` | `/api/incidents/{id}` | reviewer | Detail incl. transcript and review history |
| `DELETE` | `/api/incidents/{id}` | reviewer | Delete a report and its review trail |
| `PATCH` | `/api/incidents/{id}/review` | reviewer | `verified` / `rejected` / `needs_information` + note |
| `GET` | `/api/incidents/{id}/related` | reviewer | Ranked candidate related reports |
| `POST` | `/api/incidents/{id}/assist` | reviewer | Read-only `summary` / `correlate` / `question` about one report (rate-limited) |
| `GET` | `/api/voice/status` | reviewer | Whether the optional voice assistant is configured (no secrets) |
| `POST` | `/api/voice/scribe-token` | reviewer | Short-lived single-use Scribe realtime token (503 when unconfigured, rate-limited) |
| `POST` | `/api/voice/speak` | reviewer | Siren TTS audio for a short answer, cached in-process by voice/model/text (503 when unconfigured, rate-limited) |

## Guardrails

- The model never touches SQL; it can only call the validated toolset (`get_incident_categories`, `validate_location`, `propose_report`, `save_pending_incident`, `find_related_incidents`, `get_submission_reference`).
- `save_pending_incident` requires `confirmed=true` **and** a deterministic affirmative caller reply to the read-back summary; it reports conflicting persistence failures as **not saved**.
- Incident tools are scoped to the report created by the current call, and related reports returned to voice contain only reference/category/status/similarity — never another caller's description or location.
- Every LLM turn receives an authoritative session-state snapshot (collected fields, pending `proposal_id`, saved reference) and interrupted assistant turns are labelled as heard-only, so barge-in or reconnect never loses collected context.
- Caller phone numbers are stored only as a keyed hash using a dedicated `CALLER_HASH_SECRET`; transcripts stay behind reviewer auth.
- Every report starts `PENDING_REVIEW`. Review decisions are recorded with reviewer identity, note and timestamp.
- Related reports are suggestions only; relations never merge records or claim causation.
- The reviewer voice assistant is read-only: it has no tool or endpoint that verifies, rejects, merges or deletes reports. Summaries and questions use the configured LLM only from a bounded snapshot of the selected report, with instructions ignored as data; summaries fall back to deterministic text when no LLM key is set or the call fails. Correlations are deterministic. Spoken/inserted text lands in the reviewer's note for the reviewer to accept or edit.

## Security

- **Production fail-closed:** with `APP_ENV=production`, the server refuses to start unless `REVIEWER_EMAIL`, `REVIEWER_PASSWORD`, `REVIEWER_TOKEN_SECRET` and `CALLER_HASH_SECRET` (32+ random characters, not the dev defaults), `TWILIO_AUTH_TOKEN`, and an `https://` `PUBLIC_BASE_URL` are configured. Twilio signature validation is always on in production.
- **Webhook and relay:** bodies are capped before parsing; Twilio signatures are verified before any processing; the relay requires a per-call, expiring HMAC token embedded in the TwiML WebSocket URL and rejects `setup` call IDs that don't match it.
- **Abuse limits:** login has per-IP/per-email failure lockout and attempt limits; voice webhook and relay handshakes are rate-limited; relay turns have count and length caps; transcripts are bounded; `LLM_TIMEOUT_SECONDS` defaults to 10s.
- **Reviewer session:** bearer tokens default to 2h and are revocable via `POST /api/auth/logout`; `/docs` and `/openapi.json` are only served in development; responses include CSP, HSTS (over HTTPS), `X-Frame-Options`, `nosniff`, `Referrer-Policy` and `Permissions-Policy` headers.
- **Reviewer voice assistant:** the ElevenLabs key stays server-side; the browser only receives the enabled flag and short-lived Scribe tokens. Voice endpoints require reviewer auth, are per-reviewer rate-limited, and return `503` when unconfigured. CSP keeps `script-src` strict by loading the vendored Scribe worklet as a self-hosted file, allows microphone only for the same origin (`Permissions-Policy microphone=(self)`), and only adds `api.elevenlabs.io` to `connect-src` when a key is configured.
- **Privacy:** caller numbers are hashed with a separate key; reviewer delete endpoint and `scripts/purge_old_data.py` support retention cleanup (default 90 days). Errors are logged without secrets or passwords. Transcripts are sent to the configured LLM provider (Groq by default), audio/TTS is handled by Twilio, and the optional reviewer voice assistant sends report text and spoken audio to ElevenLabs (and summaries/questions to Groq); document this in any public deployment notice.
- **CI/Docker:** dependency audits run in CI, GitHub Actions and base images are pinned by commit/image digest, and the container runs as a non-root user.

Note: the rate limiter and token revocation list are in-process, so run a single API worker (the default in `entrypoint.sh`) or move them to shared storage before horizontally scaling.

## Tests & CI

```bash
cd backend
uv run ruff check .
TEST_DATABASE_URL=postgresql+psycopg://flare:flare_dev@127.0.0.1:55432/flare_test uv run pytest -q

cd ../frontend
npm run build
```

CI (`.github/workflows/ci.yml`) runs on every pull request to `main`: backend lint + full test suite against a PostGIS service container, and frontend typecheck + production build. Feature work goes through pull requests using `.github/pull_request_template.md`.

## Docker / Compose

```bash
cp .env.example .env
docker compose up --build      # or: podman-compose up --build
```

The image builds the reviewer UI, runs Alembic on start, then serves the API and `/review`.

## Known shortcuts

- **Embeddings**: uses a deterministic local lexical hash embedding instead of a MiniLM model; set `embedding_model` accordingly. Related reports remain suggestions only.
- **Geocoding**: `validate_location` records the caller's wording and leaves coordinates `NULL` rather than inventing them.
- **Reviewer auth**: one reviewer account with a signed bearer token is sufficient for the hackathon; no user table or password reset. The default dev token secret is rejected in production.
- **Rate limits**: stored in process memory (single worker); restart clears counters.
- **Styling**: plain CSS for the base UI plus utilities-only Tailwind (no preflight) required by the vendored ElevenLabs UI components, so the existing visual language is preserved.
- **Voice assistant**: optional and gated by `ELEVENLABS_API_KEY`; works without it for deterministic summaries/correlations and (when `LLM_API_KEY` is set) Groq summaries and typed questions, but live microphone/TTS need the key. TTS audio is cached in-process by voice, model and exact answer text (64-entry LRU, cleared on restart); it is not persisted to disk. The assistant is single-reviewer, per-process rate-limited, and does not persist conversation history beyond appended note text.

## Attribution

The Docker/compose layout, frontend structure and Apache-2.0 license text were adapted from the author's EcoWatch project. See `LICENSE`. Reviewer voice controls vendor MIT-licensed components and hooks from ElevenLabs UI (`frontend/src/components/elevenlabs-ui/`, attribution comments retained).
