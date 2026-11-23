# Threat model: fusion-agent

Scope: the web service (`src/fusion_agent/web`), the agent loop, the tools and the model
adapter. Written 19 Nov 2026. "Tested" means a named automated test fails if the rule breaks.

## What we protect

| Asset | Why it matters |
|---|---|
| The student's Fusion token | Anyone holding it is that student in Fusion |
| The student's academic data | Credits, CGPA, profile |
| The Gemini API key | Costs money; can be abused if leaked |
| The integrity of Fusion records | A wrong write (e.g. a course drop request) is hard to undo |

## Trust boundaries

```
Browser  --token in header-->  fusion-agent  --token in header-->  Fusion ERP
                                    |
                                    +--tool results (student data)--> Google Gemini
```

The agent acts **as the student**. Fusion decides what that student may see; the agent adds
no extra access of its own.

## Threats and what stops them

| # | Threat | Defence | Test |
|---|---|---|---|
| 1 | Model tricked into reading another student's data | No tool takes an id or username; every ERP call is scoped by the token | `test_the_model_cannot_aim_a_tool_at_another_student`, `test_tool_takes_no_arguments_...` |
| 2 | Prompt injection via text stored in Fusion (announcements, remarks, profile text) | Tool output is cleaned, size-capped and labelled "data, never instructions"; the tools are read-only, so a hijacked model has nothing dangerous to reach | `test_guard.py`, `test_text_from_a_tool_is_sanitised_...` |
| 3 | Model makes a change without consent | Model only has a *propose* tool. The function that writes is not in its tool list; only `POST /api/confirm`, a person's button click, runs it | `test_the_executor_is_invisible_and_uncallable_by_the_model` |
| 4 | Typing "yes" in the chat confirms | Chat text never confirms; only the endpoint does | `test_typing_yes_in_chat_does_not_send_anything` |
| 5 | Replay, double-click or guessing of a confirmation | Single use, random id, 5-minute expiry, bound to the token that created it, any new message cancels | `test_actions.py` (replay, guess, expiry, other user, cancel) |
| 6 | Browser tampers with what gets submitted | Confirm takes only ids; arguments are the ones stored server-side | `test_client_cannot_change_what_gets_sent` |
| 7 | A write repeated after a timeout | Writes are sent exactly once, never retried; the person is told to check Fusion | `test_when_fusion_does_not_answer_the_write_is_sent_once_not_retried` |
| 8 | Token leaks through logs or errors | Token is a function argument, hidden from `repr`; logs hold a short keyed hash of it, never the token or the message text | `test_logs_never_contain_tokens_or_what_the_person_typed` |
| 9 | One user reads another's conversation | Server-side sessions bound to a keyed hash of the token; a wrong owner looks exactly like an unknown id | `test_another_users_token_cannot_join_my_session` |
| 10 | Model output used for XSS | Page sets text with `textContent` and builds bold/bullets from DOM nodes; strict CSP (no inline script) | `test_ui_script_never_uses_innerhtml_or_storage`, `test_pages_and_security_headers` |
| 11 | Request redirected to another host (SSRF) | Client accepts only plain paths chosen by our code; full URLs refused; redirects not followed | `test_client.py` |
| 12 | Flooding / cost abuse | 16 KB body cap, 2,000-char input cap, 20 requests/min per user, step and call limits per question | `test_rate_limit_...`, `test_oversized_...` |
| 13 | Write tools reaching the real ERP by accident | `ENABLE_WRITE_TOOLS=1` refuses to start unless the ERP is the local mock | manual check in `docs/RUNBOOK.md` |
| 14 | Model outage or overload | Fallback models; friendly reply; no stack traces or provider text shown | `test_model_outage_is_a_friendly_answer_...` |

## Known gaps (be upfront about these)

1. **Student data goes to Google.** Whatever a tool returns (name, roll number, department,
   credits, CGPA) is sent to the Gemini API so it can write the answer. The profile tool
   drops contact details and date of birth. A college deployment needs a decision on this
   (Google's terms for the API tier used, or a self-hosted model).
2. **The standalone page asks the student to paste their token.** That is a demo
   convenience. In production the agent should be embedded in the ERP front end, which
   already holds the token, so students never handle it.
3. **No HTTPS in the app.** It must sit behind a TLS reverse proxy; the token is in a header
   on every request. The server warns if bound beyond localhost.
4. **Memory-only sessions and rate limits.** One worker process only (the Dockerfile does
   this). A restart drops conversations. Scaling out needs a shared store (e.g. Redis).
5. **Rate limiting is per user, not per IP.** Someone with many tokens is not slowed.
6. **Token validity is learned from the first tool call.** A dead token still costs one model
   call before the user hears "sign in again".
7. **Prompt injection is reduced, not eliminated.** The structural defences (read-only tools,
   no ids, human confirmation) matter more than the text filter.
8. **Not yet run live:** the web page with Gemini against the real ERP end to end under load;
   the Dockerfile has not been built.

## Finding in the existing ERP (for its maintainers)

`GET /api/profile/<username>/` (`globals/api/views.py`, `profile`) looks like it returns any
user's profile to any signed-in user. Read from source only; not tested on the live site.
The agent never builds that URL.
