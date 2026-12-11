"""An import asked for on one computer and done by the computer that holds the session's original.

She types a session's ID or title wherever she is. A computer that does not hold the original leaves a small note
among the session links on the Drive; every computer looks at the open notes in its background check, and the
one that holds the original imports the session by the same code as when she imports it there herself, then
leaves what it found beside the note. Notes are written once and never changed. Without the Drive the note waits
in this computer's own settings and is written when the Drive is back.
"""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
import platform
from desktop import contributions, contribution_auto, contribution_sources as sources, drive

REQUEST = 'artarchive-contributions-request/1'
ANSWER = 'artarchive-contributions-answer/1'
DAYS = 30                       # a request nobody could answer for this long is no longer looked at or shown
SHOWN = 5
_READ = {}                      # notes are named by their content: each is read from the Drive once


def device():
    return platform.node()[:120] or '这台电脑'


def _parts(owner):
    return [drive.CODEX, 'ArtArchive会话索引', contributions.owner_key(owner), 'requests']


def _write(root, owner, doc):
    data = contributions.packed(doc)
    name = sha256(data).hexdigest()
    contributions.immutable(root, [*_parts(owner), name + '.json'], data)
    _READ[name] = doc
    return name


def _waiting(owner):
    return 'contribution-requests-' + contributions.owner_key(owner)


def seen_key(owner):
    return 'contribution-requests-seen-' + contributions.owner_key(owner)


def send(root, store, owner, words, instead=''):
    """Ask whichever computer holds this session to import it. Returns (request, sent): not sent means the Drive
    could not be written now and the request waits on this computer. The same words are not asked twice."""
    words = ' '.join(str(words).split())[:200]
    if not words:
        raise ValueError('请输入会话 ID 或标题')
    same = lambda item: item['words'].casefold() == words.casefold()
    if root:
        try:
            for item in listing(root, owner):
                if same(item) and item['state'] == 'waiting':
                    return item, True
        except (OSError, ValueError):
            pass
    doc = dict(schema=REQUEST, owner=contributions.owner_key(owner), words=words, device=device(),
               time=datetime.now(timezone.utc).isoformat(timespec='seconds'))
    if instead:
        doc['instead'] = instead
    if root:
        try:
            return dict(doc, id=_write(root, owner, doc), answers=[], state='waiting'), True
        except (OSError, ValueError):
            pass
    kept = store.get(_waiting(owner), [])
    if not any(same(item) for item in kept):
        store.set(_waiting(owner), [*kept, doc][-20:])
    return dict(doc, id='', answers=[], state='unsent'), False


def unsent(store, owner):
    return [dict(doc, id='', answers=[], state='unsent') for doc in store.get(_waiting(owner), []) if isinstance(doc, dict) and doc.get('words')]


def flush(root, store, owner):
    """Write the requests that waited for the Drive. One that cannot be written yet keeps waiting."""
    kept = store.get(_waiting(owner), [])
    left = []
    for doc in kept:
        try:
            if isinstance(doc, dict) and doc.get('schema') == REQUEST and doc.get('owner') == contributions.owner_key(owner):
                _write(root, owner, doc)
        except (OSError, ValueError):
            left.append(doc)
    if left != kept:
        store.set(_waiting(owner), left)
    return len(kept) - len(left)


def listing(root, owner, now=None):
    """Her requests of the last weeks, newest first, each with its answers and where it stands:
    done (imported; `answer` is what was found), choose (`answer` offers sessions with a close title),
    waiting (`looked`: the computers that have looked and do not hold it)."""
    folder = drive.resolve(root, _parts(owner), reading=True)
    if not folder.is_dir() or sources.linked(folder):
        return []
    key = contributions.owner_key(owner)
    requests, answers = {}, []
    for path in folder.glob('*.json'):
        name = path.stem
        if name not in _READ:
            if sources.linked(path) or path.stat().st_size > 1024**2:
                continue
            try:
                _READ[name] = contributions.read_json(path)
            except ValueError:
                _READ[name] = {}
        doc = _READ[name]
        if not isinstance(doc, dict) or doc.get('owner') != key:
            continue
        if doc.get('schema') == REQUEST and isinstance(doc.get('words'), str) and doc['words'].strip():
            requests[name] = dict(doc, id=name, answers=[])
        elif doc.get('schema') == ANSWER and doc.get('outcome') in ('done', 'choose', 'absent', 'failed'):
            answers.append(doc)
    for doc in answers:
        if doc.get('request') in requests:
            requests[doc['request']]['answers'].append(doc)
    replaced = {item.get('instead') for item in requests.values()}
    limit = ((now or datetime.now(timezone.utc)) - timedelta(days=DAYS)).isoformat(timespec='seconds')
    found = []
    for item in requests.values():
        if item['id'] in replaced or str(item.get('time', '')) < limit:
            continue
        done = [a for a in item['answers'] if a['outcome'] == 'done' and isinstance(a.get('report'), dict)]
        offer = [a for a in item['answers'] if a['outcome'] == 'choose' and a.get('candidates')]
        item['state'] = 'done' if done else 'choose' if offer else 'waiting'
        item['answer'] = (done or offer or [None])[0]
        item['looked'] = sorted({str(a.get('device', '')) for a in item['answers'] if a['outcome'] in ('absent', 'failed')})
        found.append(item)
    return sorted(found, key=lambda item: str(item.get('time', '')), reverse=True)


def serve(root, owner, rows, catalog, store, stop=lambda: False, tried=None):
    """Answer the open requests from what this computer holds. The session a request names for certain is
    imported here, whole, as when she imports it at this computer; close titles are offered back to her; a
    computer without it says so once. Returns the requests imported now, with what was found.
    tried: requests whose import failed since the program started; they are not read again until it restarts."""
    tried = set() if tried is None else tried
    mine = [row for row in rows if any(root not in Path(p).parents for p in row.get('paths', []))]
    here = device()
    answer = lambda item, outcome, **more: _write(root, owner, dict(schema=ANSWER, owner=contributions.owner_key(owner),
                                                                    request=item['id'], device=here, outcome=outcome, **more))
    made = []
    for item in listing(root, owner):
        if stop():
            break
        if item['state'] == 'done' or item['id'] in tried:
            continue
        found, sure = contribution_auto.match(mine, item['words'])
        try:
            if sure and len(found) == 1:
                try:
                    report = contribution_auto.adopt(root, owner, found[0], catalog, store, stop)
                except InterruptedError:
                    break
                except (OSError, ValueError, KeyError) as error:
                    tried.add(item['id'])
                    answer(item, 'failed', reason=str(error)[:200])
                    continue
                answer(item, 'done', report=report, time=datetime.now(timezone.utc).isoformat(timespec='seconds'))
                made.append((item, report))
            elif found:
                answer(item, 'choose', candidates=[dict(id=row['id'], title=str(row.get('title', ''))[:200], date=str(row.get('date', ''))[:10])
                                                   for row in found[:8]])
            else:
                answer(item, 'absent')
        except (OSError, ValueError):
            continue                                 # the Drive could not be written now: the next check answers
    return made
