# PRD: "Kaam Dhundo" — WhatsApp Local Skilled-Worker Booking Agent
**Kipps.AI Developer Hackathon, Season 2 (WhatsApp + Kipps) · Solo build · Sales track**
Working title only. Rename freely. Document version 1.0, written 14 Dec 2026.

---

## 0. How to use this document (read first, coding agent)

You are the coding agent for a solo hackathon builder. This PRD is the single source of truth for what to build, why, and what is known or unknown about the Kipps.AI platform.

**Rules of engagement**
1. **Trust levels.** Facts tagged `[DOC]` come from the Kipps docs/OpenAPI spec as read on 13 Dec 2026. Items tagged `[UNVERIFIED]` or listed in §12 (Spikes) are assumptions. Never build on an `[UNVERIFIED]` assumption without running its spike first, and always implement the fallback if the spike fails.
2. **No sandbox exists.** Every authenticated Kipps write hits the real organization, and sends spend a shared 1,000-credit budget. Build and test against the **mock Kipps server** (§11) and use `DRY_RUN=true` until told otherwise.
3. **Never print, log or commit the Kipps API key or any secret.** Use env vars / n8n credentials only.
4. **Dashboard-only work** (connecting WhatsApp, templates, the API key, workflow campaigns, agent configuration, human handoff) cannot be done through the API. Those are **Human tasks (H-xx)** in §3. When you need one, stop and ask the human, with exact instructions.
5. **Ask before spending credits** on anything other than a single, deliberate test send.
6. Prefer simple, debuggable designs over clever ones. The deadline is fixed; a working demo beats completeness.

---

## 1. Context

### 1.1 The hackathon
- **Event:** Kipps.AI Developer Hackathon, Season 2 ("WhatsApp + Kipps"). Source page: `https://www.kipps.ai/hackathon/new-age-india-2026`.
- **Goal:** build an autonomous agentic workflow that runs inside WhatsApp using the Kipps WhatsApp (Chat) Agent. Tracks: **Sales** (capture, qualify, book), **Support**, **Growth**. This project is **Sales**.
- **Timeline:** build week 13 Dec to 20 Dec; **submission deadline 20 Dec 2026, 11:59 PM IST**; demos 21 to 22 Dec; results 23 Dec.
- **Rules:** solo only (no teams); must run on the Kipps WhatsApp Agent; **at least 3 automated steps** (not a single-turn bot); a **working demo** (live or recorded video) plus a **repo or detailed write-up** is mandatory; incomplete submissions are not judged; voice is optional and earns bonus points; Indian-language support is a bonus. Credit abuse, plagiarism or breaking Kipps terms means disqualification. The builder owns the work; Kipps may showcase it.
- **Onboarding-mail requirement (tech@kipps.ai, 13 Dec):** a **dual-channel** workflow — Kipps CMS (Contacts, Campaigns, inbound webhook) **plus** the WhatsApp agent — via API or n8n/Zapier, with ≥3 automated steps that **save, act, and follow up**.
- **Prizes:** top 3 get a 6-month internship; next 2 get cash. Judging favours depth of decision logic, meaningful use of both Contacts and the WhatsApp agent, escalation/handoff design, and Indian-language support.

### 1.2 Judging criteria (design every feature against these)
| # | Criterion | What we do about it |
|---|---|---|
| J1 | Problem clarity | One sharp problem: finding a reliable local electrician/plumber is slow and unreliable; workers miss leads. |
| J2 | Workflow depth and logic | Dynamic intake → validation loop → ranked matching → sequential Rapido-style dispatch with timeouts → booking → OTP → reminders → rating feedback loop that changes future ranking. |
| J3 | WhatsApp-native experience | Everything happens in chat: free-text/voice-style requests in Hindi/Punjabi/English, tap-to-accept links, confirmations, reminders. No app. |
| J4 | Technical feasibility | Works end to end on real Kipps APIs; honest about limits; idempotent, observable, safe to demo. |
| J5 | Escalation design | Explicit, tested rules for when the agent stops and a human takes over (§7.9). |

### 1.3 The product in one paragraph
A customer messages one WhatsApp number and describes a job in natural language ("AC not cooling, Majitha Road, tomorrow morning, budget 500"). The Kipps WhatsApp AI agent turns that into validated JSON, asks only for what is missing, and calls our orchestrator (n8n). The orchestrator saves the customer in Kipps Contacts, ranks worker contacts (stored in Kipps Contacts with tags and custom fields), and offers the job to the best worker via an approved WhatsApp template. The worker taps Accept or Decline. On no response it falls back to the next worker (Rapido-style). On accept, both sides get confirmations; the worker is marked busy; a reminder goes out; after the job the customer rates the worker and the rating feeds future ranking. If nobody can take the job, or a dispute/safety issue appears, a human coordinator is alerted and the conversation is handed off.

### 1.4 Personas
- **Customer (Asha):** household user in Amritsar; wants a worker fast; may write in Hindi/Punjabi/English; low tolerance for forms.
- **Worker (Ravi):** electrician/plumber with a basic smartphone; wants relevant jobs only, simple tap actions, no app.
- **Coordinator (Meera):** human ops person who handles failures and disputes (for the demo, the builder's own number).
- **Judge:** watches a 3 to 5 minute demo and a repo.

---

## 2. Scope

### 2.1 In scope (v1, demo city = Amritsar)
- 2 trades: **electrician, plumber**. ~8 seeded workers across ~6 Amritsar localities.
- Customer intake via the Kipps WhatsApp AI agent with structured JSON extraction and a validation loop.
- Worker directory + customer records in **Kipps Contacts** (tags + custom fields).
- Matching, ranking, sequential dispatch with timeout fallback, booking, confirmations, reminder, OTP start, rating, escalation.
- Worker availability toggle.
- Job log + event log in a **Google Sheet** (also the demo dashboard).
- Dry-run mode, mock Kipps server, smoke tests, setup scripts.

### 2.2 Out of scope
Live map, payments, worker KYC/verification, multi-city, a worker mobile app, parallel broadcast dispatch (P2 stretch only), and voice-note transcription on the WhatsApp text path (not documented). Do not promise any of these in the demo.

---

## 3. Prerequisites: Human tasks (the builder does these in dashboards)

The coding agent cannot do these. Track them as a checklist and ask the human for results.

| ID | Task | Detail / done when |
|---|---|---|
| H1 | Confirm the **active plan** | Kipps Plans page and Wallet disagree (Free card "Default Plan", Scale card "Active Plan", 0 subscription credits, 1,000 top-up credits). Record: plan name, whether campaigns, Google Sheets integration, and WhatsApp agent are allowed. |
| H2 | **Connect WhatsApp Business** | Integration → WhatsApp Business → pick the **30-day free trial** (do NOT convert to paid: 999 credits/month would burn the 1,000 budget). Needs a Facebook Business account and a phone number **not registered on WhatsApp**. Done when the number shows **LIVE** (not PENDING). |
| H3 | **Generate the Developer API key** | app.kipps.ai → Developer → Access Developer Tools → Generate (behind reCAPTCHA; shown once). Store in a password manager and `.env`. Test: `GET /tenant/organizations/` with header `Authorization: Api-Key <key>`. |
| H4 | **Create the WhatsApp AI Agent** | Paste the instructions from §8, set end-conversation-after-inactivity (suggest 30 min), model/temperature, attach to the number. Add the function from §8.2 (API function → n8n) **if available** (Spike S1). Configure the built-in **Assign to Human Agent** function and the notification recipient. |
| H5 | **Submit WhatsApp templates** | The 8 templates in §9. Approval time is unknown; **submit first**. Language: English (US); Hindi optional. |
| H6 | **Create workflow campaigns** | One small workflow campaign per message type (§9.1), each: API/Webhook trigger → WhatsApp Template node → failure outputs wired (an unconnected output silently ends the lead). **Start** each campaign. Record each campaign UUID and trigger token/URL. |
| H7 | **n8n Cloud** | Create account/instance; confirm a public webhook URL reachable from outside. Add credentials: Kipps API key (Header Auth), Google Sheets. |
| H8 | **Google Sheet** | Create "KaamDhundo" sheet with tabs `Jobs`, `Events`, `Config` (schemas in §6). Share with the n8n Google account. |
| H9 | **Test phones** | 3 real WhatsApp numbers: 1 customer, 2 workers (+ the coordinator = builder). Each must message the Kipps number once to open the 24-hour window where useful. |
| H10 | **Record credit baseline** | After first test sends, read the Usage page; note credits per template message and per AI reply. Share with the agent so it can budget test runs. |

---

## 4. Platform facts that shape the design (all `[DOC]` unless marked)

### 4.1 Access
- Base URL **`https://backend.kipps.ai`** (docs examples show `api.kipps.ai`, which does not resolve). Auth header `Authorization: Api-Key <key>`; JSON bodies. `X-Organization-ID` is needed only for `GET /tenant/user-profile/`.
- Health check: `GET /tenant/organizations/` returns `plan_name`, `available_credits`, `whatsapp_addon`, `whatsapp_integration_allowed`, `timezone`. (Two documented credential-test URLs conflict: `/tenant/credential-test/` returned 404; `https://backend.kipps.ai/test/` is reported in another source. Try both once, then rely on the organizations call.)
- Errors worth handling: `401` bad key, `402` insufficient credits, `403` plan limit, `429` back off. No published rate limits.
- Docs claim "several keys active" and "only one key" in different places; assume **one key**.

### 4.2 What the API can and cannot do
| Capability | Status |
|---|---|
| Contacts CRUD (no delete), tags, custom fields (types: text, number, date, boolean, single_select, multi_select), filter, bulk upload, lookup by phone | Available |
| Campaign create/start/stop/resume/read, leads, per-lead workflow status, per-campaign WhatsApp delivery status | Available |
| **Inbound webhook** `POST /campaign/webhook/{campaign_uuid}/inbound/` to trigger a workflow run per lead | Available (the main "door") |
| **Send a single WhatsApp message / template** | **NOT available.** Outbound only via campaign/workflow nodes, agent conversations, or the Inbox UI. |
| Template management, knowledge base, analytics, API-key management, human handoff, number provisioning | **Dashboard only** |
| Conversation message history | **Not available** (only a conversation list with a free-form response) |
| Event subscription / outbound webhooks from Kipps | **Not available** except: chatbot `lead_webhook_url`, voicebot `webhook_url`, and workflow nodes that call out (a "Webhook" node is mentioned in docs, not an API resource) |
| Building a workflow graph over the API | **Disputed**; docs say UI-only. Build graphs in the dashboard. |
| Delete anything | Not available |

### 4.3 Hard constraints
- **Send window:** workflow/WhatsApp campaign sends only **09:00 to 20:00 IST**. Outside it the campaign auto-pauses (`paused_reason: "hours"`), resumes itself at 09:00. **A webhook post that arrives while a campaign is paused does not enter the workflow and the lead is dropped.** Other pause reasons (`credits`, `meta`, `manual`) need `POST /campaign/campaigns/{uuid}/resume/`.
- **A campaign must be started** for its trigger to fire.
- **24-hour rule:** free-form messages only within 24h of the user's last message; otherwise an approved template is mandatory. Starting any conversation needs a template.
- **Templates:** Meta-approved before sending (`APPROVED/PENDING/REJECTED`); categories `MARKETING/UTILITY/AUTHENTICATION`; name lowercase/digits/underscores; header ≤60 chars, footer ≤60; variables `{{1}}…` each need a sample; builder languages English (US) and Hindi; **keep 1 to 3 placeholders** (missing field values cause validation failures).
- **WhatsApp Template node:** only runs while the campaign is Active; waits up to 10 min for delivery status; costs credits; marks lead `Contacted`. **An unconnected node output ends the workflow for that lead, silently.**
- **Inbound webhook payload:** `phone` required per docs (spec model says `phone_number`; **send both**), other keys optional and map to contact fields; contact matched by phone and updated (no duplicate); one workflow run per contact; body may be an object, an array, or `{"contacts":[...]}`. Response shape undocumented.
- **Contacts:** `phone_number` is the unique key (E.164; 10-digit Indian numbers get `+91`). `custom_fields` is free-form key/value in create/update. Filter rule `field` accepts `first_name, last_name, phone_number, email, created_at, source, assignee, custom_<custom field id>`; operators `contains, not_contains, equals, not_equals, starts_with, ends_with`.
- **Credits:** one org-wide balance (1,000 given). Published prices: WhatsApp number 999/month after 30 free days; team notification 1 credit per message per number, max 20 notifications/hour per conversation. **No per-message price list**; measure it (H10).
- **Plan caps:** unpublished; the Free plan reportedly allows 1 chatbot; Cal and Shopify integrations not allowed on Free; Google Sheets allowed.
- **No sandbox / no idempotency keys / no DELETE.** Design for at-least-once and make our own writes idempotent.
- **Docs vs product gaps:** Instagram functions "coming soon"; irrelevant here.

### 4.4 Kipps features we will use
| Feature | Use |
|---|---|
| WhatsApp AI Agent (instructions, model, knowledge base, **Function calls: API function**, interactive buttons, built-in **human handoff**, Fast reply, Playground, end-conversation-after-inactivity) | Customer intake, human handoff, keyword shortcuts |
| Contacts + Tags + Custom Fields + bulk CSV | Worker directory, customer records, ratings, availability |
| Workflow Campaign: API/Webhook trigger, WhatsApp Template node, Notify-team node (≤10 internal numbers), Router, Lead qualification (Hot/Warm/Cold + extracted parameters), WhatsApp Conversation End trigger, Write-back to Google Sheet | Outbound messages, ops alerts, optional follow-ups |
| Integrations: Google Sheets (allowed on Free) | Job log |

---

## 5. Architecture

```
Customer (WhatsApp) ──► Kipps WhatsApp AI Agent ──(API function: create_job)──► n8n  [Webhook A: /job-intake]
                                                                                   │
                         ┌─────────────────────────────────────────────────────────┤
                         ▼                                                         ▼
               Kipps Contacts (CMS)                                         Google Sheet (Jobs, Events)
               workers + customers                                                  ▲
                         ▲                                                          │
                         │  filter / PATCH / upsert                                 │
                         │                                                          │
   n8n  Dispatch workflow ──► POST /campaign/webhook/{offer_campaign}/inbound/ ──► Kipps workflow campaign
        (rank → offer → wait → check → next)                                        (Template node → worker WhatsApp)
                         ▲
   Worker taps link ─────┘  [Webhook B: /worker-response (accept|decline)], [/availability], [/start], [/rate]
                         │
   n8n confirmations ───► POST …/inbound/ on confirmation campaigns ──► templates to customer + worker
   n8n escalation ──────► ops-alert campaign (Notify team / template to coordinator) + agent human handoff
```

**Decisions (fixed unless a spike fails):**
- **D1. Orchestrator = n8n Cloud.** Complex logic lives in n8n **Code nodes (JavaScript)** that are plain, unit-testable functions (§11). Keep functions in `/lib` and paste/import into Code nodes so they can be tested outside n8n.
- **D2. Kipps Contacts is the source of truth for people** (workers and customers). The Google Sheet is the source of truth for **jobs and events**.
- **D3. One workflow campaign per outbound message type**, each with a single WhatsApp Template node and wired failure outputs. Robust, and avoids relying on the Router node. UUIDs are env vars (§10).
- **D4. Dispatch is stateless and sequential:** offer → `Wait OFFER_TIMEOUT_SECONDS` → re-read the job row → if still `OFFERED` mark the worker `TIMED_OUT` and offer to the next. No in-memory state.
- **D5. Workers respond by signed link** (Channel B). A reply-via-agent path (Channel A) is an optional enhancement behind the same `/worker-response` contract (Spike S2).
- **D6. Off-hours handling:** if now is outside 09:00 to 20:00 IST, jobs are `QUEUED`, the customer is told dispatch starts at 09:00, and a scheduled workflow dispatches at 09:00. Never post to a paused campaign.

---

## 6. Data model

### 6.1 Kipps Contacts

**Tags:** `worker`, `customer`, `electrician`, `plumber`.

**Custom fields (create via API in the setup script; types in brackets):**

| Name | Type | Applies to | Notes |
|---|---|---|---|
| `trade` | single_select [electrician, plumber] | worker | |
| `primary_area` | single_select [area list §6.3] | worker | |
| `service_areas` | text | worker | comma-separated area keys; matching is done **in code**, not via Kipps filters |
| `available` | boolean | worker | availability toggle |
| `rating` | number | worker | running average 0 to 5, default 4.0 |
| `rating_count` | number | worker | default 0 |
| `jobs_done` | number | worker | |
| `min_charge_inr` | number | worker | used for budget fit |
| `response_rate` | number (0 to 1) | worker | updated on accept/decline/timeout |
| `languages` | text | worker | e.g. `pa,hi,en` |
| `current_job_code` | text | worker | set on accept, cleared on completion |
| `offer_job_code` | text | worker | **template-mapped** |
| `offer_summary` | text | worker | **template-mapped**, ≤ ~120 chars |
| `offer_accept_url` | text | worker | **template-mapped** |
| `offer_decline_url` | text | worker | **template-mapped** |
| `msg_p1`, `msg_p2`, `msg_p3` | text | any | generic template placeholders for confirmations/reminders/alerts (D3) |
| `preferred_language` | single_select [en, hi, pa] | customer | |
| `last_job_code` | text | customer | |

> Template placeholders map to **audience fields** in a campaign. Because one contact may hold only one active value per field, **a worker can have only one open offer at a time**, and one customer one open notification at a time. Treat this as a design constraint. `[UNVERIFIED]` Spike S3: confirm that extra keys in the inbound webhook body are written to these custom fields and are usable as template variables in the same run.

### 6.2 Google Sheet

**`Jobs`** (one row per job; the primary key is `job_code`)

`job_code` (e.g. `J-20261214-0007`), `created_at`, `status`, `customer_phone`, `customer_name`, `trade`, `area`, `address_note`, `work_description`, `when_iso`, `when_text`, `urgency`, `budget_max_inr`, `language`, `raw_intake_json`, `candidates_json` (ranked list), `tried_json`, `current_worker_phone`, `offer_expires_at`, `booked_worker_phone`, `booked_at`, `otp`, `started_at`, `completed_at`, `rating`, `escalation_reason`, `version` (integer, increment on each write).

**Status machine:** `NEW → QUEUED (off-hours) → DISPATCHING → OFFERED → BOOKED → IN_PROGRESS → COMPLETED → RATED`. Terminal failure/exit: `NO_WORKER`, `CANCELLED`, `ESCALATED`. Transitions must be validated (reject illegal ones, log them).

**`Events`** (append-only log, powers the demo dashboard): `ts`, `job_code`, `actor` (agent|n8n|worker|customer|system), `event`, `detail_json`. Log every decision: candidates ranked with scores, offer sent, timeout, accept, decline, escalation reason, template delivery status.

**`Config`**: key/value tunables (§10) readable by workflows without redeploy.

### 6.3 Reference data
- **Areas (Amritsar, extensible):** `majitha_road`, `ranjit_avenue`, `lawrence_road`, `court_road`, `putlighar`, `maqbool_road`. Provide `areas.json` with display names, common spellings/aliases (Hindi/Punjabi transliterations), and an **adjacency map** (e.g. `ranjit_avenue ↔ lawrence_road`).
- **Trades:** `electrician`, `plumber`. Keep a synonyms list (AC, wiring, fan, switch → electrician; tap, leak, geyser, drain → plumber).
- **Seed workers:** 8 workers (4 per trade), varied ratings (3.8 to 4.9), areas, `min_charge_inr` (200 to 400), languages, ≥1 `available=false`. Phones: 2 real test numbers + the rest fake (fake numbers are skipped in DRY_RUN and must never be messaged). A `seed.csv` for the Kipps CSV upload and a script to load it via `bulk_upload_text`.

---

## 7. Features and requirements

Priority: **P0** = must ship, **P1** = should, **P2** = stretch. Every feature lists acceptance criteria (AC).

### 7.1 F1 (P0): Dynamic, smart intake
The WhatsApp AI agent converts free text (English/Hindi/Punjabi, incl. Roman script) into the JSON in §8.2.
- AC1: Given "AC not cooling, Majitha Road, kal subah, budget 500", the agent produces trade=electrician, area=`majitha_road`, `when_iso` for tomorrow morning in IST, budget 500, language `hi`.
- AC2: Missing required fields trigger **one concise follow-up question** covering all missing fields, not a form.
- AC3: Before dispatch, the agent shows a one-message summary and gets a "yes".
- AC4: The function call returns a machine-readable `ok/errors` so the agent can ask again when n8n validation fails (§7.2).

### 7.2 F2 (P0): Validation and normalisation (n8n `/job-intake`)
- Normalise area (alias + fuzzy match against `areas.json`); normalise trade (synonyms); parse time in `Asia/Kolkata`; reject past times; reject unsupported trade/area with a helpful message; cap budget sanity (min 100).
- **Budget sanity check:** if `budget_max_inr` is below the lowest `min_charge_inr` among available workers for that trade, return `{ok:false, reason:"budget_low", typical_min:<n>}` so the agent can tell the customer and ask to adjust.
- Idempotency: same `(customer_phone, work_description, when_iso)` within 10 minutes returns the existing `job_code`.
- AC: response always JSON `{ok, job_code?, errors?:[{field,message}], reply_hint?}` within 5 s.

### 7.3 F3 (P0): Save to Kipps CMS
- Upsert the customer: `POST /api/v1/contacts/contacts/` with `phone_number`, name, tags `["customer"]`, `source:"WHATSAPP"`, custom fields `preferred_language`, `last_job_code`.
- Create the `Jobs` row and first `Events` entries.

### 7.4 F4 (P0): Matching and ranking
1. Fetch workers: `POST /api/v1/contacts/contacts/filter/?page=1&page_size=1000` with `{"tags":["worker", "<trade>"],"tag_logic":"AND"}` (verify AND semantics, Spike S4; fallback: filter by one tag and test the rest in code). Walk pages until exhausted.
2. Keep only: `available=true`, not in `tried_json`, no open `current_job_code`.
3. **Score** (weights in `Config`):
   `score = 0.40*area + 0.25*rating_norm + 0.15*response_rate + 0.10*budget_fit + 0.10*fairness`
   - `area`: 1.0 primary-area match; 0.7 in `service_areas`; 0.4 adjacent; 0 otherwise (drop 0 unless `urgency=now` and no other candidates).
   - `rating_norm = rating/5`; `budget_fit = 1` if `budget_max >= min_charge`, else `0`, and if 0 the worker is **excluded** unless budget is flexible.
   - `fairness`: lower for workers with more jobs in the last 24h.
4. Persist `candidates_json` with scores for transparency.
- AC: deterministic ordering (tie-break by `response_rate`, then phone); unit-tested with fixtures; a "why this worker" line is logged per job.

### 7.5 F5 (P0): Sequential dispatch (Rapido-style) with timeout fallback
- For worker k: write `offer_*` custom fields via the **inbound webhook** (extra keys), post to the **job-offer campaign**, set job `OFFERED`, `offer_expires_at = now + OFFER_TIMEOUT_SECONDS` (default 180; demo 60).
- `Wait` then re-read the job: BOOKED → stop; else mark `TIMED_OUT`, decrement worker `response_rate` slightly, offer to the next.
- Cap attempts at `MAX_ATTEMPTS` (default 5). After the cap or no candidates → F10.
- AC: a non-responding worker is skipped automatically; the log shows each attempt and timing.

### 7.6 F6 (P0): Worker accept/decline (signed links)
- Offer template contains `accept` and `decline` URLs to n8n **Webhook B** `/worker-response`.
- Token = `HMAC_SHA256(secret, job_code|worker_phone|action|expiry)`; verify signature and expiry; verify the job is still `OFFERED` to **this** worker.
- Accept (atomic, version-checked): status → `BOOKED`; set worker `available=false`, `current_job_code`; reveal customer name/phone/address note to the worker (confirmation template + an HTML success page).
- Decline: mark `DECLINED`, optional "busy today" (`?busy=1`), continue the dispatch loop immediately (do not wait out the timer).
- Late/duplicate taps return a friendly HTML page ("This job was already taken / expired"); never double-book.
- AC: two near-simultaneous accepts for one job result in exactly one booking.

### 7.7 F7 (P0): Confirmations, reminder, 4-digit OTP
- On BOOKED: customer gets worker name, rating, ETA window, and a 4-digit **OTP**; worker gets job details and a **Start job** link.
- Scheduled job (every 10 min): reminders ~12 h and ~1 h before `when_iso` to both parties (utility template).
- **Start job** page (n8n returns HTML): worker enters the OTP; correct → `IN_PROGRESS`; 3 wrong tries → `ESCALATED` (mismatch alert to coordinator).
- AC: wrong OTP never starts a job; all messages are template-based (the 24h window cannot be assumed).

### 7.8 F8 (P1): Completion, rating, learning loop
- Worker taps **Complete** (or auto-complete at `when_iso + 3h` with a nudge). Customer receives `rate_your_job` with a 1 to 5 link page.
- Update worker `rating`, `rating_count`, `jobs_done`; clear `current_job_code`; set `available=true`.
- AC: the next ranking for the same worker reflects the new rating (shown in the Events log).

### 7.9 F9 (P0): Escalation and human handoff (judging criterion J5)
Escalate (job → `ESCALATED` or `NO_WORKER`, alert coordinator, tell the customer a human will follow up) when:
| Trigger | Action |
|---|---|
| No eligible candidates, or `MAX_ATTEMPTS` exhausted | `no_worker_found` template to customer; ops alert with full job summary |
| Customer mentions injury, fire, gas leak, sparks/shock, flooding, theft, harassment, or abuse | Agent **stops automation**, uses built-in **Assign to Human Agent**, ops alert marked URGENT; for life-threatening risk the agent tells them to call emergency services (112) first |
| Price dispute or complaint after booking | Human handoff + ops alert |
| Worker no-show (no OTP by `when_iso + 45 min`) | Ops alert, offer rebooking |
| Wrong OTP ×3 | Ops alert |
| Customer asks for a human / agent fails to extract fields twice | Handoff |
- Every escalation writes a reason to `Jobs.escalation_reason` and an `Events` row with a chat-ready summary.
- AC: each trigger has a test (§11) and appears in the demo.

### 7.10 F10 (P0): Worker availability toggle
- Signed links (Channel B): `/availability?w=<phone>&s=on|off&sig=…`, delivered via the `worker_welcome` template (on registration/seed) and included in the booking-confirmation footer.
- Accept auto-sets busy; completion auto-sets available; **decline with `busy=1`** sets busy until the next 09:00.
- Optional (Spike S2): the worker can message "busy/available" to the agent and the agent calls `set_availability`.
- AC: unavailable workers are never offered a job.

### 7.11 F11 (P0): Off-hours handling
- If a job arrives between 20:00 and 09:00 IST: status `QUEUED`, agent tells the customer that matching starts at 09:00 (or immediately if the campaigns are confirmed running); scheduled workflow at 09:00 IST dispatches queued jobs oldest first.
- `Config.FORCE_DISPATCH_HOURS=true` bypasses the check for dev/demo **only** when campaigns are known to be active (never in production).
- **Campaign watchdog (P1):** every 10 min, `GET /campaign/campaigns/{uuid}/` for each outbound campaign; if `paused_reason` ∈ {credits, meta, manual} alert the coordinator; if the status is not active inside the window, call `/resume/` (only for `hours`-pauses that failed to self-resume).

### 7.12 F12 (P1): Delivery-aware dispatch
- After each offer, poll `GET /campaign/whatsapp-status/{campaign_uuid}/` for that phone; if the message **failed** (number invalid / not on WhatsApp), skip immediately instead of waiting out the timer.
- Response shapes beyond `LeadStatus` are `[UNVERIFIED]`.

### 7.13 F13 (P1): Hindi/Punjabi
- Agent replies in the customer's language (instructions in §8.1).
- Hindi variants of key templates (job_offer, booking_confirmed_customer) if time allows; the offer template language follows `worker.languages[0]` when a Hindi template is approved.
- Do not claim voice-note support.

### 7.14 F14 (P1): Urgency tiers via Lead qualification (optional)
- Use the workflow **Lead qualification** node (Hot/Warm/Cold + extracted params) only if Spike S5 shows it is usable from the conversation-end trigger; otherwise compute urgency in code from `urgency` and `when_iso`.

### 7.15 F15 (P2): Parallel "Hot job" broadcast
- For `urgency=now`, offer to top 2 workers simultaneously; first accept wins; the loser gets a "job taken" template. Needs an extra template and per-job offer fields per worker → **only if everything else is done**.

### 7.16 F16 (P2): Photo of the problem
- Test whether the agent can accept an image and pass its URL; if yes, include it in the offer. Otherwise skip.

### 7.17 F17 (P1): Live dashboard
- A read-only view of `Jobs` and `Events` (the Google Sheet itself with conditional formatting is enough; optional single-file HTML dashboard published to share a link, with no secrets in it).

---

## 8. WhatsApp agent specification

### 8.1 Agent instructions (paste into the Kipps WhatsApp AI Agent; adjust the name)
```
You are "Kaam Dhundo", a friendly WhatsApp assistant that helps people in Amritsar book a trusted electrician or plumber.

LANGUAGE: Reply in the language the customer writes in (English, Hindi, or Punjabi; Roman or native script). Keep messages short, warm, simple.

YOUR JOB: Collect the job details, confirm them, then call the create_job function. Do not do anything else (no medical, legal, or general advice).

COLLECT (ask only for what is missing, all missing items in ONE message):
- trade: electrician or plumber (infer from the problem: AC, fan, wiring, switch -> electrician; tap, leak, geyser, drain -> plumber)
- work_description: one short line
- area: locality in Amritsar (Majitha Road, Ranjit Avenue, Lawrence Road, Court Road, Putlighar, Maqbool Road). If another area, say we currently serve these areas.
- preferred time: convert words like "kal subah", "tomorrow morning", "abhi" to a concrete time; if unclear, ask.
- budget_max_inr: optional; if they do not say, ask once; "flexible" is fine.
- customer_name: optional.

CONFIRM: Before calling the function, send a 3-line summary and ask "Shall I find a worker?" Call create_job only after a clear yes.

AFTER create_job:
- If ok=true: tell them the job code and that you are contacting nearby workers and will update them here. Do not promise a price or a specific time.
- If ok=false: read the errors/reply_hint, fix the problem with the customer, and call again.

NEVER: invent prices, promise arrival times, diagnose faults, share worker phone numbers yourself, or ask for payment.

SAFETY: If the customer mentions injury, fire, gas smell, electric shock or sparks, flooding, theft, or feels unsafe: tell them to call 112 (or the relevant emergency number) right now if in danger, stop collecting details, and hand the chat to a human using the human-handoff function. Also hand off if they ask for a person, are upset about a past job, or you cannot understand them after two tries.
```

### 8.2 Function: `create_job` (agent → n8n)
`POST https://<n8n-host>/webhook/job-intake` with header `X-Api-Secret: <shared secret>`

```json
{
  "customer_phone": "{{contact phone}}",
  "customer_name": "string|null",
  "trade": "electrician|plumber",
  "work_description": "string",
  "area": "string (free text; n8n normalises)",
  "address_note": "string|null",
  "when_text": "string (customer's words)",
  "when_iso": "ISO-8601 with +05:30 offset",
  "urgency": "now|today|scheduled",
  "budget_max_inr": 500,
  "budget_flexible": false,
  "language": "en|hi|pa",
  "notes": "string|null"
}
```
Response (to the agent): `{"ok":true,"job_code":"J-…","status":"DISPATCHING|QUEUED","reply_hint":"…"}` or `{"ok":false,"errors":[{"field":"when_iso","message":"time is in the past"}],"reply_hint":"Ask for a new time"}`.

> `[UNVERIFIED]` Spike S1: (a) the dashboard offers a custom **API function** with a JSON schema and a secret header; (b) the function can receive the **customer's WhatsApp phone** automatically (variable name unknown). **Fallback chain:** (1) put the customer's phone in the call via a platform variable; (2) use the **WhatsApp Conversation End trigger** → workflow campaign with Lead-qualification parameter extraction → Webhook node → n8n (slower, conversation must end); (3) last resort: have the agent ask the customer to confirm their number and pass it manually.

---

## 9. WhatsApp templates (submit all in H5)

Use UTILITY category and wording that is clearly transactional (Meta may reclassify; accept that). Each placeholder needs a sample value. Names are lowercase with underscores.

| Name | Body (English) | Placeholders |
|---|---|---|
| `job_offer` | `New {{1}} job request.\n\nAccept: {{2}}\nNot available: {{3}}\n\nPlease respond within 3 minutes.` | `{{1}}` = summary e.g. "Electrician, Majitha Road, Tue 10:00, budget Rs 500"; `{{2}}` accept URL; `{{3}}` decline URL |
| `booking_confirmed_customer` | `Your booking is confirmed.\n{{1}}\n\nYour start code: {{2}}\nShare it with the worker only when they arrive.` | `{{1}}` worker name, rating, time window; `{{2}}` 4-digit OTP |
| `booking_confirmed_worker` | `Job booked.\n{{1}}\n\nCustomer: {{2}}\nWhen you arrive, start the job here: {{3}}` | `{{1}}` job details; `{{2}}` customer name + phone; `{{3}}` start URL |
| `job_reminder` | `Reminder: {{1}}` | `{{1}}` summary with time and area |
| `no_worker_found` | `Sorry, we could not find an available worker for {{1}}. A team member will contact you shortly. Job code: {{2}}` | summary; job code |
| `rate_your_job` | `How was your service with {{1}}? Rate here: {{2}}` | worker name; rating URL |
| `ops_alert` | `[{{1}}] {{2}}` | severity+job code; one-line summary with reason |
| `worker_welcome` | `Welcome to Kaam Dhundo. You can switch availability anytime.\nAvailable: {{1}}\nBusy: {{2}}` | on URL; off URL |

### 9.1 Workflow campaigns (create in H6; one trigger, one template node, wired failure outputs)
`wf_job_offer`, `wf_booking_customer`, `wf_booking_worker`, `wf_reminder`, `wf_no_worker`, `wf_rate`, `wf_ops_alert`, `wf_worker_welcome`. Each maps template placeholders to the audience fields named in §6.1 (`offer_summary`, `offer_accept_url`, `offer_decline_url` for the offer; `msg_p1..p3` for the rest). Record each campaign UUID and ensure each is **started**.

### 9.2 Inbound payload (n8n → Kipps)
```json
{
  "phone": "+9198XXXXXXXX",
  "phone_number": "+9198XXXXXXXX",
  "first_name": "Ravi",
  "offer_job_code": "J-20261214-0007",
  "offer_summary": "Electrician, Majitha Road, Tue 10:00, budget Rs 500",
  "offer_accept_url": "https://<n8n-host>/webhook/worker-response?j=…&w=…&a=accept&e=…&sig=…",
  "offer_decline_url": "https://<n8n-host>/webhook/worker-response?j=…&w=…&a=decline&e=…&sig=…"
}
```
Send to `POST https://backend.kipps.ai/campaign/webhook/{wf_job_offer_uuid}/inbound/` with the API key header (and the node's secret token if the trigger node issues one, `[UNVERIFIED]` S3). Treat any non-2xx as failure: retry once with backoff, then mark the worker `UNREACHABLE` and move on.

---

## 10. Configuration, API calls and workflow inventory

### 10.1 Environment variables (`.env.example`; never commit real values)
```
KIPPS_BASE_URL=https://backend.kipps.ai
KIPPS_API_KEY=                       # from H3
KIPPS_ORG_ID=                        # from GET /tenant/organizations/
N8N_BASE_URL=                        # public n8n host
SHARED_SECRET=                       # agent -> n8n header X-Api-Secret
LINK_SIGNING_SECRET=                 # HMAC key for worker/customer links
GOOGLE_SHEET_ID=
CAMPAIGN_JOB_OFFER_UUID= CAMPAIGN_BOOKING_CUSTOMER_UUID= CAMPAIGN_BOOKING_WORKER_UUID=
CAMPAIGN_REMINDER_UUID= CAMPAIGN_NO_WORKER_UUID= CAMPAIGN_RATE_UUID=
CAMPAIGN_OPS_ALERT_UUID= CAMPAIGN_WORKER_WELCOME_UUID=
COORDINATOR_PHONE=                   # the builder's number
DRY_RUN=true                         # true = log intended Kipps sends, never POST to /inbound/
FORCE_DISPATCH_HOURS=false
TZ=Asia/Kolkata
```
### 10.2 `Config` tunables
`OFFER_TIMEOUT_SECONDS=180`, `MAX_ATTEMPTS=5`, `SEND_WINDOW_START=09:00`, `SEND_WINDOW_END=20:00`, scoring weights, `OTP_MAX_TRIES=3`, `REMINDER_HOURS=[12,1]`, `NO_SHOW_MINUTES=45`, `LINK_TTL_MINUTES=30`.

### 10.3 Kipps endpoints used
| Purpose | Call |
|---|---|
| Health / credits / plan | `GET /tenant/organizations/` |
| List WhatsApp numbers (status) | `GET /integrations/whatsapp-user/` |
| Create tags / custom fields (setup script) | `POST /api/v1/contacts/tags/` `{name}` · `POST /api/v1/contacts/custom-fields/` `{name,type,options}` |
| Seed workers | `POST /api/v1/contacts/contacts/bulk_upload_text/` `{csv_text}` (first line header; extra columns become custom fields) |
| Upsert contact | `POST /api/v1/contacts/contacts/` (`phone_number` required; `tags`, `custom_fields`, `source`) |
| Update contact | `PATCH /api/v1/contacts/contacts/{id}/` |
| Find contacts | `POST /api/v1/contacts/contacts/filter/?page=1&page_size=1000` body `{filters,filter_logic,tags,tag_logic,exclude_values}` |
| Lookup by phone | `GET /api/v1/contacts/view-details/{phone_number}/` |
| Trigger an outbound template message | `POST /campaign/webhook/{campaign_uuid}/inbound/` (§9.2) |
| Delivery status | `GET /campaign/whatsapp-status/{campaign_uuid}/` · `GET /campaign/leads/{uuid}/workflow-status/` |
| Campaign state / resume | `GET /campaign/campaigns/{uuid}/` · `POST …/resume/` · `POST …/start/` |

### 10.4 n8n workflows (export each as JSON into `/n8n`)
| ID | Trigger | Responsibility |
|---|---|---|
| WF-00 `healthcheck` | manual + every 10 min | org call, campaign states, credits floor alert, template/campaign readiness |
| WF-01 `job-intake` | Webhook POST `/job-intake` (verify `X-Api-Secret`) | F1/F2/F3; creates job; starts WF-02 (or queues) |
| WF-02 `dispatch` | called by WF-01 / WF-04 / WF-09 | F4/F5/F12 loop |
| WF-03 `worker-response` | Webhook GET/POST `/worker-response` | F6 + HTML responses |
| WF-04 `bookings` | called by WF-03 | F7 confirmations, OTP, worker busy |
| WF-05 `availability` | Webhook GET `/availability` | F10 |
| WF-06 `start-job` | Webhook GET/POST `/start-job` | OTP page and validation |
| WF-07 `reminders-noshow` | Cron every 10 min | reminders, no-show alerts, auto-complete nudge |
| WF-08 `rating` | Webhook `/rate` | F8 |
| WF-09 `queue-release` | Cron 09:00 IST | dispatch `QUEUED` jobs |
| WF-10 `escalate` | sub-workflow | F9: update job, ops alert, customer message |

**Shared Code-node library (`/lib`, pure JS, unit-tested):** `normalizeArea`, `normalizeTrade`, `parseWhen`, `scoreWorkers`, `signLink`/`verifyLink`, `nextStatus` (state machine), `makeOtp`, `buildSummary`, `isInSendWindow`.

---

## 11. Testing and mock server

1. **Mock Kipps server** (`/mock`, Node/Express or FastAPI): implements the endpoints in §10.3 with in-memory contacts, a campaign registry that records every `/inbound/` post, a toggle to simulate **paused campaign (drops the lead)**, **402 insufficient credits**, **429**, and **template FAILED status**. Point `KIPPS_BASE_URL` at it for all automated tests.
2. **Unit tests (`/lib`):** area aliases (incl. Hindi/Punjabi transliterations), trade synonyms, IST time parsing ("kal subah", "tomorrow 10am", past time), scoring determinism and tie-breaks, budget exclusion, HMAC link validity/expiry/tamper, state-machine illegal transitions, OTP attempts, idempotency window.
3. **Scenario tests against the mock:**
   - T1 happy path (first worker accepts).
   - T2 first worker ignores → second accepts (timeout fallback).
   - T3 first declines → immediate next.
   - T4 all workers ignore/decline → `NO_WORKER` + ops alert.
   - T5 two simultaneous accepts → one booking.
   - T6 off-hours job → `QUEUED` → released at 09:00.
   - T7 paused campaign / 402 → alert, no silent loss.
   - T8 safety keyword → handoff + urgent alert.
   - T9 budget too low → `ok:false, reason:"budget_low"`.
   - T10 wrong OTP ×3 → escalation.
   - T11 duplicate intake within 10 min → same `job_code`.
4. **Real-system smoke tests** (human-assisted, max ~N credits agreed in H10): one customer phone + two worker phones; run T1 and T2 only, inside 09:00 to 20:00 IST.
5. **Definition of "tested":** every P0 feature has a passing scenario test **and** one real-system run recorded in `Events`.

---

## 12. Spikes (resolve in this order; each has a fallback)

| ID | Question | Test | If it fails |
|---|---|---|---|
| S1 | Can the WhatsApp AI agent call a custom API function with a JSON schema + secret header, and receive the customer's phone? | Add function in H4; Playground test | Fallback chain in §8.2 |
| S2 | Can a worker's reply reach n8n through the agent (identify worker, job context, button payload)? | Reply from a test worker phone | Stay on signed links only (D5) |
| S3 | Do extra keys in the inbound webhook body update custom fields and fill template variables **in the same run**? Is a secret token required? What does the response contain (lead id)? | One real offer to a test worker (1 credit-scale send) | Pre-write fields via `PATCH /contacts/{id}/` before posting; use a node-level inbound URL with its token |
| S4 | Does `filter` honour `tags` + `tag_logic: AND`; is the response paginated `{count,results}`? | Call with seeded data | Filter one tag, test the other in code |
| S5 | Conversation-End trigger → Lead qualification → Webhook-out usable? | Build a throwaway workflow | Skip F14; compute urgency in code |
| S6 | Can a template variable hold a full URL and still be approved? Are URL/quick-reply buttons available in the builder? How long is approval? | Submit `job_offer` first | Shorten URLs (own redirector on n8n), or use quick-reply buttons routed through the agent (S2) |
| S7 | Credits per template send and per AI reply; plan allows campaigns/Sheets? | H1, H10 | Reduce test runs; keep DRY_RUN for development |
| S8 | `whatsapp-status` shape and whether per-phone lookup works | Read after a test send | Drop F12; rely on timeout only |
| S9 | Do workers need prior opt-in for business-initiated templates? | Policy check + test with a worker who never messaged | Seed step: each worker messages the number once ("JOIN") |

---

## 13. Build plan (14 to 20 Dec; submit by 20 Dec 23:59 IST; aim to finish by the 19th)

| Day | Human | Coding agent |
|---|---|---|
| 14 Dec | H1, H2, H3, H5 (submit templates first), H7, H8 | M0 repo skeleton, `/lib`, mock server; M1 setup scripts (tags, custom fields, seed, health check) |
| 15 Dec | H4, H6, H9, H10; run S1, S3, S6 | M2 intake + validation (WF-01); M3 matching (`scoreWorkers`) |
| 16 Dec | Run S2, S4, S8; first real send | M4 dispatch + timeouts (WF-02); M5 worker-response + bookings (WF-03/04) |
| 17 Dec | Real-system T1/T2 | M6 availability, OTP/start-job, reminders (WF-05/06/07); M7 escalation (WF-10) + watchdog |
| 18 Dec | Real-system T3 to T8; Hindi/Punjabi tests | M8 rating loop, queue-release, dashboard polish |
| 19 Dec | Record demo video | README / write-up, architecture diagram, cleanup, secrets scan |
| 20 Dec | Final dry run; **submit before 20:00 IST** (buffer) | Bug fixes only |

**Cut line:** if P0 is not working end to end by the end of 17 Dec, drop F8, F12, F13, F14 and all P2. If template approval is delayed past 16 Dec, build against the mock and record the real demo as soon as approval lands.

---

## 14. Demo script (3 to 5 minutes; plan around the 09:00 to 20:00 IST send window)

1. **Problem (20 s):** "Finding a plumber in Amritsar means five phone calls. Workers lose leads."
2. **Customer (60 s):** two phones on screen. Customer types in Hinglish: "Bhai AC thanda nahi kar raha, Majitha Road, kal subah 10 baje, budget 500". The agent confirms; show the **JSON** extracted.
3. **Smart matching (40 s):** open the `Events` sheet: ranked candidates with scores and "why".
4. **Rapido fallback (60 s):** worker #1 ignores (timer 60 s in demo); the offer moves to worker #2 automatically.
5. **Accept and booking (40 s):** worker #2 taps Accept; customer gets confirmation, rating and OTP; worker becomes busy; Kipps Contacts shows the updated custom fields (**the CMS half**).
6. **Start with OTP (20 s).**
7. **Escalation (40 s):** a second job where nobody accepts, or a customer message "bijli ka jhatka laga" → handoff + coordinator alert.
8. **Rating loop (20 s):** rate 5 stars; the worker's rating updates and the next ranking changes.
9. **Close (10 s):** the architecture in one line, honest limits (seeded workers, one city).

---

## 15. Risks and mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| Template approval slow or rejected | No outbound messages | Submit day 1; simple wording; build on the mock meanwhile |
| Credits exhausted | Sends rejected (402), campaigns pause | Measure cost (H10), DRY_RUN, 2 to 3 test phones, watchdog alert |
| Demo outside 09:00 to 20:00 IST | Campaigns paused, leads dropped | Window check, QUEUED state, demo during the day, recorded video as backup |
| Agent cannot call the API function / no phone variable | Intake broken | Fallback chain §8.2; decide in S1 on day 2 |
| Worker reply path unavailable | Workers cannot respond | Signed links (primary design) |
| Meta quality/opt-in issues | Number restricted | Workers opt in by messaging first; low volume; quality rating watched |
| WhatsApp reclassifies utility→marketing | Cost/approval changes | Keep wording transactional |
| Race conditions (double accept) | Double booking | Version-checked atomic update in WF-03; test T5 |
| Marketplace "no supply" criticism | Weak realism | Say plainly it is seeded; show the onboarding flow (`worker_welcome`) |
| Privacy | Customer phone leaked early | Reveal only to the accepting worker; never log full phones in public views |
| Scope creep | Misses deadline | Respect P0/P1/P2 and the cut line |

---

## 16. Non-functional requirements and Definition of Done

**NFRs:** intake function responds < 5 s; every webhook idempotent and signature-checked; timezone always `Asia/Kolkata`; secrets only in env/credentials; structured logging into `Events`; no PII in the repo (seed data uses fake names; real test numbers only in `.env`); all Kipps writes go through one wrapper that honours `DRY_RUN` and retries `429` with backoff.

**Definition of Done (submission-ready):**
- [ ] P0 features F1 to F7, F9, F10, F11 pass tests T1 to T11 and a real-system run.
- [ ] Uses **both** Kipps Contacts (workers/customers/ratings/availability) **and** the WhatsApp agent (intake, handoff), with ≥3 automated steps that save, act and follow up.
- [ ] Escalation paths demonstrated (J5).
- [ ] Demo video (≤5 min) + repo with README (setup, architecture diagram, limits, spikes outcomes) + exported n8n workflows + `.env.example`.
- [ ] No secrets in git history; credits not abused; honest statement of what is seeded.
- [ ] Submitted before **20 Dec 2026, 11:59 PM IST** (target: by 20:00 IST on the 19th/20th).

**Suggested repo layout**
```
/README.md  /PRD.md  /.env.example
/lib/            pure JS functions + tests
/n8n/            exported workflow JSON (WF-00 … WF-10)
/mock/           mock Kipps API server
/scripts/        create-fields-tags, seed-workers, healthcheck, smoke-test
/data/           areas.json, trades.json, seed.csv
/docs/           architecture.md, demo-script.md, spike-results.md
```

---

## 17. Open questions for the human (ask before building the dependent part)
1. Which plan is actually active, and are campaigns, Google Sheets and the WhatsApp agent allowed (H1)?
2. Credits cost per template send / AI reply after the first test (H10).
3. Do you want Hindi **and** Punjabi templates, or English only for v1?
4. Is the coordinator number the same as your own test phone?
5. Hosting preference for the optional dashboard and the mock server (local only is fine).
