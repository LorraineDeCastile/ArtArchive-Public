"""Shared compact sidebar tree with themed line icons and aligned file counts."""
import tkinter as tk
from tkinter import ttk
from pathlib import Path
from PIL import Image,ImageTk
from desktop import theme


class SidebarTree(ttk.Treeview):
    def __init__(self,parent,**options):
        options.update(columns=('count',),show='tree',selectmode='browse',style='Sidebar.Treeview')
        super().__init__(parent,**options)
        self.column('#0',width=184,minwidth=80,stretch=True)
        self.column('count',width=46,minwidth=46,stretch=False,anchor='e')
        # show='tree' hides data columns, so keep headings hidden via an empty heading layout.
        self.configure(show=('tree','headings'),height=1)
        self.heading('#0',text='');self.heading('count',text='')
        self.kinds={};self.images={};self.tip=None;self.tip_job=None;self.icon_job=None
        self.bind('<<TreeviewOpen>>',self.schedule_icons,add='+')
        self.bind('<<TreeviewClose>>',self.schedule_icons,add='+')
        self.bind('<<TreeviewSelect>>',self.schedule_icons,add='+')
        self.bind('<Motion>',self.hover,add='+')
        self.bind('<Leave>',self.hide_tip,add='+')
        self.bind('<Destroy>',self.hide_tip,add='+')
        self.retheme()

    def retheme(self):
        style=ttk.Style(self)
        style.configure('Sidebar.Treeview',font=('Microsoft YaHei UI',10),rowheight=34,
                        fieldbackground=theme.p.panel,background=theme.p.panel,foreground=theme.p.text,
                        borderwidth=0,indent=20)
        style.layout('Sidebar.Treeview.Heading',[])
        style.map('Sidebar.Treeview',background=[('selected',theme.p.selected)],
                  foreground=[('selected',theme.p.soft)])
        self.tag_configure('counts',foreground=theme.p.muted)
        self.images={}
        for kind in ('folder','open','gallery','clock','question','cloud','briefcase'):
            for selected in (False,True):
                self.images[kind,selected]=self.icon(kind,theme.p.accent if selected else theme.p.muted)
        self.refresh_icons()

    def icon(self,kind,color):
        names={'folder':'folder','open':'folder-open','gallery':'images','clock':'clock-3',
               'question':'circle-help','cloud':'cloud','briefcase':'briefcase-business'}
        source=Path(__file__).with_name('sidebar_icons')/'png'/(names[kind]+'.png')
        with Image.open(source) as mask:
            alpha=mask.getchannel('A').resize((22,22),Image.Resampling.LANCZOS)
        icon=Image.new('RGBA',(22,22),color);icon.putalpha(alpha)
        # Give the original icon its own breathing room before the label.
        image=Image.new('RGBA',(30,24));image.paste(icon,(1,1))
        return ImageTk.PhotoImage(image,master=self)

    def set_node(self,iid,title,count,kind='folder'):
        self.kinds[iid]=kind
        super().item(iid,text=title,values=('' if count is None else f'{count:,}',))
        self.schedule_icons()

    def schedule_icons(self,*_):
        if self.icon_job is None:self.icon_job=self.after_idle(self.refresh_icons)

    def refresh_icons(self):
        self.icon_job=None
        if not self.winfo_exists():return
        selected=set(self.selection())
        for iid,kind in list(self.kinds.items()):
            if not self.exists(iid):
                del self.kinds[iid];continue
            shown='open' if kind=='folder' and self.item(iid,'open') else kind
            super().item(iid,image=self.images[shown,iid in selected])

    def hide_tip(self,*_):
        if self.tip_job is not None:self.after_cancel(self.tip_job);self.tip_job=None
        if self.tip is not None:self.tip.destroy();self.tip=None
        self.hovered=None

    def hover(self,event):
        iid=self.identify_row(event.y)
        if iid==getattr(self,'hovered',None):return
        self.hide_tip();self.hovered=iid
        if not iid:return
        def show():
            self.tip_job=None
            if not self.exists(iid) or not self.winfo_ismapped():return
            self.tip=tk.Toplevel(self);self.tip.overrideredirect(True)
            self.tip.geometry(f'+{self.winfo_rootx()+8}+{self.winfo_rooty()+event.y+24}')
            text=self.item(iid,'text')+'   '+str(self.item(iid,'values')[0])
            tk.Label(self.tip,text=text,bg=theme.p.field,fg=theme.p.text,padx=8,pady=5,
                     font=('Microsoft YaHei UI',9),relief='solid',bd=1).pack()
        self.tip_job=self.after(650,show)
