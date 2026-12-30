"""Commit chosen extractions and nothing else (`corpus extract commit`).

Several sessions share one checkout, and two files there hold lines from all
of them: a paper's index.md (one row per extraction) and latest.json (one line
per question and subject). So neither can be committed as it is on disk while
another session's reads are uncommitted. This module writes the committed
version of each itself: index.md with the rows of the extractions that are in
the commit or were committed before, in the order `extract.write_index` uses,
and latest.json with the last commit's lines plus the chosen ones. Once every
read of a paper is committed, its index.md in git is the file on disk.

The commit is made in a private index and the branch is moved only if it has
not moved since, so nothing another session has staged gets into it and no
commit made meanwhile is undone.
"""
from __future__ import annotations

import collections
import fnmatch
import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from corpus import extract
from corpus.extract import Problem
from corpus.io import read_json

LOCK_WAIT = 30                               # seconds to wait for another git command to finish
TRIES = 5                                    # times to start again when another session commits first


def git(*args: str, index: Path | None = None, data: bytes | None = None, check: bool = True):
    env = dict(os.environ, **({"GIT_INDEX_FILE": str(index)} if index else {}))
    done = subprocess.run(["git", *args], cwd=extract.ROOT, env=env, input=data, capture_output=True)
    if check and done.returncode:
        raise Problem(f"git {args[0]}: {done.stderr.decode(errors='replace').strip()}")
    return done


def names(output: bytes) -> list[str]:
    return [n.decode("utf-8") for n in output.split(b"\0") if n]


def rel(path: Path) -> str:
    return path.relative_to(extract.ROOT).as_posix()


def slot_of(folder: Path) -> tuple[str, str]:
    ident = (read_json(folder / "request.json", {}) or {}).get("identity") or {}
    return str(ident.get("question")), str(ident.get("subject"))


def choose(question: str | None, subjects: list[str], keys: list[str] | None, everything: bool) -> list[Path]:
    """The extraction folders asked for. A subject may be a pattern
    ("wangshi*"). Trials only with `everything`."""
    if not extract.DIR.is_dir():
        return []
    wanted = keys if keys is not None else sorted(d.name for d in extract.DIR.iterdir() if d.is_dir())
    out = []
    for key in wanted:
        for folder in extract._all_folders(key) if everything else extract.extraction_folders(key):
            name, subject = slot_of(folder)
            if (question is None or name == question) and (
                    not subjects or any(fnmatch.fnmatchcase(subject, s) for s in subjects)):
                out.append(folder)
    return out


def committed_folders(head: str) -> set[str]:
    """The extraction folders in `head`, one whose reads never finished included."""
    listed = names(git("ls-tree", "-r", "-z", "--name-only", head, "--", rel(extract.DIR) + "/").stdout)
    return {str(Path(n).parent) for n in listed if n.endswith("/request.json")}


def in_disk_order(disk: dict, committed: dict, take) -> dict:
    """`committed` with the entries `take(name)` chooses replaced by the
    disk's, in the disk's order."""
    out = {name: disk[name] if take(name) else committed[name] for name in disk if take(name) or name in committed}
    out.update({name: value for name, value in committed.items() if name not in out})
    return out


def committed_json(head: str, path: str) -> dict:
    shown = git("show", f"{head}:{path}", check=False)
    return json.loads(shown.stdout) if shown.returncode == 0 else {}


def shared_files(folders: list[Path], papers: list[str], included: set[str], head: str, scratch: Path) -> dict[str, Path]:
    """{path in the repository: file with its text} for latest.json and each
    paper's index.md and struck.json, with the lines of `folders` and of what
    is committed already."""
    slots = {"/".join(slot_of(f)) for f in folders}
    questions = {slot.split("/")[0] for slot in slots}
    out: dict[str, Path] = {}

    def add(path: Path) -> Path:
        out[rel(path)] = scratch / str(len(out))
        return out[rel(path)]

    if (extract.DIR / "latest.json").is_file():
        disk, before = extract.latest(), committed_json(head, rel(extract.DIR / "latest.json"))
        extract.store(add(extract.DIR / "latest.json"), {
            part: in_disk_order(disk[part], before.get(part, {}), (questions if part == "questions" else slots).__contains__)
            if isinstance(disk[part], dict) else disk[part] for part in disk})
    for key in papers:
        text = extract.render_index(key, lambda folder: rel(folder) in included)
        add(extract.DIR / key / "index.md").write_text(text, encoding="utf-8")
        struck = extract.DIR / key / "struck.json"
        if struck.is_file():
            mine = {"/".join(slot_of(f)) for f in folders if extract.key_of(f) == key}
            lines = in_disk_order(read_json(struck, {}), committed_json(head, rel(struck)), mine.__contains__)
            if lines:
                extract.store(add(struck), lines)
    return out


def build(folders: list[Path], everything: bool, head: str, scratch: Path) -> tuple[Path, list[str]]:
    """A private index holding `head` plus these folders and their lines in
    the shared files; returns it and the paths that differ from `head`."""
    index = scratch / "index"
    index.unlink(missing_ok=True)
    git("read-tree", head, index=index)
    before = committed_folders(head)
    if folders:
        git("add", "-A", "--pathspec-from-file=-", "--pathspec-file-nul", index=index,
            data="\0".join(f":(literal){rel(f)}" for f in folders).encode())
    changed = names(git("diff", "--cached", "--no-renames", "--name-only", "-z", head, index=index).stdout)
    if everything:
        papers = sorted({extract.key_of(f) for f in folders})
    else:
        papers = sorted({Path(n).relative_to(rel(extract.DIR)).parts[0] for n in changed})
        # Struck statements are kept beside the folders, so look for those too.
        papers = sorted(set(papers) | {extract.key_of(f) for f in folders
                                       if git_struck_differs(extract.key_of(f), f, head)})
    files = shared_files(folders, papers, before | {rel(f) for f in folders}, head, scratch) if papers else {}
    if files:
        blobs = git("hash-object", "-w", "--no-filters", "--stdin-paths",
                    data="".join(f"{f}\n" for f in files.values()).encode()).stdout.decode().split()
        git("update-index", "-z", "--add", "--index-info", index=index,
            data=b"".join(f"100644 {blob}\t{path}\0".encode() for blob, path in zip(blobs, files)))
    return index, names(git("diff", "--cached", "--no-renames", "--name-only", "-z", head, index=index).stdout)


def git_struck_differs(key: str, folder: Path, head: str) -> bool:
    path = extract.DIR / key / "struck.json"
    if not path.is_file():
        return False
    slot = "/".join(slot_of(folder))
    return (read_json(path, {}) or {}).get(slot) != committed_json(head, rel(path)).get(slot)


def publish(index: Path, changed: list[str], head: str, message: str) -> str | None:
    """Commit the private index on `head`; None when the branch has moved."""
    tree = git("write-tree", index=index).stdout.decode().strip()
    commit = git("commit-tree", tree, "-p", head, "-F", "-", data=message.encode()).stdout.decode().strip()
    shared = extract.ROOT / git("rev-parse", "--git-path", "index").stdout.decode().strip()
    lock = shared.with_name(shared.name + ".lock")
    until = time.monotonic() + LOCK_WAIT
    while True:                              # git's own lock: no other session can stage or commit until it goes
        try:
            os.close(os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644))
            break
        except FileExistsError:
            if time.monotonic() > until:
                raise Problem(f"{lock} is still there after {LOCK_WAIT} s: another git command is running, "
                              "or one stopped without removing it") from None
            time.sleep(0.2)
    try:
        # The shared index has to know the new versions, or the next commit
        # made from it would undo this one.
        if shared.is_file():
            shutil.copy2(shared, lock)       # with its time, which git needs to notice a file edited just now
        else:
            lock.unlink()
            git("read-tree", head, index=lock)
        listed = set(changed)
        entries = [e for e in git("ls-files", "-s", "-z", index=index).stdout.split(b"\0")
                   if e and e.split(b"\t", 1)[1].decode("utf-8") in listed]
        gone = listed - {e.split(b"\t", 1)[1].decode("utf-8") for e in entries}
        entries += [f"0 {'0' * 40}\t{path}".encode() for path in gone]
        git("update-index", "-z", "--add", "--index-info", index=lock, data=b"\0".join(entries) + b"\0")
        subject = message.strip().splitlines()[0]
        if git("update-ref", "-m", f"commit: {subject}", "HEAD", commit, head, check=False).returncode:
            if git("rev-parse", "HEAD").stdout.decode().strip() != head:
                return None
            raise Problem("git update-ref: the branch could not be moved")
        os.replace(lock, shared)
        return commit
    finally:
        lock.unlink(missing_ok=True)


def summary(folders: list[Path], changed: list[str], head: str) -> dict:
    """What the commit holds, by question and subject, with the totals on disk."""
    before = committed_folders(head)
    touched = collections.defaultdict(set)
    figures = set()
    for name in changed:
        for folder in Path(name).parents:
            touched[str(folder)].add(name)
            if folder.parent.name == "figures":
                figures.add(folder)
    table: dict[str, dict] = {}
    papers = set()
    for folder in folders:
        row = table.setdefault("/".join(slot_of(folder)), {"new": 0, "changed": 0, "in_selection": 0,
                                                           "status": collections.Counter()})
        row["in_selection"] += 1
        row["status"][extract.status(folder)["status"]] += 1
        if rel(folder) in touched:
            row["changed" if rel(folder) in before else "new"] += 1
            papers.add(extract.key_of(folder))
    return {"new": sum(r["new"] for r in table.values()), "changed": sum(r["changed"] for r in table.values()),
            "papers": len(papers), "figure_reads": len(figures), "files": len(changed),
            "extractions": dict(sorted(table.items()))}


def commit(message: str | None, *, question: str | None = None, subjects: list[str] | None = None,
           keys: list[str] | None = None, everything: bool = False, dry_run: bool = False) -> dict:
    """Commit the finished extractions chosen, with their status as of now.

    `everything` also brings every paper's index.md up to date. A dry run
    changes no file and no branch and returns the same counts."""
    if not everything and question is None and not subjects and keys is None:
        raise Problem("say which extractions: a question, a subject, a paper, or all")
    if not dry_run and not (message or "").strip():
        raise Problem("a commit needs a message")
    if (extract.ROOT / git("rev-parse", "--git-path", "MERGE_HEAD").stdout.decode().strip()).exists():
        raise Problem("a merge is in progress in this checkout: finish it first")
    chosen = choose(question, subjects or [], keys, everything)
    folders = [f for f in chosen if (f / "result.json").is_file()]
    unfinished = [rel(f) for f in chosen if not (f / "result.json").is_file()]
    if not folders:
        raise Problem("no finished extraction matches")
    with extract.locked(), tempfile.TemporaryDirectory(prefix="extract-commit-") as tmp:
        if not dry_run:
            recorded = {extract.key_of(f) for f in folders
                        if extract.record_status(f, extract.status(f), index=False) or everything}
            for key in sorted(recorded):
                extract.write_index(key)
        for _ in range(TRIES):
            head = git("rev-parse", "HEAD").stdout.decode().strip()
            index, changed = build(folders, everything, head, Path(tmp))
            out = {"commit": None, **summary(folders, changed, head), "unfinished": unfinished}
            if dry_run or not changed:
                return out
            hook = git("hook", "run", "--ignore-missing", "pre-commit", index=index, check=False)
            if hook.returncode:
                raise Problem("the pre-commit hook refused: " + (hook.stderr + hook.stdout).decode(errors="replace").strip())
            made = publish(index, changed, head, message)
            if made:
                return {**out, "commit": made}
    raise Problem(f"another session committed first {TRIES} times in a row: run it again")
