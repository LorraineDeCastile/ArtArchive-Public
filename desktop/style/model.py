"""Style library documents: rules, versions, exemplars and role dossiers.

A library belongs to one series, except that the owner's character-illustration series (drive.CHARACTER_SERIES:
Water Margin and Three Kingdoms) share one, kept under the first of them. family() and home() say which series
feed a library and where a series' library is; everything else keeps taking the library's own series name.


The library for a series lives in the style folder under <series>, the same folder name
used under the role archives, so every series keeps its own independent library.
"""
from datetime import datetime, timezone
import json

from desktop import drive
from desktop.style import storage

# Unified art language: these must stay consistent across a series (docs/V0.6开发方案.md §4.1).
DIMENSIONS = (
    ('face', '人物造型与面相质感'),
    ('anatomy', '人体比例与动态设计'),
    ('composition', '电影感构图'),
    ('depth', '远中近景、雾气与空间虚实'),
    ('silhouette', '剪影、轮廓与点线面节奏'),
    ('brushwork', '笔触、材质与细节取舍'),
    ('focus', '视觉中心'),
    ('effects', '自然的特效与降低 AI 感'),
    ('decisions', '本人反复提出的修改要求与有效设计决策'),
)
# May change per character or scene; recorded per role, not enforced series-wide.
VARIABLE = ('主色调', '时段与光源', '场景类型', '氛围')
STYLE = 'style.md'
EXEMPLARS = 'exemplars.json'
EXEMPLAR_SCHEMA = 'artarchive.style.exemplars/1'
EXEMPLAR_AREAS = (drive.ROLES,)
MAX_EXEMPLARS = 200


def all_series(root):
    """Series are the existing folders under the role archives; no list is hard-coded."""
    return sorted({role.split('/', 1)[0] for role in drive.role_dirs(root)})


def family(root, series):
    """The series whose roles feed the same style library as this one; the series the library is kept under first."""
    names = all_series(root)
    shared = [name for words in drive.CHARACTER_SERIES for name in names if any(word in name for word in words)]
    return shared if series in shared else [series]


def home(root, series):
    """The series whose library this series uses."""
    return family(root, series)[0]


def series_names(root):
    """One name per style library: every series that keeps its own."""
    return [name for name in all_series(root) if home(root, name) == name]


def library(root, series):
    if series not in series_names(root):
        raise ValueError('该系列在角色创作档案中不存在')
    return [storage.STYLE_ROOT, series]


def template(series):
    lines = [f'# {series} 风格规范', '',
             '> 由本人作品与真实创作经验整理。每条规范须注明依据（作品、修改意见或决定及时间）；',
             '> 没有依据的内容标为「待确认」。', '',
             '## A. 必须统一的美术语言', '']
    for n, (_, title) in enumerate(DIMENSIONS, 1):
        lines += [f'### A{n}. {title}', '', '待确认', '']
    lines += ['## B. 可随角色或场景变化的项目', '',
              '以下项目在角色设计档案中分别记录：' + '、'.join(VARIABLE) + '。', '']
    return '\n'.join(lines).encode('utf-8')


def _version(root, series, kind, data):
    suffix = '.json' if kind == 'exemplars' else '.md'
    return [*library(root, series), 'versions', kind,
            f'{storage.stamp()}-{storage.digest(data)[:16]}{suffix}']


def _known_versions(root, series, kind):
    folder = storage.support_path(root, [*library(root, series), 'versions', kind])
    if not folder.is_dir():
        return []
    return sorted(p for p in folder.iterdir() if p.is_file() and not p.name.startswith('.aa-'))


def _history(root, series, kind):
    """Version path builder that reuses an existing version holding the same bytes."""
    known = {p.name.split('-', 1)[1].rsplit('.', 1)[0]: p.name for p in _known_versions(root, series, kind)}
    def build(data):
        name = known.get(storage.digest(data)[:16])
        if name:
            return [*library(root, series), 'versions', kind, name]
        return _version(root, series, kind, data)
    return build


def current_style(root, series):
    data = storage.read_document(root, [*library(root, series), STYLE])
    return data.decode('utf-8') if data is not None else None


def ensure_library(root, series):
    """Create the skeleton once. An existing style.md is never replaced here."""
    parts = [*library(root, series), STYLE]
    if storage.read_document(root, parts) is None:
        storage.replace_current(root, parts, template(series), _history(root, series, 'style'))
    return storage.support_path(root, library(root, series))


def adopt_style(root, series, text):
    """Make ``text`` the current rules. Earlier content, including direct edits, is versioned first."""
    data = text.encode('utf-8') if isinstance(text, str) else bytes(text)
    if len(data) > storage.MAX_DOCUMENT:
        raise ValueError('风格规范过大')
    data.decode('utf-8')
    return storage.replace_current(root, [*library(root, series), STYLE], data, _history(root, series, 'style'))


def style_versions(root, series):
    return [p.name for p in _known_versions(root, series, 'style')]


def unsaved_edit(root, series):
    """True when style.md was edited outside ArtArchive and that content has no version yet."""
    data = storage.read_document(root, [*library(root, series), STYLE])
    if data is None:
        return False
    prefix = storage.digest(data)[:16]
    return not any(name.split('-', 1)[1].startswith(prefix) for name in style_versions(root, series))


def exemplars(root, series, stored=False):
    """The chosen representative works. stored: with their paths exactly as they were written down."""
    data = storage.read_document(root, [*library(root, series), EXEMPLARS])
    if data is None:
        return []
    doc = json.loads(data)
    if doc.get('schema') != EXEMPLAR_SCHEMA or doc.get('series') != series:
        raise ValueError('代表作清单格式不符')
    if stored:
        return doc['items']
    # a path chosen before the archive was rearranged, or before its project directory was renamed
    return [dict(item, path=drive.current(root, item['path'])) if isinstance(item, dict) and isinstance(item.get('path'), str) else item
            for item in doc['items']]


def set_exemplars(root, series, relatives, notes=None):
    """Record representative works by archive-relative path and content hash; no image is copied."""
    notes = notes or {}
    items = []
    seen = set()
    for rel in relatives:
        parts = rel.split('/')
        if parts[0] not in EXEMPLAR_AREAS or rel in seen:
            raise ValueError('代表作只能来自角色创作档案，且不能重复')
        path = drive.resolve(root, parts, reading=True)
        if not path.is_file():
            raise ValueError('代表作文件不存在：' + rel)
        seen.add(rel)
        items.append(dict(path=rel, sha256=storage.file_hash(path), bytes=path.stat().st_size,
                          note=str(notes.get(rel, ''))[:500]))
    return keep_exemplars(root, series, items)


def keep_exemplars(root, series, items):
    """Store the list of representative works as given (path, hash, size, note); no file is read."""
    if len(items) > MAX_EXEMPLARS:
        raise ValueError('代表作数量过多')
    doc = dict(schema=EXEMPLAR_SCHEMA, series=series,
               updated_at=datetime.now(timezone.utc).isoformat(timespec='seconds'), items=items)
    data = json.dumps(doc, ensure_ascii=False, indent=1, sort_keys=True).encode('utf-8')
    storage.replace_current(root, [*library(root, series), EXEMPLARS], data, _history(root, series, 'exemplars'))
    return items


FINAL = ('成品', '完稿', '定稿', '交付', 'final')
PICTURES = ('.png', '.jpg', '.jpeg', '.webp')


FINAL_FOLDER = ('最终成品', '正式成品', '最终PNG', '定稿', '成品', '交付')
SKIP_FOLDER = ('人工设计贡献', '创作记录', '创作档案', '参考', '截图', '授权', 'AI迭代', 'AI生成', '草稿', '草图', '过程')
PROCESS = ('草稿', '草图', '线稿', '过程', '局部', '批注', '标注', '修改', '迭代', '参考', '截图')
SEARCH_DEPTH = 3
SEARCH_FILES = 4000


def role_pictures(base):
    """(file, folders below the role, size, time) for pictures in a role folder, a few levels deep.

    Folder listings only: no file is opened. Record, reference and process folders are not entered.
    """
    found, queue, seen = [], [(base, ())], 0
    while queue:
        folder, below = queue.pop(0)
        try:
            entries = sorted(folder.iterdir())
        except OSError:
            continue
        for entry in entries:
            if drive.linked(entry) or not drive.safe_part(entry.name):
                continue
            if entry.is_dir():
                if len(below) < SEARCH_DEPTH and not any(word in entry.name for word in SKIP_FOLDER):
                    queue.append((entry, (*below, entry.name)))
            elif entry.suffix.lower() in PICTURES:
                seen += 1
                if seen > SEARCH_FILES:
                    return found
                info = entry.stat()
                found.append((entry, below, info.st_size, info.st_mtime_ns))
    return found


def work_role(path):
    """The role folder a picture of the archive lies in, however deep below it ('' outside the role folders).

    A picture usually sits in a subfolder such as 「1.源文档」; that folder's name says nothing about whose it is.
    """
    parts = path.split('/')
    return parts[2] if len(parts) > 3 and parts[0] == drive.ROLES else ''


def suggested_exemplars(root, series, limit=24):
    """Finished pictures to show before the owner has chosen exemplars: one per character, nothing is recorded.

    Preference: a picture in a folder for finished work, then one named as final, then a picture that is not
    process material, the newest first. Only folder listings are read; no file is opened, no PSD considered.
    """
    items = []
    members = family(root, series)
    for role in sorted(drive.role_dirs(root), key=lambda role: members.index(role.split('/', 1)[0]) if role.split('/', 1)[0] in members else 0):
        if role.split('/', 1)[0] not in members:
            continue
        base = drive.resolve(root, [drive.ROLES, *role.split('/')], reading=True)
        ranked = []
        for file, below, size, stamp in role_pictures(base):
            stem = file.stem.casefold()
            placed = any(word in name for name in below for word in FINAL_FOLDER)
            named = any(word in stem for word in FINAL)
            process = any(word in file.stem for word in PROCESS)
            ranked.append((process, not placed, not named, len(below), file.suffix.lower() != '.png', -stamp, file, size))
        if ranked:
            *_, file, size = min(ranked, key=lambda row: row[:6])
            items.append(dict(path=file.relative_to(root).as_posix(), sha256='', bytes=size, note='', suggested=True))
        if len(items) >= limit:
            break
    return items


def role_dossier(root, role):
    """Create roles/<role folder>.md once from the archive folder name; existing text is kept."""
    if role not in drive.role_dirs(root):
        raise ValueError('角色目录不存在')
    series, folder = role.split('/', 1)
    parts = [*library(root, home(root, series)), 'roles', folder + '.md']
    path = storage.support_path(root, parts)
    if path.exists():
        return path
    if home(root, series) != series:           # the dossier this series kept while it had a library of its own
        kept = storage.read_document(root, [storage.STYLE_ROOT, series, 'roles', folder + '.md'])
        if kept is not None:
            return storage.write_once(root, parts, kept)
    from desktop.library import role_folder
    from desktop.roster import ROSTER
    name, number = role_folder(folder)
    nickname = dict(ROSTER).get(name, '')
    lines = [f'# {folder}', '', f'- 姓名：{name}', f'- 编号：{number or "待确认"}',
             f'- 绰号：{nickname or "待确认"}', '', '## 原著背景', '', '待确认', '',
             '## 已确定的造型要素', '', '待确认', '',
             '## 可变化项', ''] + [f'- {v}：待确认' for v in VARIABLE] + \
            ['', '## 待定事项', '', '无', '', '## 历次设计决定', '', '（每条注明依据与时间）', '']
    return storage.write_once(root, parts, '\n'.join(lines).encode('utf-8'))
