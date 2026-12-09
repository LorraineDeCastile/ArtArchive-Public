"""Pure classification, hash, and conservative Codex JSONL extraction."""
from __future__ import annotations
from datetime import datetime, timezone
from pathlib import PurePosixPath
import hashlib, json, re
from typing import BinaryIO

EXTENSIONS = {'.png','.jpg','.jpeg','.webp','.gif','.tif','.tiff','.bmp','.psd','.psb','.clip','.csp','.zip','.jsonl','.json','.txt','.md','.pdf','.html','.svg','.avif','.heic','.mp4','.mov'}
PREVIEWS = {'.png':'image/png','.jpg':'image/jpeg','.jpeg':'image/jpeg','.webp':'image/webp','.gif':'image/gif','.avif':'image/avif','.bmp':'image/bmp'}
KINDS = ['未分类','参考素材','AI迭代','人工标注','人工精修','最终成品','源文件','原始会话','版权存证','其他']
SOURCES = ['手动上传','Codex','ChatGPT','Photoshop','CSP','pCloud扫描','其他']

def clean_name(s: str) -> str:
    s = s.replace('\\','/').split('/')[-1].strip()
    s = re.sub(r'[\x00-\x1f\x7f]', '_', s)
    if s in ('', '.', '..') or len(s.encode()) > 500:
        raise ValueError('文件名无效或过长')
    if s.casefold() in {'auth.json','credentials.json','credential.json','tokens.json','token.json','secrets.json','service_account.json','.env'}:
        raise ValueError('禁止导入常见凭据文件')
    if PurePosixPath(s).suffix.lower() not in EXTENSIONS:
        raise ValueError('暂不支持该文件类型')
    return s

def hash_file(f: BinaryIO, limit: int):
    h, s, total = hashlib.sha256(), hashlib.sha1(), 0
    f.seek(0)
    while chunk := f.read(1024*1024):
        total += len(chunk)
        if total > limit: raise ValueError('超出单文件上传限制')
        h.update(chunk); s.update(chunk)
    f.seek(0)
    return h.hexdigest(), s.hexdigest(), total

def match_character(text: str, characters: list[dict]):
    # All unique matches, no automatic assignment when ambiguous.
    normalized = text.casefold()
    ids = set()
    for c in characters:
        for term in [c['name'], c.get('code',''), *c.get('aliases',[])]:
            term = str(term).strip().casefold()
            if len(term) >= 2 and term in normalized:
                ids.add(c['id']); break
    return (next(iter(ids)) if len(ids)==1 else None, len(ids))

def original_iso(value):
    if not isinstance(value,str) or len(value)>80: return None
    try:
        dt=datetime.fromisoformat(value.replace('Z','+00:00'))
        if dt.tzinfo is None: return None
        return dt.astimezone(timezone.utc).isoformat()
    except ValueError: return None

def extract_codex(f: BinaryIO, max_records=1000, max_bytes=8*1024*1024):
    """Recognized Codex rollout events only. Never reconstruct missing images or messages.
    Raw input is retained separately; excerpt index is bounded and explicitly partial.
    """
    out=[]; report={'lines_seen':0,'recognized':0,'invalid_lines':0,'unrecognized_lines':0,'truncated':False,'attachment_references':0,'session_id':None,'duplicates':0}
    # Without session metadata, isolate the file rather than merging unrelated chats.
    digest=hashlib.sha256()
    f.seek(0)
    for chunk in iter(lambda:f.read(1024*1024),b''): digest.update(chunk)
    session_key='file:'+digest.hexdigest(); occurrences={}; keys=set()
    f.seek(0); total=0
    try:
        while True:
            line=f.readline(min(max_bytes+1, 1024*1024+1))
            if not line: break
            total+=len(line)
            if total>max_bytes or len(line)>1024*1024 or len(out)>=max_records:
                report['truncated']=True; break
            report['lines_seen']+=1
            try: d=json.loads(line)
            except (ValueError,UnicodeError): report['invalid_lines']+=1; continue
            if not isinstance(d,dict): report['unrecognized_lines']+=1; continue
            p=d.get('payload')
            if not isinstance(p,dict): report['unrecognized_lines']+=1; continue
            if d.get('type')=='session_meta' and isinstance(p.get('id'),str) and 0<len(p['id'])<=200 and not out:
                report['session_id']=p['id']; session_key='codex:'+p['id']
            role=None; body=None; attachments=[]
            if d.get('type')=='response_item' and p.get('type')=='message' and p.get('role') in ('user','assistant'):
                role=p['role']; blocks=p.get('content',[]); parts=[]
                if isinstance(blocks,list):
                    for b in blocks:
                        if not isinstance(b,dict): continue
                        if b.get('type') in ('input_text','output_text','text') and isinstance(b.get('text'),str): parts.append(b['text'])
                        elif b.get('type') in ('input_image','output_image','image'):
                            report['attachment_references']+=1
                            attachments.append(image_reference(b.get('image_url') or b.get('url')))
                body='\n'.join(parts)
            elif d.get('type')=='event_msg' and p.get('type') in ('user_message','agent_message'):
                role='user' if p['type']=='user_message' else 'assistant'; body=p.get('message')
                for field in ('images','local_images'):
                    values=p.get(field,[])
                    if isinstance(values,list):
                        report['attachment_references']+=len(values)
                        attachments.extend(image_reference(v) for v in values[:20])
            if not role or not isinstance(body,str) or not body.strip(): report['unrecognized_lines']+=1; continue
            source_time=original_iso(d.get('timestamp'))
            fingerprint=hashlib.sha256(json.dumps([role,source_time,body],ensure_ascii=False).encode()).hexdigest()
            family=d.get('type'); occurrence=(family,fingerprint)
            occurrences[occurrence]=occurrences.get(occurrence,0)+1
            # Merge dual event representations only with an exact original timestamp.
            identity=[fingerprint,occurrences[occurrence],None if source_time else family]
            record_key=hashlib.sha256(json.dumps(identity).encode()).hexdigest()
            if record_key in keys: report['duplicates']+=1; continue
            keys.add(record_key)
            if len(body)>20000: report['truncated']=True; body=body[:20000]
            out.append({'line_no':report['lines_seen'],'source_time':source_time,'role':role,'body':body,'session_key':session_key,'record_key':record_key,'attachments':attachments[:20]})
        report['recognized']=len(out)
    finally: f.seek(0)
    return out,report

def image_reference(value):
    """Index references only. Never open local paths, fetch URLs, or retain base64."""
    if isinstance(value,dict): value=value.get('url')
    if not isinstance(value,str): return {'kind':'unknown'}
    if value.startswith('data:'): return {'kind':'embedded','available':False}
    if value.startswith(('https://','http://')): return {'kind':'remote','available':False}
    return {'kind':'local','reference':value[:1000],'available':False}
