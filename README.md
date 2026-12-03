# BPI Challenge 2027: object-centric event logs of Camunda Modeler and Kubernetes

This repository holds the BPI Challenge 2027 datasets and the code that builds them. The datasets are object-centric event logs of two public GitHub repositories, [`camunda/camunda-modeler`](https://github.com/camunda/camunda-modeler) and [`kubernetes/enhancements`](https://github.com/kubernetes/enhancements), extracted with a changed version of [PyStack’t](https://lienbosmans.github.io/pystackt/) and delivered in OCEL 2.0 and as PyStack’t's DuckDB tables.

- [`CHALLENGE_DRAFT.md`](CHALLENGE_DRAFT.md) is the draft call, with the questions and the rules of the prediction task.
- [`RELEASE.md`](RELEASE.md) explains how the logs were extracted, what their two variants hold, every leak that the leak-safe variant removes, and how each claim was checked.

| Log | Folder | State |
|---|---|---|
| Camunda Modeler | `modeler/` | built: its [README](modeler/release/README.md) and [data dictionary](modeler/release/DATA_DICTIONARY.md) |
| Kubernetes enhancements | `kubernetes/` | being extracted, with the same layout |

## Layout

| Path | Contents |
|---|---|
| `<log>/release/` | The dataset as people download it. `full/` and `leak-safe/` each hold a PyStack’t DuckDB file and its OCEL 2.0 export. The full variant keeps every field and adds a PromG export. The leak-safe variant removes every field that shows something before it was known, numbers events and objects in time order, and holds `split/`, the training and test logs made by the split of Weytjens and De Weerdt. Each variant has `tables/` keyed to its own ids, and the package has `DATA_DICTIONARY.md`, a README with provenance, reuse terms and loading examples, `deposit.json` and `SHA256SUMS`. |
| `<log>/data/` | The extraction that the release is built from: `events.duckdb` (PyStack’t's tables), `ocel.sqlite` (their OCEL 2.0 export), `source.json.gz` (the GitHub payloads that PyStack’t read, with the fields it uses), `manifest.json` (the run, the PyStack’t code, the options and PyStack’t's summary) and `logs/`. |
| `scripts/` | The code from a GitHub repository to the release package, described below. |
| `repos/` | PyStack’t as a Git submodule, installed in editable mode: branch `extraction-speed-and-richer-events` of the fork [`Romainkul/pystackt`](https://github.com/Romainkul/pystackt/tree/extraction-speed-and-richer-events), whose `upstream` is `LienBosmans/pystackt`. |

The data files are stored with Git LFS (`*.duckdb`, `*.sqlite`, `*.json.gz` and the release's CSV files, as `.gitattributes` lists). Run `git lfs install` once after cloning.

## Scripts

The scripts extract a public GitHub repository with PyStack’t, check the log, and build a release in two variants with training and test logs. `scripts/run.py` runs the steps in order: `log` builds the event log, `validate` checks it, `variants` builds the two variants, `split` makes the training and test logs from the leak-safe variant, and `package` completes the release. The log is extracted live (every issue and pull request in any state, with the branch updates of GitHub's repository activity list), rebuilt offline from the recorded payloads, or taken as it is.

```powershell
$py = ".\.venv\Scripts\python.exe"; $pm = "<python with pm4py==2.7.11.12>"   # Python 3.12, requirements.txt + editable repos/pystackt
# a package from an extraction (offline)
& $py -B scripts/run.py modeler/data --mode existing --name modeler --release modeler/release --results modeler/results --pm-python $pm
# a repository extracted live
& $py -B scripts/run.py kubernetes/data --mode live --repo kubernetes/enhancements --name kubernetes --release kubernetes/release --results kubernetes/results --pm-python $pm
```

`--mode live` extracts anew, in about 2 hours per log. `--mode rebuild` replays the recorded payloads through the current PyStack’t in minutes, and `--steps "name;name"` reruns chosen steps. The log of the run and the check results go to `--results`, which is not tracked. The live steps read a GitHub token from `GITHUB_TOKEN` or from the GitHub CLI login and never write it to disk. Every script runs at idle priority (on Windows) with one thread for NumPy and DuckDB, so that it can share the machine with other jobs. The steps that need PM4Py run in the Python given with `--pm-python`. Scripts with several commands list them when run without arguments.

| Script | Purpose |
|---|---|
| `extraction/extract.py` (**live**) | Runs PyStack’t's `get_github_log` from `repos/pystackt` into a new folder, on every issue and pull request in any state, with the branch updates. It writes `events.duckdb`, `ocel.sqlite`, the recorded payloads (`source.json.gz`) and the manifest. |
| `extraction/rebuild.py` | Rebuilds `events.duckdb` and `ocel.sqlite` offline from the recorded payloads with the current PyStack’t, and records the code in the manifest. It also holds the recording and the replay that `extract.py` uses. The record keeps the fields of each GitHub response that PyStack’t reads, so that a replay gives the same tables. |
| `release/validate.py` | `all` runs `integrity` (the ids, references and times of the tables, their transfer into the OCEL file, and the log against the recorded payloads, item by item), `history` (the dated history of relations, rebuilt from the OCEL events) and, unless `--offline`, a live `audit` of a stratified sample of 30 items. The first two fail on any failed check. `ocel` runs PM4Py's OCEL 2.0 checks on one file, and `reviews` (**live**) counts the reviews that the timeline lacks. |
| `release/leaksafe.py` | Builds the two variants in the DuckDB file and exports them with PyStack’t: `full` is PyStack’t's output with `author_history` added, and `leak-safe` removes every leak of [RELEASE.md §4](RELEASE.md#4-the-leaks-their-evidence-and-what-the-leak-safe-variant-does), numbers all rows anew in time order and stores every table in id order. `audit` checks a release folder for every known leak. |
| `release/split.py` | `split` makes the training and test logs from the leak-safe variant by the unbiased split of Weytjens and De Weerdt (2022), with pull requests as cases ([RELEASE.md §6](RELEASE.md#6-the-training-and-test-logs)), and fails on any failed check. `window` cuts the log to any period in the same way. |
| `release/release.py` | `variants` builds both variants from an extraction in every state with branch updates, checks the commit links and that the renumbering keeps the content, and writes each variant's dated relations. `package` adds the PromG export, the tables, `DATA_DICTIONARY.md` (generated from the files), the package's README, the deposit metadata and the checksums. It then runs the leak audit and PM4Py's checks on the four OCEL files, and the loading examples in `examples/` on both variants. |
| `common.py`, `logdata.py` | Shared code. `common.py` holds idle priority and one thread, the retry of a locked DuckDB file, the event times of an OCEL file, which accounts are automated, the token lookup and the step runner. `logdata.py` reads a log into one trace per item. |
