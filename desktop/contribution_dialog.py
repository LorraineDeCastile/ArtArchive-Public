"""Search, multi-window linking and pending-source registration for human design evidence."""
from pathlib import Path
import tkinter as tk
from tkinter import ttk,filedialog,messagebox
from desktop import contribution_sources as sources,contributions,drive,theme

def session_dialog(desk):
    app=desk.app
    if app.busy:return
    root=drive.locate()
    if not root:
        messagebox.showinfo('指定创作会话','请先挂载原有 pCloud Drive，才能跨设备保存会话关联。',parent=app.root);return
    win=tk.Toplevel(app.root);win.title('指定人工设计贡献会话');win.geometry('840x580');win.transient(app.root)
    role=tk.StringVar()
    options=drive.role_dirs(root)
    selected=desk.bykey.get(desk.current)
    if selected:
        relative=desk.files.catalog.role_path(selected.project,selected.role)
        if relative:role.set('/'.join(relative.split('/')[1:]))
    if desk.mode.get()=='全部文件':
        parts=desk.files.cwd.split('/')
        if len(parts)>=3:role.set('/'.join(parts[1:3]))
    bar=ttk.Frame(win,padding=12);bar.pack(fill='x')
    ttk.Label(bar,text='归入角色').pack(side='left')
    ttk.Combobox(bar,textvariable=role,values=options,state='readonly',width=40).pack(side='left',padx=8)
    ttk.Label(win,text='粘贴多个会话 ID，或按标题、关键词、日期搜索。找不到的会话会保留关联等待来源同步。').pack(anchor='w',padx=12)
    ids=tk.Text(win,height=3,wrap='word',bg=theme.p.field,fg=theme.p.text,insertbackground=theme.p.text,bd=0)
    ids.pack(fill='x',padx=12,pady=8)
    filters=ttk.Frame(win);filters.pack(fill='x',padx=12)
    query=tk.StringVar();start=tk.StringVar();end=tk.StringVar()
    for label,var,width in [('搜索',query,25),('起始日期',start,12),('截止日期',end,12)]:
        ttk.Label(filters,text=label).pack(side='left')
        ttk.Entry(filters,textvariable=var,width=width).pack(side='left',padx=5)
    tree=ttk.Treeview(win,columns=('title','date','status'),show='headings',selectmode='extended')
    for key,title,width in [('title','会话标题 / ID',380),('date','日期',120),('status','原始资料',140)]:
        tree.heading(key,text=title);tree.column(key,width=width)
    tree.pack(fill='both',expand=True,padx=12,pady=8)
    rows=[];status=tk.StringVar(value='正在检查本机与 pCloud 会话索引…')
    ttk.Label(win,textvariable=status).pack(anchor='w',padx=12)
    def fill(*_):
        for iid in tree.get_children():tree.delete(iid)
        for row in sources.search(rows,query.get(),start.get(),end.get())[:400]:
            tree.insert('','end',iid=row['id'],values=(row['title'] or row['id'],row['date'][:10],
                                                      '本机可读取' if row['paths'] else '等待来源设备'))
    def loaded(result):
        if not win.winfo_exists():return
        rows[:]=result
        for linked in contributions.links(root,app.cloud.session['owner']):
            if linked['session'] not in {r['id'] for r in rows}:
                rows.append(dict(id=linked['session'],title=linked.get('title') or linked['session'],date='',paths=[]))
        for r in rows:
            r['keywords']=' '.join(record['instruction'] for doc in app.contributions.docs.values()
                                  for record in doc['records'] if any(o['session']==r['id'] for o in record['origins']))
        fill();status.set(f'{len(rows)} 个可检索会话 · 仅分析你指定的会话')
    app.run('检查会话标题和来源…',lambda:sources.discover(root,app.store.get('contribution-extra-sources-'+contributions.owner_key(app.cloud.session['owner']),[])),loaded)
    for var in (query,start,end):var.trace_add('write',fill)
    def save():
        if role.get() not in options:
            messagebox.showinfo('指定角色','请为这一组会话选择一次角色。',parent=win);return
        selected_ids=set(sources.identifiers(ids.get('1.0','end')))|set(tree.selection())
        if not selected_ids:return
        known={r['id']:r for r in rows}
        for sid in selected_ids:contributions.link(root,app.cloud.session['owner'],sid,role.get(),title=known.get(sid,{}).get('title',''))
        win.destroy();app.contributions.request()
        app.status.set(f'已关联 {len(selected_ids)} 个会话 · 自动检查新增内容，缺失来源保留等待')
    def choose():
        paths=filedialog.askopenfilenames(parent=win,title='选择需要追溯的 Codex 原始会话',
                                         initialdir=str(Path.home()/'.codex/sessions'),filetypes=[('Codex 原始会话','*.jsonl')])
        key='contribution-extra-sources-'+contributions.owner_key(app.cloud.session['owner'])
        app.store.set(key,sorted(set(app.store.get(key,[]))|set(paths)))
        for p in paths:
            found=sources.identifiers(Path(p).name)
            if len(found)!=1:continue
            sid=found[0]
            if sid not in {r['id'] for r in rows}:rows.append(dict(id=sid,title=Path(p).name,date='',paths=[p]))
            ids.insert('end',sid+'\n')
        fill()
    def full_backup():
        chosen=set(sources.identifiers(ids.get('1.0','end')))|set(tree.selection())
        paths=[(r['id'],r['paths'][0]) for r in rows if r['id'] in chosen and r['paths']]
        if not paths:
            messagebox.showinfo('完整备份','请选择本机可读取的会话。',parent=win);return
        total=sum(Path(path).stat().st_size for _,path in paths)
        if not messagebox.askyesno('按需完整备份',f'将完整复制 {len(paths)} 份原始会话到 pCloud，约 {total/1024**2:.1f} MiB。继续吗？',parent=win):return
        def work():
            return [contributions.backup_original(root,app.cloud.session['owner'],Path(path),sid) for sid,path in paths]
        app.run('完整备份所选原始会话…',work,lambda files:status.set(f'{len(files)} 份完整原件已在 Drive 回读，服务器核验待完成'))
    buttons=ttk.Frame(win,padding=12);buttons.pack(fill='x')
    ttk.Button(buttons,text='选择 JSONL…',command=choose).pack(side='left')
    ttk.Button(buttons,text='按需完整备份',command=full_backup).pack(side='left',padx=8)
    ttk.Button(buttons,text='关联并自动整理',command=save).pack(side='right')
    ttk.Label(win,text='图像语义采用判断尚需视觉模块。当前仅自动确认能以同画布像素证明的变化；外部 AI 传输关闭。',
              wraplength=790).pack(anchor='w',padx=12,pady=(0,10))
