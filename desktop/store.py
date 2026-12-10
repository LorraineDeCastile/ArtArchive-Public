"""Private Windows profile storage. DPAPI binds data to the current Windows user."""
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import tempfile
import time


class Blob(ctypes.Structure):
    _fields_ = [('size', wintypes.DWORD), ('data', ctypes.POINTER(ctypes.c_ubyte))]


def protect(data, decrypt=False):
    buffer = ctypes.create_string_buffer(data)
    source = Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)))
    result = Blob()
    crypto = ctypes.WinDLL('crypt32', use_last_error=True)
    func = crypto.CryptUnprotectData if decrypt else crypto.CryptProtectData
    # CRYPTPROTECT_UI_FORBIDDEN, current-user scope; never use machine-wide protection.
    if not func(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(result)):
        raise OSError(ctypes.get_last_error(), 'Windows 无法读取或保护本机账户数据')
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        free = ctypes.windll.kernel32.LocalFree
        free.argtypes = [ctypes.c_void_p]
        free.restype = ctypes.c_void_p
        free(result.data)


def atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix='.aa-')
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(',', ':')).encode()


LIGHT_FILE = 48 * 1024 ** 2      # lightweight mode: a video larger than this is not fetched for a thumbnail


class Store:
    def __init__(self, root, *, cache=None):
        self.root = Path(root)
        self.cache = Path(cache) if cache else self.root / 'cache'
        self.workspace = self.cache.parent if cache else self.root
        self.root.mkdir(parents=True, exist_ok=True)
        self.limit = int(self.pref().get('limit', 64)) * 1024**2
        # Lightweight mode belongs to this computer. Where the launcher had to use the system disk it is on
        # until the owner chooses otherwise; everywhere else it is off until the owner turns it on.
        choice = self.pref().get('light')
        self.light = os.environ.get('ARTARCHIVE_SYSTEM_DISK') == '1' if choice is None else bool(choice)
        self.cache.mkdir(parents=True, exist_ok=True)
        legacy = self.root / 'cache'
        migrated = self.cache / '.profile-migrated'
        if cache and self.cache != legacy and not migrated.exists():
            for source in legacy.glob('*.bin'):
                dest = self.cache / source.name
                if not dest.exists() and source.is_file() and not source.is_symlink() and source.stat().st_size <= self.limit:
                    atomic(dest, source.read_bytes())
            atomic(migrated, b'')
            self.trim(0)
        for folder in (self.root, self.cache):
            for tmp in folder.glob('.aa-*'):
                tmp.unlink(missing_ok=True)
        self.trim(0)                     # thumbnails written since the last start count towards the limit too

    def pref(self):
        try:
            return json.loads((self.root/'settings.json').read_bytes())
        except (FileNotFoundError, ValueError):
            return {}

    def set_theme(self, name):
        atomic(self.root/'settings.json', encode(dict(self.pref(), theme=name)))

    def set_pref(self, key, value):
        # Small per-device choices that must survive cache cleaning; older versions keep keys they do not know.
        atomic(self.root/'settings.json', encode(dict(self.pref(), **{key: value})))

    def set_light(self, on):
        self.set_pref('light', bool(on))
        self.light = bool(on)

    def skips(self, size):
        """Lightweight mode leaves a large video or other heavy file alone until the owner opens it."""
        return self.light and size > LIGHT_FILE

    def set_limit(self, mib):
        if mib not in (8, 16, 32, 64, 128, 256):
            raise ValueError('请选择受支持的缓存容量')
        atomic(self.root/'settings.json', encode(dict(self.pref(), limit=mib)))
        self.limit = mib * 1024**2
        self.trim(0)

    def get(self, key, default=None, *, credential=False):
        path = (self.root if credential else self.cache) / (key + '.bin')
        if not path.exists():
            return default
        data = json.loads(protect(path.read_bytes(), decrypt=True))
        if not credential:
            path.touch()
        return data

    def set(self, key, obj, *, credential=False):
        path = (self.root if credential else self.cache) / (key + '.bin')
        encrypted = protect(encode(obj))
        if not credential:
            if len(encrypted) > self.limit:
                raise ValueError('此索引超过当前缓存上限，可在设置中调高容量')
            self.trim(len(encrypted), exclude=path)
        atomic(path, encrypted)

    def usage(self):
        return sum(p.stat().st_size for p in self.cache.iterdir() if p.is_file() and p.name != '.profile-migrated')

    def trim(self, incoming, exclude=None):
        files = [p for p in self.cache.iterdir() if p.is_file() and p.name != '.profile-migrated' and p != exclude]
        # Keep the archive snapshot ahead of expendable thumbnail and scan caches.
        files.sort(key=lambda p: (p.name == 'snapshot.bin', p.stat().st_mtime))
        total = sum(p.stat().st_size for p in files)
        for path in files:
            if total + incoming <= self.limit:
                break
            total -= path.stat().st_size
            path.unlink()

    def clear(self, logout=False):
        if logout:
            (self.root/'session.bin').unlink(missing_ok=True)
        for path in self.cache.iterdir():
            if path.is_file() and path.name != '.profile-migrated':
                path.unlink()

