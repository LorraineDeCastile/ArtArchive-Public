"""Artist-facing decisions use only public evidence within a single conversation."""
import re
from html import unescape
from pathlib import PureWindowsPath

SYSTEM=re.compile(r'<(?:environment_context|system-reminder|permissions instructions|app-context|turn_aborted|skill[s_]|subagent_notification|send_user_message|command_sessions|user_instructions|developer|system|codex_apps_client_time_context)|^# (?:AGENTS\.md|Skills)|You are (?:Codex|ChatGPT)|"(?:sandbox_permissions|prefix_rule|justification|risk_level|user_authorization|approved|decision|recipient_name|tool_calls|tool_call_id|cmd|command|chunk_id|approval|questionItemId|rationale|risk)"\s*:|^\s*(?:functions\.|mcp__|Command:|Chunk ID:|tool_call|Exit code:|Wall time:|The user wants)',re.I)
DEV=re.compile(r'ArtArchive|Supabase|pCloud|Render 部署|GitHub|API\s*(?:key|密钥|授权)|MCP|pytest|PowerShell|SQLite|修复.{0,8}(?:登录|代码|程序|软件|页面)|(?:开发|部署|安装|升级|运行|编译).{0,12}(?:客户端|插件|软件|程序|脚本|工作台|网站|接口|仓库|服务器|代码)|(?:客户端|程序|软件|网页|管理平台|数据库|快捷方式|工作区).{0,8}(?:功能|界面|目录|路径|设计|登录|开发|优化|部署|升级)|扫描.{0,12}(?:会话|资料|记录)|(?:目录|首页|页面|按钮|工作台|界面|表格)(?:架构|结构|布局|设计|原型|优化)|界面设计示意|(?:^|\n)\s*(?:import |def |PS [A-Z]:|\x60{3}(?:json|python|javascript|powershell))',re.I)
VISUAL=re.compile(r'插画|插畫|原画|绘制|绘画|手绘|画一|画出|画面|重画|重绘|绘本|立绘|构图|草图|线稿|色稿|粗色|上色|配色|色调|光影|笔触|画风|人物造型|角色设计|完稿|定稿|成品图|水墨|图层|提示词|精修|标注稿|草稿|盔甲|发型|衣袖|袖口|头饰|明暗|五官|服饰|姿态|透视|轮廓|背景图|立姿|坐姿|肖像|参考图|参考素材|分层|\.ps[db]\b|\b(?:illustration|sketch|paint|portrait|lineart|costume|composition|palette|lighting|redraw|inpaint|prompt)\b',re.I)
ACTION=re.compile(r'帮我|请|绘|画|制作|生成|设计|改|调|保留|不要|参考|换成|加强|弱化|去掉|删除|加上|优化|处理|导出|完成|上传|发[布表]|定稿|风格|提示词|构图|标注|精修|版本|创作|\b(?:draw|make|create|paint|change|edit|render|remove|keep|sketch|prompt)\b',re.I)
FOLLOW=re.compile(r'这张|这一版|上一版|这版|这个角色|改成|再改|再画|重新画|再亮|调亮|放大|缩小|改暗|下一稿|保留.{0,8}(?:袖|脸|手|颜色)|换个姿势')
STAGE=re.compile('这是最终成品|这是最终定稿|我已手绘标注|我手动修改了|我已人工精修')
INCIDENT=re.compile(r'例如|比如|举例|假设|示例|案例|测试(?:图|数据)|(?:参考|类似|像).{0,8}的.{0,4}(?:画法|风格|配色)')
RESEARCH=re.compile(r'是谁|有何关系|历史上|故事简介|百科|名单|排名|读后感')
WRAPPER=re.compile(r'(?:^|\n)## My request(?: for Codex)?\s*:\s*',re.I)
ADMIN=re.compile(r'表格|工作簿|单元格|进度表|报价单|合同条款|合同模板|合同审查|excel|spreadsheet|xlsx|xlsm|项目排期|验收清单',re.I)
NEW_ART=re.compile(r'帮我.{0,8}(?:画一|绘制|重绘)|请.{0,5}(?:重绘|绘制|画一)|开始.{0,5}(?:画|绘制)|我已手绘|我手动修改了')

def request_text(text):
    parts=WRAPPER.split(text)
    if len(parts)>1:
        text=parts[-1]
    elif 'priorConversation' in text or text.lstrip().startswith(('# Files mentioned by the user','## Referenced ChatGPT')):
        return ''
    return unescape(re.sub(r'<image\b[^>]*>.*?</image>',' ',text,flags=re.S|re.I)).strip()

def attachment_paths(text):
    if not text.lstrip().startswith('# Files mentioned by the user:'):
        return []
    header=WRAPPER.split(text,maxsplit=1)[0]
    return re.findall(r'^## [^\n]+?: ([A-Za-z]:[^\n]+\.(?:png|jpe?g|webp|tiff?|psd))\s*$',header,re.I|re.M)

def subject(catalog,text):
    return catalog.identify(text,'',catalog.project_matches(text))

def directs_artwork(text,terms):
    for clause in re.split(r'[。！？!?;；\n]',text):
        if not VISUAL.search(clause):continue
        for term in terms:
            if not term:continue
            match=re.search(re.escape(term),clause,re.I)
            if not match:continue
            before=clause[:match.start()].strip()
            after=clause[match.end():]
            if re.search(r'提到|想起|想到|听说|读到|好比|举例|别画|不要画|不是|类似|模仿|参考.{0,4}$',before):continue
            if re.search(r'的?(?:故事|历史|例子|名单|传记)',after[:8]):continue
            if len(before)<=1 or re.search(r'(?:绘制|重绘|画|给|将|让|替|把|角色|主人公|人物|主角|设计|修改|生成|精修|项目|制作|水浒传?108将|三国人物系列)\s*[：《「【“]?\s*$',before,re.I):
                return True
            if re.match(r'的?(?:立绘|插画|头像|构图|线稿|草图|姿态|衣袖|袖口|盔甲|服饰|配色|提示词|原画|精修|脸部)',after.strip()):
                return True
    return False

def decide(catalog,speaker,text,refs,cwd,previous,active):
    if ADMIN.search(text):
        return '无关','','制表或项目事务'
    if SYSTEM.search(text) or DEV.search(text):
        return '无关','','系统或软件记录'
    if speaker=='attachment':
        return '无关','','工具查看图片，保留在原会话'
    if speaker in ('generated','assistant'):
        if not active or not refs:
            return '无关','','未关联的工具或助手消息'
        if previous:
            return '有效',previous,'关联前一条创作指令的图片'
        if speaker=='generated':
            return '有效','','原始生成事件关联本轮创作'
        return '待确认','','图片缺少角色依据'
    if speaker!='user':
        return '无关','','非创作发言'
    visual=bool(VISUAL.search(text) and ACTION.search(text) or STAGE.search(text))
    follow=bool(FOLLOW.search(text) and active)
    if not (visual or follow or refs or len(text)<64 and ('项目' in text or active)):
        return '无关','','缺少美术创作意图'
    direct,why=subject(catalog,text)
    labeled=bool(direct and refs and (visual or len(text.strip())<=12))
    if not (visual or follow or labeled):
        if active and why=='多个候选':
            return '待确认','','多个候选'
        if FOLLOW.search(text) and catalog.project_matches(text):
            return '待确认','','项目明确，本轮角色待确认'
        if refs and active or active and why=='多个候选' or direct and catalog.project_matches(text):
            return '待确认','','项目、附件或角色需要确认'
        return '无关','','缺少美术创作意图'
    if INCIDENT.search(text) or why=='多个候选' or RESEARCH.search(text):
        return '待确认','','角色提及或目标有歧义'
    named=[]
    for ref in refs:
        if len(ref)<800 and not ref.startswith(('data:','https:','http:')):
            key,_=subject(catalog,PureWindowsPath(ref).name)
            if key:named.append(key)
    pathrole=''
    if cwd:
        pathrole,_=subject(catalog,' / '.join(PureWindowsPath(cwd).parts[-2:]))
    candidates=set(named+([direct] if direct else []))
    if len(candidates)>1 or (pathrole and direct and pathrole!=direct):
        return '待确认','','指令和文件线索不一致'
    if direct:
        project,name,aliases=catalog.roles[direct]
        if (labeled and text.strip() in (name,*aliases)) or directs_artwork(text,(name,*aliases)):
            return '有效',direct,'指令直接指定创作对象'
        return '待确认','','姓名与创作目标的关系不明确'
    if candidates and visual:
        return '有效',next(iter(candidates)),'创作指令与附件文件名'
    if pathrole and visual and (not previous or previous==pathrole):
        return '有效',pathrole,'创作指令与角色工作目录'
    if follow and previous:
        return '有效',previous,'同一会话内连续修改'
    if visual and re.search(r'帮我.{0,15}(?:画|绘|改|生成|制作)|(?:请|需要).{0,10}(?:绘制|重绘|画出)|(?:改成|调整|保留|去掉|重画|重绘|缩小|放大).{0,18}(?:颜色|画面|构图|五官|脸部|背景|手部|袖|线稿|图层)|(?:绘制|重绘|画一张|生成一张|我手动修改了|这是最终定稿)|\b(?:draw|paint|redraw) (?:a|the)\b',text,re.I):
        return '有效','','明确的美术委托或修改，角色未指定'
    return '待确认','','有创作指令，角色待确认'
