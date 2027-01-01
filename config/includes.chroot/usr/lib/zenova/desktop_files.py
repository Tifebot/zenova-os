"""Copy or move desktop files without overwriting existing data."""
import os
from pathlib import Path
import shutil
import sys
from urllib.parse import unquote, urlparse


def transfer(mode, destination, uris):
    target = Path(destination).resolve(strict=True)
    if mode not in ("copy", "move") or not target.is_dir():
        raise ValueError("Invalid transfer destination.")
    pairs = []
    for uri in uris:
        parsed = urlparse(uri)
        if parsed.scheme != "file" or parsed.netloc not in ("", "localhost"):
            raise ValueError("Only local files can be transferred here.")
        source = Path(unquote(parsed.path))
        dest = target / source.name
        if not source.exists() and not source.is_symlink():
            raise ValueError(f"File no longer exists: {source.name}")
        if os.path.lexists(dest) or any(d == dest for _, d in pairs):
            raise ValueError(f"An item named {source.name} already exists on the desktop.")
        if source.is_dir() and target.is_relative_to(source.resolve()):
            raise ValueError("A folder cannot be copied into itself.")
        pairs.append((source, dest))
    for source, dest in pairs:
        if mode == "move":
            shutil.move(str(source), str(dest))
        elif source.is_dir() and not source.is_symlink():
            shutil.copytree(source, dest, symlinks=True)
        else:
            shutil.copy2(source, dest, follow_symlinks=False)


if __name__ == "__main__":
    try:
        transfer(sys.argv[1], sys.argv[2], sys.argv[3:])
    except (OSError, ValueError, IndexError, shutil.Error) as error:
        print(error, file=sys.stderr)
        sys.exit(1)
