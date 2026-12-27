"""Read a signed release index and stage a versioned installation using only changed objects."""
import argparse, base64, concurrent.futures, gzip, hashlib, json, os, re, shutil, subprocess, sys, tempfile, time, urllib.request, zipfile
from pathlib import Path

HERE=Path(__file__).resolve().parent
DEFAULT="https://rtr.4my.pro"
def digest(data):return hashlib.sha256(data).hexdigest()
def read(url,limit):
    if not url.startswith("https://"):raise ValueError("HTTPS required")
    req=urllib.request.Request(url,headers={"User-Agent":"4My-Model-Router-Updater/1.0","Cache-Control":"no-cache"})
    for attempt in range(3):
        try:
            stream=urllib.request.urlopen(req,timeout=40)
            break
        except OSError as exc:
            if attempt==2 or getattr(exc,"code",None) in (400,401,403,404):raise
            time.sleep(1+attempt)
    with stream as res:
        if not res.url.startswith("https://"):raise ValueError("HTTPS required")
        data=res.read(limit+1)
        if len(data)>limit:raise ValueError("Response too large")
        return data

def index(base,channel):
    data=read(base+"/index.json",2_000_000)
    envelope=json.loads(data)
    payload=base64.b64decode(envelope["payload"],validate=True)
    with tempfile.TemporaryDirectory() as tmp:
        sig=Path(tmp)/"sig"
        sig.write_bytes(base64.b64decode(envelope["signature"],validate=True))
        subprocess.run(["openssl","dgst","-sha256","-verify",str(HERE/"UPDATE-PUBLIC.pem"),"-signature",str(sig)],input=payload,stdout=subprocess.DEVNULL,check=True)
    meta=json.loads(payload)
    if meta["channel"]!=channel or not re.fullmatch(r"[0-9]+(?:[.a-z0-9-]+)",meta["release"]) or channel!="v"+meta["release"].split(".")[0]:
        raise ValueError("Release channel mismatch")
    return meta

def build(base,meta,folder,old):
    def copy(entry):
        name,h=entry
        dest=folder/name
        if folder not in dest.resolve().parents or not re.fullmatch("[a-f0-9]{64}",h):raise ValueError("Invalid manifest")
        dest.parent.mkdir(parents=True,exist_ok=True)
        src=old/name if old else None
        if src and src.is_file() and not src.is_symlink() and digest(src.read_bytes())==h:
            shutil.copyfile(src,dest)
        else:
            data=gzip.decompress(base64.b64decode(read(base+"/objects/"+h+".txt",64_000_000)))
            dest.write_bytes(data)
        if digest(dest.read_bytes())!=h:raise ValueError("Checksum failed for "+name)
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
        list(pool.map(copy,meta["files"].items()))
    subprocess.run([sys.executable,"-m","compileall","-q",str(folder)],check=True)
    subprocess.run(["bash","-n",str(folder/"install.sh")],check=True)

def standard_path(path):
    return bool(re.fullmatch(r"/opt/[A-Za-z0-9_.-]+",str(path)))

def activate(unit,old,new,release,port,config=None):
    if not re.fullmatch("[A-Za-z0-9._-]+[.]service",unit):raise ValueError("Invalid service name")
    def working():return subprocess.check_output(["systemctl","show",unit,"-p","WorkingDirectory","--value"],text=True).strip()
    if working()!=str(old):raise ValueError("Service working directory mismatch")
    path=Path("/etc/systemd/system")/(unit+".d")
    path.mkdir(exist_ok=True)
    conf=path/("z"*30+"-mdlrtr.conf")
    prior=conf.read_bytes() if conf.exists() else None
    venv=old/".venv"
    if not (venv/"bin/python").exists():
        venv=Path(sys.executable).parent.parent
        if venv.name!=".venv":raise ValueError("Run with the active service virtual environment")
    if (old/"requirements.txt").read_bytes()!=(new/"requirements.txt").read_bytes():
        raise ValueError("Dependencies changed. Use a fresh installation.")
    (new/".venv").symlink_to(venv.resolve(),target_is_directory=True)
    if (old/".sdk").is_dir():
        if sys.platform.startswith("linux") and shutil.which("cp"):
            subprocess.run(["cp","-a","--reflink=auto","--",str(old/".sdk"),str(new/".sdk")],check=True)
        else:shutil.copytree(old/".sdk",new/".sdk",symlinks=True)
    def restart():
        subprocess.run(["systemctl","daemon-reload"],check=True)
        subprocess.run(["systemctl","restart",unit],check=True)
    import sqlite3
    from contextlib import closing
    config=config or {}
    db=Path(config["db"]) if config.get("db") else None
    backup=None
    if db is None or not db.is_file() or old in db.parents:
        raise ValueError("Use a persistent database outside the application folder for managed updates.")
    def snapshot(src,dst):
        with closing(sqlite3.connect(src)) as source, closing(sqlite3.connect(dst)) as dest:
            source.backup(dest)
            if dest.execute("PRAGMA quick_check").fetchone()[0]!="ok":raise ValueError("Database integrity check failed")
    def backup_control(src,dst):
        # The service has stopped. Seal the WAL before attempting a copy-on-write
        # snapshot. Fall back to SQLite backup on other filesystems.
        if sys.platform.startswith("linux") and shutil.which("cp"):
            with closing(sqlite3.connect(src,timeout=5)) as conn:
                if conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0]==0:
                    conn.execute("BEGIN IMMEDIATE")
                    if not Path(str(src)+"-wal").exists() or not Path(str(src)+"-wal").stat().st_size:
                        copy=subprocess.run(["cp","--reflink=always","--",str(src),str(dst)],capture_output=True)
                        if copy.returncode==0:
                            with closing(sqlite3.connect(dst)) as saved_db:
                                if saved_db.execute("SELECT count(*) FROM sqlite_master").fetchone()!=conn.execute("SELECT count(*) FROM sqlite_master").fetchone():
                                    raise ValueError("Snapshot verification failed")
                            return
        snapshot(src,dst)
    if not standard_path(new):raise ValueError("Use the standard installation path")
    key=old/"tank.v15.encryption.key"
    if key.is_file():
        shutil.copyfile(key,new/key.name)
        (new/key.name).chmod(0o600)
    subprocess.run(["systemctl","stop",unit],check=True)
    try:
        saved=db.parent/"updates"/(release+"-before.sqlite3")
        saved.parent.mkdir(exist_ok=True,mode=0o700)
        if saved.exists():raise ValueError("Backup exists. Review the previous upgrade first.")
        backup_control(db,saved)
        backup=saved
        conf.write_text(f"[Service]\nEnvironment=TANK_SERVICE_UNIT={unit}\nWorkingDirectory={new}\nExecStart=\nExecStart={new}/.venv/bin/python {new}/image.py\n")
        restart()
        for _ in range(45):
            try:
                with urllib.request.urlopen("http://127.0.0.1:"+str(port)+config.get("base","").rstrip("/")+"/api/v15/status",timeout=3) as response:
                    if json.load(response)["versions"]["core"]==release and working()==str(new):return
            except Exception:pass
            time.sleep(2)
        raise RuntimeError("Health check failed")
    except BaseException:
        subprocess.run(["systemctl","stop",unit],check=True)
        if prior is not None:conf.write_bytes(prior)
        else:conf.unlink(missing_ok=True)
        try:
            if backup:snapshot(backup,db)
        finally:restart()
        raise

def main():
    p=argparse.ArgumentParser()
    group=p.add_mutually_exclusive_group()
    for option in ("install","stage","apply","check"):group.add_argument("--"+option,action="store_true")
    p.add_argument("--channel",choices=["v15","v17"])
    p.add_argument("--origin")
    p.add_argument("--service")
    p.add_argument("--port",type=int)
    args=p.parse_args()
    old=None if args.install else HERE
    current=json.loads((HERE/"RELEASE.json").read_text())["release"] if old else ""
    channel=args.channel or ("v17" if current.startswith("17.") else "v15")
    if current and not current.startswith(channel[1:]+"."):raise ValueError("Never upgrade across channels")
    cfg=Path("/etc/4my-router")/(channel+".json")
    saved=json.loads(cfg.read_text()) if cfg.exists() and old else {}
    base=(args.origin or DEFAULT).rstrip("/")
    meta=index(base,channel)
    release=meta["release"]
    port=args.port or saved.get("port") or (8767 if channel=="v17" else 8766)
    service=args.service or os.getenv("TANK_SERVICE_UNIT","").removesuffix(".service") or saved.get("service") or ("4my-model-router-"+current if current else "4my-model-router-"+channel)
    if not re.fullmatch("[A-Za-z0-9._-]+",service) or not 1<=int(port)<=65535:raise ValueError("Invalid service or port")
    if not args.install:
        changed=[n for n,h in meta["files"].items() if not (old/n).is_file() or digest((old/n).read_bytes())!=h]
        print("Installed",current,"offered",release,"files to fetch",len(changed))
        for name in changed:print(name)
        if not (args.apply or args.stage):return
        if tuple(map(int,re.findall("[0-9]+",release)))<=tuple(map(int,re.findall("[0-9]+",current))):
            if current==release and not changed:return
            raise ValueError("This is not a newer revision")
        for n,h in json.loads((old/"RELEASE-MANIFEST.json").read_text())["sha256"].items():
            if not (old/n).is_file() or digest((old/n).read_bytes())!=h:raise ValueError("Local edits found. Reconcile "+n+" first.")
    target=Path("/opt")/("4my-model-router-"+release)
    if target.exists():raise FileExistsError(target)
    os.umask(0o077)
    with tempfile.TemporaryDirectory(dir="/opt") as tmp:
        tree=Path(tmp)/"source"
        tree.mkdir()
        build(base,meta,tree,old)
        if args.install:
            archive=Path(tmp)/"release.zip"
            with zipfile.ZipFile(archive,"w",zipfile.ZIP_DEFLATED) as z:
                for name in meta["files"]:z.write(tree/name,name)
            subprocess.run(["bash",str(tree/"install.sh"),"--archive",str(archive),"--port",str(port),"--service",service,"--install-dir",str(target)],check=True)
        elif args.stage:
            archive=Path.cwd()/(release+"-verified.zip")
            with zipfile.ZipFile(archive,"x",zipfile.ZIP_DEFLATED) as z:
                for name in meta["files"]:z.write(tree/name,name)
            print(archive)
            return
        else:
            tree.rename(target)
            activate(service+".service",old,target,release,port,{"db":os.environ.get("TANK_CONTROL_DB","/var/lib/"+service+"/tank.v15.control.sqlite3"),"base":os.getenv("TANK_PUBLIC_BASE_PATH","")})
    cfg.parent.mkdir(exist_ok=True)
    cfg.write_text(json.dumps(dict(origin=base,service=service,port=port)))
    print("Active release",release)
if __name__=="__main__":main()
