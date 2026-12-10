"""Organize the owner's own revision comments into the nine art-language dimensions.

Input is the user-message records already produced by desktop.contribution_sources.scan (system,
tool, software, file-management and generic messages are filtered there). AI outputs are never
input. Nothing is sent to any AI service: classification is a maintained word list, so every result
can be traced back to the original words, session, line and time.

Adoption is explicit: a comment counts as an established rule only when its message is proven
adopted (pixel retention verified) or the owner confirmed it. Everything else stays a candidate.
"""
from collections import defaultdict
import json
import re

from desktop.style import model, storage

SCHEMA = 'artarchive.style.feedback/1'
# Word lists per dimension. Keep entries short and specific; extend as real comments show gaps.
LEXICON = {
    'face': ('面相', '脸型', '脸部', '五官', '眼神', '眼睛', '眉', '鼻', '嘴', '皮肤', '肤色', '肤质', '皱纹', '胡子', '胡须', '表情', '面部', '造型', '发型', '气质'),
    'anatomy': ('比例', '头身', '身材', '体型', '动态', '姿势', '姿态', '动作', '手臂', '手部', '手指', '肩膀', '腰', '腿', '重心', '结构', '透视', '肌肉'),
    'composition': ('构图', '镜头', '电影感', '机位', '视角', '取景', '裁切', '画幅', '留白', '居中', '对称', '仰视', '俯视', '景别', '特写'),
    'depth': ('远景', '中景', '近景', '前景', '背景', '景深', '雾', '烟', '虚实', '空间', '层次', '纵深', '虚化', '空气感', '氛围感'),
    'silhouette': ('剪影', '轮廓', '外形', '点线面', '节奏', '疏密', '大形', '形状', '负形', '边缘线'),
    'brushwork': ('笔触', '材质', '质感', '细节', '刻画', '纹理', '布料', '盔甲', '金属', '皮革', '丝绸', '取舍', '精细', '粗糙', '厚涂', '线条'),
    'focus': ('视觉中心', '焦点', '主体', '重点', '吸引', '视线', '对比度', '最亮', '抢眼', '主次'),
    'effects': ('特效', 'AI感', 'AI 感', '塑料', '假', '过度', '油腻', '光效', '发光', '火焰', '粒子', '自然', '真实感', '过曝', '过饱和', '磨皮'),
}
# Requests and decisions are identified by how they are phrased, not by subject.
DECISION = re.compile(r'不要|别|必须|一定|保持|保留|统一|以后|每次|始终|都要|应该|改成|换成|去掉|减少|增加|加强|弱化|太|过于|不够')
CLAUSE = re.compile(r'[。！？!?；;\n]+|，(?=(?:另外|还有|然后|同时|并且|但是|而且))')
ADOPTION = ('verified', 'confirmed', 'unverified')
REPEAT_SESSIONS = 2


def clauses(text):
    return [c.strip(' ，,、') for c in CLAUSE.split(text or '') if len(c.strip(' ，,、')) >= 2]


def classify(clause):
    """Return {dimension: [matched words]} for one clause; empty when nothing specific matched."""
    found = {}
    for key, words in LEXICON.items():
        hits = sorted({w for w in words if w in clause})
        if hits:
            found[key] = hits
    if found and DECISION.search(clause):
        found.setdefault('decisions', ['修改要求'])
    return found


def adoption_of(message, verified=(), confirmed=()):
    if message.get('id') in verified:
        return 'verified'
    if message.get('id') in confirmed:
        return 'confirmed'
    return 'unverified'


def authorship(message):
    """本人绘制 needs the owner's own words plus an attached picture; otherwise it is guidance."""
    return '本人绘制' if message.get('personal') and message.get('pictures') else '本人设计指导'


def organize(series, entries, verified=(), confirmed=()):
    """Group owner comments into dimensions and detect repeated requests.

    ``entries`` yields (role, message) with message records from contribution_sources.scan.
    """
    titles = dict(model.DIMENSIONS)
    items = defaultdict(list)
    other = []
    seen = set()
    for role, message in entries:
        if message.get('speaker') != 'user' or not message.get('id'):
            continue                                    # AI outputs never become feedback
        for n, text in enumerate(clauses(message.get('text', ''))):
            key = (message['id'], n)
            if key in seen:
                continue
            seen.add(key)
            quote = dict(text=text[:400], message=message['id'], session=message.get('session', ''),
                         line=message.get('line'), time=message.get('time', ''), role=role,
                         adoption=adoption_of(message, verified, confirmed), author=authorship(message),
                         comparison=message.get('comparison', ''), before=message.get('before', ''),
                         after=message.get('after', ''))
            found = classify(text)
            if not found:
                other.append(quote)
            for dim, words in found.items():
                items[dim].append({**quote, 'words': words})
    dimensions = {}
    for dim, title in model.DIMENSIONS:
        groups = defaultdict(list)
        for item in items.get(dim, []):
            for word in item['words']:
                groups[word].append(item)
        repeated = []
        for word, group in groups.items():
            sessions = {q['session'] for q in group}
            roles = {q['role'] for q in group}
            if len(sessions) >= REPEAT_SESSIONS or len(roles) >= 2:
                repeated.append(dict(word=word, count=len(group), sessions=len(sessions), roles=sorted(roles),
                                     adopted=sum(q['adoption'] != 'unverified' for q in group),
                                     quotes=sorted(group, key=lambda q: (q['time'], q['message']))))
        repeated.sort(key=lambda r: (-r['adopted'], -r['sessions'], -r['count'], r['word']))
        dimensions[dim] = dict(title=title, items=sorted(items.get(dim, []), key=lambda q: (q['time'], q['message'])),
                               repeated=repeated)
    counts = {a: sum(q['adoption'] == a for d in dimensions.values() for q in d['items']) for a in ADOPTION}
    return dict(schema=SCHEMA, series=series, dimensions=dimensions,
                other=sorted(other, key=lambda q: (q['time'], q['message'])), counts=counts)


def established(doc):
    """Only proven or owner-confirmed comments may enter rules and task packs."""
    return {dim: [q for q in d['items'] if q['adoption'] != 'unverified'] for dim, d in doc['dimensions'].items()}


def save(root, series, doc):
    """Keep every organized result as an immutable snapshot and point feedback.json at the latest."""
    if doc.get('schema') != SCHEMA or doc.get('series') != series:
        raise ValueError('修改意见整理结果格式不符')
    data = json.dumps(doc, ensure_ascii=False, indent=1, sort_keys=True).encode('utf-8')
    base = model.library(root, series)
    return storage.replace_current(root, [*base, 'feedback.json'], data,
                                   lambda blob: [*base, 'feedback', storage.digest(blob) + '.json'])
