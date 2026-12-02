# Maintainer guide

| Path | Role |
| --- | --- |
| `ecs_downloader.py` | Downloader entry point |
| `halafnama/cli.py` | Command-line arguments and exit codes |
| `halafnama/ecs.py` | ECS endpoints and response parsing |
| `halafnama/discovery.py` | Election filters and candidate document IDs |
| `halafnama/downloads.py` | Paths, downloads, checksums, and the resume manifest |
| `scripts/generate_index.py` | Generate the Markdown and CSV ID indexes |
| `tests/` | Offline fixtures and regression tests |

## Run the checks

Use the same Python environment you set up for the downloader.

```sh
python -m pip install pytest
python -m pytest
python ecs_downloader.py --help
python scripts/generate_index.py --help
```

The tests replace ECS responses with fixtures. They exercise the CLI without
contacting the site or writing to the default output directory.
GitHub Actions runs the suite on Ubuntu and Windows with Python 3.10 and 3.13.

## Refresh the index

```sh
python scripts/generate_index.py --out current-index
```

The generator queries the public ECS search API. The checked-in index records the
IDs from the earlier portal. Some IDs have changed. Use a separate output
directory to compare a fresh index with the checked-in Markdown and CSV files.

## Download data

`ecs_downloads/manifest.json` is a checked-in snapshot from an earlier run.
Use `--out` with a different directory for local download experiments to keep
the snapshot diff clean.
