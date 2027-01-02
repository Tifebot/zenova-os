#!/usr/bin/env python3
"""Build separately installable Zenova apps under /opt without owning OS files."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

root, out = (Path(arg).resolve() for arg in sys.argv[1:])
share = root / "usr/share/zenova"
specs = json.loads((share / "app-packages.json").read_text())
versions = json.loads((share / "app-versions.json").read_text())
out.mkdir(parents=True, exist_ok=True)
for app, spec in specs.items():
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp)
        base = stage / "opt/zenova/apps" / app
        base.mkdir(parents=True)
        for name in spec.get("lib", []):
            dest = base / "lib" / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(root / "usr/lib/zenova" / name, dest)
        for name in spec.get("share", []):
            dest = base / "share" / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(share / name, dest)
        if app == "store":
            # Store needs the versions of apps bundled in this OS image.
            shutil.copy2(share / "app-versions.json", base / "share" / "app-versions.json")
        if spec.get("native"):
            dest = base / "bin" / ("zenova-" + app)
            dest.parent.mkdir(parents=True)
            shutil.copy2(root / "usr/bin" / ("zenova-" + app), dest)
            dest.chmod(0o755)
        arch = "amd64" if spec.get("native") else "all"
        control = stage / "DEBIAN/control"
        control.parent.mkdir()
        control.write_text(
            f"Package: zenova-app-{app}\nVersion: {versions[app]}\nArchitecture: {arch}\n"
            "Maintainer: Zenova OS <noreply@github.com>\n"
            "Depends: zenova-system (>= 0.1.1000000)\n"
            f"Description: {spec['name']}\n")
        asset = out / f"zenova-app-{app}_{versions[app]}_{arch}.deb"
        subprocess.run(["dpkg-deb", "--root-owner-group", "--build", str(stage), str(asset)],
                       check=True, stdout=subprocess.DEVNULL)
