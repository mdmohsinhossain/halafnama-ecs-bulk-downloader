import csv
import hashlib
import json
from collections import Counter
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
import requests

from ecs_downloader import main as download_main
from halafnama import downloads
from scripts.generate_index import main as index_main

FILENAME = "হলফনামা.pdf"
DISTRICT_FILTERS = [
    "--election-type-id",
    "1",
    "--election-id",
    "478",
    "--zilla-id",
    "13",
    "--candidate-type-id",
    "1",
]
FILTERS = [*DISTRICT_FILTERS, "--constituency-id", "260", "--status-id", "11"]


class InterruptedResponse(requests.Response):
    def iter_content(self, chunk_size=1, decode_unicode=False):
        yield b"%PDF-"
        yield b"1.7\npartial"
        raise requests.ConnectionError("connection lost")


class ElectionSite:
    def __init__(self):
        self.download_calls = Counter()
        self.searches = []
        self.documents = {
            "first": b"%PDF-1.7\nfirst document",
            "second": b"%PDF-1.7\nsecond document",
        }
        self.interruptions = Counter()
        self.empty_constituency = False
        self.candidates = None
        self.document_content_type = "application/pdf"

    def get(self, url, params=None, **kwargs):
        parsed = urlsplit(url)
        params = params or {}
        response = requests.Response()
        response.url = url
        response.status_code = 200
        response.encoding = "utf-8"
        if parsed.path == "/api/proxy/document":
            key = parse_qs(parsed.query)["path"][0]
            self.download_calls[key] += 1
            if self.interruptions[key]:
                self.interruptions[key] -= 1
                broken = InterruptedResponse()
                broken.status_code = 200
                broken._content_consumed = True
                return broken
            body = self.documents[key]
            response.headers["Content-Type"] = self.document_content_type
        elif parsed.path == "/api/candidates":
            assert params["candidate_TypeID"]
            self.searches.append(params)
            names = list(self.documents)
            if self.empty_constituency and params.get("constituencyID"):
                names = []
            candidates = self.candidates or [
                {"candidate_name": "প্রার্থী", "holofnama": name}
                for name in names + names[:1]
            ]
            body = json.dumps({"success": True, "candidates": candidates}).encode()
        else:
            payload = self._metadata(parsed.path, params)
            body = json.dumps(payload).encode()
        response._content = body
        response._content_consumed = True
        return response

    @staticmethod
    def _metadata(path, params):
        if path == "/api/elections":
            return {
                "election_schedules": [
                    {"electionID": 478, "election_name": "সংসদ নির্বাচন"},
                    {"electionID": 479, "election_name": "No districts"},
                ]
            }
        if path == "/api/zillas":
            if params["electionID"] != 478:
                return {"zillas": []}
            return {
                "zillas": [
                    {"zillaID": 13, "zilla_name": "চাঁদপুর"},
                    {"zillaID": 14, "zilla_name": "No constituencies"},
                ]
            }
        if path == "/api/constituencies":
            if params["zillaID"] != 13:
                return {"constituencies": None}
            return {
                "constituencies": [
                    {"constituencyID": "260", "constituency_name": "চাঁদপুর-১"},
                ]
            }
        if path == "/api/candidate-types":
            return {
                "candidate_types": [{"candidate_typeID": 1, "type_name": "সংসদ সদস্য"}]
            }
        raise AssertionError(f"Unexpected request: {path}")


@pytest.fixture
def site(monkeypatch):
    fixture = ElectionSite()
    monkeypatch.setattr(
        requests.Session, "get", lambda self, url, **kw: fixture.get(url, **kw)
    )
    return fixture


def test_preview_matches_parallel_download_and_resume(tmp_path, site, capsys):
    output = tmp_path / "downloads"
    args = [
        *FILTERS,
        "--out",
        str(output),
        "--delay",
        "0",
        "--concurrency",
        "2",
        "--english-filenames",
        "--english-folders",
    ]

    assert download_main([*args, "--dry-run"]) == 0
    preview = capsys.readouterr().out.splitlines()
    assert len(preview) == 2
    assert not output.exists()
    assert not site.download_calls
    assert len(site.searches) == 1
    assert site.searches[0]["status_id"] == "11"
    assert site.searches[0]["candidate_TypeID"] == "1"

    assert download_main(args) == 0
    manifest_path = output / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert len(manifest) == 2
    for url, record in manifest.items():
        destination = Path(record["saved_path"])
        key = parse_qs(urlsplit(url).query)["path"][0]
        assert f"Would download: {url} -> {destination}" in preview
        assert destination.name.isascii()
        assert destination.suffix == ".pdf"
        assert destination.read_bytes() == site.documents[key]
        assert record["sha256"] == hashlib.sha256(site.documents[key]).hexdigest()

    before_resume = manifest_path.read_bytes()
    assert download_main(args) == 0
    assert site.download_calls == {"first": 1, "second": 1}
    assert manifest_path.read_bytes() == before_resume
    assert len(list(output.rglob("*.pdf"))) == 2


def test_interrupted_download_preserves_existing_file(tmp_path, site, monkeypatch):
    site.documents.pop("second")
    monkeypatch.setattr(downloads.time, "sleep", lambda seconds: None)
    args = [*FILTERS, "--out", str(tmp_path), "--delay", "0", "--retries", "2"]

    site.interruptions["first"] = 1
    assert download_main(args) == 0
    assert site.download_calls["first"] == 2
    manifest_path = tmp_path / "manifest.json"
    before_failure = manifest_path.read_bytes()
    record = next(iter(json.loads(before_failure).values()))
    destination = Path(record["saved_path"])
    assert FILENAME in destination.name
    destination.write_bytes(b"old bytes")

    site.interruptions["first"] = 2
    assert download_main(args) == 1
    assert site.download_calls["first"] == 4
    assert destination.read_bytes() == b"old bytes"
    failed = next(iter(json.loads(manifest_path.read_bytes()).values()))
    assert failed["status"] == "failed"
    assert Path(failed["saved_path"]) == destination
    assert not list(tmp_path.rglob("*.part"))

    assert download_main(args) == 0
    assert destination.read_bytes() == site.documents["first"]


def test_district_fallback_respects_explicit_constituency(tmp_path, site):
    site.empty_constituency = True
    args = [*DISTRICT_FILTERS, "--status-id", "11", "--out", str(tmp_path), "--dry-run"]

    assert download_main([*args, "--constituency-id", "260"]) == 0
    assert [search["constituencyID"] for search in site.searches] == ["260"]
    site.searches.clear()
    assert download_main([*args, "--constituency-id", "999"]) == 1
    assert not site.searches
    assert download_main(args) == 0
    assert [search["constituencyID"] for search in site.searches] == ["260", None]
    assert not list(tmp_path.iterdir())


def test_invalid_manifest_is_left_for_inspection(tmp_path, site):
    manifest = tmp_path / "manifest.json"
    manifest.write_text("not JSON", encoding="utf-8")

    assert download_main([*FILTERS, "--out", str(tmp_path)]) == 1
    assert manifest.read_text(encoding="utf-8") == "not JSON"
    assert not site.searches
    assert not site.download_calls


def test_index_command_preserves_columns_for_missing_areas(tmp_path, site):
    assert index_main(["--out", str(tmp_path), "--election-types", "1"]) == 0
    csv_path = tmp_path / "elections_index.csv"
    with csv_path.open(encoding="utf-8", newline="") as source:
        rows = list(csv.reader(source))
    assert len(rows) == 4
    assert all(len(row) == 9 for row in rows)
    assert rows[1][4:] == ["13", "চাঁদপুর", "260", "চাঁদপুর-১", "1:সংসদ সদস্য"]
    assert rows[2][4:] == ["14", "No constituencies", "", "", "1:সংসদ সদস্য"]
    assert rows[3][4:] == ["", "", "", "", "1:সংসদ সদস্য"]
    markdown = (tmp_path / "elections_index.md").read_text(encoding="utf-8")
    assert "| 478 | সংসদ নির্বাচন | 13 | চাঁদপুর | 260 | চাঁদপুর-১ | 1:সংসদ সদস্য |" in markdown


def test_separate_status_folders_resume_with_one_manifest_entry(tmp_path, site):
    site.documents.pop("second")
    args = [*DISTRICT_FILTERS, "--delay", "0", "--out", str(tmp_path)]

    assert download_main(args) == 0
    statuses = {path.parent.name.split("_")[0] for path in tmp_path.rglob("*.pdf")}
    assert statuses == {"11", "12", "18", "all"}
    records = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    assert len(records) == 1
    assert download_main(args) == 0
    assert site.download_calls == {"first": 4}


def test_resume_checksums_from_the_previous_ecs_portal(tmp_path, site):
    site.documents.pop("second")
    args = [*FILTERS, "--out", str(tmp_path), "--delay", "0"]
    assert download_main(args) == 0

    manifest_path = tmp_path / "manifest.json"
    records = json.loads(manifest_path.read_text(encoding="utf-8"))
    current_url, record = next(iter(records.items()))
    previous_url = "http://103.183.38.66/candidate/document?election_id=478&path=first"
    original = Path(record["saved_path"])
    previous = original.rename(original.with_name("পুরনো নাম.pdf"))
    previous_record = {**record, "url": previous_url, "saved_path": str(previous)}
    manifest_path.write_text(
        json.dumps({previous_url: previous_record}), encoding="utf-8"
    )

    assert download_main(args) == 0
    assert site.download_calls == {"first": 1}
    assert len(list(tmp_path.rglob("*.pdf"))) == 1
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest[current_url]["url"] == current_url
    assert manifest[previous_url]["sha256"] == manifest[current_url]["sha256"]
    assert Path(manifest[current_url]["saved_path"]) == previous
    assert download_main(args) == 0
    assert site.download_calls == {"first": 1}


def test_downloads_all_document_fields(tmp_path, site):
    site.documents["third"] = b"%PDF-1.7\nthird document"
    site.document_content_type = "application/octet-stream"
    site.candidates = [
        {
            "candidate_name": "প্রার্থী",
            "holofnama": "first",
            "election_costing": "second",
            "income_tax_return": "third",
        }
    ]
    args = [
        "--election-type-id",
        "1",
        "--election-id",
        "478",
        "--zilla-id",
        "13",
        "--constituency-id",
        "260",
        "--status-id",
        "11",
        "--delay",
        "0",
        "--out",
        str(tmp_path),
    ]
    assert download_main(args) == 0
    assert {path.read_bytes() for path in tmp_path.rglob("*.pdf")} == set(
        site.documents.values()
    )


@pytest.mark.parametrize(
    ("body", "content_type"),
    [
        (b"<html>Service unavailable</html>", "text/html; charset=utf-8"),
        (b"<html>Service unavailable</html>", "application/octet-stream"),
        (b'{"error": "not available"}', "application/problem+json"),
        (b"", "application/pdf"),
    ],
)
def test_unusable_response_does_not_publish_a_file(tmp_path, site, body, content_type):
    site.documents = {"first": body}
    site.document_content_type = content_type
    args = [*FILTERS, "--out", str(tmp_path), "--delay", "0", "--retries", "1"]
    assert download_main(args) == 1
    assert not list(tmp_path.rglob("*.pdf"))
    assert not list(tmp_path.rglob("*.part"))
    records = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    assert next(iter(records.values()))["status"] == "failed"


def test_index_does_not_replace_files_when_response_shape_changes(
    tmp_path, site, monkeypatch
):
    existing = tmp_path / "elections_index.csv"
    existing.write_bytes(b"previous index")
    original_metadata = site._metadata

    def metadata(path, params):
        if path == "/api/zillas":
            return {"success": True}
        return original_metadata(path, params)

    monkeypatch.setattr(site, "_metadata", metadata)
    assert index_main(["--out", str(tmp_path), "--election-types", "1"]) == 1
    assert existing.read_bytes() == b"previous index"
    assert not (tmp_path / "elections_index.md").exists()


def test_repair_after_running_from_another_directory(tmp_path, site, monkeypatch):
    site.documents.pop("second")
    monkeypatch.chdir(tmp_path)
    args = [*FILTERS, "--delay", "0"]
    assert download_main([*args, "--out", "downloads"]) == 0
    destination = next((tmp_path / "downloads").rglob("*.pdf"))
    destination.write_bytes(b"needs repair")

    another_directory = tmp_path / "other"
    another_directory.mkdir()
    monkeypatch.chdir(another_directory)
    assert download_main([*args, "--out", "../downloads"]) == 0
    assert destination.read_bytes() == site.documents["first"]
    assert list((tmp_path / "downloads").rglob("*.pdf")) == [destination]


def test_repairs_an_earlier_status_copy_in_place(tmp_path, site):
    site.documents.pop("second")
    args = [*DISTRICT_FILTERS, "--out", str(tmp_path), "--delay", "0"]
    assert download_main(args) == 0
    destination = next(
        path for path in tmp_path.rglob("*.pdf") if path.parent.name.startswith("18_")
    )
    destination.write_bytes(b"damaged")
    assert download_main(args) == 0
    assert destination.read_bytes() == site.documents["first"]
    assert len(list(tmp_path.rglob("*.pdf"))) == 4
    assert site.download_calls == {"first": 5}


def test_keeps_distinct_documents_on_long_windows_paths(tmp_path, site):
    if len(str(tmp_path)) > 180:
        output = tmp_path / "nested"
    else:
        output = tmp_path / ("nested-" + "x" * (180 - len(str(tmp_path))))
    args = [*FILTERS, "--out", str(output), "--delay", "0", "--concurrency", "2"]
    assert download_main(args) == 0
    assert {path.read_bytes() for path in output.rglob("*.pdf")} == set(
        site.documents.values()
    )


@pytest.mark.parametrize(
    ("failure", "exit_code"), [(PermissionError, 1), (KeyboardInterrupt, 130)]
)
def test_index_restores_csv_when_markdown_cannot_be_replaced(
    tmp_path, site, monkeypatch, failure, exit_code
):
    csv_path = tmp_path / "elections_index.csv"
    markdown_path = tmp_path / "elections_index.md"
    csv_path.write_bytes(b"previous CSV")
    markdown_path.write_bytes(b"previous Markdown")
    original_replace = Path.replace

    def replace(path, destination):
        if destination == markdown_path:
            raise failure("could not replace the Markdown file")
        return original_replace(path, destination)

    monkeypatch.setattr(Path, "replace", replace)
    assert index_main(["--out", str(tmp_path), "--election-types", "1"]) == exit_code
    assert csv_path.read_bytes() == b"previous CSV"
    assert markdown_path.read_bytes() == b"previous Markdown"


def test_district_fallback_checks_candidate_types_individually(
    tmp_path, site, monkeypatch
):
    original_get = site.get

    def get(url, params=None, **kwargs):
        response = original_get(url, params=params, **kwargs)
        route = urlsplit(url).path
        if route == "/api/candidate-types":
            body = {
                "candidate_types": [
                    {"candidate_typeID": 1, "type_name": "First type"},
                    {"candidate_typeID": 2, "type_name": "Second type"},
                ]
            }
            response._content = json.dumps(body).encode()
        elif route == "/api/candidates":
            candidate_type = params["candidate_TypeID"]
            if candidate_type == "1":
                candidates = [{"holofnama": "first"}]
            elif params.get("constituencyID"):
                candidates = []
            else:
                candidates = [{"holofnama": "second"}]
            response._content = json.dumps({"candidates": candidates}).encode()
        return response

    monkeypatch.setattr(site, "get", get)
    args = [
        "--election-type-id",
        "1",
        "--election-id",
        "478",
        "--zilla-id",
        "13",
        "--status-id",
        "11",
        "--out",
        str(tmp_path),
        "--delay",
        "0",
    ]
    assert download_main(args) == 0
    assert site.download_calls == {"first": 1, "second": 1}


def test_can_switch_from_ascii_back_to_original_filenames(tmp_path, site):
    site.documents.pop("second")
    args = [*FILTERS, "--out", str(tmp_path), "--delay", "0"]
    assert download_main([*args, "--english-filenames"]) == 0
    assert download_main(args) == 0
    names = [path.name for path in tmp_path.rglob("*.pdf")]
    assert len(names) == 2
    assert {name.isascii() for name in names} == {True, False}


def test_long_bangla_filename_fits_the_filesystem(tmp_path, site):
    site.documents.pop("second")
    site.candidates = [{"candidate_name": "ক" * 100, "holofnama": "first"}]
    args = [*FILTERS, "--out", str(tmp_path), "--delay", "0"]
    assert download_main(args) == 0
    destination = next(tmp_path.rglob("*.pdf"))
    assert len(destination.name.encode("utf-8")) <= 240
    assert destination.read_bytes() == site.documents["first"]


def test_retry_after_manifest_write_failure_keeps_the_same_path(
    tmp_path, site, monkeypatch
):
    site.documents.pop("second")
    original_save = downloads._save_manifest
    args = [*FILTERS, "--out", str(tmp_path), "--delay", "0"]

    def fail_when_completed(path, manifest):
        if any(entry["status"] == "ok" for entry in manifest.values()):
            raise OSError("Could not write the manifest")
        original_save(path, manifest)

    with monkeypatch.context() as failed_write:
        failed_write.setattr(downloads, "_save_manifest", fail_when_completed)
        assert download_main(args) == 1
    saved = list(tmp_path.rglob("*.pdf"))
    assert len(saved) == 1
    assert download_main(args) == 0
    assert list(tmp_path.rglob("*.pdf")) == saved


def test_ctrl_c_checkpoints_work_that_already_started(tmp_path, site, monkeypatch):
    site.documents.pop("second")
    original_get = site.get

    def interrupt(url, params=None, **kwargs):
        if urlsplit(url).path == "/api/candidates" and site.searches:
            raise KeyboardInterrupt
        return original_get(url, params=params, **kwargs)

    args = [
        *DISTRICT_FILTERS,
        "--constituency-id",
        "260",
        "--out",
        str(tmp_path),
        "--delay",
        "0",
    ]
    with monkeypatch.context() as interruption:
        interruption.setattr(site, "get", interrupt)
        assert download_main(args) == 130
    assert download_main([*args, "--status-id", "18"]) == 0
    assert len(list(tmp_path.rglob("*.pdf"))) == 1
    assert site.download_calls == {"first": 1}


def test_district_search_keeps_records_missing_from_constituencies(
    tmp_path, site, monkeypatch
):
    original_get = site.get

    def get(url, params=None, **kwargs):
        response = original_get(url, params=params, **kwargs)
        if urlsplit(url).path == "/api/candidates" and params["constituencyID"]:
            candidates = [{"candidate_name": "প্রার্থী", "holofnama": "first"}]
            response._content = json.dumps({"candidates": candidates}).encode()
        return response

    monkeypatch.setattr(site, "get", get)
    args = [
        *DISTRICT_FILTERS,
        "--status-id",
        "11",
        "--delay",
        "0",
        "--out",
        str(tmp_path),
    ]
    assert download_main(args) == 0
    assert site.download_calls == {"first": 1, "second": 1}
    assert len(list(tmp_path.rglob("*.pdf"))) == 2


def test_invalid_candidate_type_and_status_are_reported(tmp_path, site, caplog):
    args = [*FILTERS, "--out", str(tmp_path)]
    with pytest.raises(SystemExit) as error:
        download_main([*args, "--status-id", "999"])
    assert error.value.code == 2
    assert download_main([*args, "--candidate-type-id", "999"]) == 1
    assert "No matching candidate type ID 999" in caplog.text
    assert not site.searches


def test_repairs_an_old_manifest_entry_for_a_non_pdf(tmp_path, site):
    site.documents.pop("second")
    args = [*FILTERS, "--out", str(tmp_path), "--delay", "0"]
    assert download_main(args) == 0

    saved = next(tmp_path.rglob("*.pdf"))
    error_body = b"<html>Server error</html>"
    saved.write_bytes(error_body)
    manifest_path = tmp_path / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    next(iter(manifest.values()))["sha256"] = hashlib.sha256(error_body).hexdigest()
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    assert download_main(args) == 0
    assert saved.read_bytes() == site.documents["first"]
    assert site.download_calls == {"first": 2}
