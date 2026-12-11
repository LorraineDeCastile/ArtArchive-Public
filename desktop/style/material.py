"""Learning material: what the AI said about the art in the conversations the owner imported, sorted by her answer.

The style library reads a whole conversation, not only the owner's words. An AI's analysis, professional
knowledge, method, diagnosis or proposal can be worth learning from, but it is not her taste, so every
reply is kept under one of four headings, decided by what she answered:

  confirmed   she agreed in so many words: may be used as a basis, with her answer as the evidence
  knowledge   analysis, knowledge and method she neither took up nor refused: raises an agent's professional
              judgment, never stated as her preference, and gives way to her rules
  unverified  a proposal she did not answer: a suggestion, not a rule
  rejected    she refused it: not to be proposed again

The sorting is done by a word list on her answer, so it can be wrong; she can move any item, and what she
decides stays. Nothing here reaches the creation record, which holds her own contribution only.
"""
import json
import re

from desktop import contributions
from desktop.style import model, storage

SCHEMA = 'artarchive.style.material/1'
NAME = 'material.json'
DECISIONS = 'material-decisions.json'
DECISIONS_SCHEMA = 'artarchive.style.material-decisions/1'
STATES = (('confirmed', '你认可过的分析与方案'), ('knowledge', '专业知识与方法'),
          ('unverified', '未验证的建议'), ('rejected', '你否定过的方案'))
ID = re.compile('[0-9a-f]{64}')


def decisions(root, series):
    """{item: heading} for the items the owner moved herself."""
    data = storage.read_document(root, [*model.library(root, series), DECISIONS])
    doc = json.loads(data) if data is not None else {}
    if doc.get('schema') != DECISIONS_SCHEMA or doc.get('series') != series:
        return {}
    return {key: state for key, state in doc.get('items', {}).items() if ID.fullmatch(key) and state in dict(STATES)}


def decide(root, series, item, state):
    """The owner puts one item under another heading; every state of this record is versioned."""
    if not ID.fullmatch(item) or state not in dict(STATES):
        raise ValueError('学习资料的分类无效')
    chosen = {**decisions(root, series), item: state}
    data = json.dumps(dict(schema=DECISIONS_SCHEMA, series=series, items=chosen), ensure_ascii=False, indent=1, sort_keys=True).encode('utf-8')
    base = model.library(root, series)
    storage.replace_current(root, [*base, DECISIONS], data, lambda blob: [*base, 'versions', 'material-decisions', storage.digest(blob) + '.json'])
    return chosen


def gather(root, owner, series):
    """The material of every session imported into this library, with the owner's own sorting on top."""
    chosen = decisions(root, series)
    items, seen = [], set()
    for sid, doc in sorted(contributions.imported(root, owner).items()):
        if doc.get('series') not in model.family(root, series):
            continue
        for note in doc.get('dialogue') or []:
            if not isinstance(note, dict) or not ID.fullmatch(str(note.get('id', ''))) or note['id'] in seen:
                continue
            text = str(note.get('text', '')).strip()[:contributions.DIALOGUE_TEXT]
            found = note.get('state') if note.get('state') in dict(STATES) else 'unverified'
            if not text:
                continue
            seen.add(note['id'])
            items.append(dict(id=note['id'], session=sid, title=str(doc.get('title', ''))[:200], time=str(note.get('time', ''))[:40],
                              role=str(note.get('role', '')).split('/')[-1][:80], text=text, reply=str(note.get('reply', ''))[:400],
                              state=chosen.get(note['id'], found), found=found, by_owner=note['id'] in chosen))
    items.sort(key=lambda item: (item['time'], item['id']))
    return dict(schema=SCHEMA, series=series, items=items,
                counts={state: sum(item['state'] == state for item in items) for state, _ in STATES})


def saved(root, series):
    data = storage.read_document(root, [*model.library(root, series), NAME])
    doc = json.loads(data) if data is not None else {}
    return doc if doc.get('schema') == SCHEMA and doc.get('series') == series else None


def refresh(root, owner, series):
    """Gather again and keep the result when it changed. Returns the document."""
    doc = gather(root, owner, series)
    old = saved(root, series)
    if doc['items'] or old:
        if old != doc:
            data = json.dumps(doc, ensure_ascii=False, indent=1, sort_keys=True).encode('utf-8')
            base = model.library(root, series)
            storage.replace_current(root, [*base, NAME], data, lambda blob: [*base, 'versions', 'material', storage.digest(blob) + '.json'])
    return doc


def for_agents(doc, limit=40, length=600):
    """What a brief carries of it: the three headings an agent may read, shortened. Unverified suggestions are
    only counted: they are not guidance."""
    cut = lambda text: text if len(text) <= length else text[:length - 1] + '…'
    pick = lambda state: [dict(text=cut(item['text']), role=item['role'], reply=item['reply'][:200], time=item['time'][:10])
                          for item in (doc or {}).get('items', []) if item['state'] == state][-limit:]
    return dict(confirmed=pick('confirmed'), knowledge=pick('knowledge'), rejected=pick('rejected'),
                unverified=(doc or {}).get('counts', {}).get('unverified', 0))
