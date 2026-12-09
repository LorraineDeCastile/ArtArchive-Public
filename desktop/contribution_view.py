"""Image-first contribution records inside the existing three-column studio."""
from io import BytesIO
from pathlib import Path
import tkinter as tk
from tkinter import ttk,messagebox
from PIL import Image,ImageTk,ImageDraw
from desktop import contribution_sources as sources,contributions,drive,theme
from desktop.lightbox import Lightbox

class ContributionView(tk.Frame):
    def __init__(self,parent,desk,role):
        super().__init__(parent,bg=theme.p.bg)
        self.desk=desk;self.app=desk.app;self.role=role;self.signature=None;self.expanded=False;self.page=0
        self.images=[];self.doc=None
        head=tk.Frame(self,bg=theme.p.panel,padx=12,pady=10);head.pack(fill='x')
        tk.Label(head,text='人工设计贡献',bg=theme.p.panel,fg=theme.p.text,font=('Microsoft YaHei UI',12,'bold')).pack(side='left')
        ttk.Button(head,text='指定会话',command=desk.organize).pack(side='right')
        ttk.Button(head,text='检查新增记录',command=self.app.contributions.request).pack(side='right',padx=5)
        self.summary=tk.Label(self,anchor='w',bg=theme.p.bg,fg=theme.p.muted,padx=12,pady=7)
        self.summary.pack(fill='x')
        self.canvas=tk.Canvas(self,bg=theme.p.bg,highlightthickness=0)
        sb=ttk.Scrollbar(self,command=self.canvas.yview);sb.pack(side='right',fill='y')
        self.canvas.configure(yscrollcommand=sb.set);self.canvas.pack(fill='both',expand=True)
        self.body=tk.Frame(self.canvas,bg=theme.p.bg,padx=12);self.item=self.canvas.create_window(0,0,window=self.body,anchor='nw')
        self.canvas.bind('<Configure>',lambda e:self.canvas.itemconfigure(self.item,width=e.width))
        self.body.bind('<Configure>',lambda _:self.canvas.configure(scrollregion=self.canvas.bbox('all')))
        self.canvas.bind('<MouseWheel>',lambda e:self.canvas.yview_scroll(-int(e.delta/120)*3,'units'))
        self.after(250,self.poll);self.render()

    def poll(self):
        if not self.winfo_exists():return
        try:doc=self.app.contributions.document(self.role)
        except (OSError,ValueError):doc=None
        signature=(doc.get('input_signature') if doc else None,theme.p,self.expanded,self.page)
        if signature!=self.signature:self.signature=signature;self.doc=doc;self.render()
        self.after(1200,self.poll)

    def toggle(self):
        self.expanded=not self.expanded;self.page=0;self.signature=None;self.render()

    def image(self,ref,edge=850):
        root=drive.locate()
        if not root:raise ValueError('请先挂载 pCloud Drive')
        path=drive.resolve(root,ref['path'].split('/'),reading=True)
        with path.open('rb') as f:data=f.read(32*1024**2+1)
        if len(data)>32*1024**2 or contributions.analysis.digest(data)!=ref['sha256']:raise ValueError('图片原件缺失、变化或超过预览上限')
        with Image.open(BytesIO(data)) as im:
            im.load();result=im.convert('RGBA')
        if edge:result.thumbnail((edge,edge))
        return result

    def preview(self,row):
        try:
            refs=self.doc['images'];pairs=[]
            for key,title in [('before','修改前'),('intervention','本人上传'),('after','修改后')]:
                if key in row['images']:pairs.append((title,self.image(refs[row['images'][key]],None)))
            if pairs:Lightbox(self.app.root,pairs[:2])
        except (OSError,ValueError) as error:messagebox.showinfo('创作证据',str(error),parent=self)

    def source(self,row):
        win=tk.Toplevel(self);win.title('原始修改意见与来源');win.geometry('720x520')
        box=tk.Text(win,wrap='word',bg=theme.p.field,fg=theme.p.text,padx=12,pady=12)
        box.pack(fill='both',expand=True)
        box.insert('end',row['instruction']+'\n\n')
        for source in row['origins']:
            box.insert('end',f"会话 {source['session']}\n原始时间 {source['time']}\n原件 {source['source_name']}\n第 {source['line']} 行\n消息 SHA-256 {source['line_sha256']}\n\n")
        box.insert('end',row['attribution']+'\n'+row['check']['reason']);box.configure(state='disabled')
        def read_original():
            found={r['id']:r['paths'] for r in sources.discover(drive.locate())}
            origin=row['origins'][0]
            for path in found.get(origin['session'],[]):
                try:
                    with Path(path).open('rb') as stream:
                        for number,line in enumerate(stream,1):
                            if number==origin['line']:
                                if contributions.analysis.digest(line)!=origin['line_sha256']:raise ValueError('此设备原件行号或内容已变化')
                                from desktop import history,curation
                                import json
                                who,text,_=history.parts(json.loads(line))
                                raw=curation.request_text('\n'.join(text))
                                box.configure(state='normal');box.insert('end','\n原件现场读取\n'+raw);box.configure(state='disabled');return
                except (OSError,ValueError):continue
            messagebox.showinfo('原始会话','此设备缺少匹配的消息原件。已保留会话 ID、原始时间和消息指纹。',parent=win)
        ttk.Button(win,text='核对本机原始消息',command=read_original).pack(pady=6)

    def position(self,row):
        box=row['check'].get('current_box')
        if not box:return
        def work():
            root=drive.locate();desk=self.desk
            current,_=contributions.current_work(root,desk.assets,self.role)
            if not current:raise ValueError('当前作品不可读取')
            if current['hash']!=self.doc['current'].get('sha256'):raise ValueError('当前作品已变化，正在等候重新核对')
            image=current['image'].copy()
            ImageDraw.Draw(image).rectangle(box,outline='#E98AB5',width=max(3,image.width//350))
            return image
        self.app.run('读取当前作品位置…',work,lambda im:Lightbox(self.app.root,[('当前作品中的像素位置',im)]))

    def render(self):
        for child in self.body.winfo_children():child.destroy()
        self.images=[]
        if not self.doc:
            self.summary.configure(text='尚无可核对档案。指定会话后会自动检查，缺失来源会等待同步。')
            return
        stale=False
        lookup={a.path:a for a in self.desk.assets if a.stamp}
        for ref in self.doc.get('current',{}).get('files',[]):
            now=lookup.get(ref['path'])
            if now and (now.size,now.stamp)!=(ref['bytes'],ref['stamp']):stale=True
        rows=self.doc['records'];valid=[r for r in rows if r['check']['status']=='pixel-confirmed' and not stale]
        uncertain=[r for r in rows if r['check']['status']!='pixel-confirmed' or stale]
        self.summary.configure(text=f'{len(valid)} 项像素保留已核对 · {len(uncertain)} 项尚未核实 · Drive 已回读，服务器核验待完成')
        if stale:self.summary.configure(text='当前作品已更新，先前核对结果正在重新检查。')
        shown=sorted(valid+(uncertain if self.expanded else []),key=lambda r:r['original_time'])
        if not valid:
            tk.Label(self.body,text='尚无能够证明保留在当前作品中的贡献。',bg=theme.p.bg,fg=theme.p.muted,pady=12).pack(anchor='w')
        ttk.Button(self.body,text=('收起' if self.expanded else '展开')+f' {len(uncertain)} 项待核实线索',
                   command=self.toggle).pack(anchor='w',pady=7)
        for row in shown[self.page*12:(self.page+1)*12]:
            frame=tk.Frame(self.body,bg=theme.p.panel,padx=10,pady=9);frame.pack(fill='x',pady=5)
            tk.Label(frame,text=row['original_time'][:19].replace('T',' ')+'  ·  '+row['kind'],
                     bg=theme.p.panel,fg=theme.p.muted,anchor='w').pack(fill='x')
            ref=row.get('comparison') or self.doc['images'].get(row['images'].get('intervention'))
            if ref:
                try:
                    image=self.image(ref,650);image.thumbnail((max(200,self.canvas.winfo_width()-52),240))
                    photo=ImageTk.PhotoImage(image,master=self);self.images.append(photo)
                    label=tk.Label(frame,image=photo,bg=theme.p.preview,cursor='hand2');label.pack(fill='x',pady=6)
                    label.bind('<Double-1>',lambda _,r=row:self.preview(r))
                except (OSError,ValueError) as error:
                    tk.Label(frame,text=str(error),bg=theme.p.panel,fg=theme.p.muted).pack(anchor='w')
            text=tk.Label(frame,text=row['instruction'],bg=theme.p.panel,fg=theme.p.text,anchor='w',justify='left',
                          wraplength=max(200,self.canvas.winfo_width()-56));text.pack(fill='x',pady=4)
            tk.Label(frame,text=row['check']['reason'],bg=theme.p.panel,fg=theme.p.muted,anchor='w',wraplength=550).pack(fill='x')
            if row.get('missing'):
                tk.Label(frame,text='缺失资料 · '+'；'.join(row['missing'][:2]),bg=theme.p.panel,
                         fg=theme.p.muted,anchor='w',wraplength=550).pack(fill='x')
            bar=tk.Frame(frame,bg=theme.p.panel);bar.pack(fill='x',pady=(6,0))
            ttk.Button(bar,text='原始会话与意见',command=lambda r=row:self.source(r)).pack(side='left')
            if ref:ttk.Button(bar,text='放大对比',command=lambda r=row:self.preview(r)).pack(side='left',padx=5)
            if row['check'].get('current_box'):
                ttk.Button(bar,text='当前作品位置',command=lambda r=row:self.position(r)).pack(side='left')
        if len(shown)>12:
            def turn(delta):
                self.page=max(0,min((len(shown)-1)//12,self.page+delta));self.signature=None;self.render()
            bar=tk.Frame(self.body,bg=theme.p.bg);bar.pack(fill='x')
            ttk.Button(bar,text='上一页',command=lambda:turn(-1)).pack(side='left')
            ttk.Button(bar,text='下一页',command=lambda:turn(1)).pack(side='right')
        tk.Label(self.body,text=self.doc['limitation'],bg=theme.p.bg,fg=theme.p.muted,wraplength=600,
                 anchor='w',justify='left',pady=12).pack(fill='x')
