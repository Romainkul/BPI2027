"""Training and test logs of the release: the unbiased split of Weytjens and De Weerdt (2022) with pull requests as
cases (`split`), and the cut of the leak-safe OCEL 2.0 log to a period that makes each of them (`window`).

Commands (`python -B scripts/release/split.py <command> --help`):

  window     Cut the log to a time window [start, end) so that every relation in it belongs to that window. Writes
             <out>/<name>.ocel.sqlite, <name>.object-relations-dated.csv and <name>.window.json (its checks).
  split      Training and test logs by the unbiased split, as OCEL 2.0 files. Writes into --out train.ocel.sqlite and
             test.ocel.sqlite (each with .object-relations-dated.csv and .window.json), cases.csv, train.cases.csv and
             split.json. Fails if a check fails. (`release.py package` adds each log's .event-objects-dated.csv, the leak
             audit and PM4Py's checks.)

Both cut the leak-safe variant of a release: <log-dir>/<log-name>.ocel.sqlite, <log-name>.duckdb and
tables/object-relations-dated.csv.

window: OCEL 2.0 keeps object-to-object relations (O2O) without time and lists every relation ever made, so dropping
events alone would leave relations made later (a reviewer requested after the cutoff, a cross-reference from a later
PR) and objects that did not exist yet. The cut keeps:
- events whose time is in [start, end) and whose items (issues and PRs) were opened before `end`;
- the event-to-object links (E2O) of those events, which carry the event's time;
- the objects those links reach, with their attribute values up to `end` (a title renamed later keeps the earlier one);
- an O2O relation only when it was active at some moment of the window according to the dated history in the DuckDB
  file (added before `end`, and not removed before `start`), and its source is one of the log's own objects: in a
  case-based cut a case or a commit of a case (not an item that only mentions a case), in a time window any object in
  the cut; its target is added;
- in <name>.object-relations-dated.csv, the dated history up to `end` of every relation whose source is such an object,
  from the variant's tables/object-relations-dated.csv (which also holds the requests, assignments and cross-references
  its `object_object` leaves out). Rows whose target is not in the cut are left out and counted.
A commit is timed at the earliest merge that lists it, which can be the merge of an item the cut leaves out (a case
dropped by the split, or a training case for the test log). The cut times it at its first link in the cut instead, and
dates its `committed_by` relation no earlier, so that the file shows nothing of items it does not contain. Event and
object types without rows, and attribute columns without a value, are dropped from the schema, which would otherwise
name types and attributes that first occur after the end.

split: the procedure of Weytjens, H., De Weerdt, J.: Creating unbiased public benchmark datasets with data leakage
prevention for predictive process monitoring. BPM 2021 Workshops, LNBIP 436 (2022), with pull requests as cases. A case
runs from its opening to its last closing. The paper's code ends a case at its last event, but 99% of the Modeler's pull
requests have later events, such as a branch deletion or a cross-reference years later. A pull request still open at
the end of the log runs to the log's last event.
1. Drop the longest cases, at most 5% of them, at the cutoff that gives the largest training set.
2. End of data = the latest end of the remaining cases. The end window, the last period before the end of data as long
   as the cutoff, drops the cases that start inside it, because 'we cannot be 100% certain which cases are completed'.
   Pull requests still open are dropped too.
3. Separation time = the start of the last 20% of the remaining cases (TEST_SHARE).
4. Training: the cases completed before the separation. Test: the cases still running at the separation or started
   after it, from their start. A case that starts before the separation and ends after it is in the test set only.
Each log is cut with `window` to its own cases: the training log up to the separation, the test log up to the end of
data, so that every label can be computed. As in the paper, only test prefixes that end between the separation and the
start of the end window are evaluated. Before the separation, the training log holds cases completed after the prefix.
After the start of the end window, the cases that start in the end window are missing.

  python -B scripts/release/split.py window modeler/release/leak-safe --log-name modeler --end 2026-06-01 --out <folder> --name train
  python -B scripts/release/split.py split modeler/data --log-dir modeler/release/leak-safe --log-name modeler \\
      --out modeler/release/leak-safe/split
"""
import sys as _sys
from pathlib import Path as _Path
_sys.path[:0] = [str(_Path(__file__).resolve().parents[1] / d) for d in ("", "extraction", "release")]   # scripts/ and its folders
import argparse
from collections import Counter
import csv
from datetime import datetime, timedelta
import gzip
import json
from pathlib import Path
import shutil
import sqlite3

from common import background_resources, event_times

background_resources()
import duckdb
from leaksafe import early_commits


# ---------------- window ---------------------------------------------------------------------------------------------
def history(db, end):
    """(source, target, qualifier) -> [(time, added?)] up to end, from the native dated O2O table."""
    out = {}
    with duckdb.connect(str(db), read_only=True, config={"threads": 1}) as c:
        rows = c.sql("""select cast(o.source_object_id as varchar), cast(o.target_object_id as varchar), q.description,
                               o.timestamp, o.qualifier_value is not null
                        from main.object_to_object o join main.relation_qualifiers q on q.id = o.qualifier_id
                        where o.timestamp < ? order by o.timestamp, o.id""", params=[end]).fetchall()
    for s, t, q, ts, added in rows:
        out.setdefault((s, t, q), []).append((ts, added))
    return out


def history_csv(path, end):
    """(source, target, qualifier) -> [(time, added?)] up to end, from a variant's tables/object-relations-dated.csv."""
    out = {}
    with Path(path).open(newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            ts = datetime.fromisoformat(r["ocel_time"])
            if ts < end:
                out.setdefault((r["ocel_source_id"], r["ocel_target_id"], r["ocel_qualifier"]), []).append((ts, r["change"] == "added"))
    return out


def active(changes, start):
    """Was the relation active at some moment of [start, end)? changes are all before end, in time order."""
    on = False
    for ts, added in changes:
        if ts >= start and (added or on):
            return True
        on = added
    return on


def retime_commits(s):
    """Time each commit whose initial row predates its first link in the cut at that link. Returns {commit ocel_id: new
    time (datetime)}. Runs inside the cut's transaction."""
    early = early_commits(s)
    if not early:
        return {}
    table = dict(s.execute("select ocel_type, ocel_type_map from object_map_type"))["commit"]
    later = s.execute(f"""select count(*) from 'object_{table}' where ocel_changed_field is not null
                          and ocel_id in ({",".join("?" * len(early))})""", sorted(early)).fetchone()[0]
    if later:
        raise SystemExit(f"{later} attribute changes of commits: re-timing their initial rows would reorder them")
    s.executemany(f"update 'object_{table}' set ocel_time = ? where ocel_id = ? and ocel_changed_field is null",
                  [(t, o) for o, t in sorted(early.items())])
    return {o: datetime.fromisoformat(t) for o, t in early.items()}


def prune_schema(s):
    """Drop the event and object types without rows in the cut, and attribute columns without a value: the schema of a
    log would otherwise name event types and attributes that first occur after its end. Returns what was dropped."""
    dropped = {"event_types": [], "object_types": [], "columns": []}
    for kind in ("event", "object"):
        for typ, m in s.execute(f"select ocel_type, ocel_type_map from {kind}_map_type").fetchall():
            table = f"{kind}_{m}"
            if s.execute(f"select count(*) from '{table}'").fetchone()[0] == 0:
                dropped[f"{kind}_types"].append(typ)
                s.execute(f"drop table '{table}'")
                s.execute(f"delete from {kind}_map_type where ocel_type_map = ?", (m,))
                continue
            for column in [r[1] for r in s.execute(f"pragma table_info('{table}')") if not r[1].startswith("ocel_")]:
                if s.execute(f"""select count("{column}") from '{table}'""").fetchone()[0] == 0:
                    dropped["columns"].append(f"{table}.{column}")
                    s.execute(f'alter table "{table}" drop column "{column}"')
    return dropped


def cut(log_dir, log_name, start, end, out, name, items=None):
    """Write <out>/<name>.ocel.sqlite, .object-relations-dated.csv and .window.json from the leak-safe variant in
    `log_dir`. With `items` (OCEL ids of issues and PRs, the cases of a case-based split), only events linked to one of
    them are kept."""
    log, db = log_dir / f"{log_name}.ocel.sqlite", log_dir / f"{log_name}.duckdb"
    out.mkdir(parents=True, exist_ok=True)
    target = out / f"{name}.ocel.sqlite"
    shutil.copyfile(log, target)
    s = sqlite3.connect(target, isolation_level=None)   # explicit transactions below
    s.execute("pragma foreign_keys = off")
    S, E = start.strftime("%Y-%m-%d %H:%M:%S"), end.strftime("%Y-%m-%d %H:%M:%S")
    emap = s.execute("select ocel_type_map from event_map_type").fetchall()
    omap = s.execute("select ocel_type_map from object_map_type").fetchall()
    s.execute(f"create temp table et as {event_times(m for (m,) in emap)}")
    s.execute("""create temp table opened as select ocel_id, ocel_time from object_issue where ocel_changed_field is null""")
    s.execute("create temp table items (ocel_id text primary key)")
    s.executemany("insert into items values (?)", [(i,) for i in sorted(items or [])])
    s.execute(f"""create temp table keep_e as select et.ocel_id from et where et.ocel_time >= ? and et.ocel_time < ?
                 and not exists (select 1 from event_object eo join opened o on o.ocel_id = eo.ocel_object_id
                                 where eo.ocel_event_id = et.ocel_id and o.ocel_time >= ?)
                 {'' if items is None else 'and exists (select 1 from event_object eo2 join items i on i.ocel_id = eo2.ocel_object_id where eo2.ocel_event_id = et.ocel_id)'}""",
              (S, E, E))
    s.execute("create index temp.ke on keep_e(ocel_id)")
    s.execute("create temp table keep_o as select distinct ocel_object_id as ocel_id from event_object where ocel_event_id in (select ocel_id from keep_e)")
    in_cut = {r[0] for r in s.execute("select ocel_id from keep_o")}
    # relations are kept from the log's own items: its cases and their commits (a time window: every object in it)
    sources = in_cut if items is None else ({str(i) for i in items} | {o for (o,) in s.execute(
        "select ocel_id from object where ocel_type = 'commit'") if o in in_cut})
    hist = history(db, end)
    kept = {k for k, ch in hist.items() if k[0] in sources and active(ch, start)}
    s.execute("create temp table keep_r (s text, t text, q text)")
    s.executemany("insert into keep_r values (?, ?, ?)", sorted(kept))
    s.executemany("insert into keep_o select ? where ? not in (select ocel_id from keep_o)", sorted({(t, t) for _, t, _ in kept}))
    s.execute("create index temp.ko on keep_o(ocel_id)")
    full = {t: s.execute(f"select count(*) from {t}").fetchone()[0] for t in ("event", "object", "event_object", "object_object")}
    s.execute("begin")
    s.execute("delete from event_object where ocel_event_id not in (select ocel_id from keep_e)")
    for (m,) in emap:
        s.execute(f"delete from 'event_{m}' where ocel_id not in (select ocel_id from keep_e)")
    s.execute("delete from event where ocel_id not in (select ocel_id from keep_e)")
    s.execute("""delete from object_object where not exists (select 1 from keep_r r where r.s = ocel_source_id and r.t = ocel_target_id
                 and r.q = ocel_qualifier)""")
    for (m,) in omap:
        s.execute(f"delete from 'object_{m}' where ocel_id not in (select ocel_id from keep_o)")
        # attribute changes after the end were not known yet
        s.execute(f"delete from 'object_{m}' where ocel_changed_field is not null and ocel_time >= ?", (E,))
    s.execute("delete from object where ocel_id not in (select ocel_id from keep_o)")
    retimed = retime_commits(s)
    pruned = prune_schema(s)
    s.execute("commit")
    emap = s.execute("select ocel_type_map from event_map_type").fetchall()
    omap = s.execute("select ocel_type_map from object_map_type").fetchall()
    report = {"window": {"start": S, "end": E}, "cases": None if items is None else len(items), "full": full,
              "cut": {t: s.execute(f"select count(*) from {t}").fetchone()[0] for t in full},
              "commits_timed_at_their_first_link_in_the_cut": len(retimed), "schema_pruned": pruned}
    report["checks"] = {
        "event_times_within_window": s.execute(f"select min(ocel_time) >= ? and max(ocel_time) < ? from ({event_times(m for (m,) in emap)})",
                                               (S, E)).fetchone()[0] == 1,
        "no_item_opened_at_or_after_end": s.execute("select count(*) from object_issue where ocel_changed_field is null and ocel_time >= ?", (E,)).fetchone()[0] == 0,
        "no_object_row_at_or_after_end": sum(s.execute(f"select count(*) from 'object_{m}' where ocel_time >= ?", (E,)).fetchone()[0] for (m,) in omap) == 0,
        "o2o_rows_equal_relations_active_in_window": len(kept) == report["cut"]["object_object"],
        "no_commit_timed_before_its_first_link": not early_commits(s),
        "foreign_key_violations": len(s.execute("pragma foreign_key_check").fetchall()),
        "integrity": s.execute("pragma integrity_check").fetchone()[0]}
    objects = {o for (o,) in s.execute("select ocel_id from object")}
    s.close()
    s = sqlite3.connect(target)
    s.execute("vacuum")
    s.close()
    source = history_csv(log_dir / "tables" / "object-relations-dated.csv", end)
    floor = lambda k, ts: max(ts, retimed[k[0]]) if k[0] in retimed else ts   # committed_by of a re-timed commit
    rows = [(floor(k, ts), k, added) for k, ch in source.items() if k[0] in sources for ts, added in ch]
    outside = [r for r in rows if r[1][1] not in objects]
    rows = sorted((r for r in rows if r[1][1] in objects), key=lambda r: (r[0], int(r[1][0]), int(r[1][1]), r[1][2]))
    with (out / f"{name}.object-relations-dated.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["ocel_source_id", "ocel_target_id", "ocel_qualifier", "ocel_time", "change"])
        w.writerows((k[0], k[1], k[2], ts.strftime("%Y-%m-%d %H:%M:%S"), "added" if added else "removed") for ts, k, added in rows)
    report["dated_relation_rows"] = len(rows)
    report["checks"]["every_dated_relation_between_objects_of_the_cut"] = not outside
    report["dated_rows_with_target_outside_cut"] = len(outside)
    # the counts of the whole log stay with the organisers (split.json), not next to the log
    (out / f"{name}.window.json").write_text(json.dumps({k: v for k, v in report.items() if k != "full"}, indent=2) + "\n",
                                             encoding="utf-8")
    return report


# ---------------- split ----------------------------------------------------------------------------------------------
def cases(log, folder):
    """Every pull request as a case: from its opening to its last closing, or, if it is open at the end of the log (no
    closing, or reopened after its last one), to the log's last event."""
    s = sqlite3.connect(f"file:{Path(log).as_posix()}?mode=ro", uri=True)
    rows = s.execute("select ocel_id, number, ocel_time from object_issue where ocel_changed_field is null").fetchall()
    emap = dict(s.execute("select ocel_type, ocel_type_map from event_map_type"))
    end_of_log = s.execute(f"select max(ocel_time) from ({event_times(emap.values())})").fetchone()[0]
    last = {o: (typ, t) for o, typ, t in s.execute(   # each item's last closing or reopening
        f"""select eo.ocel_object_id, e.ocel_type, x.ocel_time from event e
            join ({event_times(emap[k] for k in ("closed", "reopened") if k in emap)}) x on x.ocel_id = e.ocel_id
            join event_object eo on eo.ocel_event_id = e.ocel_id and eo.ocel_qualifier = 'timeline_event'
            order by x.ocel_time, cast(e.ocel_id as integer)""")}
    s.close()
    kind = {i["header"]["number"]: i["header"]["kind"] for i in json.loads(gzip.decompress((folder / "source.json.gz").read_bytes()))["items"]}
    out = {}
    for o, n, t in rows:
        if kind[n] == "pr":
            typ, closed = last.get(o, (None, None))
            out[o] = {"number": n, "start": datetime.fromisoformat(t), "open": typ != "closed",
                      "end": datetime.fromisoformat(end_of_log if typ != "closed" else closed)}
    return out


TEST_SHARE, MOST_DROPPED = .2, .05   # the paper's test share and largest share of longest cases dropped


def wdw(cs, dropped):
    """Steps 1-4 of the split when the `dropped` longest cases are dropped."""
    cutoff = sorted(c["end"] - c["start"] for c in cs.values())[len(cs) - 1 - dropped]
    short = [o for o, c in cs.items() if c["end"] - c["start"] <= cutoff]
    end = max(cs[o]["end"] for o in short)
    window_start = end - cutoff
    kept = [o for o in short if cs[o]["start"] <= window_start and not cs[o]["open"]]
    starts = sorted(cs[o]["start"] for o in kept)
    separation = starts[int((1 - TEST_SHARE) * len(starts))]
    return {"dropped": len(cs) - len(short), "cutoff": cutoff, "end_of_data": end, "window_start": window_start,
            "separation": separation, "train": {o for o in kept if cs[o]["end"] < separation},
            "test": {o for o in kept if cs[o]["end"] >= separation}}


def choose(cs):
    """The paper's rule: of the cutoffs that drop at most MOST_DROPPED of the cases (the longest), the one that gives
    the largest training set (among equals, the one that drops the fewest)."""
    candidates = [wdw(cs, k) for k in range(int(MOST_DROPPED * len(cs)) + 1)]
    return max(candidates, key=lambda c: (len(c["train"]), -c["dropped"])), candidates


LONG, WINDOW = "dropped: longer than the duration cutoff", "dropped: starts in the end window"


def why(c, o, best):
    """The set a case went to, or why the split left it out."""
    for name, ids in (("train", best["train"]), ("test", best["test"])):
        if o in ids:
            return name
    if c["end"] - c["start"] > best["cutoff"]:
        return LONG
    return WINDOW if c["start"] > best["window_start"] else "dropped: open at the end of data"


def overlap(train, test):
    """Events and objects that are in both logs (same ids: both are cut from the same file). An event that links a
    training case and a test case (a cross-reference between them) is in both, and so are the objects it reaches."""
    ids = lambda path, table: {r[0] for r in sqlite3.connect(f"file:{Path(path).as_posix()}?mode=ro", uri=True).execute(
        f"select ocel_id from {table}")}
    events = ids(train, "event") & ids(test, "event")
    s = sqlite3.connect(f"file:{Path(train).as_posix()}?mode=ro", uri=True)
    types = dict(Counter(s.execute(f"select ocel_type from event where ocel_id in ({', '.join(map(repr, sorted(events))) or 'null'})").fetchall()))
    test_objects = ids(test, "object")
    objects = Counter(r[0] for r in s.execute("select ocel_type, ocel_id from object").fetchall() if r[1] in test_objects)
    s.close()
    return {"events": len(events), "event_types": {k[0]: v for k, v in types.items()}, "objects": dict(objects)}


def failed_checks(checks, path=""):
    """Every failed check: false flags, foreign-key violations, an integrity result other than `ok`."""
    out = []
    for k, v in checks.items():
        if isinstance(v, dict):
            out += failed_checks(v, f"{path}{k}.")
        elif v is False or (k == "foreign_key_violations" and v) or (k == "integrity" and v != "ok"):
            out.append(f"{path}{k}: {v}")
    return out


# ---------------- command line ---------------------------------------------------------------------------------------
def cmd_window(argv=None):
    p = argparse.ArgumentParser(description="Cut the leak-safe OCEL 2.0 log to a time window [start, end) so that every "
                                            "relation in it belongs to that window.")
    p.add_argument("log_dir", type=Path, help="the leak-safe variant's folder, with <log-name>.ocel.sqlite, <log-name>.duckdb and tables/")
    p.add_argument("--log-name", required=True)
    p.add_argument("--start", type=datetime.fromisoformat, default=datetime(1970, 1, 1))
    p.add_argument("--end", type=datetime.fromisoformat, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--name", default="window")
    a = p.parse_args(argv)
    print(json.dumps(cut(a.log_dir, a.log_name, a.start, a.end, a.out, a.name), indent=1))


def cmd_split(argv=None):
    p = argparse.ArgumentParser(description="Training and test logs by the unbiased split of Weytjens and De Weerdt "
                                            "(2022), as OCEL 2.0 files.")
    p.add_argument("folder", type=Path, help="extraction folder (its recorded payloads give each item's kind at opening)")
    p.add_argument("--log-dir", type=Path, required=True, help="the leak-safe variant's folder")
    p.add_argument("--log-name", required=True)
    p.add_argument("--out", type=Path, required=True)
    a = p.parse_args(argv)
    cs = cases(a.log_dir / f"{a.log_name}.ocel.sqlite", a.folder)
    best, candidates = choose(cs)
    shutil.rmtree(a.out, ignore_errors=True)
    train = cut(a.log_dir, a.log_name, datetime(1970, 1, 1), best["separation"], a.out, "train", best["train"])
    test = cut(a.log_dir, a.log_name, datetime(1970, 1, 1), best["end_of_data"] + timedelta(seconds=1), a.out, "test", best["test"])
    header = ["ocel_object_id", "issue_number", "opened", "closed", "duration_days", "set"]
    rows = [[o, c["number"], f"{c['start']:%Y-%m-%d %H:%M:%S}", "" if c["open"] else f"{c['end']:%Y-%m-%d %H:%M:%S}",
             round((c["end"] - c["start"]).total_seconds() / 86400, 2), why(c, o, best)] for o, c in sorted(cs.items(), key=lambda x: x[1]["start"])]
    for name, selected in (("cases.csv", rows), ("train.cases.csv", [r for r in rows if r[-1] == "train"])):
        with (a.out / name).open("w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerows([header] + selected)
    count = lambda r: sum(why(c, o, best) == r for o, c in cs.items())
    days = lambda d: round(d.total_seconds() / 86400, 1)
    res = {"method": "Weytjens and De Weerdt (2022), pull requests as cases", "test_share": TEST_SHARE,
           "train_by_longest_dropped": [len(c["train"]) for c in candidates],
           "chosen": {"longest_dropped": best["dropped"], "trim": round(best["dropped"] / len(cs), 4),
                      "duration_cutoff_days": days(best["cutoff"]), "end_of_data": best["end_of_data"].isoformat(),
                      "end_window_start": best["window_start"].isoformat(), "separation": best["separation"].isoformat()},
           "cases_total": len(cs), "open_at_end_of_data": sum(c["open"] for c in cs.values()),
           "dropped_long": count(LONG), "dropped_end_window": count(WINDOW),
           "train_cases": len(best["train"]), "test_cases": len(best["test"]),
           "test_cases_started_before_separation": sum(cs[o]["start"] < best["separation"] for o in best["test"]),
           "checks": {"no_case_in_both": not (best["train"] & best["test"]),
                      "train_cases_end_before_separation": all(cs[o]["end"] < best["separation"] for o in best["train"]),
                      "train_log": train["checks"], "test_log": test["checks"]},
           "train_log": {k: train[k] for k in ("window", "cut", "dated_relation_rows", "commits_timed_at_their_first_link_in_the_cut", "schema_pruned")},
           "test_log": {k: test[k] for k in ("window", "cut", "dated_relation_rows", "commits_timed_at_their_first_link_in_the_cut", "schema_pruned")},
           "in_both_logs": overlap(a.out / "train.ocel.sqlite", a.out / "test.ocel.sqlite")}
    text = json.dumps(res, indent=2, default=str) + "\n"
    (a.out / "split.json").write_text(text, encoding="utf-8")
    print(text)
    failed = failed_checks(res["checks"])
    if failed:
        raise SystemExit("split checks failed: " + ", ".join(failed))


COMMANDS = {"window": cmd_window, "split": cmd_split}

if __name__ == "__main__":
    if len(_sys.argv) < 2 or _sys.argv[1] not in COMMANDS:
        _sys.exit(__doc__)
    COMMANDS[_sys.argv[1]](_sys.argv[2:])
