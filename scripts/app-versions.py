#!/usr/bin/env python3
"""Generate stable Debian versions from the commits affecting each component."""
import json
from pathlib import Path
import subprocess

root = Path(__file__).resolve().parents[1]
prefix = "config/includes.chroot/"
share = prefix + "usr/share/zenova/"
lib = prefix + "usr/lib/zenova/"
specs = json.loads((root / share / "app-packages.json").read_text())


def count(paths):
    result = subprocess.run(["git", "log", "--format=%H", "--", *paths], cwd=root,
                            check=True, capture_output=True, text=True)
    return len(result.stdout.splitlines())


versions = {}
notes = {}
excluded = set()
for app, spec in specs.items():
    # zenova-ui is compiled into the native apps, so its changes must raise their versions.
    paths = (["apps/zenova-" + app, "apps/zenova-ui"] if spec.get("native") else [])
    paths += [lib + name for name in spec.get("lib", [])]
    paths += [share + name for name in spec.get("share", [])]
    paths += [share + "app-packages.json", share + "make-app-debs.py", "scripts/build-files.sh"]
    if paths:
        versions[app] = "0.1." + str(max(1, count(paths)))
    log = subprocess.run(["git", "log", "-8", "--format=%cs%x09%s", "--", *paths],
                         cwd=root, check=True, capture_output=True, text=True).stdout.splitlines()
    notes["zenova-app-" + app] = {"version": versions[app], "changes": log}
    excluded.update(p for p in paths if p.startswith(prefix) and p not in
                    (share + "app-packages.json", share + "make-app-debs.py"))
# Keep the old monolithic release upgradeable. Its version was a workflow run number.
# The system package carries a built-in copy of every app, so app changes raise it too.
system_paths = [prefix, "apps", *[":(exclude)" + p for p in sorted(excluded)]]
versions["system"] = "0.1." + str(1000000 + count(system_paths))
out = root / share / "app-versions.json"
out.write_text(json.dumps(versions, indent=2, sort_keys=True) + "\n")

(root / share / "app-notes.json").write_text(json.dumps(notes, indent=2, sort_keys=True) + "\n")
