"""Skill management panel of the style library: versions, update state, series covered, install and sync."""
import os
import tkinter as tk
from tkinter import ttk

from desktop import drive, skills, theme
from desktop.style import brief, creation, layers, model

FONT = 'Microsoft YaHei UI'
MARK = {'current': '●', 'outdated': '◐', 'missing': '○', 'modified': '!', 'foreign': '!', 'absent': '–'}


def text(parent, value='', size=10, color=None, bold=False, **kw):
    return tk.Label(parent, text=value, anchor='w', justify='left', bg=parent.cget('bg'), fg=color or theme.p.text,
                    font=(FONT, size, 'bold') if bold else (FONT, size), **kw)


class SkillPanel(tk.Toplevel):
    def __init__(self, desk):
        super().__init__(desk.frame.winfo_toplevel())
        self.desk = desk
        self.title('ArtArchive · Skill 管理')
        self.geometry(f'980x{min(860, self.winfo_screenheight() - 90)}')
        self.transient(desk.frame.winfo_toplevel())
        self.configure(bg=theme.p.bg)
        self.body = tk.Frame(self, bg=theme.p.bg, padx=28, pady=22)
        self.body.pack(fill='both', expand=True)
        self.role = tk.StringVar()
        self.note = tk.StringVar()
        self.bind('<Escape>', lambda _: self.destroy())
        self.refresh()

    def refresh(self, message=''):
        archive, chosen = self.desk.archive, self.desk.series.get()
        def load():
            series = []
            for name in model.series_names(archive) if archive else []:
                doc = brief.current(archive, name)
                series.append((name, doc))
            members = model.family(archive, chosen) if archive else []
            roles = [r for r in drive.role_dirs(archive) if r.split('/', 1)[0] in members] if archive else []
            self.tiers = layers.read(archive) if archive else None
            return skills.overview(), series, roles
        def loaded(value):                 # the status line is released even when this window was closed meanwhile
            self.desk.app.status.set(message or 'Skill 状态已检查')
            self.draw(*value, message)
        self.desk.work(load, loaded, '正在检查 Skill 状态…')

    def draw(self, rows, series, roles, message=''):
        if not self.winfo_exists():
            return
        for child in self.body.winfo_children():
            child.destroy()
        body = self.body
        text(body, 'Skill 管理', 18, bold=True).pack(anchor='w')
        text(body, '技能包只包含固定的分析与创作流程；具体规范每次从风格库读取，不随技能包分发。', 10, theme.p.muted).pack(anchor='w', pady=(2, 14))

        table = tk.Frame(body, bg=theme.p.panel, padx=20, pady=14)
        table.pack(fill='x')
        for column, (title, width) in enumerate((('技能', 34), ('版本', 8), ('Claude Code', 22), ('Codex', 22))):
            text(table, title, 9, theme.p.muted, width=width).grid(row=0, column=column, sticky='w', pady=(0, 6))
        names = list(dict.fromkeys(r['skill'] for r in rows))
        for line, name in enumerate(names, 1):
            mine = [r for r in rows if r['skill'] == name]
            cell = tk.Frame(table, bg=theme.p.panel)
            cell.grid(row=line, column=0, sticky='w', pady=5)
            text(cell, name, 11, bold=True).pack(anchor='w')
            text(cell, mine[0]['purpose'], 9, theme.p.muted).pack(anchor='w')
            text(table, mine[0]['version'], 10).grid(row=line, column=1, sticky='w')
            for column, agent in ((2, 'claude'), (3, 'codex')):
                row = next(r for r in mine if r['agent'] == agent)
                tail = f"（{row['installed']}）" if row['installed'] and row['state'] != 'current' else ''
                color = theme.p.soft if row['state'] == 'current' else theme.p.muted if row['state'] == 'absent' else theme.p.text
                text(table, f"{MARK[row['state']]} {row['state_title']}{tail}", 10, color).grid(row=line, column=column, sticky='w')
        actions = tk.Frame(body, bg=theme.p.bg)
        actions.pack(fill='x', pady=(12, 0))
        pending = [r for r in rows if r['state'] in ('missing', 'outdated')]
        blocked = [r for r in rows if r['state'] in ('modified', 'foreign')]
        self.desk.make_button(actions, '一键安装并同步' if pending else '重新检查', self.sync if pending else self.refresh, bool(pending)).pack(side='left')
        if blocked:
            self.desk.make_button(actions, '覆盖本机改动', lambda: self.sync(True)).pack(side='left', padx=(8, 0))
        auto = self.desk.app.store.pref().get('skills') == 'on'
        self.desk.make_button(actions, '这台电脑：已启用，自动更新' if auto else '这台电脑：未启用', self.toggle_auto).pack(side='left', padx=(8, 0))
        present = next((r['folder'].parent for r in rows if r['state'] != 'absent'), None)
        if present is not None and hasattr(os, 'startfile'):
            self.desk.make_button(actions, '打开技能文件夹', lambda: os.startfile(present) if present.is_dir() else None).pack(side='left', padx=(8, 0))
        summary = message or ('两个工具都已是最新版本。' if not pending and not blocked else
                              '在这台电脑启用后，每次启动 ArtArchive 会为本机的 Codex 和 Claude Code 安装或更新技能；你改动过的技能不会被覆盖。每台电脑单独启用。')
        text(body, summary, 10, theme.p.soft if message else theme.p.muted, wraplength=900).pack(anchor='w', pady=(10, 0))

        text(body, '适用系列', 13, bold=True).pack(anchor='w', pady=(22, 8))
        listing = tk.Frame(body, bg=theme.p.panel, padx=20, pady=12)
        listing.pack(fill='x')
        if not series:
            text(listing, '还没有找到系列。', 10, theme.p.muted).pack(anchor='w')
        for name, doc in series:
            row = tk.Frame(listing, bg=theme.p.panel)
            row.pack(fill='x', pady=3)
            text(row, name, 11, bold=True, width=18).pack(side='left')
            if doc:
                c = doc['counts']
                state = (f"可用 · {c['rules']} 条规范 · {c['experience']} 条已采用的本人意见 · {len(doc['exemplars'])} 件作品 · "
                         f"{'风格分析' if doc['source'] == 'analysis' else '内置目录'} · 更新于 {doc['generated_at'][:10]}")
            else:
                state = '尚未整理：在风格库中选择这个系列并点「重新整理」后即可使用'
            meta = layers.series_meta(self.tiers, name)
            kinds = list(self.tiers['disciplines'])
            following = kinds[(kinds.index(meta['discipline']) + 1) % len(kinds)]
            self.desk.make_button(row, self.tiers['disciplines'][meta['discipline']]['title'],
                                  lambda n=name, d=following: self.set_series(n, discipline=d)).pack(side='left', padx=(0, 6))
            company = meta['ownership'] == 'company'
            self.desk.make_button(row, '公司项目' if company else '私人项目',
                                  lambda n=name, c=company: self.set_series(n, ownership='private' if c else 'company')).pack(side='left', padx=(0, 10))
            text(row, state, 10, None if doc else theme.p.muted).pack(side='left')
        stated = self.tiers['rules'] if self.tiers else []
        count = lambda layer: sum(r['layer'] == layer for r in stated)
        text(body, f"规则层级：个人通用 {count('personal')} 条 → 业务类型 {count('discipline')} 条 → 系列 {count('series')} 条 → 单个角色或资产 {count('item')} 条"
                   '（本人口述，由技能记录）。点系列旁的按钮可更改业务类型和归属；公司项目不会生成带出本机的任务包。', 9, theme.p.muted, wraplength=900).pack(anchor='w', pady=(6, 0))
        text(body, '新增系列不需要改技能包：在角色创作档案中建立系列文件夹并整理意见后，技能会自动读到。', 9, theme.p.muted).pack(anchor='w', pady=(6, 0))

        text(body, '云端环境：创作任务包', 13, bold=True).pack(anchor='w', pady=(22, 8))
        cloud = tk.Frame(body, bg=theme.p.panel, padx=20, pady=14)
        cloud.pack(fill='x')
        text(cloud, '本机的 Codex 和 Claude Code 直接读取风格库，不需要任务包。云端环境读不到 pCloud，'
                    '需要一份经你生成的副本：包含该角色适用的规范、缩小的参考图和两个技能。', 10, theme.p.muted, wraplength=880).pack(anchor='w')
        line = tk.Frame(cloud, bg=theme.p.panel)
        line.pack(anchor='w', pady=(10, 0))
        text(line, self.desk.series.get(), 10, bold=True).pack(side='left', padx=(0, 10))
        names = [r.split('/', 1)[1] for r in roles]
        self.paths = {r.split('/', 1)[1]: r for r in roles}        # the library may hold roles of several series
        if names and self.role.get() not in names:
            self.role.set(names[0])
        ttk.Combobox(line, textvariable=self.role, values=names, width=22, state='readonly', style='Studio.TCombobox').pack(side='left')
        self.desk.make_button(line, '生成创作任务包', self.make_pack, False).pack(side='left', padx=(10, 0))

    def sync(self, force=False):
        self.desk.app.store.set_pref('skills', 'on')      # pressing install is the owner's confirmation for this computer
        def run():
            changed, skipped = skills.sync(force=force)
            done = f'已为 {len({a for _, a in changed})} 个工具安装或更新 {len(changed)} 项技能。' if changed else '没有需要安装的技能。'
            tail = f' {len(skipped)} 项因本机改动过而没有覆盖。' if skipped else ''
            return done + tail + ' 重新打开 Codex 或 Claude Code 后生效。'
        self.desk.work(run, self.refresh, '正在安装技能…')

    def set_series(self, name, **change):
        archive = self.desk.archive
        self.desk.work(lambda: layers.set_series(archive, name, **change) and '', lambda _: (self.refresh(), self.desk.changed('已更新系列设置')), '正在保存…')

    def toggle_auto(self):
        store = self.desk.app.store
        if store.pref().get('skills') == 'on':
            store.set_pref('skills', 'off')
            self.refresh()
        else:
            self.sync()

    def make_pack(self):
        role = self.paths.get(self.role.get(), f'{self.desk.series.get()}/{self.role.get()}')
        archive = self.desk.archive
        def run():
            return creation.make_pack(archive, role)
        def done(folder):
            if hasattr(os, 'startfile'):
                os.startfile(folder)
            self.refresh(f'已生成创作任务包：{folder.name}。把整个文件夹交给云端环境即可。')
        if self.role.get():
            self.desk.work(run, done, '正在生成创作任务包（只写入缩小副本）…')
