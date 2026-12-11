"""The owner's part in linking sessions to roles.

Everyday: confirm_dialog, a short list of art sessions whose role the background check could not tell.
Importing an earlier session by its ID or title: import_dialog; roles and series-wide words are found for her.
Advanced settings only: session_dialog, the full list for linking by hand.
"""
from datetime import datetime
from io import BytesIO
from pathlib import Path
from threading import Thread
import re
import tkinter as tk
from tkinter import ttk,filedialog,messagebox
from PIL import Image,ImageTk
from desktop import contribution_auto,contribution_requests as requests,contribution_sources as sources,contributions,drive,history,library,theme

HERE='这里只列出这台电脑上的 Codex 会话和已经关联过的会话；在其他电脑上产生的会话，由那台电脑自己关联和整理。'


def shown_title(row):
    """A session without a title in this computer's Codex index is named by its time, not by its file name."""
    title=row.get('title') or row['id']
    found=re.match(r'rollout-(\d{4}-\d{2}-\d{2})T(\d{2})-(\d{2})',title)
    return f'未命名会话（{found[1]} {found[2]}:{found[3]}）' if found else title


def shown_state(row,marks,note):
    """What the owner can do with a session here. marks: [(role, automatic)] of its links; note: roles it names."""
    where='' if row['paths'] else ' · 原件在其他电脑'
    if marks:
        named=[(role,auto) for role,auto in marks if role] or marks      # a link without a role gives way to one with
        if not named[0][0]:return '已关联 · 还没有指定角色'+where
        return ('已自动关联 · ' if all(auto for _,auto in named) else '已关联 · ')+'、'.join(role.split('/')[-1] for role,_ in named)+where
    if note:return '待确认 · 提到 '+'、'.join(note)
    return '未关联 · 本机可读取' if row['paths'] else '未关联 · 原件在其他电脑'


def card_text(card):
    """(heading, date and request) of one waiting session: the roles it names and what she asked, never its ID."""
    heading='提到 '+'、'.join(card['people'])
    said=card['summary'] or '（没有读到文字要求）'
    return heading,(card['date']+'　' if card['date'] else '')+(said if len(said)<=70 else said[:69]+'…')


def confirm_dialog(desk):
    """Art sessions whose role could not be told, one card each: a picture from the session, the roles it
    names, what she asked. One click files it under a role or says it is not to be filed."""
    app=desk.app
    if app.busy:return
    root=drive.locate()
    if not root:
        messagebox.showinfo('待确认的创作会话','请先挂载原有 pCloud Drive。',parent=app.root);return
    owner=app.cloud.session['owner']
    win=tk.Toplevel(app.root);win.title('待确认的创作会话');win.geometry('780x620');win.transient(app.root);win.configure(bg=theme.p.bg)
    note=tk.Label(win,bg=theme.p.bg,fg=theme.p.muted,anchor='w',justify='left',wraplength=740,padx=14,pady=10,
                  text='正在读取…');note.pack(fill='x')
    canvas=tk.Canvas(win,bg=theme.p.bg,highlightthickness=0);bar=ttk.Scrollbar(win,command=canvas.yview)
    canvas.configure(yscrollcommand=bar.set);bar.pack(side='right',fill='y');canvas.pack(fill='both',expand=True)
    body=tk.Frame(canvas,bg=theme.p.bg);inner=canvas.create_window(0,0,anchor='nw',window=body)
    body.bind('<Configure>',lambda _:canvas.configure(scrollregion=canvas.bbox('all')))
    canvas.bind('<Configure>',lambda e:canvas.itemconfigure(inner,width=e.width))
    win.bind('<MouseWheel>',lambda e:canvas.yview_scroll(-int(e.delta/120)*2,'units'))
    left=[0];win.photos=[]
    def count():
        if left[0]:
            note.configure(text=f'{left[0]} 个美术会话无法判断属于哪个角色，请点一下归入的角色。其余会话已在后台自动关联和整理，不需要处理。')
        else:
            note.configure(text='没有需要你确认的会话。\n这台电脑上新的美术会话会在后台自动关联到角色并整理；与美术无关的会话不会出现在这里。')
        if hasattr(desk,'show_pending'):desk.show_pending(left[0])
    def done(frame,card,role=None):
        if role:contributions.link(root,owner,card['session'],role,title=card['title'])
        contribution_auto.settle(app.store,owner,card['session'],ignored=not role)
        frame.destroy();left[0]-=1;count()
        if role:
            app.contributions.request()
            app.status.set('已归入 '+role.split('/')[-1]+' · 正在后台整理')
    def load():
        rows=sources.discover(root,app.store.get('contribution-extra-sources-'+contributions.owner_key(owner),[]))
        cards=contribution_auto.waiting(app.store,owner,root,history.Catalog(app.snapshot),rows)
        for card in cards:
            card['image']=None
            try:
                with Image.open(BytesIO(sources.read_picture(card['picture']))) as im:
                    im.thumbnail((132,132));card['image']=im.convert('RGB')
            except Exception:pass              # the picture is gone or unreadable: the card still says what was asked
        return cards
    def show(cards):
        if not win.winfo_exists():return
        left[0]=len(cards);count()
        for card in cards:
            frame=tk.Frame(body,bg=theme.p.panel,padx=10,pady=10);frame.pack(fill='x',padx=14,pady=5)
            picture=tk.Label(frame,bg=theme.p.preview,fg=theme.p.muted,width=132,height=132,text='图片不在这台电脑')
            if card['image'] is not None:
                photo=ImageTk.PhotoImage(card['image'],master=win);win.photos.append(photo)
                picture.configure(image=photo,text='')
            else:picture.configure(width=16,height=7)
            picture.pack(side='left',padx=(0,12))
            heading,said=card_text(card)
            tk.Label(frame,text=heading,bg=theme.p.panel,fg=theme.p.text,anchor='w',font=('Microsoft YaHei UI',12,'bold')).pack(fill='x')
            tk.Label(frame,text=said,bg=theme.p.panel,fg=theme.p.muted,anchor='w',justify='left',wraplength=560).pack(fill='x',pady=(4,8))
            row=tk.Frame(frame,bg=theme.p.panel);row.pack(fill='x')
            for role in card['roles'][:5]:
                ttk.Button(row,text='归入 '+role.split('/')[-1],command=lambda f=frame,c=card,r=role:done(f,c,r)).pack(side='left',padx=(0,6))
            ttk.Button(row,text='不用归档',command=lambda f=frame,c=card:done(f,c)).pack(side='right')
    app.run('读取待确认的会话…',load,show)


def import_report(found):
    """What an import found, in the owner's words: roles, what was said of the whole series, what waits."""
    name=lambda role:library.role_folder(role.split('/')[-1])[0] or role.split('/')[-1]
    lines=['已导入「'+shown_title(dict(id=found['session'],title=found['title']))+'」。']
    if found['roles']:
        lines.append('角色专属：'+'、'.join(f'{name(role)}（{count}段要求）' for role,count in found['roles'])
                     +'。\n已归入各自的创作记录，正在后台整理并与定稿核对。')
    else:lines.append('没有读到针对某个已建档角色的创作要求。')
    if found['general']:
        lines.append(f"系列通用：{found['general']}条，已进入「{found['series']}」风格库。\n它们是你对整个系列说的话，作为你确认过的经验；可以在风格库里逐条撤回。")
    else:lines.append('没有读到针对整个系列的要求。')
    talk=found.get('dialogue') or {}
    if sum(talk.values()):
        lines.append('风格库学习资料（通读了你和AI的完整对话）：\n'
                     f"你认可过的分析与方案{talk['confirmed']}条、专业知识与方法{talk['knowledge']}条、"
                     f"未验证的建议{talk['unverified']}条、你否定过的方案{talk['rejected']}条。\n"
                     'AI的内容不算你的审美偏好，按你当时的回答分类。\n在「风格库→对话学习资料」里可以看，分错了可以改。')
    if found['waits']:lines.append('需要你点一下：'+'、'.join(found['waits'])+'有多个目录或属于其他系列，已放进「待确认会话」。')
    if found['elsewhere']:lines.append('还没有建档、暂时无处归入：'+'、'.join(label.split('/',1)[1] for label in found['elsewhere'])+'。')
    if found['loose']:lines.append(f"另有{found['loose']}段看不出属于哪个角色的内容原样保留，不需要处理。")
    lines.append('创作记录只记你自己的发言、手绘修改、判断和决定；\nAI的回复和生成图只作上下文和前后对比的凭据。会话原件没有被复制、移动或修改。')
    return '\n\n'.join(lines)


def request_report(items):
    """The imports she left for the computer holding the original, as she reads them: the newest in full, the
    ones before it in a line each. Returns (text, the request whose close titles she is asked to choose from)."""
    if not items:return '',None
    name=lambda item:'「'+item['words'][:60]+'」'
    def when(value):
        try:return datetime.fromisoformat(value).astimezone().strftime('%m-%d %H:%M')
        except (TypeError,ValueError):return ''
    first,answer=items[0],items[0].get('answer') or {}
    if first['state']=='done':
        try:found=import_report(answer['report'])
        except (KeyError,TypeError,ValueError):found='已导入'+name(first)+'。'      # written by another version of the program
        text=f"{answer.get('device','')}已在后台完成导入（{when(answer.get('time'))}），不需要再操作：\n\n"+found
    elif first['state']=='choose':
        text=name(first)+f"：{answer.get('device','')}上没有标题里带这些字的会话，\n只找到下面这些相近的。请点要导入的那一个，其余照旧自动完成："
    elif first['state']=='unsent':
        text=name(first)+'已保存在这台电脑上。\npCloud Drive 恢复后自动发出，不需要再操作。'
    else:
        text=name(first)+'已交给存有原件的电脑。\n那台电脑打开 ArtArchive 时会在后台自动导入、整理并同步，不需要再操作；完成后顶栏会提示。'
        if first.get('looked'):
            text+='\n\n已经查过、没有这个会话原件的电脑：'+'、'.join(first['looked'])+'。\n其他电脑打开 ArtArchive 后会接着查。如果标题记得不准，可以换成会话 ID 再输入一次。'
        for failed in [a for a in first.get('answers',[]) if a.get('outcome')=='failed'][:1]:
            text+=f"\n{failed.get('device','')}读取时遇到问题：{str(failed.get('reason',''))[:80]}。它下次启动时会再试。"
    label=dict(done='已导入',choose='等你选一个',unsent='等 Drive 恢复',waiting='等待存有原件的电脑')
    older=['· '+name(item)+' — '+label[item['state']] for item in items[1:5]]
    if older:text+='\n\n更早交出去的：\n'+'\n'.join(older)
    return text,first if first['state']=='choose' else None


def import_dialog(desk):
    """Take in an earlier session by its ID or a piece of its title. One field and one button: the roles made in
    it and what she said about the series as a whole are found for her. A session whose original is on another
    computer is left for that computer, which imports it in the background."""
    app=desk.app
    if app.busy:return
    root=drive.locate()
    owner=app.cloud.session['owner']
    win=tk.Toplevel(app.root);win.title('导入历史创作会话');win.geometry('760x640');win.transient(app.root);win.configure(bg=theme.p.bg)
    tk.Label(win,bg=theme.p.bg,fg=theme.p.text,anchor='w',justify='left',wraplength=720,padx=14,pady=10,
             text='粘贴 Codex 会话 ID，或输入会话标题的一部分（例如：分析图片美术优缺点）。\n'
                  '导入一次，程序自动做两件事：把你自己的要求、判断和决定归入各角色的创作记录；\n'
                  '再通读你和AI的完整对话，把美术分析、知识和方案分类放进风格库。不需要逐个指定角色。\n'
                  '在哪台电脑输入都可以：原件不在这台电脑上时，要求会自动交给存有原件的那台电脑，\n'
                  '它打开 ArtArchive 时在后台导入、整理并同步，结果各台电脑都能看到。').pack(fill='x')
    bar=tk.Frame(win,bg=theme.p.bg,padx=14);bar.pack(fill='x')
    words=tk.StringVar()
    entry=tk.Entry(bar,textvariable=words,bg=theme.p.field,fg=theme.p.text,insertbackground=theme.p.text,bd=0,font=('Microsoft YaHei UI',11))
    entry.pack(side='left',fill='x',expand=True,ipady=6);entry.focus_set()
    go=ttk.Button(bar,text='导入');go.pack(side='left',padx=(8,0))
    picks=tk.Frame(win,bg=theme.p.bg,padx=14);picks.pack(fill='x',pady=(8,0))
    result=tk.Label(win,bg=theme.p.bg,fg=theme.p.text,anchor='nw',justify='left',wraplength=720,padx=14,pady=12,text='')
    result.pack(fill='both',expand=True)
    here=lambda row:bool(root) and any(root not in Path(p).parents for p in row.get('paths',[]))
    def clear():
        for child in picks.winfo_children():child.destroy()
    def offer(rows,choose,other=None):
        for row in rows[:8]:
            ttk.Button(picks,text=shown_title(row)[:46]+'　'+str(row.get('date',''))[:10],command=lambda r=row:choose(r)).pack(anchor='w',pady=2)
        if other:ttk.Button(picks,text='都不是 · 交给其他电脑查找',command=other).pack(anchor='w',pady=(6,2))
    def take(row):
        clear();result.configure(text='正在读取「'+shown_title(row)+'」…')
        def done(found):
            if not win.winfo_exists():return
            result.configure(text=import_report(found))
            app.contributions.request();app.status.set('历史会话已导入 · 正在后台整理')
        def failed(error):
            if win.winfo_exists():result.configure(text='没有导入：'+str(error))
        def work():
            try:return contribution_auto.adopt(root,owner,row,history.Catalog(app.snapshot),app.store)
            except (OSError,ValueError) as error:return error
        app.run('导入历史创作会话…',work,lambda found:failed(found) if isinstance(found,Exception) else done(found))
    def hand(text,instead=''):
        """The original is not here: the computer that holds it imports it, now or when it is next open."""
        clear()
        try:item,sent=requests.send(root,app.store,owner,text,instead)
        except ValueError as error:
            result.configure(text=str(error));return
        result.configure(text=request_report([item])[0])
        app.status.set('已交给存有原件的电脑 · 后台自动导入' if sent else '要求已保存在这台电脑 · Drive 恢复后自动发出')
        if sent:app.contributions.request()
    def chosen(found):
        if not win.winfo_exists():return
        rows,sure=found;text=words.get()
        clear()
        if not rows:hand(text)
        elif sure and len(rows)==1:take(rows[0]) if here(rows[0]) else hand(rows[0]['id'])
        else:
            result.configure(text=f'找到 {len(rows)} 个'+('' if sure else '标题相近的')+'会话，请点要导入的那一个：')
            offer(rows,lambda row:take(row) if here(row) else hand(row['id']),lambda:hand(text))
    def search(*_):
        if not words.get().strip() or app.busy:return
        text=words.get()
        if not root:hand(text);return                # without the Drive nothing can be filed now: the request waits here
        app.run('查找会话…',lambda:contribution_auto.match(
            sources.discover(root,app.store.get('contribution-extra-sources-'+contributions.owner_key(owner),[])),text),chosen)
    def asked(items):
        """What she left for other computers earlier, and what came of it. Looking at it is all she has to do."""
        if not win.winfo_exists() or not items:return
        text,choose=request_report(items)
        result.configure(text=text)
        if choose:offer(choose['answer']['candidates'],lambda row:hand(row['id'],choose['id']))
        seen=sorted({*app.store.get(requests.seen_key(owner),[]),*(item['id'] for item in items if item['state'] in ('done','choose'))})[-200:]
        app.store.set(requests.seen_key(owner),seen)
        app.contributions.news=[]
        if hasattr(desk,'show_news'):desk.show_news([])
    def earlier():
        try:return [*requests.unsent(app.store,owner),*(requests.listing(root,owner) if root else [])]
        except (OSError,ValueError):return requests.unsent(app.store,owner)
    go.configure(command=search);entry.bind('<Return>',search)
    win.words=words;win.search=search
    # Read beside whatever she does first: a slow Drive must not keep her from typing and pressing 导入.
    box=[]
    Thread(target=lambda:box.append(earlier()),daemon=True).start()
    def arrived():
        if not win.winfo_exists():return
        if not box:win.after(200,arrived)
        elif not result.cget('text'):asked(box[0])
    win.after(200,arrived)
    return win


def session_dialog(desk):
    app=desk.app
    if app.busy:return
    root=drive.locate()
    if not root:
        messagebox.showinfo('指定创作会话','请先挂载原有 pCloud Drive，才能跨设备保存会话关联。',parent=app.root);return
    win=tk.Toplevel(app.root);win.title('手动关联 Codex 会话（进阶）');win.geometry('900x660');win.transient(app.root)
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
    loose=contribution_auto.unplaced(app.store,app.cloud.session['owner'])
    ttk.Label(win,text='平时不需要打开这里：美术会话在后台自动关联，无法判断角色的会出现在「待确认会话」里。'
                       +(f'另有 {loose} 段看不出属于哪个角色的创作内容已原样保留，暂不归档，也不需要处理。' if loose else '')+HERE
                       +'「还没有指定角色」的会话：选中它，在上方选择角色，再点「关联并自动整理」。',wraplength=860).pack(anchor='w',padx=12)
    ttk.Label(win,text='也可以在下面粘贴会话 ID（可留空）：').pack(anchor='w',padx=12,pady=(8,0))
    ids=tk.Text(win,height=3,wrap='word',bg=theme.p.field,fg=theme.p.text,insertbackground=theme.p.text,bd=0)
    ids.pack(fill='x',padx=12,pady=(2,8))
    filters=ttk.Frame(win);filters.pack(fill='x',padx=12)
    query=tk.StringVar();start=tk.StringVar();end=tk.StringVar()
    for label,var,width in [('搜索',query,25),('起始日期',start,12),('截止日期',end,12)]:
        ttk.Label(filters,text=label).pack(side='left')
        ttk.Entry(filters,textvariable=var,width=width).pack(side='left',padx=5)
    tree=ttk.Treeview(win,columns=('title','date','status'),show='headings',selectmode='extended')
    for key,title,width in [('title','会话标题 / ID',380),('date','日期',110),('status','状态',290)]:
        tree.heading(key,text=title);tree.column(key,width=width)
    rows=[];status=tk.StringVar(value='正在检查本机与 pCloud 会话索引…')
    def fill(*_):
        for iid in tree.get_children():tree.delete(iid)
        for row in sources.search(rows,query.get(),start.get(),end.get())[:400]:
            tree.insert('','end',iid=row['id'],values=(shown_title(row),row['date'][:10] or '—',state(row)))
    joined={};notes={}
    def state(row):return shown_state(row,joined.get(row['id'],[]),notes.get(row['id']))
    def loaded(result):
        if not win.winfo_exists():return
        rows[:]=result
        joined.clear();notes.clear();notes.update(contribution_auto.pending(app.store,app.cloud.session['owner']))
        for linked in contributions.links(root,app.cloud.session['owner']):
            joined.setdefault(linked['session'],[]).append((linked.get('role',''),bool(linked.get('auto'))))
            if linked['session'] not in {r['id'] for r in rows}:
                rows.append(dict(id=linked['session'],title=linked.get('title') or linked['session'],date='',paths=[]))
        rows.sort(key=lambda r:(r['id'] not in notes,))      # sessions waiting for a role come first
        for r in rows:
            r['keywords']=' '.join(record['instruction'] for doc in app.contributions.docs.values()
                                  for record in doc['records'] if any(o['session']==r['id'] for o in record['origins']))
        fill();status.set(f'{len(rows)} 个可检索会话 · 已关联 {len(joined)} 个'+(f' · {len(notes)} 个待确认角色' if notes else ''))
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
    def undo():
        owner=app.cloud.session['owner'];count=0
        for sid in tree.selection():
            for role,auto in joined.get(sid,[]):
                if auto:contributions.dismiss(root,owner,sid,role);count+=1
        if not count:
            messagebox.showinfo('取消自动关联','请选择状态为「已自动关联」的会话。',parent=win);return
        app.contributions.request()
        app.run('更新会话关联…',lambda:sources.discover(root,app.store.get('contribution-extra-sources-'+contributions.owner_key(owner),[])),loaded)
    automatic=tk.BooleanVar(value=app.store.pref().get('auto_link')!='off')
    def switch():
        app.store.set_pref('auto_link','on' if automatic.get() else 'off');app.contributions.request()
    buttons=ttk.Frame(win,padding=12)
    ttk.Button(buttons,text='选择 JSONL…',command=choose).pack(side='left')
    ttk.Button(buttons,text='按需完整备份',command=full_backup).pack(side='left',padx=8)
    ttk.Button(buttons,text='取消自动关联',command=undo).pack(side='left')
    ttk.Checkbutton(buttons,text='这台电脑自动关联新会话',variable=automatic,command=switch).pack(side='left',padx=12)
    ttk.Button(buttons,text='关联并自动整理',command=save).pack(side='right')
    # The footer is placed first so the list, not the buttons, gives way on a small screen.
    ttk.Label(win,text='图像语义采用判断尚需视觉模块。当前仅自动确认能以同画布像素证明的变化；外部 AI 传输关闭。',
              wraplength=850).pack(side='bottom',anchor='w',padx=12,pady=(0,10))
    buttons.pack(side='bottom',fill='x')
    ttk.Label(win,textvariable=status).pack(side='bottom',anchor='w',padx=12)
    tree.pack(fill='both',expand=True,padx=12,pady=8)
    def picked(_):
        chosen=tree.selection()
        if len(chosen)==1 and len(notes.get(chosen[0],[]))==1 and role.get() not in options:
            match=[o for o in options if library.role_folder(o.split('/')[1])[0]==notes[chosen[0]][0]]
            if len(match)==1:role.set(match[0])      # one candidate: the role is filled in, she only confirms
    tree.bind('<<TreeviewSelect>>',picked)
