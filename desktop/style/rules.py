"""Read and edit style.md by dimension, and keep the owner's confirmations.

style.md stays an ordinary Markdown file the owner can also edit by hand. The interface only replaces the body
of one "### A<n>. <title>" section at a time; every change goes through model.adopt_style, so the previous
content (including hand edits) is versioned first. Confirmations are the owner's explicit decisions that a
comment is valid experience; only confirmed or pixel-verified comments may be written into the rules.
"""
import json
import re

from desktop.style import model, storage

PENDING = '待确认'
CONFIRMED = 'confirmed.json'
CONFIRMED_SCHEMA = 'artarchive.style.confirmed/1'
HEADING = re.compile(r'^### A(\d+)\. .*$', re.M)


def sections(text):
    """{dimension key: body text} for the nine sections; missing sections read as pending."""
    found = {}
    marks = list(HEADING.finditer(text or ''))
    for i, mark in enumerate(marks):
        n = int(mark.group(1))
        if not 1 <= n <= len(model.DIMENSIONS):
            continue
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        tail = re.search(r'^## ', text[mark.end():end], re.M)
        body = text[mark.end():mark.end() + tail.start()] if tail else text[mark.end():end]
        found[model.DIMENSIONS[n - 1][0]] = body.strip()
    return {key: found.get(key, PENDING) for key, _ in model.DIMENSIONS}


def replace_section(text, key, body):
    """Return style.md with one dimension's body replaced; everything else stays byte-for-byte."""
    keys = [k for k, _ in model.DIMENSIONS]
    if key not in keys:
        raise ValueError('未知的风格维度')
    body = (body or '').strip() or PENDING
    if re.search(r'^#{1,3} ', body, re.M):
        raise ValueError('规范内容中不能包含标题行（以 # 开头）')
    n = keys.index(key) + 1
    marks = list(HEADING.finditer(text))
    for i, mark in enumerate(marks):
        if int(mark.group(1)) != n:
            continue
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        tail = re.search(r'^## ', text[mark.end():end], re.M)
        if tail:
            end = mark.end() + tail.start()
        return text[:mark.end()] + '\n\n' + body + '\n\n' + text[end:]
    raise ValueError('style.md 中找不到这个维度的小节，请先恢复小节标题')


def rule_line(quote):
    """One rule with its evidence, built from an owner comment."""
    basis = ' · '.join(x for x in (quote.get('role', '').split('/')[-1], (quote.get('time') or '')[:10],
                                   '会话 ' + quote['session'][:8] if quote.get('session') else '') if x)
    status = {'verified': '已核实采用', 'confirmed': '本人确认'}.get(quote.get('adoption'), '')
    return f"- {quote['text']}（依据：{basis}{'；' + status if status else ''}）"


def add_rule(root, series, key, quote):
    """Append an owner comment to a dimension. Unproven, unconfirmed comments are refused."""
    if quote.get('adoption') not in ('verified', 'confirmed'):
        raise ValueError('这条意见尚未核实采用，也未经本人确认，不能写入风格规范')
    text = model.current_style(root, series)
    if text is None:
        model.ensure_library(root, series)
        text = model.current_style(root, series)
    body = sections(text)[key]
    line = rule_line(quote)
    if quote['text'] in body:
        return False
    body = line if body == PENDING else body + '\n' + line
    model.adopt_style(root, series, replace_section(text, key, body))
    return True


def save_section(root, series, key, body):
    text = model.current_style(root, series)
    if text is None:
        model.ensure_library(root, series)
        text = model.current_style(root, series)
    model.adopt_style(root, series, replace_section(text, key, body))


def confirmed(root, series):
    data = storage.read_document(root, [*model.library(root, series), CONFIRMED])
    if data is None:
        return set()
    doc = json.loads(data)
    if doc.get('schema') != CONFIRMED_SCHEMA or doc.get('series') != series:
        raise ValueError('确认记录格式不符')
    return set(doc['messages'])


def set_confirmed(root, series, message, value=True):
    """Record or withdraw the owner's confirmation of one message; every state is versioned."""
    ids = confirmed(root, series)
    (ids.add if value else ids.discard)(message)
    return keep_confirmed(root, series, ids)


def keep_confirmed(root, series, ids):
    doc = dict(schema=CONFIRMED_SCHEMA, series=series, messages=sorted(ids))
    data = json.dumps(doc, ensure_ascii=False, indent=1, sort_keys=True).encode('utf-8')
    base = model.library(root, series)
    storage.replace_current(root, [*base, CONFIRMED], data,
                            lambda blob: [*base, 'versions', 'confirmed', storage.digest(blob) + '.json'])
    return ids
