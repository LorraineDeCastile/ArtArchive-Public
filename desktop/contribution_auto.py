"""Find the art sessions among this computer's Codex sessions and link them to their role, without a dialog.

Only the owner's own requests are read, locally and read-only. A session is an art session when it carries
pictures and her requests about a catalogued role outweigh software and filing talk; everything else is left
out without a word. An art session is linked by itself when it names exactly one Water Margin role that has
one folder. Only an art session whose role cannot be told (several roles, a role with several folders, or a
role of another series, which is never filed unasked) waits for the owner, with its roles, a picture and her
first request. Nothing is copied, moved or deleted, and no authorship is claimed here.
"""
from hashlib import sha256
from pathlib import Path
import json
import re
from desktop import contributions, contribution_sources as sources, curation, drive, history, library
from desktop.local import linked

FORMAT = 2                      # 2: keeps the first request and the newest picture for the owner's confirmation
BUDGET = 300 * 1024**2          # session bytes read per check, so the first run never blocks for long
FILING = re.compile('文件夹|目录|云端|归档|备份|角色编号|手绘记录|创作记录')


def key(owner):
    return 'contribution-auto-' + contributions.owner_key(owner)


def folders(root, catalog):
    """{(series, character): [role folders]} for every catalogued character that has a folder."""
    known = {(project, name) for project, name, _ in catalog.roles.values()}
    found = {}
    for role in drive.role_dirs(root):
        series, folder = role.split('/')
        person = (series, library.role_folder(folder)[0])
        if person in known:
            found.setdefault(person, []).append(role)
    return found


def targets(root, catalog):
    """Role folders an automatic link may point to: Water Margin only, one folder per character. Names of other
    series (Three Kingdoms above all) also turn up in work that is not hers to file here, so those are asked."""
    return {person: roles[0] for person, roles in folders(root, catalog).items()
            if len(roles) == 1 and ('水浒' in person[0] or '水滸' in person[0])}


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
    summary = cached.get('summary', '') if resume else ''
    picture = cached.get('picture') if resume else None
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
            position = source.tell()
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
            for slot, ref in enumerate(refs):
                if ref.startswith(('http:', 'https:')):
                    continue
                if ref.startswith('data:image/') or Path(ref).suffix.lower() in history.IMAGE_EXT:
                    pictures = True         # the newest picture stands for the session when the owner is asked
                    picture = dict(source=str(path), offset=position, slot=slot, line_sha256=sha256(line).hexdigest(),
                                   reference='embedded' if ref.startswith('data:image/') else ref)
            if speaker != 'user':
                continue
            raw = '\n'.join(texts)
            declared = curation.attachment_paths(raw)
            if declared:
                pictures = True
                picture = dict(source=str(path), offset=position, slot=0, reference=declared[-1],
                               line_sha256=sha256(line).hexdigest())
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
                    summary = summary or ' '.join(text.split())[:90]
    return dict(format=FORMAT, offset=offset, tail=_tail(path, offset), size=before.st_size,
                stamp=before.st_mtime_ns, names=names, noise=noise, pictures=pictures, summary=summary, picture=picture)


def decide(state, allowed):
    """'none' for anything that is not an art session, 'auto' with the role folder when the role is plain,
    'confirm' with the roles it names when it is an art session whose role cannot be told."""
    names = state['names']
    if not names or not state['pictures'] or state['noise'] > sum(names.values()):
        return 'none', '', []
    people = sorted(names, key=names.get, reverse=True)
    if len(people) == 1:
        project, name = people[0].split('/', 1)
        role = allowed.get((project, name), '')
        if role:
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
    ignored = set(memory.get('ignored', []))
    notes = {sid: note for sid, note in memory.get('notes', {}).items() if sid not in linked_ids and sid not in ignored}
    states = memory.get('states', {})
    made = []
    for row in rows:                                  # newest first, as discover() returns them
        sid = row['id']
        if stop() or budget <= 0:
            break
        # Only this computer's own Codex files are read. A copy that exists only on the Drive belongs to
        # another device, which links it itself; reading it here would pull it through the Drive cache.
        local = [p for p in row['paths'] if root not in Path(p).parents]
        if sid in linked_ids or sid in refused or sid in ignored or not local:
            continue
        path = Path(local[0])
        try:
            stat = path.stat()
            cached = states.get(sid, {})
            if cached.get('format') == FORMAT and cached.get('size') == stat.st_size and cached.get('stamp') == stat.st_mtime_ns:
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
    store.set(key(owner), dict(states=states, notes=notes, ignored=sorted(ignored)))
    return made


def pending(store, owner):
    """Art sessions whose role could not be told: {session: [role names]}."""
    memory = store.get(key(owner), {})
    return {sid: note for sid, note in memory.get('notes', {}).items() if sid not in memory.get('ignored', [])}


def waiting(store, owner, root, catalog, rows=()):
    """What the owner is shown for each session of pending(): the role folders to choose from, her first
    request, where its newest picture is, and its date. Newest first. A session that names only roles
    without a folder has nowhere to go yet and is not shown."""
    memory = store.get(key(owner), {})
    known = {row['id']: row for row in rows}
    choices = folders(root, catalog)
    cards = []
    for sid, people in pending(store, owner).items():
        state = memory.get('states', {}).get(sid, {})
        named = state.get('names', {})
        roles = [role for name in people for (project, person), found in sorted(choices.items())
                 if person == name and project + '/' + name in named for role in found]
        if roles:
            cards.append(dict(session=sid, people=people, roles=roles, summary=state.get('summary', ''),
                              picture=state.get('picture'), date=known.get(sid, {}).get('date', '')[:10],
                              title=known.get(sid, {}).get('title', '')))
    return sorted(cards, key=lambda card: card['date'], reverse=True)


def settle(store, owner, sid, ignored=False):
    """The owner dealt with a waiting session. ignored: it is not to be filed, and this computer never asks again."""
    memory = store.get(key(owner), {})
    memory.get('notes', {}).pop(sid, None)
    if ignored:
        memory['ignored'] = sorted({*memory.get('ignored', []), sid})
    store.set(key(owner), memory)
