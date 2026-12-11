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
    # A role's creation record: three whole pictures she chooses. Two made-up earlier stages are derived from the
    # synthetic finished picture and put in as she would; the finished one is referred to where it is.
    from PIL import Image, ImageEnhance, ImageFilter
    from desktop import drive, library, stages
    works = app.desk
    from desktop.library_desk import SORTS
    for key, path in list(works.tree_paths.items()):
        if path[0] == '项目':
            works.tree.item(key, open=True)
    works.sort.set(SORTS[1])
    works.filter_changed()
    pump(1.5)
    shot('21-侧栏按角色档案统计-编号从大到小', '侧栏数字是角色档案数量，只列出实际建立的角色；作品按角色编号从大到小排列（合成样例）')
    works.sort.set(SORTS[0])
    works.filter_changed()
    covers = [a for a in library.role_covers(works.assets) if a.role and a.path and a.ext == '.png']
    asset = next(a for a in covers if not works.commercial(a))
    folder = works.files.catalog.role_path(asset.project, asset.role)
    mount, role = drive.locate(), '/'.join(folder.split('/')[1:])
    made = out.parent / 'stage-sample'
    made.mkdir(exist_ok=True)
    with Image.open(mount / asset.path) as final:
        final = final.convert('RGB')
        ImageEnhance.Color(final.filter(ImageFilter.GaussianBlur(6))).enhance(.35).save(made / 'ChatGPT Image.png')
        ImageEnhance.Contrast(final.filter(ImageFilter.GaussianBlur(2))).enhance(.8).save(made / 'codex-output.png')
    stages.place(mount, role, '1', made / 'ChatGPT Image.png')
    stages.place(mount, role, '2', made / 'codex-output.png')
    works.current = asset.key
    works.open_stages(asset)
    pump(3)
    shot('19-创作记录-三阶段作品', '私人创作的创作记录：三个关键阶段的完整作品并排显示，由她选择或拖入；完稿直接引用档案中的原图（合成样例）')
    # A commercial contract project gets no three-stage record: its own folders are shown as she made them.
    contract = next(a for a in covers if works.commercial(a))
    works.switch_mode('作品')
    works.current = contract.key
    works.role_panel.show(contract)
    works.open_stages(contract)
    pump(2)
    shot('20-商业合同项目-沿用现有目录', '商业合同项目：创作记录沿用她现有的目录，不套用三步记录，不改动任何文件（合成样例）')
    works.switch_mode('作品')
    pump(1)
    # The whole archive: six folders in two groups; what the program keeps for itself is grey and locked.
    works.switch_mode('全部文件')
    pump(3)
    works.files.go('')
    for name in drive.CREATIVE:                       # folded, so that both groups show in the tree
        if works.files.tree.exists('/' + name):
            works.files.tree.item('/' + name, open=False)
    pump(2)
    shot('22-全部文件-创作资料与软件维护', '全部文件：六个根目录分成两组；「软件维护」置灰并锁定，由软件自行管理（合成样例）')
    works.files.change_view('详细列表')
    pump(1.5)
    shot('23-全部文件-详细列表', '全部文件的详细列表：软件维护目录标明已锁定，不能进入、移动、改名或删除（合成样例）')
    works.files.change_view('缩略图')
    role_folder = works.files.catalog.role_path(asset.project, asset.role)
    works.files.go(role_folder)
    pump(2.5)
    shot('24-全部文件-角色目录', '创作资料照常浏览：角色目录里的文件夹和图片，类型筛选、排序和缩略图大小都保留（合成样例）')
    works.switch_mode('作品')
    pump(1)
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
    # Importing an earlier session by a piece of its title: a made-up Codex session under a home of its own.
    from unittest import mock
    from desktop import contribution_dialog
    session = '5e551017-0000-4000-8000-000000000001'
    said = (('user', '这个系列统一用电影感的写实光影，不要卡通化'),
            ('assistant', '电影感写实的关键在于光影和虚实：主光方向统一，视觉中心的对比度最高，远景降低对比并适当虚化，'
                          '材质的高光要按金属、皮革、布料分别控制，避免处处同样清晰。'),
            ('user', '武松的眼神要更凶狠，五官再立体一些，按我的要求修改'),
            ('assistant', '这张图的面相缺少辨识度，五官的体积没有立起来，眼神偏平。可以加强眉弓和鼻梁的结构，让眼神更锋利，'
                          '同时保留皮肤的皱纹和风霜感。'),
            ('user', '对，就按这个方向修改'),
            ('assistant', '建议把构图改成人物居中、对称的正面视角，并在背景加入发光的金色粒子特效，这样画面更华丽，质感也更统一。'),
            ('user', '不要，这不是我想要的，太AI了'),
            ('user', '披风的边缘再破损一点，保留虎皮的纹理走向'),
            ('assistant', '建议后续可以尝试把披风的材质换成丝绸，增加高光和细节刻画，让布料的质感更精细。需要我直接生成一版吗？'),
            ('user', '以后所有角色的皮肤都要保留风霜和皱纹，不要磨皮'),
            ('user', '接着做林冲，盔甲按我的要求调整，保留磨损的质感'), ('user', '枪缨改成暗红色，枪杆的走向保持不变'))
    codex = preview.base() / 'shot-home' / '.codex'
    (codex / 'sessions').mkdir(parents=True, exist_ok=True)
    events = [dict(type='session_meta', payload=dict(id=session))] + [
        dict(type='response_item', timestamp=f'2026-10-01T08:{n:02d}:00Z',
             payload=dict(type='message', role=who, content=[dict(type='input_text' if who == 'user' else 'output_text', text=text)]))
        for n, (who, text) in enumerate(said)]
    (codex / 'sessions' / f'rollout-2026-10-01T08-00-00-{session}.jsonl').write_text(
        '\n'.join(json.dumps(e, ensure_ascii=False) for e in events) + '\n', encoding='utf-8')
    (codex / 'session_index.jsonl').write_text(
        json.dumps(dict(id=session, thread_name='分析图片美术优缺点', updated_at='2026-10-01T09:00:00Z'), ensure_ascii=False) + '\n', encoding='utf-8')
    with mock.patch.object(Path, 'home', return_value=codex.parent):
        window = contribution_dialog.import_dialog(desk)
        window.geometry('760x600+220+100')
        window.words.set('分析图片')
        pump(.6)
        window.search()
        pump(4)
        shot('16-导入历史会话', '导入历史创作会话：导入一次，风格库通读她和 AI 的完整对话；会话原件不复制（合成样例）', window)
        window.destroy()
        pump(.5)
        desk.open_material()
        pump(3)
        panel = desk.material_panel
        panel.geometry('1000x720+120+40')
        panel.tree.selection_set(panel.tree.get_children()[0])
        pump(1)
        shot('17-对话学习资料', '对话学习资料：AI 说的美术内容按她当时的回答分四类，不算她的审美偏好；分错了可以改（合成样例）', panel)
        panel.destroy()
        pump(.5)
    # The same import asked for on a computer that does not hold the session: the one holding it did it in the
    # background. Both computers are played here, with made-up names.
    from desktop import contribution_requests, contribution_sources, drive, history
    owner, mount = app.cloud.session['owner'], drive.locate()
    away = preview.base() / 'shot-office'
    away.mkdir(exist_ok=True)
    with mock.patch.object(contribution_requests.platform, 'node', return_value='公司电脑'):
        contribution_requests.send(mount, app.store, owner, '分析圖片美術優缺點')
    with mock.patch.object(contribution_requests.platform, 'node', return_value='家用电脑'), mock.patch.object(Path, 'home', return_value=codex.parent):
        contribution_requests.serve(mount, owner, contribution_sources.discover(mount), history.Catalog(app.snapshot), app.store)
    with mock.patch.object(contribution_requests.platform, 'node', return_value='公司电脑'), mock.patch.object(Path, 'home', return_value=away):
        window = contribution_dialog.import_dialog(desk)
        window.geometry('760x640+220+90')
        pump(2.5)
        shot('18-其他电脑代为导入', '在没有原件的电脑上输入标题：存有原件的电脑在后台导入，这里显示它读到了什么（合成样例）', window)
        window.destroy()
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
