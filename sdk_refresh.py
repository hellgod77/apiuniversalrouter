"""Release-local SDK updates. Only import a candidate after its smoke check succeeds."""
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT=Path(__file__).resolve().parent/'.sdk'
SDK=['openai','replicate','wavespeed','huggingface_hub']
def compatible_sdks():
    from importlib.metadata import distributions
    from packaging.requirements import Requirement
    from packaging.utils import canonicalize_name
    constraints={canonicalize_name(name):set() for name in SDK}
    for package in distributions():
        for raw in package.requires or ():
            dependency=Requirement(raw)
            name=canonicalize_name(dependency.name)
            if name in constraints and dependency.specifier and (not dependency.marker or dependency.marker.evaluate({"extra":""})):
                constraints[name].add(str(dependency.specifier))
    return [name+",".join(sorted(specs)) for name,specs in constraints.items()]

def activate():
    active=ROOT/'current'
    if active.is_dir():
        sys.path.insert(0,str(active.resolve()))

def refresh():
    if os.name != "posix":return
    import fcntl
    ROOT.mkdir(mode=0o700,exist_ok=True)
    with (ROOT/'lock').open('w') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:return
        stamp=ROOT/'checked'
        if stamp.exists() and time.time()-stamp.stat().st_mtime<86400:return
        stamp.touch()
        candidate=Path(tempfile.mkdtemp(dir=ROOT,prefix='packages-'))
        try:
            subprocess.run([sys.executable,'-m','pip','install','--disable-pip-version-check','--upgrade','--no-deps','--target',str(candidate),*compatible_sdks()],check=True,timeout=180)
            env={**os.environ,'PYTHONPATH':str(candidate)}
            subprocess.run([sys.executable,'-m','pip','check'],env=env,check=True,timeout=60)
            subprocess.run([sys.executable,'-c','from openai import OpenAI; from huggingface_hub import HfApi,InferenceClient; from replicate import Client; import wavespeed; assert callable(HfApi.list_models)'],env=env,check=True,timeout=60)
            pending=ROOT/'next'
            pending.unlink(missing_ok=True)
            pending.symlink_to(candidate.name)
            pending.replace(ROOT/'current')
            print('Validated provider SDKs staged for next router start.',flush=True)
        except Exception:
            shutil.rmtree(candidate,ignore_errors=True)
            logging.exception('SDK update rejected; keeping the previous SDKs')
if __name__=='__main__':refresh()
