# CLAUDE.md snippet — ai-intent-router

AI Model + Context = Output.

For every non-chat request:

1. Classify it with `ai-intent-router "<request>"`.
2. Think in the order given by `reasoning_chain.steps`.
3. Execute in the order given by `action_chain.steps`.
4. Keep the targeted prompt skeleton in view:
   - Background: who this is for, and what is stuck now.
   - Constraints: length, format, what must stay untouched.
   - Acceptance criteria: what counts as done, as a checklist.
5. To paste the whole context into any model, run:
   `ai-intent-router "<request>" --emit-prompt`
6. Close only after a real artifact exists and `ai-intent-gate INTENT_CARD.md` passes.

Model slots `light` / `main` / `deep` are mapped in `~/.config/ai-intent-router/models.json`. Any model works.
