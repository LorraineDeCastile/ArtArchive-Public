"""Link new Codex sessions that are clearly about one Water Margin role, without a dialog.

Only the owner's own requests are read, locally and read-only. A session is linked by itself only
when those requests name exactly one catalogued role, that role has one folder in a Water Margin
series, and the session carries pictures. Everything else is kept as a suggestion for the owner to
confirm; nothing is copied, moved or deleted, and no authorship is claimed here.
"""
from hashlib import sha256
from pathlib import Path
import json
import re
from desktop import contributions, contribution_sources as sources, curation, drive, history, library
from desktop.local import linked

FORMAT = 1
BUDGET = 300 * 1024**2          # session bytes read per check, so the first run never blocks for long
FILING = re.compile('文件夹|目录|云端|归档|备份|角色编号|手绘记录|创作记录')


def key(owner):
    return 'contribution-auto-' + contributions.owner_key(owner)


def targets(root, catalog):
    """Role folders an automatic link may point to: Water Margin only, one folder per character."""
    known = {(project, name) for project, name, _ in catalog.roles.values()}
    found = {}
    for role in drive.role_dirs(root):
        series, folder = role.split('/')
        person = (series, library.role_folder(folder)[0])
        if ('水浒' in series or '水滸' in series) and person in known:
            found.setdefault(person, []).append(role)
    return {person: roles[0] for person, roles in found.items() if len(roles) == 1}


def _tail(path, offset):
    with path.open('rb') as f:
        f.seek(max(0, offset - 1024))
        return sha256(f.read(min(offset, 1024))).hexdigest()


def read(path, sid, catalog, cached=None, stop=lambda: False):
    """Count which roles the owner's art requests name. Continues where the last read stopped."""
    path = Path(path)
    if any(linked(p) for p in (path, *path.parents)):
        raise ValueError('会话原件包含链接')
    before = path.stat()
    cached = cached or {}
    resume = (cached.get('format') == FORMAT and 0 < cached.get('offset', 0) <= before.st_size
              and cached.get('tail') == _tail(path, cached['offset']))
    names = dict(cached.get('names', {})) if resume else {}
    noise = cached.get('noise', 0) if resume else 0
    pictures = cached.get('pictures', False) if resume else False
    offset = cached['offset'] if resume else 0
    people = sorted({(project, name) for project, name, _ in catalog.roles.values() if name})
    with path.open('rb') as source:
        try:
            actual = json.loads(source.readline(history.LINE_LIMIT)).get('payload', {}).get('id')
        except (ValueError, UnicodeError):
            actual = None
        if actual != sid:
            raise ValueError('会话 ID 与原件不一致')
        source.seek(offset)
        while source.tell() < before.st_size:
            if stop():
                raise InterruptedError('已停止检查')
            line = source.readline(history.LINE_LIMIT + 1)
            if len(line) > history.LINE_LIMIT:
                while not line.endswith(b'\n') and source.tell() < before.st_size:
                    line = source.readline(history.LINE_LIMIT + 1)
                if not line.endswith(b'\n'):
                    break
                offset = source.tell()
                continue
            if not line.endswith(b'\n'):
                break                           # a line still being written is read next time
            offset = source.tell()
            try:
                speaker, texts, refs = history.parts(json.loads(line))
            except (ValueError, UnicodeError):
                continue
            if speaker not in ('user', 'generated'):
                continue
            if any(ref.startswith('data:image/') or Path(ref).suffix.lower() in history.IMAGE_EXT
                   for ref in refs if not ref.startswith(('http:', 'https:'))):
                pictures = True
            if speaker != 'user':
                continue
            raw = '\n'.join(texts)
            declared = curation.attachment_paths(raw)
            pictures = pictures or bool(declared)
            text = curation.request_text(raw)
            if not text or text.startswith('<send_user_message_question_reply>'):
                continue
            if (sources.NOISE.search(text) or curation.ADMIN.search(text)
                    or FILING.search(text) and not sources.SELF.search(text)):
                noise += 1
                continue
            scope = text + ' ' + ' '.join(declared)
            for project, name in people:
                if name in scope:
                    label = project + '/' + name
                    names[label] = names.get(label, 0) + 1
    return dict(format=FORMAT, offset=offset, tail=_tail(path, offset), size=before.st_size,
                stamp=before.st_mtime_ns, names=names, noise=noise, pictures=pictures)


def decide(state, allowed):
    """('auto', role folder) only for an unambiguous art session; otherwise a suggestion or nothing."""
    names = state['names']
    if not names:
        return 'none', '', []
    people = sorted(names, key=names.get, reverse=True)
    if len(people) == 1:
        project, name = people[0].split('/', 1)
        role = allowed.get((project, name), '')
        if role and state['pictures'] and state['noise'] <= names[people[0]]:
            return 'auto', role, [name]
    return 'confirm', '', [p.split('/', 1)[1] for p in people[:4]]


def run(root, owner, rows, catalog, store, stop=lambda: False, budget=BUDGET):
    """Check sessions not linked yet; link the clear ones. Returns the new links' (session, role)."""
    allowed = targets(root, catalog)
    if not allowed:
        return []
    linked_ids = {doc['session'] for doc in contributions.links(root, owner)}
    refused = {sid for sid, _ in contributions.dismissed(root, owner)}
    memory = store.get(key(owner), {})
    notes = {sid: note for sid, note in memory.get('notes', {}).items() if sid not in linked_ids}
    states = memory.get('states', {})
    made = []
    for row in rows:                                  # newest first, as discover() returns them
        sid = row['id']
        if stop() or budget <= 0:
            break
        # Only this computer's own Codex files are read. A copy that exists only on the Drive belongs to
        # another device, which links it itself; reading it here would pull it through the Drive cache.
        local = [p for p in row['paths'] if root not in Path(p).parents]
        if sid in linked_ids or sid in refused or not local:
            continue
        path = Path(local[0])
        try:
            stat = path.stat()
            cached = states.get(sid, {})
            if cached.get('size') == stat.st_size and cached.get('stamp') == stat.st_mtime_ns:
                continue
            budget -= max(0, stat.st_size - (cached.get('offset', 0) if cached.get('format') == FORMAT else 0))
            state = read(path, sid, catalog, cached, stop)
        except InterruptedError:
            break
        except (OSError, ValueError):
            continue
        states[sid] = state
        verdict, role, people = decide(state, allowed)
        if verdict == 'auto':
            contributions.link(root, owner, sid, role, title=row.get('title', ''), auto=True)
            made.append((sid, role))
            notes.pop(sid, None)
            states.pop(sid, None)
        elif verdict == 'confirm':
            notes[sid] = people
        else:
            notes.pop(sid, None)
    store.set(key(owner), dict(states=states, notes=notes))
    return made


def pending(store, owner):
    """Sessions that mention roles but were not clear enough to link: {session: [role names]}."""
    return store.get(key(owner), {}).get('notes', {})
