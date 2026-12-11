"""对话学习资料: what the AI said about the art in the imported sessions, under the four headings of style.material."""
import tkinter as tk
from tkinter import ttk

from desktop import theme
from desktop.style import brief, material

FONT = 'Microsoft YaHei UI'
ABOUT = {
    'confirmed': 'AI 提出、你在对话里明确认可的分析和方案。可以作为依据，你的回答就是凭据。',
    'knowledge': 'AI 讲的专业知识、方法和问题诊断，你没有表态。用来提高智能体的专业判断，不算你的审美偏好。',
    'unverified': 'AI 提出、你没有回应的建议。只是线索，不是规范，创作时不会当作你的要求。',
    'rejected': '你拒绝过的方案。智能体不会再提出同样的做法。',
}


def summary(item, width=58):
    line = ' '.join(item['text'].split())
    return line if len(line) <= width else line[:width - 1] + '…'


class MaterialPanel(tk.Toplevel):
    """Read-only by default: the sorting is done for her. She may move an item that was sorted wrongly."""
    def __init__(self, desk):
        top = desk.frame.winfo_toplevel()
        super().__init__(top)
        self.desk, self.state, self.doc = desk, 'confirmed', None
        self.title('ArtArchive · 对话学习资料')
        self.geometry(f'1000x{min(760, self.winfo_screenheight() - 90)}')
        self.transient(top)
        self.configure(bg=theme.p.bg)
        self.bind('<Escape>', lambda _: self.destroy())
        head = tk.Frame(self, bg=theme.p.bg, padx=18, pady=12)
        head.pack(fill='x')
        tk.Label(head, bg=theme.p.bg, fg=theme.p.muted, anchor='w', justify='left', wraplength=950, font=(FONT, 10),
                 text='从你导入的历史会话里读到的、AI关于美术的内容，按你当时的回答分成四类。\n'
                      '它们是学习资料，和「创作记录」无关：创作记录只记你自己的发言、手绘修改和决定。').pack(fill='x')
        self.tabs = tk.Frame(self, bg=theme.p.bg, padx=18)
        self.tabs.pack(fill='x')
        self.about = tk.Label(self, bg=theme.p.bg, fg=theme.p.text, anchor='w', justify='left', wraplength=950, padx=18, pady=8, font=(FONT, 10))
        self.about.pack(fill='x')
        self.tree = ttk.Treeview(self, columns=('text', 'role', 'reply'), show='headings', height=9)
        for key, title, width in (('text', 'AI 说的（摘要）', 520), ('role', '角色', 90), ('reply', '你的回答', 330)):
            self.tree.heading(key, text=title)
            self.tree.column(key, width=width, stretch=key != 'role')
        self.tree.pack(fill='x', padx=18)
        self.tree.bind('<<TreeviewSelect>>', lambda _: self.show())
        self.moves = tk.Frame(self, bg=theme.p.bg, padx=18, pady=8)
        self.moves.pack(fill='x')
        self.full = tk.Text(self, wrap='word', bg=theme.p.field, fg=theme.p.text, bd=0, padx=12, pady=10, font=(FONT, 10), height=12)
        self.full.pack(fill='both', expand=True, padx=18, pady=(0, 16))
        self.load()

    def load(self, message=''):
        archive, series = self.desk.archive, self.desk.series.get()
        owner = (self.desk.app.cloud.session or {}).get('owner')
        def read():
            if not archive:
                return None
            return material.refresh(archive, owner, series) if owner else material.saved(archive, series)
        def done(doc):
            if not self.winfo_exists():
                return
            self.doc = doc or dict(items=[], counts={})
            self.fill()
            if message:
                self.desk.app.status.set(message)
        self.desk.work(read, done, '正在读取对话学习资料…')

    def fill(self):
        for child in (*self.tabs.winfo_children(), *self.moves.winfo_children()):
            child.destroy()
        counts = self.doc.get('counts', {})
        for state, title in material.STATES:
            chosen = state == self.state
            tk.Button(self.tabs, text=f'{title}  {counts.get(state, 0)}', relief='flat', bd=0, padx=12, pady=6, font=(FONT, 10, 'bold' if chosen else 'normal'),
                      bg=theme.p.selected if chosen else theme.p.panel, fg=theme.p.text, activebackground=theme.p.selected,
                      command=lambda s=state: self.choose(s)).pack(side='left', padx=(0, 6))
        self.about.configure(text=ABOUT[self.state])
        self.tree.delete(*self.tree.get_children())
        self.items = {item['id']: item for item in self.doc.get('items', []) if item['state'] == self.state}
        for key, item in self.items.items():
            self.tree.insert('', 'end', iid=key, values=(summary(item), item['role'] or '系列通用', summary(dict(text=item['reply'] or '（没有回应）'), 36)))
        self.full.configure(state='normal')
        self.full.delete('1.0', 'end')
        if not self.doc.get('items'):
            self.full.insert('end', '还没有学习资料。\n\n在作品页顶栏点「资料库 ▾ → 导入历史创作会话…」，导入一次之后，这里会自动出现。')
        self.full.configure(state='disabled')
        tk.Label(self.moves, text='分错了可以改（选中一条）：', bg=theme.p.bg, fg=theme.p.muted, font=(FONT, 9)).pack(side='left')
        for state, title in material.STATES:
            if state != self.state:
                ttk.Button(self.moves, text='移到「' + title + '」', command=lambda s=state: self.move(s)).pack(side='left', padx=3)

    def choose(self, state):
        self.state = state
        self.fill()

    def show(self):
        picked = self.tree.selection()
        item = self.items.get(picked[0]) if picked else None
        self.full.configure(state='normal')
        self.full.delete('1.0', 'end')
        if item:
            self.full.insert('end', f"{item['time'][:10]} · {item['role'] or '系列通用'} · 来自「{item['title'] or item['session'][:8]}」"
                                    + (' · 你改过分类' if item['by_owner'] else '') + '\n\n')
            self.full.insert('end', 'AI 说的：\n' + item['text'] + '\n\n你的回答：\n' + (item['reply'] or '（没有回应）'))
        self.full.configure(state='disabled')

    def move(self, state):
        picked = self.tree.selection()
        if not picked:
            return
        archive, series = self.desk.archive, self.desk.series.get()
        owner = (self.desk.app.cloud.session or {}).get('owner')
        def work():
            material.decide(archive, series, picked[0], state)
            if owner:
                material.refresh(archive, owner, series)        # the brief is written from the saved material
            brief.sync(archive, series)
            return True
        self.desk.work(work, lambda _: self.load('已改到「' + dict(material.STATES)[state] + '」'), '正在保存…')
