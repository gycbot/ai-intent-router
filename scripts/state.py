#!/usr/bin/env python3
"""External state anchor for ai-intent-router (Python 3.9+, zero dependencies).

Keeps current goal, active items, settled decisions, forbidden redlines, and next step
outside the conversation context (.intent-router/state.json) so context compaction or
fresh sessions can re-anchor deterministically without overriding current requests.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
from typing import Any

DEFAULT_STATE_REL_PATH = Path(".intent-router") / "state.json"

REANCHOR_DISCLAIMER = (
    "声明：历史对话摘要与旧记录仅作参考，不覆盖用户当前请求与上方硬规则（红线禁区）。"
)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def resolve_state_path(explicit_path: str | None = None, cwd: Path | None = None) -> Path:
    if explicit_path:
        return Path(explicit_path).expanduser()
    env_path = os.environ.get("INTENT_ROUTER_STATE_FILE", "").strip()
    if env_path:
        return Path(env_path).expanduser()
    base = cwd if cwd is not None else Path.cwd()
    return base / DEFAULT_STATE_REL_PATH


def _empty_state() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "goal": "",
        "active_items": [],
        "decisions": [],
        "forbidden": [],
        "next_step": "",
        "updated_at": "",
    }


def _clean_list(items: list[str] | None) -> list[str]:
    out: list[str] = []
    for item in items or []:
        for part in str(item).split("||"):
            s = part.strip()
            if s and s not in out:
                out.append(s)
    return out


def load_state(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(raw, dict):
        return None
    state = _empty_state()
    state["goal"] = str(raw.get("goal") or "").strip()
    state["active_items"] = _clean_list(raw.get("active_items") if isinstance(raw.get("active_items"), list) else [])
    state["decisions"] = _clean_list(raw.get("decisions") if isinstance(raw.get("decisions"), list) else [])
    state["forbidden"] = _clean_list(raw.get("forbidden") if isinstance(raw.get("forbidden"), list) else [])
    state["next_step"] = str(raw.get("next_step") or "").strip()
    state["updated_at"] = str(raw.get("updated_at") or "").strip()
    return state


def has_content(state: dict[str, Any] | None) -> bool:
    if not state:
        return False
    return bool(
        state.get("goal")
        or state.get("active_items")
        or state.get("decisions")
        or state.get("forbidden")
        or state.get("next_step")
    )


def set_state(
    path: Path,
    *,
    goal: str | None = None,
    active_items: list[str] | None = None,
    decisions: list[str] | None = None,
    forbidden: list[str] | None = None,
    next_step: str | None = None,
) -> dict[str, Any]:
    state = load_state(path) or _empty_state()
    if goal is not None:
        state["goal"] = goal.strip()
    if active_items is not None:
        state["active_items"] = _clean_list(active_items)
    if decisions is not None:
        state["decisions"] = _clean_list(decisions)
    if forbidden is not None:
        state["forbidden"] = _clean_list(forbidden)
    if next_step is not None:
        state["next_step"] = next_step.strip()
    state["updated_at"] = utc_now_iso()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return state


def render_state_compact(state: dict[str, Any] | None, max_chars: int = 480) -> str:
    """Compact anchor block for --emit-prompt injection."""
    if not has_content(state):
        return ""
    assert state is not None
    lines: list[str] = []
    if state["goal"]:
        lines.append(f"- 当前主目标：{state['goal']}")
    if state["active_items"]:
        lines.append(f"- 进行中：{'；'.join(state['active_items'][:3])}")
    if state["decisions"]:
        lines.append(f"- 已定决策：{'；'.join(state['decisions'][:3])}")
    if state["forbidden"]:
        lines.append(f"- 红线禁区：{'；'.join(state['forbidden'][:3])}")
    if state["next_step"]:
        lines.append(f"- 下一步：{state['next_step']}")
    lines.append(f"- {REANCHOR_DISCLAIMER}")
    text = "\n".join(lines)
    if len(text) > max_chars:
        text = text[: max_chars - 1] + "…"
    return text


def render_reanchor(state: dict[str, Any] | None) -> str:
    """Full strong re-anchor block for post-compaction or new-session recovery."""
    if not has_content(state):
        return (
            "# 外部状态重锚（.intent-router/state.json 尚未设置）\n"
            f"> {REANCHOR_DISCLAIMER}"
        )
    assert state is not None
    lines = [
        "# 外部状态重锚（压缩/新会话强锚定块）",
        f"更新时间：{state.get('updated_at') or 'unknown'}",
        "",
        f"【当前主目标】\n{state['goal'] or '（未设置）'}",
    ]
    if state["active_items"]:
        lines.append("\n【进行中事项】\n" + "\n".join(f"- {x}" for x in state["active_items"]))
    if state["decisions"]:
        lines.append("\n【已定决策】\n" + "\n".join(f"- {x}" for x in state["decisions"]))
    if state["forbidden"]:
        lines.append("\n【红线禁区】\n" + "\n".join(f"- {x}" for x in state["forbidden"]))
    if state["next_step"]:
        lines.append(f"\n【下一步】\n{state['next_step']}")
    lines.append(f"\n> {REANCHOR_DISCLAIMER}")
    return "\n".join(lines)
