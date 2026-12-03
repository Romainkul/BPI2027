# BPI Challenge 2027: object-centric event logs of Camunda Modeler and Kubernetes

This repository holds the BPI Challenge 2027 datasets and the code that builds them: object-centric event logs of two public GitHub repositories, [`camunda/camunda-modeler`](https://github.com/camunda/camunda-modeler) and [`kubernetes/enhancements`](https://github.com/kubernetes/enhancements). Both are extracted with [PyStack’t](https://lienbosmans.github.io/pystackt/), with changes for richer events, a fully loadable OCEL export and a faster extraction, and delivered in OCEL 2.0 and as PyStack’t's DuckDB tables.

- [`CHALLENGE_DRAFT.md`](CHALLENGE_DRAFT.md): the draft call, with the questions and the prediction protocol.
- [`RELEASE.md`](RELEASE.md): how the Camunda Modeler log was extracted, what its two variants hold, every leak the leak-safe variant removes, and how it was all checked.

| Log | Folder | State |
|---|---|---|
| Camunda Modeler | `modeler/` | Built: its [README](modeler/release/README.md) and [data dictionary](modeler/release/DATA_DICTIONARY.md) |
| Kubernetes enhancements | `kubernetes/` | Being extracted; it will follow the same layout |

## Layout

| Path | Contents |
|---|---|
| `<log>/release/` | The dataset as people will download it: `full/` and `leak-safe/`, each a PyStack’t DuckDB file and its OCEL 2.0 export (the full variant keeps every field and a PromG export; the leak-safe one removes every field that shows something before it was known, numbers events and objects in time order, and holds `split/`, the training and test logs by the split of Weytjens and De Weerdt); each variant's `tables/` keyed to its own ids (work items, bots, dated relations and links) and shared `tables/` (coverage, leak-prone fields); `DATA_DICTIONARY.md`, a README with provenance, reuse terms and tested loading examples, `deposit.json` and `SHA256SUMS` |
| `<log>/data/` | The extraction the release is built from. `events.duckdb`: PyStack’t's native tables. `ocel.sqlite`: the OCEL 2.0 export. `source.json.gz`: the GitHub payloads it was built from. `inventory.json.gz`: all issues and PRs, open and closed. `manifest.json`: the extraction run and the build (PyStack’t code and options). `logs/`. |
| `scripts/` | From a GitHub repository to the release package (below) |
| `repos/` | Git submodule: PyStack’t (installed editable; branch `extraction-speed-and-richer-events` of the fork [`Romainkul/pystackt`](https://github.com/Romainkul/pystackt/tree/extraction-speed-and-richer-events); `upstream` is `LienBosmans/pystackt`) |

The data files are stored with Git LFS (`*.duckdb`, `*.sqlite`, `*.json.gz` and the release's CSVs; see `.gitattributes`). Run `git lfs install` once after cloning.

## Scripts

The scripts extract any public GitHub repository with PyStack’t, check the log, and build a release in two variants with training and test logs. `scripts/run.py` does it in one command: it builds the event log (live, with push records unless `--no-push-records`; offline from the ledger; or an existing folder), takes the inventory (live), validates the log, then builds the two variants, splits the leak-safe one and completes the package (steps `log`, `inventory`, `validate`, `variants`, `split`, `package`).

```powershell
$py = ".\.venv\Scripts\python.exe"; $pm = "<python with pm4py==2.7.11.12>"   # Python 3.12, requirements.txt + editable repos/pystackt
# the Camunda Modeler package from its extraction (offline, about 4 minutes)
& $py -B scripts/run.py modeler/data --mode existing --pm-python $pm
# another repository, extracted live in every state
& $py -B scripts/run.py kubernetes/data --mode live --repo kubernetes/enhancements --include-open --name kubernetes --release kubernetes/release --results kubernetes/results --pm-python $pm
```

`--mode live` extracts anew (about 2 hours for the Modeler), `--mode rebuild` replays the ledger with the current PyStack’t (about 10 minutes), and `--steps "name;name"` reruns chosen steps. The run's log and the check results go to `--results` (not tracked). Live steps read a GitHub token from `GITHUB_TOKEN` or the GitHub CLI login and never write it to disk. Every script lowers its own priority to idle (Windows) and uses one thread for NumPy and DuckDB, so it can share the machine with CPU-bound jobs; steps that need PM4Py run in the Python given with `--pm-python`. Scripts with several commands list them when run without arguments.

The texts that `release.py package` writes into a package (README, data dictionary, deposit metadata) still describe the Camunda Modeler build; they must be adapted before another repository is packaged.

| Script | Purpose |
|---|---|
| `extraction/extract.py` (**live**) | `log`: PyStack’t's `get_github_log` from `repos/pystackt` into one folder. It writes `events.duckdb`, `ocel.sqlite`, the ledger of every GitHub payload (`source.json.gz`) and a manifest with the exact PyStack’t code. `--include-open` extracts the items in every state, not only closed ones; `--prefetch-workers` turns on PyStack’t's optional timeline prefetch. `inventory`: the all-state header inventory (one request per 100 items), which shows what a closed-only log misses. |
| `extraction/rebuild.py` | Rebuilds `events.duckdb` and `ocel.sqlite` offline from the ledger with the current PyStack’t, and records provenance in the manifest. It also holds the ledger capture and replay that `extract.py` uses. |
| `release/validate.py` | `all` runs, in order: integrity and reconciliation with the ledger; the live audit (unless `--offline`); PM4Py's OCEL 2.0 checks (`ocel`); the history check (`history`: the dated history of relations rebuilt from the OCEL events). `audit` (**live**) re-fetches a stratified 30-item sample; `checks` (**live**) measures the review undercount and checks the outcome labels. |
| `release/leaksafe.py` | The two variants, built in the DuckDB file and then exported with PyStack’t: `full` (PyStack’t's output plus `author_history`) and `leak-safe` (every leak of [RELEASE.md §4](RELEASE.md#4-the-leaks-their-evidence-and-what-the-leak-safe-variant-does) removed, ids renumbered in time order and every table stored in id order). `audit`: every known leak in a release folder. |
| `release/split.py` | `split`: training and test logs by the unbiased split of Weytjens and De Weerdt (2022), made from the leak-safe variant, with pull requests as the default cases ([RELEASE.md §6](RELEASE.md#6-the-training-and-test-logs)). Checked with PM4Py and the leak audit; it fails on any failed check. `window`: the same cut for any period. |
| `release/release.py` | `variants`: builds both variants, checks the commit invariants, that the renumbering keeps the content, and that `export_to_ocel2` of each DuckDB file gives its OCEL file; writes each variant's dated relations; records the PyStack’t revision. `package`: everything around them (the PromG export of the full variant, the tables, `DATA_DICTIONARY.md` generated from the files, the README, deposit metadata, checksums), then the leak audit, PM4Py's checks and the loading examples in `examples/` on both variants. |
| `common.py`, `logdata.py` | Shared: idle priority and one thread, the DuckDB retry, which accounts are automated, the token lookup and the step runner; loading a log for validation (an extraction folder, or a release variant with `--extraction`, the folder it was built from). |
