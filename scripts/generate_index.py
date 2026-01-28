#!/usr/bin/env python3
# Author: Md Mohsin Hossain
# Website: https://mdmohsinhossain.github.io
"""Generate a Markdown index of election, zilla (district) and constituency IDs/names.

Usage example:
  python scripts/generate_index.py --out docs --verbose

The script uses the downloader's helper functions to query the remote endpoints and writes
`<out>/elections_index.md` with tables that map IDs to names for easy reference.
"""
import argparse
import logging
from pathlib import Path
import sys
import csv
from typing import List, Optional

# Ensure project root on path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import ecs_downloader as ed


def generate(out_dir: Path, election_types: Optional[List[int]] = None, verbose: bool = False, write_csv: bool = True, include_candidate_types: bool = True):
    out_dir.mkdir(parents=True, exist_ok=True)
    md_path = out_dir / "elections_index.md"
    csv_path = out_dir / "elections_index.csv"
    election_types = election_types or ed.ELECTION_TYPES

    lines = ["# Elections index\n", "This file lists available elections, zillas (districts) and constituencies with their IDs so you can supply CLI arguments to `ecs_downloader.py`.\n\n"]

    # Prepare CSV rows
    csv_rows = []

    for et in election_types:
        et_name = ed.ELECTION_TYPE_NAMES.get(et, "unknown")
        lines.append(f"## Election type {et} — {et_name}\n")
        # Fetch candidate types for this election type (if requested)
        candidate_type_map = ed.get_candidate_types_for(et) if include_candidate_types else {}
        if candidate_type_map:
            # add a small subsection listing candidate types
            lines.append("**Candidate types:**\n\n")
            for cid, cname in candidate_type_map.items():
                lines.append(f"- `{cid}`: {cname or ''}\n")
            lines.append("\n")
        lines.append("| election_id | election_name | zilla_id | zilla_name | constituency_id | constituency_name | candidate_types |\n")
        lines.append("|---|---|---|---|---|---|---|\n")
        elections = ed.get_elections_by_type(et)
        if not elections:
            lines.append("(no elections returned)\n\n")
            continue
        # Build a semicolon-separated candidate types string for CSV convenience
        candidate_types_str = "; ".join([f"{k}:{v}" for k, v in sorted(candidate_type_map.items(), key=lambda x: int(x[0]))]) if candidate_type_map else ""
        for e in elections:
            election_id = e.get("electionID")
            election_name = e.get("election_name")
            zillas = ed.get_zillas(election_id)
            if not zillas:
                # row without zillas
                lines.append(f"| {election_id} | {election_name or ''} |  |  |  |  | {candidate_types_str} |\n")
                csv_rows.append([et, et_name, election_id, election_name or '', '', '', '', candidate_types_str])
                continue
            for z in zillas:
                zilla_id = z.get("zillaID")
                zilla_name = z.get("zilla_name")
                constituencies = ed.get_constituencies(election_id, zilla_id)
                if not constituencies:
                    lines.append(f"| {election_id} | {election_name or ''} | {zilla_id} | {zilla_name or ''} |  |  | {candidate_types_str} |\n")
                    csv_rows.append([et, et_name, election_id, election_name or '', zilla_id, zilla_name or '', '', candidate_types_str])
                    continue
                for c in constituencies:
                    cid = c.get("constituencyID")
                    cname = c.get("constituency_name")
                    lines.append(f"| {election_id} | {election_name or ''} | {zilla_id} | {zilla_name or ''} | {cid} | {cname or ''} | {candidate_types_str} |\n")
                    csv_rows.append([et, et_name, election_id, election_name or '', zilla_id, zilla_name or '', cid, cname or '', candidate_types_str])
        lines.append("\n")

    # Add a short example how to use these IDs
    lines.append("## How to use these IDs\n")
    lines.append("Example: Download all documents for a single constituency:\n")
    lines.append("```\npython ecs_downloader.py --election-id <election_id> --zilla-id <zilla_id> --constituency-id <constituency_id> --out ./ecs_downloads --concurrency 4\n```")

    md_path.write_text("".join(lines), encoding="utf-8")
    if verbose:
        logging.info("Wrote %s", md_path)

    if write_csv:
        # determine headers and write CSV
        headers = ["election_type_id", "election_type_name", "election_id", "election_name", "zilla_id", "zilla_name", "constituency_id", "constituency_name", "candidate_types"]
        with open(csv_path, "w", newline='', encoding='utf-8') as csvfile:
            writer = csv.writer(csvfile)
            writer.writerow(headers)
            for row in csv_rows:
                # normalize row length to match headers
                if len(row) == 8:
                    # rows built with constituency present
                    writer.writerow(row)
                elif len(row) == 7:
                    writer.writerow(row + [''])
                else:
                    # pad short rows
                    writer.writerow(row + [''] * (len(headers) - len(row)))
        if verbose:
            logging.info("Wrote CSV %s", csv_path)

    return md_path, (csv_path if write_csv else None)


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument("--out", default="docs", help="Output directory for the markdown file")
    p.add_argument("--election-types", nargs='+', type=int, help="List of election types to include", default=None)
    p.add_argument("--verbose", action='store_true')
    args = p.parse_args()

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO)
    md = generate(Path(args.out), election_types=args.election_types, verbose=args.verbose)
    print("Generated", md)
