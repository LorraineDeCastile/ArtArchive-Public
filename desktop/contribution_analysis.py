"""Conservative image evidence checks. No network calls and no semantic adoption guesses."""
from collections import Counter
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import json
from PIL import Image, ImageChops, ImageOps
from desktop import contribution_sources as sources
from desktop.psd_preview import composite

VERSION=1
LIMIT='本地核对仅证明同画布对应区域的像素保留。变形、重绘、结构含义和作者身份需要额外证据；未核实内容不计入已采用贡献。'

def digest(data):return sha256(data).hexdigest()

def picture(locator):
    data=sources.read_picture(locator)
    with Image.open(BytesIO(data)) as src:
        if src.width*src.height>50_000_000:raise ValueError('图像超过本地核对像素上限')
        src=composite(src)
        image=ImageOps.exif_transpose(src).convert('RGBA')
        profile=digest(src.info.get('icc_profile',b''))
    return dict(data=data,hash=digest(data),image=image,profile=profile,locator=locator)

def pixels(image):return digest(image.tobytes())

def changes(before,after):
    if before.size!=after.size:return None
    diff=ImageChops.difference(before,after)
    channels=diff.split()
    mask=channels[0]
    for channel in channels[1:]:mask=ImageChops.lighter(mask,channel)
    box=mask.getbbox()
    if box is None:return None
    ratio=(box[2]-box[0])*(box[3]-box[1])/(before.width*before.height)
    # Padding is for viewing only. Measurement always uses the unpadded exact coordinates.
    return dict(box=list(box),local=ratio<=.6,area_fraction=ratio)

def retain(before,after,current):
    diff=changes(before['image'],after['image'])
    if not diff:return dict(status='unverified',reason='图像没有可核对的同画布变化')
    box=tuple(diff['box'])
    if after['image'].size!=current['image'].size:
        return dict(status='unverified',reason='当前作品与历史图像画布不同，需视觉定位',**diff)
    if after['profile']!=current['profile']:
        return dict(status='unverified',reason='历史图像与当前作品色彩配置不同，需色彩转换后核对',**diff)
    if not diff['local']:
        return dict(status='unverified',reason='变化覆盖整体画面，无法自动确认具体设计贡献',**diff)
    if pixels(after['image'].crop(box))!=pixels(current['image'].crop(box)):
        return dict(status='unverified',reason='历史变化区域与当前作品像素不同，语义保留待核实',**diff)
    return dict(status='pixel-confirmed',reason='同画布变化区域在当前作品中逐像素一致',current_box=diff['box'],**diff)

def source_info(message):
    return dict(session=message['session'],source_name=Path(message['source']).name,line=message['line'],
                line_sha256=message['line_sha256'],time=message['time'])

def choose(locators,errors):
    for locator in locators:
        try:return picture(locator)
        except (OSError,ValueError,IndexError,KeyError,Image.DecompressionBombError) as error:
            errors.add(str(error))
    return None

def analyze(messages,current,stop=lambda:False):
    rows=[];images={};excluded=Counter();previous_by_session={}
    for i,message in enumerate(messages):
        if stop():raise InterruptedError('已停止创作贡献分析')
        if message['speaker']!='user':continue
        previous=previous_by_session.get(message['session'])
        errors=set()
        intervention=choose(message['pictures'],errors) if message['pictures'] else None
        result=None
        for next_message in messages[i+1:]:
            if next_message['speaker']=='user' or next_message.get('session')!=message['session']:break
            result=choose(next_message['pictures'],errors)
            if result:break
        own=bool(message['personal'] and intervention)
        # A personally supplied intervention is distinct from a generated execution image.
        before=previous
        after=intervention if own else result
        checked=dict(status='unverified',reason='缺少可核对的前后图或当前作品')
        if before and after and current:
            checked=retain(before,after,current)
        if before and after and before['hash']==after['hash']:
            excluded['完全相同的前后图']+=1
            previous_by_session[message['session']]=result or intervention or previous
            continue
        evidence=[]
        if own:evidence.append(('intervention',intervention))
        if checked['status']=='pixel-confirmed':
            evidence.extend([('before',before),('after',after)])
        # Unverified AI images are neither copied nor claimed as implemented changes.
        refs={}
        for purpose,item in evidence:
            if item:
                refs[purpose]=item['hash'];images[item['hash']]=item
        row=dict(id=message['id'],instruction=message['text'],kind='本人上传 · 自述手改或标注' if own else message.get('kind') or '本人设计指导',
                 attribution='依据原会话发言，绘制身份尚无独立证明' if own else '本人原始修改意见',
                 execution='AI 执行候选' if result else '未找到执行结果',check=checked,
                 images=refs,origins=[source_info(message)],missing=sorted(errors),
                 original_time=message['time'])
        # Merge identical instructions and evidence across windows. Preserve every original citation.
        signature=digest(json.dumps([row['instruction'],row['images']],ensure_ascii=False,sort_keys=True).encode())
        row['merge_key']=signature
        prior=next((r for r in rows if r['merge_key']==signature),None)
        if prior:
            prior['origins'].extend(o for o in row['origins'] if o not in prior['origins'])
            if row['check']['status']=='pixel-confirmed':prior['check']=row['check']
        else:rows.append(row)
        previous_by_session[message['session']]=result or intervention or previous
    return rows,images,dict(excluded)

def comparison(before,after,box=None):
    """A viewing derivative only. Native originals and measurement coordinates stay separate."""
    panels=[]
    for title,item in [('修改前',before),('修改后',after)]:
        image=item['image']
        if box:
            pad=max(8,round(max(box[2]-box[0],box[3]-box[1])*.08))
            crop=(max(0,box[0]-pad),max(0,box[1]-pad),min(image.width,box[2]+pad),min(image.height,box[3]+pad))
            image=image.crop(crop)
        image=image.copy();image.thumbnail((1100,1100));panels.append(image)
    target=Image.new('RGBA',(sum(p.width for p in panels)+12,max(p.height for p in panels)),(35,35,35,255))
    x=0
    for image in panels:target.alpha_composite(image,(x,0));x+=image.width+12
    output=BytesIO();target.save(output,format='PNG')
    return output.getvalue()
