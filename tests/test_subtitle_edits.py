"""Content edits keep each source segment's subtitle pieces covering it end to end, or are rejected."""

import pytest

from database import text
from models.text import TextInput
from tests.test_alignments import _subtitled_edition

# _subtitled_edition: content "0123456789", source 1 [0,5) and 2 [5,10), subtitles 1:1 [0,3), 1:2 [3,5), 2:1 [5,10).


async def _layout(client, edition_id: str, segmentation_type: str) -> list[tuple[str, int, int]]:
    response = await client.get(f"/v2/editions/{edition_id}/segmentation/segments", params={"type": segmentation_type})
    return [
        (segment["reference"], segment["lines"][0]["start"], segment["lines"][-1]["end"])
        for segment in response.json()["items"]
    ]


@pytest.mark.asyncio(loop_scope="session")
class TestSubtitleContentEdits:
    @pytest.mark.parametrize(
        ("operation", "source", "subtitle"),
        [
            (
                {"type": "replace", "start": 1, "end": 2, "text": "XY"},
                [("1", 0, 6), ("2", 6, 11)],
                [("1:1", 0, 4), ("1:2", 4, 6), ("2:1", 6, 11)],
            ),
            (
                {"type": "insert", "position": 5, "text": "X"},
                [("1", 0, 6), ("2", 6, 11)],
                [("1:1", 0, 3), ("1:2", 3, 6), ("2:1", 6, 11)],
            ),
            (
                {"type": "replace", "start": 5, "end": 10, "text": "XYZ"},
                [("1", 0, 5), ("2", 5, 8)],
                [("1:1", 0, 3), ("1:2", 3, 5), ("2:1", 5, 8)],
            ),
            (
                {"type": "replace", "start": 3, "end": 7, "text": "XY"},
                [("1", 0, 5), ("2", 5, 8)],
                [("1:1", 0, 3), ("1:2", 3, 5), ("2:1", 5, 8)],
            ),
            (
                {"type": "insert", "position": 0, "text": "X"},
                [("1", 0, 6), ("2", 6, 11)],
                [("1:1", 0, 4), ("1:2", 4, 6), ("2:1", 6, 11)],
            ),
            (
                {"type": "insert", "position": 10, "text": "X"},
                [("1", 0, 5), ("2", 5, 11)],
                [("1:1", 0, 3), ("1:2", 3, 5), ("2:1", 5, 11)],
            ),
        ],
        ids=[
            "inside-a-piece",
            "at-a-source-boundary",
            "whole-source-segment",
            "across-two-source-segments",
            "at-the-start",
            "at-the-end",
        ],
    )
    async def test_edits_that_keep_the_pieces_covering_their_source_are_accepted(
        self, client, test_database, operation, source, subtitle
    ):
        edition_id, _ = await _subtitled_edition(client, test_database, f"Subtitle Edit {operation['type']}")
        response = await client.patch(f"/v2/editions/{edition_id}/content", json=operation)
        assert response.status_code == 204, response.json()
        assert await _layout(client, edition_id, "source") == source
        assert await _layout(client, edition_id, "subtitle") == subtitle

    @pytest.mark.parametrize(
        ("operation", "problem"),
        [
            ({"type": "delete", "start": 0, "end": 3}, "Subtitle segment '1:2': Reference must be '1:1', found '1:2'"),
            (
                {"type": "replace", "start": 3, "end": 10, "text": "XYZ"},
                "Subtitle segment '1:2': Reference must be '2:1', found '1:2'",
            ),
        ],
        ids=["removes-a-piece", "moves-a-piece-into-the-next-source-segment"],
    )
    async def test_edits_that_break_the_pieces_are_rejected_and_change_nothing(
        self, client, test_database, operation, problem
    ):
        edition_id, _ = await _subtitled_edition(client, test_database, f"Subtitle Edit Rejected {operation['type']}")
        response = await client.patch(f"/v2/editions/{edition_id}/content", json=operation)
        assert response.status_code == 422
        body = response.json()
        assert body["detail"] == (
            f"The edit breaks the subtitle segmentation; delete it, edit the content, then add it again: {problem}"
        )
        assert body["errors"] == [{"detail": problem, "pointer": "#/body"}]

        assert (await client.get(f"/v2/editions/{edition_id}/content")).json() == "0123456789"
        assert await _layout(client, edition_id, "source") == [("1", 0, 5), ("2", 5, 10)]
        assert await _layout(client, edition_id, "subtitle") == [("1:1", 0, 3), ("1:2", 3, 5), ("2:1", 5, 10)]

    async def test_a_rejected_edit_leaves_excerpt_editions_unchanged(self, client, test_database):
        edition_id, _ = await _subtitled_edition(client, test_database, "Subtitle Edit Excerpt Source")
        text_id = (await client.get(f"/v2/editions/{edition_id}")).json()["text_id"]
        part_id = await text.create(
            test_database, TextInput(title={"en": "Subtitle Edit Excerpt"}, language="en", category_id="category", part_of=text_id)
        )
        response = await client.post(
            f"/v2/texts/{part_id}/editions",
            json={"metadata": {"type": "excerpt"}, "excerpt_of": {"edition_id": edition_id, "spans": [{"start": 2, "end": 8}]}},
        )
        assert response.status_code == 201, response.json()
        excerpt_id = response.json()["id"]

        edit = {"type": "replace", "start": 3, "end": 10, "text": "XYZ"}
        assert (await client.patch(f"/v2/editions/{edition_id}/content", json=edit)).status_code == 422
        assert (await client.get(f"/v2/editions/{excerpt_id}/content")).json() == "234567"
        excerpt_of = (await client.get(f"/v2/editions/{excerpt_id}")).json()["excerpt_of"]
        assert excerpt_of["spans"] == [{"start": 2, "end": 8}]
