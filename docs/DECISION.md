# Decision record: scope of this project

**Date:** 6 December 2026

## Decision

fusion-agent continues as a **personal project**. It is not integrated into production Fusion.

It may be run only against:

- the local mock ERP (`python -m fusion_agent.web --mock`), or
- a sandbox copy of Fusion that holds invented students (needs `ERP_ALLOW_NON_LOCAL=1`).

It must not be run with the production Fusion server, real students' data or real login tokens.

## Why

Two security reviews of the project (23 November and 6 December 2026) reached the same verdict:

1. **23 November, commit `0a30066`: do not deploy.** Students would hand a full-power Fusion
   login token to a third-party service, and student data would go to Google Gemini. Neither
   can be fixed inside the agent's own code, because Fusion cannot tell the agent's requests
   from the student's.
2. **6 December, the redesign (short-lived ticket, read-only gateway inside Fusion): do not
   integrate.** The redesign removes the critical problems but still creates a new entry point
   into the ERP. A bug in the gateway or the chat widget could expose every student's records
   or allow account takeover. Student data would still leave the institute, and someone would
   have to maintain the service permanently. The assistant repeats what students already see
   on their own Fusion pages, so the benefit does not justify the risk.

The reviewer's condition for ever reopening it: the institute specifically wants a student
assistant, assigns a named owner, and the five gates are passed in order: sandbox, security
review, data approval, pilot with consent, ownership.

## What the code now enforces

- `Settings.from_env` refuses `fusion.iiitdmj.ac.in` with no override.
- Any other machine is refused unless `ERP_ALLOW_NON_LOCAL=1` is set.
- The shipped build has no write tool; the course-drop demo lives in `examples/` (mock only).
- The live check script was removed. Tests cover all of the above.

## What this project is for

A worked example of a tool-using AI agent: bounded tools, own-data-only design, an injection
guard, confirm-before-act, an evaluation harness, a mock ERP, tests, and requirement and test
documents, together with an independent security review and the design response to it.
