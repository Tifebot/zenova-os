"""Restic-backed, user-scoped backup operations. No root privileges required."""
import contextlib
import datetime as dt
import fcntl
import json
import os
from pathlib import Path
import secrets
import select
import signal
import time
import tempfile
import subprocess
import uuid


def home_dir():
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "zenova/backup"


def private_dir():
    path = home_dir()
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    path.chmod(0o700)
    return path


def atomic_write(path, content):
    temp = path.with_name(path.name + "." + str(uuid.uuid4()) + ".tmp")
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(content)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def config():
    path = home_dir() / "config.json"
    if not path.exists():
        return {"repositories": [], "active": ""}
    return json.loads(path.read_text())


def save_config(value):
    atomic_write(private_dir() / "config.json", json.dumps(value, indent=2))


def history():
    path = home_dir() / "history.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def record(repo, operation, ok, detail):
    entry = {"repo": repo["id"], "operation": operation, "ok": ok, "detail": detail,
             "time": dt.datetime.now().astimezone().isoformat()}
    fd = os.open(private_dir() / "history.jsonl", os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    with os.fdopen(fd, "a") as out:
        out.write(json.dumps(entry) + "\n")


def mount_identity(path):
    """Identify the actual filesystem so an unplugged drive cannot become a local backup."""
    result = subprocess.run(["findmnt", "-J", "-T", str(path), "-o", "TARGET,SOURCE,UUID"],
                            capture_output=True, text=True, check=True, timeout=15)
    fs = json.loads(result.stdout)["filesystems"][0]
    return [fs.get("target"), fs.get("uuid") or fs.get("source")]


def check_destination(repo):
    if repo["location"].startswith("sftp:"):
        return
    path = Path(repo["location"])
    if not path.parent.exists() or mount_identity(path.parent) != repo["mount"]:
        raise RuntimeError("The destination filesystem is unavailable or has changed.")


def restic(repo, args, timeout=None):
    check_destination(repo)
    command = ["restic", "--repo", repo["location"], "--password-file", str(private_dir() / (repo["id"] + ".key")), *args]
    result = subprocess.run(command, capture_output=True, text=True, timeout=timeout, check=False,
                            env={**os.environ, "RESTIC_PROGRESS_FPS": "0"})
    if result.returncode:
        raise RuntimeError(result.stderr.strip()[-3000:] or "Restic exited with status " + str(result.returncode))
    return result.stdout


@contextlib.contextmanager
def locked():
    with open(private_dir() / "operation.lock", "a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("Another backup operation is already running.") from None
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def add_repository(location, key=None):
    location = location.strip()
    if location.startswith("sftp:"):
        if not location[5:] or "@" not in location or "://" in location:
            raise ValueError("Use an SSH destination such as sftp:user@host:/path.")
        mount = None
    else:
        path = Path(location).expanduser().absolute()
        if not path.parent.is_dir() or path.is_symlink():
            raise ValueError("Choose a repository path inside an existing directory.")
        location = str(path)
        mount = mount_identity(path.parent)
    cfg = config()
    if any(r["location"] == location for r in cfg["repositories"]):
        raise ValueError("This destination is already configured.")
    ident = str(uuid.uuid4())
    repo = {"id": ident, "location": location, "mount": mount, "sources": [], "excludes": [],
            "schedule": "off", "keep": 10}
    keypath = private_dir() / (ident + ".key")
    atomic_write(keypath, (key.strip() if key else secrets.token_urlsafe(48)) + "\n")
    try:
        with locked():
            if key:
                restic(repo, ["snapshots", "--json"])
            else:
                restic(repo, ["init"])
        cfg["repositories"].append(repo)
        cfg["active"] = ident
        save_config(cfg)
    except Exception as exc:
        # Retain the key if init may have succeeded. It can recover a partially created repository.
        raise RuntimeError("Destination setup failed: " + str(exc) + ". Recovery key retained at " + str(keypath)) from None
    return repo


def active():
    cfg = config()
    return next((r for r in cfg["repositories"] if r["id"] == cfg["active"]), None)


def backup(repo, progress=None, cancel=None):
    sources = [str(Path(p).expanduser().absolute()) for p in repo["sources"]]
    if not sources or any(not Path(p).exists() for p in sources):
        raise ValueError("Select existing source folders before backing up.")
    if not repo["location"].startswith("sftp:"):
        dest = Path(repo["location"]).resolve()
        for source in sources:
            src = Path(source).resolve()
            if dest == src or src in dest.parents:
                raise ValueError("The backup destination cannot be inside a source folder.")
    args = ["backup", "--json"]
    for pattern in repo["excludes"]:
        args.extend(["--exclude", pattern])
    args.extend(["--", *sources])
    if progress is None:
        return operation(repo, "Backup", args)
    check_destination(repo)
    command = ["restic", "--repo", repo["location"], "--password-file",
               str(private_dir() / (repo["id"] + ".key")), *args]
    with locked():
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        pending, errors = b"", []
        interrupted = None
        try:
            while True:
                if cancel and cancel.is_set() and interrupted is None and process.poll() is None:
                    process.send_signal(signal.SIGINT)
                    interrupted = time.monotonic()
                if interrupted is not None and time.monotonic() - interrupted > 20 and process.poll() is None:
                    process.kill()
                ready, _, _ = select.select([process.stdout], [], [], 0.2)
                if not ready:
                    continue
                chunk = os.read(process.stdout.fileno(), 65536)
                if not chunk:
                    break
                pending += chunk
                while b"\n" in pending:
                    line, pending = pending.split(b"\n", 1)
                    try:
                        event = json.loads(line)
                    except (ValueError, UnicodeError):
                        errors.append(line.decode(errors="replace")[-1000:])
                        errors = errors[-5:]
                        continue
                    if event.get("message_type") == "status":
                        progress(event)
            code = process.wait()
            if interrupted is not None:
                raise RuntimeError("Backup cancelled.")
            if code:
                raise RuntimeError("\n".join(errors) or f"Restic exited with status {code}.")
        except Exception as exc:
            if process.poll() is None:
                process.kill()
            process.wait()
            record(repo, "Backup", False, str(exc))
            raise
        finally:
            process.stdout.close()
        record(repo, "Backup", True, "Completed")


def operation(repo, title, args, timeout=None):
    with locked():
        try:
            output = restic(repo, args, timeout)
        except Exception as exc:
            record(repo, title, False, str(exc))
            raise
        record(repo, title, True, "Completed")
        return output


def snapshots(repo):
    return json.loads(restic(repo, ["snapshots", "--json"], timeout=60) or "[]")


def restore(repo, snapshot, parent, include=None):
    if not snapshot or not all(c in "0123456789abcdef" for c in snapshot):
        raise ValueError("Invalid snapshot ID.")
    parent = Path(parent)
    if not parent.is_dir():
        raise ValueError("Choose an existing destination folder.")
    target = parent / ("Zenova-Restore-" + dt.datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6])
    target.mkdir(mode=0o700)
    if include:
        # Restore from the selected node's parent to avoid restoring unrelated ancestors.
        node = Path(include)
        if not node.is_absolute() or ".." in node.parts:
            raise ValueError("Invalid snapshot path.")
        parent_path = node.parent
        dest = target / str(parent_path).lstrip("/")
        dest.mkdir(parents=True, exist_ok=True)
        pattern = "/" + node.name
        for char in ("\\", "*", "?", "[", "]"):
            pattern = pattern.replace(char, "\\" + char)
        operation(repo, "Restore", ["restore", snapshot + ":" + str(parent_path),
                                     "--target", str(dest), "--include", pattern, "--verify"])
    else:
        snap = next((s for s in snapshots(repo) if s["id"] == snapshot), None)
        if not snap:
            raise ValueError("Snapshot not found.")
        for source in sorted(snap.get("paths", []), key=len):
            path = Path(source)
            if not path.is_absolute() or ".." in path.parts:
                raise ValueError("Invalid snapshot source path.")
            dest = target / str(path).lstrip("/")
            dest.mkdir(parents=True, exist_ok=True)
            operation(repo, "Restore", ["restore", snapshot + ":" + str(path), "--target", str(dest), "--verify"])
    return target


def restore_original(repo, snapshot, include=None, overwrite=False, is_directory=False):
    """Restore only user-home paths. Replacing existing files requires explicit consent."""
    if not snapshot or not all(c in "0123456789abcdef" for c in snapshot):
        raise ValueError("Invalid snapshot ID.")
    snap = next((s for s in snapshots(repo) if s["id"] == snapshot), None)
    if not snap:
        raise ValueError("Snapshot not found.")
    home = Path.home().resolve()
    paths = [Path(include)] if include else [Path(p) for p in snap.get("paths", [])]
    for path in paths:
        if not path.is_absolute() or ".." in path.parts or not path.resolve().is_relative_to(home):
            raise ValueError("Original-location restore is limited to paths inside your home folder.")
    for path in paths:
        args = ["restore", snapshot + ":" + str(path), "--target", str(path),
                "--overwrite", "always" if overwrite else "never", "--verify"]
        if include and not is_directory:
            # A selected file is restored from its parent directory.
            args[1] = snapshot + ":" + str(path.parent)
            args[3] = str(path.parent)
            pattern = "/" + path.name
            for char in ("\\", "*", "?", "[", "]"):
                pattern = pattern.replace(char, "\\" + char)
            args.extend(["--include", pattern])
        operation(repo, "Restore to original location", args)


def scheduled():
    for repo in config()["repositories"]:
        seconds = {"hourly": 3600, "daily": 86400, "weekly": 604800}.get(repo["schedule"])
        if not seconds:
            continue
        last = next((h for h in reversed(history()) if h["repo"] == repo["id"] and h["operation"] == "Backup"), None)
        if last:
            elapsed = (dt.datetime.now().astimezone() - dt.datetime.fromisoformat(last["time"])).total_seconds()
            if elapsed < (seconds if last["ok"] else 3600):
                continue
        try:
            backup(repo)
        except (OSError, ValueError, RuntimeError) as exc:
            # A missing source or a busy operation can fail before restic starts.
            record(repo, "Schedule", False, str(exc))


def browse(repo, snapshot, directory="/"):
    if not snapshot or not all(c in "0123456789abcdef" for c in snapshot):
        raise ValueError("Invalid snapshot ID.")
    check_destination(repo)
    command = ["restic", "--repo", repo["location"], "--password-file",
               str(private_dir() / (repo["id"] + ".key")), "ls", "--json", snapshot, directory]
    nodes = []
    # Read incrementally to keep large snapshots out of memory.
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as proc:
        try:
            for line in proc.stdout:
                obj = json.loads(line)
                if obj.get("struct_type") == "node" or obj.get("type") in ("file", "dir", "symlink"):
                    nodes.append(obj)
                    if len(nodes) >= 5000:
                        proc.kill()
                        break
            _, stderr = proc.communicate()
        except BaseException:
            proc.kill()
            raise
        if proc.returncode and len(nodes) < 5000:
            raise RuntimeError(stderr.strip()[-3000:] or "Could not browse snapshot.")
    return nodes


def retention(repo, prune=False):
    keep = int(repo["keep"])
    if keep < 1:
        raise ValueError("Keep at least one snapshot.")
    args = ["forget", "--keep-last", str(keep)]
    args.extend(["--prune"] if prune else ["--dry-run"])
    return operation(repo, "Retention" if prune else "Retention preview", args)


def dry_restore(repo, snapshot):
    """Ask Restic to plan a restore without writing any restored files."""
    if not snapshot or not all(c in "0123456789abcdef" for c in snapshot):
        raise ValueError("Invalid snapshot ID.")
    with tempfile.TemporaryDirectory(prefix="zenova-restore-test-") as target:
        return operation(repo, "Restore test", ["restore", snapshot, "--target", target, "--dry-run", "--json"])
