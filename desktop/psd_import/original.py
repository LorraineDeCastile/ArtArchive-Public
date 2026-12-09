"""Resume large originals from Google's official shared-file download endpoint."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import time
from urllib.parse import urlencode
from urllib.request import Request,urlopen,HTTPRedirectHandler,build_opener
import secrets
from .archive import digest

class SafeRedirect(HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        redirected=super().redirect_request(req,fp,code,msg,headers,newurl)
        if redirected: redirected.remove_header('Authorization')
        return redirected

def section(row,start,end):
    size=row['size']
    for attempt in range(12):
        extra=secrets.randbelow(262143)+1 if attempt else 0
        first=max(0,start-extra)
        last=min(size-1,end+extra)
        token=os.environ.get('GOOGLE_DRIVE_ACCESS_TOKEN')
        headers={'Range':f'bytes={first}-{last}','Accept-Encoding':'identity'}
        if token:
            url='https://www.googleapis.com/drive/v3/files/'+row['id']+'?alt=media&supportsAllDrives=true'
            headers['Authorization']='Bearer '+token
        else:
            url='https://drive.usercontent.google.com/download?'+urlencode({
                'id':row['id'],'resourcekey':row.get('key',''),'export':'download','confirm':'t','part':str(first),'end':str(last),'request':str(time.time_ns())})
        try:
            with build_opener(SafeRedirect()).open(Request(url,headers=headers),timeout=100) as response:
                if response.status!=206 or response.headers.get('Content-Range')!=f'bytes {first}-{last}/{size}':
                    raise ValueError('Google 未返回正确的原件范围')
                data=response.read(last-first+2)
                if len(data)!=last-first+1: raise ValueError('Google 分段长度不符')
                return data[start-first:end-first+1]
        except Exception:
            if attempt==11: raise
            time.sleep(min(attempt+1,3))

def download(row,stage, suffix=".psd"):
    if not re.fullmatch(r"\.[a-z0-9]{1,8}",suffix): raise ValueError("无效后缀")
    sha=row['sha256']
    target=stage/(sha+suffix) if sha else None
    from hashlib import sha256
    stamp=sha256((row['id']+':'+row['revision']).encode()).hexdigest()
    part=stage/(stamp+'.part')
    size=row['size']
    if target and target.exists() and target.stat().st_size==size and digest(target)==sha: return sha
    pos=part.stat().st_size if part.exists() else 0
    chunk=8*1024*1024
    with ThreadPoolExecutor(max_workers=5) as pool:
        while pos<size:
            starts=range(pos,min(pos+5*chunk,size),chunk)
            jobs=[pool.submit(section,row,s,min(size-1,s+chunk-1)) for s in starts]
            with part.open('ab') as f:
                for job in jobs:
                    data=job.result()
                    if not pos and suffix=='.psd' and data[:6]!=b'8BPS\x00\x01': raise ValueError('PSD 签名不符')
                    f.write(data)
                    pos+=len(data)
    computed=digest(part)
    if part.stat().st_size!=size or (sha and computed!=sha):
        part.unlink()
        raise ValueError('Google 原件 SHA-256 或长度不符')
    with part.open('rb') as f:
        valid=suffix!='.psd' or f.read(6)==b'8BPS\x00\x01'
    if not valid:
        part.unlink()
        raise ValueError('PSD 签名不符')
    part.replace(stage/(computed+suffix))
    return computed
