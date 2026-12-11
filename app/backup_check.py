"""Server-side, read-only reconciliation with the owner's US pCloud folder."""
from hashlib import sha256
from pathlib import PurePosixPath
import re
from fastapi import HTTPException
from .services import ROOT_PATH, INBOX_NAME, MAINTENANCE, private_owned

from .backup_state import MATCH, MISSING, DIFFERENT, INDEX_ONLY

def scoped_object(pc, asset, folders):
    ref = asset['pc_file_id']
    path = asset.get('cloud_path') or ''
    if '/' not in path and ref.isdigit():
        path = ROOT_PATH + '/' + INBOX_NAME + '/' + path
    rel = path.removeprefix(ROOT_PATH + '/')
    parts = rel.split('/')
    if (path == rel or parts[0] in MAINTENANCE
            or any(not name or name in ('.','..') or '\\' in name for name in parts)):
        raise HTTPException(403, '文件超出专用档案目录')
    if ref.startswith('drive:') and ref != 'drive:' + sha256(rel.encode()).hexdigest():
        raise HTTPException(403, '文件与已登记路径不符')
    if ROOT_PATH not in folders:
        folders[ROOT_PATH] = pc.root_meta()
    parent = folders[ROOT_PATH]
    current = ROOT_PATH
    for i, name in enumerate(parts):
        member = next((m for m in parent.get('contents', []) if m.get('name') == name
                       and private_owned(m) and str(m.get('parentfolderid')) == str(parent['folderid'])), None)
        if member is None:
            return None
        current += '/' + name
        if i == len(parts)-1:
            if member.get('isfolder') or (not ref.startswith('drive:') and ref != str(member.get('fileid'))):
                return None
            return member
        if not member.get('isfolder'):
            return None
        if current not in folders:
            child = pc.call('listfolder', {'path':current, 'noshares':1})['metadata']
            if not private_owned(child) or any(str(child.get(k)) != str(member.get(k)) for k in ('name','folderid','parentfolderid')):
                raise HTTPException(403, '目录归属发生变化')
            folders[current] = child
        parent = folders[current]

def check(pc, asset, folders, local_sha256='', local_sha1=''):
    member = scoped_object(pc, asset, folders)
    if not member:
        return MISSING
    if int(member['size']) != asset['bytes']:
        return DIFFERENT
    digest = asset.get('sha256')
    if local_sha256 and digest and local_sha256 != digest:
        return DIFFERENT
    baseline = asset.get('sha1') or (local_sha1 if local_sha256 and local_sha256 == digest else '')
    if baseline and re.fullmatch('[0-9a-f]{40}', baseline):
        reply = pc.call('checksumfile', {'fileid':str(member['fileid'])})
        meta = reply.get('metadata', {})
        if not private_owned(meta) or any(meta.get(k) != member.get(k) for k in ('fileid','hash','size','parentfolderid','name')):
            return DIFFERENT
        return MATCH if reply.get('sha1') == baseline else DIFFERENT
    if not digest:
        return INDEX_ONLY
    # Without a local SHA-1, compare the original SHA-256 against the provider bytes.
    provider = {**asset, 'pc_file_id':str(member['fileid']), 'pc_hash':str(member['hash'])}
    remote_digest, _ = pc.content_hashes(provider, pc.verify_limit)
    return MATCH if remote_digest == digest else DIFFERENT

