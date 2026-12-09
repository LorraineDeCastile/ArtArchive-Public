import base64
import hashlib
import json
from pathlib import Path
import re
import tempfile
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from desktop.cloud import SITE, VERSION, require_ok

CHANNEL = SITE+'/api/desktop/update/'
LIMIT = 100*1024**2


def payload(info):
    return json.dumps({k:info[k] for k in ('version','bytes','sha256')},sort_keys=True,separators=(',',':')).encode('ascii')


def validate(info):
    key = Path(__file__).with_name('update-public.key').read_bytes()
    Ed25519PublicKey.from_public_bytes(key).verify(base64.b64decode(info['signature'],validate=True),payload(info))
    if not re.fullmatch(r'\d{1,4}\.\d{1,4}\.\d{1,4}',info['version']) or not 0 < info['bytes'] <= LIMIT:
        raise ValueError('发布信息无效')
    if not re.fullmatch('[0-9a-f]{64}',info['sha256']):
        raise ValueError('安装包摘要无效')
    return tuple(map(int,info['version'].split('.'))) > tuple(map(int,VERSION.split('.')))


def latest(cloud):
    resp = cloud.http.get(CHANNEL+'manifest.json',headers=cloud.headers(True))
    if resp.status_code==404:
        return None
    info = require_ok(resp).json()
    return info if validate(info) else None


def obtain(cloud, info):
    if not validate(info):
        raise ValueError('此版本已经安装')
    with tempfile.NamedTemporaryFile(suffix='.exe',prefix='ArtArchive-Update-',delete=False) as target:
        path = Path(target.name)
    try:
        digest = hashlib.sha256()
        size = 0
        with path.open('wb') as f, cloud.http.stream('GET',CHANNEL+'ArtArchive-Setup.exe',headers=cloud.headers(True),timeout=120) as r:
            r.raise_for_status()
            for chunk in r.iter_bytes(65536):
                size += len(chunk)
                if size > info['bytes']:
                    raise ValueError('安装包超过声明大小')
                f.write(chunk)
                digest.update(chunk)
        if digest.hexdigest()!=info['sha256'] or size!=info['bytes']:
            raise ValueError('更新包校验失败')
        return path
    except BaseException:
        path.unlink(missing_ok=True)
        raise

