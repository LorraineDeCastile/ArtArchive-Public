"""Style analysis task pack: let Codex study the owner's real works and revision history, then take its
findings back into the style library.

ArtArchive calls no AI service. It writes a self-contained folder (instructions, the owner's comments with
their adoption status, reduced copies of finished works and before/after pictures) that the owner opens in
Codex with the subscription they already have. Codex writes output/analysis.json; import_result() checks it
against what was handed over before anything reaches the library:
  * a rule may only cite comments and works that were in the pack;
  * the adoption status of a comment comes from the archive, never from the analysis;
  * a finding without an adopted comment behind it is kept as a question for the owner, not as a rule.
So an idea that only ever existed in an AI reply cannot become the owner's experience through this path.
"""
from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
import json
import re

from PIL import Image, ImageOps

from desktop import drive
from desktop.style import model, storage, thumbs

PACK_SCHEMA = 'artarchive.style.analysis-pack/1'
SCHEMA = 'artarchive.style.analysis/1'
CURRENT = 'analysis.json'
PACK_KIND = '风格分析'
WORK_EDGE, PAIR_EDGE = 1600, 1280
MAX_WORKS, MAX_PAIRS, MAX_RULES = 24, 40, 200
MAX_RESULT = 2 * 1024 ** 2
PROMPT = '请阅读本文件夹的 AGENTS.md，按要求完成风格分析，并把结果写入 output/analysis.json。'
ADOPTION = {'verified': '已在定稿中核实保留', 'confirmed': '本人确认有效', 'unverified': '未核实是否采用'}
SLUG = re.compile(r'[a-z0-9][a-z0-9-]{1,40}')


def quote_id(quote):
    return 'q' + sha256(f"{quote['message']}|{quote['text']}".encode()).hexdigest()[:10]


def instructions(series, chapters):
    listing = '\n'.join(f'- `{key}`：{title}' for key, title in chapters)
    return f'''# 风格分析任务：{series}

你在帮一位职业游戏美术整理她本人的美术风格设定集。请只依据本文件夹里的材料工作，不要联网，不要修改 input/ 和 images/。

如果已安装技能 `artarchive-style-learning`，请按该技能的流程和方法执行；本文件是这个任务包的具体材料说明。

## 材料

- `input/comments.json`：她本人在历次创作中提出的修改意见（只有她的原话，没有任何 AI 回复）。
  - `adoption` 为「已在定稿中核实保留」或「本人确认有效」的，是**已采用**的意见，可以作为经验的依据。
  - `adoption` 为「未核实是否采用」的，只是线索，不能单独支撑一条规范。
  - `before` / `after` 是这条意见对应的修改前后图片（如有）。
- `input/dialogue.json`：她导入的历史会话里，AI 对美术的分析、知识、方法、诊断和方案（`ai_said`），以及她紧接着的回答（`her_answer`）。这是学习资料，不是她的原话，按 `state` 分四类：
  - 「你认可过的分析与方案」：她明确认可，可以和已采用的意见一样作为依据（写规范时在 `guidance` 里用自己的话表述）。
  - 「专业知识与方法」：有价值的专业内容，她没有表态。可以用来理解她的作品和意见、提高规范的专业性；**不能写成她的审美偏好**。
  - 「未验证的建议」：AI 提出、她没有回应。只是线索。
  - 「你否定过的方案」：她拒绝了。写规范时避开；与某条规范直接相关时写进它的 `not_when`。
  分类由程序按她的回答判断，可能有误：与她的原话或作品矛盾时，以她的原话和作品为准。
- `input/roles.json`：涉及的角色。请结合你对《水浒传》等原著人物的了解，判断每个角色的定位（如硬汉武将、年轻俊美、文士、女性角色、僧道等）。
- `input/works.json` 与 `images/works/`：她的定稿作品（缩小副本）。请实际查看图片。
- `images/compare/`：修改前后对比。请实际查看，理解每条意见改变了什么、为什么。
- `input/catalog.json`：软件内置的八个章节和一份很粗的要点目录，仅供参考，可能不准确、不完整。

## 要做的事

1. 综合作品、修改前后对比和已采用的意见，理解她的审美逻辑：她在追求什么效果，为什么这样改。
2. 提炼出可以直接指导创作的规范。用专业美术指导的语言重新表述，不要照抄聊天原话。
3. **每条规范必须写明适用条件**（`applies_when`）和不适用的情况（`not_when`）：
   - 考虑角色定位、场景、构图、材质和设计目的。例如对硬汉武将面相的要求，不能套用到年轻俊美的角色。
   - 只在一个角色身上成立的，标为 `role`；只是某一次修改的具体调整，标为 `once`；多个角色都采用、且适用条件清楚的，才标为 `series`。
4. 主动发现目录之外的经验。可以归入八个章节之一，也可以用 `chapter: "other"` 并在 `chapter_title` 写一个简短的章节名。
5. 找出相互矛盾的意见（例如对不同角色提出了相反的要求）。先判断是否由角色定位或场景不同造成；能解释的写进适用条件，解释不了的写入 `conflicts`，并在 `needs_owner` 里提一个具体的问题。
6. 从作品中观察到、但没有任何本人意见支撑的特点，可以写成规范，但 `evidence` 留空，并在 `needs_owner` 里说明这是你的观察、需要她确认。

## 不可以做的事

- 不要把未核实的意见当作既定风格。
- 不要把 `dialogue.json` 里 AI 的内容当成她的审美偏好；`evidence` 仍然只能引用 `comments.json` 里她本人的意见。
- 不要编造意见、角色或图片；`evidence` 和 `works` 只能引用 input/ 里存在的 id。
- 不要因为某个词出现次数多就判定为系列风格，要看它在什么情况下被采用。
- 不要输出任何图片或修改任何现有文件。

## 章节

{listing}
- `other`：目录之外的发现

## 输出

只写一个文件 `output/analysis.json`（UTF-8），结构见 `output/示例.json`。字段：

- `schema`：固定为 `{SCHEMA}`
- `summary`：三五句话，概括她的整体审美取向。
- `role_types`：`[{{"role": 角色文件夹名, "type": 定位, "note": 简述}}]`
- `rules`：每条规范
  - `id`：小写英文短名，如 `weathered-skin`
  - `chapter`、`chapter_title`（仅 other 时需要）
  - `title`：一句话规范（不超过 30 个字）
  - `guidance`：怎样执行（不超过 150 个字）
  - `scope`：`series` / `role` / `once`
  - `applies_when`、`not_when`：适用条件与例外
  - `roles`：适用或涉及的角色文件夹名
  - `evidence`：依据的意见 id 列表；`works`：能体现这条规范的作品 id 列表
  - `confidence`：`high` / `medium` / `low`
  - `needs_owner`：只有存在重要歧义、冲突或缺乏依据时才填写，写成一个她能直接回答的问题；否则留空字符串
- `conflicts`：`[{{"evidence": [意见 id…], "note": 矛盾在哪里, "question": 需要她回答的问题}}]`

写完后请自行检查：JSON 能被解析；每个 id 都存在；每条 `series` 规范的依据来自至少两个角色。
'''


EXAMPLE = {
    'schema': SCHEMA, 'summary': '（三五句话的总体概括）',
    'role_types': [{'role': '006林冲', 'type': '硬汉武将', 'note': '沉郁、历经风霜'}],
    'rules': [{'id': 'weathered-skin', 'chapter': 'face', 'chapter_title': '', 'title': '武将面部保留风霜痕迹',
               'guidance': '保留皱纹、胡须与肤质起伏，不做磨皮式的光滑处理。', 'scope': 'series',
               'applies_when': '中年以上的武将、草莽人物', 'not_when': '年轻俊美或女性角色，另按其气质处理',
               'roles': ['006林冲', '013鲁智深'], 'evidence': ['q0123456789'], 'works': ['w01'],
               'confidence': 'high', 'needs_owner': ''}],
    'conflicts': [{'evidence': ['q0123456789', 'qabcdef0123'], 'note': '（矛盾在哪里）', 'question': '（需要她回答的问题）'}],
}


def _reduced(root, relative, edge):
    path = thumbs.source(root, relative)
    if path is None or path.stat().st_size > thumbs.MAX_SOURCE:
        return None
    with Image.open(path) as image:
        if image.width * image.height > thumbs.MAX_PIXELS:
            return None
        picture = ImageOps.exif_transpose(image).convert('RGB')
    picture.thumbnail((edge, edge), Image.Resampling.LANCZOS)
    data = BytesIO()
    picture.save(data, 'JPEG', quality=88)
    return data.getvalue()


def make_pack(root, series, doc, works, chapters, catalog, now=None):
    """Write the task pack and return its folder. Originals are only read; copies are reduced JPEG files."""
    from desktop.style import bible, layers
    if not layers.may_leave_computer(root, series):
        raise ValueError('这是公司项目，未经你允许不会生成交给 AI 服务的任务包')
    stamp = storage.stamp(now)
    base = [storage.PACK_ROOT, series, f'{PACK_KIND}-{stamp}']
    folder = storage.support_path(root, base)
    if folder.exists():
        raise ValueError('刚刚已经生成过任务包，请稍后再试')
    quotes = bible.quotes_of(doc)
    comments, pairs = [], 0
    for quote in quotes:
        item = dict(id=quote_id(quote), text=quote['text'], role=quote['role'].split('/')[-1],
                    time=(quote.get('time') or '')[:10], session=(quote.get('session') or '')[:8],
                    adoption=ADOPTION[quote['adoption']], source=quote.get('author', ''))
        if quote['adoption'] != 'unverified' and pairs < MAX_PAIRS and quote.get('before') and quote.get('after'):
            saved = {}
            for side in ('before', 'after'):
                try:
                    data = _reduced(root, quote[side], PAIR_EDGE)
                except (OSError, ValueError):
                    data = None
                if data:
                    saved[side] = f"images/compare/{item['id']}-{side}.jpg"
                    storage.write_once(root, [*base, *saved[side].split('/')], data)
            if len(saved) == 2:
                item.update(saved)
                pairs += 1
        comments.append(item)
    listed, paths = [], {}
    for n, work in enumerate(works[:MAX_WORKS], 1):
        try:
            data = _reduced(root, work['path'], WORK_EDGE)
        except (OSError, ValueError):
            data = None
        if not data:
            continue
        role = model.work_role(work['path'])
        name = f'images/works/w{n:02d}.jpg'
        storage.write_once(root, [*base, *name.split('/')], data)
        paths[f'w{n:02d}'] = work['path']
        listed.append(dict(id=f'w{n:02d}', file=name, role=role, title=work['path'].split('/')[-1].rsplit('.', 1)[0],
                           chosen_by_owner=not work.get('suggested')))
    roles = sorted({c['role'] for c in comments if c['role'] != '系列通用'} | {w['role'] for w in listed if w['role']})
    def put(name, value):
        data = value.encode('utf-8') if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=1).encode('utf-8')
        storage.write_once(root, [*base, *name.split('/')], data)
    from desktop.style import material
    learned = material.saved(root, series) or {}
    put('input/dialogue.json', [dict(id='d' + item['id'][:10], state=dict(material.STATES)[item['state']], role=item['role'],
                                     ai_said=item['text'], her_answer=item['reply'], time=item['time'][:10],
                                     sorted_by='本人' if item['by_owner'] else '程序按她的回答判断')
                                for item in learned.get('items', [])])
    put('input/comments.json', comments)
    put('input/works.json', listed)
    put('input/roles.json', [dict(role=role) for role in roles])
    put('input/catalog.json', dict(chapters=[dict(key=k, title=t) for k, t in chapters], points=catalog))
    put('output/示例.json', EXAMPLE)
    put('AGENTS.md', instructions(series, chapters))
    put('pack.json', dict(schema=PACK_SCHEMA, series=series, created_at=stamp, comments=[c['id'] for c in comments],
                          works=[w['id'] for w in listed], pairs=pairs, work_paths=paths))
    return folder


def packs(root, series):
    """Analysis packs of a series, newest first, with whether a result is waiting."""
    parent = storage.support_path(root, [storage.PACK_ROOT, series])
    if not parent.is_dir():
        return []
    found = [p for p in parent.iterdir() if p.is_dir() and p.name.startswith(PACK_KIND + '-') and (p / 'pack.json').is_file()]
    return sorted(found, key=lambda p: p.name, reverse=True)


def _text(value, limit):
    return ' '.join(str(value or '').split())[:limit]


def checked(result, pack, chapters):
    """Normalize an analysis against its pack. Unknown references are dropped and counted, not trusted."""
    if not isinstance(result, dict) or result.get('schema') != SCHEMA or not isinstance(result.get('rules'), list):
        raise ValueError('分析结果的格式不符，请让 Codex 按 AGENTS.md 的输出要求重新写入')
    comments, works, keys = set(pack['comments']), set(pack['works']), {k for k, _ in chapters}
    rules, seen, dropped = [], set(), 0
    for raw in result['rules'][:MAX_RULES]:
        if not isinstance(raw, dict):
            continue
        slug = str(raw.get('id', '')).strip().lower()
        title = _text(raw.get('title'), 60)
        if not SLUG.fullmatch(slug) or slug in seen or not title:
            dropped += 1
            continue
        seen.add(slug)
        cited = [e for e in raw.get('evidence') or [] if isinstance(e, str)]
        evidence = [e for e in dict.fromkeys(cited) if e in comments]
        dropped += len(set(cited)) - len(evidence)
        chapter = raw.get('chapter') if raw.get('chapter') in keys else 'other'
        rules.append(dict(
            id=slug, chapter=chapter, chapter_title=_text(raw.get('chapter_title'), 20) if chapter == 'other' else '',
            title=title, guidance=_text(raw.get('guidance'), 400),
            scope=raw.get('scope') if raw.get('scope') in ('series', 'role', 'once') else 'once',
            applies_when=_text(raw.get('applies_when'), 200), not_when=_text(raw.get('not_when'), 200),
            roles=[_text(r, 60) for r in (raw.get('roles') or [])[:40] if isinstance(r, str)],
            evidence=evidence, works=[w for w in raw.get('works') or [] if w in works][:12],
            confidence=raw.get('confidence') if raw.get('confidence') in ('high', 'medium', 'low') else 'low',
            needs_owner=_text(raw.get('needs_owner'), 240)))
    conflicts = []
    for raw in (result.get('conflicts') or [])[:60]:
        if isinstance(raw, dict):
            evidence = [e for e in raw.get('evidence') or [] if e in comments]
            if len(evidence) >= 2:
                conflicts.append(dict(evidence=evidence, note=_text(raw.get('note'), 300), question=_text(raw.get('question'), 240)))
    types = [dict(role=_text(r.get('role'), 60), type=_text(r.get('type'), 30), note=_text(r.get('note'), 160))
             for r in (result.get('role_types') or [])[:200] if isinstance(r, dict) and r.get('role')]
    return dict(schema=SCHEMA, series=pack['series'], pack=pack['created_at'], summary=_text(result.get('summary'), 800),
                role_types=types, rules=rules, conflicts=conflicts, dropped=dropped,
                work_paths={k: v for k, v in (pack.get('work_paths') or {}).items() if any(k in r['works'] for r in rules)},
                imported_at=datetime.now(timezone.utc).isoformat(timespec='seconds'))


def pending_result(folder):
    path = folder / 'output' / 'analysis.json'
    return path if path.is_file() and not drive.linked(path) and 0 < path.stat().st_size <= MAX_RESULT else None


def import_result(root, series, folder, chapters):
    """Check Codex's output against the pack and make it the library's current analysis (earlier ones are kept)."""
    path = pending_result(folder)
    if path is None:
        raise ValueError('任务包里还没有分析结果（output/analysis.json）')
    pack = json.loads((folder / 'pack.json').read_bytes())
    if pack.get('schema') != PACK_SCHEMA or pack.get('series') != series:
        raise ValueError('这个任务包不属于当前系列')
    try:
        result = json.loads(path.read_bytes().decode('utf-8-sig'))
    except (ValueError, UnicodeDecodeError):
        raise ValueError('分析结果不是有效的 JSON，请让 Codex 重新写入 output/analysis.json')
    doc = checked(result, pack, chapters)
    doc['result_sha256'] = storage.file_hash(path)
    data = json.dumps(doc, ensure_ascii=False, indent=1, sort_keys=True).encode('utf-8')
    base = model.library(root, series)
    model.ensure_library(root, series)
    storage.replace_current(root, [*base, CURRENT], data,
                            lambda blob: [*base, 'versions', 'analysis', storage.digest(blob) + '.json'])
    return doc


def current(root, series):
    data = storage.read_document(root, [*model.library(root, series), CURRENT])
    if data is None:
        return None
    doc = json.loads(data)
    return doc if doc.get('schema') == SCHEMA and doc.get('series') == series else None


def waiting(root, series):
    """The newest pack whose result has not been imported yet, or None."""
    done = (current(root, series) or {}).get('result_sha256')
    for folder in packs(root, series)[:1]:
        path = pending_result(folder)
        if path is not None and storage.file_hash(path) != done:
            return folder
    return None
