"""A project directory under the roles folder gets a new name, and what the program keeps about it follows.

The owner, 2026-12-11:「原有「三国志」文件夹改名为「商业约稿」，因为未来承接的商业项目不一定是三国题材。」
「保留蔡文姬内部所有文件夹、文件名称及格式，确保改名后原有索引、会话关联、共用美术风格库及Skill仍然正常使用。」

Only the one directory's name changes; nothing inside it is opened or touched. What refers to it follows:

  - what was written once under the old name (session links, role records and the pictures they point to)
    is read as the new name from then on (drive.renames; nothing of it is rewritten)
  - the representative works chosen for a style library are listed under their new paths
  - the database index: the project's name and the paths of the files already indexed, row by row

Every step can be repeated: a step that could not be finished (no network) is done the next time.
"""
from hashlib import sha256
from desktop import drive

PROPOSED = (drive.CHARACTER_SERIES[1], '商业约稿')      # asked for once by the owner; no role is named anywhere


def proposal(root):
    """(old, new) when the rename she asked for is still to be done on this archive, else None."""
    words, new = PROPOSED
    base = root / drive.ROLES
    names = [p.name for p in base.iterdir() if p.is_dir() and not drive.linked(p) and drive.safe_part(p.name)]
    old = [name for name in names if any(word in name for word in words)]
    return (old[0], new) if len(old) == 1 and not any(map(drive.commissioned, names)) else None


def exemplars(root):
    """List the chosen representative works under the paths they have now. Returns how many were changed."""
    from desktop.style import model
    changed = 0
    for series in model.series_names(root):
        try:
            items = model.exemplars(root, series)
        except (OSError, ValueError, KeyError):
            continue
        fresh = [dict(item, path=drive.current(root, item['path'])) if isinstance(item.get('path'), str) else item for item in items]
        moved = sum(a != b for a, b in zip(items, fresh))
        if moved:
            model.keep_exemplars(root, series, fresh)
            changed += moved
    return changed


def _there(root, relative, size):
    try:
        path = drive.resolve(root, relative.split('/'), reading=True)
        return path.is_file() and path.stat().st_size == size
    except (OSError, ValueError):
        return False


def unfinished(root, snapshot):
    """[(old, new)] of renamed project directories that the database index still knows by the old name: the
    project, or a file that is there under the new name. A row whose file is not there stays as it is."""
    found = []
    for old, new in drive.renames(root).items():
        prefix = '/' + drive.ROOT + '/' + drive.ROLES + '/' + old + '/'
        if any(p.get('name') == old for p in snapshot.get('projects', [])) or any(
                _there(root, drive.ROLES + '/' + new + '/' + a['cloud_path'][len(prefix):], a.get('bytes'))
                for a in snapshot.get('assets', []) if str(a.get('cloud_path', '')).startswith(prefix)):
            found.append((old, new))
    return found


def database(cloud, root, old, new):
    """Point the database index at the new name: the project, and each indexed file whose file is now there
    with the same size. A row that cannot be matched is left exactly as it was. Returns (moved, left)."""
    from desktop.cloud import SUPABASE
    from desktop.psd_import.index import Index
    idx = Index(cloud, SUPABASE)
    try:
        was, now = idx.find('projects', 'id,name', name=old), idx.find('projects', 'id,name', name=new)
        if was and now:
            raise ValueError(f'数据库里同时有「{old}」和「{new}」两个项目，索引没有改动，需要核对')
        if was:
            idx.change('projects', was, dict(name=new))
        head = '/' + drive.ROOT + '/'
        prefix = head + drive.ROLES + '/' + old + '/'
        moved, left, last = 0, 0, ''
        while True:
            params = {'owner': 'eq.' + idx.owner, 'cloud_path': 'like.' + prefix + '*', 'select': 'id,cloud_path,pc_file_id,bytes',
                      'order': 'id.asc', 'limit': 200}
            if last:
                params['id'] = 'gt.' + last
            rows = idx.call('GET', 'assets', params)
            for row in rows:
                last = row['id']
                if not row['cloud_path'].startswith(prefix):          # the pattern's _ matches any character
                    continue
                relative = drive.ROLES + '/' + new + '/' + row['cloud_path'][len(prefix):]
                same = _there(root, relative, row['bytes'])
                fields = dict(cloud_path=head + relative)
                if str(row['pc_file_id']) == 'drive:' + sha256(row['cloud_path'][len(head):].encode()).hexdigest():
                    fields['pc_file_id'] = 'drive:' + sha256(relative.encode()).hexdigest()
                try:
                    if not same:
                        raise RuntimeError
                    idx.change('assets', row, fields)
                    moved += 1
                except RuntimeError:                                  # also: the new path was indexed meanwhile
                    left += 1
            if len(rows) < 200:
                return moved, left
    except RuntimeError as error:
        raise ValueError('数据库索引暂时没有跟上新的目录名，下次打开时会自动继续') from error


def run(root, cloud, old, new):
    """Rename the directory and let everything follow. Returns what was done, in numbers."""
    drive.rename_series(root, old, new)
    report = dict(old=old, new=new, exemplars=0, moved=0, left=0, database=True)
    try:
        report['exemplars'] = exemplars(root)
    except (OSError, ValueError):
        pass
    try:
        report['moved'], report['left'] = database(cloud, root, old, new)
    except ValueError as error:
        report['database'] = str(error)
    return report
