"""Repackage the unchanged signed base source into a flat application ZIP."""
import base64, hashlib, json, os, pathlib, subprocess, sys, tempfile, zipfile
root = pathlib.Path(__file__).resolve().parents[1]
manifest = (root / "RELEASE-MANIFEST.json").read_bytes()
metadata = json.loads(manifest)
release = json.loads((root / "RELEASE.json").read_bytes())
assert metadata["release"] == release["release"] == "15.6.3-r5.20.25"
assert release["revision"] == "edit1"
with tempfile.TemporaryDirectory() as tmp:
    sig = pathlib.Path(tmp) / "manifest.sig"
    sig.write_bytes(base64.b64decode((root / "RELEASE-SIGNATURE.txt").read_bytes().strip(), validate=True))
    subprocess.run(["openssl", "dgst", "-sha256", "-verify", str(root / "UPDATE-PUBLIC.pem"), "-signature", str(sig), str(root / "RELEASE-MANIFEST.json")], check=True)
files = metadata["sha256"]
for name, expected in files.items():
    path = root / name
    assert path.resolve().is_relative_to(root) and path.is_file() and not path.is_symlink(), name
    assert hashlib.sha256(path.read_bytes()).hexdigest() == expected, name
    if name.endswith(".py"):
        compile(path.read_bytes(), name, "exec")
out = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else "dist")
out.mkdir(parents=True, exist_ok=True)
target = out / "4my-model-router-15.6.3-r5.20.25-edit1.zip"
with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
    for name in sorted(set(files) | {"RELEASE-MANIFEST.json", "RELEASE-SIGNATURE.txt"}):
        z.write(root / name, name)
with zipfile.ZipFile(target) as z:
    assert z.testzip() is None
    assert len(z.namelist()) == len(files) + 2
    for name, expected in files.items():
        assert hashlib.sha256(z.read(name)).hexdigest() == expected
print(f"{target}: verified {len(files)} signed payload files")
