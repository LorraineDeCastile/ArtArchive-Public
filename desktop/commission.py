"""Import one commissioned character from a user-selected Drive folder."""
from pathlib import Path
from tempfile import mkstemp
import mimetypes
import os
import re
import shutil

from desktop import drive
from desktop.cloud import SUPABASE, CloudError
from desktop.psd_import import catalog, original
from desktop.psd_import.archive import digest, mounted, write_json
from desktop.psd_import.index import Index, path_fields
import httpx

BUCKETS = ('1.psd', '2.创作记录', '3.交付物件', '4.商业授权档案')
PENDING = '待确认'
IGNORE = '留在云端'
EXTENSIONS = ('.psd', '.png', '.jpg', '.jpeg', '.webp', '.tif', '.tiff', '.pdf',
              '.xlsm', '.xlsx', '.doc', '.docx', '.zip', '.7z')


def suggestion(filename):
    suffix = Path(filename).suffix.lower()
    if suffix not in EXTENSIONS:
        return IGNORE
    if suffix in ('.pdf', '.docx', '.doc') and re.search('合同|合约|合約|授权|授權', filename):
        return BUCKETS[3]
    if suffix == '.psd':
        return BUCKETS[0]
    if re.search('草[图圖]|[线線]稿|粗色|[进進]度|[反回]馈|意[见見]', filename):
        return BUCKETS[1]
    return PENDING


def profile_key(cloud, link):
    folder, _ = catalog.folder_link(link)
    return 'commission-' + cloud.session['owner'] + '-' + folder


def remembered(cloud, link):
    """What this computer remembers of the source, with the role's project directory as it is named now."""
    profile = cloud.store.get(profile_key(cloud, link), {}) or {}
    role, root = profile.get('role'), drive.locate()
    if root and isinstance(role, (list, tuple)) and len(role) == 3:
        profile['role'] = [drive.renames(root).get(role[0], role[0]), *role[1:]]
    return profile


def preview(cloud, link):
    profile = remembered(cloud, link)
    rows = list(catalog.files(*catalog.folder_link(link), extensions=EXTENSIONS))
    for r in rows:
        memory = profile.get('files', {}).get(r['id'], {})
        r['bucket'] = memory.get('bucket', suggestion(r['file']))
    return profile, rows


def directory(root, project, number, name):
    if not re.fullmatch('[0-9]{3}', number) or not all(map(drive.safe_part, (project, name))):
        raise ValueError('请填写项目、三位编号和角色姓名')
    dest = drive.resolve(root, [drive.ROLES, project, number + name])
    if dest.parent.is_dir():
        from desktop.library import role_folder
        from desktop.psd_import.archive import namekey
        for sibling in dest.parent.iterdir():
            if sibling == dest or not sibling.is_dir():
                continue
            other_name, other_code = role_folder(sibling.name)
            if other_code == number or namekey(other_name) == namekey(name):
                raise ValueError('本机项目已有同名或同编号目录：'+sibling.name)
    return dest


def place(root, folder, filename, source, sha, size):
    if not drive.safe_part(filename):
        raise ValueError('文件名不适用于本机归档')
    dest = drive.resolve(root, [*folder.relative_to(root).parts, filename])
    for other in folder.iterdir():
        if drive.safe_part(other.name) and not drive.linked(other) and other.is_file():
            if other.stat().st_size == size and digest(other) == sha:
                return other, '已跳过'
    if dest.exists():
        dest = drive.resolve(root, [*folder.relative_to(root).parts, dest.stem+'__'+sha[:16]+dest.suffix])
    if dest.exists():
        raise ValueError('目标版本名已存在，需核对')
    fd, temp_name = mkstemp(dir=folder, prefix='.aa-import-', suffix='.part')
    tmp = Path(temp_name)
    try:
        with os.fdopen(fd,'wb') as stream, source.open('rb') as src:
            shutil.copyfileobj(src,stream,1024*1024)
            stream.flush()
            os.fsync(stream.fileno())
        if tmp.stat().st_size != size or digest(tmp) != sha:
            raise ValueError('挂载盘原件回读校验失败')
        os.rename(tmp, dest)  # Windows refuses to replace an existing destination.
        if dest.stat().st_size != size or digest(dest) != sha:
            raise ValueError('归档文件回读校验失败')
    finally:
        tmp.unlink(missing_ok=True)
    return dest, '已归档'


def index_asset(idx, person, path, row):
    fields = dict(path_fields(path), sha256=row['sha256'], bytes=row['size'], character_id=person['id'])
    select = 'id,' + ','.join(fields)
    query = dict(pc_file_id=fields['pc_file_id'])
    old = idx.find('assets', select, **query)
    if old:
        if any(old[k] != v for k,v in fields.items()):
            raise ValueError('数据库已有不同的原件记录')
    else:
        kind = dict(zip(BUCKETS, ('源文件','创作记录','交付物件','商业授权档案')))[row['bucket']]
        idx.create('assets', dict(fields, kind=kind, original_name=row['file'], cloud_name=path.name,
                   source='Google Drive', mime=mimetypes.guess_type(path.name)[0] or 'application/octet-stream'))
    checked = idx.find('assets', select, **query)
    if not checked or any(checked[k] != v for k,v in fields.items()):
        raise ValueError('索引回读失败，请重新扫描')


def archive(cloud, link, project, number, name, rows, stage=None):
    root = mounted()
    role = directory(root, project, number, name)
    key = profile_key(cloud, link)
    profile = remembered(cloud, link)
    identity = [project, number, name]
    if profile.get('role', identity) != identity:
        raise ValueError('此来源已绑定其他角色')
    idx = Index(cloud, SUPABASE)
    pr = idx.find('projects', 'id,name', name=project) or idx.create('projects', dict(name=project))
    who = idx.find('characters', 'id,name,code', project_id=pr['id'], name=name)
    by_code = idx.find('characters', 'id,name,code', project_id=pr['id'], code=number)
    if (who and who['code'] not in ('',number)) or (by_code and by_code['name'] != name):
        raise ValueError('项目内已存在不同的编号或角色名')
    who = (idx.change('characters',who,dict(code=number)) if who else
           idx.create('characters', dict(project_id=pr['id'], name=name, code=number)))
    for b in BUCKETS:
        drive.resolve(root, [*role.relative_to(root).parts,b]).mkdir(parents=True, exist_ok=True)
    report_dir = cloud.store.root/'commissions'/key
    report_dir.mkdir(parents=True, exist_ok=True)
    stage = stage or cloud.store.workspace/'commissions'/key/'downloads'
    stage.mkdir(parents=True, exist_ok=True)
    profile['role'] = identity
    memory = profile.setdefault('files', {})
    write_json(report_dir/'mapping.json', [dict(file=r['file'],bucket=r['bucket']) for r in rows])
    cloud.store.set(key,profile)
    results = []
    for row in rows:
        bucket = row['bucket']
        result = dict(file=row['file'],bucket=bucket,status=PENDING)
        results.append(result)
        try:
            old = memory.setdefault(row['id'], {})
            old['bucket'] = bucket
            if bucket in (PENDING, IGNORE):
                result['status'] = bucket
                continue
            if bucket not in BUCKETS or Path(row['file']).suffix.lower() not in EXTENSIONS:
                raise ValueError('不支持的归档项目')
            if not row.get('revision'):
                row['revision'],row['size'] = catalog.revision(row)
            suffix = Path(row['file']).suffix.lower()
            sha = row.get('sha256') or (old.get('sha256') if row['revision']==old.get('revision') else '')
            row['sha256'] = sha or ''
            prior = old.get('filename','')
            path = drive.resolve(root,[*role.relative_to(root).parts,bucket,prior]) if drive.safe_part(prior) else None
            if path and path.is_file() and sha and path.stat().st_size==row['size'] and digest(path)==sha:
                status = '已跳过'
            else:
                sha = original.download(row,stage,suffix)
                if not row['sha256'] and catalog.revision(row)!=(row['revision'],row['size']):
                    raise ValueError('下载期间云端版本变化')
                row['sha256'] = sha
                path,status = place(root,role/bucket,row['file'],stage/(sha+suffix),sha,row['size'])
            result['path'] = str(path)
            index_asset(idx,who,path,row)
            old.update(filename=path.name,revision=row['revision'],sha256=sha)
            result.update(status=status,sha256=sha)
            (stage/(sha+suffix)).unlink(missing_ok=True)
        except (ValueError, OSError, CloudError, RuntimeError, httpx.RequestError) as exc:
            result.update(status='失败',reason=str(exc)[:180])
        finally:
            cloud.store.set(key,profile)
            write_json(report_dir/'result.json',results)
    return results
