"""Repackage the exact source payload, not the extra Docker distribution files."""
import hashlib,json,sys,zipfile
from pathlib import Path
root=Path(__file__).resolve().parents[1]
manifest=root/"RELEASE-MANIFEST.json"
m=json.loads(manifest.read_text())
assert m["release"]=="16.0.0-beta.1"
for name,sha in m["sha256"].items():
    p=root/name
    assert p.resolve().is_relative_to(root) and not p.is_symlink(),name
    assert hashlib.sha256(p.read_bytes()).hexdigest()==sha,name
    if name.endswith(".py"):compile(p.read_bytes(),name,"exec")
out=Path(sys.argv[1] if len(sys.argv)>1 else "dist")
out.mkdir(parents=True,exist_ok=True)
with zipfile.ZipFile(out/"4my-model-router-16.0.0-beta.1.zip","w",zipfile.ZIP_DEFLATED) as z:
    for name in sorted(set(m["sha256"])|{manifest.name}):
        z.write(root/name,name)
print(f"Verified and packaged {len(m['sha256'])} original files plus manifest")
