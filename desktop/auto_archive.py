"""Reconcile existing files while the studio is open. The worker never uploads."""
from datetime import datetime, timezone
import hashlib
from app import backup_state as state
from desktop import drive, library_sync
from desktop.cloud import SITE, require_ok

def witness(asset, root):
    item={'id':asset['id']}
    path=asset.get('cloud_path','')
    prefix='/'+drive.ROOT+'/'
    if not root or not path.startswith(prefix) or not asset.get('sha256'):
        return item
    parts=path[len(prefix):].split('/')
    if parts[0] not in drive.ALLOWED:return item
    local=drive.resolve(root,parts,reading=True)
    if not local.is_file():return item
    original=local.stat()
    s1=hashlib.sha1();s256=hashlib.sha256()
    with local.open('rb') as src:
        while chunk:=src.read(1024*1024):
            s1.update(chunk);s256.update(chunk)
    now=local.stat()
    if (now.st_size,now.st_mtime_ns)!=(original.st_size,original.st_mtime_ns):
        raise ValueError('原件正在变动，稍后自动重试')
    return {**item,'sha1':s1.hexdigest(),'sha256':s256.hexdigest()}

def reconcile(cloud, root, inventory, snapshot, cancelled, progress, changed_paths=()):
    owner=snapshot['owner']
    def active():return not cancelled.is_set() and cloud.session.get('owner')==owner
    if not active():return '',None
    if root and any(a.stamp and (not a.remote or library_sync.changed_export(a)) for a in inventory):
        library_sync.register(cloud,root,inventory,snapshot)
        if not active():return '',None
        snapshot=cloud.snapshot()
    headers=lambda:cloud.headers(render=True)
    ready=require_ok(cloud.http.get(SITE+'/api/backup/readiness',headers=headers(),timeout=40)).json()
    if ready.get('connected') is not True:return state.WAITING,snapshot
    receipts=state.latest(snapshot.get('events',[]))
    today=datetime.now(timezone.utc).date().isoformat()
    pending=[]
    given_up=tuple('/'+drive.ROOT+'/'+name+'/' for name in drive.RETIRED)
    for a in snapshot.get('assets',[]):
        if str(a.get('cloud_path','')).startswith(given_up):continue      # indexed long ago under a folder no longer kept
        proof=receipts.get(a['id'],{})
        if (state.status_for(a,receipts)!=state.MATCH or proof.get('created_at','')[:10]!=today
                or a.get('cloud_path') in changed_paths):
            pending.append(a)
    retry=False
    for start in range(0,len(pending),4):
        if not active():return '',None
        items=[]
        for a in pending[start:start+4]:
            if not active():return '',None
            try:items.append(witness(a,root))
            except (ValueError,OSError):
                retry=True
        if not items:continue
        results=require_ok(cloud.http.post(SITE+'/api/backup/check',headers=headers(),json=items,timeout=300)).json()
        if {r['id'] for r in results['items']}!={r['id'] for r in items}:raise ValueError('核对结果不完整')
        retry=retry or any(r.get('retry') for r in results['items'])
        progress(f'正在核对服务器原件　{start+len(items)} / {len(pending)}')
    if not active():return '',None
    return ('部分文件稍后自动重试' if retry else '服务器原件核对完成'),cloud.snapshot() if pending else snapshot

