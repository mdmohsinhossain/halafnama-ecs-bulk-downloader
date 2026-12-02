# Halafnama

Download public candidate documents from the Bangladesh Election Commission's
ECS site. Halafnama organizes documents by election and area and uses SHA-256
checksums to resume downloads.

## Install

Clone or download this repository and open a terminal in its root. You need
Python 3.10 or later.

**Windows PowerShell**

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

**macOS or Linux**

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

In the commands below, use `.\.venv\Scripts\python.exe` on Windows or
`.venv/bin/python` on macOS or Linux in place of `python`, or activate the
virtual environment first.

## Try a download

Preview one constituency from the public ECS portal. The dry run lists URLs
and destination paths without saving files.

```sh
python ecs_downloader.py --election-type-id 1 --election-id 419 --zilla-id 19 --constituency-id 3 --out downloads --dry-run
```

Remove `--dry-run` to save the files in `downloads/`.

## Find election IDs

Generate an index to look up an election, district (`zilla_id`), and constituency.

```sh
python scripts/generate_index.py --election-types 1 --out current-index
```

This lists parliamentary elections. Omit `--election-types 1` for all supported
election types. The checked-in [Markdown](docs/elections_index.md) and
[CSV](docs/elections_index.csv) indexes are historical snapshots.

Omit `--constituency-id` to search a whole district, or omit both area filters
to search the election. Use `--candidate-type-id` to select a candidate type
from the index and `--status-id` to select a status.

| Status ID | ECS label | Meaning |
| --- | --- | --- |
| `18` | দাখিলকৃত | Submitted |
| `12` | বৈধ | Valid |
| `11` | চূড়ান্ত | Final |

Set `--out` to choose an output directory. Filenames keep their original script
by default. Use `--english-filenames` for ASCII filenames. Folder labels already
use ASCII transliteration. The `--english-folders` flag preserves the alternate
folder naming used by earlier runs.

Run `python ecs_downloader.py --help` for all options. The downloader uses one
worker by default. Increase `--delay` to pause longer between queued downloads.

## Output and resume

The default output directory is `ecs_downloads/` next to the script.
Within it, each document goes under
`election_type/election/candidate_type/district/constituency/status/`.
`manifest.json` is keyed by source URL. A successful entry records a checksum,
a UTC timestamp, and the paths used for that document. A failed entry records
the error.

Rerun the same command to resume. The downloader verifies existing files
against the manifest and skips matches. A document can appear under different
status folders when you search across statuses. Use a separate output directory
for each simultaneous run.

Press Ctrl+C to stop and rerun the command when ready. The downloader finishes
its in-flight work before exiting. If a run fails, add `--verbose` to see the
requests and errors. Look up IDs from the historical index in a fresh index if
they return no results. On Windows, try a shorter `--out` path if the
destination is too long.

## Project information

This is a hobby project without active maintenance. Issues and pull requests are
welcome. See the [maintainer guide](docs/MAINTAINER.md) for the code layout and
local checks, the [authors file](AUTHORS.md) for credit, and the [license](LICENSE)
for reuse terms.
