"""Project -> characters -> artwork. Raw conversations stay in advanced tools."""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import re
import tkinter as tk
from tkinter import ttk,messagebox
from PIL import ImageOps,ImageTk
from desktop import evidence,history,preview_cache
from desktop import theme
from desktop.workbench import Workbench,original
from desktop.history import Record

PROCESS=('参考素材与设计方向','AI 辅助创作','人工修改与重绘','最终成品')
TABS=('创作过程','图片版本','源文件','授权记录')
SOURCE_EXT={'.psd','.psb','.csp','.clip','.kra','.ai','.blend'}
TEST=re.compile(r'功能测试|artarchive-upload-check|artarchive-test|界面设计示意',re.I)
THUMBNAILS=ThreadPoolExecutor(max_workers=2,thread_name_prefix='ArtArchivePreview')

def indexed(snapshot,cloud):
    result=[]
    for a in snapshot.get('assets',[]):
        name=a['original_name']
        if name.startswith('ArtArchiveV3-') or TEST.search(name+' '+a.get('source','')) or name.lower().endswith('.jsonl'):
            continue
        ext=Path(name).suffix.lower()
        pending=a.get('pc_file_id','').startswith('drive:')
        pics=[]
        if ext in history.IMAGE_EXT:
            pic=evidence.RemotePicture(dict(sha256=a.get('sha256') or '',name=name,missing=''),{},cloud)
            pic.asset=a;pic.missing='';pics=[pic]
        kind=a.get('kind','')
        if ext in SOURCE_EXT:kind='源文件'
        r=Record('asset:'+a['id'],'',name,0,a.get('original_time') or a.get('created_at',''),
                 '文件',name,a.get('character_id') or '','已登记创作文件',kind,a.get('device',''),pics,
                 a.get('sha256') or '',stage={'最终成品':'最终成品','人工精修':'人工修改','AI迭代':'AI生成','人工标注':'人工标注'}.get(kind,'待确认'),
                 drive_pending=pending,backed=not pending)
        result.append(r)
    return result

def phase(r):
    if r.stage=='最终成品' or r.tag=='最终成品':return PROCESS[3]
    if r.stage in ('人工标注','人工修改') or r.tag=='修改意见':return PROCESS[2]
    if r.stage=='AI生成' or r.tag=='提示词':return PROCESS[1]
    return PROCESS[0]

def cover(rows,final_only=False):
    ordered=sorted(rows,key=lambda r:(r.stage=='最终成品',r.time or ''),reverse=True)
    return next((p for r in ordered if not final_only or r.stage=='最终成品'
                 for p in r.pictures if p.digest and not p.missing),None)

class ArtistDesk(Workbench):
    def __init__(self,app):
        self.app=app
        self.frame=tk.Frame(app.body,bg=theme.p.bg);self.frame.pack(fill='both',expand=True)
        self.project_name='';self.role='';self.view='首页';self.tab=TABS[0];self.section=''
        self.query=tk.StringVar();self.tag=tk.StringVar(value='全部阶段');self.size=tk.IntVar(value=180)
        self.generation=0;self.photos=[];self.tray=[];self.page=0;self.focus=[];self.table=None
        top=app.row(self.frame)
        self.breadcrumb=tk.StringVar()
        tk.Button(top,textvariable=self.breadcrumb,command=self.up,relief='flat',bg=theme.p.bg,fg=theme.p.accent).pack(side='left')
        tk.Button(top,text='待确认',command=lambda:self.goto('待确认'),bg=theme.p.panel,fg=theme.p.text,relief='flat').pack(side='right')
        self.search=ttk.Entry(top,textvariable=self.query,width=18);self.search.pack(side='right',padx=6)
        app.label(top,'搜索',10,theme.p.muted).pack(side='right')
        self.search.bind('<KeyRelease>',lambda _:self.first())
        options=app.row(self.frame)
        self.stagebox=ttk.Combobox(options,state='readonly',width=16,textvariable=self.tag,values=('全部阶段',*PROCESS))
        self.stagebox.pack(side='left');self.stagebox.bind('<<ComboboxSelected>>',lambda _:self.first())
        for width,label in ((140,'小图'),(180,'中图'),(225,'大图')):
            tk.Button(options,text=label,bg=theme.p.bg,fg=theme.p.muted,relief='flat',command=lambda n=width:self.resize(n)).pack(side='right')
        self.content=tk.Frame(self.frame,bg=theme.p.bg);self.content.pack(fill='both',expand=True)
        self.measured_width=0;self.resize_job=None
        self.content.bind('<Configure>',self.reflow)
        self.render()

    def reflow(self,event):
        if event.width<240 or abs(self.measured_width-event.width)<32:return
        self.measured_width=event.width
        if self.resize_job:self.frame.after_cancel(self.resize_job)
        self.resize_job=self.frame.after(130,self.render)

    def goto(self,view,project='',role=''):
        self.view,self.project_name,self.role=view,project,role
        self.section='';self.tab=TABS[0];self.focus=[];self.query.set('');self.page=0;self.render()

    def up(self):
        if self.view=='档案':self.goto('项目',self.project_name)
        else:self.goto('首页')

    def scoped(self):
        rows=list(self.app.history_batch.rows)
        rows+=list(getattr(self.app,'remote_art',{}).values())+indexed(self.app.snapshot,self.app.cloud)
        unique={}
        for r in rows:
            if r.key not in unique:unique[r.key]=r
        return sorted(unique.values(),key=lambda r:r.time or '',reverse=True)

    def project_of(self,r):
        return self.catalog.roles.get(r.role,(r.project_hint or '未分项目','',''))[0]

    def matching(self,r):
        q=self.query.get().strip().casefold()
        role=self.catalog.roles.get(r.role,('','',''))
        return ((self.tag.get()=='全部阶段' or phase(r)==self.tag.get()) and
                (not q or q in ' '.join((self.project_of(r),role[1],*role[2],r.text,r.source,r.tag)).casefold()))

    def render(self):
        if not self.live():return
        for job in getattr(self,'preview_jobs',[]):job.cancel()
        self.preview_jobs=[]
        self.generation+=1;self.photos=[];self.thumbs=[]
        self.catalog=history.Catalog(self.app.snapshot)
        for w in self.content.winfo_children():w.destroy()
        cvs=tk.Canvas(self.content,bg=theme.p.bg,highlightthickness=0)
        bar=ttk.Scrollbar(self.content,command=cvs.yview);bar.pack(side='right',fill='y')
        cvs.configure(yscrollcommand=bar.set);cvs.pack(fill='both',expand=True)
        self.grid=tk.Frame(cvs,bg=theme.p.bg);inner=cvs.create_window(0,0,window=self.grid,anchor='nw')
        cvs.bind('<Configure>',lambda e:cvs.itemconfigure(inner,width=e.width))
        self.grid.bind('<Configure>',lambda _:cvs.configure(scrollregion=cvs.bbox('all')))
        def wheel(event):
            cvs.yview_scroll(-int(event.delta/120),'units')
        cvs.bind('<MouseWheel>',wheel)
        self.breadcrumb.set('我的创作项目' if self.view=='首页' else '‹  '+(self.project_name if self.view=='档案' else '我的创作项目'))
        rows=self.scoped()
        self.records=[r for r in rows if r.verdict=='有效' and self.matching(r)]
        if self.view=='首页':self.home()
        elif self.view=='项目':self.projects()
        elif self.view=='档案':self.dossier()
        else:self.review(rows)
        for w in self.grid.winfo_children():w.bind('<MouseWheel>',wheel,add='+')
        if self.thumbs:
            self.show_thumbnails(self.generation)

    def show_thumbnails(self,generation):
        def load(pic,size):
            return ImageOps.fit(original(pic),size)
        pending=[]
        for widget,pic in self.thumbs:
            size=int(widget.cget('width')),int(widget.cget('height'))
            job=THUMBNAILS.submit(load,pic,size)
            self.preview_jobs.append(job);pending.append((widget,job,size))
        def draw():
            if not self.live() or generation!=self.generation:return
            for item in list(pending):
                widget,job,(w,h)=item
                if not job.done():continue
                pending.remove(item)
                try:
                    photo=ImageTk.PhotoImage(job.result())
                except Exception:
                    widget.create_text(w/2,h/2,text='原图暂不可读',fill=theme.p.muted)
                    continue
                self.photos.append(photo);widget.create_image(w/2,h/2,image=photo)
            if pending:self.frame.after(60,draw)
        draw()

    def header(self,title,sub=''):
        self.app.label(self.grid,title,18,theme.p.text).pack(anchor='w',pady=(12,2))
        if sub:self.app.label(self.grid,sub,10,theme.p.muted).pack(anchor='w',pady=(0,5))

    def actions(self,items):
        line=self.app.row(self.grid)
        for label,action in items:self.app.button(line,label,action)

    def cards(self,items,width,cols,limit=12):
        line=tk.Frame(self.grid,bg=theme.p.bg);line.pack(anchor='w',fill='x',pady=4)
        self.thumb_width=width
        for i,(label,caption,pic,open_) in enumerate(items[:limit]):
            card=tk.Frame(line,bg=theme.p.panel);card.grid(row=i//cols,column=i%cols,padx=(0,8),pady=4,sticky='nw')
            h=int(width*.7);area=tk.Canvas(card,width=width,height=h,bg=theme.p.panel,highlightthickness=0);area.pack()
            if pic:self.thumbs.append((area,pic))
            else:area.create_text(width//2,h//2,text='暂无作品封面',fill=theme.p.muted)
            title=tk.Label(card,text=label,anchor='w',bg=theme.p.panel,fg=theme.p.text,font=('Microsoft YaHei UI',11,'bold'),wraplength=width-10)
            title.pack(fill='x',padx=5)
            meta=tk.Label(card,text=caption,anchor='w',bg=theme.p.panel,fg=theme.p.muted,font=('Microsoft YaHei UI',9),wraplength=width-10)
            meta.pack(fill='x',padx=5,pady=(0,5))
            for w in (area,title,meta):
                w.configure(cursor='hand2');w.bind('<Button-1>',lambda _,fn=open_:fn())

    def home(self):
        self.header('我的创作项目')
        query=self.query.get().strip().casefold()
        if query:
            hits=[]
            for key,(project,name,aliases) in self.catalog.roles.items():
                if query not in ' '.join((name,*aliases)).casefold():continue
                group=[r for r in self.records if r.role==key]
                if self.tag.get()!='全部阶段' and not group:continue
                hits.append((name,project,cover(group),lambda p=project,k=key:self.goto('档案',p,k)))
            if hits:self.cards(hits,self.size.get(),self.columns())
        projects=set(self.catalog.projects)
        projects.update(self.project_of(r) for r in self.records)
        items=[]
        for p in sorted(projects,key=lambda x:('水浒' not in x,'三国' not in x,x)):
            entries=[r for r in self.records if self.project_of(r)==p]
            search=self.query.get().strip()
            if not entries and ((search and search not in p) or self.tag.get()!='全部阶段'):continue
            items.append((p,f'{sum(v[0]==p for v in self.catalog.roles.values())} 个角色 · {len(entries)} 条创作资料',cover(entries),lambda n=p:self.goto('项目',n)))
        available=self.measured_width or max(700,self.app.root.winfo_width()-245)
        width=max(146,min((available-32)//2,self.size.get()*2+30))
        self.cards(items[:2],width,2)
        self.header('最近创作')
        self.tiles(self.records[:9])
        if not self.records:self.app.label(self.grid,'整理创作记录或导入作品后，这里会出现最近的创作。',10,theme.p.muted).pack(anchor='w')
        if len(items)>2:
            self.header('其他项目');self.cards(items[2:],width,2,limit=len(items))

    def projects(self):
        self.header(self.project_name)
        entries=[r for r in self.records if self.project_of(r)==self.project_name]
        items=[]
        for k,(project,name,aliases) in self.catalog.roles.items():
            if project!=self.project_name:continue
            rs=[r for r in entries if r.role==k]
            if self.query.get() and not rs and self.query.get() not in ' '.join((name,*aliases)):continue
            if self.tag.get()!='全部阶段' and not rs:continue
            items.append((name,f'{len(rs)} 条资料',cover(rs),lambda key=k:self.goto('档案',self.project_name,key)))
        items.sort(key=lambda i:(i[2] is None,i[1]=='0 条资料'))
        batch=12
        self.page=min(self.page,max(0,(len(items)-1)//batch))
        self.cards(items[self.page*batch:],self.size.get(),self.columns())
        if len(items)>batch:self.pagination(len(items),batch)
        uncategorized=[r for r in entries if not r.role]
        if uncategorized:
            self.header('项目创作');self.tiles(uncategorized[:12])

    def columns(self):
        return max(2,min(5,(max(740,self.app.root.winfo_width())-250)//(self.size.get()+9)))

    def pagination(self,count,n):
        self.actions([(f'上一页',lambda:self.step_page(-1,count,n)),(f'下一页 · {self.page+1}/{(count+n-1)//n}',lambda:self.step_page(1,count,n))])

    def step_page(self,delta,count,n):
        self.page=max(0,min((count-1)//n,self.page+delta));self.render()

    def tiles(self,rows):
        items=[]
        for r in rows:
            pic=cover([r])
            if r.speaker=='文件':title=r.source
            else:title=self.catalog.roles.get(r.role,('',r.text.replace('\n',' ')[:22] or r.tag,''))[1]
            items.append((title,(r.time or '')[:10]+' · '+r.tag+' · '+evidence.state(r),pic,lambda row=r:self.entry(row)))
        if items:self.cards(items,self.size.get(),self.columns())

    def entry(self,r):
        self.focus=[r]
        try:dialog=self.detail()
        finally:self.focus=[]
        if not dialog:return
        def annotate():
            dialog.destroy()
            self.focus=[r]
            try:self.edit()
            finally:self.focus=[]
        tools=self.app.row(dialog)
        self.app.button(tools,'补充角色、阶段或首发链接',annotate)
        picture=cover([r])
        if picture:self.app.button(tools,'放大原图',lambda:self.open_images([picture]))

    def selected(self):
        if self.focus:return self.focus
        if self.role:return [r for r in self.records if r.role==self.role]
        if self.project_name:return [r for r in self.records if self.project_of(r)==self.project_name]
        return self.records

    def dossier(self):
        rows=[r for r in self.records if r.role==self.role]
        pr,name,aliases=self.catalog.roles.get(self.role,(self.project_name,'角色',()))
        best=cover(rows,True)
        self.cards([(name,pr+(' · '+aliases[0] if aliases else '')+(' · 最终成品' if best else ' · 尚无最终成品'),best or cover(rows),
                     lambda:self.open_images([best or cover(rows)]) if best or cover(rows) else None)],self.size.get(),1)
        self.actions([(t,lambda n=t:self.switch_tab(n)) for t in TABS])
        if self.tab==TABS[0]:
            for title in PROCESS:
                group=[r for r in rows if phase(r)==title]
                self.actions([(f'{title}　{len(group)}',lambda n=title:self.expand(n))])
                if self.section==title:
                    self.tiles([r for r in group if cover([r])][:3])
                    self.timeline(group)
        elif self.tab=='图片版本':
            seen=set();items=[]
            for r in rows:
                for p in r.pictures:
                    if p.digest and not p.missing and p.digest not in seen:
                        seen.add(p.digest);items.append((p.name,phase(r),p,lambda pic=p:self.inspect_pic(pic)))
            self.cards(items[self.page*12:],self.size.get(),self.columns())
            if len(items)>12:self.pagination(len(items),12)
            if not items:self.header('暂无可读取的图片版本')
            if len(self.tray)==2:self.actions([('对比已选两张',self.compare)])
        elif self.tab=='源文件':
            self.timeline([r for r in rows if r.tag=='源文件' or Path(r.source).suffix.lower() in SOURCE_EXT])
        else:
            for label,group in [('社交平台首发',[r for r in rows if r.link]),('商业授权',[r for r in rows if '授权' in r.tag or '授权' in r.source]),
                                ('创作证据',[r for r in rows if r.source_hash])]:
                self.actions([(label+'　'+str(len(group)),lambda n=label:self.expand(n))])
                if self.section==label:self.timeline(group)
        if self.tab==TABS[0]:self.actions([('查看完整时间线',lambda:self.expand('时间线'))])
        if self.section=='时间线':self.timeline(rows)

    def inspect_pic(self,pic):
        self.pick(pic);self.open_images([pic])
        if len(self.tray)==2:self.actions([('对比已选两张',self.compare)])

    def timeline(self,rows):
        if not rows:self.app.label(self.grid,'暂无已登记资料',10,theme.p.muted).pack(anchor='w')
        for r in rows[self.page*12:self.page*12+12]:
            label=(r.time[:10] or '时间未知')+'　'+r.tag+'　'+evidence.state(r)
            self.actions([(label,lambda row=r:self.entry(row))])
        if len(rows)>12:self.pagination(len(rows),12)

    def switch_tab(self,t):
        self.tab=t;self.section='';self.page=0;self.focus=[];self.render()

    def expand(self,n):
        self.section='' if self.section==n else n;self.page=0;self.render()

    def review(self,rows):
        groups=defaultdict(list)
        for r in rows:
            if r.verdict=='待确认' and self.matching(r):groups[(r.session,r.reason)].append(r)
        self.header('待确认',f'{sum(map(len,groups.values()))} 条资料，按会话和原因分为 {len(groups)} 组')
        ready=[r for r in self.app.history_batch.rows if r.verdict=='有效' and r.source_hash and not r.backed and not r.drive_pending]
        if ready:self.actions([(f'备份已确认资料 · {len(ready)} 条',lambda:self.backup_group(ready))])
        for (session,reason),group in groups.items():
            hint=next((r.text.replace('\n',' ')[:36] for r in group if r.text),'图片引用')
            self.actions([(f'{len(group)} 条 · {hint}',lambda g=group:self.group_dialog(g)),(reason,lambda g=group:self.group_dialog(g))])

    def group_dialog(self,group):
        win=tk.Toplevel(self.app.root);win.title('确认创作资料');win.transient(self.app.root)
        box=tk.Listbox(win,width=78,height=min(12,len(group)),selectmode='extended')
        for r in group:box.insert('end',(r.time[:10]+'　'+(r.text or r.tag).replace('\n',' ')[:60]))
        box.pack(padx=12,pady=10);box.selection_set(0,'end')
        opts={'保留为项目资料':None,**{p+' / '+n:k for k,(p,n,_) in self.catalog.roles.items()}}
        cb=ttk.Combobox(win,values=list(opts),state='readonly',width=48);cb.current(0);cb.pack()
        def finish(include):
            saved=self.app.store.get('artist-decisions',{}) or {}
            for i in box.curselection():
                r=group[i];r.verdict='有效' if include else '无关';r.reason='人工确认'
                r.role=opts[cb.get()] or '';r.backed=False;r.drive_pending=False
                saved[r.key]=dict(source=r.source_hash,role=r.role,decision=r.verdict)
            self.app.store.set('artist-decisions',saved)
            self.save_preview()
            win.destroy();self.render()
        line=self.app.row(win);self.app.button(line,'确认所选',lambda:finish(True));self.app.button(line,'忽略所选',lambda:finish(False))
        win.grab_set()

    def organize(self):
        self.scan(Path.home()/'.codex'/'sessions')

    def backup_group(self,rows):
        if self.app.busy:return
        if not messagebox.askyesno('归档创作资料',f'备份 {len(rows)} 条已确认的记录及可读取的图片？',parent=self.app.root):return
        def done(result):
            stats,error=result
            self.save_preview()
            self.app.status.set('　'.join(f'{k} {v}' for k,v in stats.items())+'　'+error)
            if self.live():self.render()
        self.app.run('正在归档有效创作资料…',lambda:evidence.backup(rows,evidence.ArchiveStorage(self.app.cloud),self.catalog),done)

    def save_preview(self):
        try:
            preview_cache.save(self.app.store,self.app.cloud.session['owner'],self.app.history_batch)
        except (ValueError,OSError):
            self.app.status.set('本次预览仍可使用，本机缓存空间不足或不可写')

    def scan_finished(self,batch):
        saved=self.app.store.get('artist-decisions',{}) or {}
        for r in batch.rows:
            value=saved.get(r.key)
            if value and value['source']==r.source_hash:
                r.role,r.verdict,r.reason=value['role'],value['decision'],'人工确认'
            previous=self.app.remote_art.get(r.key)
            if previous and previous.source_hash==r.source_hash and previous.role==r.role and previous.text==r.text and previous.stage==r.stage and previous.link==r.link:
                r.backed,r.drive_pending=previous.backed,previous.drive_pending
        if self.live():self.first()
        valid=[r for r in batch.rows if r.verdict=='有效' and r.source_hash and not r.backed and not r.drive_pending]
        pending=sum(r.verdict=='待确认' for r in batch.rows)
        self.app.status.set(f'已整理　有效 {sum(r.verdict=="有效" for r in batch.rows)} 条　待确认 {pending} 条　已过滤 {batch.stats["已过滤"]} 条')
        self.save_preview()
        if valid and self.live() and self.app.online:self.backup_group(valid)
