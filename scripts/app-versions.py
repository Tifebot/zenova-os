#!/usr/bin/env python3
"""Generate independent Debian versions and per-application release notes."""
import json
from pathlib import Path
import subprocess

root = Path(__file__).resolve().parents[1]
prefix = "config/includes.chroot/"
share = prefix + "usr/share/zenova/"
lib = prefix + "usr/lib/zenova/"
# Preserve the versions already published before independent versioning was introduced.
BASELINE = "ee2fcc8535bfa63ae171a10cb4299dc7fde5ebc9"
specs = json.loads((root / share / "app-packages.json").read_text())


def commits(paths, revision="HEAD"):
    result = subprocess.run(["git", "log", "--format=%H", revision, "--", *paths],
                            cwd=root, check=True, capture_output=True, text=True)
    return len(result.stdout.splitlines())


def commits_since(paths):
    result = subprocess.run(["git", "log", "--format=%H", BASELINE + "..HEAD", "--", *paths],
                            cwd=root, check=True, capture_output=True, text=True)
    return len(result.stdout.splitlines())


def app_paths(app, spec):
    paths = (["apps/zenova-" + app, "apps/zenova-ui"] if spec.get("native") else [])
    paths += [lib + name for name in spec.get("lib", [])]
    paths += [share + name for name in spec.get("share", [])]
    # Store owns the package builder and this version map; other apps do not.
    if app == "store":
        paths += [share + "make-app-debs.py", "scripts/app-versions.py"]
    return paths


def legacy_app_paths(app, spec):
    paths = (["apps/zenova-" + app, "apps/zenova-ui"] if spec.get("native") else [])
    paths += [lib + name for name in spec.get("lib", [])]
    paths += [share + name for name in spec.get("share", [])]
    paths += [share + "app-packages.json", share + "make-app-debs.py", "scripts/build-files.sh"]
    return paths


versions = {}
notes = {}
excluded = set()
for app, spec in specs.items():
    current_paths = app_paths(app, spec)
    # Baseline uses the previous versioning inputs so existing installations never
    # see a version downgrade. Only app-specific changes after the baseline count.
    version_count = commits(legacy_app_paths(app, spec), BASELINE) + commits_since(current_paths)
    versions[app] = "0.1." + str(max(1, version_count))
    # Shared design files and commits touching several apps are not this app's patch notes.
    own = [p for p in current_paths if p not in (share + "make-app-debs.py", "scripts/app-versions.py",
                                                 "apps/zenova-ui", lib + "product_ui.py")]
    others = [p for other, o in specs.items() if other != app
              for p in (["apps/zenova-" + other] if o.get("native") else [])
              + [lib + n for n in o.get("lib", []) if n != "product_ui.py" and lib + n not in own]]

    def history(paths):
        return subprocess.run(
            ["git", "log", "--no-merges", "--format=%H%x09%cs%x09%s", BASELINE + "..HEAD", "--", *paths],
            cwd=root, check=True, capture_output=True, text=True).stdout.splitlines()

    shared = {line.split("\t")[0] for line in history(others)} if others else set()
    log = [line.split("\t", 1)[1] for line in history(own) if own and line.split("\t")[0] not in shared][:8]
    log = log or ["No changes specific to this app in this version"]
    notes["zenova-app-" + app] = {"version": versions[app], "changes": log}
    # Match the previous system-version exclusions exactly at the baseline.
    excluded.update(
        p for p in legacy_app_paths(app, spec)
        if p.startswith(prefix) and p not in (share + "app-packages.json", share + "make-app-debs.py")
    )

# Keep the system package's historical version as its baseline, then count only
# system-owned files. Native app sources and app package metadata are not OS updates.
legacy_system_paths = [prefix, "apps", *[":(exclude)" + p for p in sorted(excluded)]]
system_paths = [
    prefix,
    ":(exclude,glob)apps/zenova-*",
    ":(exclude)" + share + "app-packages.json",
    ":(exclude)" + share + "make-app-debs.py",
    *[":(exclude)" + p for p in sorted(excluded)],
]
versions["system"] = "0.1." + str(
    1000000 + commits(legacy_system_paths, BASELINE) + commits_since(system_paths)
)

out = root / share / "app-versions.json"
out.write_text(json.dumps(versions, indent=2, sort_keys=True) + "\n")
(root / share / "app-notes.json").write_text(json.dumps(notes, indent=2, sort_keys=True) + "\n")
