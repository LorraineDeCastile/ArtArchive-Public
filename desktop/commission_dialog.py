"""Review the role and intended destination of each original before importing."""
import tkinter as tk
from collections import Counter
from tkinter import messagebox, simpledialog, ttk
from desktop import commission


def open_import(app):
    if app.busy:
        return
    if not app.cloud.session:
        messagebox.showinfo('委托归档','请先登录 ArtArchive。',parent=app.root)
        return
    link = simpledialog.askstring('单角色委托','粘贴委托项目的 Google Drive 文件夹链接',parent=app.root)
    if link:
        app.run('正在扫描委托文件…',lambda: commission.preview(app.cloud,link),
                lambda result: review(app,link,*result))


def review(app, link, profile, rows):
    win = tk.Toplevel(app.root)
    win.title('单角色委托 · 核对归档位置')
    win.transient(app.root)
    form = ttk.Frame(win,padding=12)
    form.pack(fill='both',expand=True)
    role = profile.get('role', ('','001',''))
    entries = []
    for i,(label,value) in enumerate(zip(('项目','三位编号','角色姓名'),role)):
        ttk.Label(form,text=label).grid(row=i,column=0,sticky='w')
        field = ttk.Entry(form)
        field.insert(0,value)
        if 'role' in profile:
            field.configure(state='readonly')
        field.grid(row=i,column=1,sticky='ew')
        entries.append(field)
    view = ttk.Treeview(form,columns=('file','bucket'),show='headings',height=12,selectmode='extended')
    view.heading('file',text='云端文件')
    view.heading('bucket',text='归档位置')
    view.column('file',width=330)
    view.column('bucket',width=160)
    view.grid(row=3,column=0,columnspan=2,sticky='nsew',pady=8)
    scroll = ttk.Scrollbar(form,orient='vertical',command=view.yview)
    scroll.grid(row=3,column=2,sticky='ns')
    view.configure(yscrollcommand=scroll.set)
    for i,r in enumerate(rows):
        view.insert('','end',iid=str(i),values=(r['file'],r['bucket']))
    choice = ttk.Combobox(form,values=(*commission.BUCKETS,commission.PENDING,commission.IGNORE),state='readonly')
    ttk.Label(form,text='更改选中文件的归档位置').grid(row=4,column=0)
    choice.grid(row=4,column=1,sticky='ew')
    def apply_choice(_):
        for i in view.selection():
            rows[int(i)]['bucket'] = choice.get()
            view.set(i,'bucket',choice.get())
    choice.bind('<<ComboboxSelected>>',apply_choice)
    def complete(results):
        counts = Counter(r['status'] for r in results)
        report=app.store.root/'commissions'/commission.profile_key(app.cloud,link)/'result.json'
        messagebox.showinfo('委托归档','　'.join(f'{k} {v}' for k,v in counts.items())+'\n'+str(report),parent=app.root)
        app.refresh()
    def submit():
        identity = [field.get().strip() for field in entries]
        try:
            commission.directory(commission.mounted(),*identity)
        except ValueError as exc:
            messagebox.showerror('委托归档',str(exc),parent=win)
            return
        win.destroy()
        app.run('正在校验原件和归档索引…',lambda: commission.archive(app.cloud,link,*identity,rows),complete)
    ttk.Button(form,text='按表中位置归档',command=submit).grid(row=5,column=1,sticky='e',pady=8)
    form.columnconfigure(1,weight=1)
    form.rowconfigure(3,weight=1)
