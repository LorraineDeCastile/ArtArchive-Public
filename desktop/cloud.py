"""Supabase handles identity and RLS. Only file and OAuth operations use Render."""
import json
import ssl
from threading import RLock
import time
from pathlib import Path
import os
from desktop import drive, drive_index

import certifi
import httpx

SITE = os.getenv('ARTARCHIVE_DESKTOP_API', 'https://artarchive.example.invalid').rstrip('/')
SUPABASE = os.getenv('ARTARCHIVE_DESKTOP_SUPABASE', 'https://supabase.example.invalid').rstrip('/')
VERSION = '0.5.1'
COLUMNS = {
    'projects': 'id,name,created_at',
    'characters': 'id,project_id,name,code,aliases,created_at',
    'assets': 'id,pc_file_id,cloud_path,character_id,original_name,kind,source,device,bytes,sha256,original_time,created_at,note,mime',
    'events': 'id,details,asset_id,character_id,event_type,source,original_name,original_time,created_at',
    'records': 'id,asset_id,line_no,source_time,role,body,session_key,record_key,created_at',
}


class CloudError(Exception):
    pass


def desktop_http():
    # Windows may trust a local issuer absent from the bundled Mozilla roots.
    context = ssl.create_default_context()
    context.load_verify_locations(cafile=certifi.where())
    return httpx.Client(verify=context, timeout=httpx.Timeout(35, connect=12), follow_redirects=False)


def network_message(error):
    cause = error
    while cause is not None:
        if isinstance(cause, ssl.SSLCertVerificationError):
            return '无法验证服务的 HTTPS 证书，请检查 Windows 系统时间和网络证书。'
        cause = cause.__cause__
    if isinstance(error, httpx.TimeoutException):
        return '连接云端超时，请稍后重试。'
    return '未能连接云端，请检查网络或代理后重试。'


def require_ok(response):
    if response.is_success:
        return response
    if response.status_code in (401, 403):
        raise CloudError('登录失效或没有访问权限，请重新登录。')
    try:
        detail = response.json().get('detail')
    except ValueError:
        detail = None
    raise CloudError(detail[:220] if isinstance(detail, str) else f'云端请求失败（HTTP {response.status_code}）')


class Cloud:
    def __init__(self, store, client=None):
        self.auth_lock=RLock()
        self.store = store
        self.http = client or desktop_http()
        self.session = store.get('session', {}, credential=True) or {}
        self.public = ''

    def configuration(self):
        if self.public:
            return self.public
        config = Path(__file__).with_name('public-config.json')
        key = os.getenv('ARTARCHIVE_DESKTOP_PUBLISHABLE_KEY', '')
        if key:
            value = {'url': SUPABASE, 'publishable_key': key}
        elif config.is_file():
            value = json.loads(config.read_bytes())
        else:
            value = require_ok(self.http.get(SITE+'/api/desktop/bootstrap')).json()
        if value.get('url') != SUPABASE or not value.get('publishable_key','').startswith('sb_publishable_'):
            raise CloudError('Supabase 公共连接配置无效')
        self.public = value['publishable_key']
        return self.public

    def save_session(self, result, expected=None):
        user = result['user']
        if not user.get('id') or (expected and user['id'] != expected):
            raise CloudError('登录身份与本地档案不一致')
        fresh = dict(owner=user['id'], email=user.get('email',''), access=result['access_token'],
                     refresh=result['refresh_token'], expires=time.time()+int(result.get('expires_in', 3600)))
        self.store.set('session', fresh, credential=True)
        self.session = fresh

    def login(self, email, password):
        if self.session:
            raise CloudError('请先退出当前账户')
        response = self.http.post(SUPABASE+'/auth/v1/token', params={'grant_type':'password'},
                                  headers={'apikey': self.configuration()}, json={'email':email,'password':password})
        if response.status_code in (400, 401, 403):
            raise CloudError('邮箱或密码不正确，或账号尚未确认')
        result = require_ok(response).json()
        self.store.clear()
        self.save_session(result)

    def access(self, force=False):
        with self.auth_lock:
            return self._access(force)

    def _access(self, force):
        if not self.session:
            raise CloudError('请先登录')
        if force or self.session['expires'] < time.time()+90:
            response = self.http.post(SUPABASE+'/auth/v1/token', params={'grant_type':'refresh_token'},
                                      headers={'apikey':self.configuration()}, json={'refresh_token':self.session['refresh']})
            self.save_session(require_ok(response).json(), self.session['owner'])
        return self.session['access']

    def headers(self, render=False):
        result = {'Authorization': 'Bearer '+self.access()}
        if render:
            result['Origin'] = SITE
        else:
            result['apikey'] = self.configuration()
        return result

    def logout(self):
        old = self.session
        self.session = {}
        self.store.clear(logout=True)
        if old:
            try:
                response = self.http.post(SUPABASE+'/auth/v1/logout',params={'scope':'local'},
                    headers={'apikey':self.configuration(), 'Authorization':'Bearer '+old['access']},timeout=5)
                return response.is_success
            except (httpx.HTTPError, CloudError):
                return False
        return True

    def snapshot(self):
        tables = {}
        for table, columns in COLUMNS.items():
            rows = []
            params = {'select':columns,'owner':'eq.'+self.session['owner'],'order':'id.asc','limit':250}
            while True:
                response = self.http.get(SUPABASE+'/rest/v1/aa_'+table,params=params,headers=self.headers())
                page = require_ok(response).json()
                rows.extend(page)
                if len(rows)>50000:
                    raise CloudError('此表超过单机索引上限，已保留上次完整缓存')
                if len(page)<250:
                    break
                params['id'] = 'gt.'+page[-1]['id']
            tables[table] = rows
        tables['owner'] = self.session['owner']
        tables['synced'] = time.time()
        self.store.set('snapshot', tables)
        return tables

    def create(self, table, values):
        if table not in ('projects','characters'):
            raise ValueError('无效分类')
        response = self.http.post(SUPABASE+'/rest/v1/aa_'+table,
                        headers={**self.headers(),'Prefer':'return=minimal'},json=values)
        require_ok(response)

    def upload(self, name, content, fields, sha256):
        root=drive.locate()
        if root:
            return drive_index.save(self,root,name,content,fields,sha256)
        if os.environ.get('ARTARCHIVE_PORTABLE_VERSION'):
            raise CloudError('请先登录本机 pCloud Drive 并等待专用档案库就绪')
        status=require_ok(self.http.get(SITE+'/api/status',headers=self.headers(True))).json()
        if status.get('archive_root')!='/'+drive.ROOT or not status.get('pcloud_scope_verified'):
            raise CloudError('请挂载已配置的 pCloud Drive 档案库；专用目录 API 尚未就绪')
        # Server verifies the approved pCloud folder, content and ownership once more.
        response = self.http.post(SITE+'/api/upload',headers=self.headers(render=True),
                          files={'file':(name,content,'application/octet-stream')},data=fields,timeout=200)
        result = require_ok(response).json()
        if result['asset'].get('sha256') != sha256:
            raise CloudError('云端返回的 SHA-256 不匹配，本机未登记完成')
        return result

    def file_bytes(self, asset, limit):
        if asset.get('pc_file_id','').startswith('drive:'):
            return drive.read(drive.locate(),asset,limit)
        if asset['bytes'] > limit:
            raise CloudError('图片超过本地预览限制')
        chunks = bytearray()
        with self.http.stream('GET', SITE+'/api/assets/'+asset['id']+'/file',headers=self.headers(True),timeout=90) as r:
            if not r.is_success:
                r.read()
                require_ok(r)
            for chunk in r.iter_bytes(65536):
                chunks.extend(chunk)
                if len(chunks)>limit:
                    raise CloudError('图片超过本地预览限制')
        from hashlib import sha256
        if len(chunks)!=asset['bytes'] or (asset.get('sha256') and sha256(chunks).hexdigest()!=asset['sha256']):
            raise CloudError('云端图片校验未通过')
        return bytes(chunks)

