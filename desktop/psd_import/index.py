"""Index verified files through the ArtArchive desktop client's signed-in RLS session."""
import argparse
import hashlib
import json
import os
import sys
from pathlib import Path
from .archive import mounted,series_dir,SERIES,namekey,write_json
from desktop import drive
from .archive import digest

class Index:
    def __init__(self, client, endpoint):
        self.client=client
        self.owner=client.session['owner']
        self.base=endpoint+'/rest/v1/aa_'

    def call(self, method, table, params, data=None):
        headers=self.client.headers()
        headers['Prefer']='return=representation'
        response=self.client.http.request(method,self.base+table,params=params,headers=headers,json=data)
        if not response.is_success:
            raise RuntimeError(f'{table}: HTTP {response.status_code}')
        return response.json()

    def find(self, table, fields, **filters):
        params={'owner':'eq.'+self.owner,'select':fields,'limit':2}
        params.update({k:'eq.'+str(v) for k,v in filters.items()})
        rows=self.call('GET',table,params)
        if len(rows)>1: raise ValueError('数据库记录有歧义')
        return rows[0] if rows else None

    def change(self, table, row, fields):
        values={k:v for k,v in fields.items() if row.get(k)!=v}
        if values:
            updated=self.call('PATCH',table,{'owner':'eq.'+self.owner,'id':'eq.'+row['id']},values)
            if len(updated)!=1: raise ValueError('数据库更新未确认')
            return updated[0]
        return row

    def create(self, table, fields):
        rows=self.call('POST',table,{},dict(fields,owner=self.owner))
        if len(rows)!=1: raise ValueError('数据库新增未确认')
        return rows[0]

def path_fields(path):
    relative=path.relative_to(mounted()).as_posix()
    return {'cloud_path':'/'+drive.ROOT+'/'+relative,
            'pc_file_id':'drive:'+hashlib.sha256(relative.encode()).hexdigest()}

def migrate_existing(idx,project,oldfolder,r):
    if not oldfolder or oldfolder==r['folder']: return 0
    parent=series_dir()
    oldprefix=path_fields(parent/oldfolder)['cloud_path']+'/'
    rows=idx.call('GET','assets',{'owner':'eq.'+idx.owner,'cloud_path':'like.'+oldprefix+'*',
                                  'select':'id,cloud_path,pc_file_id,bytes,sha256,character_id','limit':1000})
    if len(rows)==1000: raise ValueError('旧档案路径需分页核对')
    for record in rows:
        if not record['cloud_path'].startswith(oldprefix): continue
        rel=Path(record['cloud_path'][len(oldprefix):])
        path=parent/r['folder']/rel
        if rel.is_absolute() or '..' in rel.parts or not path.is_file() or path.stat().st_size!=record['bytes'] or digest(path)!=record['sha256']:
            raise ValueError('旧文件迁移校验失败')
        fields=path_fields(path)
        if not str(record['pc_file_id']).startswith('drive:'): fields.pop('pc_file_id')
        idx.change('assets',record,fields)
    return len(rows)

