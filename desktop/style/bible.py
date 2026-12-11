"""The series art bible: working guidance distilled from the owner's own revision history.

Input is the organized feedback document (desktop.style.feedback), which holds only the owner's words.
Comments are merged by what they ask for, not by which word they share: every art-direction point below
gathers the differently worded comments that mean the same thing, and states the guidance once. Each rule
keeps its evidence (comments, roles, adoption, before/after comparisons), so nothing here is unsourced.

Three scopes keep a series rule apart from what was only ever true for one character or one picture:
  series  the same point was adopted for two or more characters;
  role    it only concerns one character, but came up more than once there;
  once    a single revision request.
A rule with enough adoption evidence is established without asking. The owner is asked only about points
that were raised repeatedly but never proven kept in a finished work.

No AI service is called: the catalog is a maintained list, and every statement can be reworded by the owner.
"""
import json
import re

from desktop.style import model, storage

SCHEMA = 'artarchive.style.bible/1'
DECISIONS = 'bible.json'
SCOPES = (('series', '系列通用'), ('role', '角色专属'), ('once', '单次修改要求'))
STATUS = ('established', 'review', 'candidate', 'rejected')
# Chapter titles as they appear on the overview.
CHAPTERS = (
    ('face', '人物造型与面相'),
    ('anatomy', '比例与动态'),
    ('composition', '电影感构图'),
    ('depth', '空间与虚实'),
    ('silhouette', '剪影与节奏'),
    ('brushwork', '笔触与材质'),
    ('focus', '视觉中心'),
    ('effects', '自然特效'),
)
# (key, what a comment must mention, the rule in a few words, the working guidance)
POINTS = {
    'face': (
        ('skin', r'磨皮|风霜|皱纹|皮肤|肤质|胡须|胡子', '皮肤保留风霜与皱纹，不磨皮',
         '皮肤要带着年龄和经历留下的痕迹：保留皱纹、胡须和肤质变化，不做磨皮式的光滑处理。'),
        ('age', r'年轻|显老|年龄|沧桑', '年龄感贴合人物，不画年轻',
         '按人物的身份和阅历确定年龄感，避免所有角色都偏年轻。'),
        ('features', r'五官|眼神|眉|鼻|立体|凶狠|表情', '五官立体，眼神带出性格',
         '五官的体积要立得住，眼神和表情直接交代人物性格。'),
        ('identity', r'辨识|千篇一律|面相|脸型|气质|雷同', '面相有辨识度，避免千篇一律',
         '每个角色的脸型和面相要能一眼区分，不套用同一张脸。'),
    ),
    'anatomy': (
        ('build', r'比例|头身|身材|体型|魁梧|修长|肌肉', '身材比例服从人物气质',
         '头身比和体量按人物气质设定，该魁梧的不画修长。'),
        ('pose', r'动态|姿势|姿态|动作|重心|力量', '动态有力量，重心明确',
         '姿势要有明确的重心和发力方向，可以适度夸张来加强力量感。'),
    ),
    'composition': (
        ('camera', r'镜头|仰视|俯视|机位|视角|电影感|景别|特写', '用电影镜头语言选择机位',
         '把画面当作电影镜头来设计，主动使用仰视等机位来塑造气势。'),
        ('layout', r'构图|居中|对称|留白|裁切|画幅|取景', '人物不呆板居中，主动经营留白',
         '避免人物正中摆放，用偏置和留白制造画面的张力。'),
    ),
    'depth': (
        ('layers', r'远景|中景|近景|前景|层次|纵深|景深|虚实|空间', '远中近景分离，拉开空间层次',
         '远景、中景、近景要清楚分开，用虚实对比拉开纵深。'),
        ('contrast', r'虚化|背景.*(?:对比|降低|弱化)|低对比', '远景虚化，背景低对比',
         '远处和背景降低对比、适当虚化，把清晰度留给主体。'),
        ('mist', r'雾|烟|空气感', '用分层流动的雾气建立空间',
         '雾气分层布置并带有流动变化，避免均匀铺满；用它隔开景别、建立空间。'),
    ),
    'silhouette': (
        ('shape', r'剪影|轮廓|大形|外形|负形', '剪影清晰，大形一眼可辨',
         '先保证外轮廓的大形明确，缩小后仍能认出人物。'),
        ('rhythm', r'点线面|疏密|节奏', '点线面结合，疏密有节奏',
         '元素的大小和疏密要有变化，形成节奏，不平均分布。'),
    ),
    'brushwork': (
        ('material', r'质感|材质|金属|磨损|高光|皮革|布料|丝绸|盔甲|塑料', '材质真实有磨损，控制高光',
         '金属、皮革、布料各有质感：加入使用痕迹和磨损，收敛高光，避免塑料感。'),
        ('brush', r'笔触|厚涂|线条', '保留手绘笔触',
         '保留可见的笔触，不把画面抹得过于光滑。'),
        ('selective', r'取舍|精细|刻画|每个细节|平均', '细节有取舍，不平均刻画',
         '主要部位深入刻画，次要部位概括处理，不让每个细节同样精细。'),
    ),
    'focus': (
        ('centre', r'视觉中心|焦点|主体|视线|主次', '视觉中心落在脸部与上半身',
         '画面最强的对比和最多的细节集中在脸部与上半身。'),
        ('compete', r'抢眼|最亮|对比度|抢戏', '次要元素降低对比，不抢主体',
         '武器、光效和背景的亮度与对比要低于主体，不与视觉中心竞争。'),
    ),
    'effects': (
        ('natural', r'特效|发光|光效|火焰|粒子|过曝', '特效自然克制，不过度发光',
         '火焰、光效等特效遵循真实的光照逻辑，强度克制，不过曝。'),
        ('generated', r'AI ?感|生成感|油腻|过饱和|过度', '降低生成感，避免油腻和过饱和',
         '避免过度光滑、过度饱和和堆砌细节带来的生成感。'),
    ),
}
COMPILED = {dim: [(key, re.compile(pattern), phrase, guidance) for key, pattern, phrase, guidance in points]
            for dim, points in POINTS.items()}


def quotes_of(doc):
    """Every owner comment once, whichever dimensions it was filed under."""
    seen = {}
    for dim in doc['dimensions'].values():
        for q in dim['items']:
            seen.setdefault((q['message'], q['text']), q)
    for q in doc.get('other', []):
        seen.setdefault((q['message'], q['text']), q)
    return sorted(seen.values(), key=lambda q: (q.get('time') or '', q['message'], q['text']))


def general(role):
    """Filed under the series itself: what the owner said of all its characters (desktop.contributions.GENERAL)."""
    return role.endswith('/系列通用')


def rule_state(quotes, decision):
    adopted = [q for q in quotes if q['adoption'] != 'unverified']
    roles = sorted({q['role'] for q in quotes})
    sessions = {q['session'] for q in quotes}
    if len(roles) >= 2 or any(general(role) for role in roles):
        scope = 'series'
    elif len(quotes) >= 2:
        scope = 'role'
    else:
        scope = 'once'
    if adopted:
        status = 'established'
    elif len(quotes) >= 2 and (len(sessions) >= 2 or len({q['role'] for q in quotes}) >= 2):
        status = 'review'      # raised repeatedly, never proven kept: worth one decision from the owner
    else:
        status = 'candidate'
    auto = True
    if decision.get('status') == 'accepted':
        status, auto = 'established', False
    elif decision.get('status') == 'rejected':
        status, auto = 'rejected', False
    if decision.get('scope') in dict(SCOPES):
        scope = decision['scope']
    return status, scope, auto, adopted, roles


def _evidence(quotes):
    """Before/after material of the adopted comments behind a rule, one entry per comment."""
    sheets, pairs = [], []
    for q in quotes:
        if q['adoption'] == 'unverified':
            continue
        if q.get('comparison') and q['comparison'] not in sheets:
            sheets.append(q['comparison'])
        if q.get('before') and q.get('after'):
            pairs.append(dict(before=q['before'], after=q['after'], role=q['role'], sheet=q.get('comparison', '')))
    return sheets, pairs


def _rule(rule_id, dim, title, guidance, found, decision, **extra):
    status, scope, auto, adopted, roles = rule_state(found, decision)
    sheets, pairs = _evidence(found)
    rule = dict(id=rule_id, dimension=dim, title=(decision.get('statement') or title), guidance=guidance,
                reworded=bool(decision.get('statement')), status=status, scope=scope, auto=auto, quotes=found,
                adopted=len(adopted), roles=roles, sessions=len({q['session'] for q in found}),
                comparisons=sheets, pairs=pairs, applies_when='', not_when='', question='', works=[], origin='catalog',
                chapter_title='')
    rule.update(extra)
    return rule


def _catalog_rules(quotes, decisions):
    rules, used = [], set()
    for dim, _ in CHAPTERS:
        for key, pattern, phrase, guidance in COMPILED[dim]:
            found = [q for q in quotes if pattern.search(q['text'])]
            if found:
                used.update((q['message'], q['text']) for q in found)
                rules.append(_rule(f'{dim}.{key}', dim, phrase, guidance, found, decisions.get(f'{dim}.{key}', {})))
    return rules, used


def _analysis_rules(quotes, decisions, analysis):
    """Rules drafted by the style analysis. What counts as adopted is decided here, from the archive."""
    from desktop.style.analysis import quote_id
    by_id = {quote_id(q): q for q in quotes}
    rules, used = [], set()
    for item in analysis['rules']:
        found = [by_id[e] for e in item['evidence'] if e in by_id]
        used.update((q['message'], q['text']) for q in found)
        rule_id = 'ai.' + item['id']
        decision = decisions.get(rule_id, {})
        rule = _rule(rule_id, item['chapter'], item['title'], item['guidance'], found, decision, origin='analysis',
                     applies_when=item['applies_when'], not_when=item['not_when'], chapter_title=item['chapter_title'],
                     works=[analysis.get('work_paths', {}).get(w) for w in item['works'] if analysis.get('work_paths', {}).get(w)])
        roles = {q['role'] for q in found}
        if 'scope' not in decision:
            rule['scope'] = item['scope'] if item['scope'] != 'series' or len(roles) != 1 or any(map(general, roles)) else 'role'
        if 'status' not in decision:
            if not found:
                rule.update(status='review', question=item['needs_owner'] or '这是 Codex 从作品中观察到的特点，没有你的修改意见作依据。要把它作为规范吗？')
            elif not rule['adopted']:
                rule.update(status='review' if len(found) >= 2 else 'candidate',
                            question='相关意见还没有在定稿中核实保留。' + item['needs_owner'])
            elif item['needs_owner']:
                rule.update(status='review', question=item['needs_owner'])
            else:
                rule['status'] = 'established'
        rules.append(rule)
    return rules, used


def build(doc, decisions=None, analysis=None):
    """Chapters of rules for the overview and the chapter pages.

    With a style analysis the rules are the ones it drafted; without one, the built-in catalog stands in.
    """
    decisions = decisions or {}
    quotes = quotes_of(doc) if doc else []
    if analysis:
        every, used = _analysis_rules(quotes, decisions, analysis)
    else:
        every, used = _catalog_rules(quotes, decisions)
    order = {s: n for n, s in enumerate(STATUS)}
    scopes = {s: n for n, (s, _) in enumerate(SCOPES)}
    names = list(CHAPTERS) + ([('other', '目录之外的发现')] if any(r['dimension'] == 'other' for r in every) else [])
    chapters = []
    for dim, title in names:
        rules = [r for r in every if r['dimension'] == dim]
        rules.sort(key=lambda r: (order[r['status']], scopes[r['scope']], -r['adopted'], -len(r['quotes']), r['id']))
        core = [r for r in rules if r['status'] == 'established' and r['scope'] == 'series']
        shown = core or [r for r in rules if r['status'] == 'established']
        pictures = {}
        for r in shown:
            for c in r['comparisons']:
                pictures.setdefault(c.split('/')[2] if c.count('/') > 2 else c, c)   # one per character
        chapters.append(dict(key=dim, title=title, rules=rules, core=len(core),
                             summary='，'.join(r['title'] for r in shown[:3]),
                             established=len([r for r in rules if r['status'] == 'established']),
                             adopted=len({(q['message'], q['text']) for r in shown for q in r['quotes']
                                          if q['adoption'] != 'unverified'}),
                             roles=sorted({role for r in shown for role in r['roles']}),
                             comparisons=list(pictures.values())[:3],
                             works=list(dict.fromkeys(w for r in shown for w in r['works']))[:3]))
    loose = [q for q in quotes if (q['message'], q['text']) not in used]
    counts = {scope: sum(r['status'] == 'established' and r['scope'] == scope for r in every) for scope, _ in SCOPES}
    counts['once'] += sum(q['adoption'] != 'unverified' for q in loose)
    conflicts = []
    if analysis:
        from desktop.style.analysis import quote_id
        by_id = {quote_id(q): q for q in quotes}
        for item in analysis['conflicts']:
            found = [by_id[e] for e in item['evidence'] if e in by_id]
            key = 'conflict.' + storage.digest('|'.join(sorted(item['evidence'])).encode())[:12]
            if len(found) >= 2 and decisions.get(key, {}).get('status') is None:
                conflicts.append(dict(id=key, note=item['note'], question=item['question'], quotes=found))
    return dict(schema=SCHEMA, chapters=chapters, loose=loose, counts=counts, conflicts=conflicts,
                source='analysis' if analysis else 'catalog', summary=(analysis or {}).get('summary', ''),
                analysed=(analysis or {}).get('imported_at', '')[:10],
                unanalysed=sum(q['adoption'] != 'unverified' for q in loose) if analysis else 0,
                review=[r for r in every if r['status'] == 'review'],
                role_rules=[r for r in every if r['status'] == 'established' and r['scope'] == 'role'],
                once=[r for r in every if r['status'] == 'established' and r['scope'] == 'once'])


def decisions(root, series):
    data = storage.read_document(root, [*model.library(root, series), DECISIONS])
    if data is None:
        return {}
    doc = json.loads(data)
    if doc.get('schema') != SCHEMA or doc.get('series') != series:
        raise ValueError('设定集记录格式不符')
    return doc['rules']


def decide(root, series, rule_id, **change):
    """Record the owner's decision on one rule: status accepted/rejected/None, scope, statement."""
    dim, _, key = rule_id.partition('.')
    known = (re.fullmatch(r'[a-z0-9][a-z0-9-]{1,40}', key) if dim == 'ai' else
             re.fullmatch(r'[0-9a-f]{12}', key) if dim == 'conflict' else
             any(key == point[0] for point in POINTS.get(dim, ())))
    if not known:
        raise ValueError('未知的规范条目')
    if change.get('status') not in (None, 'accepted', 'rejected') or change.get('scope') not in (None, *dict(SCOPES)):
        raise ValueError('无效的规范设置')
    rules = decisions(root, series)
    entry = dict(rules.get(rule_id, {}))
    for name in ('status', 'scope', 'statement'):
        if name in change:
            value = change[name]
            if name == 'statement':
                value = ' '.join(str(value or '').split())[:120]
            if value:
                entry[name] = value
            else:
                entry.pop(name, None)
    if entry:
        rules[rule_id] = entry
    else:
        rules.pop(rule_id, None)
    return keep_decisions(root, series, rules)


def keep_decisions(root, series, rules):
    data = json.dumps(dict(schema=SCHEMA, series=series, rules=rules), ensure_ascii=False, indent=1,
                      sort_keys=True).encode('utf-8')
    base = model.library(root, series)
    model.ensure_library(root, series)
    storage.replace_current(root, [*base, DECISIONS], data,
                            lambda blob: [*base, 'versions', 'bible', storage.digest(blob) + '.json'])
    return rules
