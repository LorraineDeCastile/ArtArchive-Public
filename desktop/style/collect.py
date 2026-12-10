"""Feed the owner's archived revision comments into the style library.

Source: the 人工设计贡献 record of every role in the series (written by desktop.contributions from the linked
Codex sessions; what each computer read from the sessions it holds, added up). Those documents hold only the
owner's own messages; AI replies were never stored as instructions, so no AI output can reach the style
library through this path. A comment counts as verified
when its pixel check confirmed the change was kept in the current work.
"""
import json

from desktop import contributions, drive
from desktop.style import feedback, model, rules, storage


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
    return rows, verified, skipped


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
            if doc.get('schema') == contributions.SCHEMA and doc.get('role') == role:
                docs.append(doc)
    return contributions.combined(docs)


def refresh(root, owner, series):
    """Re-organize the series' comments and save the result; returns (document, skipped roles)."""
    model.ensure_library(root, series)
    rows, verified, skipped = entries(root, owner, series)
    doc = feedback.organize(series, rows, verified, rules.confirmed(root, series))
    feedback.save(root, series, doc)
    return doc, skipped


def saved(root, series):
    data = storage.read_document(root, [*model.library(root, series), 'feedback.json'])
    if data is None:
        return None
    doc = json.loads(data)
    return doc if doc.get('schema') == feedback.SCHEMA and doc.get('series') == series else None
