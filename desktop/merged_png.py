"""Read the full merged image, never the PSD thumbnail or a single layer."""
import os
import struct
from PIL import Image, ImageMath
from desktop.psd_preview import read_exact


def merged(stream):
    stream.seek(0)
    signature,version,channels,height,width,depth,mode=struct.unpack('>4sH6xHIIHH',read_exact(stream,26))
    if signature!=b'8BPS' or version not in (1,2):
        raise ValueError('PSD/PSB 文件头无效')
    if mode!=3 or depth!=8:
        raise ValueError(f'无法无损导出该颜色模式或位深（模式 {mode}，{depth} 位）')
    if not 3<=channels<=56 or not width or not height or width*height>60_000_000:
        raise ValueError('画布或通道数超出安全导出范围')
    def number(size):
        return int.from_bytes(read_exact(stream,size),'big')
    stream.seek(number(4),1)
    resource_size=number(4)
    end=stream.tell()+resource_size
    icc=None
    while stream.tell()<end:
        if read_exact(stream,4)!=b'8BIM':
            raise ValueError('PSD 图像资源结构异常')
        ident=number(2)
        name_size=number(1)
        stream.seek(name_size+(name_size+1)%2,1)
        length=number(4)
        after=stream.tell()+length+length%2
        if after>end:
            raise ValueError('PSD 图像资源不完整')
        if ident==1039:
            if length>16*1024**2:raise ValueError('ICC 配置过大')
            icc=read_exact(stream,length)
        if ident==1057 and (length<5 or not read_exact(stream,5)[4]):
            raise ValueError('文件未保存完整合成图，请在 Photoshop 启用最大兼容性后保存')
        stream.seek(after)
    counts_width=4 if version==1 else 8
    layers_size=number(counts_width)
    end=stream.tell()+layers_size
    alpha=False
    if layers_size and number(counts_width)>=2:
        alpha=struct.unpack('>h',read_exact(stream,2))[0]<0
    if alpha and channels<4:raise ValueError('合成透明通道缺失')
    stream.seek(end)
    compression=number(2)
    if compression not in (0,1):raise ValueError(f'暂不支持合成图压缩方式 {compression}')
    lengths=[]
    if compression==1:
        count_size=2 if version==1 else 4
        for _ in range(channels):
            table=read_exact(stream,height*count_size)
            lengths.append(sum(v for v, in struct.iter_unpack('>H' if version==1 else '>I',table)))
    else:
        lengths=[width*height]*channels
    pixels_start=stream.tell()
    stream.seek(0,os.SEEK_END)
    if stream.tell()-pixels_start<sum(lengths):
        raise ValueError('全尺寸合成图像素不完整')
    stream.seek(pixels_start)
    bands=[]
    for length in lengths[:4 if alpha else 3]:
        if not 0<length<=height*(2*width+2):raise ValueError('合成通道尺寸异常')
        data=read_exact(stream,length)
        image=Image.frombytes('L',(width,height),data,'packbits','L') if compression else Image.frombytes('L',(width,height),data)
        bands.append(image)
    if alpha:
        a=bands[3]
        if a.getextrema()!=(255,255):
            # Photoshop stores the merged RGB over white. PNG uses straight alpha.
            for i,band in enumerate(bands[:3]):
                bands[i]=ImageMath.lambda_eval(lambda ops:ops['convert'](
                    255-(255-ops['c'])*255/ops['max'](ops['a'],1),'L'),c=band,a=a)
    return Image.merge('RGBA' if alpha else 'RGB',bands),icc
