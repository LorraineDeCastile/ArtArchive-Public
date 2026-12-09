"""Versioned evidence documents reuse the existing hash-verified pCloud upload API."""
from collections import Counter
from hashlib import sha256
from html import escape
from io import BytesIO
import json
import os
from pathlib import Path
import platform

from desktop.cloud import SITE, require_ok
from desktop.history import Record, IMAGE_LIMIT
from desktop.local import linked,MAX_FILE


def packed(doc):
    return json.dumps(doc,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()


def state(rec):
    if rec.drive_pending:
        return '原件已登记 · 服务器尚未确认'
    if not rec.backed:
        return '未备份'
    return '记录已备份 · 图片缺失' if any(p.missing for p in rec.pictures) else '已备份'


def document(rec,catalog):
    project,name,_=catalog.roles.get(rec.role,(rec.project_hint,'',''))
    return dict(format='artarchive-evidence/1',curation=2,decision=rec.verdict,key=rec.key,session=rec.session,source=rec.source,line=rec.line,
                original_time=rec.time,source_sha256=rec.source_hash,source_device=rec.device,speaker=rec.speaker,
                text=rec.text,role=rec.role,project=project,character=name,reason=rec.reason,tag=rec.tag,
                stage=rec.stage,first_publication=rec.link,warning=rec.warning,other_sources=rec.origins,
                pictures=[dict(name=p.name or '图片引用',sha256=p.digest,missing=p.missing) for p in rec.pictures])


def backup(records,storage,catalog,progress=lambda n,total:None):
    storage.check()
    stats=Counter(); sent={}
    for i,rec in enumerate(records,1):
        progress(i,len(records))
        if rec.verdict!='有效':
            stats['待确认或已忽略']+=1
            continue
        if rec.drive_pending:
            stats['云端待确认跳过']+=1
            continue
        if rec.backed:
            stats['已备份跳过']+=1
            continue
        try:
            if not rec.source_hash:
                raise ValueError('缺少稳定来源哈希，请重新扫描')
            kind={'AI生成':'AI迭代','人工标注':'人工标注','人工修改':'人工精修','最终成品':'最终成品'}.get(rec.stage,'未分类')
            cloud_role='' if rec.role.startswith(('roster:','catalog:')) else rec.role
            if hasattr(storage,'select_role'):
                storage.select_role(catalog.roles.get(rec.role,('','',())))
            for pic in rec.pictures:
                if pic.missing:
                    continue
                seen_key=(pic.digest,rec.role)
                if seen_key in sent:
                    stats['重复图片']+=1
                    continue
                raw=pic.read()
                if sha256(raw).hexdigest()!=pic.digest:
                    raise ValueError('图片内容已改变')
                duplicate=storage.put(pic.name,raw,kind,cloud_role)
                sent[seen_key]=True
                stats['重复图片' if duplicate else '新图片']+=1
            data=packed(document(rec,catalog))
            storage.put('ArtArchiveV3-'+sha256(data).hexdigest()+'.json',data,'原始会话',cloud_role)
            rec.drive_pending=getattr(storage,'pending',False)
            rec.backed=not rec.drive_pending
            stats['Drive 已写入 · 云端待确认' if rec.drive_pending else '已备份记录']+=1
            stats['缺失图片']+=sum(bool(p.missing) for p in rec.pictures)
        except Exception as exc:
            stats['失败']+=1
            stats['未处理']+=len(records)-i
            return stats,str(exc) if isinstance(exc,ValueError) else '云端未确认本条写入，剩余记录未备份。'
    return stats,''


class ArchiveStorage:
    def __init__(self,cloud):
        self.cloud=cloud
        self.pending=False
        self.folders=set()
        self.role_dir=''
        self.existing_images={}
        self.mount=None

    def check(self):
        from desktop import drive
        root=drive.locate()
        if root:
            self.folders=set(drive.role_dirs(root))
            self.cloud.access()
            self.mount=root
            for a in self.cloud.store.get('snapshot',{}).get('assets',[]):
                if a.get('sha256') and a.get('cloud_path','').startswith('/'+drive.ROOT+'/'):
                    self.existing_images.setdefault(a['sha256'],[]).append(a)
            self.pending=True
            return
        r=self.cloud.http.get(SITE+'/api/status',headers=self.cloud.headers(True),timeout=100)
        if not require_ok(r).json().get('pcloud_scope_verified'):
            raise ValueError('pCloud 专用目录尚未授权，本批资料仍未备份。')

    def select_role(self,role):
        project,name,_=role
        path=project+'/'+name
        from desktop.library import role_folder
        matches=[f for f in self.folders if f.split('/')[0]==project and role_folder(f.split('/')[-1])[0]==name]
        self.role_dir=path if path in self.folders else matches[0] if len(matches)==1 else ''

    def put(self,name,data,kind,role):
        from desktop import drive,library
        from hashlib import file_digest
        digest=sha256(data).hexdigest()
        if self.mount and Path(name).suffix.lower() in library.PREVIEW:
            for a in self.existing_images.get(digest,[]):
                rel=a['cloud_path'][len(drive.ROOT)+2:]
                if a.get('bytes')!=len(data):continue
                if self.role_dir and not rel.startswith(drive.ROLES+'/'+self.role_dir+'/'):continue
                try:
                    original=library.safe_file(self.mount,rel)
                    with original.open('rb') as f:
                        if original.stat().st_size==len(data) and file_digest(f,'sha256').hexdigest()==digest:return True
                except (OSError,ValueError):continue
        fields={'kind':kind,'source':'Codex','device':platform.node()[:120],'character_id':role,
                'parse_codex':'true' if name.lower().endswith('.jsonl') else 'false'}
        if self.role_dir:fields['drive_role']=self.role_dir
        return self.cloud.upload(name,data,fields,digest)['duplicate']


def backup_sources(batch,digests,storage):
    storage.check()
    counts=Counter()
    for digest in dict.fromkeys(digests):
        if digest in batch.drive_sources:
            counts['原件云端待确认']+=1
            continue
        if digest in batch.uploaded_sources:
            counts['已备份跳过']+=1
            continue
        path=batch.sources.get(digest)
        if not path or any(linked(p) for p in (path,*path.parents)):
            counts['路径不可用']+=1
            continue
        if path.stat().st_size>MAX_FILE:
            counts['超过上传上限']+=1
            continue
        with path.open('rb') as source:data=source.read(MAX_FILE+1)
        if len(data)>MAX_FILE or sha256(data).hexdigest()!=digest:
            counts['已变化须重扫']+=1
            continue
        storage.put(path.name,data,'原始会话','')
        if getattr(storage,'pending',False):
            batch.drive_sources.add(digest)
            counts['原件云端待确认']+=1
        else:
            batch.uploaded_sources.add(digest)
            counts['已确认原件']+=1
    return counts


class RemotePicture:
    def __init__(self,info,assets,cloud):
        self.digest=info['sha256'];self.name=info['name'];self.missing=info['missing']
        self.asset=assets.get(self.digest);self.cloud=cloud
        if not self.asset and not self.missing:
            self.missing='找不到已登记图片'

    def read(self):
        if self.missing:
            raise ValueError(self.missing)
        return self.cloud.file_bytes(self.asset,IMAGE_LIMIT)


def restore(snapshot,cloud,curated_only=False):
    from desktop.history import Catalog
    catalog=Catalog(snapshot)
    assets=snapshot.get('assets',[])
    from app import backup_state
    receipts=backup_state.latest(snapshot.get('events',[]))
    indexed={a['sha256']:a for a in assets if a.get('sha256')}
    found={}
    for a in sorted(assets,key=lambda x:x.get('created_at','')):
        if a['original_name']!='ArtArchiveV3-'+str(a.get('sha256'))+'.json':
            continue
        d=json.loads(cloud.file_bytes(a,2*1024**2))
        if d.get('format')!='artarchive-evidence/1':
            continue
        rec=Record(d['key'],d['session'],d['source'],d['line'],d['original_time'],d['speaker'],d['text'],
                   d['role'],d['reason'],d['tag'],d['source_device'],
                   [RemotePicture(p,indexed,cloud) for p in d['pictures']],d['source_sha256'],d['stage'],
                   d['first_publication'],True,d['warning'],d.get('other_sources',[]),d.get('project',''))
        if curated_only:
            if d.get('curation')!=2:
                from desktop import curation
                verdict,role,reason=curation.decide(catalog,rec.speaker,curation.request_text(rec.text),[],None,'',False)
                if verdict!='有效':continue
                rec.role,rec.reason=role,reason
            elif d.get('decision')!='有效':continue
            elif rec.role and rec.role not in catalog.roles:
                matches=[k for k,(p,n,_) in catalog.roles.items() if (p,n)==(d.get('project'),d.get('character'))]
                rec.role=matches[0] if len(matches)==1 else ''
        rec.backed=backup_state.status_for(a,receipts)==backup_state.MATCH and all(
            backup_state.status_for(pic.asset or {},receipts)==backup_state.MATCH for pic in rec.pictures if not pic.missing)
        rec.drive_pending=not rec.backed
        found[rec.key]=rec
    return list(found.values())


def report_sections(records,catalog):
    for r in records:
        project,name,_=catalog.roles.get(r.role,(r.project_hint or '未分配项目','待确认',()))
        yield f'{r.time or "时间未知"}  ·  {name}',[
            f'{project} / {r.stage} / {r.tag} / {state(r)}',
            f'来源：{r.source}，第 {r.line} 行；会话 {r.session}',
            f'来源设备：{r.device}　发言方：{r.speaker}',
            '来源文件 SHA-256：'+(r.source_hash or '未取得'),
            *[f'其他来源：{src}　SHA-256：{digest}' for src,digest in r.origins],
            r.text or '无文字',r.warning,
            *[f'图片：{p.name or "未取得"}　SHA-256：{p.digest or "未取得"}　{p.missing}' for p in r.pictures],
            '首发链接（用户登记）：'+(r.link or '未提供')]


def report_bytes(records,catalog,fmt):
    title='ArtArchive 创作过程报告'
    note='本报告汇集所选资料及其来源。缺失项按原状标记，首发链接为用户登记。报告不认定著作权。'
    sections=report_sections(sorted(records,key=lambda r:(not bool(r.time),r.time,r.session,r.line)),catalog)
    if fmt=='html':
        blocks=['<!doctype html><meta charset="utf-8"><title>'+title+'</title>',
                '<style>body{max-width:900px;margin:3em auto;font:15px/1.65 sans-serif}section{border-top:1px solid #ccc}p{white-space:pre-wrap;overflow-wrap:anywhere}</style>',
                '<h1>'+title+'</h1><p>'+note+'</p>']
        for head,lines in sections:
            blocks.append('<section><h2>'+escape(head)+'</h2>'+''.join('<p>'+escape(s)+'</p>' for s in lines if s)+'</section>')
        return ''.join(blocks).encode()
    if fmt!='pdf':
        raise ValueError('不支持的报告格式')
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont,TTFError
    from reportlab.pdfgen.canvas import Canvas
    font='ArtArchiveChinese'
    if font not in pdfmetrics.getRegisteredFontNames():
        for name in ('msyh.ttc','msjh.ttc','simsun.ttc','mingliu.ttc'):
            file=Path(os.environ['WINDIR'])/'Fonts'/name
            if not file.is_file():continue
            try:
                pdfmetrics.registerFont(TTFont(font,str(file)))
                break
            except TTFError:continue
        else:
            raise ValueError('本机缺少可嵌入的中文字体，请安装 Windows 中文补充字体或导出 HTML')
    buf=BytesIO();c=Canvas(buf,pagesize=(595,842));c.setTitle(title)
    y=792
    def line(value,size):
        nonlocal y
        if y<50:
            c.showPage();y=792
        c.setFont(font,size);c.drawString(44,y,value);y-=size+6
    def paragraph(value,size):
        for raw in value.splitlines():
            buf=[];width=0
            for ch in raw:
                w=pdfmetrics.stringWidth(ch,font,size)
                if width+w>505:
                    line(''.join(buf),size);buf=[];width=0
                width+=w;buf.append(ch)
            line(''.join(buf),size)
    paragraph(title,19);paragraph(note,10)
    for head,lines in sections:
        y-=10;paragraph(head,13)
        for s in lines:
            if s:paragraph(s,10)
    c.save()
    return buf.getvalue()
