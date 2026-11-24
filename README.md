# fusion-agent

> **PROTOTYPE. DO NOT DEPLOY FOR STUDENTS, AND NEVER PASTE YOUR FUSION TOKEN INTO IT.**
> A security review (23 Nov 2026, commit `0a30066`) found that this standalone design makes
> students hand a full-power Fusion login token to a separate service, and sends student data to
> an outside language model. Neither can be fixed inside this code. Test it only against the
> mock ERP and invented students. The route to a safe version is in
> [Fusion integration design](docs/FUSION_INTEGRATION_DESIGN.md); progress on each finding is in
> [Review findings](docs/REVIEW_FINDINGS.md).

An AI assistant for the Fusion ERP (PDPM IIITDM Jabalpur). A student asks a question in plain
English; the assistant looks the answer up by calling Fusion's own HTTP API **as that student**,
with the student's own token. Fusion's existing access rules therefore apply to everything the
assistant does.

It is a standalone Python/Flask service that uses Google Gemini as the language model. It comes
with a web chat page, a terminal chat, a mock ERP for safe testing, an evaluation harness and a
full set of tests.

Docs: [Fusion integration design](docs/FUSION_INTEGRATION_DESIGN.md) · [Review findings](docs/REVIEW_FINDINGS.md) · [Threat model](docs/THREAT_MODEL.md) · [Runbook](docs/RUNBOOK.md) · [Demo script and questions for the professor](docs/DEMO_SCRIPT.md)

## What it can do

**18 read-only tools**, all checked against the live Fusion with a real student account:

| Area | Tools |
|---|---|
| Credits and results | `get_credit_summary`, `get_my_completed_courses`, `get_my_cgpa`, `get_my_spi_history` |
| Registration | `get_my_registered_courses` (optionally for a chosen semester), `get_my_preregistration` (ranked choices per slot), `get_my_registration_semesters` |
| Requests | `get_my_drop_requests`, `get_my_add_requests`, `get_my_replacement_requests`, `get_my_swayam_requests` |
| Calendar | `get_academic_calendar`, `get_upcoming_deadlines` |
| Planning | `plan_cgpa_target` (SPI needed for a target CGPA), `get_graduation_outlook` (credits left, semesters left, credits per semester) |
| Account | `get_my_account`, `get_my_profile_summary`, `get_unread_notification_count` |

**One confirm-before-act demo (mock ERP only):** `propose_course_drop`. The assistant prepares a
course-drop request and shows a card; only the student's click on **Confirm and send** submits it.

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
| Web service | `src/fusion_agent/web/` | Chat page, `/api/chat`, `/api/confirm`, `/api/cancel`, `/api/reset`, `/healthz` |
| Sessions and rate limit | `src/fusion_agent/web/sessions.py` | History kept on the server, tied to a keyed hash of the token; 20 requests per minute per user |
| Mock ERP | `src/fusion_agent/mock_erp/` | Invented students and fault-injection tokens |
| Evaluation harness | `src/fusion_agent/evaluation/`, `scripts/run_eval.py` | 38 tool cases and 15 question cases scored against the mock ERP |
| Scripts | `scripts/` | `chat_cli.py`, `smoke_live.py`, `run_eval.py`, `list_models.py`, `ping_model.py` |
| Deployment files | `Dockerfile`, `docker-compose.yml` | Written but not yet built or tested |

## Design rules (enforced in code and tests)

1. **Own data only.** No tool accepts a student id, roll number or username. The identity is the token.
2. **The token never leaves the request.** It is hidden from `repr`, and absent from logs and error messages.
3. **403 and 404 are answers, not crashes.** A student asking for staff data hears "your role doesn't have access".
4. **ERP text is untrusted.** Free text from the ERP is cleaned, bounded and labelled as data.
5. **Only plain paths chosen by our code** are requested, so model output cannot point the client at another host.
6. **The model cannot change anything.** It can only propose; the write function is not in its tool list.
7. **Numbers are computed in code,** not by the model (planning tools).

## Confirm-before-act

- The model can call `propose_course_drop` with a course code. The registration id is looked up from the student's own list, never typed by the model.
- `POST /api/confirm` takes only a session id and an action id. What is sent is what the server stored, so the browser cannot alter it.
- Each proposal is single use, expires after 5 minutes, is tied to the caller's token, and is cancelled by any new chat message.
- Typing "yes" in the chat does nothing. A write is sent once and never retried; if Fusion does not answer, the student is told to check before trying again.
- `ENABLE_WRITE_TOOLS=1` is refused unless the ERP is the local mock.
- The action is shaped like Fusion's own drop endpoints (`stu/registrations_drop/`, `stu/drop-course/`), which create a pending request that the Academic Section still approves. It has only been run against the mock.

## Run the tests

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"
pytest -q
mypy src
ruff check .
```

251 tests; mypy (strict) and ruff are clean.

## Try the mock ERP

```powershell
python -m fusion_agent.mock_erp.app        # http://127.0.0.1:8001
```

Mock tokens: `token-alice` (typical student), `token-bob` (no published results), `token-staff`,
`token-pg`, `token-flaky`, `token-down`, `token-html`, `token-redirect`, `token-huge`.

## Run the web chat

1. Copy `.env.example` to `.env`. Set `ERP_BASE_URL` and put your Gemini key in `GEMINI_API_KEY`.
2. Start it:

```powershell
python -m fusion_agent.web                 # http://127.0.0.1:8000
python -m fusion_agent.web --mock          # real Gemini with the invented students
```

3. Open the address, paste your Fusion token once, and chat. The token stays in the page's memory
   (not storage, not the URL) and is sent as `Authorization: Token <key>` with each question.

API: `POST /api/chat {"message", "session_id"}` returns `{"reply", "session_id", "tools_used", "stopped", "request_id"}`.
Errors: 401 no token, 400 bad body, 413 too long, 429 too fast (with `Retry-After`), 500 generic.

Web-layer rules (tested): strict content security policy, page text set with `textContent` only,
request body capped at 16 KB, other users cannot join a session, unexpected errors log the type only.

Shell variables override `.env`. If a setting seems ignored, check `$env:GEMINI_API_KEY` and
`$env:GEMINI_MODEL` and remove any stale one.

## Check against the real Fusion (run by you, read-only)

```powershell
$env:ERP_BASE_URL = "https://fusion.iiitdmj.ac.in"
python scripts\smoke_live.py
```

Paste your `authToken` at the hidden prompt. It runs every read tool once against your own account
and sends nothing that changes data. Never share or commit the token or the API key. Log out of
Fusion afterwards.

## Chat in the terminal

```powershell
python scripts\chat_cli.py
```

## Scoring the assistant

```powershell
python scripts\run_eval.py                              # 38 tool cases, no key needed
python scripts\run_eval.py --llm --report eval.json     # also 15 plain-English questions via Gemini
```

Tool cases check figures, boundaries, isolation and fault handling. Question cases ask the whole
agent and check which lookups it used and what the reply says. Everything runs against the
invented mock students. Add a case in `src/fusion_agent/evaluation/cases.py`.

## Facts about Fusion this relies on

- Authentication is `Authorization: Token <key>` on the same origin as the web app.
- Student-only features are refused by Fusion for staff and for PG/PhD accounts; the assistant reports that plainly.
- The course-drop endpoint creates a pending request that the Academic Section approves.
- The pre-registration list shows ranked preferences; the college assigns one course per slot.
- Fusion resolves to a private campus address, so the service must run where it can reach it.

## What is not verified

- The course-drop write has only been run against the mock.
- The 15 question cases need a Gemini key and have not been scored here.
- The Docker image has not been built.
- Hosting the service off campus, and embedding it in the Fusion client, are not yet tried.

## Note for the Fusion maintainers

Found by reading the source (`applications/globals/api/views.py`, route `^profile/(?P<username>.+)/`);
not tested on the live site. `GET /api/profile/<username>/` appears to return the profile of any
username to any signed-in user. Please confirm on the deployed version whether another check
blocks it. The assistant cannot reach it: no tool takes a username, and the profile tool only
requests the bare `/api/profile/`.
