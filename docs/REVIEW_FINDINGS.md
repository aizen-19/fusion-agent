# Security review findings: status

Review of commit `0a30066`, 23 Nov 2026. Updated as work lands. "Fixed" means a code change with a
test. "Open" means not done yet. "Needs decision" means people must decide, not code.

**Scope since 6 Dec 2026** (see `DECISION.md`): the project is a personal project that never
touches production Fusion, real student data or real tokens. Findings that are about a
production deployment (1 to 5, 9 to 12) are therefore **not applicable while it stays that
way**; they would all have to be closed before anyone proposed deployment. They are kept in the
table so that nothing is forgotten.

| # | Finding | Severity | Status | Notes |
|---|---|---|---|---|
| 1 | Students paste their full Fusion token | Critical | Not applicable | Closed only by the integration design |
| 2 | "Read-only" is a promise in our code, not enforced by Fusion | Critical | Not applicable | Gateway allow-list enforced by Fusion |
| 3 | Any role's token is accepted | Critical | Not applicable | Tickets for students only; interim role check planned |
| 4 | Teaches users to paste tokens elsewhere | High | Not applicable | Needs the design plus an announcement |
| 5 | A leaked token works for up to 8 hours | High | Not applicable | Tickets last about a minute |
| 6 | Write action already written | High | **Fixed** | Write tool and `ENABLE_WRITE_TOOLS` removed from `src/`; demo moved to `examples/`; `test_shipped_build_is_read_only.py` |
| 7 | Already run against production; notes disagree | High | **Fixed** | `smoke_live.py` removed; settings refuse the production host (tests); notes aligned |
| 8 | Model can be steered by text from Fusion | Medium | Mitigated | Guard exists; cannot be reduced to zero |
| 9 | No plan for who runs it | Medium | Not applicable | Owner, hosting, HTTPS, retention |
| 10 | Student data goes to Google Gemini | Critical | Not applicable | Test only with invented data until a campus model or approval |
| 11 | Chat history kept on the server | Medium | Not applicable | Memory only, 30 minutes; state it and get it approved |
| 12 | No consent step | Medium | Not applicable | Notice on the chat page; wording needs approval |
| 13 | "Am I on track?" fails for many students | High | **Fixed** | `_soft` now goes through `Tool.run`; tests for PG and every failure kind |
| 14 | Can state a CGPA or deadline confidently and be wrong | Medium | **Fixed** (reduced) | `agent/verify.py` checks every figure in a reply against this conversation's tool results; unmatched figures and a "from your Fusion record" line are shown under the reply. Small whole numbers (0 to 9) are not checked. |
| 15 | Raw backend messages reach students | Low | **Fixed** | Read tools show a plain message; actions still show Fusion's reason |
| 16 | Misleading message for PG and PhD students | Low | **Fixed** | "Fusion only offers this to UG students" |
| 17 | Graduation maths assumes 8 semesters | Low | **Fixed** (reduced) | Fusion gives no programme length, so cases that look wrong (past semester 8, credits left in semester 8, a very high load) give a warning instead of confident maths; the assumption is always stated |
| 18 | PhD students with unannounced results get "no results" | Low | **Fixed** | Message now explains that only published results show |
| 19 | Depends on 16 internal Fusion endpoints | Medium | Open | Planned: contract test; integration reduces drift |
| 20 | Relies on calendar event names | Low | Open | Planned: match by meaning, not exact name |


## Risks of the redesigned integration (reviewer, 6 Dec 2026)

Not built. Listed so they are on record if the institute ever reopens the question.

| # | Severity | Risk | Design response if reopened |
|---|---|---|---|
| 1 | Critical | Gateway shows one student another student's data | Student taken only from the ticket, never from a roll number in the request; test with two students |
| 2 | Critical | Chat widget runs injected code (cross-site scripting) | Render replies as plain text only (the current page already uses `textContent`); add a test |
| 3 | High | Student data sent to Google Gemini | Campus-hosted model or institute agreement; free key not acceptable |
| 4 | High | Agent server compromised | Runs outside Fusion; needs patching, monitoring, no stored history |
| 5 | Medium | Tickets stolen | About one minute, single-use, read-only |
| 6 | Medium | Students tricked into issuing tickets from another site | Origin check and CSRF protection on the ticket endpoint |
| 7 | Medium | Model steered by text from Fusion | Guard, no write tools, number check |
| 8 | Medium | Chat logs leak | Store nothing, or a short stated period |
| 9 | Medium | Overload of Fusion | Rate limits, caching, concurrency caps |
| 10 | Medium | Unmaintained after the student leaves | Named owner, switch-off ability |


## Independent review (9 Dec 2026)

A second reviewer ran the code (351 tests passed) and then tried to break it. Each item was
checked against the code here before anything was changed.

| # | Severity | Finding | Checked | Status |
|---|---|---|---|---|
| R1 | High | A reply arriving after sign-out or New chat is shown to the next person on the browser | By reading, then a browser test | **Fixed**: replies for an older conversation are dropped and the request is aborted (`tests/js/stale_reply.js`) |
| R2 | High | Any non-empty token reaches the model before Fusion has checked it | By reading | **Fixed**: one cheap Fusion call first (remembered 60 s); failed sign-ins limited per address; a refused token loses its stored conversations |
| R3 | High | Students share one cookie jar | Suspected, not proven (Fusion's behaviour was not run) | **Fixed** whatever Fusion does: the client accepts and sends no cookies (test with a server that sets one) |
| R4 | High | Threads tied up by slow questions; no overall limit | By reading | **Reduced**: 6 questions at once, then "busy"; a second message in the same chat gets 409, not a parked thread; one 90 s deadline checked between steps. A single slow model call can still pass it; no load test |
| R5 | High | Provider error text, which can quote the prompt, reaches logs | By reading | **Fixed**: the provider's wording is used only to classify an error and is never kept; model-made tool names are logged as "unknown" |
| R6 | Medium | Model responses were buffered whole; redirects were followed | By reading | **Fixed**: streamed with a size cap, redirects refused, connection closed (tests for both clients) |
| R7 | Medium | Rate-limit table kept idle callers and rescanned itself | By reading | **Fixed**: timed sweep and a hard cap |
| R8 | Medium | CGPA looked at only the newest 3 semesters | Reproduced by reading the code and a test | **Fixed**: up to 12; says so when it did not look at everything |
| R9 | Medium | SPI history kept the oldest 12 semesters, not the newest | Reproduced | **Fixed**: newest 12 shown, with a note about older ones |
| R10 | Medium | A figure from the wrong place passes the check (an SPI reported as the CGPA, two dates swapped) | Reproduced | **Not fixable by this check.** It only knows numbers. Documented in the threat model; read official figures from tool fields |
| R11 | Medium | An odd model reply (`message` as text) gave a generic 500 | Reproduced | **Fixed**: a typed model error |
| R12 | Medium | Unreadable tool arguments ran as an empty call | Reproduced | **Fixed**: the call is refused as a bad model response |
| R13 | Low | Terminal chat showed no notice line | By reading | **Fixed** |
| R14 | Low | Runbook and health check were stale (old demo, `actions` field) | By reading | **Fixed**; `/readyz` added |
| R15 | Low | Docker: gunicorn heartbeat on a read-only filesystem, port mismatch, floating dependencies | By reading; **never built** | **Changed, still untested**: `/dev/shm`, port from `WEB_PORT`, `tmpfs`, `requests>=2.32.4`. No lock file or image digest yet |
| R16 | Low | "14 December 2026" flagged as "12" | **Not reproduced** with the formats tried | Open; needs the reviewer's exact input |

Not checked by either reviewer or by us: real Fusion authorisation and cookie behaviour, live
Gemini or Ollama behaviour under load, the Docker build, and 50 simultaneous users.
