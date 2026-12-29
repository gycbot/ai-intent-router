# ai-intent-router

> **别再硬省额度返工 5 轮，也别在额度刷新前随便找事瞎烧。**
> 一套**零 Token 消耗、完全模型无关**的 AI Agent 提效工具：**前置智能路由（意图 + 额度 + 历史任务）+ 自动选思维链 / 行为链 + 定向提示词骨架 + 五维意图解码 + 防敷衍结案硬校验**。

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
| **1b. 思维链 / 行为链 / 提示词骨架** | `reasoning_chain` / `action_chain` / `prompt_skeleton`，以及 `--emit-prompt` | 按档位和任务类型选好思考顺序与执行步骤，并给出背景 / 约束 / 验收标准三段骨架。公式：**AI Model + Context = Output**。 |
| **2. 五维意图解码** | `prompts/five-question-decoder.md` | 动手前先用 5 问重写问题定义（触发点 / 真实目的 / 隐含缺口 / 举一反三 / 当下第一波），拒绝按字面敷衍。 |
| **3. 零孤岛入口 + 结案硬校验** | `install.sh --init-project` + `ai-intent-gate` | 自动把规则挂进项目 `AGENTS.md` 与 `.cursor/rules/` 消灭规则孤岛；结案前硬校验 `INTENT_CARD.md`，只交定时任务、周计划或空头 SOP 的伪闭环直接报错打回。 |

---


## AI Model + Context = Output：自动选思维链、行为链和定向提示词

同样的模型、同样的输入，结果可以差出一大截。模型这一半大家共用，拉开差距的是上下文：背景、约束、验收标准，以及模型按什么顺序想、按什么步骤做。

`ai-intent-router` 在判定档位（`CHAT` / `DIRECT` / `STANDARD_DEEP` / `HEAVY_DEEP`）之后，再用轻量关键词识别任务类型（`coding` / `research` / `content` / `architecture` / `debug` / `ops`），并在 JSON 里给出三个一等字段：

| 字段 | 作用 |
| :--- | :--- |
| `reasoning_chain` | 思维链名称 + 思考步骤。深度档会走到「意图解码 → 约束提取 → 多视角反查 → 方案收敛」。 |
| `action_chain` | 行为链名称 + 执行步骤。深度档会走到「盘点已有资产 → 产出第一版真产物 → 对照验收硬校验 → 交付」。 |
| `prompt_skeleton` | 定向提示词骨架，固定三段：背景 / 约束 / 验收标准，并附上本次选中的两条链，可直接喂给任意大模型。 |

```bash
# JSON：档位 + 思维链 + 行为链 + 提示词骨架
ai-intent-router "帮我给小红书写一篇 AI 工具对比文案"

# 人类可读摘要
ai-intent-router "帮我给小红书写一篇 AI 工具对比文案" --human

# 直接打印可复制粘贴给任意 AI 的增强上下文
ai-intent-router "帮我给小红书写一篇 AI 工具对比文案" --emit-prompt
```

`--emit-prompt` 示例输出（节选）：

```text
# 增强上下文（由 ai-intent-router 生成，适用于任意大模型）
# AI Model + Context = Output

路由档位：STANDARD_DEEP ｜ 模型槽位：main（main-model） ｜ 任务类型：内容创作

【背景】
用户原话：「帮我给小红书写一篇 AI 工具对比文案」。任务类型：内容创作，按标准档处理。

【约束】
遵守用户给出的篇幅、格式、语言和命名；不改动用户没要求改的部分。

【验收标准】
交付的是真实、可核对的成品，不是建议清单。

【思维链：内容创作·标准解码链】
1. 意图解码：为什么现在提这件事，背后真正卡住的是什么
2. 目标对齐：最终要改变哪个结果，不停在随口举的例子上
3. 约束提取：受众、篇幅、格式、不能碰的地方
...

【行为链：内容创作·标准交付链】
1. 盘点已有资产：先翻现有文件、素材和历史记录，不从零猜
2. 补齐上下文：写清背景、约束与验收标准，缺关键信息才提问
3. 产出可直接发布的第一版成稿（标题、正文、必要配图说明）
...
```

如果带了额度参数并且档位被升级，思维链和行为链会按升级后的档位重新选择。

## 条件记忆切片 + 外部状态锚点（省下 89.4% 记忆上下文开销）

把所有规则和历史经验一股脑塞进 `CLAUDE.md` / `AGENTS.md`，踩过坑的人都知道后果：
- 规则一多，每次对话不管需不需要都把几千字全塞进去，**上下文越塞越脏、模型越答越钝**；
- 新规覆盖旧规时，旧经验还躺在同一份长文档里，模型反复犯早就修过的老错；
- 对话一长触发自动压缩，当前主目标、已定决策和红线禁区瞬间失忆。

我们在对比了多个轻量文件记忆方案（分层热/温/冷文件、冲突废止标记、压缩后重锚、路径/信号条件路由）后，**避开了重型向量库和召回易掉队的词面矩阵**，直接用 Python 标准库把两件最实用的事融进了路由层：

1. **条件记忆切片库（`scripts/memory.py` → `.intent-router/memory.json`）**
   - 只有当当前输入或判出的任务类型命中 `signals` 时才注入对应 `active` 条目（`hard_rule` > `preference` > `lesson`），硬上限 **3 条 / 1200 字符**；
   - **对不上信号就零字节注入**（闲聊或无关任务 `injected_chars = 0`，绝不污染上下文）；
   - 支持 `cooldown_turns` 冷却防刷屏，支持 `--memory-supersede <old_id> <new_id>` 直接打废旧规则，杜绝旧规回魂；
   - 每次路由在 JSON / `--human` / `--emit-prompt` 中全程留痕：`injected_memory_ids`、`injected_chars`、`skipped_reason`。

2. **外部状态锚点（`scripts/state.py` → `.intent-router/state.json`）**
   - 独立于对话上下文保存当前 `goal`（主目标）、`active_items`（进行中）、`decisions`（已定决策）、`forbidden`（红线禁区）、`next_step`（下一步）；
   - 压缩或新开会话后跑 `ai-intent-router --reanchor` 一键吐出强锚定块，并显式声明「历史对话摘要与旧记录仅作参考，不覆盖用户当前请求与硬规则」。

### 实测对比（20 条真实规则 × 10 个典型任务，可复现）

运行 `python3 benchmarks/memory_ab_bench.py` 的实测结果：

| 指标 | 整包全塞基线（18 条活跃规则每轮全注入） | 条件按需注入（上限 3 条 / 1200 字） | 实测变化 |
| :--- | :---: | :---: | :---: |
| 10 轮总注入字符 / 估算 Token | 17,190 字符（约 8,595 Token） | **1,817 字符（约 908 Token）** | **节省 89.4%** |
| 单轮平均注入规则数 | 18.0 条 | **1.8 条** | **减少 90%** |
| 无关噪声规则剔除率 | 0% | **100.0%** | 零冗余干扰 |
| 范围外任务零误注入率 | 0%（闲聊/直办照塞全包） | **100.0%（2/2 零字节）** | 彻底不污染 |
| 核心规则召回率 / 已废止旧规泄漏 | 100% / 易混入旧规 | **100.0% / 0 泄漏** | 冲突彻底隔离 |

### 常用命令

```bash
# 1. 新增条件记忆（trust: hard_rule / preference / lesson）
ai-intent-router --memory-add \
  --id rule-01 --title "教程先讲踩坑与省时" \
  --signals "教程,文案,content" --trust hard_rule \
  --content "写教程先讲真实踩坑和浪费的时间，再讲用完省下多少时间。"

# 2. 新规替代旧规（直接打废旧条，后续永不注入）
ai-intent-router --memory-supersede rule-old rule-01
ai-intent-router --memory-list --human          # 默认只看 active
ai-intent-router --memory-list --all --human    # 查看含已废止条目

# 3. 写入外部状态锚点 & 压缩后一键重锚
ai-intent-router --anchor-set \
  --goal "打通条件记忆与状态锚点" \
  --active "跑通对比基准" --decision "零第三方依赖" \
  --forbidden "禁止硬编码个人模型档位" --next-step "跑反向验证"
ai-intent-router --anchor-show
ai-intent-router --reanchor

# 4. 路由时自动按需挂载命中记忆 + 状态锚点并全程留痕
ai-intent-router "帮我写一篇工具教程文案" --emit-prompt
```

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

### 1. 运行内置自测（10 个意图用例 + 10 个额度用例 + 9 个链路用例，另有 8 个结案校验用例）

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
1. 在 `AGENTS.md` 追加规则指针，并在 `CLAUDE.md` 追加思维链 / 行为链片段（兼容支持 `AGENTS.md` 的工具）；
2. 生成 `.cursor/rules/ai-intent-router.mdc`（`alwaysApply: true`，Cursor 开箱即用）；
3. 生成 `INTENT_CARD.md` 标准五维解码卡模板。

---

## 仓库结构

```text
ai-intent-router/
├── install.sh                       # 一键安装 + 项目初始化脚本
├── scripts/
│   ├── intent_router.py             # 前置智能判断层（意图 + 额度 + 记忆 + 状态锚点）
│   ├── memory.py                    # 条件记忆切片库（零字节不命中 + 冷却 + 冲突废止）
│   ├── state.py                     # 外部状态锚点与压缩后强重锚（.intent-router/state.json）
│   └── check_intent_gate.py         # 五维解码卡防敷衍结案硬校验
├── tests/
│   └── test_memory_and_state.py     # 条件记忆、状态锚点与反向验证（变异必红）测试
├── benchmarks/
│   └── memory_ab_bench.py           # 20 规则 × 10 任务整包 vs 条件注入可复现对比脚本
├── prompts/
│   └── five-question-decoder.md     # 可直接复制给任意大模型的五问模板
├── templates/
│   ├── INTENT_CARD.md               # 标准五维意图解码卡模板
│   ├── AGENTS.snippet.md            # 可复制进 AGENTS.md 的规则片段
│   └── CLAUDE.snippet.md            # 可复制进 CLAUDE.md 的规则片段
├── examples/
│   ├── quota.example.json           # 套餐剩余额度示例
│   └── history.example.jsonl        # 近期历史任务/返工记录示例
└── assets/
    └── arch-compare.png             # 三段式智能路由架构对比图
```

## License

[MIT](LICENSE)
