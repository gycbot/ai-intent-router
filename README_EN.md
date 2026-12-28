# ai-intent-router

> **Stop burning tokens on 5-round vague rewrites—and stop wasting expiring quota on random busywork.**
> A **zero-token, 100% model-agnostic** 3-stage efficiency kit for AI Agents: **Intent & Quota Router + 5-Question Intent Decoder + Anti-Fluff Completion Gate**.

[中文文档](README.md) | English

![Architecture Comparison](assets/arch-compare.png)

## Why This Exists

Most people paying for top-tier AI plans lose out at both ends:
1. **Under-spending on vague requests**: Picking a light model to "save quota" triggers 4–5 rounds of rework. Every round re-reads the entire conversation context—costing **more** tokens and far more time than using a deep model once.
2. **Panic-burning expiring quota**: Throwing random topics at AI before reset produces disposable essays nobody uses tomorrow.
3. **Blindly toggling Max Thinking**: Thinking longer inside a narrow literal framing only produces a longer weekly plan or SOP with zero shipped artifacts.

## 3-Stage Architecture (Model-Agnostic)

1. **Pre-Execution Router (`ai-intent-router`)** — Local millisecond classification using 3 inputs: request complexity, remaining quota & hours-to-reset per tier, and recent unfinished/reworked tasks. Maps cleanly to `light` / `main` / `deep` slots (Qwen, DeepSeek, Claude, Gemini, Ollama, GPT—anything).
2. **5-Question Decoder (`prompts/five-question-decoder.md`)** — Rewrites the problem before acting: *Trigger → Real Goal → Hidden Gaps → 1–3 Leverage Actions → Immediate First Wave*.
3. **Zero-Island Rules & Anti-Fluff Gate (`ai-intent-gate`)** — Wires rules into `AGENTS.md` and `.cursor/rules/`, and blocks fake completions that only deliver a cron job, weekly plan, or empty SOP without a verified artifact path.

## One-Line Install

Requires Python 3.9+ (zero third-party dependencies):

```bash
curl -fsSL https://raw.githubusercontent.com/gycbot/ai-intent-router/main/install.sh | bash
```

Install and initialize your current project (`AGENTS.md`, `.cursor/rules/ai-intent-router.mdc`, `INTENT_CARD.md`):

```bash
curl -fsSL https://raw.githubusercontent.com/gycbot/ai-intent-router/main/install.sh | bash -s -- --init-project .
```

## Quick Start

```bash
# Run built-in tests (20 router cases + 8 gate cases)
ai-intent-router --selftest
ai-intent-gate --selftest

# Route with quota + history awareness
ai-intent-router "Optimize our video retention and subtitle pipeline" \
  --quota-json examples/quota.example.json \
  --history-file examples/history.example.jsonl

# Validate your 5-question intent card before closing
ai-intent-gate INTENT_CARD.md
```

## Configure Any Model Stack

Edit `~/.config/ai-intent-router/models.json`:

```json
{
  "none": "no-llm",
  "light": "qwen-flash",
  "main": "deepseek-v3",
  "deep": "claude-opus"
}
```

Or override via environment variable `INTENT_ROUTER_MODELS_JSON`.

## License

[MIT](LICENSE)
