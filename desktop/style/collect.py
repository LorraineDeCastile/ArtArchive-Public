"""Feed the owner's archived revision comments into the style library.

Sources: what she said about the series as a whole in a session she imported herself (contributions.imported;
her own words, confirmed once by that import), and the 人工设计贡献 record of every role in the series (written by desktop.contributions from the linked
Codex sessions; what each computer read from the sessions it holds, added up). Those documents hold only the
owner's own messages; AI replies were never stored as instructions, so no AI output can reach the style
library through this path. A comment counts as verified
when its pixel check confirmed the change was kept in the current work.
"""
from datetime import datetime, timezone
import json
import re

from desktop import contributions, drive
from desktop.style import bible, feedback, model, rules, storage

MERGED = 'merged.json'
MERGED_SCHEMA = 'artarchive.style.merged/1'
VOUCHED = 'imported.json'
VOUCHED_SCHEMA = 'artarchive.style.imported/1'


def entries(root, owner, series):
    """Yield (role, message) for feedback.organize, plus the set of verified message ids."""
    rows = []
    verified = set()
    skipped = []
    taken = contributions.index(root, owner)[1] if owner else {}     # an automatic link that was taken back counts no more
    members = model.family(root, series)             # series that share this library
    for role in drive.role_dirs(root):
        if role.split('/', 1)[0] not in members:
            continue
        try:
            doc = contributions.latest(root, role, owner, taken.get(role, ())) if owner else latest_any(root, role)
        except (ValueError, OSError) as exc:
            skipped.append((role, str(exc)))
            continue
        if not doc:
            continue
        for record in doc.get('records', []):
            origin = (record.get('origins') or [{}])[0]
            if not record.get('id') or not record.get('instruction'):
                continue
            pictures = doc.get('images') or {}
            pair = {side: (pictures.get((record.get('images') or {}).get(side)) or {}).get('path', '')
                    for side in ('before', 'after')}
            rows.append((role, dict(id=record['id'], speaker='user', text=record['instruction'], **pair,
                                    session=origin.get('session', ''), line=origin.get('line'),
                                    time=record.get('original_time') or origin.get('time', ''),
                                    personal=str(record.get('kind', '')).startswith('本人上传'),
                                    pictures=bool(record.get('images')),
                                    comparison=(record.get('comparison') or {}).get('path', ''))))
            if record.get('check', {}).get('status') == 'pixel-confirmed':
                verified.add(record['id'])
    from desktop.style import creation
    plain = lambda text: ''.join(text.split()).strip('。．.！!；;，,')
    known = {(role, plain(message['text'])) for role, message in rows}
    for role, message in creation.sessions(root, series):       # said in a skill session, not yet in the archive
        if (role, plain(message['text'])) not in known:
            rows.append((role, message))
    for role, message in general(root, owner, series) if owner else ():
        if (role, plain(message['text'])) not in known:
            known.add((role, plain(message['text'])))
            rows.append((role, message))
    return rows, verified, skipped


def general(root, owner, series):
    """(role, message) rows of what the owner said about the whole series in the sessions she imported.
    They are filed under the series itself, not under a character."""
    rows = []
    for sid, doc in sorted(contributions.imported(root, owner).items()):
        if doc.get('series') not in model.family(root, series):
            continue
        for item in doc['statements']:
            text = ' '.join(str(item.get('text', '')).split())[:2000] if isinstance(item, dict) else ''
            if text and re.fullmatch('[0-9a-f]{64}', str(item.get('id', ''))):
                rows.append((series + '/' + contributions.GENERAL,
                             dict(id=item['id'], speaker='user', text=text, session=sid, line=None, time=str(item.get('time', ''))[:40],
                                  personal=False, pictures=False, comparison='', before='', after='')))
    return rows


def vouch(root, series, rows):
    """Importing a session by its ID is the owner saying that her words about the series in it are her
    direction: each is confirmed once. One she later withdraws on its detail page stays withdrawn."""
    ids = {message['id'] for role, message in rows if role.endswith('/' + contributions.GENERAL)}
    if not ids:
        return 0
    base = model.library(root, series)
    data = storage.read_document(root, [*base, VOUCHED])
    doc = json.loads(data) if data is not None else {}
    seen = set(doc.get('messages', [])) if doc.get('schema') == VOUCHED_SCHEMA and doc.get('series') == series else set()
    fresh = ids - seen
    if fresh:
        rules.keep_confirmed(root, series, rules.confirmed(root, series) | fresh)
        blob = json.dumps(dict(schema=VOUCHED_SCHEMA, series=series, messages=sorted(seen | fresh)), ensure_ascii=False, indent=1,
                          sort_keys=True).encode('utf-8')
        storage.replace_current(root, [*base, VOUCHED], blob, lambda b: [*base, 'versions', 'imported', storage.digest(b) + '.json'])
    return len(fresh)


def latest_any(root, role):
    """A role's contribution record whichever account wrote it (the archive has one owner).

    The read-only preview has no signed-in account, so it cannot derive the owner's folder name.
    """
    parent = drive.resolve(root, contributions.archive_base(root, role, '')[:-1], reading=True)
    if not parent.is_dir():
        return None
    docs = []
    for folder in parent.iterdir():
        versions = folder / 'versions'
        if drive.linked(folder) or not versions.is_dir() or drive.linked(versions):
            continue
        for path in versions.glob('*.json'):
            if drive.linked(path):
                continue
            doc = contributions.read_json(path)
            if doc.get('schema') == contributions.SCHEMA and drive.current(root, doc.get('role')) == role:
                docs.append(doc)
    return contributions.combined(docs)


def merged(root, series):
    """{series: what was taken in} for the libraries already merged into this one."""
    try:
        data = storage.read_document(root, [*model.library(root, series), MERGED])
        doc = json.loads(data) if data is not None else {}
    except ValueError:                               # an unreadable note: merging again adds nothing twice
        return {}
    return doc.get('members', {}) if doc.get('schema') == MERGED_SCHEMA and doc.get('series') == series else {}


def _same(line):
    """What a rule line says, without its bullet, its evidence note, spaces and punctuation."""
    text = re.sub(r'^\s*(?:[-*·•]|\d+[.、)])\s*', '', line).split('（依据：')[0]
    return ''.join(ch for ch in text if ch.isalnum()).casefold()


def absorb(root, series):
    """Take in, once, what the other series of a shared library had settled in a library of their own.

    Before Water Margin and Three Kingdoms shared a library each kept its own. The owner's norms in such a
    library are added to the shared one: the rule lines of style.md, her confirmations, her decisions on rules
    (what she refused stays behind) and the role dossiers; her chosen exemplars join a chosen list, they do not
    replace the automatic one. Nothing is added twice, and where both libraries speak of the same thing the
    shared one keeps its own. The old folder is only read and stays exactly as it is. Each series is taken in
    once, so what the owner later removes from the shared library does not come back.
    Returns {series: number of items added} for what was taken in now.
    """
    done, taken = merged(root, series), {}
    for member in model.family(root, series)[1:]:
        old = [storage.STYLE_ROOT, member]
        try:
            if member in done or not storage.support_path(root, old).is_dir():
                continue
        except ValueError:                           # a link or an unsafe name: not a library of hers
            continue
        model.ensure_library(root, series)
        counts, whole = dict(rules=0, confirmed=0, decisions=0, dossiers=0, exemplars=0), True

        def document(name, schema):
            data = storage.read_document(root, [*old, name])
            doc = json.loads(data) if data is not None else {}
            return doc if doc.get('schema') == schema and doc.get('series') == member else {}
        try:                                         # rule lines, dimension by dimension
            data = storage.read_document(root, [*old, model.STYLE])
            if data is not None:
                text = start = model.current_style(root, series)
                theirs, ours = rules.sections(data.decode('utf-8')), rules.sections(text)
                for key, _ in model.DIMENSIONS:
                    have = {_same(line) for line in ours[key].splitlines()}
                    fresh = []
                    for line in map(str.strip, theirs[key].splitlines()):
                        if line and line != rules.PENDING and not line.startswith('#') and _same(line) not in have:
                            have.add(_same(line))
                            fresh.append(line)
                    if fresh:
                        text = rules.replace_section(text, key, '\n'.join(([] if ours[key] == rules.PENDING else [ours[key]]) + fresh))
                        counts['rules'] += len(fresh)
                if text != start:
                    model.adopt_style(root, series, text)
        except (ValueError, OSError):
            whole = False
        try:                                         # comments she confirmed as valid experience
            ids = rules.confirmed(root, series)
            fresh = {m for m in document(rules.CONFIRMED, rules.CONFIRMED_SCHEMA).get('messages', []) if isinstance(m, str)} - ids
            if fresh:
                rules.keep_confirmed(root, series, ids | fresh)
                counts['confirmed'] = len(fresh)
        except (ValueError, OSError):
            whole = False
        try:                                         # her decisions on rules; a refusal is not a norm to carry over
            kept = bible.decisions(root, series)
            fresh = {key: entry for key, entry in document(bible.DECISIONS, bible.SCHEMA).get('rules', {}).items()
                     if key not in kept and isinstance(entry, dict) and entry.get('status') != 'rejected'}
            if fresh:
                bible.keep_decisions(root, series, {**kept, **fresh})
                counts['decisions'] = len(fresh)
        except (ValueError, OSError):
            whole = False
        try:                                         # role dossiers; one the shared library already has is kept
            folder = storage.support_path(root, [*old, 'roles'])
            for path in sorted(folder.glob('*.md')) if folder.is_dir() else []:
                target = [*model.library(root, series), 'roles', path.name]
                if drive.linked(path) or storage.support_path(root, target).exists():
                    continue
                data = storage.read_document(root, [*old, 'roles', path.name])
                if data is not None:
                    storage.write_once(root, target, data)
                    counts['dossiers'] += 1
        except (ValueError, OSError):
            whole = False
        try:                                         # chosen exemplars, by what is recorded: no picture is opened
            chosen = model.exemplars(root, series)
            have = {item['path'] for item in chosen}
            fresh = [item for item in document(model.EXEMPLARS, model.EXEMPLAR_SCHEMA).get('items', [])
                     if isinstance(item, dict) and isinstance(item.get('path'), str) and item['path'] not in have
                     and item['path'].split('/')[0] in model.EXEMPLAR_AREAS
                     and drive.resolve(root, item['path'].split('/'), reading=True).is_file()]
            fresh = fresh[:max(0, model.MAX_EXEMPLARS - len(chosen))]
            if chosen and fresh:
                model.keep_exemplars(root, series, [*chosen, *fresh])
                counts['exemplars'] = len(fresh)
        except (ValueError, OSError):
            whole = False
        if not whole:
            continue                                 # tried again next time; what was added is not added twice
        done = {**done, member: dict(counts, at=datetime.now(timezone.utc).isoformat(timespec='seconds'))}
        data = json.dumps(dict(schema=MERGED_SCHEMA, series=series, members=done), ensure_ascii=False, indent=1,
                          sort_keys=True).encode('utf-8')
        base = model.library(root, series)
        storage.replace_current(root, [*base, MERGED], data,
                                lambda blob: [*base, 'versions', 'merged', storage.digest(blob) + '.json'])
        taken[member] = sum(counts.values())
    return taken


def refresh(root, owner, series):
    """Re-organize the series' comments and save the result; returns (document, skipped roles)."""
    model.ensure_library(root, series)
    absorb(root, series)
    rows, verified, skipped = entries(root, owner, series)
    vouch(root, series, rows)
    if owner:
        from desktop.style import material
        material.refresh(root, owner, series)        # what the AI said in the sessions she imported, sorted by her answer
    doc = feedback.organize(series, rows, verified, rules.confirmed(root, series))
    feedback.save(root, series, doc)
    return doc, skipped


def saved(root, series):
    data = storage.read_document(root, [*model.library(root, series), 'feedback.json'])
    if data is None:
        return None
    doc = json.loads(data)
    return doc if doc.get('schema') == feedback.SCHEMA and doc.get('series') == series else None
