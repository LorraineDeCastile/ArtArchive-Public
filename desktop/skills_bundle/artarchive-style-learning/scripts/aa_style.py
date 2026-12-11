#!/usr/bin/env python3
"""Read the owner's ArtArchive style library for an agent skill. Standard library only; no network access.

  aa_style.py status                              where the style library is and how fresh each series is
  aa_style.py brief --series S [--role R]         the rules that apply, as Markdown (--json for data)
  aa_style.py checklist --series S [--role R]     self-check table made from those rules
  aa_style.py packs --series S                    the newest style analysis pack of a series
  aa_style.py check-analysis PACK_FOLDER          check output/analysis.json before ArtArchive takes it in
  aa_style.py record --series S --role R ...      hand the session's outcome back to ArtArchive's inbox
  aa_style.py rule --layer L --text "..." ...      take down a rule the owner just stated, at the right layer

Exit codes: 0 ok, 2 wrong use, 3 the style library could not be read (say so to the owner; do not guess).
This file only reads the style library. The single thing it writes is a new session record in the
library's inbox (record); it never changes artwork, rules or existing files, and it sends nothing anywhere.
"""
import argparse
import hashlib
import json
import os
import re
import string
import sys
from datetime import datetime, timezone
from pathlib import Path

BRIEF = 'agent-brief.json'
BRIEF_SCHEMA = 'artarchive.style.brief/1'
PACK_SCHEMAS = {'artarchive.style.creation-pack/1': 'creation', 'artarchive.style.analysis-pack/1': 'analysis'}
ANALYSIS_SCHEMA = 'artarchive.style.analysis/1'
SESSION_SCHEMA = 'artarchive.style.session/1'
# The archive's folders: the name of today, then the one before the archive was rearranged (2026-12).
NAMES = {'style': ('02_美术风格库', '10_系列风格库'), 'packs': ('03_创作任务包', '11_创作任务包'),
         'roles': ('01_角色创作档案', '04_角色创作档案')}
RESULTS = '任务包结果'
ARCHIVE = ('ArtArchiveData', 'ArtArchive')      # folder of the archive inside pCloud Drive
PREVIEW = 'ArtArchive/Preview'
SCOPES = {'series': '系列通用', 'role': '角色专属', 'once': '单次要求'}
LAYERS = {'personal': '个人通用原则', 'discipline': '业务类型规范', 'series': '本系列补充规则', 'item': '这个角色或资产的特殊要求'}
UNAVAILABLE = 3


class Unavailable(Exception):
    pass


def out(text=''):
    sys.stdout.write(text + '\n')


def load(path, limit=8 * 1024 ** 2):
    path = Path(path)
    if path.is_symlink() or not path.is_file() or path.stat().st_size > limit:
        return None
    try:
        return json.loads(path.read_bytes().decode('utf-8-sig'))
    except (OSError, ValueError, UnicodeDecodeError):
        return None


def sha(path):
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        return ''


def drives():
    if os.name == 'nt':
        return [Path(letter + ':/') for letter in string.ascii_uppercase if Path(letter + ':/').exists()]
    return []


def pack_here():
    """A task pack in the working folder or above it: the authorised copy used away from the owner's computer."""
    for folder in (Path.cwd(), *Path.cwd().parents):
        doc = load(folder / 'pack.json')
        if doc and doc.get('schema') in PACK_SCHEMAS:
            return folder, doc
    return None, None


def at(home, kind):
    """One of the archive's folders as it lies in this archive."""
    new, old = NAMES[kind]
    return Path(home) / (old if not (Path(home) / new).is_dir() and (Path(home) / old).is_dir() else new)


def lying(base, relative):
    """A path below the archive as it lies now: a summary made before the archive was rearranged still names
    the folder of that time, and one made after it is read on a computer that has not caught up."""
    first, _, rest = str(relative).replace('\\', '/').partition('/')
    for new, old in NAMES.values():
        if first in (new, old) and not (Path(base) / first).is_dir():
            first = old if first == new else new
    return Path(base) / first / rest if rest else Path(base) / first


def results(home):
    """Where a session is handed back without a task pack: inside the task-pack folder; in an archive that
    has not been rearranged yet, where it used to be."""
    packs = at(home, 'packs')
    return packs / RESULTS if packs.name == NAMES['packs'][0] else Path(home) / '00_待处理导入资料' / RESULTS


def homes():
    """Folders that may hold a style library: the pCloud archive first, then previews reading it."""
    found = []
    given = os.environ.get('ARTARCHIVE_LIBRARY')
    if given:
        found.append(('指定位置', Path(given)))
    for drive in drives():
        root = drive.joinpath(*ARCHIVE)
        if at(root, 'roles').is_dir():
            found.append(('pCloud 档案库', root))
    for drive in drives():
        base = drive / PREVIEW
        if base.is_dir():
            for user in base.iterdir():
                overlay = user / 'preview' / 'real-overlay'
                if at(overlay, 'style').is_dir():
                    found.append(('ArtArchive Preview（本机）', overlay))
    return found


def archive_root():
    for label, root in homes():
        if at(root, 'roles').is_dir():
            return root
    return None


def libraries():
    """{series: (label, home, brief)} choosing the newest brief when a series exists in more than one place."""
    best = {}
    for label, home in homes():
        folder = at(home, 'style')
        if not folder.is_dir():
            continue
        for series in folder.iterdir():
            doc = load(series / BRIEF)
            if doc and doc.get('schema') == BRIEF_SCHEMA and doc.get('series') == series.name:
                if series.name not in best or doc['generated_at'] > best[series.name][2]['generated_at']:
                    best[series.name] = (label, home, doc)
    return best


def freshness(home, doc):
    """Warnings about how far the brief may be behind the library."""
    notes = []
    folder = at(home, 'style') / doc['series']
    changed = [name for name, digest in doc.get('basis', {}).items() if sha(folder / name) != digest]
    if changed:
        notes.append('风格库在这份摘要生成之后有改动（' + '、'.join(changed) + '）。请在 ArtArchive 打开「系列风格库」让它刷新，再重新读取。')
    try:
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(doc['generated_at'])).days
        if age > 30:
            notes.append(f'这份摘要是 {age} 天前生成的。')
    except ValueError:
        pass
    return notes


def find(series):
    """(brief, where, warnings, home, archive) for a series, from a pack when working inside one."""
    folder, pack = pack_here()
    if pack and PACK_SCHEMAS[pack['schema']] == 'creation':
        doc = load(folder / 'style' / 'brief.json')
        if doc and (not series or doc.get('series') == series):
            return doc, f'创作任务包 {folder.name}', [
                f"正在使用任务包里的风格资料副本（生成于 {doc['generated_at'][:10]}），可能不是最新。"
                '需要最新资料时，请在 ArtArchive 重新生成任务包。'], folder, folder
    found = libraries()
    if not series and len(found) == 1:
        series = next(iter(found))
    if series not in found:
        known = '、'.join(sorted(found)) or '无'
        raise Unavailable(
            f'无法取得「{series or "（未指定系列）"}」的风格库。已找到的系列：{known}。\n'
            '可能原因：pCloud Drive 没有登录；这个系列还没有在 ArtArchive 的「系列风格库」里整理过；'
            '或当前是云端环境而工作文件夹里没有任务包。\n'
            '请明确告诉用户「没有读到最新风格资料」，由用户决定是先处理，还是在没有风格库的情况下继续。不要凭印象补写规范。')
    label, home, doc = found[series]
    return doc, label, freshness(home, doc), home, archive_root()


def applies(doc, role):
    if not role:
        return doc['rules']
    folder = role.replace('\\', '/').split('/')[-1]
    name = folder.lstrip('0123456789 ._-')
    hit = lambda roles: any(r == folder or (name and r.lstrip('0123456789 ._-') == name) for r in roles)
    return [r for r in doc['rules'] if r['scope'] == 'series' or hit(r['roles'])]


def same_role(a, b):
    strip = lambda r: r.replace('\\', '/').split('/')[-1].lstrip('0123456789 ._-')
    return bool(a and b) and (strip(a) == strip(b) or strip(a) == '系列通用')      # said of the whole series: every role's


def brief(args):
    doc, where, warnings, home, archive = find(args.series)
    rules = applies(doc, args.role)
    if args.json:
        out(json.dumps({**doc, 'rules': rules, 'where': where, 'warnings': warnings,
                        'archive': str(archive or '')}, ensure_ascii=False, indent=1))
        return
    out(f"# {doc['series']} 风格摘要" + (f' · {args.role}' if args.role else ''))
    out(f"来源：{where} · 生成于 {doc['generated_at'][:16].replace('T', ' ')} UTC · "
        + ('规范由风格分析整理' if doc['source'] == 'analysis' else '规范来自内置要点目录（尚未做过风格分析，表述较粗）'))
    for note in warnings:
        out(f'> ⚠ {note}')
    if doc.get('confidential'):
        out('> ⚠ 公司项目：作品、PSD 和内部资料不得上传到私人云端或任何第三方服务，不得用于其他项目。只在本机处理。')
    kind = doc.get('discipline') or {}
    if kind:
        types = '、'.join(f'{k}（{v}）' for k, v in kind.get('asset_types', {}).items())
        out(f"业务类型：{kind['title']}" + (f'；资产类型：{types}' if types else ''))
    if doc.get('summary'):
        out('\n' + doc['summary'])
    stated = [r for r in doc.get('layers', []) if (r['layer'] != 'item' or not args.role or same_role(r['item'], args.role))
              and (not args.asset_type or r['asset_type'] in ('', args.asset_type))]
    if stated:
        out('\n## 本人口述的规则（上层在前；下层补充或覆盖上层）')
        for layer, title in LAYERS.items():
            for r in (r for r in stated if r['layer'] == layer):
                tag = '、'.join(x for x in (r['item'], r['asset_type'], '避免' if r['avoid'] else '') if x)
                out(f"- [{title}{'·' + tag if tag else ''}] {r['text']}  `{r['id']}`")
    types = [t for t in doc.get('role_types', []) if not args.role or same_role(t['role'], args.role)]
    if types:
        out('\n## 角色定位')
        for t in types:
            out(f"- {t['role']}：{t['type']}" + (f"（{t['note']}）" if t.get('note') else ''))
    elif args.role:
        out(f'\n## 角色定位\n- 风格库里还没有「{args.role}」的定位。先判断它属于哪一类（如硬汉武将、俊秀、文士、力量型），再决定哪些规范适用。')
    for scope in ('series', 'role', 'once'):
        group = [r for r in rules if r['scope'] == scope]
        if not group:
            continue
        out(f'\n## {SCOPES[scope]}规范')
        for r in group:
            out(f"\n### {r['title']}  `{r['id']}`")
            out(f"- 分类：{r['chapter_title']}" + (f"；角色：{'、'.join(r['roles'])}" if scope != 'series' else ''))
            if r['guidance']:
                out(f"- 做法：{r['guidance']}")
            if r['applies_when']:
                out(f"- 适用：{r['applies_when']}")
            if r['not_when']:
                out(f"- 例外：{r['not_when']}")
            for q in r['quotes']:
                out(f"- 本人原话（{q['role']}，已采用）：「{q['text']}」")
            for p in r['pairs']:
                out(f"- 修改前后：{p['before']} → {p['after']}")
    mine = [e for e in doc['experience'] if not args.role or same_role(e['role'], args.role)]
    avoid = [e for e in doc['experience'] if e['avoid']]
    if avoid:
        out('\n## 禁止与避免（本人已采用的原话）')
        for e in avoid:
            out(f"- 「{e['text']}」（{e['role']}）")
    if args.role and mine:
        out(f'\n## 这个角色历史上有效的修改')
        for e in mine:
            out(f"- {e['time']} 「{e['text']}」")
    learned = doc.get('material') or {}
    here = lambda key: [m for m in learned.get(key, []) if not m.get('role') or not args.role or same_role(m['role'], args.role)][-12:]
    short = lambda text: ' '.join(text.split())[:300]
    if here('confirmed'):
        out('\n## 她认可过的分析与方案（AI 提出，她在对话中明确认可；可以作为依据）')
        for m in here('confirmed'):
            out(f"- {short(m['text'])}" + (f"（她的回答：「{m['reply']}」）" if m.get('reply') else ''))
    if here('knowledge'):
        out('\n## 专业知识与方法（来自她与 AI 的对话，用来提高专业判断；不是她的审美偏好，与她的规范或当前要求冲突时以她为准）')
        for m in here('knowledge'):
            out(f"- {short(m['text'])}")
    if here('rejected'):
        out('\n## 她否定过的方案（不要再提出同样的做法）')
        for m in here('rejected'):
            out(f"- {short(m['text'])}" + (f"（她的回答：「{m['reply']}」）" if m.get('reply') else ''))
    if learned.get('unverified'):
        out(f"\n另有 {learned['unverified']} 条 AI 提出、她没有回应的建议没有列出：它们不是规范，也不是她的偏好。")
    shown = [w for w in doc['exemplars'] if not args.role or same_role(w['role'], args.role)] or doc['exemplars']
    if shown:
        out('\n## 代表作品' + ('' if doc['exemplars'][0].get('chosen_by_owner') else '（本人尚未指定，以下是各角色的定稿）'))
        base = archive if archive else Path('.')
        for w in shown[:12]:
            file = w.get('file') or w['path']
            out(f"- {w['role']}：{lying(base, file) if archive else base / file}")
        out('查看这些图片时只读取，不要移动、改名或覆盖。PSD 不要打开，使用同名的导出图。')
    if doc['pending'] or doc['conflicts']:
        out('\n## 尚未确定（不是规范，不要当作要求执行）')
        for p in doc['pending']:
            out(f"- {p['title']}：{p['question']}")
        for c in doc['conflicts']:
            out(f"- 相互矛盾：{c['question'] or c['note']}")
        out('遇到与这些相关的决定时，问用户，不要自行选择。')
    if not rules:
        out('\n（这个系列还没有确立的规范。请告诉用户，并只依据代表作品和用户当场的要求工作。）')


STRUCTURE = (
    ('人体', '比例、关节方向、手指数量与长度、左右手；每段肢体连在谁身上；重心落在哪里'),
    ('透视', '视平线是否统一；近大远小；兵器、道具与身体的透视是否一致；脚和物体是否接地'),
    ('结构', '铠甲、服饰、兵器各部件的连接与遮挡；成对的配件是否一致；有没有多出、缺少或融在一起的部件'),
    ('光影', '主光方向是否统一；投影落在该落的地方；反光与光源对应；明暗交界符合形体'),
    ('虚实', '视觉中心最实，次要部分退后；边缘软硬有主次；有没有处处同样清晰或同样模糊'),
    ('节奏', '疏密、繁简、大中小形状的对比；有没有平均用力或被细节堆满'),
)
MODES = {'refine': '局部精修', 'redesign': '重新设计', 'explore': '风格探索'}
KEPT = ('面部（五官、神态、年龄感）', '构图与取景', '姿态与轮廓', '主光方向与整体色调', '配件及其位置', '本次要求修改的那一处')


def checklist(args):
    doc, where, warnings, *_ = find(args.series)
    rules = applies(doc, args.role)
    out(f"# 自检表 · {doc['series']}" + (f' · {args.role}' if args.role else ''))
    for note in warnings:
        out(f'> ⚠ {note}')
    explore = args.mode == 'explore'
    if args.mode:
        out(f'\n工作类型：{MODES[args.mode]}。自检由你自己完成并自己改正，不要求用户看表或逐项确认。')
    if explore:
        out('\n风格探索：下列规范只作对照，不是上限。「有意偏离」不是错误，写明偏离了什么、想达到什么。\n')
    else:
        out('\n逐条对照成品填写。「不适用」必须写明依据的是哪条例外。\n')
    out(f"| 规范 | 适用条件 | 结论（{'沿用 / 有意偏离' if explore else '符合 / 不符合'} / 不适用） | 画面中的依据 |")
    out('|---|---|---|---|')
    for r in rules:
        cond = '；'.join(x for x in (r['applies_when'] and '适用：' + r['applies_when'], r['not_when'] and '例外：' + r['not_when']) if x)
        out(f"| {r['title']} `{r['id']}` | {cond or '—'} |  |  |")
    for e in doc['experience']:
        if e['avoid'] and (not args.role or same_role(e['role'], args.role)):
            out(f"| 避免：{e['text']} | {e['role']} 的历史修改 |  |  |")
    out('\n## 画面结构检查\n\n通用检查项，不是风格规范；标准以用户要求和风格库为准。每一行写到具体部位。\n')
    out('| 检查 | 看什么 | 结论（没问题 / 有问题 / 不适用） | 画面中的依据 |')
    out('|---|---|---|---|')
    for name, look in STRUCTURE:
        out(f'| {name} | {look} |  |  |')
    if args.mode in ('redesign', 'explore'):
        out(f'\n{MODES[args.mode]}不做逐项对照：只核对她点名保留的内容（通常是角色是谁），其余放开。')
        return
    out('\n## 与已确认版本的对照（只在局部精修已确认的作品时填，和基准并排看）\n')
    out('| 项目 | 结论（未变 / 按要求改变 / 意外改变） | 画面中的依据 |')
    out('|---|---|---|')
    for name in KEPT:
        out(f'| {name} |  |  |')


def status(args):
    folder, pack = pack_here()
    if pack:
        out(f"当前位于任务包：{folder}（{PACK_SCHEMAS[pack['schema']]}，系列 {pack.get('series', '')}）")
    found = libraries()
    places = homes()
    if not places and not pack:
        raise Unavailable('没有找到 ArtArchive 风格库：pCloud Drive 未登录，本机也没有 ArtArchive Preview 的风格资料，当前文件夹也不是任务包。\n'
                          '请明确告诉用户无法取得风格资料。')
    for label, home in places:
        out(f'{label}：{home}')
    if not found:
        out('还没有任何系列的风格摘要。请在 ArtArchive 打开「系列风格库」并点「重新整理」。')
    for series, (label, home, doc) in sorted(found.items()):
        notes = freshness(home, doc)
        c = doc['counts']
        out(f"- {series}：{c['rules']} 条规范，{c['experience']} 条已采用的本人意见，{c['pending']} 条待本人确认；"
            f"{doc['generated_at'][:10]}；{label}；" + ('⚠ ' + ' '.join(notes) if notes else '最新'))


def packs(args):
    for label, home in homes():
        parent = at(home, 'packs') / args.series
        if parent.is_dir():
            found = sorted((p for p in parent.iterdir() if (p / 'pack.json').is_file() and p.name.startswith('风格分析-')),
                           key=lambda p: p.name, reverse=True)
            if found:
                done = (found[0] / 'output' / 'analysis.json').is_file()
                out(str(found[0]))
                out('状态：' + ('已有分析结果 output/analysis.json' if done else '等待分析'))
                return
    raise Unavailable(f'没有找到「{args.series}」的风格分析任务包。请用户在 ArtArchive「系列风格库」首页点「生成风格分析任务包」。')


def check_analysis(args):
    folder = Path(args.pack)
    pack, result = load(folder / 'pack.json'), load(folder / 'output' / 'analysis.json', 2 * 1024 ** 2)
    if not pack or pack.get('schema') != 'artarchive.style.analysis-pack/1':
        raise SystemExit('这不是风格分析任务包。')
    if not isinstance(result, dict) or result.get('schema') != ANALYSIS_SCHEMA or not isinstance(result.get('rules'), list):
        raise SystemExit('output/analysis.json 不存在、不是有效 JSON，或 schema / rules 不符。')
    comments, works, problems, ids = set(pack['comments']), set(pack['works']), [], set()
    adopted = {c['id'] for c in load(folder / 'input' / 'comments.json') or [] if c.get('adoption') != '未核实是否采用'}
    for n, rule in enumerate(result['rules'], 1):
        name = str(rule.get('id', ''))
        if not re.fullmatch(r'[a-z0-9][a-z0-9-]{1,40}', name) or name in ids:
            problems.append(f'第 {n} 条：id「{name}」无效或重复（小写字母、数字、连字符）')
        ids.add(name)
        if not str(rule.get('title', '')).strip():
            problems.append(f'{name}：缺少 title')
        evidence = rule.get('evidence') or []
        for e in evidence:
            if e not in comments:
                problems.append(f'{name}：引用了任务包之外的意见 {e}（会被丢弃）')
        for w in rule.get('works') or []:
            if w not in works:
                problems.append(f'{name}：引用了任务包之外的作品 {w}')
        if rule.get('scope') not in SCOPES:
            problems.append(f'{name}：scope 必须是 series / role / once')
        if not any(e in adopted for e in evidence) and not str(rule.get('needs_owner', '')).strip():
            problems.append(f'{name}：没有已采用的本人意见作依据，必须在 needs_owner 写明要问她的问题')
        if rule.get('scope') == 'series' and not str(rule.get('applies_when', '')).strip():
            problems.append(f'{name}：系列规范需要写 applies_when（适用条件）')
    for p in problems:
        out('- ' + p)
    out(f"{len(result['rules'])} 条规范，{len(result.get('conflicts') or [])} 处矛盾；" + ('请修正以上问题。' if problems else '格式通过，ArtArchive 会自动读取。'))
    if problems:
        raise SystemExit(1)


def record(args):
    """Write the session's outcome as a new file in the library's inbox. Owner words are kept verbatim."""
    doc, where, warnings, home, _ = find(args.series)
    said = [' '.join(text.split()) for text in args.owner_said or [] if text.strip()]
    check = Path(args.selfcheck).read_text(encoding='utf-8')[:20000] if args.selfcheck else ''
    now = datetime.now(timezone.utc)
    name = f"AA{now.strftime('%Y%m%dT%H%M%SZ')}-{hashlib.sha256(os.urandom(16)).hexdigest()[:6]}"
    session = dict(schema=SESSION_SCHEMA, id=name, series=doc['series'], role=args.role, created_at=now.isoformat(timespec='seconds'),
                   agent=args.agent, task=(args.task or '')[:400], mode=args.mode, brief_generated_at=doc['generated_at'],
                   result_files=[str(f)[:400] for f in args.result or []], rounds=args.rounds, selfcheck=check,
                   owner_feedback=[dict(text=text[:400], said_by='owner', adopted=None) for text in said])
    pack_folder, pack = pack_here()
    target = (pack_folder / 'output' / 'sessions' if pack else results(home)) / name
    target.mkdir(parents=True, exist_ok=False)
    (target / 'session.json').write_text(json.dumps(session, ensure_ascii=False, indent=1), encoding='utf-8')
    out(f'已记录：{target / "session.json"}')
    out(f'其中本人原话 {len(said)} 条。它们在 ArtArchive 中显示为「未核实」，只有本人确认或在定稿中核实保留后才会成为规范依据。')


def rule(args):
    """Take down a rule the owner stated in conversation. It reaches ArtArchive through the inbox."""
    text = ' '.join(args.text.split())
    if not text:
        raise SystemExit('缺少规则原话')
    if args.layer in ('series', 'item') and not args.series:
        raise SystemExit('系列或单个角色、资产的规则需要 --series')
    if args.layer == 'item' and not args.item:
        raise SystemExit('单个角色或资产的规则需要 --item')
    if args.layer == 'discipline' and not args.discipline:
        raise SystemExit('业务类型规则需要 --discipline，例如 slot、card、character-illustration')
    folder, pack = pack_here()
    if pack:
        home = None
    else:
        found = libraries()
        if args.series and args.series in found:
            home = found[args.series][1]
        else:
            places = [h for _, h in homes() if at(h, 'style').is_dir()]
            root = archive_root()
            exists = not args.series or any((at(h, 'style') / args.series).is_dir() for h in places) or bool(root and (at(root, 'roles') / args.series).is_dir())
            if not places or not exists:
                raise Unavailable('无法记录这条规则：没有找到风格库' + (f'或系列「{args.series}」' if args.series else '') + '。请告诉用户规则尚未保存。')
            home = places[0]
    now = datetime.now(timezone.utc)
    name = f"AA{now.strftime('%Y%m%dT%H%M%SZ')}-{hashlib.sha256(os.urandom(16)).hexdigest()[:6]}"
    session = dict(schema=SESSION_SCHEMA, id=name, series=args.series, role=args.item, created_at=now.isoformat(timespec='seconds'),
                   agent=args.agent, owner_feedback=[],
                   owner_rules=[dict(layer=args.layer, discipline=args.discipline, series=args.series, item=args.item,
                                     asset_type=args.asset_type, text=text[:400], avoid=args.avoid,
                                     overrides=args.overrides or [], said_by='owner')])
    target = (folder / 'output' / 'sessions' if pack else results(home)) / name
    target.mkdir(parents=True, exist_ok=False)
    (target / 'session.json').write_text(json.dumps(session, ensure_ascii=False, indent=1), encoding='utf-8')
    out(f'已记录到「{LAYERS[args.layer]}」：{text}')
    out('ArtArchive 下次打开风格库时读入；之后的风格摘要会包含它。用户可以在 ArtArchive 中撤回。')


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('status')
    for name in ('brief', 'checklist'):
        sub = commands.add_parser(name)
        sub.add_argument('--series', default='')
        sub.add_argument('--role', default='')
        sub.add_argument('--json', action='store_true')
        sub.add_argument('--asset-type', default='', help='资产类型，如 symbol、ui、scene')
        sub.add_argument('--mode', default='', choices=['', *MODES], help='工作类型：refine 局部精修、redesign 重新设计、explore 风格探索')
    commands.add_parser('packs').add_argument('--series', required=True)
    commands.add_parser('check-analysis').add_argument('pack')
    sub = commands.add_parser('record')
    sub.add_argument('--series', default='')
    sub.add_argument('--role', required=True)
    sub.add_argument('--agent', default='', help='Codex 或 Claude')
    sub.add_argument('--task', default='')
    sub.add_argument('--mode', default='', choices=['', *MODES], help='工作类型：refine 局部精修、redesign 重新设计、explore 风格探索')
    sub.add_argument('--rounds', type=int, default=0, help='本次会话中本人提出修改的轮数')
    sub.add_argument('--result', action='append', help='成品文件位置，可重复')
    sub.add_argument('--selfcheck', help='填好的自检表文件')
    sub.add_argument('--owner-said', action='append', help='本人在本次会话中的修改意见原话，可重复；不得填入 AI 自己的建议')
    sub = commands.add_parser('rule')
    sub.add_argument('--layer', required=True, choices=list(LAYERS))
    sub.add_argument('--text', required=True, help='本人原话，逐字照录')
    sub.add_argument('--series', default='')
    sub.add_argument('--discipline', default='')
    sub.add_argument('--item', default='', help='角色或资产名')
    sub.add_argument('--asset-type', default='')
    sub.add_argument('--avoid', action='store_true', help='这是一条禁止或避免事项')
    sub.add_argument('--overrides', action='append', help='被这条规则覆盖的上层规则编号，可重复')
    sub.add_argument('--agent', default='')
    args = parser.parse_args()
    try:
        {'status': status, 'brief': brief, 'checklist': checklist, 'packs': packs,
         'check-analysis': check_analysis, 'record': record, 'rule': rule}[args.command](args)
    except Unavailable as problem:
        sys.stderr.write(str(problem) + '\n')
        raise SystemExit(UNAVAILABLE)


if __name__ == '__main__':
    main()
