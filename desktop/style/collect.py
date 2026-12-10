"""Feed the owner's archived revision comments into the style library.

Source: the newest 人工设计贡献 document of every role in the series (written by desktop.contributions from
the linked Codex sessions). Those documents hold only the owner's own messages; AI replies were never stored
as instructions, so no AI output can reach the style library through this path. A comment counts as verified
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
    for role in drive.role_dirs(root):
        if role.split('/', 1)[0] != series:
            continue
        try:
            doc = contributions.latest(root, role, owner)
        except (ValueError, OSError) as exc:
            skipped.append((role, str(exc)))
            continue
        if not doc:
            continue
        for record in doc.get('records', []):
            origin = (record.get('origins') or [{}])[0]
            if not record.get('id') or not record.get('instruction'):
                continue
            rows.append((role, dict(id=record['id'], speaker='user', text=record['instruction'],
                                    session=origin.get('session', ''), line=origin.get('line'),
                                    time=record.get('original_time') or origin.get('time', ''),
                                    personal=str(record.get('kind', '')).startswith('本人上传'),
                                    pictures=bool(record.get('images')),
                                    comparison=(record.get('comparison') or {}).get('path', ''))))
            if record.get('check', {}).get('status') == 'pixel-confirmed':
                verified.add(record['id'])
    return rows, verified, skipped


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
