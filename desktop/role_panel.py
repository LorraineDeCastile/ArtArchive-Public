"""Compact role inspector shared by the gallery and mounted role directories."""
import os
import tkinter as tk
from tkinter import ttk, messagebox
from PIL import ImageTk
from app import backup_state
from desktop import file_catalog, library, theme
from desktop.file_icons import draw_source, draw_symbol


class RolePanel(tk.Frame):
    def __init__(self,parent,desk):
        super().__init__(parent,bg=theme.p.panel)
        self.desk=desk
        self.identity=None
        self.signature=None
        self.expanded=False
        self.more=False
        self.photo=None
        self.photo_key=None
        self.footer=tk.Frame(self,bg=theme.p.panel,padx=9,pady=6)
        self.footer.pack(side='bottom',fill='x')
        self.folder_button=tk.Button(self.footer,text='打开角色文件夹',command=self.open_folder,
                            bg=theme.p.selected,fg=theme.p.soft,activebackground=theme.p.line,
                            activeforeground=theme.p.text,bd=0,pady=7,cursor='hand2',font=('Microsoft YaHei UI',9))
        self.folder_button.pack(fill='x')
        self.canvas=tk.Canvas(self,bg=theme.p.panel,bd=0,highlightthickness=0)
        scroll=ttk.Scrollbar(self,command=self.canvas.yview,style='Studio.Vertical.TScrollbar')
        self.canvas.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right',fill='y')
        self.canvas.pack(fill='both',expand=True)
        self.body=tk.Frame(self.canvas,bg=theme.p.panel,padx=9,pady=6)
        self.window=self.canvas.create_window(0,0,window=self.body,anchor='nw')
        self.canvas.bind('<Configure>',lambda e:self.canvas.itemconfigure(self.window,width=e.width))
        self.body.bind('<Configure>',lambda _:self.canvas.configure(scrollregion=self.canvas.bbox('all')))

    def open_folder(self):
        try:
            path=file_catalog.resolve(self.desk.files.mounted(),self.folder)
            os.startfile(path,'open')
        except (OSError,ValueError) as error:
            messagebox.showinfo('打开角色文件夹',str(error),parent=self)

    def label(self,parent,text,size=9,bold=False,muted=False):
        return tk.Label(parent,text=text,anchor='w',bg=theme.p.panel,
                        fg=theme.p.muted if muted else theme.p.text,
                        font=('Microsoft YaHei UI',size,'bold' if bold else 'normal'))

    def line(self):
        tk.Frame(self.body,height=1,bg=theme.p.line).pack(fill='x',pady=7)

    def row(self,title,hint,command=None):
        frame=tk.Frame(self.body,bg=theme.p.panel)
        frame.pack(fill='x',pady=2)
        icon={'创作记录':'◷','交付物件':'▱','商业授权':'▤','Codex 会话':'◇','云端储存':'☁'}.get(title)
        if icon:self.label(frame,icon,muted=True).pack(side='left',padx=(0,6))
        self.label(frame,title).pack(side='left')
        self.label(frame,hint+('  ›' if command else ''),muted=True).pack(side='right')
        if command:self.bind_action(frame,command)

    def bind_action(self,widget,command,double=False):
        for target in (widget,*widget.winfo_children()):
            target.configure(cursor='hand2')
            target.bind('<Double-1>' if double else '<Button-1>',lambda _,fn=command:fn())

    def toggle(self,option):
        setattr(self,option,not getattr(self,option))
        self.signature=None
        self.show(self.asset)

    def show(self,a):
        self.asset=a
        desk=self.desk
        same=[v for v in desk.assets if (v.project,v.role)==(a.project,a.role)]
        cover=next(iter(library.role_covers(same)),a)
        files=desk.files.catalog
        folder=files.role_path(a.project,a.role)
        self.folder=folder
        identity=(a.project,a.role)
        if identity!=self.identity:
            self.expanded=self.more=False
            self.identity=identity
            self.canvas.yview_moveto(0)
        pairs,others=library.related_files(cover,same)
        linked=[v for v in [cover,*pairs,*others] if v.path and v.ext in ('.png','.psd','.psb')]
        records=[r for r in desk.records if desk.catalog.roles.get(r.role,('','',()))[:2]==identity]
        sessions={r.session for r in records if r.session}
        children=[e for e in files.children.get(folder,()) if e.folder]
        targets=[]
        for title in ('创作记录','交付物件','商业授权'):
            matches=[e for e in children if title in e.name]
            targets.append(matches[0].rel if len(matches)==1 else None)
        commercial=desk.commercial(a)
        signature=(identity,desk.role_title(a),cover.fingerprint,cover.kind,cover.status,folder,tuple(targets),commercial,
                   tuple((v.path,v.generated_src) for v in linked),len(records),len(sessions),self.more,self.expanded,theme.p,
                   cover.digest,desk.check_note)
        if self.signature!=signature:
            self.signature=signature
            for child in self.body.winfo_children():child.destroy()
            self.photo_key=None
            head=tk.Frame(self.body,bg=theme.p.panel);head.pack(fill='x')
            self.thumb=tk.Canvas(head,width=70,height=91,bg=theme.p.preview,highlightthickness=0)
            self.thumb.pack(side='left',padx=(0,8))
            title=tk.Frame(head,bg=theme.p.panel);title.pack(side='left',fill='x',expand=True)
            self.label(title,desk.role_title(a),12,True).pack(anchor='w')
            self.label(title,a.project+(' · 商业合同项目' if commercial else ''),muted=True).pack(anchor='w',pady=(5,0))
            stage='已确认定稿' if cover.confirmed else '未确认定稿'
            self.label(title,stage,muted=True).pack(anchor='w')
            self.line()
            self.label(self.body,'关联文件',bold=True).pack(anchor='w',pady=(0,4))
            for v in (linked if self.more else linked[:2]):
                row=tk.Frame(self.body,bg=theme.p.panel);row.pack(fill='x',pady=2)
                arrow=ttk.Button(row,text='↗',width=2,command=lambda path=v.path:desk.files.open(path))
                arrow.pack(side='right')
                entry=files.entries.get(v.path)
                if entry:
                    symbol=tk.Canvas(row,width=21,height=29,bg=theme.p.panel,bd=0,highlightthickness=0)
                    symbol.pack(side='left',padx=(0,4))
                    draw_symbol(symbol,entry,10,12,14)
                self.label(row,v.name).pack(fill='x')
                note='原始分层源文件' if v.ext in ('.psd','.psb') else '自动导出' if v.generated_src else 'PNG 图片'
                if v is cover:note+=' · 作品封面'
                self.label(row,note,8,muted=True).pack(fill='x')
                for widget in (row,*[w for w in row.winfo_children() if w!=arrow]):
                    widget.bind('<Double-1>',lambda _,path=v.path:desk.files.open(path))
            if not linked:self.label(self.body,'暂无关联 PNG 或 PSD',muted=True).pack(anchor='w')
            if len(linked)>2:self.row('其他关联文件','收起' if self.more else str(len(linked)-2)+' 份',lambda:self.toggle('more'))
            self.line()
            for i,title in enumerate(('创作记录','交付物件','商业授权')):
                target=targets[i]
                if i==0 and not commercial:        # a private creation: three whole pictures she chooses
                    self.row(title,'三阶段作品',lambda:desk.open_stages(a))
                    continue
                if target:self.row(title,'沿用现有目录' if i==0 else '查看文件夹',lambda path=target:desk.folder_view(path))
                elif i==0 and records:self.row(title,f'{len(records)} 条',lambda:desk.role_timeline(a))
                else:self.row(title,'暂无')
            if sessions:self.row('Codex 会话',f'{len(sessions)} 个',lambda:desk.role_timeline(a))
            else:self.row('Codex 会话','自动整理')
            short={backup_state.PENDING:'等待服务器确认',backup_state.UNKNOWN:'等待服务器确认',backup_state.MATCH:'已核对原件'}
            self.row('云端储存',short.get(cover.status,cover.status),lambda:self.toggle('expanded'))
            self.line()
            self.row('高级详情','收起' if self.expanded else '展开',lambda:self.toggle('expanded'))
            if self.expanded:
                detail='\n\n'.join([cover.status,backup_state.HELP,cover.path,'SHA-256  '+(cover.digest or '暂无指纹'),desk.check_note])
                desc=self.label(self.body,detail,9,muted=True);desc.configure(wraplength=max(145,self.canvas.winfo_width()-28),justify='left')
                desc.pack(fill='x')
            self.folder_button.configure(state='normal' if folder else 'disabled')
            def wheel(e):self.canvas.yview_scroll(-int(e.delta/120)*2,'units');return 'break'
            def bind_wheel(w):
                w.bind('<MouseWheel>',wheel)
                for child in w.winfo_children():bind_wheel(child)
            bind_wheel(self.body)
        im=desk.get_preview(cover) if cover.ext in library.PREVIEW else None
        if im is None and cover.ext in library.LAYERED and self.photo_key!=(cover.fingerprint,'file'):
            self.thumb.delete('all');draw_source(self.thumb,35,45,44)      # a work that has no PNG yet
            self.photo_key=(cover.fingerprint,'file')
        if im is not None and self.photo_key!=(cover.fingerprint,id(im)):
            tile=im.copy();tile.thumbnail((70,91))
            self.photo=ImageTk.PhotoImage(tile,master=self.thumb)
            self.thumb.delete('all');self.thumb.create_image(35,45,image=self.photo)
            self.photo_key=(cover.fingerprint,id(im))
        self.place(x=0,y=0,relwidth=1,relheight=1);self.lift()
