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
