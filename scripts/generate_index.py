#!/usr/bin/env python3
"""Generate Markdown and CSV indexes of the IDs used by the downloader."""

import argparse
import csv
import logging
import sys
from collections.abc import Iterable, Iterator
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory

import requests

# Direct invocation puts scripts/ on the import path. The package is at the root.
if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from halafnama.ecs import ELECTION_TYPE_NAMES, ELECTION_TYPES, ECSClient, open_session  # noqa: E402

logger = logging.getLogger(__name__)
COLUMNS = (
    "election_type_id",
    "election_type_name",
    "election_id",
    "election_name",
    "zilla_id",
    "zilla_name",
    "constituency_id",
    "constituency_name",
    "candidate_types",
)


def _index_rows(client: ECSClient, type_id: int) -> Iterator[tuple]:
    for election in client.elections(type_id):
        election_id = election.get("electionID")
        election_name = election.get("election_name")
        districts = client.districts(election_id)
        if not districts:
            yield election_id, election_name, "", "", "", ""
        for district in districts:
            district_id = district.get("zillaID")
            district_name = district.get("zilla_name")
            constituencies = client.constituencies(election_id, district_id)
            if not constituencies:
                yield election_id, election_name, district_id, district_name, "", ""
            for constituency in constituencies:
                yield (
                    election_id,
                    election_name,
                    district_id,
                    district_name,
                    constituency.get("constituencyID"),
                    constituency.get("constituency_name"),
                )


def _markdown_cell(value: object) -> str:
    text = str(value) if value is not None else ""
    return " ".join(text.splitlines()).replace("|", r"\|")


def _write_indexes(
    out_dir: Path, markdown: list[str], rows: list[tuple]
) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    markdown_path = out_dir / "elections_index.md"
    csv_path = out_dir / "elections_index.csv"
    with TemporaryDirectory(prefix=".index-", dir=out_dir) as directory:
        staging = Path(directory)
        draft_markdown = staging / markdown_path.name
        draft_csv = staging / csv_path.name
        draft_markdown.write_text("\n".join(markdown).rstrip() + "\n", encoding="utf-8")
        with draft_csv.open("w", encoding="utf-8", newline="") as output:
            writer = csv.writer(output)
            writer.writerow(COLUMNS)
            writer.writerows(rows)

        # Keep both old files until both replacements succeed.
        backups = {}
        replacements = ((draft_csv, csv_path), (draft_markdown, markdown_path))
        for _, target in replacements:
            if target.exists():
                backup = staging / f"{target.name}.bak"
                copyfile(target, backup)
                backups[target] = backup
        published = []
        try:
            for draft, target in replacements:
                draft.replace(target)
                published.append(target)
        except (OSError, KeyboardInterrupt):
            for target in published:
                backup = backups.get(target)
                if backup is None:
                    target.unlink()
                else:
                    backup.replace(target)
            raise
    return markdown_path, csv_path


def generate(
    client: ECSClient, out_dir: Path, election_types: Iterable[int] = ELECTION_TYPES
) -> tuple[Path, Path]:
    markdown = [
        "# Elections index\n",
        "Use these IDs with `ecs_downloader.py`. The same data is available "
        "in [elections_index.csv](elections_index.csv).\n",
    ]
    rows = []
    for type_id in election_types:
        type_name = ELECTION_TYPE_NAMES.get(type_id, "unknown")
        markdown.append(f"## Election type {type_id} — {type_name}\n")
        candidate_types = client.candidate_types(type_id)
        ordered_types = sorted(candidate_types.items(), key=lambda item: int(item[0]))
        candidate_labels = "; ".join(
            f"{key}:{name or ''}" for key, name in ordered_types
        )
        if ordered_types:
            markdown.append("**Candidate types**\n")
            markdown.extend(
                f"- `{key}` — {_markdown_cell(name)}" for key, name in ordered_types
            )
            markdown.append("")

        area_rows = list(_index_rows(client, type_id))
        if not area_rows:
            markdown.append("No elections returned.\n")
            continue
        markdown.append("| " + " | ".join(COLUMNS[2:]) + " |")
        markdown.append("|" + "---|" * len(COLUMNS[2:]))
        for area in area_rows:
            row = (*area, candidate_labels)
            rows.append((type_id, type_name, *row))
            markdown.append("| " + " | ".join(map(_markdown_cell, row)) + " |")
        markdown.append("")

    return _write_indexes(out_dir, markdown, rows)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("docs"),
        help="Output directory (default: docs)",
    )
    parser.add_argument("--election-types", nargs="+", type=int, default=ELECTION_TYPES)
    parser.add_argument("--verbose", action="store_true", help="Show debug logs")
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)s: %(message)s",
    )
    try:
        with open_session() as session:
            for path in generate(ECSClient(session), args.out, args.election_types):
                logger.info("Wrote %s", path)
    except KeyboardInterrupt:
        logger.info("Index generation interrupted.")
        return 130
    except (requests.RequestException, OSError, ValueError) as error:
        logger.error("%s", error)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
