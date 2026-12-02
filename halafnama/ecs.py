"""HTTP requests for the election and candidate search forms."""

from urllib.parse import quote, urlencode, urljoin

import requests

BASE_URL = "http://103.183.38.66"
ELECTION_TYPES = (1, 2, 3, 4, 5, 9)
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


class ECSResponseError(ValueError):
    """The election site returned an unexpected response."""


def open_session() -> requests.Session:
    session = requests.Session()
    session.headers["User-Agent"] = "halafnama-ecs-bulk-downloader"
    return session


class ECSClient:
    def __init__(self, session: requests.Session, base_url: str = BASE_URL):
        self.session = session
        self.base_url = base_url

    def _get_rows(self, endpoint: str, key: str, **params) -> list[dict]:
        url = urljoin(self.base_url, endpoint)
        response = self.session.get(url, params=params, timeout=30)
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict):
            raise ECSResponseError(f"Expected a JSON object from {url}")
        if payload.get("success") is False:
            raise ECSResponseError(f"ECS rejected the request to {response.url}")
        if key not in payload:
            raise ECSResponseError(f"Missing {key} in the response from {url}")
        rows = payload[key]
        if rows is None:
            return []
        if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
            raise ECSResponseError(f"Expected a list of {key} from {url}")
        return rows

    def elections(self, election_type_id: int) -> list[dict]:
        return self._get_rows(
            "/api/elections",
            "election_schedules",
            election_typeID=election_type_id,
        )

    def districts(self, election_id: int | str) -> list[dict]:
        return self._get_rows("/api/zillas", "zillas", electionID=election_id)

    def constituencies(
        self, election_id: int | str, district_id: int | str
    ) -> list[dict]:
        return self._get_rows(
            "/api/constituencies",
            "constituencies",
            electionID=election_id,
            zillaID=district_id,
        )

    def candidate_types(self, election_type_id: int) -> dict[str, str | None]:
        rows = self._get_rows(
            "/api/candidate-types", "candidate_types", election_typeID=election_type_id
        )
        return {
            str(row["candidate_typeID"]): row.get("type_name")
            for row in rows
            if row.get("candidate_typeID")
        }

    def candidates(
        self,
        election_id: int | str,
        district_id: int | str,
        *,
        constituency_id: int | str | None,
        status_id: int | str | None,
        candidate_type_id: int | str | None,
    ) -> list[dict]:
        return self._get_rows(
            "/api/candidates",
            "candidates",
            electionID=election_id,
            zillaID=district_id,
            constituencyID=constituency_id,
            status_id=status_id,
            candidate_TypeID=candidate_type_id,
        )

    def document_url(self, path: str, filename: str) -> str:
        query = urlencode({"path": path, "filename": filename}, quote_via=quote)
        return urljoin(self.base_url, f"/api/proxy/document?{query}")
