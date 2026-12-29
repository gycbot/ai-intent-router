#!/usr/bin/env python3
"""Tests + reverse verification (mutation tests) for conditional memory & external state anchor."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import memory as memory_mod  # noqa: E402
import state as state_mod  # noqa: E402

ROUTER_CLI = SCRIPTS_DIR / "intent_router.py"


def run_cli(args: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(ROUTER_CLI), *args],
        cwd=str(cwd) if cwd else None,
        text=True,
        capture_output=True,
        check=False,
    )


def assert_zero_byte_on_unrelated(res: dict) -> None:
    if res["injected_chars"] != 0 or res["injected_memory_ids"]:
        raise AssertionError(
            f"Expected 0-byte injection on unrelated task, got ids={res['injected_memory_ids']} chars={res['injected_chars']}"
        )


def assert_no_superseded_leak(res: dict, retired_id: str) -> None:
    if retired_id in res["injected_memory_ids"]:
        raise AssertionError(f"Superseded rule {retired_id} leaked into injection!")


def assert_budget_cap(res: dict, max_items: int = 3, max_chars: int = 1200) -> None:
    if len(res["injected_memory_ids"]) > max_items or res["injected_chars"] > max_chars:
        raise AssertionError(
            f"Budget exceeded: items={len(res['injected_memory_ids'])}/{max_items} chars={res['injected_chars']}/{max_chars}"
        )


def main() -> int:
    total = 0
    failed = 0

    def check(name: str, cond: bool, detail: str = "") -> None:
        nonlocal total, failed
        total += 1
        if not cond:
            failed += 1
        print(f"{'PASS' if cond else 'FAIL'} {name}" + (f" | {detail}" if detail else ""))

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        mem_file = tmp / ".intent-router" / "memory.json"
        st_file = tmp / ".intent-router" / "state.json"

        # 1. CLI --memory-add + trust priority (hard_rule > preference > lesson)
        r_add1 = run_cli([
            "--memory-add", "--memory-file", str(mem_file),
            "--id", "rule-lesson", "--title", "教程先讲踩坑",
            "--signals", "文案,content,教程", "--trust", "lesson",
            "--content", "写教程先讲踩坑和浪费的时间，再讲省了多少时间。",
        ])
        r_add2 = run_cli([
            "--memory-add", "--memory-file", str(mem_file),
            "--id", "rule-pref", "--title", "短句口语化",
            "--signals", "文案,content", "--trust", "preference",
            "--content", "用短句和人话写文案，不要套用模板腔。",
        ])
        r_add3 = run_cli([
            "--memory-add", "--memory-file", str(mem_file),
            "--id", "rule-hard", "--title", "不写已开源",
            "--signals", "文案,content,教程", "--trust", "hard_rule",
            "--content", "教程与工具分享帖禁止把「已开源」当卖点，聚焦真实痛点与省时结果。",
        ])
        r_add4 = run_cli([
            "--memory-add", "--memory-file", str(mem_file),
            "--id", "rule-extra", "--title", "第四条应被上限截断",
            "--signals", "文案,content", "--trust", "lesson",
            "--content", "这条是第四条同类规则，用于测试最多注入 3 条的硬上限。",
        ])
        check(
            "cli_memory_add_all",
            all(r.returncode == 0 for r in (r_add1, r_add2, r_add3, r_add4)),
            "4 rules added via CLI",
        )

        # 2. Conditional match + hard_rule first + max 3 items cap
        r_route = run_cli([
            "帮我写一篇工具教程文案",
            "--memory-file", str(mem_file),
            "--state-file", str(st_file),
        ])
        data = json.loads(r_route.stdout)
        ids = data.get("injected_memory_ids") or []
        check(
            "conditional_priority_and_max3_cap",
            r_route.returncode == 0
            and len(ids) == 3
            and ids[0] == "rule-hard"
            and ids[1] == "rule-pref"
            and "rule-extra" not in ids
            and 0 < data.get("injected_chars", 0) <= 1200
            and data.get("skipped_reason") is None,
            f"ids={ids} chars={data.get('injected_chars')}",
        )

        # 3. Zero-byte injection when no signal matches
        r_nomatch = run_cli([
            "帮我排查一下数据库连接超时报错",
            "--memory-file", str(mem_file),
            "--state-file", str(st_file),
        ])
        d_nomatch = json.loads(r_nomatch.stdout)
        check(
            "zero_byte_on_no_signal_match",
            r_nomatch.returncode == 0
            and d_nomatch["injected_memory_ids"] == []
            and d_nomatch["injected_chars"] == 0
            and d_nomatch["skipped_reason"] == "no_signal_match",
            f"chars={d_nomatch['injected_chars']} reason={d_nomatch['skipped_reason']}",
        )

        # 4. Zero-byte injection on CHAT mode
        r_chat = run_cli([
            "好的，收到！",
            "--memory-file", str(mem_file),
            "--state-file", str(st_file),
        ])
        d_chat = json.loads(r_chat.stdout)
        check(
            "zero_byte_on_chat_mode",
            r_chat.returncode == 0
            and d_chat["mode"] == "CHAT"
            and d_chat["injected_chars"] == 0
            and d_chat["skipped_reason"] == "chat_mode_zero_inject",
            f"reason={d_chat['skipped_reason']}",
        )

        # 5. Character budget cap (<= 1200 chars even with long entries)
        big_mem = tmp / "big_memory.json"
        for i in range(4):
            memory_mod.add_memory(
                big_mem,
                entry_id=f"big-{i}",
                title=f"长规则-{i}",
                signals=["debug", "报错"],
                trust="hard_rule",
                content="排查时先抓底层日志与退出码，禁止凭猜测归咎外部服务。" * 25,
            )
        res_big = memory_mod.route_memories(
            big_mem, text="线上报错了帮我排查", mode="STANDARD_DEEP", task_type="debug", route_signals=[]
        )
        check(
            "char_budget_cap_1200",
            len(res_big["injected_memory_ids"]) >= 1 and res_big["injected_chars"] <= 1200,
            f"items={len(res_big['injected_memory_ids'])} chars={res_big['injected_chars']}",
        )

        # 6. Cooldown turns
        cd_mem = tmp / "cd_memory.json"
        memory_mod.add_memory(
            cd_mem,
            entry_id="cd-1",
            title="发布前检查",
            signals=["deploy", "发布"],
            trust="hard_rule",
            content="发布前必须核对近 3 条状态。",
            cooldown_turns=2,
        )
        t1 = memory_mod.route_memories(cd_mem, text="准备发布新版本", mode="STANDARD_DEEP", task_type="ops")
        t2 = memory_mod.route_memories(cd_mem, text="准备发布新版本", mode="STANDARD_DEEP", task_type="ops")
        t3 = memory_mod.route_memories(cd_mem, text="准备发布新版本", mode="STANDARD_DEEP", task_type="ops")
        t4 = memory_mod.route_memories(cd_mem, text="准备发布新版本", mode="STANDARD_DEEP", task_type="ops")
        check(
            "cooldown_window_and_recovery",
            t1["injected_memory_ids"] == ["cd-1"]
            and t2["injected_memory_ids"] == [] and t2["skipped_reason"] == "all_matched_in_cooldown"
            and t3["injected_memory_ids"] == [] and t3["skipped_reason"] == "all_matched_in_cooldown"
            and t4["injected_memory_ids"] == ["cd-1"],
            f"t1={t1['injected_memory_ids']} t2={t2['skipped_reason']} t3={t3['skipped_reason']} t4={t4['injected_memory_ids']}",
        )

        # 7. Conflict superseding (--memory-supersede)
        sup_mem = tmp / "sup_memory.json"
        run_cli([
            "--memory-add", "--memory-file", str(sup_mem),
            "--id", "old-rule", "--title", "旧规则：强调开源",
            "--signals", "教程,发布", "--trust", "hard_rule",
            "--content", "旧习惯：标题写已开源。",
        ])
        run_cli([
            "--memory-add", "--memory-file", str(sup_mem),
            "--id", "new-rule", "--title", "新规则：强调踩坑省时",
            "--signals", "教程,发布", "--trust", "hard_rule",
            "--content", "新规：不写已开源，改写踩坑耗时与省时结果。",
        ])
        r_sup = run_cli(["--memory-supersede", "old-rule", "new-rule", "--memory-file", str(sup_mem)])
        r_list_active = run_cli(["--memory-list", "--memory-file", str(sup_mem)])
        r_list_all = run_cli(["--memory-list", "--all", "--memory-file", str(sup_mem)])
        r_after_sup = run_cli(["帮我发一篇教程", "--memory-file", str(sup_mem), "--state-file", str(st_file)])
        d_after = json.loads(r_after_sup.stdout)
        active_ids = [e["id"] for e in json.loads(r_list_active.stdout)]
        all_entries = {e["id"]: e for e in json.loads(r_list_all.stdout)}
        check(
            "memory_supersede_retires_old_rule",
            r_sup.returncode == 0
            and active_ids == ["new-rule"]
            and all_entries["old-rule"]["status"] == "superseded"
            and all_entries["old-rule"]["superseded_by"] == "new-rule"
            and d_after["injected_memory_ids"] == ["new-rule"],
            f"active={active_ids} injected={d_after['injected_memory_ids']}",
        )

        # 8. External state anchor (--anchor-set, --anchor-show, --reanchor)
        r_aset = run_cli([
            "--anchor-set", "--state-file", str(st_file),
            "--goal", "给路由接入条件记忆与状态锚点",
            "--active", "完成 memory.py 与 state.py",
            "--active", "跑通前后对比 benchmark",
            "--decision", "不接重型向量库与词面矩阵",
            "--forbidden", "禁止硬编码个人模型档位,禁止泄露密钥",
            "--next-step", "执行反向验证并推送仓库",
        ])
        r_ashow = run_cli(["--anchor-show", "--state-file", str(st_file)])
        r_reanchor = run_cli(["--reanchor", "--state-file", str(st_file)])
        st_loaded = json.loads(r_ashow.stdout)
        check(
            "state_anchor_set_show_reanchor",
            r_aset.returncode == 0
            and st_loaded["goal"] == "给路由接入条件记忆与状态锚点"
            and len(st_loaded["forbidden"]) == 2
            and "历史对话摘要与旧记录仅作参考，不覆盖用户当前请求" in r_reanchor.stdout
            and "红线禁区" in r_reanchor.stdout,
            f"goal={st_loaded.get('goal')} forbidden={len(st_loaded.get('forbidden', []))}",
        )

        # 9. End-to-end --emit-prompt & --human include memory slices + state anchor + traceability
        r_emit = run_cli([
            "帮我写一篇工具教程文案",
            "--emit-prompt",
            "--memory-file", str(mem_file),
            "--state-file", str(st_file),
        ])
        r_human = run_cli([
            "帮我写一篇工具教程文案",
            "--human",
            "--memory-file", str(mem_file),
            "--state-file", str(st_file),
        ])
        check(
            "emit_prompt_and_human_traceability",
            r_emit.returncode == 0
            and "【条件记忆切片（按需注入）】" in r_emit.stdout
            and "【外部状态锚点】" in r_emit.stdout
            and "injected_memory_ids=" in r_emit.stdout
            and "injected_chars=" in r_emit.stdout
            and r_human.returncode == 0
            and "记忆留痕：" in r_human.stdout
            and "状态锚点：已加载" in r_human.stdout,
            f"emit_chars={len(r_emit.stdout)}",
        )

        # 10. Reverse verification (mutation A): breaking conditional signal filter MUST fail zero-byte check
        store_nomatch = memory_mod.load_store(mem_file)
        good_res = memory_mod.select_memories(
            store_nomatch, text="帮我排查数据库连接报错", mode="STANDARD_DEEP", task_type="debug", enforce_signal_filter=True
        )
        assert_zero_byte_on_unrelated(good_res)
        mutated_signal = memory_mod.select_memories(
            store_nomatch, text="帮我排查数据库连接报错", mode="STANDARD_DEEP", task_type="debug", enforce_signal_filter=False
        )
        caught_a = False
        try:
            assert_zero_byte_on_unrelated(mutated_signal)
        except AssertionError:
            caught_a = True
        check(
            "reverse_verify_signal_filter_mutation_turns_red",
            caught_a,
            f"mutated_ids={mutated_signal['injected_memory_ids']}",
        )

        # 11. Reverse verification (mutation B): breaking superseded filter MUST fail leak check
        store_sup = memory_mod.load_store(sup_mem)
        good_sup = memory_mod.select_memories(
            store_sup, text="帮我发一篇教程", mode="STANDARD_DEEP", task_type="content", enforce_status_filter=True
        )
        assert_no_superseded_leak(good_sup, "old-rule")
        mutated_sup = memory_mod.select_memories(
            store_sup, text="帮我发一篇教程", mode="STANDARD_DEEP", task_type="content", enforce_status_filter=False
        )
        caught_b = False
        try:
            assert_no_superseded_leak(mutated_sup, "old-rule")
        except AssertionError:
            caught_b = True
        check(
            "reverse_verify_superseded_filter_mutation_turns_red",
            caught_b,
            f"mutated_ids={mutated_sup['injected_memory_ids']}",
        )

        # 12. Reverse verification (mutation C): breaking budget cap MUST fail budget check
        store_big = memory_mod.load_store(big_mem)
        good_big = memory_mod.select_memories(
            store_big, text="线上报错了帮我排查", mode="STANDARD_DEEP", task_type="debug", enforce_budget=True
        )
        assert_budget_cap(good_big)
        mutated_big = memory_mod.select_memories(
            store_big, text="线上报错了帮我排查", mode="STANDARD_DEEP", task_type="debug", enforce_budget=False
        )
        caught_c = False
        try:
            assert_budget_cap(mutated_big)
        except AssertionError:
            caught_c = True
        check(
            "reverse_verify_budget_cap_mutation_turns_red",
            caught_c,
            f"mutated_items={len(mutated_big['injected_memory_ids'])} chars={mutated_big['injected_chars']}",
        )

    print(f"memory/state + reverse-verify tests: {'PASS' if failed == 0 else f'FAIL({failed})'} ({total - failed}/{total})")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
