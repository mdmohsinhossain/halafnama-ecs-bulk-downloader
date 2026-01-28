# Halafnama — ECS Candidate Document Bulk Downloader

This repository contains a single CLI script that enumerates candidate pages on the ECS site and downloads candidate documents to a structured, resumable directory.


## Why this project exists

This project started as a hobby effort to make it easy to archive and analyze public candidate documents from the ECS site (original site: http://103.183.38.66), mainly focusing on the 13th National Parliament Election. Key motivations:

- The official site exposes documents via AJAX endpoints but does not provide a bulk-export — this tool automates that process. 💡
- It provides a reproducible, resume-capable download layout with a manifest (SHA256 + timestamps) so researchers and journalists can verify and reuse the data. 🔐
- Made to be small and pragmatic: a single CLI script that anyone can run locally without special infrastructure. ⚙️

If these goals are useful to you, feel free to fork, improve, or adopt the project — you're welcome to take over maintenance.


## Installation

1. Install Python 3.10+ (3.11 recommended).
2. Create and activate a virtual environment:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1    # PowerShell
# or
.venv\Scripts\activate        # cmd / bash
```

3. Upgrade pip and install dependencies:

```bash
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

4. Run tests (optional):

```bash
python -m pytest
```

Notes:
- On Windows PowerShell long commands may need to be entered on a single line or escaped with a backtick (`).
- If your system prefers ASCII filenames, run with `--english-filenames` to transliterate file names.
- Start with `--dry-run` to preview paths before performing real downloads.

## Quick usage

See the **Examples** section below for common scenarios.


**Find IDs:** Use `docs/elections_index.md` or `docs/elections_index.csv` to look up the correct `election_id`, `zilla_id` and `constituency_id` that you want to download. The `candidate_types` column lists candidate-type IDs (use `--candidate-type-id` to filter). Status codes are: `18` = submitted, `12` = valid, `11` = final — pass `--status-id <id>` to target a specific status. Regenerate the index if needed with:

```bash
python scripts/generate_index.py --out docs --verbose
```

## Examples


- Dry-run (preview only; nothing saved):

```bash
python ecs_downloader.py --out ./ecs_downloads --election-id 478 --zilla-id 13 --constituency-id 260 --dry-run --english-folders --verbose
```

- Download all candidate documents for Chandpur constituency (260) — saves files and updates the manifest:

```bash
python ecs_downloader.py --out ./ecs_downloads --election-id 478 --zilla-id 13 --constituency-id 260 --concurrency 4 --retries 3 --english-folders --verbose
```

## How to use these IDs
Example: Download all documents for a single constituency:
```
python ecs_downloader.py --election-id <election_id> --zilla-id <zilla_id> --constituency-id <constituency_id> --out ./ecs_downloads --concurrency 4
```

### Status codes
The site uses numeric `status_id` values to indicate the document status. Common values and meanings are:

- `18` — দাখিলকৃত (submitted)
- `12` — বৈধ (valid)
- `11` — চূড়ান্ত (final)

Use `--status-id <id>` with `ecs_downloader.py` to select documents with the corresponding status.

- Download only final (`status_id=11`) documents for candidate type `1` in Chandpur (useful to target a specific document set):

```bash
python ecs_downloader.py --out ./ecs_downloads --election-id 478 --zilla-id 13 --constituency-id 260 --candidate-type-id 1 --status-id 11 --concurrency 4 --retries 3 --verbose
```

- Same, but transliterate filenames to ASCII (useful on systems that prefer ASCII filenames):

```bash
python ecs_downloader.py --out ./ecs_downloads --election-id 478 --zilla-id 13 --constituency-id 260 --concurrency 4 --retries 3 --english-folders --english-filenames --verbose
```

- Download an entire election (all districts & constituencies):

```bash
python ecs_downloader.py --out ./ecs_downloads --election-id 478 --concurrency 8 --retries 3 --verbose
```

**Notes & tips**

- Always start with `--dry-run` to preview files and target paths before downloading. ✅
- Manifest: after a real run, check `./ecs_downloads/manifest.json` — each entry contains the saved path, SHA256, timestamp, and HTTP status for the source URL.
- Example saved file path (real run, Bengali filenames):

```
ecs_downloads/1_national-parliament/478_tryyodsh-jaatiiyy-snsd-nirbaacn/1_snsd-sdsy/13_caandpur/260_caandpur-1/all/আনিছুর রহমান_হলফনামা.pdf
```

- Be polite: reduce `--concurrency` or add `--delay` (seconds) to lower load on the host when doing large runs.


Notes

- `src/` contains site assets (JS/HTML) used to understand the site's AJAX endpoints. Keep it — it documents the site structure we rely on.
- The project keeps a single canonical command: `ecs_downloader.py` (no duplicates).

Files of interest

- `ecs_downloader.py` — main script (entry point)
- `requirements.txt` — dependencies
- `ecs_downloads/manifest.json` — manifest (created after running the script)

Documentation

- An index of available elections, zillas (districts) and constituencies has been generated at `docs/elections_index.md`. It includes candidate-type IDs and names.
- A CSV export is available at `docs/elections_index.csv` for quick programmatic lookup.
- Regenerate both files with:

```bash
python scripts/generate_index.py --out docs --verbose
```
If you prefer a different layout or a console entrypoint, tell me and I can add packaging files (pyproject + entry point).

## Credits

- [Md Mohsin Hossain](https://mdmohsinhossain.github.io)


## Maintenance status

**Status:** Hobby / Unmaintained — I do **not** actively maintain this project.

If you'd like to contribute, improve, or take over maintenance, please fork the repository, submit a pull request, or open an issue to discuss transfer of maintainership. Credit: **Md Mohsin Hossain** — https://mdmohsinhossain.github.io

# JUSTICE FOR HADI 🔁