"""Live GitHub collection (needs a token from GITHUB_TOKEN or the GitHub CLI login; it is never written to disk).

Commands (`python -B scripts/extraction/extract.py <command> --help`):

  log        Extract one repository with PyStack't into a new folder: events.duckdb (Stack't tables), ocel.sqlite
             (OCEL 2.0 export), source.json.gz (the ledger of every GitHub payload, from which rebuild.py replays the
             log offline) and manifest.json (run, code, options). Closed items only unless --include-open; push
             records on unless --no-push-records; --prefetch-workers turns on PyStack't's threaded timeline prefetch.
  inventory  The header of every issue and pull request in any state, from the listing (one request per 100 items):
             what a closed-only extraction leaves out, by creation year. Labels are current names.
"""
import sys as _sys
from pathlib import Path as _Path
_sys.path[:0] = [str(_Path(__file__).resolve().parents[1] / d) for d in ("", "extraction", "release")]   # scripts/ and its folders
import argparse
from collections import Counter, defaultdict
from contextlib import redirect_stdout
from datetime import datetime, timezone
import gzip
import importlib.metadata
import json
from pathlib import Path
import re
import time
from unittest.mock import patch

from common import background_resources, github_token

background_resources()
import duckdb
from github import Auth, Github
from rebuild import capture, export, pystackt_provenance, read_snapshot


def now():
    return datetime.now(timezone.utc).isoformat()


def write_json(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2)+"\n", encoding="utf-8")
    tmp.replace(path)


class Progress:
    """Keep item IDs and status only. Upstream can print raw API payloads on errors."""
    def __init__(self, path, meta):
        self.path, self.meta = path, meta
        self.pending = ""

    def write(self, text):
        self.pending += text
        while "\n" in self.pending:
            line, self.pending = self.pending.split("\n", 1)
            if "Push records:" in line:   # PyStack't's summary of the activity record and of the pushed events
                self.meta.setdefault("push_records_log", []).append(line.split("Push records:", 1)[1].strip())
            skipped = re.search(r"Skipping issue #(\d+) due to (GitHub error|unexpected error)", line)
            done = re.search(r"issue #(\d+) done .*?(\d+(?:\.\d+)?)%", line)
            if skipped:
                self.meta["skips"].append({"number":int(skipped[1]), "kind":skipped[2]})
            if skipped or done:
                if done:
                    self.meta.update(last_completed=int(done[1]), progress_pct=float(done[2]))
                self.meta["updated_utc"] = now()
                write_json(self.path,self.meta)
        return len(text)

    def flush(self):
        pass


def run(repo, folder, limit, checkpoint, prefetch_workers=0, push_records=True, include_open=False):
    owner, name = repo.split("/")
    folder.mkdir(parents=True, exist_ok=True)
    manifest = folder / "manifest.json"
    db, sqlite, snap = (folder/f for f in ("events.duckdb","ocel.sqlite","source.json.gz"))
    if manifest.exists() and json.loads(manifest.read_text())["status"]=="complete":
        if all(p.is_file() for p in (db,sqlite,snap)):
            return
        raise RuntimeError(f"Incomplete files for {repo}")
    if any(p.exists() for p in (db,sqlite,snap,manifest)):
        raise RuntimeError(f"Existing partial run at {folder}. Inspect before retrying.")
    meta = {"repo":repo,"status":"extracting","started_utc":now(),"limit":limit,"checkpoint":checkpoint,
            "skips":[], "pystackt":importlib.metadata.version("pystackt"),
            "pystackt_code":pystackt_provenance(),
            "duckdb":duckdb.__version__,"duckdb_threads":1,
            "options":{**({"prefetch_workers":prefetch_workers} if prefetch_workers else {}),
                       **({"push_records":True} if push_records else {}),
                       **({"only_closed":False} if include_open else {})}}
    sink = Progress(manifest,meta)
    connect = duckdb.connect
    def limited_connect(*args, **kwargs):
        # Retry when another process (e.g. a virus scanner) briefly holds the file PyStack't just closed.
        config = {**kwargs.pop("config",{}),"threads":"1"}
        for attempt in range(12):
            try:
                return connect(*args, config=config, **kwargs)
            except duckdb.IOException as exc:
                if "used by another process" not in str(exc) or attempt == 11:
                    raise
                meta["connect_retries"] = meta.get("connect_retries",0)+1
                time.sleep(min(30, 0.5*2**attempt))
    write_json(manifest,meta)
    started = time.monotonic()
    try:
        with patch.object(duckdb,"connect",limited_connect), redirect_stdout(sink):
            capture(db.resolve(), snap, limit, owner=owner, repo_name=name, checkpoint=checkpoint, study=True,
                    options=meta["options"])
            meta["capture_seconds"] = time.monotonic()-started
            meta["status"] = "exporting"
            write_json(manifest,meta)
            export(db.resolve(),sqlite.resolve())
        data = read_snapshot(snap)
        meta.update(status="complete", finished_utc=now(), total_seconds=time.monotonic()-started,
                    selected=len(data["items"]), complete_timelines=sum(bool(i.get("timeline_complete")) for i in data["items"]),
                    bytes={p.name:p.stat().st_size for p in (db,sqlite,snap)})
    except Exception as exc:
        meta.update(status="failed",error_type=type(exc).__name__)
        raise
    finally:
        write_json(manifest,meta)


def cmd_log(argv=None):
    parser = argparse.ArgumentParser(description="Extract one repository with PyStack't into a new folder.")
    parser.add_argument("repo",help="owner/name")
    parser.add_argument("--out",type=Path,required=True,help="folder for this extraction")
    parser.add_argument("--limit",type=int,default=500,help="the most recent items to extract; 0 extracts all (max_issues=None)")
    parser.add_argument("--checkpoint",type=int,default=100)
    parser.add_argument("--prefetch-workers",type=int,default=0,help="PyStack't's optional timeline prefetch threads; 0 is strictly serial")
    parser.add_argument("--no-push-records",action="store_true",help="leave out the pushed events from the repository's activity record")
    parser.add_argument("--include-open",action="store_true",help="extract the items in every state (only_closed=False), not only closed ones")
    args=parser.parse_args(argv)
    run(args.repo,args.out,args.limit or None,args.checkpoint,args.prefetch_workers,not args.no_push_records,args.include_open)


def rows(repo):
    for issue in repo.get_issues(state="all", sort="created", direction="asc"):
        raw = issue._rawData
        pr = raw.get("pull_request") or {}
        user = raw.get("user") or {}
        yield {"number": raw["number"], "kind": "pr" if raw.get("pull_request") else "issue", "state": raw["state"],
               "created_at": raw["created_at"], "closed_at": raw.get("closed_at"), "merged_at": pr.get("merged_at"),
               "user_login": user.get("login"), "user_type": user.get("type"),
               "state_reason": raw.get("state_reason"), "comments": raw.get("comments"),
               "labels_now": [l.get("name") for l in raw.get("labels") or []]}


def summarize(items, observed):
    by_year = defaultdict(Counter)
    for r in items:
        y = r["created_at"][:4]
        k = r["kind"]
        c = by_year[y]
        c[f"{k}_created"] += 1
        c[f"{k}_open_now"] += r["state"] == "open"
        if k == "pr":
            c["pr_merged"] += bool(r["merged_at"])
            c["pr_opened_by_bot"] += r["user_type"] == "Bot"
            c["pr_opened_by_copilot"] += (r["user_login"] or "").lower() in ("copilot", "copilot-swe-agent[bot]")
        else:
            c["issue_opened_by_bot"] += r["user_type"] == "Bot"
    months = Counter(r["created_at"][:7] for r in items)
    closed_months = Counter(r["closed_at"][:7] for r in items if r["closed_at"] and r["state"] == "closed")
    return {"observed_utc": observed, "items": len(items), "closed": sum(r["state"] == "closed" for r in items),
            "open": sum(r["state"] == "open" for r in items),
            "first_created": min(r["created_at"] for r in items), "last_created": max(r["created_at"] for r in items),
            "by_creation_year": {y: dict(c) for y, c in sorted(by_year.items())},
            "created_per_month": dict(sorted(months.items())), "closed_per_month": dict(sorted(closed_months.items()))}


def cmd_inventory(argv=None):
    p = argparse.ArgumentParser(description="The header of every issue and pull request, in any state.")
    p.add_argument("repo", help="owner/name")
    p.add_argument("--out", type=Path, required=True, help="inventory file (.json.gz)")
    p.add_argument("--summary", type=Path, help="optional summary file (.json)")
    a = p.parse_args(argv)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    g = Github(auth=Auth.Token(github_token()), per_page=100)
    if a.out.exists():
        raise SystemExit(f"{a.out} exists; an inventory is dated and is not overwritten")
    started = time.monotonic()
    observed = datetime.now(timezone.utc).isoformat()
    items = list(rows(g.get_repo(a.repo)))
    summary = summarize(items, observed) | {"repository": a.repo, "seconds": round(time.monotonic() - started, 1)}
    a.out.write_bytes(gzip.compress(json.dumps({"summary": summary, "items": items}).encode(), mtime=0))
    if a.summary:
        a.summary.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(a.repo, summary["items"], summary["closed"], summary["open"], summary["seconds"], flush=True)


COMMANDS = {"log": cmd_log, "inventory": cmd_inventory}

if __name__ == "__main__":
    import sys
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:
        sys.exit(__doc__)
    COMMANDS[sys.argv[1]](sys.argv[2:])
