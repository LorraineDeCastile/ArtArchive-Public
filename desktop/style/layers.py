"""Four layers of rules, each inheriting from the one above:

  personal    the owner's own taste and design principles, valid in every project
  discipline  a kind of work: character illustration, card art, Slot game art (with its asset types)
  series      one project or series; what the style library has kept per series so far
  item        one character, asset or task

A lower layer adds to the upper ones and may override single rules of them. Rules of one series are never
shown to another. A rule stated in conversation is taken down by an agent skill and arrives here through the
results inbox; it is the owner's instruction, kept with where it came from, and can be withdrawn.

Each series also records its discipline and whether it is private or company work. Company material is not
put into task packs that leave the computer unless the owner allows it for that series.
"""
from datetime import datetime, timezone
from hashlib import sha256
import json
import re

from desktop.local import linked
from desktop.style import storage

SCHEMA = 'artarchive.style.layers/1'
NAME = 'layers.json'
SESSION = 'artarchive.style.session/1'
LAYERS = (('personal', '个人通用'), ('discipline', '业务类型'), ('series', '项目或系列'), ('item', '单个角色或资产'))
DISCIPLINES = {
    'character-illustration': dict(title='角色插画', asset_types={}),
    'card': dict(title='卡牌', asset_types={}),
    'slot': dict(title='Slot 游戏美术', asset_types={}),      # asset types come with the owner's real specifications
}
SLUG = re.compile(r'[a-z0-9]+(-[a-z0-9]+)*')
MAX_RULES = 2000


def _empty():
    return dict(schema=SCHEMA, disciplines=json.loads(json.dumps(DISCIPLINES)), series={}, rules=[], withdrawn=[], seen=[])


def read(root):
    data = storage.read_document(root, [storage.STYLE_ROOT, NAME])
    if data is None:
        return _empty()
    doc = json.loads(data)
    if doc.get('schema') != SCHEMA:
        raise ValueError('规则层级记录格式不符')
    for key, value in DISCIPLINES.items():           # disciplines and asset types added by later versions
        known = doc['disciplines'].setdefault(key, json.loads(json.dumps(value)))
        for asset, title in value['asset_types'].items():
            known['asset_types'].setdefault(asset, title)
    return doc


def _save(root, doc):
    data = json.dumps(doc, ensure_ascii=False, indent=1, sort_keys=True).encode('utf-8')
    storage.replace_current(root, [storage.STYLE_ROOT, NAME], data,
                            lambda blob: [storage.STYLE_ROOT, '_versions', 'layers', storage.digest(blob) + '.json'])
    return doc


def series_meta(doc, series):
    """Discipline and ownership of a series; guessed from its name until the owner sets them."""
    guess = 'slot' if 'slot' in series.casefold() or '老虎机' in series else 'card' if '卡牌' in series else 'character-illustration'
    return {'discipline': guess, 'ownership': 'private', 'allow_packs': False, **doc['series'].get(series, {})}


def set_series(root, series, **change):
    doc = read(root)
    meta = dict(doc['series'].get(series, {}))
    if 'discipline' in change:
        if change['discipline'] not in doc['disciplines']:
            raise ValueError('未知的业务类型')
        meta['discipline'] = change['discipline']
    if 'ownership' in change:
        if change['ownership'] not in ('private', 'company'):
            raise ValueError('归属只能是私人或公司')
        meta['ownership'] = change['ownership']
        meta['allow_packs'] = False                      # a change of ownership never carries an earlier permission over
    if 'allow_packs' in change:
        meta['allow_packs'] = bool(change['allow_packs'])
    doc['series'][series] = meta
    return _save(root, doc)


def may_leave_computer(root, series):
    """Whether material of this series may go into a task pack for an AI service or a cloud environment."""
    meta = series_meta(read(root), series)
    return meta['ownership'] == 'private' or meta['allow_packs']


def _clean(rule, doc, known_series):
    """A validated rule, or None. Text is the owner's wording and is kept as given."""
    layer = rule.get('layer')
    text = ' '.join(str(rule.get('text', '')).split())[:400]
    if layer not in dict(LAYERS) or not text:
        return None
    discipline, series = str(rule.get('discipline') or ''), str(rule.get('series') or '')
    item, asset = ' '.join(str(rule.get('item') or '').split())[:80], str(rule.get('asset_type') or '')
    if layer == 'personal':
        discipline = series = item = asset = ''
    elif layer == 'discipline':
        series = item = ''
        if not SLUG.fullmatch(discipline) or len(discipline) > 40:
            return None
    else:
        if series not in known_series or (layer == 'item' and not item):
            return None
        discipline = ''
        item = item if layer == 'item' else ''
    if asset and not (SLUG.fullmatch(asset) and len(asset) <= 40):
        return None
    return dict(layer=layer, discipline=discipline, series=series, item=item, asset_type=asset, text=text,
                avoid=bool(rule.get('avoid')), overrides=[str(o)[:60] for o in (rule.get('overrides') or [])[:20] if isinstance(o, str)])


def add_rule(root, known_series, rule, source='本人口述', key=None, now=None):
    """Record one rule of the owner. Returns its id, or None when it is invalid or already there."""
    doc = read(root)
    clean = _clean(rule, doc, known_series)
    if clean is None:
        return None
    place = (clean['layer'], clean['discipline'], clean['series'], clean['item'], clean['asset_type'], clean['text'])
    rule_id = 'r-' + sha256((key or '|'.join(place)).encode()).hexdigest()[:16]
    if rule_id in doc['withdrawn'] or any(r['id'] == rule_id or tuple(r[k] for k in ('layer', 'discipline', 'series', 'item', 'asset_type', 'text')) == place
                                          for r in doc['rules']) or len(doc['rules']) >= MAX_RULES:
        return None
    if clean['layer'] == 'discipline' and clean['discipline'] not in doc['disciplines']:
        doc['disciplines'][clean['discipline']] = dict(title=clean['discipline'], asset_types={})
    if clean['asset_type'] and clean['discipline'] in doc['disciplines']:
        doc['disciplines'][clean['discipline']]['asset_types'].setdefault(clean['asset_type'], clean['asset_type'])
    doc['rules'].append(dict(clean, id=rule_id, source=source[:60],
                             added_at=(now or datetime.now(timezone.utc)).isoformat(timespec='seconds')))
    _save(root, doc)
    return rule_id


def withdraw(root, rule_id):
    doc = read(root)
    if not any(r['id'] == rule_id for r in doc['rules']):
        raise ValueError('没有这条规则')
    doc['rules'] = [r for r in doc['rules'] if r['id'] != rule_id]
    doc['withdrawn'] = sorted({*doc['withdrawn'], rule_id})
    return _save(root, doc)


def ingest(root, known_series):
    """Take in rules the owner dictated in agent sessions (results inbox). Returns how many were added."""
    place = storage.home(root).joinpath(*storage.RESULTS)
    if not place.is_dir() or linked(place):
        return 0
    seen, added, fresh = set(read(root)['seen']), 0, []
    for folder in sorted(place.iterdir()):
        path = folder / 'session.json'
        if folder.name in seen or linked(folder) or linked(path) or not path.is_file() or path.stat().st_size > 256 * 1024:
            continue
        try:
            record = json.loads(path.read_bytes().decode('utf-8-sig'))
        except (ValueError, UnicodeDecodeError):
            continue
        if not isinstance(record, dict) or record.get('schema') != SESSION or record.get('id') != folder.name:
            continue
        fresh.append(folder.name)
        for n, rule in enumerate((record.get('owner_rules') or [])[:40]):
            if isinstance(rule, dict) and rule.get('said_by') == 'owner':
                agent = str(record.get('agent') or '助手')[:20]
                added += bool(add_rule(root, known_series, rule, f'本人口述 · {agent} 记录', f'{folder.name}|{n}'))
    if fresh:
        doc = read(root)
        doc['seen'] = sorted({*doc['seen'], *fresh})[-5000:]
        _save(root, doc)
    return added


def resolve(doc, series, item=None, asset_type=None):
    """Rules that apply to a series (and optionally one item or asset type), upper layers first.

    A rule named in a lower rule's ``overrides`` is left out. Nothing of another series is included.
    """
    meta = series_meta(doc, series)
    plain = lambda name: name.replace('\\', '/').split('/')[-1].lstrip('0123456789 ._-')
    def applies(rule):
        if asset_type and rule['asset_type'] not in ('', asset_type):
            return False
        if rule['layer'] == 'personal':
            return True
        if rule['layer'] == 'discipline':
            return rule['discipline'] == meta['discipline']
        if rule['series'] != series:
            return False
        return rule['layer'] == 'series' or item is None or plain(rule['item']) == plain(item)
    order = {name: n for n, (name, _) in enumerate(LAYERS)}
    found = sorted((r for r in doc['rules'] if applies(r)), key=lambda r: (order[r['layer']], r['added_at'], r['id']))
    overridden = {o for r in found for o in r['overrides']}
    return [r for r in found if r['id'] not in overridden]
