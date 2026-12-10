"""Per-device background checks of shared, explicitly selected contribution sources."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from collections import defaultdict
from pathlib import Path
from desktop import drive,history,library,contributions,contribution_sources,contribution_auto
from desktop.style import collect

class ContributionMonitor:
    def __init__(self,app):
        self.app=app
        self.pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix='ArtContributions')
        self.future=None;self.stop=Event();self.docs={};self.owner=None;self.status='';self.note='';self.linked=[]
        self.alarm=app.root.after(3500,self.start)
        app.root.bind('<Destroy>',self.closed,add='+')

    def closed(self,event):
        if event.widget==self.app.root:self.reset();self.pool.shutdown(wait=False,cancel_futures=True)

    def reset(self):
        self.stop.set();self.docs={};self.status='';self.owner=None

    def request(self):
        if self.alarm:self.app.root.after_cancel(self.alarm)
        self.alarm=self.app.root.after(1,self.start)

    def start(self):
        if self.future:return
        app=self.app;session=app.cloud.session
        if not session or not app.online or app.paused:
            self.alarm=app.root.after(10000,self.start);return
        self.owner=session['owner'];owner=self.owner;self.stop=Event();stop=self.stop
        snapshot=app.snapshot.copy();store=app.store
        def work():
            root=drive.locate()
            if not root:return {},'pCloud Drive 尚未挂载',[]
            catalog=history.Catalog(snapshot)
            sources=contribution_sources.discover(root,store.get('contribution-extra-sources-'+contributions.owner_key(owner),[]))
            made=[]
            if store.pref().get('auto_link')!='off':
                # New sessions that plainly belong to one Water Margin role are linked without a dialog.
                try:made=contribution_auto.run(root,owner,sources,catalog,store,stop.is_set)
                except (OSError,ValueError):pass
            links=contributions.links(root,owner)
            if not links:return {},'',made
            found={r['id']:r['paths'] for r in sources}
            roles=defaultdict(dict);waiting=0
            for link in links:
                if link['adapter']!='codex' or not link['role']:waiting+=1;continue
                roles[link['role']][link['session']]=found.get(link['session'],[])
            if not roles:return {},f'{waiting} 个会话等待角色或来源',made
            rows,_=library.scan(root,[]);assets=library.inventory(rows,snapshot,[])
            docs={};failures=[]
            for role,sessions in roles.items():
                if stop.is_set():break
                try:
                    doc,path=contributions.process(root,owner,role,sessions,assets,catalog,store,stop.is_set)
                    if stop.is_set() or app.cloud.session.get('owner')!=owner:break
                    if path:
                        indexed='contribution-index-'+doc['input_signature']
                        if not store.get(indexed,False):
                            try:
                                contributions.sync_index(app.cloud,root,path,doc,snapshot);store.set(indexed,True)
                            except Exception:failures.append('Supabase 档案索引稍后重试')
                    if doc['current'].get('reason'):failures.append(doc['current']['reason'])
                    docs[role]=doc
                except (OSError,ValueError,KeyError,InterruptedError) as error:failures.append(str(error))
            # The style library follows the archive by itself once a role's record has changed.
            series=defaultdict(list)
            for role,doc in docs.items():series[role.split('/')[0]].append(role+'|'+doc['input_signature'])
            for name,marks in series.items():
                if stop.is_set() or app.cloud.session.get('owner')!=owner:break
                mark='contribution-style-'+contributions.owner_key(owner)+'-'+name
                if store.get(mark)!=sorted(marks):
                    try:collect.refresh(root,owner,name);store.set(mark,sorted(marks))
                    except (OSError,ValueError,KeyError) as error:failures.append('风格库整理稍后重试：'+str(error)[:60])
            return docs,'；'.join(dict.fromkeys(failures)),made
        self.future=self.pool.submit(work)
        app.root.after(250,self.poll)

    def poll(self):
        if not self.future:return
        if not self.future.done():self.app.root.after(300,self.poll);return
        job,self.future=self.future,None
        if self.app.cloud.session.get('owner')==self.owner and not self.stop.is_set():
            try:
                docs,self.note,made=job.result();self.docs.update(docs);self.linked=made
                pending=len(contribution_auto.pending(self.app.store,self.owner))
                auto=(f'自动关联 {len(made)} 个新会话（'+'、'.join(dict.fromkeys(r.split('/')[-1] for _,r in made))+'）· ' if made else '')
                self.status=auto+f'人工贡献已核对 {len(docs)} 个角色'+(f' · {pending} 个会话待确认角色' if pending else '')+(' · '+self.note if self.note else '')
                if docs or made:self.app.status.set(self.status)
            except Exception as error:
                self.note=str(error);self.app.status.set('人工贡献检查需重试 · '+self.note[:120])
        self.alarm=self.app.root.after(90000,self.start)

    def document(self,role):
        if role in self.docs:return self.docs[role]
        root=drive.locate()
        if root and self.app.cloud.session:
            doc=contributions.latest(root,role,self.app.cloud.session['owner'])
            if doc:self.docs[role]=doc
            return doc
        return None
