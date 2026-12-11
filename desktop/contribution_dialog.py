"""Importing an earlier session by its ID or title (import_dialog): roles and series-wide words are found for her.

The lists for confirming and linking sessions by hand went with the automatic recognition (the owner, 2026-12-11).
"""
from datetime import datetime
from pathlib import Path
from threading import Thread
import re
import tkinter as tk
from tkinter import ttk
from desktop import contribution_auto,contribution_requests as requests,contribution_sources as sources,contributions,drive,history,library,theme


def shown_title(row):
    """A session without a title in this computer's Codex index is named by its time, not by its file name."""
    title=row.get('title') or row['id']
    found=re.match(r'rollout-(\d{4}-\d{2}-\d{2})T(\d{2})-(\d{2})',title)
    return f'未命名会话（{found[1]} {found[2]}:{found[3]}）' if found else title


def import_report(found):
    """What an import found, in the owner's words: roles, what was said of the whole series, what waits."""
    name=lambda role:library.role_folder(role.split('/')[-1])[0] or role.split('/')[-1]
    lines=['已导入「'+shown_title(dict(id=found['session'],title=found['title']))+'」。']
    if found['roles']:
        lines.append('提到的角色：'+'、'.join(f'{name(role)}（{count}段要求）' for role,count in found['roles'])
                     +'。\n已记下这个会话和它们的关联；不再自动整理成逐条记录，也不再与定稿逐张核对。')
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
    if found['waits']:lines.append('没有归到具体角色：'+'、'.join(found['waits'])+'（有多个目录或属于其他系列）。')
    if found['elsewhere']:lines.append('还没有建档、暂时无处归入：'+'、'.join(label.split('/',1)[1] for label in found['elsewhere'])+'。')
    if found['loose']:lines.append(f"另有{found['loose']}段看不出属于哪个角色的内容原样保留，不需要处理。")
    lines.append('会话原件没有被复制、移动或修改。')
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
                  '导入一次，程序通读你和AI的完整对话：你对整个系列说的话进入风格库，\n'
                  '美术分析、知识和方案分类放进风格库的学习资料。不需要逐个指定角色，也不复制会话。\n'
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
