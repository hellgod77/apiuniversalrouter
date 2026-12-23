"""Managed loopback LocalAI runtime and administrator background jobs."""
import asyncio,json,os,platform,secrets,socket,subprocess,threading,time,uuid
from pathlib import Path
import httpx
from fastapi import HTTPException,Request

class LocalAIManager:
    VERSION='v4.12.1'
    UNIT='tank-localai-8766.service'
    def __init__(self,control):
        self.control=control
        self.root=Path(os.environ.get('TANK_LOCALAI_ROOT') or '/var/lib/4my-model-router-v15.6.3/localai')
        self.root.mkdir(parents=True,exist_ok=True,mode=0o700)
        self.config_path=self.root/'tank-config.json'
        if not self.config_path.exists():
            with socket.socket() as s:
                s.bind(('127.0.0.1',0));port=s.getsockname()[1]
            self.config_path.write_text(json.dumps({'port':port,'key':secrets.token_urlsafe(32),'boot':False}))
            self.config_path.chmod(0o600)
        self.config=json.loads(self.config_path.read_text());self.jobs={};self.lock=threading.Lock()
    def command(self,args,log=None):
        result=subprocess.run(args,stdout=log or subprocess.PIPE,stderr=subprocess.STDOUT,text=True,timeout=1800)
        if result.returncode: raise RuntimeError('Command failed: '+str(args[0])+' '+str(result.stdout or 'See job log.'))
        return result.stdout or ''
    def status(self):
        if os.environ.get('TANK_CONTAINER')=='1':
            return {'installed':False,'running':False,'start_on_boot':False,'version':self.VERSION,
                    'jobs':[],'external_only':True,'message':'Add LocalAI as a provider connection.'}
        active=subprocess.run(['systemctl','is-active',self.UNIT],capture_output=True,text=True).stdout.strip()=='active'
        boot=subprocess.run(['systemctl','is-enabled',self.UNIT],capture_output=True,text=True).stdout.strip()=='enabled'
        return {'installed':(self.root/'local-ai').exists(),'running':active,'start_on_boot':boot,'version':self.VERSION,'jobs':list(self.jobs.values())[-20:]}
    def submit(self,action,body,user):
        with self.lock:
            if any(x['status']=='running' for x in self.jobs.values()): raise HTTPException(409,'A LocalAI operation is already running.')
            jid=uuid.uuid4().hex;job={'id':jid,'action':action,'status':'running','message':'Starting','log':'','created':time.time()};self.jobs[jid]=job
        def work():
            path=self.root/(jid+'.log')
            try:
                with path.open('w') as log:
                    job['message']='Working — open progress for details'
                    if action=='install':
                        arch={'x86_64':'amd64','aarch64':'arm64'}.get(platform.machine())
                        if not arch: raise ValueError('Unsupported CPU architecture')
                        binary=self.root/'local-ai';temp=self.root/'local-ai.download'
                        if not temp.exists():
                            self.command(['curl','--fail','--location','--retry','2',f'https://github.com/mudler/LocalAI/releases/download/{self.VERSION}/local-ai-{self.VERSION}-linux-{arch}','--output',str(temp)],log)
                        temp.chmod(0o700);self.command([str(temp),'--version'],log);temp.replace(binary)
                        for folder in ('models','backends','configuration','data'): (self.root/folder).mkdir(exist_ok=True)
                        env=self.root/'localai.env';env.write_text('LOCALAI_API_KEY='+self.config['key']+'\n');env.chmod(0o600)
                        unit=f'''[Unit]
Description=Tank managed LocalAI (8766)
After=network-online.target
[Service]
WorkingDirectory={self.root}
EnvironmentFile={env}
Environment=HOME={self.root}
ExecStart={binary} run --address=127.0.0.1:{self.config['port']} --disable-web-ui --disable-local-ai-assistant --models-path={self.root}/models --backends-path={self.root}/backends --localai-config-dir={self.root}/configuration
Restart=on-failure
TimeoutStopSec=30
UMask=0077
[Install]
WantedBy=multi-user.target
'''
                        Path('/etc/systemd/system/'+self.UNIT).write_text(unit);self.command(['systemctl','daemon-reload'],log);self.command(['systemctl','start',self.UNIT],log)
                    elif action in ('start','stop'): self.command(['systemctl',action,self.UNIT],log)
                    elif action=='boot':
                        enabled=bool(body.get('enabled'));self.command(['systemctl','enable' if enabled else 'disable',self.UNIT],log);self.config['boot']=enabled;self.config_path.write_text(json.dumps(self.config))
                    elif action=='model-install':
                        model=str(body.get('model') or '').strip()
                        if not model or model.startswith('-') or len(model)>500: raise ValueError('Choose a gallery model ID.')
                        self.command([str(self.root/'local-ai'),'models','install',model,'--models-path',str(self.root/'models'),'--backends-path',str(self.root/'backends')],log)
                    elif action=='uninstall':
                        self.command(['systemctl','stop',self.UNIT],log);self.command(['systemctl','disable',self.UNIT],log)
                        (self.root/'local-ai').unlink(missing_ok=True)
                    job['status']='done';job['message']='Completed'
            except Exception as e: job['status']='failed';job['message']=str(e)
            finally:
                job['log']=path.read_text(errors='replace')[-30000:] if path.exists() else ''
                self.control.database.audit(int(user['id']),'localai.'+action,'localai',jid)
        threading.Thread(target=work,daemon=True).start();return job
    def routes(self,app):
        @app.get('/api/v15/admin/localai')
        async def status(request:Request):
            self.control.session_user(request,roles=('admin',))
            for job in list(self.jobs.values()):
                p=self.root/(job['id']+'.log')
                if p.exists():
                    with p.open('rb') as f:
                        f.seek(max(0,p.stat().st_size-30000));job['log']=f.read().decode(errors='replace')
            return await asyncio.to_thread(self.status)
        @app.post('/api/v15/admin/localai/{action}')
        async def action(action:str,request:Request):
            user=self.control.session_user(request,roles=('admin',),csrf=True);body=await request.json()
            if os.environ.get('TANK_CONTAINER')=='1':
                raise HTTPException(409,'Use a LocalAI container and add its /v1 URL in Connections.')
            if action=='register':
                model=str(body.get('model') or '').strip();cap=str(body.get('capability') or 'chat')
                if cap not in {'chat','responses','completions','embeddings','audio.speech','audio.transcribe','audio.translate'}: raise HTTPException(422,'Choose a supported capability.')
                if not model: raise HTTPException(422,'Choose an installed model.')
                account=self.control.database.save_provider_account(user['id'],user['id'],{'provider_slug':'cloud','label':'Managed LocalAI','secret':self.config['key'],'config':{'base_url':f"http://127.0.0.1:{self.config['port']}/v1"}})
                return self.control.database.save_model_profile(user['id'],user['id'],{'provider_account_id':account['id'],'public_id':body.get('name') or model,'provider_model':model,'capability':cap,'enabled':True})
            if action not in {'install','start','stop','boot','model-install','uninstall'}: raise HTTPException(404,'Unknown operation')
            return self.submit(action,body,user)
        @app.get('/api/v15/admin/localai/runtime-log')
        async def runtime_log(request:Request):
            self.control.session_user(request,roles=('admin',))
            if os.environ.get('TANK_CONTAINER')=='1':
                return {'log':'Use the logs of the external LocalAI container.'}
            text=await asyncio.to_thread(self.command,['journalctl','-u',self.UNIT,'-n','150','--no-pager'])
            return {'log':text}
        @app.get('/api/v15/admin/localai/models')
        async def models(request:Request):
            self.control.session_user(request,roles=('admin',))
            try:
                async with httpx.AsyncClient(timeout=10,trust_env=False) as c:
                    r=await c.get(f"http://127.0.0.1:{self.config['port']}/v1/models",headers={'Authorization':'Bearer '+self.config['key']});r.raise_for_status();return r.json()
            except Exception as e: raise HTTPException(503,'LocalAI model discovery failed: '+str(e))
