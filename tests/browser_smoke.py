"""Isolated Chrome + real local app. Cloud/Auth providers use synthetic fixtures.

Never reads browser profiles, user art, credentials, or any hosted account.
Run: python tests/browser_smoke.py --output <qa-directory>
"""
import argparse,base64,hashlib,json,os,socket,sys,threading,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import httpx,uvicorn
from fastapi import Response
from cryptography.fernet import Fernet
from playwright.sync_api import sync_playwright,expect
from app import main
from app.services import Settings
from test_api import FakeDB,FakeCloud

def run(output):
    output.mkdir(parents=True,exist_ok=True)
    sock=socket.socket();sock.bind(('127.0.0.1',0));sock.listen()
    base='http://127.0.0.1:'+str(sock.getsockname()[1])
    db=FakeDB();pc=FakeCloud();owner='00000000-0000-4000-8000-000000000001'
    db.headers={'apikey':'synthetic','Authorization':'Bearer synthetic'}
    main.cfg=Settings(base,'','','','','','',False,128)
    main.DB=lambda cfg,token:db
    main.cloud=lambda user:pc
    main.Cloud=lambda cfg,row:pc
    pc.verify_inbox=lambda:None
    pc.download_link=lambda asset:base+'/__test/content/'+asset['pc_file_id']
    pc.content_hashes=lambda asset,limit:(hashlib.sha256(pc.files[asset['pc_file_id']][1]).hexdigest(),hashlib.sha1(pc.files[asset['pc_file_id']][1]).hexdigest())
    def auth_post(url,**kw):
        if url.endswith('/logout'):return httpx.Response(204)
        assert url==main.cfg.sb+'/auth/v1/token'
        if kw['params']['grant_type']=='password' and kw['json']['password']!='synthetic-password': return httpx.Response(400)
        return httpx.Response(200,json={'access_token':'synthetic-access','refresh_token':'synthetic-refresh','expires_in':3600,'user':{'id':owner,'email':main.cfg.owner_email}})
    def auth_get(url,**kw):
        assert url==main.cfg.sb+'/auth/v1/user'
        return httpx.Response(200,json={'id':owner,'email':main.cfg.owner_email})
    main.httpx.post=auth_post;main.httpx.get=auth_get
    @main.app.get('/__test/content/{file_id}')
    def fixture_content(file_id:str):return Response(pc.files[file_id][1],media_type='application/octet-stream')
    server=uvicorn.Server(uvicorn.Config(main.app,host='127.0.0.1',port=sock.getsockname()[1],log_level='error',access_log=False))
    thread=threading.Thread(target=server.run,kwargs={'sockets':[sock]},daemon=True);thread.start()
    for _ in range(100):
        if server.started:break
        time.sleep(.05)
    assert server.started
    checks=[];errors=[]
    try:
        with sync_playwright() as p:
            chrome=os.getenv('CHROME_PATH')
            default_chrome=Path(r'C:\Program Files\Google\Chrome\Application\chrome.exe')
            if not chrome and default_chrome.exists(): chrome=str(default_chrome)
            browser=p.chromium.launch(executable_path=chrome,headless=True)
            context=browser.new_context(viewport={'width':1440,'height':1000})
            context.route('**/*',lambda route:route.continue_() if route.request.url.startswith(base+'/') else route.abort())
            page=context.new_page();page.on('pageerror',lambda e:(errors.append(str(e)),print('PAGE ERROR:',e,flush=True)))
            page.on('console',lambda m:print('BROWSER:',m.text,flush=True) if m.type=='error' else None)
            page.goto(base)
            expect(page.locator('#loginForm button')).to_be_disabled();checks.append('unconfigured instance disables login without fabricated records')
            main.cfg=Settings(base,'https://supabase.example','synthetic-anon','owner@example.test',Fernet.generate_key().decode(),'synthetic-id','synthetic-secret',False,128)
            db.insert('aa_connections',{'owner':owner,'host':'api.pcloud.com'})
            page.reload();page.locator('#email').fill(main.cfg.owner_email);page.locator('#password').fill('wrong');page.locator('#loginForm button').click()
            expect(page.locator('#loginErr')).to_contain_text('邮箱或密码不正确')
            page.locator('#password').fill('synthetic-password');page.locator('#loginForm button').click();expect(page.locator('#newProject')).to_be_visible();checks.append('login failure and encrypted cookie login')
            page.locator('#newProject').click();page.locator('dialog input[name=name]').fill('测试数据 · 水浒');page.locator('dialog button[type=submit]').click();expect(page.locator('dialog')).to_have_count(0)
            page.locator('#newChar').click();page.locator('dialog input[name=name]').fill('林冲');page.locator('dialog input[name=code]').fill('SH006');page.locator('dialog input[name=aliases]').fill('豹子头');page.locator('dialog button[type=submit]').click();expect(page.locator('[data-character]')).to_have_count(1);checks.append('project and character created through forms')
            page.locator('[data-nav=import]').click();page.locator('#uploadSource').select_option('Codex');page.locator('#parseCodex').check()
            from test_regressions import rollout
            png=base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aF1sAAAAASUVORK5CYII=')
            page.locator('#files').set_input_files([
                {'name':'林冲_测试.png','mimeType':'image/png','buffer':png},
                {'name':'window-a.jsonl','mimeType':'application/jsonl','buffer':rollout()},
                {'name':'window-a-growing.jsonl','mimeType':'application/jsonl','buffer':rollout(extra=True)},
                {'name':'SH006_测试.psd','mimeType':'application/octet-stream','buffer':b'8BPS-synthetic-index-only'}])
            page.locator('#startUpload').click();expect(page.locator('#toast')).to_contain_text('本批次成功 4 个',timeout=15000);assert pc.uploads==4;checks.append('batch image, PSD and growing Codex JSONL imports')
            page.locator('[data-nav=review]').click();expect(page.locator('[data-asset]')).to_have_count(4);checks.append('unclassified assets remain in review after role recognition')
            page.locator('[data-asset]').first.click();page.locator('#editAsset select[name=kind]').select_option('AI迭代');page.locator('#editAsset textarea[name=note]').fill('<img src=x onerror=alert(1)>');page.locator('#editAsset button').click();expect(page.locator('#toast')).to_contain_text('已保存分类与备注');expect(page.locator('#editAsset textarea')).to_have_value('<img src=x onerror=alert(1)>');checks.append('classification persists and user text remains escaped')
            page.locator('#verifyHash').click();expect(page.locator('#toast')).to_contain_text('已完成内容校验');checks.append('private stream verification control')
            page.locator('[data-nav=timeline]').click();expect(page.locator('#events .event')).to_have_count(6);expect(page.locator('#events')).to_contain_text('合并 2 份原档来源');checks.append('timeline merges same-session messages and retains provenance')
            page.screenshot(path=str(output/'synthetic-timeline-desktop.png'),full_page=True)
            # Expire only access cookie; exercise automatic refresh on the next real API request.
            cookies=[x for x in context.cookies() if x['name']!=main.COOKIE]
            context.clear_cookies();context.add_cookies(cookies)
            page.locator('[data-nav=settings]').click();page.locator('#checkConnection').click();expect(page.locator('#connectionResult')).to_contain_text('专用目录已验证');checks.append('automatic session refresh after access cookie expires')
            context.set_default_timeout(5000);page.set_viewport_size({'width':390,'height':844})
            for view in ['overview','assets','review','import','settings','timeline']:
                page.locator('[data-nav='+view+']').click()
                assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'),f'mobile overflow: {view}'
            expect(page.locator('#events .event')).to_have_count(6)
            page.screenshot(path=str(output/'synthetic-timeline-mobile.png'),full_page=True);checks.append('six views fit a 390px mobile viewport')
            page.locator('[data-nav=settings]').click();page.locator('#logout').click();expect(page.locator('#loginForm')).to_be_visible();assert not [x for x in context.cookies() if x['name'] in (main.COOKIE,main.REFRESH)];checks.append('logout revokes fixture session and removes cookies')
            assert not errors,errors
            browser.close()
        result={'checks':checks,'page_errors':errors,'providers':'synthetic fixtures; no real pCloud, Supabase or Render account used'}
        (output/'browser-results.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps(result,ensure_ascii=False,indent=2))
    finally:
        server.should_exit=True;thread.join(timeout=5)

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True)
    run(parser.parse_args().output)
