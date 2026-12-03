"""Training and test logs of the release: the unbiased split of Weytjens and De Weerdt (2022) with work items as cases
(`split`), and the cut of the OCEL 2.0 log to a period that makes each of them (`window`).

Commands (`python -B scripts/release/split.py <command> --help`):

  window     Cut the OCEL 2.0 log to a time window [start, end) so that every relation in it belongs to that window.
             Writes <out>/<name>.ocel.sqlite, <name>.object-relations-dated.csv and <name>.window.json (its checks).
  split      Training and test logs by the unbiased split, as OCEL 2.0 files. Writes into --out train.ocel.sqlite and
             test.ocel.sqlite (each with .object-relations-dated.csv, .event-objects-dated.csv and .window.json),
             cases.csv and split.json (with the leak audit of both logs), and a copy of split.json to --summary. Fails
             if a check fails.

Both read the log from --log-dir (<log-name>.ocel.sqlite and <log-name>.duckdb of a release variant) or else from the
extraction folder (ocel.sqlite, events.duckdb).

window: OCEL 2.0 keeps object-to-object relations (O2O) without time and lists every relation ever made, so dropping
events alone would leave relations made later (a reviewer requested after the cutoff, a cross-reference from a later
PR) and objects that did not exist yet. The cut keeps:
- events whose time is in [start, end) and whose items (issues and PRs) were opened before `end` (in the full variant a
  commit is dated by its own metadata and can predate its PR, so a commit event of a PR opened after `end` is left out);
- the event-to-object links (E2O) of those events, which carry the event's time;
- the objects those links reach, with their attribute values up to `end` (a title renamed later keeps the earlier one);
- an O2O relation only when it was active at some moment of the window according to the dated history in the DuckDB
  file (added before `end`, and not removed before `start`), and its source is one of the log's own objects: in a
  case-based cut a case or a commit of a case (not an item that only mentions a case), in a time window any object in
  the cut; its target is added;
- in <name>.object-relations-dated.csv, the dated history up to `end` of every relation whose source is such an object:
  from the variant's tables/object-relations-dated.csv when there is one (in the leak-safe variant it also holds the
  requests, assignments and cross-references its `object_object` leaves out), else of the kept relations; rows whose
  target is not in the cut are left out and counted.
In the leak-safe variant a commit is timed at the earliest merge that lists it, which can be the merge of an item the
cut leaves out (a case dropped by the split, or a training case for the test log). The cut times it at its first link
in the cut instead, and dates its `committed_by` relation no earlier, so that the file shows nothing of items it does
not contain. Event and object types without rows, and attribute columns without a value, are dropped from the schema,
which would otherwise name types and attributes that first occur after the end.

split: the procedure of Weytjens, H., De Weerdt, J.: Creating unbiased public benchmark datasets with data leakage
prevention for predictive process monitoring. BPM 2021 Workshops, LNBIP 436 (2022), with work items as cases:
1. Drop the `trim` share of longest cases (duration from opening to last closing). Unless given, the trim is the
   smallest of 0-5% whose training set is within 1% of the largest (the same rule as F8 in log_fitness.py).
2. End of data = last closing; the end window is the longest remaining duration. Cases that start inside it are
   dropped: the extraction holds closed items only, so among them the short ones would be over-represented.
3. Separation time = the start of the last `test_share` of the remaining cases.
4. Training: the cases completed before the separation. Test: the cases still running at the separation or started
   after it, with their events before the separation (the method's test prefixes start at the case start). A case that
   starts before the separation and ends after it is therefore in the test set only.
Each log is cut with `window` to its own cases: the training log up to the separation, the test log up to the end of
data. Items whose timeline has no `closed` event although GitHub lists them as closed cannot be cases (the log does not
hold their end); split.json lists them, and cases.csv too when they are of the case kind.

  python -B scripts/release/split.py window modeler/data --log-dir modeler/release/leak-safe --end 2026-06-01 --out <folder> --name train
  python -B scripts/release/split.py split modeler/data --log-dir modeler/release/leak-safe --out modeler/release/leak-safe/split \\
      --summary modeler/results/release/split.json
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
import subprocess
import tempfile

from common import background_resources, env_without_venv

background_resources()
import duckdb


# ---------------- window ---------------------------------------------------------------------------------------------
def log_files(folder, log_dir=None, log_name="modeler"):
    """(OCEL file, DuckDB file) of a release variant, or of the extraction folder."""
    if log_dir is None:
        return folder / "ocel.sqlite", folder / "events.duckdb"
    return log_dir / f"{log_name}.ocel.sqlite", log_dir / f"{log_name}.duckdb"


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


def early_commits(s):
    """{commit ocel_id: time of its first link} for the commits of an open OCEL file whose initial row is earlier."""
    emap = dict(s.execute("select ocel_type, ocel_type_map from event_map_type"))
    omap = dict(s.execute("select ocel_type, ocel_type_map from object_map_type"))
    if "commit" not in omap:
        return {}
    times = " union all ".join(f"select ocel_id, ocel_time from 'event_{m}'" for m in emap.values())
    return dict(s.execute(f"""with t as ({times}),
        first as (select eo.ocel_object_id as o, min(t.ocel_time) as t from event_object eo join t on t.ocel_id = eo.ocel_event_id group by 1)
        select c.ocel_id, f.t from 'object_{omap['commit']}' c join first f on f.o = c.ocel_id
        where c.ocel_changed_field is null and c.ocel_time < f.t"""))


def retime_commits(s):
    """Leak-safe layout only (no `committed` events): time each commit whose initial row predates its first link in
    the cut at that link. Returns {commit ocel_id: new time (datetime)}. Runs inside the cut's transaction."""
    emap = dict(s.execute("select ocel_type, ocel_type_map from event_map_type"))
    if "committed" in emap:
        return {}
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


def prune_schema(s, dry_run=False):
    """Drop the event and object types without rows in the cut, and attribute columns without a value: the schema of a
    log would otherwise name event types and attributes that first occur after its end. Returns what was (or would be)
    dropped."""
    dropped = {"event_types": [], "object_types": [], "columns": []}
    for kind in ("event", "object"):
        for typ, m in s.execute(f"select ocel_type, ocel_type_map from {kind}_map_type").fetchall():
            table = f"{kind}_{m}"
            if s.execute(f"select count(*) from '{table}'").fetchone()[0] == 0:
                dropped[f"{kind}_types"].append(typ)
                if not dry_run:
                    s.execute(f"drop table '{table}'")
                    s.execute(f"delete from {kind}_map_type where ocel_type_map = ?", (m,))
                continue
            for column in [r[1] for r in s.execute(f"pragma table_info('{table}')") if not r[1].startswith("ocel_")]:
                if s.execute(f"""select count("{column}") from '{table}'""").fetchone()[0] == 0:
                    dropped["columns"].append(f"{table}.{column}")
                    if not dry_run:
                        s.execute(f'alter table "{table}" drop column "{column}"')
    return dropped


def cut(log, db, start, end, out, name, items=None, dated=None):
    """Write <out>/<name>.ocel.sqlite, .object-relations-dated.csv and .window.json from the OCEL file `log` and the
    DuckDB file `db` with its dated relations. With `items` (OCEL ids of issues and PRs, the cases of a case-based split),
    only events linked to one of them are kept. `dated`: the variant's tables/object-relations-dated.csv, if any."""
    out.mkdir(parents=True, exist_ok=True)
    target = out / f"{name}.ocel.sqlite"
    shutil.copyfile(log, target)
    s = sqlite3.connect(target, isolation_level=None)   # explicit transactions below
    s.execute("pragma foreign_keys = off")
    S, E = start.strftime("%Y-%m-%d %H:%M:%S"), end.strftime("%Y-%m-%d %H:%M:%S")
    emap = s.execute("select ocel_type_map from event_map_type").fetchall()
    omap = s.execute("select ocel_type_map from object_map_type").fetchall()
    s.execute("create temp table et as " + " union all ".join(f"select ocel_id, ocel_time from 'event_{m}'" for (m,) in emap))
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
    times = " union all ".join(f"select ocel_time from 'event_{m}'" for (m,) in emap)
    report["checks"] = {
        "event_times_within_window": s.execute(f"select min(ocel_time) >= ? and max(ocel_time) < ? from ({times})", (S, E)).fetchone()[0] == 1,
        "no_item_opened_at_or_after_end": s.execute("select count(*) from object_issue where ocel_changed_field is null and ocel_time >= ?", (E,)).fetchone()[0] == 0,
        "no_object_row_at_or_after_end": sum(s.execute(f"select count(*) from 'object_{m}' where ocel_time >= ?", (E,)).fetchone()[0] for (m,) in omap) == 0,
        "o2o_rows_equal_relations_active_in_window": len(kept) == report["cut"]["object_object"],
        "every_e2o_event_in_cut": s.execute("select count(*) from event_object where ocel_event_id not in (select ocel_id from event)").fetchone()[0] == 0,
        "no_commit_timed_before_its_first_link": not early_commits(s),
        "no_type_or_attribute_without_data_in_schema": not any(prune_schema(s, dry_run=True).values()),
        "foreign_key_violations": len(s.execute("pragma foreign_key_check").fetchall()),
        "integrity": s.execute("pragma integrity_check").fetchone()[0]}
    objects = {o for (o,) in s.execute("select ocel_id from object")}
    s.close()
    s = sqlite3.connect(target)
    s.execute("vacuum")
    s.close()
    from_table = dated is not None and Path(dated).exists()
    source = history_csv(dated, end) if from_table else {k: hist[k] for k in kept}
    floor = lambda k, ts: max(ts, retimed[k[0]]) if k[0] in retimed else ts   # committed_by of a re-timed commit
    rows = [(floor(k, ts), k, added) for k, ch in source.items() if k[0] in sources for ts, added in ch]
    outside = [r for r in rows if r[1][1] not in objects]
    rows = sorted((r for r in rows if r[1][1] in objects), key=lambda r: (r[0], int(r[1][0]), int(r[1][1]), r[1][2]))
    with (out / f"{name}.object-relations-dated.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["ocel_source_id", "ocel_target_id", "ocel_qualifier", "ocel_time", "change"])
        w.writerows((k[0], k[1], k[2], ts.strftime("%Y-%m-%d %H:%M:%S"), "added" if added else "removed") for ts, k, added in rows)
    report["dated_relation_rows"] = len(rows)
    report["dated_relations_from"] = "variant table" if from_table else "DuckDB file (kept relations)"
    report["checks"]["every_dated_relation_between_objects_of_the_cut"] = not outside
    report["dated_rows_with_target_outside_cut"] = len(outside)
    # the counts of the whole log stay with the organizers (split.json), not next to the log
    (out / f"{name}.window.json").write_text(json.dumps({k: v for k, v in report.items() if k != "full"}, indent=2) + "\n",
                                             encoding="utf-8")
    return report


# ---------------- split ----------------------------------------------------------------------------------------------
def cases(log, folder, kinds):
    """Candidate cases of the given kinds, and every item of the log without a `closed` event."""
    s = sqlite3.connect(f"file:{Path(log).as_posix()}?mode=ro", uri=True)
    opened = {o: datetime.fromisoformat(t) for o, t in s.execute(
        "select ocel_id, ocel_time from object_issue where ocel_changed_field is null")}
    number = dict(s.execute("select ocel_id, number from object_issue where ocel_changed_field is null"))
    closed = {o: datetime.fromisoformat(t) for o, t in s.execute(
        """select eo.ocel_object_id, max(c.ocel_time) from event_closed c join event_object eo
           on eo.ocel_event_id = c.ocel_id and eo.ocel_qualifier = 'timeline_event' group by 1""")}
    s.close()
    header = {i["header"]["number"]: i["header"] for i in json.loads(gzip.decompress((folder / "source.json.gz").read_bytes()))["items"]}
    kind = {n: h["kind"] for n, h in header.items()}
    candidates = {o: {"number": number[o], "kind": kind[number[o]], "start": opened[o], "end": closed[o],
                      "days": (closed[o] - opened[o]).total_seconds() / 86400}
                  for o in opened if o in closed and kind[number[o]] in kinds}
    unclosed = [{"ocel_object_id": o, "number": number[o], "kind": kind[number[o]], "opened": f"{opened[o]:%Y-%m-%d %H:%M:%S}",
                 "closed_per_github_listing": header[number[o]].get("closed_at")}
                for o in sorted(opened, key=lambda x: opened[x]) if o not in closed]
    return candidates, unclosed


def wdw(cs, trim, test_share):
    """Steps 1-4 of the split for one trim."""
    durations = sorted(c["days"] for c in cs.values())
    cutoff = durations[len(durations) - int(trim * len(durations)) - 1]
    end = max(c["end"] for c in cs.values())
    window_start = end - timedelta(days=cutoff)
    kept = {o for o, c in cs.items() if c["days"] <= cutoff and c["start"] <= window_start}
    starts = sorted(cs[o]["start"] for o in kept)
    separation = starts[int((1 - test_share) * len(starts))]
    train = {o for o in kept if cs[o]["end"] < separation}
    test = {o for o in kept if cs[o]["end"] >= separation}
    return {"trim": trim, "duration_cutoff_days": round(cutoff, 1), "end_of_data": end, "window_start": window_start,
            "separation": separation, "train": train, "test": test}


def choose(candidates, key=lambda c: len(c["train"])):
    """The smallest trim whose training set is within 1% of the largest: no more cases dropped than needed."""
    most = max(map(key, candidates))
    return min((c for c in candidates if key(c) >= .99 * most), key=lambda c: c["trim"])


def overlap(train, test):
    """Events and objects that are in both logs (same ids: both are cut from the same file). An event that links a
    training case and a test case (a cross-reference between them) is in both; so are the objects it reaches."""
    ids = lambda path, table: {r[0] for r in sqlite3.connect(f"file:{Path(path).as_posix()}?mode=ro", uri=True).execute(
        f"select ocel_id from {table}")}
    events = ids(train, "event") & ids(test, "event")
    s = sqlite3.connect(f"file:{Path(train).as_posix()}?mode=ro", uri=True)
    types = dict(Counter(s.execute(f"select ocel_type from event where ocel_id in ({', '.join(map(repr, sorted(events))) or 'null'})").fetchall()))
    test_objects = ids(test, "object")
    objects = Counter(r[0] for r in s.execute("select ocel_type, ocel_id from object").fetchall() if r[1] in test_objects)
    s.close()
    return {"events": len(events), "event_types": {k[0]: v for k, v in types.items()}, "objects": dict(objects)}


def selection(log, cs, best, hours=48):
    """Which cases each set holds: merge rate per set, overall and among the pull requests still open `hours` after
    opening (prediction task (a)). Being in the test set means closing within the duration cutoff and before the end
    of data, so the hard cases (long and still open) are left out."""
    s = sqlite3.connect(f"file:{Path(log).as_posix()}?mode=ro", uri=True)
    emap = dict(s.execute("select ocel_type, ocel_type_map from event_map_type"))
    times = " union all ".join(f"select ocel_id, ocel_time from 'event_{m}'" for m in emap.values())
    first_end, merged = {}, set()
    for o, typ, ts in s.execute(f"""select eo.ocel_object_id, e.ocel_type, t.ocel_time from event e join ({times}) t on t.ocel_id = e.ocel_id
            join event_object eo on eo.ocel_event_id = e.ocel_id and eo.ocel_qualifier = 'timeline_event'
            where e.ocel_type in ('closed', 'merged')"""):
        ts = datetime.fromisoformat(ts)
        first_end[o] = min(first_end.get(o, ts), ts)
        if typ == "merged":
            merged.add(o)
    s.close()
    sets = {"train": best["train"], "test": best["test"],
            "dropped: longer than the duration cutoff": {o for o in cs if cs[o]["days"] > best["duration_cutoff_days"]},
            "dropped: starts in the end window": {o for o in cs if o not in best["train"] | best["test"]
                                                  and cs[o]["days"] <= best["duration_cutoff_days"]}}
    out = {}
    for name, ids in sets.items():
        prs = [o for o in ids if cs[o]["kind"] == "pr"]
        still = [o for o in prs if first_end.get(o) and first_end[o] > cs[o]["start"] + timedelta(hours=hours)]
        rate = lambda xs: round(sum(o in merged for o in xs) / len(xs), 3) if xs else None
        out[name] = {"prs": len(prs), "merged": rate(prs), f"prs_open_{hours}h": len(still), f"merged_among_open_{hours}h": rate(still)}
    return out


def failed_checks(checks, path=""):
    """Every failed check in split.json's `checks`: false flags, foreign-key violations, an integrity result other than
    `ok`, a leak-audit finding, a PM4Py check that failed."""
    out = []
    for k, v in checks.items():
        name = f"{path}{k}"
        if isinstance(v, dict) and k.endswith("_pm4py"):
            if v.get("schema_failed"):
                out.append(f"{name}: {v['schema_failed']}")
        elif isinstance(v, dict):
            out += failed_checks(v, name + ".")
        elif path.startswith("leak_audit.") and v != "ok":
            out.append(f"{name}: {v}")
        elif (v is False or (k == "foreign_key_violations" and v) or (k == "integrity" and v != "ok")):
            out.append(f"{name}: {v}")
    return out


# ---------------- command line ---------------------------------------------------------------------------------------
def cmd_window(argv=None):
    p = argparse.ArgumentParser(description="Cut the OCEL 2.0 log to a time window [start, end) so that every relation "
                                            "in it belongs to that window.")
    p.add_argument("folder", type=Path, help="extraction folder (ocel.sqlite and events.duckdb, unless --log-dir is given)")
    p.add_argument("--log-dir", type=Path, help="release variant folder with <log-name>.ocel.sqlite and <log-name>.duckdb")
    p.add_argument("--log-name", default="modeler")
    p.add_argument("--start", type=datetime.fromisoformat, default=datetime(1970, 1, 1))
    p.add_argument("--end", type=datetime.fromisoformat, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--name", default="window")
    a = p.parse_args(argv)
    dated = a.log_dir / "tables" / "object-relations-dated.csv" if a.log_dir else None
    print(json.dumps(cut(*log_files(a.folder, a.log_dir, a.log_name), a.start, a.end, a.out, a.name, dated=dated), indent=1))


def cmd_split(argv=None):
    p = argparse.ArgumentParser(description="Training and test logs by the unbiased split of Weytjens and De Weerdt "
                                            "(2022), as OCEL 2.0 files.")
    p.add_argument("folder", type=Path, help="extraction folder (its ledger gives each item's kind at opening)")
    p.add_argument("--log-dir", type=Path, help="release variant folder with <log-name>.ocel.sqlite and <log-name>.duckdb "
                                                "(default: the extraction folder's ocel.sqlite and events.duckdb)")
    p.add_argument("--log-name", default="modeler")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--summary", type=Path)
    p.add_argument("--cases", choices=["pr", "issue", "all"], default="pr",
                   help="which work items are the cases (default: pull requests, as in prediction task (a) and F8)")
    p.add_argument("--trim", type=float, help="share of longest cases to drop; default: the smallest of 0-5%% whose training set is within 1%% of the largest")
    p.add_argument("--test-share", type=float, default=.2)
    p.add_argument("--pm-python", help="Python with PM4Py: run PM4Py's OCEL 2.0 checks on both files")
    a = p.parse_args(argv)
    log, db = log_files(a.folder, a.log_dir, a.log_name)
    kinds = {"pr", "issue"} if a.cases == "all" else {a.cases}
    cs, unclosed = cases(log, a.folder, kinds)
    candidates = [wdw(cs, t, a.test_share) for t in ([a.trim] if a.trim is not None else (0, .005, .01, .02, .03, .04, .05))]
    best = choose(candidates)
    a.out.mkdir(parents=True, exist_ok=True)
    dated = a.log_dir / "tables" / "object-relations-dated.csv" if a.log_dir else None
    train = cut(log, db, datetime(1970, 1, 1), best["separation"], a.out, "train", best["train"], dated)
    test = cut(log, db, datetime(1970, 1, 1), best["end_of_data"] + timedelta(seconds=1), a.out, "test", best["test"], dated)
    from release import dated_event_objects
    from leaksafe import audit_ocel
    for part in ("train", "test"):
        dated_event_objects(a.out / f"{part}.ocel.sqlite", a.out / f"{part}.event-objects-dated.csv")
    with (a.out / "cases.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["ocel_object_id", "issue_number", "kind", "opened", "closed", "duration_days", "set"])
        for o, c in sorted(cs.items(), key=lambda x: x[1]["start"]):
            why = ("train" if o in best["train"] else "test" if o in best["test"] else
                   "dropped: longer than the duration cutoff" if c["days"] > best["duration_cutoff_days"] else "dropped: starts in the end window")
            w.writerow([o, c["number"], c["kind"], f"{c['start']:%Y-%m-%d %H:%M:%S}", f"{c['end']:%Y-%m-%d %H:%M:%S}", round(c["days"], 2), why])
        for u in unclosed:
            if u["kind"] in kinds:
                w.writerow([u["ocel_object_id"], u["number"], u["kind"], u["opened"], "", "", "excluded: no closing event in the timeline"])
    by = lambda ids: {k: sum(cs[o]["kind"] == k for o in ids) for k in ("issue", "pr") if any(cs[o]["kind"] == k for o in cs)}
    res = {"method": "Weytjens and De Weerdt (2022), work items as cases", "cases": a.cases, "test_share": a.test_share,
           "trim_candidates": [{"trim": c["trim"], "duration_cutoff_days": c["duration_cutoff_days"], "train": len(c["train"]),
                                "test": len(c["test"])} for c in candidates],
           "chosen": {"trim": best["trim"], "duration_cutoff_days": best["duration_cutoff_days"],
                      "end_of_data": best["end_of_data"].isoformat(), "end_window_start": best["window_start"].isoformat(),
                      "separation": best["separation"].isoformat()},
           "cases_total": by(cs), "dropped_long": by({o for o in cs if cs[o]["days"] > best["duration_cutoff_days"]}),
           "dropped_end_window": by({o for o in cs if cs[o]["days"] <= best["duration_cutoff_days"] and cs[o]["start"] > best["window_start"]}),
           "train_cases": by(best["train"]), "test_cases": by(best["test"]),
           "test_cases_started_before_separation": sum(cs[o]["start"] < best["separation"] for o in best["test"]),
           "items_without_closing_event": {
               "count": dict(Counter(u["kind"] for u in unclosed)), "items": unclosed,
               "why": "GitHub lists them as closed, but their timeline has no `closed` event, so the log does not hold their end; "
                      "they cannot be cases (cases.csv lists those of the case kind)"},
           "input": {"log": log.as_posix(), "duckdb": db.as_posix()},
           "checks": {"no_case_in_both": not (best["train"] & best["test"]),
                      "train_cases_end_before_separation": all(cs[o]["end"] < best["separation"] for o in best["train"]),
                      "train_log": train["checks"], "test_log": test["checks"],
                      "leak_audit": {part: {k: v or "ok" for k, v in audit_ocel(a.out / f"{part}.ocel.sqlite").items()} for part in ("train", "test")}},
           "train_log": {k: train[k] for k in ("window", "cut", "dated_relation_rows", "dated_relations_from", "commits_timed_at_their_first_link_in_the_cut", "schema_pruned")},
           "test_log": {k: test[k] for k in ("window", "cut", "dated_relation_rows", "dated_relations_from", "commits_timed_at_their_first_link_in_the_cut", "schema_pruned")},
           "in_both_logs": overlap(a.out / "train.ocel.sqlite", a.out / "test.ocel.sqlite"),
           "selection": selection(log, cs, best)}
    if a.pm_python:   # PM4Py's OCEL 2.0 relational checks and import, as for the full log
        env = env_without_venv()
        for part in ("train", "test"):
            with tempfile.TemporaryDirectory() as tmp:
                report = Path(tmp) / "validation.json"
                subprocess.run([a.pm_python, "-B", str(Path(__file__).with_name("validate.py")), "ocel", str(a.out / f"{part}.ocel.sqlite"),
                                "--out", str(report)], check=True, env=env)
                v = json.loads(report.read_text(encoding="utf-8"))
            res["checks"][f"{part}_pm4py"] = {k: v.get(k) for k in ("pm4py", "schema_passed", "schema_failed", "stored")}
    text = json.dumps(res, indent=2, default=str) + "\n"
    (a.out / "split.json").write_text(text, encoding="utf-8")
    if a.summary:
        a.summary.write_text(text, encoding="utf-8")
    print(text)
    failed = failed_checks(res["checks"])
    if failed:
        raise SystemExit("split checks failed: " + "; ".join(failed))


COMMANDS = {"window": cmd_window, "split": cmd_split}

if __name__ == "__main__":
    if len(_sys.argv) < 2 or _sys.argv[1] not in COMMANDS:
        _sys.exit(__doc__)
    COMMANDS[_sys.argv[1]](_sys.argv[2:])
