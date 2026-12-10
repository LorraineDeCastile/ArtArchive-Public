"""One ArtArchive folder per computer for everything large and regenerable: <data disk>:\\ArtArchive.

  Preview\\<user>   preview runtime: program cache, temporary extraction, preview profile, caches, overlay
  Publish          downloads and staging while a preview build is published
  Dev              development environment of this computer (virtual environment)
  Cache, Temp      package caches and temporary files of maintenance commands
  Skills           large skill resources

The disk is chosen once: the local fixed NTFS disk with the most free space that is not the system disk, a
pCloud volume, a network drive or a removable disk. The choice is remembered in the preview launcher's
folder, which the launcher reads too, so every part agrees and nothing moves unless the owner changes it.
There is never a fallback to the system disk. Standard library only; the deployment bootstrap imports it.
"""
from pathlib import Path
import ctypes
import os
import re
import shutil

FOLDER = 'ArtArchive'
PARTS = (('Preview', '预览版运行文件、缓存和预览资料'), ('Publish', '发布预览版时的下载与暂存'), ('Dev', '本机开发环境'),
         ('Cache', '安装包缓存'), ('Temp', '临时文件'), ('Skills', '大型 Skill 资源'))
CLEANABLE = ('Publish', 'Cache', 'Temp')
GIB = 1024 ** 3


def record_folder():
    return Path(os.environ['LOCALAPPDATA']) / 'ArtArchive' / 'PreviewLauncher'


def _read(name):
    try:
        value = (record_folder() / name).read_text(encoding='ascii').strip().upper()
    except (OSError, UnicodeError, KeyError):
        return ''
    return value if re.fullmatch(r'[A-Z]:\\', value) else ''


def remembered():
    """The disk this computer uses: the owner's choice, else the one picked automatically before."""
    return _read('runtime-drive.txt') or _read('runtime-auto-drive.txt')


def disks():
    """[(drive, free bytes)] of eligible local disks, roomiest first."""
    kernel = ctypes.windll.kernel32
    system = os.environ.get('SystemDrive', 'C:').upper() + '\\'
    found = []
    for index in range(26):
        if not kernel.GetLogicalDrives() >> index & 1:
            continue
        drive = f'{chr(65 + index)}:\\'
        label, kind = ctypes.create_unicode_buffer(261), ctypes.create_unicode_buffer(261)
        if (drive == system or kernel.GetDriveTypeW(drive) != 3          # 3 = fixed: no network, removable or optical drives
                or not kernel.GetVolumeInformationW(drive, label, 261, None, None, None, kind, 261)
                or kind.value.upper() != 'NTFS' or 'pcloud' in label.value.lower()):
            continue
        try:
            found.append((drive, shutil.disk_usage(drive).free))
        except OSError:
            continue
    return sorted(found, key=lambda item: -item[1])


def choose(need=0, available=None):
    """The drive to use, honouring what this computer already uses. Raises when it cannot hold `need` bytes."""
    available = disks() if available is None else available
    kept = remembered()
    free = dict(available)
    if kept:
        if kept not in free:
            raise OSError(f'这台电脑之前使用 {kept} 存放 ArtArchive 文件，但现在找不到这个磁盘。请接回磁盘，或在预览版「储存位置」中更换磁盘。')
        if free[kept] < need:
            raise OSError(f'{kept} 剩余空间不足（需要 {need / GIB:.1f} GiB）。已停止，不会改用其他磁盘或系统盘。请清理后重试，或更换磁盘。')
        return kept
    for drive, space in available:
        if space >= need:
            return drive
    raise OSError(f'没有剩余空间足够（{need / GIB:.1f} GiB）的本机非系统磁盘。已停止，不会使用系统盘。')


def root(need=0, create=True):
    """<disk>:\\ArtArchive for this computer; the first call remembers the automatic choice."""
    drive = choose(need)
    if not remembered():
        record_folder().mkdir(parents=True, exist_ok=True)
        (record_folder() / 'runtime-auto-drive.txt').write_text(drive, encoding='ascii')
    folder = Path(drive) / FOLDER
    if create:
        folder.mkdir(exist_ok=True)
    return folder


def part(name, need=0):
    if name not in dict(PARTS):
        raise ValueError(name)
    folder = root(need) / name
    folder.mkdir(exist_ok=True)
    return folder


def of_runtime(runtime):
    """The ArtArchive folder a running preview lives in, from the runtime folder its launcher gave it."""
    runtime = Path(runtime)
    return runtime.parents[1] if runtime.parent.name == 'Preview' and runtime.parents[1].name == FOLDER else None


def size(folder):
    total = 0
    for base, _, names in os.walk(folder, onerror=lambda _: None):
        for name in names:
            try:
                total += os.lstat(os.path.join(base, name)).st_size
            except OSError:
                pass
    return total


def pcloud_cache():
    """Where pCloud Drive keeps its own cache on this computer, when it is in the default place."""
    base = os.environ.get('LOCALAPPDATA')
    folder = Path(base) / 'pCloud' if base else None
    return folder if folder and folder.is_dir() else None


def report(folder):
    """What the storage panel shows: every part with its size, the disk, and what sits on the system disk."""
    folder = Path(folder)
    usage = shutil.disk_usage(folder)
    rows = [dict(name=name, title=title, path=folder / name, bytes=size(folder / name) if (folder / name).is_dir() else 0,
                 cleanable=name in CLEANABLE) for name, title in PARTS]
    system = []
    if os.environ.get('LOCALAPPDATA'):
        launcher = record_folder()
        system.append(dict(title='预览启动器、日志和磁盘记录', path=launcher, bytes=size(launcher) if launcher.is_dir() else 0))
    cache = pcloud_cache()
    if cache is not None:
        system.append(dict(title='pCloud Drive 自身的缓存（由 pCloud 管理）', path=cache, bytes=size(cache)))
    return dict(root=folder, free=usage.free, total=usage.total, parts=rows, system=system, used=sum(r['bytes'] for r in rows))


def clean(folder, preview_cache=None):
    """Remove what can be rebuilt: staging, package caches, temporary files, and the preview's picture cache.

    Profiles, the preview's records of the owner's decisions, the program cache in use and the development
    environment are left alone. Returns the bytes freed.
    """
    folder, freed = Path(folder), 0
    targets = [folder / name for name in CLEANABLE] + ([Path(preview_cache)] if preview_cache else [])
    for target in targets:
        if not target.is_dir() or target.is_symlink() or folder not in target.parents:
            continue
        for item in target.iterdir():
            before = size(item) if item.is_dir() and not item.is_symlink() else item.lstat().st_size
            try:
                shutil.rmtree(item) if item.is_dir() and not item.is_symlink() else item.unlink()
                freed += before
            except OSError:
                pass                      # in use by a running command; left for next time
    return freed


def adopt(base):
    """After the owner moved to another disk: bring the preview's own records along, once.

    `base` is the preview folder on the new disk. The last location is remembered beside the launcher.
    """
    base, note = Path(base), None
    try:
        note = record_folder() / 'preview-data.txt'
        old = Path(note.read_text(encoding='utf-8').strip()) if note.is_file() else None
    except (OSError, KeyError, UnicodeError):
        return False
    moved = False
    if old and old != base and old.is_dir() and not old.is_symlink() and not base.exists():
        base.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(old), str(base))
        shutil.rmtree(old.parent / 'components', ignore_errors=True)       # the program cache is copied afresh from pCloud
        shutil.rmtree(old.parent / 'runtime', ignore_errors=True)
        moved = True
    if not old or old != base:
        note.parent.mkdir(parents=True, exist_ok=True)
        note.write_text(str(base), encoding='utf-8')
    return moved


if __name__ == '__main__':
    print(root())
