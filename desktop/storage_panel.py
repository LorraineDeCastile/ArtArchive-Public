"""Where ArtArchive keeps its files on this computer: real paths, space used, open, change disk, clean caches."""
import os
from pathlib import Path
import subprocess
import tkinter as tk

from desktop import preview, theme, workspace

FONT = 'Microsoft YaHei UI'


def amount(size):
    for unit, scale in (('GiB', 1024 ** 3), ('MiB', 1024 ** 2)):
        if size >= scale:
            return f'{size / scale:.1f} {unit}'
    return f'{size / 1024:.0f} KiB' if size else '空'


def text(parent, value='', size=10, color=None, bold=False, **kw):
    return tk.Label(parent, text=value, anchor='w', justify='left', bg=parent.cget('bg'), fg=color or theme.p.text,
                    font=(FONT, size, 'bold') if bold else (FONT, size), **kw)


def open_folder(path):
    if os.name == 'nt' and Path(path).is_dir():
        os.startfile(path)


class StoragePanel(tk.Toplevel):
    def __init__(self, desk, home=None):
        super().__init__(desk.frame.winfo_toplevel())
        self.desk = desk
        runtime = os.environ.get('ARTARCHIVE_RUNTIME_ROOT')
        self.home = Path(home) if home else workspace.of_runtime(runtime) if runtime else None
        self.title('ArtArchive · 储存位置')
        self.geometry(f'900x{min(720, self.winfo_screenheight() - 90)}')
        self.transient(desk.frame.winfo_toplevel())
        self.configure(bg=theme.p.bg)
        self.body = tk.Frame(self, bg=theme.p.bg, padx=28, pady=22)
        self.body.pack(fill='both', expand=True)
        self.bind('<Escape>', lambda _: self.destroy())
        self.refresh()

    def refresh(self, message=''):
        if self.home is None:
            return self.draw(None, message)
        self.desk.work(lambda: workspace.report(self.home), lambda value: self.draw(value, message), '正在统计空间占用…')

    def draw(self, info, message=''):
        if not self.winfo_exists():
            return
        for child in self.body.winfo_children():
            child.destroy()
        body = self.body
        text(body, '储存位置', 18, bold=True).pack(anchor='w')
        if info is None:
            text(body, '这次不是从预览启动器打开的，无法确定这台电脑的储存位置。', 10, theme.p.muted).pack(anchor='w', pady=12)
            return
        text(body, '这台电脑上所有大型文件都放在同一个文件夹里，不使用系统盘。正式创作档案和软件发行包仍然保存在 pCloud。',
             10, theme.p.muted, wraplength=820).pack(anchor='w', pady=(2, 14))
        top = tk.Frame(body, bg=theme.p.panel, padx=20, pady=14)
        top.pack(fill='x')
        text(top, str(info['root']), 14, bold=True).grid(row=0, column=0, sticky='w')
        text(top, f"已使用 {amount(info['used'])} · 所在磁盘剩余 {amount(info['free'])}（共 {amount(info['total'])}）",
             10, theme.p.muted).grid(row=1, column=0, sticky='w', pady=(2, 0))
        actions = tk.Frame(top, bg=theme.p.panel)
        actions.grid(row=0, column=1, rowspan=2, sticky='e')
        top.columnconfigure(0, weight=1)
        self.desk.make_button(actions, '打开目录', lambda: open_folder(info['root'])).pack(side='left', padx=3)
        self.desk.make_button(actions, '更换磁盘', self.change).pack(side='left', padx=3)
        self.desk.make_button(actions, '安全清理缓存', self.clean).pack(side='left', padx=3)

        table = tk.Frame(body, bg=theme.p.panel, padx=20, pady=12)
        table.pack(fill='x', pady=(12, 0))
        table.columnconfigure(1, weight=1)
        for line, row in enumerate(info['parts']):
            text(table, row['name'], 10, bold=True, width=9).grid(row=line, column=0, sticky='w', pady=3)
            text(table, row['title'] + ('（可清理）' if row['cleanable'] else ''), 10, theme.p.muted).grid(row=line, column=1, sticky='w')
            text(table, amount(row['bytes']), 10, width=10).grid(row=line, column=2, sticky='e')
            if row['path'].is_dir():
                self.desk.make_button(table, '打开', lambda path=row['path']: open_folder(path)).grid(row=line, column=3, padx=(8, 0), pady=2)

        if info['system']:
            text(body, '仍在系统盘上的小型文件', 11, bold=True).pack(anchor='w', pady=(16, 4))
            side = tk.Frame(body, bg=theme.p.panel, padx=20, pady=12)
            side.pack(fill='x')
            side.columnconfigure(0, weight=1)
            for line, row in enumerate(info['system']):
                text(side, row['title'], 10).grid(row=2 * line, column=0, sticky='w')
                text(side, amount(row['bytes']), 10, width=10).grid(row=2 * line, column=1, sticky='e')
                self.desk.make_button(side, '打开', lambda path=row['path']: open_folder(path)).grid(row=2 * line, column=2, padx=(8, 0))
                text(side, str(row['path']), 9, theme.p.muted).grid(row=2 * line + 1, column=0, columnspan=3, sticky='w', pady=(0, 6))
        text(body, 'pCloud Drive 的缓存由 pCloud 自己管理：可在 pCloud Drive 自己的设置中查看和调整缓存大小与位置。'
                   '清理缓存只删除可以重新生成的内容（下载暂存、安装包缓存、临时文件、缩略图），不会删除配置、规范确认记录和开发环境。',
             9, theme.p.muted, wraplength=820).pack(anchor='w', pady=(14, 0))
        if message:
            text(body, message, 10, theme.p.accent, wraplength=820).pack(anchor='w', pady=(10, 0))

    def clean(self):
        cache = preview.base() / 'cache' if preview.active() else None
        self.desk.work(lambda: workspace.clean(self.home, cache if cache and self.home in cache.parents else None),
                       lambda freed: self.refresh(f'已清理 {amount(freed)}。' if freed else '没有可以清理的缓存。'), '正在清理缓存…')

    def change(self):
        launcher = workspace.record_folder() / 'ArtArchive Preview.exe' if os.environ.get('LOCALAPPDATA') else None
        if launcher is None or not launcher.is_file():
            return self.refresh('没有找到预览启动器，请从桌面的「ArtArchive Preview」快捷方式打开后再试。')
        subprocess.Popen([str(launcher), '--storage'])
        self.refresh('在弹出的窗口中选择磁盘。新位置在下次打开预览版时生效：预览版的配置和确认记录会一起搬过去，程序缓存会重新从 pCloud 取得。')
