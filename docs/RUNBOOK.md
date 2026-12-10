# Runbook: fusion-agent

## Settings (environment or `.env`; real environment variables win over the file)

| Name | Default | Meaning |
|---|---|---|
| `ERP_BASE_URL` | required | Origin only. Local mock by default (`http://127.0.0.1:8001`); the production Fusion host is refused |
| `ERP_ALLOW_INSECURE_HTTP` | 0 | 1 only for the local mock |
| `ERP_TIMEOUT_SECONDS` / `ERP_MAX_RETRIES` / `ERP_MAX_RESPONSE_BYTES` | 10 / 2 / 1000000 | ERP call limits |
| `LLM_PROVIDER` | optional | `gemini` (default) or `openai_compat` for a local server (then set `LLM_BASE_URL`, `LLM_MODEL`, optional `LLM_API_KEY`) |
| `GEMINI_API_KEY` | required for `gemini` only | Google AI Studio key. Never commit or paste it anywhere |
| `GEMINI_MODEL` | `gemini-flash-lite-latest` | First model tried |
| `GEMINI_FALLBACK_MODELS` | empty | Comma-separated, tried in order on overload |
| `LLM_TIMEOUT_SECONDS` | 30 | Per model call |
| `WEB_HOST` / `WEB_PORT` | 127.0.0.1 / 8000 | Where it listens |
| `LOG_LEVEL` | INFO | |
| `OLLAMA_KEEP_ALIVE` (Ollama's own setting, not ours) | 5m | Set to `60m` so a local model stays loaded between questions |

## Run it

- Tests: `pip install -e ".[dev]"` then `pytest -q`, `mypy src examples`, `ruff check .`
- Terminal chat on the real ERP (campus network): `python scripts/chat_cli.py`
- Web chat on the real ERP: `python -m fusion_agent.web`
- Demo with invented students (read-only tools): `python -m fusion_agent.web --mock`
- Course-drop confirm demo (mock only, not in the shipped build): `python examples/confirm_before_act/run_demo.py`
- Container (not yet built or tested): `docker compose up --build`, then put an HTTPS
  reverse proxy in front. Use exactly one worker.

The ERP resolved to a private address from a campus machine, so the service must run on the
campus network or VPN.

## Health and logs

- `GET /healthz` returns `{"status":"ok"}`: the process is alive. It checks nothing else.
- `GET /readyz` returns 200 when the ERP answers and 503 when it does not, with the number of
  questions in progress and conversations held. The model is not called, to avoid a request per probe.
- Every response has an `X-Request-ID`. Log lines carry the same id:
  - `chat req=<id> who=<8 chars> stopped=<answered|llm_error|step_limit|timeout|empty> tools=<names> ms=<n>`
  - `action req=<id> who=<8 chars> name=<action> ok=<bool> error=<code> ms=<n>`
  - `llm.retryable`, `llm.fallback`, `agent.llm_error`, `erp.unavailable`: dependency trouble
- `who` is a short keyed hash of the token, new on each restart. Logs never hold tokens,
  messages, ERP data or the API key.

## Troubleshooting

| You see | Likely cause | Do this |
|---|---|---|
| "model service isn't responding", logs `Model service error 503` | Google overloaded that model | Set another `GEMINI_MODEL`, add `GEMINI_FALLBACK_MODELS`; `python scripts/ping_model.py <model>` |
| Same, logs `ReadTimeout` | Slow model or network | Lower `LLM_TIMEOUT_SECONDS` (min 5) and rely on fallbacks |
| "model key isn't working", HTTP 401 | Bad, revoked or wrong key | Fix `.env`. **Check for a stale shell variable:** `echo $env:GEMINI_API_KEY`, then `Remove-Item Env:GEMINI_API_KEY` |
| A setting in `.env` is ignored | A shell variable of the same name | `Remove-Item Env:NAME` |
| Model returns 404 "no longer available to new users" | Retired model | `python scripts/list_models.py`, pick a current one |
| "Your Fusion session has expired" | Token dead (logged out, expired) | Sign in to Fusion again, use the new token |
| 503 `busy` from the chat | 6 questions already running on this server | Retry after 5 seconds; this is the limit working |
| 409 `still_answering` | A second message sent before the first finished | Wait for the first answer |
| "That took too long" | The question passed its 90 second deadline | Ask again or simpler; check the model server |
| "Fusion is not responding" | ERP slow/down or off campus network | Check `ERP_BASE_URL`, network/VPN |
| 429 from the page | More than 20 messages a minute | Wait for `Retry-After` seconds |

## Secrets

- If a token or key appears in a chat, screenshot or log: treat it as leaked. Keys: delete
  and recreate in Google AI Studio. Tokens: log out of Fusion (this invalidates it).
- `.env` is git-ignored. Never put real values in `.env.example`.

## Deploying for real (checklist)

1. Agree with the ERP owners where it runs and how students reach it (ideally embedded in
   the ERP front end so the token is never pasted).
2. Terminate HTTPS in front; keep the app on localhost or a private network.
3. One worker (`--workers 1 --threads 8`); see Known gaps in `THREAT_MODEL.md` before scaling.
4. Decide the policy on sending student data to Google.
5. Run `pytest -q` in CI (`.github/workflows/ci.yml`) before every release.
