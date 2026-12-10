"""Find the art in this computer's Codex sessions and file each part of a session under the role it is about.

One Codex window often holds several roles in turn. Only the owner's own requests are read, locally and
read-only, and followed in order: a request that names one role starts that role's part, requests after it
stay with that role, a role that is only compared to (参考、像…一样) stays a reference, and software or filing
talk ends the part. A session is linked by itself to every Water Margin or Three Kingdoms role that has a part
with pictures and one folder; linked sessions keep being read, so a role that turns up later is added. What
each role receives from the session is decided by the same rules in contribution_sources.scan. Only a role
that cannot be placed (several folders, or another series) waits for the owner. An art request whose role
cannot be told is kept as it is (loose): filed nowhere, not asked about, and still there when a later rule can
place it. Nothing is copied, moved or deleted, and no authorship is claimed here.
"""
from hashlib import sha256
from pathlib import Path
import json
import re
from desktop import contributions, contribution_sources as sources, curation, drive, history, library
from desktop.local import linked

FORMAT = 3                      # 3: follows the role being made through the session, part by part
BUDGET = 300 * 1024**2          # session bytes read per check, so the first run never blocks for long
LOOSE = 60                      # unplaced art requests remembered per session; the originals stay whole either way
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
    """Role folders an automatic link may point to: her character series, one folder per character."""
    words = [word for group in drive.CHARACTER_SERIES for word in group]
    return {person: roles[0] for person, roles in folders(root, catalog).items()
            if len(roles) == 1 and any(word in person[0] for word in words)}


def _tail(path, offset):
    with path.open('rb') as f:
        f.seek(max(0, offset - 1024))
        return sha256(f.read(min(offset, 1024))).hexdigest()


def read(path, sid, catalog, cached=None, stop=lambda: False):
    """Follow the role being made through the owner's requests. Continues where the last read stopped.

    names: requests that name a role as the one being made; shown: roles whose part carries a picture;
    first / picture: a role's first such request and the newest picture of its part, for the owner's eyes;
    loose: art requests made while no single role was in hand, kept where they are.
    """
    path = Path(path)
    if any(linked(p) for p in (path, *path.parents)):
        raise ValueError('会话原件包含链接')
    before = path.stat()
    cached = cached or {}
    resume = (cached.get('format') == FORMAT and 0 < cached.get('offset', 0) <= before.st_size
              and cached.get('tail') == _tail(path, cached['offset']))
    kept = cached if resume else {}
    names, shown, first, picture = (dict(kept.get(key, {})) for key in ('names', 'shown', 'first', 'picture'))
    noise = kept.get('noise', 0)
    loose = list(kept.get('loose', []))
    current = kept.get('current')
    offset = kept.get('offset', 0)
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
            seen = None
            for slot, ref in enumerate(refs):
                if ref.startswith(('http:', 'https:')):
                    continue
                if ref.startswith('data:image/') or Path(ref).suffix.lower() in history.IMAGE_EXT:
                    seen = dict(source=str(path), offset=position, slot=slot, line_sha256=sha256(line).hexdigest(),
                                reference='embedded' if ref.startswith('data:image/') else ref)
            if speaker == 'user':
                raw = '\n'.join(texts)
                declared = curation.attachment_paths(raw)
                if declared:
                    seen = dict(source=str(path), offset=position, slot=0, reference=declared[-1],
                                line_sha256=sha256(line).hexdigest())
                text = curation.request_text(raw)
                if not text or text.startswith('<send_user_message_question_reply>'):
                    continue
                if (sources.NOISE.search(text) or curation.ADMIN.search(text)
                        or FILING.search(text) and not sources.SELF.search(text)):
                    noise += 1
                    current = None              # software and filing talk ends the part, as it does in scan()
                    continue
                attached = ' '.join(declared)
                named = [(project, name) for project, name in people if name in text + ' ' + attached]
                if named:
                    making = sources.focus(text, attached, [name for _, name in named])[0]
                    labels = {name: project + '/' + name for project, name in named}
                    was = current.split('/', 1)[1] if current else None
                    now = sources.follow(was, making)
                    if now != was:
                        current = labels[now] if now else None
                    if current and now in making:
                        names[current] = names.get(current, 0) + 1
                        first.setdefault(current, ' '.join(text.split())[:90])
                if not current and (named or seen or curation.VISUAL.search(text)) and len(loose) < LOOSE:
                    # Art, but whose it is cannot be told (no role named, or several at once): kept, not guessed.
                    loose.append(dict(offset=position, text=' '.join(text.split())[:90], picture=bool(seen),
                                      names=sorted(project + '/' + name for project, name in named)))
            if seen and current:
                shown[current] = True           # the newest picture of a role's part stands for it when she is asked
                picture[current] = seen
    return dict(format=FORMAT, offset=offset, tail=_tail(path, offset), size=before.st_size, stamp=before.st_mtime_ns,
                names=names, shown=shown, first=first, picture=picture, noise=noise, current=current,
                loose=loose)


def decide(state, allowed):
    """(role folders to link, roles that need the owner) for one session. A role counts when the owner's
    requests made it and its part carries a picture; a session of mostly software talk counts for nothing."""
    names = state['names']
    if not names or state['noise'] > sum(names.values()):
        return [], []
    link, ask = [], []
    for label in sorted(names, key=names.get, reverse=True):
        if state['shown'].get(label):
            role = allowed.get(tuple(label.split('/', 1)))
            link.append(role) if role else ask.append(label)
    return link, ask


def run(root, owner, rows, catalog, store, stop=lambda: False, budget=BUDGET):
    """Read what is new in this computer's sessions and link each to the roles made in it. Sessions already
    linked are read on, so a role that turns up later is added. Returns the new links' (session, role)."""
    allowed = targets(root, catalog)
    if not allowed:
        return []
    choices = folders(root, catalog)
    pairs = {(doc['session'], doc['role']) for doc in contributions.links(root, owner)}
    refused = set(map(tuple, contributions.dismissed(root, owner)))      # a link she took back is not made again
    memory = store.get(key(owner), {})
    ignored = memory.get('ignored', {})
    if not isinstance(ignored, dict):
        ignored = {}                                 # an unreleased build kept a plain list here
    notes = {}
    states = memory.get('states', {})
    made = []
    for row in rows:                                  # newest first, as discover() returns them
        sid = row['id']
        if stop():
            break
        # Only this computer's own Codex files are read. A copy that exists only on the Drive belongs to
        # another device, which links it itself; reading it here would pull it through the Drive cache.
        local = [p for p in row['paths'] if root not in Path(p).parents]
        if not local:
            continue
        path = Path(local[0])
        state = states.get(sid, {})
        try:
            stat = path.stat()
            if not (state.get('format') == FORMAT and state.get('size') == stat.st_size and state.get('stamp') == stat.st_mtime_ns):
                if budget <= 0:
                    continue                          # what was read before still counts below
                budget -= max(0, stat.st_size - (state.get('offset', 0) if state.get('format') == FORMAT else 0))
                state = states[sid] = read(path, sid, catalog, state, stop)
        except InterruptedError:
            break
        except (OSError, ValueError):
            continue
        if state.get('format') != FORMAT:
            continue
        link, ask = decide(state, allowed)
        for role in link:
            if (sid, role) not in pairs and (sid, role) not in refused:
                contributions.link(root, owner, sid, role, title=row.get('title', ''), auto=True)
                made.append((sid, role))
                pairs.add((sid, role))
        open_names = [label.split('/', 1)[1] for label in ask if label not in ignored.get(sid, [])
                      and not any((sid, role) in pairs for role in choices.get(tuple(label.split('/', 1)), []))]
        if open_names:
            notes[sid] = open_names[:4]
    store.set(key(owner), dict(states=states, notes=notes, ignored=ignored))
    return made


def unplaced(store, owner):
    """How many art requests are kept without a role, in the sessions this computer has read."""
    return sum(len(state.get('loose', [])) for state in store.get(key(owner), {}).get('states', {}).values())


def pending(store, owner):
    """Sessions with a role the owner has to place: {session: [role names]}."""
    return store.get(key(owner), {}).get('notes', {})


def waiting(store, owner, root, catalog, rows=()):
    """What the owner is shown for each session of pending(): the role folders to choose from, her first
    request about that role, where the newest picture of its part is, and the date. Newest first. A role
    without any folder has nowhere to go yet and is not shown."""
    memory = store.get(key(owner), {})
    known = {row['id']: row for row in rows}
    choices = folders(root, catalog)
    cards = []
    for sid, people in pending(store, owner).items():
        state = memory.get('states', {}).get(sid, {})
        labels = [label for label in state.get('names', {}) if label.split('/', 1)[1] in people]
        roles = [role for label in labels for role in choices.get(tuple(label.split('/', 1)), [])]
        if roles:
            cards.append(dict(session=sid, people=people, labels=labels, roles=roles,
                              summary=next((state['first'][label] for label in labels if label in state.get('first', {})), ''),
                              picture=next((state['picture'][label] for label in labels if label in state.get('picture', {})), None),
                              date=known.get(sid, {}).get('date', '')[:10], title=known.get(sid, {}).get('title', '')))
    return sorted(cards, key=lambda card: card['date'], reverse=True)


def settle(store, owner, sid, ignored=False):
    """The owner dealt with a waiting session. ignored: the roles asked about are not filed from this session,
    and this computer does not ask about them again; other roles made in it later are still found."""
    memory = store.get(key(owner), {})
    asked = memory.get('notes', {}).pop(sid, [])
    if ignored:
        labels = [label for label in memory.get('states', {}).get(sid, {}).get('names', {}) if label.split('/', 1)[1] in asked]
        memory['ignored'] = {**memory.get('ignored', {}), sid: sorted({*memory.get('ignored', {}).get(sid, []), *labels})}
    store.set(key(owner), memory)
