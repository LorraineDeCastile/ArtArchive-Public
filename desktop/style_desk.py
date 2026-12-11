"""Style library page. It opens on the art bible overview (desktop.style_bible_view); the nine dimensions,
the full comment table, rule text and versions are the detail page built here. Logic lives in desktop.style."""
from pathlib import Path
from queue import Queue, Empty
from threading import Thread
import json
import os
import shutil
import subprocess
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from PIL import Image, ImageTk

from desktop import drive, preview, theme
from desktop.style import analysis, bible, brief, collect, layers, model, rules, storage
from desktop.style_bible_view import BibleView

FONT = 'Microsoft YaHei UI'
BADGE = {'verified': '✓ 已核实采用', 'confirmed': '● 本人确认', 'unverified': '○ 待确认'}
FILTERS = ('全部意见', '反复提出', '已确立', '待确认')
EXTRA = (('other', '其他未分类意见'), ('exemplars', '代表作'), ('versions', '规范版本'))
NAV = {'decisions': '反复要求与有效设计决策'}
IMAGES = ('.png', '.jpg', '.jpeg', '.webp', '.bmp', '.tif', '.tiff', '.psd')


def label(parent, text='', color=None, size=10, bold=False, **kw):
    return tk.Label(parent, text=text, anchor='w', bg=parent.cget('bg'), fg=color or theme.p.text,
                    font=(FONT, size, 'bold') if bold else (FONT, size), **kw)


def enable(widget, on, primary=False):
    """Disabled buttons turn neutral so an unavailable action never looks like the main action."""
    widget.configure(state='normal' if on else 'disabled', cursor='hand2' if on else 'arrow',
                     bg=theme.p.accent if primary and on else theme.p.field)


def button(parent, text, action, primary=False):
    return tk.Button(parent, text=text, command=action, relief='flat', bd=0, padx=11, pady=5, cursor='hand2',
                     bg=theme.p.accent if primary else theme.p.field, fg=theme.p.on_accent if primary else theme.p.text,
                     activebackground=theme.p.selected, activeforeground=theme.p.soft,
                     disabledforeground=theme.p.muted)


class StyleDesk:
    def __init__(self, app):
        self.app = app
        self.archive = None
        self.series = tk.StringVar()
        self.filter = tk.StringVar(value=FILTERS[0])
        self.key = model.DIMENSIONS[0][0]
        self.text = ''
        self.doc = None
        self.book = None
        self.exemplar_rows = []
        self.suggested = []
        self.real = False
        self.findings = None
        self.analysis_state = dict(pack=None, running=False, comments=0, works=0, pairs=0, codex=False)
        self.refused = None
        self.versions = []
        self.mode = 'home'
        self.make_button = button
        self.rows = {}
        self.photo = None
        self.jobs = Queue()
        self.frame = tk.Frame(app.body, bg=theme.p.bg)
        self.frame.pack(fill='both', expand=True)
        self.build()
        self.poll()
        self.work(self.find_archive, self.archive_found)
        self.frame.after(4000, self.watch)

    # ---- plumbing -------------------------------------------------------------------------------
    def live(self):
        return bool(self.frame.winfo_exists())

    def render(self):
        pass  # the cloud index does not affect this page

    def work(self, fn, done, busy='正在读取…'):
        self.app.status.set(busy)
        def run():
            try:
                self.jobs.put((done, fn(), None))
            except (ValueError, OSError) as exc:
                self.jobs.put((None, None, str(exc)))
            except Exception:
                self.jobs.put((None, None, '操作未完成，风格库没有被修改。'))
        Thread(target=run, daemon=True).start()

    def poll(self):
        if not self.live():
            return
        for _ in range(12):  # thumbnails arrive in bursts
            try:
                done, value, error = self.jobs.get_nowait()
            except Empty:
                break
            if error:
                self.app.status.set(error)
            elif done:
                done(value)
        self.frame.after(60, self.poll)

    # ---- layout ---------------------------------------------------------------------------------
    def build(self):
        bar = tk.Frame(self.frame, bg=theme.p.panel, padx=9, pady=6)
        bar.pack(fill='x')
        button(bar, '←  返回创作档案', lambda: self.app.go(self.app.home_page)).pack(side='left')
        label(bar, '系列风格库', size=13, bold=True).pack(side='left', padx=(14, 10))
        self.picker = ttk.Combobox(bar, textvariable=self.series, width=16, state='readonly', style='Studio.TCombobox')
        self.picker.pack(side='left')
        self.picker.bind('<<ComboboxSelected>>', lambda _: self.open_series())
        self.shared = label(bar, '', theme.p.muted, 9)
        self.shared.pack(side='left', padx=8)
        self.app.theme_picker(bar).pack(side='right', padx=3)
        button(bar, '打开风格库文件夹', self.open_folder).pack(side='right', padx=4)
        button(bar, 'Skill 管理', self.open_skills).pack(side='right', padx=4)
        button(bar, '对话学习资料', self.open_material).pack(side='right', padx=4)
        if self.app.is_preview:
            button(bar, '储存位置', self.open_storage).pack(side='right', padx=4)
        self.organize_button = button(bar, '重新整理', self.organize)
        self.organize_button.pack(side='right', padx=4)
        self.tabs = {}
        self.source_button = button(bar, '', self.switch_source)
        if self.app.is_preview and os.environ.get('ARTARCHIVE_PREVIEW_SOURCE'):
            self.source_button.pack(side='right', padx=4)
        switch = tk.Frame(bar, bg=theme.p.panel)
        switch.pack(side='left', padx=18)
        for mode, title in (('home', '设定集总览'), ('detail', '详细资料')):
            self.tabs[mode] = button(switch, title, lambda mode=mode: self.show(mode))
            self.tabs[mode].pack(side='left', padx=(0, 2))

        self.skill_offer = None
        if self.app.store.pref().get('skills') is None:
            # Asked once per computer; afterwards skills install and update by themselves, or stay off.
            self.skill_offer = offer = tk.Frame(self.frame, bg=theme.p.panel, padx=18, pady=8)
            offer.pack(fill='x', pady=(1, 0))
            tk.Label(offer, text='要在这台电脑的 Codex 和 Claude Code 中启用 ArtArchive 风格技能吗？启用后自动保持最新，不会覆盖你改动过的技能。',
                     bg=theme.p.panel, fg=theme.p.text, anchor='w').pack(side='left')
            button(offer, '暂不', lambda: self.answer_skills('off')).pack(side='right', padx=4)
            button(offer, '启用', lambda: self.answer_skills('on'), True).pack(side='right', padx=4)
        self.bible = BibleView(self, self.frame)
        self.detail_frame = tk.Frame(self.frame, bg=theme.p.bg)
        panes = tk.PanedWindow(self.detail_frame, orient='horizontal', bg=theme.p.line, sashwidth=5, bd=0, showhandle=False)
        panes.pack(fill='both', expand=True)
        left = tk.Frame(panes, bg=theme.p.panel)
        center = tk.Frame(panes, bg=theme.p.bg)
        right = tk.Frame(panes, bg=theme.p.panel)
        panes.add(left, minsize=180, width=330, stretch='never')
        panes.add(center, minsize=320, stretch='always')
        panes.add(right, minsize=200, width=300, stretch='never')

        label(left, '必须统一的美术语言', theme.p.muted, 10).pack(anchor='w', padx=11, pady=(9, 4))
        self.nav = ttk.Treeview(left, columns=('count',), show='tree', selectmode='browse', style='Library.Treeview')
        self.nav.column('#0', stretch=True, minwidth=120)
        self.nav.column('count', width=54, anchor='e', stretch=False)
        self.nav.pack(fill='both', expand=True, padx=(4, 0))
        self.nav.bind('<<TreeviewSelect>>', lambda _: self.choose(True))
        label(left, '可随角色变化：' + '、'.join(model.VARIABLE), theme.p.muted, 9, wraplength=240, justify='left').pack(
            anchor='w', padx=11, pady=8)

        head = tk.Frame(center, bg=theme.p.bg, padx=14)
        head.pack(fill='x', pady=(12, 0))
        self.title = label(head, '', size=15, bold=True)
        self.title.pack(anchor='w')
        self.subtitle = label(head, '', theme.p.muted, 9)
        self.subtitle.pack(anchor='w', pady=(2, 8))

        self.rule_area = tk.Frame(center, bg=theme.p.bg, padx=14)
        self.rule_area.pack(fill='x')
        row = tk.Frame(self.rule_area, bg=theme.p.bg)
        row.pack(fill='x')
        label(row, '当前规范', theme.p.soft, 10, bold=True).pack(side='left')
        self.save_button = button(row, '保存为新版本', self.save_rules, primary=True)
        self.save_button.pack(side='right')
        self.revert_button = button(row, '放弃修改', self.show_rules)
        self.revert_button.pack(side='right', padx=6)
        self.rule = tk.Text(self.rule_area, height=8, wrap='char', bg=theme.p.field, fg=theme.p.text, bd=0, padx=10, pady=8,
                            insertbackground=theme.p.text, font=(FONT, 10), highlightthickness=1,
                            highlightbackground=theme.p.line, highlightcolor=theme.p.accent, undo=True)
        self.rule.pack(fill='x', pady=(6, 4))
        self.rule.bind('<<Modified>>', self.rule_changed)
        note = label(self.rule_area, '每条规范应注明依据。从下方意见「写入当前规范」会自动带上角色、日期和会话；也可以直接在这里修改。',
                     theme.p.muted, 9, wraplength=620, justify='left')
        note.pack(anchor='w', pady=(0, 8))
        # The note wraps to the column it is in; a fixed width was cut off in a narrower window.
        self.rule_area.bind('<Configure>', lambda event: note.configure(wraplength=max(240, event.width - 32)), add='+')

        bar2 = tk.Frame(center, bg=theme.p.bg, padx=14)
        bar2.pack(fill='x')
        self.list_title = label(bar2, '本人修改意见', theme.p.soft, 10, bold=True)
        self.list_title.pack(side='left')
        self.filter_box = ttk.Combobox(bar2, textvariable=self.filter, values=FILTERS, width=10, state='readonly',
                                       style='Studio.TCombobox')
        self.filter_box.pack(side='right')
        self.filter_box.bind('<<ComboboxSelected>>', lambda _: self.fill())
        self.add_button = button(bar2, '添加代表作…', self.add_exemplars)

        area = tk.Frame(center, bg=theme.p.bg, padx=14, pady=6)
        area.pack(fill='both', expand=True)
        self.table = ttk.Treeview(area, columns=('status', 'role', 'time'), show='tree headings', selectmode='browse')
        for name, title, width, anchor in (('#0', '意见原话', 380, 'w'), ('status', '状态', 112, 'w'),
                                           ('role', '角色', 110, 'w'), ('time', '日期', 92, 'w')):
            self.table.heading(name, text=title, anchor='w')
            self.table.column(name, width=width, minwidth=60, anchor=anchor, stretch=name == '#0')
        scroll = ttk.Scrollbar(area, command=self.table.yview, style='Studio.Vertical.TScrollbar')
        scroll.pack(side='right', fill='y')
        self.table.configure(yscrollcommand=scroll.set)
        self.table.pack(fill='both', expand=True)
        self.table.bind('<<TreeviewSelect>>', lambda _: self.inspect())
        self.table.tag_configure('group', foreground=theme.p.soft)
        self.table.tag_configure('unverified', foreground=theme.p.muted)

        label(right, '原话与依据', theme.p.muted, 10).pack(anchor='w', padx=11, pady=(9, 2))
        self.poster = tk.Label(right, bg=theme.p.panel)
        actions = tk.Frame(right, bg=theme.p.panel, padx=10, pady=10)
        actions.pack(side='bottom', fill='x')
        self.rule_button = button(actions, '写入当前规范', self.write_rule, primary=True)
        self.rule_button.pack(fill='x', pady=(6, 0), side='bottom')
        self.confirm_button = button(actions, '确认为有效经验', self.toggle_confirm)
        self.confirm_button.pack(fill='x', side='bottom')
        self.detail = tk.Text(right, wrap='char', bg=theme.p.panel, fg=theme.p.text, bd=0, padx=11, pady=6,
                              font=(FONT, 10), highlightthickness=0, state='disabled')
        self.detail.tag_configure('field', foreground=theme.p.muted, font=(FONT, 9))
        self.detail.tag_configure('quote', foreground=theme.p.text, font=(FONT, 11), spacing1=4, spacing3=8)
        self.detail.tag_configure('note', foreground=theme.p.soft, font=(FONT, 9))
        self.detail.pack(fill='both', expand=True)
        self.fill_nav()
        self.show('home')

    def show(self, mode, key=None):
        """Switch between the art bible (overview and chapters) and the detail page."""
        if mode == 'home' and self.mode == 'detail' and self.modified() and not messagebox.askyesno(
                '风格规范', '当前规范有未保存的修改，离开后将放弃这些修改。是否继续？', parent=self.frame):
            return
        self.mode = mode
        for name, tab in self.tabs.items():
            tab.configure(bg=theme.p.selected if name == mode else theme.p.field,
                          fg=theme.p.soft if name == mode else theme.p.text)
        if mode == 'detail':
            self.bible.frame.pack_forget()
            self.detail_frame.pack(fill='both', expand=True)
            if key and self.nav.exists(key):
                self.nav.selection_set(key)
        else:
            self.detail_frame.pack_forget()
            self.bible.frame.pack(fill='both', expand=True)
            self.bible.open('home')

    def restyle(self):
        self.show_tabs()
        self.bible.render()
        self.rule_changed()
        self.inspect()
        self.table.tag_configure('group', foreground=theme.p.soft)
        self.table.tag_configure('unverified', foreground=theme.p.muted)

    def show_tabs(self):
        for name, tab in self.tabs.items():
            tab.configure(bg=theme.p.selected if name == self.mode else theme.p.field,
                          fg=theme.p.soft if name == self.mode else theme.p.text)

    # ---- data -----------------------------------------------------------------------------------
    def find_archive(self):
        """The mounted archive. A preview started beside the real library reads it; every write goes to the preview folder."""
        real = preview.source() if self.app.is_preview else None
        root = real or drive.locate()
        if not root:
            raise ValueError('未找到已挂载的档案库。请先打开 pCloud Drive，再回到风格库。')
        return root, model.series_names(root), real is not None

    def archive_found(self, found):
        self.archive, names, self.real = found
        self.source_button.configure(text='数据：真实档案（只读）' if self.real else '数据：合成样例')
        self.picker.configure(values=names)
        if not names:
            self.app.status.set('角色创作档案中还没有系列文件夹')
            return
        if self.series.get() not in names:
            self.series.set(next((n for n in names if '水浒' in n), names[0]))
        self.open_series()

    def switch_source(self):
        """Preview only: the owner's archive (read only) or the synthetic sample."""
        preview.set_data_mode('sample' if self.real else 'real')
        self.doc = self.book = self.findings = None
        self.work(self.find_archive, self.archive_found, '正在切换数据来源…')

    def read(self, series):
        """Everything the pages show, read in one go off the interface thread."""
        try:
            taken = collect.absorb(self.archive, series)  # norms a series kept in a library of its own, taken in once
            if taken and not self.real:
                collect.refresh(self.archive, self.app.cloud.session['owner'], series)
        except (ValueError, OSError):
            taken = {}                                    # the page opens all the same; the next check tries again
        text = model.current_style(self.archive, series)
        doc = collect.saved(self.archive, series)
        chosen = model.exemplars(self.archive, series)
        findings = analysis.current(self.archive, series)
        layers.ingest(self.archive, model.all_series(self.archive))     # rules dictated in agent sessions
        brief.sync(self.archive, series)      # what the agent skills read; rewritten only when the library changed
        newest = next(iter(analysis.packs(self.archive, series)), None)
        state = dict(pack=None, running=self.analysis_state['running'], comments=0, works=0, pairs=0,
                     codex=bool(shutil.which('codex')))
        if newest is not None:
            pack = json.loads((newest / 'pack.json').read_bytes())
            if not findings or findings['pack'] != pack.get('created_at'):
                state.update(pack=newest, comments=len(pack['comments']), works=len(pack['works']), pairs=pack['pairs'])
        return dict(series=series, taken=taken, text=text if text is not None else model.template(series).decode('utf-8'), doc=doc,
                    exemplars=chosen, suggested=[] if chosen else model.suggested_exemplars(self.archive, series),
                    versions=model.style_versions(self.archive, series), findings=findings, state=state,
                    edited=text is not None and model.unsaved_edit(self.archive, series),
                    book=bible.build(doc, bible.decisions(self.archive, series), findings) if doc else None)

    def take(self, value):
        self.text, self.doc, self.exemplar_rows, self.versions, self.book = (
            value['text'], value['doc'], value['exemplars'], value['versions'], value['book'])
        self.suggested, self.findings, self.analysis_state = value['suggested'], value['findings'], value['state']

    def open_series(self):
        series = self.series.get()
        others = model.family(self.archive, series)[1:]
        self.shared.configure(text='与 ' + '、'.join(others) + ' 共用' if others else '')
        self.work(lambda: self.read(series), self.loaded, '正在读取 ' + series + ' 风格库…')

    def loaded(self, value):
        if value['series'] != self.series.get():
            return
        self.take(value)
        self.fill_nav()
        self.choose()
        self.bible.open('home')
        note = '；检测到您直接修改过 style.md，下次保存时会先保留这份内容' if value['edited'] else ''
        for name, count in value.get('taken', {}).items():
            note += f'；{name} 原有的规范已并入共用风格库（新增 {count} 项，重复的未再加入，原文件夹未改动）'
        where = '（只读取真实档案，所有记录保存在预览目录）' if self.real else ''
        if self.doc:
            counts = self.doc['counts']
            self.app.status.set(f"{value['series']} 风格库{where} · 已核实采用 {counts['verified']} 条 · 本人确认 {counts['confirmed']} 条 · 待确认 {counts['unverified']} 条{note}")
        elif self.real:
            self.organize()
        else:
            self.app.status.set(f"{value['series']} 风格库 · 还没有整理过修改意见，点击「重新整理」开始{note}")

    def open_storage(self, home=None):
        from desktop.storage_panel import StoragePanel
        self.storage_panel = StoragePanel(self, home)

    def answer_skills(self, choice):
        self.app.store.set_pref('skills', choice)
        self.skill_offer.destroy()
        if choice == 'on':
            from desktop import skills
            def done(result):
                changed, skipped = result
                self.app.status.set(f'已安装或更新 {len(changed)} 项技能' + (f'，{len(skipped)} 项因本机改动过而保留' if skipped else '') + '。重新打开 Codex 或 Claude Code 后生效。')
            self.work(skills.sync, done, '正在安装技能…')

    def open_material(self):
        from desktop.material_panel import MaterialPanel
        self.material_panel = MaterialPanel(self)

    def open_skills(self):
        from desktop.skill_panel import SkillPanel
        self.skill_panel = SkillPanel(self)

    # ---- style analysis with Codex --------------------------------------------------------------
    def make_pack(self):
        if not self.doc:
            return
        series, doc, works = self.series.get(), self.doc, self.exemplar_rows or self.suggested
        catalog = [dict(chapter=dim, title=phrase, guidance=guidance)
                   for dim, points in bible.POINTS.items() for _, _, phrase, guidance in points]
        def run():
            folder = analysis.make_pack(self.archive, series, doc, works, bible.CHAPTERS, catalog)
            return folder
        def done(folder):
            self.copy_prompt(quiet=True)
            self.changed('任务包已生成，那句话已复制。在 Codex 中打开任务包文件夹并粘贴发送即可')
            if hasattr(os, 'startfile'):
                os.startfile(folder)
        self.work(run, done, '正在生成风格分析任务包（只读取缩小副本，不改动原图）…')

    def open_pack(self):
        folder = self.analysis_state['pack']
        if folder and hasattr(os, 'startfile'):
            os.startfile(folder)

    def copy_prompt(self, quiet=False):
        self.frame.clipboard_clear()
        self.frame.clipboard_append(analysis.PROMPT)
        if not quiet:
            self.app.status.set('已复制：' + analysis.PROMPT)

    def run_codex(self):
        """Hand the pack to the Codex command line already signed in on this computer, when there is one."""
        folder, program = self.analysis_state['pack'], shutil.which('codex')
        if not folder or not program or self.analysis_state['running']:
            return
        self.analysis_state['running'] = True
        self.bible.render()
        def run():
            try:
                done = subprocess.run([program, 'exec', '--skip-git-repo-check', '--full-auto', analysis.PROMPT], cwd=folder,
                                      stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                      timeout=3600, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                return done.returncode == 0
            except (OSError, subprocess.SubprocessError):
                return False
        def done(ok):
            self.analysis_state['running'] = False
            if ok and analysis.pending_result(folder):
                self.take_result(folder)
            else:
                self.bible.render()
                self.app.status.set('Codex 没有完成分析。请在 Codex 中打开任务包文件夹，粘贴已复制的那句话')
                self.copy_prompt(quiet=True)
        self.work(run, done, 'Codex 正在分析你的作品和修改记录，可能需要几分钟…')

    def take_result(self, folder):
        series = self.series.get()
        def run():
            try:
                doc = analysis.import_result(self.archive, series, folder, bible.CHAPTERS)
            except ValueError:
                self.refused = storage.file_hash(analysis.pending_result(folder)) if analysis.pending_result(folder) else None
                raise
            tail = f"，另有 {doc['dropped']} 处引用不在任务包内，已忽略" if doc['dropped'] else ''
            return f"已读取 Codex 的分析：{len(doc['rules'])} 条规范草稿、{len(doc['conflicts'])} 处矛盾{tail}"
        self.work(run, self.changed, '正在核对并读取 Codex 的分析结果…')

    def watch(self):
        """While a pack is out, look for Codex's result now and then and take it in without being asked."""
        if not self.live():
            return
        folder, series, archive = self.analysis_state['pack'], self.series.get(), self.archive
        if folder and not self.analysis_state['running']:
            def look():
                try:
                    path = analysis.pending_result(folder)
                    if path is not None and storage.file_hash(path) != self.refused:
                        self.jobs.put((lambda _: self.take_result(folder) if (archive, series) == (self.archive, self.series.get()) else None, None, None))
                except OSError:
                    pass
            Thread(target=look, daemon=True).start()
        self.frame.after(4000, self.watch)

    def items(self, key):
        if not self.doc:
            return []
        return self.doc['other'] if key == 'other' else self.doc['dimensions'][key]['items']

    def fill_nav(self):
        selected = self.key
        self.nav.delete(*self.nav.get_children())
        for n, (key, title) in enumerate(model.DIMENSIONS, 1):
            items = self.items(key)
            done = sum(q['adoption'] != 'unverified' for q in items)
            self.nav.insert('', 'end', iid=key, text=f' {n}  {NAV.get(key, title)}', values=(f'{done}/{len(items)}' if items else '',))
        self.nav.insert('', 'end', iid='-', text='', values=('',))
        counts = dict(other=len(self.items('other')), exemplars=len(getattr(self, 'exemplar_rows', [])),
                      versions=len(getattr(self, 'versions', [])))
        for key, title in EXTRA:
            self.nav.insert('', 'end', iid=key, text=' ' + title, values=(counts[key] or '',))
        self.nav.selection_set(selected)

    def choose(self, clicked=False):
        picked = next(iter(self.nav.selection()), self.key)
        if picked == '-':
            self.nav.selection_set(self.key)
            return
        if clicked and picked == self.key:
            return
        if picked != self.key and self.modified() and not messagebox.askyesno(
                '风格规范', '当前规范有未保存的修改，离开后将放弃这些修改。是否继续？', parent=self.frame):
            self.nav.selection_set(self.key)
            return
        self.key = picked
        titles = dict(model.DIMENSIONS) | dict(EXTRA)
        self.title.configure(text=titles[self.key])
        dimension = self.key in dict(model.DIMENSIONS)
        if dimension:
            self.rule_area.pack(fill='x', after=self.title.master)
            self.show_rules()
        else:
            self.rule_area.pack_forget()
        self.fill()

    # ---- rules ----------------------------------------------------------------------------------
    def show_rules(self):
        self.rule.delete('1.0', 'end')
        self.rule.insert('1.0', rules.sections(self.text)[self.key])
        self.rule.edit_reset()
        self.rule.edit_modified(False)
        self.rule_changed()

    def modified(self):
        return (self.key in dict(model.DIMENSIONS) and self.rule.winfo_ismapped()
                and self.rule.get('1.0', 'end').strip() != rules.sections(self.text)[self.key])

    def rule_changed(self, _=None):
        self.rule.edit_modified(False)
        enable(self.save_button, self.modified(), True)
        enable(self.revert_button, self.modified())

    def save_rules(self):
        series, key, body = self.series.get(), self.key, self.rule.get('1.0', 'end')
        def save():
            rules.save_section(self.archive, series, key, body)
            return '已保存为新版本，之前的内容保留在「规范版本」中'
        self.work(save, self.changed, '正在保存规范…')

    def changed(self, message):
        self.pending_message = message
        series = self.series.get()
        def show(value):
            if value['series'] != self.series.get():
                return
            self.take(value)
            self.bible.render()
            selected = next(iter(self.table.selection()), '')
            self.fill_nav()
            if self.key in dict(model.DIMENSIONS):
                self.show_rules()
            self.fill(selected)
            self.app.status.set(self.pending_message)
        self.work(lambda: self.read(series), show, message)

    # ---- comments, exemplars, versions ----------------------------------------------------------
    def fill(self, keep=''):
        self.table.delete(*self.table.get_children())
        self.rows = {}
        self.add_button.pack_forget()
        self.filter_box.pack_forget()
        heads = {'exemplars': ('文件', '', '角色', ''), 'versions': ('版本', '', '', '保存日期')}.get(self.key, ('意见原话', '状态', '角色', '日期'))
        for name, title in zip(('#0', 'status', 'role', 'time'), heads):
            self.table.heading(name, text=title, anchor='w')
        if self.key == 'exemplars':
            self.list_title.configure(text='代表作（只记录位置和摘要，不复制图片）')
            self.add_button.pack(side='right')
            self.subtitle.configure(text='代表这个系列风格的作品。任务包会从这里挑选缩小后的参考图。')
            for n, item in enumerate(self.exemplar_rows):
                iid = f'e{n}'
                self.rows[iid] = dict(kind='exemplar', **item)
                self.table.insert('', 'end', iid=iid, text=item['path'].split('/')[-1], values=('', model.work_role(item['path']) or item['path'].split('/')[-2], ''))
        elif self.key == 'versions':
            self.list_title.configure(text='规范版本（每次保存都会保留，可随时查看）')
            self.subtitle.configure(text='包括您直接在 style.md 中手动修改的内容。')
            for name in reversed(self.versions):
                stamp = name.split('-')[0]
                self.rows[name] = dict(kind='version', name=name)
                self.table.insert('', 'end', iid=name, text='风格规范 ' + name.split('-', 1)[1][:8],
                                  values=('', '', f'{stamp[:4]}-{stamp[4:6]}-{stamp[6:8]}'))
        else:
            self.filter_box.pack(side='right')
            self.list_title.configure(text='本人修改意见')
            items = self.items(self.key)
            done = sum(q['adoption'] != 'unverified' for q in items)
            self.subtitle.configure(text=f'共 {len(items)} 条本人意见 · 已确立 {done} 条 · 待确认 {len(items) - done} 条'
                                    if items else '还没有归入这一项的意见。点击右上角「重新整理」读取已归档的修改记录。')
            mode = self.filter.get()
            keep_item = lambda q: mode in FILTERS[:2] or (q['adoption'] != 'unverified') == (mode == '已确立')
            grouped = set()
            if self.key != 'other' and self.doc:
                for g, group in enumerate(self.doc['dimensions'][self.key]['repeated']):
                    # A comment that matches several repeated words is listed once, under the strongest one.
                    quotes = [q for q in group['quotes'] if keep_item(q) and (q['message'], q['text']) not in grouped]
                    if len(quotes) < 2:
                        continue
                    parent = f'g{g}'
                    self.rows[parent] = dict(kind='group', **group)
                    self.table.insert('', 'end', iid=parent, open=g < 3, tags=('group',),
                                      text=f"反复提出：{group['word']}",
                                      values=(f"{group['count']} 次 · 采用 {group['adopted']}", f"{len(group['roles'])} 个角色", f"{group['sessions']} 个会话"))
                    for n, quote in enumerate(quotes):
                        self.insert_quote(parent, f'{parent}q{n}', quote)
                        grouped.add((quote['message'], quote['text']))
            if mode != '反复提出':
                for n, quote in enumerate(items):
                    if keep_item(quote) and (quote['message'], quote['text']) not in grouped:
                        self.insert_quote('', f'q{n}', quote)
        if keep and self.table.exists(keep):
            self.table.selection_set(keep)
            self.table.see(keep)
        self.inspect()

    def insert_quote(self, parent, iid, quote):
        self.rows[iid] = dict(kind='quote', **quote)
        self.table.insert(parent, 'end', iid=iid, text=quote['text'].replace('\n', ' '), tags=(quote['adoption'],),
                          values=(BADGE[quote['adoption']], quote['role'].split('/')[-1], (quote['time'] or '')[:10]))

    def inspect(self):
        row = self.rows.get(next(iter(self.table.selection()), ''))
        self.poster.pack_forget()
        self.poster.configure(image='')
        self.photo = None
        lines = []
        confirm = rule = False
        if not row:
            lines = [('note', '选择一条意见，查看原话、来源会话和采用情况。\n\n只有「已核实采用」或经您确认的意见才能写入风格规范；AI 的回复和未采用的方案不会出现在这里。')]
        elif row['kind'] == 'quote':
            lines = [('quote', row['text'] + '\n'), ('field', '状态\n'), ('', BADGE[row['adoption']] + '\n\n'),
                     ('field', '角色\n'), ('', row['role'] + '\n\n'), ('field', '来源类型\n'), ('', row['author'] + '\n\n'),
                     ('field', '时间\n'), ('', (row['time'] or '未记录') + '\n\n'),
                     ('field', '会话\n'), ('', (row['session'] or '未记录') + (f"　第 {row['line']} 行" if row.get('line') else '') + '\n')]
            if row['adoption'] == 'verified':
                lines.append(('note', '\n这条意见对应的修改已在当前作品中核实保留。'))
            confirm = row['adoption'] != 'verified'
            rule = self.key in dict(model.DIMENSIONS) and row['adoption'] != 'unverified'
            self.confirm_button.configure(text='取消确认' if row['adoption'] == 'confirmed' else '确认为有效经验')
        elif row['kind'] == 'group':
            lines = [('quote', f"反复提出：{row['word']}\n"),
                     ('', f"共 {row['count']} 次，出现在 {row['sessions']} 个会话、{len(row['roles'])} 个角色中，其中 {row['adopted']} 次已确立。\n\n"),
                     ('field', '涉及角色\n'), ('', '、'.join(r.split('/')[-1] for r in row['roles']) + '\n\n'),
                     ('note', '反复出现的要求通常代表稳定的个人风格。展开后选择具体的一条，确认后可写入规范。')]
        elif row['kind'] == 'exemplar':
            lines = [('quote', row['path'].split('/')[-1] + '\n'), ('field', '位置\n'), ('', row['path'] + '\n\n'),
                     ('field', '大小\n'), ('', f"{row['bytes'] / 1048576:.1f} MB\n\n"), ('field', '内容摘要\n'), ('', row['sha256'][:16] + '…\n')]
            self.show_image(self.archive / row['path'])
        elif row['kind'] == 'version':
            try:
                body = storage.read_document(self.archive, [*model.library(self.archive, self.series.get()), 'versions', 'style', row['name']])
                lines = [('field', row['name'] + '\n\n'), ('', (body or b'').decode('utf-8', 'replace'))]
            except (ValueError, OSError) as exc:
                lines = [('note', str(exc))]
        self.detail.configure(state='normal')
        self.detail.delete('1.0', 'end')
        for tag, text in lines:
            self.detail.insert('end', text, tag)
        self.detail.configure(state='disabled')
        enable(self.confirm_button, confirm)
        enable(self.rule_button, rule, True)

    def show_image(self, path):
        try:
            with Image.open(path) as image:
                image.thumbnail((276, 276))
                self.photo = ImageTk.PhotoImage(image.convert('RGB'))
        except (OSError, ValueError):
            return
        self.poster.configure(image=self.photo)
        self.poster.pack(before=self.detail, pady=(4, 6))

    def selected_quote(self):
        iid = next(iter(self.table.selection()), '')
        row = self.rows.get(iid)
        return (iid, row) if row and row['kind'] == 'quote' else (iid, None)

    def toggle_confirm(self):
        iid, row = self.selected_quote()
        if not row:
            return
        series, value = self.series.get(), row['adoption'] != 'confirmed'
        owner = self.app.cloud.session['owner']
        def save():
            rules.set_confirmed(self.archive, series, row['message'], value)
            collect.refresh(self.archive, owner, series)
            return '已确认为有效经验，可以写入规范' if value else '已取消确认'
        self.work(save, self.changed, '正在记录您的确认…')

    def write_rule(self):
        iid, row = self.selected_quote()
        if not row:
            return
        if self.modified():
            messagebox.showinfo('风格规范', '请先保存或放弃当前规范中的修改。', parent=self.frame)
            return
        series, key = self.series.get(), self.key
        def save():
            added = rules.add_rule(self.archive, series, key, row)
            return '已写入当前规范，并保存为新版本' if added else '这条意见已经在当前规范中'
        self.work(save, self.changed, '正在写入规范…')

    def organize(self):
        if not self.archive:
            return
        series = self.series.get()
        owner = None if self.real else self.app.cloud.session['owner']   # the preview has no real account
        def run():
            doc, skipped = collect.refresh(self.archive, owner, series)
            total = sum(doc['counts'].values())
            tail = f'；{len(skipped)} 个角色的归档位置需要先确认' if skipped else ''
            if not total and not doc['other']:
                return '没有找到已归档的本人修改意见。美术会话会在产生它的电脑上自动关联和整理；也可以在「高级设置」里手动关联' + tail
            return f"已整理 {total + len(doc['other'])} 条本人意见 · 已确立 {doc['counts']['verified'] + doc['counts']['confirmed']} 条" + tail
        self.work(run, self.changed, '正在整理本人修改意见（只读取已归档的本人发言）…')

    def add_exemplars(self):
        start = self.archive / drive.ROLES / self.series.get()
        files = filedialog.askopenfilenames(parent=self.frame, title='选择代表作', initialdir=str(start),
                                            filetypes=[('图片与 PSD', ' '.join('*' + e for e in IMAGES))])
        if not files:
            return
        series = self.series.get()
        current = [item['path'] for item in self.exemplar_rows]
        notes = {item['path']: item.get('note', '') for item in self.exemplar_rows}
        def save():
            added = []
            for file in files:
                try:
                    rel = Path(file).resolve().relative_to(Path(self.archive).resolve()).as_posix()
                except ValueError:
                    raise ValueError('代表作只能从档案库的角色创作档案或参考素材中选择')
                if rel not in current and rel not in added:
                    added.append(rel)
            model.ensure_library(self.archive, series)
            model.set_exemplars(self.archive, series, current + added, notes)
            return f'已添加 {len(added)} 件代表作（只记录位置和摘要）'
        self.work(save, self.changed, '正在记录代表作…')

    def open_folder(self):
        if not self.archive:
            return
        folder = storage.home(self.archive) / storage.STYLE_ROOT / self.series.get()
        if not folder.is_dir():
            self.app.status.set('这个系列的风格库还没有内容，保存规范或整理意见后会自动建立')
        elif hasattr(os, 'startfile'):
            os.startfile(folder)
