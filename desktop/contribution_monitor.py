"""Background recognition, filing and checking of the art sessions each computer holds; the same on every computer."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from collections import defaultdict
from pathlib import Path
from desktop import drive,history,library,contributions,contribution_sources,contribution_auto,contribution_requests
from desktop.style import collect,model

class ContributionMonitor:
    def __init__(self,app):
        self.app=app
        self.pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix='ArtContributions')
        self.future=None;self.stop=Event();self.docs={};self.owner=None;self.status='';self.note='';self.linked=[]
        self.pending=0;self.found=0              # art sessions waiting for the owner to name a role (shown; last counted)
        self.rows=[]                             # the last listing of the archive, so an unchanged file is not opened again
        self.taken=None                          # role -> sessions whose link was taken back, as the last check found them
        self.served=[];self.news=[];self.tried=set()    # imports done for another computer; answers to what was asked here
        self.alarm=app.root.after(3500,self.start)
        app.root.bind('<Destroy>',self.closed,add='+')

    def closed(self,event):
        if event.widget==self.app.root:self.reset();self.pool.shutdown(wait=False,cancel_futures=True)

    def reset(self):
        self.stop.set();self.docs={};self.status='';self.owner=None;self.taken=None

    def request(self):
        if self.alarm:self.app.root.after_cancel(self.alarm)
        self.alarm=self.app.root.after(1,self.start)

    def start(self):
        if self.future:return
        app=self.app;session=app.cloud.session
        if not session or not app.online or app.paused:
            self.alarm=app.root.after(10000,self.start);return
        self.owner=session['owner'];owner=self.owner;self.stop=Event();stop=self.stop
        snapshot=app.snapshot.copy();store=app.store;prior=self.rows
        def work():
            root=drive.locate()
            if not root:return {},'pCloud Drive 尚未挂载',[],None
            catalog=history.Catalog(snapshot)
            sources=contribution_sources.discover(root,store.get('contribution-extra-sources-'+contributions.owner_key(owner),[]))
            made=[]
            if store.pref().get('auto_link')!='off':
                # Art sessions are found and linked without a dialog; only an unclear role waits for the owner.
                try:made=contribution_auto.run(root,owner,sources,catalog,store,stop.is_set)
                except (OSError,ValueError):pass
            # An import she asked for on another computer is done here when this one holds the original; what
            # she asked for here while the Drive was away is written now. No setting turns this off: she asked.
            try:
                contribution_requests.flush(root,store,owner)
                self.served=contribution_requests.serve(root,owner,sources,catalog,store,stop.is_set,self.tried)
                seen=set(store.get(contribution_requests.seen_key(owner),[]))
                self.news=[item for item in contribution_requests.listing(root,owner) if item['state'] in ('done','choose')
                           and item.get('device')==contribution_requests.device() and item['id'] not in seen]
            except (OSError,ValueError):self.served=[]
            try:self.found=len(contribution_auto.waiting(store,owner,root,catalog,sources))
            except (OSError,ValueError):pass
            links,taken=contributions.index(root,owner)
            # Every computer recognises and files sessions by the same rules. A lightweight computer only leaves
            # alone what would be fetched in bulk through the Drive: copies of sessions that another computer holds.
            own=lambda paths:[p for p in paths if root not in Path(p).parents] if store.light else paths
            found={r['id']:own(r['paths']) for r in sources}
            roles=defaultdict(dict);waiting=0
            for link in links:
                if link['adapter']!='codex' or not link['role']:waiting+=1;continue
                roles[link['role']][link['session']]=found.get(link['session'],[])
            docs={};failures=[f'{waiting} 个会话等待角色或来源'] if waiting and not roles else []
            if roles:self.rows,_=library.scan(root,prior);assets=library.inventory(self.rows,snapshot,[])
            for role,sessions in roles.items():
                if stop.is_set():break
                try:
                    doc,path=contributions.process(root,owner,role,sessions,assets,catalog,store,stop.is_set,taken.get(role,()))
                    if stop.is_set() or app.cloud.session.get('owner')!=owner:break
                    if path:                     # the version this computer wrote itself, once
                        indexed='contribution-index-'+path.stem
                        if not store.get(indexed,False):
                            try:
                                contributions.sync_index(app.cloud,root,path,doc,snapshot);store.set(indexed,True)
                            except Exception:failures.append('Supabase 档案索引稍后重试')
                    if doc['current'].get('reason'):failures.append(doc['current']['reason'])
                    docs[role]=doc
                except (OSError,ValueError,KeyError,InterruptedError) as error:failures.append(str(error))
            # The style library follows the archive by itself once a role's record has changed. A series whose
            # last link was taken back is tidied once more, so nothing of that session stays in it.
            # Series that share a style library (Water Margin and Three Kingdoms) are tidied as that one library.
            place=lambda name:model.home(root,name)
            series={place(role.split('/')[0]):[] for role in roles}        # every library that still has linked sessions
            for role,doc in docs.items():series[place(role.split('/')[0])].append(role+'|'+doc['input_signature'])
            # A session she imported carries words for the style library that belong to no role's record: the
            # library is tidied when one arrives, also when no role's record changed or no role is linked at all.
            arrived=contributions.imported_names(root,owner)
            if arrived:
                homes={place(name) for words in drive.CHARACTER_SERIES for name in model.all_series(root) if any(w in name for w in words)}
                for name in homes:series.setdefault(name,[]).extend('imported|'+item for item in arrived)
            known='contribution-style-'+contributions.owner_key(owner);later=set(series)
            for name in sorted({*series,*map(place,store.get(known,[]))}):
                mark=known+'-'+name;marks=sorted(series.get(name,[]))
                if stop.is_set() or app.cloud.session.get('owner')!=owner:later.add(name);continue
                if name in series and not marks:continue          # its roles could not be checked this time
                if store.get(mark,[])!=marks:
                    try:collect.refresh(root,owner,name);store.set(mark,marks)
                    except (OSError,ValueError,KeyError) as error:
                        failures.append('风格库整理稍后重试：'+str(error)[:60]);later.add(name)
            if sorted(later)!=store.get(known,[]):store.set(known,sorted(later))
            return docs,'；'.join(dict.fromkeys(failures)),made,(set(roles),taken)
        self.future=self.pool.submit(work)
        app.root.after(250,self.poll)

    def poll(self):
        if not self.future:return
        if not self.future.done():self.app.root.after(300,self.poll);return
        job,self.future=self.future,None
        if self.app.cloud.session.get('owner')==self.owner and not self.stop.is_set():
            try:
                docs,self.note,made,state=job.result();self.linked=made
                if state:                        # a role without links is read afresh, so a link taken back is gone at once
                    roles,self.taken=state;self.docs={role:doc for role,doc in self.docs.items() if role in roles}
                self.docs.update(docs)
                pending=self.pending=self.found
                desk=getattr(self.app,'desk',None)
                if hasattr(desk,'show_pending'):desk.show_pending(pending)
                if hasattr(desk,'show_news'):desk.show_news(self.news)
                served,self.served=self.served,[]
                auto=(f'会话自动归入 {len(made)} 个角色（'+'、'.join(dict.fromkeys(r.split('/')[-1] for _,r in made))+'）· ' if made else '')
                if served:auto='已按'+'、'.join(dict.fromkeys(str(item.get('device','')) for item,_ in served))+'的要求导入 '+'、'.join(
                    '「'+str(report.get('title') or item['words'])[:30]+'」' for item,report in served)+' · '+auto
                self.status=auto+f'人工贡献已核对 {len(docs)} 个角色'+(f' · {pending} 个会话待确认角色' if pending else '')+(' · '+self.note if self.note else '')
                if docs or made or served:self.app.status.set(self.status)
            except Exception as error:
                self.note=str(error);self.app.status.set('人工贡献检查需重试 · '+self.note[:120])
        self.alarm=self.app.root.after(90000,self.start)

    def document(self,role):
        if role in self.docs:return self.docs[role]
        root=drive.locate()
        if root and self.app.cloud.session:
            doc=contributions.latest(root,role,self.app.cloud.session['owner'],(self.taken or {}).get(role,()))
            if doc:self.docs[role]=doc
            return doc
        return None
