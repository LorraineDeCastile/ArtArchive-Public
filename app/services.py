from __future__ import annotations
import os, json, re, secrets
from dataclasses import dataclass
from urllib.parse import urlencode, urlsplit
import httpx
from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException

US_API_HOST='api.pcloud.com'
ROOT_NAME='ArtArchive'
ROOT_PATH='/ArtArchiveData/ArtArchive'
INBOX_NAME='00_待处理导入资料'      # given up with the six folders (2026-12-11): only an archive that still has it takes web uploads
# Folders the program keeps for itself, under today's names and the former ones: never listed, checked or served.
MAINTENANCE=('05_软件程序','06_软件开发档案','08_软件程序','09_软件开发档案')

@dataclass
class Settings:
    base: str; sb: str; anon: str; owner_email: str; key: str; pc_id: str; pc_secret: str; secure: bool; max_mib:int
    max_verify_mib:int=1024
    @classmethod
    def load(cls):
        base_url = os.getenv('PUBLIC_BASE_URL') or os.getenv('RENDER_EXTERNAL_URL') or 'http://127.0.0.1:8000'
        return cls(base_url.rstrip('/'),os.getenv('SUPABASE_URL','').rstrip('/'),os.getenv('SUPABASE_ANON_KEY',''),os.getenv('OWNER_EMAIL','').strip().casefold(),os.getenv('APP_ENCRYPTION_KEY',''),os.getenv('PCLOUD_CLIENT_ID',''),os.getenv('PCLOUD_CLIENT_SECRET',''),os.getenv('COOKIE_SECURE','true').lower()=='true',int(os.getenv('MAX_UPLOAD_MIB','128')),int(os.getenv('MAX_VERIFY_MIB','1024')))
    def configured(self):
        return bool(self.sb and self.anon and self.owner_email and self.key)
    def cipher(self):
        try: return Fernet(self.key.encode())
        except (ValueError,TypeError): raise HTTPException(503,'服务器加密密钥尚未正确配置')
    def encrypt(self, value): return self.cipher().encrypt(value.encode()).decode()
    def decrypt(self, value, ttl=None):
        try: return self.cipher().decrypt(value.encode(),ttl=ttl).decode()
        except (InvalidToken,UnicodeError,AttributeError): raise HTTPException(401,'授权已失效，请重新登录或连接')

class DB:
    def __init__(self,cfg:Settings,token:str): self.cfg,self.token=cfg,token
    @property
    def headers(self): return {'apikey':self.cfg.anon,'Authorization':f'Bearer {self.token}'}
    def call(self,table,method='GET',params=None,data=None,prefer=None):
        headers=self.headers
        if prefer: headers['Prefer']=prefer
        try:
            r=httpx.request(method,self.cfg.sb+'/rest/v1/'+table,params=params,json=data,headers=headers,timeout=30)
            if not r.is_success:
                raise HTTPException(409 if r.status_code==409 else 502,'数据库操作失败，请检查权限、配置或重复记录')
            return r.json() if r.content else []
        except (httpx.HTTPError,ValueError): raise HTTPException(502,'数据库暂时不可用')
    def rows(self,table,**params): return self.call(table,params=params)
    def insert(self,table,data): return self.call(table,'POST',data=data,prefer='return=representation')
    def upsert(self,table,data,on): return self.call(table,'POST',params={'on_conflict':on},data=data,prefer='resolution=merge-duplicates,return=representation')
    def insert_ignore(self,table,data,on): return self.call(table,'POST',params={'on_conflict':on},data=data,prefer='resolution=ignore-duplicates,return=representation')
    def patch(self,table,params,data): return self.call(table,'PATCH',params=params,data=data,prefer='return=representation')
    def all(self,table,**params):
        result=[]; offset=0
        # Bounded pagination; explicit failure instead of silently losing records.
        while True:
            page=self.rows(table,**params,limit=500,offset=offset)
            result.extend(page)
            if len(page)<500: return result
            offset+=len(page)
            if offset>=50000: raise HTTPException(409,'索引超过当前版本的50000条分页保护上限')

def require_host(host):
    if host != US_API_HOST: raise HTTPException(400,'请使用美国区 pCloud 账号')
    return host

def pc_call(host,token,method,params=None,*,files=None):
    host=require_host(host); headers={'Authorization':f'Bearer {token}'} if token else {}
    try:
        if files: r=httpx.post(f'https://{host}/{method}',params=params,headers=headers,files=files,timeout=httpx.Timeout(180,connect=20))
        else: r=httpx.post(f'https://{host}/{method}',data=params or {},headers=headers,timeout=30)
        r.raise_for_status(); d=r.json()
    except (httpx.HTTPError,ValueError): raise HTTPException(502,'pCloud 连接或传输失败')
    if d.get('result')!=0: raise HTTPException(502,f"pCloud 请求失败（错误码 {d.get('result','未知')}）")
    return d

class Cloud:
    def __init__(self,cfg,row):
        self.verify_limit=cfg.max_verify_mib*1024**2
        self.host=require_host(row['host']); self.token=cfg.decrypt(row['token_cipher']); self.root=str(row['root_id']); self.inbox=str(row['inbox_id']); self.uid=str(row['pc_uid'])
    def call(self,method,params=None,**kw): return pc_call(self.host,self.token,method,params,**kw)
    def root_meta(self,recursive=False):
        # Fixed path, never enumerate account root or user-supplied paths.
        if recursive: raise HTTPException(400,'禁止在权限核验前递归读取目录')
        meta=self.call('listfolder',{'path':ROOT_PATH,'noshares':1})['metadata']
        if str(meta.get('folderid'))!=self.root or meta.get('name')!=ROOT_NAME or not str(meta.get('parentfolderid','')).isdigit() or int(meta['parentfolderid'])<=0 or not private_owned(meta):
            raise HTTPException(403,'专用目录已改变或已共享；已停止访问')
        return meta
    def verify_inbox(self):
        root=self.root_meta()
        candidates=[m for m in root.get('contents',[]) if m.get('isfolder') and str(m.get('folderid'))==self.inbox]
        if len(candidates)!=1 or candidates[0].get('name')!=INBOX_NAME or str(candidates[0].get('parentfolderid'))!=self.root or not private_owned(candidates[0]):
            raise HTTPException(403,'网页上传使用的导入目录已取消或已改变；请在桌面软件里把文件导入到角色目录')
    def scoped_files(self):
        root=self.root_meta()
        visited={self.root}; seen=0
        def walk(node,path,depth):
            nonlocal seen
            if depth>64: raise HTTPException(409,'目录层级超过保护上限')
            for m in node.get('contents',[]):
                seen+=1
                if seen>50000: raise HTTPException(409,'扫描达到50000个目录项保护上限')
                if not private_owned(m) or str(m.get('parentfolderid'))!=str(node.get('folderid')): continue
                name=m.get('name','')
                if not isinstance(name,str) or not name or '/' in name or '\\' in name or name in ('.','..'): continue
                if depth==0 and name in MAINTENANCE: continue
                child_path=path+'/'+name
                if m.get('isfolder'):
                    fid=str(m.get('folderid',''))
                    if not fid.isdigit() or fid=='0' or fid in visited: continue
                    visited.add(fid)
                    # Resolve by a path beneath the fixed root, never by an unchecked ID.
                    child=self.call('listfolder',{'path':child_path,'noshares':1})['metadata']
                    if str(child.get('folderid'))!=fid or child.get('name')!=name or str(child.get('parentfolderid'))!=str(node['folderid']) or not private_owned(child):
                        raise HTTPException(403,'子目录已移动或共享；已停止访问')
                    yield from walk(child,child_path,depth+1)
                elif m.get('fileid') is not None: yield {**m,'path':child_path}
        yield from walk(root,ROOT_PATH,0)
    def verify_file(self,asset):
        # Only resolve IDs in the verified private tree. No reads of files moved outside.
        if asset['pc_file_id'].startswith('drive:'):
            from hashlib import sha256
            path=asset.get('cloud_path','')
            relative=path.removeprefix(ROOT_PATH+'/')
            if relative==path or 'drive:'+sha256(relative.encode()).hexdigest()!=asset['pc_file_id']:
                raise HTTPException(403,'Drive 索引不属于专用档案库')
            found=next((m for m in self.scoped_files() if m['path']==path),None)
            if found is None or int(found['size'])!=int(asset['bytes']):
                raise HTTPException(409,'云端尚未找到匹配的 Drive 原件')
            provider_asset={**asset,'pc_file_id':str(found['fileid']),'pc_hash':str(found['hash'])}
            digest,_=self.content_hashes(provider_asset,128*1024**2)
            if digest!=asset.get('sha256'):
                raise HTTPException(409,'Drive 原件与 pCloud 服务端下载不一致')
            return found
        m=next((m for m in self.scoped_files() if str(m.get('fileid'))==asset['pc_file_id']),None)
        if m is None: raise HTTPException(403,'文件已移出专用目录、共享或无法确认归属')
        if str(m.get('hash'))!=str(asset.get('pc_hash')) or int(m.get('size',-1))!=int(asset['bytes']):
            raise HTTPException(409,'云端文件内容已改变；请保留原档并重新检查')
        return m
    def upload(self,f,name):
        self.verify_inbox()
        # Query parameters are sent before multipart file body; no overwrite or partial file.
        d=self.call('uploadfile',{'folderid':self.inbox,'nopartial':1,'renameifexists':1},files={'file':(name,f,'application/octet-stream')})
        m=d['metadata'][0]
        if str(m.get('parentfolderid'))!=self.inbox or not private_owned(m): raise HTTPException(502,'上传返回的目录信息不符合要求')
        return m
    def download_link(self,asset):
        verified=self.verify_file(asset)
        d=self.call('getfilelink',{'fileid':str(verified['fileid'])})
        host=d.get('hosts',[''])[0]; path=d.get('path','')
        # Only pCloud content servers; never follow redirects or arbitrary hosts.
        if not re.fullmatch(r'[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)*\.pcloud\.com',host) or not isinstance(path,str) or not path.startswith('/') or path.startswith('//'):
            raise HTTPException(502,'无法安全验证 pCloud 下载地址')
        return f'https://{host}{path}'

    def content_hashes(self,asset,limit):
        """Stream from the verified private object, without a local persistent copy."""
        import hashlib
        if int(asset['bytes'])>limit: raise HTTPException(413,'文件超过本次内容校验上限')
        url=self.download_link(asset); sha256=hashlib.sha256(); sha1=hashlib.sha1(); total=0
        try:
            with httpx.stream('GET',url,timeout=httpx.Timeout(120,connect=15),follow_redirects=False) as response:
                if response.status_code!=200: raise HTTPException(502,'云端文件校验传输失败')
                for chunk in response.iter_bytes(128*1024):
                    total+=len(chunk)
                    if total>limit or total>int(asset['bytes']): raise HTTPException(409,'云端文件大小发生变化，未保存校验值')
                    sha256.update(chunk);sha1.update(chunk)
        except httpx.HTTPError: raise HTTPException(502,'云端文件校验中断，未保存校验值')
        if total!=int(asset['bytes']): raise HTTPException(409,'云端文件传输不完整，未保存校验值')
        self.verify_file(asset)
        return sha256.hexdigest(),sha1.hexdigest()

def private_owned(meta): return meta.get('ismine') is True and meta.get('isshared') is False

def authorize_url(cfg,state):
    return 'https://my.pcloud.com/oauth2/authorize?'+urlencode({'client_id':cfg.pc_id,'response_type':'code','redirect_uri':cfg.base+'/api/pcloud/callback','state':state})
