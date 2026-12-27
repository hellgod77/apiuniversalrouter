"""Signed offline updates. Run the worker in its own transient systemd unit."""
import base64, hashlib, io, json, os, re, shutil, sqlite3, subprocess, sys, tempfile, time, zipfile
from pathlib import Path
from contextlib import closing
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.exceptions import InvalidSignature
import update

LIMIT=64*1024*1024
META="RELEASE-MANIFEST.json"
SIG="RELEASE-SIGNATURE.txt"
ROOT=Path(__file__).resolve().parent
def inspect_zip(data,public=None):
    if len(data)>LIMIT: raise ValueError("ZIP exceeds 64 MB")
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names=z.namelist()
        if len(set(names))!=len(names) or len(names)>4000 or sum(i.file_size for i in z.infolist())>4*LIMIT:
            raise ValueError("Invalid archive size or duplicate entry")
        if META not in names or SIG not in names: raise ValueError("Choose the signed application ZIP inside the hosting package.")
        raw=z.read(META)
        key=serialization.load_pem_public_key(public or (ROOT/"UPDATE-PUBLIC.pem").read_bytes())
        try:key.verify(base64.b64decode(z.read(SIG).strip(),validate=True),raw,padding.PKCS1v15(),hashes.SHA256())
        except InvalidSignature as e:raise ValueError("Release signature failed") from e
        manifest=json.loads(raw)
        version=manifest["release"]
        if not re.fullmatch(r"15\.6\.3-r5\.20\.[0-9]+",version):raise ValueError("Wrong release channel")
        files=manifest["sha256"]
        if set(names)!=set(files)|{META,SIG} or not {"image.py","web/index.html","RELEASE.json","requirements.txt"}<=files.keys():
            raise ValueError("Unexpected or missing files")
        for n,h in files.items():
            if not re.fullmatch(r"[A-Za-z0-9._/ -]+",n) or set(n.split("/"))&{"",".",".."} or update.digest(z.read(n))!=h:
                raise ValueError("Invalid release member or hash")
        if json.loads(z.read("RELEASE.json"))["release"]!=version:raise ValueError("Inconsistent version")
    return manifest

def current(old):
    return json.loads((old/"RELEASE.json").read_text())["release"]

def stage(data,old,destination):
    manifest=inspect_zip(data)
    version=manifest["release"]
    if not current(old).startswith("15.") or tuple(map(int,re.findall(r"\d+",version)))<=tuple(map(int,re.findall(r"\d+",current(old)))):
        raise ValueError("Choose a newer channel 15 build.")
    previous=json.loads((old/META).read_text())["sha256"]
    for n,h in previous.items():
        if not (old/n).is_file() or update.digest((old/n).read_bytes())!=h:
            raise ValueError("Local change detected in "+n+". Reconcile it before upgrading.")
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for n in z.namelist():
            target=destination/n
            target.parent.mkdir(exist_ok=True,parents=True)
            if n in previous and previous[n]==manifest["sha256"].get(n):
                shutil.copyfile(old/n,target)
            else:target.write_bytes(z.read(n))
            if n not in (META,SIG) and update.digest(target.read_bytes())!=manifest["sha256"][n]:
                raise ValueError("Staged file failed verification")
            if n.endswith(".py"):compile(target.read_bytes(),n,"exec")
    subprocess.run(["bash","-n",str(destination/"install.sh")],check=True)
    return version

def notify(folder,message):
    status=folder/"status.json"
    temp=status.with_suffix(".tmp")
    temp.write_text(json.dumps({"time":time.time(),"message":message}))
    temp.replace(status)

def worker(job):
    os.umask(0o077)
    folder=job.parent
    try:
        config=json.loads((job/"job.json").read_text())
        old=Path(config["old"])
        notify(folder,"Verifying update and checking local changes")
        with tempfile.TemporaryDirectory(dir=old.parent) as tmp:
            tree=Path(tmp)/"release"
            version=stage((job/"release.zip").read_bytes(),old,tree)
            target=old.parent/("4my-model-router-"+version)
            if target.exists():raise ValueError("Target already exists. Inspect the previous attempt first.")
            tree.rename(target)
        notify(folder,"Starting "+version+" and checking service health")
        update.activate(config["unit"],old,target,version,config["port"],config)
        notify(folder,"Verified and activated "+version)
    except Exception as exc:
        notify(folder,"Upgrade failed. Check the old service and rollback log. "+str(exc)[:400])
        raise
    finally:(folder/"pending").unlink(missing_ok=True)

def queue(data,config,local=False):
    if not shutil.which("systemd-run") or not config.get("unit"):
        raise ValueError("Activation requires a managed Linux systemd installation.")
    folder=Path(config["db"]).parent/"updates"
    folder.mkdir(exist_ok=True,mode=0o700)
    lock=folder/"pending"
    lock.touch(exist_ok=False)
    try:
        job=Path(tempfile.mkdtemp(dir=folder))
        (job/"release.zip").write_bytes(data)
        (job/"job.json").write_text(json.dumps(config))
        notify(folder,"Update queued")
        if local:return worker(job)
        subprocess.run(["systemd-run","--collect","--on-active=3s",sys.executable,str(ROOT/"bundle_update.py"),str(job)],check=True)
    except Exception:
        lock.unlink(missing_ok=True)
        raise

def upgrade_unit(archive,unit):
    import shlex
    if not re.fullmatch("[A-Za-z0-9._-]+[.]service",unit):raise ValueError("Use a systemd service name")
    def prop(name):
        return subprocess.check_output(["systemctl","show",unit,"-p",name,"--value"],text=True).strip()
    env=dict(pair.split("=",1) for pair in shlex.split(prop("Environment")) if "=" in pair)
    db=Path(env["TANK_CONTROL_DB"])
    old=Path(prop("WorkingDirectory"))
    if not db.is_absolute() or not db.is_file() or not old.is_absolute():raise ValueError("Check service database and installation paths.")
    config=dict(db=str(db),old=str(old),unit=unit,port=int(env.get("PORT","8766")),base=env.get("TANK_PUBLIC_BASE_PATH",""))
    data=Path(archive).read_bytes()
    inspect_zip(data)
    queue(data,config,local=True)
    print("Check",db.parent/"updates"/"status.json")

if __name__=="__main__":
    if len(sys.argv)==4 and sys.argv[1]=="--upgrade":upgrade_unit(sys.argv[2],sys.argv[3])
    else:worker(Path(sys.argv[1]))
