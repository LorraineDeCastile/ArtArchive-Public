from collections import Counter
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from queue import Queue, Empty
import os
import subprocess
import threading
from desktop import drive
from threading import Thread
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog
import webbrowser
import httpx
from app.core import KINDS
from desktop import local, preview, update
from desktop.history import Batch
from desktop.workbench import Workbench
from desktop.artist import ArtistDesk
from desktop.library_desk import LibraryDesk
from desktop.export_monitor import ExportMonitor
from desktop.contribution_monitor import ContributionMonitor
from desktop import evidence
from desktop import preview_cache
from desktop.cloud import SITE, VERSION, CloudError, network_message, require_ok

STYLE_PAGE = '风格库'
PAGES = ('创作工作台','项目','角色档案','文件索引','待确认','创作时间线','导入与设置')
from desktop import theme


class Studio:
    def __init__(self, root, cloud, online=True):
        self.root, self.cloud, self.store = root, cloud, cloud.store
        self.snapshot = {}
        if cloud.session:
            saved = self.store.get('snapshot',{})
            if saved.get('owner')==cloud.session['owner']:
                self.snapshot = saved
        self.online, self.page = online,PAGES[0]
        self.home_page=PAGES[0]
        self.is_preview=preview.active()
        # Agent skills are installed on a computer only after the owner enabled them there once; then kept up to date.
        if self.store.pref().get('skills')=='on':threading.Thread(target=self.sync_skills,daemon=True).start()
        if self.is_preview:self.test_mount=preview.archive()  # index the synthetic archive while offline
        self.history_batch=preview_cache.load(self.store,cloud.session['owner']) if cloud.session else Batch()
        self.media_roots=()
        self.desk=None
        self.remote_art={}
        self.loaded_evidence=None
        self.busy = self.paused = False
        self.jobs = Queue()
        self.search = tk.StringVar()
        self.status = tk.StringVar(value='本机工作区')
        self.photo = None
        self.rows = []
        root.iconbitmap(default=str(theme.ICON))
        root.iconbitmap(str(theme.ICON))
        root.title(('ArtArchive Preview · 预览版 '+os.environ.get('ARTARCHIVE_PREVIEW_BUILD','')).strip()+'（合成数据，不连接正式资料）' if self.is_preview else 'ArtArchive '+VERSION+' · 私人创作档案')
        root.geometry('1160x780')
        root.minsize(760,520)
        root.option_add('*Font', ('Microsoft YaHei UI',10))
        selected = self.store.pref().get('theme', theme.DEFAULT)
        self.theme_name = tk.StringVar(root, value=selected if selected in theme.PALETTES else theme.DEFAULT)
        theme.configure(root, self.theme_name.get())
        self.shell = tk.Frame(root,bg=theme.p.bg)
        self.shell.pack(fill='both',expand=True)
        self.search.trace_add('write',lambda *_:self.fill())
        self.exports=ExportMonitor(self)
        self.contributions=ContributionMonitor(self)
        self.draw()
        root.after(80,self.poll)
        root.after(500,self.refresh)
        root.after(60000,self.tick)
        root.after(150000,self.auto_update)
        if not self.is_preview and self.store.pref().get('seen_version')!=VERSION:
            root.after(2500,lambda:self.status.set('已更新到 '+VERSION+' · 点顶部「v'+VERSION+' 更新记录」查看这次的变化'))

    def label(self, parent, text, size=11, color=None):
        return tk.Label(parent,text=text,bg=parent.cget('bg'),fg=color or theme.p.text,font=('Microsoft YaHei UI',size),anchor='w')

    def choose_theme(self, name):
        if name not in theme.PALETTES:
            return
        previous = theme.p
        self.store.set_theme(name)
        self.theme_name.set(name)
        theme.configure(self.root, name)
        theme.recolor(self.root, previous)
        if getattr(self,"desk",None) and hasattr(self.desk,"restyle"):self.desk.restyle()
        if getattr(self,"desk",None) and hasattr(self.desk,"files"):
            self.desk.tree.retheme();self.desk.files.tree.retheme()
            self.desk.files.schedule_paint();self.desk.inspect()

    def theme_picker(self, parent):
        picker = ttk.Combobox(parent, values=tuple(theme.PALETTES), textvariable=self.theme_name,
                              width=11, state='readonly', takefocus=True)
        picker.bind('<<ComboboxSelected>>', lambda _:self.choose_theme(self.theme_name.get()))
        return picker

    def button(self,parent,text,action,primary=False):
        b = tk.Button(parent,text=text,command=action,bg=theme.p.accent if primary else theme.p.panel,
                      fg=theme.p.on_accent if primary else theme.p.text,activebackground=theme.p.accent,activeforeground=theme.p.on_accent,relief='flat',padx=12,pady=6)
        b.pack(side='left',padx=(0,7),pady=4)
        return b

    def row(self,parent):
        frame = tk.Frame(parent,bg=parent.cget('bg'))
        frame.pack(fill='x',pady=3)
        return frame

    def run(self, status, fn, success=None):
        if self.busy:
            self.status.set('请等待当前操作完成')
            return
        self.busy = True
        self.status.set(status)
        def work():
            try:
                result = fn()
                self.jobs.put((success,result,None))
            except Exception as exc:
                if isinstance(exc,httpx.RequestError):
                    msg = network_message(exc)
                elif isinstance(exc,(ValueError,CloudError)):
                    msg = str(exc)
                else:
                    msg = '操作未完成。请检查账户权限和文件后重试。'
                self.jobs.put((None,None,msg))
        Thread(target=work,daemon=True).start()

    def poll(self):
        try:
            callback,value,error = self.jobs.get_nowait()
        except Empty:
            pass
        else:
            self.busy = False
            self.status.set(error or '已完成')
            if callback:
                callback(value)
        self.root.after(80,self.poll)

    def refresh(self):
        if self.online and self.cloud.session and not self.busy:
            self.paused=False
            self.run('正在同步云端索引…',self.cloud.snapshot,self.received)

    def received(self,data):
        changed=any(data.get(k)!=self.snapshot.get(k) for k in ('assets','projects','characters','records','events'))
        self.snapshot=data
        self.fill()
        if changed and self.desk and self.desk.live():self.desk.render()
        ids=tuple(sorted(a['id'] for a in data.get('assets',[]) if a['original_name'].startswith('ArtArchiveV3-')))
        if ids:
            ids+=(max((e['created_at'] for e in data.get('events',[]) if e['event_type']=='pCloud 原件核对'),default=''),)
        if self.online and ids and ids!=self.loaded_evidence and not self.busy:
            def restored(rows):
                self.loaded_evidence=ids
                self.remote_art={r.key:r for r in rows}
                if self.desk and self.desk.live():self.desk.render()
            self.run('读取已归档的创作过程…',lambda:evidence.restore(data,self.cloud,curated_only=True),restored)
        elif not ids:
            self.remote_art={};self.loaded_evidence=()
        self.status.set('云端索引已同步 · '+datetime.now().strftime('%H:%M:%S'))

    def tick(self):
        if not self.paused:
            self.refresh()
        self.root.after(60000,self.tick)

    def auto_update(self):
        if self.online and self.cloud.session and not self.busy:
            self.check_update(False)
        self.root.after(24*3600000,self.auto_update)

    def show_notes(self):
        # What changed in each version, in a few plain lines; also remembers that this version has been seen.
        from desktop.release_notes import NOTES
        if self.store.pref().get('seen_version')!=VERSION:self.store.set_pref('seen_version',VERSION)
        win=tk.Toplevel(self.root);win.title('ArtArchive · 更新记录');win.configure(bg=theme.p.bg)
        # Over the main window, not in the corner of the screen where Windows puts a new window.
        self.root.update_idletasks()
        left=self.root.winfo_rootx()+max(0,(self.root.winfo_width()-760)//2);top=self.root.winfo_rooty()+max(0,(self.root.winfo_height()-560)//3)
        win.geometry(f'760x560+{left}+{top}')
        win.transient(self.root);win.bind('<Escape>',lambda _:win.destroy())
        body=tk.Frame(win,bg=theme.p.bg,padx=28,pady=22);body.pack(fill='both',expand=True)
        self.label(body,'更新记录',18).pack(anchor='w')
        self.label(body,'当前版本 '+VERSION+'。需要回到上一个版本时，运行 pCloud「08_软件程序」中的「切换软件版本」。',10,theme.p.muted).pack(anchor='w',pady=(2,10))
        for version,when,lines in NOTES:
            self.label(body,version+'  ·  '+when+('  ·  当前' if version==VERSION else ''),13,theme.p.accent if version==VERSION else theme.p.text).pack(anchor='w',pady=(12,4))
            for line in lines:
                tk.Label(body,text='•  '+line,bg=theme.p.bg,fg=theme.p.text,anchor='w',justify='left',wraplength=690).pack(anchor='w',pady=1)
        self.notes_window=win
    def sync_skills(self):
        # Keep the agent skills on this computer at the version shipped with the program; never blocks the window.
        try:
            from desktop import skills
            skills.sync()
        except Exception:pass
    def go(self,page):
        self.page=page
        self.search.set('')
        self.draw()

    def draw(self):
        self.desk=None
        self.tree = None
        self.photo = None
        self.rows = []
        for widget in self.shell.winfo_children():
            widget.destroy()
        footer=tk.Frame(self.shell,bg=theme.p.panel)
        footer.pack(side='bottom',fill='x')
        if self.cloud.session:
            exports=tk.Button(footer,textvariable=self.exports.status,bg=theme.p.panel,fg=theme.p.soft,
                              command=lambda:self.exports.details(exports),padx=9)
            exports.pack(side='right',padx=6)
        foot = tk.Label(footer,textvariable=self.status,bg=theme.p.panel,fg=theme.p.muted,anchor='w',padx=18,pady=7)
        foot.pack(side='left',fill='x',expand=True)
        if self.cloud.session and self.page==PAGES[0]:
            self.body=tk.Frame(self.shell,bg=theme.p.bg);self.body.pack(fill='both',expand=True)
            self.desk=LibraryDesk(self)
            return
        if self.cloud.session and self.page==STYLE_PAGE:
            self.body=tk.Frame(self.shell,bg=theme.p.bg);self.body.pack(fill='both',expand=True)
            from desktop.style_desk import StyleDesk
            self.desk=StyleDesk(self)
            return
        nav=tk.Frame(self.shell,bg=theme.p.panel,width=182)
        nav.pack(side='left',fill='y')
        nav.pack_propagate(False)
        self.label(nav,'ArtArchive-Public',20,theme.p.accent).pack(anchor='w',padx=18,pady=(24,4))
        self.label(nav,'私人创作档案  /  '+VERSION,9,theme.p.muted).pack(anchor='w',padx=18,pady=(0,24))
        self.body=tk.Frame(self.shell,bg=theme.p.bg,padx=21,pady=20)
        self.body.pack(side='left',fill='both',expand=True)
        if not self.cloud.session:
            self.label(self.body,'登录工作区',23).pack(anchor='w',pady=(32,22))
            fields=[]
            for title,mask in [('邮箱',''),('密码','•')]:
                self.label(self.body,title).pack(anchor='w',pady=(6,1))
                field=ttk.Entry(self.body,width=38,show=mask)
                field.pack(anchor='w',ipady=4)
                fields.append(field)
            def login():
                if self.busy:
                    return
                email,password=fields[0].get().strip(),fields[1].get()
                if not email or not password:
                    self.status.set('请输入邮箱和密码')
                    return
                fields[1].delete(0,'end')
                def signed(_):
                    self.draw()
                    self.refresh()
                self.run('正在登录 Supabase…',lambda:self.cloud.login(email,password),signed)
            self.button(self.row(self.body),'登录',login,True)
            fields[-1].bind('<Return>',lambda _:login())
            fields[0].focus_set()
            return
        for title,fn in [('查看创作档案',lambda:self.go(PAGES[0])),('待确认的创作会话',self.organize),
                ('导入创作文件',self.upload),('Google Drive 导入',self.google_import),('同步云端',self.sync_art),('导出创作报告',self.art_report)]:
            tk.Button(nav,text=title,anchor='w',padx=13,pady=9,relief='flat',bg=theme.p.panel,fg=theme.p.text,command=fn).pack(fill='x',padx=8,pady=2)
        for page in ('导入与设置',):
            b=tk.Button(nav,text='高级设置' ,anchor='w',padx=16,pady=8,relief='flat',bg=theme.p.selected if self.page==page else theme.p.panel,
                        fg=theme.p.text,command=lambda p=page:self.go(p))
            b.pack(fill='x',padx=8,pady=2)
        self.label(nav,self.cloud.session.get('email',''),9,theme.p.muted).pack(side='bottom',pady=12)
        if self.page!=PAGES[0]:self.label(self.body,'高级设置' if self.page=='导入与设置' else self.page,22).pack(anchor='w')
        if self.page=='原始记录':
            self.desk=Workbench(self)
            return
        bar=self.row(self.body)
        self.button(bar,'同步',self.refresh)
        if self.page=='导入与设置':
            self.settings()
            return
        search=ttk.Entry(bar,textvariable=self.search,width=22)
        search.pack(side='right',pady=3)
        self.label(bar,'搜索 ',10,theme.p.muted).pack(side='right')
        if self.page in ('项目','角色档案'):
            self.button(bar,'新建'+('项目' if self.page=='项目' else '角色'),self.create,True)
        if self.page in ('文件索引','待确认'):
            self.button(bar,'图片预览',self.preview)
            self.button(bar,'归档到角色',self.classify)
        headings={'项目':('项目名称','创建时间','角色数'),'角色档案':('角色','所属项目','资产数'),
                  '文件索引':('文件名称','类别','角色'),'待确认':('文件名称','类别','角色'),
                  '创作时间线':('时间','类型','内容')}
        frame=tk.Frame(self.body,bg=theme.p.bg)
        frame.pack(fill='both',expand=True,pady=8)
        self.tree=ttk.Treeview(frame,columns=('a','b','c'),show='headings',selectmode='browse')
        for k,title,width in zip(('a','b','c'),headings[self.page],(200,140,220)):
            self.tree.heading(k,text=title)
            self.tree.column(k,width=width,minwidth=80)
        scroll=ttk.Scrollbar(frame,orient='vertical',command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right',fill='y')
        self.tree.pack(fill='both',expand=True)
        self.tree.bind('<Double-1>',lambda _:self.detail())
        self.fill()

    def fill(self):
        if not getattr(self,'tree',None):
            return
        s=self.snapshot
        projects={v['id']:v['name'] for v in s.get('projects',[])}
        roles={v['id']:v['name'] for v in s.get('characters',[])}
        if self.page=='项目':
            counts=Counter(c['project_id'] for c in s.get('characters',[]))
            data=[((p['name'],p.get('created_at','')[:10],counts[p['id']]),p) for p in s.get('projects',[])]
        elif self.page=='角色档案':
            counts=Counter(a.get('character_id') for a in s.get('assets',[]))
            data=[((r['name'],projects.get(r['project_id'],''),counts[r['id']]),r) for r in s.get('characters',[])]
        elif self.page=='创作时间线':
            data=[(r,None) for r in local.timeline(s)]
        else:
            data=[((a['original_name'],a['kind'],roles.get(a.get('character_id'),'待确认')),a) for a in s.get('assets',[])
                  if self.page=='文件索引' or not a.get('character_id') or a['kind']=='未分类']
        query=self.search.get().casefold().strip()
        self.rows=[r for r in data if not query or query in ' '.join(map(str,r[0])).casefold()]
        self.tree.delete(*self.tree.get_children())
        for i,(row,_) in enumerate(self.rows):
            self.tree.insert('', 'end',iid=str(i),values=[str(x).replace('\n',' ')[:180] for x in row])

    def selected(self):
        sel=self.tree.selection()
        if not sel:
            self.status.set('请先选择一行')
            return None
        return self.rows[int(sel[0])]

    def detail(self):
        row=self.selected()
        if row:
            messagebox.showinfo(self.page,'\n\n'.join(map(str,row[0])),parent=self.root)

    def choose(self,title,values):
        if not values:
            self.status.set('请先建立对应的项目或角色')
            return None
        dlg=tk.Toplevel(self.root)
        dlg.title(title)
        dlg.transient(self.root)
        box=ttk.Combobox(dlg,values=[v[0] for v in values],state='readonly',width=42)
        box.pack(padx=20,pady=14)
        box.current(0)
        result=[]
        def done():
            result.append(values[box.current()][1])
            dlg.destroy()
        ttk.Button(dlg,text='确定',command=done).pack(pady=12)
        dlg.grab_set()
        self.root.wait_window(dlg)
        return result[0] if result else None

    def create(self):
        if self.busy:
            return
        values={}
        table='projects' if self.page=='项目' else 'characters'
        if table=='characters':
            project=self.choose('选择项目',[(p['name'],p['id']) for p in self.snapshot.get('projects',[])])
            if not project:
                return
            values['project_id']=project
        name=simpledialog.askstring('新建档案','名称',parent=self.root)
        if name and name.strip():
            values['name']=name.strip()
            if table=='characters':
                code=simpledialog.askstring('角色编号','角色编号（选填）',parent=self.root)
                aliases=simpledialog.askstring('角色别名','用于识别的绰号或别名，多个用逗号分隔（选填）',parent=self.root)
                values.update(code=(code or '').strip()[:40],aliases=[a.strip()[:80] for a in (aliases or '').replace('，',',').split(',') if a.strip()][:20])
            self.run('正在保存…',lambda:self.cloud.create(table,values),lambda _:self.refresh())

    def classify(self):
        row=self.selected()
        if self.busy or not row:
            return
        a=row[1]
        projects={p['id']:p['name'] for p in self.snapshot.get('projects',[])}
        role=self.choose('选择归档角色',[(projects.get(r['project_id'],'')+' / '+r['name'],r['id']) for r in self.snapshot.get('characters',[])])
        if role:
            kind=self.choose('选择分类',[(k,k) for k in KINDS])
            if kind:
                def apply():
                    require_ok(self.cloud.http.patch(SITE+'/api/assets/'+a['id'],headers=self.cloud.headers(True),
                               json={'character_id':role,'kind':kind,'note':a.get('note','')}))
                self.run('正在归档并记录时间线…',apply,lambda _:self.refresh())

    def preview(self):
        row=self.selected()
        if not row or self.busy:
            return
        a=row[1]
        key='thumb-'+sha256((a.get('sha256') or a['id']).encode()).hexdigest()
        def load():
            cached=self.store.get(key)
            if not cached:
                cached=local.thumbnail(self.cloud.file_bytes(a,local.MAX_FILE))
                self.store.set(key,cached)
            return cached
        def show(data):
            dlg=tk.Toplevel(self.root)
            dlg.title(a['original_name'])
            photo=tk.PhotoImage(data=data)
            image=tk.Label(dlg,image=photo)
            image.image=photo
            image.pack()
            dlg.transient(self.root)
            dlg.grab_set()
            self.root.wait_window(dlg)
        self.run('正在读取缩略图…',load,show)

    def organize(self):
        if self.busy:return
        if not isinstance(self.desk,ArtistDesk):self.go(PAGES[0])
        self.desk.organize()

    def manual_sessions(self):
        """Linking by hand is an advanced setting; day to day the background check does it."""
        if self.busy:return
        self.go(PAGES[0])
        if hasattr(self.desk,'manual_sessions'):self.desk.manual_sessions()

    def art_report(self):
        if not isinstance(self.desk,ArtistDesk):self.go(PAGES[0])
        self.desk.report()

    def sync_art(self):
        if self.busy:return
        def sync():
            snap=self.cloud.snapshot()
            return snap,evidence.restore(snap,self.cloud,curated_only=True)
        def done(result):
            snap,rows=result
            self.remote_art={r.key:r for r in rows}
            self.loaded_evidence=tuple(sorted(a['id'] for a in snap.get('assets',[]) if a['original_name'].startswith('ArtArchiveV3-')))
            self.received(snap)
            if self.desk and self.desk.live():self.desk.render()
            self.status.set('云端索引和创作证据已读取 · 文件备份状态见各条记录')
        self.run('同步项目、角色和创作证据…',sync,done)

    def commission_import(self):
        from desktop.commission_dialog import open_import
        open_import(self)

    def google_import(self):
        from desktop.psd_import.service import import_folder
        if self.busy:
            self.status.set('请等待当前操作完成')
            return
        url=simpledialog.askstring('Google Drive 导入','粘贴 Google Drive 文件夹链接\n归档到「水浒传108将」，自动跳过已归档的 PSD。',parent=self.root)
        if not url: return
        def finished(rows):
            counts=Counter(r['status'] for r in rows)
            summary='　'.join(f'{label} {counts[label]}' for label in ('已导入','已跳过','已核对','待确认'))
            problems=[r['file']+'　'+r['reason'] for r in rows if r.get('reason')]
            detail='\n'.join(problems[:8])
            if problems:
                detail+='\n完整明细：'+str(self.store.root/'google-drive-psd'/self.cloud.session['owner']/'result.json')
            self.status.set(summary)
            messagebox.showinfo('Google Drive 导入结果',summary+'\n'+detail,parent=self.root)
            if counts['已导入'] or counts['已核对']: self.refresh()
        self.run('正在扫描 Drive、核对本地原件并归档新增 PSD…',lambda:import_folder(self.cloud,url),finished)

    def settings(self):
        themes=self.row(self.body)
        self.label(themes,'界面主题  ').pack(side='left')
        self.theme_picker(themes).pack(side='left')
        bar=self.row(self.body)
        for page in ('原始记录','项目','角色档案','文件索引'):
            self.button(bar,page,lambda p=page:self.go(p))

        self.label(self.body,'创作资料',14,theme.p.accent).pack(anchor='w',pady=(12,3))
        bar=self.row(self.body)
        self.button(bar,'导入文件',self.upload,True)
        self.button(bar,'Codex 只读预览',self.scan)
        self.button(bar,'手动关联 Codex 会话…',self.manual_sessions)
        self.button(bar,'pCloud 授权',lambda:webbrowser.open(SITE+'/#settings'))
        root=drive.locate()
        self.drive_folder=tk.StringVar(value='自动分类')
        if root:
            self.label(self.body,'pCloud Drive 已挂载 · 导入位置',10,theme.p.accent).pack(anchor='w')
            ttk.Combobox(self.body,textvariable=self.drive_folder,state='readonly',width=42,values=['自动分类',*drive.role_dirs(root)]).pack(anchor='w')
        self.label(self.body,'选定的原件存入 pCloud 专用目录。ChatGPT 历史导入接口已预留。',10,theme.p.muted).pack(anchor='w')
        self.label(self.body,'本机缓存',14,theme.p.accent).pack(anchor='w',pady=(18,3))
        bar=self.row(self.body)
        box=ttk.Combobox(bar,values=(8,16,32,64,128,256),state='readonly',width=6)
        box.set(str(self.store.limit//1024**2))
        box.pack(side='left',padx=4)
        self.label(bar,'MiB').pack(side='left',padx=4)
        def limit():
            if not self.busy:
                self.store.set_limit(int(box.get()))
                self.status.set('已调整缓存上限')
        self.button(bar,'保存上限',limit)
        self.button(bar,'清理缓存',self.clear)
        if self.online and os.getenv('ARTARCHIVE_PORTABLE_VERSION') == VERSION:
            launcher=Path(os.environ['LOCALAPPDATA'])/'ArtArchive-Public'/'Launcher'/'ArtArchive.exe'
            if launcher.is_file():
                self.button(bar,'选择本机磁盘',lambda:subprocess.Popen([launcher,'--storage']))
            self.label(self.body,str(self.store.cache),10,theme.p.muted).pack(anchor='w')
        bar=self.row(self.body)
        def light():
            if self.busy:return
            self.store.set_light(not self.store.light)
            self.exports.follow();self.exports.later(1);self.contributions.request()
            self.draw()
            self.status.set('已开启轻量模式' if self.store.light else '已关闭轻量模式')
        self.button(bar,'关闭轻量模式' if self.store.light else '开启轻量模式',light)
        self.label(bar,'轻量模式已开启' if self.store.light else '轻量模式未开启',10,theme.p.accent if self.store.light else theme.p.muted).pack(side='left',padx=8)
        tk.Label(self.body,bg=theme.p.bg,fg=theme.p.muted,font=('Microsoft YaHei UI',10),anchor='w',justify='left',wraplength=820,
                 text='轻量模式下，这台电脑不会自己成批读取大型 PSD 和原件：暂停 PNG 自动导出和每日原件核对，作品缩略图只读取 PNG，滚动到哪里读到哪里。'
                             '美术会话的识别和归档与其他电脑完全相同，创作记录以已导出的 PNG 核对。你主动打开的文件照常读取。每台电脑各自记住这项设置。'
                             +('这台电脑没有其他本机磁盘，程序和缓存放在系统盘（已确认）。' if os.getenv('ARTARCHIVE_SYSTEM_DISK')=='1' else '')
                 ).pack(anchor='w')
        self.label(self.body,'账户与更新',14,theme.p.accent).pack(anchor='w',pady=(18,3))
        bar=self.row(self.body)
        self.button(bar,'检查更新',self.check_update)
        self.button(bar,'退出登录',self.logout)

    def clear(self):
        if not self.busy:
            self.exports.reset()
            self.contributions.reset()
            self.remote_art={}
            self.loaded_evidence=None
            self.history_batch=Batch()
            self.media_roots=()
            self.store.clear()
            self.snapshot={}
            self.search.set('')
            self.paused=True
            self.draw()
            self.status.set('缓存已清除。点同步可重新下载索引。')

    def logout(self):
        if not self.busy:
            self.exports.reset()
            self.contributions.reset()
            self.remote_art={}
            self.history_batch=Batch()
            self.media_roots=()
            self.snapshot={}
            self.search.set('')
            def finished(revoked):
                self.go(PAGES[0])
                self.status.set('已退出并清除本机私人资料' if revoked else '已清除本机登录和缓存；云端会话撤销未确认')
            self.run('正在退出…',self.cloud.logout,finished)

    def upload(self):
        if self.busy:
            return
        chosen=filedialog.askopenfilename(parent=self.root,title='选择存入 pCloud 专用目录的原件')
        if not chosen:
            return
        path=Path(chosen)
        roles=self.snapshot.get('characters',[])
        root=drive.locate()
        target='自动分类'
        if root:
            choices=[('自动分类','自动分类'),*((v,v) for v in drive.role_dirs(root))]
            target=self.choose('导入到哪个角色？',choices)
            if target is None:return

        def work():
            data,digest,fields,report=local.inspect_file(path,roles)
            if target!='自动分类':fields['drive_role']=target
            return self.cloud.upload(path.name,data,fields,digest)
        self.run('正在校验并上传…',work,self.imported)

    def imported(self,result):
        msg=result if isinstance(result,str) else ('内容已存在，已登记来源' if result['duplicate'] else '原件已上传并校验')
        if isinstance(result,dict) and result.get('pending_sync'):
            msg='Drive 回读校验通过，Supabase 索引已登记。pCloud 服务器同步待确认。'
        messagebox.showinfo('归档结果',msg,parent=self.root)
        self.refresh()

    def scan(self):
        if self.busy:
            return
        self.go('创作工作台')
        self.desk.scan()

    def check_update(self,manual=True):
        if os.environ.get('ARTARCHIVE_PORTABLE_VERSION'):
            if manual:self.status.set('便携版 '+VERSION+' · 重新启动时读取云盘当前版本，可在软件目录切换版本。')
            return
        def found(info):
            if not info:
                if manual:
                    self.status.set('当前没有可用更新')
                return
            if messagebox.askyesno('ArtArchive 更新','发现已签名版本 '+info['version']+'，下载安装吗？',parent=self.root):
                def launch(path):
                    subprocess.Popen([str(path)],shell=False)
                    self.root.destroy()
                self.run('正在下载并校验更新…',lambda:update.obtain(self.cloud,info),launch)
        self.run('正在检查签名更新…',lambda:update.latest(self.cloud),found)

