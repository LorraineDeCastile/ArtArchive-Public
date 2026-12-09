"""Decode the rendered RGB composite in PSDs with extra Photoshop channels."""
import struct
from PIL import Image


def read_exact(stream, count):
    data = stream.read(count)
    if len(data) != count:
        raise ValueError('PSD 合成图数据不完整')
    return data


def composite(image):
    if image.format != 'PSD' or image.mode not in ('RGB', 'RGBA'):
        return image
    stream = image.fp
    original_pos = stream.tell()
    try:
        stream.seek(12)
        channels, height, width, depth, mode = struct.unpack('>HIIHH', read_exact(stream, 14))
        if channels <= 3 or depth != 8 or mode != 3:
            return image
        if channels > 56 or width * height > 50_000_000:
            raise ValueError('PSD 超出预览上限')
        # Skip color resources and layer pixels without loading the source into memory.
        for _ in range(2):
            length = int.from_bytes(read_exact(stream, 4), 'big')
            stream.seek(length, 1)
        layers_length = int.from_bytes(read_exact(stream, 4), 'big')
        layers_end = stream.tell() + layers_length
        has_alpha = False
        if layers_length >= 6 and int.from_bytes(read_exact(stream, 4), 'big') >= 2:
            has_alpha = int.from_bytes(read_exact(stream, 2), 'big', signed=True) < 0
        stream.seek(layers_end)
        compression = int.from_bytes(read_exact(stream, 2), 'big')
        bands = []
        output_mode = 'RGBA' if has_alpha else 'RGB'
        if compression == 1:
            # The row-length table includes EVERY saved channel, including spot colors
            # and selections. Plane data starts only after the complete table.
            table = read_exact(stream, 2 * height * channels)
        elif compression != 0:
            raise ValueError('此多通道 PSD 的压缩格式暂不支持')
        for index in range(len(output_mode)):
            if compression == 1:
                start = index * height * 2
                rows = struct.iter_unpack('>H', table[start:start + height * 2])
                count = sum(length for length, in rows)
                if count > height * (2 * width + 2):
                    raise ValueError('PSD 合成图行长度异常')
                data = read_exact(stream, count)
                band = Image.frombytes('L', image.size, data, 'packbits', 'L')
            else:
                band = Image.frombytes('L', image.size, read_exact(stream, width * height))
            bands.append(band)
        return Image.merge(output_mode, bands)
    finally:
        stream.seek(original_pos)
