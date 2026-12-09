from desktop import theme
import tkinter as tk
from PIL import Image,ImageTk


class Lightbox(tk.Toplevel):
    """Compare one or two original images with a shared centre and zoom."""
    def __init__(self,parent,images):
        super().__init__(parent)
        self.title('ArtArchive · 图片对比' if len(images)>1 else 'ArtArchive · 原图预览')
        self.geometry('1000x700')
        self.transient(parent)
        self.grab_set()
        self.images=images
        self.zoom=1.;self.center=(.5,.5)
        self.canvases=[];self.photos=[]
        self.drag=None
        self.configure(bg=theme.p.bg)
        controls=tk.Frame(self,bg=theme.p.panel);controls.pack(fill='x')
        self.info=tk.StringVar()
        for label,fn in [('−',lambda:self.scale(.8)),('＋',lambda:self.scale(1.25)),('适应窗口',self.fit)]:
            tk.Button(controls,text=label,command=fn).pack(side='left',padx=4,pady=4)
        tk.Label(controls,textvariable=self.info,bg=theme.p.panel,fg=theme.p.text).pack(side='left',padx=14)
        for name,img in images:
            pane=tk.Frame(self,bg=theme.p.panel);pane.pack(side='left',expand=True,fill='both',padx=2)
            tk.Label(pane,text=name,bg=theme.p.panel,fg=theme.p.muted).pack(fill='x')
            canvas=tk.Canvas(pane,bg=theme.p.preview,highlightthickness=0)
            canvas.pack(fill='both',expand=True)
            canvas.bind('<Configure>',lambda _:self.paint())
            canvas.bind('<MouseWheel>',lambda e:self.scale(1.25 if e.delta>0 else .8))
            canvas.bind('<ButtonPress-1>',lambda e:self.anchor(e))
            canvas.bind('<B1-Motion>',self.pan)
            self.canvases.append(canvas)
        self.bind('<Escape>',lambda _:self.destroy())

    def scale(self,factor):
        self.zoom=max(1,min(24,self.zoom*factor));self.paint()

    def fit(self):
        self.zoom=1;self.center=(.5,.5);self.paint()

    def anchor(self,e):
        self.drag=e.x,e.y,*self.center

    def pan(self,e):
        if self.drag:
            x,y,cx,cy=self.drag
            self.center=(max(0,min(1,cx+(x-e.x)/max(1,e.widget.winfo_width())/self.zoom)),
                         max(0,min(1,cy+(y-e.y)/max(1,e.widget.winfo_height())/self.zoom)))
            self.paint()

    def paint(self):
        self.photos=[]
        for cv,(_,im) in zip(self.canvases,self.images):
            w,h=max(1,cv.winfo_width()),max(1,cv.winfo_height())
            ratio=min(w/im.width,h/im.height)*self.zoom
            sw,sh=min(im.width,w/ratio),min(im.height,h/ratio)
            left=max(0,min(im.width-sw,self.center[0]*im.width-sw/2))
            top=max(0,min(im.height-sh,self.center[1]*im.height-sh/2))
            out=im.resize((max(1,round(sw*ratio)),max(1,round(sh*ratio))),Image.Resampling.BILINEAR,
                          box=(left,top,min(im.width,left+sw),min(im.height,top+sh)))
            photo=ImageTk.PhotoImage(out)
            self.photos.append(photo);cv.delete('all');cv.create_image(w/2,h/2,image=photo)
        self.info.set(f'{self.zoom:.1f} × 适应尺寸　·　滚轮缩放，拖动平移')
