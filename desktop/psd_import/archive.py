"""Plan and commit verified Google Drive PSDs to a mounted ArtArchive library."""
import argparse
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import tempfile
import unicodedata
from hashlib import file_digest
from desktop import drive

def digest(path):
    with path.open('rb') as stream:
        return file_digest(stream,'sha256').hexdigest()

SERIES = '水浒传108将'
LIBRARY = '2e3bf3b1-1d74-476c-9e26-3f2552f325b1'

def mounted():
    root=drive.locate()
    if root is None:raise ValueError('请挂载已有的 ArtArchive 档案库')
    return root

def series_dir():
    return mounted()/drive.ROLES/SERIES

def write_json(path, data):
    temp = path.with_suffix('.writing')
    temp.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
    os.replace(temp,path)

def namekey(s):
    s = unicodedata.normalize('NFKC',s)
    s = re.sub(r'^\s*\d+[\s_.－—-]*','',s).strip()
    buffer = ctypes.create_unicode_buffer(4*len(s)+4)
    if s and ctypes.windll.kernel32.LCMapStringEx('zh-CN',0x02000000,s,len(s),buffer,len(buffer),None,None,0):
        s = buffer.value
    return re.sub(r'[\s_.－—-]+','',s).casefold()

def safe(s):
    return bool(s and len(s)<200 and s not in ('.','..') and not re.search(r'[<>:"/\\|?*\x00-\x1f]',s) and s[-1] not in ' .' and not Path(s).is_reserved())

def verify_directory(p):
    if not p.is_dir() or p.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError('目录不存在或是重解析点')

def same_local(r):
    folder=series_dir()/(r.get('matched_folder') or r['folder'])
    if not folder.is_dir(): return None
    verify_directory(folder)
    for root,dirs,entries in os.walk(folder):
        for d in dirs: verify_directory(Path(root)/d)
        for name in entries:
            p=Path(root)/name
            if name.lower().endswith('.psd') and not drive.linked(p) and p.stat().st_size==r['size'] and digest(p)==r['sha256']:
                return p
    return None

def plan(rows):
    if (drive.place(mounted(),drive.SOFTWARE)/drive.COMPONENTS/'library.id').read_text(encoding='ascii').strip()!=LIBRARY:
        raise ValueError('档案库标识不符')
    parent=series_dir()
    verify_directory(parent)
    dirs=[p for p in parent.iterdir() if p.is_dir()]
    numbers=defaultdict(set)
    names=defaultdict(set)
    for r in rows:
        numbers[r['number']].add(namekey(r['name']))
        names[namekey(r['name'])].add(r['number'])
    result=[]
    for r in rows:
        r=r.copy()
        key=namekey(r['name'])
        number=r['number']
        matched=[p for p in dirs if namekey(p.name)==key]
        conflict=[p for p in dirs if re.match(r'^'+re.escape(number)+r'[ _.-]',p.name) and namekey(p.name)!=key]
        reason=''
        if (not re.fullmatch(r'[a-zA-Z0-9_-]+',r['id']) or not number.isascii() or not number.isdigit() or len(number)<3 or not key or
                not all(map(safe,[r['file'],r['name'],r['folder']])) or r['folder']!=number+'_'+r['name'] or
                (r.get('sha256') and not re.fullmatch('[0-9a-f]{64}',r['sha256']))):
            reason='编号、路径或哈希无效'
        elif r.get('existing') and (not safe(r['existing']) or namekey(r['existing'])!=key):
            reason='旧目录与角色不符'
        elif len(matched)>1 or conflict or len(numbers[number])!=1 or len(names[key])!=1:
            reason='编号或姓名匹配冲突'
        r['matched_folder']=matched[0].name if len(matched)==1 else None
        r['review']=reason
        result.append(r)
    return result

def commit(r, stage):
    if r['review']: return dict(status='待确认',reason=r['review'])
    parent=series_dir()
    target=parent/r['folder']
    original=parent/r['matched_folder'] if r['matched_folder'] else None
    source=stage/(r['sha256']+'.psd')
    if not source.is_file() and not same_local(r): return dict(status='待下载')
    if source.is_file() and (source.stat().st_size!=r['size'] or digest(source)!=r['sha256']):
        return dict(status='失败',reason='暂存哈希不符')
    if original and original!=target and original.exists():
        verify_directory(original)
        if target.exists(): return dict(status='待确认',reason='目标与旧目录同时存在')
        target=original
    if not same_local(r):
        existing=drive.existing_file(mounted(),r['size'],r['sha256'])
        if existing:
            item=mounted()/existing
            if item.is_relative_to(target):return dict(status='重复',path=str(item))
            return dict(status='待确认',reason='其他档案目录已有相同内容，已跳过重复写入')
    target.mkdir(exist_ok=True)
    verify_directory(target)
    folders=[]
    files=[]
    for root, dirs, entries in os.walk(target):
        path=Path(root)
        for d in dirs: verify_directory(path/d)
        if path!=target and (re.search(r'psd',path.name,re.I) or path.name in ('源文件','源档','源檔','原稿')): folders.append(path)
        files.extend(path/f for f in entries if f.lower().endswith('.psd'))
    for item in files:
        if not drive.linked(item) and item.stat().st_size==r['size'] and digest(item)==r['sha256']:
            return dict(status='已存在' if item.name==r['file'] else '重复',path=str(item))
    if len(folders)>1: return dict(status='待确认',reason='多个 PSD 子目录')
    enclosing={p.parent for p in files}
    folder=folders[0] if folders else next(iter(enclosing)) if len(enclosing)==1 else target
    out=folder/r['file']
    if out.exists(): out=out.with_name(out.stem+'__'+r['sha256'][:12]+out.suffix)
    if out.exists(): return dict(status='待确认',reason='同名版本目标已占用')
    fd,tmp=tempfile.mkstemp(dir=folder,prefix='.aa-import-',suffix='.part')
    tmp=Path(tmp)
    try:
        with os.fdopen(fd,'wb') as stream,source.open('rb') as src:
            shutil.copyfileobj(src,stream,1024*1024)
            stream.flush()
            os.fsync(stream.fileno())
        if digest(tmp)!=r['sha256']: raise ValueError('P盘写入校验失败')
        tmp.rename(out)
        if out.stat().st_size!=r['size'] or digest(out)!=r['sha256']: raise ValueError('P盘回读校验失败')
        return dict(status='成功归档',path=str(out))
    finally:
        tmp.unlink(missing_ok=True)

