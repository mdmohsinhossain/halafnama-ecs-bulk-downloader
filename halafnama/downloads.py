"""Choose output paths, download documents, and keep the resume manifest."""

import hashlib
import json
import logging
import os
import re
import time
import unicodedata
from collections import deque
from collections.abc import Iterable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import parse_qs, urlsplit

import requests
from unidecode import unidecode

from .discovery import Document, NamedID
from .ecs import ECSResponseError, open_session

logger = logging.getLogger(__name__)
CHUNK_SIZE = 64 * 1024
PDF_HEADER = b"%PDF-"
MAX_FILENAME_LENGTH = 180
MAX_FILENAME_BYTES = 240
WINDOWS_DEVICES = {"CON", "PRN", "AUX", "NUL"} | {
    f"{prefix}{n}" for prefix in ("COM", "LPT") for n in "123456789¹²³"
}


def _safe_name(name: str) -> str:
    name = name.replace("/", " ").replace("\\", " ")
    name = re.sub(r'[:*?"<>|\x00-\x1f]', "", name)
    name = " ".join(name.split()).strip(". ") or "file"
    if name.partition(".")[0].rstrip().upper() in WINDOWS_DEVICES:
        return f"_{name}"
    return name


def _folder(item: NamedID, missing: str, english_folders: bool) -> str:
    identifier, label = item
    if not identifier:
        return missing
    identifier = _safe_name(str(identifier))
    if english_folders and label:
        text = unidecode(str(label)).lower()
        slug = re.sub(r"[^a-z0-9\s-]", "", text)
        slug = re.sub(r"[-\s]+", "-", slug).strip("-")
        if slug:
            return f"{identifier}_{slug[:150]}"
    text = unidecode(str(label or identifier)).lower().replace("_", " ")
    slug = re.sub(r"[^a-z0-9\s-]", "", text)
    slug = re.sub(r"[-\s]+", "-", slug).strip("-")[:100]
    return f"{identifier}_{slug}" if slug else identifier


def _filename_with_suffix(filename: str, suffix: str = "") -> str:
    path = Path(filename)
    extension = path.suffix[:20]
    limit = MAX_FILENAME_LENGTH - len(extension) - len(suffix)
    budget = MAX_FILENAME_BYTES - len((suffix + extension).encode("utf-8"))
    stem = path.stem[:limit].encode("utf-8")[:budget].decode("utf-8", errors="ignore")
    return f"{stem.rstrip('. ')}{suffix}{extension}"


def _document_path(
    document: Document, output: Path, english_folders: bool, english_filenames: bool
) -> Path:
    filename = document.filename
    candidate = document.candidate_name
    if english_filenames:
        filename = unidecode(filename)
        candidate = unidecode(candidate) if candidate else None
    filename = _safe_name(filename)
    if candidate:
        filename = f"{_safe_name(candidate)[:100]} - {filename}"
    return output.joinpath(
        _folder(document.election_type, "unknown", english_folders),
        _folder(document.election, "unknown", english_folders),
        _folder(document.candidate_type, "unknown", english_folders),
        _folder(document.district, "unknown", english_folders),
        _folder(document.constituency, "all", english_folders),
        _folder(document.status, "all", english_folders),
        filename,
    )


def _load_manifest(path: Path) -> dict[str, dict]:
    try:
        with path.open(encoding="utf-8") as source:
            manifest = json.load(source)
    except FileNotFoundError:
        return {}
    except ValueError as error:
        raise ValueError(f"Could not read manifest {path}: {error}") from error
    if not isinstance(manifest, dict) or any(
        not isinstance(entry, dict) for entry in manifest.values()
    ):
        raise ValueError(f"Expected an object with document records in {path}")
    return manifest


@contextmanager
def _atomic_writer(path: Path, *, mode: str = "wb", encoding: str | None = None):
    temp_path = None
    try:
        with NamedTemporaryFile(
            mode=mode,
            encoding=encoding,
            dir=path.parent,
            prefix=".halafnama-",
            suffix=".part",
            delete=False,
        ) as temp:
            temp_path = Path(temp.name)
            yield temp
        temp_path.replace(path)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def _save_manifest(path: Path, manifest: dict[str, dict]) -> None:
    with _atomic_writer(path, mode="w", encoding="utf-8") as destination:
        json.dump(manifest, destination, ensure_ascii=False, indent=2)
        destination.write("\n")


def _matches_checksum(path: Path, entry: dict) -> bool:
    checksum = entry.get("sha256")
    if not checksum or not path.is_file():
        return False
    digest = hashlib.sha256()
    with path.open("rb") as source:
        header = source.read(len(PDF_HEADER))
        if header != PDF_HEADER:
            return False
        digest.update(header)
        for chunk in iter(lambda: source.read(CHUNK_SIZE), b""):
            digest.update(chunk)
    return digest.hexdigest() == checksum


def _document_key(url: str) -> tuple[str, str]:
    # The old and current portals put the same storage path in the document URL.
    source = urlsplit(url)
    path = parse_qs(source.query).get("path", [url])[0]
    return source.netloc, path


def _path_key(path: Path) -> str:
    # A lexical key stays stable while workers create directories and files.
    name = os.path.abspath(path)
    if os.name == "nt":
        if name.startswith("\\\\?\\UNC\\"):
            name = "\\\\" + name[8:]
        elif name.startswith("\\\\?\\"):
            name = name[4:]
    return unicodedata.normalize("NFC", name).casefold()


def _recorded_paths(entry: dict) -> set[str]:
    paths = entry.get("saved_paths")
    values = paths if isinstance(paths, list) else []
    return {
        path
        for path in [entry.get("saved_path"), *values]
        if isinstance(path, str) and path
    }


def _plan_downloads(
    documents: Iterable[Document],
    output: Path,
    manifest: dict[str, dict],
    english_folders: bool,
    english_filenames: bool,
) -> Iterator[tuple[str, Path, dict]]:
    owners = {
        _path_key(Path(path)): _document_key(url)
        for url, entry in manifest.items()
        for path in _recorded_paths(entry)
    }
    by_source = {
        _document_key(url): entry
        for url, entry in manifest.items()
        if entry.get("sha256")
    }
    legacy = {
        _document_key(url): entry
        for url, entry in manifest.items()
        if urlsplit(url).path == "/candidate/document" and entry.get("sha256")
    }
    scheduled = set()
    for document in documents:
        url = document.url
        source = _document_key(url)
        entry = manifest.get(url) or by_source.get(source, {})
        path = _document_path(document, output, english_folders, english_filenames)
        destination = path.with_name(_filename_with_suffix(path.name))
        previous_entry = legacy.get(source, {})
        previous_path = previous_entry.get("saved_path")
        if isinstance(previous_path, str):
            previous = Path(previous_path)
            if (
                previous.name != destination.name
                and _path_key(previous.parent) == _path_key(destination.parent)
                and previous.name.isascii() == destination.name.isascii()
                and _matches_checksum(previous, previous_entry)
            ):
                destination = path.with_name(previous.name)
        url_hash = hashlib.sha256(url.encode("utf-8")).hexdigest()[:12]
        suffix = f"-{url_hash}"
        counter = 1
        while True:
            key = _path_key(destination)
            owner = owners.get(key)
            if owner == source or (
                owner is None
                and (not destination.exists() or _matches_checksum(destination, entry))
            ):
                break
            destination = path.with_name(_filename_with_suffix(path.name, suffix))
            counter += 1
            suffix = f"-{url_hash}-{counter}"
        if key not in scheduled:
            owners[key] = source
            scheduled.add(key)
            yield url, destination, entry


def _receive_file(session: requests.Session, url: str, destination: Path) -> str:
    digest = hashlib.sha256()
    with session.get(url, stream=True, timeout=120) as response:
        response.raise_for_status()
        if response.status_code != 200:
            raise requests.HTTPError(f"HTTP {response.status_code}", response=response)
        chunks = response.iter_content(CHUNK_SIZE)
        prefix = bytearray()
        for chunk in chunks:
            prefix.extend(chunk)
            if len(prefix) >= len(PDF_HEADER):
                break
        if not prefix.startswith(PDF_HEADER):
            raise requests.HTTPError("Response is not a PDF", response=response)
        with _atomic_writer(destination) as output:
            output.write(prefix)
            digest.update(prefix)
            for chunk in chunks:
                output.write(chunk)
                digest.update(chunk)
    return digest.hexdigest()


def _download(url: str, destination: Path, entry: dict, attempts: int) -> dict:
    try:
        if _matches_checksum(destination, entry):
            logger.info("Already verified: %s", destination)
            return {
                **entry,
                "url": url,
                "filename": destination.name,
                "status": "ok",
                "saved_path": str(destination),
            }
        destination.parent.mkdir(parents=True, exist_ok=True)
        with open_session() as session:
            for attempt in range(1, attempts + 1):
                try:
                    checksum = _receive_file(session, url, destination)
                except requests.RequestException as error:
                    if attempt == attempts:
                        raise
                    logger.warning(
                        "Attempt %d/%d failed for %s: %s", attempt, attempts, url, error
                    )
                    time.sleep(min(2 ** min(attempt, 5), 30))
                    continue
                logger.info("Saved: %s", destination)
                return {
                    "url": url,
                    "saved_path": str(destination),
                    "filename": destination.name,
                    "sha256": checksum,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "status": "ok",
                }
    except (OSError, requests.RequestException) as error:
        logger.error("Download failed for %s: %s", url, error)
        return {
            "url": url,
            "saved_path": str(destination),
            "status": "failed",
            "error": str(error),
        }
    raise ValueError("Download attempts must be at least 1")


def _download_results(
    plans: Iterable[tuple[str, Path, dict]],
    concurrency: int,
    delay: float,
    attempts: int,
) -> Iterator[tuple[str, dict]]:
    pending: deque[tuple[str, Future[dict]]] = deque()
    discovery_error = None
    with ThreadPoolExecutor(max_workers=concurrency) as executor:
        try:
            for url, destination, entry in plans:
                future = executor.submit(_download, url, destination, entry, attempts)
                pending.append((url, future))
                if len(pending) >= 2 * concurrency:
                    finished_url, future = pending[0]
                    result = future.result()
                    pending.popleft()
                    yield finished_url, result
                if delay:
                    time.sleep(delay)
        except KeyboardInterrupt as error:
            logger.info("Finishing in-flight downloads before stopping.")
            discovery_error = error
        except (requests.RequestException, ECSResponseError, OSError) as error:
            discovery_error = error
        for url, future in pending:
            yield url, future.result()
    if discovery_error:
        raise discovery_error


def _reserve_paths(
    plans: Iterable[tuple[str, Path, dict]],
    manifest_path: Path,
    manifest: dict[str, dict],
) -> Iterator[tuple[str, Path, dict]]:
    for url, path, entry in plans:
        previous = manifest.get(url, {})
        recorded = _recorded_paths(previous)
        if str(path) not in recorded:
            # A later run can repair this path even if publishing its checksum fails.
            reservation = {
                "url": url,
                "status": "pending",
                **previous,
                "saved_paths": sorted(recorded | {str(path)}),
            }
            manifest_path.parent.mkdir(parents=True, exist_ok=True)
            _save_manifest(manifest_path, {**manifest, url: reservation})
            manifest[url] = reservation
        yield url, path, entry


def run_downloads(
    documents: Iterable[Document],
    output: Path,
    *,
    dry_run: bool,
    english_folders: bool,
    english_filenames: bool,
    concurrency: int,
    delay: float,
    attempts: int,
) -> int:
    output = output.resolve()
    manifest_path = output / "manifest.json"
    manifest = _load_manifest(manifest_path)
    plans = _plan_downloads(
        documents, output, manifest, english_folders, english_filenames
    )
    if dry_run:
        count = 0
        for url, destination, _ in plans:
            print(f"Would download: {url} -> {destination}")
            count += 1
        logger.info("%d document path(s) found", count)
        return 0

    succeeded = failed = 0
    reserved = _reserve_paths(plans, manifest_path, manifest)
    for url, entry in _download_results(reserved, concurrency, delay, attempts):
        previous = manifest.get(url, {})
        paths = _recorded_paths(previous) | _recorded_paths(entry)
        if entry["status"] == "ok":
            succeeded += 1
        else:
            failed += 1
            if previous.get("status") == "ok":
                for path in sorted(_recorded_paths(previous)):
                    if _matches_checksum(Path(path), previous):
                        entry = {
                            **previous,
                            "saved_path": path,
                            "filename": Path(path).name,
                        }
                        break
        if paths:
            entry["saved_paths"] = sorted(paths)
        if previous != entry:
            manifest[url] = entry
            output.mkdir(parents=True, exist_ok=True)
            _save_manifest(manifest_path, manifest)
    logger.info("%d verified or saved, %d failed", succeeded, failed)
    return int(failed > 0)
