<!-- ai-intent-router:start -->
## Intent Routing, Chain Selection & Anti-Fluff Protocol

AI Model + Context = Output. The model is shared; the gap is context.
Before answering a non-trivial request, fill that context instead of improvising.

1. Run `ai-intent-router "<user request>"` (optionally with `--quota-json` and `--history-file`) to select the tier (`light` / `main` / `deep`).
2. Follow the returned `reasoning_chain` (the order to think in) and `action_chain` (the steps to execute). Do not invent a different order on the fly.
3. Use `prompt_skeleton` — background, constraints, acceptance criteria — or run `ai-intent-router "<user request>" --emit-prompt` and treat that block as the working context.
4. In `STANDARD_DEEP` or `HEAVY_DEEP`, fill `INTENT_CARD.md` with the 5-Question Decoder (Trigger, Real Goal, Hidden Gaps, Leverage Actions, Immediate First Wave) before writing code or plans.
5. Deliver a real, verifiable first-wave artifact now. Never substitute a cron job, weekly plan, or SOP.
6. Before closing, run `ai-intent-gate INTENT_CARD.md` and fix any FAIL.
<!-- ai-intent-router:end -->
