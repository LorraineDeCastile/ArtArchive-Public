"""Task pack identifiers, folders and adjustable defaults."""
from dataclasses import dataclass
from datetime import datetime, timezone
import re
import secrets

from desktop import drive
from desktop.style import storage

KINDS = {'design': '新角色设计', 'iterate': '迭代修改', 'style': '风格规范更新'}
PACK_ID = re.compile(r'AA\d{8}T\d{6}Z-[0-9a-f]{6}')


@dataclass(frozen=True)
class Settings:
    """Defaults confirmed by the owner (8 references, 2048 px long edge); adjustable within limits."""
    max_refs: int = 8
    long_edge: int = 2048
    max_pack_bytes: int = 64 * 1024 ** 2

    def checked(self):
        if not 1 <= self.max_refs <= 32:
            raise ValueError('参考图数量须在 1–32 之间')
        if not 512 <= self.long_edge <= 4096:
            raise ValueError('参考图长边须在 512–4096 像素之间')
        if not 1024 ** 2 <= self.max_pack_bytes <= 512 * 1024 ** 2:
            raise ValueError('任务包大小上限无效')
        return self


def new_pack_id(now=None):
    return f'AA{(now or datetime.now(timezone.utc)).strftime("%Y%m%dT%H%M%SZ")}-{secrets.token_hex(3)}'


def checked_id(pack_id):
    if not PACK_ID.fullmatch(pack_id or ''):
        raise ValueError('任务包编号无效')
    return pack_id


def pack_parts(root, role, pack_id):
    if role not in drive.role_dirs(root):
        raise ValueError('角色目录不存在')
    series, folder = role.split('/', 1)
    return [storage.PACK_ROOT, series, folder, checked_id(pack_id)]


def results_parts(pack_id):
    return [*storage.RESULTS, checked_id(pack_id)]
