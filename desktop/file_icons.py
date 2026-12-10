"""Theme-aware silhouettes used in the real folder browser."""
from desktop import theme

def file_palette():
    if theme.p==theme.PALETTES['奶油樱粉']:
        return '#FFF8FB','#F3E7EE','#DEA8BF','#EAC3D4'
    if theme.p==theme.PALETTES['专业中性灰']:
        return theme.p.bg,theme.p.panel,'#777A80','#A1A4AA'
    return theme.p.bg,theme.p.panel,'#96657D','#C793AA'

def draw_tile(canvas,left,top,right,bottom,fill,radius=7):
    radius=min(radius,(right-left)/5,(bottom-top)/5)
    canvas.create_rectangle(left+radius,top,right-radius,bottom,fill=fill,outline='')
    canvas.create_rectangle(left,top+radius,right,bottom-radius,fill=fill,outline='')
    for x,y in ((left,top),(right-2*radius,top),(left,bottom-2*radius),(right-2*radius,bottom-2*radius)):
        canvas.create_oval(x,y,x+2*radius,y+2*radius,fill=fill,outline='')

def draw_source(canvas,x,y,size,note=''):
    """A Photoshop working file: the dark square with a blue frame and 'Ps', never a picture of its content."""
    half=size/2;frame=max(2,size/22)
    draw_tile(canvas,x-half,y-half,x+half,y+half,'#31A8FF',size/5)
    draw_tile(canvas,x-half+frame,y-half+frame,x+half-frame,y+half-frame,'#001E36',size/5-frame)
    canvas.create_text(x,y,text='Ps',fill='#31A8FF',font=('Segoe UI',-max(8,round(size*.46)),'bold'))
    if note:canvas.create_text(x,y+half+12,text=note,fill=theme.p.muted,font=('Microsoft YaHei UI',9))

def draw_symbol(canvas,e,x,y,size):
    _,_,back,front=file_palette()
    # Render small UI silhouettes at 3x resolution for clean curves and diagonal strokes.
    scale=3
    width=max(8,round(size));height=round(width*84/128) if e.folder else width
    from PIL import Image, ImageDraw, ImageTk
    image=Image.new('RGBA',(width*scale,height*scale))
    draw=ImageDraw.Draw(image)
    def box(coords,fill,radius=2):
        draw.rounded_rectangle(tuple(round(v*scale) for v in coords),radius=round(radius*scale),fill=fill)
    if e.folder:
        unit=width/128
        def rect(coords,color,radius):
            box(tuple(v*unit for v in coords),color,radius*unit)
        rect((0,15,128,84),back,7)
        rect((0,0,47,35),back,7)
        draw.polygon([(round(v*unit*scale),round(w*unit*scale)) for v,w in
                      [(34,0),(46,0),(59,15),(68,15),(68,35),(34,35)]],fill=back)
        rect((0,24,128,84),front,7)
    else:
        ink={'源文件':'#718CC6','文档':'#617BC8','表格':'#429B78','压缩包':'#B49C65',
             '视频':'#A078B9','图片':'#D994B1','文本与记录':'#938B98'}.get(e.kind,theme.p.muted)
        if e.ext=='.pdf':ink='#CF7A88'
        if theme.p==theme.PALETTES['专业中性灰']:ink=theme.p.soft
        unit=width/24
        def line(points):
            coords=[(round((px+12)*unit*scale),round((py+12)*unit*scale)) for px,py in points]
            stroke=max(2,round(1.8*unit*scale))
            draw.line(coords,fill=ink,width=stroke,joint='curve')
            radius=stroke/2
            for px,py in (coords[0],coords[-1]):
                draw.ellipse((px-radius,py-radius,px+radius,py+radius),fill=ink)
        def outline(coords,radius):
            bounds=tuple(round(v*unit*scale) for v in coords)
            draw.rounded_rectangle(bounds,radius=round(radius*unit*scale),outline=ink,width=max(2,round(1.8*unit*scale)))
        if e.kind=='表格':
            outline((3,3,21,21),2)
            line([(-3,-9),(-3,9)]);line([(-9,-3),(9,-3)])
        elif e.kind=='视频':
            outline((2,6,16,20),3)
            line([(4,-2),(10,-5),(10,7),(4,4)])
        elif e.kind=='源文件':
            line([(-10,0),(-5,-6),(5,-6),(10,0),(-10,0)])
            line([(-8,4),(8,4)]);line([(-6,8),(6,8)])
        elif e.kind=='图片':
            outline((3,3,21,21),3)
            line([(-8,6),(-3,0),(1,5),(4,2),(8,6)])
            draw.ellipse(tuple(round(v*unit*scale) for v in (14,6,17,9)),fill=ink)
        else:
            outline((5,2,20,22),3)
            line([(2,-10),(2,-4),(8,-4)])
            if e.kind=='压缩包':
                line([(-3,-8),(-3,-5),(-1,-5),(-1,-2),(-3,-2),(-3,2)])
                outline((8,16,12,20),1)
            else:
                line([(-3,-1),(4,-1)]);line([(-3,3),(1,3)])
    image=image.resize((width,height),Image.Resampling.LANCZOS)
    photo=ImageTk.PhotoImage(image,master=canvas)
    if not hasattr(canvas,'symbol_photos'):canvas.symbol_photos=[]
    canvas.symbol_photos.append(photo)
    canvas.create_image(x,y,image=photo)
