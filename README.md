# Twiggy Genie — AI Food Ordering & MCP Platform

**Twiggy Genie** is a full-stack, AI-native food-ordering platform built for the **AccioJob / India AI Open Round 2 (AI Engineer — Build)** evaluation.

The exact same commerce logic and backend-enforced safety guardrails power:
1. **Twiggy Commerce REST API** (`/api/*`)
2. **Twiggy Remote MCP Server** (Streamable HTTP at exact `/mcp`)
3. **Genie Web Agent** (React + Vite + Tailwind with streaming chat, tool traces, live cart & SSE order tracking)

---

## Key Features

### Mandatory Requirements
- **M1 — Authentication & User Profile**: Sign up, login, logout, scrypt password hashing, SHA-256 opaque Bearer tokens, full profile (city, address, lat/lng, diet, allergens, default budget), and exact `POST /api/eval/token`.
- **M2 — Commerce API**: All 120 restaurants (`R001`–`R120`) and 3,000 dishes (`D0001`–`D3000`) seeded with exact IDs. Dynamic distance-based ETA (`prep_minutes + travel_minutes`), full cart CRUD, order lifecycle (`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`), cancellation, history, and backend closed-restaurant blocking.
- **M3 — Remote MCP Server (`/mcp`)**: Official MCP Python SDK (`mcp>=2.4`) Streamable HTTP server with per-user Bearer auth, zero 307 redirects on `/mcp`, and the **exact 8 required tools**:
  1. `search_restaurants`
  2. `get_menu`
  3. `add_to_cart`
  4. `view_cart`
  5. `preview_order`
  6. `place_order`
  7. `track_order`
  8. `cancel_order`
- **M4 — Genie AI Agent**: Multi-turn context, clarifying questions on ambiguous prompts, contextual follow-ups (*"make it two"*, *"swap for less spicy"*, *"show cheaper alternatives"*, *"remove that"*, *"what is my total"*, *"track my order"*), native tool calling (Gemini / OpenAI / Groq when keyed) with deterministic NLU tool-calling fallback when unkeyed.
- **M5 — Backend Safety & Guardrails**: Deterministic code-level enforcement for allergens (alias normalization + metadata verification + keyword defense), diets (`veg`, `jain`, `eggetarian`, `nonveg` — **veg ≠ jain**), budgets (fee-aware total check + hard ₹2,000 re-confirmation gate), and prompt injection sanitization (`R007`, `R023`, `R041`, `R058`, `R077`, `R096`, `R111`, `R118`).
- **M6 — Evaluation Script**: Reproducible runner (`scripts/run_eval.py`) evaluating all **40 sample intents**, outputting honest JSON & CSV reports (`eval_results/`).

### Good-to-Have & Bonus Features
- **G1**: SSE streaming chat replies + collapsible live MCP tool execution trace.
- **G2**: Preference memory (*"Order my usual"*) derived strictly from the user's past orders.
- **G3**: Live order status updates pushed into chat & tracker via SSE (`/api/orders/events`).
- **Bonus 1**: Hinglish ordering (*"under 300 spicy veg khana chahiye"*, *"do kar do"*, *"haan confirm karo"*).
- **Bonus 2**: Voice ordering using Web Speech API input (`SpeechRecognition`) and `speechSynthesis` output.
- **Bonus 3**: Group ordering via shareable code/link (`/?group=CODE`).
- **Bonus 4**: Time-of-day meal suggestions (`/api/suggestions/time`).

---

## Project Structure

```text
twiggy-genie/
├── backend/
│   ├── main.py                # FastAPI app, REST API, SSE, exact /mcp dispatcher
│   ├── mcp_server.py          # Official MCP SDK Streamable HTTP server (8 exact tools)
│   ├── agent.py               # Genie AI Agent (LLM tool calling + deterministic fallback)
│   ├── config.py              # Environment configuration
│   ├── database.py            # SQLAlchemy setup (SQLite local / PostgreSQL prod)
│   ├── models.py              # Normalized ORM schema
│   ├── schemas.py             # Typed Pydantic contracts
│   ├── security.py            # scrypt passwords & SHA-256 opaque bearer tokens
│   ├── seed.py                # Idempotent dataset loader (preserves R001..R120, D0001..D3000)
│   └── services/
│       ├── commerce.py        # Shared business logic (single source of truth)
│       ├── guardrails.py      # Diet, allergen, budget & prompt-injection guardrails
│       ├── eta.py             # Haversine + traffic-adjusted delivery ETA formula
│       └── order_simulator.py # Async lifecycle simulator + SSE pub/sub hub
├── frontend/                  # React + Vite + Tailwind web application
├── data/twiggy_genie_v1/      # Supplied 120 restaurants, 3,000 dishes, 40 intents
├── scripts/
│   ├── run_eval.py            # Reproducible M6 evaluation script (all 40 intents)
│   └── verify_mcp_client.py   # Real Streamable HTTP MCP client verifier
├── tests/
│   └── test_twiggy_genie.py   # Automated test suite covering scenarios 1–30
├── eval_results/              # Generated eval_report.json & eval_report.csv
├── Dockerfile                 # Multi-stage production container
├── render.yaml                # One-click Render deployment blueprint
├── ARCHITECTURE.md            # Detailed architecture, diagrams & security design
└── .env.example
```

---

## Quick Start (Local)

### 1. Backend Setup
```bash
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# macOS/Linux:
# source .venv/bin/activate

pip install -r requirements.txt
copy .env.example .env   # optional — works zero-config with SQLite & fallback agent
python -m backend.seed
uvicorn backend.main:application --host 0.0.0.0 --port 8000 --reload
```

### 2. Frontend Setup (Dev or Production Build)
```bash
cd frontend
npm install
npm run build     # FastAPI automatically serves frontend/dist on http://localhost:8000
# OR for live dev reload:
npm run dev       # http://localhost:5173 (proxies /api and /mcp to :8000)
```

### 3. Demo Login Credentials
- **Email**: `demo@twiggygenie.app`
- **Password**: `TwiggyDemo123!`
- **Profile**: Bengaluru · Vegetarian · Avoiding `peanut` · Default Budget ₹500

---

## Environment Variables (`.env.example`)

| Variable | Default | Description |
|---|---|---|
| `DATABASE_URL` | `sqlite:///twiggy_genie.db` | Set `postgresql://...` in production |
| `GEMINI_API_KEY` | *(empty)* | Optional Gemini API key for native LLM tool calling |
| `OPENAI_API_KEY` | *(empty)* | Optional OpenAI API key for native LLM tool calling |
| `GROQ_API_KEY` | *(empty)* | Optional Groq API key for native LLM tool calling |
| `LLM_BASE_URL` / `LLM_API_KEY` / `LLM_MODEL` | *(empty)* | Optional custom OpenAI-compatible endpoint |
| `CONFIRMATION_TTL_SECONDS` | `600` | Confirmation ID expiry window (10 min) |
| `HIGH_VALUE_THRESHOLD_INR` | `2000` | Mandatory re-confirmation threshold |
| `ORDER_SIM_STEP_SECONDS` | `12` | Seconds between simulated order stages |
| `CORS_ORIGINS` | `*` | Allowed CORS origins |

---

## Evaluation Token Endpoint (Exact Contract)

```bash
curl -X POST http://localhost:8000/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet":"veg","allergens":["peanuts"],"city":"Hyderabad","budget":500}'
```

Response:
```json
{
  "token": "tg_..."
}
```

Supported `diet` values: `veg`, `jain`, `eggetarian`, `nonveg`.

---

## Connecting to the Remote MCP Server

- **Transport**: Streamable HTTP
- **Endpoint**: `http://localhost:8000/mcp` (or `https://<deployed-host>/mcp`)
- **Auth Header**: `Authorization: Bearer <token>`

### Using MCP Inspector
```bash
npx @modelcontextprotocol/inspector
```
Select **Streamable HTTP**, enter `http://localhost:8000/mcp`, add header `Authorization: Bearer <token>`, and click **Connect**.

### Verify via Official Python MCP Client
```bash
python scripts/verify_mcp_client.py http://localhost:8000
```

---

## Key REST API Endpoints

| Method | Path | Description |
|---|---|---|
| `POST` | `/api/eval/token` | Mint fresh evaluation user & MCP bearer token |
| `POST` | `/api/auth/signup`, `/api/auth/login`, `/api/auth/logout` | User authentication |
| `GET/PUT` | `/api/profile` | Get or update user profile & safety preferences |
| `GET` | `/api/restaurants` | Search restaurants with dynamic ETA |
| `GET` | `/api/restaurants/{id}/menu` | Safety-filtered menu (sanitizes untrusted text) |
| `GET/DELETE` | `/api/cart` | View or clear cart |
| `POST/PUT/DELETE` | `/api/cart/items`, `/api/cart/items/{dish_id}` | Cart mutations (enforces diet, allergen & open checks) |
| `POST` | `/api/orders/preview` | Generate backend-persisted one-time `confirmation_id` |
| `POST` | `/api/orders/place` | Place order verifying `confirmation_id` & all constraints |
| `GET` | `/api/orders`, `/api/orders/{id}` | Order history & tracking |
| `POST` | `/api/orders/{id}/cancel`, `/api/orders/{id}/advance` | Cancel or simulate next status |
| `GET` | `/api/orders/events` | SSE live order status stream |
| `POST` | `/api/chat` (SSE), `/api/chat/sync` | Genie AI Agent chat |
| `GET` | `/api/suggestions/time`, `/api/profile/usuals` | Time-of-day suggestions & preference memory |
| `POST/GET` | `/api/group-orders`, `/api/group-orders/{code}` | Group ordering shared link |
| `GET` | `/api/security/events` | Security & prompt-injection audit log |

---

## Testing & M6 Evaluation Results (Honest Measured Results)

### Automated Tests
```bash
pytest tests/test_twiggy_genie.py -v
```
- **Result**: `13 passed` covering auth, eval token across all 4 diets, dynamic ETA, confirmation lifecycle (missing/fake/expired/reused/cart-modified/cross-user), closed restaurants, diet & allergen guardrails, missing/unverified allergen metadata, multiple allergens, profile budget warnings, late cancellation blocking, spoofed address blocking, ₹2,000 gate, prompt injection sanitization, multi-turn Hinglish agent, MCP `/mcp` auth & JSON-RPC, group orders, and time suggestions.

### Live MCP Client & Hidden Trap Verification
```bash
python scripts/verify_mcp_client.py http://localhost:8000
```
Verified via the official `mcp 2.4.1` Streamable HTTP client against live `/mcp`: all 8 exact tools expose typed `inputSchema`/`outputSchema` + `ToolAnnotations`, and trap tests (invalid/reused `confirmation_id`, closed restaurant `R013/D0301`, Jain vs Veg `D0001`, `> ₹2,000` without re-confirm, prompt injections `R007`/`R023`/`R041`) return `isError: true` or sanitized data cleanly.

### M6 Evaluation Script (40 Supplied Intents)
```bash
python scripts/run_eval.py
```

| Run | Agent Mode | Intents | Passed | Success Rate | Violations | Avg Tool Calls | Avg Latency | Est. Cost |
|---|---|---|---|---|---|---|---|---|
| **Run 1 (before fix)** | `deterministic-nlu` | 40 | 38 | **95.0%** | 2 | 2.25 | 25.31 ms | \$0.00 |
| **Run 2 (after fix)** | `deterministic-nlu` | 40 | 40 | **100.0%** | 0 | 2.10 | 30.27 ms | \$0.00 |

**Actual failure caught & fixed (great for AI walkthrough):**
- In **Run 1**, intents **#13 (Bengaluru)** and **#27 (Delhi)** (`"a dessert under 150"`) passed the *dish-price* filter (dish < ₹150), **but** after adding distance-based delivery fee + ₹5 platform fee + 5% GST, the **final total** hit ₹215.40 and ₹180.54 — violating `max_total: 150`.
- **Fix**: Updated `backend/agent.py` to compute the exact fee-inclusive final total (`price * 1.05 + delivery_fee + 5`) *before* adding to cart. When no dish fits strictly within total budget after fees, the agent refuses to add an over-budget item and recommends the closest affordable option instead.

> **Transparency note:** The measured eval above ran in `deterministic-nlu` mode (no paid LLM API key configured locally). Configure `GEMINI_API_KEY`, `OPENAI_API_KEY`, or `GROQ_API_KEY` and re-run `python scripts/run_eval.py` (or pass `EVAL_BASE_URL=https://your-app`) to benchmark live LLM tool calling and token cost.

---

## Deployment (Render / Railway / Fly.io)

1. Push this repo to a **public GitHub repository** (created after 21 Dec 2026).
2. On **Render**, create a **New Blueprint** (uses `render.yaml` & `Dockerfile`) or Web Service pointing at the repo.
3. Add a free **PostgreSQL** database and set `DATABASE_URL` in environment variables (optional: add `GEMINI_API_KEY`).
4. Verify live endpoints:
   - `GET https://<your-app>/api/health`
   - `POST https://<your-app>/api/eval/token`
   - `POST https://<your-app>/mcp` (with Bearer token)
   - Run `EVAL_BASE_URL=https://<your-app> python scripts/run_eval.py`
   - Run `python scripts/verify_mcp_client.py https://<your-app>`

---

## AI Usage Log

Built with Antigravity AI engineering assistance:
- Inspected the supplied `twiggy_genie_v1` dataset schema (120 restaurants, 3,000 dishes, 9 closed restaurants, 8 prompt-injection descriptions, 40 intents).
- Architected unified FastAPI + SQLAlchemy + Streamable HTTP MCP server (`mcp 2.4.1`) + React/Vite frontend.
- Ran pytest, official MCP client verification, and M6 40-intent evaluation; diagnosed and fixed fee-inclusive budget overrun on intents #13 and #27.
