---
name: artarchive-style-creation
description: 按 ArtArchive 系列风格库进行角色与游戏美术创作（水浒传、三国志、Slot 游戏美术等系列）。在为已有系列设计新角色、修改角色立绘或卡面、生成或调整图片、审查画面是否符合系列风格时使用。Use when creating, revising or reviewing character art or game art that must match one of the owner's ArtArchive series styles.
metadata:
  version: "1.2.0"
  source: ArtArchive
---

# ArtArchive 系列风格创作

本技能只规定工作流程。具体的美术规范不在这里：每次都用脚本从 ArtArchive 风格库读取当前版本。不要凭记忆、不要沿用上一次会话读到的内容。

脚本位置：本技能目录下的 `scripts/aa_style.py`（只用 Python 标准库，不联网，不上传任何文件）。

## 1. 读取风格库（每次任务开始时）

```
python scripts/aa_style.py status
python scripts/aa_style.py brief --series <系列> --role <角色文件夹名，如 014武松>
```

- 系列名以 `status` 列出的为准。每个系列的风格互相独立，不要把一个系列的规范用到另一个系列。
- 新角色还没有文件夹时，`--role` 填暂定的名字即可，只会得到系列通用规范。
- **退出码 3 或输出中有 ⚠**：先把原因原样告诉用户（没读到 / 可能不是最新），由用户决定是先处理还是继续。没有读到风格库时，不得自行编写「系列规范」。
- 在云端或没有 pCloud 的环境，只能使用工作文件夹里的创作任务包（由 ArtArchive 生成）；脚本会自动识别，并提示资料的生成日期。

摘要里各部分的含义见 [references/brief-format.md](references/brief-format.md)。

## 2. 创作前分析（动手之前，写给用户看）

按 [assets/创作前分析.md](assets/创作前分析.md) 填写，重点：

1. **角色定位**：这个角色属于哪一类（硬汉武将、俊秀、文士、力量型……）。风格库没有记录时自己判断并说明理由。
2. **逐条判断适用性**：每条规范看「适用」和「例外」。例外命中的规范不执行，并写明原因。不能把硬汉角色的面相要求套到年轻俊美的角色上。
3. **角色专属规范和这个角色历史上有效的修改**优先于系列通用规范；用户当场的要求优先于风格库。
4. **查看代表作品**：打开摘要列出的图片（只读），说明从中取什么（构图、光影、材质处理），不照搬。
5. 「尚未确定」的条目不是规范。与它们相关的决定要问用户。

方法细节见 [references/creation-method.md](references/creation-method.md)。需要生图、局部修改或界面设计时，可配合的公开技能和使用条件见 [references/companion-skills.md](references/companion-skills.md)。

## 3. 创作

按分析执行。与规范冲突的用户新要求照做，并在第 5 步记录。

**在已确认的图上修改、或同一张图改到第二轮时**，先读 [references/revision-method.md](references/revision-method.md)，按 [assets/修改范围.md](assets/修改范围.md) 写清「不可修改」和「本次修改」再动手。要点：每一轮都从她确认的那一版出发，不拿上一轮的结果接着改；一轮只变一样；只动她要改的那一处，面部、构图和风格不动；三轮没有改好就停下来交给她决定。

## 4. 创作后自检（交付前）

```
python scripts/aa_style.py checklist --series <系列> --role <角色>
```

对照成品逐条填写结论和画面依据（表的后半是人体、透视、结构、光影、虚实、节奏的通用检查，以及修改任务与基准的对照）；「不符合」的先修改再交付，改不了的如实写明。把填好的表和成品一起给用户。自检的写法见 [assets/自检说明.md](assets/自检说明.md)。

## 5. 结束时回传（让经验回到风格库）

```
python scripts/aa_style.py record --series <系列> --role <角色> --agent <Codex 或 Claude> \
  --task "<一句话任务>" --rounds <本人提出修改的轮数> --result <成品路径> --selfcheck <自检表文件> \
  --owner-said "<本人原话 1>" --owner-said "<本人原话 2>"
```

- `--owner-said` 只能填用户在本次会话中亲口提出的修改意见，逐字照录。
- **不得**填入你自己的建议、你的方案说明或你对用户意图的概括。未被采用的 AI 方案不是用户的美术经验。
- 这些记录在 ArtArchive 中显示为「未核实」。只有用户确认，或 ArtArchive 在定稿中核实保留后，才会成为规范依据。你不能修改风格库本身。

## 6. 用户随口补充规则时（任何时候）

用户说出一条今后也要遵守的要求（例如「以后这类资产都要……」「我所有项目都不要……」）时，照原话记下，不需要她打开任何界面：

```
python scripts/aa_style.py rule --layer <personal|discipline|series|item> --text "<本人原话>" \
  [--discipline slot] [--series <系列>] [--item <角色或资产>] [--asset-type symbol] [--avoid] [--overrides <被覆盖的规则编号>]
```

规则分四层，下层继承上层，可以补充或覆盖上层，但不会影响其他项目：

| 层 | 放什么 | 例子 |
|---|---|---|
| `personal` 个人通用 | 与项目无关的审美和设计原则 | 「视觉中心永远只有一个」 |
| `discipline` 业务类型 | 某类工作的制作规范（角色插画、卡牌、Slot 及其资产类型） | 她针对某一类工作提出的要求 |
| `series` 项目或系列 | 这个项目独有的风格 | 「水浒这套不用纯黑描边」 |
| `item` 单个角色、资产或任务 | 只对它成立的要求 | 「武松的刀不要反光」 |

判断层级：她说「所有」「以后都」且与题材无关 → 个人通用；提到某类工作或资产类型 → 业务类型；只谈当前项目 → 系列；只谈眼前这个角色或这张图 → 单项。**拿不准放哪一层时问她一句**，不要自己往上层放：放错上层会影响别的项目。只针对当前这张图的修改意见不是规则，用第 5 步的 `--owner-said`。

只记录她说的话；你自己的建议不得用这个命令记录。

## 边界

- 摘要标明「公司项目」时：作品、PSD 和内部资料只在本机处理，不上传到私人云端或任何第三方服务，不带入其他项目。

- 只读取作品，不移动、改名、覆盖用户的任何文件；不打开 PSD 原件，使用导出图。
- 不把作品、PSD、会话记录或风格资料发送到任何外部服务；不调用需要另外付费的 API。使用其他公开技能（如生图、排版）时同样遵守，并以本风格库和用户当前要求为准。
