"""Transliteration editions: stored phonetics of a text, matched to its critical edition by segment reference."""

import pytest
from neo4j.exceptions import ClientError

from database import text
from database.neo4j_triggers import TRIGGERS
from models.text import TextInput

pytestmark = pytest.mark.asyncio(loop_scope="session")

TIBETAN = "ཀ་ཁ་ག་"
PHONETICS = "ka kha ga "
REFERENCES = ["1-1", "1-2", "1-3"]


async def _text(db, title: str) -> str:
    return await text.create(db, TextInput(title={"bo": title}, language="bo", category_id="category"))


def _segmentation(content: str, references: list[str | None]) -> dict:
    size = len(content) // len(references)
    bounds = [(i * size, len(content) if i == len(references) - 1 else (i + 1) * size) for i in range(len(references))]
    return {
        "segments": [
            {"lines": [{"start": start, "end": end}]} | ({"reference": ref} if ref else {})
            for (start, end), ref in zip(bounds, references, strict=True)
        ]
    }


async def _critical(client, text_id: str, references: list[str | None] = REFERENCES) -> str:
    response = await client.post(
        f"/v2/texts/{text_id}/editions",
        json={"metadata": {"type": "critical"}, "content": TIBETAN, "segmentation": _segmentation(TIBETAN, references)},
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _transliteration_body(
    source_id: str, *, script: str = "Latn", phonetics_for: str = "en", references: list[str | None] = REFERENCES
) -> dict:
    return {
        "metadata": {"type": "transliteration", "script": script, "phonetics_for": phonetics_for},
        "content": PHONETICS,
        "segmentation": _segmentation(PHONETICS, references),
        "transliteration_of": {"edition_id": source_id},
    }


async def _transliteration(client, text_id: str, source_id: str, **options) -> str:
    response = await client.post(f"/v2/texts/{text_id}/editions", json=_transliteration_body(source_id, **options))
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def _source(client, db) -> tuple[str, str]:
    text_id = await _text(db, "Monlam root")
    return text_id, await _critical(client, text_id)


async def _metadata(client, edition_id: str) -> dict:
    response = await client.get(f"/v2/editions/{edition_id}")
    assert response.status_code == 200, response.text
    return response.json()


async def _segments(client, edition_id: str) -> list[dict]:
    response = await client.get(f"/v2/editions/{edition_id}/segmentation/segments")
    assert response.status_code == 200, response.text
    return response.json()["items"]


async def test_transliteration_is_another_edition_of_the_text(client, test_database, mock_storage):
    text_id, source = await _source(client, test_database)
    edition = await _transliteration(client, text_id, source)

    metadata = await _metadata(client, edition)
    assert (metadata["type"], metadata["script"], metadata["text_id"]) == ("transliteration", "Latn", text_id)
    assert metadata["phonetics_for"] == "en"
    assert metadata["transliteration_of"] == {"edition_id": source, "stale": False}
    assert metadata["transliterations"] == []
    source_metadata = await _metadata(client, source)
    assert (source_metadata["script"], source_metadata["transliteration_of"]) == (None, None)
    assert source_metadata["phonetics_for"] is None
    assert source_metadata["transliterations"] == [edition]
    text_metadata = (await client.get(f"/v2/texts/{text_id}")).json()
    assert text_metadata["transliterations"] == [edition]
    assert sorted(text_metadata["editions"]) == sorted([source, edition])
    assert f"base_texts/{text_id}/{edition}.txt" in mock_storage._storage

    assert (await client.get(f"/v2/editions/{edition}/content")).json() == PHONETICS
    assert [segment["reference"] for segment in await _segments(client, edition)] == REFERENCES

    listed = (await client.get(f"/v2/texts/{text_id}/editions", params={"edition_type": "transliteration"})).json()
    assert [item["id"] for item in listed] == [edition]
    assert [item["id"] for item in (await client.get(f"/v2/editions/{source}/transliterations")).json()] == [edition]
    by_script = await client.get(f"/v2/editions/{source}/transliterations", params={"script": "Hant"})
    assert by_script.json() == []
    assert (await client.get(f"/v2/editions/{source}/transliterations", params={"script": "latin"})).status_code == 422
    for reader, expected in [("en", [edition]), ("en-GB", []), ("fr", [])]:
        by_reader = await client.get(f"/v2/editions/{source}/transliterations", params={"phonetics_for": reader})
        assert [item["id"] for item in by_reader.json()] == expected


async def test_several_transliterations_may_share_a_script(client, test_database):
    text_id, source = await _source(client, test_database)
    english = await _transliteration(client, text_id, source)
    french = await _transliteration(client, text_id, source, phonetics_for="fr", references=["1-1", "1-3", "1-2"])
    chinese = await _transliteration(client, text_id, source, script="Hant", phonetics_for="zh-Hant")
    second_english = await _transliteration(client, text_id, source)
    latin = (await client.get(f"/v2/editions/{source}/transliterations", params={"script": "Latn"})).json()
    assert sorted(item["id"] for item in latin) == sorted([english, french, second_english])
    listed = (await client.get(f"/v2/editions/{source}/transliterations")).json()
    assert [(item["script"], item["phonetics_for"]) for item in listed] == [
        ("Hant", "zh-Hant"), ("Latn", "en"), ("Latn", "en"), ("Latn", "fr")
    ]
    assert listed[0]["id"] == chinese and listed[3]["id"] == french
    by_reader = await client.get(
        f"/v2/editions/{source}/transliterations", params={"script": "Latn", "phonetics_for": "en"}
    )
    assert sorted(item["id"] for item in by_reader.json()) == sorted([english, second_english])


async def test_a_source_segment_without_a_reading_has_no_transliteration_segment(client, test_database):
    text_id = await _text(test_database, "With instruction")
    source = await _critical(client, text_id, ["1-1", None, "1-3"])
    edition = await _transliteration(client, text_id, source, references=["1-1", "1-3"])
    assert [segment["reference"] for segment in await _segments(client, edition)] == ["1-1", "1-3"]


async def test_editing_the_source_makes_the_transliteration_stale(client, test_database):
    text_id, source = await _source(client, test_database)
    edition = await _transliteration(client, text_id, source)
    before = (await _metadata(client, edition))["transliteration_of"]

    response = await client.patch(f"/v2/editions/{source}/content", json={"type": "insert", "position": 0, "text": "།"})
    assert response.status_code == 204, response.text
    assert (await _metadata(client, edition))["transliteration_of"] == before | {"stale": True}

    # Editing the transliteration's own text does not make it current again.
    response = await client.patch(f"/v2/editions/{edition}/content", json={"type": "insert", "position": 0, "text": "/"})
    assert response.status_code == 204, response.text
    assert (await _metadata(client, edition))["transliteration_of"]["stale"] is True

    # Once an editor has checked it against the new source, confirming makes it current again.
    response = await client.post(f"/v2/editions/{edition}/transliteration/confirm")
    assert response.status_code == 200, response.text
    assert response.json()["transliteration_of"] == before
    assert (await _metadata(client, edition))["transliteration_of"] == before


async def _confirm(client, edition_id: str):
    return await client.post(f"/v2/editions/{edition_id}/transliteration/confirm")


async def test_removing_a_source_segment_leaves_the_transliteration_stale_until_fixed(client, test_database):
    text_id, source = await _source(client, test_database)
    edition = await _transliteration(client, text_id, source)

    # Deleting the whole of segment 1-2 removes it from the source. The transliteration keeps its 1-2 and turns stale.
    response = await client.patch(f"/v2/editions/{source}/content", json={"type": "delete", "start": 2, "end": 4})
    assert response.status_code == 204, response.text
    assert [segment["reference"] for segment in await _segments(client, source)] == ["1-1", "1-3"]
    assert [segment["reference"] for segment in await _segments(client, edition)] == REFERENCES
    assert (await _metadata(client, edition))["transliteration_of"]["stale"] is True

    # It cannot be confirmed while it still names 1-2.
    response = await _confirm(client, edition)
    assert response.status_code == 409
    assert "1-2" in response.text
    assert (await _metadata(client, edition))["transliteration_of"]["stale"] is True

    # The editor deletes the phonetics of 1-2 ("kha", the whole of that segment), then confirms.
    response = await client.patch(f"/v2/editions/{edition}/content", json={"type": "delete", "start": 3, "end": 6})
    assert response.status_code == 204, response.text
    assert [segment["reference"] for segment in await _segments(client, edition)] == ["1-1", "1-3"]
    response = await _confirm(client, edition)
    assert response.status_code == 200, response.text
    assert response.json()["transliteration_of"] == {"edition_id": source, "stale": False}


async def test_confirm_only_applies_to_transliterations(client, test_database):
    _, source = await _source(client, test_database)
    assert (await _confirm(client, source)).status_code == 422
    assert (await _confirm(client, "missing")).status_code == 404


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"references": ["1-1", "1-2", "9-9"]}, "not segments of source edition"),
        ({"references": ["1-1", None, "1-3"]}, "needs the reference"),
        ({"references": ["1-1", "1-1", "1-3"]}, "unique"),
        ({"script": "latin"}, "pattern"),
    ],
)
async def test_rejects_segments_and_scripts_that_do_not_fit(client, test_database, change, message):
    text_id, source = await _source(client, test_database)
    response = await client.post(f"/v2/texts/{text_id}/editions", json=_transliteration_body(source, **change))
    assert response.status_code == 422, response.text
    assert message in response.text


@pytest.mark.parametrize(
    "body",
    [
        {"metadata": {"type": "transliteration"}},
        {"metadata": {"type": "transliteration", "script": "Latn"}},
        {"metadata": {"type": "transliteration", "phonetics_for": "en"}},
        {"metadata": {"type": "critical", "script": "Latn"}},
        {"metadata": {"type": "critical", "phonetics_for": "en"}},
        {"metadata": {"type": "critical"}},
        {"pagination": {"volumes": []}},
        {"segmentation": None},
    ],
)
async def test_only_transliterations_take_a_script_and_a_source(client, test_database, body):
    text_id, source = await _source(client, test_database)
    response = await client.post(f"/v2/texts/{text_id}/editions", json=_transliteration_body(source) | body)
    assert response.status_code == 422, response.text


async def test_phonetics_for_is_kept_as_given(client, test_database):
    text_id, source = await _source(client, test_database)
    edition = await _transliteration(client, text_id, source, phonetics_for="Wylie learners")
    assert (await _metadata(client, edition))["phonetics_for"] == "Wylie learners"
    response = await client.post(f"/v2/texts/{text_id}/editions", json=_transliteration_body(source, phonetics_for=""))
    assert response.status_code == 422, response.text


async def test_source_must_be_the_critical_edition_of_the_same_text(client, test_database):
    text_id, source = await _source(client, test_database)
    other_text = await _text(test_database, "Another root")
    response = await client.post(f"/v2/texts/{other_text}/editions", json=_transliteration_body(source))
    assert response.status_code == 422
    assert "same text" in response.text

    edition = await _transliteration(client, text_id, source)
    response = await client.post(f"/v2/texts/{text_id}/editions", json=_transliteration_body(edition))
    assert response.status_code == 422
    assert "critical edition" in response.text

    response = await client.post(f"/v2/texts/{text_id}/editions", json=_transliteration_body("missing"))
    assert response.status_code == 404


async def test_source_keeps_what_its_transliterations_use(client, test_database):
    text_id, source = await _source(client, test_database)
    edition = await _transliteration(client, text_id, source)

    response = await client.delete(f"/v2/editions/{source}/segmentation")
    assert response.status_code == 409
    assert edition in response.text
    response = await client.delete(f"/v2/editions/{source}")
    assert response.status_code == 409
    assert edition in response.text

    assert (await client.delete(f"/v2/editions/{edition}")).status_code == 204
    assert (await client.get(f"/v2/editions/{source}/transliterations")).json() == []
    assert (await _metadata(client, source))["transliterations"] == []
    assert (await client.get(f"/v2/texts/{text_id}")).json()["transliterations"] == []
    assert (await client.delete(f"/v2/editions/{source}/segmentation")).status_code == 204


async def test_resegmenting_a_transliteration_checks_its_references(client, test_database):
    text_id, source = await _source(client, test_database)
    edition = await _transliteration(client, text_id, source)
    assert (await client.delete(f"/v2/editions/{edition}/segmentation")).status_code == 204

    bad = _segmentation(PHONETICS, ["1-1", "1-2", "2-1"])
    response = await client.post(f"/v2/editions/{edition}/segmentation", json=bad)
    assert response.status_code == 422
    assert "2-1" in response.text
    response = await client.post(f"/v2/editions/{edition}/segmentation", json=_segmentation(PHONETICS, [None, "1-2"]))
    assert response.status_code == 422

    good = _segmentation(PHONETICS, ["1-1", "1-2"])
    assert (await client.post(f"/v2/editions/{edition}/segmentation", json=good)).status_code == 201


async def test_related_lookups_leave_transliterations_out(client, test_database):
    """Transliterations have their own endpoints; related editions and segments are for translations and the like."""
    text_id, source = await _source(client, test_database)
    edition = await _transliteration(client, text_id, source)
    translation_text = await text.create(
        test_database, TextInput(title={"en": "Monlam root in English"}, language="en", translation_of=text_id)
    )
    translation = await _critical(client, translation_text)

    for edition_id, expected in ((source, [translation]), (translation, [source]), (edition, [])):
        related = (await client.get(f"/v2/editions/{edition_id}/related")).json()
        assert [item["id"] for item in related] == expected

    source_segment = (await _segments(client, source))[1]
    response = await client.get(f"/v2/segments/{source_segment['id']}/related")
    assert response.status_code == 200, response.text
    assert response.json()["items"] == []


async def test_an_excerpt_cannot_use_a_transliteration(client, test_database):
    text_id, source = await _source(client, test_database)
    edition = await _transliteration(client, text_id, source)
    selection = await _text(test_database, "Selection")
    response = await client.post(
        f"/v2/texts/{selection}/editions",
        json={"metadata": {"type": "excerpt"}, "excerpt_of": {"edition_id": edition, "spans": [{"start": 0, "end": 3}]}},
    )
    assert response.status_code == 422
    assert "transliteration" in response.text


# Edits made straight in the database, past the API's own checks, so the triggers must notice what each one breaks.
_SEGMENTS = "MATCH (:Edition {id: $edition})-[:HAS_SEGMENTATION]->(:Segmentation)<-[:SEGMENT_OF]-(segment:Segment)"
_SOURCE_SEGMENT = _SEGMENTS.replace("$edition", "$source") + " WHERE segment.reference = '1-2'"
_TRANSLITERATION_SEGMENT = _SEGMENTS.replace("$edition", "$transliteration") + " WHERE segment.reference = '1-2'"
REJECTED_EDITS = {
    "delete a source segment it renders": (
        f"{_SOURCE_SEGMENT} OPTIONAL MATCH (line:Span)-[:SPAN_OF]->(segment) DETACH DELETE line, segment",
        "enforce_transliteration_segment_reference",
    ),
    "rename a source segment's reference": (
        f"{_SOURCE_SEGMENT} SET segment.reference = '1-2a'",
        "enforce_transliteration_segment_reference",
    ),
    "point a transliteration segment at a missing reference": (
        f"{_TRANSLITERATION_SEGMENT} SET segment.reference = '9-9'",
        "enforce_transliteration_segment_reference",
    ),
    "rename every transliteration reference at once": (
        f"{_SEGMENTS.replace('$edition', '$transliteration')} SET segment.reference = segment.reference + 'x'",
        "enforce_transliteration_segment_reference",
    ),
    "repeat a reference in a segmentation": (
        # On the transliteration side, so 1-2 still exists in the source and only uniqueness breaks.
        f"{_SEGMENTS.replace('$edition', '$transliteration')} WHERE segment.reference = '1-3' "
        "SET segment.reference = '1-2'",
        "enforce_segment_reference_unique",
    ),
    "confirm while a removed source segment is still named": (
        f"""MATCH (source:Edition {{id: $source}}) SET source.content_key = source.content_key + '-v2'
            WITH source
            MATCH (:Edition {{id: $transliteration}})-[link:TRANSLITERATION_OF]->(source)
            SET link.content_key = source.content_key
            WITH count(*) AS confirmed
            {_SOURCE_SEGMENT} OPTIONAL MATCH (line:Span)-[:SPAN_OF]->(segment) DETACH DELETE line, segment""",
        "enforce_transliteration_segment_reference",
    ),
    "remove the transliteration link": (
        "MATCH (:Edition {id: $transliteration})-[link:TRANSLITERATION_OF]->() DELETE link",
        "enforce_edition_transliteration_of_when_1",
    ),
    "retype the transliteration": (
        """MATCH (edition:Edition {id: $transliteration})-[old:HAS_TYPE]->()
           MERGE (collated:EditionType {name: 'collated'})
           DELETE old CREATE (edition)-[:HAS_TYPE]->(collated)""",
        "enforce_edition_has_type_when_3|enforce_transliteration_script|enforce_transliteration_phonetics_for",
    ),
    "remove phonetics_for": (
        "MATCH (edition:Edition {id: $transliteration}) REMOVE edition.phonetics_for",
        "enforce_transliteration_phonetics_for",
    ),
    "give the critical edition phonetics_for": (
        "MATCH (source:Edition {id: $source}) SET source.phonetics_for = 'en'",
        "enforce_transliteration_phonetics_for",
    ),
}
ACCEPTED_EDITS = {
    "rename a reference on both sides": f"""
        {_SOURCE_SEGMENT} SET segment.reference = '1-2a'
        WITH count(*) AS renamed
        {_TRANSLITERATION_SEGMENT} SET segment.reference = '1-2a'""",
    "rename every reference on both sides": f"""
        MATCH (edition:Edition) WHERE edition.id IN [$source, $transliteration]
        MATCH (edition)-[:HAS_SEGMENTATION]->(:Segmentation)<-[:SEGMENT_OF]-(segment:Segment)
        SET segment.reference = 'v2-' + segment.reference""",
}


async def _run(db, query: str, **params) -> None:
    async with db.get_session() as session:
        await (await session.run(query, **params)).consume()


@pytest.mark.parametrize("edit", REJECTED_EDITS)
async def test_triggers_reject_edits_that_break_the_reference_match(client, test_database, edit):
    text_id, source = await _source(client, test_database)
    transliteration = await _transliteration(client, text_id, source)
    query, rule = REJECTED_EDITS[edit]
    with pytest.raises(ClientError, match=rule):
        await _run(test_database, query, source=source, transliteration=transliteration)


@pytest.mark.parametrize("edit", ACCEPTED_EDITS)
async def test_triggers_accept_edits_that_keep_the_reference_match(client, test_database, edit):
    text_id, source = await _source(client, test_database)
    transliteration = await _transliteration(client, text_id, source)
    await _run(test_database, ACCEPTED_EDITS[edit], source=source, transliteration=transliteration)
    source_references = [segment["reference"] for segment in await _segments(client, source)]
    assert source_references == [segment["reference"] for segment in await _segments(client, transliteration)]


async def test_a_stale_transliteration_may_name_segments_the_source_no_longer_has(client, test_database):
    text_id, source = await _source(client, test_database)
    transliteration = await _transliteration(client, text_id, source)
    await _run(
        test_database,
        f"""MATCH (source:Edition {{id: $source}}) SET source.content_key = source.content_key + '-v2'
            WITH count(*) AS edited
            {_SOURCE_SEGMENT} OPTIONAL MATCH (line:Span)-[:SPAN_OF]->(segment) DETACH DELETE line, segment""",
        source=source,
    )
    assert (await _metadata(client, transliteration))["transliteration_of"]["stale"] is True
    assert [segment["reference"] for segment in await _segments(client, transliteration)] == REFERENCES


async def test_moving_the_source_to_another_text_is_caught_only_by_the_audit(client, test_database):
    """A known limitation: the same-text rule rechecks the transliteration, not its source, at write time."""
    text_id, source = await _source(client, test_database)
    transliteration = await _transliteration(client, text_id, source)
    other = await _text(test_database, "Another root")
    await _run(
        test_database,
        """MATCH (edition:Edition {id: $source})-[old:EDITION_OF]->(), (other:Text {id: $other})
           DELETE old CREATE (edition)-[:EDITION_OF]->(other)""",
        source=source,
        other=other,
    )
    rule = next(trigger for trigger in TRIGGERS if trigger.name == "enforce_transliteration_edition")
    async with test_database.get_session() as session:
        found = await (await session.run(rule.audit_query())).data()
    assert {"violating_id": transliteration, "rule": "enforce_transliteration_same_text"} in found
