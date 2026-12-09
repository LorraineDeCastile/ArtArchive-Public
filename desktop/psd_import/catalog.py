"""Read folder membership live and identify immutable revisions before downloading."""
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
import json
import os
import re
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

ID = r'[A-Za-z0-9_-]+'
NAME = re.compile(r'^\s*(\d{1,6})[\s_.、－—-]*([\u3400-\u9fff·]+?)(?:[ _.-]+(?:v\d+(?:\.\d+)*|版本\d+|拷[贝貝](?:[ _-]*\d+)?))?\s*\.psd$', re.I)

def folder_link(url):
    p=urlsplit(url.strip())
    match=re.fullmatch(r'/drive/(?:u/\d+/)?folders/('+ID+r')/?',p.path)
    if p.scheme!='https' or p.netloc!='drive.google.com' or not match:
        raise ValueError('请粘贴 Google Drive 文件夹的 HTTPS 分享链接')
    key=parse_qs(p.query).get('resourcekey',[''])[0]
    if key and not re.fullmatch(ID,key): raise ValueError('分享链接的资源参数无效')
    return match[1],key

def read(url,headers=None):
    try:
        with urlopen(Request(url,headers=headers or {}),timeout=35) as r:
            data=r.read(16*1024*1024+1)
        if len(data)>16*1024*1024: raise ValueError('目录过大，请使用授权 Drive API 分页扫描')
        return data.decode('utf8')
    except (HTTPError, URLError, TimeoutError) as exc:
        raise ValueError('无法读取 Google Drive，请检查网络、文件夹链接和读取权限') from exc

class Listing(HTMLParser):
    def __init__(self):
        super().__init__()
        self.items=[]
        self.current=None
        self.title=False
        self.valid=False
        self.more=False
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        classes=(a.get('class') or '').split()
        if 'flip-entries' in classes: self.valid=True
        if 'flip-entry' in classes:
            self.current={'id':a.get('id','').removeprefix('entry-'),'name':'','url':''}
            self.items.append(self.current)
        if self.current is not None and tag=='a' and not self.current['url']: self.current['url']=a.get('href','')
        if 'flip-entry-title' in classes: self.title=True
        if a.get('rel')=='next' or any('load-more' in c for c in classes): self.more=True
    def handle_endtag(self,tag):
        if tag=='div': self.title=False
    def handle_data(self,s):
        if self.title: self.current['name']+=s

def revision(row):
    q=urlencode({'resourcekey':row['key']}) if row.get('key') else ''
    page=read('https://drive.google.com/file/d/'+row['id']+'/view?'+q)
    match=re.search(r'\bitemJson\s*:\s*(?=\[)',page)
    try:
        item=json.JSONDecoder().raw_decode(page,match.end())[0]
        rev=item[34][0][0]
        if item[34][2][0]!=row['id'] or not re.fullmatch(ID,rev): raise ValueError()
        size=int(item[25][2])
        if size<26: raise ValueError()
        return rev,size
    except (AttributeError,IndexError,TypeError,ValueError) as exc:
        raise ValueError('无法核实 Google 文件版本或大小') from exc

def files(folder,key,extensions=('.psd',)):
    token=os.environ.get('GOOGLE_DRIVE_ACCESS_TOKEN')
    stack=[(folder,key)]
    visited=set()
    while stack:
        fid,key=stack.pop()
        if fid in visited: continue
        visited.add(fid)
        if token:
            params={'q':f"'{fid}' in parents and trashed = false",'pageSize':'1000','supportsAllDrives':'true',
                    'includeItemsFromAllDrives':'true','fields':'nextPageToken,incompleteSearch,files(id,name,mimeType,size,sha256Checksum,headRevisionId,resourceKey)'}
            while True:
                page=json.loads(read('https://www.googleapis.com/drive/v3/files?'+urlencode(params),{'Authorization':'Bearer '+token}))
                if page.get('incompleteSearch'): raise ValueError('Google 返回了不完整的目录')
                for f in page['files']:
                    if f['mimeType']=='application/vnd.google-apps.folder': stack.append((f['id'],f.get('resourceKey','')))
                    elif f['name'].lower().endswith(extensions):
                        yield dict(id=f['id'],file=f['name'],sha256=f.get('sha256Checksum',''),revision=f.get('headRevisionId',''),size=int(f.get('size',0)))
                if not page.get('nextPageToken'): break
                params['pageToken']=page['nextPageToken']
        else:
            p=Listing()
            p.feed(read('https://drive.google.com/embeddedfolderview?'+urlencode({'id':fid,'resourcekey':key})))
            if not p.valid or p.more or len(p.items)>=500:
                raise ValueError('无法确认公开目录完整，若为私有或大型目录，请使用有读取权限的 Google Drive API 令牌')
            for f in p.items:
                if not re.fullmatch(ID,f['id']): raise ValueError('Google 文件夹条目无效，请重试')
                url=urlsplit(f['url'])
                subkey=parse_qs(url.query).get('resourcekey',[''])[0]
                if '/folders/' in url.path: stack.append((f['id'],subkey))
                elif f['name'].lower().endswith(extensions):
                    yield dict(id=f['id'],file=f['name'],key=subkey)

def inventory(link,cache):
    items={r['id']:r for r in files(*folder_link(link))}
    def inspect(r):
        match=NAME.fullmatch(r['file'])
        if not match: return None,(r['file'],'无法识别编号或角色姓名')
        try:
            if not r.get('revision'): r['revision'],r['size']=revision(r)
            if not r.get('sha256'):
                old=cache.get(r['id'],{})
                r['sha256']=old.get('sha256','') if old.get('revision')==r['revision'] and old.get('size')==r['size'] else ''
            number=match[1].zfill(3)
            return dict(r,number=number,name=match[2],folder=number+'_'+match[2]),None
        except ValueError as exc: return None,(r['file'],str(exc))
    with ThreadPoolExecutor(max_workers=8) as pool: inspected=list(pool.map(inspect,items.values()))
    return [r for r,_ in inspected if r], [e for _,e in inspected if e]
