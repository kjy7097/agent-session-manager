"""Skill folder sync primitives, operating on a base dir.

A "skill" is a subdirectory of a skills root (e.g. ~/.claude/skills/<name>/ on a
machine, or <repo>/skills/<name>/ canonical). We list with content hashes +
mtime (to compare machines and judge which is newest), read (base64) to
transfer, and write to apply.

Secret/credential/encrypted files are EXCLUDED from listing, hashing, transfer,
and overwrite — we compare/sync the skill STRUCTURE + code only, never secrets.
"""

from __future__ import annotations

import base64
import hashlib
import os
import re
from pathlib import Path

# files that hold credentials / tokens / keys / encrypted blobs -> never sync/compare
_SECRET = re.compile(
    r"(credential|token|secret|password|api[_-]?key|\.env|\.key$|\.pem$|\.p12$|"
    r"\.pfx$|\.gpg$|\.age$|\.enc$|\.crypt$|id_rsa|id_ed25519)",
    re.I,
)


def is_secret(rel: str) -> bool:
    return bool(_SECRET.search(rel))


def _is_cache(rel: str) -> bool:
    """Python bytecode each machine writes for itself. It differs by Python
    version, so syncing it kept three skills 'changed' on every run (2026-11-28)
    and rewrote their files, dropping the executable bit."""
    return "/__pycache__/" in ("/" + rel + "/") or rel.endswith((".pyc", ".pyo"))


def _iter_skill_dirs(base: Path):
    if not base.is_dir():
        return
    for d in sorted(base.iterdir()):
        if d.is_dir() and not d.name.startswith("."):
            yield d


def _skill_files(d: Path):
    """Yield (rel, Path) for non-secret regular files in a skill dir, ordered by
    `rel` as a plain string. Sorting Path objects is case-insensitive on Windows
    and case-sensitive elsewhere, so the same files hashed in a different order
    there: every run saw a difference that was not there and copied ~48 skills
    again, which also kept the Windows copies newest by mtime (2026-11-27)."""
    found = []
    for f in d.rglob("*"):
        if f.is_file():
            rel = f.relative_to(d).as_posix()
            if is_secret(rel) or "/." in ("/" + rel) or _is_cache(rel):
                continue
            found.append((rel, f))
    yield from sorted(found, key=lambda x: x[0])


def list_skills(base: Path) -> list[dict]:
    """[{name, hash, fileCount, mtime, files:[{rel,sha,size}]}] per skill.
    `hash` is over structure+content of non-secret files; `mtime` = newest file."""
    out = []
    for d in _iter_skill_dirs(base):
        files = []
        h = hashlib.sha256()
        mtime = 0.0
        for rel, f in _skill_files(d):
            data = f.read_bytes()
            sha = hashlib.sha256(data).hexdigest()
            files.append({"rel": rel, "sha": sha, "size": len(data)})
            h.update(rel.encode()); h.update(sha.encode())
            try:
                mtime = max(mtime, f.stat().st_mtime)
            except OSError:
                pass
        out.append({"name": d.name, "hash": h.hexdigest()[:16], "fileCount": len(files),
                    "mtime": mtime, "files": files})
    return out


def read_skills(base: Path, names: list | None = None) -> dict:
    """{name: {rel: base64}} for non-secret files (for transfer/apply).
    If `names` is given, only those skills are read (keeps payloads small)."""
    want = set(names) if names else None
    res = {}
    for d in _iter_skill_dirs(base):
        if want is not None and d.name not in want:
            continue
        files = {rel: base64.b64encode(f.read_bytes()).decode() for rel, f in _skill_files(d)}
        res[d.name] = files
    return res


def write_skills(base: Path, payload: dict) -> dict:
    """Write {name: {rel: base64}} into base/<name>/<rel>, skipping secret files.
    Overwrites managed files; never deletes existing files/skills. Traversal-safe."""
    base.mkdir(parents=True, exist_ok=True)
    written, names = 0, []
    for name, files in (payload or {}).items():
        if not name or "/" in name or "\\" in name or name.startswith("."):
            continue
        sd = base / name
        sd.mkdir(parents=True, exist_ok=True)
        names.append(name)
        for rel, b64 in (files or {}).items():
            if is_secret(rel):
                continue
            parts = rel.replace("\\", "/").split("/")
            if any(p in ("", "..", ".") for p in parts):
                continue
            target = sd.joinpath(*parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            # Write a dot-named temp file, then swap it in. Writing straight
            # into the target truncates it first, so a failed write left a
            # 0-byte file that the next sync took as the newest version and
            # copied to every machine (2026-11-25). Dot names are never listed.
            tmp = target.with_name("." + target.name + ".csm-tmp")
            data = base64.b64decode(b64)
            tmp.write_bytes(data)
            # Keep the file runnable: the temp file is created 0644, so carry over
            # the old mode, and make a new script with a #! line executable
            # (2026-11-28: herdr-orchestrate/bin/orch.sh lost +x and its shims stopped).
            if os.name != "nt":
                try:
                    mode = target.stat().st_mode & 0o777 if target.exists() else 0o644
                    if data[:2] == b"#!":
                        mode |= (mode & 0o444) >> 2      # x wherever it is readable
                    os.chmod(tmp, mode)
                except OSError:
                    pass
            os.replace(tmp, target)
            written += 1
    return {"ok": True, "written": written, "names": names}


def remove_skills(base: Path, names: list) -> dict:
    """Move each named skill out of base into base/../skills-removed/<date>/.
    Moved, not deleted, so a mistake is one folder move away from undone.
    A symlinked skill moves as the link; its target is left alone."""
    import shutil
    import time
    dest = base.parent / "skills-removed" / time.strftime("%Y-%m-%d")
    moved = []
    for name in names or []:
        if not name or "/" in name or "\\" in name or name.startswith(".") or name == "synced":
            continue
        src = base / name
        if not (src.exists() or src.is_symlink()):
            continue
        dest.mkdir(parents=True, exist_ok=True)
        target = dest / name
        n = 1
        while target.exists() or target.is_symlink():
            n += 1
            target = dest / f"{name}.{n}"
        shutil.move(str(src), str(target))
        moved.append(name)
    return {"ok": True, "moved": moved}
