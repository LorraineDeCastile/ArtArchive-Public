"""Mounted pCloud archive access. File writes never replace existing artwork."""
import ctypes
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path, PurePosixPath
import re
import tempfile
import time

from desktop.local import MAX_FILE, linked

LIBRARY = '2e3bf3b1-1d74-476c-9e26-3f2552f325b1'
ROOT = 'ArtArchiveData/ArtArchive'
SOFTWARE = '08_软件程序'
ROLES = '04_角色创作档案'
INBOX = '00_待处理导入资料'
CODEX = '02_Codex原始记录'
# The owner's character-illustration series. Their sessions are filed by themselves and they share one style
# library, kept under the first series found in this order.
CHARACTER_SERIES = (('水浒', '水滸'), ('三国', '三國'), ('商业', '商業', '约稿', '約稿', '委托', '委託'))
# A project directory named like this holds commissioned work: its roles keep the folders made for each contract.
# They are her character illustrations all the same, so they are filed and share the style library like the others.
COMMISSIONED = CHARACTER_SERIES[2]

def commissioned(series):
    return any(word in series for word in COMMISSIONED)
ALLOWED = (ROLES, INBOX, CODEX)

def safe_part(name):
    return (isinstance(name,str) and 0<len(name)<=200 and not re.search(r'[<>:"/\\|?*\x00-\x1f]',name)
            and name[-1] not in '. ' and not Path(name).is_reserved() and name not in ('.','..'))

def locate():
    from desktop import preview
    if preview.active():
        return preview.archive()  # synthetic archive only; the real library is never searched for
    if os.name!='nt':
        return None
    drives=ctypes.windll.kernel32.GetLogicalDrives()
    candidates=[Path(chr(65+i)+':/')/ROOT for i in range(26) if drives & (1<<i)]
    preferred=os.environ.get('ARTARCHIVE_DRIVE_ROOT')
    if preferred:
        candidates=[p for p in candidates if Path(preferred)==p]
    for root in candidates:
        label=ctypes.create_unicode_buffer(261)
        if not ctypes.windll.kernel32.GetVolumeInformationW(root.anchor,label,261,None,None,None,None,0):
            continue
        if label.value.casefold()!='pcloud drive':
            continue
        try:
            marker=root/SOFTWARE/'程序运行组件'/'library.id'
            if (root/ROLES).is_dir() and marker.read_text(encoding='ascii').strip()==LIBRARY:
                return root
        except OSError:
            continue
    return None

def role_dirs(root):
    parent=root/ROLES
    if linked(parent):
        raise ValueError('角色档案目录不能是链接')
    return sorted(f'{series.name}/{role.name}' for series in parent.iterdir()
                  if safe_part(series.name) and not linked(series) and series.is_dir()
                  for role in series.iterdir() if safe_part(role.name) and not linked(role) and role.is_dir())

# A project directory that was given a new name through the program. What was stored earlier under the old name
# (session links, role records, chosen exemplars, pictures a record points to) is written once and never
# changed, so it is read as the new name instead. The note lies beside the project directories.
RENAMES='项目目录改名记录.json'
RENAME_SCHEMA='artarchive.series-renames/1'
_renames={}

def _rename_notes(root):
    path=root/ROLES/RENAMES
    try:
        if linked(path) or path.stat().st_size>1024**2:return []
        doc=json.loads(path.read_bytes())
    except (OSError,ValueError):return []
    items=doc.get('renames') if isinstance(doc,dict) and doc.get('schema')==RENAME_SCHEMA else None
    return [i for i in items if isinstance(i,dict) and all(isinstance(i.get(k),str) and safe_part(i[k]) for k in ('from','to'))] if isinstance(items,list) else []

def renames(root,fresh=False):
    """{earlier name of a project directory: its name now}. Only a name that is no longer a directory counts:
    should she make a new directory under an old name later, that one is itself again."""
    key=str(root);held=_renames.get(key);now=time.monotonic()
    if held and not fresh and now-held[0]<5:return held[1]
    mapping={}
    for item in _rename_notes(root):
        mapping={old:(item['to'] if new==item['from'] else new) for old,new in mapping.items()}
        mapping[item['from']]=item['to']
    mapping={old:new for old,new in mapping.items() if old!=new and not os.path.lexists(root/ROLES/old) and (root/ROLES/new).is_dir()}
    _renames[key]=(now,mapping)
    return mapping

def current(root,text):
    """A stored role ('项目目录/角色目录') or path below the roles folder as it is named now."""
    if not isinstance(text,str) or not text:return text
    parts=text.split('/')
    place=1 if parts[0]==ROLES else 0
    if len(parts)>place:
        new=renames(root).get(parts[place])
        if new:parts[place]=new
    return '/'.join(parts)

def rename_series(root,old,new):
    """Give one project directory under the roles folder a new name. Only that directory's name changes:
    nothing inside it is opened, moved, renamed or rewritten. The note is written first, so that what refers
    to the old name is never left without its way to the new one."""
    if not all(map(safe_part,(old,new))) or old==new:raise ValueError('目录名称无效')
    source,target=root/ROLES/old,root/ROLES/new
    if linked(root/ROLES) or not os.path.lexists(source) or linked(source) or not source.is_dir():raise ValueError(f'找不到项目目录「{old}」')
    if os.path.lexists(target):raise ValueError(f'已经有名为「{new}」的目录，没有改名')
    notes=_rename_notes(root)
    def keep(items):
        data=json.dumps(dict(schema=RENAME_SCHEMA,renames=items),ensure_ascii=False,indent=1).encode('utf-8')
        fd,temp=tempfile.mkstemp(dir=root/ROLES,prefix='.aa-',suffix='.tmp')
        try:
            with os.fdopen(fd,'wb') as out:out.write(data);out.flush();os.fsync(out.fileno())
            os.replace(temp,root/ROLES/RENAMES)
        finally:Path(temp).unlink(missing_ok=True)
    keep([*notes,{'from':old,'to':new,'time':time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime())}])
    try:os.rename(source,target)
    except OSError as error:
        keep(notes)
        raise ValueError(f'「{old}」没有改名：这个目录里可能有文件正在被 Photoshop 或其他程序使用，请关闭后再试') from error
    finally:_renames.pop(str(root),None)

def resolve(root,parts,*,reading=False):
    if not parts or parts[0] not in ((*ALLOWED,'03_参考素材') if reading else ALLOWED) or not all(map(safe_part,parts)):
        raise ValueError('档案路径超出允许范围')
    if len(parts)>1 and parts[0]==ROLES and parts[1] in renames(root):
        parts=[parts[0],renames(root)[parts[1]],*parts[2:]]      # stored under the directory's earlier name
    item=root
    for part in parts:
        item=item/part
        if os.path.lexists(item) and linked(item):
            raise ValueError('档案路径包含链接')
    return item

def existing_file(root, size, digest):
    # Compare content even when an earlier import used a different name or role.
    def failed(error):
        raise error
    for area in (*ALLOWED, '03_参考素材'):
        base=root/area
        if not base.is_dir() or linked(base):continue
        for folder, dirs, names in os.walk(base,onerror=failed):
            parent=Path(folder)
            dirs[:]=[n for n in dirs if n.casefold()!='.artarchive-png' and safe_part(n) and not linked(parent/n)]
            for name in names:
                if name.startswith('.aa-') or not safe_part(name):continue
                candidate=parent/name
                if linked(candidate) or not candidate.is_file():continue
                before=candidate.stat()
                if before.st_size!=size:continue
                with candidate.open('rb') as src:
                    if file_digest(src,'sha256').hexdigest()!=digest:continue
                after=candidate.stat()
                if (after.st_size,after.st_mtime_ns)!=(before.st_size,before.st_mtime_ns):
                    raise ValueError('原件在核对时发生变化，请重试')
                return candidate.relative_to(root).as_posix()
    return None

def write(root,name,data,digest,role=''):
    if not safe_part(name) or len(data)>MAX_FILE or sha256(data).hexdigest()!=digest:
        raise ValueError('文件名、大小或 SHA-256 校验失败')
    if role:
        folders=role.split('/')
        if len(folders)!=2:
            raise ValueError('请选择现有系列和角色')
        parts=[ROLES,*folders]
    else:
        parts=[CODEX if name.lower().endswith('.jsonl') or name.startswith('ArtArchiveV3-') else INBOX]
    suffix=Path(name).suffix.lower()
    filename=digest+(suffix if re.fullmatch(r'\.[a-z0-9]{1,12}',suffix) else '')
    target=resolve(root,[*parts,filename])
    relative=target.relative_to(root).as_posix()
    def matches():
        if target.stat().st_size!=len(data) or sha256(target.read_bytes()).hexdigest()!=digest:
            raise ValueError('目标文件内容不同，已保留原件')
    if target.exists():
        matches()
        return relative, True
    existing=existing_file(root,len(data),digest)
    if existing:return existing,True
    fd,tmp=tempfile.mkstemp(dir=target.parent,prefix='.aa-',suffix='.tmp')
    try:
        with os.fdopen(fd,'wb') as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        duplicate=False
        try:
            os.rename(tmp,target)  # Windows refuses an existing destination.
        except FileExistsError:
            duplicate=True
        matches()
        return relative,duplicate
    finally:
        Path(tmp).unlink(missing_ok=True)

def read(root,asset,limit):
    if not root:
        raise ValueError('请登录本机 pCloud Drive 后重试')
    prefix='/'+ROOT+'/'
    path=asset.get('cloud_path','')
    if not path.startswith(prefix):
        raise ValueError('档案不属于此库')
    relative=path[len(prefix):]
    if asset.get('pc_file_id')!='drive:'+sha256(relative.encode()).hexdigest():
        raise ValueError('档案路径与索引不一致')
    parts=relative.split('/')
    target=resolve(root,parts,reading=True)
    if (len(parts)<2
            or target.stat().st_size!=asset['bytes'] or asset['bytes']>limit):
        raise ValueError('档案路径或大小无效')
    with target.open('rb') as f:
        data=f.read(limit+1)
    if len(data)!=asset['bytes'] or sha256(data).hexdigest()!=asset['sha256']:
        raise ValueError('Drive 回读 SHA-256 校验失败')
    return data
