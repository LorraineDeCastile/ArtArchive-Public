"""Three-pane studio for artwork, its versions, and provenance."""
from collections import Counter, OrderedDict, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
import base64
import json
from hashlib import sha256
import tkinter as tk
from tkinter import ttk,filedialog,messagebox,simpledialog
from PIL import Image,ImageTk
from threading import Event
from desktop.cloud import VERSION
from queue import SimpleQueue
from app import backup_state
from desktop import arrangement, auto_archive
from desktop import drive, evidence, history, library, library_sync, preview_cache
from desktop.artist import ArtistDesk
from desktop.lightbox import Lightbox
from desktop.file_browser import FileBrowser,size_label
from desktop.file_icons import draw_source
from desktop.role_panel import RolePanel
from desktop.sidebar import SidebarTree

from desktop import theme
MODES=('作品','全部文件')
SORTS=('编号从小到大','编号从大到小')
POOL=ThreadPoolExecutor(max_workers=3,thread_name_prefix='StudioIndex')

def label(parent,text,color=None,size=10,**kw):
    return tk.Label(parent,text=text,anchor='w',bg=parent.cget('bg'),fg=color or theme.p.text,font=('Microsoft YaHei UI',size),**kw)

def btn(parent,text,action):
    return tk.Button(parent,text=text,command=action,bg=theme.p.panel,fg=theme.p.text,activebackground=theme.p.line,activeforeground=theme.p.text,
                     relief='flat',bd=0,padx=8,pady=5,cursor='hand2')

def events_for(records,snapshot,catalog,assets):
    rows=[]
    for r in records:
        pr,name,_=catalog.roles.get(r.role,(r.project_hint or '未分项目','',''))
        rows.append(library.Asset('log:'+r.key,r.tag,pr,name,kind=r.stage,date=r.time,basis='会话时间',
                                  records=[r],status=evidence.state(r)))
    byid={a.remote.get('id'):a for a in assets if a.remote}
    for ev in snapshot.get('events',[]):
        if ev.get('event_type')==backup_state.EVENT:continue
        a=byid.get(ev.get('asset_id'))
        if not a:continue
        rows.append(library.Asset('event:'+ev['id'],ev.get('event_type') or '归档事件',a.project,a.role,a.code,
                    kind=a.kind,date=ev.get('original_time') or ev.get('created_at',''),basis=ev.get('time_basis') or '登记时间',
                    note=a.name,status=a.status,path=a.path))
    return rows

class LibraryDesk(ArtistDesk):
    def __init__(self,app):
        self.app=app;self.frame=tk.Frame(app.body,bg=theme.p.bg);self.frame.pack(fill='both',expand=True)
        self.catalog=history.Catalog(app.snapshot);self.query=tk.StringVar()
        self.mode=tk.StringVar(value='作品')
        self.sort=tk.StringVar(value=SORTS[0]);self.scale=tk.DoubleVar(value=150)
        self.scope=('全部作品',);self.current=None;self.choice={};self.assets=[];self.logs=[]
        self.cache=OrderedDict();self.jobs={};self.failed={};self.shown=[];self.cells=[];self.paint_job=None
        self.stand_ins={};self.by_role={}
        self.visible=[];self.display_photos={}
        self.profile_id=sha256(app.cloud.session['owner'].encode()).hexdigest()[:20]
        self.library_cache='drive-library-v4-'+self.profile_id
        self.root_path=None
        # the index kept from the last run, under the folder names of today
        self.disk=[dict(r,rel=drive.today(r['rel'])) for r in app.store.get(self.library_cache,{}).get('files',[])
                   if isinstance(r.get('rel'),str) and drive.today(r['rel']).split('/')[0] in library.ROOTS]
        self.stop_checks=Event();self.check_job=None;self.check_messages=SimpleQueue()
        self.frame.bind('<Destroy>',lambda e:self.stop_checks.set() if e.widget==self.frame else None,add='+')
        self.check_note=backup_state.HELP;self.changed_paths=set()
        self.advanced=False;self.detail_key=None;self.contribution_view=None
        self.index_job=None;self.last_width=0;self.tree_paths={};self.focus=[]
        self.make_panels()
        self.files=FileBrowser(self)
        self.file_query=''
        self.render()
        if not app.paused:self.frame.after(100,self.start_index)
        self.frame.after(130,self.poll_thumbs)
        def repeat():
            if not self.live():return
            if app.online and not app.paused:
                if drive.locate():self.start_index()
                else:self.start_checks()
            self.frame.after(300000,repeat)
        self.frame.after(300000,repeat)

    def make_panels(self):
        bar=tk.Frame(self.frame,bg=theme.p.panel,padx=9,pady=5);bar.pack(fill='x')
        actions=[('导入创作文件…',self.app.upload),('导入历史创作会话…',self.import_session),('Google Drive PSD 导入…',self.app.google_import),
                ('Google Drive 单角色委托…',self.app.commission_import),
                ('刷新挂载目录',self.start_index),('同步云端索引',self.sync),('导出创作报告…',self.report),
                ('高级设置',lambda:self.app.go('导入与设置'))]
        mb=btn(bar,'资料库 ▾',lambda:theme.popup(mb,actions))
        mb.pack(side='left')
        btn(bar,'◈ 风格库',lambda:self.app.go('风格库')).pack(side='left',padx=4)
        self.menu_button=mb
        monitor=getattr(self.app,'contributions',None)
        # Shown only while an import she asked for here was answered by another computer and she has not looked yet.
        self.news_button=btn(bar,'',self.import_session)
        self.show_news(getattr(monitor,'news',[]))
        btn(bar,'v'+VERSION+' 更新记录',self.app.show_notes).pack(side='left',padx=4)
        if self.app.is_preview:label(bar,'PREVIEW 预览版 · 合成数据',theme.p.accent,9).pack(side='left',padx=10)
        self.app.theme_picker(bar).pack(side='right',padx=3)
        self.search=ttk.Entry(bar,textvariable=self.query,width=21,style='Studio.TEntry')
        self.search.pack(side='right',padx=(6,3))
        label(bar,'全局搜索',theme.p.muted,9).pack(side='right')
        self.query.trace_add('write',lambda *_:self.filter_changed())
        bar2=tk.Frame(self.frame,bg=theme.p.bg,padx=6,pady=4);bar2.pack(fill='x')
        self.modebuttons={}
        for m,icon in zip(MODES,('▦','▱')):
            b=ttk.Button(bar2,text=icon+'  '+m,style='Mode.TButton',command=lambda v=m:self.switch_mode(v));b.pack(side='left',padx=1);self.modebuttons[m]=b
        self.art_controls=tk.Frame(bar2,bg=theme.p.bg);self.art_controls.pack(side='left',fill='x',expand=True)
        field=ttk.Combobox(self.art_controls,textvariable=self.sort,values=SORTS,width=12,state='readonly',style='Studio.TCombobox')
        field.pack(side='left',padx=(6,0));field.bind('<<ComboboxSelected>>',lambda _:self.filter_changed())
        theme.ThumbnailScale(self.art_controls,self.scale,self.relayout).pack(side='right',padx=4)
        label(self.art_controls,'缩略图',theme.p.muted,9).pack(side='right')
        panes=tk.PanedWindow(self.frame,orient='horizontal',bg=theme.p.line,sashwidth=5,bd=0,showhandle=False)
        panes.pack(fill='both',expand=True);self.panes=panes
        left=tk.Frame(panes,bg=theme.p.panel);center=tk.Frame(panes,bg=theme.p.bg);right=tk.Frame(panes,bg=theme.p.panel)
        panes.add(left,minsize=106,width=256,stretch='never');panes.add(center,minsize=220,stretch='always')
        panes.add(right,minsize=146,width=264,stretch='never')
        label(left,'资料库',theme.p.muted,10).pack(anchor='w',padx=11,pady=8)
        self.tree=SidebarTree(left)
        sb=ttk.Scrollbar(left,command=self.tree.yview,style='Studio.Vertical.TScrollbar');sb.pack(side='right',fill='y')
        self.tree.configure(yscrollcommand=sb.set);self.tree.pack(fill='both',expand=True)
        self.tree.bind('<<TreeviewSelect>>',self.navigate)
        self.heading=tk.StringVar();tk.Label(center,textvariable=self.heading,bg=theme.p.bg,fg=theme.p.text,anchor='w',padx=9,pady=6).pack(fill='x')
        self.canvas=tk.Canvas(center,bg=theme.p.preview,highlightthickness=0)
        sc=ttk.Scrollbar(center,command=self.scroll,style='Studio.Vertical.TScrollbar');sc.pack(side='right',fill='y')
        self.canvas.configure(yscrollcommand=sc.set);self.canvas.pack(fill='both',expand=True)
        self.canvas.bind('<Configure>',lambda e:self.relayout())
        self.canvas.bind('<MouseWheel>',lambda e:self.scroll('scroll',-int(e.delta/120)*3,'units'))
        self.canvas.bind('<Button-1>',self.click);self.canvas.bind('<Double-Button-1>',self.double)
        self.canvas.bind('<Button-3>',self.context_menu)
        self.info=tk.Text(right,wrap='word',bg=theme.p.panel,fg=theme.p.text,bd=0,padx=11,pady=9,insertbackground=theme.p.text,
                          font=('Microsoft YaHei UI',10),highlightthickness=0)
        self.poster=tk.Canvas(right,height=160,bg=theme.p.preview,highlightthickness=0);self.poster.pack(fill='x')
        self.poster.bind('<Double-Button-1>',lambda _:self.open_current())
        self.edit_button=btn(right,'编辑分类和备注',self.edit_asset);self.edit_button.pack(side='bottom',fill='x')
        info_scroll=ttk.Scrollbar(right,command=self.info.yview,style='Studio.Vertical.TScrollbar')
        info_scroll.pack(side='right',fill='y');self.info.configure(yscrollcommand=info_scroll.set)
        self.info.tag_configure('title',foreground=theme.p.text,font=('Microsoft YaHei UI',11,'bold'))
        self.info.tag_configure('field',foreground=theme.p.muted,font=('Microsoft YaHei UI',9))
        self.info.pack(fill='both',expand=True)
        self.role_panel=RolePanel(right,self)

    def start_index(self):
        if self.index_job:return
        if not self.app.online and not getattr(self.app,'test_mount',None):return
        root=getattr(self.app,'test_mount',None) or drive.locate()
        self.root_path=root
        if not root:
            self.app.status.set('Drive 未挂载 · 浏览本机上次的索引')
            if self.app.online:self.start_checks()
            return
        self.app.status.set('正在核对已授权的美术目录…')
        def read(prior=self.disk):
            # A rearrangement another computer began, or an old program's leftover: finished before anything is read.
            if not drive.LEGACY and not self.app.is_preview and arrangement.due(root):arrangement.run(root)
            return library.scan(root,prior)
        self.index_job=POOL.submit(read)
        def ready():
            if not self.live():return
            if not self.index_job.done():self.frame.after(100,ready);return
            job,self.index_job=self.index_job,None
            try:
                prior={r['rel']:(r['size'],r['stamp']) for r in self.disk}
                self.disk,issues=job.result()
                self.changed_paths.update('/'+drive.ROOT+'/'+r['rel'] for r in self.disk
                                          if r['rel'] in prior and prior[r['rel']]!=(r['size'],r['stamp']))
                self.app.store.set(self.library_cache,{'files':self.disk})
            except (ValueError,OSError) as exc:
                self.app.status.set(library.problem_text(exc));return
            self.failed.clear()
            self.render()
            self.app.status.set(f'挂载目录已索引 {len(self.disk)} 个文件 · 跳过 {len(issues)} 个读取错误 · 云端状态见右栏')
            self.after_sync()
        self.frame.after(80,ready)

    def after_sync(self):
        """The program is busy for its first seconds (it syncs the index, then reads the archived creation
        process): what is offered once per start waits for that instead of being skipped by it."""
        if not self.live() or not self.app.online or self.app.paused:return
        if self.app.busy and (any(self.rename_due()) or self.arrangement_due()):self.frame.after(300,self.after_sync);return
        if not self.offer_arrangement() and not self.offer_rename():self.start_checks()

    def arrangement_due(self):
        """'offer': the archive still has its former folders and she was not asked in this run; 'follow': the
        folders are rearranged and the database index still names the former ones; else ''."""
        app=self.app;root=self.root_path
        if app.is_preview or not root or not app.cloud.session:return ''
        if drive.LEGACY:return '' if getattr(app,'arrangement_asked',False) else 'offer'
        return 'follow' if not getattr(app,'arrangement_followed',False) and arrangement.unfinished(app.snapshot) else ''

    def offer_arrangement(self):
        """Once per start, before the files are checked against the index: the rearrangement of the archive
        into six folders (she confirms it at a moment of her choosing), or the rest of it that the database index
        still has to follow. True when something was started."""
        app=self.app;root=self.root_path
        if app.busy:return False
        due=self.arrangement_due()
        if due=='follow':
            app.arrangement_followed=True
            def follow():
                arrangement.database(app.cloud)
                return app.cloud.snapshot()
            app.run('正在把索引指向新的目录名…',follow,app.received)
            return True
        if due!='offer':return False
        app.arrangement_asked=True
        try:
            steps,conflicts=arrangement.plan(root);ready=arrangement.ready(root)
        except OSError:return False
        if conflicts:
            messagebox.showinfo('整理档案库目录','档案库目录暂时不能整理，没有任何改动：\n\n'+'\n'.join(conflicts),parent=self.frame);return False
        size=lambda n:f'{n/1024**3:.1f} GB' if n>=1024**3 else f'{n/1024**2:.1f} MB'
        kept=[f'　{name}（{count} 个文件，{size(amount)}）' for kind,name,_,count,amount in steps if kind=='retire']
        empty=[name for kind,name,*_ in steps if kind=='drop']
        text=('把档案库整理成六个目录？这是你 2026-12-11 的要求。\n\n'
              '01_角色创作档案　02_美术风格库　03_创作任务包\n04_数据库备份　05_软件程序　06_软件开发档案\n\n'
              '· 只改这六个目录的名称；角色文件夹、商业约稿和里面的文件全部不变。\n'
              '· 风格库用到的会话学习资料并入风格库，Skill 回传的结果并入创作任务包。\n'
              +(f'· 取消的空目录直接移除：{"、".join(empty)}。\n' if empty else '')
              +('· 取消的目录里还有文件的，整个移到「06_软件开发档案 / 已取消的目录」保留，不删除任何文件，之后由你决定是否清理：\n'+'\n'.join(kept)+'\n' if kept else '')
              +'· 数据库索引一并指向新名称。整个过程可以重复执行，也可以退回。\n\n'
              '请先关闭 Photoshop 里打开的档案文件，并关闭其他电脑上的 ArtArchive。\n'
              +(f'已经打开过这个版本的电脑：{"、".join(ready)}（桌面快捷方式照常可用）。\n' if ready else '')
              +'还没打开过这个版本的电脑，整理后第一次请从 pCloud「05_软件程序」里双击 ArtArchive.exe 打开，之后桌面快捷方式恢复正常。\n\n'
              '选「否」则这次不整理，软件照常使用，下次打开时再问。')
        if not messagebox.askyesno('整理档案库目录',text,parent=self.frame):return False
        def work():
            report=arrangement.run(root)
            if not report['stopped']:
                try:report['moved'],report['left']=arrangement.database(app.cloud)
                except Exception as error:report['database']=str(error)      # the index follows at the next start
            return report
        def done(report):
            if report['stopped']:
                messagebox.showinfo('整理档案库目录','目录整理没有全部完成：\n\n'+report['stopped']+'\n\n软件现在关闭；重新打开后会接着整理。',parent=app.root)
            else:
                index=(f'数据库索引已指向新名称（{report.get("moved",0)} 个文件）。' if 'database' not in report
                       else '数据库索引这次没有改完，下次打开软件时自动继续。')
                messagebox.showinfo('整理档案库目录','档案库已整理为六个目录，没有删除任何文件。\n'+index+'\n\n软件现在关闭，请重新打开 ArtArchive。',parent=app.root)
            app.root.destroy()
        app.arranging=True      # the folders carry today's names before the index follows: not another computer's doing
        app.run('正在整理档案库目录…',work,done)
        return True

    def rename_due(self):
        """(renames whose index is still to follow, the rename to offer) for this start."""
        app=self.app;root=self.root_path
        if app.is_preview or not root or not app.cloud.session:return [],None
        from desktop import series_rename
        try:
            rest=[] if getattr(app,'rename_followed',False) else series_rename.unfinished(root,app.snapshot)
            return rest,None if rest or getattr(app,'rename_asked',False) else series_rename.proposal(root)
        except (OSError,ValueError):return [],None

    def offer_rename(self):
        """Once per start, before the files are checked against the index: the project directory rename the
        owner asked for (she confirms it at a moment of her choosing), or the rest of one that could not be
        finished. True when something was started."""
        app=self.app;root=self.root_path
        if app.busy:return False
        from desktop import series_rename
        rest,offer=self.rename_due()
        if rest:
            app.rename_followed=True
            def follow():
                for old,new in rest:series_rename.database(app.cloud,root,old,new)
                return app.cloud.snapshot()
            app.run('正在把索引指向新的目录名…',follow,app.received)
            return True
        if not offer:return False
        app.rename_asked=True;old,new=offer
        if not messagebox.askyesno('项目目录改名',f'把项目目录「{old}」改名为「{new}」？\n\n这是你 2026-12-11 的要求。只改这一个目录的名称：里面每个角色的文件夹、'
                                   f'文件名称和格式都不变。数据库索引、会话关联和风格库的引用会一并指向新名称。\n\n请先关闭 Photoshop 中正在打开的这个目录下的文件；'
                                   f'其他电脑上的 ArtArchive 最好先关闭。\n\n选「否」则这次不改，下次打开软件时再问。',parent=self.frame):return False
        def work():
            report=series_rename.run(root,app.cloud,old,new)
            return report,app.cloud.snapshot()
        def done(result):
            report,snap=result
            app.received(snap)
            index=(f'数据库索引已指向新名称（{report["moved"]} 个文件'+(f'，另有 {report["left"]} 个已有新索引、旧的一条保持原样' if report['left'] else '')+'）。'
                   if report['database'] is True else '数据库索引这次没有改完，下次打开软件时自动继续。')
            messagebox.showinfo('项目目录改名',f'「{old}」已改名为「{new}」。\n目录里的文件夹和文件没有任何改动。\n{index}\n其他电脑更新到这个版本后自动跟上，不需要操作。',parent=app.root)
            app.go(app.page)
        app.run(f'正在把「{old}」改名为「{new}」…',work,done)
        return True

    def start_checks(self):
        if self.check_job or not self.app.snapshot.get('owner') or self.stop_checks.is_set():return
        if self.app.store.light:
            # The daily check reads every original in full; in lightweight mode the other computers do it.
            self.check_note='轻量模式：这台电脑不自动核对原件，由其他电脑完成';return
        dirty=self.changed_paths.copy()
        self.check_job=POOL.submit(auto_archive.reconcile,self.app.cloud,self.root_path,self.assets[:],
                                   self.app.snapshot,self.stop_checks,self.check_messages.put,dirty)
        def poll():
            if not self.live():return
            while not self.check_messages.empty():self.app.status.set(self.check_messages.get())
            if not self.check_job.done():
                self.frame.after(400,poll);return
            job,self.check_job=self.check_job,None
            try:
                self.check_note,snapshot=job.result()
                if snapshot and snapshot.get('owner')==self.app.cloud.session.get('owner'):
                    self.app.received(snapshot)
                if self.check_note=='服务器原件核对完成':self.changed_paths.difference_update(dirty)
            except Exception:
                self.check_note='服务器暂未完成核对，稍后自动重试'
            self.app.status.set(self.check_note)
            self.render()
        self.frame.after(300,poll)

    def render(self):
        if not self.live():return
        self.catalog=history.Catalog(self.app.snapshot)
        records={r.key:r for r in self.app.remote_art.values()}
        records.update({r.key:r for r in self.app.history_batch.rows})
        self.records=[r for r in records.values() if r.verdict!='无关']
        self.assets=library.inventory(self.disk,self.app.snapshot,self.records)
        for a in self.assets:
            old=getattr(self,'bykey',{}).get(a.key)
            if not a.w and old and old.fingerprint==a.fingerprint:a.w,a.h=old.w,old.h
        for a in self.assets:
            if '/'+drive.ROOT+'/'+a.path in self.changed_paths and a.status==backup_state.MATCH:
                a.status=backup_state.PENDING
        self.logs=events_for(self.records,self.app.snapshot,self.catalog,self.assets)
        self.bykey={a.key:a for a in [*self.assets,*self.logs]}
        self.stand_ins={};self.by_role=defaultdict(list)
        for a in self.assets:
            if a.role:self.by_role[a.project,a.role].append(a)
        if self.current not in self.bykey:self.current=None
        position=self.canvas.yview()[0] if self.cells else 0
        self.tree_update();self.filter_changed();self.canvas.yview_moveto(position);self.inspect()

    def tree_update(self):
        roles=library.archive_roles(self.assets,self.role_folders())      # what exists, not the names the program knows
        opened={s for i,s in self.tree_paths.items() if self.tree.exists(i) and self.tree.item(i,'open')}
        existing=set(self.tree.get_children());self.tree_paths={}
        def node(parent,path,title,count):
            import hashlib
            key='i'+hashlib.sha256(repr(path).encode()).hexdigest()[:24]
            if not self.tree.exists(key):self.tree.insert(parent,'end',iid=key,open=path in opened)
            icon='gallery' if path[0]=='全部作品' else 'briefcase' if drive.commissioned(title) else 'folder'
            self.tree.set_node(key,title,count,icon)
            self.tree_paths[key]=path
            if not parent:existing.discard(key)
            if path==self.scope and self.tree.selection()!=(key,):self.tree.selection_set(key)
            return key
        # The sidebar is 全部作品 and the project directories that exist, each under its own name (the owner,
        # 2026-12-11): no status rows, no group above a project.
        node('',('全部作品',),'全部作品',len(library.role_covers(self.assets)))
        numbers=self.numbers=library.role_numbers(self.assets,self.catalog)
        for place,p in enumerate(sorted(roles,key=lambda x:('水浒' not in x,drive.commissioned(x),x)),1):
            parent=node('',('项目',p),p,len(roles[p]))      # how many roles, whatever each holds
            if self.tree.index(parent)!=place:self.tree.move(parent,'',place)
            for idx,n in enumerate(sorted(roles[p],key=lambda name:(numbers.get((p,name),float('inf')),name))):
                number=numbers.get((p,n))
                title=f'{number:03d}  {n}' if number is not None else n
                entry=node(parent,('角色',p,n),title,None)
                if self.tree.index(entry)!=idx:self.tree.move(entry,parent,idx)
        def prune(parent):
            for child in self.tree.get_children(parent):
                if child not in self.tree_paths:self.tree.delete(child)
                else:prune(child)
        prune('')

    def role_folders(self):
        """{(project directory, role)} of the folders under the role archives; a project directory that is still
        empty is there with role ''."""
        found=set()
        for e in self.files.catalog.entries.values():
            parts=e.rel.split('/')
            if e.folder and parts[0]==drive.ROLES and len(parts) in (2,3):
                found.add((parts[1],library.role_folder(parts[2])[0] if len(parts)==3 else ''))
        return found

    def roles_changed(self):
        """A role folder appeared or went: the sidebar says so at once, and the pictures are read again."""
        if not self.live():return
        self.tree_update()
        if self.app.online and not self.app.paused:self.start_index()

    def navigate(self,_):
        sel=self.tree.selection()
        if not sel:return
        path=self.tree_paths.get(sel[0])
        if not path or path==self.scope:return
        if self.contribution_view is not None:
            self.contribution_view.destroy();self.contribution_view=None
        self.scope=path;self.current=None;self.query.set('')
        if path[0]=='角色' and self.open_role_folder(path[1],path[2]):return
        if path[0]=='角色':self.mode.set('迭代')
        if path[0] in ('全部作品','项目'):self.mode.set('作品')
        self.filter_changed();self.inspect()

    def in_scope(self,a):
        s=self.scope
        if self.query.get().strip():return True
        if s[0]=='角色':return (a.project,a.role)==s[1:]
        if s[0]=='项目':return a.project==s[1]
        return True

    def open_role_folder(self,project,role):
        has_folder=self.files.catalog.role_path(project,role) or any(
            a.project==project and a.role==role and a.path.startswith(drive.ROLES+'/') for a in self.assets)
        if not has_folder:return False
        self.scope=('角色',project,role)
        self.switch_mode('全部文件')
        return True

    def switch_mode(self,m):
        if self.contribution_view is not None:
            self.contribution_view.destroy();self.contribution_view=None
        previous=self.mode.get()
        if previous=='全部文件' and m!='全部文件':
            parts=self.files.cwd.split('/')
            self.scope=('全部作品',)
            if parts[0]==drive.ROLES and len(parts)>1:
                self.scope=('项目',parts[1]) if len(parts)==2 else ('角色',parts[1],library.role_folder(parts[2])[0])
            self.tree_update()
        self.mode.set(m)
        if m=='全部文件':
            if self.scope[0] in ('角色','项目'):
                self.files.follow(self.scope[1],self.scope[2] if self.scope[0]=='角色' else None)
            self.files.scan()
        self.filter_changed();self.inspect()

    def filter_changed(self):
        if not hasattr(self,'canvas'):return
        mode=self.mode.get()
        for key,button in self.modebuttons.items():
            button.configure(style='SelectedMode.TButton' if key==mode else 'Mode.TButton')
        if mode=='全部文件':
            self.panes.pack_forget();self.art_controls.pack_forget()
            self.files.frame.pack(fill='both',expand=True)
            self.files.render();self.files.schedule_paint()
            return
        if self.files.frame.winfo_manager():
            self.files.frame.pack_forget();self.panes.pack(fill='both',expand=True)
            self.art_controls.pack(side='left',fill='x',expand=True)
        pool=self.assets+self.logs if mode=='时间线' else self.assets
        if mode=='迭代':
            # One tile per work: a PSD that has its PNG is reached from that PNG (关联文件) and from 全部文件.
            pool=[a for a in pool if a.ext in library.PREVIEW|library.SOURCE and a.kind!='商业授权档案' and '4.商业授权档案' not in a.path.split('/')
                  and (a.ext not in library.LAYERED or self.stand_in(a) is None)]
        q=self.query.get().strip().casefold()
        rows=[a for a in pool if self.in_scope(a)
              and (not q or q in ' '.join((a.name,a.role,a.code,a.project,a.kind,a.note)).casefold())]
        if mode=='作品':
            rows=library.role_covers(rows)
        if mode=='时间线':rows.sort(key=lambda a:a.date,reverse=True)
        else:rows.sort(key=library.number_order(self.numbers,self.sort.get()==SORTS[1]))
        self.shown=rows
        section={'迭代':'角色文件' if self.scope[0]=='角色' else '文件','时间线':'记录'}.get(mode,mode)
        self.heading.set(('全库搜索' if q else self.scope[-1])+'   /   '+section+'     '+str(len(self.shown)))
        self.canvas.yview_moveto(0);self.relayout()

    def relayout(self):
        if not hasattr(self,'canvas'):return
        width=max(50,self.canvas.winfo_width()-4)
        if self.mode.get()=='时间线':
            self.cells=[(a,8,6+i*52,width-16,48) for i,a in enumerate(self.shown)]
            height=len(self.cells)*52+8
        else:self.cells,height=library.positions(self.shown,width,self.scale.get(),'等高排列',26 if self.mode.get()=='作品' else 39)
        self.canvas.configure(scrollregion=(0,0,width,max(1,height)))
        self.queue_paint()

    def scroll(self,*args):
        self.canvas.yview(*args);self.queue_paint()

    def queue_paint(self):
        if self.paint_job is None:self.paint_job=self.frame.after_idle(self.paint)

    def stand_in(self,a):
        """The picture drawn for a file: itself, or the PNG paired with a PSD; None for a PSD without one."""
        if a.ext not in library.LAYERED:return a
        if a.key not in self.stand_ins:self.stand_ins[a.key]=library.display(a,self.by_role.get((a.project,a.role),()))
        return self.stand_ins[a.key]

    def get_preview(self,a):
        """A thumbnail, read from a PNG or another flat picture. A PSD is never opened for this."""
        a=self.stand_in(a)
        if a is None:return None
        k=a.fingerprint
        store=self.app.store;root=self.root_path
        cache_key='studio-thumb-v2-'+self.profile_id+'-'+k
        def load():
            cached=store.get(cache_key)
            if cached:
                with Image.open(BytesIO(base64.b64decode(cached['png']))) as im:return im.convert('RGBA'),cached['dims'],None
            im,dims=library.preview(a,root,self.app.cloud,512)
            data=BytesIO();im.save(data,format='PNG')
            return im,dims,{'dims':dims,'png':base64.b64encode(data.getvalue()).decode()}
        if k in self.cache:
            self.cache.move_to_end(k);return self.cache[k]
        if k in self.failed or k in self.jobs or a.ext not in library.PREVIEW:return None
        if len(self.jobs)<12:self.jobs[k]=(a,POOL.submit(load))
        return None

    def poll_thumbs(self):
        if not self.live():return
        changed=False;geometry=False
        for k,(a,job) in list(self.jobs.items()):
            if not job.done():continue
            del self.jobs[k]
            try:
                im,dims,saved=job.result()
                self.cache[k]=im
                if len(self.cache)>max(100,len(self.visible)+16):self.cache.popitem(last=False)
                if saved:
                    try:self.app.store.set('studio-thumb-v2-'+self.profile_id+'-'+k,saved)
                    except (ValueError,OSError):pass
                if (a.w,a.h)!=tuple(dims):
                    a.w,a.h=dims;geometry=True
            except Exception as exc:self.failed[k]=library.problem_text(exc)
            changed=True
        if changed:
            if geometry:self.relayout()
            else:self.queue_paint()
            self.inspect()
        self.frame.after(90,self.poll_thumbs)

    def paint(self):
        self.paint_job=None
        c=self.canvas;c.delete('all');self.photos=[];self.visible=[]
        displayed={}
        y=c.canvasy(0);bottom=y+c.winfo_height()
        for a,x,top,w,h in self.cells:
            if top>bottom+180 or top+h+42<y-180:continue
            self.visible.append((a,x,top,w,h))
            active=a.key==self.current
            if self.mode.get()=='时间线':
                c.create_text(x+3,top+10,anchor='w',text=(a.date[:16].replace('T',' ') or '时间未知'),fill=theme.p.muted)
                c.create_text(x+3,top+30,anchor='w',text=(a.role+'   '+a.name).strip()[:72],fill=theme.p.accent if active else theme.p.text)
                c.create_line(x,top+h,x+w,top+h,fill=theme.p.line);continue
            cover=self.mode.get()=='作品'
            placeholder=cover and library.cover_rank(a)==9
            im=None if placeholder else self.get_preview(a)
            if im:
                scale=min(w/im.width,h/im.height);sz=(max(1,int(im.width*scale)),max(1,int(im.height*scale)))
                key=(a.fingerprint,sz)
                photo=self.display_photos.get(key)
                if photo is None:photo=ImageTk.PhotoImage(im.resize(sz,Image.Resampling.BILINEAR))
                displayed[key]=photo;self.photos.append(photo)
                c.create_image(x+w/2,top+h/2,image=photo)
            elif not placeholder and self.stand_in(a) is None:
                c.create_rectangle(x,top,x+w,top+h,fill=theme.p.panel,outline='')
                draw_source(c,x+w/2,top+h/2-8,max(24,min(96,w*.45,h*.45)),'尚未导出 PNG' if cover else '')
            else:
                c.create_rectangle(x,top,x+w,top+h,fill=theme.p.panel,outline='')
                shown=self.stand_in(a)
                msg=('暂无可用作品预览' if placeholder else '') or self.failed.get(shown.fingerprint) or shown.problem or ('正在读取' if shown.ext in library.PREVIEW else '源文件')
                c.create_text(x+w/2,top+h/2,text=msg,width=max(30,w-10),fill=theme.p.muted)
            if active:c.create_rectangle(x+1,top+1,x+w-1,top+h-1,outline=theme.p.accent,width=2)
            title=self.role_title(a) if cover else a.name
            cap=max(5,int(w/10))
            c.create_text(x,top+h+10,anchor='w',text=title if len(title)<=cap else title[:cap-1]+'…',fill=theme.p.text,font=('Microsoft YaHei UI',10,'bold') if cover else ('Microsoft YaHei UI',9))
            if cover:continue
            detail=a.ext[1:].upper()+' · '+size_label(a.size) if a.ext in library.LAYERED and a.size else f'{a.w} × {a.h}' if a.w else a.ext.lstrip('.').upper()
            c.create_text(x,top+h+27,anchor='w',text=detail,fill=theme.p.muted,font=('Segoe UI',9))
        self.display_photos=displayed
        if not self.shown:
            msg='当前范围没有关联角色的美术资产。' if self.mode.get()=='作品' else '此范围没有符合条件的资料'
            c.create_text(max(90,c.winfo_width()/2),55,text=msg,width=max(120,c.winfo_width()-32),fill=theme.p.muted)

    def hit(self,e):
        x=self.canvas.canvasx(e.x);y=self.canvas.canvasy(e.y)
        return next((a for a,l,t,w,h in self.visible if l<=x<=l+w and t<=y<=t+h+(0 if self.mode.get()=='时间线' else 38)),None)

    def click(self,e):
        a=self.hit(e)
        if a:
            self.current=a.key
            self.inspect();self.queue_paint()

    def enter_role(self,asset):
        if self.open_role_folder(asset.project,asset.role):return
        path=('角色',asset.project,asset.role)
        key=next((key for key,value in self.tree_paths.items() if value==path),None)
        if key is None:return
        self.scope=path
        self.current=asset.key
        self.mode.set('迭代')
        self.query.set('')
        self.tree.selection_set(key);self.tree.see(key)
        self.filter_changed();self.inspect()

    def context_menu(self,event):
        asset=self.hit(event)
        if not asset:return
        self.current=asset.key
        self.inspect();self.queue_paint()
        theme.popup(self.canvas,[('打开预览',self.open_current),('编辑分类和备注',self.edit_asset)],event.x_root,event.y_root)

    def double(self,e):
        a=self.hit(e)
        if a:
            self.current=a.key
            if self.mode.get()=='作品':self.enter_role(a)
            else:self.open_current()

    def open_current(self):
        a=self.bykey.get(self.current)
        if not a:return
        if a.key.startswith('log:') and a.records and a.records[0].verdict=='待确认':
            self.group_dialog([a.records[0]]);return
        if a.ext not in library.PREVIEW:
            if a.records:self.show_record(a.records[0])
            return
        a=self.stand_in(a) or a        # a PSD opens as its PNG; without one she asked for this file, so it is read now
        self.app.run('读取完整构图…',lambda:library.preview(a,self.root_path,self.app.cloud)[0],
                     lambda im:Lightbox(self.app.root,[(a.name,im)]) if self.live() else None)

    def info_text(self,text):
        position=self.info.yview()[0] if getattr(self,'info_key',None)==(self.current,self.scope) else 0
        self.info_key=(self.current,self.scope)
        self.info.configure(state='normal');self.info.delete('1.0','end');self.info.insert('end',text)
        self.info.tag_add('title','1.0','1.end')
        lines=text.splitlines()
        for i,line in enumerate(lines[2:],3):
            if line and not lines[i-2]:self.info.tag_add('field',f'{i}.0',f'{i}.end')
        self.info.configure(state='disabled');self.info.yview_moveto(position)

    def inspect(self):
        if self.mode.get()=='全部文件':
            self.files.inspect()
            return
        selected=self.bykey.get(self.current)
        if (self.mode.get()=='作品' or self.contribution_view is not None) and selected and selected.role:
            self.role_panel.show(selected)
            return
        self.role_panel.place_forget()
        if self.detail_key!=self.current:self.advanced=False;self.detail_key=self.current
        a=self.bykey.get(self.current);self.poster.delete('all');self.large=None
        review=bool(a and a.key.startswith('log:') and a.records and a.records[0].verdict=='待确认')
        self.edit_button.configure(text='确认创作记录' if review else '编辑分类和备注',
                state='normal' if a and (a.remote.get('id') or review) else 'disabled')
        if not a:
            group=[v for v in self.assets if self.in_scope(v)]
            self.info_text(self.scope[-1]+'\n\n'+str(len(group))+' 个真实文件或会话图片\n\n'+
                           '\n'.join(f'{k}    {n}' for k,n in Counter(v.kind for v in group if v.kind!='待确认').items())+'\n\n选择图片查看文件属性')
            return
        im=self.get_preview(a)
        if im:
            tile=im.copy();tile.thumbnail((max(100,self.poster.winfo_width()-12),154))
            self.large=ImageTk.PhotoImage(tile);self.poster.create_image(self.poster.winfo_width()/2,80,image=self.large)
        elif self.stand_in(a) is None:draw_source(self.poster,self.poster.winfo_width()/2,72,72,'PSD 工程源文件 · 尚未导出 PNG')
        pairs,related=library.related_files(a,self.assets)
        origin=str(self.root_path/a.path) if a.path and self.root_path else (a.path or (a.records[0].source if a.records else '未提供'))
        receipt=backup_state.latest(self.app.snapshot.get('events',[])).get(a.remote.get('id'),{})
        self.info.configure(state='normal');self.info.delete('1.0','end')
        self.info.insert('end',(self.role_title(a) if a.role else a.name)+'\n','title')
        # a file is shown as what its folder and her own choice make it; nothing waits to be confirmed one by one
        self.info.insert('end',a.project+('  ·  已确认定稿' if a.confirmed else
                         '' if self.mode.get()=='作品' or a.kind=='待确认' else '  ·  '+a.kind)+'\n')
        self.info.insert('end',(f'{a.w} × {a.h}  ·  ' if a.w else '')+a.ext[1:].upper()+'\n')
        def section(title):
            self.info.insert('end','\n'+title+'\n','field')
        def link(key,text,action,double=False):
            tag='action_'+key
            self.info.insert('end',text+'\n',tag)
            self.info.tag_configure(tag,foreground=theme.p.soft)
            self.info.tag_bind(tag,'<Double-1>' if double else '<Button-1>',lambda _:action())
            self.info.tag_bind(tag,'<Enter>',lambda _:self.info.configure(cursor='hand2'))
            self.info.tag_bind(tag,'<Leave>',lambda _:self.info.configure(cursor='arrow'))
        same_role=[v for v in self.assets if a.role and (v.project,v.role)==(a.project,a.role)]
        cover=next(iter(library.role_covers(same_role)),None)
        section('关联文件 · 双击打开')
        grouped={v.key:v for v in (a,*pairs,*related) if v.ext in ('.png','.psd','.psb') and v.path}
        for i,v in enumerate(sorted(grouped.values(),key=lambda f:(f is not cover,f.ext!='.png',f.name))):
            note=' · 作品封面' if v is cover else ' · 源稿' if v.ext in ('.psd','.psb') else ''
            link('file'+str(i),v.name+note,lambda path=v.path:self.files.open(path),True)
        if not grouped:self.info.insert('end','暂无关联文件\n')
        folder=self.files.catalog.role_path(a.project,a.role)
        role_records=[r for r in self.records if self.catalog.roles.get(r.role,('','',()))[:2]==(a.project,a.role)]
        section('角色档案')
        for i,(title,name) in enumerate([('创作记录','2.创作记录'),('交付物件','3.交付物件'),('商业授权','4.商业授权档案')]):
            target=folder+'/'+name if folder else ''
            if target in self.files.catalog.entries:
                link('folder'+str(i),title+'   ›',lambda path=target:self.folder_view(path))
            elif i==0 and role_records:
                link('records',f'创作记录   {len(role_records)} 条',lambda:self.role_timeline(a))
            else:self.info.insert('end',title+'　暂无\n')
        sessions={r.session for r in role_records if r.session}
        if sessions:link('sessions',f'Codex 会话   {len(sessions)} 个',lambda:self.role_timeline(a))
        section('云端储存')
        self.info.insert('end',a.status+'\n')
        if folder:link('openrole','打开角色文件夹   ›',lambda:self.folder_view(folder))
        section('')
        link('details','▾ 收起高级详情' if self.advanced else '▸ 高级详情',self.toggle_details)
        if self.advanced:
            fields=[('原始路径',origin),('SHA-256',a.digest or '尚无指纹'),('核验条件',backup_state.HELP),
                    ('最近核验',receipt.get('created_at','尚无记录')),('自动核对',self.check_note),
                    ('时间',a.date or '未登记'),('备注',a.note or '无')]
            if a.generated_src:fields.append(('自动导出来源',a.generated_src))
            if a.problem or self.failed.get(a.fingerprint):fields.append(('处理异常',a.problem or self.failed[a.fingerprint]))
            for title,value in fields:section(title);self.info.insert('end',value+'\n')
        self.info.configure(state='disabled')

    def role_title(self,a):
        number=self.numbers.get((a.project,a.role))
        return f'{number:03d} {a.role}' if number is not None else a.role

    def folder_view(self,path):
        self.switch_mode('全部文件');self.files.go(path)

    def open_contributions(self,a):
        from desktop.contribution_view import ContributionView
        folder=self.files.catalog.role_path(a.project,a.role)
        if not folder:
            messagebox.showinfo('创作档案','本机尚未找到这个角色的 pCloud 目录。',parent=self.frame);return
        self.switch_mode('时间线')
        self.scope=('角色',a.project,a.role);self.current=a.key;self.tree_update()
        self.contribution_view=ContributionView(self.canvas.master,self,'/'.join(folder.split('/')[1:]))
        self.contribution_view.place(x=0,y=0,relwidth=1,relheight=1)
        self.role_panel.show(a)
        self.app.contributions.request()

    def commercial(self,a):
        """Whether the role is commissioned work: its project directory says so. It keeps the folders she made
        for the contract and gets no three-stage record."""
        from desktop import stages
        return stages.commercial(a.project)

    def record_folder(self,a):
        """The creation-record folder the role already has, or None."""
        files=self.files.catalog;folder=files.role_path(a.project,a.role)
        found=[e.rel for e in files.children.get(folder,()) if e.folder and '创作记录' in e.name] if folder else []
        return found[0] if len(found)==1 else None

    def open_stages(self,a):
        """The role's creation record: three whole pictures she chooses herself, side by side. A commercial
        contract project has none: the folder she made for it is shown as it is."""
        from desktop import stages
        from desktop.stage_view import StageView
        folder=self.files.catalog.role_path(a.project,a.role)
        if not folder:
            messagebox.showinfo('创作记录','本机尚未找到这个角色的 pCloud 目录。',parent=self.frame);return
        if self.commercial(a):
            target=self.record_folder(a) or folder
            self.folder_view(target);return
        same=[v for v in self.assets if (v.project,v.role)==(a.project,a.role)]
        cover=next(iter(library.role_covers(same)),None)
        final=cover.path if cover and cover.path and cover.ext in stages.PICTURES and library.cover_rank(cover)<=1 else ''
        self.switch_mode('时间线')
        self.scope=('角色',a.project,a.role);self.current=a.key;self.tree_update()
        self.contribution_view=StageView(self.canvas.master,self,'/'.join(folder.split('/')[1:]),self.role_title(a),final,
                                         lambda:self.open_contributions(a))
        self.contribution_view.place(x=0,y=0,relwidth=1,relheight=1)
        self.role_panel.show(a)

    def role_timeline(self,a):
        self.switch_mode('时间线')
        self.scope=('角色',a.project,a.role)
        self.query.set('');self.tree_update();self.filter_changed();self.inspect()

    def toggle_details(self):
        self.advanced=not self.advanced
        self.inspect()

    def show_record(self,r):
        self.focus=[r]
        try:self.detail()
        finally:self.focus=[]

    def selected(self):
        if self.focus:return self.focus
        a=self.bykey.get(self.current)
        if a:
            if a.records:return a.records
            role=next((key for key,(p,n,_) in self.catalog.roles.items() if (p,n)==(a.project,a.role)),'')
            return [history.Record(a.key,'',a.path,0,a.date,'文件',a.name,role,'现有档案索引',a.kind,'未知',
                    source_hash=a.digest,stage=a.kind,warning=(a.basis+' · '+a.status).strip(' ·'),
                    project_hint=a.project,drive_pending=a.status not in (backup_state.MATCH,'未备份','已备份'),backed=a.status==backup_state.MATCH)]
        return [r for ev in self.logs if self.in_scope(ev) for r in ev.records]

    def edit_asset(self):
        a=self.bykey.get(self.current)
        if a and a.key.startswith('log:') and a.records:
            self.group_dialog([a.records[0]]);return
        if not a or not a.remote:return
        roles={p['id']:p['name'] for p in self.app.snapshot.get('projects',[])}
        character=a.remote.get('character_id')
        role=a.role
        if not role:
            options=[('暂不指定角色','__none__')]+[(roles.get(c['project_id'],'')+' / '+c['name'],c['id'])
                                                  for c in self.app.snapshot.get('characters',[])]
            chosen=self.app.choose('关联角色',options)
            if not chosen:return
            if chosen!='__none__':character=chosen;role=chosen
        kind=self.app.choose('确认文件分类',[(k,k) for k in library.STATES])
        if not kind:return
        if kind=='最终成品' and (not role or library.SCREEN.search(a.name) or a.ext not in library.PREVIEW):
            messagebox.showinfo('确认成品','请选择已关联角色的作品图或可预览源稿。',parent=self.frame);return
        note=simpledialog.askstring('标签和备注','输入标签或作品备注',initialvalue=a.note,parent=self.frame)
        if note is None:return
        note=note.replace('【人工确认成品】','').strip()[:1950]
        if kind=='最终成品':note=(note+' 【人工确认成品】').strip()
        from desktop.psd_import.index import Index
        from desktop.cloud import SUPABASE
        def save():
            Index(self.app.cloud,SUPABASE).change('assets',a.remote,dict(character_id=character,kind=kind,note=note[:2000]))
            return self.app.cloud.snapshot()
        self.app.run('保存分类和备注…',save,self.app.received)

    def sync(self):
        if self.app.busy:return
        start=self.assets[:];root=self.root_path
        def worker():
            if root:library_sync.register(self.app.cloud,root,start,self.app.snapshot)
            snapshot=self.app.cloud.snapshot()
            return snapshot,evidence.restore(snapshot,self.app.cloud,curated_only=True)
        def done(result):
            snap,records=result
            self.app.remote_art={r.key:r for r in records};self.app.received(snap)
            self.render();self.app.status.set('Supabase 索引已同步 · Drive 文件的服务器副本仍需独立核验')
        self.app.run('核对已有原件和云端索引…',worker,done)

    def show_news(self,items):
        """An import asked for on this computer was done, or needs her to choose, on the computer holding it."""
        if not self.news_button.winfo_exists():return
        if items:
            done=sum(item['state']=='done' for item in items)
            self.news_button.configure(text='● 历史会话已导入 · 看结果' if done else '● 历史会话待选择',fg=theme.p.accent)
            self.news_button.pack(side='left',padx=4,after=self.menu_button)
        else:self.news_button.pack_forget()

    def import_session(self):
        from desktop.contribution_dialog import import_dialog
        import_dialog(self)

    def organize_legacy(self):
        if self.app.busy:return
        dlg=tk.Toplevel(self.frame);dlg.title('指定 Codex 会话');dlg.transient(self.app.root);dlg.grab_set()
        ttk.Label(dlg,text='粘贴 Codex 会话 ID 或链接，也可以直接选 JSONL 文件。').pack(padx=16,pady=10)
        entry=ttk.Entry(dlg,width=54);entry.pack(padx=16,fill='x');entry.focus_set()
        def by_id():
            try:
                paths=history.session_files(Path.home()/'.codex/sessions',entry.get())
            except (ValueError,OSError) as exc:
                messagebox.showinfo('指定会话',str(exc),parent=dlg);return
            dlg.destroy();self.extract_sessions(paths)
        def choose():
            dlg.destroy();self.choose_sessions()
        row=ttk.Frame(dlg);row.pack(fill='x',padx=16,pady=12)
        ttk.Button(row,text='选择会话文件…',command=choose).pack(side='left')
        ttk.Button(row,text='提取并归档',command=by_id).pack(side='right')
        entry.bind('<Return>',lambda _:by_id())

    def choose_sessions(self):
        paths=filedialog.askopenfilenames(parent=self.app.root,title='仅归档所选会话中的有效创作记录与可读取图片',
                initialdir=str(Path.home()/'.codex/sessions'),filetypes=[('Codex 会话','*.jsonl')])
        if paths:self.extract_sessions(paths)

    def extract_sessions(self,paths):
        selected=[Path(p) for p in paths];snapshot=self.app.snapshot;media=self.app.media_roots
        def done(batch):
            previous=self.app.history_batch
            affected={r.session for r in batch.rows}
            selected_keys={r.key for r in batch.rows}
            for r in previous.rows:
                if r.session not in affected and r.key not in selected_keys:batch.rows.append(r)
            old={r.key:r for r in previous.rows}
            for r in batch.rows:
                prior=old.get(r.key)
                if prior and r.source_hash==prior.source_hash:
                    r.backed,r.drive_pending=prior.backed,prior.drive_pending
                    if prior.reason=='人工确认':r.role,r.stage,r.verdict,r.reason=prior.role,prior.stage,prior.verdict,prior.reason
                if r.key in selected_keys and r.key in self.app.remote_art:
                    archived=self.app.remote_art[r.key]
                    if (r.source_hash,r.text,r.role,r.stage,r.link)==(archived.source_hash,archived.text,archived.role,archived.stage,archived.link):
                        r.backed,r.drive_pending=archived.backed,archived.drive_pending
            batch.sources={**previous.sources,**batch.sources}
            self.app.history_batch=batch;self.save_preview();self.render()
            ready=[r for r in batch.rows if r.session in affected and r.verdict=='有效' and r.source_hash and not r.backed and not r.drive_pending]
            self.app.status.set(f'指定会话 {len(selected)} 份 · 有效 {len(ready)} 条待备份 · 待确认 {batch.stats["待确认"]} 条')
            if ready and self.app.online:
                def finished(outcome):
                    stats,why=outcome;self.save_preview()
                    if self.live():self.render()
                    self.app.status.set('所选会话归档　'+'　'.join(f'{k} {v}' for k,v in stats.items())+'　'+why)
                self.app.run('归档所选会话的有效资料…',
                             lambda:evidence.backup(ready,evidence.ArchiveStorage(self.app.cloud),self.catalog),finished)
        self.app.run('提取指定会话，核对图片和重复记录…',
                lambda:history.preview(selected[0].parent,snapshot,media,selected=selected),done)

    def scan(self,root=None):self.import_session()
