# ai-intent-router

> **别再硬省额度返工 5 轮，也别在额度刷新前随便找事瞎烧。**
> 一套**零 Token 消耗、完全模型无关**的 AI Agent 三段式提效工具：**前置智能路由（意图 + 额度 + 历史任务）+ 五维意图解码 + 防敷衍结案硬校验**。

中文 | [English](README_EN.md)

![AI 会员提效三段式智能路由架构对比](assets/arch-compare.png)

---

## 为什么做这个工具？

很多人每个月花几百块开高等级 AI 会员，却越用越亏，90% 都栽在两笔账上：

1. **平时在不该省的地方硬省 → 时间与额度双输**
   舍不得上高配模型，拿轻量档处理模糊需求，结果第 1 轮跑偏、第 2 轮补背景、第 3 轮改方向、第 4 轮贴报错、第 5 轮推倒重来。
   **每一轮返工，模型都要把前面几万 Token 的历史上下文重新读一遍、重算一遍。** 磨 5 轮烧掉的额度，经常比一开始直接上好模型一次挖透还多。
2. **周期末快刷新了 → 盲目找事瞎烧额度**
   临近刷新剩一堆额度，随便丢个无关痛痒的话题让 AI 写篇长分析，额度清零了，产出扔角落连明天都用不上。
3. **无脑手动开 Max 思考模式 → 在窄框框里写更长的废话**
   需求本身没定义对，开 Max 只是在字面框框里多想 5 分钟，最后交出一份 3000 字的「每周复盘计划 / SOP」，当下零真实产物。

---

## 三段式解法（100% 模型无关）

| 阶段 | 工具 / 资产 | 解决什么问题 |
| :--- | :--- | :--- |
| **1. 前置智能判断层** | `ai-intent-router` | 纯本地毫秒级判断，零 Token 消耗。同时吃 **输入复杂度 + 各套餐剩余额度/刷新倒计时 + 历史返工/未收尾任务**，自动选档（`light` / `main` / `deep`），富余额度自动推演高价值补位动作。 |
| **2. 五维意图解码** | `prompts/five-question-decoder.md` | 动手前先用 5 问重写问题定义（触发点 / 真实目的 / 隐含缺口 / 举一反三 / 当下第一波），拒绝按字面敷衍。 |
| **3. 零孤岛入口 + 结案硬校验** | `install.sh --init-project` + `ai-intent-gate` | 自动把规则挂进项目 `AGENTS.md` 与 `.cursor/rules/` 消灭规则孤岛；结案前硬校验 `INTENT_CARD.md`，只交定时任务、周计划或空头 SOP 的伪闭环直接报错打回。 |

---

## 一行命令一键安装

仅需 `python3`（3.9+，零第三方依赖）：

```bash
curl -fsSL https://raw.githubusercontent.com/gycbot/ai-intent-router/main/install.sh | bash
```

安装并顺手初始化当前项目（自动写入 `AGENTS.md` 规则指针、`.cursor/rules/ai-intent-router.mdc` 和 `INTENT_CARD.md` 模板）：

```bash
curl -fsSL https://raw.githubusercontent.com/gycbot/ai-intent-router/main/install.sh | bash -s -- --init-project .
```

本地克隆安装：

```bash
git clone https://github.com/gycbot/ai-intent-router.git
cd ai-intent-router
bash install.sh --init-project /path/to/your-project
```

---

## 30 秒实操示例

### 1. 运行内置自测（20 个路由用例 + 8 个结案校验用例）

```bash
ai-intent-router --selftest
ai-intent-gate --selftest
```

### 2. 带「剩余额度 + 历史任务」做一次真实路由

```bash
ai-intent-router "帮我优化一下出片质量" \
  --quota-json examples/quota.example.json \
  --history-file examples/history.example.jsonl
```

示例输出：

```json
{
  "mode": "HEAVY_DEEP",
  "model_tier": "deep",
  "model_slot": "claude-opus",
  "quota_decision": "upgrade",
  "quota_notes": [
    "需求价值高且深度档额度充足或临近刷新有富余，主动升到深度档，不在该深挖的地方硬省"
  ],
  "next_value_inference": {
    "basis": "history_open_loop",
    "focus": "字幕安全区裁切",
    "open_count": 3,
    "suggestion": "富余额度优先补上历史里反复返工或没做完的「字幕安全区裁切」（3 条未收尾，最近一条：自动化测试脚本补全），当场做出可验证产物，不拿无关话题烧额度。"
  }
}
```

### 3. 结案前跑防敷衍硬校验

```bash
ai-intent-gate INTENT_CARD.md
```

- 若 `当下第一波` 里只有「建一个每周定时任务 / 写一份 SOP」，无真实产物路径 → **退出码 1，直接打回**。
- 只有填齐 5 维并给出真实产物路径（如 `./output/report.md`、`scripts/router.py`）→ **PASS（退出码 0）**。

---

## 任意模型自由配置（不绑任何厂商）

安装后会生成 `~/.config/ai-intent-router/models.json`，你可以把 `light` / `main` / `deep` 三个槽位映射成你手上的任意组合：

| 组合示例 | `light`（轻量档） | `main`（主力档） | `deep`（深度档） |
| :--- | :--- | :--- | :--- |
| 国产性价比组合 | `qwen-flash` | `qwen-max` | `deepseek-r1` |
| 主流旗舰组合 | `deepseek-chat` | `claude-sonnet` | `claude-opus` |
| Gemini + 本地混合 | `ollama/qwen3:8b` | `gemini-2.5-flash` | `gemini-2.5-pro` |

也可以通过环境变量临时覆盖：

```bash
export INTENT_ROUTER_MODELS_JSON='{"light":"ollama/qwen3:8b","main":"deepseek-v3","deep":"claude-opus"}'
```

显式前缀随时手动覆写：
- `深度分析：...` / `深度：...` / `deep: ...` → 强制进入 `deep` 档
- `直办：...` / `direct: ...` → 按字面最快直办，不发散

---

## 集成到 Cursor / Claude Code / AGENTS.md

执行一次即可把规则挂进项目顶层入口，彻底告别「规则写完丢文件夹里 AI 根本不读」：

```bash
bash install.sh --init-project /path/to/your-repo
```

它会自动完成三件事（幂等，重复运行安全）：
1. 在 `AGENTS.md` 追加极简规则指针（兼容 Codex / Claude Code / OpenCode 等所有支持 `AGENTS.md` 的工具）；
2. 生成 `.cursor/rules/ai-intent-router.mdc`（`alwaysApply: true`，Cursor 开箱即用）；
3. 生成 `INTENT_CARD.md` 标准五维解码卡模板。

---

## 仓库结构

```text
ai-intent-router/
├── install.sh                       # 一键安装 + 项目初始化脚本
├── scripts/
│   ├── intent_router.py             # 前置智能判断层（意图 + 额度 + 历史任务）
│   └── check_intent_gate.py         # 五维解码卡防敷衍结案硬校验
├── prompts/
│   └── five-question-decoder.md     # 可直接复制给任意大模型的五问模板
├── templates/
│   └── INTENT_CARD.md               # 标准五维意图解码卡模板
├── examples/
│   ├── quota.example.json           # 套餐剩余额度示例
│   └── history.example.jsonl        # 近期历史任务/返工记录示例
└── assets/
    └── arch-compare.png             # 三段式智能路由架构对比图
```

## License

[MIT](LICENSE)
