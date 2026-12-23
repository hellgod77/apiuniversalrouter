"""Read a signed release index and stage a versioned installation using only changed objects."""
import argparse, base64, concurrent.futures, gzip, hashlib, json, os, re, shutil, subprocess, sys, tempfile, time, urllib.request, zipfile
from pathlib import Path

HERE=Path(__file__).resolve().parent
DEFAULT="https://dav.tech-star.io/AI/mdlrtr"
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
    data=read(base+"/"+channel+"/current.txt",2_000_000)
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

def activate(unit,old,new,release,port):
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
        shutil.copytree(old/".sdk",new/".sdk",symlinks=True)
    def restart():
        subprocess.run(["systemctl","daemon-reload"],check=True)
        subprocess.run(["systemctl","restart",unit],check=True)
    try:
        conf.write_text(f"[Service]\nWorkingDirectory={new}\nExecStart=\nExecStart={new}/.venv/bin/python {new}/image.py\n")
        restart()
        for _ in range(45):
            try:
                with urllib.request.urlopen("http://127.0.0.1:"+str(port)+"/api/v15/status",timeout=3) as response:
                    if json.load(response)["versions"]["core"]==release and working()==str(new):return
            except Exception:pass
            time.sleep(2)
        raise RuntimeError("Health check failed")
    except BaseException:
        if prior is not None:conf.write_bytes(prior)
        else:conf.unlink(missing_ok=True)
        restart()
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
    base=(args.origin or saved.get("origin") or DEFAULT).rstrip("/")
    meta=index(base,channel)
    release=meta["release"]
    port=args.port or saved.get("port") or (8767 if channel=="v17" else 8766)
    service=args.service or saved.get("service") or ("4my-model-router-"+channel)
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
            activate(service+".service",old,target,release,port)
    cfg.parent.mkdir(exist_ok=True)
    cfg.write_text(json.dumps(dict(origin=base,service=service,port=port)))
    print("Active release",release)
if __name__=="__main__":main()
