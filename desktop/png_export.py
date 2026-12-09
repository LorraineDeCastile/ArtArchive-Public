"""Incremental full-canvas exports inside the existing pCloud role library."""
from collections import Counter, defaultdict
from contextlib import contextmanager
from hashlib import file_digest, sha256
import json
import msvcrt
import os
from pathlib import Path
import tempfile
from uuid import uuid4
from PIL import Image, PngImagePlugin
from desktop import drive
from desktop.local import linked
from desktop.merged_png import merged

META='.artarchive-png'
TAG='ArtArchive.Source'
SOURCES={'.psd','.psb'}


def digest(path):
    with path.open('rb') as stream:
        return file_digest(stream,'sha256').hexdigest()


def stamp(path):
    stat=path.stat()
    return stat.st_size,stat.st_mtime_ns


def read_receipt(folder,output_hash):
    path=folder/(output_hash+'.json')
    if not path.is_file() or linked(path):return {}
    try:return json.loads(path.read_text(encoding='utf8'))
    except (OSError,ValueError):return {}


@contextmanager
def export_lock(meta,name):
    lock=meta/(sha256(name.casefold().encode()).hexdigest()+'.lock')
    if lock.exists() and linked(lock):raise ValueError('导出锁路径不安全')
    with lock.open('a+b') as f:
        f.seek(0)
        msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
        try:yield
        finally:
            f.seek(0);msvcrt.locking(f.fileno(),msvcrt.LK_UNLCK,1)


def export_one(root,source,target,cache):
    source=drive.resolve(root,source.relative_to(root).parts,reading=True)
    target=drive.resolve(root,target.relative_to(root).parts)
    if target.relative_to(root).parts[0]!=drive.ROLES:raise ValueError('目标尚未关联到角色档案')
    meta=drive.resolve(root,(*target.parent.relative_to(root).parts,META))
    identity=source.relative_to(root).as_posix()
    state=stamp(source)
    target_state=stamp(target) if target.exists() else None
    if target_state and cache.get(identity)==(state,target_state,str(target)):
        return '无需更新'
    old_hash=''
    if target_state:
        with Image.open(target) as im:
            if im.format!='PNG':raise ValueError('同名文件并非可读 PNG，已保留')
            generated=im.info.get(TAG)
        if generated and generated!=identity:raise ValueError('同名 PNG 来自另一份源稿，已保留')
        if generated!=identity:
            cache[identity]=(state,target_state,str(target))
            return '关联已有PNG'
        old_hash=digest(target)
        receipt=read_receipt(meta,old_hash)
        if receipt.get('source')!=identity or receipt.get('output_sha256')!=old_hash:
            return '保留人工版本'
    meta.mkdir(exist_ok=True)
    with export_lock(meta,target.name):
        if (stamp(target) if target.exists() else None)!=target_state:
            raise ValueError('目标已变化，将重新检查')
        with source.open('rb') as stream:
            source_hash=file_digest(stream,'sha256').hexdigest()
            if old_hash and receipt.get('source_sha256')==source_hash:
                cache[identity]=(state,target_state,str(target))
                return '无需更新'
            img,icc=merged(stream)
        fd,name=tempfile.mkstemp(dir=meta,prefix='export-',suffix='.tmp')
        os.close(fd)
        tmp=Path(name)
        try:
            tag=PngImagePlugin.PngInfo()
            tag.add_itxt(TAG,identity)
            img.save(tmp,format='PNG',compress_level=6,icc_profile=icc,pnginfo=tag)
            with Image.open(tmp) as result:
                if (result.size!=img.size or result.mode!=img.mode or result.info.get('icc_profile')!=icc
                        or result.tobytes()!=img.tobytes()):raise IOError('全尺寸图像回读不一致')
            if stamp(source)!=state:raise ValueError('源稿正在变化，将重新检查')
            output_hash=digest(tmp)
            proof=dict(source=identity,source_sha256=source_hash,output_sha256=output_hash,
                       width=img.width,height=img.height,mode=img.mode)
            proof_file=meta/(output_hash+'.json')
            if proof_file.exists() and linked(proof_file):raise ValueError('导出凭据路径不安全')
            with tempfile.NamedTemporaryFile(dir=meta,delete=False,suffix='.tmp') as handle:
                proof_tmp=Path(handle.name)
                handle.write(json.dumps(proof,ensure_ascii=False).encode())
            try:os.replace(proof_tmp,proof_file)
            finally:proof_tmp.unlink(missing_ok=True)
            previous=None
            if old_hash:
                if digest(target)!=old_hash:raise ValueError('发现人工修改，已保留现有 PNG')
                history=drive.resolve(root,(*meta.relative_to(root).parts,'历史版本'))
                history.mkdir(exist_ok=True)
                previous=history/(old_hash+'-'+uuid4().hex[:10]+'.png')
                target.rename(previous)
            try:
                if previous and digest(previous)!=old_hash:raise ValueError('原有 PNG 已变化')
                tmp.rename(target)  # Windows rename refuses an existing target.
            except Exception:
                if previous and not target.exists():previous.rename(target)
                raise
            if digest(target)!=output_hash:raise IOError('挂载盘 PNG 写入后校验失败')
            cache[identity]=(state,stamp(target),str(target))
            return '已更新' if previous else '已生成'
        finally:tmp.unlink(missing_ok=True)


def batch(root,rows,cache,stop,notify,assets=()):
    by_role=defaultdict(list)
    sources=[]
    mappings={a.path:(a.project,a.role) for a in assets if a.role and a.path}
    folders={}
    for row in rows:
        path=Path(row['rel']);parts=path.parts
        if len(parts)>=4 and parts[0]==drive.ROLES:
            from desktop.library import role_folder
            role=(parts[1],role_folder(parts[2])[0])
            folders.setdefault(role,set()).add(parts[:3])
        else:role=mappings.get(row['rel'])
        ext=path.suffix.lower()
        if role and ext in SOURCES|{'.png'}:
            by_role[role,path.stem.casefold()].append(root/path)
        if ext in SOURCES:sources.append((role,root/path))
    summary=Counter();errors=[]
    for index,(role,source) in enumerate(sources,1):
        if stop.is_set():break
        try:
            if not role:raise ValueError('尚无明确角色，保留源稿并等待归属')
            siblings=by_role[role,source.stem.casefold()]
            adjacent=source.with_suffix('.png')
            role_pngs=[p for p in siblings if p.suffix.lower()=='.png' and p.relative_to(root).parts[0]==drive.ROLES]
            target=adjacent
            if source.relative_to(root).parts[0]!=drive.ROLES:
                candidates=folders.get(role,set())
                if len(candidates)!=1:raise ValueError('未找到唯一角色目录')
                target=root.joinpath(*next(iter(candidates)),adjacent.name)
            if not target.exists() and role_pngs:
                if len(role_pngs)!=1:raise ValueError('同名 PNG 有多个，待确认关联')
                target=role_pngs[0]
            if not target.exists() and sum(p.with_suffix('.png')==adjacent for p in siblings if p.suffix.lower() in SOURCES)>1:
                raise ValueError('同目录存在同名 PSD 和 PSB，待确认来源')
            result=export_one(root,source,target,cache)
            summary[result]+=1
        except (OSError,ValueError,RuntimeError,Image.DecompressionBombError) as exc:
            errors.append((source.relative_to(root).as_posix(),str(exc)))
            summary['失败']+=1
        notify(index,len(sources),dict(summary),errors[-1:] if errors else [])
    return dict(summary),errors
