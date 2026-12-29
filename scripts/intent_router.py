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
    "required_actions": [...],
    "task_type": "coding" | "research" | "content" | "architecture" | "debug" | "ops" | "general" | "chat",
    "reasoning_chain": {"name": "...", "task_type": "...", "steps": [...]},
    "action_chain": {"name": "...", "task_type": "...", "steps": [...]},
    "prompt_skeleton": {"background": "...", "constraints": "...", "acceptance": "...", "template": "..."}
  }

  ai-intent-router "Your request text" --emit-prompt   # print a copy-paste context block for any model
  ai-intent-router "Your request text" --human        # print a human-readable summary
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


def _import_sibling_modules() -> tuple[Any, Any]:
    script_dir = str(Path(__file__).resolve().parent)
    cfg_lib = str(
        Path(os.environ.get("AI_INTENT_ROUTER_CONFIG_DIR", str(Path.home() / ".config" / "ai-intent-router"))) / "lib"
    )
    for candidate in (script_dir, cfg_lib):
        if candidate not in sys.path and Path(candidate).is_dir():
            sys.path.insert(0, candidate)
    import memory as _memory_mod  # type: ignore
    import state as _state_mod  # type: ignore
    return _memory_mod, _state_mod


memory_mod, state_mod = _import_sibling_modules()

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
    # Mode may have changed above; re-select chains for the final mode.
    return attach_chains(result, raw)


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


# ===== Reasoning chain / action chain / prompt skeleton (zero-token, model-agnostic) =====
# AI Model + Context = Output. The model half is shared; this layer fills the context half:
# which order to think in (reasoning_chain), which steps to execute (action_chain),
# and a targeted prompt skeleton (background / constraints / acceptance criteria).

TASK_TYPE_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("debug", re.compile(r"(报错|出错|失败|崩溃|异常|排查|修复|不通|卡住|为什么.*(慢|失败|不行)|debug|traceback|error|crash|fix bug|broken)", re.I)),
    ("architecture", re.compile(r"(架构|机制|系统设计|管线|流程设计|重构|路由|前置判断|规则体系|architecture|pipeline|refactor|mechanism|system design)", re.I)),
    ("coding", re.compile(r"(代码|脚本|函数|接口|实现|编程|单测|测试用例|仓库|命令行|code|coding|script|function|implement|api|cli|unit test|refactor code)", re.I)),
    ("research", re.compile(r"(调研|搜一下|找一下|有没有类似|对比|测评|github|开源|资料|research|compare|benchmark|survey|look up)", re.I)),
    ("content", re.compile(r"(文案|视频|出片|剪辑|海报|封面|选题|脚本|文章|软文|帖子|标题|小红书|公众号|笔记|copy|video|post|article|script|title|caption|draft)", re.I)),
    ("ops", re.compile(r"(部署|发布|上线|运维|监控|排期|定时|备份|额度|配置|deploy|release|ops|monitor|schedule|backup|quota|config)", re.I)),
]

TASK_TYPE_LABELS: dict[str, str] = {
    "chat": "闲聊",
    "general": "通用任务",
    "coding": "编码实现",
    "research": "调研对比",
    "content": "内容创作",
    "architecture": "架构机制",
    "debug": "排障修复",
    "ops": "运维发布",
}

# Task-specific thinking step inserted into deep reasoning chains.
TASK_REASONING_FOCUS: dict[str, str] = {
    "coding": "代码视角：先读现有代码与调用方，确认接口、边界条件和回归风险，再决定改哪里",
    "research": "调研视角：先定对比维度与可信来源，区分事实、观点与过时信息，再下结论",
    "content": "受众视角：先判断目标读者是谁、为什么会划走或看完，再决定开头、结构与语气",
    "architecture": "系统视角：从自动化、解耦、可替换模型三个角度看现状，找出反复出问题的根因",
    "debug": "证据视角：先复现问题并收集日志/报错等底层证据，定位根因而不是表面症状",
    "ops": "运行视角：先确认当前环境、依赖与回滚方式，评估改动对线上稳定性的影响",
    "general": "结果视角：把字面要求翻译成可验证的最终结果，列出达成它必须满足的条件",
    "chat": "语气视角：判断对方是寒暄还是确认，保持自然简短",
}

TASK_ACTION_FOCUS: dict[str, str] = {
    "coding": "在现有代码上做最小正确改动，并运行测试或命令验证",
    "research": "整理带来源的对比结论，标出推荐项与理由",
    "content": "产出可直接发布的第一版成稿（标题、正文、必要配图说明）",
    "architecture": "产出可落地的方案并先实现其中最关键的一段，用真实运行结果证明",
    "debug": "修复根因并复现验证问题已消失，补一条防回归检查",
    "ops": "执行变更并验证服务/流程状态正常，保留回滚路径",
    "general": "产出第一版真实产物（文件、数据或结果）",
    "chat": "直接自然回复",
}


def classify_task_type(raw: str, mode: str) -> str:
    """Lightweight keyword classification. Returns one of the TASK_TYPE_LABELS keys."""
    if mode == "CHAT":
        return "chat"
    body = raw or ""
    best, best_score = "general", 0
    for name, pat in TASK_TYPE_PATTERNS:
        score = len(pat.findall(body))
        if score > best_score:
            best, best_score = name, score
    if best == "general" and mode == "DIRECT":
        return "general"
    return best


def _strip_prefix(raw: str) -> str:
    for pat in (PREFIX_HEAVY, PREFIX_DIRECT):
        m = pat.match(raw or "")
        if m:
            return (m.group(2) or "").strip() or raw
    return raw


def build_reasoning_chain(mode: str, task_type: str) -> dict[str, Any]:
    label = TASK_TYPE_LABELS.get(task_type, task_type)
    focus = TASK_REASONING_FOCUS.get(task_type, TASK_REASONING_FOCUS["general"])
    if mode == "CHAT":
        return {"name": "轻回应链", "task_type": task_type, "steps": [
            "判断是否只是寒暄或确认",
            "用一句自然的话回应，不展开分析",
        ]}
    if mode == "DIRECT":
        return {"name": f"{label}·字面直办链", "task_type": task_type, "steps": [
            "确认字面要完成的单一动作",
            "确认做到什么程度算完成",
            "判断执行中是否暴露出需要升档的底层问题",
        ]}
    if mode == "STANDARD_DEEP":
        return {"name": f"{label}·标准解码链", "task_type": task_type, "steps": [
            "意图解码：为什么现在提这件事，背后真正卡住的是什么",
            "目标对齐：最终要改变哪个结果，不停在随口举的例子上",
            "约束提取：受众、篇幅、格式、不能碰的地方",
            focus,
            "缺口补齐：从说到真正见效，中间还缺哪几步",
            "方案收敛：选定做法，并写出可逐条核对的验收标准",
        ]}
    return {"name": f"{label}·深度多视角链", "task_type": task_type, "steps": [
        "意图解码：为什么现在提这件事，背后真正卡住的是什么",
        "目标对齐：最终要改变哪个结果，不停在随口举的例子上",
        "约束提取：受众、篇幅、格式、资源限制、不能碰的地方",
        focus,
        "多视角反查：从使用者、外部受众、长期维护三个角度找盲点和反例",
        "缺口补齐：从说到真正见效，中间还缺哪几步",
        "举一反三：顺着同一目标，找 2 条以上更高杠杆的动作",
        "方案收敛：选定做法，并写出可逐条核对的验收标准",
    ]}


def build_action_chain(mode: str, task_type: str) -> dict[str, Any]:
    label = TASK_TYPE_LABELS.get(task_type, task_type)
    focus = TASK_ACTION_FOCUS.get(task_type, TASK_ACTION_FOCUS["general"])
    if mode == "CHAT":
        return {"name": "轻回应执行链", "task_type": task_type, "steps": [
            "直接回复",
            "不创建任务、不写计划",
        ]}
    if mode == "DIRECT":
        return {"name": f"{label}·单步直办链", "task_type": task_type, "steps": [
            "按字面执行这一个动作",
            "核对结果与请求一致",
            "交付结果；若发现底层故障，说明并建议升档",
        ]}
    if mode == "STANDARD_DEEP":
        return {"name": f"{label}·标准交付链", "task_type": task_type, "steps": [
            "盘点已有资产：先翻现有文件、素材和历史记录，不从零猜",
            "补齐上下文：写清背景、约束与验收标准，缺关键信息才提问",
            focus,
            "对照验收标准逐条自查，不合格的自己改",
            "交付真实成品并附可核对的位置；只给计划或清单不算完成",
        ]}
    return {"name": f"{label}·深度交付链", "task_type": task_type, "steps": [
        "盘点已有资产：先翻现有文件、素材、历史返工记录和可复用方案",
        "补齐上下文：写清背景、约束与验收标准，缺关键信息才提问",
        "先做最小可行验证，确认方向对再展开",
        focus,
        "对照验收标准逐条硬校验，并换一个视角复查一遍",
        "把举一反三里最高杠杆的一条顺手落地或明确列出",
        "交付真实成品并附验证证据；只给定时任务、周计划或空 SOP 不算完成",
    ]}


def build_prompt_skeleton(mode: str, task_type: str, raw: str, reasoning: dict[str, Any], action: dict[str, Any]) -> dict[str, Any]:
    label = TASK_TYPE_LABELS.get(task_type, task_type)
    request = _strip_prefix(raw) or "（空输入）"
    if mode == "CHAT":
        background = f"这是一条闲聊或确认：「{request}」。"
        constraints = "简短、自然，不展开分析，不创建任务。"
        acceptance = "对方感到被正常回应即可。"
    elif mode == "DIRECT":
        background = f"用户要按字面完成一件单步事项：「{request}」。任务类型：{label}。"
        constraints = "只做字面要求的这一件事，不发散、不额外扩线；保持原有格式和命名。"
        acceptance = "动作已完成，结果与请求一致，并且已经核对过。"
    else:
        depth = "深度" if mode == "HEAVY_DEEP" else "标准"
        background = (
            f"用户原话：「{request}」。任务类型：{label}，按{depth}档处理。"
            "先弄清这件事给谁用、为什么现在提、现在卡在哪，再开始动手。"
        )
        constraints = (
            "遵守用户给出的篇幅、格式、语言和命名；不改动用户没要求改的部分；"
            "不绑定某一个模型或内部工具；不用定时任务、周计划或空 SOP 代替当下交付。"
        )
        acceptance = (
            "交付的是真实、可核对的成品（文件、代码、数据或成稿），不是建议清单；"
            "结果对准用户真正要改变的目标；已按验收标准逐条自查并写明核对结果。"
        )
    r_lines = "\n".join(f"{i}. {s}" for i, s in enumerate(reasoning["steps"], 1))
    a_lines = "\n".join(f"{i}. {s}" for i, s in enumerate(action["steps"], 1))
    template = (
        "【背景】\n" + background + "\n\n"
        "【约束】\n" + constraints + "\n\n"
        "【验收标准】\n" + acceptance + "\n\n"
        f"【思维链：{reasoning['name']}】\n" + r_lines + "\n\n"
        f"【行为链：{action['name']}】\n" + a_lines
    )
    return {
        "background": background,
        "constraints": constraints,
        "acceptance": acceptance,
        "template": template,
    }


def attach_chains(result: dict[str, Any], raw: str) -> dict[str, Any]:
    mode = result["mode"]
    task_type = classify_task_type(raw, mode)
    reasoning = build_reasoning_chain(mode, task_type)
    action = build_action_chain(mode, task_type)
    result["task_type"] = task_type
    result["reasoning_chain"] = reasoning
    result["action_chain"] = action
    result["prompt_skeleton"] = build_prompt_skeleton(mode, task_type, raw, reasoning, action)
    return result


def attach_memory_and_state(
    result: dict[str, Any],
    raw: str,
    *,
    memory_file: str | None = None,
    state_file: str | None = None,
    disable_memory: bool = False,
    record_hits: bool = True,
) -> dict[str, Any]:
    if disable_memory:
        result["injected_memory_ids"] = []
        result["injected_chars"] = 0
        result["skipped_reason"] = "disabled_by_flag"
        result["memory_injection"] = {
            "injected_memory_ids": [],
            "injected_chars": 0,
            "skipped_reason": "disabled_by_flag",
            "cooldown_skipped_ids": [],
            "matched_total": 0,
            "items": [],
        }
        result["state_anchor"] = None
        return result

    mem_path = memory_mod.resolve_memory_path(memory_file)
    mem_res = memory_mod.route_memories(
        mem_path,
        text=raw,
        mode=result["mode"],
        task_type=result.get("task_type") or "general",
        route_signals=result.get("signals") or [],
        record_hits=record_hits,
    )
    result["injected_memory_ids"] = mem_res["injected_memory_ids"]
    result["injected_chars"] = mem_res["injected_chars"]
    result["skipped_reason"] = mem_res["skipped_reason"]
    result["memory_injection"] = {
        "injected_memory_ids": mem_res["injected_memory_ids"],
        "injected_chars": mem_res["injected_chars"],
        "skipped_reason": mem_res["skipped_reason"],
        "cooldown_skipped_ids": mem_res["cooldown_skipped_ids"],
        "matched_total": mem_res["matched_total"],
        "items": mem_res["items"],
    }

    st_path = state_mod.resolve_state_path(state_file)
    st_obj = state_mod.load_state(st_path)
    result["state_anchor"] = st_obj if state_mod.has_content(st_obj) else None
    return result


def _render_memory_lines(result: dict[str, Any]) -> str:
    mi = result.get("memory_injection") or {}
    items = mi.get("items") or []
    if not items:
        return ""
    tag_map = {"hard_rule": "硬规则", "preference": "偏好", "lesson": "踩坑经验"}
    lines: list[str] = []
    for item in items:
        tlabel = tag_map.get(item.get("trust", ""), item.get("trust", ""))
        sigs = ", ".join((item.get("matched_signals") or [])[:3])
        lines.append(f"- [{tlabel}｜{item['id']}] {item['title']}（命中: {sigs}）：{item['content']}")
    return "\n".join(lines)


def render_prompt(result: dict[str, Any], raw: str) -> str:
    """Copy-paste block that upgrades the context for any model."""
    sk = result["prompt_skeleton"]
    mem_ids = result.get("injected_memory_ids") or []
    mem_chars = int(result.get("injected_chars") or 0)
    skip_reason = result.get("skipped_reason")
    trace_ids = ",".join(mem_ids) if mem_ids else "none"
    lines = [
        "# 增强上下文（由 ai-intent-router 生成，适用于任意大模型）",
        "# AI Model + Context = Output",
        f"# 记忆留痕：injected_memory_ids={trace_ids} | injected_chars={mem_chars} | skipped_reason={skip_reason or 'none'}",
        "",
        f"路由档位：{result['mode']} ｜ 模型槽位：{result['model_tier']}（{result['model_slot']}） ｜ 任务类型：{TASK_TYPE_LABELS.get(result['task_type'], result['task_type'])}",
        "",
        "在回答下面的请求前，请先按这个顺序准备，再开始作答：",
        "",
        sk["template"],
    ]
    mem_block = _render_memory_lines(result)
    if mem_block:
        lines += ["", "【条件记忆切片（按需注入）】", mem_block]
    st_block = state_mod.render_state_compact(result.get("state_anchor"))
    if st_block:
        lines += ["", "【外部状态锚点】", st_block]
    lines += [
        "",
        "【用户原话】",
        (raw or "").strip() or "（空输入）",
        "",
        "做完后对照【验收标准】自查；只交计划不算完成。缺关键信息时先问我，不要自行脑补方向。",
    ]
    return "\n".join(lines)


def render_human(result: dict[str, Any]) -> str:
    rc = result["reasoning_chain"]
    ac = result["action_chain"]
    sk = result["prompt_skeleton"]
    out = [
        f"档位：{result['mode']} ｜ 模型槽位：{result['model_tier']}（{result['model_slot']}） ｜ 任务类型：{result['task_type']}",
        f"判定：{result['reason']}",
        "",
        f"思维链 reasoning_chain：{rc['name']}",
    ]
    out += [f"  {i}. {s}" for i, s in enumerate(rc["steps"], 1)]
    out += ["", f"行为链 action_chain：{ac['name']}"]
    out += [f"  {i}. {s}" for i, s in enumerate(ac["steps"], 1)]
    out += [
        "",
        "提示词骨架 prompt_skeleton：",
        f"  背景：{sk['background']}",
        f"  约束：{sk['constraints']}",
        f"  验收标准：{sk['acceptance']}",
    ]
    if result.get("quota_decision"):
        out += ["", f"额度决策：{result['quota_decision']}"]
    nvi = result.get("next_value_inference")
    if isinstance(nvi, dict) and nvi.get("suggestion"):
        out += [f"下一步高价值动作：{nvi['suggestion']}"]
    mem_ids = result.get("injected_memory_ids") or []
    mem_chars = int(result.get("injected_chars") or 0)
    skip_reason = result.get("skipped_reason")
    out += [
        "",
        f"记忆留痕：injected_memory_ids={mem_ids} ｜ injected_chars={mem_chars} ｜ skipped_reason={skip_reason}",
    ]
    if result.get("state_anchor"):
        st = result["state_anchor"]
        out += [f"状态锚点：已加载（主目标：{st.get('goal') or '未设'}）"]
    return "\n".join(out)



def _route_intent_core(text: str, model_map: dict[str, str] | None = None) -> dict[str, Any]:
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



def route_intent(text: str, model_map: dict[str, str] | None = None) -> dict[str, Any]:
    raw = (text or "").strip()
    return attach_chains(_route_intent_core(text, model_map), raw)


def selftest_chains() -> int:
    """Assertions for reasoning_chain, action_chain, prompt_skeleton, --emit-prompt and --human."""
    import subprocess

    failed = 0
    total = 0

    def check(name: str, cond: bool, detail: str) -> None:
        nonlocal failed, total
        total += 1
        if not cond:
            failed += 1
        print(f"{'PASS' if cond else 'FAIL'} {name} | {detail}")

    def cli(args: list[str], stdin: str | None = None) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(Path(__file__).resolve()), *args],
            input=stdin,
            text=True,
            capture_output=True,
            check=False,
        )

    content = route_intent("帮我给小红书写一篇 AI 工具对比文案", DEFAULT_MODEL_MAP)
    rc = content.get("reasoning_chain") or {}
    check(
        "reasoning_chain_named_steps",
        isinstance(rc, dict) and bool(rc.get("name")) and isinstance(rc.get("steps"), list) and len(rc.get("steps") or []) >= 4,
        f"name={rc.get('name')} steps={len(rc.get('steps') or [])}",
    )
    check(
        "content_task_type",
        content.get("task_type") == "content" and "内容创作" in str(rc.get("name")),
        f"task_type={content.get('task_type')} name={rc.get('name')}",
    )

    ac = content.get("action_chain") or {}
    action_text = " ".join(ac.get("steps") or [])
    check(
        "action_chain_inventory_then_deliver",
        isinstance(ac, dict)
        and bool(ac.get("name"))
        and "盘点已有资产" in action_text
        and "交付" in action_text
        and len(ac.get("steps") or []) >= 4,
        f"name={ac.get('name')} steps={len(ac.get('steps') or [])}",
    )

    sk = content.get("prompt_skeleton") or {}
    tmpl = str(sk.get("template") or "")
    check(
        "prompt_skeleton_three_sections",
        all(k in sk and sk.get(k) for k in ("background", "constraints", "acceptance"))
        and "【背景】" in tmpl and "【约束】" in tmpl and "【验收标准】" in tmpl,
        "background/constraints/acceptance present",
    )

    coding = route_intent("帮我写一个 Python 脚本实现批量重命名", DEFAULT_MODEL_MAP)
    debug = route_intent("线上接口报错了，帮我排查修复", DEFAULT_MODEL_MAP)
    research = route_intent("调研一下有没有类似的开源方案可以对比", DEFAULT_MODEL_MAP)
    arch = route_intent("深度分析：这套系统架构和路由机制为什么反复出问题", DEFAULT_MODEL_MAP)
    check(
        "task_type_keywords",
        coding.get("task_type") == "coding"
        and debug.get("task_type") == "debug"
        and research.get("task_type") == "research"
        and arch.get("task_type") == "architecture",
        f"coding={coding.get('task_type')} debug={debug.get('task_type')} research={research.get('task_type')} arch={arch.get('task_type')}",
    )

    chat = route_intent("好的，收到！", DEFAULT_MODEL_MAP)
    direct = route_intent("现在几点", DEFAULT_MODEL_MAP)
    heavy = route_intent("深度分析：我们的视频管线为什么涨粉慢", DEFAULT_MODEL_MAP)
    check(
        "chains_follow_mode",
        chat["mode"] == "CHAT" and chat["reasoning_chain"]["name"] == "轻回应链"
        and direct["mode"] == "DIRECT" and "直办" in direct["action_chain"]["name"]
        and heavy["mode"] == "HEAVY_DEEP" and "深度" in heavy["reasoning_chain"]["name"]
        and len(heavy["reasoning_chain"]["steps"]) > len(content["reasoning_chain"]["steps"]),
        f"chat={chat['reasoning_chain']['name']} direct={direct['action_chain']['name']} heavy={heavy['reasoning_chain']['name']}",
    )

    text_std = "帮我优化一下出片质量"
    abundant = {"main": {"remaining_pct": 75, "hours_to_reset": 24}, "deep": {"remaining_pct": 65, "hours_to_reset": 18}}
    up = apply_quota_and_history(route_intent(text_std, DEFAULT_MODEL_MAP), text_std, abundant, [], DEFAULT_MODEL_MAP)
    check(
        "quota_upgrade_reselects_deep_chain",
        up["mode"] == "HEAVY_DEEP" and "深度" in up["reasoning_chain"]["name"] and "深度" in up["action_chain"]["name"],
        f"mode={up['mode']} reasoning={up['reasoning_chain']['name']} action={up['action_chain']['name']}",
    )

    emitted = cli(["帮我给小红书写一篇 AI 工具对比文案", "--emit-prompt"])
    out = emitted.stdout
    check(
        "emit_prompt_copy_paste_block",
        emitted.returncode == 0
        and "AI Model + Context = Output" in out
        and "【背景】" in out and "【约束】" in out and "【验收标准】" in out
        and "思维链" in out and "行为链" in out
        and "帮我给小红书写一篇 AI 工具对比文案" in out
        and not out.lstrip().startswith("{"),
        f"rc={emitted.returncode} chars={len(out)}",
    )

    human = cli(["深度分析：我们的视频管线为什么涨粉慢", "--human"])
    check(
        "human_mode_shows_three_fields",
        human.returncode == 0
        and "reasoning_chain" in human.stdout
        and "action_chain" in human.stdout
        and "prompt_skeleton" in human.stdout
        and "HEAVY_DEEP" in human.stdout,
        f"rc={human.returncode}",
    )

    print(f"chain selftest: {'PASS' if failed == 0 else f'FAIL({failed})'} ({total - failed}/{total})")
    return 0 if failed == 0 else 1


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


def _split_csv_list(values: list[str] | None) -> list[str] | None:
    if values is None:
        return None
    out: list[str] = []
    for v in values:
        for part in v.split(","):
            s = part.strip()
            if s:
                out.append(s)
    return out


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Model-agnostic Intent, Memory & Quota Router for AI Agents")
    parser.add_argument("text", nargs="*", help="Input request text (reads stdin if omitted)")
    parser.add_argument("--quota-json", default=None, help="Path to quota JSON file or inline JSON")
    parser.add_argument("--history-file", default=None, help="Path to recent task history JSON or JSONL")
    parser.add_argument("--memory-file", default=None, help="Path to conditional memory JSON (default: .intent-router/memory.json)")
    parser.add_argument("--state-file", default=None, help="Path to external state anchor JSON (default: .intent-router/state.json)")
    parser.add_argument("--no-memory", action="store_true", help="Disable conditional memory & state anchor injection")
    parser.add_argument("--selftest", action="store_true", help="Run built-in self-test (routing, quota, chains)")
    parser.add_argument("--emit-prompt", action="store_true", help="Print a copy-paste enhanced context prompt for any model")
    parser.add_argument("--human", action="store_true", help="Print a human-readable routing summary")

    # Memory management CLI
    parser.add_argument("--memory-add", action="store_true", help="Add a conditional memory entry")
    parser.add_argument("--memory-supersede", nargs=2, metavar=("OLD_ID", "NEW_ID"), help="Mark OLD_ID as superseded by NEW_ID")
    parser.add_argument("--memory-list", action="store_true", help="List conditional memory entries")
    parser.add_argument("--all", dest="include_all", action="store_true", help="Include superseded entries in --memory-list")
    parser.add_argument("--id", dest="memory_id", default=None, help="Optional explicit memory id for --memory-add")
    parser.add_argument("--title", default=None, help="Memory title for --memory-add")
    parser.add_argument("--signals", default=None, help="Comma-separated trigger signals for --memory-add")
    parser.add_argument("--content", default=None, help="Memory content for --memory-add")
    parser.add_argument("--trust", default="lesson", choices=memory_mod.VALID_TRUST, help="Trust level for --memory-add")
    parser.add_argument("--cooldown", type=int, default=0, help="Cooldown turns for --memory-add")

    # External state anchor CLI
    parser.add_argument("--anchor-set", action="store_true", help="Create or update external state anchor (.intent-router/state.json)")
    parser.add_argument("--anchor-show", action="store_true", help="Show external state anchor as JSON")
    parser.add_argument("--reanchor", action="store_true", help="Print strong post-compaction / new-session re-anchor block")
    parser.add_argument("--goal", default=None, help="Current primary goal for --anchor-set")
    parser.add_argument("--active", action="append", default=None, help="Active item(s) for --anchor-set (repeatable or comma-separated)")
    parser.add_argument("--decision", action="append", default=None, help="Settled decision(s) for --anchor-set (repeatable or comma-separated)")
    parser.add_argument("--forbidden", action="append", default=None, help="Forbidden redline(s) for --anchor-set (repeatable or comma-separated)")
    parser.add_argument("--next-step", default=None, help="Next concrete step for --anchor-set")

    args = parser.parse_args(argv[1:])

    if args.selftest:
        rc1 = selftest()
        rc2 = selftest_quota()
        rc3 = selftest_chains()
        ok = rc1 == 0 and rc2 == 0 and rc3 == 0
        print(f"ALL SELFTEST: {'PASS' if ok else 'FAIL'} (intent 10 + quota 10 + chains 9)")
        return 0 if ok else 1

    # Memory management sub-operations
    if args.memory_add:
        mem_path = memory_mod.resolve_memory_path(args.memory_file)
        if not args.title or not args.signals or not args.content:
            print("Error: --memory-add requires --title, --signals, and --content", file=sys.stderr)
            return 2
        try:
            entry = memory_mod.add_memory(
                mem_path,
                title=args.title,
                signals=[s.strip() for s in args.signals.split(",") if s.strip()],
                content=args.content,
                trust=args.trust,
                entry_id=args.memory_id,
                cooldown_turns=args.cooldown,
            )
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 2
        print(json.dumps(entry, ensure_ascii=False, indent=2))
        return 0

    if args.memory_supersede:
        mem_path = memory_mod.resolve_memory_path(args.memory_file)
        try:
            updated = memory_mod.supersede_memory(mem_path, args.memory_supersede[0], args.memory_supersede[1])
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 2
        print(json.dumps(updated, ensure_ascii=False, indent=2))
        return 0

    if args.memory_list:
        mem_path = memory_mod.resolve_memory_path(args.memory_file)
        entries = memory_mod.list_memories(mem_path, include_superseded=args.include_all)
        if args.human:
            if not entries:
                print(f"（记忆库为空：{mem_path}）")
            else:
                for e in entries:
                    sup = f" -> superseded_by={e['superseded_by']}" if e["status"] == "superseded" else ""
                    print(f"[{e['id']}] ({e['trust']}/{e['status']}{sup}) {e['title']} | signals={','.join(e['signals'])} | hits={e['hit_count']}")
        else:
            print(json.dumps(entries, ensure_ascii=False, indent=2))
        return 0

    # External state anchor sub-operations
    if args.anchor_set:
        st_path = state_mod.resolve_state_path(args.state_file)
        st = state_mod.set_state(
            st_path,
            goal=args.goal,
            active_items=_split_csv_list(args.active),
            decisions=_split_csv_list(args.decision),
            forbidden=_split_csv_list(args.forbidden),
            next_step=args.next_step,
        )
        print(json.dumps(st, ensure_ascii=False, indent=2))
        return 0

    if args.anchor_show:
        st_path = state_mod.resolve_state_path(args.state_file)
        st = state_mod.load_state(st_path)
        print(json.dumps(st or {}, ensure_ascii=False, indent=2))
        return 0

    if args.reanchor:
        st_path = state_mod.resolve_state_path(args.state_file)
        st = state_mod.load_state(st_path)
        print(state_mod.render_reanchor(st))
        return 0

    text = " ".join(args.text) if args.text else sys.stdin.read()
    model_map = load_model_map()
    result = route_intent(text, model_map)
    base_mode = result["mode"]
    quota = load_json_arg(args.quota_json) if args.quota_json else None
    history = load_history(args.history_file) if args.history_file else []
    if args.quota_json or args.history_file:
        result = apply_quota_and_history(result, (text or "").strip(), quota, history, model_map)
        result["base_mode"] = base_mode

    result = attach_memory_and_state(
        result,
        (text or "").strip(),
        memory_file=args.memory_file,
        state_file=args.state_file,
        disable_memory=args.no_memory,
    )

    if args.emit_prompt:
        print(render_prompt(result, text))
    elif args.human:
        print(render_human(result))
    else:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
