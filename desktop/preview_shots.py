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
    app = Studio(root, Cloud(preview.store(Store), client=preview.Offline()), online=False)
    root.geometry('1360x860+0+0')
    shots = []

    def pump(seconds=1.2):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            root.update()
            time.sleep(.02)

    def shot(name, title):
        root.lift()
        root.attributes('-topmost', True)
        pump(.5)
        x, y, w, h = root.winfo_rootx(), root.winfo_rooty(), root.winfo_width(), root.winfo_height()
        ImageGrab.grab(bbox=(x, y, x + w, y + h)).save(out / f'{name}.png')
        shots.append(dict(file=f'{name}.png', title=title))

    pump(4)
    shot('01-作品总览', '预览版主界面：作品总览（合成样例）')
    app.go(STYLE_PAGE)
    pump(2.5)
    desk = app.desk
    shot('02-风格库-人物造型', '风格库：九个维度与「人物造型与面相质感」的本人意见')
    desk.nav.selection_set('depth')
    pump(.8)
    group = next((i for i in desk.table.get_children() if desk.rows[i]['kind'] == 'group'), '')
    if group:
        desk.table.item(group, open=True)
        child = desk.table.get_children(group)[0]
        desk.table.selection_set(child)
        pump(.6)
    shot('03-风格库-反复提出的要求', '风格库：跨角色反复提出的要求，右侧显示原话、会话与采用情况')
    iid, row = desk.selected_quote()
    if row and row['adoption'] == 'unverified':
        desk.toggle_confirm()
        pump(2)
    desk.write_rule()
    pump(2)
    shot('04-风格库-写入规范', '风格库：确认后的意见写入当前规范，并自动注明依据')
    desk.nav.selection_set('exemplars')
    pump(.8)
    first = next(iter(desk.table.get_children()), '')
    if first:
        desk.table.selection_set(first)
        pump(.8)
    shot('05-风格库-代表作', '风格库：代表作（只记录位置和摘要，不复制图片）')
    desk.nav.selection_set('versions')
    pump(.8)
    first = next(iter(desk.table.get_children()), '')
    if first:
        desk.table.selection_set(first)
        pump(.6)
    shot('06-风格库-规范版本', '风格库：每次保存的规范版本')
    app.choose_theme('奶油樱粉')
    desk.nav.selection_set('face')
    pump(1.2)
    shot('07-风格库-奶油樱粉主题', '风格库：奶油樱粉主题')
    app.choose_theme(theme.DEFAULT)
    (out / 'shots.json').write_text(json.dumps(shots, ensure_ascii=False, indent=1), encoding='utf-8')
    root.destroy()


if __name__ == '__main__':
    main(sys.argv[1])
