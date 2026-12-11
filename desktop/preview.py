"""ArtArchive Preview: an isolated profile with a synthetic archive.

A preview build carries a ``preview.json`` marker next to the executable, so it cannot be switched back to
production by an environment variable. In preview mode:
  * drive.locate() returns only the synthetic archive built here, never the real pCloud library;
  * the app runs offline with a fixed synthetic account, so no production database request is made;
  * settings and cache live in their own folders, apart from the release profile.
Everything in the synthetic archive is generated, and is safe to delete and rebuild.
"""
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import json
import os
import sys

OWNER = 'preview-owner'
EMAIL = '预览版 · 合成数据'
SERIES = '水浒传108将'
MARK = 'artarchive-preview.id'
SEED = 6           # raise to rebuild the synthetic archive after its content changes
ROLE_FOLDERS = ('1.psd', '2.创作记录', '3.交付物件', '4.商业授权档案')
# (folder, tint, comments); each comment: (session, day, text, adopted)
ROLES = (
    ('006林冲', (58, 74, 104), (
        ('a1', '11-03', '脸部不要太年轻，皮肤要有风霜感，不要磨皮。', True),
        ('a1', '11-03', '雾气再多一点，远景的山要虚化，拉开空间层次。', True),
        ('a2', '11-05', '盔甲的金属质感太塑料了，减少高光，增加磨损细节。', True),
        ('a2', '11-05', '构图改成仰视镜头，更有电影感，人物不要居中。', False),
        ('a2', '11-06', '枪尖的光效太抢眼了，视觉中心应该在脸部。', False))),
    ('014武松', (112, 62, 52), (
        ('b1', '11-12', '眼神要更凶狠，五官再立体一些。', True),
        ('b1', '11-12', '背景的雾太均匀了，近景加一些飘动的雾气，远景虚化。', True),
        ('b1', '11-13', '特效不要过度发光，火焰要自然一些，降低AI感。', False),
        ('b2', '11-15', '剪影要更清楚，轮廓的大形要一眼能认出来。', True),
        ('b2', '11-15', '布料的笔触保留一些，不要每个细节都刻画得一样精细。', False))),
    ('013鲁智深', (66, 88, 70), (
        ('c1', '11-20', '身材比例要更魁梧，头身比不要太修长。', True),
        ('c1', '11-20', '禅杖的金属质感不要塑料感，保留笔触。', False),
        ('c1', '11-21', '视觉中心放在脸部和上半身，背景对比度降低。', True),
        ('c2', '11-23', '皮肤不要磨皮，保留皱纹和胡须的细节。', True),
        ('c2', '11-23', '动态再夸张一点，重心压低，姿势要有力量。', False),
        ('c2', '11-24', '远景和中景之间加一层雾，空间的虚实要拉开。', False),
        ('c3', '11-26', '肩膀再宽一些，体型还是不够魁梧。', True),
        ('c3', '11-26', '表情不要太凶，带一点豪爽的笑意。', True))),
)

# A hand-written stand-in for what Codex returns from a style analysis pack, so the sample shows the whole flow.
# `cites` are fragments of the comments above; they are turned into the pack's comment ids when it is built.
ANALYSIS = dict(
    summary='这个系列追求写实、有阅历感的人物和电影镜头式的空间：硬朗角色的面部保留风霜，材质强调使用痕迹，'
            '用雾气分出远、中、近三层，视线始终先落在脸上。力量型与俊秀型角色的处理不同，不能互相套用。',
    role_types=(('006林冲', '沉稳武将', '克制、冷峻，重铠甲质感'), ('014武松', '凶悍硬汉', '眼神锋利，动势强'),
                ('013鲁智深', '魁梧豪侠', '体量大，神情豪爽而不凶恶')),
    rules=(
        dict(id='weathered-skin', chapter='face', title='硬朗角色的皮肤保留风霜与皱纹，不磨皮', scope='series',
             guidance='皮肤要看得出年龄和经历：保留皱纹、胡须与肤质起伏，避免磨皮式的光滑。',
             applies_when='武将、硬汉、年长或久经沙场的角色',
             not_when='年轻俊美或文士型角色：皮肤保持干净，只保留骨骼结构的转折，不加皱纹和粗糙肤质',
             cites=('皮肤要有风霜感', '保留皱纹和胡须'), works=('w01', 'w03')),
        dict(id='fierce-eyes', chapter='face', title='武松：眼神凶狠，五官立体', scope='role',
             guidance='武松的压迫感来自眼神和骨相，眉弓、颧骨的转折要明确。',
             applies_when='武松，以及同样以凶悍为卖点的角色', not_when='豪爽、儒雅或俊秀的角色不套用凶狠的神情',
             cites=('眼神要更凶狠',), works=('w02',)),
        dict(id='hearty-smile', chapter='face', title='鲁智深：豪爽带笑，不做凶相', scope='role',
             guidance='鲁智深的神情是豪爽而不是凶恶，嘴角和眼角带一点笑意。',
             applies_when='鲁智深', not_when='', cites=('带一点豪爽的笑意',), works=('w03',)),
        dict(id='burly-build', chapter='anatomy', title='力量型角色要魁梧：肩宽、头身比偏短', scope='role',
             guidance='体量先于细节：肩膀加宽、躯干加厚，头身比不要修长。',
             applies_when='鲁智深等力量型角色', not_when='敏捷型、文士型角色保持修长比例',
             cites=('身材比例要更魁梧', '肩膀再宽一些'), works=('w03',)),
        dict(id='layered-mist', chapter='depth', title='用雾气拉开远、中、近三层空间', scope='series',
             guidance='远景虚化并压低对比，中景与远景之间留一层雾，近景可以有流动的雾气，避免均匀平铺。',
             applies_when='有纵深的场景构图', not_when='纯色或示意背景的立绘不需要',
             cites=('远景的山要虚化', '近景加一些飘动的雾气', '远景和中景之间加一层雾'), works=('w01', 'w02')),
        dict(id='worn-metal', chapter='brushwork', title='金属要有磨损和使用痕迹，不要塑料感', scope='series',
             guidance='压低高光的面积和亮度，在边缘与受力处加入磨损、划痕和氧化。',
             applies_when='盔甲、兵器等金属材质', not_when='',
             cites=('盔甲的金属质感太塑料了', '禅杖的金属质感不要塑料感'), works=('w01',)),
        dict(id='face-first', chapter='focus', title='视觉中心在脸部，其余对比度让路', scope='series',
             guidance='最强的明暗与色彩对比留给脸和上半身；兵器、特效、背景的对比度要低于脸部。',
             applies_when='人物立绘与卡面', not_when='',
             cites=('视觉中心放在脸部和上半身', '视觉中心应该在脸部'), works=('w03',)),
        dict(id='clear-silhouette', chapter='silhouette', title='剪影大形一眼可辨', scope='series',
             guidance='先检查纯黑剪影：轮廓的大形要能认出角色和动作。',
             applies_when='所有角色', not_when='', cites=('剪影要更清楚',), works=('w02',)),
        dict(id='detail-hierarchy', chapter='other', chapter_title='取舍与节奏', title='细节有主次：次要部位保留概括的笔触', scope='series',
             guidance='不要把每个部位都刻画到同样精细；布料、配件等次要部位保留笔触，把精度留给主体。',
             applies_when='完成度较高的定稿阶段', not_when='',
             cites=('不要每个细节都刻画得一样精细', '保留笔触'),
             needs_owner='这两条意见提出后，没有在定稿中核实到。它是你一贯的要求吗？'),
        dict(id='restrained-effects', chapter='effects', title='特效克制：不过度发光，不抢视觉中心', scope='series',
             guidance='光效与火焰保持自然，亮度和饱和度低于脸部。', applies_when='带光效、火焰的画面', not_when='',
             cites=('特效不要过度发光', '枪尖的光效太抢眼了')),
        dict(id='warm-figure-cool-ground', chapter='other', chapter_title='色彩关系', title='人物偏暖、背景偏冷的冷暖对比', scope='series',
             guidance='三张定稿都用偏冷的背景衬托偏暖的肤色与服饰。', applies_when='', not_when='', cites=(), works=('w01', 'w02', 'w03'),
             needs_owner='这是从三张定稿里观察到的共同点，你没有在修改意见中提过。要把它作为系列规范吗？'),
    ),
    conflicts=(dict(cites=('眼神要更凶狠', '表情不要太凶'), note='武松要求更凶狠，鲁智深要求不要太凶。两条都已采用，属于不同角色的不同定位。',
                    question='神情的凶狠程度看来取决于角色性格。新角色没有说明时，默认按哪一种处理？'),),
)


def active():
    marker = Path(sys.executable).with_name('preview.json') if getattr(sys, 'frozen', False) else None
    return bool(marker and marker.is_file()) or os.environ.get('ARTARCHIVE_PROFILE') == 'preview'


def base():
    """Where the preview keeps its profile, cache and synthetic archive: the launcher's non-system runtime."""
    for name in ('ARTARCHIVE_PREVIEW_ROOT', 'ARTARCHIVE_RUNTIME_ROOT'):
        if os.environ.get(name):
            return Path(os.environ[name]) / ('' if name == 'ARTARCHIVE_PREVIEW_ROOT' else 'preview')
    raise RuntimeError('预览版需要由预览启动器启动，以便把运行文件放在非系统盘')


def source():
    """The owner's real archive, for reading only, when the preview launcher found it and the owner uses it.

    Only the style library reads from it. Everything the preview writes goes to overlay() instead, and
    drive.locate() keeps returning the synthetic archive, so no other part of the program can reach it.
    """
    given = os.environ.get('ARTARCHIVE_PREVIEW_SOURCE')
    if not active() or not given or data_mode() != 'real':
        return None
    root = Path(given)
    from desktop import drive
    return root if drive.place(root, drive.ROLES).is_dir() else None


def data_mode():
    """'real' (default when the launcher passed the archive) or 'sample'."""
    if not os.environ.get('ARTARCHIVE_PREVIEW_SOURCE'):
        return 'sample'
    try:
        return 'sample' if (base() / 'data-source.txt').read_text(encoding='ascii').strip() == 'sample' else 'real'
    except OSError:
        return 'real'


def set_data_mode(mode):
    base().mkdir(parents=True, exist_ok=True)
    (base() / 'data-source.txt').write_text('sample' if mode == 'sample' else 'real', encoding='ascii')


def overlay():
    """Where style library and task pack files go when the preview reads the real archive."""
    folder = base() / 'real-overlay'
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def archive():
    """The synthetic archive, built on first use. Refuses any folder that looks like a real library."""
    root = base() / 'archive' / 'ArtArchiveData' / 'ArtArchive'
    from desktop import drive
    if (drive.place(root, drive.SOFTWARE) / drive.COMPONENTS).exists() or any(root.glob('**/library.id')):
        raise RuntimeError('预览版不能使用真实档案库')
    mark = root / MARK
    if not mark.is_file() or mark.read_text(encoding='ascii').strip() != str(SEED):
        build(root)
        mark.write_text(str(SEED), encoding='ascii')
    return root


def picture(path, name, tint, stage):
    """A generated placeholder illustration: sky, three depth layers with mist, and a figure silhouette."""
    from PIL import Image, ImageDraw, ImageFilter, ImageFont
    w, h = 900, 1280
    image = Image.new('RGB', (w, h), tint)
    draw = ImageDraw.Draw(image)
    for y in range(h):
        k = y / h
        draw.line([(0, y), (w, y)], fill=tuple(int(c * (1.25 - .85 * k) + 40 * (1 - k)) for c in tint))
    seed = int(sha256(name.encode()).hexdigest(), 16)
    for layer, (top, shade) in enumerate(((.42, .75), (.56, .55), (.70, .36))):
        points = [(0, h)]
        for x in range(0, w + 60, 60):
            wave = ((seed >> (x // 60 + layer * 7)) & 15) / 15
            points.append((x, int(h * top - 110 * wave * (1 - layer * .25))))
        points.append((w, h))
        draw.polygon(points, fill=tuple(int(c * shade) for c in tint))
        mist = Image.new('RGB', (w, h), tuple(min(255, int(c * 1.5) + 60) for c in tint))
        mask = Image.new('L', (w, h), 0)
        ImageDraw.Draw(mask).ellipse((-200, int(h * top) - 40, w + 200, int(h * top) + 170), fill=70 - layer * 15)
        image.paste(mist, (0, 0), mask.filter(ImageFilter.GaussianBlur(60)))
        draw = ImageDraw.Draw(image)
    cx = w // 2 - 60 + (seed % 120)
    dark = tuple(int(c * .16) for c in tint)
    line = (236, 226, 214)
    if stage == '草图':
        image = Image.new('RGB', (w, h), (244, 240, 234))
        draw = ImageDraw.Draw(image)
        dark, fill = (70, 64, 60), None
    else:
        fill = dark
    draw.ellipse((cx - 70, 330, cx + 70, 480), fill=fill, outline=dark, width=5)
    draw.polygon([(cx - 210, 1280), (cx - 150, 560), (cx - 40, 480), (cx + 40, 480), (cx + 170, 580), (cx + 240, 1280)],
                 fill=fill, outline=dark, width=5)
    draw.line([(cx + 190, 240), (cx + 120, 1180)], fill=dark, width=9)
    if stage != '草图':
        glow = Image.new('L', (w, h), 0)
        ImageDraw.Draw(glow).ellipse((cx - 150, 260, cx + 150, 560), fill=120)
        image.paste(Image.new('RGB', (w, h), line), (0, 0), glow.filter(ImageFilter.GaussianBlur(90)))
        draw = ImageDraw.Draw(image)
        draw.ellipse((cx - 70, 330, cx + 70, 480), fill=dark)
    font = None
    for candidate in (Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts' / 'msyh.ttc',
                      Path('/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc')):
        try:
            font = ImageFont.truetype(str(candidate), 34)
            break
        except OSError:
            continue
    if font:
        draw.text((36, h - 78), f'预览样图 · {name} · {stage}', fill=line if stage != '草图' else dark, font=font)
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path)


def earlier_version(key, after):
    """A synthetic 'before' picture: the final with harsher contrast and smoothed detail."""
    from io import BytesIO
    from PIL import Image, ImageEnhance, ImageFilter
    with Image.open(after) as image:
        picture = image.convert('RGB')
    n = int(sha256(str(key).encode()).hexdigest(), 16)
    picture = ImageEnhance.Contrast(picture).enhance(1.35 - (n % 3) * .1)
    picture = ImageEnhance.Color(picture).enhance(1.5).filter(ImageFilter.GaussianBlur(3 + n % 3))
    data = BytesIO()
    picture.save(data, 'PNG')
    return data.getvalue()


def comparison(before, after):
    """A synthetic before/after sheet in the layout of the real comparison images."""
    from io import BytesIO
    from PIL import Image, ImageEnhance, ImageFilter
    with Image.open(after) as image:
        right = image.convert('RGB')
    right.thumbnail((450, 640))
    key = int(sha256(str(before).encode()).hexdigest(), 16)
    left = ImageEnhance.Contrast(right).enhance(1.35 - (key % 3) * .1)
    left = ImageEnhance.Color(left).enhance(1.5).filter(ImageFilter.SMOOTH_MORE)
    sheet = Image.new('RGB', (right.width * 2 + 18, right.height), (24, 22, 26))
    sheet.paste(left, (0, 0))
    sheet.paste(right, (right.width + 18, 0))
    data = BytesIO()
    sheet.save(data, 'PNG')
    return data.getvalue()


def build(root):
    import shutil
    from desktop import contributions, drive
    for folder in (*drive.FORMER, *drive.RETIRED):      # a synthetic archive built before the six folders
        shutil.rmtree(root / folder, ignore_errors=True)
    for folder in (*drive.CREATIVE, *drive.MAINTENANCE):
        (root / folder).mkdir(parents=True, exist_ok=True)
    (root / drive.ROLES / '商业约稿' / '001蔡文姬' / '1.psd').mkdir(parents=True, exist_ok=True)
    picture(root / drive.ROLES / '商业约稿' / '001蔡文姬' / '001蔡文姬（定稿）.png', '蔡文姬', (96, 70, 110), '定稿')
    # A commercial contract project keeps the folders its contract asks for; the program only shows them.
    contract = root / drive.ROLES / '商业约稿' / '001蔡文姬'
    for sub in ('2.创作记录/01_草图确认', '2.创作记录/02_色稿确认', '3.交付物件', '4.商业授权档案'):
        (contract / sub).mkdir(parents=True, exist_ok=True)
    picture(contract / '2.创作记录' / '01_草图确认' / '蔡文姬_草图_v2.png', '蔡文姬', (120, 110, 126), '草图')
    picture(contract / '2.创作记录' / '02_色稿确认' / '蔡文姬_色稿_v1.png', '蔡文姬', (110, 84, 118), '色稿')
    for folder, tint, comments in ROLES:
        role = f'{SERIES}/{folder}'
        name = folder[3:]
        for sub in ROLE_FOLDERS:
            (root / drive.ROLES / role / sub).mkdir(parents=True, exist_ok=True)
        picture(root / drive.ROLES / role / f'{folder}（草图）.png', name, tint, '草图')
        picture(root / drive.ROLES / role / f'{folder}（定稿）.png', name, tint, '定稿')
        records, pictures = [], {}
        for n, (session, day, text, adopted) in enumerate(comments, 1):
            session_id = sha256(f'{folder}-{session}'.encode()).hexdigest()[:32]
            session_id = f'{session_id[:8]}-{session_id[8:12]}-{session_id[12:16]}-{session_id[16:20]}-{session_id[20:]}'
            time = f'2026-{day}T{9 + n:02d}:30:00Z'
            record = dict(id=sha256(f'{role}{n}{text}'.encode()).hexdigest(), instruction=text,
                          kind='本人设计指导', original_time=time, images={},
                          check=dict(status='pixel-confirmed' if adopted else 'unverified'),
                          origins=[dict(session=session_id, source_name='rollout-preview.jsonl', line=40 + n * 12, time=time)])
            if adopted:
                final = root / drive.ROLES / role / f'{folder}（定稿）.png'
                earlier = earlier_version(f'{role}{n}', final)
                kept = contributions.immutable(root, [*contributions.archive_base(root, role, OWNER), 'images',
                                                      sha256(earlier).hexdigest() + '.png'], earlier)
                pictures[f'b{n}'] = dict(path=kept.relative_to(root).as_posix())
                pictures['final'] = dict(path=final.relative_to(root).as_posix())
                record['images'] = dict(before=f'b{n}', after='final')
                sheet = comparison(f'{role}{n}', final)
                file = contributions.immutable(root, [*contributions.archive_base(root, role, OWNER), 'comparisons',
                                                      sha256(sheet).hexdigest() + '.png'], sheet)
                record['comparison'] = dict(path=file.relative_to(root).as_posix(), sha256=sha256(sheet).hexdigest(), derivative=True)
            records.append(record)
        doc = dict(schema=contributions.SCHEMA, owner=contributions.owner_key(OWNER), role=role, records=records, images=pictures,
                   checked_at=datetime(2026, 12, 1, tzinfo=timezone.utc).isoformat(), preview=True)
        data = contributions.packed(doc)
        contributions.immutable(root, [*contributions.archive_base(root, role, OWNER), 'versions',
                                       sha256(data).hexdigest() + '.json'], data)
    from desktop.style import collect, model
    model.ensure_library(root, SERIES)
    collect.refresh(root, OWNER, SERIES)
    model.set_exemplars(root, SERIES, [f'{drive.ROLES}/{SERIES}/{folder}/{folder}（定稿）.png' for folder, _, _ in ROLES])
    sample_analysis(root)


def sample_analysis(root, now=None):
    """Run the analysis flow on the synthetic archive: write a pack, answer it with ANALYSIS, take the answer in."""
    from desktop.style import analysis, bible, collect, model
    folder = analysis.make_pack(root, SERIES, collect.saved(root, SERIES), model.exemplars(root, SERIES), bible.CHAPTERS, [],
                                now or datetime(2026, 12, 2, tzinfo=timezone.utc))
    comments = json.loads((folder / 'input' / 'comments.json').read_bytes())
    ids = lambda cites: [c['id'] for cite in cites for c in comments if cite in c['text']]
    result = dict(schema=analysis.SCHEMA, summary=ANALYSIS['summary'],
                  role_types=[dict(role=r, type=t, note=n) for r, t, n in ANALYSIS['role_types']],
                  rules=[{**{k: v for k, v in rule.items() if k != 'cites'}, 'evidence': ids(rule['cites']),
                          'roles': [], 'works': list(rule.get('works', ())), 'confidence': 'high'} for rule in ANALYSIS['rules']],
                  conflicts=[dict(evidence=ids(c['cites']), note=c['note'], question=c['question']) for c in ANALYSIS['conflicts']])
    (folder / 'output' / 'analysis.json').write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding='utf-8')
    return analysis.import_result(root, SERIES, folder, bible.CHAPTERS)


def store(store_class):
    """The preview profile: its own settings and cache folders, with the synthetic account signed in."""
    home = base()
    store = store_class(home / 'profile', cache=home / 'cache')
    store.set('session', {'owner': OWNER, 'email': EMAIL}, credential=True)
    if store.get('snapshot', {}).get('owner') != OWNER:
        store.set('snapshot', {'owner': OWNER, 'projects': [{'id': 'p1', 'name': SERIES}, {'id': 'p2', 'name': '商业约稿'}]})
    return store


class Offline:
    """HTTP stand-in for the preview: every request is refused, so nothing can reach production."""
    def __getattr__(self, name):
        def refuse(*args, **kwargs):
            from desktop.cloud import CloudError
            raise CloudError('预览版使用合成数据，不连接正式服务器')
        return refuse
