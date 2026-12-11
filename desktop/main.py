import json
import msvcrt
import os
from pathlib import Path
import sys
import tempfile
import tkinter as tk
from desktop import drive
_archive = drive.settle()      # which names the archive on this computer uses: before the rest of the program is loaded
if _archive is not None and not drive.LEGACY:
    from desktop import arrangement as _arrangement
    if _arrangement.due(_archive):      # begun and interrupted on some computer: finished before anything is read or written
        _arrangement.run(_archive)
from desktop.cloud import Cloud, SUPABASE, VERSION
from desktop.store import Store
from desktop.ui import Studio, PAGES


def smoke(path):
    # Independent Windows acceptance fixture. Never opens the real profile or network.
    with tempfile.TemporaryDirectory() as tmp:
        store=Store(Path(tmp))
        session={'owner':'fixture','email':'offline@example.invalid'}
        store.set('session',session,credential=True)
        store.set('snapshot',{'owner':'fixture','projects':[{'id':'p','name':'离线样本'}]})
        root=tk.Tk()
        app=Studio(root,Cloud(store),online=False)
        root.update()
        assert app.desk and len(app.desk.catalog.roster)==108
        from desktop import history,evidence
        from desktop.lightbox import Lightbox
        from PIL import Image
        from desktop.workbench import original
        sample=Path(tmp)/'history';sample.mkdir()
        Image.new('RGB',(160,90),'#345c57').save(sample/'fixture.png')
        inputs=[{'type':'session_meta','payload':{'id':'sample'}},
                {'type':'response_item','timestamp':'2026-12-01T12:31:42Z','payload':
                 {'type':'message','role':'user','content':[{'type':'input_text','text':'林冲 提示词'},
                  {'type':'input_image','image_url':'fixture.png'}]}}]
        (sample/'rollout-test.jsonl').write_text('\n'.join(map(json.dumps,inputs)),encoding='utf-8')
        app.history_batch=history.preview(sample,app.snapshot);app.desk.render()
        row=app.history_batch.rows[0]
        desk=app.desk
        assert len(desk.panes.panes())==3 and row.role=='roster:006'
        desk.switch_mode('迭代')
        import time
        deadline=time.monotonic()+6
        while not app.desk.photos and time.monotonic()<deadline:
            root.update();time.sleep(.02)
        assert app.desk.photos
        assert desk.shown and row.text not in [a.name for a in desk.assets]
        first=desk.shown[0]
        desk.current=first.key;desk.inspect()
        assert '160 × 90' in desk.info.get('1.0','end')
        from desktop import theme
        for name in ('奶油樱粉','专业中性灰',theme.DEFAULT):
            app.choose_theme(name);root.update()
            assert desk.current==first.key and desk.mode.get()=='迭代'
            assert desk.canvas.cget('background')==theme.PALETTES[name].preview
            assert Store(Path(tmp)).pref()['theme']==name
            assert desk.tree.winfo_ismapped() and len(desk.panes.panes())==3
        menu=theme.popup(desk.canvas,[('测试菜单',lambda:None)])
        root.update()
        assert menu.winfo_ismapped() and menu.cget('background')==theme.p.line
        menu.event_generate('<Escape>');root.update()
        assert not menu.winfo_exists()
        store.set_limit(64)
        assert store.pref()['theme']==theme.DEFAULT
        desk.switch_mode('作品');assert desk.shown==[first] and not first.confirmed
        desk.enter_role(first);assert desk.scope==('角色',first.project,first.role) and first in desk.shown
        desk.switch_mode('时间线');assert any(a.records for a in desk.shown)
        desk.switch_mode('迭代')
        assert list(desk.modebuttons)==['作品','全部文件']
        desk.panes.sash_place(0,212,0);root.geometry('990x650');root.update()
        from desktop import file_catalog
        from types import SimpleNamespace
        from pathlib import PurePosixPath
        folders=[drive.ROLES+'/测试项目/'+name for name in ('001_甲','002_乙')]
        entries={}
        for folder in folders:
            for part in reversed([PurePosixPath(folder),*PurePosixPath(folder).parents]):
                if str(part)!='.':entries[str(part)]=file_catalog.Entry(str(part),True,0,0)
            name=folder+'/'+folder.rsplit('_',1)[-1]+'.txt'
            entries[name]=file_catalog.Entry(name,False,0,10)
        browser=desk.files;browser.catalog=file_catalog.Catalog(entries.values());browser.refresh_tree()
        desk.switch_mode('全部文件');root.update()
        for folder in folders*3:
            browser.tree.selection_set('/'+folder);root.update()
            assert browser.cwd==folder and len(browser.drawn)==1
            left,top,right,bottom,rel=browser.drawn[0]
            assert rel.startswith(folder+'/') and browser.hit(SimpleNamespace(x=int((left+right)/2),y=int(top+25)))==rel
            text=[browser.canvas.itemcget(k,'text') for k in browser.canvas.find_all() if browser.canvas.type(k)=='text']
            assert PurePosixPath(rel).name in text
        desk.switch_mode('作品')
        assert evidence.report_bytes([row],app.desk.catalog,'pdf').startswith(b'%PDF')
        assert b'<section>' in evidence.report_bytes([row],app.desk.catalog,'html')
        image=original(row.pictures[0])
        viewer=Lightbox(root,[('A',image),('B',image.copy())])
        root.update();viewer.scale(2)
        assert len(viewer.photos)==2 and viewer.zoom==2
        viewer.destroy()
        desk.switch_mode('全部文件');root.update()
        assert desk.files.frame.winfo_ismapped() and not desk.panes.winfo_ismapped()
        desk.switch_mode('作品');root.update()
        assert desk.panes.winfo_ismapped()
        app.go('原始记录')
        for view in ('图片画廊','108将总览','待确认','创作时间线'):
            app.desk.switch(view);root.update()
            if view=='图片画廊':
                import time
                deadline=time.monotonic()+10
                while (app.busy or not app.desk.photos) and time.monotonic()<deadline:
                    root.update();time.sleep(.02)
                assert len(app.desk.photos)==1
        app.go('项目')
        assert root.winfo_ismapped() and app.tree.item('0','values')[0]=='离线样本'
        for page in PAGES:
            app.go(page)
            root.update()
        app.clear()
        assert store.usage()==0
        store.clear(logout=True)
        root.destroy()
        path.write_text(json.dumps({'windows':sys.getwindowsversion().build,'native_window':True,'offline_snapshot':True,
                         'views':len(PAGES),'purge':True,'preview':True,'report_formats':2,'compare':True,
                         'project_image_home':True,'panes':3,'browse_modes':5}),encoding='utf-8')


def main():
    if len(sys.argv)==3 and sys.argv[1]=='--drive-check':
        report=Path(sys.argv[2])
        mount=drive.locate()
        if not mount or str(mount)!=os.environ.get('ARTARCHIVE_DRIVE_ROOT') or VERSION!=os.environ.get('ARTARCHIVE_PORTABLE_VERSION'):
            raise SystemExit(2)
        smoke(report)
        checks=json.loads(report.read_bytes())
        checks.update(version=VERSION,archive=str(mount),executable=sys.executable)
        runtime = os.getenv('ARTARCHIVE_RUNTIME_ROOT')
        if runtime:
            checks.update(runtime_root=runtime, desktop_cache=str(Path(runtime)/'desktop-cache'))
        checks['temp_directory'] = tempfile.gettempdir()
        report.write_text(json.dumps(checks),encoding='utf-8')
        return
    if len(sys.argv)==3 and sys.argv[1]=='--check-login-service':
        # No user profile or credentials are opened by this packaged transport check.
        with tempfile.TemporaryDirectory() as tmp:
            cloud=Cloud(Store(Path(tmp)))
            with cloud.http as http:
                headers={'apikey':cloud.configuration()}
                settings=http.get(SUPABASE+'/auth/v1/settings',headers=headers)
                settings.raise_for_status()
                response=http.post(SUPABASE+'/auth/v1/token',params={'grant_type':'password'},headers=headers,json={})
                if response.status_code not in (400,422) or not isinstance(response.json(),dict):
                    raise RuntimeError('Unexpected response from the login service')
                Path(sys.argv[2]).write_text(json.dumps({'version':VERSION,'settings':settings.status_code,
                    'empty_login':response.status_code}),encoding='utf-8')
        return
    if len(sys.argv)==3 and sys.argv[1]=='--smoke-test':
        try:
            smoke(Path(sys.argv[2]))
        except Exception as exc:
            Path(sys.argv[2]).write_text(json.dumps({'test_error':type(exc).__name__,'detail':str(exc)}),encoding='utf-8')
            raise SystemExit(1)
        return
    from desktop import preview
    if preview.active():
        # Isolated profile: own lock, settings, cache and synthetic archive; no launcher refresh, no network.
        home=preview.base()
        if os.environ.get('ARTARCHIVE_RUNTIME_ROOT') and not os.environ.get('ARTARCHIVE_PREVIEW_ROOT'):
            from desktop import workspace
            workspace.adopt(home)   # the owner chose another disk: bring the preview's records along
        home.mkdir(parents=True,exist_ok=True)
        with (home/'instance.lock').open('ab+') as lock:
            if lock.tell()==0:lock.write(b'1');lock.flush()
            lock.seek(0)
            try:msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
            except OSError:return
            archive=preview.archive()
            cloud=Cloud(preview.store(Store),client=preview.Offline())
            root=tk.Tk()
            app=Studio(root,cloud,online=False)
            if len(sys.argv)==3 and sys.argv[1]=='--preview-check':
                # Launcher acceptance: report where every preview file lives, then exit.
                from desktop.ui import STYLE_PAGE
                root.update();app.go(STYLE_PAGE);root.update()
                Path(sys.argv[2]).write_text(json.dumps({'preview':True,'build':os.environ.get('ARTARCHIVE_PREVIEW_BUILD',''),
                    'runtime_root':os.environ.get('ARTARCHIVE_RUNTIME_ROOT',''),'profile':str(home),'archive':str(archive),
                    'temp_directory':tempfile.gettempdir(),'executable':sys.executable,
                    'marker':Path(sys.executable).with_name('preview.json').is_file(),
                    'style_library':type(app.desk).__name__=='StyleDesk',
                    'production_archive':(drive.place(archive,drive.SOFTWARE)/drive.COMPONENTS).exists() or any(archive.glob('**/library.id'))}),encoding='utf-8')      # what only the owner's archive has
                root.destroy()
                return
            root.mainloop()
        return
    root_folder=Path(os.environ['LOCALAPPDATA'])/'ArtArchive-Public'/'Desktop'
    root_folder.mkdir(parents=True,exist_ok=True)
    with (root_folder/'instance.lock').open('ab+') as lock:
        if lock.tell()==0:
            lock.write(b'1')
            lock.flush()
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        except OSError:
            from tkinter import messagebox
            messagebox.showinfo('ArtArchive-Public','ArtArchive 已在此 Windows 账户中打开。')
            return
        from desktop.portable.bootstrap import refresh
        if refresh(VERSION) and drive.locate() is not None:
            from desktop import arrangement
            arrangement.ready(drive.locate(),mark=True)      # this computer's shortcut survives the rearrangement
        runtime = os.getenv('ARTARCHIVE_RUNTIME_ROOT') if os.getenv('ARTARCHIVE_PORTABLE_VERSION') == VERSION else None
        cache = Path(runtime) / 'desktop-cache' if runtime else None
        root=tk.Tk()
        app=Studio(root,Cloud(Store(root_folder, cache=cache)))
        root.mainloop()


if __name__=='__main__':
    main()

