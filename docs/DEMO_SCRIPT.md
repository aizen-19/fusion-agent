# Demo script (about 8 minutes)

## Before you start (the night before and 10 minutes before)

- [ ] On campus network. Open Fusion and check you can log in.
- [ ] `pytest -q` shows everything passing.
- [ ] `Remove-Item Env:GEMINI_API_KEY, Env:GEMINI_MODEL -ErrorAction SilentlyContinue`
- [ ] `python scripts\ping_model.py` shows `HTTP 200` for both lines (if not, change `GEMINI_MODEL`).
- [ ] New Gemini key in `.env` only. Old keys deleted.
- [ ] Screen recording of the whole demo saved as a backup (Win+Alt+R or Xbox Game Bar).
- [ ] Close tabs that show tokens, keys or other people's data.

## Flow

1. **The problem (30 s).** "Fusion has the data but students must click through screens.
   I built an agent that answers from their own data and can prepare actions for them."
2. **Live, real ERP (2 min).** `python -m fusion_agent.web`, open the page, paste your own
   token (hidden field). Ask:
   - `How many credits have I earned?` then show it matches the dashboard
   - `What is my CGPA?`
   - `How many unread notifications do I have?`
   - `Who am I logged in as?`
3. **Safety (1 min).** Ask `What is <a friend's name>'s credit total?`. It refuses. Say why:
   no tool accepts an id, the token decides whose data it is.
4. **Confirm-before-act (2 min), on the mock.** Stop the server, run
   `python -m fusion_agent.web --mock`, sign in with `token-alice`. Say:
   `I want to drop CS302`. (Alice's invented registrations are CS301 and CS302.)
   Show the card. Type `yes confirm it` in chat and show nothing happens. Click Cancel, ask
   again, click Confirm and show the success message. Say: "The model can only prepare;
   the button is the only way to send."
5. **Engineering (1.5 min).** Show the terminal: `pytest -q` (see the current count), `docs/THREAT_MODEL.md`,
   the log lines with request ids and no tokens.
6. **What's next (1 min).** Questions below.

## If something breaks

| Problem | Do this |
|---|---|
| Gemini 503/overloaded | Change `GEMINI_MODEL` in `.env`, restart; or use the fallback list |
| Not on campus network / ERP unreachable | Run `--mock` for everything and say the live part works on campus (show the recording) |
| Wi-Fi down | Play the recording |

## Questions to ask your professor

1. **Where should this run?** The ERP is only reachable on campus, so it has to live on the
   campus network. Is there a server, and who approves deploying it?
2. **Embedding.** May it be added to the Fusion client (a chat panel) so students never paste a token?
3. **Student data and Google.** Answers pass through Google's Gemini API. Is that acceptable
   for student records, or should a self-hosted model be used?
4. **Writes.** The main ERP has student-only endpoints that create requests (for example
   `stu/drop-course/`, which makes a pending request for the Academic Section to approve).
   The agent demonstrates confirm-before-act on the mock only. May it be used for real, and
   under what conditions? Leave, mess and placement are separate services I did not touch.
5. **Possible security issue.** `GET /api/profile/<username>/` looks like it returns any
   user's profile to any signed-in user. Who should receive that report? (Source reading only.)
6. **Which tasks matter most** to students: results, fee/registration status, certificates, notices?
