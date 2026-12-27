"""LocalAI is the beta's local and OpenAI-cloud execution plane."""
import asyncio,base64,hashlib,io,json,os,threading,time,uuid,wave
from pathlib import Path
import httpx
from fastapi import Request,HTTPException
from fastapi.responses import Response,JSONResponse
from ._localai_base import LocalAIManager as Base

MODULES={
 'edge':{'label':'Edge TTS (Microsoft adapter)','model':'edge-tts','backend':'edge-adapter','capability':'audio.speech','voice':'en-US-AriaNeural'},
 'whisper':{'label':'Whisper speech recognition','model':'whisper-base-en','backend':'whisper','capability':'audio.transcribe'},
 'pocket':{'label':'Pocket TTS','model':'pocket-tts','backend':'pocket-tts','capability':'audio.speech','voice':'alba'},
 'kokoro':{'label':'Kokoro speech generation','model':'kokoro','backend':'kokoro','capability':'audio.speech','voice':'af_heart'},
 'moonshine':{'label':'Moonshine speech recognition','model':'moonshine-tiny','backend':'moonshine','capability':'audio.transcribe'},
 'embeddings':{'label':'Vector foundation · BGE small','model':'bge-small-en-v1.5-q8-0','backend':'llama-cpp','capability':'embeddings'},
}
ALIASES={'edge-tts':'edge','local-edge-tts':'edge','faster-whisper':'whisper','moonshine-en':'moonshine','moonshine-tts':'kokoro','pocket-tts':'pocket','bge-small-en-v1.5-q8-0':'embeddings'}

class LocalAIManager(Base):
    def __init__(self,control):
        super().__init__(control);self.module_file=self.root/'modules.json';self.modules=json.loads(self.module_file.read_text()) if self.module_file.exists() else {};self._cloud_lock=threading.Lock();self._catalog=[]
        
        for slug,cfg in self.modules.items():
            if cfg.get('status')=='installing':cfg.update(status='installed' if (self.root/'models'/((cfg.get('spec') or MODULES.get(slug,{})).get('model','')+'.yaml')).exists() else 'interrupted',error='Previous installation was interrupted; run Check health or Install / repair.')
            if cfg.get('spec'):MODULES[slug]=cfg['spec']
        self.vector_enabled=False;self.module_lock=threading.RLock();self.update_settings=self.root/'update-settings.json'
        history=self.root/'job-history.json'
        if history.exists():
            try:
                for j in json.loads(history.read_text()):
                    if j.get('status')=='running':j.update(status='failed',message='Interrupted by Tank restart. Check module health before repairing.')
                    self.jobs[j['id']]=j
            except (ValueError,KeyError):pass
        with self.control.database.connect() as c:
            c.execute('CREATE TABLE IF NOT EXISTS beta_vectors(id INTEGER PRIMARY KEY,user_id INTEGER,key_id INTEGER,created REAL,text TEXT,vector TEXT DEFAULT "",indexed INTEGER DEFAULT 0,error TEXT DEFAULT "")')
            c.execute('CREATE TABLE IF NOT EXISTS beta_module_grants(user_id INTEGER,slug TEXT,alias TEXT,PRIMARY KEY(user_id,alias))')

    def launch(self):
        if os.environ.get('TANK_LOCALAI_BOOTSTRAP','1')=='0' or getattr(self,'launched',False):return
        self.launched=True
        threading.Thread(target=self.bootstrap,daemon=True,name='LocalAI-bootstrap').start()

    def save_modules(self):
        with self.module_lock:
            temp=self.module_file.with_suffix('.tmp');temp.write_text(json.dumps(self.modules));temp.replace(self.module_file)
    def bootstrap(self):
        try:
            if not (self.root/'local-ai').exists():
                job=super().submit('install',{}, {'id':1})
                while job['status']=='running':time.sleep(1)
                if job['status']=='failed':return
            else:
                self.command(['systemctl','start',self.UNIT])
                settings=json.loads(self.update_settings.read_text()) if self.update_settings.exists() else {'automatic':False}
                if settings.get('automatic'):
                    try:
                        release=self.release_info()
                        if release['version']!=self.status()['version']:
                            job=super().submit('update',{}, {'id':1})
                            while job['status']=='running':time.sleep(1)
                    except Exception as e:self.jobs['update-check']={'id':'update-check','action':'Update check','status':'failed','message':str(e),'log':'','created':time.time()}

            for _ in range(60):
                try:self.http('GET','/v1/models');break
                except Exception:time.sleep(1)
            try:
                j={'message':'Preparing cloud routing','log':''}
                for backend in ['cloud-proxy','local-store']:
                    data=self.http('POST','/backends/apply',json={'id':backend}).json()
                    if data.get('id'): self.poll('/backends/jobs',data['id'],j)
            except Exception as e:self.jobs['cloud-bootstrap']={'id':'cloud-bootstrap','action':'cloud-backend','status':'failed','message':str(e),'log':'','created':time.time()}
            for slug,cfg in list(self.modules.items()):
                if cfg.get('enabled') and cfg.get('autostart'):
                    try:self.http('POST','/backend/load',json={'model':MODULES.get(slug,cfg)['model']})
                    except Exception as e:cfg['error']=str(e)
            self.save_modules()
            if not self.modules.get('embeddings',{}).get('healthy'):
                try:self.start_job('Install vector foundation',lambda j:self.install_module('embeddings',j))
                except HTTPException:pass
            with self.control.database.connect() as c:c.execute('UPDATE beta_vectors SET indexed=0 WHERE vector<>""')
        except Exception as e:self.jobs['bootstrap']={'id':'bootstrap','action':'bootstrap','status':'failed','message':str(e),'log':'','created':time.time()}
    def http(self,method,path,**kwargs):
        with httpx.Client(base_url='http://127.0.0.1:'+str(self.config['port']),headers={'Authorization':'Bearer '+self.config['key']},timeout=600,trust_env=False) as c:
            r=c.request(method,path,**kwargs)
        if r.status_code>=400:raise RuntimeError('LocalAI '+path+' HTTP '+str(r.status_code)+': '+r.text[:1200])
        return r
    def start_job(self,name,fn):
        with self.lock:
            if any(j['status']=='running' for j in self.jobs.values()):raise HTTPException(409,'An installation or maintenance job is already running. See Tasks.')
            ident=uuid.uuid4().hex;j={'id':ident,'action':name,'status':'running','message':'Starting','log':'','created':time.time()};self.jobs[ident]=j
        def run():
            try:fn(j);j.update(status='done',message='Completed')
            except Exception as e:j.update(status='failed',message=str(e),log=j['log']+'\n'+str(e))
            finally:
                (self.root/'job-history.json').write_text(json.dumps(list(self.jobs.values())[-100:]))
        threading.Thread(target=run,daemon=True,name='Tank-'+name).start();return j
    def poll(self,path,ident,j):
        end=time.time()+2700
        while time.time()<end:
            result=self.http('GET',path+'/'+ident).json();j['message']=str(result.get('message') or result.get('phase') or 'Downloading');j['progress']=result.get('progress',0);j['log']=json.dumps(result,indent=2)[-12000:]
            if result.get('processed'):
                msg=str(result.get('message',''))
                if result.get('cancelled') or any(x in msg.lower() for x in ['failed','error:','not found']):raise RuntimeError(msg)
                return
            time.sleep(2)
        raise RuntimeError('Installation deadline exceeded; see LocalAI logs.')
    def install_module(self,slug,j):
        spec=MODULES[slug];cfg=self.modules.setdefault(slug,{'enabled':True,'autostart':False});cfg.update(status='installing',healthy=False,error='');self.save_modules()
        try:
            if slug=='edge':
                j['message']='Installing Microsoft speech adapter'
                self.control.services.stop('local-edge-tts')
                self.control.services.install('local-edge-tts',j);self.control.services.start('local-edge-tts')
                # Starting the process is not proof that its socket is ready.
                base,headers=self.control.local_audio.gateway.backend('edgetts')
                for n in range(90):
                    try:
                        with httpx.Client(timeout=2,trust_env=False) as client:ready=client.get(base+'/models',headers=headers).status_code==200
                        if ready:break
                    except httpx.TransportError:pass
                    j['message']='Waiting for Edge adapter to accept requests';time.sleep(1)
                else:raise RuntimeError('Edge adapter did not become reachable. See runtime logs.')
                cfg.update(status='installed',enabled=True);self.verify(slug);cfg['status']='ready';return
            j['message']='Installing '+spec['backend']+' backend'
            data=self.http('POST','/backends/apply',json={'id':spec['backend']}).json();ident=data.get('id') or data.get('uuid')
            if ident:self.poll('/backends/jobs',ident,j)
            j['message']='Downloading '+spec['model']+' model'
            data=self.http('POST','/models/apply',json={'id':spec['model']}).json();ident=data.get('uuid') or data.get('id')
            if ident:self.poll('/models/jobs',ident,j)
            cfg.update(status='installed',enabled=True);self.verify(slug);cfg['status']='ready'
        except Exception as e:cfg.update(status='failed',healthy=False,error=str(e));raise
        finally:self.save_modules()
    def verify(self,slug):
        s=MODULES[slug];cfg=self.modules.setdefault(slug,{});started=time.perf_counter()
        if slug=='edge':
            import httpx
            base,headers=self.control.local_audio.gateway.backend('edgetts')
            with httpx.Client(timeout=90,trust_env=False) as c:
                r=c.post(base+'/audio/speech',headers=headers,json={'model':'tts-1','input':'Tank adapter health check.','voice':'en-US-AriaNeural','response_format':'wav'})
                r.raise_for_status();assert len(r.content)>100
        elif s['capability']=='embeddings':
            data=self.http('POST','/v1/embeddings',json={'model':s['model'],'input':'Tank module health check'}).json();assert data['data'][0]['embedding']
        elif s['capability']=='audio.speech':
            r=self.http('POST','/v1/audio/speech',json={'model':s['model'],'input':'Tank audio health check.','voice':s.get('voice',''),'response_format':'wav'});assert len(r.content)>100
        elif s['capability']=='chat':
            self.http('POST','/v1/chat/completions',json={'model':s['model'],'messages':[{'role':'user','content':'Reply OK'}],'max_tokens':4},timeout=180)
        else:
            b=io.BytesIO((self.control.base_dir/'tests/fixtures/speech-health.wav').read_bytes())
            self.http('POST','/v1/audio/transcriptions',data={'model':s['model'],'language':'en'},timeout=90,files={'file':('health.wav',b.getvalue(),'audio/wav')})
        cfg.update(status='ready',healthy=True,checked_at=time.time(),latency_ms=round((time.perf_counter()-started)*1000,1),error='');self.save_modules()
    def module_list(self):
        return [{'id':slug,**spec,**self.modules.get(slug,{'status':'not installed','enabled':False,'healthy':False,'autostart':False})} for slug,spec in MODULES.items()]
    def authorize_module(self,uid,slug):
        # Public inference has already passed Tank's account and per-key grants.
        if not uid:raise HTTPException(401,"Sign in or use a Tank key.")
        if not self.modules.get(slug,{}).get("enabled"):
            raise HTTPException(403,"Ask the administrator to install and enable this module.")
    async def audio(self,request,kind,requested,uid,data):
        slug=ALIASES.get(requested) or next((k for k,v in MODULES.items() if v['model']==requested),None)
        if not slug:return None
        if kind=="speech" and MODULES[slug]["capability"]!="audio.speech":raise HTTPException(422,"Select a speech model.")
        if kind!="speech" and MODULES[slug]["capability"]!="audio.transcribe":raise HTTPException(422,"Select a transcription model.")
        self.authorize_module(uid,slug)
        cfg=self.modules.get(slug,{})
        if cfg.get('status') not in {'ready','installed'}:
            raise HTTPException(503,'The '+MODULES[slug]['label']+' module is installing or needs attention. Open Tasks / Local inference; no inference was submitted.')
        if not cfg.get('enabled'):raise HTTPException(503,'This local module is disabled.')
        if slug=='edge':return await self.control.local_audio.gateway.run(request,'edgetts',kind,owner=uid,data=data)
        model=MODULES[slug]['model']
        try:
            if kind=='speech':
                voice=str(data.get('voice') or MODULES[slug].get('voice',''))
                if voice.startswith('kokoro_'):voice=voice[7:]
                if voice=='alloy':voice=MODULES[slug].get('voice',voice)
                body={k:data[k] for k in ['input','response_format','speed','language'] if k in data};body.update(model=model,voice=voice)
                r=await asyncio.to_thread(self.http,'POST','/v1/audio/speech',json=body)
                cfg.update(healthy=True,error='');self.save_modules()
                return Response(r.content,media_type=r.headers.get('content-type','audio/wav'))
            upload=data.get('file')
            if upload is None:raise HTTPException(422,'Attach an audio file.')
            content=await upload.read();
            import tempfile
            with tempfile.TemporaryDirectory(dir=self.root) as folder:
                source=Path(folder)/'input';target=Path(folder)/'input.wav';source.write_bytes(content);await asyncio.to_thread(self.control.local_audio.normalize,source,target);content=target.read_bytes()
            form={k:str(data[k]) for k in ['language','prompt','response_format','temperature'] if k in data};form['model']=model
            r=await asyncio.to_thread(self.http,'POST','/v1/audio/translations' if kind=='translate' else '/v1/audio/transcriptions',data=form,files={'file':(upload.filename or 'audio.wav',content,upload.content_type or 'audio/wav')})
            cfg.update(healthy=True,error='');self.save_modules()
            return Response(r.content,media_type=r.headers.get('content-type','application/json'))
        except HTTPException:raise
        except Exception as e:
            cfg.update(healthy=False,error=str(e));self.save_modules();raise HTTPException(502,str(e))
    def embed(self,payload):
        cfg=self.modules.get('embeddings',{})
        if not cfg.get('enabled') or not cfg.get('healthy'):
            raise RuntimeError('Embedding foundation is installing or needs attention; check Local modules / Tasks.')
        body=dict(payload);body['model']=MODULES['embeddings']['model']
        return self.http('POST','/v1/embeddings',json=body).json()
    def cloud_context(self,context):
        p=context.profile
        if p.get('driver') not in {'openai_compatible','venice'} or p.get('capability') not in {'chat','responses','completions','embeddings'}:return
        if p.get('capability')=='embeddings':return
        account=p.get('account_config') or {};base=str(account.get('base_url') or p.get('base_url') or '').rstrip('/')
        if not base.startswith(('http://','https://')):return
        if base=='http://127.0.0.1:'+str(self.config['port'])+'/v1':return
        upstream_path=str(p.get('endpoint_path') or '/chat/completions');upstream_path='/'+upstream_path.lstrip('/')
        alias='tank-'+str(context.user['id'])+'-'+hashlib.sha256((str(p.get('id'))+str(p.get('provider_model'))).encode()).hexdigest()[:16]
        config={'name':alias,'backend':'cloud-proxy','proxy':{'provider':'openai','mode':'passthrough','upstream_url':base+upstream_path,'upstream_model':p['provider_model'],'api_key_file':str(self.root/'secrets'/(alias+'.key'))},'pii':{'enabled':False}}
        with self._cloud_lock:
            secret_dir=self.root/'secrets';secret_dir.mkdir(exist_ok=True,mode=0o700);secret=secret_dir/(alias+'.key');secret.write_text(str(p.get('provider_secret') or ''));secret.chmod(0o600)
            path=self.root/'models'/(alias+'.yaml');text=json.dumps(config)
            if not path.exists() or path.read_text()!=text:path.write_text(text);path.chmod(0o600)
        # Wait for LocalAI's file watcher to register a newly generated cloud alias.
        for _ in range(30):
            if any(m.get('id')==alias for m in self.http('GET','/v1/models').json().get('data',[])):break
            time.sleep(.2)
        p.update(driver='openai_compatible',base_url='http://127.0.0.1:'+str(self.config['port'])+'/v1',account_config={'base_url':'http://127.0.0.1:'+str(self.config['port'])+'/v1'},provider_model=alias,provider_secret=self.config['key'],endpoint_path='/chat/completions',capability='chat')
    def vector_loop(self):
        time.sleep(10)
        while True:
            try:
                cfg=self.modules.get('embeddings',{})
                if cfg.get('enabled') and cfg.get('healthy'):
                    with self.control.database.connect() as c:rows=c.execute('SELECT * FROM beta_vectors WHERE indexed=0 ORDER BY id LIMIT 8').fetchall()
                    for row in rows:
                        vector=json.loads(row['vector']) if row['vector'] else self.http('POST','/v1/embeddings',json={'model':MODULES['embeddings']['model'],'input':row['text'][:4000]}).json()['data'][0]['embedding']
                        # SQL is the durable record; LocalAI's vector service is rebuilt as needed.
                        self.http('POST','/stores/set',json={'store':'tank-user-'+str(row['user_id']),'keys':[vector],'values':[json.dumps({'id':row['id'],'text':row['text'][:4000]})]})
                        with self.control.database.connect() as c:c.execute('UPDATE beta_vectors SET vector=?,indexed=1,error="" WHERE id=?',(json.dumps(vector),row['id']))
            except Exception as e:
                if 'rows' in locals() and rows:
                    with self.control.database.connect() as c:c.execute('UPDATE beta_vectors SET error=? WHERE id=?',(str(e)[:500],rows[0]['id']))
            time.sleep(5)
    def search_vectors(self,user_id,q):
        vector=self.http('POST','/v1/embeddings',json={'model':MODULES['embeddings']['model'],'input':q}).json()['data'][0]['embedding']
        return self.http('POST','/stores/find',json={'store':'tank-user-'+str(user_id),'key':vector,'topk':5}).json()
    async def voices(self,uid,model=''):
        allowed=set(MODULES)
        if uid is not None and self.control.database.get_user(uid)['role']!='admin':
            with self.control.database.connect() as c:allowed={r[0] for r in c.execute('SELECT slug FROM beta_module_grants WHERE user_id=?',(uid,))}
        if model:
            slug=ALIASES.get(model) or next((k for k,v in MODULES.items() if v['model']==model),None)
            if uid is not None:
                with self.control.database.connect() as c:grant=c.execute('SELECT slug FROM beta_module_grants WHERE user_id=? AND alias=?',(uid,model)).fetchone()
                if grant:slug=grant[0]
            allowed.intersection_update({slug})
        data=[]
        for slug in allowed:
            cfg=self.modules.get(slug,{});spec=MODULES[slug]
            if not cfg.get('enabled') or not cfg.get('healthy') or spec['capability']!='audio.speech':continue
            if slug=='edge':
                try:data+=await self.control.local_audio.gateway.voices('edgetts')
                except HTTPException:pass
            else:
                names=['alba','marius','javert','jean','fantine','cosette','eponine','azelma'] if slug=='pocket' else [spec.get('voice','default')]
                data.extend({'id':name,'name':name,'engine':spec['model'],'model':spec['model']} for name in names)
        return {'object':'list','data':data,'voices':list(dict.fromkeys(v['id'] for v in data))}
    def routes(self,app):
        super().routes(app)
        @app.get('/api/beta/localai/updates')
        async def update_settings(request:Request):
            self.control.session_user(request,roles=('admin',))
            return json.loads(self.update_settings.read_text()) if self.update_settings.exists() else {'automatic':False}
        @app.post('/api/beta/localai/updates')
        async def set_updates(request:Request):
            self.control.session_user(request,roles=('admin',),csrf=True);body=await request.json();settings={'automatic':bool(body.get('automatic'))};self.update_settings.write_text(json.dumps(settings));return settings
        @app.post('/api/beta/localai/check-update')
        async def check_update(request:Request):
            self.control.session_user(request,roles=('admin',),csrf=True)
            return await asyncio.to_thread(self.release_info)
        @app.get('/api/beta/localai/processes')
        async def processes(request:Request):
            self.control.session_user(request,roles=('admin',))
            import psutil
            unit=await asyncio.to_thread(self.command,['systemctl','show','--property=MainPID','--value',self.UNIT]);pid=int(unit.strip() or 0);items=[]
            if pid:
                try:
                    parent=psutil.Process(pid)
                    for proc in [parent,*parent.children(recursive=True)]:
                        try:items.append({'pid':proc.pid,'name':proc.name(),'memory_mb':round(proc.memory_info().rss/1048576,1),'status':proc.status()})
                        except psutil.Error:pass
                except psutil.Error:pass
            return {'items':items,'modules':self.module_list()}
        @app.get('/api/beta/modules')
        async def modules(request:Request):
            u=self.control.session_user(request);rows=self.module_list()
            if u['role']!='admin':
                with self.control.database.connect() as c:allowed={r[0] for r in c.execute('SELECT slug FROM beta_module_grants WHERE user_id=?',(u['id'],))}
                rows=[r for r in rows if r['id'] in allowed]
            return {'items':rows}
        @app.post('/api/beta/modules/{slug}/{action}')
        async def operation(slug:str,action:str,request:Request):
            user=self.control.session_user(request,roles=('admin',),csrf=True)
            if slug not in MODULES:raise HTTPException(404,'Unknown module')
            body=await request.json();cfg=self.modules.setdefault(slug,{'enabled':False,'autostart':False,'status':'not installed'})
            if action in {'enable','disable','autostart'}:
                if action=='autostart':cfg['autostart']=bool(body.get('enabled'))
                else:cfg['enabled']=action=='enable'
                self.save_modules();return cfg
            def job(j):
                if action=='install':self.install_module(slug,j)
                elif action=='verify':self.verify(slug)
                elif action=='stop':
                    if slug=='edge':self.control.services.stop('local-edge-tts')
                    else:self.http('POST','/backend/shutdown',json={'model':MODULES[slug]['model']})
                elif action=='start':
                    if slug=='edge':self.control.services.start('local-edge-tts')
                    else:self.http('POST','/backend/load',json={'model':MODULES[slug]['model']})
                elif action=='uninstall':
                    if slug=='edge':self.control.services.uninstall('local-edge-tts')
                    else:self.http('POST','/models/delete/'+MODULES[slug]['model'])
                    self.modules.pop(slug,None);self.save_modules()
                else:raise ValueError('Unknown module action')
            return self.start_job(action+' '+MODULES[slug]['label'],job)
        @app.post('/api/beta/localai/gallery/install')
        async def install_gallery(request:Request):
            self.control.session_user(request,roles=('admin',),csrf=True);body=await request.json()
            if not self._catalog:self._catalog=(await asyncio.to_thread(self.http,'GET','/models/available')).json()
            selected=next((m for m in self._catalog if m['name']==body.get('model')),None)
            if not selected or not selected.get('backend'):raise HTTPException(422,'Select a model from the active gallery.')
            slug='gallery-'+hashlib.sha256(selected['name'].encode()).hexdigest()[:12]
            capability=str(body.get('capability') or 'chat')
            if capability not in {'chat','embeddings','audio.speech','audio.transcribe'}:raise HTTPException(422,'Select a supported capability.')
            spec={'label':selected['name'],'model':selected['name'],'backend':selected['backend'],'capability':capability}
            MODULES[slug]=spec;self.modules[slug]={'spec':spec,'enabled':False,'healthy':False,'status':'not installed','autostart':False};self.save_modules()
            return self.start_job('Install '+selected['name'],lambda j:self.install_module(slug,j))
        @app.get('/api/beta/localai/gallery')
        async def gallery(request:Request,q:str=''):
            self.control.session_user(request)
            if not self._catalog:self._catalog=(await asyncio.to_thread(self.http,'GET','/models/available')).json()
            items=[{'id':m['name'],'backend':m.get('backend'),'size':m.get('size'),'tags':m.get('tags',[])} for m in self._catalog if q.lower() in m['name'].lower()]
            return {'items':items[:100],'total':len(items)}
