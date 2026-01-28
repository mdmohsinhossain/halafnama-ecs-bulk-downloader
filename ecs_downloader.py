#!/usr/bin/env python3
# Author: Md Mohsin Hossain
# Credit: Md Mohsin Hossain
# Website: https://mdmohsinhossain.github.io
import os
import sys
import time
import json
import argparse
import logging
import hashlib
from datetime import datetime, timezone
from urllib.parse import urljoin, urlparse, parse_qs, unquote
import requests
from bs4 import BeautifulSoup
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Optional

BASE = "http://103.183.38.66"
# Project-relative default download directory (keeps repository workspace tidy)
DEFAULT_DOWNLOAD_ROOT = Path(__file__).parent / "ecs_downloads"
DOWNLOAD_DIR = DEFAULT_DOWNLOAD_ROOT
DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
MANIFEST_PATH = DOWNLOAD_DIR / "manifest.json"

# Package version
__version__ = "0.1.0"

session = requests.Session()
session.headers.update({"User-Agent": "bulk-downloader/1.0 (+your-email@example.com)"})

ELECTION_TYPES = [1,2,3,4,5,9]  # from the page select options

# Human-readable election type labels (English-friendly)
ELECTION_TYPE_NAMES = {
    1: "national-parliament",
    2: "upazila",
    3: "union-parishad",
    4: "city-corporation",
    5: "municipality",
    6: "president",
    7: "by-election",
    8: "national-parliament-reserve-seat",
    9: "zilla-parishad",
}

# Status id -> label (as shown in the site select)
STATUS_NAMES = {
    "18": "দাখিলকৃত",
    "12": "বৈধ",
    "11": "চূড়ান্ত",
}

# Cache for candidate types per election type: { election_type_id: {id: name} }
CANDIDATE_TYPE_CACHE = {}

# Option to transliterate filenames too (kept False by default)
ENGLISH_FILENAMES = False

def get_elections_by_type(election_type_id):
    r = session.get(urljoin(BASE, "/election-settings/get-election-bytype"),
                    params={"election_typeID": election_type_id}, timeout=30)
    r.raise_for_status()
    return r.json().get("election_schedules", [])

def get_zillas(election_id):
    r = session.get(urljoin(BASE, "/election-settings/get-election-zilla"),
                    params={"electionID": election_id}, timeout=30)
    r.raise_for_status()
    return r.json().get("zillas", [])

def get_constituencies(election_id, zilla_id):
    r = session.get(urljoin(BASE, "/election/get-setting-constituency"),
                    params={"electionID": election_id, "zillaID": zilla_id}, timeout=30)
    r.raise_for_status()
    return r.json().get("constituencies", [])


def get_candidate_types_for(election_type_id):
    """Return mapping of candidate_type_id -> type_name for a given election_type_id.
    Caches the result to avoid repeated API calls.
    """
    if not election_type_id:
        return {}
    try:
        et = int(election_type_id)
    except Exception:
        return {}
    if et in CANDIDATE_TYPE_CACHE:
        return CANDIDATE_TYPE_CACHE[et]
    try:
        r = session.get(urljoin(BASE, "/get/candidate/type"), params={"election_typeID": et}, timeout=30)
        r.raise_for_status()
        data = r.json().get("candidate_types", [])
        mapping = {str(d.get("candidate_typeID")): d.get("type_name") for d in data if d.get("candidate_typeID")}
        CANDIDATE_TYPE_CACHE[et] = mapping
        return mapping
    except Exception:
        logging.exception("Failed to fetch candidate types for election type %s", election_type_id)
        return {}


def get_candidate_html(election_id, zilla_id, constituency_id=None, status_id=None, candidate_type=None, municipality_id=None, upazilla_id=None, ward_id=None):
    params = {"election_id": election_id, "zilla_id": zilla_id}
    if constituency_id:
        params["constituency_id"] = constituency_id
    if status_id:
        params["status_id"] = status_id
    if candidate_type:
        params["candidate_type"] = candidate_type
    if municipality_id:
        params["municipality_id"] = municipality_id
    if upazilla_id:
        params["upazilla_id"] = upazilla_id
    if ward_id:
        params["ward_id"] = ward_id
    r = session.get(urljoin(BASE, "/get/candidate/data"), params=params, timeout=60)
    r.raise_for_status()
    return r.text


def find_doc_links(html, context: dict):
    """Parse candidate rows and return list of metadata dicts for each document link.
    context should include election_type_id, election_id, candidate_type_id, zilla_id, constituency_id, status_id
    """
    soup = BeautifulSoup(html, "html.parser")
    metas = []
    for a in soup.select("a[href*='/candidate/document']"):
        href = a.get("href")
        if not href:
            continue
        url = urljoin(BASE, href)
        tr = a.find_parent('tr')
        candidate_name = None
        constituency_id = None
        status_id = context.get('status_id')
        if tr:
            tds = tr.find_all('td')
            # candidate name is usually in the second column based on the page table
            if len(tds) >= 2:
                candidate_name = tds[1].get_text(strip=True)
            elif len(tds) == 1:
                candidate_name = tds[0].get_text(strip=True)
            # try to detect constituency or status inside the row text
            text = tr.get_text(' ', strip=True)
            # basic heuristic to capture constituency_num if present (e.g., 'ঝালকাঠি-১')
            # leave constituency_id None unless provided by context or explicit attribute
        filename = get_filename_from_url(url)
        meta = {
            "url": url,
            "filename": filename,
            "candidate_name": candidate_name,
            "election_type_id": context.get("election_type_id"),
            "election_type_name": context.get("election_type_name"),
            "election_id": context.get("election_id"),
            "election_name": context.get("election_name"),
            "candidate_type_id": context.get("candidate_type_id"),
            "candidate_type_name": context.get("candidate_type_name"),
            "zilla_id": context.get("zilla_id"),
            "zilla_name": context.get("zilla_name"),
            "constituency_id": context.get("constituency_id"),
            "constituency_name": context.get("constituency_name"),
            "status_id": status_id,
            "status_name": context.get("status_name"),
        }
        metas.append(meta)
    # unique by url
    seen = set()
    unique = []
    for m in metas:
        if m['url'] in seen:
            continue
        seen.add(m['url'])
        unique.append(m)
    return unique


def get_filename_from_url(url):
    qs = parse_qs(urlparse(url).query)
    fname = qs.get("filename", [None])[0]
    if fname:
        return unquote(fname)
    # fallback
    return os.path.basename(urlparse(url).path) or "downloaded_file"


def safe_name(s: Optional[str]) -> str:
    import re
    if not s:
        return "file"
    s = str(s)
    s = s.replace('/', ' ').replace('\\', ' ')
    s = re.sub(r'[:*?"<>|]', '', s)
    s = re.sub(r'\s+', ' ', s).strip()
    return s


def slugify(s: Optional[str]) -> str:
    import re
    try:
        from unidecode import unidecode
    except Exception:
        # Fallback: remove non-word chars if unidecode is unavailable
        def unidecode(x):
            return x

    if not s:
        return "unknown"
    s = str(s)
    # transliterate to ASCII Latin (e.g., Bangla -> close Latin representation)
    s = unidecode(s)
    s = s.lower()
    s = s.replace('_', ' ')
    # allow only a-z0-9, spaces and hyphens after transliteration
    s = re.sub(r'[^a-z0-9\s-]', '', s)
    s = re.sub(r'[-\s]+', '-', s).strip('-')
    return s[:100]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(8192), b''):
            h.update(chunk)
    return h.hexdigest()


def load_manifest(path: Path) -> dict:
    if path.exists():
        try:
            return json.loads(path.read_text(encoding='utf-8'))
        except Exception:
            logging.exception("Failed to read manifest, starting fresh")
            return {}
    return {}


def save_manifest(path: Path, manifest: dict):
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')


ENGLISH_FOLDERS = False

def make_target_path(meta: dict) -> Path:
    import re
    try:
        from unidecode import unidecode
    except Exception:
        def unidecode(x):
            return x

    def part(id_, name, label=None):
        if not id_:
            return "unknown"
        if ENGLISH_FOLDERS and name:
            # transliterate and produce ASCII slug
            transl = unidecode(str(name))
            transl = transl.lower()
            transl = re.sub(r'[^a-z0-9\s-]', '', transl)
            transl = re.sub(r'[-\s]+', '-', transl).strip('-')
            if transl:
                return f"{id_}_{transl}"
        # fallback: use simple numeric id plus a short slug from id
        slug = slugify(name) if name else slugify(id_)
        if slug:
            return f"{id_}_{slug}"
        return f"{id_}"

    et_part = part(meta.get('election_type_id'), meta.get('election_type_name') or ELECTION_TYPE_NAMES.get(meta.get('election_type_id')) , 'etype')
    election_part = part(meta.get('election_id'), meta.get('election_name'), 'election')
    candidate_part = part(meta.get('candidate_type_id'), meta.get('candidate_type_name'), 'ctype')
    zilla_part = part(meta.get('zilla_id'), meta.get('zilla_name'), 'zilla')
    # Constituency and status may be 'all' when not specified; prefer descriptive names when available
    constituency_part = part(meta.get('constituency_id'), meta.get('constituency_name')) if meta.get('constituency_id') else 'all'
    status_part = part(meta.get('status_id'), meta.get('status_name')) if meta.get('status_id') else 'all'
    target_dir = DOWNLOAD_DIR / et_part / election_part / candidate_part / zilla_part / constituency_part / status_part
    target_dir.mkdir(parents=True, exist_ok=True)
    return target_dir


def download_with_meta(meta: dict, session: requests.Session, manifest: dict, manifest_path: Path, retries: int = 3, timeout: int = 120):
    url = meta['url']
    filename_raw = meta.get('filename') or url.split('/')[-1]

    # Optionally transliterate filenames to ASCII first, then sanitize
    if ENGLISH_FILENAMES:
        try:
            from unidecode import unidecode
            filename_raw = unidecode(filename_raw)
        except Exception:
            pass
    filename = safe_name(filename_raw)

    candidate_name = meta.get('candidate_name')
    if candidate_name:
        name_prefix = candidate_name
        if ENGLISH_FILENAMES:
            try:
                from unidecode import unidecode
                name_prefix = unidecode(name_prefix)
            except Exception:
                pass
        name_prefix = safe_name(name_prefix)[:100]
        filename = f"{name_prefix} - {filename}"

    target_dir = make_target_path(meta)
    dest = target_dir / filename
    key = url

    if dest.exists():
        try:
            file_checksum = sha256_file(dest)
            if manifest.get(key, {}).get('sha256') == file_checksum:
                manifest[key] = {**manifest.get(key, {}), "status": "ok", "saved_path": str(dest)}
                save_manifest(manifest_path, manifest)
                logging.info("Skip (already downloaded and verified): %s", dest)
                return str(dest)
        except Exception:
            logging.exception("Error checking existing file checksum, will re-download")

    attempt = 0
    while attempt < retries:
        attempt += 1
        try:
            logging.info("Downloading (%d/%d): %s -> %s", attempt, retries, url, dest)
            with session.get(url, stream=True, timeout=timeout) as r:
                if r.status_code != 200:
                    raise RuntimeError(f"HTTP {r.status_code}")
                with open(dest, "wb") as f:
                    for chunk in r.iter_content(8192):
                        if chunk:
                            f.write(chunk)
            sha = sha256_file(dest)
            manifest[key] = {
                "url": url,
                "saved_path": str(dest),
                "filename": str(filename),
                "sha256": sha,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "status": "ok"
            }
            save_manifest(manifest_path, manifest)
            logging.info("Saved: %s", dest)
            return str(dest)
        except Exception as e:
            logging.warning("Attempt %d failed for %s: %s", attempt, url, e)
            if attempt >= retries:
                manifest[key] = {"url": url, "status": "failed", "error": str(e)}
                save_manifest(manifest_path, manifest)
                logging.error("Failed to download after %d attempts: %s", retries, url)
                return None
            time.sleep(2 ** attempt)


def iterate_all(election_types=None, limit_election_id=None, limit_zilla_id=None, limit_constituency_id=None, limit_status=None, limit_candidate_type=None, concurrency=1, delay=0.2, dry_run=False, retries=3):
    election_types = election_types or ELECTION_TYPES
    manifest = load_manifest(MANIFEST_PATH)
    executor = ThreadPoolExecutor(max_workers=concurrency) if concurrency and concurrency > 1 else None
    futures = []
    statuses = [limit_status] if limit_status else ["18", "12", "11", None]
    # candidate_types will be set per-election type (we may fetch available candidate types)
    candidate_types = None

    for et in election_types:
        logging.info("== Election type: %s", et)
        # fetch candidate type mapping for this election type (id -> name)
        candidate_type_map = get_candidate_types_for(et)
        # build candidate_types list to iterate: None (all) + specific types from mapping, or honor CLI limit
        if limit_candidate_type:
            candidate_types = [str(limit_candidate_type)]
        else:
            candidate_types = [None] + list(candidate_type_map.keys())

        elections = get_elections_by_type(et)
        for e in elections:
            election_id = e.get("electionID")
            election_name = e.get("election_name")
            if not election_id:
                continue
            if limit_election_id and str(election_id) != str(limit_election_id):
                continue
            logging.info("-> Election: %s %s", election_id, election_name)
            zillas = get_zillas(election_id)
            for z in zillas:
                zilla_id = z.get("zillaID")
                zilla_name = z.get("zilla_name")
                if not zilla_id:
                    continue
                if limit_zilla_id and str(zilla_id) != str(limit_zilla_id):
                    continue
                logging.info("  - Zilla: %s %s", zilla_id, zilla_name)

                # First try by constituencies if available
                constituencies = get_constituencies(election_id, zilla_id)
                searched = False
                if constituencies:
                    for c in constituencies:
                        cid = c.get("constituencyID")
                        if not cid: continue
                        # Respect a CLI limit for constituency id when provided
                        if limit_constituency_id and str(cid) != str(limit_constituency_id):
                            continue
                        for status in statuses:
                            for ctype in candidate_types:
                                html = get_candidate_html(election_id, zilla_id, constituency_id=cid, status_id=status, candidate_type=ctype)
                                context = {
                                    "election_type_id": et,
                                    "election_type_name": ELECTION_TYPE_NAMES.get(et),
                                    "election_id": election_id,
                                    "election_name": election_name,
                                    "candidate_type_id": ctype,
                                    "candidate_type_name": candidate_type_map.get(str(ctype)) if ctype else None,
                                    "zilla_id": zilla_id,
                                    "zilla_name": zilla_name,
                                    "constituency_id": cid,
                                    "constituency_name": c.get('constituency_name'),
                                    "status_id": status,
                                    "status_name": STATUS_NAMES.get(str(status)) if status else None,
                                }
                                metas = find_doc_links(html, context)
                                if metas:
                                    logging.info("    Found %d link(s) for constituency %s status=%s type=%s", len(metas), cid, status, ctype)
                                    for meta in metas:
                                        if dry_run:
                                            target = make_target_path(meta) / safe_name(meta.get('filename') or 'file')
                                            print("Would download:", meta['url'], "->", target)
                                            continue
                                        if executor:
                                            futures.append(executor.submit(download_with_meta, meta, session, manifest, MANIFEST_PATH, retries))
                                        else:
                                            download_with_meta(meta, session, manifest, MANIFEST_PATH, retries)
                                        time.sleep(delay)
                                    searched = True
                # If nothing found by constituency, try without constituency with different statuses
                if not searched:
                    for status in statuses:
                        for ctype in candidate_types:
                            html = get_candidate_html(election_id, zilla_id, status_id=status, candidate_type=ctype)
                            context = {
                                    "election_type_id": et,
                                    "election_type_name": ELECTION_TYPE_NAMES.get(et),
                                    "election_id": election_id,
                                    "election_name": election_name,
                                    "candidate_type_id": ctype,
                                    "candidate_type_name": candidate_type_map.get(str(ctype)) if ctype else None,
                                    "zilla_id": zilla_id,
                                    "zilla_name": zilla_name,
                                    "constituency_id": None,
                                    "constituency_name": None,
                                    "status_id": status,
                                    "status_name": STATUS_NAMES.get(str(status)) if status else None,
                                }
                            metas = find_doc_links(html, context)
                            if metas:
                                logging.info("    Found %d link(s) for status=%s type=%s", len(metas), status, ctype)
                                for meta in metas:
                                    if dry_run:
                                        target = make_target_path(meta) / safe_name(meta.get('filename') or 'file')
                                        print("Would download:", meta['url'], "->", target)
                                        continue
                                    if executor:
                                        futures.append(executor.submit(download_with_meta, meta, session, manifest, MANIFEST_PATH, retries))
                                    else:
                                        download_with_meta(meta, session, manifest, MANIFEST_PATH, retries)
                                    time.sleep(delay)
                                searched = True
                if not searched:
                    logging.info("    (no doc links found with tried filters)")

    if executor:
        for f in as_completed(futures):
            try:
                f.result()
            except Exception as e:
                logging.exception("Download task failed: %s", e)

    # save final manifest
    save_manifest(MANIFEST_PATH, manifest)
    logging.info("All done")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="ECS bulk downloader with structured folders and manifest")
    parser.add_argument("--out", default=str(DOWNLOAD_DIR), help="Base output folder")
    parser.add_argument("--election-id", help="Limit to one election ID")
    parser.add_argument("--election-type-id", nargs='+', type=int, help="Election type ids to include", default=ELECTION_TYPES)
    parser.add_argument("--candidate-type-id", help="Limit to candidate type id")
    parser.add_argument("--zilla-id", help="Limit to zilla id")
    parser.add_argument("--constituency-id", help="Limit to constituency id")
    parser.add_argument("--status-id", help="Limit to status id")
    parser.add_argument("--concurrency", type=int, default=1)
    parser.add_argument("--delay", type=float, default=0.2)
    parser.add_argument("--retries", type=int, default=3)
    parser.add_argument("--dry-run", action='store_true')
    parser.add_argument("--english-folders", action='store_true', help='Transliterate folder names to English ASCII')
    parser.add_argument("--english-filenames", action='store_true', help='Transliterate filenames to English ASCII')
    parser.add_argument("--verbose", action='store_true')
    args = parser.parse_args()

    # configure logging
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format='%(asctime)s %(levelname)s: %(message)s')

    # Apply CLI-specified output directory and options
    DOWNLOAD_DIR = Path(args.out)
    DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
    MANIFEST_PATH = DOWNLOAD_DIR / "manifest.json"
    ENGLISH_FOLDERS = bool(args.english_folders)
    ENGLISH_FILENAMES = bool(args.english_filenames)

    if ENGLISH_FOLDERS:
        logging.info("English folder names enabled")
    if ENGLISH_FILENAMES:
        logging.info("English filenames enabled")

    # Start iteration with the provided filters
    iterate_all(
        election_types=args.election_type_id,
        limit_election_id=args.election_id,
        limit_zilla_id=args.zilla_id,
        limit_constituency_id=args.constituency_id,
        limit_status=args.status_id,
        limit_candidate_type=args.candidate_type_id,
        concurrency=args.concurrency,
        delay=args.delay,
        dry_run=args.dry_run,
        retries=args.retries
    )
