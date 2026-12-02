"""Command-line interface for archiving documents."""

import argparse
import logging
import math
from pathlib import Path

import requests

from .discovery import STATUS_NAMES, Filters, discover_documents
from .downloads import run_downloads
from .ecs import ELECTION_TYPES, ECSClient, open_session

logger = logging.getLogger(__name__)
DEFAULT_OUTPUT = Path(__file__).resolve().parents[1] / "ecs_downloads"


def _positive_int(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return number


def _nonnegative_seconds(value: str) -> float:
    seconds = float(value)
    if not math.isfinite(seconds) or seconds < 0:
        raise argparse.ArgumentTypeError("must be finite and at least 0")
    return seconds


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out",
        type=Path,
        default=DEFAULT_OUTPUT,
        help="Output directory (default: ecs_downloads)",
    )
    parser.add_argument(
        "--election-type-id", nargs="+", type=int, default=ELECTION_TYPES
    )
    parser.add_argument("--election-id", help="Download one election")
    parser.add_argument("--zilla-id", help="Download one district")
    parser.add_argument("--constituency-id", help="Download one constituency")
    parser.add_argument("--candidate-type-id", help="Download one candidate type")
    parser.add_argument(
        "--status-id", choices=tuple(STATUS_NAMES), help="Download one status"
    )
    parser.add_argument(
        "--concurrency", type=_positive_int, default=1, help="Download workers"
    )
    parser.add_argument(
        "--delay",
        type=_nonnegative_seconds,
        default=0.2,
        help="Seconds between queued downloads (default: 0.2)",
    )
    parser.add_argument(
        "--retries",
        type=_positive_int,
        default=3,
        help="Maximum attempts per document (default: 3)",
    )
    parser.add_argument("--dry-run", action="store_true", help="Print URLs and paths")
    parser.add_argument(
        "--english-folders", action="store_true", help="Use longer ASCII folder labels"
    )
    parser.add_argument(
        "--english-filenames", action="store_true", help="Use ASCII filenames"
    )
    parser.add_argument("--verbose", action="store_true", help="Show debug logs")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)s: %(message)s",
    )
    filters = Filters(
        election=args.election_id,
        district=args.zilla_id,
        constituency=args.constituency_id,
        candidate_type=args.candidate_type_id,
        status=args.status_id,
    )
    try:
        with open_session() as session:
            documents = discover_documents(
                ECSClient(session), args.election_type_id, filters
            )
            return run_downloads(
                documents,
                args.out,
                dry_run=args.dry_run,
                english_folders=args.english_folders,
                english_filenames=args.english_filenames,
                concurrency=args.concurrency,
                delay=args.delay,
                attempts=args.retries,
            )
    except KeyboardInterrupt:
        logger.info("Interrupted. Run the same command to resume.")
        return 130
    except (requests.RequestException, OSError, ValueError) as error:
        logger.error("%s", error)
        return 1
