"""Turn the candidate search results into documents and folder metadata."""

import logging
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from itertools import product

from .ecs import ELECTION_TYPE_NAMES, ECSClient

logger = logging.getLogger(__name__)
STATUS_NAMES = {"18": "দাখিলকৃত", "12": "বৈধ", "11": "চূড়ান্ত"}
DOCUMENT_LABELS = {
    "holofnama": "হলফনামা",
    "election_costing": "নির্বাচনী_ব্যয়",
    "income_tax_return": "আয়কর_রিটার্ন",
}
NamedID = tuple[int | str | None, str | None]


@dataclass(frozen=True)
class Filters:
    election: str | None = None
    district: str | None = None
    constituency: str | None = None
    candidate_type: str | None = None
    status: str | None = None


@dataclass(frozen=True)
class Document:
    url: str
    filename: str
    candidate_name: str | None
    election_type: NamedID
    election: NamedID
    candidate_type: NamedID
    district: NamedID
    constituency: NamedID
    status: NamedID


def _areas(rows: list[dict], id_key: str, name_key: str, selected: str | None):
    for row in rows:
        identifier = row.get(id_key)
        if identifier and (selected is None or str(identifier) == str(selected)):
            yield identifier, row.get(name_key)


def _search_area(
    client: ECSClient,
    election_type: NamedID,
    election: NamedID,
    district: NamedID,
    constituency: NamedID,
    searches: Iterable[tuple[NamedID, NamedID]],
) -> Iterator[Document]:
    for status, candidate_type in searches:
        candidates = client.candidates(
            election[0],
            district[0],
            constituency_id=constituency[0],
            status_id=status[0],
            candidate_type_id=candidate_type[0],
        )
        for candidate in candidates:
            name = candidate.get("candidate_name")
            for field, label in DOCUMENT_LABELS.items():
                path = candidate.get(field)
                if not path:
                    continue
                filename = f"{name}_{label}.pdf" if name else f"{label}.pdf"
                yield Document(
                    url=client.document_url(path, filename),
                    filename=filename,
                    candidate_name=name,
                    election_type=election_type,
                    election=election,
                    candidate_type=candidate_type,
                    district=district,
                    constituency=constituency,
                    status=status,
                )


def discover_documents(
    client: ECSClient, election_types: Iterable[int], filters: Filters
) -> Iterator[Document]:
    statuses = (
        [(filters.status, STATUS_NAMES.get(filters.status))]
        if filters.status
        else [*STATUS_NAMES.items(), (None, None)]
    )
    matched_election = matched_district = matched_constituency = False
    matched_candidate_type = False
    for type_id in election_types:
        election_type = (type_id, ELECTION_TYPE_NAMES.get(type_id))
        elections = _areas(
            client.elections(type_id), "electionID", "election_name", filters.election
        )
        searches = None
        for election in elections:
            matched_election = True
            if searches is None:
                names = client.candidate_types(type_id)
                if filters.candidate_type:
                    candidate_types = [
                        (identifier, name)
                        for identifier, name in names.items()
                        if identifier == filters.candidate_type
                    ]
                else:
                    candidate_types = list(names.items())
                if not names:
                    logger.warning(
                        "No candidate types listed for election type %s", type_id
                    )
                searches = list(product(statuses, candidate_types))
            if not searches:
                continue
            matched_candidate_type = True
            logger.info("Election %s: %s", *election)
            districts = _areas(
                client.districts(election[0]), "zillaID", "zilla_name", filters.district
            )
            for district in districts:
                matched_district = True
                constituencies = _areas(
                    client.constituencies(election[0], district[0]),
                    "constituencyID",
                    "constituency_name",
                    filters.constituency,
                )
                seen = set()
                for constituency in constituencies:
                    matched_constituency = True
                    for document in _search_area(
                        client,
                        election_type,
                        election,
                        district,
                        constituency,
                        searches,
                    ):
                        seen.add(
                            (document.url, document.status, document.candidate_type)
                        )
                        yield document
                if filters.constituency is None:
                    for document in _search_area(
                        client,
                        election_type,
                        election,
                        district,
                        (None, None),
                        searches,
                    ):
                        key = (document.url, document.status, document.candidate_type)
                        if key not in seen:
                            yield document
    for area, selected, matched in (
        ("election", filters.election, matched_election),
        ("candidate type", filters.candidate_type, matched_candidate_type),
        ("district", filters.district, matched_district),
        ("constituency", filters.constituency, matched_constituency),
    ):
        if selected and not matched:
            raise ValueError(
                f"No matching {area} ID {selected} in this search. "
                "Generate a fresh elections index and check the filters."
            )
