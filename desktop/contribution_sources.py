"""Local, read-only discovery and append-aware parsing of explicitly linked Codex sessions."""
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import json
import os
import re
from desktop import curation, drive, history
from desktop.local import linked
from desktop.style import feedback

ID=re.compile(r'(?i)(?<![0-9a-f])[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}(?![0-9a-f])')
SELF=re.compile(r'我.{0,8}(?:手绘|手改|手动|画的|画了|改了|改过|修改|标注|重绘|精修)|我的.{0,6}(?:标注|修改|画|走向)')
ACTION=re.compile(r'修改|调整|改成|重绘|重画|保留|去掉|移除|缩小|放大|不要|修正|按照|按我|贴图|边缘|走向|构图|光影')
NOISE=re.compile(r'ArtArchive|软件|API|OAuth|权限审核|AGENTS.md|<send_user_message|<environment_context>|<permissions|<app-context>',re.I)
REFERENCE=re.compile(r'参考图|参考素材|网上找|网上的|素材临摹')
FORMAT=4          # 4: a design judgment or an adoption decision of hers is kept, as a request to change something always was
ADOPT=re.compile('定稿|采用|采纳|就用这|就按这|按这个(?:方向|来|做)|用这[一版张个幅]|选这[一版张个幅]|选第.{0,2}[版张个幅]|这[一版张个幅]{1,2}(?:可以|通过|就对了|最好)|就这样定|确认用|保留这[一版张个幅]')
GENERIC=re.compile(r'^(?:好|好的|对|可以|继续|开始|开始制作|开始修正|分析一下|再来|试试|是的)[吧呀啊。，！! ]*$')

STOP='，。；！？,.;!?\n'
MODEL_BEFORE=re.compile('(?:参考|参照|仿照|借鉴|沿用|照着|比照|对照|对比|类似|像|如同)[^'+STOP+']{0,6}$')
MODEL_LINK=re.compile('(?:和|跟|与|同|照)[^'+STOP+']{0,2}$')
MODEL_AFTER=re.compile('^[^'+STOP+']{0,10}(?:一样|一致|同款|同一套|相同|统一|那样|那种|差不多|为参考|作参考|做参考)')

def focus(text,attached,names):
    """Split the roles a request names into (being made, only referred to).

    A role is only referred to when every mention of it sits in a comparison (参考X、像X、和X…一样/同一套), or when
    it is named only by an attached file while the words name another role. One window often holds several
    roles in turn, and a role borrowed from must not receive the comments meant for the one being made.
    """
    making=[];models=[]
    for name in dict.fromkeys(names):
        spots=[m.start() for m in re.finditer(re.escape(name),text)]
        borrowed=bool(spots) and all(MODEL_BEFORE.search(text[:i]) or MODEL_LINK.search(text[:i]) and MODEL_AFTER.search(text[i+len(name):])
                                     for i in spots)
        (models if borrowed else making).append(name)
    worded=[n for n in making if n in text]
    if worded and len(worded)<len(making):
        models+=[n for n in making if n not in worded];making=worded
    return making,models

def follow(current,making):
    """The role being made after a request that names `making`: one name is a switch; several keep the role
    already in hand if it is among them and otherwise leave the request with nobody; none changes nothing."""
    if len(making)==1:return making[0]
    if making and current not in making:return None
    return current

def judgment(text):
    """The owner judging or deciding something about the picture: it names what a picture is made of and says how
    it is or should be (太、不够、要更…、保持…). A question or a request to analyse decides nothing."""
    return bool(feedback.DECISION.search(text) and (curation.VISUAL.search(text) or any(feedback.classify(c) for c in feedback.clauses(text))))

def identifiers(value):
    return sorted(set(v.lower() for v in ID.findall(value)))

def roots(mount=None):
    result=[Path.home()/'.codex/sessions',Path.home()/'.codex/archived_sessions']
    if mount:result.append(mount/drive.CODEX)
    return [p for p in result if p.is_dir() and not linked(p)]

def discover(mount=None,extra=()):
    """Inspect filenames and the Codex title index only, never unrelated message bodies."""
    titles={}
    index=Path.home()/'.codex/session_index.jsonl'
    if index.is_file() and not linked(index):
        for line in index.open(encoding='utf-8'):
            try:r=json.loads(line)
            except ValueError:continue
            if identifiers(str(r.get('id',''))):
                titles[r['id']]=dict(title=str(r.get('thread_name','')),date=str(r.get('updated_at','')))
    result={}
    for root in roots(mount):
        for current,dirs,files in os.walk(root,followlinks=False):
            parent=Path(current)
            dirs[:]=[v for v in dirs if not v.startswith('.') and v!='ArtArchive会话索引' and not linked(parent/v)]
            for name in files:
                if not name.lower().endswith('.jsonl'):continue
                ids=identifiers(name)
                if len(ids)!=1 or linked(parent/name):continue
                sid=ids[0]
                row=result.setdefault(sid,dict(id=sid,title=titles.get(sid,{}).get('title',name),
                                               date=titles.get(sid,{}).get('date',(re.search(r'\d{4}-\d{2}-\d{2}',name)[0] if re.search(r'\d{4}-\d{2}-\d{2}',name) else '')),paths=[]))
                row['paths'].append(str(parent/name))
    for item in extra:
        p=Path(item);ids=identifiers(p.name)
        if len(ids)==1 and p.is_file() and not linked(p):
            sid=ids[0]
            row=result.setdefault(sid,dict(id=sid,title=p.name,date='',paths=[]))
            if str(p) not in row['paths']:row['paths'].append(str(p))
    for sid,meta in titles.items():
        result.setdefault(sid,dict(id=sid,title=meta['title'],date=meta['date'],paths=[]))
    return sorted(result.values(),key=lambda r:r['date'],reverse=True)

def search(rows,query='',start='',end=''):
    q=query.strip().casefold()
    return [r for r in rows if (not q or all(w in (r['id']+' '+r['title']+' '+r['date']+' '+r.get('keywords','')).casefold() for w in q.split()))
            and (not start or r['date'][:10]>=start) and (not end or r['date'][:10]<=end)]

def _tail(path,offset):
    with path.open('rb') as f:
        f.seek(max(0,offset-1024))
        return sha256(f.read(min(offset,1024))).hexdigest()

def scan(path,sid,role,catalog,cached=None,stop=lambda:False):
    path=Path(path)
    if any(linked(p) for p in (path,*path.parents)):raise ValueError('会话原件包含链接')
    before=path.stat();cached=cached or {}
    append=(cached.get('format')==FORMAT and cached.get('offset',0)<=before.st_size and cached.get('offset',0)>0 and
            cached.get('tail')==_tail(path,cached['offset']) and
            (before.st_size>cached.get('size',0) or before.st_mtime_ns==cached.get('stamp')))
    messages=list(cached.get('messages',[])) if append else []
    offset=cached['offset'] if append else 0
    count=cached.get('line',0) if append else 0
    context=cached.get('context',False) if append else False
    exclusions=dict(cached.get('excluded',{})) if append else {}
    last_user=messages[-1] if messages and messages[-1]['speaker']=='user' else None
    actual_session=None
    with path.open('rb') as source:
        # Validate the source identity even on a resumed stream.
        try:actual_session=json.loads(source.readline(history.LINE_LIMIT)).get('payload',{}).get('id')
        except (ValueError,UnicodeError):pass
        if actual_session!=sid:raise ValueError('会话 ID 与原件不一致')
        source.seek(offset)
        while source.tell()<before.st_size:
            if stop():raise InterruptedError('已停止创作记录检查')
            pos=source.tell();line=source.readline(history.LINE_LIMIT+1)
            if len(line)>history.LINE_LIMIT:
                while not line.endswith(b'\n') and source.tell()<before.st_size:
                    line=source.readline(history.LINE_LIMIT+1)
                if not line.endswith(b'\n'):break
                count+=1;offset=source.tell()
                exclusions['原始消息超过读取上限']=exclusions.get('原始消息超过读取上限',0)+1
                continue
            if not line.endswith(b'\n'):break
            count+=1
            offset=source.tell()
            try:e=json.loads(line)
            except (ValueError,UnicodeError):continue
            speaker,texts,refs=history.parts(e)
            if speaker not in ('user','assistant','generated'):continue
            raw='\n'.join(texts)
            declared=curation.attachment_paths(raw) if speaker=='user' else []
            text=curation.request_text(raw) if speaker=='user' else ''
            when=str(e.get('timestamp') or '')
            locs=[]
            for slot,ref in enumerate(refs):
                if ref.startswith(('http:','https:')):continue
                if not ref.startswith('data:image/') and Path(ref).suffix.lower() not in history.IMAGE_EXT:continue
                locs.append(dict(source=str(path),offset=pos,slot=slot,reference='embedded' if ref.startswith('data:image/') else ref,
                                 line=count,line_sha256=sha256(line).hexdigest()))
            for ref in declared:
                if not any(v['reference']==ref for v in locs):
                    locs.append(dict(source=str(path),offset=pos,slot=0,reference=ref,line=count,line_sha256=sha256(line).hexdigest()))
            if speaker=='user':
                if text.startswith('<send_user_message_question_reply>'):
                    continue
                if NOISE.search(text) or curation.ADMIN.search(text):
                    context=False
                    exclusions['系统或软件及项目事务']=exclusions.get('系统或软件及项目事务',0)+1
                    continue
                if re.search('文件夹|目录|云端|归档|备份|角色编号|手绘记录|创作记录',text) and not SELF.search(text):
                    context=False
                    exclusions['归档与文件事务']=exclusions.get('归档与文件事务',0)+1
                    continue
                attached=' '.join(declared)
                named=[(p,n) for p,n,_ in catalog.roles.values() if n and n in text+' '+attached]
                if named:
                    # The window moves from role to role: this role's part starts when it alone is being made,
                    # goes on while it is named beside others or only borrowed from, and ends at another role.
                    now=follow(role[1] if context else None,focus(text,attached,[n for _,n in named])[0])
                    context=now==role[1] and (context or role in named)
                if not context:
                    exclusions['缺少本角色上下文']=exclusions.get('缺少本角色上下文',0)+1;continue
                if not text or GENERIC.fullmatch(text):
                    exclusions['无具体设计内容']=exclusions.get('无具体设计内容',0)+1;continue
                personal=bool(SELF.search(text))
                # Words nominate a candidate only. Adoption requires separate image evidence.
                generic_quality=len(re.findall('高清晰度|平滑渐变|消除噪点|高频杂乱|质感精修|保持画风一致|画面干净',text))>=3
                adopted=bool(ADOPT.search(text));judged=len(text)>=6 and judgment(text)
                specific=bool((ACTION.search(text) and len(text)>=12 or judged or adopted) and not generic_quality)
                if REFERENCE.search(text) and not personal:
                    exclusions['普通参考或素材']=exclusions.get('普通参考或素材',0)+1;continue
                if not (personal and locs or specific):
                    exclusions['缺少可核对干预']=exclusions.get('缺少可核对干预',0)+1;continue
                if last_user and last_user['text']==text and when[:19]==last_user['time'][:19] and count-last_user['line']<=4:
                    last_user['pictures'].extend(locs);continue
                last_user=dict(id=sha256((sid+'|'+when+'|'+text).encode()).hexdigest(),session=sid,speaker='user',
                               text=text,time=when,line=count,pictures=locs,personal=personal,
                               kind='本人采用决策' if adopted and not ACTION.search(text) else '本人设计判断' if judged and not ACTION.search(text) else '本人设计指导',
                               source=str(path),offset=pos,line_sha256=sha256(line).hexdigest())
                messages.append(last_user)
            elif context and locs:
                messages.append(dict(session=sid,speaker='result',pictures=locs,time=when,line=count))
            if len(messages)>6000:raise ValueError('所选会话的本角色记录超过 6000 条，请缩小会话范围')
    return dict(format=FORMAT,offset=offset,line=count,context=context,tail=_tail(path,offset),messages=messages,
                excluded=exclusions,size=before.st_size,stamp=before.st_mtime_ns)

def read_picture(locator):
    path=Path(locator['source'])
    if any(linked(p) for p in (path,*path.parents)):raise ValueError('会话路径已变化')
    with path.open('rb') as source:
        source.seek(locator['offset']);line=source.readline(history.LINE_LIMIT+1)
    if sha256(line).hexdigest()!=locator['line_sha256']:raise ValueError('原始消息已变化')
    reference=locator['reference']
    allowed=[path]
    if reference!='embedded':
        target=Path(reference)
        if not target.is_absolute():target=path.parent/target
        allowed.append(target)
    picture=history.Picture(path,locator['offset'],locator['slot'],reference,tuple(allowed))
    return picture.read()
