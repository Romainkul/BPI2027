"""From GitHub to the release package in one command, one process at a time (idle priority, one thread):

  1. log        the event log with PyStack't (repos/pystackt): live into a new folder (--mode live, needs a token),
                offline from the folder's ledger of GitHub payloads (--mode rebuild), or the folder as it is
                (--mode existing);
  2. inventory  the all-state header inventory of issues and pull requests (live mode only);
  3. validate   integrity, PM4Py's OCEL 2.0 checks and the history check (and the live audit in live mode);
  4. variants   the two variants of the log, each a Stack't DuckDB file and its OCEL 2.0 export: full/ (PyStack't's
                output with author_history) and leak-safe/ (nothing shown before it was known); commit invariants and
                re-export checks;
  5. split      training and test logs from the leak-safe variant by the unbiased split of Weytjens and De Weerdt (2022);
  6. package    PromG export, tables (dated relations and links, leak-prone fields, work items, bots, coverage), the data
                dictionary, README, deposit metadata and checksums; then the leak audit, PM4Py's checks of both
                variants and the loading examples. A leak in a leak-safe file fails the run.

  python -B scripts/run.py modeler/data --mode existing --pm-python <python with pm4py==2.7.11.12>
  python -B scripts/run.py <new folder> --repo camunda/camunda-modeler --pm-python <...>

The package goes to --release (default modeler/release), check results to --results (default modeler/results), and
the run's log to <results>/logs/extraction.log. A live extraction records push records (`pushed` events from the
repository's activity record) and title histories; --no-push-records leaves the push records out, and --include-open
extracts the open items too. The token is read from GITHUB_TOKEN or the GitHub CLI login and is never written to
disk.
"""
import argparse
from pathlib import Path

from common import background_resources, run_steps


def steps(a):
    folder, R = Path(a.folder), Path(a.results)
    log = {"live": [("log", ["extraction/extract.py", "log", a.repo, "--out", folder, "--limit", a.limit,
                             "--prefetch-workers", a.prefetch_workers, *(["--no-push-records"] if a.no_push_records else []),
                             *(["--include-open"] if a.include_open else [])]),
                    ("inventory", ["extraction/extract.py", "inventory", a.repo, "--out", folder / "inventory.json.gz"])],
           "rebuild": [("log", ["extraction/rebuild.py", folder])],
           "existing": []}[a.mode]
    pm = ["--pm-python", a.pm_python] if a.pm_python else []
    safe = Path(a.release) / "leak-safe"
    return log + [
        ("validate", ["release/validate.py", "all", folder, "--out", R / "validation", *pm, *([] if a.mode == "live" else ["--offline"])]),
        ("variants", ["release/release.py", "variants", folder, "--out", a.release, "--name", a.name,
                      "--summary", R / "release" / "variants.json"]),
        ("split", ["release/split.py", "split", folder, "--log-dir", safe, "--log-name", a.name, "--out", safe / "split",
                   "--summary", R / "release" / "split.json", *pm]),
        ("package", ["release/release.py", "package", folder, "--out", a.release, "--name", a.name,
                     "--variants", R / "release" / "variants.json", *pm, "--check", R / "release" / "release-check.json"]),
    ]


if __name__ == "__main__":
    background_resources()
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("folder", help="extraction folder (new and empty in live mode)")
    p.add_argument("--mode", choices=["live", "rebuild", "existing"], default="live")
    p.add_argument("--repo", default="camunda/camunda-modeler")
    p.add_argument("--limit", type=int, default=0, help="live mode: the most recent items to extract; 0 extracts all")
    p.add_argument("--include-open", action="store_true", help="live mode: extract the items in every state, not only closed ones")
    p.add_argument("--prefetch-workers", type=int, default=0, help="live mode: PyStack't's optional timeline prefetch threads")
    p.add_argument("--no-push-records", action="store_true", help="live mode: leave out the pushed events from the activity record")
    p.add_argument("--name", default="modeler", help="file name stem of the package")
    p.add_argument("--release", default="modeler/release")
    p.add_argument("--results", default="modeler/results")
    p.add_argument("--pm-python", help="Python with PM4Py; without it the OCEL 2.0 checks are skipped")
    p.add_argument("--steps", help="run only these steps (names separated by ';')")
    a = p.parse_args()
    if a.mode == "live" and Path(a.folder).exists() and any(Path(a.folder).iterdir()):
        p.error(f"live mode writes a new extraction; {a.folder} is not empty")
    run_steps(steps(a), Path(a.results) / "logs" / "extraction.log", select=[x.strip() for x in a.steps.split(";")] if a.steps else None)
