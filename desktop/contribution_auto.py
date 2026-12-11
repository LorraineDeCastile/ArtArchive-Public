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

adopt() is the owner naming one session herself (by its ID or title), and it serves two readers at once.
The creation record: every role she made in it is linked, whatever the share of other talk and with or without
pictures; that record is made of her own words and pictures only, the AI's replies are context there and
never her contribution. The style library: it reads the whole conversation, her words about the series and
what the AI said about the art, each reply of the AI kept with her answer to it and sorted by that answer
(confirmed, knowledge, unverified, rejected), so that what the AI proposed is never taken for her taste.
"""
from hashlib import sha256
from pathlib import Path
import json
import re
import time
from desktop import contributions, contribution_sources as sources, curation, drive, hanzi, history, library
from desktop.local import linked
from desktop.style import feedback, model

FORMAT = 3                      # 3: follows the role being made through the session, part by part
BUDGET = 300 * 1024**2          # session bytes read per check, so the first run never blocks for long
LOOSE = 60                      # unplaced art requests remembered per session; the originals stay whole either way
FILING = re.compile('文件夹|目录|云端|归档|备份|角色编号|手绘记录|创作记录')
# Said of every character at once: such a request is about the series even while one role is in hand.
WIDE = re.compile('所有角色|每个角色|全部角色|各个角色|所有人物|整个系列|这个系列|全系列|整套|系列(?:的)?(?:风格|画风|方向|标准|规范|调性)'
                  '|(?:以后|今后|之后|后面)(?:的)?(?:角色|人物|都|所有|每)')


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


def about_series(text):
    """Whether a request with no single role to go to states something about the art: it names what a picture is
    made of and decides or judges it. A plain question or a request to analyse settles nothing and is left out."""
    if len(text) < 6 or sources.GENERIC.fullmatch(text) or sources.REFERENCE.search(text) and not sources.SELF.search(text):
        return False
    return bool((feedback.DECISION.search(text) or WIDE.search(text))
                and (curation.VISUAL.search(text) or any(feedback.classify(clause) for clause in feedback.clauses(text))))


IMPORT = 3                      # 2: the AI's art talk is read for the style library as well; 3: and read on afterwards
HOLD = 1800                     # seconds: what an imported session adds is written to the Drive at most this often
DIALOGUE_BYTES = 3 * 1024**2    # of the AI's replies kept from one session; what is beyond is counted, not kept
STATES = ('confirmed', 'knowledge', 'unverified', 'rejected')
APPROVE = re.compile(r'^(?:好的?|对的?|可以|行|嗯+|是的|没错|不错|很好|很棒|太好了|完美|同意|认可|满意|喜欢|ok|OK)(?![不没])'
                     '|就按这|按这个|按你说的|照这个|就这样做|就这么做|这个方向(?:对|好|可以|没问题)|说得对|分析得(?:对|很好|不错|很准|到位)'
                     '|采用这|就用这|以后(?:都|也)?按这|有道理|正是我想要')
REJECT = re.compile('^(?:不对|不行|不好|不是|不要|不用|别|错了|不喜欢|不采用|不认可|算了)'
                    '|不是我(?:想要|要的)|不对|不行|不喜欢|不采用|不认可|改回|还原|否定|完全不|没有采纳|太(?:AI|假|油|塑料)')
BUT = re.compile('但是?|不过|只是|可是|然而|除了')
PROPOSAL = re.compile('建议|可以尝试|不妨|可以考虑|方案[一二三四ABCD1-4]|要不要|是否需要|需要我|如果你(?:愿意|希望|想)|我(?:会|将|可以|来)(?:把|为|帮|给|先)|下一步|接下来我')


def verdict(reply):
    """What her answer says of the AI's reply before it: 'confirmed', 'rejected', or '' when it does neither
    clearly. An answer that agrees and objects at once decides neither."""
    text = ' '.join((reply or '').split())
    if not text:
        return ''
    yes, no = bool(APPROVE.search(text)), bool(REJECT.search(text))
    if yes and no or yes and BUT.search(text) and feedback.DECISION.search(text):
        return ''
    return 'confirmed' if yes else 'rejected' if no else ''


def art_talk(text):
    """Whether a reply of the AI is about the art itself: analysis, knowledge, method, diagnosis or a proposal.
    Reports of work done, software and filing talk are not learning material."""
    if len(text) < 40 or sources.NOISE.search(text[:400]) or curation.DEV.search(text[:400]):
        return False
    words = {word for clause in feedback.clauses(text[:1500]) for found in feedback.classify(clause).values() for word in found}
    return len(words) >= 2


def read(path, sid, catalog, cached=None, stop=lambda: False, general=None, dialogue=None):
    """Follow the role being made through the owner's requests. Continues where the last read stopped.

    names: requests that name a role as the one being made; shown: roles whose part carries a picture;
    first / picture: a role's first such request and the newest picture of its part, for the owner's eyes;
    loose: art requests made while no single role was in hand, kept where they are.
    general: a list to receive, in full, what she said about the series as a whole (see about_series).
    dialogue: a list to receive what the AI said about the art, each with the role in hand, her answer to it and
    what that answer makes of it. For the style library only; nothing of it enters names, shown or loose.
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
    parts = dict(kept.get('parts', {}))              # requests made while each role was in hand
    loose = list(kept.get('loose', []))
    current = kept.get('current')
    offset = began = kept.get('offset', 0)
    if dialogue is not None and kept.get('open'):
        dialogue.append(dict(kept['open'], open=True))      # her answer to it may be the first thing read now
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
                event = json.loads(line)
                speaker, texts, refs = history.parts(event)
            except (ValueError, UnicodeError):
                continue
            if speaker == 'assistant' and dialogue is not None:
                said = '\n'.join(texts).strip()
                if art_talk(said):
                    when = str(event.get('timestamp') or '')
                    dialogue.append(dict(id=sha256((sid + '|ai|' + when + '|' + said).encode()).hexdigest(), time=when,
                                         role=current or '', text=said, reply='', state='', open=True))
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
                if dialogue:
                    # Her next words answer what the AI said since she last spoke; they judge the last of it.
                    waiting = [note for note in dialogue if note.get('open')]
                    for note in waiting:
                        del note['open']
                    if waiting and not sources.NOISE.search(text):
                        waiting[-1].update(reply=' '.join(text.split())[:400], state=verdict(text))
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
                if current and not sources.GENERIC.fullmatch(text):
                    parts[current] = parts.get(current, 0) + 1
                if general is not None and (not current or WIDE.search(text)) and about_series(text):
                    when = str(event.get('timestamp') or '')
                    words = ' '.join(text.split())
                    if not any(item['text'] == words for item in general):
                        general.append(dict(id=sha256((sid + '|' + when + '|' + words).encode()).hexdigest(), text=words, time=when))
                if not current and (named or seen or curation.VISUAL.search(text)) and len(loose) < LOOSE:
                    # Art, but whose it is cannot be told (no role named, or several at once): kept, not guessed.
                    loose.append(dict(offset=position, text=' '.join(text.split())[:90], picture=bool(seen),
                                      names=sorted(project + '/' + name for project, name in named)))
            if seen and current:
                shown[current] = True           # the newest picture of a role's part stands for it when she is asked
                picture[current] = seen
    unanswered = [note for note in dialogue or () if note.get('open')]
    last = dict(unanswered[-1], text=unanswered[-1]['text'][:contributions.DIALOGUE_TEXT], reply='', state='') if unanswered else None
    if last:
        del last['open']
    for note in dialogue or ():
        note.pop('open', None)
        # No verdict of hers: a proposal stays an unverified suggestion; analysis, knowledge and method are
        # professional knowledge. Neither is her preference.
        note['state'] = note['state'] or ('unverified' if PROPOSAL.search(note['text']) else 'knowledge')
    return dict(format=FORMAT, offset=offset, tail=_tail(path, offset), size=before.st_size, stamp=before.st_mtime_ns,
                names=names, shown=shown, first=first, picture=picture, noise=noise, current=current, parts=parts,
                loose=loose, began=began, open=last)


def decide(state, allowed, whole=False):
    """(role folders to link, roles that need the owner) for one session. A role counts when the owner's
    requests made it and its part carries a picture; a session of mostly software talk counts for nothing.
    whole: she named this session herself, so every role she made in it counts."""
    names = state['names']
    if not names or not whole and state['noise'] > sum(names.values()):
        return [], []
    link, ask = [], []
    for label in sorted(names, key=names.get, reverse=True):
        if whole or state['shown'].get(label):
            role = allowed.get(tuple(label.split('/', 1)))
            link.append(role) if role else ask.append(label)
    return link, ask


def trimmed(talk):
    """(the AI's replies kept from one reading, how many were left out): each cut to length, the whole to size."""
    kept, size = [], 0
    for note in talk:                                # newest replies are not preferred: the session is kept in order
        note['text'] = note['text'][:contributions.DIALOGUE_TEXT]
        size += len(note['text'].encode('utf-8'))
        if size > DIALOGUE_BYTES:
            break
        kept.append(note)
    return kept, len(talk) - len(kept)


def run(root, owner, rows, catalog, store, stop=lambda: False, budget=BUDGET, now=None):
    """Read what is new in this computer's sessions and link each to the roles made in it. Sessions already
    linked are read on, so a role that turns up later is added. A session she imported is read on for the style
    library too: what she and the AI say in it afterwards reaches the library by itself, written to the Drive
    at most every HOLD seconds. Returns the new links' (session, role)."""
    now = time.time() if now is None else now
    taken = None                                     # the imported records on the Drive, read when first needed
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
    whole = wholes(memory)                           # sessions she imported herself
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
                follows = whole.get(sid) == IMPORT
                said, talk, before = [], [], state
                state = states[sid] = read(path, sid, catalog, state, stop, *((said, talk) if follows else ()))
                if follows:
                    asked = (before.get('open') or {}).get('id')
                    talk = [note for note in talk if note['reply'] or note['id'] != asked]     # still unanswered: nothing new
                    held = before.get('held') if state['began'] else None                      # read from the start: a whole reading
                    if said or talk or held:
                        held = held or dict(since=state['began'], said=[], talk=[], at=now)
                        held['said'] += [item for item in said if item['id'] not in {i['id'] for i in held['said']}]
                        held['talk'] = [note for note in held['talk'] if note['id'] not in {n['id'] for n in talk}] + talk
                        for note in held['talk']:
                            note['text'] = note['text'][:contributions.DIALOGUE_TEXT]
                        state['held'] = held
            held = state.get('held')
            if held and now - held['at'] >= HOLD:
                taken = contributions.imported(root, owner) if taken is None else taken
                series = taken.get(sid, {}).get('series')
                if series:                               # without a record of the import there is nothing to add to
                    kept, left = trimmed(held['talk'])
                    contributions.keep_general(root, owner, sid, series, row.get('title', ''), held['said'], state['offset'],
                                               kept, left, since=held['since'])
                del state['held']
        except InterruptedError:
            break
        except (OSError, ValueError):
            continue
        if state.get('format') != FORMAT:
            continue
        link, ask = decide(state, allowed, sid in whole)
        for role in link:
            if (sid, role) not in pairs and (sid, role) not in refused:
                contributions.link(root, owner, sid, role, title=row.get('title', ''), auto=sid not in whole)
                made.append((sid, role))
                pairs.add((sid, role))
        open_names = [label.split('/', 1)[1] for label in ask if label not in ignored.get(sid, [])
                      and not any((sid, role) in pairs for role in choices.get(tuple(label.split('/', 1)), []))]
        if open_names:
            notes[sid] = open_names[:4]
    store.set(key(owner), dict(states=states, notes=notes, ignored=ignored, whole=whole))
    # A session she imported is imported once. One taken in by an earlier form of the import is read again here,
    # by itself, for what that form did not yet read (0.6.4: the AI's replies for the style library).
    for row in rows:
        if whole.get(row['id'], IMPORT) < IMPORT and not stop() and any(root not in Path(p).parents for p in row['paths']):
            try:
                adopt(root, owner, row, catalog, store, stop)
            except (OSError, ValueError, InterruptedError):
                pass
    return made


def wholes(memory):
    """{session: the form it was imported in}. 0.6.4 kept a plain list, read before the AI's replies were."""
    kept = memory.get('whole', {})
    return dict(kept) if isinstance(kept, dict) else {sid: 1 for sid in kept}


def match(rows, words):
    """(the sessions she means, whether that is certain): by the IDs in what she typed, or else by a piece of the
    title. Traditional and simplified characters are the same title. Certain is an ID or a title that holds her
    words; sessions whose titles are merely close are offered, never taken without her."""
    ids = sources.identifiers(words)
    if ids:
        return [row for row in rows if row['id'] in ids], True
    wanted = hanzi.fold(words)
    title = lambda row: hanzi.fold(row.get('title', ''))
    exact = [row for row in rows if wanted and wanted in title(row)]
    if exact or len(wanted) < 4:
        return exact, True
    # No title holds these very characters: titles sharing at least half of them, in order, are offered.
    from difflib import SequenceMatcher
    share = lambda row: sum(block.size for block in SequenceMatcher(None, wanted, title(row), autojunk=False).get_matching_blocks())
    close = sorted(((share(row), n) for n, row in enumerate(rows)), reverse=True)
    return [rows[n] for score, n in close if score * 2 >= len(wanted)][:8], False


def find(rows, words):
    return match(rows, words)[0]


def survey(root, row, catalog, stop=lambda: False):
    """Read one session whole, on the computer that holds its original, and say what an import would file: the
    roles to link and those she has to place, her words about the series, the AI's art replies. Writes nothing."""
    sid = row['id']
    local = [p for p in row.get('paths', []) if root not in Path(p).parents]
    if not local:
        raise ValueError('这个会话的原件不在这台电脑上。')
    said, talk = [], []
    state = read(Path(local[0]), sid, catalog, None, stop, general=said, dialogue=talk)
    kept, left_out = trimmed(talk)
    allowed, choices = targets(root, catalog), folders(root, catalog)
    link, ask = decide(state, allowed, whole=True)
    return dict(state=state, said=said, talk=kept, left_out=left_out, link=link, ask=ask, allowed=allowed, choices=choices)


def adopt(root, owner, row, catalog, store, stop=lambda: False):
    """Take in one session the owner named herself. It is read whole, on the computer that holds the original:
    every role of her character series that she made in it is linked as her own choice, and what she said about
    the series as a whole is kept for the style library. Roles need not be chosen; only one with several
    folders, or of another series, waits for her. Returns what was found, for her to read."""
    sid = row['id']
    seen = survey(root, row, catalog, stop)
    state, said, kept, left_out, link, ask, allowed, choices = (seen[name] for name in ('state', 'said', 'talk', 'left_out', 'link', 'ask', 'allowed', 'choices'))
    pairs = {(doc['session'], doc['role']) for doc in contributions.links(root, owner) if not doc.get('auto')}
    for role in link:
        if (sid, role) not in pairs:                 # her own choice: it also overrides a link she once took back
            contributions.link(root, owner, sid, role, title=row.get('title', ''))
    # The library her words about the series go to: the one of the roles made here, else her character series'.
    series = next((model.home(root, role.split('/')[0]) for role in link), None)
    if series is None:
        names = model.all_series(root)
        series = next((model.home(root, name) for words in drive.CHARACTER_SERIES for name in names if any(w in name for w in words)), '')
    if series:
        contributions.keep_general(root, owner, sid, series, row.get('title', ''), said, state['offset'], kept, left_out)
    memory = store.get(key(owner), {})
    memory.setdefault('states', {})[sid] = state
    memory['whole'] = {**wholes(memory), sid: IMPORT}
    waits = [label.split('/', 1)[1] for label in ask if choices.get(tuple(label.split('/', 1)))]
    if waits:
        memory.setdefault('notes', {})[sid] = waits[:4]
    store.set(key(owner), memory)
    count = lambda role: next((n for label, n in state['parts'].items() if allowed.get(tuple(label.split('/', 1))) == role), 0)
    taken = {item['text'][:90] for item in said} if series else set()
    return dict(session=sid, title=row.get('title', ''), series=series, roles=[(role, count(role)) for role in link],
                general=len(taken), waits=waits, loose=sum(item['text'] not in taken for item in state['loose']),
                dialogue={name: sum(note['state'] == name for note in kept) for name in STATES} if series else {},
                left_out=left_out,
                elsewhere=sorted(label for label in ask if not choices.get(tuple(label.split('/', 1)))))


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
