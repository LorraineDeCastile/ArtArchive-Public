---
name: artarchive-style-learning
description: 从用户的真实作品、历史修改意见和采用结果中提炼个人美术风格规范，并回填 ArtArchive 系列风格库。在需要整理或更新某个系列（水浒传、三国志、Slot 游戏美术等）的风格规范、分析修改记录、处理 ArtArchive 风格分析任务包时使用。Use when asked to analyse the owner's artwork and revision history, or to work on an ArtArchive style analysis pack.
metadata:
  version: "1.1.1"
  source: ArtArchive
---

# ArtArchive 个人风格学习

目的：理解用户的审美逻辑，把它写成带适用条件的规范。不是统计关键词，也不是总结 AI 的方案。

你不直接修改风格库。你的产出是任务包里的 `output/analysis.json`；ArtArchive 会按任务包和档案记录核对后读入，没有采用依据的内容只会成为给用户的问题。

脚本：本技能目录下的 `scripts/aa_style.py`（Python 标准库，不联网）。

## 1. 找到任务包

```
python scripts/aa_style.py status
python scripts/aa_style.py packs --series <系列>
```

- 每个系列单独分析，互不混用。
- 没有任务包（退出码 3）：请用户在 ArtArchive「系列风格库」首页点「生成风格分析任务包」。任务包由 ArtArchive 从档案中生成，只含本人意见、采用状态和缩小的图片副本；你不要自己去翻用户的原始档案或 PSD。
- 如果当前工作文件夹本身就是任务包，直接使用它。

## 2. 阅读材料

按任务包的 `AGENTS.md` 阅读 `input/` 和 `images/`。要点：

- `input/comments.json`：全部是用户本人的话，带采用状态。「未核实是否采用」的意见不能单独支撑一条规范。
- `images/compare/`：已采用意见的修改前、修改后图片。逐组查看，弄清楚实际改了什么、改到什么程度。
- `images/works/`：代表作品或各角色定稿。
- `python scripts/aa_style.py brief --series <系列>` 可以看到风格库当前已确立的规范，用于对照，不要照抄。

## 3. 分析

方法见 [references/analysis-method.md](references/analysis-method.md)，输出字段见 [references/output-format.md](references/output-format.md)。必须做到：

1. 先给每个角色定位（类型、性格、卖点），再看意见。
2. 每条规范写清设计目的、`applies_when`（适用）和 `not_when`（例外）。
3. 区分系列通用、角色专属、单次要求；出现次数多不等于通用。
4. 找出相互矛盾的意见，判断是角色差异、场景差异还是想法变化，写入 `conflicts`。
5. 主动寻找目录之外的经验（`chapter` 用 `other`）。
6. 每条规范的 `evidence` 只能引用 `comments.json` 里的意见编号。从画面观察到、但用户没有说过的特点，可以提出，但 `evidence` 留空并在 `needs_owner` 写成一个问题。
7. 拿不准的写进 `needs_owner`，只问重要的、会影响以后创作的问题。

## 4. 写入并检查

把结果写入任务包的 `output/analysis.json`（可参考 [assets/analysis-template.json](assets/analysis-template.json)），然后：

```
python scripts/aa_style.py check-analysis <任务包文件夹>
```

修正所有问题。通过后 ArtArchive 会自动读取，无需其他操作。最后用几句话告诉用户：发现了哪些规范、哪些需要她确认、哪些意见互相矛盾。

## 5. 跨项目的经验

规则分四层：个人通用 → 业务类型（角色插画、卡牌、Slot）→ 项目或系列 → 单个角色或资产。一次分析只针对一个系列，结果属于系列层。
如果你发现某条规范明显与题材无关、在她别的系列里也成立，不要自行上移：在总结里告诉她，并问是否记为个人通用或业务类型规则；她同意后用
`python scripts/aa_style.py rule --layer personal --text "<她确认的原话>"` 记录。不同项目的资料不得互相引用，公司项目的资料不得带出本机。

## 边界

- 不把 AI 回复、AI 方案或你自己的偏好写成用户的经验。
- 不修改 `input/`、`images/`、`pack.json`，不改动用户档案中的任何文件。
- 不把作品或意见发送到外部服务；不使用需要另外付费的 API。
