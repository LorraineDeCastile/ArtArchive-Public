"""Read-only evidence extraction. Source bytes stay on disk at their original location."""
import base64
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
from desktop import drive
from urllib.parse import urlsplit
from PIL import Image

from app.core import original_iso
from desktop.local import linked
from desktop import curation
from desktop.roster import ROSTER

LINE_LIMIT = 24 * 1024**2
IMAGE_LIMIT = 32 * 1024**2
IMAGE_EXT = {'.jpg','.jpeg','.png','.gif','.webp','.bmp','.tif','.tiff','.psd'}
STAGES = ('待确认','AI生成','人工标注','人工修改','最终成品')
GENERIC = {'大刀','行者','急先锋','浪子','神医','小霸王','孔明','一枝花'}


def safe_root(value):
    p = Path(value).absolute()
    if p==Path(p.anchor) or any(linked(d) for d in (p,*p.parents)) or not p.is_dir():
        raise ValueError('请选择明确的目录，不能使用磁盘根目录或链接。')
    return p


def session_files(root, value):
    ids=set(re.findall(r'(?i)(?<![0-9a-f])[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}(?![0-9a-f])',value.lower()))
    if len(ids)!=1:raise ValueError('请粘贴一个包含完整 ID 的 Codex 会话链接或会话 ID。')
    ident=ids.pop();root=safe_root(root)
    matches=[]
    for folder,dirs,names in os.walk(root,followlinks=False):
        parent=Path(folder)
        dirs[:]=[n for n in dirs if not linked(parent/n)]
        matches.extend(parent/n for n in names if n.lower().startswith('rollout-')
                       and n.lower().endswith('-'+ident+'.jsonl') and not linked(parent/n))
    if not matches:raise ValueError('本机未找到该会话，可以直接选择导出的 JSONL 文件。')
    return matches

def discover(root):
    root=safe_root(root)
    result=[]
    for folder,dirs,files in os.walk(root,followlinks=False):
        parent=Path(folder)
        dirs[:]=[n for n in dirs if not linked(parent/n)]
        result.extend(p for n in files if n.lower().startswith('rollout-') and n.lower().endswith('.jsonl')
                      and not linked(p:=parent/n))
    return sorted(result,reverse=True)


def tokens(text):
    return {x.casefold() for x in re.findall(r'(?<![A-Za-z0-9])[A-Za-z]{1,12}[-_ ]?\d{1,6}(?![A-Za-z0-9])',text)}


class Catalog:
    def __init__(self,snapshot):
        projects={p['id']:p['name'] for p in snapshot.get('projects',[])}
        self.roles={}
        for c in snapshot.get('characters',[]):
            self.roles[c['id']] = (projects.get(c['project_id'],'其他项目'), c['name'],
                tuple(filter(None,[c.get('code'),*(c.get('aliases') or [])])))
        water=[p for p in projects.values() if '水浒' in p]
        self.roster=[]
        for i,(name,alias) in enumerate(ROSTER,1):
            project=water[0] if len(water)==1 else '水浒传108将'
            matches=[k for k,(p,n,_) in self.roles.items() if p==project and n==name]
            key=matches[0] if len(matches)==1 else f'roster:{i:03d}'
            extra=('浪里白跳',) if name=='张顺' else ()
            if name=='宋江':
                extra=('呼保义','宋公明')
            terms=(alias,f'SH-{i:03d}',*extra)
            old=self.roles.get(key,(project,name,()))
            self.roles[key]=(project,name,old[2]+terms)
            self.roster.append(key)
        three=[p for p in projects.values() if '三国' in p] or [p for p in projects.values() if drive.commissioned(p)]
        project=three[0] if len(three)==1 else '三国人物系列'
        for name,alias in (('刘备','刘玄德'),('关羽','关云长'),('张飞','张翼德'),('赵云','赵子龙'),
                           ('诸葛亮','诸葛孔明'),('曹操','曹孟德'),('周瑜','周公瑾'),('孙权','孙仲谋'),
                           ('蔡文姬','蔡琰'),('吕布','吕奉先'),('貂蝉','貂蟬')):
            if not any(p==project and n==name for p,n,_ in self.roles.values()):
                self.roles['catalog:'+name]=(project,name,(alias,))
        self.projects=set(projects.values())|{p for p,_,_ in self.roles.values()}

    def project_matches(self,text):
        numbers=set(re.findall(r'(?:项目(?:编号)?|编号|#)\s*[-：:]?\s*(\d{2,8})(?!\d)',text))
        codes=tokens(text)
        return [p for p in self.projects if p and (p.casefold() in text.casefold() or tokens(p)&codes
                or numbers & set(re.findall(r'(?<!\d)\d{2,8}(?!\d)',p)))]

    def identify(self,text,previous='',projects=()):
        water='水浒' in text or '水滸' in text
        found=set()
        folded=text.casefold()
        for key,(project,name,aliases) in self.roles.items():
            if projects and project not in projects:
                continue
            if '三国' in text and '水浒' in project and not water:
                continue
            for term in (name,*aliases):
                if len(term)<2 or term in GENERIC and not (water or project in projects or previous==key):
                    continue
                if term.isascii():
                    matched=re.search(r'(?<![a-z0-9])'+re.escape(term.casefold())+r'(?![a-z0-9])',folded)
                else:
                    matched=term in text
                if matched:
                    found.add(key)
        if len(found)==1:
            return found.pop(),'名称、绰号或编号'
        if not found and previous and (not projects or self.roles[previous][0] in projects) and re.search('继续|这张|上一版|再改|改成|调亮|这个角色|这版',text):
            return previous,'同一会话上下文'
        return '',('多个候选' if found else '待确认')


@dataclass
class Picture:
    source: Path
    offset: int
    slot: int
    reference: str
    allowed: tuple
    digest: str=''
    name: str=''
    missing: str=''

    def read(self):
        if self.reference=='embedded':
            if not self.source.is_relative_to(self.allowed[0]) or any(linked(p) for p in (self.source,*self.source.parents)):
                raise ValueError('会话文件路径已变化')
            with self.source.open('rb') as f:
                f.seek(self.offset)
                value=json.loads(f.readline(LINE_LIMIT+1))
            refs=parts(value)[2]
            uri=refs[self.slot]
            if not uri.startswith('data:image/') or ';base64,' not in uri:
                raise ValueError('嵌入图片格式不支持')
            data=base64.b64decode(uri.split(',',1)[1],validate=True)
        else:
            if self.reference.startswith(('https://','http://','data:')):
                raise ValueError('远程图片或无效引用')
            src=Path(self.reference)
            if not src.is_absolute():
                src=self.source.parent/src
            if '..' in src.parts or src.suffix.lower() not in IMAGE_EXT or ':' in str(src)[len(src.anchor):]:
                raise ValueError('引用路径未获授权')
            if not any(src.is_relative_to(root) for root in self.allowed):
                raise ValueError('需选择图片所在的授权目录')
            if any(linked(p) for p in (src,*src.parents)) or not src.is_file():
                raise ValueError('图片缺失或为链接')
            with src.open('rb') as f:
                data=f.read(IMAGE_LIMIT+1)
        if len(data)>IMAGE_LIMIT:
            raise ValueError('图片超过 32 MiB 预览上限')
        digest=sha256(data).hexdigest()
        if self.digest and digest!=self.digest:
            raise ValueError('图片已发生变化，请重新扫描')
        with Image.open(BytesIO(data)) as im:
            if im.width*im.height>50_000_000:
                raise ValueError('图片超过 5000 万像素')
            im.verify()
            ext={'JPEG':'jpg','TIFF':'tif'}.get(im.format,im.format.lower())
        self.digest=digest
        self.name=('image-'+digest[:12]+'.'+ext) if self.reference=='embedded' else Path(self.reference).name
        return data


def parts(event):
    p=event.get('payload')
    if not isinstance(p,dict):
        return '',[],[]
    kind=p.get('type')
    if p.get('channel')=='analysis' or p.get('phase')=='analysis':
        return '',[],[]
    if event.get('type')=='response_item' and kind=='message':
        role=p.get('role')
        blocks=p.get('content',[])
    elif event.get('type')=='event_msg' and kind=='item_completed':
        item=p.get('item') or {}
        if not isinstance(item,dict):
            return '',[],[]
        if item.get('type')=='ImageGeneration':
            output=item.get('saved_path') or item.get('path')
            if isinstance(output,str) and output:
                return 'generated',[str(item.get('revised_prompt') or '')],[output]
        if item.get('type')=='ImageView':
            return 'attachment',[],[item['path']] if isinstance(item.get('path'),str) else []
        role={'UserMessage':'user','AgentMessage':'assistant'}.get(item.get('type'))
        blocks=item.get('content',[])
    elif event.get('type')=='event_msg' and kind in ('user_message','agent_message'):
        role='user' if kind=='user_message' else 'assistant'
        blocks=[{'type':'text','text':p.get('message','')}]
        for k in ('images','local_images'):
            blocks.extend({'type':'image','url':v} for v in (p.get(k) or []) if isinstance(v,str))
    elif kind=='image_generation_call' and isinstance(p.get('result'),str):
        return 'generated',[p.get('revised_prompt','')],['data:image/png;base64,'+p['result']]
    else:
        return '',[],[]
    if role not in ('assistant','user') or not isinstance(blocks,list):
        return '',[],[]
    texts=[];refs=[]
    for b in blocks:
        if not isinstance(b,dict):
            continue
        typ=str(b.get('type','')).lower()
        if typ in ('text','input_text','output_text') and isinstance(b.get('text'),str):
            t=b['text'].strip()
            if t and not t.startswith(('<environment_context>','<permissions instructions>','<system-reminder>','<app-context>','# AGENTS.md instructions')):
                texts.append(t)
        if typ in ('input_image','output_image','image','local_image'):
            u=b.get('image_url') or b.get('url') or b.get('path')
            if isinstance(u,dict):
                u=u.get('url')
            if isinstance(u,str):
                refs.append(u)
    for text in texts:
        for match in re.finditer(r'!\[[^\]\n]*\]\((?:<([^>\n]+)>|([^()\n]+))\)',text):
            ref=(match.group(1) or match.group(2)).strip()
            if ref and ref not in refs:refs.append(ref)
    return role,texts,refs


@dataclass
class Record:
    key: str
    session: str
    source: str
    line: int
    time: str
    speaker: str
    text: str
    role: str
    reason: str
    tag: str
    device: str
    pictures: list=field(default_factory=list)
    source_hash: str=''
    stage: str='待确认'
    link: str=''
    backed: bool=False
    warning: str=''
    origins: list=field(default_factory=list)
    project_hint: str=''
    drive_pending: bool=False
    verdict: str='有效'


def check_link(value):
    value=value.strip()
    if value:
        parsed=urlsplit(value)
        if parsed.scheme!='https' or not parsed.hostname or parsed.username or parsed.password or len(value)>2000:
            raise ValueError('请输入有效的 HTTPS 首发链接')
    return value


@dataclass
class Batch:
    rows: list=field(default_factory=list)
    stats: Counter=field(default_factory=Counter)
    issues: list=field(default_factory=list)
    sources: dict=field(default_factory=dict)
    uploaded_sources: set=field(default_factory=set)
    drive_sources: set=field(default_factory=set)
    excluded: dict=field(default_factory=dict)
    merged: set=field(default_factory=set)


def scan_file(path,root,allowed,catalog,batch):
    relative=path.relative_to(root).as_posix()
    rows=[]; previous=''; session=''; device='未知';cwd=None;project_context=''
    digest=sha256()
    before=path.stat()
    remaining=before.st_size
    seen={}; active=False; last_turn={}; administrative=False; last_public=None
    with path.open('rb') as f:
        line_no=0
        while remaining:
            offset=f.tell()
            line=f.readline(min(remaining,LINE_LIMIT+1))
            if not line:
                break
            remaining-=len(line);digest.update(line);line_no+=1
            if len(line)>LINE_LIMIT:
                while not line.endswith(b'\n') and remaining:
                    line=f.readline(min(remaining,1024*1024))
                    if not line:
                        break
                    remaining-=len(line);digest.update(line)
                batch.stats['超长行']+=1
                if len(batch.issues)<200:batch.issues.append(f'{relative} · 第 {line_no} 行超过 24 MiB，已跳过')
                continue
            try:
                event=json.loads(line)
            except (UnicodeError,ValueError):
                batch.stats['无效行']+=1
                continue
            if not isinstance(event,dict):
                continue
            payload=event.get('payload') or {}
            if event.get('type')=='session_meta' and isinstance(payload,dict):
                session=str(payload.get('id') or payload.get('session_id') or '')
                device=str(payload.get('hostname') or payload.get('device_name') or '未知')
                cwd=Path(payload['cwd']) if isinstance(payload.get('cwd'),str) else None
                continue
            if not session:
                continue
            speaker,texts,refs=parts(event)
            if not texts and not refs:
                continue
            text='\n'.join(texts)
            dt=original_iso(event.get('timestamp')) or ''
            family=(event.get('type'),payload.get('type'))
            # Merge only exact duplicate representations, retaining distinct source times.
            signature=(speaker,dt,sha256(text.encode()).digest(),tuple(sha256(v.encode()).digest() for v in refs))
            if dt and signature in seen and seen[signature]!=family:
                batch.stats['重复表示']+=1
                continue
            seen[signature]=family
            keyhash=sha256(f'{session}|{line_no}|{dt}|{speaker}'.encode()+signature[2])
            for refhash in signature[3]:keyhash.update(refhash)
            key=keyhash.hexdigest()
            if speaker=='user':
                for extra in curation.attachment_paths(text):
                    if extra not in refs:refs.append(extra)
                text=curation.request_text(text)
            verdict,role,reason=curation.decide(catalog,speaker,text,refs,cwd,previous,active)
            if speaker=='user':
                if curation.ADMIN.search(text):administrative=True
                elif curation.NEW_ART.search(text):administrative=False
            if administrative:
                verdict,role,reason='无关','','制表或项目事务上下文'
            projects=catalog.project_matches(text) if verdict!='无关' else []
            if not role and verdict=='待确认' and len(projects)==1 and reason.startswith('有创作指令'):
                verdict,reason='有效','创作指令与已知项目'
            # Adjacent representations of the very same turn may have slightly different timestamps.
            # Keep same-family repeats, and preserve different attachments and subsequent turns.
            stamp=datetime.fromisoformat(dt).timestamp() if dt else None
            mark=(speaker,signature[2],signature[3])
            prior=last_turn.get(speaker)
            if prior and prior[0]==mark and prior[1]!=family and stamp is not None and prior[2] is not None and 0<=stamp-prior[2]<=3:
                batch.merged.add(key)
                continue
            last_turn[speaker]=(mark,family,stamp)
            if speaker=='user':
                previous=role
                active=verdict!='无关' and (bool(curation.VISUAL.search(text)) or bool(role))
            if verdict=='无关':
                batch.excluded[key]=reason
                continue
            tag='图片' if speaker!='user' or (refs and not text) else '创作指令'
            if speaker=='user' and re.search(r'提示词|prompt',text,re.I):tag='提示词'
            elif speaker=='user' and re.search('改|调亮|调整|标注|精修',text):tag='修改意见'
            rec=Record(key,session,relative,line_no,dt,speaker,text[:20000],role,reason,tag,device,verdict=verdict)
            rec.project_hint=catalog.roles[role][0] if role else (projects[0] if len(projects)==1 else '')
            if len(text)>20000:
                rec.warning='正文仅预览前 20000 字'
            if speaker=='generated':
                rec.stage='AI生成'
            elif speaker=='user':
                for phrase,stage in [('这是最终成品','最终成品'),('这是最终定稿','最终成品'),('我已手绘标注','人工标注'),
                                     ('我手动修改了','人工修改'),('我已人工精修','人工修改')]:
                    if phrase in text:
                        rec.stage=stage
                        rec.warning=(rec.warning+'　阶段依据：原会话作者自述').strip()
                        break
            for idx,ref in enumerate(refs):
                if ref.startswith('data:image/'):
                    reference='embedded'
                elif cwd and not ref.startswith(('http:','https:','data:')) and not Path(ref).is_absolute():
                    reference=str(cwd/ref)
                else:reference=ref
                pic=Picture(path,offset,idx,reference,allowed)
                if reference!='embedded' and not reference.startswith(('https:','http:','data:')):
                    pic.name=Path(reference).name[:240]
                try:
                    pic.read()
                except (OSError,ValueError,IndexError,KeyError,SyntaxError,OverflowError,Image.DecompressionBombError) as e:
                    pic.missing=str(e) if isinstance(e,ValueError) else '原图不可读取'
                rec.pictures.append(pic)
            normalized_digest=sha256(text.encode()).digest()
            if last_public and text and stamp is not None:
                prior,prior_family,prior_stamp,prior_digest=last_public
                if (speaker==prior.speaker and prior_family!=family and prior_stamp is not None
                        and 0<=stamp-prior_stamp<=1 and line_no-prior.line<=3 and normalized_digest==prior_digest):
                    old_digests={p.digest for p in prior.pictures if p.digest}
                    new_digests={p.digest for p in rec.pictures if p.digest}
                    old_paths={p.reference for p in prior.pictures if p.reference!='embedded'}
                    new_paths={p.reference for p in rec.pictures if p.reference!='embedded'}
                    if old_digests==new_digests and old_paths==new_paths or (
                            bool(old_digests)!=bool(new_digests) and bool(old_paths & new_paths)):
                        if new_digests and not old_digests:prior.pictures=rec.pictures
                        batch.merged.add(key)
                        continue
            rows.append(rec)
            last_public=rec,family,stamp,normalized_digest
            if len(rows)+len(batch.rows)>=30000:
                raise ValueError('扫描超过 30000 条记录，请选择更小的日期目录')
    if not session:
        batch.issues.append(relative+' · 缺少会话标识')
        return
    stable=not remaining and path.stat().st_size==before.st_size and path.stat().st_mtime_ns==before.st_mtime_ns
    if not stable:
        batch.issues.append(relative+' · 扫描时发生变化，请重新扫描')
    else:
        batch.sources[digest.hexdigest()]=path
    for rec in rows:
        rec.source_hash=digest.hexdigest() if stable else ''
    batch.rows.extend(rows)


def preview(root,snapshot,media=(),progress=lambda n,total:None,selected=None):
    root=safe_root(root)
    allowed=(root,*(safe_root(p) for p in media))
    files=discover(root) if selected is None else list(dict.fromkeys(Path(f).absolute() for f in selected))
    if selected is not None:
        for p in files:
            safe_root(p.parent)
            if p.suffix.lower()!='.jsonl' or linked(p):
                raise ValueError('请选择可读取的会话 JSONL 原件')
    batch=Batch();catalog=Catalog(snapshot); images=set()
    for i,p in enumerate(files,1):
        progress(i,len(files))
        try:
            scan_file(p,root if selected is None else p.parent,allowed if selected is None else (p,*allowed[1:]),catalog,batch)
        except OSError:
            batch.issues.append(p.name+' · 无法读取')
    batch.stats['会话文件']=len(files)
    unique={};files_by_hash={}
    for rec in batch.rows:
        source=(rec.source,rec.source_hash)
        if rec.source_hash:
            files_by_hash.setdefault(rec.source_hash,set()).add(rec.source)
        if rec.key in unique:
            first=unique[rec.key]
            if source!=(first.source,first.source_hash) and source not in first.origins:
                first.origins.append(source)
        else:unique[rec.key]=rec
    batch.rows=list(unique.values())
    batch.stats['完全重复会话文件']=sum(len(v)-1 for v in files_by_hash.values())
    batch.stats['记录']=len(batch.rows)
    batch.stats['有效']=sum(r.verdict=='有效' for r in batch.rows)
    batch.stats['已过滤']=len(batch.excluded)
    batch.stats['合并表示']=len(batch.merged)
    batch.stats['旧口径候选']=len(set(unique)|set(batch.excluded)|batch.merged)
    for rec in batch.rows:
        if rec.verdict=='待确认':
            batch.stats['待确认']+=1
        for pic in rec.pictures:
            if not pic.digest:
                batch.stats['缺失图片']+=1
                if pic.missing=='需选择图片所在的授权目录':batch.stats['需授权引用']+=1
            elif pic.digest in images:
                batch.stats['重复图片']+=1
            else:
                images.add(pic.digest)
    batch.stats['不同图片']=len(images)
    return batch
