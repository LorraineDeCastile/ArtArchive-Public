"""Creation task pack: the authorised copy of a series style that an agent uses away from the owner's computer.

On the owner's computer the skills read the style library directly. A cloud agent cannot, so this writes a
folder with the brief for one character, reduced copies of the works it refers to, and the two skills. The
pack says when it was made; the skills tell the owner they are working from a copy.

Session records written by the skills (to the pack or to the library's inbox) come back through sessions():
the owner's words enter the comments as unverified, like any comment not yet proven in a final.
"""
from hashlib import sha256
import json

from desktop import drive, skills
from desktop.local import linked
from desktop.style import analysis, brief, layers, model, storage
from desktop.taskpack import layout

SCHEMA = 'artarchive.style.creation-pack/1'
SESSION = 'artarchive.style.session/1'
MAX_SESSION = 256 * 1024

GUIDE = '''# 创作任务包：{series} · {role}

这是 ArtArchive 在 {date} 生成的风格资料副本，供无法直接读取档案库的环境使用。

请使用本文件夹里的技能 `artarchive-style-creation`（`.agents/skills/` 与 `.claude/skills/` 下各有一份），
从它的第 1 步开始。技能的脚本会自动识别这个任务包：

    python .agents/skills/artarchive-style-creation/scripts/aa_style.py brief --role {role}

- `style/brief.json`：这个角色适用的规范、禁止事项、历史有效修改和代表作品清单。
- `images/`：代表作品和修改前后图片的缩小副本。
- 结束时用技能的 `record` 把结果写入 `output/sessions/`，由所有者带回 ArtArchive。

不要联网上传本文件夹里的任何内容。资料可能不是最新；需要最新版本时请所有者重新生成。
'''


def make_pack(root, role, settings=None, now=None):
    """Write the pack for one character and return its folder."""
    settings = (settings or layout.Settings()).checked()
    if not layers.may_leave_computer(root, role.split('/', 1)[0]):
        raise ValueError('这是公司项目，未经你允许不会生成带出本机的任务包')
    series = model.home(root, role.split('/', 1)[0])        # the library this role's series uses
    doc, _ = brief.sync(root, series)
    if series != role.split('/', 1)[0]:     # a shared library: what she dictated for this role's own series still applies to it
        doc = {**doc, 'layers': brief.dictated(layers.read(root), role.split('/', 1)[0])}
    doc = brief.for_role(doc, role)
    pack_id = layout.new_pack_id(now)
    base = layout.pack_parts(root, role, pack_id)
    folder = storage.support_path(root, base)
    copies = {}
    def copy(relative, edge):
        if relative not in copies and len(copies) < settings.max_refs * 3:
            try:
                data = analysis._reduced(root, relative, edge)
            except (OSError, ValueError):
                data = None
            if data:
                copies[relative] = f'images/{sha256(relative.encode()).hexdigest()[:12]}.jpg'
                storage.write_once(root, [*base, *copies[relative].split('/')], data)
        return copies.get(relative, '')
    own = [w for w in doc['exemplars'] if w['role'] == doc['role']]
    works = []
    for work in (own + [w for w in doc['exemplars'] if w not in own])[:settings.max_refs]:
        file = copy(work['path'], settings.long_edge)
        if file:
            works.append({**work, 'file': file})
    for rule in doc['rules']:
        rule['pairs'] = [p for p in ({**p, 'before': copy(p['before'], 1280), 'after': copy(p['after'], 1280)} for p in rule['pairs'])
                         if p['before'] and p['after']]
        rule['works'] = []
    doc['exemplars'] = works
    put = lambda name, text: storage.write_once(root, [*base, *name.split('/')], text.encode('utf-8'))
    put('style/brief.json', json.dumps(doc, ensure_ascii=False, indent=1))
    guide = GUIDE.format(series=series, role=doc['role'], date=doc['generated_at'][:10])
    put('AGENTS.md', guide)
    put('CLAUDE.md', guide)
    put('pack.json', json.dumps(dict(schema=SCHEMA, id=pack_id, series=series, role=doc['role'],
                                     brief_generated_at=doc['generated_at'], images=len(copies)), ensure_ascii=False, indent=1))
    skills.copy_into(folder)
    (folder / 'output' / 'sessions').mkdir(parents=True, exist_ok=True)
    return folder


def _records(root, series):
    """Session files in the library inbox and in this series' creation packs."""
    home = storage.home(root)
    places = [home.joinpath(*storage.RESULTS)]
    for member in model.family(root, series):
        packs = home / storage.PACK_ROOT / member
        if packs.is_dir() and not linked(packs):
            places += [p / 'output' / 'sessions' for role in packs.iterdir() if role.is_dir() and not linked(role)
                       for p in role.iterdir() if p.is_dir() and not linked(p)]
    for place in places:
        if not place.is_dir() or linked(place):
            continue
        for folder in sorted(place.iterdir()):
            path = folder / 'session.json'
            if linked(folder) or linked(path) or not path.is_file() or path.stat().st_size > MAX_SESSION:
                continue
            try:
                doc = json.loads(path.read_bytes().decode('utf-8-sig'))
            except (ValueError, UnicodeDecodeError):
                continue
            if isinstance(doc, dict) and doc.get('schema') == SESSION and doc.get('series') in model.family(root, series) \
                    and layout.PACK_ID.fullmatch(str(doc.get('id', ''))) and doc['id'] == folder.name:
                yield doc


def sessions(root, series):
    """(role, message) rows of what the owner said in skill sessions, shaped like archived comments.

    Only entries marked as the owner's words are read, and nothing in the record can mark them adopted.
    """
    members = model.family(root, series)
    roles = {role.split('/', 1)[1]: role for role in drive.role_dirs(root) if role.split('/', 1)[0] in members}
    plain = {name.lstrip('0123456789 ._-'): role for name, role in roles.items()}
    rows = []
    for doc in _records(root, series):
        given = str(doc.get('role', '')).replace('\\', '/').split('/')[-1]
        role = roles.get(given) or plain.get(given.lstrip('0123456789 ._-'))
        if role is None:
            continue
        for n, item in enumerate((doc.get('owner_feedback') or [])[:40]):
            text = ' '.join(str(item.get('text', '')).split())[:400] if isinstance(item, dict) else ''
            if text and item.get('said_by') == 'owner':
                rows.append((role, dict(id='skill-' + sha256(f"{doc['id']}|{n}|{text}".encode()).hexdigest()[:24], speaker='user',
                                        text=text, session=doc['id'], line=n, time=str(doc.get('created_at', ''))[:25],
                                        personal=False, pictures=False, comparison='', before='', after='')))
    return rows
