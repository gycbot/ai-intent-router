#!/usr/bin/env python3
"""ai-intent-router — Model-agnostic Intent & Quota Router (zero-token, local millisecond routing).

Usage:
  ai-intent-router "Your request text"
  echo "Your request text" | ai-intent-router
  ai-intent-router "Your request text" --quota-json examples/quota.example.json --history-file examples/history.example.jsonl
  ai-intent-router --selftest

Model slot mapping (fully model-agnostic, default slots: light / main / deep):
  1. Default config file: ~/.config/ai-intent-router/models.json
  2. Custom config path:  INTENT_ROUTER_CONFIG=/path/to/models.json
  3. Inline env override: INTENT_ROUTER_MODELS_JSON='{"light":"qwen-flash","main":"deepseek-v3","deep":"claude-opus"}'

Output JSON:
  {
    "mode": "CHAT" | "DIRECT" | "STANDARD_DEEP" | "HEAVY_DEEP",
    "model_tier": "none" | "light" | "main" | "deep",
    "model_slot": "<your mapped model name>",
    "reason": "...",
    "explicit_prefix": null | "深度分析" | "深度" | "直办" | "deep" | "direct",
    "signals": [...],
    "required_actions": [...]
  }
"""
from __future__ import annotations

from collections import Counter
import argparse
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Any

DEFAULT_MODEL_MAP: dict[str, str] = {
    "none": "no-llm",
    "light": "light-model",
    "main": "main-model",
    "deep": "deep-reasoning-model",
}

# Accept legacy/alternative slot aliases in user configs or quota files
TIER_ALIASES: dict[str, tuple[str, ...]] = {
    "none": ("none",),
    "light": ("light", "fast", "small"),
    "main": ("main", "standard", "default"),
    "deep": ("deep", "heavy", "reasoning"),
}

MODE_TO_TIER: dict[str, str] = {
    "CHAT": "none",
    "DIRECT": "light",
    "STANDARD_DEEP": "main",
    "HEAVY_DEEP": "deep",
}

# 1. Explicit prefixes (highest priority; lets the user override manually anytime)
PREFIX_HEAVY = re.compile(r"^\s*(深度分析|深度剖析|深度|deep)\s*[：: ]\s*(.*)$", re.S | re.I)
PREFIX_DIRECT = re.compile(r"^\s*(直办|直接办|按字面|direct)\s*[：: ]\s*(.*)$", re.S | re.I)

# 2. Pure chat / short acknowledgements
CHAT_TOKENS = {
    "好", "好的", "行", "行吧", "可以", "收到", "嗯", "嗯嗯", "ok", "okay", "thanks", "thx",
    "谢谢", "辛苦了", "早", "早安", "晚安", "哈哈", "哈哈哈", "知道了", "没问题", "不错", "赞", "牛", "666",
    "hi", "hello", "hey", "cool", "nice", "got", "it",
}
CHAT_SPLIT = re.compile(r"[，,。.！!？?～~\s、]+")

# 3. Simple direct commands (single-step lookup / small operation, no strategic expansion needed)
DIRECT_PAT = re.compile(
    r"^(查一下|看看|帮我查|发我一下|把.{1,20}(发我|给我|删了|关了|停了|改一下)|现在几点|剩多少额度|状态怎么样|what time|check status|show me)",
    re.I,
)

# 4. Deep-tier (HEAVY_DEEP) signals: architecture / recurring pain / strategic expansion / multi-goal
HEAVY_SIGNALS: list[tuple[str, re.Pattern[str]]] = [
    ("architecture_or_mechanism", re.compile(r"(架构|机制|规则|系统|管线|流程|方案|重构|自动调用|前置判断|路由|router|architecture|pipeline|refactor)", re.I)),
    ("recurring_pain", re.compile(r"(说了很多次|反复|又复发|老是|总是|每次都|不够大|太差|没用|浪费时间|推一步|rework|keeps happening|waste)", re.I)),
    ("strategic_expansion", re.compile(r"(举一反三|深度剖析|深度分析|深度学习|自我迭代|不用重复造轮子|全面|系统性|first principles|deep dive)", re.I)),
    ("multi_goal_or_review", re.compile(r"(复盘|拆解|软文|技术分享|涨粉.*变现|变现.*涨粉|多平台|通用|postmortem|cross-platform)", re.I)),
]

# 5. Main-tier (STANDARD_DEEP) signals: new request / research / creation / optimization / debugging
STANDARD_SIGNALS: list[tuple[str, re.Pattern[str]]] = [
    ("scout_or_compare", re.compile(r"(看看|调研|找一下|搜一下|有没有类似|github|开源|轮子|对比|测评|compare|benchmark|research)", re.I)),
    ("optimize_or_fix", re.compile(r"(优化|改进|提升|修复|排查|为什么|怎么回事|卡住|不通|能用吗|通了吗|optimize|debug|fix)", re.I)),
    ("create_or_ship", re.compile(r"(写一篇|做一个|出一版|发一条|软文|视频|海报|封面|选题|文案|脚本|测试|build|write|create|draft)", re.I)),
    ("goal_oriented", re.compile(r"(涨粉|变现|赚钱|质量|效率|效果|转化|点击|曝光|省额度|省钱|growth|revenue|conversion|retention)", re.I)),
]

ACTIONS_BY_MODE: dict[str, list[str]] = {
    "CHAT": [
        "简短自然回应即可，不触发五维意图解码卡和额外调度。",
    ],
    "DIRECT": [
        "按字面最快完成单一动作并验证结果。",
        "不发散、不额外扩线；若执行中发现底层故障再升档。",
    ],
    "STANDARD_DEEP": [
        "先写 5 维意图解码卡 INTENT_CARD.md（触发点 / 真实目的 / 隐含缺口 / 至少 1 条举一反三 / 当下第一波）。",
        "立刻启动第一波并产出真实文件或结果，禁止只建定时任务或写空头计划敷衍。",
        "结案前运行 ai-intent-gate INTENT_CARD.md 确认 PASS。",
    ],
    "HEAVY_DEEP": [
        "落盘高规格 5 维意图解码卡 INTENT_CARD.md（档位=深度，至少 2 条高杠杆举一反三动作）。",
        "切入深度推理槽位独立深挖问题定义，同时立刻跑通第一波真实产物（代码/调研/成稿）。",
        "严禁拿定时任务或长篇 SOP 替代当下第一波；结案前必须通过 ai-intent-gate 校验。",
    ],
}

# ===== Quota + History-aware routing (optional, local zero-token, model-agnostic) =====

QUOTA_ABUNDANT_PCT = 50.0
QUOTA_NEAR_RESET_HOURS = 36.0
QUOTA_NEAR_RESET_MIN_PCT = 20.0
QUOTA_TIGHT_PCT = 15.0


def load_json_arg(value: str | None) -> Any:
    """Accept either a JSON file path or an inline JSON string."""
    if not value:
        return None
    v = value.strip()
    p = Path(v)
    try:
        if not v.startswith(("{", "[")) and p.is_file():
            v = p.read_text(encoding="utf-8")
        return json.loads(v)
    except Exception:
        return None


def load_history(path: str | None) -> list[dict[str, Any]]:
    if not path or not Path(path).is_file():
        return []
    text = Path(path).read_text(encoding="utf-8").strip()
    if not text:
        return []
    items: list[Any] = []
    try:
        data = json.loads(text)
        if isinstance(data, dict):
            data = data.get("tasks") or data.get("history") or data.get("items") or []
        if isinstance(data, list):
            items = data
    except Exception:
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                items.append(json.loads(line))
            except Exception:
                continue
    return [x for x in items if isinstance(x, dict)]


def _num(v: Any) -> float | None:
    try:
        return float(v)
    except Exception:
        return None


def _lookup_tier(mapping: dict[str, Any], tier: str) -> Any:
    for alias in TIER_ALIASES.get(tier, (tier,)):
        if alias in mapping:
            return mapping[alias]
    return None


def quota_state(quota: Any, tier: str) -> tuple[str, dict[str, Any]]:
    """Return (state, detail). state in: unknown | abundant | normal | tight."""
    if not isinstance(quota, dict):
        return "unknown", {}
    info = _lookup_tier(quota, tier)
    if not isinstance(info, dict):
        return "unknown", {}
    rem = _num(info.get("remaining_pct"))
    hrs = _num(info.get("hours_to_reset"))
    detail = {"tier": tier, "remaining_pct": rem, "hours_to_reset": hrs}
    if rem is None:
        return "unknown", detail
    if rem <= QUOTA_TIGHT_PCT:
        return "tight", detail
    if rem >= QUOTA_ABUNDANT_PCT:
        return "abundant", detail
    if hrs is not None and hrs <= QUOTA_NEAR_RESET_HOURS and rem >= QUOTA_NEAR_RESET_MIN_PCT:
        return "abundant", detail
    return "normal", detail


def is_high_value(raw: str, signals: list[str]) -> bool:
    value_signals = {
        "goal_oriented", "optimize_or_fix", "scout_or_compare", "create_or_ship",
        "recurring_pain", "architecture_or_mechanism", "strategic_expansion", "multi_goal_or_review",
    }
    return bool(value_signals.intersection(signals)) or len(raw) >= 18


def _truthy(v: Any) -> bool:
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return v > 0
    return str(v).strip().lower() in {"1", "true", "yes", "y", "是", "返工", "未闭环", "open"}


def infer_next_value(history: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not history:
        return None
    open_items: list[dict[str, Any]] = []
    pain_counter: Counter[str] = Counter()
    dir_counter: Counter[str] = Counter()
    for h in history:
        direction = str(h.get("direction") or h.get("goal") or h.get("type") or "").strip()
        pain = str(h.get("pain") or h.get("issue") or "").strip()
        closed = h.get("closed")
        unfinished = (
            _truthy(h.get("rework"))
            or _truthy(h.get("unfinished"))
            or (closed is not None and not _truthy(closed))
        )
        status = str(h.get("status") or "").lower()
        if status in {"open", "rework", "blocked", "unfinished", "pending"}:
            unfinished = True
        if direction:
            dir_counter[direction] += 1
        if unfinished:
            open_items.append(h)
            if pain:
                pain_counter[pain] += 1
            elif direction:
                pain_counter[direction] += 1

    if open_items:
        focus = pain_counter.most_common(1)[0][0] if pain_counter else str(
            open_items[0].get("direction") or open_items[0].get("type") or "未完成任务"
        )
        sample = open_items[-1]
        title = str(sample.get("title") or sample.get("name") or focus)
        return {
            "basis": "history_open_loop",
            "focus": focus,
            "open_count": len(open_items),
            "suggestion": (
                f"富余额度优先补上历史里反复返工或没做完的「{focus}」"
                f"（{len(open_items)} 条未收尾，最近一条：{title}），当场做出可验证产物，不拿无关话题烧额度。"
            ),
        }
    if dir_counter:
        focus, n = dir_counter.most_common(1)[0]
        return {
            "basis": "history_frequent_direction",
            "focus": focus,
            "count": n,
            "suggestion": f"历史任务最集中在「{focus}」（{n} 条）。富余额度用来把这条主线往前推一步并验证效果，不拿无关话题烧额度。",
        }
    return None


def apply_quota_and_history(
    result: dict[str, Any],
    raw: str,
    quota: Any,
    history: list[dict[str, Any]],
    model_map: dict[str, str],
) -> dict[str, Any]:
    base_mode = result["mode"]
    deep_state, deep_detail = quota_state(quota, "deep")
    main_state, main_detail = quota_state(quota, "main")
    decision = "no_quota_input" if quota is None else "keep"
    notes: list[str] = []

    explicit = result.get("explicit_prefix")
    high_value = is_high_value(raw, result.get("signals") or [])

    if quota is not None and not explicit:
        if base_mode == "STANDARD_DEEP" and high_value and deep_state == "abundant":
            base_mode = "HEAVY_DEEP"
            decision = "upgrade"
            notes.append("需求价值高且深度档额度充足或临近刷新有富余，主动升到深度档，不在该深挖的地方硬省")
        elif base_mode == "HEAVY_DEEP" and deep_state == "tight":
            decision = "keep_deep_high_value"
            notes.append("深度档额度偏紧，但这条需求本身需要深挖，不在该深挖的地方硬省；若深度档已不可用，由主力档按同一套深度流程接手")
        elif base_mode in {"DIRECT", "CHAT"} and deep_state == "tight":
            decision = "keep_light"
            notes.append("任务简单且深度档额度紧张，稳在轻量档")
        elif base_mode == "STANDARD_DEEP" and deep_state == "tight":
            decision = "keep_main"
            notes.append("深度档额度紧张，标准需求稳在主力档")
        elif deep_state == "abundant":
            decision = "keep"
            notes.append("深度档额度充足，按需求本身判定档位")

    if base_mode != result["mode"]:
        result = build_result(base_mode, result["reason"], explicit, result.get("signals") or [], model_map)

    result["base_mode"] = result.get("base_mode") or None
    result["quota_decision"] = decision
    result["quota_notes"] = notes
    result["quota_snapshot"] = (
        {
            "deep": {"state": deep_state, **deep_detail},
            "main": {"state": main_state, **main_detail},
        }
        if quota is not None
        else None
    )

    surplus = deep_state == "abundant" or main_state == "abundant"
    if history and surplus:
        result["next_value_inference"] = infer_next_value(history)
    elif history:
        result["next_value_inference"] = None
        result["next_value_note"] = "历史任务已读取，但当前没有富余额度，不额外推演消耗额度的动作"
    else:
        result["next_value_inference"] = None
    return result


def _merge_model_dict(mapping: dict[str, str], loaded: dict[str, Any]) -> None:
    for canonical, aliases in TIER_ALIASES.items():
        for alias in aliases:
            if alias in loaded and loaded[alias] is not None:
                mapping[canonical] = str(loaded[alias])
                break


def load_model_map() -> dict[str, str]:
    mapping = dict(DEFAULT_MODEL_MAP)
    default_cfg = Path.home() / ".config" / "ai-intent-router" / "models.json"
    cfg_path = os.environ.get("INTENT_ROUTER_CONFIG", "").strip()
    candidates = [Path(cfg_path)] if cfg_path else [default_cfg]
    for p in candidates:
        if p.is_file():
            try:
                loaded = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    _merge_model_dict(mapping, loaded)
            except Exception:
                pass
    env_json = os.environ.get("INTENT_ROUTER_MODELS_JSON", "").strip()
    if env_json:
        try:
            loaded = json.loads(env_json)
            if isinstance(loaded, dict):
                _merge_model_dict(mapping, loaded)
        except Exception:
            pass
    return mapping


def is_short_chat(raw: str) -> bool:
    if len(raw) > 14:
        return False
    parts = [p.lower() for p in CHAT_SPLIT.split(raw) if p]
    return bool(parts) and all(p in CHAT_TOKENS for p in parts)


def build_result(
    mode: str,
    reason: str,
    explicit_prefix: str | None,
    signals: list[str],
    model_map: dict[str, str],
) -> dict[str, Any]:
    tier = MODE_TO_TIER[mode]
    return {
        "mode": mode,
        "model_tier": tier,
        "model_slot": model_map.get(tier, DEFAULT_MODEL_MAP[tier]),
        "reason": reason,
        "explicit_prefix": explicit_prefix,
        "signals": signals,
        "required_actions": ACTIONS_BY_MODE[mode],
    }


def route_intent(text: str, model_map: dict[str, str] | None = None) -> dict[str, Any]:
    cmap = model_map if model_map is not None else load_model_map()
    raw = (text or "").strip()
    if not raw:
        return build_result("CHAT", "空输入，按闲聊处理", None, [], cmap)

    m_heavy = PREFIX_HEAVY.match(raw)
    if m_heavy:
        return build_result(
            "HEAVY_DEEP",
            f"命中显式前缀「{m_heavy.group(1)}」，强制进入深度分析档",
            m_heavy.group(1),
            ["explicit_prefix_deep"],
            cmap,
        )

    m_dir = PREFIX_DIRECT.match(raw)
    if m_dir:
        return build_result(
            "DIRECT",
            f"命中显式前缀「{m_dir.group(1)}」，按字面最快直办",
            m_dir.group(1),
            ["explicit_prefix_direct"],
            cmap,
        )

    if is_short_chat(raw):
        return build_result("CHAT", "短确认/闲聊消息，无需启动深度解码", None, ["short_chat"], cmap)

    heavy_hits = [name for name, pat in HEAVY_SIGNALS if pat.search(raw)]
    std_hits = [name for name, pat in STANDARD_SIGNALS if pat.search(raw)]

    if len(heavy_hits) >= 2 or (len(raw) >= 60 and len(heavy_hits) >= 1):
        return build_result(
            "HEAVY_DEEP",
            f"命中深度复合信号（{', '.join(heavy_hits)}），自动升档至深度分析+并行开干",
            None,
            heavy_hits + std_hits,
            cmap,
        )

    if len(raw) <= 24 and DIRECT_PAT.search(raw) and not heavy_hits and not std_hits:
        return build_result(
            "DIRECT",
            "短单步查询/操作指令，无扩线信号，自动走直办",
            None,
            ["short_direct_cmd"],
            cmap,
        )

    signals = heavy_hits + std_hits if (heavy_hits or std_hits) else ["default_non_chat_deep"]
    return build_result(
        "STANDARD_DEEP",
        f"非闲聊需求（信号: {', '.join(signals)}），默认启动 5 维意图解码+举一反三+立刻开干",
        None,
        signals,
        cmap,
    )


def selftest() -> int:
    cases = [
        ("好的，收到！", "CHAT", "none"),
        ("嗯嗯，谢谢", "CHAT", "none"),
        ("直办：把今天排期表发我一下", "DIRECT", "light"),
        ("现在几点", "DIRECT", "light"),
        ("查一下今天还剩多少额度", "DIRECT", "light"),
        ("深度分析：我们的视频管线为什么涨粉慢", "HEAVY_DEEP", "deep"),
        (
            "每次我提出一个问题，要深度剖析我的意思，举一反三，马上开始行动而不是设置定时任务，要求放到规则里",
            "HEAVY_DEEP",
            "deep",
        ),
        (
            "并且这个要自动调用，可以在输入之间弄一个前置判断层做纯判断，判断应该开什么模式深度分析用户的输入",
            "HEAVY_DEEP",
            "deep",
        ),
        (
            "看看github上agent架构啥的 有没有类似的 不用重复造轮子的 如果没有可以做一个小软文去做技术分享",
            "HEAVY_DEEP",
            "deep",
        ),
        ("帮我给小红书写一篇 AI 工具对比文案", "STANDARD_DEEP", "main"),
    ]
    failed = 0
    for text, exp_mode, exp_tier in cases:
        res = route_intent(text, DEFAULT_MODEL_MAP)
        ok = res["mode"] == exp_mode and res["model_tier"] == exp_tier
        if not ok:
            failed += 1
        print(
            f"{'PASS' if ok else 'FAIL'} mode={res['mode']:<13} tier={res['model_tier']:<6} "
            f"(exp {exp_mode}/{exp_tier}) | {text[:34]}"
        )
    print(f"intent selftest: {'PASS' if failed == 0 else f'FAIL({failed})'} ({len(cases) - failed}/{len(cases)})")
    return 0 if failed == 0 else 1


def selftest_quota() -> int:
    failed = 0
    total = 0

    def check(name: str, cond: bool, detail: str) -> None:
        nonlocal failed, total
        total += 1
        if not cond:
            failed += 1
        print(f"{'PASS' if cond else 'FAIL'} {name} | {detail}")

    abundant = {"main": {"remaining_pct": 75, "hours_to_reset": 24}, "deep": {"remaining_pct": 65, "hours_to_reset": 18}}
    tight = {"main": {"remaining_pct": 40, "hours_to_reset": 90}, "deep": {"remaining_pct": 8, "hours_to_reset": 96}}
    near_reset = {"deep": {"remaining_pct": 28, "hours_to_reset": 12}}

    text_std = "帮我优化一下出片质量"
    base = route_intent(text_std, DEFAULT_MODEL_MAP)
    check("base_standard", base["mode"] == "STANDARD_DEEP", f"base={base['mode']}")

    up = apply_quota_and_history(route_intent(text_std, DEFAULT_MODEL_MAP), text_std, abundant, [], DEFAULT_MODEL_MAP)
    check("quota_abundant_upgrade", up["mode"] == "HEAVY_DEEP" and up["quota_decision"] == "upgrade", f"mode={up['mode']} decision={up['quota_decision']}")

    nr = apply_quota_and_history(route_intent(text_std, DEFAULT_MODEL_MAP), text_std, near_reset, [], DEFAULT_MODEL_MAP)
    check("quota_near_reset_surplus_upgrade", nr["mode"] == "HEAVY_DEEP", f"mode={nr['mode']} decision={nr['quota_decision']}")

    hold = apply_quota_and_history(route_intent(text_std, DEFAULT_MODEL_MAP), text_std, tight, [], DEFAULT_MODEL_MAP)
    check("quota_tight_keep_main", hold["mode"] == "STANDARD_DEEP", f"mode={hold['mode']} decision={hold['quota_decision']}")

    simple = "现在几点"
    light = apply_quota_and_history(route_intent(simple, DEFAULT_MODEL_MAP), simple, tight, [], DEFAULT_MODEL_MAP)
    check("quota_tight_simple_stays_light", light["mode"] == "DIRECT", f"mode={light['mode']} decision={light['quota_decision']}")

    heavy_text = "每次我提出一个问题，要深度剖析我的意思，举一反三，马上开始行动而不是设置定时任务，要求放到规则里"
    dg = apply_quota_and_history(route_intent(heavy_text, DEFAULT_MODEL_MAP), heavy_text, tight, [], DEFAULT_MODEL_MAP)
    check("quota_tight_high_value_not_undersaved", dg["mode"] == "HEAVY_DEEP" and dg["quota_decision"] == "keep_deep_high_value", f"mode={dg['mode']} decision={dg['quota_decision']}")

    forced = "深度分析：我们的视频管线为什么涨粉慢"
    fx = apply_quota_and_history(route_intent(forced, DEFAULT_MODEL_MAP), forced, tight, [], DEFAULT_MODEL_MAP)
    check("explicit_prefix_not_overridden_by_quota", fx["mode"] == "HEAVY_DEEP", f"mode={fx['mode']}")

    with tempfile.TemporaryDirectory() as td:
        hp = Path(td) / "history.jsonl"
        rows = [
            {"title": "视频字幕裁切返工", "type": "video", "direction": "视频质量", "rework": True, "closed": False, "pain": "字幕裁切"},
            {"title": "封面文字出框", "type": "video", "direction": "视频质量", "rework": True, "closed": False, "pain": "字幕裁切"},
            {"title": "发布一条帖子", "type": "post", "direction": "涨粉", "closed": True},
        ]
        hp.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows), encoding="utf-8")
        hist = load_history(str(hp))
        inf = apply_quota_and_history(route_intent(text_std, DEFAULT_MODEL_MAP), text_std, abundant, hist, DEFAULT_MODEL_MAP)
        nvi = inf.get("next_value_inference") or {}
        check("history_surplus_inference", nvi.get("focus") == "字幕裁切" and "字幕裁切" in nvi.get("suggestion", ""), f"inference={nvi.get('suggestion')}")

        no_surplus = apply_quota_and_history(route_intent(text_std, DEFAULT_MODEL_MAP), text_std, tight, hist, DEFAULT_MODEL_MAP)
        check("history_no_surplus_no_inference", no_surplus.get("next_value_inference") is None, f"inference={no_surplus.get('next_value_inference')}")

        qp = Path(td) / "quota.json"
        qp.write_text(json.dumps(abundant), encoding="utf-8")
        loaded = load_json_arg(str(qp))
        inline = load_json_arg(json.dumps(abundant))
        check("quota_arg_path_or_inline", loaded == abundant and inline == abundant, "path and inline JSON both parsed")

    print(f"quota selftest: {'PASS' if failed == 0 else f'FAIL({failed})'} ({total - failed}/{total})")
    return 0 if failed == 0 else 1


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Model-agnostic Intent & Quota Router for AI Agents")
    parser.add_argument("text", nargs="*", help="Input request text (reads stdin if omitted)")
    parser.add_argument("--quota-json", default=None, help="Path to quota JSON file or inline JSON")
    parser.add_argument("--history-file", default=None, help="Path to recent task history JSON or JSONL")
    parser.add_argument("--selftest", action="store_true", help="Run built-in 20-case self-test")
    args = parser.parse_args(argv[1:])

    if args.selftest:
        rc1 = selftest()
        rc2 = selftest_quota()
        print(f"ALL SELFTEST: {'PASS (20/20)' if (rc1 == 0 and rc2 == 0) else 'FAIL'}")
        return 0 if rc1 == 0 and rc2 == 0 else 1

    text = " ".join(args.text) if args.text else sys.stdin.read()
    model_map = load_model_map()
    result = route_intent(text, model_map)
    base_mode = result["mode"]
    quota = load_json_arg(args.quota_json) if args.quota_json else None
    history = load_history(args.history_file) if args.history_file else []
    if args.quota_json or args.history_file:
        result = apply_quota_and_history(result, (text or "").strip(), quota, history, model_map)
        result["base_mode"] = base_mode
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
