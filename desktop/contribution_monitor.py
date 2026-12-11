"""What is done in the background for the sessions the owner imports herself; the same on every computer."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from desktop import drive,history,contributions,contribution_auto,contribution_sources,contribution_requests
from desktop.style import collect,model

class ContributionMonitor:
    def __init__(self,app):
        self.app=app
        self.pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix='ArtContributions')
        self.future=None;self.stop=Event();self.docs={};self.owner=None;self.status='';self.note=''
        self.served=[];self.news=[];self.tried=set()    # imports done for another computer; answers to what was asked here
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
        mounted=drive.locate()
        if mounted and drive.overtaken(mounted):        # rearranged on another computer while this one was open
            if getattr(app,'arranging',False):      # or by this one, which closes itself once the index has followed
                self.alarm=app.root.after(10000,self.start);return
            from tkinter import messagebox
            app.status.set(drive.MOVED)
            messagebox.showinfo('ArtArchive',drive.MOVED+'。',parent=app.root);app.root.destroy();return
        self.owner=session['owner'];owner=self.owner;self.stop=Event();stop=self.stop
        snapshot=app.snapshot.copy();store=app.store
        def work():
            root=drive.locate()
            if not root or not (drive.LEGACY or drive.arranged(root)):return ''        # never in a half-rearranged archive
            catalog=history.Catalog(snapshot);failures=[]
            # Nothing is recognised, linked, compared or copied by itself any more (the owner, 2026-12-11). What
            # is left is what she asks for: an import she asked for on another computer is done here when this
            # one holds the original, and what she asked for here while the Drive was away is written now.
            try:
                sources=contribution_sources.discover(root,store.get('contribution-extra-sources-'+contributions.owner_key(owner),[]))
                # A session she imported herself is read on: what she and the AI say in it afterwards reaches the
                # style library. No other session on this computer is opened.
                hers=contribution_auto.wholes(store.get(contribution_auto.key(owner),{}))
                following=[row for row in sources if row['id'] in hers]
                if following:contribution_auto.run(root,owner,following,catalog,store,stop.is_set)
                contribution_requests.flush(root,store,owner)
                self.served=contribution_requests.serve(root,owner,sources,catalog,store,stop.is_set,self.tried)
                seen=set(store.get(contribution_requests.seen_key(owner),[]))
                self.news=[item for item in contribution_requests.listing(root,owner) if item['state'] in ('done','choose')
                           and item.get('device')==contribution_requests.device() and item['id'] not in seen]
            except (OSError,ValueError):self.served=[]
            # A session she imported carries words for the style library: the library is tidied when one arrives.
            place=lambda name:model.home(root,name)
            arrived=contributions.imported_names(root,owner)
            homes={place(name) for words in drive.CHARACTER_SERIES for name in model.all_series(root) if any(w in name for w in words)} if arrived else set()
            for name in sorted(homes):
                mark='contribution-style-'+contributions.owner_key(owner)+'-'+name;marks=sorted('imported|'+item for item in arrived)
                if stop.is_set() or app.cloud.session.get('owner')!=owner:break
                if store.get(mark,[])!=marks:
                    try:collect.refresh(root,owner,name);store.set(mark,marks)
                    except (OSError,ValueError,KeyError) as error:failures.append('风格库整理稍后重试：'+str(error)[:60])
            return '；'.join(dict.fromkeys(failures))
        self.future=self.pool.submit(work)
        app.root.after(250,self.poll)

    def poll(self):
        if not self.future:return
        if not self.future.done():self.app.root.after(300,self.poll);return
        job,self.future=self.future,None
        if self.app.cloud.session.get('owner')==self.owner and not self.stop.is_set():
            try:
                self.note=job.result()
                desk=getattr(self.app,'desk',None)
                if hasattr(desk,'show_news'):desk.show_news(self.news)
                served,self.served=self.served,[]
                self.status=''
                if served:self.status='已按'+'、'.join(dict.fromkeys(str(item.get('device','')) for item,_ in served))+'的要求导入 '+'、'.join(
                    '「'+str(report.get('title') or item['words'])[:30]+'」' for item,report in served)
                if self.note:self.status+=(' · ' if self.status else '')+self.note
                if self.status:self.app.status.set(self.status)
            except Exception as error:
                self.note=str(error);self.app.status.set('历史会话导入需重试 · '+self.note[:120])
        self.alarm=self.app.root.after(90000,self.start)

    def document(self,role):
        if role in self.docs:return self.docs[role]
        root=drive.locate()
        if root and self.app.cloud.session:
            doc=contributions.latest(root,role,self.app.cloud.session['owner'])
            if doc:self.docs[role]=doc
            return doc
        return None
