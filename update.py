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

def main():
    p=argparse.ArgumentParser()
    group=p.add_mutually_exclusive_group()
    for option in ("install","stage","apply","check"):group.add_argument("--"+option,action="store_true")
    p.add_argument("--channel",choices=["v16"])
    p.add_argument("--origin")
    p.add_argument("--service")
    p.add_argument("--port",type=int)
    args=p.parse_args()
    old=None if args.install else HERE
    current=json.loads((HERE/"RELEASE.json").read_text())["release"] if old else ""
    channel="v16"
    if args.apply:raise ValueError("This manual-start preview supports check and stage only.")
    if current and not current.startswith(channel[1:]+"."):raise ValueError("Never upgrade across channels")
    cfg=Path("/etc/4my-router")/(channel+".json")
    saved=json.loads(cfg.read_text()) if cfg.exists() and old else {}
    base=(args.origin or saved.get("origin") or DEFAULT).rstrip("/")
    meta=index(base,channel)
    release=meta["release"]
    port=args.port or saved.get("port") or 8768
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
    if target.exists() and not args.stage:raise FileExistsError(target)
    os.umask(0o077)
    with tempfile.TemporaryDirectory(dir="/opt" if args.install else None) as tmp:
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
    if not cfg.parent.exists():
        cfg.parent.mkdir()
        cfg.parent.chmod(0o755)
    cfg.write_text(json.dumps(dict(origin=base,service=service,port=port)))
    cfg.chmod(0o644)
    print("Installed and stopped",release)
if __name__=="__main__":main()
