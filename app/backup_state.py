EVENT = 'pCloud 原件核对'
MATCH = '服务器原件已核对'
MISSING = '服务器未找到原件'
DIFFERENT = '文件内容不一致'
INDEX_ONLY = '仅有索引 · 缺少原件指纹'
PENDING = '已在云盘目录 · 等待服务器确认'
UNKNOWN = '已登记 · 等待服务器确认'
WAITING = '等候 pCloud 授权，连接后自动核对'
HELP = '核对专用目录、文件身份、字节数和内容指纹。索引登记或 Drive 写入只表示已记录。'

def latest(events):
    result = {}
    for ev in events:
        if ev.get('event_type') != EVENT:continue
        key = ev['asset_id']
        if key not in result or ev['created_at'] > result[key]['created_at']:result[key] = ev
    return result

def status_for(asset, receipts, on_drive=False):
    ev = receipts.get(asset.get('id'), {})
    proof = ev.get('details') or {}
    if (ev and proof.get('path') == asset.get('cloud_path') and proof.get('bytes') == asset.get('bytes')
            and proof.get('sha256') == asset.get('sha256')):
        return proof.get('result') or UNKNOWN
    return PENDING if on_drive or str(asset.get('pc_file_id','')).startswith('drive:') else UNKNOWN

