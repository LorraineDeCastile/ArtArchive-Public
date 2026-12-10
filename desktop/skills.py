"""Agent skill management: install the bundled ArtArchive skills for Codex and Claude Code and keep them current.

The skills ship inside the program, so every computer that runs ArtArchive has the same version. Installing
copies a skill folder into the agent's personal skills folder and leaves a manifest of what was written.
A folder ArtArchive did not write, or one whose files were edited afterwards, is never overwritten silently.
Skills contain the working method only; the style data stays in the style library.
"""
from hashlib import sha256
from pathlib import Path
import json
import os
import re
import shutil
import uuid

BUNDLE = Path(__file__).with_name('skills_bundle')
MANIFEST = '.artarchive-skill.json'
SCHEMA = 'artarchive.skill-install/1'
NAMES = ('artarchive-style-learning', 'artarchive-style-creation')
PURPOSE = {'artarchive-style-learning': '风格学习：从作品和修改记录提炼规范', 'artarchive-style-creation': '风格创作：按系列风格创作并自检'}
STATES = {'current': '已是最新', 'missing': '未安装', 'outdated': '可更新', 'modified': '本机改动过', 'foreign': '同名文件夹不是 ArtArchive 安装的',
          'absent': '本机未安装该工具'}
LIMIT = 4 * 1024 ** 2


def agents(home=None):
    """(key, title, agent folder, skills folders) for each supported agent on this computer.

    Codex reads personal skills from ~/.agents/skills; older versions read ~/.codex/skills, which is kept
    current too where that folder is already in use.
    """
    home = Path(home or Path.home())
    codex = Path(os.environ['CODEX_HOME']) if os.environ.get('CODEX_HOME') and home == Path.home() else home / '.codex'
    legacy = [codex / 'skills'] if (codex / 'skills').is_dir() else []
    return (('claude', 'Claude Code', home / '.claude', [home / '.claude' / 'skills']),
            ('codex', 'Codex', codex, [home / '.agents' / 'skills', *legacy]))


def describe(folder):
    """Name, version and description from a skill's SKILL.md front matter."""
    text = (folder / 'SKILL.md').read_text(encoding='utf-8')
    head = re.match(r'---\n(.*?)\n---\n', text, re.S)
    if not head:
        raise ValueError('SKILL.md 缺少前置信息')
    field = lambda name: (re.search(rf'^\s*{name}:\s*"?(.+?)"?\s*$', head.group(1), re.M) or [None, ''])[1]
    name, version, description = field('name'), field('version'), field('description')
    if name != folder.name or not re.fullmatch(r'[a-z0-9]+(-[a-z0-9]+)*', name) or len(name) > 64 or not version or not description:
        raise ValueError('SKILL.md 的名称、版本或说明不符合要求')
    return dict(name=name, version=version, description=description)


def files(folder):
    """{relative path: sha256} of a skill folder, without caches and the manifest."""
    found = {}
    for path in sorted(folder.rglob('*')):
        relative = path.relative_to(folder).as_posix()
        if path.is_symlink():
            raise ValueError('技能文件夹包含链接')
        if path.is_file() and relative != MANIFEST and '__pycache__' not in path.parts:
            found[relative] = sha256(path.read_bytes()).hexdigest()
    return found


def bundled():
    return [dict(describe(BUNDLE / name), folder=BUNDLE / name, files=files(BUNDLE / name), purpose=PURPOSE[name]) for name in NAMES]


def state(skill, skills_folder, agent_folder):
    """(state, installed version) of one skill for one agent."""
    if not agent_folder.is_dir():
        return 'absent', ''
    target = skills_folder / skill['name']
    if not target.exists():
        return 'missing', ''
    try:
        manifest = json.loads((target / MANIFEST).read_text(encoding='utf-8'))
        if manifest.get('schema') != SCHEMA or manifest.get('name') != skill['name']:
            raise ValueError
    except (OSError, ValueError):
        return 'foreign', ''
    present = files(target)
    if present != manifest['files']:
        return 'modified', manifest['version']
    return ('current' if present == skill['files'] else 'outdated'), manifest['version']


def install(skill, skills_folder, force=False):
    """Copy a skill into place. The new folder is completed beside the old one before they are swapped."""
    target = skills_folder / skill['name']
    current, _ = state(skill, skills_folder, skills_folder)
    if current in ('modified', 'foreign') and not force:
        raise ValueError(f"{target} {STATES[current]}，没有覆盖")
    if sum((skill['folder'] / f).stat().st_size for f in skill['files']) > LIMIT:
        raise ValueError('技能包过大')
    skills_folder.mkdir(parents=True, exist_ok=True)
    staged = skills_folder / f".{skill['name']}.{uuid.uuid4().hex[:8]}.new"
    try:
        for relative in skill['files']:
            (staged / relative).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(skill['folder'] / relative, staged / relative)
        if files(staged) != skill['files']:
            raise OSError('复制后的内容与技能包不一致')
        (staged / MANIFEST).write_text(json.dumps(dict(schema=SCHEMA, name=skill['name'], version=skill['version'],
                                                       files=skill['files']), indent=1), encoding='utf-8')
        if target.exists():
            old = skills_folder / f".{skill['name']}.{uuid.uuid4().hex[:8]}.old"
            target.rename(old)
            staged.rename(target)
            shutil.rmtree(old, ignore_errors=True)
        else:
            staged.rename(target)
    finally:
        shutil.rmtree(staged, ignore_errors=True)
    return target


def _worst(states):
    order = ('foreign', 'modified', 'missing', 'outdated', 'current', 'absent')
    return min(states, key=order.index)


def overview(home=None):
    """One row per skill and agent, for the management panel."""
    rows = []
    for skill in bundled():
        for key, title, agent_folder, folders in agents(home):
            found = [state(skill, folder, agent_folder) for folder in folders]
            current = _worst([f[0] for f in found])
            rows.append(dict(skill=skill['name'], purpose=skill['purpose'], version=skill['version'], agent=key, agent_title=title,
                             state=current, state_title=STATES[current], installed=next((f[1] for f in found if f[1]), ''),
                             folder=folders[0] / skill['name']))
    return rows


def sync(home=None, force=False):
    """Install or update every skill for every agent present. Returns (changed rows, skipped rows)."""
    changed, skipped = [], []
    for skill in bundled():
        for key, title, agent_folder, folders in agents(home):
            for folder in folders:
                current, _ = state(skill, folder, agent_folder)
                if current in ('missing', 'outdated') or (force and current in ('modified', 'foreign')):
                    install(skill, folder, force)
                    changed.append((skill['name'], title))
                elif current in ('modified', 'foreign'):
                    skipped.append((skill['name'], title, STATES[current]))
    return changed, skipped


def copy_into(folder):
    """Put the skills into a task pack so an agent away from this computer finds them (Codex and Claude layouts)."""
    for skill in bundled():
        for place in ('.agents/skills', '.claude/skills'):
            for relative in skill['files']:
                target = folder / place / skill['name'] / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(skill['folder'] / relative, target)
