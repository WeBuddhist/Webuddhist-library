"""
Integration tests for v2 annotation endpoints using real Neo4j test instance.

Tests endpoints:
- GET /v2/editions/{edition_id}/segmentation
- GET /v2/paginations/{pagination_id}
- GET /v2/durchens/{note_id}
- GET /v2/footnotes/{footnote_id}
- GET /v2/yigchungs/{mark_id}
- GET /v2/bibliographic/{bibliographic_id}
- DELETE /v2/editions/{edition_id}/segmentation
- DELETE /v2/paginations/{pagination_id}
- DELETE /v2/durchens/{note_id}
- DELETE /v2/footnotes/{footnote_id}
- DELETE /v2/yigchungs/{mark_id}
- DELETE /v2/bibliographic/{bibliographic_id}

Requires environment variables:
- NEO4J_TEST_URI: Neo4j test instance URI
- NEO4J_TEST_PASSWORD: Password for test instance
"""
import asyncio
import logging

import pytest
from neo4j.exceptions import ClientError

from database import edition, person, text
from database.content_state import read_state
from database.annotation import bibliographic
from database.annotation import mark as mark_database
from database.annotation import note as note_database
from database.annotation import pagination as pagination_database
from database.annotation import segmentation as segmentation_database
from errors import DataConflictError
from identifier import generate_id
from models.annotation import (
    BibliographicMetadataInput,
    FootnoteInput,
    MarkInput,
    NoteInput,
    Page,
    PaginationInput,
    SegmentationInput,
    SegmentInput,
    Span,
    Volume,
)
from models.base import LocalizedString
from models.contribution import PersonContributionInput
from models.edition import EditionInput, EditionType
from models.enums import BibliographyType, ContributorRole, SegmentationType
from models.person import PersonInput
from models.text import TextInput
from tests.test_schema_constraints import contend_before

logger = logging.getLogger(__name__)


@pytest.fixture
def test_person_data() -> PersonInput:
    """Sample person data for testing"""
    return PersonInput(
        name=LocalizedString({"en": "Test Author", "bo": "སློབ་དཔོན།"}),
        bdrc="P123456",
    )


@pytest.mark.asyncio(loop_scope="session")
class TestAnnotationsEndpoints:
    """Base class with helper methods for annotation tests"""

    async def _create_test_person(self, db, person_data: PersonInput) -> str:
        """Helper to create a test person in the database"""
        return await person.create(db, person_data)

    async def _create_test_text(self, db, person_id: str, title: LocalizedString | None = None) -> str:
        """Helper to create a test text"""
        if title is None:
            title = LocalizedString({"en": "Test text", "bo": "བརྟག་དཔྱད།"})
        text_data = TextInput(
            category_id="category",
            title=title,
            language="bo",
            contributions=[PersonContributionInput(type="person", id=person_id, role=ContributorRole.AUTHOR)],
        )
        return await text.create(db, text_data)

    async def _create_test_edition(
        self,
        db,
        text_id: str,
        content: str = "Sample text content",
        edition_type: EditionType = EditionType.DIPLOMATIC,
        bdrc: str | None = None,
    ) -> str:
        """Helper to create a edition for testing (no base text storage needed for annotation tests).

        Diplomatic editions must have exactly one pagination (enforced by a Neo4j trigger), so one is
        created in the same transaction. Critical editions have no such requirement and are created
        without a pagination, allowing callers to attach their own.
        """
        edition_id = generate_id()
        is_diplomatic = edition_type == EditionType.DIPLOMATIC
        edition_data = EditionInput(
            type=edition_type,
            bdrc=(bdrc or f"W{edition_id[:8]}") if is_diplomatic else None,
            source="Test Source",
        )
        pagination = None
        if is_diplomatic:
            pagination = PaginationInput(
                volumes=[Volume(pages=[Page(reference="1a", lines=[Span(start=0, end=max(len(content), 1))])])]
            )
        await edition.create(
            db, edition_data, edition_id, text_id, content_length=max(len(content), 1), pagination=pagination
        )
        return edition_id


class TestGetSegmentation(TestAnnotationsEndpoints):
    """Tests for GET /v2/editions/{edition_id}/segmentation"""

    async def test_get_segmentation_success(self, client, test_database, test_person_data):
        """Test successful segmentation retrieval"""
        person_id = await self._create_test_person(test_database, test_person_data)
        text_id = await self._create_test_text(test_database, person_id)
        edition_id = await self._create_test_edition(test_database, text_id, "0123456789")

        segmentation = SegmentationInput(
            segments=[
                SegmentInput(lines=[Span(start=0, end=5)]),
                SegmentInput(lines=[Span(start=5, end=10)]),
            ]
        )
        segmentation_id = await segmentation_database.add(test_database, edition_id, segmentation)

        response = await client.get(f"/v2/editions/{edition_id}/segmentation")

        assert response.status_code == 200
        body = response.json()
        assert body["id"] == segmentation_id
        assert body["edition_id"] == edition_id
        assert body["text_id"] == text_id

        segments_response = await client.get(f"/v2/editions/{edition_id}/segmentation/segments")
        assert segments_response.status_code == 200
        data = segments_response.json()["items"]
        assert len(data) == 2
        assert all("segmentation_id" not in segment for segment in data)
        assert all("edition_id" not in segment for segment in data)
        assert all("text_id" not in segment for segment in data)

    async def test_get_segmentation_not_found(self, client, test_database):
        """Test segmentation retrieval with non-existent ID"""
        response = await client.get("/v2/editions/nonexistent_id/segmentation")

        assert response.status_code == 404
        assert "detail" in response.json()

    async def test_get_segmentation_with_multiple_spans(self, client, test_database, test_person_data):
        """Test segmentation with segments containing multiple spans"""
        person_id = await self._create_test_person(test_database, test_person_data)
        text_id = await self._create_test_text(test_database, person_id)
        edition_id = await self._create_test_edition(test_database, text_id, "0123456789ABCDEF")

        segmentation = SegmentationInput(
            segments=[
                SegmentInput(lines=[Span(start=0, end=4), Span(start=4, end=8)]),
                SegmentInput(lines=[Span(start=8, end=16)]),
            ]
        )
        await segmentation_database.add(test_database, edition_id, segmentation)

        response = await client.get(f"/v2/editions/{edition_id}/segmentation/segments")

        assert response.status_code == 200
        data = response.json()["items"]
        assert len(data) == 2
        assert len(data[0]["lines"]) == 2



class TestDeleteSegmentation(TestAnnotationsEndpoints):

    async def test_delete_segmentation_success(self, client, test_database, test_person_data):
        """Test successful segmentation deletion"""
        person_id = await self._create_test_person(test_database, test_person_data)
        text_id = await self._create_test_text(test_database, person_id)
        edition_id = await self._create_test_edition(test_database, text_id, "0123456789")

        segmentation = SegmentationInput(
            segments=[SegmentInput(reference="source-1", lines=[Span(start=0, end=10)])]
        )
        segmentation_id = await segmentation_database.add(test_database, edition_id, segmentation)

        get_response = await client.get(f"/v2/editions/{edition_id}/segmentation")
        assert get_response.status_code == 200

        response = await client.delete(f"/v2/editions/{edition_id}/segmentation")

        assert response.status_code == 204

        verify_response = await client.get(f"/v2/editions/{edition_id}/segmentation")
        assert verify_response.status_code == 404

    async def test_delete_segmentation_not_found(self, client, test_database):
        """Test deleting non-existent segmentation (should succeed silently)"""
        response = await client.delete("/v2/editions/nonexistent_id/segmentation")

        assert response.status_code == 404

    async def test_delete_segmentation_idempotent(self, client, test_database, test_person_data):
        """Test that deleting the same segmentation twice is idempotent"""
        person_id = await self._create_test_person(test_database, test_person_data)
        text_id = await self._create_test_text(test_database, person_id)
        edition_id = await self._create_test_edition(test_database, text_id, "0123456789")

        segmentation = SegmentationInput(
            segments=[SegmentInput(lines=[Span(start=0, end=10)])]
        )
        await segmentation_database.add(test_database, edition_id, segmentation)

        first_delete = await client.delete(f"/v2/editions/{edition_id}/segmentation")
        assert first_delete.status_code == 204

        second_delete = await client.delete(f"/v2/editions/{edition_id}/segmentation")
        assert second_delete.status_code == 204
        assert (await client.get(f"/v2/editions/{edition_id}/segmentation")).status_code == 404

    async def test_delete_segmentation_removes_alignment_relationships(self, client, test_database, test_person_data):
        """Deleting a segmentation should remove direct alignment relationships."""
        person_id = await self._create_test_person(test_database, test_person_data)
        source_text_id = await self._create_test_text(test_database, person_id)
        target_text_id = await self._create_test_text(
            test_database,
            person_id,
            title=LocalizedString({"en": "Target", "bo": "དམིགས།"}),
        )
        source_edition_id = await self._create_test_edition(
            test_database, source_text_id, "Source text"
        )
        target_edition_id = await self._create_test_edition(
            test_database, target_text_id, "Target text"
        )

        await segmentation_database.add(
            test_database,
            source_edition_id,
            SegmentationInput(segments=[SegmentInput(reference="source-1", lines=[Span(start=0, end=11)])]),
        )
        await segmentation_database.add(
            test_database,
            target_edition_id,
            SegmentationInput(segments=[SegmentInput(reference="target-1", lines=[Span(start=0, end=11)])]),
        )
        source_segment = (
            await segmentation_database.get_segments_by_edition(test_database, source_edition_id, offset=0, limit=1)
        )[0]
        target_segment = (
            await segmentation_database.get_segments_by_edition(test_database, target_edition_id, offset=0, limit=1)
        )[0]

        response = await client.put(
            f"/v2/editions/{source_edition_id}/alignments/{target_edition_id}",
            json={"alignments": [{
                "source_segment_reference": source_segment.reference,
                "target_segment_reference": target_segment.reference,
            }]},
        )
        assert response.status_code == 204

        response = await client.delete(f"/v2/editions/{source_edition_id}/segmentation")
        assert response.status_code == 204

        response = await client.get(f"/v2/editions/{source_edition_id}/alignments/{target_edition_id}")
        assert response.status_code == 200
        assert response.json()["items"] == []


DISPLAY_SEGMENTS = {"segments": [
    {"reference": "1-1", "lines": [{"start": 0, "end": 5}]},
    {"reference": "1-2", "lines": [{"start": 5, "end": 10}]},
]}
SUBTITLE_SEGMENTS = {"segments": [
    {"reference": "1-1:1", "lines": [{"start": 0, "end": 2}]},
    {"reference": "1-1:2", "lines": [{"start": 2, "end": 5}]},
    {"reference": "1-2:1", "lines": [{"start": 5, "end": 10}]},
]}


class TestSegmentationTypes(TestAnnotationsEndpoints):
    """An edition has at most one display segmentation; a critical edition can also have one subtitle segmentation."""

    async def _edition(
        self,
        test_database,
        test_person_data,
        content: str = "0123456789",
        edition_type: EditionType = EditionType.CRITICAL,
    ) -> str:
        person_id = await self._create_test_person(test_database, test_person_data)
        text_id = await self._create_test_text(test_database, person_id)
        return await self._create_test_edition(test_database, text_id, content, edition_type=edition_type)

    async def _with_subtitles(self, client, test_database, test_person_data) -> str:
        edition_id = await self._edition(test_database, test_person_data)
        url = f"/v2/editions/{edition_id}/segmentation"
        assert (await client.post(url, json=DISPLAY_SEGMENTS)).status_code == 201
        assert (await client.post(url, params={"type": "subtitle"}, json=SUBTITLE_SEGMENTS)).status_code == 201
        return edition_id

    @pytest.mark.parametrize("edition_type", [EditionType.DIPLOMATIC, EditionType.COLLATED])
    async def test_only_critical_editions_have_subtitles(self, client, test_database, test_person_data, edition_type):
        edition_id = await self._edition(test_database, test_person_data, edition_type=edition_type)
        url = f"/v2/editions/{edition_id}/segmentation"
        assert (await client.post(url, json=DISPLAY_SEGMENTS)).status_code == 201
        response = await client.post(url, params={"type": "subtitle"}, json=SUBTITLE_SEGMENTS)
        assert response.status_code == 409
        assert "only critical editions have a subtitle segmentation" in response.json()["detail"]
        async with test_database.get_session() as session:
            with pytest.raises(ClientError, match="enforce_edition_has_segmentation_when_5_max_zero"):
                await (await session.run("""
                    MATCH (e:Edition {id: $id}) CREATE (e)-[:HAS_SEGMENTATION]->(:Segmentation {id: randomUUID(), type: 'subtitle'})
                """, id=edition_id)).consume()

    async def test_unknown_query_parameters_are_ignored(self, client, test_database, test_person_data):
        edition_id = await self._with_subtitles(client, test_database, test_person_data)
        response = await client.get(f"/v2/editions/{edition_id}/segmentation", params={"unused": "1"})
        assert response.status_code == 200
        assert response.json()["type"] == "display"

    async def test_deleting_a_missing_subtitle_segmentation_succeeds(self, client, test_database, test_person_data):
        edition_id = await self._edition(test_database, test_person_data)
        url = f"/v2/editions/{edition_id}/segmentation"
        await client.post(url, json=DISPLAY_SEGMENTS)
        assert (await client.delete(url, params={"type": "subtitle"})).status_code == 204
        assert (await client.get(url)).status_code == 200

    @pytest.mark.parametrize(("changed", "rule"), [
        ("subtitle", "enforce_edition_has_segmentation_when_2_max_one"),
        ("display", "enforce_edition_has_segmentation_when_3_max_one"),
    ])
    async def test_changing_a_type_in_place_is_rejected(self, client, test_database, test_person_data, changed, rule):
        edition_id = await self._with_subtitles(client, test_database, test_person_data)
        other = "display" if changed == "subtitle" else "subtitle"
        async with test_database.get_session() as session:
            with pytest.raises(ClientError, match=rule):
                await (await session.run(
                    "MATCH (:Edition {id: $id})-[:HAS_SEGMENTATION]->(s:Segmentation {type: $changed}) SET s.type = $other",
                    id=edition_id, changed=changed, other=other,
                )).consume()

    async def test_concurrent_subtitle_adds_create_one(self, test_database, test_person_data, monkeypatch):
        edition_id = await self._edition(test_database, test_person_data)
        await segmentation_database.add(test_database, edition_id, SegmentationInput.model_validate(DISPLAY_SEGMENTS))
        contend_before(monkeypatch, segmentation_database, "touch_edition")
        subtitles = SegmentationInput.model_validate(SUBTITLE_SEGMENTS)
        results = await asyncio.gather(
            *(segmentation_database.add(test_database, edition_id, subtitles, SegmentationType.SUBTITLE) for _ in range(2)),
            return_exceptions=True,
        )
        assert sum(isinstance(result, str) for result in results) == 1, results
        [error] = [result for result in results if isinstance(result, Exception)]
        assert isinstance(error, DataConflictError) and "already has a subtitle segmentation" in str(error), results

    async def test_subtitle_add_racing_display_delete_never_leaves_a_subtitle_alone(
        self, test_database, test_person_data, monkeypatch
    ):
        edition_id = await self._edition(test_database, test_person_data)
        await segmentation_database.add(test_database, edition_id, SegmentationInput.model_validate(DISPLAY_SEGMENTS))
        contend_before(monkeypatch, segmentation_database, "touch_edition")
        results = await asyncio.gather(
            segmentation_database.add(
                test_database, edition_id, SegmentationInput.model_validate(SUBTITLE_SEGMENTS), SegmentationType.SUBTITLE
            ),
            segmentation_database.delete_by_edition(test_database, edition_id),
            return_exceptions=True,
        )
        errors = [result for result in results if isinstance(result, Exception)]
        assert len(errors) == 1 and isinstance(errors[0], DataConflictError), results
        rows = await test_database.query(
            "MATCH (:Edition {id: $id})-[:HAS_SEGMENTATION]->(s:Segmentation) RETURN collect(s.type) AS types",
            id=edition_id,
        )
        assert sorted(rows[0]["types"]) in (["display", "subtitle"], []), results

    async def test_deleting_subtitles_leaves_aligned_editions_untouched(self, client, test_database, test_person_data):
        person_id = await self._create_test_person(test_database, test_person_data)
        source_id = await self._create_test_edition(
            test_database,
            await self._create_test_text(test_database, person_id),
            "0123456789",
            edition_type=EditionType.CRITICAL,
        )
        target_id = await self._create_test_edition(
            test_database,
            await self._create_test_text(test_database, person_id, title=LocalizedString({"en": "Target", "bo": "དམིགས།"})),
            "abcdefghij",
        )
        for edition_id in (source_id, target_id):
            await client.post(f"/v2/editions/{edition_id}/segmentation", json=DISPLAY_SEGMENTS)
        await client.post(f"/v2/editions/{source_id}/segmentation", params={"type": "subtitle"}, json=SUBTITLE_SEGMENTS)
        await client.put(
            f"/v2/editions/{source_id}/alignments/{target_id}",
            json={"alignments": [{"source_segment_reference": "1-1", "target_segment_reference": "1-1"}]},
        )
        before = (await test_database.read(read_state, target_id)).revision
        url = f"/v2/editions/{source_id}/segmentation"
        assert (await client.delete(url, params={"type": "subtitle"})).status_code == 204
        assert (await test_database.read(read_state, target_id)).revision == before
        assert (await client.delete(url)).status_code == 204
        assert (await test_database.read(read_state, target_id)).revision > before

    async def test_display_and_subtitle_are_read_separately(self, client, test_database, test_person_data):
        edition_id = await self._edition(test_database, test_person_data)
        source = await client.post(f"/v2/editions/{edition_id}/segmentation", json=DISPLAY_SEGMENTS)
        subtitle = await client.post(
            f"/v2/editions/{edition_id}/segmentation", params={"type": "subtitle"}, json=SUBTITLE_SEGMENTS
        )
        assert source.status_code == subtitle.status_code == 201

        for params, created, references in (
            ({}, source, ["1-1", "1-2"]),
            ({"type": "display"}, source, ["1-1", "1-2"]),
            ({"type": "subtitle"}, subtitle, ["1-1:1", "1-1:2", "1-2:1"]),
        ):
            response = await client.get(f"/v2/editions/{edition_id}/segmentation", params=params)
            assert response.status_code == 200
            assert response.json()["id"] == created.json()["id"]
            assert response.json()["type"] == params.get("type", "display")
            segments = await client.get(f"/v2/editions/{edition_id}/segmentation/segments", params=params)
            assert [segment["reference"] for segment in segments.json()["items"]] == references

    async def test_subtitle_needs_a_display_segmentation(self, client, test_database, test_person_data):
        edition_id = await self._edition(test_database, test_person_data)
        response = await client.post(
            f"/v2/editions/{edition_id}/segmentation", params={"type": "subtitle"}, json=SUBTITLE_SEGMENTS
        )
        assert response.status_code == 409
        assert "needs a display segmentation" in response.json()["detail"]
        assert (await client.get(f"/v2/editions/{edition_id}/segmentation", params={"type": "subtitle"})).status_code == 404

    @pytest.mark.parametrize("segmentation_type", ["display", "subtitle"])
    async def test_one_segmentation_of_each_type(self, client, test_database, test_person_data, segmentation_type):
        edition_id = await self._edition(test_database, test_person_data)
        await segmentation_database.add(test_database, edition_id, SegmentationInput.model_validate(DISPLAY_SEGMENTS))
        url = f"/v2/editions/{edition_id}/segmentation"
        params = {"type": segmentation_type}
        segments = SUBTITLE_SEGMENTS if segmentation_type == "subtitle" else DISPLAY_SEGMENTS
        if segmentation_type == "subtitle":
            assert (await client.post(url, params=params, json=segments)).status_code == 201
        response = await client.post(url, params=params, json=segments)
        assert response.status_code == 409
        assert f"already has a {segmentation_type} segmentation" in response.json()["detail"]

    async def test_subtitles_must_cut_the_display_segments(self, client, test_database, test_person_data):
        edition_id = await self._edition(test_database, test_person_data)
        url = f"/v2/editions/{edition_id}/segmentation"
        await client.post(url, json=DISPLAY_SEGMENTS)
        subtitles = {"segments": [
            {"reference": "1-1:1", "lines": [{"start": 0, "end": 2}]},
            {"reference": "1-1:3", "lines": [{"start": 2, "end": 7}]},
            {"reference": "1-2:1", "lines": [{"start": 7, "end": 10}]},
        ]}
        response = await client.post(url, params={"type": "subtitle"}, json=subtitles)
        assert response.status_code == 422
        body = response.json()
        assert body["detail"] == "Subtitle segments do not match the display segmentation: [2,7) does not lie inside a single display segment"
        assert body["errors"] == [
            {"detail": "[2,7) does not lie inside a single display segment", "pointer": "#/body/segments/1"},
        ]
        assert (await client.get(url, params={"type": "subtitle"})).status_code == 404

    async def test_at_most_a_hundred_problems_are_listed(self, client, test_database, test_person_data):
        edition_id = await self._edition(test_database, test_person_data, content="x" * 300)
        url = f"/v2/editions/{edition_id}/segmentation"
        await client.post(url, json={"segments": [{"reference": "1", "lines": [{"start": 0, "end": 300}]}]})
        subtitles = {"segments": [
            {"reference": f"2:{i + 1}", "lines": [{"start": 2 * i, "end": 2 * i + 2}]} for i in range(150)
        ]}
        response = await client.post(url, params={"type": "subtitle"}, json=subtitles)
        assert response.status_code == 422
        errors = response.json()["errors"]
        assert len(errors) == 101
        assert errors[0] == {"detail": "Reference must be '1:1', found '2:1'", "pointer": "#/body/segments/0"}
        assert errors[-1] == {"detail": "50 more problems not listed", "pointer": "#/body"}

    async def test_subtitles_need_referenced_display_segments(self, client, test_database, test_person_data):
        edition_id = await self._edition(test_database, test_person_data)
        url = f"/v2/editions/{edition_id}/segmentation"
        await client.post(url, json={"segments": [{"lines": [{"start": 0, "end": 10}]}]})
        response = await client.post(
            url, params={"type": "subtitle"}, json={"segments": [{"reference": "1:1", "lines": [{"start": 0, "end": 10}]}]}
        )
        assert response.status_code == 422
        assert response.json()["errors"] == [
            {"detail": "The display segment at [0,10) it lies in has no reference", "pointer": "#/body/segments/0"}
        ]

    async def test_display_references_cannot_contain_the_separator(self, client, test_database, test_person_data):
        edition_id = await self._edition(test_database, test_person_data)
        response = await client.post(f"/v2/editions/{edition_id}/segmentation", json=SUBTITLE_SEGMENTS)
        assert response.status_code == 422
        assert [error["pointer"] for error in response.json()["errors"]] == [
            "#/body/segments/0", "#/body/segments/1", "#/body/segments/2"
        ]
        assert "Display reference '1-1:1' cannot contain ':'" in response.json()["detail"]

    async def test_other_editions_may_use_the_separator_in_references(self, client, test_database, test_person_data):
        edition_id = await self._edition(test_database, test_person_data, edition_type=EditionType.DIPLOMATIC)
        response = await client.post(f"/v2/editions/{edition_id}/segmentation", json=SUBTITLE_SEGMENTS)
        assert response.status_code == 201

    async def test_display_stays_while_a_subtitle_depends_on_it(self, client, test_database, test_person_data):
        edition_id = await self._edition(test_database, test_person_data)
        url = f"/v2/editions/{edition_id}/segmentation"
        await client.post(url, json=DISPLAY_SEGMENTS)
        await client.post(url, params={"type": "subtitle"}, json=SUBTITLE_SEGMENTS)

        response = await client.delete(url)
        assert response.status_code == 409
        assert "delete the subtitle segmentation first" in response.json()["detail"]
        assert (await client.get(url)).status_code == 200

        assert (await client.delete(url, params={"type": "subtitle"})).status_code == 204
        assert (await client.get(url, params={"type": "subtitle"})).status_code == 404
        assert (await client.get(url)).status_code == 200
        assert (await client.delete(url)).status_code == 204
        assert (await client.get(url)).status_code == 404

    async def test_database_rejects_a_subtitle_without_source(self, test_database, test_person_data):
        edition_id = await self._edition(test_database, test_person_data)
        await segmentation_database.add(test_database, edition_id, SegmentationInput.model_validate(DISPLAY_SEGMENTS))
        await segmentation_database.add(
            test_database, edition_id, SegmentationInput.model_validate(SUBTITLE_SEGMENTS), SegmentationType.SUBTITLE
        )
        async with test_database.get_session() as session:
            with pytest.raises(ClientError, match="enforce_edition_has_segmentation_when_4"):
                await (await session.run("""
                    MATCH (:Edition {id: $id})-[:HAS_SEGMENTATION]->(s:Segmentation {type: 'display'})
                    OPTIONAL MATCH (segment:Segment)-[:SEGMENT_OF]->(s)
                    OPTIONAL MATCH (span:Span)-[:SPAN_OF]->(segment)
                    DETACH DELETE span, segment, s
                """, id=edition_id)).consume()

    async def test_deleting_the_edition_removes_both_segmentations(self, client, test_database, test_person_data):
        edition_id = await self._edition(test_database, test_person_data)
        url = f"/v2/editions/{edition_id}/segmentation"
        await client.post(url, json=DISPLAY_SEGMENTS)
        await client.post(url, params={"type": "subtitle"}, json=SUBTITLE_SEGMENTS)

        await edition.delete(test_database, edition_id)

        rows = await test_database.query("MATCH (s:Segmentation) RETURN count(s) AS count")
        assert rows[0]["count"] == 0

    async def test_unknown_type_is_rejected(self, client, test_database, test_person_data):
        edition_id = await self._edition(test_database, test_person_data)
        response = await client.get(f"/v2/editions/{edition_id}/segmentation", params={"type": "chapter"})
        assert response.status_code == 422

    async def test_related_segments_stay_within_their_type(self, client, test_database, test_person_data):
        person_id = await self._create_test_person(test_database, test_person_data)
        source_id = await self._create_test_edition(
            test_database,
            await self._create_test_text(test_database, person_id),
            "0123456789",
            edition_type=EditionType.CRITICAL,
        )
        target_text_id = await self._create_test_text(
            test_database, person_id, title=LocalizedString({"en": "Target", "bo": "དམིགས།"})
        )
        target_id = await self._create_test_edition(test_database, target_text_id, "abcdefghij")
        for edition_id in (source_id, target_id):
            await client.post(f"/v2/editions/{edition_id}/segmentation", json=DISPLAY_SEGMENTS)
        await client.post(
            f"/v2/editions/{source_id}/segmentation", params={"type": "subtitle"}, json=SUBTITLE_SEGMENTS
        )
        response = await client.put(
            f"/v2/editions/{source_id}/alignments/{target_id}",
            json={"alignments": [{"source_segment_reference": "1-1", "target_segment_reference": "1-1"}]},
        )
        assert response.status_code == 204

        async def related(segmentation_type: str, reference: str) -> list[str]:
            segments = await client.get(
                f"/v2/editions/{source_id}/segmentation/segments", params={"type": segmentation_type}
            )
            [segment] = [s for s in segments.json()["items"] if s["reference"] == reference]
            response = await client.get(f"/v2/segments/{segment['id']}/related")
            return [item["reference"] for item in response.json()["items"]]

        assert await related("display", "1-1") == ["1-1"]
        # The subtitle piece overlaps display segment 1-1 but must not reach its display alignments.
        assert await related("subtitle", "1-1:1") == []


class TestGetPagination(TestAnnotationsEndpoints):
    """Tests for GET /v2/paginations/{pagination_id}"""

    async def test_get_pagination_success(self, client, test_database, test_person_data):
        """Test successful pagination retrieval"""
        person_id = await self._create_test_person(test_database, test_person_data)
        text_id = await self._create_test_text(test_database, person_id)
        edition_id = await self._create_test_edition(
            test_database, text_id, "0123456789ABCDEF", edition_type=EditionType.CRITICAL
        )

        pagination = PaginationInput(
            volumes=[
                Volume(
                    pages=[
                        Page(reference="1a", lines=[Span(start=0, end=8)]),
                        Page(reference="1b", lines=[Span(start=8, end=16)]),
                    ]
                )
            ]
        )
        pagination_id = await pagination_database.add(test_database, edition_id, pagination)

        response = await client.get(f"/v2/paginations/{pagination_id}")

        assert response.status_code == 200
        data = response.json()
        assert data["id"] == pagination_id
        assert data["edition_id"] == edition_id
        assert data["text_id"] == text_id
        assert "volumes" in data
        assert len(data["volumes"]) == 1
        assert len(data["volumes"][0]["pages"]) == 2
        assert data["volumes"][0]["pages"][0]["reference"] == "1a"

    async def test_get_pagination_not_found(self, client, test_database):
        """Test pagination retrieval with non-existent ID"""
        response = await client.get("/v2/paginations/nonexistent_id")

        assert response.status_code == 404
        assert "detail" in response.json()

    async def test_get_pagination_with_multiple_lines_per_page(self, client, test_database, test_person_data):
        """Test pagination with pages containing multiple line spans"""
        person_id = await self._create_test_person(test_database, test_person_data)
        text_id = await self._create_test_text(test_database, person_id)
        edition_id = await self._create_test_edition(
            test_database, text_id, "0123456789ABCDEF", edition_type=EditionType.CRITICAL
        )

        pagination = PaginationInput(
            volumes=[
                Volume(
                    pages=[
                        Page(
                            reference="1a",
                            lines=[Span(start=0, end=4), Span(start=4, end=8)],
                        ),
                    ]
                )
            ]
        )
        pagination_id = await pagination_database.add(test_database, edition_id, pagination)

        response = await client.get(f"/v2/paginations/{pagination_id}")

        assert response.status_code == 200
        data = response.json()
        assert len(data["volumes"][0]["pages"][0]["lines"]) == 2


class TestPaginationCardinality(TestAnnotationsEndpoints):
    @pytest.mark.parametrize(("edition_type", "count", "violation"), [
        ("critical", 0, None),
        ("critical", 1, None),
        ("critical", 2, "enforce_pagination_pagination_of_per_edition_max_one"),
        ("diplomatic", 0, "enforce_pagination_pagination_of_per_edition_when_1"),
        ("diplomatic", 1, None),
        ("diplomatic", 2, "enforce_pagination_pagination_of_per_edition_max_one"),
    ])
    async def test_pagination_count_at_commit(self, test_database, test_person_data, edition_type, count, violation):
        person_id = await self._create_test_person(test_database, test_person_data)
        text_id = await self._create_test_text(test_database, person_id)
        edition_id = await self._create_test_edition(test_database, text_id, edition_type=EditionType.CRITICAL)

        # Change the edition type and attach the requested number of complete paginations in one write.
        write = """
            MATCH (e:Edition {id:$id})-[old:HAS_TYPE]->(:EditionType)
            MERGE (t:EditionType {name:$edition_type})
            DELETE old
            CREATE (e)-[:HAS_TYPE]->(t)
            FOREACH (i IN range(1, $count) |
                CREATE (p:Pagination {id:randomUUID()})-[:PAGINATION_OF]->(e)
                CREATE (v:Volume {id:randomUUID()})-[:VOLUME_OF]->(p)
                CREATE (page:Page {id:randomUUID(), reference:toString(i)})-[:PAGE_OF]->(v)
                CREATE (:Span {start:0, end:1})-[:SPAN_OF]->(page))
        """
        params = {"id": edition_id, "edition_type": edition_type, "count": count}
        if violation:
            with pytest.raises(ClientError, match=f"{violation}.*{edition_id}"):
                await test_database.query(write, write=True, **params)
        else:
            await test_database.query(write, write=True, **params)
        record, = await test_database.query("""
            MATCH (e:Edition {id:$id})-[:HAS_TYPE]->(t:EditionType)
            RETURN t.name AS edition_type, count { (:Pagination)-[:PAGINATION_OF]->(e) } AS count
        """, id=edition_id)
        assert (record["edition_type"], record["count"]) == (("critical", 0) if violation else (edition_type, count))


class TestDeletePagination(TestAnnotationsEndpoints):
    """Tests for DELETE /v2/paginations/{pagination_id}"""

    async def test_renaming_an_edition_type_rechecks_its_editions(self, test_database, test_person_data):
        person_id = await self._create_test_person(test_database, test_person_data)
        text_id = await self._create_test_text(test_database, person_id)
        edition_id = await self._create_test_edition(test_database, text_id, edition_type=EditionType.CRITICAL)
        async with test_database.get_session() as session:
            with pytest.raises(ClientError, match=f"enforce_pagination_pagination_of_per_edition_when_1.*{edition_id}"):
                await (await session.run("MATCH (t:EditionType {name:'critical'}) SET t.name = 'diplomatic'")).consume()

    async def test_type_rename_and_pagination_removal_cannot_both_commit(self, test_database, test_person_data):
        person_id = await self._create_test_person(test_database, test_person_data)
        text_id = await self._create_test_text(test_database, person_id)
        edition_id = await self._create_test_edition(test_database, text_id)
        await test_database.query("MATCH (t:EditionType {name:'diplomatic'}) SET t.name = 'critical'", write=True)

        results = await asyncio.gather(
            test_database.query("MATCH (t:EditionType {name:'critical'}) SET t.name = 'diplomatic'", write=True),
            test_database.query(pagination_database.DELETE_ALL_QUERY, write=True, edition_id=edition_id),
            return_exceptions=True,
        )
        errors = [result for result in results if isinstance(result, BaseException)]
        assert len(errors) == 1
        assert isinstance(errors[0], ClientError)
        assert "enforce_pagination_pagination_of_per_edition_when_1" in str(errors[0])

    async def test_database_rejects_deleting_last_diplomatic_pagination(self, test_database, test_person_data):
        person_id = await self._create_test_person(test_database, test_person_data)
        text_id = await self._create_test_text(test_database, person_id)
        edition_id = await self._create_test_edition(test_database, text_id, edition_type=EditionType.DIPLOMATIC)

        async with test_database.get_session() as session:
            with pytest.raises(ClientError, match="enforce_pagination_pagination_of_per_edition_when_1"):
                result = await session.run(pagination_database.DELETE_ALL_QUERY, edition_id=edition_id)
                await result.consume()
        assert await pagination_database.get_all(test_database, edition_id) is not None

    async def test_delete_pagination_success(self, client, test_database, test_person_data):
        """Test successful pagination deletion"""
        person_id = await self._create_test_person(test_database, test_person_data)
        text_id = await self._create_test_text(test_database, person_id)
        edition_id = await self._create_test_edition(
            test_database, text_id, "0123456789", edition_type=EditionType.CRITICAL
        )

        pagination = PaginationInput(
            volumes=[
                Volume(
                    pages=[Page(reference="1a", lines=[Span(start=0, end=10)])]
                )
            ]
        )
        pagination_id = await pagination_database.add(test_database, edition_id, pagination)

        get_response = await client.get(f"/v2/paginations/{pagination_id}")
        assert get_response.status_code == 200

        response = await client.delete(f"/v2/paginations/{pagination_id}")

        assert response.status_code == 204

        verify_response = await client.get(f"/v2/paginations/{pagination_id}")
        assert verify_response.status_code == 404

    async def test_delete_pagination_not_found(self, client, test_database):
        """Test deleting non-existent pagination (should succeed silently)"""
        response = await client.delete("/v2/paginations/nonexistent_id")

        assert response.status_code == 204


class TestGetDurchen(TestAnnotationsEndpoints):
    """Tests for GET /v2/durchens/{note_id}"""

    async def _setup_note_type(self, test_database) -> None:
        """Ensure NoteType node exists for durchen"""
        async with test_database.get_session() as session:
            await session.run("MERGE (:NoteType {name: 'durchen'})")

    async def test_get_durchen_success(self, client, test_database, test_person_data):
        """Test successful durchen note retrieval"""
        await self._setup_note_type(test_database)
        person_id = await self._create_test_person(test_database, test_person_data)
        text_id = await self._create_test_text(test_database, person_id)
        edition_id = await self._create_test_edition(test_database, text_id, "0123456789")

        note = NoteInput(span=Span(start=0, end=5), text="Variant reading note")
        note_id = await note_database.add_durchen(test_database, edition_id, note)

        response = await client.get(f"/v2/durchens/{note_id}")

        assert response.status_code == 200
        data = response.json()
        assert data["id"] == note_id
        assert data["edition_id"] == edition_id
        assert data["text_id"] == text_id
        assert data["text"] == "Variant reading note"
        assert data["span"]["start"] == 0
        assert data["span"]["end"] == 5

    async def test_get_durchen_not_found(self, client, test_database):
        """Test durchen retrieval with non-existent ID"""
        response = await client.get("/v2/durchens/nonexistent_id")

        assert response.status_code == 404
        assert "detail" in response.json()


class TestDeleteDurchen(TestAnnotationsEndpoints):
    """Tests for DELETE /v2/durchens/{note_id}"""

    async def _setup_note_type(self, test_database) -> None:
        """Ensure NoteType node exists for durchen"""
        async with test_database.get_session() as session:
            await session.run("MERGE (:NoteType {name: 'durchen'})")

    async def test_delete_durchen_success(self, client, test_database, test_person_data):
        """Test successful durchen note deletion"""
        await self._setup_note_type(test_database)
        person_id = await self._create_test_person(test_database, test_person_data)
        text_id = await self._create_test_text(test_database, person_id)
        edition_id = await self._create_test_edition(test_database, text_id, "0123456789")

        note = NoteInput(span=Span(start=0, end=5), text="Note to delete")
        note_id = await note_database.add_durchen(test_database, edition_id, note)

        get_response = await client.get(f"/v2/durchens/{note_id}")
        assert get_response.status_code == 200

        response = await client.delete(f"/v2/durchens/{note_id}")

        assert response.status_code == 204

        verify_response = await client.get(f"/v2/durchens/{note_id}")
        assert verify_response.status_code == 404

    async def test_delete_durchen_not_found(self, client, test_database):
        """Test deleting non-existent durchen (should succeed silently)"""
        response = await client.delete("/v2/durchens/nonexistent_id")

        assert response.status_code == 204


class TestFootnote(TestAnnotationsEndpoints):
    """Tests for the footnote endpoints."""

    async def _create_edition(self, test_database, test_person_data) -> str:
        person_id = await self._create_test_person(test_database, test_person_data)
        text_id = await self._create_test_text(test_database, person_id)
        return await self._create_test_edition(test_database, text_id, "0123456789")

    async def test_footnote_lifecycle(self, client, test_database, test_person_data):
        edition_id = await self._create_edition(test_database, test_person_data)

        post_response = await client.post(
            f"/v2/editions/{edition_id}/footnotes",
            json=[
                {"position": 10, "text": "After the last character"},
                {"position": 0, "text": "Before the first character", "metadata": {"name": "Citation"}},
                {"position": 5, "text": "In the middle"},
            ],
        )
        assert post_response.status_code == 201
        end_id, start_id, middle_id = [item["id"] for item in post_response.json()]

        list_response = await client.get(f"/v2/editions/{edition_id}/footnotes")
        assert list_response.status_code == 200
        assert [(n["id"], n["position"], n["text"]) for n in list_response.json()] == [
            (start_id, 0, "Before the first character"),
            (middle_id, 5, "In the middle"),
            (end_id, 10, "After the last character"),
        ]
        assert list_response.json()[0]["metadata"] == {"name": "Citation"}

        get_response = await client.get(f"/v2/footnotes/{middle_id}")
        assert get_response.status_code == 200
        assert get_response.json() == {
            "id": middle_id,
            "edition_id": edition_id,
            "text_id": list_response.json()[0]["text_id"],
            "position": 5,
            "text": "In the middle",
            "metadata": None,
        }

        assert (await client.delete(f"/v2/footnotes/{middle_id}")).status_code == 204
        assert (await client.get(f"/v2/footnotes/{middle_id}")).status_code == 404

    async def test_post_footnotes_rejects_position_beyond_content(self, client, test_database, test_person_data):
        edition_id = await self._create_edition(test_database, test_person_data)

        response = await client.post(
            f"/v2/editions/{edition_id}/footnotes",
            json=[{"position": 3, "text": "Valid"}, {"position": 11, "text": "Past the end"}],
        )

        assert response.status_code == 422
        assert (await client.get(f"/v2/editions/{edition_id}/footnotes")).json() == []

    @pytest.mark.parametrize(
        "body",
        [[], [{"position": -1, "text": "Negative"}], [{"position": 0, "text": ""}], [{"position": 0}]],
    )
    async def test_post_footnotes_rejects_invalid_body(self, client, body):
        response = await client.post("/v2/editions/edition-id/footnotes", json=body)
        assert response.status_code == 422

    async def test_post_footnotes_edition_not_found(self, client, test_database):
        response = await client.post(
            "/v2/editions/nonexistent_edition_id/footnotes", json=[{"position": 0, "text": "Footnote"}]
        )
        assert response.status_code == 404

    async def test_get_footnotes_edition_not_found(self, client, test_database):
        response = await client.get("/v2/editions/nonexistent_edition_id/footnotes")
        assert response.status_code == 404

    async def test_footnote_positions_count_code_points(self, client, test_database, test_person_data):
        # 7 code points but 21 UTF-8 bytes and fewer visible stacks: positions count code points, so the end gap is 7.
        content = "བཀྲ་ཤིས"
        person_id = await self._create_test_person(test_database, test_person_data)
        text_id = await self._create_test_text(test_database, person_id)
        edition_id = await self._create_test_edition(test_database, text_id, content)

        accepted = await client.post(
            f"/v2/editions/{edition_id}/footnotes", json=[{"position": len(content), "text": "At the end"}]
        )
        rejected = await client.post(
            f"/v2/editions/{edition_id}/footnotes", json=[{"position": len(content) + 1, "text": "Past the end"}]
        )

        assert accepted.status_code == 201
        assert rejected.status_code == 422
        assert [n["position"] for n in (await client.get(f"/v2/editions/{edition_id}/footnotes")).json()] == [7]

    async def test_delete_with_other_note_type_leaves_revision(self, client, test_database, test_person_data):
        edition_id = await self._create_edition(test_database, test_person_data)
        durchen_response = await client.post(
            f"/v2/editions/{edition_id}/durchens", json=[{"span": {"start": 0, "end": 5}, "text": "Durchen"}]
        )
        durchen_id = durchen_response.json()[0]["id"]

        async def revision() -> int:
            async with test_database.get_session() as session:
                result = await session.run("MATCH (e:Edition {id: $id}) RETURN e.revision AS r", id=edition_id)
                return (await result.single())["r"]

        before = await revision()
        assert (await client.delete(f"/v2/footnotes/{durchen_id}")).status_code == 204
        assert await revision() == before
        assert (await client.delete(f"/v2/durchens/{durchen_id}")).status_code == 204
        assert await revision() > before

    async def test_get_footnote_not_found(self, client, test_database):
        response = await client.get("/v2/footnotes/nonexistent_id")
        assert response.status_code == 404
        assert "detail" in response.json()

    async def test_delete_footnote_not_found(self, client, test_database):
        response = await client.delete("/v2/footnotes/nonexistent_id")
        assert response.status_code == 204

    async def test_delete_all_footnotes(self, client, test_database, test_person_data):
        person_id = await self._create_test_person(test_database, test_person_data)
        text_id = await self._create_test_text(test_database, person_id)
        other_text_id = await self._create_test_text(
            test_database, person_id, title=LocalizedString({"en": "Other text", "bo": "དཔེ་གཞན།"})
        )
        edition_id = await self._create_test_edition(test_database, text_id, "0123456789")
        other_edition_id = await self._create_test_edition(test_database, other_text_id, "0123456789")
        durchen_response = await client.post(
            f"/v2/editions/{edition_id}/durchens", json=[{"span": {"start": 0, "end": 5}, "text": "Durchen"}]
        )
        assert durchen_response.status_code == 201
        for target in (edition_id, other_edition_id):
            response = await client.post(
                f"/v2/editions/{target}/footnotes",
                json=[{"position": 2, "text": "First"}, {"position": 8, "text": "Second", "metadata": {}}],
            )
            assert response.status_code == 201

        response = await client.delete(f"/v2/editions/{edition_id}/footnotes")

        assert response.status_code == 204
        assert (await client.get(f"/v2/editions/{edition_id}/footnotes")).json() == []
        assert len((await client.get(f"/v2/editions/{other_edition_id}/footnotes")).json()) == 2
        assert len((await client.get(f"/v2/editions/{edition_id}/durchens")).json()) == 1
        async with test_database.get_session() as session:
            result = await session.run(
                """
                MATCH (n:Note)-[:NOTE_OF]->(:Edition {id: $edition_id})
                OPTIONAL MATCH (n)-[:HAS_METADATA]->(m:AnnotationMetadata)
                RETURN count(DISTINCT n) AS notes, count(m) AS metadata
                """,
                edition_id=edition_id,
            )
            record = await result.single()
        assert (record["notes"], record["metadata"]) == (1, 0)

    async def test_delete_all_footnotes_without_footnotes(self, client, test_database, test_person_data):
        edition_id = await self._create_edition(test_database, test_person_data)

        response = await client.delete(f"/v2/editions/{edition_id}/footnotes")

        assert response.status_code == 204

    async def test_delete_all_footnotes_edition_not_found(self, client, test_database):
        response = await client.delete("/v2/editions/nonexistent_edition_id/footnotes")
        assert response.status_code == 404

    async def test_create_merges_missing_note_type(self, client, test_database, test_person_data):
        edition_id = await self._create_edition(test_database, test_person_data)
        async with test_database.get_session() as session:
            await session.run("MATCH (nt:NoteType {name: 'footnote'}) DETACH DELETE nt")

        for _ in range(2):
            response = await client.post(
                f"/v2/editions/{edition_id}/footnotes", json=[{"position": 5, "text": "Footnote"}]
            )
            assert response.status_code == 201

        async with test_database.get_session() as session:
            result = await session.run("MATCH (nt:NoteType {name: 'footnote'}) RETURN count(nt) AS count")
            assert (await result.single())["count"] == 1
        assert len((await client.get(f"/v2/editions/{edition_id}/footnotes")).json()) == 2

    async def test_footnotes_and_durchens_are_kept_apart(self, client, test_database, test_person_data):
        edition_id = await self._create_edition(test_database, test_person_data)
        # An empty-span durchen has the same shape as a footnote; only its type tells them apart.
        durchen_response = await client.post(
            f"/v2/editions/{edition_id}/durchens", json=[{"span": {"start": 5, "end": 5}, "text": "Durchen"}]
        )
        durchen_id = durchen_response.json()[0]["id"]
        footnote_response = await client.post(
            f"/v2/editions/{edition_id}/footnotes", json=[{"position": 5, "text": "Footnote"}]
        )
        footnote_id = footnote_response.json()[0]["id"]

        assert [n["id"] for n in (await client.get(f"/v2/editions/{edition_id}/durchens")).json()] == [durchen_id]
        assert [n["id"] for n in (await client.get(f"/v2/editions/{edition_id}/footnotes")).json()] == [footnote_id]
        assert (await client.get(f"/v2/durchens/{footnote_id}")).status_code == 404
        assert (await client.get(f"/v2/footnotes/{durchen_id}")).status_code == 404

        assert (await client.delete(f"/v2/durchens/{footnote_id}")).status_code == 204
        assert (await client.delete(f"/v2/footnotes/{durchen_id}")).status_code == 204
        assert (await client.get(f"/v2/footnotes/{footnote_id}")).status_code == 200
        assert (await client.get(f"/v2/durchens/{durchen_id}")).status_code == 200


class TestYigchung(TestAnnotationsEndpoints):
    """Tests for the yigchung mark annotation endpoints."""

    async def test_yigchung_lifecycle(self, client, test_database, test_person_data):
        person_id = await self._create_test_person(test_database, test_person_data)
        text_id = await self._create_test_text(test_database, person_id)
        edition_id = await self._create_test_edition(test_database, text_id, "0123456789")

        create_response = await client.post(
            f"/v2/editions/{edition_id}/yigchungs",
            json=[
                {"span": {"start": 2, "end": 5}},
                {"span": {"start": 6, "end": 9}},
            ],
        )
        assert create_response.status_code == 201
        mark_ids = [item["id"] for item in create_response.json()]
        assert len(mark_ids) == 2

        list_response = await client.get(f"/v2/editions/{edition_id}/yigchungs")
        assert list_response.status_code == 200
        assert list_response.json() == [
            {
                "id": mark_ids[0],
                "edition_id": edition_id,
                "text_id": text_id,
                "span": {"start": 2, "end": 5},
                "metadata": None,
            },
            {
                "id": mark_ids[1],
                "edition_id": edition_id,
                "text_id": text_id,
                "span": {"start": 6, "end": 9},
                "metadata": None,
            },
        ]

        get_response = await client.get(f"/v2/yigchungs/{mark_ids[0]}")
        assert get_response.status_code == 200
        assert get_response.json() == list_response.json()[0]

        delete_response = await client.delete(f"/v2/yigchungs/{mark_ids[0]}")
        assert delete_response.status_code == 204
        assert (await client.get(f"/v2/yigchungs/{mark_ids[0]}")).status_code == 404

    async def test_create_yigchungs_rejects_empty_array(self, client):
        response = await client.post("/v2/editions/edition-id/yigchungs", json=[])

        assert response.status_code == 422

    async def test_get_yigchung_not_found(self, client, test_database):
        response = await client.get("/v2/yigchungs/nonexistent_id")

        assert response.status_code == 404
        assert "detail" in response.json()

    async def test_delete_yigchung_not_found(self, client, test_database):
        response = await client.delete("/v2/yigchungs/nonexistent_id")

        assert response.status_code == 204


class TestGetBibliographic(TestAnnotationsEndpoints):
    """Tests for GET /v2/bibliographic/{bibliographic_id}"""

    async def _setup_bibliography_types(self, test_database) -> None:
        """Ensure BibliographyType nodes exist"""
        async with test_database.get_session() as session:
            await session.run("MERGE (:BibliographyType {name: 'colophon'})")
            await session.run("MERGE (:BibliographyType {name: 'incipit'})")

    async def test_get_bibliographic_success(self, client, test_database, test_person_data):
        """Test successful bibliographic metadata retrieval"""
        await self._setup_bibliography_types(test_database)
        person_id = await self._create_test_person(test_database, test_person_data)
        text_id = await self._create_test_text(test_database, person_id)
        edition_id = await self._create_test_edition(test_database, text_id, "0123456789")

        item = BibliographicMetadataInput(span=Span(start=0, end=10), type=BibliographyType.COLOPHON)
        bibliographic_id = await bibliographic.add(test_database, edition_id, item)

        response = await client.get(f"/v2/bibliographic/{bibliographic_id}")

        assert response.status_code == 200
        data = response.json()
        assert data["id"] == bibliographic_id
        assert data["edition_id"] == edition_id
        assert data["text_id"] == text_id
        assert data["type"] == "colophon"
        assert data["span"]["start"] == 0
        assert data["span"]["end"] == 10

    async def test_get_bibliographic_not_found(self, client, test_database):
        """Test bibliographic retrieval with non-existent ID"""
        response = await client.get("/v2/bibliographic/nonexistent_id")

        assert response.status_code == 404
        assert "detail" in response.json()

    async def test_get_bibliographic_different_types(self, client, test_database, test_person_data):
        """Test bibliographic metadata with different types"""
        await self._setup_bibliography_types(test_database)
        person_id = await self._create_test_person(test_database, test_person_data)
        text_id = await self._create_test_text(test_database, person_id)
        edition_id = await self._create_test_edition(test_database, text_id, "0123456789ABCDEF")

        items = [
            BibliographicMetadataInput(span=Span(start=0, end=8), type=BibliographyType.COLOPHON),
            BibliographicMetadataInput(span=Span(start=8, end=16), type=BibliographyType.INCIPIT),
        ]
        bibliographic_ids = [
            await bibliographic.add(test_database, edition_id, items[0]),
            await bibliographic.add(test_database, edition_id, items[1]),
        ]

        responses = [
            await client.get(f"/v2/bibliographic/{bibliographic_ids[0]}"),
            await client.get(f"/v2/bibliographic/{bibliographic_ids[1]}")
        ]

        types = [resp.json()["type"] for resp in responses]
        assert "colophon" in types
        assert "incipit" in types
        assert len(types) == 2


class TestDeleteBibliographic(TestAnnotationsEndpoints):
    """Tests for DELETE /v2/bibliographic/{bibliographic_id}"""

    async def _setup_bibliography_types(self, test_database) -> None:
        """Ensure BibliographyType nodes exist"""
        async with test_database.get_session() as session:
            await session.run("MERGE (:BibliographyType {name: 'colophon'})")

    async def test_delete_bibliographic_success(self, client, test_database, test_person_data):
        """Test successful bibliographic metadata deletion"""
        await self._setup_bibliography_types(test_database)
        person_id = await self._create_test_person(test_database, test_person_data)
        text_id = await self._create_test_text(test_database, person_id)
        edition_id = await self._create_test_edition(test_database, text_id, "0123456789")

        item = BibliographicMetadataInput(span=Span(start=0, end=10), type=BibliographyType.COLOPHON)
        bibliographic_id = await bibliographic.add(test_database, edition_id, item)

        get_response = await client.get(f"/v2/bibliographic/{bibliographic_id}")
        assert get_response.status_code == 200

        response = await client.delete(f"/v2/bibliographic/{bibliographic_id}")

        assert response.status_code == 204

        verify_response = await client.get(f"/v2/bibliographic/{bibliographic_id}")
        assert verify_response.status_code == 404

    async def test_delete_bibliographic_not_found(self, client, test_database):
        """Test deleting non-existent bibliographic (should succeed silently)"""
        response = await client.delete("/v2/bibliographic/nonexistent_id")

        assert response.status_code == 204


class TestAddAnnotationSpanBounds(TestAnnotationsEndpoints):
    """Tests that annotation spans must fit the edition's content length"""

    @pytest.mark.parametrize("inline", [False, True])
    @pytest.mark.parametrize(
        ("spans", "status"),
        [
            ([(0, 5), (6, 10)], 422),
            ([(0, 6), (5, 10)], 422),
            ([(5, 10), (0, 5)], 422),
            ([(0, 10), (5, 5)], 422),
            ([(0, 0), (0, 5), (5, 5), (5, 10)], 201),
            ([(2, 5), (5, 8)], 201),
        ],
    )
    async def test_segmentation_requires_contiguous_segments(
        self, client, test_database, test_person_data, inline, spans, status
    ):
        person_id = await self._create_test_person(test_database, test_person_data)
        text_id = await self._create_test_text(test_database, person_id)
        segmentation = {"segments": [{"lines": [{"start": start, "end": end}]} for start, end in spans]}
        if inline:
            response = await client.post(
                f"/v2/texts/{text_id}/editions",
                json={"metadata": {"type": "critical"}, "content": "0123456789", "segmentation": segmentation},
            )
        else:
            edition_id = await self._create_test_edition(
                test_database, text_id, "0123456789", edition_type=EditionType.CRITICAL
            )
            response = await client.post(f"/v2/editions/{edition_id}/segmentation", json=segmentation)
        assert response.status_code == status, response.text
        if status == 422:
            assert "contiguous" in response.text

    async def test_post_segmentation_rejects_span_beyond_content(self, client, test_database, test_person_data):
        """Test that a segmentation span past the end of the content is rejected"""
        person_id = await self._create_test_person(test_database, test_person_data)
        text_id = await self._create_test_text(test_database, person_id)
        edition_id = await self._create_test_edition(
            test_database, text_id, "0123456789", edition_type=EditionType.CRITICAL
        )

        response = await client.post(
            f"/v2/editions/{edition_id}/segmentation",
            json={"segments": [{"lines": [{"start": 0, "end": 99}]}]},
        )

        assert response.status_code == 422
        assert "detail" in response.json()

    async def test_post_durchen_rejects_span_beyond_content(self, client, test_database, test_person_data):
        """Test that a durchen note span past the end of the content is rejected"""
        person_id = await self._create_test_person(test_database, test_person_data)
        text_id = await self._create_test_text(test_database, person_id)
        edition_id = await self._create_test_edition(test_database, text_id, "0123456789")

        response = await client.post(
            f"/v2/editions/{edition_id}/durchens",
            json=[
                {"span": {"start": 0, "end": 5}, "text": "Valid note"},
                {"span": {"start": 0, "end": 99}, "text": "Invalid note"},
            ],
        )

        assert response.status_code == 422
        list_response = await client.get(f"/v2/editions/{edition_id}/durchens")
        assert list_response.status_code == 200
        assert list_response.json() == []

    async def test_post_yigchung_rejects_span_beyond_content(self, client, test_database, test_person_data):
        person_id = await self._create_test_person(test_database, test_person_data)
        text_id = await self._create_test_text(test_database, person_id)
        edition_id = await self._create_test_edition(test_database, text_id, "0123456789")

        response = await client.post(
            f"/v2/editions/{edition_id}/yigchungs",
            json=[
                {"span": {"start": 0, "end": 5}},
                {"span": {"start": 0, "end": 99}},
            ],
        )

        assert response.status_code == 422
        list_response = await client.get(f"/v2/editions/{edition_id}/yigchungs")
        assert list_response.status_code == 200
        assert list_response.json() == []

    async def test_post_segmentation_accepts_span_at_content_end(self, client, test_database, test_person_data):
        """Test that a span ending exactly at the content length is accepted"""
        person_id = await self._create_test_person(test_database, test_person_data)
        text_id = await self._create_test_text(test_database, person_id)
        edition_id = await self._create_test_edition(
            test_database, text_id, "0123456789", edition_type=EditionType.CRITICAL
        )

        response = await client.post(
            f"/v2/editions/{edition_id}/segmentation",
            json={"segments": [{"lines": [{"start": 0, "end": 10}]}]},
        )

        assert response.status_code == 201
        stored = await client.get(f"/v2/editions/{edition_id}/segmentation/segments")
        assert stored.status_code == 200
        assert [segment["lines"] for segment in stored.json()["items"]] == [[{"start": 0, "end": 10}]]


class TestAddAnnotationEditionNotFound(TestAnnotationsEndpoints):
    """Tests for annotation creation with non-existent edition"""

    async def test_add_bibliographic_edition_not_found(self, test_database):
        """Test that adding bibliographic metadata with non-existent edition raises DataNotFoundError"""
        from errors import DataNotFoundError

        async with test_database.get_session() as session:
            await session.run("MERGE (:BibliographyType {name: 'colophon'})")

        item = BibliographicMetadataInput(span=Span(start=0, end=10), type=BibliographyType.COLOPHON)

        with pytest.raises(DataNotFoundError) as exc_info:
            await bibliographic.add(test_database, "nonexistent_edition_id", item)

        assert "Edition with ID 'nonexistent_edition_id' not found" in str(exc_info.value)

    async def test_add_segmentation_edition_not_found(self, test_database):
        """Test that adding segmentation with non-existent edition raises DataNotFoundError"""
        from errors import DataNotFoundError

        segmentation = SegmentationInput(
            segments=[SegmentInput(lines=[Span(start=0, end=10)])]
        )

        with pytest.raises(DataNotFoundError) as exc_info:
            await segmentation_database.add(test_database, "nonexistent_edition_id", segmentation)

        assert "Edition with ID 'nonexistent_edition_id' not found" in str(exc_info.value)

    async def test_add_pagination_edition_not_found(self, test_database):
        """Test that adding pagination with non-existent edition raises DataNotFoundError"""
        from errors import DataNotFoundError

        pagination = PaginationInput(
            volumes=[Volume(pages=[Page(reference="1a", lines=[Span(start=0, end=10)])])]
        )

        with pytest.raises(DataNotFoundError) as exc_info:
            await pagination_database.add(test_database, "nonexistent_edition_id", pagination)

        assert "Edition with ID 'nonexistent_edition_id' not found" in str(exc_info.value)

    async def test_add_note_edition_not_found(self, test_database):
        """Test that adding durchen notes with non-existent edition raises DataNotFoundError"""
        from errors import DataNotFoundError

        async with test_database.get_session() as session:
            await session.run("MERGE (:NoteType {name: 'durchen'})")

        note = NoteInput(span=Span(start=0, end=10), text="Test note")

        with pytest.raises(DataNotFoundError) as exc_info:
            await note_database.add_durchen(test_database, "nonexistent_edition_id", note)

        assert "Edition with ID 'nonexistent_edition_id' not found" in str(exc_info.value)

    async def test_add_yigchung_edition_not_found(self, test_database):
        from errors import DataNotFoundError

        mark = MarkInput(span=Span(start=0, end=10))

        with pytest.raises(DataNotFoundError) as exc_info:
            await mark_database.add_yigchung(test_database, "nonexistent_edition_id", mark)

        assert "Edition with ID 'nonexistent_edition_id' not found" in str(exc_info.value)


class TestDeleteEditionWithAnnotations(TestAnnotationsEndpoints):
    """Tests for edition deletion with all annotation types"""

    async def test_delete_edition_deletes_all_annotations(self, client, test_database, test_person_data):
        """Test that deleting a edition deletes all associated annotations"""
        person_id = await self._create_test_person(test_database, test_person_data)
        text_id = await self._create_test_text(test_database, person_id)

        source_edition_id = await self._create_test_edition(
            test_database, text_id, "0123456789ABCDEFGHIJ", edition_type=EditionType.CRITICAL
        )
        target_edition_id = await self._create_test_edition(
            test_database, text_id, "KLMNOPQRSTUVWXYZ0123"
        )

        segmentation = SegmentationInput(
            segments=[SegmentInput(reference="source-1", lines=[Span(start=0, end=10)])]
        )
        await segmentation_database.add(test_database, source_edition_id, segmentation)

        pagination = PaginationInput(
            volumes=[Volume(pages=[Page(reference="1a", lines=[Span(start=0, end=10)])])]
        )
        pagination_id = await pagination_database.add(test_database, source_edition_id, pagination)

        bibliographic_item = BibliographicMetadataInput(span=Span(start=0, end=5), type=BibliographyType.COLOPHON)
        bibliographic_id = await bibliographic.add(test_database, source_edition_id, bibliographic_item)

        note_item = NoteInput(span=Span(start=5, end=10), text="Test note")
        note_id = await note_database.add_durchen(test_database, source_edition_id, note_item)

        [footnote_id] = await note_database.add_footnotes(
            test_database, source_edition_id, [FootnoteInput(position=20, text="Test footnote")]
        )

        mark_item = MarkInput(span=Span(start=10, end=15))
        mark_id = await mark_database.add_yigchung(test_database, source_edition_id, mark_item)

        await segmentation_database.add(
            test_database,
            target_edition_id,
            SegmentationInput(segments=[SegmentInput(reference="target-1", lines=[Span(start=0, end=10)])]),
        )
        source_segment = (
            await segmentation_database.get_segments_by_edition(test_database, source_edition_id, offset=0, limit=1)
        )[0]
        target_segment = (
            await segmentation_database.get_segments_by_edition(test_database, target_edition_id, offset=0, limit=1)
        )[0]
        alignment_response = await client.put(
            f"/v2/editions/{source_edition_id}/alignments/{target_edition_id}",
            json={"alignments": [{
                "source_segment_reference": source_segment.reference,
                "target_segment_reference": target_segment.reference,
            }]},
        )
        assert alignment_response.status_code == 204

        assert (await client.get(f"/v2/editions/{source_edition_id}/segmentation")).status_code == 200
        assert (await client.get(f"/v2/paginations/{pagination_id}")).status_code == 200
        assert (await client.get(f"/v2/bibliographic/{bibliographic_id}")).status_code == 200
        assert (await client.get(f"/v2/durchens/{note_id}")).status_code == 200
        assert (await client.get(f"/v2/footnotes/{footnote_id}")).status_code == 200
        assert (await client.get(f"/v2/yigchungs/{mark_id}")).status_code == 200
        alignment_get_response = await client.get(
            f"/v2/editions/{source_edition_id}/alignments/{target_edition_id}"
        )
        assert alignment_get_response.status_code == 200
        assert len(alignment_get_response.json()["items"]) == 1

        await edition.delete(test_database, source_edition_id)

        assert (await client.get(f"/v2/editions/{source_edition_id}/segmentation")).status_code == 404
        assert (await client.get(f"/v2/paginations/{pagination_id}")).status_code == 404
        assert (await client.get(f"/v2/bibliographic/{bibliographic_id}")).status_code == 404
        assert (await client.get(f"/v2/durchens/{note_id}")).status_code == 404
        assert (await client.get(f"/v2/footnotes/{footnote_id}")).status_code == 404
        assert (await client.get(f"/v2/yigchungs/{mark_id}")).status_code == 404
        alignment_get_response = await client.get(
            f"/v2/editions/{source_edition_id}/alignments/{target_edition_id}"
        )
        assert alignment_get_response.status_code == 404


class TestAnnotationEdgeCases(TestAnnotationsEndpoints):
    """Edge case tests for annotations endpoints"""

    async def test_special_characters_in_id(self, client, test_database):
        """Test handling of special characters in annotation IDs"""
        response = await client.get("/v2/editions/id-with-special%20chars/segmentation")

        assert response.status_code == 404

    async def test_very_long_id(self, client, test_database):
        """Test handling of very long annotation IDs"""
        long_id = "a" * 1000
        response = await client.get(f"/v2/editions/{long_id}/segmentation")

        assert response.status_code == 404


class TestAnnotationRoundTrip(TestAnnotationsEndpoints):
    """Round-trip tests: create via database, retrieve via API, delete via API"""

    async def test_segmentation_round_trip(self, client, test_database, test_person_data):
        """Test full lifecycle of a segmentation annotation"""
        person_id = await self._create_test_person(test_database, test_person_data)
        text_id = await self._create_test_text(test_database, person_id)
        edition_id = await self._create_test_edition(test_database, text_id, "Round trip test content")

        segmentation = SegmentationInput(
            segments=[
                SegmentInput(lines=[Span(start=0, end=10)]),
                SegmentInput(lines=[Span(start=10, end=23)]),
            ]
        )
        segmentation_id = await segmentation_database.add(test_database, edition_id, segmentation)

        get_response = await client.get(f"/v2/editions/{edition_id}/segmentation")
        assert get_response.status_code == 200
        assert get_response.json()["id"] == segmentation_id

        segments_response = await client.get(f"/v2/editions/{edition_id}/segmentation/segments")
        assert segments_response.status_code == 200
        data = segments_response.json()["items"]
        assert len(data) == 2

        delete_response = await client.delete(f"/v2/editions/{edition_id}/segmentation")
        assert delete_response.status_code == 204

        verify_response = await client.get(f"/v2/editions/{edition_id}/segmentation")
        assert verify_response.status_code == 404

    async def test_pagination_round_trip(self, client, test_database, test_person_data):
        """Test full lifecycle of a pagination annotation"""
        person_id = await self._create_test_person(test_database, test_person_data)
        text_id = await self._create_test_text(test_database, person_id)
        edition_id = await self._create_test_edition(
            test_database, text_id, "Pagination test content", edition_type=EditionType.CRITICAL
        )

        pagination = PaginationInput(
            volumes=[
                Volume(
                    pages=[
                        Page(reference="1a", lines=[Span(start=0, end=11)]),
                        Page(reference="1b", lines=[Span(start=11, end=23)]),
                    ],
                )
            ]
        )
        pagination_id = await pagination_database.add(test_database, edition_id, pagination)

        get_response = await client.get(f"/v2/paginations/{pagination_id}")
        assert get_response.status_code == 200
        data = get_response.json()
        assert data["id"] == pagination_id
        assert data["volumes"][0]["index"] == None
        assert len(data["volumes"][0]["pages"]) == 2

        delete_response = await client.delete(f"/v2/paginations/{pagination_id}")
        assert delete_response.status_code == 204

        verify_response = await client.get(f"/v2/paginations/{pagination_id}")
        assert verify_response.status_code == 404


class TestAddPagination(TestAnnotationsEndpoints):
    """Tests for POST /v2/editions/{edition_id}/pagination with multiple volumes"""

    async def test_add_pagination_multiple_volumes_success(self, client, test_database, test_person_data):
        """Test successful pagination creation with multiple volumes"""
        person_id = await self._create_test_person(test_database, test_person_data)
        text_id = await self._create_test_text(test_database, person_id)
        edition_id = await self._create_test_edition(
            test_database, text_id, "0" * 32, edition_type=EditionType.CRITICAL
        )

        # Volumes carve up one base text, so volume 2 continues where volume 1 ends.
        pagination_data = {
            "volumes": [
                {
                    "index": 1,
                    "pages": [
                        {"reference": "1a", "lines": [{"start": 0, "end": 8}]},
                        {"reference": "1b", "lines": [{"start": 8, "end": 16}]},
                    ]
                },
                {
                    "index": 2,
                    "pages": [
                        {"reference": "2a", "lines": [{"start": 16, "end": 24}]},
                        {"reference": "2b", "lines": [{"start": 24, "end": 32}]},
                    ]
                }
            ]
        }

        response = await client.post(f"/v2/editions/{edition_id}/pagination", json=pagination_data)
        assert response.status_code == 201
        pagination_id = response.json()["id"]

        # Test that GET returns all volumes
        get_response = await client.get(f"/v2/paginations/{pagination_id}")
        assert get_response.status_code == 200
        data = get_response.json()

        assert "volumes" in data
        assert len(data["volumes"]) == 2

        # Verify first volume
        assert data["volumes"][0]["index"] == 1
        assert len(data["volumes"][0]["pages"]) == 2
        assert data["volumes"][0]["pages"][0]["reference"] == "1a"
        assert data["volumes"][0]["pages"][1]["reference"] == "1b"

        # Verify second volume
        assert data["volumes"][1]["index"] == 2
        assert len(data["volumes"][1]["pages"]) == 2
        assert data["volumes"][1]["pages"][0]["reference"] == "2a"
        assert data["volumes"][1]["pages"][1]["reference"] == "2b"

    async def test_add_pagination_overlapping_volumes_fails(self, client, test_database, test_person_data):
        """Test that pagination creation fails when two volumes cover overlapping offsets"""
        person_id = await self._create_test_person(test_database, test_person_data)
        text_id = await self._create_test_text(test_database, person_id)
        edition_id = await self._create_test_edition(
            test_database, text_id, "0" * 32, edition_type=EditionType.CRITICAL
        )

        pagination_data = {
            "volumes": [
                {
                    "index": 1,
                    "pages": [
                        {"reference": "1a", "lines": [{"start": 0, "end": 8}]},
                        {"reference": "1b", "lines": [{"start": 8, "end": 16}]},
                    ]
                },
                {
                    "index": 2,
                    "pages": [
                        {"reference": "2a", "lines": [{"start": 12, "end": 20}]},
                    ]
                }
            ]
        }

        response = await client.post(f"/v2/editions/{edition_id}/pagination", json=pagination_data)
        assert response.status_code == 422
        errors = response.json()["errors"]
        assert any("overlap" in str(error).lower() for error in errors)

    async def test_add_pagination_volumes_ordered_against_index_fails(
        self, client, test_database, test_person_data
    ):
        """Test that pagination creation fails when a later volume covers earlier offsets"""
        person_id = await self._create_test_person(test_database, test_person_data)
        text_id = await self._create_test_text(test_database, person_id)
        edition_id = await self._create_test_edition(
            test_database, text_id, "0" * 32, edition_type=EditionType.CRITICAL
        )

        pagination_data = {
            "volumes": [
                {
                    "index": 1,
                    "pages": [
                        {"reference": "1a", "lines": [{"start": 16, "end": 24}]},
                    ]
                },
                {
                    "index": 2,
                    "pages": [
                        {"reference": "2a", "lines": [{"start": 0, "end": 8}]},
                    ]
                }
            ]
        }

        response = await client.post(f"/v2/editions/{edition_id}/pagination", json=pagination_data)
        assert response.status_code == 422

    async def test_add_pagination_adjacent_volumes_succeed(self, client, test_database, test_person_data):
        """Test that a volume starting exactly where the previous one ends is accepted"""
        person_id = await self._create_test_person(test_database, test_person_data)
        text_id = await self._create_test_text(test_database, person_id)
        edition_id = await self._create_test_edition(
            test_database, text_id, "0" * 16, edition_type=EditionType.CRITICAL
        )

        pagination_data = {
            "volumes": [
                {"index": 1, "pages": [{"reference": "1a", "lines": [{"start": 0, "end": 8}]}]},
                {"index": 2, "pages": [{"reference": "2a", "lines": [{"start": 8, "end": 16}]}]},
            ]
        }

        response = await client.post(f"/v2/editions/{edition_id}/pagination", json=pagination_data)
        assert response.status_code == 201
        stored = await pagination_database.get_all(test_database, edition_id)
        assert stored is not None
        assert [(volume.index, [(page.reference, [(line.start, line.end) for line in page.lines]) for page in volume.pages]) for volume in stored.volumes] == [(1, [("1a", [(0, 8)])]), (2, [("2a", [(8, 16)])])]

    @pytest.mark.parametrize("lines", [[], [{"start": 8, "end": 8}], [{"start": 8, "end": 8}] * 2])
    async def test_add_pagination_with_blank_page_fails(self, client, test_database, test_person_data, lines):
        """Pages must cover text, even when surrounded by valid pages."""
        person_id = await self._create_test_person(test_database, test_person_data)
        text_id = await self._create_test_text(test_database, person_id)
        edition_id = await self._create_test_edition(
            test_database, text_id, "0" * 16, edition_type=EditionType.CRITICAL
        )

        pagination_data = {
            "volumes": [
                {
                    "pages": [
                        {"reference": "1a", "lines": [{"start": 0, "end": 8}]},
                        {"reference": "1b", "lines": lines},
                        {"reference": "2a", "lines": [{"start": 8, "end": 16}]},
                    ]
                }
            ]
        }

        response = await client.post(f"/v2/editions/{edition_id}/pagination", json=pagination_data)
        assert response.status_code == 422, response.json()
        assert await pagination_database.get_all(test_database, edition_id) is None

        response = await client.post(
            f"/v2/texts/{text_id}/editions",
            json={
                "content": "0" * 16,
                "metadata": {"type": "diplomatic", "bdrc": "Wempty"},
                "pagination": pagination_data,
            },
        )
        assert response.status_code == 422, response.json()

    async def test_add_pagination_multiple_volumes_without_index_fails(self, client, test_database, test_person_data):
        """Test that pagination creation fails when multiple volumes don't specify indexes"""
        person_id = await self._create_test_person(test_database, test_person_data)
        text_id = await self._create_test_text(test_database, person_id)
        edition_id = await self._create_test_edition(
            test_database, text_id, "0123456789ABCDEF", edition_type=EditionType.CRITICAL
        )

        pagination_data = {
            "volumes": [
                {
                    "pages": [
                        {"reference": "1a", "lines": [{"start": 0, "end": 8}]},
                    ]
                },
                {
                    "pages": [
                        {"reference": "2a", "lines": [{"start": 0, "end": 10}]},
                    ]
                }
            ]
        }

        response = await client.post(f"/v2/editions/{edition_id}/pagination", json=pagination_data)
        assert response.status_code == 422
        errors = response.json()["errors"]

        # Should have validation error about missing index or invalid sequence
        assert any("index" in str(error).lower() or "sequence" in str(error).lower() for error in errors)

    async def test_add_pagination_multiple_volumes_same_index_fails(self, client, test_database, test_person_data):
        """Test that pagination creation fails when multiple volumes have the same index"""
        person_id = await self._create_test_person(test_database, test_person_data)
        text_id = await self._create_test_text(test_database, person_id)
        edition_id = await self._create_test_edition(
            test_database, text_id, "0123456789ABCDEF", edition_type=EditionType.CRITICAL
        )

        pagination_data = {
            "volumes": [
                {
                    "index": 1,
                    "pages": [
                        {"reference": "1a", "lines": [{"start": 0, "end": 8}]},
                    ]
                },
                {
                    "index": 1,
                    "pages": [
                        {"reference": "2a", "lines": [{"start": 0, "end": 10}]},
                    ]
                }
            ]
        }

        response = await client.post(f"/v2/editions/{edition_id}/pagination", json=pagination_data)
        assert response.status_code == 422
        errors = response.json()["errors"]

        # Should have validation error about duplicate indexes
        assert any("unique" in str(error).lower() or "duplicate" in str(error).lower() for error in errors)

    async def test_add_pagination_one_volume_without_index_among_many_fails(
        self, client, test_database, test_person_data
    ):
        """Test that a null index is rejected as soon as there is more than one volume"""
        person_id = await self._create_test_person(test_database, test_person_data)
        text_id = await self._create_test_text(test_database, person_id)
        edition_id = await self._create_test_edition(
            test_database, text_id, "0123456789ABCDEF", edition_type=EditionType.CRITICAL
        )

        pagination_data = {
            "volumes": [
                {"index": 34, "pages": [{"reference": "F.1.a", "lines": [{"start": 0, "end": 8}]}]},
                {"index": None, "pages": [{"reference": "F.1.b", "lines": [{"start": 8, "end": 16}]}]},
            ]
        }

        response = await client.post(f"/v2/editions/{edition_id}/pagination", json=pagination_data)
        assert response.status_code == 422
        assert any("multiple volumes must have indexes" in str(error) for error in response.json()["errors"])

    async def test_add_pagination_non_continuous_indexes_succeeds(self, client, test_database, test_person_data):
        """Test that volume indexes may skip numbers, since they are volume numbers in the source collection"""
        person_id = await self._create_test_person(test_database, test_person_data)
        text_id = await self._create_test_text(test_database, person_id)
        edition_id = await self._create_test_edition(
            test_database, text_id, "0123456789ABCDEF", edition_type=EditionType.CRITICAL
        )

        pagination_data = {
            "volumes": [
                {"index": 35, "pages": [{"reference": "F.1.a", "lines": [{"start": 8, "end": 16}]}]},
                {"index": 32, "pages": [{"reference": "F.146.a", "lines": [{"start": 0, "end": 8}]}]},
            ]
        }

        response = await client.post(f"/v2/editions/{edition_id}/pagination", json=pagination_data)
        assert response.status_code == 201, response.json()

        data = (await client.get(f"/v2/paginations/{response.json()['id']}")).json()
        assert [volume["index"] for volume in data["volumes"]] == [32, 35]

    async def test_add_pagination_single_volume_with_index_succeeds(self, client, test_database, test_person_data):
        """Test that a text found in one volume of a larger collection keeps that volume's number"""
        person_id = await self._create_test_person(test_database, test_person_data)
        text_id = await self._create_test_text(test_database, person_id)
        edition_id = await self._create_test_edition(
            test_database, text_id, "0123456789ABCDEF", edition_type=EditionType.CRITICAL
        )

        pagination_data = {
            "volumes": [{"index": 34, "pages": [{"reference": "F.144.b", "lines": [{"start": 0, "end": 8}]}]}]
        }

        response = await client.post(f"/v2/editions/{edition_id}/pagination", json=pagination_data)
        assert response.status_code == 201, response.json()

        data = (await client.get(f"/v2/paginations/{response.json()['id']}")).json()
        assert data["volumes"][0]["index"] == 34

    async def test_add_pagination_single_volume_without_index_succeeds(self, client, test_database, test_person_data):
        """Test that single volume without index succeeds (defaults to 0)"""
        person_id = await self._create_test_person(test_database, test_person_data)
        text_id = await self._create_test_text(test_database, person_id)
        edition_id = await self._create_test_edition(
            test_database, text_id, "0123456789ABCDEF", edition_type=EditionType.CRITICAL
        )

        pagination_data = {
            "volumes": [
                {
                    "pages": [
                        {"reference": "1a", "lines": [{"start": 0, "end": 8}]},
                    ]
                }
            ]
        }

        response = await client.post(f"/v2/editions/{edition_id}/pagination", json=pagination_data)
        assert response.status_code == 201
        pagination_id = response.json()["id"]

        # Verify the volume was created with default index 0
        get_response = await client.get(f"/v2/paginations/{pagination_id}")
        assert get_response.status_code == 200
        data = get_response.json()

        assert len(data["volumes"]) == 1
        assert data["volumes"][0]["index"] == None
