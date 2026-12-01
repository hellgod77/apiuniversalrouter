"""One-shot local UI screenshot worker; no persistent browser service."""
import base64,json,os,subprocess,threading,time,uuid,venv
from pathlib import Path
from fastapi import HTTPException
from fastapi.responses import Response
PAGES={'status','logs','local-inference','admin','models','workspace','playground','endpoints'}
def capture_job(service,user,body):
    page=str(body.get('page') or 'status')
    if page not in PAGES:raise HTTPException(422,'Choose a Tank UI section, not an arbitrary URL.')
    if not service.browser_lock.acquire(blocking=False):raise HTTPException(409,'A screenshot worker is already running.')
    ident=uuid.uuid4().hex;j={'id':ident,'user_id':user['id'],'status':'running','action':'UI screenshot','message':'Preparing screenshot worker','log':''};service.jobs[ident]=j
    def work():
        root=service.work/'browser';root.mkdir(exist_ok=True,mode=0o700);python=root/'.venv/bin/python';environment={**os.environ,'PLAYWRIGHT_BROWSERS_PATH':str(root/'browsers')};token=None
        def command(args,timeout=900):
            result=subprocess.run(args,capture_output=True,text=True,timeout=timeout,env=environment);j['log']=(j['log']+'\n'+result.stdout[-12000:]+result.stderr[-6000:])[-20000:]
            if result.returncode:raise RuntimeError(result.stderr[-2000:] or 'Screenshot dependency command failed.')
        try:
            if not python.exists():
                j['message']='Installing isolated browser tools (first use only)';venv.EnvBuilder(with_pip=True).create(root/'.venv');command([str(python),'-m','pip','install','playwright==1.56.0'])
            if not (root/'ready').exists():
                j['message']='Downloading headless Chromium and its system dependencies';command([str(python),'-m','playwright','install','--with-deps','chromium']);(root/'ready').write_text('1.56.0')
            session=service.db.create_session(user['id'],1);token=session['token'];j['message']='Rendering '+page
            payload={'port':int(os.environ.get('PORT','8766')),'session':token,'page':page,'mobile':bool(body.get('mobile'))}
            script="""import sys,json,base64
from playwright.sync_api import sync_playwright
p=json.load(sys.stdin)
with sync_playwright() as s:
 b=s.chromium.launch(headless=True,args=['--disable-dev-shm-usage','--no-sandbox'])
 try:
  c=b.new_context(viewport={'width':390 if p['mobile'] else 1280,'height':844 if p['mobile'] else 900})
  c.add_cookies([{'name':'tank_v15_session','value':p['session'],'url':'http://127.0.0.1:'+str(p['port'])}])
  c.route('**/*',lambda route:route.continue_() if route.request.url.startswith(('http://127.0.0.1:'+str(p['port'])+'/','data:','blob:')) else route.abort())
  page=c.new_page();page.goto('http://127.0.0.1:'+str(p['port'])+'/',wait_until='domcontentloaded',timeout=30000);page.wait_for_timeout(1500)
  nav=page.locator('[data-page=\"'+p['page']+'\"]').first
  nav.wait_for(state='attached',timeout=15000)
  page.wait_for_function("sel => !document.querySelector(sel).hidden",arg='[data-page="'+p['page']+'"]',timeout=15000)
  nav.evaluate('(button) => button.click()')
  page.wait_for_timeout(1000);print(base64.b64encode(page.screenshot(full_page=False)).decode())
 finally:b.close()
"""
            result=subprocess.run([str(python),'-c',script],input=json.dumps(payload),capture_output=True,text=True,timeout=90,env=environment)
            if result.returncode:raise RuntimeError(result.stderr[-2500:])
            raw=base64.b64decode(result.stdout.strip());(service.work/(ident+'.capture.json')).write_text(json.dumps({'user_id':user['id'],'page':page,'created':time.time()}));(service.work/(ident+'.png.enc')).write_bytes(service.db.secret_box.encrypt_bytes(raw));j.update(status='done',message='Screenshot captured; browser closed.',url='/api/v15/admin/maintenance/screenshots/'+ident,bytes=len(raw));service.record(user,'maintenance.capture',{'page':page,'mobile':payload['mobile']},{'id':ident,'bytes':len(raw)})
        except Exception as e:j.update(status='failed',message=str(e))
        finally:
            if token:service.db.delete_session(token)
            service.browser_lock.release()
    threading.Thread(target=work,daemon=True,name='Tank-UI-capture').start();return j
