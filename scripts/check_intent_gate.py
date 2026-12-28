#!/usr/bin/env python3
"""ai-intent-gate — Anti-Fluff Completion Gate for 5-Question Intent Cards.

Blocks fake completion where an AI agent only creates a cron job, weekly plan,
or SOP document without delivering a real verified artifact in the first wave.

Usage:
  ai-intent-gate INTENT_CARD.md [CARD2.md ...]
  ai-intent-gate --selftest

Supported sections (Markdown "## Section" or single-line "Section: value"):
  - 触发点 / 触发 / Trigger
  - 真实目的 / Real Goal
  - 隐含缺口 / 隐含闭环 / Hidden Gaps
  - 举一反三 / 扩线动作 / Leverage Actions
  - 当下第一波 / 当场第一波 / Immediate First Wave
  - Optional: 档位 (Mode), 新建定时 (New Schedule), 第一波已验证产物 (Verified Artifact)

Exit codes:
  0 = all PASS
  1 = one or more FAIL
  2 = usage or file error
"""
from __future__ import annotations

import re
import sys
import tempfile
from pathlib import Path

FIELD_ALIASES: dict[str, tuple[str, ...]] = {
    "原话": ("原话", "原始输入", "Original Request", "Input"),
    "档位": ("档位", "模式", "Mode", "Tier"),
    "触发点": ("触发点", "触发", "为什么现在提", "Trigger"),
    "真实目的": ("真实目的", "最终目的", "目标", "Real Goal", "Goal"),
    "隐含缺口": ("隐含缺口", "隐含闭环", "中间缺口", "Hidden Gaps", "Gaps"),
    "举一反三": ("举一反三", "扩线动作", "高杠杆动作", "Leverage Actions", "Expansion"),
    "当下第一波": ("当下第一波", "当场第一波", "第一波", "Immediate First Wave", "First Wave"),
    "新建定时": ("新建定时", "定时任务", "New Schedule", "Cron"),
    "第一波已验证产物": ("第一波已验证产物", "已验证产物", "Verified Artifact", "First-Wave Artifact"),
}

ALIAS_TO_CANONICAL: dict[str, str] = {}
for _canon, _aliases in FIELD_ALIASES.items():
    for _a in _aliases:
        ALIAS_TO_CANONICAL[_a.lower()] = _canon

ALL_ALIAS_PATTERN = "|".join(
    sorted((re.escape(a) for aliases in FIELD_ALIASES.values() for a in aliases), key=len, reverse=True)
)

DEFER_PAT = re.compile(
    r"(定时|例程|routine|cron|每周|每日|每天|下周|明天|稍后|之后再|以后再|排期到|SOP|weekly plan|schedule|later|next week|tomorrow)",
    re.I,
)
PATH_PAT = re.compile(
    r"((?:\.{0,2}/|~/|/)?[\w.-]+/[\w./-]+|\b[\w.-]+\.(?:py|ts|tsx|js|jsx|sh|md|json|jsonl|yaml|yml|toml|html|css|png|jpg|jpeg|webp|svg|mp4|pdf|csv|xlsx|txt|sql|go|rs)\b)",
    re.I,
)
EMPTY = {"", "-", "无", "none", "n/a", "待定", "todo", "tbd"}


def parse(text: str) -> dict[str, str]:
    data = {k: "" for k in FIELD_ALIASES}
    cur: str | None = None
    inline_re = re.compile(r"^\s*[-*]?\s*\**(" + ALL_ALIAS_PATTERN + r")\**\s*[：:]\s*(.*)$", re.I)

    for raw in text.splitlines():
        line = raw.rstrip()
        m = re.match(r"^#{1,4}\s*(.+?)\s*$", line)
        if m:
            heading = re.sub(r"^[①②③④⑤\d]+[\.、\)\s]*", "", m.group(1).strip()).strip("*：: ")
            # Match exact alias or prefix like "触发点（背后卡住了什么）"
            heading_core = re.split(r"[（(]", heading, maxsplit=1)[0].strip().lower()
            cur = ALIAS_TO_CANONICAL.get(heading.lower()) or ALIAS_TO_CANONICAL.get(heading_core)
            continue
        m2 = inline_re.match(line)
        if m2:
            cur = ALIAS_TO_CANONICAL[m2.group(1).lower()]
            val = m2.group(2).strip()
            if val:
                data[cur] = (data[cur] + "\n" + val).strip()
            continue
        if cur and line.strip():
            data[cur] = (data[cur] + "\n" + line.strip()).strip()
    return data


def blank(v: str) -> bool:
    return v.strip().lower() in EMPTY


def actions(v: str) -> list[str]:
    items: list[str] = []
    for ln in v.splitlines():
        s = re.sub(r"^\s*([-*•]|\d+[.、)])\s*", "", ln).strip()
        if s and s.lower() not in EMPTY:
            items.append(s)
    return items


def is_yes(v: str) -> bool:
    return bool(re.search(r"(是|yes|true|已建|新建了)", v, re.I)) and not re.search(r"(否|不|no|false)", v, re.I)


def check_text(text: str) -> list[str]:
    d = parse(text)
    fails: list[str] = []
    mode = d["档位"].lower()
    direct = ("直办" in mode) or ("direct" in mode)
    deep = (("深度" in mode or "deep" in mode or "heavy" in mode) and "标准" not in mode and "standard" not in mode)

    if blank(d["触发点"]):
        fails.append("缺「触发点」：未说明用户为什么现在提这件事、背后卡住了什么")
    if blank(d["真实目的"]):
        fails.append("缺「真实目的」：未说明最终要改变哪个业务/个人结果")
    if not direct and blank(d["隐含缺口"]):
        fails.append("缺「隐含缺口」：未说明从说到见效中间还缺哪几步")
    if not direct:
        n = len(actions(d["举一反三"]))
        need = 2 if deep else 1
        if n < need:
            fails.append(f"「举一反三」只有 {n} 条，当前档位至少需要 {need} 条高杠杆动作")

    w1 = d["当下第一波"]
    if blank(w1):
        fails.append("缺「当下第一波」：未写明半小时内当场启动并交付的真实产物")
    else:
        has_path = bool(PATH_PAT.search(w1))
        if DEFER_PAT.search(w1) and not has_path:
            fails.append("「当下第一波」只写了定时任务/每周计划/SOP/稍后再做，没有真实产物路径：拦截伪闭环")
        elif not has_path:
            fails.append("「当下第一波」缺少可验证的真实产物路径（如 ./out/report.md、src/router.py 等）")

    if is_yes(d["新建定时"]):
        v = d["第一波已验证产物"]
        if blank(v) or not PATH_PAT.search(v):
            fails.append("声明了「新建定时」，但未填写「第一波已验证产物」路径：定时任务只能在第一波当场验证后再建")
    return fails


def check(path: str | Path) -> list[str]:
    p = Path(path)
    if not p.is_file():
        return [f"文件不存在: {path}"]
    return check_text(p.read_text(encoding="utf-8"))


def selftest() -> int:
    cases: list[tuple[str, bool, str]] = [
        (
            "pos_standard_complete",
            False,
            """# INTENT_CARD
## 档位
标准深度
## 触发点
最近内容点击率下滑，用户随口问哪里不够好。
## 真实目的
提升前 3 秒留存和实际收藏转发率。
## 隐含缺口
缺少高赞样本拆解、标题钩子重写与配图对照。
## 举一反三
1. 顺手沉淀一份可复用的爆款开头检查表。
## 当下第一波
已完成样本拆解并产出改写稿 ./output/article_v2.md 与对比图 ./assets/compare.png。
## 新建定时
否
""",
        ),
        (
            "pos_deep_with_cron_after_verified_wave1",
            False,
            """档位：深度
触发点：反复出现模型按字面敷衍和额度浪费。
真实目的：建立自动选档与防敷衍硬校验，减少返工。
隐含缺口：缺少统一入口挂载与结案自动化校验。
举一反三：
- 封装一键安装脚本供多项目复用
- 整理模型无关配置模板适配任意大模型
当下第一波：已落地 scripts/intent_router.py 并通过 20/20 自测。
新建定时：是
第一波已验证产物：scripts/intent_router.py
""",
        ),
        (
            "pos_direct_mode",
            False,
            """档位：直办
触发点：需要快速查看当前接口报错日志。
真实目的：定位 500 错误根因。
当下第一波：已导出定位报告 ./logs/error_summary.txt。
""",
        ),
        (
            "pos_english_card",
            False,
            """## Mode
standard
## Trigger
Users keep burning tokens across 5 rounds of vague prompt rewrites.
## Real Goal
Cut rework loops and ship a verified first-wave artifact within 30 minutes.
## Hidden Gaps
No automatic tier selection or completion gate in the repo.
## Leverage Actions
1. Add a reusable project init script for AGENTS.md.
## Immediate First Wave
Implemented scripts/intent_router.py and verified 20/20 tests.
""",
        ),
        (
            "neg_cron_only_fake_closure",
            True,
            """档位：标准深度
触发点：用户说想优化每周输出质量。
真实目的：提高内容留存。
隐含缺口：缺少复盘机制。
举一反三：
- 建立每周例程定期检查
当下第一波：已规划每周一早上 9 点定时任务，并写一份每周复盘 SOP 稍后执行。
""",
        ),
        (
            "neg_missing_trigger_and_gaps",
            True,
            """档位：标准深度
真实目的：提升开发效率。
举一反三：
- 优化脚本
当下第一波：已产出 ./out/demo.md
""",
        ),
        (
            "neg_deep_insufficient_leverage",
            True,
            """档位：深度
触发点：旧流程老是返工。
真实目的：一次挖透需求。
隐含缺口：缺校验。
举一反三：
- 只写了一条扩线动作
当下第一波：已产出 scripts/gate.py
""",
        ),
        (
            "neg_cron_without_verified_artifact",
            True,
            """档位：标准深度
触发点：需要定期扫描新工具。
真实目的：持续吸收高质量开源轮子。
隐含缺口：没有首次手动验证样本。
举一反三：
- 整理对比清单
当下第一波：已输出首轮对比报告 ./docs/scout.md
新建定时：是
第一波已验证产物：无
""",
        ),
    ]

    bad = 0
    with tempfile.TemporaryDirectory() as td:
        for name, expect_fail, content in cases:
            f = Path(td) / f"{name}.md"
            f.write_text(content, encoding="utf-8")
            fails = check(f)
            got_fail = bool(fails)
            ok = got_fail == expect_fail
            if not ok:
                bad += 1
            status = "PASS" if ok else "FAIL"
            exp_s = "BLOCK" if expect_fail else "ALLOW"
            got_s = "BLOCK" if got_fail else "ALLOW"
            detail = "; ".join(fails) if fails else "ok"
            print(f"{status} {name:<40} exp={exp_s} got={got_s} | {detail}")
    print(f"gate selftest: {'PASS' if bad == 0 else f'FAIL({bad})'} ({len(cases) - bad}/{len(cases)})")
    return 0 if bad == 0 else 1


def main(argv: list[str]) -> int:
    if len(argv) < 2 or argv[1] in {"-h", "--help"}:
        print(__doc__)
        return 0 if (len(argv) >= 2 and argv[1] in {"-h", "--help"}) else 2
    if argv[1] == "--selftest":
        return selftest()

    rc = 0
    for f in argv[1:]:
        fails = check(f)
        if fails and fails[0].startswith("文件不存在"):
            print("ERROR", fails[0])
            rc = max(rc, 2)
            continue
        if fails:
            rc = max(rc, 1)
            print("FAIL", f)
            for x in fails:
                print("  -", x)
        else:
            print("PASS", f)
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv))
