"""Read-only asset inventory and browsing model for the mounted studio library."""
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
import re
from desktop.psd_preview import composite
from PIL import Image, ImageOps, UnidentifiedImageError
from app import backup_state
from desktop import drive, evidence, history
from desktop.png_export import META as EXPORT_META, TAG as SOURCE_TAG, digest as file_hash, read_receipt
from desktop.local import linked
from desktop.stages import FOLDER as STAGES

ROOTS=(drive.ROLES,)
RASTER={'.png','.jpg','.jpeg','.webp','.tiff','.tif','.gif','.bmp','.avif'}
SOURCE={'.psd','.psb','.kra','.clip','.csp','.ai','.blend'}
PREVIEW=RASTER|{'.psd','.psb'}
LAYERED=('.psd','.psb')          # working files: shown as a file, never read to draw a thumbnail
SCREEN=re.compile(r'截图|截屏|螢幕擷取|屏幕快照|screenshot|screen.?capture|codex-clipboard|clipboard[-_ ]',re.I)
TEST=re.compile(r'ArtArchive[-_ ](?:upload[-_ ]check|test)|功能测试',re.I)
STATES=('最终成品','源文件','参考素材','AI迭代','人工修改','人工标注','软件截图','创作记录','交付物件','商业授权档案','待确认')
PENDING=backup_state.PENDING

def role_folder(name):
    m=re.fullmatch(r'(\d{1,4})[\s_.－—-]+(.+)',name)
    if not m:
        m=re.fullmatch(r'([0-9]{3})([^\d\s].*)',name)
    return (m[2].strip(),m[1]) if m else (name,'')

def commission_document(parts):
    return (len(parts)==5 and parts[0]==drive.ROLES and parts[3] in
            ('2.创作记录','3.交付物件','4.商业授权档案') and
            Path(parts[-1]).suffix.lower() in {'.pdf','.doc','.docx','.xlsx','.xlsm','.zip','.7z'})

def classify(name,parts,kind=''):
    label='/'.join((*parts,name))
    if SCREEN.search(label):return '软件截图'
    if re.search(r'标注|批注|annotation',label,re.I):return '人工标注'
    if re.search(r'参考|reference',label,re.I):return '参考素材'
    if re.search(r'局部|修改稿|重绘稿|修正稿',label):return '人工修改'
    if kind in ('AI生成','AI迭代') or re.search(r'AI迭代|AI生成',label,re.I):return 'AI迭代'
    if kind in ('人工精修','人工修改'):return '人工修改'
    if kind in STATES and kind!='待确认':return kind
    if Path(name).suffix.lower() in SOURCE:return '源文件'
    return '待确认'

def safe_file(root,relative):
    parts=relative.split('/')
    if not parts or parts[0] not in ROOTS or not all(map(drive.safe_part,parts)):
        raise ValueError('超出已授权的美术目录')
    p=root
    for part in parts:
        p=p/part
        if linked(p):raise ValueError('跳过链接文件或目录')
    return p

def dimensions(im):
    w,h=im.size
    if im.getexif().get(274) in (5,6,7,8):return h,w
    return w,h

def scan(root,prior=()):
    previous={a['rel']:a for a in prior}
    rows=[];issues=[]
    def onerror(exc):issues.append(str(exc.filename or '目录')+' · 无法枚举')
    for folder in ROOTS:
        top=root/folder
        if not top.is_dir() or linked(top):continue
        for current,dirs,files in os.walk(top,followlinks=False,onerror=onerror):
            base=Path(current)
            dirs[:]=[d for d in dirs if d.casefold()!=EXPORT_META and d not in ('人工设计贡献',STAGES) and drive.safe_part(d) and not linked(base/d)]
            for name in files:
                ext=Path(name).suffix.lower()
                if not drive.safe_part(name):continue
                if ext not in PREVIEW|SOURCE and not commission_document((base/name).relative_to(root).parts):continue
                p=base/name;rel=p.relative_to(root).as_posix()
                try:
                    if linked(p):continue
                    stat=p.stat()
                    old=previous.get(rel,{})
                    if old.get('stamp')==stat.st_mtime_ns and old.get('size')==stat.st_size and not old.get('problem') and (ext!='.png' or 'generated_hash' in old):
                        rows.append(old);continue
                    w=h=0;problem='';generated_src='';generated_hash=''
                    if ext in PREVIEW:
                        try:
                            with Image.open(p) as im:
                                w,h=dimensions(im)
                                if ext=='.png':generated_src=im.info.get(SOURCE_TAG,'')
                        except (OSError,ValueError,Image.DecompressionBombError) as exc:problem=problem_text(exc)
                    if generated_src:
                        actual=file_hash(p)
                        proof=read_receipt(p.parent/EXPORT_META,actual)
                        if proof.get('source')==generated_src and proof.get('output_sha256')==actual:
                            generated_hash=actual
                    rows.append(dict(rel=rel,size=stat.st_size,stamp=stat.st_mtime_ns,w=w,h=h,problem=problem,generated_src=generated_src,generated_hash=generated_hash))
                except OSError as exc:onerror(exc)
    return rows,issues

def problem_text(exc):
    if isinstance(exc,FileNotFoundError):return '文件未挂载或路径已变化'
    if isinstance(exc,PermissionError):return '当前设备无读取权限'
    if isinstance(exc,UnidentifiedImageError):return '此格式或 PSD 合成预览暂不支持'
    if isinstance(exc,Image.DecompressionBombError):return '图像超过安全预览像素上限'
    return str(exc)[:120] or '读取失败，请检查 Drive 是否已下载文件'

@dataclass
class Asset:
    key:str
    name:str
    project:str=''
    role:str=''
    code:str=''
    kind:str='待确认'
    status:str='未备份'
    path:str=''
    date:str=''
    basis:str=''
    size:int=0
    w:int=0
    h:int=0
    stamp:int=0
    note:str=''
    digest:str=''
    records:list=field(default_factory=list)
    remote:dict=field(default_factory=dict)
    pic:object=None
    problem:str=''
    generated_src:str=''
    linked_png:bool=False
    @property
    def ext(self):return Path(self.name).suffix.lower()
    @property
    def confirmed(self):
        return self.kind=='最终成品' and self.role and self.ext in PREVIEW and not SCREEN.search(self.name)
    @property
    def fingerprint(self):
        return sha256(f'{drive.earlier(self.key)}|{self.stamp}|{self.size}|{self.digest}'.encode()).hexdigest()

def inventory(index,snapshot,records):
    index_proofs={r['rel']:r.get('generated_hash') for r in index if r.get('generated_src')}
    prefix='/'+drive.ROOT+'/'
    projects={p['id']:p['name'] for p in snapshot.get('projects',[])}
    people={c['id']:c for c in snapshot.get('characters',[])}
    # an index row not yet pointed at the folder names of today is the row of the same file all the same
    named=lambda path:prefix+drive.today(path[len(prefix):]) if path.startswith(prefix) else path
    remote={named(a.get('cloud_path','')):a for a in snapshot.get('assets',[]) if a.get('cloud_path')}
    receipts=backup_state.latest(snapshot.get('events',[]))
    result=[];by_hash=defaultdict(list);visited=set()
    def add(row,meta,path):
        if '人工设计贡献' in path.split('/') or STAGES in path.split('/'):return
        name=meta.get('original_name') or Path(path).name
        parts=path.split('/')
        if TEST.search(name+' '+meta.get('source','')):return
        if Path(name).suffix.lower() not in PREVIEW|SOURCE and not commission_document(parts):return
        project=role=code=''
        if len(parts)>=4 and parts[0]==drive.ROLES:
            project=parts[1];role,code=role_folder(parts[2])
        person=people.get(meta.get('character_id'),{})
        foreign_role=role_folder(person.get('name',''))[0]
        mismatch=bool(role and person and (foreign_role!=role or projects.get(person['project_id'])!=project))
        if person and not mismatch:
            project=projects.get(person['project_id'],project);role=foreign_role;code=person.get('code') or code
        stage=classify(name,parts[:-1],meta.get('kind',''))
        if (stage=='待确认' and not row.get('generated_src') and role and Path(name).suffix.lower()=='.png'
                and any(v in ('最终成品','正式成品','定稿','最终PNG') for v in parts[3:-1])):
            stage='最终成品'
        if stage=='最终成品' and meta.get('source')=='Codex' and '【人工确认成品】' not in meta.get('note',''):
            stage='待确认'
        if row.get('generated_src') and stage=='最终成品' and '【人工确认成品】' not in meta.get('note',''):
            stage='待确认'
        if mismatch:role='';stage='待确认'
        status=backup_state.status_for(meta,receipts,bool(row))
        if row and meta.get('bytes') is not None and row.get('size')!=meta.get('bytes'):status=backup_state.DIFFERENT
        if row.get('generated_src') and meta and row.get('generated_hash')!=meta.get('sha256'):
            status=backup_state.PENDING
        stamp=row.get('stamp',0)
        date=meta.get('original_time') or (datetime.fromtimestamp(stamp/1e9,timezone.utc).isoformat() if stamp else meta.get('created_at',''))
        basis='原始时间' if meta.get('original_time') else ('文件修改时间' if stamp else '登记时间')
        a=Asset(path,name,project or '未分项目',role,code,stage,status,path,date,basis,row.get('size',meta.get('bytes',0)),
                row.get('w',0),row.get('h',0),stamp,meta.get('note',''),row.get('generated_hash') or meta.get('sha256') or '',remote=meta,problem=row.get('problem',''),generated_src=row.get('generated_src',''))
        result.append(a)
        if a.digest and not (len(parts)>=5 and parts[0]==drive.ROLES and parts[3]=='2.创作记录'):
            by_hash[a.digest].append(a)
    for row in index:
        path=row['rel'];full=prefix+path;visited.add(full)
        add(row,remote.get(full,{}),path)
    for full,meta in remote.items():
        if full in visited or not full.startswith(prefix):continue
        rel=full[len(prefix):]
        if rel.split('/')[0] in ROOTS:add({},meta,rel)
    catalog=history.Catalog(snapshot)
    for rec in records:
        if rec.verdict=='无关':continue
        project,role,_=catalog.roles.get(rec.role,(rec.project_hint,'',()))
        for pic in rec.pictures:
            if not pic.digest or pic.missing:continue
            matches=by_hash.get(pic.digest,[])
            compatible=[a for a in matches if (not role or not a.role or role==a.role) and (not project or project==a.project)]
            if compatible and len({(a.project,a.role) for a in compatible})==1:
                for a in compatible:
                    if rec.key not in {r.key for r in a.records}:a.records.append(rec)
                continue
            name=pic.name or ('图片-'+pic.digest[:10]+'.png')
            kind=classify(name,(),rec.stage)
            # A chat attachment alone cannot establish an official cover.
            if rec.verdict!='有效' or kind=='最终成品':kind='待确认'
            a=Asset('pic:'+pic.digest+':'+(rec.role or project or ''),name,project or '未分项目',role,kind=kind,status=evidence.state(rec),
                    date=rec.time,basis='会话时间',digest=pic.digest,pic=pic,records=[rec])
            result.append(a);by_hash[pic.digest].append(a)
    originals={a.path:a for a in result if a.path and a.ext in ('.psd','.psb')}
    stems=defaultdict(list)
    for a in originals.values():stems[a.project,a.role,Path(a.name).stem.casefold()].append(a)
    for a in result:
        if a.ext!='.png' or not a.role:continue
        if a.generated_src:
            source=originals.get(a.generated_src)
            a.linked_png=bool(source and (source.project,source.role)==(a.project,a.role)
                              and index_proofs.get(a.path))
            if not a.linked_png and not a.problem:a.problem='自动导出来源或内容凭据需要复查'
        else:
            a.linked_png=len(stems[a.project,a.role,Path(a.name).stem.casefold()])==1
    return result

def cover_rank(asset):
    """Presentation preference only. Never promote a file to a different stage."""
    if asset.kind in ('软件截图','参考素材','商业授权档案') or SCREEN.search(asset.path or asset.name):
        return 9
    if asset.ext not in PREVIEW:
        return 9
    if asset.confirmed:
        return 0 if asset.ext=='.png' else 2
    stem=Path(asset.name).stem.casefold()
    process=asset.kind in ('AI迭代','人工标注','人工修改','创作记录') or re.search(
        r'草稿|草图|线稿|过程|局部|修改|批注|标注|迭代|sketch|draft|wip',stem)
    if asset.ext=='.png' and (asset.generated_src or asset.linked_png):return 1
    if asset.ext=='.png' and not process and (asset.role in stem or
            re.search(r'成品|完稿|定稿|交付|final',stem) or '/3.交付物件/' in asset.path):
        return 1
    if asset.ext in ('.psd','.psb'):
        return 3
    return 4


def role_covers(assets):
    groups=defaultdict(list)
    for asset in assets:
        if asset.role and asset.ext in PREVIEW|SOURCE:
            groups[asset.project,asset.role].append(asset)
    def priority(a):
        rank=cover_rank(a)
        return (rank==9,bool(a.problem),rank,bool(a.generated_src),-a.w*a.h,a.key.casefold())
    covers=[]
    for group in groups.values():
        cover=min(group,key=priority)
        covers.append(display(cover,group) or cover)        # a work is shown by its PNG, not by its PSD
    return covers


def archive_roles(assets,folders=()):
    """{project: {role}} of the role archives that exist: a role with files, or a role folder that is still empty
    (folders: (project directory, role), role '' for a project directory itself). The names the program knows for
    reading sessions (the 108 heroes, the Three Kingdoms) are not archives and are not listed."""
    roles=defaultdict(set)
    for project,role in [*((a.project,a.role) for a in assets),*folders]:
        roles[project].update([role] if role else [])
    return roles


def number_order(numbers,descending=False):
    """Sort key for works by their role's number, as a number (2 before 10); roles without one come last."""
    def key(a):
        number=numbers.get((a.project,a.role))
        return (number is None,0 if number is None else -number if descending else number,'水浒' not in a.project,a.project,a.role,a.name)
    return key


def role_numbers(assets,catalog):
    """Prefer the archive folder's number, then a registered number or roster code."""
    numbers={}
    def remember(key,value,priority):
        found=re.fullmatch(r'(?:[A-Za-z]+[-_ ]*)?(\d{1,6})',str(value or '').strip())
        if found:
            candidate=(priority,int(found[1]))
            numbers[key]=min(numbers.get(key,candidate),candidate)
    for project,name,terms in catalog.roles.values():
        for term in terms:remember((project,role_folder(name)[0]),term,2)
    for a in assets:
        key=(a.project,a.role)
        parts=a.path.split('/')
        if len(parts)>=4 and parts[0]==drive.ROLES:
            remember(key,role_folder(parts[2])[1],0)
        remember(key,a.code,1)
    return {key:value[1] for key,value in numbers.items()}


def related_files(asset,items):
    siblings=[a for a in items if a.key!=asset.key and asset.role and (a.role,a.project)==(asset.role,asset.project)
              and a.ext in ('.png','.psd','.psb')]
    stem=Path(asset.name).stem.casefold().strip()
    traced=[a for a in siblings if (asset.generated_src and asset.generated_src==a.path) or (a.generated_src and a.generated_src==asset.path)]
    pairs=traced or [a for a in siblings if a.ext!=asset.ext and Path(a.name).stem.casefold().strip()==stem]
    if not pairs and asset.ext in ('.png','.psd','.psb'):
        group=[asset,*siblings]
        finals=[a for a in group if a.confirmed and a.ext=='.png']
        sources=[a for a in group if a.ext in ('.psd','.psb')]
        if len(finals)==len(sources)==1 and (asset is finals[0] or asset is sources[0]):
            pairs=[sources[0] if asset is finals[0] else finals[0]]
    return pairs,[a for a in siblings if a not in pairs]

def display(asset,items):
    """The picture that stands for a file on screen: the file itself, or for a PSD/PSB the PNG paired with it.
    None for a layered source without one; it is then shown as a file and not read."""
    if asset.ext not in LAYERED:return asset
    return min((a for a in related_files(asset,items)[0] if a.ext=='.png'),
               key=lambda a:(bool(a.problem),a.key.casefold()),default=None)

def preview(asset,root,cloud,edge=None):
    if asset.ext not in PREVIEW:raise ValueError('源文件格式没有可用的合成预览')
    if asset.stamp and root:
        source=safe_file(root,asset.path)
        info=source.stat()
        if info.st_mtime_ns!=asset.stamp or info.st_size!=asset.size:raise ValueError('原件已变化，请刷新目录')
    elif asset.pic:source=BytesIO(asset.pic.read())
    elif asset.remote:source=BytesIO(cloud.file_bytes(asset.remote,128*1024**2))
    else:raise ValueError('请挂载原 pCloud Drive')
    with Image.open(source) as im:
        if im.width*im.height>50_000_000:raise ValueError('图像超过 5000 万像素预览上限')
        im=composite(im)
        size=dimensions(im)
        if edge:im.thumbnail((edge,edge),Image.Resampling.LANCZOS)
        return ImageOps.exif_transpose(im).convert('RGBA'),size

def positions(items,width,size,layout,caption=39):
    gap=8;width=max(60,width-2*gap)
    cells=[]
    def ratio(a):return a.w/a.h if a.w and a.h else .83
    if layout=='等宽瀑布流':
        cols=max(1,int((width+gap)/(size+gap)));w=(width-gap*(cols-1))/cols
        bottoms=[gap]*cols
        for a in items:
            col=min(range(cols),key=bottoms.__getitem__);h=max(1,round(w/ratio(a)))
            cells.append((a,round(gap+col*(w+gap)),bottoms[col],round(w),h))
            bottoms[col]+=h+caption+gap
        return cells,max(bottoms)
    y=gap;row=[];total=0
    def flush(stretch):
        nonlocal y,row,total
        h=max(1,round(min((width-gap*(len(row)-1))/total,size*1.32 if stretch else size)))
        x=gap
        for a in row:
            w=max(1,round(ratio(a)*h));cells.append((a,x,y,w,h));x+=w+gap
        y+=h+caption+gap;row=[];total=0
    for a in items:
        row.append(a);total+=ratio(a)
        if total*size+gap*(len(row)-1)>=width:flush(True)
    if row:flush(False)
    return cells,y
