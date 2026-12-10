# fusion-agent

> **PERSONAL PROJECT. NOT FOR PRODUCTION FUSION, REAL STUDENT DATA OR REAL LOGIN TOKENS.**
> Two security reviews (23 Nov and 6 Dec 2026) advise against deploying or integrating it. The
> settings refuse the production Fusion server. Run it only against the mock ERP and invented
> students. See [Decision](docs/DECISION.md), [Review findings](docs/REVIEW_FINDINGS.md) and the
> [integration design](docs/FUSION_INTEGRATION_DESIGN.md), kept as a record of the redesign.

An AI assistant for the Fusion ERP (PDPM IIITDM Jabalpur). A student asks a question in plain
English; the assistant looks the answer up by calling Fusion's own HTTP API **as that student**,
with the student's own token. Fusion's existing access rules therefore apply to everything the
assistant does.

It is a standalone Python/Flask service that uses Google Gemini as the language model. It comes
with a web chat page, a terminal chat, a mock ERP for safe testing, an evaluation harness and a
full set of tests.

Docs: [Decision](docs/DECISION.md) · [Fusion integration design](docs/FUSION_INTEGRATION_DESIGN.md) · [Review findings](docs/REVIEW_FINDINGS.md) · [Threat model](docs/THREAT_MODEL.md) · [Runbook](docs/RUNBOOK.md) · [Demo script and questions for the professor](docs/DEMO_SCRIPT.md)

## What it can do

**19 read-only tools**, built against Fusion's own API source and run only against the mock ERP
(invented students) since the security review:

| Area | Tools |
|---|---|
| Credits and results | `get_credit_summary`, `get_my_completed_courses`, `get_my_cgpa`, `get_my_spi_history` |
| Registration | `get_my_registered_courses` (optionally for a chosen semester), `get_my_preregistration` (ranked choices per slot), `get_my_registration_semesters` |
| Requests | `get_my_drop_requests`, `get_my_add_requests`, `get_my_replacement_requests`, `get_my_swayam_requests` |
| Calendar | `get_academic_calendar`, `get_upcoming_deadlines` |
| Planning | `plan_cgpa_target` (SPI needed for a target CGPA), `get_graduation_outlook` (credits left, semesters left, credits per semester) |
| Account | `get_my_account`, `get_my_profile_summary`, `get_unread_notification_count` |
| Digest | `get_my_digest` (what needs attention: deadlines in 14 days, requests, unread, progress) |

**No write tools in the shipped build.** A separate confirm-before-act demo (`propose_course_drop`,
mock ERP only) lives in `examples/confirm_before_act/` and is not part of `src/`.

Example questions: "How many credits have I earned?", "What is my CGPA?", "Which courses am I
registered for in semester 6?", "What are my drop requests?", "What SPI do I need for 8.5?",
"When do I need to finish things in the next two weeks?", "Am I on track to graduate?"

## Components

| Piece | Location | Notes |
|---|---|---|
| Settings | `src/fusion_agent/config.py` | Environment only; refuses plain `http`, paths and embedded credentials |
| ERP client | `src/fusion_agent/erp/` | Token per call, never stored or logged; timeouts, bounded retries, size cap, no redirects, plain paths only |
| Tools | `src/fusion_agent/tools/` | One module per area; every ERP failure becomes a plain result; unknown arguments are rejected |
| Language model | `src/fusion_agent/llm/` | Gemini over REST with model fallback; provider-neutral interface |
| Agent loop | `src/fusion_agent/agent/` | Limits on steps, calls, input and history; friendly replies for model failures |
| Injection guard | `src/fusion_agent/agent/guard.py` | Cleans, bounds and labels all ERP text as data, never as instructions |
| Web service | `src/fusion_agent/web/` | Chat page, `/api/chat`, `/api/digest`, `/api/confirm`, `/api/cancel`, `/api/reset`, `/healthz` |
| Sessions and limits | `src/fusion_agent/web/sessions.py` | History kept on the server, tied to a keyed hash of the token; token checked with Fusion first; 20 requests per minute per token; at most 6 questions at once; 90 s per question |
| Mock ERP | `src/fusion_agent/mock_erp/` | Invented students and fault-injection tokens |
| Evaluation harness | `src/fusion_agent/evaluation/`, `scripts/run_eval.py` | 43 tool cases and 16 question cases scored against the mock ERP |
| Scripts | `scripts/` | `chat_cli.py`, `run_eval.py`, `list_models.py`, `ping_model.py` |
| Deployment files | `Dockerfile`, `docker-compose.yml` | Written but not yet built or tested |

## Design rules (enforced in code and tests)

1. **Own data only.** No tool accepts a student id, roll number or username. The identity is the token.
2. **The token never leaves the request.** It is hidden from `repr`, and absent from logs and error messages.
3. **403 and 404 are answers, not crashes.** A student asking for staff data hears "your role doesn't have access".
4. **ERP text is untrusted.** Free text from the ERP is cleaned, bounded and labelled as data.
5. **Only plain paths chosen by our code** are requested, so model output cannot point the client at another host.
6. **The model cannot change anything.** The shipped build has no write tool at all; a test checks this.
7. **Numbers are computed in code,** not by the model (planning tools).
8. **Figures are checked after the fact.** Every figure and date in a reply is looked up in the
   tool results; ones that do not match are listed under the reply for the student to check.

## Confirm-before-act

This is an example, not part of the shipped build. Run it with
`python examples\confirm_before_act\run_demo.py` (starts the mock ERP and the chat together).

- The model can call `propose_course_drop` with a course code. The registration id is looked up from the student's own list, never typed by the model.
- `POST /api/confirm` takes only a session id and an action id. What is sent is what the server stored, so the browser cannot alter it.
- Each proposal is single use, expires after 5 minutes, is tied to the caller's token, and is cancelled by any new chat message.
- Typing "yes" in the chat does nothing. A write is sent once and never retried; if Fusion does not answer, the student is told to check before trying again.
- The example only runs against the in-process mock ERP.
- The action is shaped like Fusion's own drop endpoints (`stu/registrations_drop/`, `stu/drop-course/`), which create a pending request that the Academic Section still approves. It has only been run against the mock.

## Run the tests

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"
pytest -q
mypy src examples
ruff check .
```

350 tests; mypy (strict) and ruff are clean.

## Try the mock ERP

```powershell
python -m fusion_agent.mock_erp.app        # http://127.0.0.1:8001
```

Mock tokens: `token-alice` (typical student), `token-bob` (no published results), `token-staff`,
`token-pg`, `token-flaky`, `token-down`, `token-html`, `token-redirect`, `token-huge`.

## Run the web chat

1. Copy `.env.example` to `.env` and put your Gemini key in `GEMINI_API_KEY`. `ERP_BASE_URL`
   already points at the local mock.
2. Start it:

```powershell
python -m fusion_agent.web --mock          # http://127.0.0.1:8000, invented students, read-only tools
```

3. Open the address, enter a mock token such as `token-alice`, and chat. The token stays in the
   page's memory (not storage, not the URL) and is sent as `Authorization: Token <key>`.

API: `POST /api/chat {"message", "session_id"}` returns `{"reply", "session_id", "tools_used", "stopped", "request_id"}`.
Errors: 401 no token, 400 bad body, 413 too long, 429 too fast (with `Retry-After`), 500 generic.

Web-layer rules (tested): strict content security policy, page text set with `textContent` only,
request body capped at 16 KB, other users cannot join a session, unexpected errors log the type only.

Shell variables override `.env`. If a setting seems ignored, check `$env:GEMINI_API_KEY` and
`$env:GEMINI_MODEL` and remove any stale one.

## Where it may run

Only against the local mock ERP, or a sandbox copy of Fusion that holds invented students. The
settings refuse the production Fusion server outright, and refuse any other machine unless
`ERP_ALLOW_NON_LOCAL=1` is set. Do not use real students' data or login tokens.

## My digest (what needs my attention)

A **My digest** button on the chat page (and `get_my_digest`, when you ask "what's new?") lists
deadlines in the next 14 days, pending and recently decided requests, unread notifications and
progress towards graduation. Nothing is written by a model: fixed sentence templates turn the
tools' own fields into lines, so it is instant, free, and cannot invent a figure. A section Fusion
cannot answer is listed as "could not read", not guessed.

```powershell
python scripts\digest.py token-alice    # same digest in the terminal, no model or key needed
```

**It is not a push.** It appears only when the student clicks or asks. A scheduled email or alert
would need the server to keep every student's token, which breaks the rule that a token lives only
for one request. That is a decision for the institute, not something to add quietly.

## Chat in the terminal

```powershell
python -m fusion_agent.mock_erp.app      # terminal 1
python scripts\chat_cli.py               # terminal 2, token: token-alice
```

## Use a local model instead of Gemini

Set `LLM_PROVIDER=openai_compat`, `LLM_BASE_URL` and `LLM_MODEL` in `.env`. Any server that speaks
the OpenAI chat API works, including Ollama (`http://127.0.0.1:11434/v1`) and vLLM. No data
leaves your computer, and `GEMINI_API_KEY` is not needed. Plain `http` is accepted only for this
computer; any other server must use `https`. Pick a model that supports tool calling, then run
`python scripts\run_eval.py --llm` and compare its score with Gemini's before relying on it.

**Tried so far:** Ollama on Windows with `qwen2.5:7b` (4.7 GB), against the mock ERP. All 38 tool
cases and all 15 question cases passed (6 Dec 2026). On a laptop without a usable GPU a reply takes
roughly 20 to 60 seconds, mostly reading the tool list and generating on the CPU; the first one is
slower while the model loads. Setting `OLLAMA_KEEP_ALIVE=60m` keeps the model loaded between
questions, and a GPU would make it much faster. The question cases are our own and few, so the
pass says it handles these, not that it handles every wording.

## Scoring the assistant

```powershell
python scripts\run_eval.py                              # 43 tool cases, no key needed
python scripts\run_eval.py --llm --report eval.json     # also 15 plain-English questions via the configured model
```

Tool cases check figures, boundaries, isolation and fault handling. Question cases ask the whole
agent and check which lookups it used and what the reply says. Everything runs against the
invented mock students. Add a case in `src/fusion_agent/evaluation/cases.py`.

## Facts about Fusion this relies on

- Authentication is `Authorization: Token <key>` on the same origin as the web app.
- Student-only features are refused by Fusion for staff and for PG/PhD accounts; the assistant reports that plainly.
- The course-drop endpoint creates a pending request that the Academic Section approves.
- The pre-registration list shows ranked preferences; the college assigns one course per slot.

## What is not verified

- The course-drop example has only been run against the mock.
- The first 15 question cases have passed with `qwen2.5:7b` through Ollama (6 Dec 2026). Q16 (the digest question) was added later and has not been scored with a model yet. None have been scored with
  Gemini here, so the two have not been compared.
- Real students' wording (typos, mixed languages, long messy questions) has not been tested.
- The Docker image has not been built.
- Embedding it in Fusion is not planned: the security reviews advise against it.
- A second independent review (9 Dec 2026) found real bugs, now fixed; see `docs/REVIEW_FINDINGS.md`. It could not check Docker, real Fusion, or load, and neither could we.
