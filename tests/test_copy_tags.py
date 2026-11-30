"""Integration tests for scripts.copy_tags."""

import sys

import pytest

from database import application
from errors import DataConflictError, DataNotFoundError, DataValidationError
from scripts import copy_tags
from tests.test_tags import _create_tag, _create_text, _items, _seed_person

SOURCE = "test_application"
TARGET = "lbdfi"
SOURCE_HEADER = {"X-Application": SOURCE}
TARGET_HEADER = {"X-Application": TARGET}


@pytest.fixture
async def target_app(test_database):
    await application.create(test_database, TARGET, TARGET)
    await _seed_person(test_database)
    return TARGET


async def _tags(client, header) -> dict[str, dict]:
    response = await client.get("/v2/tags/", headers=header)
    assert response.status_code == 200, response.text
    return {t["title"]["en"]: t for t in response.json()}


async def _text_tag_ids(client, text_id, header) -> list[str]:
    response = await client.get(f"/v2/texts/{text_id}", headers=header)
    assert response.status_code == 200, response.text
    return response.json()["tag_ids"]


async def _segment(client) -> str:
    text_id = await _create_text(client)
    response = await client.post(
        f"/v2/texts/{text_id}/editions",
        json={
            "metadata": {"type": "critical"},
            "content": "x",
            "segmentation": {"segments": [{"lines": [{"start": 0, "end": 1}]}]},
        },
    )
    assert response.status_code == 201, response.text
    segments = await client.get(f"/v2/editions/{response.json()['id']}/segmentation/segments")
    return segments.json()["items"][0]["id"]


async def _segment_tag_ids(test_database, segment_id) -> set[str]:
    records = await test_database.query(
        "MATCH (:Segment {id: $id})-[:HAS_TAG]->(t:Tag) RETURN t.id AS id", id=segment_id
    )
    return {record["id"] for record in records}


@pytest.mark.asyncio(loop_scope="session")
class TestCopyTags:
    async def test_copies_titles_and_descriptions_as_new_tags(self, client, test_database, target_app):
        chants = await _create_tag(
            client,
            {"title": {"en": "Chants", "bo": "གདངས།"}, "description": {"en": "Texts to chant"}},
        )
        await _create_tag(client, {"title": {"en": "Prayers"}})

        result, _ = await copy_tags.copy(test_database, SOURCE, TARGET)

        assert result.tags == 2
        copies = await _tags(client, TARGET_HEADER)
        assert set(copies) == {"Chants", "Prayers"}
        assert copies["Chants"]["title"] == {"en": "Chants", "bo": "གདངས།"}
        assert copies["Chants"]["description"] == {"en": "Texts to chant"}
        assert copies["Prayers"]["description"] is None
        assert copies["Chants"]["id"] != chants
        assert set(await _tags(client, SOURCE_HEADER)) == {"Chants", "Prayers"}

    async def test_copies_get_their_own_names(self, test_database, target_app, client):
        await _create_tag(client, {"title": {"en": "Chants"}, "description": {"en": "Texts to chant"}})
        await copy_tags.copy(test_database, SOURCE, TARGET)

        [record] = await test_database.query(
            """
            MATCH (t:Tag)-[:HAS_TITLE|HAS_DESCRIPTION]->(n:Nomen)
            RETURN count(DISTINCT t) AS tags, count(n) AS links, count(DISTINCT n) AS names
            """
        )
        assert record["tags"] == 2
        assert record["links"] == record["names"] == 4

    async def test_tags_the_same_works_and_segments(self, client, test_database, target_app):
        chants = await _create_tag(client, {"title": {"en": "Chants"}})
        tagged = await _create_text(client, tag_ids=[chants])
        untagged = await _create_text(client)
        segment_id = await _segment(client)
        response = await client.post(f"/v2/segments/{segment_id}/tags/{chants}", headers=SOURCE_HEADER)
        assert response.status_code == 204, response.text

        preview = await copy_tags.preview(test_database, SOURCE, TARGET)
        result, _ = await copy_tags.copy(test_database, SOURCE, TARGET)

        copy = (await _tags(client, TARGET_HEADER))["Chants"]["id"]
        assert result.work_links == preview["work_links"] == 1
        assert result.segment_links == preview["segment_links"] == 1
        assert len(result.work_ids) == 1
        assert await _text_tag_ids(client, tagged, TARGET_HEADER) == [copy]
        assert await _text_tag_ids(client, tagged, SOURCE_HEADER) == [chants]
        assert await _text_tag_ids(client, untagged, TARGET_HEADER) == []
        assert await _segment_tag_ids(test_database, segment_id) == {chants, copy}

        response = await client.get("/v2/texts/", params={"tag_id": copy}, headers=TARGET_HEADER)
        assert [text["id"] for text in _items(response.json())] == [tagged]

    async def test_applications_curate_independently_afterwards(self, client, test_database, target_app):
        chants = await _create_tag(client, {"title": {"en": "Chants"}})
        first = await _create_text(client, tag_ids=[chants])
        second = await _create_text(client, tag_ids=[chants])
        await copy_tags.copy(test_database, SOURCE, TARGET)
        copy = (await _tags(client, TARGET_HEADER))["Chants"]["id"]

        response = await client.delete(f"/v2/texts/{first}/tags/{copy}", headers=TARGET_HEADER)
        assert response.status_code == 204, response.text
        new = await _create_text(client)
        response = await client.post(f"/v2/texts/{new}/tags/{copy}", headers=TARGET_HEADER)
        assert response.status_code == 204, response.text

        async def chant_ids(tag_id, header):
            response = await client.get("/v2/texts/", params={"tag_id": tag_id}, headers=header)
            return {text["id"] for text in _items(response.json())}

        assert await chant_ids(copy, TARGET_HEADER) == {second, new}
        assert await chant_ids(chants, SOURCE_HEADER) == {first, second}

        response = await client.delete(f"/v2/tags/{copy}", headers=TARGET_HEADER)
        assert response.status_code == 204, response.text
        assert set(await _tags(client, SOURCE_HEADER)) == {"Chants"}
        assert await chant_ids(chants, SOURCE_HEADER) == {first, second}

    async def test_source_without_tags_copies_nothing(self, test_database, target_app):
        result, _ = await copy_tags.copy(test_database, SOURCE, TARGET)

        assert result == copy_tags.TagCopy(tags=0, work_links=0, segment_links=0, work_ids=[])

    async def test_refuses_a_target_that_already_has_tags(self, client, test_database, target_app):
        await _create_tag(client, {"title": {"en": "Chants"}})
        await copy_tags.copy(test_database, SOURCE, TARGET)

        with pytest.raises(DataConflictError, match="already has 1 tag"):
            await copy_tags.copy(test_database, SOURCE, TARGET)
        assert set(await _tags(client, TARGET_HEADER)) == {"Chants"}

    async def test_refuses_unknown_or_identical_applications(self, test_database, target_app):
        with pytest.raises(DataNotFoundError, match="'missing' not found"):
            await copy_tags.copy(test_database, "missing", TARGET)
        with pytest.raises(DataNotFoundError, match="'missing' not found"):
            await copy_tags.copy(test_database, SOURCE, "missing")
        with pytest.raises(DataValidationError, match="must differ"):
            await copy_tags.copy(test_database, SOURCE, SOURCE)

    async def test_conflicting_source_titles_roll_back_the_whole_copy(self, client, test_database, target_app):
        await _create_tag(client, {"title": {"en": "Chants"}})
        prayers = await _create_tag(client, {"title": {"en": "Prayers"}})
        # Simulate existing data that predates title validation.
        await test_database.query(
            """
            MATCH (:Tag {id: $id})-[:HAS_TITLE]->(:Nomen)-[:HAS_LOCALIZATION]->(title:LocalizedText)
            SET title.text = 'Chants'
            """,
            write=True, id=prayers,
        )

        with pytest.raises(DataValidationError, match="already exists"):
            await copy_tags.copy(test_database, SOURCE, TARGET)
        assert await _tags(client, TARGET_HEADER) == {}


class _RecordingCatalog:
    def __init__(self, fail_on: str | None = None) -> None:
        self.indexed: list[tuple[str, str]] = []
        self._fail_on = fail_on

    async def index_entity(self, kind, entity_id, db):
        if entity_id == self._fail_on:
            raise RuntimeError("search is down")
        self.indexed.append((kind, entity_id))


@pytest.mark.asyncio(loop_scope="session")
class TestCopyTagsScript:
    async def test_preview_counts_without_writing(self, client, test_database, target_app):
        chants = await _create_tag(client, {"title": {"en": "Chants"}})
        await _create_text(client, tag_ids=[chants])

        counts = await copy_tags.preview(test_database, SOURCE, TARGET)

        assert counts == {"tags": 1, "work_links": 1, "segment_links": 0, "target_tags": 0, "missing": []}
        assert await _tags(client, TARGET_HEADER) == {}

    async def test_preview_reports_missing_applications(self, test_database, target_app):
        counts = await copy_tags.preview(test_database, "missing", TARGET)

        assert counts["missing"] == ["missing"]
        assert counts["tags"] == 0

    async def test_copy_refreshes_search_for_tagged_texts(self, client, test_database, target_app):
        chants = await _create_tag(client, {"title": {"en": "Chants"}})
        prayers = await _create_tag(client, {"title": {"en": "Prayers"}})
        tagged = await _create_text(client, tag_ids=[chants, prayers])
        await _create_text(client)
        catalog = _RecordingCatalog()

        result, failed = await copy_tags.copy(test_database, SOURCE, TARGET, catalog)

        assert result.tags == result.work_links == 2
        assert len(result.work_ids) == 1
        assert failed == []
        assert catalog.indexed == [("text", tagged)]

    async def test_copy_reports_texts_whose_search_refresh_failed(self, client, test_database, target_app):
        chants = await _create_tag(client, {"title": {"en": "Chants"}})
        first = await _create_text(client, tag_ids=[chants])
        second = await _create_text(client, tag_ids=[chants])
        catalog = _RecordingCatalog(fail_on=first)

        result, failed = await copy_tags.copy(test_database, SOURCE, TARGET, catalog)

        assert failed == [first]
        assert catalog.indexed == [("text", second)]
        assert result.work_links == 2
        assert set(await _tags(client, TARGET_HEADER)) == {"Chants"}
