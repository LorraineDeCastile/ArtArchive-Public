"""Small on-demand thumbnails for the art bible.

Only ordinary pictures are opened, one at a time, when a card actually needs them. A PSD is never read:
its exported picture with the same name stands in for it, and without one the card shows a placeholder.
Thumbnails are regenerable JPEG files in the application's cache folder (which the launcher places on the
non-system runtime disk) and count towards the cache limit like every other cached item.
"""
from hashlib import sha256
from pathlib import Path

from PIL import Image, ImageOps

from desktop import drive

RASTER = ('.png', '.jpg', '.jpeg', '.webp')
LAYERED = ('.psd', '.psb')
MAX_SOURCE = 120 * 1024 ** 2
MAX_PIXELS = 50_000_000
PREFIX = 'style-thumb-'


def source(root, relative):
    """The picture to read for an archive path, or None. Never returns a layered source file."""
    parts = relative.split('/')
    path = drive.resolve(root, parts, reading=True)
    if path.suffix.lower() in LAYERED:
        for ext in RASTER:
            twin = path.with_suffix(ext)
            if twin.is_file() and not drive.linked(twin):
                return twin
        return None
    return path if path.suffix.lower() in RASTER and path.is_file() else None


def thumbnail(root, relative, edge, cache):
    """A PIL image no larger than edge x edge, from the cache when the source is unchanged."""
    path = source(root, relative)
    if path is None:
        return None
    info = path.stat()
    if info.st_size > MAX_SOURCE:
        return None
    key = sha256(f'{relative}|{info.st_size}|{info.st_mtime_ns}|{edge}'.encode()).hexdigest()[:40]
    cached = Path(cache) / f'{PREFIX}{key}.jpg'
    if cached.is_file():
        try:
            with Image.open(cached) as image:
                image.load()
                return image.copy()
        except (OSError, ValueError):
            cached.unlink(missing_ok=True)
    with Image.open(path) as image:
        if image.width * image.height > MAX_PIXELS:
            return None
        image.draft('RGB', (edge * 2, edge * 2))
        small = ImageOps.exif_transpose(image).convert('RGB')
        small.thumbnail((edge, edge), Image.Resampling.LANCZOS)
    try:
        Path(cache).mkdir(parents=True, exist_ok=True)
        tmp = cached.with_suffix('.tmp')
        small.save(tmp, 'JPEG', quality=86)
        tmp.replace(cached)
    except OSError:
        pass  # a full or read-only cache never blocks the page
    return small


def full(root, relative, edge=2400):
    """A screen-sized picture for the viewer, read only when the owner opens one."""
    path = source(root, relative)
    if path is None or path.stat().st_size > MAX_SOURCE:
        return None
    with Image.open(path) as image:
        if image.width * image.height > MAX_PIXELS:
            return None
        picture = ImageOps.exif_transpose(image).convert('RGB')
        picture.thumbnail((edge, edge), Image.Resampling.LANCZOS)
        return picture
