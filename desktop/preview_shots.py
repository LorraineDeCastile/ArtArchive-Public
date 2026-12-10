"""Real screenshots of the running app in preview mode (synthetic archive, offline).

  python -m desktop.preview_shots OUT_DIR

Starts the same Studio window the preview runs, clicks through the pages the owner reviews, and saves PNGs.
Used by the Windows build so every visual stage can be shown before any release.
"""
from pathlib import Path
import json
import os
import sys
import time
import tkinter as tk


def main(out):
    os.environ['ARTARCHIVE_PROFILE'] = 'preview'
    from PIL import ImageGrab
    from desktop import preview, theme
    from desktop.cloud import Cloud
    from desktop.store import Store
    from desktop.ui import Studio, STYLE_PAGE
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    preview.archive()
    root = tk.Tk()
    store = preview.store(Store)
    from desktop import skills
    home = preview.base() / 'shot-home'
    for name in ('.claude', '.codex'):
        (home / name).mkdir(parents=True, exist_ok=True)
    real_agents = skills.agents
    skills.agents = lambda _=None: real_agents(home)
    app = Studio(root, Cloud(store, client=preview.Offline()), online=False)
    root.geometry('1360x860+0+0')
    shots = []

    def pump(seconds=1.2):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            root.update()
            time.sleep(.02)

    def shot(name, title, window=None):
        window = window or root
        window.lift()
        window.attributes('-topmost', True)
        pump(.5)
        x, y, w, h = window.winfo_rootx(), window.winfo_rooty(), window.winfo_width(), window.winfo_height()
        ImageGrab.grab(bbox=(x, y, x + w, y + h)).save(out / f'{name}.png')
        shots.append(dict(file=f'{name}.png', title=title))

    pump(4)
    shot('01-作品总览', '预览版主界面：作品总览（合成样例）')
    app.go(STYLE_PAGE)
    pump(3.5)
    desk = app.desk
    book = desk.bible

    def down(fraction):
        book.canvas.yview_moveto(fraction)
        pump(1.2)

    shot('02-设定集总览-代表作', '设定集总览：代表作品随窗口宽度排列，顶部只显示待确认数量')
    down(.3)
    shot('03-设定集总览-核心美术规范', '核心美术规范：由 Codex 风格分析整理；没有系列规范的章节缩成小卡片')
    down(1)
    shot('04-设定集总览-等你确认', '首页末尾的「等你确认」：只有存在矛盾、歧义或缺乏采用依据的内容')
    book.open('chapter', 'face')
    pump(2.5)
    shot('05-规范详情-适用与例外', '规范详情：每条规范写明适用条件和例外，硬汉的面相要求不套用到俊美角色')
    book.open('chapter', 'other')
    pump(2.5)
    shot('06-规范详情-目录之外的发现', '目录之外的发现：Codex 从作品和修改记录中发现的经验，缺乏采用依据的先问你')
    rule = next(r for c in desk.book['chapters'] for r in c['rules'] if r['pairs'])
    pair = rule['pairs'][0]
    book.compare(dict(sheet=pair['sheet'], pair=pair, role=pair['role']))
    pump(3)
    viewer = book.viewer
    viewer.geometry('1180x780+90+40')
    pump(1)
    shot('07-修改前后-滑动对比', '修改前后对比：拖动中间的分隔线滑动对比', viewer)
    viewer.switch('side')
    pump(.6)
    viewer.scale(2.4)
    pump(1)
    shot('08-修改前后-并排同步放大', '修改前后对比：并排显示，两侧同步缩放和移动，可局部放大', viewer)
    viewer.destroy()
    pump(.5)
    from desktop.style import analysis, bible
    analysis.make_pack(desk.archive, preview.SERIES, desk.doc, desk.exemplar_rows, bible.CHAPTERS, [])
    desk.changed('任务包已生成')
    book.open('home')
    pump(2.5)
    down(.2)
    shot('09-风格分析任务包', '生成风格分析任务包后：在 Codex 中打开文件夹并发送一句话，结果自动读回')
    app.show_notes()
    pump(1)
    app.notes_window.geometry('760x560+200+80')
    pump(.6)
    shot('15-更新记录', '更新记录：软件内显示当前版本和每个版本的变化', app.notes_window)
    app.notes_window.destroy()
    pump(.4)
    desk.open_skills()
    pump(2.5)
    panel = desk.skill_panel
    panel.geometry('980x860+120+10')
    pump(.8)
    shot('10-Skill管理-安装前', 'Skill 管理：两个技能包的版本，以及本机 Codex 和 Claude Code 的安装状态', panel)
    panel.sync()
    pump(3)
    shot('11-Skill管理-安装后', 'Skill 管理：一键安装并同步之后；下方是适用系列和云端用的创作任务包', panel)
    panel.destroy()
    pump(.5)
    # The storage panel, on a synthetic ArtArchive folder shaped like the one on a data disk.
    home = out.parent / 'storage-sample' / 'ArtArchive'
    for name, size in (('Preview/user/components/ArtArchive.exe', 96), ('Preview/user/preview/cache/thumbs.bin', 22),
                       ('Preview/user/preview/profile/settings.json', 1), ('Dev/venv/Lib/site-packages.bin', 38),
                       ('Cache/pip/wheels.bin', 17), ('Publish/readme.txt', 0), ('Temp/extract.tmp', 6), ('Skills/readme.txt', 0)):
        (home / name).parent.mkdir(parents=True, exist_ok=True)
        with (home / name).open('wb') as handle:
            handle.truncate(size * 1024 ** 2)
    desk.open_storage(home)
    pump(2)
    desk.storage_panel.geometry('900x720+140+30')
    pump(.8)
    shot('14-储存位置', '储存位置：这台电脑上的统一文件夹、各部分占用，以及打开目录、更换磁盘、安全清理缓存', desk.storage_panel)
    desk.storage_panel.destroy()
    pump(.5)
    desk.show('detail', 'depth')
    pump(1.5)
    shot('12-详细资料-九个维度', '详细资料页：九个维度、全部历史意见与规范文字（二级页面）')
    desk.show('home')
    app.choose_theme('奶油樱粉')
    pump(2.5)
    down(.3)
    shot('13-核心美术规范-奶油樱粉主题', '核心美术规范：奶油樱粉主题')
    app.choose_theme(theme.DEFAULT)
    (out / 'shots.json').write_text(json.dumps(shots, ensure_ascii=False, indent=1), encoding='utf-8')
    root.destroy()


if __name__ == '__main__':
    main(sys.argv[1])
