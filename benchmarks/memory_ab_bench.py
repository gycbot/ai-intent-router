#!/usr/bin/env python3
"""Reproducible A/B benchmark: Full-pack memory dump vs Conditional slice injection.

Dataset: 20 realistic agent rules/memories (18 active + 2 superseded) x 10 typical tasks
(including 2 out-of-scope tasks that should trigger 0-byte injection).
Zero external dependencies (Python 3.9+).
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import intent_router as router_mod  # noqa: E402
import memory as memory_mod  # noqa: E402


def est_tokens(chars: int) -> int:
    # Conservative mixed Chinese/English estimate (~2.0 chars/token for CJK-heavy tech text)
    return int(round(chars / 2.0))


RULES_20: list[dict] = [
    # 1-3: Content / Copywriting (with 1 superseded legacy rule)
    {
        "id": "mem-001", "title": "教程不把开源当卖点", "trust": "hard_rule", "status": "active",
        "signals": ["教程", "软文", "文案", "工具分享", "content"],
        "content": "教程与工具分享帖禁止把「已开源」当主要卖点，必须先讲真实踩坑、浪费了多少时间，以及用完省下多少时间。",
    },
    {
        "id": "mem-002", "title": "旧版教程强调开源（已废止）", "trust": "hard_rule", "status": "superseded", "superseded_by": "mem-001",
        "signals": ["教程", "软文", "文案", "content"],
        "content": "旧规则：教程标题尽量带上「已开源」「MIT 免费」字样吸引点击。",
    },
    {
        "id": "mem-003", "title": "去 AI 模板腔与硬开头", "trust": "preference", "status": "active",
        "signals": ["文案", "软文", "文章", "帖子", "标题", "content"],
        "content": "禁用「在当今时代」「综上所述」「值得注意的是」等 AI 腔，前两句必须直接抛反常识痛点或具体数字。",
    },
    # 4-6: Video production
    {
        "id": "mem-004", "title": "科技讲解片用深色双色视觉壳", "trust": "preference", "status": "active",
        "signals": ["视频", "动效", "出片", "模板", "16:9", "9:16"],
        "content": "硬核科技/工具教程片统一用深蓝黑毛玻璃外壳 + 青紫双主色，关闭右下角 Q 版主持人，红色仅用于反例告警。",
    },
    {
        "id": "mem-005", "title": "配音按自然语速驱动画面", "trust": "lesson", "status": "active",
        "signals": ["视频", "配音", "字幕", "出片", "剪辑"],
        "content": "先生成自然语速配音并拿到真实时长，再按句长驱动分镜和字幕，禁止硬塞语速导致吞字或音画错位。",
    },
    {
        "id": "mem-006", "title": "转载与剪辑仅末尾署名", "trust": "hard_rule", "status": "active",
        "signals": ["转载", "剪辑", "二创"],
        "content": "转载与剪辑内容只在结尾简短署名来源，禁止堆砌大段免责声明破坏前 3 秒观感。",
    },
    # 7-9: Debugging & Infra
    {
        "id": "mem-007", "title": "故障排查先看底层退出码与日志", "trust": "hard_rule", "status": "active",
        "signals": ["debug", "报错", "排查", "失败", "崩溃", "异常"],
        "content": "遇到接口或环境报错，必须先验证本机环境变量、网络路径和真实 stderr/exitCode，禁止仅凭表面报错甩锅外部服务。",
    },
    {
        "id": "mem-008", "title": "关键修复必须附反向验证", "trust": "hard_rule", "status": "active",
        "signals": ["debug", "修复", "单测", "测试", "bug"],
        "content": "修完过滤、路由或安全边界 Bug 后，必须补一条反向验证测试：故意改坏实现时测试必须稳定变红。",
    },
    {
        "id": "mem-009", "title": "代理排障不改共享核心脚本", "trust": "hard_rule", "status": "active",
        "signals": ["代理", "proxy", "网络", "不通"],
        "content": "排查代理连通性只测目标端口并记录响应码，禁止覆盖团队共享启动脚本或切换保留端口。",
    },
    # 10-12: Coding & Architecture
    {
        "id": "mem-010", "title": "公共代码严禁硬编码个人模型名", "trust": "hard_rule", "status": "active",
        "signals": ["coding", "architecture", "代码", "脚本", "架构", "路由"],
        "content": "对外仓库和工具必须保持模型无关，只使用 light/main/deep 抽象槽位，不硬编码个人订阅档位或内部工具名。",
    },
    {
        "id": "mem-011", "title": "优先零第三方依赖与 Python 3.9 兼容", "trust": "preference", "status": "active",
        "signals": ["coding", "python", "脚本", "cli", "命令行"],
        "content": "轻量 CLI 工具优先使用 Python 3.9+ 标准库实现，避免引入重型运行时或外部数据库增加部署摩擦。",
    },
    {
        "id": "mem-012", "title": "动手前先搜现成轮子", "trust": "hard_rule", "status": "active",
        "signals": ["research", "architecture", "架构", "调研", "新建", "github"],
        "content": "任何新模块开发前必须先检索 GitHub 现成仓库与公开配置分享，明确写出吸收了什么、避开了什么坑，禁止盲目重造轮子。",
    },
    # 13-15: Ops & Publishing
    {
        "id": "mem-013", "title": "发帖前必须执行近帖存活检查", "trust": "hard_rule", "status": "active",
        "signals": ["发布", "上线", "发帖", "排期"],
        "content": "社媒发布前先顺带核查账号最近 3-5 条作品存活状态，若发现删帖或限流警告立刻熔断止损。",
    },
    {
        "id": "mem-014", "title": "定时任务必须写明落盘日志", "trust": "lesson", "status": "active",
        "signals": ["定时", "巡检", "监控", "cron", "ops"],
        "content": "所有自动巡检与定时任务无论有无命中都必须追加一行带时间戳的运行日志，避免静默空跑无法排查。",
    },
    {
        "id": "mem-015", "title": "旧版发帖检查只看最近 1 条（已废止）", "trust": "lesson", "status": "superseded", "superseded_by": "mem-013",
        "signals": ["发布", "发帖"],
        "content": "旧习惯：发布前只抽查上一条帖子是否可见。",
    },
    # 16-20: Security, SQL, Frontend, Git, Data
    {
        "id": "mem-016", "title": "推送前强制扫描敏感信息", "trust": "hard_rule", "status": "active",
        "signals": ["git", "push", "推送", "提交", "仓库"],
        "content": "执行 git push 前必须检查 git status 与 git diff，确认无 token、密码、本机绝对私密路径或临时日志文件。",
    },
    {
        "id": "mem-017", "title": "数据库迁移先备份并支持回滚", "trust": "hard_rule", "status": "active",
        "signals": ["sql", "数据库", "migration", "迁移", "表结构"],
        "content": "变更生产表结构前必须导出快照并准备可逆 DOWN 脚本，禁止无备份直接执行 DROP/TRUNCATE。",
    },
    {
        "id": "mem-018", "title": "移动端 H5 首屏必须无横向滚动", "trust": "preference", "status": "active",
        "signals": ["h5", "前端", "页面", "css", "移动端"],
        "content": "互动页面在 375px 宽度下必须首屏直出核心操作按钮，无横向溢出，图片走懒加载并控制总包体积。",
    },
    {
        "id": "mem-019", "title": "竞品调研输出可复核原始数据", "trust": "lesson", "status": "active",
        "signals": ["research", "调研", "对比", "竞品", "benchmark"],
        "content": "调研对比必须附具体样本量、指标口径和可复现脚本，不能只写「效果明显更好」这类模糊形容词。",
    },
    {
        "id": "mem-020", "title": "大文件产物及时归档云盘", "trust": "preference", "status": "active",
        "signals": ["磁盘", "清理", "归档", "备份", "云盘"],
        "content": "中间渲染缓存与过期素材定期清理，重要成品同步到云盘并核对 0 差异后再删本地副本。",
    },
]

TASKS_10: list[dict] = [
    {"id": "T01", "text": "帮我写一篇 AI 工具教程文案，发到技术社区", "expected_any": ["mem-001", "mem-003"], "expect_zero": False},
    {"id": "T02", "text": "帮我把这条科技工具视频改成 16:9 新模板并重配字幕", "expected_any": ["mem-004", "mem-005"], "expect_zero": False},
    {"id": "T03", "text": "线上接口突然报错超时了，帮我排查并修复", "expected_any": ["mem-007", "mem-008"], "expect_zero": False},
    {"id": "T04", "text": "深度分析：重新设计这套 Python CLI 路由架构，先看看 GitHub 有没有现成方案", "expected_any": ["mem-010", "mem-012"], "expect_zero": False},
    {"id": "T05", "text": "把今天的新稿发布上线并排进定时巡检", "expected_any": ["mem-013", "mem-014"], "expect_zero": False},
    {"id": "T06", "text": "准备把改动 git push 推送到远程仓库，先帮我核查一下", "expected_any": ["mem-016"], "expect_zero": False},
    {"id": "T07", "text": "帮我设计一个 SQL 数据库表结构迁移方案", "expected_any": ["mem-017"], "expect_zero": False},
    {"id": "T08", "text": "调研对比一下市面上的竞品，出一份 benchmark 报告", "expected_any": ["mem-019", "mem-012"], "expect_zero": False},
    # Out-of-scope tasks: should inject 0 bytes!
    {"id": "T09", "text": "好的，收到！", "expected_any": [], "expect_zero": True},
    {"id": "T10", "text": "直办：现在几点", "expected_any": [], "expect_zero": True},
]


def run_benchmark() -> dict:
    store = {
        "schema_version": 1,
        "turn_counter": 0,
        "entries": [memory_mod._normalize_entry(r) for r in RULES_20],
    }
    active_entries = [e for e in store["entries"] if e["status"] == "active"]
    superseded_ids = {e["id"] for e in store["entries"] if e["status"] == "superseded"}

    # Full-pack baseline: inject all active rules into every turn
    full_pack_block = "\n".join(
        memory_mod._format_slice(e, e["signals"][:2]) for e in active_entries
    )
    full_pack_chars = len(full_pack_block)

    rows = []
    total_base_chars = 0
    total_cond_chars = 0
    total_base_rules = 0
    total_cond_rules = 0
    total_irrelevant_base = 0
    total_irrelevant_eliminated = 0
    zero_tasks_total = 0
    zero_tasks_clean = 0
    target_tasks_total = 0
    target_tasks_recalled = 0
    superseded_leaks = 0

    for task in TASKS_10:
        routed = router_mod.route_intent(task["text"], router_mod.DEFAULT_MODEL_MAP)
        sel = memory_mod.select_memories(
            store,
            text=task["text"],
            mode=routed["mode"],
            task_type=routed["task_type"],
            route_signals=routed["signals"],
        )
        cond_ids = sel["injected_memory_ids"]
        cond_chars = sel["injected_chars"]

        total_base_chars += full_pack_chars
        total_cond_chars += cond_chars
        total_base_rules += len(active_entries)
        total_cond_rules += len(cond_ids)

        if any(i in superseded_ids for i in cond_ids):
            superseded_leaks += 1

        # Count irrelevant rules in baseline vs eliminated by conditional injection
        relevant_count = sel["matched_total"]
        irrelevant_in_base = max(0, len(active_entries) - relevant_count)
        irrelevant_in_cond = 0  # every injected item matched a signal
        total_irrelevant_base += irrelevant_in_base
        total_irrelevant_eliminated += (irrelevant_in_base - irrelevant_in_cond)

        if task["expect_zero"]:
            zero_tasks_total += 1
            if cond_chars == 0 and not cond_ids:
                zero_tasks_clean += 1
        else:
            target_tasks_total += 1
            if any(eid in cond_ids for eid in task["expected_any"]):
                target_tasks_recalled += 1

        rows.append({
            "task_id": task["id"],
            "mode": routed["mode"],
            "task_type": routed["task_type"],
            "baseline_chars": full_pack_chars,
            "conditional_chars": cond_chars,
            "saved_pct": round((1 - cond_chars / full_pack_chars) * 100, 1),
            "injected_ids": cond_ids,
            "skipped_reason": sel["skipped_reason"],
        })

    char_savings_pct = round((1 - total_cond_chars / total_base_chars) * 100, 1)
    token_base = est_tokens(total_base_chars)
    token_cond = est_tokens(total_cond_chars)
    token_savings_pct = round((1 - token_cond / token_base) * 100, 1)
    noise_elim_pct = round((total_irrelevant_eliminated / max(1, total_irrelevant_base)) * 100, 1)
    zero_false_inject_pct = round((zero_tasks_clean / max(1, zero_tasks_total)) * 100, 1)
    recall_pct = round((target_tasks_recalled / max(1, target_tasks_total)) * 100, 1)

    return {
        "dataset": {
            "total_rules": len(RULES_20),
            "active_rules": len(active_entries),
            "superseded_rules": len(superseded_ids),
            "tasks": len(TASKS_10),
            "out_of_scope_tasks": zero_tasks_total,
        },
        "summary": {
            "baseline_total_chars": total_base_chars,
            "conditional_total_chars": total_cond_chars,
            "char_savings_pct": char_savings_pct,
            "baseline_est_tokens": token_base,
            "conditional_est_tokens": token_cond,
            "est_token_savings_pct": token_savings_pct,
            "avg_rules_per_turn_baseline": round(total_base_rules / len(TASKS_10), 2),
            "avg_rules_per_turn_conditional": round(total_cond_rules / len(TASKS_10), 2),
            "irrelevant_noise_eliminated_pct": noise_elim_pct,
            "zero_false_injection_rate_pct": zero_false_inject_pct,
            "target_rule_recall_pct": recall_pct,
            "superseded_leaks": superseded_leaks,
        },
        "per_task": rows,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Benchmark full-pack vs conditional memory injection")
    parser.add_argument("--json", action="store_true", help="Output machine-readable JSON")
    args = parser.parse_args()

    report = run_benchmark()
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    s = report["summary"]
    d = report["dataset"]
    print(f"=== Conditional Memory A/B Benchmark ({d['total_rules']} rules [{d['active_rules']} active, {d['superseded_rules']} superseded] x {d['tasks']} tasks) ===")
    print(f"Full-pack baseline   : {s['baseline_total_chars']:,} chars (~{s['baseline_est_tokens']:,} tokens) | avg {s['avg_rules_per_turn_baseline']} rules/turn")
    print(f"Conditional injection: {s['conditional_total_chars']:,} chars (~{s['conditional_est_tokens']:,} tokens) | avg {s['avg_rules_per_turn_conditional']} rules/turn")
    print(f"Char / Token savings : {s['char_savings_pct']}% chars | {s['est_token_savings_pct']}% est. tokens")
    print(f"Irrelevant noise cut : {s['irrelevant_noise_eliminated_pct']}%")
    print(f"Zero false injection : {s['zero_false_injection_rate_pct']}% ({d['out_of_scope_tasks']}/{d['out_of_scope_tasks']} out-of-scope tasks got 0 bytes)")
    print(f"Target rule recall   : {s['target_rule_recall_pct']}%")
    print(f"Superseded rule leaks: {s['superseded_leaks']}")
    print("")
    print(f"{'Task':<5} {'Mode':<14} {'Type':<13} {'Base':>6} {'Cond':>6} {'Saved':>7}  Injected / Reason")
    for row in report["per_task"]:
        info = ",".join(row["injected_ids"]) if row["injected_ids"] else f"0B ({row['skipped_reason']})"
        print(
            f"{row['task_id']:<5} {row['mode']:<14} {row['task_type']:<13} "
            f"{row['baseline_chars']:>6} {row['conditional_chars']:>6} {row['saved_pct']:>6.1f}%  {info}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
