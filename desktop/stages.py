"""A role's creation record as three whole pictures the owner chooses herself.

    1  GPT初始采用稿        generated from her prompt and chosen by her as the base for what follows
    2  Codex设计修改稿      after the rounds of design changes she directed, before she paints on it herself
    3  本人精修最终完稿      her finished work after painting and refining in Photoshop

This is for her private creations only. A commercial contract project keeps the folders and files she made for
the contract: it gets no three-stage record, and nothing in it is named, moved or changed (see `commercial`).

Nothing here is recognised or paired by the program (the owner's decision of 2026-12-11): she picks or drops a
picture into a stage, and a stage without a picture stays empty. The record lives in the role's own
creation-record folder on the Drive, so every computer shows the same. A picture that is already in the archive
(her finished work, as a rule) is referred to where it is and not stored a second time; a picture from elsewhere
is copied in under one naming. No picture is ever replaced or deleted: choosing another one for a stage only
changes which one the record points to.
"""
from datetime import datetime, timezone
from hashlib import file_digest
from pathlib import Path
import json
import os
import shutil
import tempfile

from desktop import drive
from desktop.local import linked

SCHEMA = 'artarchive.stages/1'
FOLDER = '三阶段作品'               # inside the role's creation-record folder; the gallery does not list it
MANIFEST = '三阶段作品.json'
STAGES = (('1', 'GPT初始采用稿', '按你的提示词生成，被你选中作为后续修改基础的图'),
          ('2', 'Codex设计修改稿', '经过多轮设计修改，还没有进入手绘精修的图'),
          ('3', '本人精修最终完稿', '在 Photoshop 手绘及精修后的最终作品'))
LABELS = {number: label for number, label, _ in STAGES}
PICTURES = ('.png', '.jpg', '.jpeg', '.webp')
MAX_COPY = 1024 ** 3
COMMERCIAL = ('商业', '约稿', '委托')    # a series named like this is commissioned work
CONTRACTS = ('蔡文姬',)                # roles the owner named herself (2026-12-11:「蔡文姬属于商业合同项目」); she adds by saying so
LICENCE = '商业授权'                   # 4.商业授权档案 by the archive's convention
CONTRACT = '商业合同项目沿用现有目录，不使用三阶段创作记录'


def present(names):
    """Whether a folder with these entries holds anything of hers (system leftovers do not count)."""
    return any(not n.startswith('.') and n.casefold() not in ('desktop.ini', 'thumbs.db') for n in names)


def commercial(series, licensed, name=''):
    """Whether a role is a commercial contract project and not a private creation (the owner's distinction of
    2026-12-11): she named it as one, its series is named as commissioned work, or its licence folder holds
    something. name: the role, or its folder's name. Her real 蔡文姬 has neither sign in its folders (the
    read-only check of 2026-12-11 counted none), so what she said is kept here as she said it."""
    return any(word in name for word in CONTRACTS) or any(word in series for word in COMMERCIAL) or bool(licensed)


def contract(root, role):
    """`commercial` for a role as it is on the Drive."""
    base = drive.resolve(root, [drive.ROLES, *role.split('/')], reading=True)
    licensed = any(present(e.name for e in p.iterdir()) for p in base.iterdir()
                   if LICENCE in p.name and p.is_dir() and not linked(p)) if base.is_dir() else False
    return commercial(role.split('/')[0], licensed, role.split('/')[-1])


def folder(root, role):
    """[parts] of the role's three-stage folder: inside its existing creation-record folder (2.创作记录 by the
    archive's convention; one named 创作档案 is used when that is what the role has)."""
    if role not in drive.role_dirs(root):
        raise ValueError('角色目录不存在')
    parts = [drive.ROLES, *role.split('/')]
    base = drive.resolve(root, parts, reading=True)
    names = sorted(p.name for p in base.iterdir() if p.is_dir() and not linked(p))
    record = next((n for word in ('创作记录', '创作档案') for n in names if word in n), '2.创作记录')
    return [*parts, record, FOLDER]


def read(root, role):
    """{stage: entry} as the record on the Drive says. An entry holds `file` (a picture in the folder), `ref`
    (a picture elsewhere in the archive, by its path) or `none` (she left the stage empty on purpose)."""
    path = drive.resolve(root, [*folder(root, role), MANIFEST], reading=True)
    if not path.is_file() or linked(path) or path.stat().st_size > 1024 ** 2:
        return {}
    try:
        doc = json.loads(path.read_bytes())
    except ValueError:
        return {}
    stages = doc.get('stages') if isinstance(doc, dict) and doc.get('schema') == SCHEMA else None
    return {n: e for n, e in stages.items() if n in LABELS and isinstance(e, dict)} if isinstance(stages, dict) else {}


def stamp(root, role):
    """Changes when the record was changed, on this or another computer. Cheap: one file's time."""
    try:
        return drive.resolve(root, [*folder(root, role), MANIFEST], reading=True).stat().st_mtime_ns
    except (OSError, ValueError):
        return 0


def picture(root, role, entry):
    """The picture file an entry points to, or None when it is not there (not chosen, moved away, not synced yet)."""
    try:
        if isinstance(entry.get('file'), str):
            path = drive.resolve(root, [*folder(root, role), entry['file']], reading=True)
        elif isinstance(entry.get('ref'), str):
            path = drive.resolve(root, entry['ref'].split('/'), reading=True)
        else:
            return None
    except (ValueError, OSError):
        return None
    return path if path.suffix.lower() in PICTURES and path.is_file() and not linked(path) else None


def _save(root, role, stages):
    target = drive.resolve(root, [*folder(root, role), MANIFEST])
    target.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(dict(schema=SCHEMA, role=role, stages=stages), ensure_ascii=False, indent=1, sort_keys=True).encode('utf-8')
    fd, temp = tempfile.mkstemp(dir=target.parent, prefix='.aa-', suffix='.tmp')
    try:
        with os.fdopen(fd, 'wb') as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        os.replace(temp, target)                       # the record is the program's own note; pictures are never replaced
    finally:
        Path(temp).unlink(missing_ok=True)


def _hash(path):
    with path.open('rb') as source:
        return file_digest(source, 'sha256').hexdigest()


def place(root, role, stage, source):
    """Put the picture she chose into a stage. Returns the entry. A picture inside the archive is referred to
    where it is; one from elsewhere is copied into the folder as `<角色目录名>_<序号>_<阶段名>.<ext>`. A file of
    that name with other content is left alone and the new one gets a number after its name."""
    if stage not in LABELS:
        raise ValueError('没有这个阶段')
    source = Path(source)
    if source.suffix.lower() not in PICTURES:
        raise ValueError('请选择 PNG、JPG 或 WebP 图片（PSD 源文件请先导出为图片）')
    if not source.is_file() or linked(source):
        raise ValueError('找不到这张图片')
    if contract(root, role):
        raise ValueError(CONTRACT)
    now = datetime.now(timezone.utc).isoformat(timespec='seconds')
    entry = dict(time=now, source_name=source.name[:200])
    try:
        inside = source.resolve().relative_to(Path(root).resolve()).as_posix()
        drive.resolve(root, inside.split('/'), reading=True)
    except ValueError:
        inside = None
    if inside:
        entry['ref'] = inside                          # already in the archive: no second copy
    else:
        if source.stat().st_size > MAX_COPY:
            raise ValueError('这张图片超过 1 GB，请先导出较小的 PNG 或 JPG')
        parts = folder(root, role)
        home = drive.resolve(root, parts)
        home.mkdir(parents=True, exist_ok=True)
        digest = _hash(source)
        stem, ext = f"{role.split('/')[-1]}_{stage}_{LABELS[stage]}", source.suffix.lower()
        for n in range(1, 200):
            name = stem + ('' if n == 1 else f' ({n})') + ext
            target = drive.resolve(root, [*parts, name])
            if not os.path.lexists(target):
                fd, temp = tempfile.mkstemp(dir=home, prefix='.aa-', suffix='.tmp')
                os.close(fd)
                try:
                    shutil.copyfile(source, temp)
                    if _hash(Path(temp)) != digest:
                        raise ValueError('复制后核对不一致，请重试')
                    try:
                        os.link(temp, target)          # fails if the name appeared meanwhile: nothing is overwritten
                    except FileExistsError:
                        continue
                    except OSError:
                        if os.path.lexists(target):
                            continue
                        os.rename(temp, target)
                finally:
                    Path(temp).unlink(missing_ok=True)
                break
            if target.is_file() and not linked(target) and _hash(target) == digest:
                break                                  # this very picture is here already
        else:
            raise ValueError('这个阶段已有太多同名图片，请先整理文件夹')
        entry['file'] = name
    stages = read(root, role)
    stages[stage] = entry
    _save(root, role, stages)
    return entry


def clear(root, role, stage):
    """Leave a stage empty. The picture that was there stays where it is."""
    if stage not in LABELS:
        raise ValueError('没有这个阶段')
    if contract(root, role):
        raise ValueError(CONTRACT)
    stages = read(root, role)
    stages[stage] = dict(none=True, time=datetime.now(timezone.utc).isoformat(timespec='seconds'))
    _save(root, role, stages)
