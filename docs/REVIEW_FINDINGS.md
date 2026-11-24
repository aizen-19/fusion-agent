# Security review findings: status

Review of commit `0a30066`, 23 Nov 2026. Updated as work lands. "Fixed" means a code change with a
test. "Open" means not done yet. "Needs decision" means people must decide, not code.

| # | Finding | Severity | Status | Notes |
|---|---|---|---|---|
| 1 | Students paste their full Fusion token | Critical | Open | Closed only by the integration design |
| 2 | "Read-only" is a promise in our code, not enforced by Fusion | Critical | Open | Gateway allow-list enforced by Fusion |
| 3 | Any role's token is accepted | Critical | Open | Tickets for students only; interim role check planned |
| 4 | Teaches users to paste tokens elsewhere | High | Open | Needs the design plus an announcement |
| 5 | A leaked token works for up to 8 hours | High | Open | Tickets last about a minute |
| 6 | Write action already written | High | Open | Planned: remove from the shipped build |
| 7 | Already run against production; notes disagree | High | Open | Planned: mark `smoke_live.py` developer-only, align notes |
| 8 | Model can be steered by text from Fusion | Medium | Mitigated | Guard exists; cannot be reduced to zero |
| 9 | No plan for who runs it | Medium | Needs decision | Owner, hosting, HTTPS, retention |
| 10 | Student data goes to Google Gemini | Critical | Needs decision | Test only with invented data until a campus model or approval |
| 11 | Chat history kept on the server | Medium | Open | Memory only, 30 minutes; state it and get it approved |
| 12 | No consent step | Medium | Open | Notice on the chat page; wording needs approval |
| 13 | "Am I on track?" fails for many students | High | **Fixed** | `_soft` now goes through `Tool.run`; tests for PG and every failure kind |
| 14 | Can state a CGPA or deadline confidently and be wrong | Medium | Open | Planned: number check and source line |
| 15 | Raw backend messages reach students | Low | **Fixed** | Read tools show a plain message; actions still show Fusion's reason |
| 16 | Misleading message for PG and PhD students | Low | **Fixed** | "Fusion only offers this to UG students" |
| 17 | Graduation maths assumes 8 semesters | Low | Open | Needs a reliable programme field; warning planned |
| 18 | PhD students with unannounced results get "no results" | Low | **Fixed** | Message now explains that only published results show |
| 19 | Depends on 16 internal Fusion endpoints | Medium | Open | Planned: contract test; integration reduces drift |
| 20 | Relies on calendar event names | Low | Open | Planned: match by meaning, not exact name |

Test count: 267. ruff and mypy are clean. The 38 tool evaluation cases still pass.
