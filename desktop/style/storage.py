"""Narrow, non-overwriting storage for style libraries and task packs on the mounted archive.

Writes are limited to the style library and the task packs (the results handed back lie inside the
task-pack folder). Existing
artwork folders are never written here. History files are write-once; the only replaceable files
are the owner-editable "current" documents, and their previous content is versioned first.
"""
from datetime import datetime, timezone
from hashlib import sha256, file_digest
import os
from pathlib import Path
import tempfile

from desktop import drive
from desktop.local import linked

STYLE_ROOT = drive.STYLE
PACK_ROOT = drive.PACKS
RESULTS = drive.RESULTS      # what an assistant hands back without a pack of its own
MAX_DOCUMENT = 8 * 1024 ** 2


def support_path(root, parts):
    """Resolve a path inside the support areas, refusing links and unsafe names."""
    parts = list(parts)
    if drive.overtaken(root):
        raise ValueError(drive.MOVED)
    allowed = (parts[:1] in ([STYLE_ROOT], [PACK_ROOT]) and len(parts) >= 2) or \
              (tuple(parts[:2]) == RESULTS and len(parts) >= 3)      # in an archive not yet rearranged, outside the packs
    if not allowed or not all(map(drive.safe_part, parts)):
        raise ValueError('风格库或任务包路径超出允许范围')
    item = Path(root)
    if not item.is_dir() or linked(item):
        raise ValueError('档案库未挂载或包含链接')
    item = home(item)
    for part in parts:
        item = item / part
        if os.path.lexists(item) and linked(item):
            raise ValueError('风格库或任务包路径包含链接')
    return item


def home(root):
    """The folder that holds the support areas: the archive itself, or the preview overlay.

    A preview that reads the owner's real archive never writes into it: its style library and task packs
    live in the preview's own folder on the runtime disk.
    """
    from desktop import preview
    if preview.active():
        real = preview.source()
        if real is not None and Path(root) == real:
            return preview.overlay()
        if not Path(root).is_relative_to(preview.base()):
            raise ValueError('预览版不能写入真实档案库')
    return Path(root)


def digest(data):
    return sha256(data).hexdigest()


def file_hash(path):
    with Path(path).open('rb') as f:
        return file_digest(f, 'sha256').hexdigest()


def stamp(now=None):
    return (now or datetime.now(timezone.utc)).strftime('%Y%m%dT%H%M%SZ')


def _atomic(target, data, replace):
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=target.parent, prefix='.aa-', suffix='.tmp')
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(data); f.flush(); os.fsync(f.fileno())
        if replace:
            os.replace(temp, target)
        else:
            try:
                os.link(temp, target)          # fails if the name exists, never overwrites
            except FileExistsError:
                pass
            except OSError:
                if not os.path.lexists(target):
                    os.rename(temp, target)
    finally:
        Path(temp).unlink(missing_ok=True)
    if file_hash(target) != digest(data):
        raise ValueError('写入后回读不一致，已保留原有文件')
    return target


def write_once(root, parts, data):
    """Create an immutable file; an existing file must already hold identical bytes."""
    target = support_path(root, parts)
    if target.exists():
        if file_hash(target) != digest(data):
            raise ValueError('已有同名档案内容不同，已保留原件')
        return target
    return _atomic(target, data, replace=False)


def read_document(root, parts):
    path = support_path(root, parts)
    if not path.is_file():
        return None
    if path.stat().st_size > MAX_DOCUMENT:
        raise ValueError('风格库文件过大')
    return path.read_bytes()


def replace_current(root, parts, data, history):
    """Replace an owner-editable current document after versioning what it held before.

    ``history`` builds the immutable version path for given bytes, so earlier content, including
    edits the owner made directly in a text editor, is never lost.
    """
    old = read_document(root, parts)
    if old is not None and old != data:
        write_once(root, history(old), old)
    write_once(root, history(data), data)
    return _atomic(support_path(root, parts), data, replace=True)
