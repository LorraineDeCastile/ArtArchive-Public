"""Folder-first browser inside the existing desktop workbench."""
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import PurePosixPath
import os
import subprocess
import tkinter as tk
from tkinter import ttk,messagebox
from PIL import ImageTk
from desktop import drive,file_catalog as files,theme
from desktop.role_panel import RolePanel
from desktop.sidebar import SidebarTree
from desktop.file_icons import draw_source, draw_symbol, draw_tile, file_palette
from desktop.sidebar import padlock

WORKERS=ThreadPoolExecutor(max_workers=3,thread_name_prefix='FileCatalog')


def size_label(value):
    for unit in ('B','KB','MB','GB'):
        if value<1024:return f'{value:.0f} {unit}' if unit=='B' else f'{value:.1f} {unit}'
        value/=1024
    return f'{value:.1f} TB'


class FileBrowser:
    def __init__(self,desk):
        self.desk=desk;self.app=desk.app
        self.frame=tk.Frame(desk.frame,bg=theme.p.bg)
        self.key='file-tree-v1-'+desk.profile_id
        # what was listed before the archive was rearranged is shown under the names of today until it is read again
        kept=[dict(row,rel=drive.today(row['rel'])) for row in self.app.store.get(self.key,[]) if isinstance(row.get('rel'),str)]
        self.catalog=files.Catalog.load(row for row in kept if drive.LEGACY or row['rel'].split('/')[0] not in (*drive.FORMER,*drive.RETIRED))
        self.cwd='';self.selection='';self.desired=None
        self.view=tk.StringVar(value='缩略图');self.kind=tk.StringVar(value='所有类型')
        self.sort=tk.StringVar(value='编号');self.reverse=False
        self.scan_job=None;self.alarm=None;self.root=None
        self.cache=OrderedDict();self.jobs={};self.issues=[];self.display={};self.paint_event=None
        self.rows=[];self.caption=tk.StringVar()
        self.make()
        self.refresh_tree();self.render()
        self.frame.after(100,self.scan)
        self.frame.after(120,self.poll)

    def make(self):
        panes=tk.PanedWindow(self.frame,orient='horizontal',bg=theme.p.line,sashwidth=4,bd=0)
        panes.pack(fill='both',expand=True)
        left=tk.Frame(panes,bg=theme.p.panel);center=tk.Frame(panes,bg=theme.p.bg)
        right=tk.Frame(panes,bg=theme.p.panel,padx=6,pady=5)
        panes.add(left,width=274,minsize=140,stretch='never');panes.add(center,minsize=260,stretch='always')
        panes.add(right,width=264,minsize=150,stretch='never')
        tk.Label(left,text='档案目录',bg=theme.p.panel,fg=theme.p.muted,anchor='w',padx=10,pady=8).pack(fill='x')
        self.tree=SidebarTree(left)
        sb=ttk.Scrollbar(left,command=self.tree.yview);self.tree.configure(yscrollcommand=sb.set)
        sb.pack(side='right',fill='y');self.tree.pack(fill='both',expand=True)
        self.tree.bind('<<TreeviewSelect>>',self.on_tree)
        self.crumb=tk.Frame(center,bg=theme.p.panel);self.crumb.pack(fill='x')
        bar=tk.Frame(center,bg=theme.p.bg,padx=4,pady=4);bar.pack(fill='x')
        self.view_buttons={}
        for name,caption in [('缩略图','▦'),('详细列表','☷')]:
            button=ttk.Button(self.crumb,text=caption,width=3,command=lambda v=name:self.change_view(v))
            self.view_buttons[name]=button
            button.pack(side='right')
        self.pathbar=tk.Frame(self.crumb,bg=theme.p.panel);self.pathbar.pack(side='left',fill='x',expand=True)
        for var,opts,width in [(self.kind,files.TYPES,10),
                               (self.sort,('名称','编号','格式','修改日期','大小'),8)]:
            box=ttk.Combobox(bar,textvariable=var,values=opts,state='readonly',width=width)
            box.pack(side='left',padx=2);box.bind('<<ComboboxSelected>>',lambda _:self.render())
        self.order=ttk.Button(bar,text='↑',width=3,command=self.flip);self.order.pack(side='left')
        theme.ThumbnailScale(bar,self.desk.scale,self.schedule_paint).pack(side='right',padx=4)
        tk.Label(bar,text='缩略图',bg=theme.p.bg,fg=theme.p.muted,font=('Microsoft YaHei UI',9)).pack(side='right')
        tk.Label(bar,textvariable=self.caption,bg=theme.p.bg,fg=theme.p.muted).pack(side='right',padx=8)
        self.area=tk.Frame(center,bg=theme.p.preview);self.area.pack(fill='both',expand=True)
        self.canvas=tk.Canvas(self.area,bg=theme.p.preview,bd=0,highlightthickness=0)
        self.table=ttk.Treeview(self.area,columns=('name','type','date','size'),show='headings',selectmode='browse')
        for k,title,width,sort in [('name','名称',190,'名称'),('type','格式',70,'格式'),('date','修改日期',132,'修改日期'),('size','大小 / 数量',83,'大小')]:
            self.table.heading(k,text=title,command=lambda s=sort:self.by_column(s))
            self.table.column(k,width=width,minwidth=40,stretch=k=='name')
        self.scroll=ttk.Scrollbar(self.area,command=self.scroll_view);self.scroll.pack(side='right',fill='y')
        self.canvas.configure(yscrollcommand=self.scroll.set);self.table.configure(yscrollcommand=self.scroll.set)
        self.canvas.bind('<Map>',lambda _:self.schedule_paint())
        self.canvas.bind('<Configure>',lambda _:self.schedule_paint())
        self.canvas.bind('<MouseWheel>',self.wheel)
        self.canvas.bind('<Button-1>',lambda e:self.select(self.hit(e)))
        self.canvas.bind('<Double-Button-1>',lambda e:self.open(self.hit(e)))
        self.canvas.bind('<Button-3>',lambda e:self.menu(e,self.hit(e)))
        self.table.bind('<<TreeviewSelect>>',lambda _:self.select(next(iter(self.table.selection()),'')))
        self.table.bind('<Double-Button-1>',lambda e:self.open(self.table.identify_row(e.y)))
        self.table.bind('<Return>',lambda _:self.open(self.selection))
        self.table.bind('<Button-3>',lambda e:self.menu(e,self.table.identify_row(e.y)))
        self.poster=tk.Canvas(right,height=145,bg=theme.p.preview,highlightthickness=0)
        self.poster.pack(fill='x')
        self.info=tk.Text(right,wrap='word',bg=theme.p.panel,fg=theme.p.text,font=('Microsoft YaHei UI',10),bd=0,highlightthickness=0)
        self.action=ttk.Button(right,text='打开',command=lambda:self.open(self.selection));self.action.pack(side='bottom',fill='x')
        self.reveal=ttk.Button(right,text='在资源管理器中定位',command=lambda:self.open(self.selection,'reveal'))
        self.reveal.pack(side='bottom',fill='x',pady=4)
        self.info.pack(fill='both',expand=True,pady=(8,4))
        self.role_panel=RolePanel(right,self.desk)

    def change_view(self,name):
        self.view.set(name);self.render()

    def live(self):return self.desk.live() and self.frame.winfo_exists()

    def mounted(self):
        return getattr(self.app,'test_mount',None) or (drive.locate() if self.app.online else None)

    def scan(self):
        if not self.live() or self.scan_job:return
        self.root=self.mounted()
        if self.root:self.scan_job=WORKERS.submit(files.scan,self.root,self.catalog)
        elif self.frame.winfo_ismapped():self.caption.set('离线索引')
        if self.alarm:self.frame.after_cancel(self.alarm)
        self.alarm=self.frame.after(30000,self.scan)

    def poll(self):
        if not self.live():return
        if self.scan_job and self.scan_job.done():
            job,self.scan_job=self.scan_job,None
            try:
                result,issues=job.result()
                changed=result.entries!=self.catalog.entries
                roles=self.desk.role_folders()
                self.catalog=result;self.issues=issues
                if changed:
                    position=(self.table if self.view.get()=='详细列表' else self.canvas).yview()
                    self.refresh_tree();self.render()
                    if position:(self.table if self.view.get()=='详细列表' else self.canvas).yview_moveto(position[0])
                    self.app.store.set(self.key,result.dump())
                    if self.desk.role_folders()!=roles:self.desk.roles_changed()    # a role archive was added or removed
                if self.desired:self.follow(*self.desired)
                if issues:self.caption.set(f'{len(issues)} 处读取受限')
            except (OSError,ValueError) as exc:self.caption.set(str(exc)[:45])
        done=False
        for key,job in list(self.jobs.items()):
            if not job.done():continue
            del self.jobs[key]
            try:self.cache[key]=job.result()
            except Exception:self.cache[key]=None
            done=True
        while len(self.cache)>220:self.cache.popitem(last=False)
        if done and self.frame.winfo_ismapped():self.schedule_paint();self.inspect()
        self.frame.after(120,self.poll)

    def refresh_tree(self):
        rootid='@'
        if not self.tree.exists(rootid):self.tree.insert('','end',iid=rootid,text='ArtArchive',open=True)
        self.tree.set_node(rootid,'ArtArchive',self.catalog.counts[''])
        desired={rootid}
        # The folders of the archive in two groups: her work, and what the program keeps for itself (locked).
        for group in files.GROUPS:
            iid='#'+group;desired.add(iid)
            if not self.tree.exists(iid):self.tree.insert(rootid,'end',iid=iid,open=True)
            self.tree.set_node(iid,group,None,'group')
        for e in sorted((x for x in self.catalog.entries.values() if x.folder),key=lambda x:(x.rel.count('/'),x.rel.casefold())):
            kept=files.locked(e.rel)
            iid='/'+e.rel;parent='/'+e.parent if e.parent else '#'+files.GROUPS[kept]
            if not self.tree.exists(parent):continue
            desired.add(iid)
            if not self.tree.exists(iid):self.tree.insert(parent,'end',iid=iid)
            elif self.tree.parent(iid)!=parent:self.tree.move(iid,parent,'end')
            self.tree.set_node(iid,e.name,None if kept else self.catalog.counts[e.rel],'lock' if kept else 'folder')
        def prune(parent):
            for child in self.tree.get_children(parent):
                if child not in desired:self.tree.delete(child)
                else:prune(child)
        prune(rootid)
        while self.cwd and '/'+self.cwd not in desired:self.cwd=self.cwd.rpartition('/')[0]
        self.select_tree()

    def select_tree(self):
        item='/'+self.cwd if self.cwd else '@'
        if self.tree.exists(item) and self.tree.selection()!=(item,):
            self.tree.selection_set(item);self.tree.see(item)

    def on_tree(self,_):
        selection=self.tree.selection()
        if not selection or selection[0].startswith('#'):return      # a group heading
        if files.locked(selection[0][1:]):                            # shown, not entered
            if self.cwd:self.go('')
            self.select(selection[0][1:]);return
        if selection[0][1:]!=self.cwd:self.go(selection[0][1:])

    def follow(self,project,role):
        target=self.catalog.role_path(project,role) if role else drive.ROLES+'/'+project
        if target and target in self.catalog.entries:
            self.desired=None;self.go(target)
        else:self.desired=(project,role)

    def go(self,folder):
        if files.locked(folder):return
        self.desired=None;self.cwd=folder;self.selection=''
        self.canvas.delete('all');self.display={};self.drawn=[]
        self.canvas.yview_moveto(0);self.table.yview_moveto(0)
        node='/'+folder if folder else '@'
        if self.tree.exists(node):self.tree.item(node,open=True)
        if self.desk.query.get():self.desk.query.set('')
        self.select_tree();self.render()

    def flip(self):
        self.reverse=not self.reverse;self.order.configure(text='↓' if self.reverse else '↑');self.render()

    def by_column(self,key):
        if self.sort.get()==key:self.flip()
        else:self.sort.set(key);self.render()

    def render(self):
        self.rows=self.catalog.rows(self.cwd,self.kind.get(),self.desk.query.get().strip(),self.sort.get(),self.reverse)
        self.rows.sort(key=lambda e:files.locked(e.rel))      # what the program keeps comes last, whatever the order
        for child in self.pathbar.winfo_children():child.destroy()
        for key,button in self.view_buttons.items():button.configure(style='SelectedMode.TButton' if key==self.view.get() else 'Mode.TButton')
        ttk.Button(self.pathbar,text='↑',width=3,command=lambda:self.go(self.cwd.rpartition('/')[0])).pack(side='left')
        parts=self.cwd.split('/') if self.cwd else []
        # Project and role are the most useful breadcrumb, with the up button retaining every level.
        start=1 if parts and parts[0]==drive.ROLES and len(parts)>1 else 0
        crumbs=[('/'.join(parts[:i+1]),parts[i]) for i in range(start,len(parts))]
        for index,(path,name) in enumerate(crumbs or [('', 'ArtArchive')]):
            if index:
                tk.Label(self.pathbar,text='/',fg=theme.p.muted,bg=theme.p.panel).pack(side='left')
            tk.Button(self.pathbar,text=name,command=lambda p=path:self.go(p),bg=theme.p.panel,
                      fg=theme.p.soft,activebackground=theme.p.selected,activeforeground=theme.p.soft,
                      bd=0,padx=3,pady=5,cursor='hand2').pack(side='left')
        amount=f'{len(self.rows)} 项'
        if self.view.get()=='缩略图' and len(parts)==3 and parts[0]==drive.ROLES and not self.desk.query.get().strip():
            folders=sum(e.folder for e in self.rows)
            total=len(self.catalog.descendant_files(self.cwd,self.kind.get(),self.sort.get(),self.reverse))
            amount=f'{folders} 个文件夹 · {total} 个文件'
        self.caption.set(amount if self.root else amount+' · 离线索引')
        if self.view.get()=='详细列表':
            self.canvas.pack_forget()
            self.table.pack(fill='both',expand=True)
            old=set(self.table.get_children())
            for i,e in enumerate(self.rows):
                kept=files.locked(e.rel)
                values=(e.name,'软件维护 · 已锁定' if kept else e.ext[1:].upper() or e.kind,self.date(e),self.amount(e))
                if e.rel in old:
                    old.remove(e.rel);self.table.item(e.rel,values=values,tags=('locked',) if kept else ());self.table.move(e.rel,'',i)
                else:self.table.insert('',i,iid=e.rel,values=values,tags=('locked',) if kept else ())
            self.table.tag_configure('locked',foreground=theme.p.muted)
            for iid in old:self.table.delete(iid)
            if self.selection and self.table.exists(self.selection):self.table.selection_set(self.selection)
        else:
            self.table.pack_forget()
            self.canvas.pack(fill='both',expand=True)
            if self.canvas.winfo_ismapped():self.paint()
            else:self.schedule_paint()
        self.inspect()

    def amount(self,e):return '由软件管理' if files.locked(e.rel) else f'{self.catalog.counts[e.rel]} 个文件' if e.folder else size_label(e.size)
    def date(self,e):return datetime.fromtimestamp(e.stamp/1e9).strftime('%Y-%m-%d %H:%M')
    def wheel(self,e):self.scroll_view('scroll',-int(e.delta/120)*3,'units')
    def scroll_view(self,*args):
        (self.table if self.view.get()=='详细列表' else self.canvas).yview(*args);self.schedule_paint()

    def schedule_paint(self):
        if self.paint_event is None:self.paint_event=self.frame.after_idle(self.paint)

    def thumbnail(self,e):
        if e.folder or (e.ext not in files.library.RASTER and e.ext not in files.VIDEOS):return None    # a PSD keeps its file icon
        if e.ext in files.VIDEOS and self.app.store.skips(e.size):return None        # lightweight mode: a large video is not fetched for one frame
        key=(e.rel,e.size,e.stamp)
        if key in self.cache:
            self.cache.move_to_end(key);return self.cache[key]
        if key not in self.jobs and len(self.jobs)<4 and self.root:
            self.jobs[key]=WORKERS.submit(files.thumbnail,self.root,e)
        return None

    def glyph(self,c,e,x,y,s):
        draw_symbol(c,e,x,y,s)

    def draw_image(self,c,e,x,y,w,h,refs):
        im=self.thumbnail(e)
        if im:
            tile=im.copy();tile.thumbnail((max(1,int(w)),max(1,int(h))))
            photo=ImageTk.PhotoImage(tile,master=c);refs[e.rel]=photo;c.create_image(x,y,image=photo)
        elif e.ext in files.library.LAYERED:
            draw_source(c,x,y-8,max(24,min(72,w*.5,h*.55)),e.ext[1:].upper()+' · '+size_label(e.size))
        elif files.locked(e.rel):self.locked_glyph(c,x,y,min(128,w,h*128/84),refs,e.rel)
        else:self.glyph(c,e,x,y,min(128,w,h*128/84) if e.folder else 24)

    def locked_glyph(self,c,x,y,size,refs,key):
        """A folder the program keeps: the folder shape in grey, with a padlock on it."""
        from PIL import Image, ImageDraw
        scale=3;width=max(8,round(size));height=round(width*84/128);unit=width/128*scale
        image=Image.new('RGBA',(width*scale,height*scale));draw=ImageDraw.Draw(image)
        grey=theme.p.line;front=theme.p.selected
        box=lambda coords,fill:draw.rounded_rectangle(tuple(round(v*unit) for v in coords),radius=round(7*unit),fill=fill)
        box((0,15,128,84),grey);box((0,0,47,35),grey);box((0,24,128,84),front)
        image=image.resize((width,height),Image.Resampling.LANCZOS)
        edge=max(12,round(height*.42));lock=Image.new('RGBA',(edge,edge),theme.p.muted);lock.putalpha(padlock(edge))
        image.alpha_composite(lock,((width-edge)//2,round(height*.64-edge/2)))
        photo=ImageTk.PhotoImage(image,master=c);refs[key]=photo;c.create_image(x,y,image=photo)

    def paint(self):
        if self.paint_event is not None:self.frame.after_cancel(self.paint_event)
        self.paint_event=None
        if self.view.get()!='缩略图' or not self.frame.winfo_ismapped():return
        c=self.canvas;c.delete('all');self.display={};self.drawn=[];c.symbol_photos=[]
        surface,card,_,_=file_palette();c.configure(bg=surface)
        width=max(1,c.winfo_width());self.cols=max(1,(width-16)//max(90,int(self.desk.scale.get())+10));self.cellwidth=(width-16)/self.cols
        tileheight=round((self.cellwidth-10)*.8)
        self.cellheight=tileheight+33
        folders=[e for e in self.rows if e.folder]
        direct=[e for e in self.rows if not e.folder]
        overview=(self.cwd.startswith(drive.ROLES+'/') and len(self.cwd.split('/'))==3
                  and not self.desk.query.get().strip())
        listing=direct
        if overview and folders:
            # The overview can open nested originals without changing their directory membership.
            listing=self.catalog.descendant_files(self.cwd,self.kind.get(),self.sort.get(),self.reverse)
        sections=[]
        top=10
        groups=[(folders,'',True),(listing,'文件预览' if overview and folders else '',False)]
        if not self.cwd and not self.desk.query.get().strip():
            # The archive itself: her work, then the three folders the program keeps (greyed, locked).
            kept=[e for e in folders if files.locked(e.rel)]
            groups=[([e for e in folders if not files.locked(e.rel)],files.GROUPS[0],True),
                    (kept,files.GROUPS[1]+'　已锁定 · 由软件自行管理',True),(listing,'',False)]
        for group,title,foldered in groups:
            if not group:continue
            if title:
                if top>10:c.create_line(10,top+2,width-10,top+2,fill=theme.p.line)
                c.create_text(12,top+18,anchor='w',text=title,fill=theme.p.muted,font=('Microsoft YaHei UI',9))
                top+=34
            rowheight=145 if foldered else self.cellheight
            sections.append((top,group,rowheight))
            top+=((len(group)+self.cols-1)//self.cols)*rowheight+4
        c.configure(scrollregion=(0,0,width,max(top,c.winfo_height())))
        y=c.canvasy(0)
        self.drawn=[]
        for start,group,rowheight in sections:
            first=max(0,int((y-start)//rowheight)*self.cols)
            end=min(len(group),(int((y+c.winfo_height()-start)//rowheight)+2)*self.cols)
            for i in range(first,end):
                e=group[i];x=8+(i%self.cols+.5)*self.cellwidth;top=start+i//self.cols*rowheight
                left=x-self.cellwidth/2+4;right=x+self.cellwidth/2-4
                self.drawn.append((left,top,right,top+rowheight-4,e.rel))
                if not e.folder:
                    fill=theme.p.preview if e.ext in files.library.PREVIEW or e.ext in files.VIDEOS else card
                    draw_tile(c,left,top+4,right,top+tileheight+4,fill)
                if e.rel==self.selection:
                    c.create_rectangle(left,top+2,right,top+rowheight-4,outline=theme.p.accent,width=2)
                self.draw_image(c,e,x,top+(52 if e.folder else tileheight/2+4),self.cellwidth-10,84 if e.folder else tileheight-8,self.display)
                cap=max(9,int(self.cellwidth/11))
                name=e.name if len(e.name)<=cap else e.name[:cap-2]+'…'
                c.create_text(x,top+(112 if e.folder else tileheight+19),text=name,fill=theme.p.muted if files.locked(e.rel) else theme.p.text,font=('Microsoft YaHei UI',9))
        if not self.rows and not listing:
            c.create_text(width/2,46,text='此处暂无文件',fill=theme.p.muted,font=('Microsoft YaHei UI',10))

    def hit(self,event):
        x,y=event.x,self.canvas.canvasy(event.y)
        return next((rel for left,top,right,bottom,rel in getattr(self,'drawn',())
                     if left<=x<=right and top<=y<=bottom),'')

    def select(self,rel):
        if rel and rel in self.catalog.entries:
            self.selection=rel;self.inspect();self.schedule_paint()

    def inspect(self):
        e=self.catalog.entries.get(self.selection)
        parts=self.cwd.split('/')
        if not e and len(parts)==3 and parts[0]==drive.ROLES and self.desk.mode.get()=='全部文件':
            role=files.library.role_folder(parts[2])[0]
            cover=next(iter(files.library.role_covers([v for v in self.desk.assets if (v.project,v.role)==(parts[1],role)])),None)
            if cover:
                self.role_panel.show(cover);return
        self.role_panel.place_forget()
        self.poster.delete('all');self.poster.symbol_photos=[];self.large={}
        self.action.configure(state='normal' if e and not files.locked(e.rel) else 'disabled')
        self.reveal.configure(state='disabled' if e and files.locked(e.rel) else 'normal')
        if e and files.locked(e.rel):
            self.locked_glyph(self.poster,max(80,self.poster.winfo_width()/2),72,88,self.large,e.rel)
            parts=[e.name,files.LOCKED_NOTE]
        elif e:
            self.draw_image(self.poster,e,max(80,self.poster.winfo_width()/2),72,max(150,self.poster.winfo_width()-8),138,self.large)
            project,role=e.owner
            parts=[e.name,e.kind+(' · '+e.ext[1:].upper() if e.ext else ''),self.amount(e),self.date(e)]
            if project:parts.append(project+' / '+role)
            parts.append(str(self.root/e.rel) if self.root else 'ArtArchive/'+e.rel)
            if (e.rel,e.size,e.stamp) in self.cache and self.cache[e.rel,e.size,e.stamp] is None:
                parts.append('当前设备无法生成此文件的预览')
            self.action.configure(text='进入文件夹' if e.folder else '打开文件')
        else:
            here=self.catalog.entries.get(self.cwd)
            if here:self.glyph(self.poster,here,max(80,self.poster.winfo_width()/2),72,88)
            parts=[here.name if here else 'ArtArchive',f'{self.catalog.counts[self.cwd]} 个文件（含子目录）']
        self.info.configure(state='normal');self.info.delete('1.0','end');self.info.insert('1.0','\n\n'.join(parts));self.info.configure(state='disabled')

    def menu(self,event,rel):
        if not rel:return
        self.select(rel);e=self.catalog.entries[rel]
        if files.locked(rel):return                      # nothing can be done to it from here
        actions=[('进入文件夹' if e.folder else '使用默认程序打开',lambda:self.open(rel))]
        if e.ext in files.VIDEOS:actions.append(('预览视频',lambda:self.open(rel,'play')))
        if e.ext in ('.psd','.psb'):actions.append(('使用 Photoshop 打开',lambda:self.open(rel,'ps')))
        actions.append(('在资源管理器中定位',lambda:self.open(rel,'reveal')))
        theme.popup(event.widget,actions,event.x_root,event.y_root)

    def open(self,rel,action='open'):
        e=self.catalog.entries.get(rel)
        if not e or files.locked(rel):return
        if e.folder and action=='open':self.go(rel);return
        try:
            path=files.resolve(self.mounted(),rel)
            if action=='reveal':files.reveal(path);return
            if e.ext in files.PROGRAMS:
                messagebox.showinfo('程序或脚本','此项仅供索引。可在右键菜单中定位原文件。',parent=self.frame);return
            if action=='ps':
                exe=files.photoshop()
                if exe is None:raise ValueError('未找到已安装的 Photoshop')
                subprocess.Popen([str(exe),str(path)]);return
            if action=='play':
                subprocess.Popen([str(files.media_helper()),'play',str(path)]);return
            if files.requires_consent(path) and not messagebox.askyesno('打开文件',
                    '此格式可能包含宏或其他可执行内容。是否授权使用系统关联程序打开这个文件？\n\n'+e.name,parent=self.frame):return
            os.startfile(path,'open')
        except (OSError,ValueError) as exc:messagebox.showinfo('打开档案',str(exc),parent=self.frame)
