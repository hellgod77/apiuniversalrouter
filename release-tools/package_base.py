"""Repackage the unchanged manifest-verified base source into a flat native ZIP."""
import hashlib, json, pathlib, sys, zipfile
root = pathlib.Path(__file__).resolve().parents[1]
metadata = json.loads((root / "RELEASE-MANIFEST.json").read_bytes())
release = json.loads((root / "RELEASE.json").read_bytes())
assert metadata["release"] == release["release"] == "17.0.0-beta.3"
files = metadata["sha256"]
for name, expected in files.items():
    path = root / name
    assert path.resolve().is_relative_to(root) and path.is_file() and not path.is_symlink(), name
    assert hashlib.sha256(path.read_bytes()).hexdigest() == expected, name
    if name.endswith(".py"):
        compile(path.read_bytes(), name, "exec")
out = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else "dist")
out.mkdir(parents=True, exist_ok=True)
target = out / "4my-model-router-17.0.0-beta.3.zip"
with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
    for name in sorted(set(files) | {"RELEASE-MANIFEST.json"}):
        z.write(root / name, name)
with zipfile.ZipFile(target) as z:
    assert z.testzip() is None
    assert len(z.namelist()) == len(files) + 1
    for name, expected in files.items():
        assert hashlib.sha256(z.read(name)).hexdigest() == expected
print(f"{target}: verified {len(files)} manifest payload files (unsigned)")
