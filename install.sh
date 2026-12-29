#!/usr/bin/env bash
set -euo pipefail

# ai-intent-router one-line installer
# Works both from a local git clone and via:
#   curl -fsSL https://raw.githubusercontent.com/gycbot/ai-intent-router/main/install.sh | bash
#   curl -fsSL https://raw.githubusercontent.com/gycbot/ai-intent-router/main/install.sh | bash -s -- --init-project .

REPO_SLUG="${AI_INTENT_ROUTER_REPO:-gycbot/ai-intent-router}"
BRANCH="${AI_INTENT_ROUTER_BRANCH:-main}"
RAW_BASE="https://raw.githubusercontent.com/${REPO_SLUG}/${BRANCH}"

BIN_DIR="${AI_INTENT_ROUTER_BIN_DIR:-$HOME/.local/bin}"
CONFIG_DIR="${AI_INTENT_ROUTER_CONFIG_DIR:-$HOME/.config/ai-intent-router}"
INIT_PROJECT=""

usage() {
  cat <<'EOF'
Usage: install.sh [options]

Options:
  --init-project [DIR]   Initialize AGENTS.md rule pointer, CLAUDE.md snippet, .cursor/rules/ai-intent-router.mdc,
                         and INTENT_CARD.md in DIR (default: current directory).
  --bin-dir DIR          Install CLI executables to DIR (default: ~/.local/bin).
  --config-dir DIR       Install default config to DIR (default: ~/.config/ai-intent-router).
  -h, --help             Show this help message.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --init-project)
      if [[ $# -ge 2 && "$2" != -* ]]; then
        INIT_PROJECT="$2"
        shift 2
      else
        INIT_PROJECT="."
        shift
      fi
      ;;
    --bin-dir)
      BIN_DIR="$2"
      shift 2
      ;;
    --config-dir)
      CONFIG_DIR="$2"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

# Detect whether we are running from a local repository checkout
SCRIPT_DIR=""
if [[ -n "${BASH_SOURCE[0]:-}" && -f "${BASH_SOURCE[0]}" ]]; then
  SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
fi

fetch_file() {
  local rel_path="$1"
  local dest="$2"
  if [[ -n "$SCRIPT_DIR" && -f "$SCRIPT_DIR/$rel_path" ]]; then
    cp "$SCRIPT_DIR/$rel_path" "$dest"
  else
    command -v curl >/dev/null 2>&1 || { echo "Error: curl is required for remote install." >&2; exit 1; }
    curl -fsSL "${RAW_BASE}/${rel_path}" -o "$dest"
  fi
}

command -v python3 >/dev/null 2>&1 || { echo "Error: python3 (>=3.9) is required." >&2; exit 1; }

mkdir -p "$BIN_DIR" "$CONFIG_DIR" "$CONFIG_DIR/lib"

echo "==> Installing CLI commands to $BIN_DIR ..."
fetch_file "scripts/intent_router.py" "$BIN_DIR/ai-intent-router"
fetch_file "scripts/check_intent_gate.py" "$BIN_DIR/ai-intent-gate"
fetch_file "scripts/memory.py" "$CONFIG_DIR/lib/memory.py"
fetch_file "scripts/state.py" "$CONFIG_DIR/lib/state.py"
chmod +x "$BIN_DIR/ai-intent-router" "$BIN_DIR/ai-intent-gate"

echo "==> Installing default config and prompt to $CONFIG_DIR ..."
if [[ ! -f "$CONFIG_DIR/models.json" ]]; then
  cat > "$CONFIG_DIR/models.json" <<'EOF'
{
  "none": "no-llm",
  "light": "qwen-flash",
  "main": "deepseek-v3",
  "deep": "claude-opus"
}
EOF
  echo "    Created $CONFIG_DIR/models.json (edit anytime to map your own models)"
else
  echo "    Kept existing $CONFIG_DIR/models.json"
fi

fetch_file "prompts/five-question-decoder.md" "$CONFIG_DIR/five-question-decoder.md"
fetch_file "templates/INTENT_CARD.md" "$CONFIG_DIR/INTENT_CARD.md"
fetch_file "templates/AGENTS.snippet.md" "$CONFIG_DIR/AGENTS.snippet.md"
fetch_file "templates/CLAUDE.snippet.md" "$CONFIG_DIR/CLAUDE.snippet.md"

if [[ -n "$INIT_PROJECT" ]]; then
  mkdir -p "$INIT_PROJECT"
  PROJ_DIR="$(cd "$INIT_PROJECT" && pwd)"
  echo "==> Initializing project at $PROJ_DIR ..."

  AGENTS_FILE="$PROJ_DIR/AGENTS.md"
  MARKER="<!-- ai-intent-router:start -->"
  if [[ -f "$AGENTS_FILE" ]] && grep -qF "$MARKER" "$AGENTS_FILE"; then
    echo "    AGENTS.md already contains ai-intent-router rule pointer (skipped)"
  else
    cat >> "$AGENTS_FILE" <<'EOF'

<!-- ai-intent-router:start -->
## Intent Routing & Anti-Fluff Execution Protocol

AI Model + Context = Output. The model is shared; the gap is context.

Before acting on any non-trivial user request:
1. Run `ai-intent-router "<user request>"` (optionally with `--quota-json` and `--history-file`) to select the right tier (`light` / `main` / `deep`).
2. Follow the returned `reasoning_chain` (thinking order) and `action_chain` (execution steps).
3. Use `prompt_skeleton` (background / constraints / acceptance criteria), or run `ai-intent-router "<user request>" --emit-prompt` for a copy-paste context block.
4. In `STANDARD_DEEP` or `HEAVY_DEEP` mode, fill `INTENT_CARD.md` using the 5-Question Decoder (Trigger, Real Goal, Hidden Gaps, Leverage Actions, Immediate First Wave) before writing code or plans.
5. Deliver a real, verifiable first-wave artifact right now—never substitute a cron job, weekly plan, or SOP for immediate execution.
6. Before closing, run `ai-intent-gate INTENT_CARD.md` and fix any FAIL before replying.
<!-- ai-intent-router:end -->
EOF
    echo "    Updated $AGENTS_FILE"
  fi

  mkdir -p "$PROJ_DIR/.cursor/rules"
  cat > "$PROJ_DIR/.cursor/rules/ai-intent-router.mdc" <<'EOF'
---
description: Model-agnostic intent routing, 5-question decoding, and anti-fluff completion gate
alwaysApply: true
---

# AI Intent Router & Anti-Fluff Gate

- For non-chat requests, classify intent first with `ai-intent-router`.
- Follow the returned `reasoning_chain` and `action_chain`, and fill `prompt_skeleton` (background / constraints / acceptance criteria). `--emit-prompt` prints a copy-paste block for any model.
- Before answering complex requests, rewrite the problem with 5 questions in `INTENT_CARD.md`:
  1. Trigger (why now, what is actually blocked)
  2. Real Goal (final outcome to change, beyond literal wording)
  3. Hidden Gaps (missing steps from words to real result)
  4. Leverage Actions (1-3 higher-leverage wins along the same goal)
  5. Immediate First Wave (real verifiable artifact delivered within 30 minutes)
- Never deliver only a cron job, weekly plan, or empty SOP as the first wave.
- Run `ai-intent-gate INTENT_CARD.md` before finalizing.
EOF
  echo "    Wrote $PROJ_DIR/.cursor/rules/ai-intent-router.mdc"

  CLAUDE_FILE="$PROJ_DIR/CLAUDE.md"
  if [[ -f "$CLAUDE_FILE" ]] && grep -qF "ai-intent-router" "$CLAUDE_FILE"; then
    echo "    CLAUDE.md already mentions ai-intent-router (skipped)"
  elif [[ -f "$CONFIG_DIR/CLAUDE.snippet.md" ]]; then
    {
      echo ""
      cat "$CONFIG_DIR/CLAUDE.snippet.md"
    } >> "$CLAUDE_FILE"
    echo "    Updated $CLAUDE_FILE"
  fi

  if [[ ! -f "$PROJ_DIR/INTENT_CARD.md" ]]; then
    cp "$CONFIG_DIR/INTENT_CARD.md" "$PROJ_DIR/INTENT_CARD.md"
    echo "    Created $PROJ_DIR/INTENT_CARD.md"
  else
    echo "    Kept existing $PROJ_DIR/INTENT_CARD.md"
  fi
fi

echo ""
echo "Installation complete!"
echo "  - CLI:    $BIN_DIR/ai-intent-router"
echo "  - Gate:   $BIN_DIR/ai-intent-gate"
echo "  - Config: $CONFIG_DIR/models.json"

case ":$PATH:" in
  *":$BIN_DIR:"*)
    echo "  - PATH:   $BIN_DIR is already in your PATH."
    ;;
  *)
    echo ""
    echo "NOTE: $BIN_DIR is not in your PATH yet. Add this line to ~/.bashrc or ~/.zshrc:"
    echo "  export PATH="$BIN_DIR:$PATH""
    ;;
esac

echo ""
echo "Quick verify:"
echo "  $BIN_DIR/ai-intent-router --selftest"
echo "  $BIN_DIR/ai-intent-gate --selftest"
