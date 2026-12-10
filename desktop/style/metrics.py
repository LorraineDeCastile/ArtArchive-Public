"""Reference-only image measurements. They describe a picture; they never judge its style."""
from io import BytesIO
import json
import math

from PIL import Image, ImageFilter, ImageOps

from desktop import drive
from desktop.psd_preview import composite
from desktop.style import model, storage

SCHEMA = 'artarchive.style.metrics/1'
VERSION = 1
MAX_PIXELS = 50_000_000
SAMPLE_EDGE = 512


def load(path):
    with Image.open(path) as im:
        if im.width * im.height > MAX_PIXELS:
            raise ValueError('图像超过 5000 万像素上限')
        im = composite(im)
        im = ImageOps.exif_transpose(im)
        flat = Image.new('RGB', im.size, (128, 128, 128))
        rgba = im.convert('RGBA')
        flat.paste(rgba, mask=rgba.getchannel('A'))
        return flat


def measure(image):
    """Palette, value distribution, saturation, aspect and a visual-weight centre (0–1 coordinates)."""
    width, height = image.size
    small = image.copy(); small.thumbnail((SAMPLE_EDGE, SAMPLE_EDGE))
    quant = small.quantize(colors=8, method=Image.Quantize.MEDIANCUT)
    pal = quant.getpalette()[:24]
    counts = sorted(quant.getcolors(), reverse=True)
    total = sum(c for c, _ in counts)
    palette = [dict(hex='#%02x%02x%02x' % tuple(pal[i * 3:i * 3 + 3]), share=round(c / total, 4)) for c, i in counts]
    luma = small.convert('L')
    hist = luma.histogram(); n = sum(hist)
    mean = sum(i * v for i, v in enumerate(hist)) / n
    std = math.sqrt(sum(v * (i - mean) ** 2 for i, v in enumerate(hist)) / n)
    sat = small.convert('HSV').getchannel('S').histogram()
    edges = luma.filter(ImageFilter.FIND_EDGES)
    w, h = edges.size; data = edges.load(); weight = cx = cy = 0.0
    for y in range(h):
        for x in range(w):
            v = data[x, y]
            if v:
                weight += v; cx += v * x; cy += v * y
    centre = [round(cx / weight / max(w - 1, 1), 4), round(cy / weight / max(h - 1, 1), 4)] if weight else [0.5, 0.5]
    return dict(schema=SCHEMA, version=VERSION, width=width, height=height, aspect=round(width / height, 4),
                palette=palette, value_mean=round(mean / 255, 4), contrast=round(std / 255, 4),
                shadows=round(sum(hist[:64]) / n, 4), midtones=round(sum(hist[64:192]) / n, 4),
                highlights=round(sum(hist[192:]) / n, 4),
                saturation=round(sum(i * v for i, v in enumerate(sat)) / sum(sat) / 255, 4),
                visual_centre=centre)


def for_work(root, series, relative):
    """Measure one archive image, cached by content hash under the series library."""
    if relative.split('/')[0] not in model.EXEMPLAR_AREAS:
        raise ValueError('只测量角色创作档案或参考素材中的图像')
    path = drive.resolve(root, relative.split('/'), reading=True)
    digest = storage.file_hash(path)
    parts = [*model.library(root, series), 'metrics', 'works', f'{digest}-v{VERSION}.json']
    cached = storage.read_document(root, parts)
    if cached is not None:
        return json.loads(cached)
    result = dict(measure(load(path)), sha256=digest, path=relative)
    storage.write_once(root, parts, json.dumps(result, ensure_ascii=False, sort_keys=True).encode('utf-8'))
    return result
