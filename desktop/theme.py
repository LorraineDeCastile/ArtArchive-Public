"""ArtArchive desktop palettes and shared controls (device-local preference)."""
from dataclasses import dataclass, astuple
from pathlib import Path
import ctypes
import os
import tkinter as tk
from tkinter import ttk
from PIL import Image, ImageDraw, ImageTk

ICON = Path(__file__).with_name('ArtArchive.ico')
DEFAULT = '暗夜玫瑰'


@dataclass(frozen=True)
class Palette:
    bg: str
    panel: str
    field: str
    line: str
    selected: str
    accent: str
    soft: str
    text: str
    muted: str
    preview: str
    on_accent: str


PALETTES = {
    DEFAULT: Palette('#19171C', '#242127', '#302A32', '#3A333D', '#4B3241',
                     '#E98AB5', '#F4BBD4', '#F4EDF2', '#A69CA8', '#1B1B1B', '#25161F'),
    '奶油樱粉': Palette('#FAF5F7', '#F3E6EC', '#FFF9FB', '#D9C6CF', '#EDD0DF',
                     '#96365F', '#71324F', '#33282E', '#705F69', '#F0F0F0', '#FFF4F8'),
    '专业中性灰': Palette('#202020', '#292929', '#353535', '#454545', '#494949',
                       '#D3D3D3', '#ECECEC', '#F4F4F4', '#B0B0B0', '#1B1B1B', '#202122'),
}
p = PALETTES[DEFAULT]


def titlebar(root):
    if os.name != 'nt' or not root.winfo_exists() or root.overrideredirect():
        return
    ancestor=ctypes.windll.user32.GetAncestor
    ancestor.argtypes=(ctypes.c_void_p,ctypes.c_uint)
    ancestor.restype=ctypes.c_void_p
    hwnd=ancestor(root.winfo_id(),2)  # GA_ROOT, not the transient dialog's owner
    if not hwnd:return
    for attribute, color in ((34,p.line),(35,p.panel),(36,p.text)):
        rgb = bytes.fromhex(color[1:])
        value = ctypes.c_uint32(int.from_bytes(rgb, 'little'))
        # Windows versions without caption color support retain their system chrome.
        ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), attribute,
                                                   ctypes.byref(value), ctypes.sizeof(value))


def configure(root, name):
    global p
    p = PALETTES.get(name, PALETTES[DEFAULT])
    root.configure(bg=p.bg)
    if not getattr(root,'_caption_binding',None):
        def mapped(event):
            window=event.widget
            if isinstance(window,(tk.Tk,tk.Toplevel)):
                root.after_idle(lambda:titlebar(window))
        root._caption_binding=root.bind_all('<Map>',mapped,add='+')
    root.after_idle(lambda:titlebar(root))
    # Each Studio owns its interpreter and its Tk image resources.
    style = ttk.Style(root)
    if style.theme_use() != 'clam':
        style.theme_use('clam')
    base = dict(background=p.panel, foreground=p.text, bordercolor=p.line,
                lightcolor=p.line, darkcolor=p.line, focuscolor=p.accent,
                troughcolor=p.bg, selectbackground=p.selected, selectforeground=p.text)
    style.configure('.', **base)
    for widget in ('TEntry', 'TCombobox', 'Studio.TEntry', 'Studio.TCombobox'):
        style.configure(widget, fieldbackground=p.field, foreground=p.text, background=p.field,
                        insertcolor=p.text, arrowcolor=p.muted, arrowsize=11, padding=(6,3))
        style.map(widget, fieldbackground=[('readonly', p.field)], foreground=[('readonly', p.text)],
                  bordercolor=[('focus', p.accent)], lightcolor=[('focus', p.accent)],
                  darkcolor=[('focus', p.accent)], arrowcolor=[('active',p.accent)],
                  selectbackground=[('readonly', p.field),('focus',p.selected)],
                  selectforeground=[('readonly', p.text),('focus',p.text)])
    style.configure('TLabel', background=p.bg,foreground=p.text)
    style.configure('TFrame', background=p.bg)
    for widget, height in [('Treeview', 34), ('Library.Treeview', 27)]:
        style.configure(widget, fieldbackground=p.panel, background=p.panel, foreground=p.text,
                        borderwidth=0, rowheight=height)
        style.map(widget, background=[('selected', p.selected)], foreground=[('selected', p.soft)])
    style.configure('Treeview.Heading', background=p.field, foreground=p.text, relief='flat')
    for widget in ('Vertical.TScrollbar', 'Horizontal.TScrollbar', 'Studio.Vertical.TScrollbar'):
        style.configure(widget, background=p.line, troughcolor=p.panel, bordercolor=p.panel, gripcount=0,
                        arrowcolor=p.muted, lightcolor=p.line, darkcolor=p.line, arrowsize=10)
        style.map(widget, background=[('active', p.muted)])
    style.configure('TButton', padding=(8,4), relief='flat', borderwidth=1)
    style.map('TButton', background=[('pressed', p.selected), ('active', p.field)])
    for option, value in {
        '*selectBackground':p.selected, '*selectForeground':p.text,
        '*Button.background':p.panel, '*Button.foreground':p.text, '*Button.relief':'flat',
        '*Button.activeBackground':p.selected, '*Button.activeForeground':p.soft,
        '*Button.borderWidth':0, '*Button.highlightThickness':0,
        '*Toplevel.background':p.bg, '*Frame.background':p.bg, '*Label.background':p.bg,
        '*Label.foreground':p.text, '*Text.background':p.field, '*Text.foreground':p.text,
        '*Text.insertBackground':p.text, '*Entry.background':p.field, '*Entry.foreground':p.text,
        '*Listbox.background':p.field, '*Listbox.foreground':p.text,
        '*Listbox.selectBackground':p.selected, '*Listbox.selectForeground':p.text,
    }.items():
        root.option_add(option, value)
    for kind, fill, ink in [('Mode', p.panel, p.text), ('SelectedMode', p.selected, p.soft)]:
        # Nine-slice image keeps the four-pixel corners at any label width or DPI.
        name = kind + '.' + next(k for k, v in PALETTES.items() if v == p)
        icons = getattr(root, '_mode_tiles', {})
        if name not in icons:
            def tile(color):
                im = Image.new('RGBA', (13, 13))
                ImageDraw.Draw(im).rounded_rectangle((0, 0, 12, 12), radius=4, fill=color)
                return ImageTk.PhotoImage(im, master=root)
            icons[name] = (tile(fill), tile(p.line))
            style.element_create(name, 'image', icons[name][0], ('active', icons[name][1]), border=5, sticky='nsew')
            root._mode_tiles = icons
        key = kind + '.TButton'
        style.layout(key, [(name, {'sticky':'nsew', 'children':[('Button.padding', {'sticky':'nsew',
                         'children':[('Button.label', {'sticky':'nsew'})]})]})])
        style.configure(key, foreground=ink, padding=(8,4), background=p.bg)


def recolor(widget, previous):
    """Repaint open controls without resetting the selection, scroll position or unsaved input."""
    colors = dict(zip((c.lower() for c in astuple(previous)), astuple(p)))
    if isinstance(widget,(tk.Tk,tk.Toplevel)):
        titlebar(widget)
    options = set(widget.keys())
    for key in ('background','foreground','activebackground','activeforeground','insertbackground',
                'selectbackground','selectforeground','highlightbackground','highlightcolor','selectcolor'):
        if key in options:
            value = colors.get(str(widget.cget(key)).lower())
            if value:
                widget.configure(**{key:value})
    if isinstance(widget, tk.Canvas):
        for item in widget.find_all():
            for key in ('fill', 'outline'):
                if key in widget.itemconfigure(item):
                    color = colors.get(widget.itemcget(item, key).lower())
                    if color:
                        widget.itemconfigure(item, **{key:color})
    if isinstance(widget, tk.Text):
        for tag in widget.tag_names():
            color = colors.get(str(widget.tag_cget(tag,'foreground')).lower())
            if color:
                widget.tag_configure(tag, foreground=color)
    if isinstance(widget, ttk.Combobox):
        # Tk creates this list once and reuses it across theme switches.
        box = str(widget) + '.popdown.f.l'
        if widget.tk.call('winfo', 'exists', box):
            widget.tk.call(box, 'configure', '-background', p.field, '-foreground', p.text,
                           '-selectbackground', p.selected, '-selectforeground', p.text)
    for child in widget.winfo_children():
        recolor(child, previous)


class ThumbnailScale(tk.Canvas):
    def __init__(self,parent,variable,on_change):
        super().__init__(parent,width=98,height=22,bg=p.bg,highlightthickness=0,takefocus=True,cursor='hand2')
        self.variable=variable
        self.on_change=on_change
        for event in ('<Configure>','<FocusIn>','<FocusOut>'):
            self.bind(event,lambda _:self.paint())
        for event in ('<Button-1>','<B1-Motion>'):
            self.bind(event,self.drag)
        for event,delta in [('<Left>',-5),('<Right>',5),('<Down>',-5),('<Up>',5)]:
            self.bind(event,lambda _,d=delta:self.change(self.variable.get()+d))
        self.bind('<Home>',lambda _:self.change(80))
        self.bind('<End>',lambda _:self.change(270))
        self.trace=variable.trace_add('write',lambda *_:self.paint())
        self.bind('<Destroy>',lambda _:variable.trace_remove('write',self.trace))

    def change(self,value):
        self.variable.set(min(270,max(80,value)))
        self.on_change()

    def drag(self,event):
        self.focus_set()
        self.change(80+(event.x-9)*190/max(1,self.winfo_width()-18))

    def paint(self):
        width=max(19,self.winfo_width())
        x=9+(width-18)*(self.variable.get()-80)/190
        y=self.winfo_height()/2
        self.delete('all')
        self.create_line(9,y,width-9,y,fill=p.line,width=2)
        self.create_line(9,y,x,y,fill=p.accent,width=2)
        self.create_oval(x-5,y-5,x+5,y+5,fill=p.soft,outline=p.accent)
        if self.focus_get()==self:
            self.create_oval(x-8,y-8,x+8,y+8,outline=p.accent)


def popup(anchor, actions, x=None, y=None):
    """Keyboard-accessible utility/context menu with a themed surface on Windows."""
    win = tk.Toplevel(anchor)
    win.withdraw()
    win.overrideredirect(True)
    win.transient(anchor.winfo_toplevel())
    win.configure(bg=p.line, padx=1, pady=1)
    entries = []
    def close():
        if win.winfo_exists():
            win.destroy()
            anchor.focus_set()
    def invoke(action):
        close()
        action()
    for title, action in actions:
        item = tk.Button(win, text=title, anchor='w', padx=11, pady=4, bg=p.panel, fg=p.text,
                         activebackground=p.selected, activeforeground=p.soft,
                         command=lambda fn=action:invoke(fn))
        item.pack(fill='x')
        item.bind('<FocusIn>', lambda e:e.widget.configure(bg=p.selected))
        item.bind('<FocusOut>', lambda e:e.widget.configure(bg=p.panel))
        item.bind('<Enter>', lambda e:e.widget.focus_set())
        entries.append(item)
    def move(offset):
        current = win.focus_get()
        index = entries.index(current) if current in entries else 0
        entries[(index+offset) % len(entries)].focus_set()
        return 'break'
    win.bind('<Down>', lambda _:move(1))
    win.bind('<Up>', lambda _:move(-1))
    win.bind('<Escape>', lambda _:close())
    win.bind('<ButtonPress-1>', lambda e:close() if e.widget==win else None)
    win.update_idletasks()
    left = anchor.winfo_rootx() if x is None else x
    top = anchor.winfo_rooty()+anchor.winfo_height() if y is None else y
    win.geometry(f'+{max(0,min(left,win.winfo_screenwidth()-win.winfo_reqwidth()))}'
                 f'+{max(0,min(top,win.winfo_screenheight()-win.winfo_reqheight()))}')
    win.deiconify()
    win.grab_set()
    entries[0].focus_force()
    return win
