"""Style brief: the current state of a series' style library in one file that agent skills read.

The skills hold the working method; the rules themselves stay here. After every change of the library the
page writes ``agent-brief.json`` beside it. It lists only what is established: rules drafted by the analysis
or the catalog whose evidence is an adopted comment of the owner, or which the owner accepted. Open questions
and conflicts are listed apart and marked as not being rules. ``basis`` holds the hashes of the documents the
brief was made from, so a reader can tell when the library has moved on.
"""
from datetime import datetime, timezone
import json
import re

from desktop.style import analysis, bible, collect, layers, material, model, rules, storage

SCHEMA = 'artarchive.style.brief/1'
NAME = 'agent-brief.json'
BASIS = ('feedback.json', analysis.CURRENT, bible.DECISIONS, model.EXEMPLARS, rules.CONFIRMED, material.NAME)
NEGATIVE = re.compile(r'不要|不能|不可|别再|避免|禁止|不许|去掉|太.{1,8}了')


def _folder(role):
    return role.split('/')[-1]


def basis(root, series):
    found = {}
    for name in BASIS:
        data = storage.read_document(root, [*model.library(root, series), name])
        found[name] = storage.digest(data) if data is not None else ''
    shared = storage.read_document(root, [storage.STYLE_ROOT, layers.NAME])
    found['../' + layers.NAME] = storage.digest(shared) if shared is not None else ''
    return found


def build(root, series, now=None):
    """The brief as a dictionary. A series with no organized comments yet still has its inherited layers."""
    doc = collect.saved(root, series)
    findings = analysis.current(root, series)
    book = bible.build(doc, bible.decisions(root, series), findings)
    chosen = model.exemplars(root, series)
    works = chosen or model.suggested_exemplars(root, series)
    titles = {c['key']: c['title'] for c in book['chapters']}
    listed = []
    for chapter in book['chapters']:
        for rule in chapter['rules']:
            if rule['status'] != 'established':
                continue
            adopted = [q for q in rule['quotes'] if q['adoption'] != 'unverified']
            listed.append(dict(
                id=rule['id'], chapter=chapter['key'], chapter_title=rule['chapter_title'] or titles[chapter['key']],
                title=rule['title'], guidance=rule['guidance'], scope=rule['scope'],
                roles=[_folder(r) for r in rule['roles']], applies_when=rule['applies_when'], not_when=rule['not_when'],
                adopted=rule['adopted'], accepted_by_owner=not rule['auto'],
                quotes=[dict(text=q['text'], role=_folder(q['role']), time=(q.get('time') or '')[:10]) for q in adopted[:4]],
                pairs=[dict(before=p['before'], after=p['after'], role=_folder(p['role'])) for p in rule['pairs'][:2]],
                works=rule['works'][:4]))
    experience = [dict(text=q['text'], role=_folder(q['role']), time=(q.get('time') or '')[:10],
                       avoid=bool(NEGATIVE.search(q['text'])))
                  for q in (bible.quotes_of(doc) if doc else []) if q['adoption'] != 'unverified']
    tiers = layers.read(root)
    meta = layers.series_meta(tiers, series)
    kind = tiers['disciplines'][meta['discipline']]
    return dict(
        discipline=dict(key=meta['discipline'], title=kind['title'], asset_types=kind['asset_types']),
        ownership=meta['ownership'], confidential=meta['ownership'] == 'company',
        layers=dictated(tiers, series),
        schema=SCHEMA, series=series, generated_at=(now or datetime.now(timezone.utc)).isoformat(timespec='seconds'),
        basis=basis(root, series), source=book['source'], summary=book['summary'],
        role_types=(findings or {}).get('role_types', []),
        exemplars=[dict(path=w['path'], role=w['path'].split('/')[2] if w['path'].count('/') >= 3 else '',
                        note=w.get('note', ''), chosen_by_owner=bool(chosen)) for w in works],
        rules=listed, experience=experience, material=material.for_agents(material.saved(root, series)),
        pending=[dict(title=r['title'], question=r['question']) for r in book['review']],
        conflicts=[dict(question=c['question'], note=c['note']) for c in book['conflicts']],
        counts=dict(rules=len(listed), experience=len(experience), pending=len(book['review']) + len(book['conflicts'])))


def current(root, series):
    data = storage.read_document(root, [*model.library(root, series), NAME])
    if data is None:
        return None
    doc = json.loads(data)
    return doc if doc.get('schema') == SCHEMA and doc.get('series') == series else None


def sync(root, series):
    """Write the brief when the library changed since the last one. Returns (brief, written)."""
    old = current(root, series)
    if old is not None and old.get('basis') == basis(root, series) and (old['exemplars'] or not model.suggested_exemplars(root, series, 1)):
        return old, False
    doc = build(root, series)
    model.ensure_library(root, series)
    data = json.dumps(doc, ensure_ascii=False, indent=1, sort_keys=True).encode('utf-8')
    base = model.library(root, series)
    storage.replace_current(root, [*base, NAME], data,
                            lambda blob: [*base, 'versions', 'brief', storage.digest(blob) + '.json'])
    return doc, True


def dictated(tiers, series):
    """The rules the owner dictated that apply to a series, upper layers first, as a brief lists them."""
    return [{k: r[k] for k in ('id', 'layer', 'discipline', 'item', 'asset_type', 'text', 'avoid', 'source')}
            for r in layers.resolve(tiers, series)]


def for_role(doc, role):
    """The part of a brief that applies to one character: series rules, plus what belongs to that character."""
    folder = _folder(role)
    keep = lambda rule: rule['scope'] == 'series' or folder in rule['roles']
    plain = lambda name: name.lstrip('0123456789 ._-')
    learned = doc.get('material') or {}
    mine = lambda items: [item for item in items if not item['role'] or plain(item['role']) == plain(folder)]
    return {**doc, 'role': folder, 'rules': [r for r in doc['rules'] if keep(r)],
            'material': {key: mine(value) if isinstance(value, list) else value for key, value in learned.items()},
            'layers': [r for r in doc.get('layers', []) if r['layer'] != 'item' or plain(r['item']) == plain(folder)]}
