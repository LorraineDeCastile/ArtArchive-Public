"""A role's creation record: three whole pictures side by side, chosen by the owner. Nothing is cropped."""
from pathlib import Path
from queue import Empty, Queue
from threading import Thread
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from PIL import Image, ImageTk
from desktop import drive, drops, stages, theme
from desktop.lightbox import Lightbox

EDGE = 2200                     # the longest side kept in memory for a picture; the file itself is never changed
FONT = 'Microsoft YaHei UI'
NUMBER = {'1': '①', '2': '②', '3': '③'}


class StageView(tk.Frame):
    def __init__(self, parent, desk, role, title='', final='', old=None):
        """role: '系列/角色目录'. final: the archive path of the role's existing finished picture, shown in the
        third stage until she chooses something else. old: opens the earlier automatic record, kept as it was."""
        super().__init__(parent, bg=theme.p.bg)
        self.desk, self.app, self.role, self.final = desk, desk.app, role, final
        self.root = drive.locate()
        self.loaded, self.wanted, self.photos, self.jobs = {}, {}, {}, Queue()
        self.entries, self.seen, self.forced, self.droppable = {}, None, set(), False
        head = tk.Frame(self, bg=theme.p.panel, padx=12, pady=10)
        head.pack(fill='x')
        tk.Label(head, text=(title + ' · ' if title else '') + '创作记录', bg=theme.p.panel, fg=theme.p.text, font=(FONT, 12, 'bold')).pack(side='left')
        tk.Label(head, text='三个关键阶段的完整作品，由你选择；没有的阶段留空', bg=theme.p.panel, fg=theme.p.muted, font=(FONT, 9)).pack(side='left', padx=12)
        if old:
            ttk.Button(head, text='自动整理的旧记录', command=old).pack(side='right', padx=4)
        ttk.Button(head, text='打开文件夹', command=self.open_folder).pack(side='right', padx=4)
        body = tk.Frame(self, bg=theme.p.bg, padx=8, pady=8)
        body.pack(fill='both', expand=True)
        body.rowconfigure(0, weight=1)
        self.slots = {}
        for column, (number, label, hint) in enumerate(stages.STAGES):
            body.columnconfigure(column, weight=1, uniform='stage')
            frame = tk.Frame(body, bg=theme.p.panel, padx=8, pady=8)
            frame.grid(row=0, column=column, sticky='nsew', padx=4)
            tk.Label(frame, text=NUMBER[number] + ' ' + label, bg=theme.p.panel, fg=theme.p.text, font=(FONT, 11, 'bold'), anchor='w').pack(fill='x')
            tk.Label(frame, text=hint, bg=theme.p.panel, fg=theme.p.muted, font=(FONT, 8), anchor='w').pack(fill='x', pady=(2, 6))
            buttons = tk.Frame(frame, bg=theme.p.panel)
            buttons.pack(side='bottom', fill='x', pady=(6, 0))
            ttk.Button(buttons, text='选择图片…', command=lambda n=number: self.choose(n)).pack(side='left')
            empty = ttk.Button(buttons, text='留空', command=lambda n=number: self.clear(n))
            empty.pack(side='left', padx=6)
            note = tk.Label(frame, text='', bg=theme.p.panel, fg=theme.p.muted, font=(FONT, 9), anchor='w', justify='left')
            note.pack(side='bottom', fill='x', pady=(6, 0))
            canvas = tk.Canvas(frame, bg=theme.p.preview, highlightthickness=0, cursor='hand2')
            canvas.pack(fill='both', expand=True)
            canvas.bind('<Configure>', lambda _, n=number: self.paint(n))
            canvas.bind('<Button-1>', lambda _, n=number: self.enlarge(n))
            self.slots[number] = dict(canvas=canvas, note=note, empty=empty)
        self.after(50, self.poll)
        self.after(300, self.hook)

    def hook(self):
        """Once the stages are on screen, each takes a picture dropped on it from Explorer (Windows)."""
        if self.winfo_exists():
            took = [drops.accept(slot['canvas'], lambda paths, n=number: self.dropped(n, paths)) for number, slot in self.slots.items()]
            self.droppable = all(took)
            for number in self.slots:
                self.paint(number)

    def dropped(self, number, paths):
        if not self.winfo_exists():
            return
        pictures = [p for p in paths if Path(p).suffix.lower() in stages.PICTURES]
        if len(paths) != 1 or not pictures:
            messagebox.showinfo('创作记录', '请一次拖入一张 PNG、JPG 或 WebP 图片（PSD 源文件请先导出为图片）。', parent=self.winfo_toplevel())
            return
        self.put(number, pictures[0])

    # -- what each stage shows -------------------------------------------------------------------------
    def current(self, number):
        """(picture file or None, the words under it, whether the stage holds something she can leave empty)."""
        entry = self.entries.get(number) or {}
        if entry.get('none'):
            return None, '已留空', False
        path = stages.picture(self.root, self.role, entry) if entry else None
        if path:
            return path, path.name + ('　· 引用档案中的原图' if entry.get('ref') else ''), True
        if entry:
            return None, '找不到这张图片（可能尚未同步，或已被移走）：' + str(entry.get('file') or entry.get('ref', '')).split('/')[-1], True
        if number == '3' and self.final:
            try:
                path = drive.resolve(self.root, self.final.split('/'), reading=True)
            except ValueError:
                path = None
            if path and path.is_file() and path.suffix.lower() in stages.PICTURES:
                return path, path.name + '　· 自动引用现有完稿，可更换', True
        return None, '暂无', False

    def poll(self):
        if not self.winfo_exists():
            return
        try:
            mark = (stages.stamp(self.root, self.role), theme.p) if self.root else None
        except (OSError, ValueError):
            mark = None
        if self.root and mark != self.seen:               # changed here, or on another computer through the Drive
            self.seen = mark
            try:
                self.entries = stages.read(self.root, self.role)
            except (OSError, ValueError):
                self.entries = {}
            self.refresh()
        try:
            while True:
                number, path, image = self.jobs.get_nowait()
                if self.wanted.get(number) == path:
                    self.loaded[number] = (path, image)
                    self.paint(number)
        except Empty:
            pass
        self.after(400, self.poll)

    def refresh(self):
        for number, slot in self.slots.items():
            if not self.root:
                slot['note'].configure(text='请先挂载 pCloud Drive')
                continue
            path, words, filled = self.current(number)
            slot['note'].configure(text=words, wraplength=max(160, slot['canvas'].winfo_width()))
            slot['empty'].configure(state='normal' if filled else 'disabled')
            key = (str(path), path.stat().st_mtime_ns) if path else None
            if self.wanted.get(number) != key:
                self.wanted[number] = key
                self.loaded.pop(number, None)
                if path:
                    Thread(target=self.load, args=(number, key, path), daemon=True).start()
            self.paint(number)

    def load(self, number, key, path):
        """Off the window's thread: a finished work can be large. The file is only read."""
        try:
            if number not in self.forced and self.app.store.skips(path.stat().st_size):
                self.jobs.put((number, key, 'heavy'))
                return
            with Image.open(path) as im:
                im.draft('RGB', (EDGE, EDGE))
                im.thumbnail((EDGE, EDGE))
                image = im.convert('RGBA' if 'A' in im.getbands() or im.mode == 'P' else 'RGB')
        except Exception:                               # unreadable, too large for memory: the stage says so
            image = None
        self.jobs.put((number, key, image))

    def paint(self, number):
        canvas = self.slots[number]['canvas']
        width, height = canvas.winfo_width(), canvas.winfo_height()
        canvas.delete('all')
        if width < 20 or height < 20:
            return
        key = self.wanted.get(number)
        held = self.loaded.get(number)
        words = ''
        if not key:
            words = '点击选择图片' + ('\n或把图片拖到这里' if self.droppable else '')
            canvas.create_rectangle(14, 14, width - 14, height - 14, outline=theme.p.muted, dash=(4, 4))
        elif not held:
            words = '正在读取…'
        elif held[1] == 'heavy':
            words = '图片较大，轻量模式下不自动读取\n点击这里读取'
        elif held[1] is None:
            words = '这张图片无法预览'
        if words:
            canvas.create_text(width // 2, height // 2, text=words, fill=theme.p.muted, font=(FONT, 10), justify='center')
            self.photos.pop(number, None)
            return
        image = held[1]
        scale = min((width - 8) / image.width, (height - 8) / image.height, 1)      # the whole picture, never cropped, never enlarged
        size = (max(1, round(image.width * scale)), max(1, round(image.height * scale)))
        cached = self.photos.get(number)
        if not cached or cached[0] != (key, size):
            self.photos[number] = ((key, size), ImageTk.PhotoImage(image.resize(size, Image.LANCZOS), master=canvas))
        canvas.create_image(width // 2, height // 2, image=self.photos[number][1])

    # -- what she does ---------------------------------------------------------------------------------
    def choose(self, number):
        if not self.root or self.app.busy:
            return
        start = Path(self.root, *stages.folder(self.root, self.role)[:-2])
        chosen = filedialog.askopenfilename(parent=self.winfo_toplevel(), title='选择「' + stages.LABELS[number] + '」',
                                            initialdir=str(start), filetypes=[('图片', '*.png *.jpg *.jpeg *.webp')])
        if chosen:
            self.put(number, chosen)

    def put(self, number, source):
        """A picture she chose or dropped goes into the stage. Copying a large file is done off the window's thread."""
        if not self.root or self.app.busy:
            return
        def work():
            try:
                return stages.place(self.root, self.role, number, source)
            except (OSError, ValueError) as error:
                return error
        def done(result):
            if isinstance(result, Exception):
                if self.winfo_exists():
                    messagebox.showinfo('创作记录', str(result), parent=self.winfo_toplevel())
                return
            self.app.status.set('已放入「' + stages.LABELS[number] + '」'
                                + ('（引用档案中的原图，没有另存一份）' if result.get('ref') else '（已按统一命名存入创作记录文件夹）'))
            self.seen = None
        self.app.run('正在放入「' + stages.LABELS[number] + '」…', work, done)

    def clear(self, number):
        if not self.root:
            return
        try:
            stages.clear(self.root, self.role, number)
        except (OSError, ValueError) as error:
            messagebox.showinfo('创作记录', str(error), parent=self.winfo_toplevel())
            return
        self.app.status.set('「' + stages.LABELS[number] + '」已留空 · 原来的图片仍在原处')
        self.seen = None

    def enlarge(self, number):
        held = self.loaded.get(number)
        if not self.wanted.get(number):
            self.choose(number)
        elif held and held[1] == 'heavy':                 # she asks for it herself: read it now
            self.forced.add(number)
            self.loaded.pop(number, None)
            Thread(target=self.load, args=(number, self.wanted[number], Path(self.wanted[number][0])), daemon=True).start()
            self.paint(number)
        elif held and held[1] not in (None, 'heavy'):
            shown = [(NUMBER[n] + ' ' + stages.LABELS[n], self.loaded[n][1]) for n in self.slots
                     if n == number and self.loaded.get(n)]
            Lightbox(self.winfo_toplevel(), shown)

    def open_folder(self):
        if not self.root:
            return
        parts = stages.folder(self.root, self.role)
        for depth in (len(parts), len(parts) - 1, len(parts) - 2):      # the folder itself once it exists, else the nearest above
            path = '/'.join(parts[:depth])
            if Path(self.root, *parts[:depth]).is_dir():
                self.desk.folder_view(path)
                return
