"""Device-local scheduling and visible job status for mounted-drive exports."""
from concurrent.futures import ThreadPoolExecutor
from queue import SimpleQueue
from threading import Event
import tkinter as tk
from desktop import drive, library, png_export, theme
from desktop.store import atomic, encode


class ExportMonitor:
    def __init__(self,app):
        self.app=app
        self.executor=ThreadPoolExecutor(max_workers=1,thread_name_prefix='ArtArchivePNG')
        self.future=None
        self.stop=Event()
        self.messages=SimpleQueue()
        self.cache={}
        self.index=[]
        self.errors=[]
        self.last={}
        self.owner=None
        self.status=tk.StringVar()
        self.follow()
        self.alarm=app.root.after(1200,self.start)
        app.root.bind('<Destroy>',self.closed,add='+')

    def closed(self,event):
        if event.widget==self.app.root:
            self.stop.set()
            self.executor.shutdown(wait=False,cancel_futures=True)

    def reset(self):
        self.stop.set()
        self.owner=None
        self.errors=[];self.last={}
        self.cache={};self.index=[]
        self.status.set('PNG 自动导出')

    def follow(self):
        """Exporting reads every source file in full, so lightweight mode pauses it until the owner resumes it."""
        chosen=self.app.store.pref().get('pause_png')
        self.paused=self.app.store.light if chosen is None else chosen
        if self.paused:self.stop.set()
        self.status.set(('PNG 自动导出已暂停（轻量模式）' if chosen is None else 'PNG 自动导出已暂停') if self.paused else 'PNG 自动导出')

    def later(self,delay):
        if self.alarm:self.app.root.after_cancel(self.alarm)
        self.alarm=self.app.root.after(delay,self.start)

    def start(self):
        if self.future:return
        session=self.app.cloud.session or {}
        if not session or self.paused or not self.app.online or self.app.paused:
            self.later(4000);return
        self.owner=session['owner']
        self.stop=Event()
        stop,cache,prior,snapshot=self.stop,self.cache,self.index,self.app.snapshot
        self.messages=SimpleQueue()
        messages=self.messages
        def run():
            root=drive.locate()
            if not root:raise ValueError('请登录并挂载 pCloud Drive')
            rows,issues=library.scan(root,prior)
            assets=library.inventory(rows,snapshot,[])
            def progress(done,total,counts,_):
                messages.put((done,total,counts))
            counts,errors=png_export.batch(root,rows,cache,stop,progress,assets)
            return rows,counts,errors+[('目录扫描',issue) for issue in issues]
        self.future=self.executor.submit(run)
        self.app.root.after(250,self.poll)

    def poll(self):
        last=None
        while not self.messages.empty():last=self.messages.get()
        current=(self.app.cloud.session or {}).get('owner')
        if last and current==self.owner and not self.paused:
            self.status.set(f'PNG 导出 {last[0]}/{last[1]}')
        if not self.future.done():
            self.app.root.after(300,self.poll);return
        job,self.future=self.future,None
        if current and current==self.owner:
            try:
                self.index,self.last,self.errors=job.result()
                if self.last.get('已生成') or self.last.get('已更新'):
                    desk=self.app.desk
                    if hasattr(desk,'start_index') and desk.live():desk.start_index()
            except Exception as exc:self.errors=[('自动导出',str(exc))]
            if self.paused:self.status.set('PNG 导出已暂停')
            elif self.errors:self.status.set(f'PNG 导出 · {len(self.errors)} 项需查看')
            else:self.status.set(f'PNG 已检查 {sum(self.last.values())} 份源稿')
        self.later(60000 if not self.stop.is_set() else 1000)

    def toggle(self):
        self.paused=not self.paused
        atomic(self.app.store.root/'settings.json',encode(dict(self.app.store.pref(),pause_png=self.paused)))
        if self.paused:
            self.stop.set();self.status.set('PNG 导出已暂停')
        else:
            self.status.set('正在检查 PNG');self.later(1)

    def details(self,anchor):
        def failures():
            win=tk.Toplevel(anchor);win.title('PNG 导出记录')
            box=tk.Text(win,bg=theme.p.field,fg=theme.p.text,width=78,height=15,wrap='word')
            box.pack(fill='both',expand=True)
            lines=[f'{key}　{value}' for key,value in self.last.items()]
            lines.extend(f'{path}　{reason}' for path,reason in self.errors)
            box.insert('1.0','\n'.join(lines) or self.status.get());box.configure(state='disabled')
        def retry():
            if self.paused:self.toggle()
            else:self.later(1)
        theme.popup(anchor,[('继续自动导出' if self.paused else '暂停自动导出',self.toggle),
                            ('立即检查并重试',retry),('查看结果与失败原因',failures)])
