"""Art bible pages of the style library: the series overview and one page per chapter.

The overview leads with representative works and the core rules; a chapter page shows each rule with its
guidance, before/after comparisons and the owner's own words behind it. Pictures are small cached
thumbnails loaded one by one after the page is drawn. All logic lives in desktop.style.bible.
"""
from queue import Queue
from threading import Thread
import tkinter as tk
from tkinter import simpledialog, ttk

from PIL import Image, ImageDraw, ImageOps, ImageTk

from desktop import theme
from desktop.style import bible, thumbs

FONT = 'Microsoft YaHei UI'
SCOPE = dict(bible.SCOPES)
SCOPE_NOTE = {'series': '多个角色都采用过，新角色默认遵守', 'role': '只属于某个角色，不推广到全系列',
              'once': '某一次修改的具体要求，仅作记录'}
MARK = {'verified': '✓', 'confirmed': '●', 'unverified': '○'}
MAX_WIDTH = 1180


def text(parent, value='', size=11, color=None, bold=False, **kw):
    return tk.Label(parent, text=value, anchor='w', justify='left', bg=parent.cget('bg'), fg=color or theme.p.text,
                    font=(FONT, size, 'bold') if bold else (FONT, size), **kw)


def rounded(image, radius, backdrop):
    """Paste a picture onto the card colour with rounded corners (Tk labels cannot clip)."""
    mask = Image.new('L', image.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, image.width - 1, image.height - 1), radius, fill=255)
    base = Image.new('RGB', image.size, backdrop)
    base.paste(image.convert('RGB'), (0, 0), mask)
    return base


def role_name(role):
    folder = role.split('/')[-1]
    return folder.lstrip('0123456789 ._-') or folder


class BibleView:
    def __init__(self, desk, parent):
        self.desk = desk
        self.page = 'home'
        self.chapter = None
        self.photos = []
        self.generation = 0
        self.width = 0
        self.pending = None
        self.requests = Queue()
        self.frame = tk.Frame(parent, bg=theme.p.bg)
        self.canvas = tk.Canvas(self.frame, bg=theme.p.bg, highlightthickness=0, bd=0)
        self.bar = ttk.Scrollbar(self.frame, command=self.canvas.yview, style='Studio.Vertical.TScrollbar')
        self.canvas.configure(yscrollcommand=self.bar.set)
        self.bar.pack(side='right', fill='y')
        self.canvas.pack(side='left', fill='both', expand=True)
        self.inner = tk.Frame(self.canvas, bg=theme.p.bg)
        self.window = self.canvas.create_window(0, 0, window=self.inner, anchor='nw')
        self.inner.bind('<Configure>', lambda _: self.canvas.configure(scrollregion=self.canvas.bbox('all')))
        self.canvas.bind('<Configure>', self.resized)
        for widget in (self.canvas, self.inner):
            widget.bind('<Enter>', lambda _: self.wheel(True))
            widget.bind('<Leave>', lambda _: self.wheel(False))
        Thread(target=self.load_pictures, daemon=True).start()

    # ---- plumbing -------------------------------------------------------------------------------
    def wheel(self, on):
        for name in ('<MouseWheel>', '<Button-4>', '<Button-5>'):
            if on:
                self.canvas.bind_all(name, self.scroll)
            else:
                self.canvas.unbind_all(name)

    def scroll(self, event):
        if not self.frame.winfo_ismapped():
            return
        step = -1 if getattr(event, 'num', 0) == 4 or getattr(event, 'delta', 0) > 0 else 1
        self.canvas.yview_scroll(step * 3, 'units')

    def resized(self, event):
        self.canvas.itemconfigure(self.window, width=event.width)
        if abs(event.width - self.width) > 60:
            self.width = event.width
            if self.pending:
                self.frame.after_cancel(self.pending)
            self.pending = self.frame.after(120, self.render)

    def load_pictures(self):
        """One picture at a time, off the interface thread; stale requests are dropped."""
        while True:
            generation, relative, edge, done = self.requests.get()
            if generation != self.generation:
                continue
            try:
                image = thumbs.thumbnail(self.desk.archive, relative, edge, self.desk.app.store.cache)
            except (OSError, ValueError):
                image = None
            self.desk.jobs.put((lambda value, g=generation, d=done: d(value) if g == self.generation else None, image, None))

    def picture(self, label, relative, edge, fit=None, radius=8):
        """Fill a label with a thumbnail once it has been read. `fit` crops to an exact size."""
        def show(image):
            if image is None or not label.winfo_exists():
                return
            if fit:
                image = ImageOps.fit(image, fit, Image.Resampling.LANCZOS, centering=(.5, .3))
            photo = ImageTk.PhotoImage(rounded(image, radius, label.master.cget('bg')), master=label)
            self.photos.append(photo)
            label.configure(image=photo, width=photo.width(), height=photo.height(), text='')
        self.requests.put((self.generation, relative, edge, show))

    def click(self, widget, action):
        widget.configure(cursor='hand2')
        widget.bind('<Button-1>', lambda _: action())
        for child in widget.winfo_children():
            if not isinstance(child, tk.Button):
                self.click(child, action)

    def link(self, parent, value, action, color=None, size=10):
        item = text(parent, value, size, color or theme.p.soft, cursor='hand2')
        item.bind('<Button-1>', lambda _: action())
        return item

    def chip(self, parent, value, strong=False):
        return tk.Label(parent, text=value, font=(FONT, 9), padx=8, pady=2,
                        bg=theme.p.selected if strong else theme.p.field, fg=theme.p.soft if strong else theme.p.muted)

    def open(self, page, chapter=None):
        self.page, self.chapter = page, chapter
        self.render()
        self.canvas.yview_moveto(0)

    def view(self, relative, title):
        def load():
            image = thumbs.full(self.desk.archive, relative)
            if image is None:
                raise ValueError('这张图片暂时无法读取')
            return image
        def show(image):
            from desktop.lightbox import Lightbox
            Lightbox(self.frame.winfo_toplevel(), [(title, image)])
        self.desk.work(load, show, '正在读取图片…')

    # ---- drawing --------------------------------------------------------------------------------
    def render(self):
        self.pending = None
        self.generation += 1
        self.photos = []
        self.canvas.configure(bg=theme.p.bg)
        self.inner.configure(bg=theme.p.bg)
        for child in self.inner.winfo_children():
            child.destroy()
        width = max(self.canvas.winfo_width(), 640)
        side = max(36, (width - MAX_WIDTH) // 2)
        self.column = width - 2 * side
        body = tk.Frame(self.inner, bg=theme.p.bg, padx=side)
        body.pack(fill='x')
        book = self.desk.book
        if not self.desk.archive:
            text(body, '正在寻找档案库…', 12, theme.p.muted).pack(anchor='w', pady=60)
        elif self.page == 'chapter' and book:
            self.draw_chapter(body, next(c for c in book['chapters'] if c['key'] == self.chapter))
        else:
            self.draw_home(body, book)
        tk.Frame(body, bg=theme.p.bg, height=48).pack()

    def section(self, parent, title, note=''):
        row = tk.Frame(parent, bg=theme.p.bg)
        row.pack(fill='x', pady=(34, 14))
        text(row, title, 15, bold=True).pack(side='left')
        if note:
            text(row, note, 10, theme.p.muted).pack(side='right')
        return row

    def draw_home(self, body, book):
        series = self.desk.series.get()
        works = self.desk.exemplar_rows
        counts = book['counts'] if book else dict(series=0, role=0, once=0)
        text(body, series, 24, bold=True).pack(anchor='w', pady=(34, 4))
        facts = [f'{len(works)} 件代表作', f"{counts['series']} 条系列通用规范"]
        if book and book['review']:
            facts.append(f"{len(book['review'])} 条等你确认")
        text(body, '美术风格设定集  ·  ' + '  ·  '.join(facts), 11, theme.p.muted).pack(anchor='w')

        row = self.section(body, '系列代表作品', '点击查看大图')
        self.link(row, '添加代表作…', self.desk.add_exemplars).pack(side='right', padx=16)
        shelf = tk.Frame(body, bg=theme.p.bg)
        shelf.pack(fill='x')
        gap, columns = 16, max(4, min(6, self.column // 200, len(works)))
        poster = ((self.column - gap * (columns - 1)) // columns)
        poster = (poster, int(poster * 1.36))
        if not works:
            empty = tk.Frame(shelf, bg=theme.p.panel, padx=24, pady=28)
            empty.pack(fill='x')
            text(empty, '还没有代表作', 13, bold=True).pack(anchor='w')
            text(empty, '选几张最能代表这个系列的定稿。设定集和之后的任务包都会以它们作为风格参照。', 11, theme.p.muted,
                 wraplength=self.column - 60).pack(anchor='w', pady=(4, 0))
        for n, item in enumerate(works[:columns]):
            card = tk.Frame(shelf, bg=theme.p.bg)
            card.grid(row=0, column=n, padx=(0, gap if n < columns - 1 else 0), sticky='n')
            holder = tk.Frame(card, bg=theme.p.panel, width=poster[0], height=poster[1])
            holder.pack_propagate(False)
            holder.pack()
            image = tk.Label(holder, bg=theme.p.panel, fg=theme.p.muted, text='▧', font=(FONT, 26))
            image.pack(expand=True)
            self.picture(image, item['path'], 640, fit=poster, radius=12)
            folder = item['path'].split('/')[-2]
            text(card, role_name(folder), 13, bold=True).pack(anchor='w', pady=(9, 0))
            text(card, item.get('note') or item['path'].split('/')[-1].rsplit('.', 1)[0], 9, theme.p.muted).pack(anchor='w')
            self.click(card, lambda item=item: self.view(item['path'], item['path'].split('/')[-1]))
        if len(works) > columns:
            self.link(body, f'另有 {len(works) - columns} 件代表作，在详细资料页查看  →', lambda: self.desk.show('detail', 'exemplars')).pack(anchor='w', pady=(10, 0))

        if not book:
            self.section(body, '核心美术规范')
            empty = tk.Frame(body, bg=theme.p.panel, padx=24, pady=28)
            empty.pack(fill='x')
            text(empty, '还没有整理过你的修改意见', 13, bold=True).pack(anchor='w')
            text(empty, '点击右上角「重新整理」。ArtArchive 会读取已归档的本人修改意见，把意思相同的要求合并成规范，并附上采用依据。',
                 11, theme.p.muted, wraplength=self.column - 60).pack(anchor='w', pady=(4, 0))
            return

        if book['review']:
            self.section(body, '等你确认', '反复提出、但还没有在定稿中核实保留')
            for rule in book['review']:
                self.draw_review(body, rule)

        self.section(body, '核心美术规范', '依据来自你本人的修改意见与定稿核对')
        grid = tk.Frame(body, bg=theme.p.bg)
        grid.pack(fill='x')
        columns = 2 if self.column >= 860 else 1
        card_width = (self.column - 18 * (columns - 1)) // columns
        for n in range(columns):
            grid.columnconfigure(n, weight=1, uniform='chapter')
        for n, chapter in enumerate(book['chapters']):
            card = self.draw_chapter_card(grid, chapter, card_width)
            card.grid(row=n // columns, column=n % columns, sticky='nsew', pady=(0, 18),
                      padx=(0, 18 if n % columns < columns - 1 else 0))

        self.section(body, '适用范围', '系列规范、角色设定和单次要求分开记录')
        tiles = tk.Frame(body, bg=theme.p.bg)
        tiles.pack(fill='x')
        lists = {'series': [], 'role': book['role_rules'], 'once': book['once']}
        for n, (scope, title) in enumerate(bible.SCOPES):
            tiles.columnconfigure(n, weight=1, uniform='scope')
            tile = tk.Frame(tiles, bg=theme.p.panel, padx=20, pady=16)
            tile.grid(row=0, column=n, sticky='nsew', padx=(0, 18 if n < 2 else 0))
            head = tk.Frame(tile, bg=theme.p.panel)
            head.pack(fill='x')
            text(head, title, 12, bold=True).pack(side='left')
            text(head, str(counts[scope]), 18, theme.p.soft, bold=True).pack(side='right')
            text(tile, SCOPE_NOTE[scope], 9, theme.p.muted, wraplength=self.column // 3 - 60).pack(anchor='w', pady=(2, 8))
            for rule in lists[scope][:4]:
                who = '、'.join(role_name(r) for r in rule['roles'][:2])
                line = self.link(tile, f'{who} · {rule["title"]}', lambda rule=rule: self.open('chapter', rule['dimension']),
                                 theme.p.text, 10)
                line.configure(wraplength=self.column // 3 - 60)
                line.pack(anchor='w', pady=1)
            if scope == 'series':
                for chapter in book['chapters']:
                    names = [r for r in chapter['rules'] if r['status'] == 'established' and r['scope'] == 'series']
                    if names:
                        self.link(tile, f"{chapter['title']} · {len(names)} 条", lambda c=chapter: self.open('chapter', c['key']),
                                  theme.p.text, 10).pack(anchor='w', pady=1)
        self.link(body, '九个维度、全部历史意见与规范文字（详细资料页）  →', lambda: self.desk.show('detail')).pack(anchor='w', pady=(30, 0))

    def draw_chapter_card(self, grid, chapter, width):
        ready = chapter['core'] > 0
        card = tk.Frame(grid, bg=theme.p.panel, padx=24, pady=20)
        head = tk.Frame(card, bg=theme.p.panel)
        head.pack(fill='x')
        text(head, chapter['title'], 15, bold=True).pack(side='left')
        waiting = len(chapter['rules']) - chapter['established']
        self.chip(head, f"{chapter['core']} 条规范" if ready else f'{waiting} 条待积累' if waiting else '角色与单次', ready).pack(side='right')
        fallback = (f"暂无系列通用规范；已记录 {chapter['established']} 条角色专属或单次要求。" if chapter['established']
                    else '还没有足够的采用依据。相关意见在定稿中核实保留后，会自动整理到这里。')
        text(card, chapter['summary'] if ready else fallback,
             12 if ready else 11, None if ready else theme.p.muted, wraplength=width - 52).pack(anchor='w', pady=(8, 0))
        if ready and chapter['comparisons']:
            strip = tk.Frame(card, bg=theme.p.panel)
            strip.pack(anchor='w', pady=(14, 0))
            for relative in chapter['comparisons'][:3]:
                image = tk.Label(strip, bg=theme.p.field, width=14, height=5)
                image.pack(side='left', padx=(0, 10))
                self.picture(image, relative, 360, fit=(150, 106), radius=6)
            text(card, '修改前后对比', 9, theme.p.muted).pack(anchor='w', pady=(6, 0))
        if ready:
            names = '、'.join(role_name(r) for r in chapter['roles'][:4])
            text(card, f"依据 {chapter['adopted']} 条已采用的本人意见 · {names}", 9, theme.p.muted,
                 wraplength=width - 52).pack(anchor='w', pady=(12, 0))
        text(card, '查看历史依据及修改前后对比  →', 10, theme.p.soft).pack(anchor='w', pady=(6, 0))
        self.click(card, lambda: self.open('chapter', chapter['key']))
        return card

    def draw_review(self, body, rule):
        card = tk.Frame(body, bg=theme.p.panel, padx=24, pady=16)
        card.pack(fill='x', pady=(0, 12))
        actions = tk.Frame(card, bg=theme.p.panel)
        actions.pack(side='right', padx=(16, 0))
        self.desk.make_button(actions, '作为规范', lambda: self.decide(rule, status='accepted'), True).pack(side='left')
        self.desk.make_button(actions, '不采纳', lambda: self.decide(rule, status='rejected')).pack(side='left', padx=(8, 0))
        text(card, rule['title'], 13, bold=True, wraplength=self.column - 330).pack(anchor='w')
        names = '、'.join(role_name(r) for r in rule['roles'])
        text(card, f"提出过 {len(rule['quotes'])} 次 · {names} · 例如「{rule['quotes'][0]['text'][:34]}」", 10, theme.p.muted,
             wraplength=self.column - 330).pack(anchor='w', pady=(4, 0))
        self.link(card, '看原话  →', lambda: self.open('chapter', rule['dimension'])).pack(anchor='w', pady=(4, 0))

    def draw_chapter(self, body, chapter):
        top = tk.Frame(body, bg=theme.p.bg)
        top.pack(fill='x', pady=(26, 0))
        self.link(top, '←  设定集总览', lambda: self.open('home'), size=11).pack(side='left')
        text(body, chapter['title'], 24, bold=True).pack(anchor='w', pady=(14, 4))
        text(body, chapter['summary'] or '这一章还没有确立的规范。', 12, theme.p.muted, wraplength=self.column).pack(anchor='w')
        if not chapter['rules']:
            text(body, '还没有归入这一章的本人意见。', 11, theme.p.muted).pack(anchor='w', pady=30)
        for rule in chapter['rules']:
            self.draw_rule(body, rule)
        self.link(body, '打开详细资料页（这个维度的全部意见与规范文字）  →',
                  lambda: self.desk.show('detail', chapter['key'])).pack(anchor='w', pady=(26, 0))

    def draw_rule(self, body, rule):
        quiet = rule['status'] in ('candidate', 'rejected')
        card = tk.Frame(body, bg=theme.p.panel, padx=26, pady=20)
        card.pack(fill='x', pady=(18, 0))
        head = tk.Frame(card, bg=theme.p.panel)
        head.pack(fill='x')
        self.chip(head, SCOPE[rule['scope']], rule['scope'] == 'series' and not quiet).pack(side='left')
        state = {'review': '等你确认', 'candidate': '依据不足，暂不作为规范', 'rejected': '已不采纳'}.get(rule['status'])
        if state:
            self.chip(head, state).pack(side='left', padx=8)
        elif not rule['auto']:
            self.chip(head, '本人确认').pack(side='left', padx=8)
        if rule['status'] == 'rejected':
            self.link(head, '恢复', lambda: self.decide(rule, status=None)).pack(side='right')
        else:
            self.link(head, '不采纳', lambda: self.decide(rule, status='rejected'), theme.p.muted).pack(side='right')
            if rule['status'] in ('review', 'candidate'):
                self.link(head, '作为规范', lambda: self.decide(rule, status='accepted')).pack(side='right', padx=14)
            self.link(head, '调整归类', lambda: self.pick_scope(rule), theme.p.muted).pack(side='right', padx=14)
            self.link(head, '改写', lambda: self.reword(rule), theme.p.muted).pack(side='right')
        wrap = self.column - 60
        text(card, rule['title'], 15, theme.p.muted if quiet else None, bold=True, wraplength=wrap).pack(anchor='w', pady=(12, 0))
        text(card, rule['guidance'], 11, theme.p.muted if quiet else None, wraplength=wrap).pack(anchor='w', pady=(6, 0))
        names = '、'.join(role_name(r) for r in rule['roles'])
        proof = f"其中 {rule['adopted']} 条已在定稿中核实保留" if rule['adopted'] else '尚未在定稿中核实保留'
        text(card, f"依据：{len(rule['quotes'])} 条本人意见，{proof} · {names}", 9, theme.p.muted, wraplength=wrap).pack(anchor='w', pady=(10, 0))
        if rule['comparisons']:
            strip = tk.Frame(card, bg=theme.p.panel)
            strip.pack(anchor='w', pady=(14, 0))
            for relative in rule['comparisons'][:3]:
                box = tk.Frame(strip, bg=theme.p.panel)
                box.pack(side='left', padx=(0, 16))
                image = tk.Label(box, bg=theme.p.field, width=30, height=9)
                image.pack()
                self.picture(image, relative, 640, fit=(300, 212), radius=8)
                who = role_name(relative.split('/')[2]) if relative.count('/') > 2 else ''
                text(box, f'{who} · 修改前 / 修改后', 9, theme.p.muted).pack(anchor='w', pady=(5, 0))
                self.click(box, lambda relative=relative: self.view(relative, '修改前 / 修改后'))
        said = tk.Frame(card, bg=theme.p.panel)
        said.pack(fill='x', pady=(14, 0))
        text(said, '本人原话', 9, theme.p.muted).pack(anchor='w')
        for quote in rule['quotes'][:4]:
            line = f"{MARK[quote['adoption']]}  {quote['text']}"
            tail = f"　—— {role_name(quote['role'])} · {(quote.get('time') or '')[:10]}"
            text(said, line + tail, 10, theme.p.text if quote['adoption'] != 'unverified' else theme.p.muted,
                 wraplength=wrap).pack(anchor='w', pady=(3, 0))
        if len(rule['quotes']) > 4:
            self.link(said, f"还有 {len(rule['quotes']) - 4} 条，在详细资料页查看  →",
                      lambda: self.desk.show('detail', rule['dimension'])).pack(anchor='w', pady=(4, 0))

    # ---- decisions ------------------------------------------------------------------------------
    def decide(self, rule, **change):
        series = self.desk.series.get()
        def save():
            bible.decide(self.desk.archive, series, rule['id'], **change)
            return '已记录你的决定'
        self.desk.work(save, self.desk.changed, '正在记录…')

    def pick_scope(self, rule):
        menu = tk.Menu(self.frame, tearoff=0)
        for scope, title in bible.SCOPES:
            menu.add_command(label=('● ' if scope == rule['scope'] else '    ') + title,
                             command=lambda scope=scope: self.decide(rule, scope=scope))
        menu.add_separator()
        menu.add_command(label='    按依据自动判断', command=lambda: self.decide(rule, scope=None))
        menu.tk_popup(self.frame.winfo_pointerx(), self.frame.winfo_pointery())

    def reword(self, rule):
        value = simpledialog.askstring('改写规范', '用你自己的话写这条规范（留空恢复为自动提炼的表述）：',
                                       initialvalue=rule['title'], parent=self.frame.winfo_toplevel())
        if value is not None:
            self.decide(rule, statement=value.strip())
