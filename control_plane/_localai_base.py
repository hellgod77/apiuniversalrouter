"""Managed loopback LocalAI runtime and administrator background jobs."""
import asyncio,json,os,platform,secrets,socket,subprocess,threading,time,uuid
from pathlib import Path
import httpx
from fastapi import HTTPException,Request

class LocalAIManager:
    VERSION='v4.12.1'
    UNIT=os.environ.get('TANK_LOCALAI_UNIT','tank-localai-'+os.environ.get('PORT','8767')+'.service')
    def __init__(self,control):
        self.control=control
        self.root=Path(os.environ.get('TANK_LOCALAI_ROOT') or str(control.database.path.parent/'localai'))
        self.root.mkdir(parents=True,exist_ok=True,mode=0o700)
        self.config_path=self.root/'tank-config.json'
        if not self.config_path.exists():
            with socket.socket() as s:
                s.bind(('127.0.0.1',0));port=s.getsockname()[1]
            self.config_path.write_text(json.dumps({'port':port,'key':secrets.token_urlsafe(32),'boot':True}))
            self.config_path.chmod(0o600)
        self.config=json.loads(self.config_path.read_text());self.jobs={};self.lock=threading.Lock()
        self.write_environment()
    def write_environment(self):
        text='LOCALAI_API_KEY='+self.config['key']+'\n'
        try:
            encrypted=self.control.local_audio.store().get('huggingface_token')
            if encrypted:
                token=self.control.database.secret_box.decrypt_bytes(encrypted.encode()).decode()
                if '\n' not in token and '\r' not in token:text+='HF_TOKEN='+token+'\n'
        except Exception:pass
        p=self.root/'localai.env';p.write_text(text);p.chmod(0o600)
    def command(self,args,log=None):
        result=subprocess.run(args,stdout=log or subprocess.PIPE,stderr=subprocess.STDOUT,text=True,timeout=1800)
        if result.returncode: raise RuntimeError('Command failed: '+str(args[0])+' '+str(result.stdout or 'See job log.'))
        return result.stdout or ''
    def release_info(self):
        with httpx.Client(timeout=25,follow_redirects=True,trust_env=False) as client:
            r=client.get('https://api.github.com/repos/mudler/LocalAI/releases/latest');r.raise_for_status();data=r.json()
        return {'version':data['tag_name'],'current':self.status()['version'],'url':data['html_url']}
    def status(self):
        active=subprocess.run(['systemctl','is-active',self.UNIT],capture_output=True,text=True).stdout.strip()=='active'
        boot=subprocess.run(['systemctl','is-enabled',self.UNIT],capture_output=True,text=True).stdout.strip()=='enabled'
        return {'installed':(self.root/'local-ai').exists(),'running':active,'start_on_boot':boot,'version':self.config.get('version',self.VERSION),'jobs':list(self.jobs.values())[-20:]}
    def submit(self,action,body,user):
        with self.lock:
            if any(x['status']=='running' for x in self.jobs.values()): raise HTTPException(409,'A LocalAI operation is already running.')
            jid=uuid.uuid4().hex;job={'id':jid,'action':action,'status':'running','message':'Starting','log':'','created':time.time()};self.jobs[jid]=job
        def work():
            path=self.root/(jid+'.log')
            try:
                with path.open('w') as log:
                    job['message']='Working — open progress for details'
                    if action in {'install','update'}:
                        arch={'x86_64':'amd64','aarch64':'arm64'}.get(platform.machine())
                        if not arch: raise ValueError('Unsupported CPU architecture')
                        version=self.release_info()['version'] if action=='update' else self.VERSION
                        binary=self.root/'local-ai';temp=self.root/'local-ai.download'
                        temp.unlink(missing_ok=True)
                        if not temp.exists():
                            self.command(['curl','--fail','--location','--retry','2',f'https://github.com/mudler/LocalAI/releases/download/{version}/local-ai-{version}-linux-{arch}','--output',str(temp)],log)
                        temp.chmod(0o700);self.command([str(temp),'--version'],log)
                        if binary.exists():
                            import shutil
                            shutil.copy2(binary,self.root/'local-ai.previous')
                        temp.replace(binary)
                        for folder in ('models','backends','configuration','data'): (self.root/folder).mkdir(exist_ok=True)
                        env=self.root/'localai.env';self.write_environment()
                        unit=f'''[Unit]
Description=Tank managed LocalAI execution plane
After=network-online.target
[Service]
WorkingDirectory={self.root}
EnvironmentFile={env}
Environment=HOME={self.root}
Environment=GOMEMLIMIT=512MiB
Environment=GOGC=50
ExecStart={binary} run --address=127.0.0.1:{self.config['port']} --disable-web-ui --disable-local-ai-assistant --disable-agents --disable-mcp --threads=2 --enable-watchdog-idle --watchdog-idle-timeout=2m --models-path={self.root}/models --backends-path={self.root}/backends --localai-config-dir={self.root}/configuration
Restart=on-failure
TimeoutStopSec=30
UMask=0077
[Install]
WantedBy=multi-user.target
'''
                        Path('/etc/systemd/system/'+self.UNIT).write_text(unit);self.command(['systemctl','daemon-reload'],log);self.command(['systemctl','restart',self.UNIT],log); self.command(['systemctl','enable',self.UNIT],log)
                        healthy=False
                        for _ in range(60):
                            try:
                                with httpx.Client(timeout=2,trust_env=False) as client:
                                    response=client.get('http://127.0.0.1:'+str(self.config['port'])+'/v1/models',headers={'Authorization':'Bearer '+self.config['key']})
                                if response.status_code==200:healthy=True;break
                            except Exception:pass
                            time.sleep(1)
                        if not healthy:
                            previous=self.root/'local-ai.previous'
                            if previous.exists():previous.replace(binary);self.command(['systemctl','restart',self.UNIT],log)
                            raise RuntimeError('New LocalAI did not become healthy; restored previous binary when available.')
                        self.config['version']=version;self.config_path.write_text(json.dumps(self.config))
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
            if action=='register':
                model=str(body.get('model') or '').strip();cap=str(body.get('capability') or 'chat')
                if cap not in {'chat','responses','completions','embeddings','audio.speech','audio.transcribe','audio.translate'}: raise HTTPException(422,'Choose a supported capability.')
                if not model: raise HTTPException(422,'Choose an installed model.')
                account=self.control.database.save_provider_account(user['id'],user['id'],{'provider_slug':'cloud','label':'Managed LocalAI','secret':self.config['key'],'config':{'base_url':f"http://127.0.0.1:{self.config['port']}/v1"}})
                return self.control.database.save_model_profile(user['id'],user['id'],{'provider_account_id':account['id'],'public_id':body.get('name') or model,'provider_model':model,'capability':cap,'enabled':True})
            if action not in {'install','update','start','stop','boot','model-install','uninstall'}: raise HTTPException(404,'Unknown operation')
            return self.submit(action,body,user)
        @app.get('/api/v15/admin/localai/runtime-log')
        async def runtime_log(request:Request):
            self.control.session_user(request,roles=('admin',))
            text=await asyncio.to_thread(self.command,['journalctl','-u',self.UNIT,'-n','150','--no-pager'])
            return {'log':text}
        @app.get('/api/v15/admin/localai/models')
        async def models(request:Request):
            self.control.session_user(request,roles=('admin',))
            try:
                async with httpx.AsyncClient(timeout=10,trust_env=False) as c:
                    r=await c.get(f"http://127.0.0.1:{self.config['port']}/v1/models",headers={'Authorization':'Bearer '+self.config['key']});r.raise_for_status();return r.json()
            except Exception as e: raise HTTPException(503,'LocalAI model discovery failed: '+str(e))
