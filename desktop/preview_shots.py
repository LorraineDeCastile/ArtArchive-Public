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
    pump(3.5)
    desk = app.desk
    book = desk.bible

    def down(fraction):
        book.canvas.yview_moveto(fraction)
        pump(1.2)

    shot('02-设定集总览-代表作', '设定集总览：系列代表作品与等你确认的经验')
    down(.36)
    shot('03-设定集总览-核心美术规范', '设定集总览：核心美术规范，每章一句提炼后的规范和修改前后对比')
    down(1)
    shot('04-设定集总览-适用范围', '设定集总览：系列通用、角色专属、单次修改要求分开记录')
    book.open('chapter', 'depth')
    pump(2.5)
    shot('05-规范详情-空间与虚实', '规范详情：提炼后的规范、修改前后对比和本人原话依据')
    book.open('chapter', 'brushwork')
    pump(2.5)
    shot('06-规范详情-笔触与材质', '规范详情：已确立、等你确认和依据不足的规范分开显示')
    desk.show('detail', 'depth')
    pump(1.5)
    shot('07-详细资料-九个维度', '详细资料页：九个维度、全部历史意见与规范文字（二级页面）')
    desk.show('home')
    app.choose_theme('奶油樱粉')
    pump(2.5)
    shot('08-设定集总览-奶油樱粉主题', '设定集总览：奶油樱粉主题')
    down(.36)
    shot('09-核心美术规范-奶油樱粉主题', '核心美术规范：奶油樱粉主题')
    app.choose_theme(theme.DEFAULT)
    (out / 'shots.json').write_text(json.dumps(shots, ensure_ascii=False, indent=1), encoding='utf-8')
    root.destroy()


if __name__ == '__main__':
    main(sys.argv[1])
