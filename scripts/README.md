# Scripts: from a GitHub repository to an object-centric event log and its release

These scripts extract any public GitHub repository with PyStack’t, check the log, and build a release in two variants with training and test logs. Their defaults build the Camunda Modeler log; `--repo owner/name` and the folder options build another. Every script lowers its own priority to idle (Windows) and uses one thread for NumPy and DuckDB, so it can share the machine with CPU-bound jobs. Run them from the repository root with the study environment (`.venv`). Steps that need PM4Py run in the Python given with `--pm-python`.

`run.py` goes from GitHub to the release package in one command. It builds the event log (live, with push records unless `--no-push-records`; offline from the ledger; or an existing folder), takes the inventory (live), validates it, then builds the two variants, splits the leak-safe one and completes the package (steps `log`, `inventory`, `validate`, `variants`, `split`, `package`).

```
python -B scripts/run.py modeler/data --mode existing --pm-python <python with PM4Py>
python -B scripts/run.py kubernetes/data --mode live --repo kubernetes/enhancements --include-open --name kubernetes --release kubernetes/release --results kubernetes/results --pm-python <python with PM4Py>
```

`--steps "name;name"` reruns chosen steps. The run's log and the check results go to `--results` (not tracked). Scripts with several commands show them with `python -B scripts/<folder>/<script>.py` and no arguments. Steps marked **live** call GitHub. They read a token from `GITHUB_TOKEN` or the GitHub CLI login and never write it to disk.

The texts that `release.py package` writes into the package (README, data dictionary, deposit metadata) still describe the Camunda Modeler build; they must be adapted before another repository is packaged.

## `extraction/`: from GitHub to a log

| Script | Purpose |
|---|---|
| `extract.py` (**live**) | `log`: PyStack’t's `get_github_log` from `repos/pystackt` into one folder. It writes `events.duckdb`, `ocel.sqlite`, the ledger of every GitHub payload (`source.json.gz`) and a manifest with the exact PyStack’t code. `--include-open` extracts the items in every state, not only closed ones; `--prefetch-workers` turns on PyStack’t's optional timeline prefetch. `inventory`: the all-state header inventory (one request per 100 items), which shows what a closed-only log misses. |
| `rebuild.py` | Rebuilds `events.duckdb` and `ocel.sqlite` offline from the ledger with the current PyStack’t, and records provenance in the manifest. It also holds the ledger capture and replay that `extract.py` uses. |

## `release/`: what is shipped

| Script | Purpose |
|---|---|
| `validate.py` | `all` runs, in order: integrity and reconciliation with the ledger; the live audit (unless `--offline`); PM4Py's OCEL 2.0 checks (`ocel`, in the PM4Py Python); the history check (`history`: the dated history of relations rebuilt from the OCEL events). `audit` (**live**) re-fetches a stratified 30-item sample; `checks` (**live**) measures the review undercount and checks the outcome labels. |
| `leaksafe.py` | The two variants of the release, built in the DuckDB file and then exported with PyStack't: `full` (PyStack't's output plus `author_history`) and `leak-safe` (no `author_association`; no `committed` events, the commits of a merged pull request linked from its merge and those of pull requests never merged left out; only relations that hold from the start; no survival links to commits; titles only with their history; no values of other repositories' items at extraction; no branch updates made while the pull request was closed; no cross-references by items of the repository that are not in the log; no reviews dismissed later; ids renumbered in time order, because PyStack't's ids reveal how much happens to each item, and every table stored in id order). The module docstring numbers these fixes. `audit`: every known leak in a release folder. |
| `split.py` | `split`: training and test logs by the unbiased split of Weytjens and De Weerdt (2022), made from the leak-safe variant, with pull requests as the default cases. Each log holds only its own events, object links and the object-to-object relations active in its period; commits are timed at their first link in the log (a merge), and the schema names only the types and attributes with data in the log. Items without a `closed` event are listed, not used as cases. Checked with PM4Py and the leak audit; it fails on any failed check. `window`: the same cut for any period. |
| `release.py` | `variants`: builds both variants (`leaksafe.py`), checks the commit invariants, that the renumbering keeps the content, and that `export_to_ocel2` of each DuckDB file gives its OCEL file; writes each variant's dated relations (the leak-safe one with the history of every relation, keyed to its ids); records the PyStack't revision. `package`: everything around them (the PromG export of the full variant, each variant's `tables/` keyed to its ids, the shared `tables/`, `DATA_DICTIONARY.md` generated from the files, the README, deposit metadata, checksums), then the leak audit, PM4Py's checks and the loading examples in `examples/` on both variants. |

## Shared

`common.py` holds idle priority and one thread, the DuckDB retry, which accounts are automated, the token lookup, and the step runner. `logdata.py` loads a log for validation: an extraction folder (`events.duckdb`) or a release variant (`<name>.duckdb` and `<name>.ocel.sqlite`); a variant needs `--extraction`, the folder it was built from, for the item headers and the listing of open items.
