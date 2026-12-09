"""Copy the public source set into a folder for the GitHub repository.

Usage: python tools/export_public_source.py <dest-folder>
Only adds or overwrites files; never deletes anything in <dest-folder>.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from package_release import export_source_tree, iter_source_files  # noqa: E402

if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    dest = Path(sys.argv[1]).resolve()
    n = export_source_tree(dest)
    print(f"exported {n} files to {dest}")
    # Report files in dest that are no longer part of the source set (left for the user to remove).
    wanted = set(iter_source_files())
    stale = [p.relative_to(dest).as_posix() for p in dest.rglob("*")
             if p.is_file() and ".git" not in p.relative_to(dest).parts
             and p.name not in {".gitignore", ".gitattributes"} and p.relative_to(dest).as_posix() not in wanted]
    for s in stale:
        print("not in source set:", s)
