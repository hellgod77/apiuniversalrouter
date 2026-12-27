"""Out-of-process health-checked source restart with automatic restoration."""
import json,os,subprocess,sys,time,sqlite3,urllib.request
from pathlib import Path

def schedule_restart(root,db,folder,ident,unit,port,manifest):
    payload={'root':str(root),'db':str(db),'folder':str(folder),'id':ident,'unit':unit,'port':port,'manifest':manifest}
    config=folder/'restart.json';config.write_text(json.dumps(payload));config.chmod(0o600)
    helper=folder/'restart-helper.py';helper.chmod(0o700)
    result=subprocess.run(['systemd-run','--unit=tank-source-repair-'+ident[:12],'--collect','--property=TimeoutStartSec=180',sys.executable,str(helper),str(config)],capture_output=True,text=True,timeout=15)
    if result.returncode:raise RuntimeError('Could not schedule isolated restart: '+result.stderr[-1000:])

def run(config):
    p=json.loads(Path(config).read_text());folder=Path(p['folder']);root=Path(p['root']);time.sleep(2)
    def update(status,detail):
        with sqlite3.connect(p['db']) as c:c.execute('UPDATE maintenance_patches SET status=?,detail=? WHERE id=?',(status,detail,p['id']))
    def restart():return subprocess.run(['systemctl','restart',p['unit']],capture_output=True,text=True,timeout=60)
    def healthy():
        for _ in range(50):
            try:
                base = 'http://127.0.0.1:' + str(p['port'])
                for route in ('/health', '/api/v15/status', '/v1/models'):
                    with urllib.request.urlopen(base+route,timeout=2) as response:
                        if response.status != 200:
                            raise RuntimeError('Health check failed for ' + route)
                        value = json.load(response)
                        if route == '/v1/models' and not isinstance(value.get('data'), list):
                            raise RuntimeError('Model discovery returned an invalid response')
                return True
            except Exception:pass
            time.sleep(1)
        return False
    try:
        result=restart()
        if result.returncode==0 and healthy():update('healthy','Source update applied; service health verified. Previous files retained for rollback.');return
        raise RuntimeError('Updated service did not pass startup health.')
    except Exception as error:
        for item in p['manifest']['changes']:
            target=(root/item['path']).resolve()
            if root not in target.parents:continue
            temp=target.with_suffix(target.suffix+'.rollback');temp.write_bytes((folder/(str(item['index'])+'.before')).read_bytes());os.chmod(temp,target.stat().st_mode);temp.replace(target)
        try:restart();ok=healthy()
        except Exception:ok=False
        update('rolled_back' if ok else 'rollback_needs_attention',str(error)+' Previous source restored; health='+str(ok))

if __name__=='__main__':run(sys.argv[1])
