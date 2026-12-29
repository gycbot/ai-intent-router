#!/usr/bin/env python3
"""Conditional memory slice store for ai-intent-router (Python 3.9+, zero dependencies).

Design discipline (absorbed from dsh-mind, markdown-agent-memory, grokbot-second-brain, pathrule):
- Signal-triggered conditional injection: 0 bytes injected when no signal matches.
- Hard budget cap: at most 3 items and ~1200 characters per turn.
- Trust priority: hard_rule > preference > lesson.
- Conflict resolution: superseded entries are explicitly retired and never injected again.
- Cooldown window: prevents repetitive rules from spamming consecutive turns.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
from typing import Any

DEFAULT_MEMORY_REL_PATH = Path(".intent-router") / "memory.json"
VALID_TRUST = ("hard_rule", "preference", "lesson")
TRUST_RANK = {"hard_rule": 0, "preference": 1, "lesson": 2}
VALID_STATUS = ("active", "superseded")

DEFAULT_MAX_ITEMS = 3
DEFAULT_MAX_CHARS = 1200


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def resolve_memory_path(explicit_path: str | None = None, cwd: Path | None = None) -> Path:
    if explicit_path:
        return Path(explicit_path).expanduser()
    env_path = os.environ.get("INTENT_ROUTER_MEMORY_FILE", "").strip()
    if env_path:
        return Path(env_path).expanduser()
    base = cwd if cwd is not None else Path.cwd()
    return base / DEFAULT_MEMORY_REL_PATH


def _empty_store() -> dict[str, Any]:
    return {"schema_version": 1, "turn_counter": 0, "entries": []}


def _normalize_entry(raw: dict[str, Any]) -> dict[str, Any]:
    trust = str(raw.get("trust") or "lesson").strip().lower()
    if trust not in TRUST_RANK:
        trust = "lesson"
    status = str(raw.get("status") or "active").strip().lower()
    if status not in VALID_STATUS:
        status = "active"
    signals_raw = raw.get("signals") or []
    if isinstance(signals_raw, str):
        signals = [s.strip() for s in signals_raw.split(",") if s.strip()]
    else:
        signals = [str(s).strip() for s in signals_raw if str(s).strip()]
    return {
        "id": str(raw.get("id") or "").strip(),
        "title": str(raw.get("title") or "").strip(),
        "signals": signals,
        "content": str(raw.get("content") or "").strip(),
        "trust": trust,
        "status": status,
        "superseded_by": raw.get("superseded_by") if raw.get("superseded_by") else None,
        "updated_at": str(raw.get("updated_at") or utc_now_iso()),
        "hit_count": int(raw.get("hit_count") or 0),
        "cooldown_turns": max(0, int(raw.get("cooldown_turns") or 0)),
        "last_hit_turn": raw.get("last_hit_turn") if isinstance(raw.get("last_hit_turn"), int) else None,
    }


def load_store(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return _empty_store()
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, list):
        return {
            "schema_version": 1,
            "turn_counter": 0,
            "entries": [_normalize_entry(x) for x in data if isinstance(x, dict)],
        }
    if not isinstance(data, dict):
        return _empty_store()
    entries = [_normalize_entry(x) for x in (data.get("entries") or []) if isinstance(x, dict)]
    return {
        "schema_version": int(data.get("schema_version") or 1),
        "turn_counter": int(data.get("turn_counter") or 0),
        "entries": entries,
    }


def save_store(path: Path, store: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(store, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _next_id(entries: list[dict[str, Any]]) -> str:
    existing = {e["id"] for e in entries}
    n = len(entries) + 1
    while f"mem-{n:03d}" in existing:
        n += 1
    return f"mem-{n:03d}"


def add_memory(
    path: Path,
    *,
    title: str,
    signals: list[str],
    content: str,
    trust: str = "lesson",
    entry_id: str | None = None,
    cooldown_turns: int = 0,
) -> dict[str, Any]:
    trust_norm = (trust or "lesson").strip().lower()
    if trust_norm not in TRUST_RANK:
        raise ValueError(f"Invalid trust '{trust}'. Expected one of: {', '.join(VALID_TRUST)}")
    clean_signals = [s.strip() for s in signals if s and s.strip()]
    if not clean_signals:
        raise ValueError("At least one trigger signal is required.")
    if not title.strip() or not content.strip():
        raise ValueError("Both title and content must be non-empty.")

    store = load_store(path)
    entries = store["entries"]
    eid = entry_id.strip() if entry_id and entry_id.strip() else _next_id(entries)
    if any(e["id"] == eid for e in entries):
        raise ValueError(f"Memory id '{eid}' already exists.")

    entry = {
        "id": eid,
        "title": title.strip(),
        "signals": clean_signals,
        "content": content.strip(),
        "trust": trust_norm,
        "status": "active",
        "superseded_by": None,
        "updated_at": utc_now_iso(),
        "hit_count": 0,
        "cooldown_turns": max(0, int(cooldown_turns)),
        "last_hit_turn": None,
    }
    entries.append(entry)
    save_store(path, store)
    return entry


def supersede_memory(path: Path, old_id: str, new_id: str) -> dict[str, Any]:
    if old_id == new_id:
        raise ValueError("old_id and new_id must be different.")
    store = load_store(path)
    by_id = {e["id"]: e for e in store["entries"]}
    if old_id not in by_id:
        raise ValueError(f"Memory '{old_id}' not found.")
    if new_id not in by_id:
        raise ValueError(f"Replacement memory '{new_id}' not found.")
    if by_id[new_id]["status"] != "active":
        raise ValueError(f"Replacement memory '{new_id}' is not active (status={by_id[new_id]['status']}).")

    target = by_id[old_id]
    target["status"] = "superseded"
    target["superseded_by"] = new_id
    target["updated_at"] = utc_now_iso()
    save_store(path, store)
    return target


def list_memories(path: Path, include_superseded: bool = False) -> list[dict[str, Any]]:
    store = load_store(path)
    entries = store["entries"]
    if include_superseded:
        return entries
    return [e for e in entries if e["status"] == "active"]


def _match_signals(
    entry: dict[str, Any],
    text_lower: str,
    context_tags_lower: set[str],
) -> list[str]:
    matched: list[str] = []
    for sig in entry.get("signals") or []:
        s = sig.strip().lower()
        if not s:
            continue
        if s in context_tags_lower or (text_lower and s in text_lower):
            matched.append(sig)
    return matched


def _format_slice(entry: dict[str, Any], matched_signals: list[str]) -> str:
    tag_map = {"hard_rule": "硬规则", "preference": "偏好", "lesson": "踩坑经验"}
    tlabel = tag_map.get(entry["trust"], entry["trust"])
    sigs = ", ".join(matched_signals[:3])
    return f"- [{tlabel}｜{entry['id']}] {entry['title']}（命中: {sigs}）：{entry['content']}"


def select_memories(
    store: dict[str, Any],
    *,
    text: str,
    mode: str,
    task_type: str,
    route_signals: list[str] | None = None,
    max_items: int = DEFAULT_MAX_ITEMS,
    max_chars: int = DEFAULT_MAX_CHARS,
    enforce_status_filter: bool = True,
    enforce_signal_filter: bool = True,
    enforce_budget: bool = True,
) -> dict[str, Any]:
    """Select conditional memory slices under strict zero-noise and budget discipline."""
    if mode == "CHAT":
        return {
            "injected_memory_ids": [],
            "injected_chars": 0,
            "skipped_reason": "chat_mode_zero_inject",
            "cooldown_skipped_ids": [],
            "matched_total": 0,
            "items": [],
            "block": "",
        }

    entries = store.get("entries") or []
    if not entries:
        return {
            "injected_memory_ids": [],
            "injected_chars": 0,
            "skipped_reason": "empty_memory_store",
            "cooldown_skipped_ids": [],
            "matched_total": 0,
            "items": [],
            "block": "",
        }

    next_turn = int(store.get("turn_counter") or 0) + 1
    text_lower = (text or "").strip().lower()
    context_tags = {
        (task_type or "").strip().lower(),
        (mode or "").strip().lower(),
        *((s or "").strip().lower() for s in (route_signals or [])),
    }
    context_tags.discard("")

    candidates: list[tuple[dict[str, Any], list[str]]] = []
    cooldown_skipped: list[str] = []

    for entry in entries:
        if enforce_status_filter and entry.get("status") != "active":
            continue

        if enforce_signal_filter:
            matched = _match_signals(entry, text_lower, context_tags)
            if not matched:
                continue
        else:
            matched = list(entry.get("signals") or ["*"])

        cd = int(entry.get("cooldown_turns") or 0)
        last_hit = entry.get("last_hit_turn")
        if cd > 0 and isinstance(last_hit, int) and (next_turn - last_hit) <= cd:
            cooldown_skipped.append(entry["id"])
            continue

        candidates.append((entry, matched))

    if not candidates:
        reason = "all_matched_in_cooldown" if cooldown_skipped else "no_signal_match"
        return {
            "injected_memory_ids": [],
            "injected_chars": 0,
            "skipped_reason": reason,
            "cooldown_skipped_ids": cooldown_skipped,
            "matched_total": len(cooldown_skipped),
            "items": [],
            "block": "",
        }

    # Deterministic priority sort: trust (hard_rule > preference > lesson) -> matched count desc -> updated_at desc -> id asc
    candidates.sort(key=lambda pair: pair[0]["id"])
    candidates.sort(key=lambda pair: pair[0].get("updated_at") or "", reverse=True)
    candidates.sort(key=lambda pair: (TRUST_RANK.get(pair[0]["trust"], 9), -len(pair[1])))

    selected_lines: list[str] = []
    selected_items: list[dict[str, Any]] = []
    used_chars = 0

    for entry, matched in candidates:
        if enforce_budget and len(selected_items) >= max_items:
            break
        line = _format_slice(entry, matched)
        sep = 1 if selected_lines else 0
        if enforce_budget and (used_chars + sep + len(line)) > max_chars:
            if not selected_lines and max_chars > 20:
                line = line[: max_chars - 1] + "…"
            else:
                continue
        selected_lines.append(line)
        used_chars += sep + len(line)
        selected_items.append({
            "id": entry["id"],
            "title": entry["title"],
            "trust": entry["trust"],
            "matched_signals": matched,
            "content": entry["content"],
        })

    block = "\n".join(selected_lines)
    return {
        "injected_memory_ids": [x["id"] for x in selected_items],
        "injected_chars": len(block),
        "skipped_reason": None if selected_items else "budget_exceeded",
        "cooldown_skipped_ids": cooldown_skipped,
        "matched_total": len(candidates) + len(cooldown_skipped),
        "items": selected_items,
        "block": block,
    }


def route_memories(
    path: Path,
    *,
    text: str,
    mode: str,
    task_type: str,
    route_signals: list[str] | None = None,
    max_items: int = DEFAULT_MAX_ITEMS,
    max_chars: int = DEFAULT_MAX_CHARS,
    record_hits: bool = True,
) -> dict[str, Any]:
    if not path.is_file():
        return {
            "injected_memory_ids": [],
            "injected_chars": 0,
            "skipped_reason": "no_memory_store",
            "cooldown_skipped_ids": [],
            "matched_total": 0,
            "items": [],
            "block": "",
        }
    store = load_store(path)
    res = select_memories(
        store,
        text=text,
        mode=mode,
        task_type=task_type,
        route_signals=route_signals,
        max_items=max_items,
        max_chars=max_chars,
    )
    if record_hits and mode != "CHAT":
        next_turn = int(store.get("turn_counter") or 0) + 1
        store["turn_counter"] = next_turn
        hit_set = set(res["injected_memory_ids"])
        if hit_set:
            for e in store["entries"]:
                if e["id"] in hit_set:
                    e["hit_count"] = int(e.get("hit_count") or 0) + 1
                    e["last_hit_turn"] = next_turn
        save_store(path, store)
    return res
