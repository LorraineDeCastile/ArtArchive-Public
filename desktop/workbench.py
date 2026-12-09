from collections import Counter
from datetime import datetime
from io import BytesIO
from pathlib import Path
from queue import Empty,SimpleQueue
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog
from desktop.psd_preview import composite
from PIL import Image, ImageOps, ImageTk
from desktop import evidence,history
from desktop.lightbox import Lightbox

from desktop import theme
VIEWS=('创作时间线','图片画廊','角色封面','108将总览','待确认')
FILTERS=('全部标签','提示词','修改意见','图片','会话','AI生成','人工标注','人工修改','最终成品','未备份','已备份','云端待确认')


def original(pic):
    with Image.open(BytesIO(pic.read())) as img:
        if img.width*img.height>50_000_000:
            raise ValueError('图片超过预览像素上限')
        img=composite(img)
        return ImageOps.exif_transpose(img).convert('RGB')


def cloud_rows(snapshot,cloud):
    from app import backup_state
    receipts=backup_state.latest(snapshot.get('events',[]))
    rows=[]
    assets={a['id']:a for a in snapshot.get('assets',[])}
    seen=set()
    for r in snapshot.get('records',[]):
        a=assets.get(r['asset_id'],{})
        dedup=(r.get('session_key'),r.get('record_key'),a.get('character_id'))
        if all(dedup[:2]) and dedup in seen:continue
        seen.add(dedup)
        rows.append(history.Record('record:'+r['id'],r.get('session_key') or '',a.get('original_name',''),r['line_no'],
                     r.get('source_time') or '',r['role'],r.get('body',''),a.get('character_id') or '',
                     '云端会话索引','会话',a.get('device') or '未知',source_hash=a.get('sha256') or '',backed=backup_state.status_for(a,receipts)==backup_state.MATCH,drive_pending=backup_state.status_for(a,receipts)!=backup_state.MATCH))
    for a in snapshot.get('assets',[]):
        if a['original_name'].startswith('ArtArchiveV3-'):
            continue
        if Path(a['original_name']).suffix.lower() not in history.IMAGE_EXT:
            continue
        pic=evidence.RemotePicture(dict(sha256=a.get('sha256') or '',name=a['original_name'],missing=''),{},cloud)
        pic.asset=a;pic.missing=''
        stage={'AI迭代':'AI生成','人工标注':'人工标注','人工精修':'人工修改','最终成品':'最终成品'}.get(a['kind'],'待确认')
        rows.append(history.Record('asset:'+a['id'],'',a['original_name'],0,a.get('original_time') or '',
                 '文件',a.get('note',''),a.get('character_id') or '','云端索引','图片',a.get('device') or '未知',
                 [pic],a.get('sha256') or '',stage=stage,backed=backup_state.status_for(a,receipts)==backup_state.MATCH,drive_pending=backup_state.status_for(a,receipts)!=backup_state.MATCH))
    return rows


class Workbench:
    def __init__(self,studio):
        self.app=studio
        self.frame=tk.Frame(studio.body,bg=theme.p.bg);self.frame.pack(fill='both',expand=True)
        self.view='创作时间线';self.page=0;self.generation=0;self.tray=[];self.photos=[]
        self.query=tk.StringVar();self.project=tk.StringVar(value='全部项目')
        self.tag=tk.StringVar(value='全部标签');self.role='';self.day='';self.size=tk.IntVar(value=180)
        self.metrics=tk.StringVar()
        top=studio.row(self.frame)
        studio.button(top,'选择 Codex 会话',studio.organize,True)
        studio.button(top,'授权图片目录',self.authorize)
        studio.button(top,'读取云端证据',self.restore)
        studio.button(top,'扫描统计',self.stats)
        filters=studio.row(self.frame)
        self.search=ttk.Entry(filters,textvariable=self.query,width=23);self.search.pack(side='left',padx=(0,4))
        self.projectbox=ttk.Combobox(filters,textvariable=self.project,state='readonly',width=16)
        self.projectbox.pack(side='left',padx=3)
        self.tagbox=ttk.Combobox(filters,textvariable=self.tag,values=FILTERS,state='readonly',width=11)
        self.tagbox.pack(side='left',padx=3)
        studio.button(filters,'清除筛选',self.reset)
        self.search.bind('<KeyRelease>',lambda _:self.first())
        for box in (self.projectbox,self.tagbox):
            box.bind('<<ComboboxSelected>>',lambda _:self.first())
        tabs=studio.row(self.frame)
        self.tabs={}
        for view in VIEWS:
            self.tabs[view]=studio.button(tabs,view,lambda v=view:self.switch(v))
        self.tools=studio.row(self.frame)
        self.info=tk.Label(self.frame,textvariable=self.metrics,fg=theme.p.muted,bg=theme.p.bg,anchor='w')
        self.info.pack(fill='x',pady=(3,6))
        self.content=tk.Frame(self.frame,bg=theme.p.bg);self.content.pack(fill='both',expand=True)
        self.render()

    def live(self):
        return self.frame.winfo_exists()

    def reset(self):
        self.role='';self.day='';self.tag.set(FILTERS[0]);self.project.set('全部项目');self.query.set('');self.first()

    def switch(self,view):
        self.view=view;self.role='';self.day='';self.first()

    def first(self):
        self.page=0;self.render()

    def step(self,n):
        self.page=max(0,self.page+n);self.render()

    def allrows(self):
        rows={r.key:r for r in cloud_rows(self.app.snapshot,self.app.cloud)}
        rows.update((r.key,r) for r in self.app.history_batch.rows)
        return list(rows.values())

    def matches(self,r):
        project,name,aliases=self.catalog.roles.get(r.role,(r.project_hint or '未分配项目','待确认',()))
        q=self.query.get().strip().casefold()
        tag=self.tag.get()
        return ((not self.role or r.role==self.role) and self.project.get() in ('全部项目',project)
                and (tag=='全部标签' or tag in (r.tag,r.stage,evidence.state(r)) or tag=='云端待确认' and r.drive_pending or tag=='图片' and r.pictures)
                and (not q or q in ' '.join([project,name,*aliases,r.text,r.source,r.tag,r.stage,r.session,r.link,
                                             *(p.name for p in r.pictures)]).casefold()))

    def render(self):
        if not self.live():return
        self.generation+=1;self.photos=[];self.table=None
        self.catalog=history.Catalog(self.app.snapshot)
        self.projectbox.configure(values=('全部项目',*sorted(self.catalog.projects),'未分配项目'))
        for w in (*self.content.winfo_children(),*self.tools.winfo_children()): w.destroy()
        for view,b in self.tabs.items():
            b.configure(bg=theme.p.accent if view==self.view else theme.p.panel,fg=theme.p.bg if view==self.view else theme.p.text)
        rows=sorted((r for r in self.allrows() if self.matches(r)),key=lambda r:r.time,reverse=True)
        if self.view=='待确认':
            rows=[r for r in rows if not r.role]
        self.filtered=rows
        if self.view in ('创作时间线','待确认'):
            self.table_view(rows)
        else:
            self.gallery(rows)

    def pager(self,total,step):
        count=max(1,(total+step-1)//step);self.page=min(self.page,count-1)
        nav=tk.Frame(self.content,bg=theme.p.bg);nav.pack(side='bottom',fill='x')
        self.app.button(nav,'上一页',lambda:self.step(-1))
        self.app.label(nav,f'{self.page+1} / {count}',10,theme.p.muted).pack(side='left',padx=8)
        self.app.button(nav,'下一页',lambda:self.step(1))
        return slice(step*self.page,step*(self.page+1))

    def table_view(self,rows):
        for label,action in [('查看原文',self.detail),('整理所选',self.edit),('备份所选',self.backup),('备份原会话',self.raw_backup),('导出报告',self.report)]:
            self.app.button(self.tools,label,action)
        selected_role=self.catalog.roles.get(self.role,('','全部角色',()))[1]
        self.metrics.set(f'{selected_role}   /   {len(rows)} 条记录   ·   Ctrl 或 Shift 多选')
        if rows and self.view=='创作时间线':
            rows=self.date_strip(rows)
        page=rows[self.pager(len(rows),120)]
        self.table=ttk.Treeview(self.content,columns=('time','kind','role','body','status'),show='headings',selectmode='extended')
        for k,title,width in [('time','原始时间',140),('kind','标签',68),('role','角色',72),('body','内容',235),('status','备份',80)]:
            self.table.heading(k,text=title);self.table.column(k,width=width,minwidth=48)
        scroll=ttk.Scrollbar(self.content,command=self.table.yview)
        self.table.configure(yscrollcommand=scroll.set);scroll.pack(side='right',fill='y');self.table.pack(fill='both',expand=True)
        self.visible={r.key:r for r in page}
        for r in page:
            stamp=datetime.fromisoformat(r.time).astimezone().strftime('%m-%d %H:%M') if r.time else '未知'
            name=self.catalog.roles.get(r.role,('','待确认',()))[1]
            self.table.insert('','end',iid=r.key,values=(stamp,r.tag,name,(r.text or r.source).replace('\n',' ')[:100],evidence.state(r)),
                              tags=('marked' if r.tag=='修改意见' else 'normal',))
        self.table.tag_configure('marked',foreground=theme.p.soft)
        self.table.bind('<Double-1>',lambda _:self.detail())

    def date_strip(self,rows):
        def local_day(r):
            return datetime.fromisoformat(r.time).astimezone().date().isoformat() if r.time else ''
        dates=Counter(local_day(r) for r in rows if r.time)
        if not dates:return rows
        days=sorted(dates)
        chart=tk.Canvas(self.content,height=54,bg=theme.p.panel,highlightthickness=0)
        chart.pack(fill='x',pady=(0,5))
        def draw(event):
            chart.delete('all')
            step=max(1,(event.width-20)/len(days));peak=max(dates.values())
            for i,day in enumerate(days):
                x=10+i*step;h=max(2,round(29*dates[day]/peak))
                chart.create_rectangle(x,34-h,x+max(1,step-2),34,fill=theme.p.soft if self.day==day else theme.p.accent,outline='')
            chart.create_text(10,44,text=days[0],anchor='w',fill=theme.p.muted)
            chart.create_text(event.width-10,44,text=days[-1],anchor='e',fill=theme.p.muted)
        def pick(event):
            idx=min(len(days)-1,max(0,int((event.x-10)/max(1,(chart.winfo_width()-20)/len(days)))))
            self.day='' if self.day==days[idx] else days[idx];self.first()
        chart.bind('<Configure>',draw);chart.bind('<Button-1>',pick)
        if self.day:
            self.metrics.set('日期 '+self.day+'　·　再点日期柱或清除筛选可查看全部')
            return [r for r in rows if local_day(r)==self.day]
        return rows

    def selected(self):
        rows=[self.visible[k] for k in self.table.selection()] if self.table else []
        if not rows:self.app.status.set('请先选择要处理的记录')
        return rows

    def gallery(self,rows):
        app=self.app
        for size,label in [(136,'小图'),(180,'中图'),(244,'大图')]:
            app.button(self.tools,label,lambda n=size:self.resize(n))
        app.button(self.tools,'比较所选两张',self.compare)
        byrole={}; pics={}
        for r in rows:
            for p in r.pictures:
                if p.digest and not p.missing:
                    pics.setdefault(p.digest,(p.name,r.role,p))
                    byrole.setdefault(r.role,p)
        if self.view=='图片画廊':
            cards=list(pics.values())
        else:
            keys=self.catalog.roster if self.view=='108将总览' else list(self.catalog.roles)
            counts=Counter(r.role for r in rows)
            cards=[]
            for key in keys:
                project,name,aliases=self.catalog.roles[key]
                if self.project.get() not in ('全部项目',project):continue
                if self.query.get() and self.query.get().casefold() not in ' '.join((project,name,*aliases)).casefold() and not counts[key]:continue
                if self.tag.get()!='全部标签' and not counts[key]:continue
                seq=(str(self.catalog.roster.index(key)+1).zfill(3)+'  ') if key in self.catalog.roster else ''
                cards.append((seq+name+'  ·  '+str(counts[key]),key,byrole.get(key)))
        self.metrics.set(f'{len(cards)} 项　·　对比已选 {len(self.tray)}/2')
        width=self.size.get();cols=max(2,min(5,(max(600,self.app.root.winfo_width()-250))//(width+12)))
        current=cards[self.pager(len(cards),cols*2)]
        # Scrolling keeps the second row accessible on small laptop screens.
        canvas=tk.Canvas(self.content,bg=theme.p.bg,highlightthickness=0)
        scroll=ttk.Scrollbar(self.content,command=canvas.yview);scroll.pack(side='right',fill='y')
        canvas.configure(yscrollcommand=scroll.set);canvas.pack(fill='both',expand=True)
        grid=tk.Frame(canvas,bg=theme.p.bg);canvas.create_window(0,0,window=grid,anchor='nw')
        grid.bind('<Configure>',lambda _:canvas.configure(scrollregion=canvas.bbox('all')))
        thumbs=[]
        for i,(name,key,pic) in enumerate(current):
            card=tk.Frame(grid,bg=theme.p.panel,padx=4,pady=4);card.grid(row=i//cols,column=i%cols,padx=3,pady=4,sticky='nw')
            area=tk.Canvas(card,width=width,height=int(width*.70),bg=theme.p.field,highlightthickness=0);area.pack()
            area.create_text(width/2,width*.35,text='暂无封面' if not pic else '读取预览…',fill=theme.p.muted)
            title=tk.Label(card,text=name[:24],bg=theme.p.panel,fg=theme.p.text,anchor='w');title.pack(fill='x')
            if self.view=='图片画廊':
                area.bind('<Button-1>',lambda _,p=pic:self.open_images([p]))
                tk.Button(card,text='选择对比',bg=theme.p.panel,fg=theme.p.accent,relief='flat',command=lambda p=pic:self.pick(p)).pack(anchor='w')
            else:
                for w in (title,area):w.bind('<Button-1>',lambda _,k=key:self.role_page(k))
            if pic:thumbs.append((area,pic))
        if not cards:
            app.label(grid,'当前筛选下没有可预览的图片。可扫描会话，或授权其引用的图片目录。',10,theme.p.muted).pack(pady=24)
        if thumbs:
            self.load_thumbs(thumbs,width,self.generation)

    def load_thumbs(self,thumbs,width,generation):
        if not self.live() or generation!=self.generation:return
        if self.app.busy:
            self.frame.after(200,lambda:self.load_thumbs(thumbs,width,generation));return
        def load():
            images=[]
            for widget,p in thumbs:
                try:
                    im=original(p);im.thumbnail((width,int(width*.7)));images.append(im)
                except Exception:
                    images.append(None)
            return images
        def show(images):
            if not self.live() or generation!=self.generation:return
            for (w,_),im in zip(thumbs,images):
                w.delete('all')
                if im is None:
                    w.create_text(width/2,width*.35,text='预览不可用',fill=theme.p.muted)
                else:
                    photo=ImageTk.PhotoImage(im);self.photos.append(photo)
                    w.create_image(width/2,width*.35,image=photo)
        self.app.run('读取本页缩略图…',load,show)

    def role_page(self,key):
        self.role=key;self.view='创作时间线';self.first()

    def resize(self,width):
        self.size.set(width);self.first()

    def pick(self,p):
        if p in self.tray:self.tray.remove(p)
        else:self.tray=(self.tray+[p])[-2:]
        self.metrics.set('对比已选 '+str(len(self.tray))+'/2　'+' / '.join(i.name for i in self.tray))

    def compare(self):
        if len(self.tray)==2:self.open_images(self.tray[:])
        else:self.app.status.set('请在图片画廊选择两个版本')

    def open_images(self,pictures):
        self.app.run('读取原图…',lambda:[(p.name,original(p)) for p in pictures],
                     lambda images:Lightbox(self.app.root,images) if self.live() else None)

    def authorize(self):
        p=filedialog.askdirectory(parent=self.app.root,title='允许读取会话所引用图片的目录')
        if p:
            path=history.safe_root(p)
            self.app.media_roots=tuple(dict.fromkeys((*self.app.media_roots,path)))
            self.app.status.set('本次登录已授权图片目录。重新扫描后可加载对应图片。')

    def scan(self,root=None):
        if self.app.busy:return
        default=Path.home()/'.codex'/'sessions'
        p=root or filedialog.askdirectory(parent=self.app.root,title='选择只读预览的 Codex 会话目录',
                                          initialdir=str(default) if default.exists() else None)
        if not p:return
        progress=SimpleQueue()
        def poll():
            latest=None
            try:
                while True:latest=progress.get_nowait()
            except Empty:pass
            if latest and self.app.busy:self.app.status.set(f'只读扫描　{latest[0]} / {latest[1]} 个文件')
            if self.app.busy:self.app.root.after(140,poll)
        def done(batch):
            old={r.key:r for r in self.app.history_batch.rows}
            for i,r in enumerate(batch.rows):
                prior=old.get(r.key)
                if prior and prior.source_hash==r.source_hash and prior.text==r.text:
                    r.stage,r.link=prior.stage,prior.link
                    if prior.reason=='人工确认':r.role,r.reason,r.verdict=prior.role,prior.reason,prior.verdict
                    r.drive_pending=prior.drive_pending and [p.digest for p in prior.pictures]==[p.digest for p in r.pictures]
                    r.backed=prior.backed and [p.digest for p in prior.pictures]==[p.digest for p in r.pictures]
            known_raw={a.get('sha256') for a in self.app.snapshot.get('assets',[]) if a['original_name'].lower().endswith('.jsonl')}
            pending={a.get('sha256') for a in self.app.snapshot.get('assets',[]) if a.get('pc_file_id','').startswith('drive:')}
            batch.drive_sources=set(batch.sources)&(pending|self.app.history_batch.drive_sources)
            batch.uploaded_sources=set(batch.sources)&((known_raw-pending)|self.app.history_batch.uploaded_sources)
            self.app.history_batch=batch
            if hasattr(self,'scan_finished'):
                self.scan_finished(batch)
                return
            if self.live():self.first()
            self.app.status.set('只读预览完成　'+'　'.join(f'{k} {v}' for k,v in batch.stats.items()))
        snapshot=self.app.snapshot;media=self.app.media_roots
        self.app.run('正在枚举会话文件…',lambda:history.preview(p,snapshot,media,lambda n,t:progress.put((n,t))),done)
        self.app.root.after(140,poll)

    def stats(self):
        b=self.app.history_batch
        text='\n'.join(f'{k}　{v}' for k,v in b.stats.items()) or '尚未扫描'
        text+='\n\n'+'\n'.join(b.issues[:25])
        messagebox.showinfo('扫描统计',text.strip(),parent=self.app.root)

    def detail(self):
        selected=self.selected()
        if not selected:return
        r=selected[0]
        dlg=tk.Toplevel(self.app.root);dlg.title('记录与来源');dlg.geometry('720x510');dlg.transient(self.app.root);dlg.grab_set()
        if r.source_hash in self.app.history_batch.sources:
            bar=tk.Frame(dlg,bg=theme.p.panel);bar.pack(fill='x')
            batch=self.app.history_batch
            src_status='原会话 Drive 已写入 · 云端待确认' if r.source_hash in batch.drive_sources else '原会话已备份' if r.source_hash in batch.uploaded_sources else '完整原会话未备份'
            tk.Label(bar,text=src_status,bg=theme.p.panel,fg=theme.p.text).pack(side='left',padx=8)
        box=tk.Text(dlg,wrap='word',bg=theme.p.bg,fg=theme.p.text,padx=12,pady=12)
        scroll=ttk.Scrollbar(dlg,command=box.yview);box.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right',fill='y');box.pack(fill='both',expand=True)
        head,lines=next(evidence.report_sections([r],self.catalog))
        box.insert('1.0',head+'\n'+r.reason+'\n\n'+'\n\n'.join(x for x in lines if x))
        box.configure(state='disabled')
        return dlg

    def edit(self):
        rows=self.selected()
        if not rows:return
        dlg=tk.Toplevel(self.app.root);dlg.title('整理记录');dlg.transient(self.app.root);dlg.grab_set()
        options={'保持原角色':None,'待确认':''}
        options.update({p+' / '+n+'  ['+k[:8]+']':k for k,(p,n,_) in self.catalog.roles.items()})
        fields=[]
        for text,vals in [('角色',tuple(options)),('创作阶段',('保持原阶段',*history.STAGES)),('记录标签',('保持原标签','提示词','修改意见','图片','会话'))]:
            ttk.Label(dlg,text=text).pack(anchor='w',padx=12)
            cb=ttk.Combobox(dlg,values=vals,width=43,state='readonly');cb.current(0);cb.pack(padx=12,pady=4);fields.append(cb)
        ttk.Label(dlg,text='首发链接（留空保留现值）').pack(anchor='w',padx=12)
        link=ttk.Entry(dlg,width=48);link.pack(padx=12,pady=6)
        def save():
            try:url=history.check_link(link.get())
            except ValueError as e:
                messagebox.showerror('首发链接',str(e),parent=dlg);return
            role=options[fields[0].get()]
            known={r.key for r in self.app.history_batch.rows}
            for r in rows:
                if role is not None:r.role,r.reason,r.verdict=role,'人工确认','有效' if role else '待确认'
                if fields[1].current():r.stage=fields[1].get()
                if fields[2].current():r.tag=fields[2].get()
                if url:r.link=url
                r.drive_pending=False
                r.backed=False
                if r.key not in known:self.app.history_batch.rows.append(r)
            dlg.destroy();self.render()
            if hasattr(self,'save_preview'):self.save_preview()
            self.app.status.set('本次整理保存在预览中，变更尚未备份')
        ttk.Button(dlg,text='应用到所选记录',command=save).pack(pady=10)

    def backup(self):
        rows=self.selected()
        if not rows or self.app.busy:return
        if not messagebox.askyesno('确认备份',f'将所选 {len(rows)} 条记录的可见正文、来源信息和可读取图片存入 pCloud 专用目录？完整 JSONL 可在导入页另行选择。',parent=self.app.root):return
        def done(result):
            stats,why=result
            if self.live():self.render()
            self.app.status.set('　'.join(f'{k} {v}' for k,v in stats.items())+'　'+why)
        self.app.run('正在核验 pCloud 目录并备份…',lambda:evidence.backup(rows,evidence.ArchiveStorage(self.app.cloud),self.catalog),done)

    def restore(self):
        if self.app.busy:return
        snapshot=self.app.snapshot
        def done(rows):
            existing={r.key:r for r in self.app.history_batch.rows}
            for r in rows:
                prior=existing.get(r.key)
                if not prior or prior.backed:
                    existing[r.key]=r
                elif evidence.packed(evidence.document(prior,self.catalog))==evidence.packed(evidence.document(r,self.catalog)):
                    prior.backed=r.backed
                    prior.drive_pending=r.drive_pending
            self.app.history_batch.rows=list(existing.values())
            if self.live():self.first()
            self.app.status.set(f'已读取 {len(rows)} 条云端证据')
        self.app.run('读取已备份的证据文件…',lambda:evidence.restore(snapshot,self.app.cloud),done)

    def raw_backup(self):
        rows=self.selected()
        if self.app.busy or not rows:return
        batch=self.app.history_batch
        hashes={r.source_hash for r in rows if r.source_hash in batch.sources}
        if not hashes:
            self.app.status.set('请先扫描原始会话，并选择对应记录');return
        if messagebox.askyesno('备份完整原件',f'所选记录来自 {len(hashes)} 份原会话。上传这些完整 JSONL，包括所选记录以外的消息与工具记录？',parent=self.app.root):
            self.app.run('核验并增量备份完整原件…',lambda:evidence.backup_sources(batch,hashes,evidence.ArchiveStorage(self.app.cloud)),
                         lambda counts:self.app.status.set('　'.join(f'{k} {v}' for k,v in counts.items())))

    def report(self):
        rows=self.selected()
        if not rows:return
        name=filedialog.asksaveasfilename(parent=self.app.root,title='导出所选资料的创作过程报告',defaultextension='.pdf',
                                          filetypes=[('PDF 报告','*.pdf'),('HTML 报告','*.html')])
        if not name:return
        def export():
            path=Path(name)
            data=evidence.report_bytes(rows,self.catalog,path.suffix.lower()[1:])
            try:
                with path.open('xb') as f:f.write(data)
            except FileExistsError:
                raise ValueError('目标文件已存在，请使用新名称')
        self.app.run('生成创作过程报告…',export,lambda _:self.app.status.set('报告已导出；备份状态保持原值'))
