# Fusion integration design (proposal for review)

Status: **not going ahead** (reviewer's conclusion, 6 Dec 2026; see `DECISION.md`). Kept as a record
in case the institute ever reopens the question. It was a proposal, written from reading Fusion's source, not from running inside the Fusion
backend. The Fusion maintainers must confirm that it fits their structure before anyone builds it.

## Goal

Answer students' questions about their own academic data **without the student's Fusion token
ever leaving Fusion**, and **without the chat holding Fusion's web workers while a language model
thinks**. This answers findings 1 to 5 of the 23 Nov 2026 security review and its recommendation 5
("any future assistant has to run inside Fusion, so no token leaves it").

## The idea in one paragraph

Fusion keeps doing what it already does: it signs the student in and knows who they are. For each
question it hands the browser a **chat ticket**: a small signed note, valid for about a minute,
that says only "this question is from student X". The browser sends the question and the ticket to
the **agent service**. The agent service runs the language model. When the model wants data, the
agent service asks Fusion's **tool gateway** to run a named read-only tool, showing the ticket.
Fusion checks its own signature, runs the tool **as that student**, and returns the result. The
agent service never sees a Fusion token and cannot read anything the ticket does not cover.

## Flow

1. The student is signed in to Fusion in the browser, as usual.
2. The student types a question. The browser calls Fusion: `POST /api/agent/ticket/` with the
   normal Fusion login. Fusion checks the login and that the user is a student, then returns a
   ticket. This call is cheap and does no model work.
3. The browser sends `{message, ticket}` to the agent service (reached through the same site name,
   for example `/agent/chat`, so no extra cross-site setup is needed).
4. The agent service checks the ticket's signature and expiry, then runs the model loop.
5. For each tool call, the agent service calls Fusion's tool gateway:
   `POST /internal/agent/tools/<tool_name>/` with the ticket and its own service key, over the
   internal network only.
6. Fusion verifies the service key and the ticket, checks `<tool_name>` is on the read-only
   allow-list, runs it as the ticketed student, and returns JSON.
7. The agent service writes the answer and returns it to the browser.

## The chat ticket

| Field | Meaning |
|---|---|
| `sub` | the student's Fusion user id (set by Fusion, never by the browser) |
| `role` | `student` (Fusion refuses to mint tickets for other roles) |
| `iat`, `exp` | issued-at and expiry, about 60 seconds apart |
| `jti` | a random id; the gateway refuses a ticket once its question has finished |
| `aud` | `fusion-agent`, so the ticket is useless anywhere else |

It is signed by Fusion with a key only Fusion holds (an asymmetric signature, so the agent service
can verify tickets but cannot create them). **It is not a Fusion login token**: it cannot call any
Fusion page or API, only the tool gateway, and only for a minute. A stolen ticket therefore allows
at most a few read-only lookups for one student for one minute.

## What the Fusion team would need to add (small)

1. `POST /api/agent/ticket/`: authenticated as normal, student-only, rate limited, returns a ticket.
2. `POST /internal/agent/tools/<name>/`: not reachable from the internet; checks the service key
   and ticket; runs one tool from a fixed allow-list **as the ticketed user**; read-only.
3. The tool functions themselves. They are the 18 read tools. Inside Fusion they can call the
   existing view or model code directly instead of going through HTTP, which is faster and uses the
   exact same permission checks as the dashboard.
4. A rule in the web server that routes `/agent/` to the agent service.
5. Logging: ticket issued, tool called, user id, tool name, status. No question text, no answers.

## Why it will not slow Fusion down

| Concern | How it is handled |
|---|---|
| Model calls take several seconds | They happen in the agent service. Fusion's workers are used only for the ticket call and for each short tool call, never while the model is thinking. |
| 300 students chatting at once | The agent service scales on its own hardware, separate from Fusion. Fusion sees small, quick requests. |
| One user flooding the system | Per-student limits at the ticket endpoint (for example 20 questions a minute), a cap of about 8 tool calls per question, and a global cap on concurrent tool calls. |
| Repeated lookups | Shared data, such as the academic calendar, is cached for a few minutes. Personal data is cached for 30 to 60 seconds per student at most. |
| Fusion having a bad day | The gateway returns a clear "busy" answer when over its cap, and the agent service stops calling after repeated failures (a circuit breaker) and tells the student to try later. |
| Heavy reads | Tool reads can use a read replica of the database if the college has one. |

## Security properties

| Review finding | Result with this design |
|---|---|
| 1, 2 Full token, "read-only" only promised | The agent service holds no Fusion token. The gateway can only run allow-listed read-only tools, and Fusion enforces that. |
| 3 Any role accepted | Fusion mints tickets for students only. |
| 4 Teaches users to paste their token | Nothing is pasted. |
| 5 A leaked token works for 8 hours | Nothing long-lived leaves Fusion. A leaked ticket lasts about a minute and is read-only. |
| 6 Write action written | Not included. The allow-list has no write tool. |
| 10 Data to Google | The agent service uses a campus-hosted model, or the institute approves a hosted one. |

## What stays the same, and what changes in this repository

Stays: the agent loop, the injection guard, the planning maths, the prompts, the evaluation
harness, the mock ERP, the tests, the documents.

Changes: the tool layer talks to a backend interface instead of Fusion over HTTP with a token. One
implementation will call the gateway with a ticket. The mock ERP gains a matching gateway so the
whole flow can be tested end to end with no real data. The paste-your-token page goes away.

## Residual risks (still true with this design)

- The student's data still reaches whichever model runs the loop.
- A bug in the new Fusion endpoints would be inside the main app, so they need review and tests.
- The model can still misread or misstate figures, and text from Fusion can still try to steer it.
  The guard and the number check reduce this; they cannot remove it.
- Fusion's internal changes can break tools; tests in the same repository would catch most of them.
- The college must name an owner, hosting, retention and consent wording.

## Questions for the Fusion maintainers

1. Is this shape acceptable, or would they prefer the agent as a Django app inside the backend?
2. Which signing mechanism and key storage do they prefer for tickets?
3. Can the tools call existing view or model code directly, or only the HTTP views?
4. Is there a read replica, and what request rates are acceptable on a busy day?
5. Where should the chat widget live in the React client, and who reviews that change?
6. Is a campus GPU available for the model?
