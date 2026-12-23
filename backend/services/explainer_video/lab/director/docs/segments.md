# 分段推进（EXPLAINER_UNTIL）

一次只跑一段，产物落盘，出错了只回这一段重跑。管理员 11-11 定。

## 五段

| 段 | 做什么 | 产物 | 闸门 |
|---|---|---|---|
| research | 找证据 | 事实卡（主张 + 逐字引文 + 出处 + 限定条件） | 引文逐字命中、数字有据、≥3 检索 / 3 被引来源 / 2 出版方 / 4 张卡 |
| contract | 写可判的话 | brief + 剧本（节拍 beats） | 时长、读速、字幕时钟、节拍连续、符号闭包 |
| board | 图上的数 | 分镜 + 每镜 `data` 声明（`board-report.json`） | 分镜过审、声明自洽（数独行列宫、分项合计、表格合计） |
| canvas | 照合同画 | 代表镜头的源码 + 关键帧 + 审片结论（`canvas-report.json`） | 几何硬检查 + 审片逐条签字 + style 审 |
| cut | 拼接与判定 | 成片 + 发布判定 | 跨镜一致、可追溯到镜头 |

## 怎么用

```bash
# 研究：写完事实卡就停
python -m services.explainer_video.lab.director.stages.editorial <folder> \
  --topic "…" --until research

# 合同：brief + 节拍 + 双审，交稿就停（同一个目录）
python -m services.explainer_video.lab.director.stages.editorial <folder> \
  --topic "…" --until contract

# 数据：只写分镜、只审分镜，finish_board 就停
python -m services.explainer_video.lab.director.stages.visual <visual> \
  --editorial <editorial> --until board

# 绘制：真的画代表镜头（2–3 个）并通过 style 审，就停
python -m services.explainer_video.lab.director.stages.visual <visual> \
  --editorial <editorial> --until canvas
```

绘制段会把这个会话切到串行模式（`pilot_parallel=False`）：并行模式在视觉段里不画任何镜头，
代表镜头要到整片段才画，那样"绘制段"就没有产物。

后台/流水线用环境变量：`EXPLAINER_UNTIL=research`。默认 `cut`，与旧的一次跑完一致。
段名也接受产物名（`facts` / `beats` / `data` / `cut`）和中文（`证据` / `合同` / `数据` / `整片`）。

## 段边界是工具集，不是提示词

跑到研究段为止时，这一段的工具里**没有** `set_brief` / `write_story` / `patch_story` / `submit_story`，
也没有 `finish_research` 以外的收尾方式。所以"这一段只做这一件事"是事实，不是请求。
`inspect_editorial` 在这一段也只返回证据相关字段（剧本 schema、brief、审查记录都不给）。

## 停下来的样子

停下来不是报错。研究段收尾时 `finish_research`：

1. 复核证据（`research_gate`）：证据够用、每张卡的引文仍逐字命中来源、数字仍被来源支持、限定条件写明；
2. 通过 → 状态置为 `research_ready`，写 `research-report.json`（含统计、逐项检查、5 张抽样卡给人工看）；
3. 不通过 → 逐条列出还缺什么，段继续。

`research_ready` 是这一段的完成状态：`trace.py` 的 `DONE` 认它，后台报"研究段已完成"而不是"研究与编剧未通过"。
同一个目录再跑 `--until research` 会直接返回，不重新开一场对话。

## 报告长什么样

`research-report.json`：`stats`（检索数、来源数、读成数、被引数、出版方、未打开来源、读了没记卡的）、
`checks`（四项逐条 pass/detail）、`spot_check`（按出版方轮取的 5 张卡，人工看 claim 撑不撑得住 quote）、
`model_calls`、`next`。

## 已知边界

- `cut` 还没有段边界：整片绘制、跨镜审查与拼接都在 `parallel.film` 里一次做完。
- 代码改动会让未完成的运行判为 `inputs changed`（身份哈希变了），所以换段之间不要改 editorial 的代码。
