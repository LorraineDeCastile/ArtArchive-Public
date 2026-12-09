"""Local-only inspection of explicitly chosen files and Codex directories."""
import base64
from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import stat
from desktop.psd_preview import composite
from PIL import Image, ImageOps
from app.core import clean_name, extract_codex, hash_file, match_character

MAX_FILE = 128 * 1024**2


def linked(path):
    attrs = path.lstat()
    return stat.S_ISLNK(attrs.st_mode) or bool(getattr(attrs, 'st_file_attributes', 0) & 1024)


def inspect_file(path, characters, relative=''):
    name = clean_name(path.name)
    before = path.stat()
    if before.st_size > MAX_FILE or linked(path):
        raise ValueError('文件太大或是链接，已跳过')
    with path.open('rb') as source:
        data = source.read(MAX_FILE+1)
    after = path.stat()
    if (after.st_size,after.st_mtime_ns) != (before.st_size,before.st_mtime_ns) or len(data)!=before.st_size:
        raise ValueError('文件正在变化，请稍后重试')
    stream = BytesIO(data)
    digest, _, size = hash_file(stream, MAX_FILE)
    if not size:
        raise ValueError('空文件')
    ext = path.suffix.lower()
    kind, source = '未分类','手动上传'
    text = name+' '+relative
    report = {}
    if ext == '.jsonl':
        rows, report = extract_codex(stream)
        if report['session_id'] or rows:
            kind, source = '原始会话','Codex'
            # A multi-turn source can discuss many characters. Classify its individual records.
    elif ext in ('.psb','.psd'):
        kind, source = '源文件','Photoshop'
    else:
        for word, candidate in [('参考','参考素材'),('精修','人工精修'),('迭代','AI迭代'),('完稿','最终成品'),('版权','版权存证')]:
            if word in text:
                kind = candidate
                break
    character = None if ext=='.jsonl' else match_character(text,characters)[0]
    fields = dict(character_id=character or '',kind=kind,source=source,device='Windows 桌面客户端',
                  relative_path=relative,original_time=datetime.fromtimestamp(before.st_mtime,timezone.utc).isoformat(),
                  parse_codex='true' if source=='Codex' else 'false')
    return data, digest, fields, report


def thumbnail(data):
    with Image.open(BytesIO(data)) as img:
        if img.width * img.height > 50_000_000:
            raise ValueError('图片超过本机预览像素限制')
        img=composite(img)
        img.thumbnail((560,400))
        preview = ImageOps.exif_transpose(img).convert('RGBA')
        target = BytesIO()
        preview.save(target, format='PNG')
        return base64.b64encode(target.getvalue()).decode('ascii')


def scan(root, cloud, characters):
    folder = Path(root).absolute()
    if folder == Path(folder.anchor) or any(linked(p) for p in (folder,*folder.parents)):
        raise ValueError('请选择具体的本地 Codex 目录，不能使用链接')
    owner = cloud.session['owner']
    key = 'scan-'+sha256((owner+os.path.normcase(str(folder))).encode()).hexdigest()
    ledger = cloud.store.get(key,{})
    added = skipped = invalid = 0
    for parent, dirs, names in os.walk(folder, followlinks=False):
        parent = Path(parent)
        dirs[:] = [d for d in dirs if not linked(parent/d)]
        for name in sorted(names):
            file = parent/name
            if not (name.lower().startswith('rollout-') and name.lower().endswith('.jsonl')) or linked(file):
                continue
            rel = file.relative_to(folder).as_posix()
            info = file.stat()
            stamp = [info.st_size,info.st_mtime_ns]
            if ledger.get(rel)==stamp:
                skipped += 1
                continue
            if info.st_size>MAX_FILE:
                invalid += 1
                continue
            data, digest, fields, report = inspect_file(file,characters,rel)
            if not report.get('session_id'):
                invalid += 1
                continue
            cloud.upload(name,data,fields,digest)
            ledger[rel] = stamp
            cloud.store.set(key,ledger)
            added += 1
    return f'已归档 {added} 个版本，未变化 {skipped} 个，未识别或过大 {invalid} 个'


def timeline(snapshot):
    assets = {a['id']:a for a in snapshot.get('assets',[])}
    rows = [(e.get('original_time') or e.get('created_at',''),e['event_type'],e.get('original_name',''))
            for e in snapshot.get('events',[])]
    seen = set()
    for r in snapshot.get('records',[]):
        asset = assets.get(r['asset_id'],{})
        key = (r.get('session_key'),r.get('record_key'),asset.get('character_id'))
        if all(key[:2]) and key in seen:
            continue
        seen.add(key)
        rows.append((r.get('source_time') or '',r['role'],r['body']))
    return sorted(rows,reverse=True)

