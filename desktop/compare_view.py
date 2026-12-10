"""Before/after viewer: side by side with a shared zoom and position, or one picture with a sliding divider.

The wheel zooms around the pointer, dragging moves both pictures together, and in sliding mode dragging the
divider reveals more of either side. Pictures are screen-sized copies; originals are never opened here.
"""
import tkinter as tk

from PIL import Image, ImageTk

from desktop import theme

FONT = 'Microsoft YaHei UI'


class CompareView(tk.Toplevel):
    def __init__(self, parent, before, after, title='修改前后对比'):
        super().__init__(parent)
        self.title('ArtArchive · ' + title)
        self.geometry('1180x780')
        self.transient(parent)
        self.configure(bg=theme.p.bg)
        self.old = before.convert('RGB')
        self.new = after.convert('RGB')
        if self.new.size != self.old.size:
            self.new = self.new.resize(self.old.size, Image.Resampling.LANCZOS)
        self.mode = 'slide'
        self.zoom, self.center, self.split = 1.0, (.5, .5), .5
        self.drag = None
        self.photos = []
        bar = tk.Frame(self, bg=theme.p.panel, padx=10, pady=7)
        bar.pack(fill='x')
        self.buttons = {}
        for mode, name in (('slide', '滑动对比'), ('side', '并排对比')):
            self.buttons[mode] = self.button(bar, name, lambda mode=mode: self.switch(mode))
            self.buttons[mode].pack(side='left', padx=(0, 2))
        for name, action in (('适应窗口', self.fit), ('＋', lambda: self.scale(1.4)), ('－', lambda: self.scale(1 / 1.4))):
            self.button(bar, name, action).pack(side='right', padx=(4, 0))
        self.info = tk.Label(bar, bg=theme.p.panel, fg=theme.p.muted, font=(FONT, 9))
        self.info.pack(side='right', padx=12)
        self.area = tk.Frame(self, bg=theme.p.bg)
        self.area.pack(fill='both', expand=True)
        self.canvases = []
        self.bind('<Escape>', lambda _: self.destroy())
        self.switch('slide')

    def button(self, parent, name, action):
        return tk.Button(parent, text=name, command=action, relief='flat', bd=0, padx=11, pady=4, cursor='hand2',
                         bg=theme.p.field, fg=theme.p.text, activebackground=theme.p.selected,
                         activeforeground=theme.p.soft, font=(FONT, 10))

    def switch(self, mode):
        self.mode = mode
        for name, button in self.buttons.items():
            button.configure(bg=theme.p.selected if name == mode else theme.p.field,
                             fg=theme.p.soft if name == mode else theme.p.text)
        for child in self.area.winfo_children():
            child.destroy()
        self.canvases = []
        for n in range(1 if mode == 'slide' else 2):
            canvas = tk.Canvas(self.area, bg=theme.p.preview, highlightthickness=0)
            canvas.pack(side='left', fill='both', expand=True, padx=(0, 0 if mode == 'slide' or n else 3))
            canvas.bind('<Configure>', lambda _: self.paint())
            canvas.bind('<MouseWheel>', lambda e, c=canvas: self.scale(1.25 if e.delta > 0 else .8, c, e))
            canvas.bind('<Button-4>', lambda e, c=canvas: self.scale(1.25, c, e))
            canvas.bind('<Button-5>', lambda e, c=canvas: self.scale(.8, c, e))
            canvas.bind('<ButtonPress-1>', lambda e, c=canvas: self.press(c, e))
            canvas.bind('<B1-Motion>', lambda e, c=canvas: self.move(c, e))
            canvas.bind('<Motion>', lambda e, c=canvas: self.hover(c, e))
            self.canvases.append(canvas)
        self.paint()

    # ---- geometry -------------------------------------------------------------------------------
    def frame(self, canvas):
        """(scale, left, top, width, height, x, y): the picture region shown and where it sits on the canvas."""
        cw, ch = max(canvas.winfo_width(), 2), max(canvas.winfo_height(), 2)
        iw, ih = self.old.size
        scale = min(cw / iw, ch / ih) * self.zoom
        vw, vh = min(iw, cw / scale), min(ih, ch / scale)
        left = min(max(self.center[0] * iw - vw / 2, 0), iw - vw)
        top = min(max(self.center[1] * ih - vh / 2, 0), ih - vh)
        return scale, left, top, vw, vh, (cw - vw * scale) / 2, (ch - vh * scale) / 2

    def scale(self, factor, canvas=None, event=None):
        canvas = canvas or self.canvases[0]
        iw, ih = self.old.size
        scale, left, top, vw, vh, x, y = self.frame(canvas)
        px, py = (event.x, event.y) if event else (canvas.winfo_width() / 2, canvas.winfo_height() / 2)
        point = (left + (px - x) / scale, top + (py - y) / scale)        # picture point under the pointer
        self.zoom = max(1.0, min(16.0, self.zoom * factor))
        scale2, _, _, vw2, vh2, x2, y2 = self.frame(canvas)
        self.center = ((point[0] - (px - x2) / scale2 + vw2 / 2) / iw, (point[1] - (py - y2) / scale2 + vh2 / 2) / ih)
        self.paint()

    def fit(self):
        self.zoom, self.center = 1.0, (.5, .5)
        self.paint()

    def divider(self, canvas):
        scale, left, top, vw, vh, x, y = self.frame(canvas)
        return x + self.split * vw * scale

    def hover(self, canvas, event):
        near = self.mode == 'slide' and abs(event.x - self.divider(canvas)) < 14
        canvas.configure(cursor='sb_h_double_arrow' if near else 'fleur' if self.zoom > 1 else 'arrow')

    def press(self, canvas, event):
        near = self.mode == 'slide' and abs(event.x - self.divider(canvas)) < 14
        self.drag = ('split' if near or (self.mode == 'slide' and self.zoom == 1) else 'pan', event.x, event.y, self.center)

    def move(self, canvas, event):
        if not self.drag:
            return
        kind, x0, y0, center = self.drag
        scale, left, top, vw, vh, x, y = self.frame(canvas)
        if kind == 'split':
            self.split = min(1.0, max(0.0, (event.x - x) / (vw * scale)))
        else:
            iw, ih = self.old.size
            self.center = (center[0] - (event.x - x0) / scale / iw, center[1] - (event.y - y0) / scale / ih)
        self.paint()

    # ---- drawing --------------------------------------------------------------------------------
    def view(self, image, canvas):
        scale, left, top, vw, vh, x, y = self.frame(canvas)
        box = (int(left), int(top), int(left + vw), int(top + vh))
        size = (max(1, int(vw * scale)), max(1, int(vh * scale)))
        return image.crop(box).resize(size, Image.Resampling.BILINEAR if self.zoom > 3 else Image.Resampling.LANCZOS), x, y

    def tag(self, canvas, x, y, text, anchor):
        item = canvas.create_text(x, y, text=text, anchor=anchor, fill='#ffffff', font=(FONT, 10, 'bold'))
        box = canvas.bbox(item)
        canvas.tag_lower(canvas.create_rectangle(box[0] - 7, box[1] - 4, box[2] + 7, box[3] + 4, fill='#1b1b1b', outline=''), item)

    def paint(self):
        self.photos = []
        for n, canvas in enumerate(self.canvases):
            canvas.delete('all')
            if canvas.winfo_width() < 4:
                continue
            if self.mode == 'side':
                picture, x, y = self.view(self.new if n else self.old, canvas)
            else:
                left, x, y = self.view(self.old, canvas)
                picture, _, _ = self.view(self.new, canvas)
                cut = int(self.split * left.width)
                picture.paste(left.crop((0, 0, cut, left.height)), (0, 0))
            photo = ImageTk.PhotoImage(picture, master=canvas)
            self.photos.append(photo)
            canvas.create_image(x, y, image=photo, anchor='nw')
            if self.mode == 'side':
                self.tag(canvas, x + 12, y + 12, '修改后' if n else '修改前', 'nw')
            else:
                line = x + self.split * picture.width
                canvas.create_line(line, y, line, y + picture.height, fill='#ffffff', width=2)
                middle = y + picture.height / 2
                canvas.create_oval(line - 15, middle - 15, line + 15, middle + 15, fill='#ffffff', outline='#1b1b1b')
                canvas.create_text(line, middle, text='◀ ▶', fill='#1b1b1b', font=(FONT, 7, 'bold'))
                self.tag(canvas, x + 12, y + 12, '修改前', 'nw')
                self.tag(canvas, x + picture.width - 12, y + 12, '修改后', 'ne')
        hint = '拖动中线对比 · 滚轮局部放大 · 放大后拖动画面' if self.mode == 'slide' else '两侧同步缩放和移动 · 滚轮局部放大'
        self.info.configure(text=f'{int(self.zoom * 100)}%  ·  {hint}')
