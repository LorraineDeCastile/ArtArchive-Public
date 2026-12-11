"""Read-only directory catalog for the user's mounted ArtArchive archive."""
from collections import Counter, defaultdict
from dataclasses import dataclass, asdict
from pathlib import Path, PurePosixPath, PureWindowsPath
import os
import re
import stat
import subprocess
import tempfile
import sys
from hashlib import sha256
import winreg
import zipfile
from PIL import Image, ImageOps
from desktop import drive, library
from desktop.local import linked

INTERNAL={name.casefold() for name in drive.MAINTENANCE}
# What the program keeps for itself inside the folders she browses: not part of the daily list of art files.
OWN={drive.RENAMES,'三阶段作品.json','人工设计贡献',drive.TODAY_LEARNING[1],'artarchive-preview.id'}
GROUPS=('创作资料','软件维护')
LOCKED_NOTE='软件维护目录 · 已锁定\n\n由 ArtArchive 自行管理：自动更新、备份和恢复照常进行。\n\n日常文件管理里不能打开、移动、改名或删除。'


def locked(rel):
    """One of the three folders the program keeps (database backups, the program, its development archive):
    listed as one greyed row, never entered from the file page."""
    return bool(rel) and rel.split('/')[0].casefold() in INTERNAL
PRIVATE='.artarchive-png'
VIDEOS={'.mp4','.mov','.m4v','.avi','.wmv','.mkv','.webm','.mpeg','.mpg','.mts','.m2ts'}
SHEETS={'.xlsx','.xlsm','.xls','.xlsb','.csv','.ods'}
DOCS={'.doc','.docx','.docm','.odt','.pdf','.rtf','.ppt','.pptx'}
TEXT={'.txt','.md','.json','.jsonl','.xml','.log','.yaml','.yml'}
ARCHIVES={'.zip','.rar','.7z','.tar','.gz','.bz2','.xz'}
# These may use active handlers or execute by shell association. Reveal only.
PROGRAMS=set('.exe .com .dll .scr .cpl .msi .msp .msix .bat .cmd .ps1 .psm1 .reg .vbs .vbe .js .jse .wsf .wsh .hta .lnk .url .website .scf .chm .jar .py .pyw .sh .appref-ms .application .appinstaller .msc .inf .gadget .diagcab .search-ms .library-ms'.split())
PASSIVE=library.RASTER|VIDEOS|{'.psd','.psb','.pdf','.txt','.md','.json','.jsonl','.zip','.7z','.rar','.docx','.xlsx','.csp','.clip','.tga'}
TYPES=('所有类型','图片','源文件','文档','表格','文本与记录','压缩包','视频','其他')


def category(path):
    ext=PurePosixPath(path).suffix.lower()
    for title,group in [('图片',library.RASTER),('源文件',library.SOURCE),('文档',DOCS),('表格',SHEETS),
                        ('文本与记录',TEXT),('压缩包',ARCHIVES),('视频',VIDEOS)]:
        if ext in group:return title
    return '其他'


def allowed(rel):
    parts=rel.split('/')
    if parts[0].casefold() in INTERNAL and len(parts)>1:return False      # the row itself is listed; nothing below it
    if any(p in OWN for p in parts):return False
    return all(0<len(p)<=255 and p not in ('.','..') and not PureWindowsPath(p).is_reserved()
               and not re.search(r'[<>:"/\\|?*\x00-\x1f]',p) and p[-1] not in '. '
               and p.casefold()!=PRIVATE and not p.startswith('.aa-') for p in parts)


def resolve(root,rel):
    if not root:raise ValueError('请先挂载原有 pCloud Drive')
    if linked(root) or not root.is_dir():raise ValueError('档案库不可用')
    if not rel:return root
    if not allowed(rel):raise ValueError('路径不在授权档案范围内')
    path=root
    for part in rel.split('/'):
        path=path/part
        if linked(path):raise ValueError('此链接指向的位置不在浏览范围内')
    return path


@dataclass(frozen=True)
class Entry:
    rel:str
    folder:bool
    stamp:int
    size:int
    @property
    def name(self):return self.rel.rsplit('/',1)[-1]
    @property
    def parent(self):return self.rel.rpartition('/')[0]
    @property
    def ext(self):return '' if self.folder else PurePosixPath(self.name).suffix.lower()
    @property
    def kind(self):return '文件夹' if self.folder else category(self.name)
    @property
    def owner(self):
        parts=self.rel.split('/')
        if parts[0]==drive.ROLES and len(parts)>=4:
            return parts[1],library.role_folder(parts[2])[0]
        return '',''


class Catalog:
    def __init__(self,entries=()):
        self.entries={e.rel:e for e in entries}
        self.children=defaultdict(list)
        self.counts=Counter()
        for e in self.entries.values():
            self.children[e.parent].append(e)
            if not e.folder:
                parent=e.parent
                while parent:
                    self.counts[parent]+=1
                    parent=parent.rpartition('/')[0]
                self.counts['']+=1

    def dump(self):return [asdict(e) for e in self.entries.values()]
    @classmethod
    def load(cls,rows):return cls(Entry(**row) for row in rows if allowed(row.get('rel','')))

    def role_path(self,project,role):
        matches=[e.rel for e in self.entries.values() if e.folder and len(e.rel.split('/'))==3 and
                 e.parent==drive.ROLES+'/'+project and library.role_folder(e.name)[0]==role]
        return matches[0] if len(matches)==1 else None

    def rows(self,folder,kind,query,order,descending=False):
        source=self.entries.values() if query else self.children[folder]
        found=[e for e in source if (not query or query.casefold() in e.rel.casefold()) and
               (kind=='所有类型' or e.folder or e.kind==kind)]
        return self.ordered(found,order,descending)

    def descendant_files(self,folder,kind,order,descending):
        prefix=folder+'/'
        found=[e for e in self.entries.values() if not e.folder and e.rel.startswith(prefix) and (kind=='所有类型' or e.kind==kind)]
        return self.ordered(found,order,descending)

    @staticmethod
    def ordered(found,order,descending):
        def key(e):
            name=e.name.casefold()
            if order=='编号':
                m=re.search(r'\d+',name)
                return (int(m[0]) if m else float('inf'),name)
            if order=='格式':return e.ext,name
            if order=='修改日期':return e.stamp,name
            if order=='大小':return e.size,name
            return name
        found.sort(key=key,reverse=descending)
        found.sort(key=lambda e:not e.folder)
        return found


def scan(root,previous):
    """Stat-only discovery. Reuse unchanged rows; preserve inaccessible subtrees on error."""
    root=resolve(root,'')
    entries={};issues=[]
    def walk(folder,parent):
        try:
            with os.scandir(folder) as it:items=list(it)
        except OSError:
            if not parent:raise
            issues.append(parent)
            entries.update((k,v) for k,v in previous.entries.items() if k.startswith(parent+'/'))
            return
        for item in items:
            rel=parent+'/'+item.name if parent else item.name
            if not allowed(rel):continue
            try:
                info=item.stat(follow_symlinks=False)
                if getattr(info,'st_file_attributes',0)&1024 or stat.S_ISLNK(info.st_mode):continue
                folder=stat.S_ISDIR(info.st_mode)
                if not folder and not stat.S_ISREG(info.st_mode):continue
                row=Entry(rel,folder,info.st_mtime_ns,0 if folder else info.st_size)
                old=previous.entries.get(rel)
                entries[rel]=old if row==old else row
                if folder and not locked(rel):walk(item.path,rel)
            except OSError:issues.append(rel)
    walk(root,'')
    return Catalog(entries.values()),issues


def requires_consent(path):
    ext=path.suffix.lower()
    if ext not in PASSIVE:return True
    if ext in ('.docx','.xlsx'):
        try:
            with zipfile.ZipFile(path) as package:
                names=[s.casefold() for s in package.namelist()]
                info=package.getinfo('[Content_Types].xml')
                if info.file_size>2_000_000:return True
                manifest=package.read(info).lower()
                return (any(key in manifest for key in (b'macroenabled',b'vbaproject',b'macrosheet')) or
                        any('vbaproject' in n or '/activex/' in n or '/macrosheets/' in n for n in names))
        except (OSError,KeyError,ValueError,RuntimeError,zipfile.BadZipFile):return True
    return False


def media_helper():
    bundled=Path(__file__).with_name('ArtArchiveMedia.exe')
    if bundled.is_file() or getattr(sys,'frozen',False):return bundled
    # A source checkout uses the same Windows compiler as the portable build.
    source=Path(__file__).with_name('ArtArchiveMedia.cs')
    folder=Path(tempfile.gettempdir())/'ArtArchive-dev-media'/sha256(source.read_bytes()).hexdigest()
    folder.mkdir(parents=True,exist_ok=True)
    result=folder/bundled.name
    if not result.exists():
        tools=Path(os.environ['WINDIR'])/'Microsoft.NET/Framework64/v4.0.30319'
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            built=Path(tmp)/bundled.name
            refs=['/reference:'+str(tools/'WPF'/(n+'.dll')) for n in ('WindowsBase','PresentationCore','PresentationFramework')]
            subprocess.run([str(tools/'csc.exe'),'/nologo','/codepage:65001','/target:winexe','/optimize+',*refs,
                            '/reference:System.Xaml.dll','/out:'+str(built),str(source)],check=True,creationflags=subprocess.CREATE_NO_WINDOW)
            try:built.rename(result)
            except FileExistsError:pass
    return result


def thumbnail(root,row,edge=192):
    path=resolve(root,row.rel)
    st=path.stat()
    if st.st_size!=row.size or st.st_mtime_ns!=row.stamp:raise ValueError('文件已变化')
    if row.ext in VIDEOS:
        with tempfile.TemporaryDirectory() as tmp:
            output=Path(tmp)/'frame.png'
            subprocess.run([str(media_helper()),'frame',str(path),str(output)],check=True,timeout=14,
                           creationflags=subprocess.CREATE_NO_WINDOW)
            with Image.open(output) as im:return im.convert('RGB')
    if row.ext in library.LAYERED:raise ValueError('源文件以文件图标显示')
    with Image.open(path) as raw:
        if raw.width*raw.height>60_000_000:raise ValueError('图片超出预览上限')
        raw.draft('RGB',(edge,edge))
        im=ImageOps.exif_transpose(raw)
        im.thumbnail((edge,edge),Image.Resampling.LANCZOS)
        return im.convert('RGBA')


def photoshop():
    for hive in (winreg.HKEY_CURRENT_USER,winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive,r'SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\Photoshop.exe') as key:
                path=Path(winreg.QueryValueEx(key,None)[0].strip('"'))
                if path.is_absolute() and path.name.lower()=='photoshop.exe' and path.is_file():return path
        except OSError:pass
    apps=Path(os.environ['ProgramFiles'])/'Adobe'
    return next((p for p in sorted(apps.glob('Adobe Photoshop */Photoshop.exe'),reverse=True) if p.is_file()),None)


def reveal(path):
    subprocess.Popen([str(Path(os.environ['WINDIR'])/'explorer.exe'),'/select,',str(path)])
