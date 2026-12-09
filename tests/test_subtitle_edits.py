"""Content edits move subtitle boundaries with the display boundaries, and reject a removed piece that leaves a gap."""

import pytest

from database import text
from identifier import generate_id
from models.text import TextInput
from tests.test_alignments import _create_person, _create_text, _subtitled_edition

# _subtitled_edition: content "0123456789", display 1 [0,5) and 2 [5,10), subtitles 1:1 [0,3), 1:2 [3,5), 2:1 [5,10).
UNCHANGED_DISPLAY = [("1", 0, 5), ("2", 5, 10)]
UNCHANGED_SUBTITLE = [("1:1", 0, 3), ("1:2", 3, 5), ("2:1", 5, 10)]


async def _layout(client, edition_id: str, segmentation_type: str) -> list[tuple[str, int, int]]:
    response = await client.get(f"/v2/editions/{edition_id}/segmentation/segments", params={"type": segmentation_type})
    if response.status_code == 404:
        return []
    return [
        (segment["reference"], segment["lines"][0]["start"], segment["lines"][-1]["end"])
        for segment in response.json()["items"]
    ]


async def _one_display_segment_in_three_pieces(client, test_database) -> str:
    """Content "0123456789", display 1 [0,10), subtitles 1:1 [0,3), 1:2 [3,6), 1:3 [6,10)."""
    text_id = await _create_text(test_database, await _create_person(test_database), f"Three Pieces {generate_id()}")
    response = await client.post(
        f"/v2/texts/{text_id}/editions",
        json={
            "content": "0123456789",
            "metadata": {"type": "critical"},
            "segmentation": {"segments": [{"reference": "1", "lines": [{"start": 0, "end": 10}]}]},
        },
    )
    assert response.status_code == 201, response.json()
    edition_id = response.json()["id"]
    pieces = [("1:1", 0, 3), ("1:2", 3, 6), ("1:3", 6, 10)]
    response = await client.post(
        f"/v2/editions/{edition_id}/segmentation",
        params={"type": "subtitle"},
        json={"segments": [{"reference": ref, "lines": [{"start": s, "end": e}]} for ref, s, e in pieces]},
    )
    assert response.status_code == 201, response.json()
    return edition_id


def _rejection(problem: str) -> str:
    return f"The edit breaks the subtitle segmentation; delete it, edit the content, then add it again: {problem}"


@pytest.mark.asyncio(loop_scope="session")
class TestSubtitleContentEdits:
    @pytest.mark.parametrize(
        ("operation", "display", "subtitle"),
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
                {"type": "insert", "position": 3, "text": "X"},
                [("1", 0, 6), ("2", 6, 11)],
                [("1:1", 0, 4), ("1:2", 4, 6), ("2:1", 6, 11)],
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
            (
                {"type": "replace", "start": 0, "end": 3, "text": "AB"},
                [("1", 0, 4), ("2", 4, 9)],
                [("1:1", 0, 2), ("1:2", 2, 4), ("2:1", 4, 9)],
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
                {"type": "replace", "start": 4, "end": 6, "text": "XYZW"},
                [("1", 0, 8), ("2", 8, 12)],
                [("1:1", 0, 3), ("1:2", 3, 8), ("2:1", 8, 12)],
            ),
            (
                {"type": "replace", "start": 3, "end": 10, "text": "XYZ"},
                [("1", 0, 3), ("2", 3, 6)],
                [("1:1", 0, 3), ("2:1", 3, 6)],
            ),
            (
                {"type": "replace", "start": 0, "end": 10, "text": "AB"},
                [("1", 0, 2)],
                [("1:1", 0, 2)],
            ),
            (
                {"type": "delete", "start": 4, "end": 6},
                [("1", 0, 4), ("2", 4, 8)],
                [("1:1", 0, 3), ("1:2", 3, 4), ("2:1", 4, 8)],
            ),
            (
                {"type": "delete", "start": 5, "end": 10},
                [("1", 0, 5)],
                [("1:1", 0, 3), ("1:2", 3, 5)],
            ),
            (
                {"type": "delete", "start": 3, "end": 10},
                [("1", 0, 3)],
                [("1:1", 0, 3)],
            ),
        ],
        ids=[
            "replace-inside-a-piece",
            "insert-at-a-display-boundary",
            "insert-at-a-piece-boundary",
            "insert-at-the-start",
            "insert-at-the-end",
            "replace-exactly-the-first-piece",
            "replace-a-whole-display-segment",
            "replace-across-a-display-boundary",
            "replace-across-a-display-boundary-with-longer-text",
            "replace-the-end-of-one-display-segment-and-all-of-the-next",
            "replace-everything",
            "delete-across-a-display-boundary",
            "delete-a-whole-display-segment",
            "delete-the-last-piece-and-everything-after",
        ],
    )
    async def test_edits_that_keep_every_piece_inside_its_display_segment_are_accepted(
        self, client, test_database, operation, display, subtitle
    ):
        edition_id, _ = await _subtitled_edition(client, test_database, f"Subtitle Edit {generate_id()}")
        response = await client.patch(f"/v2/editions/{edition_id}/content", json=operation)
        assert response.status_code == 204, response.json()
        assert await _layout(client, edition_id, "display") == display
        assert await _layout(client, edition_id, "subtitle") == subtitle

    async def test_removing_the_first_piece_of_a_display_segment_is_rejected_and_changes_nothing(
        self, client, test_database
    ):
        edition_id, _ = await _subtitled_edition(client, test_database, f"Subtitle Edit {generate_id()}")
        response = await client.patch(f"/v2/editions/{edition_id}/content", json={"type": "delete", "start": 0, "end": 3})
        assert response.status_code == 422
        problem = "Subtitle segment '1:2': Reference must be '1:1', found '1:2'"
        assert response.json()["detail"] == _rejection(problem)
        assert response.json()["errors"] == [{"detail": problem, "pointer": "#/body"}]

        assert (await client.get(f"/v2/editions/{edition_id}/content")).json() == "0123456789"
        assert await _layout(client, edition_id, "display") == UNCHANGED_DISPLAY
        assert await _layout(client, edition_id, "subtitle") == UNCHANGED_SUBTITLE

    @pytest.mark.parametrize(
        "operation",
        [{"type": "delete", "start": 3, "end": 6}, {"type": "replace", "start": 2, "end": 7, "text": "X"}],
        ids=["delete", "replace"],
    )
    async def test_removing_a_middle_piece_is_rejected(self, client, test_database, operation):
        edition_id = await _one_display_segment_in_three_pieces(client, test_database)
        response = await client.patch(f"/v2/editions/{edition_id}/content", json=operation)
        assert response.status_code == 422
        problem = "Subtitle segment '1:3': Reference must be '1:2', found '1:3'"
        assert response.json()["errors"] == [{"detail": problem, "pointer": "#/body"}]
        assert await _layout(client, edition_id, "subtitle") == [("1:1", 0, 3), ("1:2", 3, 6), ("1:3", 6, 10)]

    async def test_removing_the_last_piece_is_accepted(self, client, test_database):
        edition_id = await _one_display_segment_in_three_pieces(client, test_database)
        response = await client.patch(f"/v2/editions/{edition_id}/content", json={"type": "delete", "start": 6, "end": 10})
        assert response.status_code == 204, response.json()
        assert await _layout(client, edition_id, "subtitle") == [("1:1", 0, 3), ("1:2", 3, 6)]

    async def test_a_rejected_edit_leaves_excerpt_editions_unchanged(self, client, test_database):
        edition_id, _ = await _subtitled_edition(client, test_database, f"Subtitle Edit {generate_id()}")
        text_id = (await client.get(f"/v2/editions/{edition_id}")).json()["text_id"]
        part_id = await text.create(
            test_database,
            TextInput(title={"en": f"Subtitle Edit Excerpt {generate_id()}"}, language="en", category_id="category",
                      part_of=text_id),
        )
        response = await client.post(
            f"/v2/texts/{part_id}/editions",
            json={"metadata": {"type": "excerpt"}, "excerpt_of": {"edition_id": edition_id, "spans": [{"start": 2, "end": 8}]}},
        )
        assert response.status_code == 201, response.json()
        excerpt_id = response.json()["id"]

        edit = {"type": "delete", "start": 0, "end": 3}
        assert (await client.patch(f"/v2/editions/{edition_id}/content", json=edit)).status_code == 422
        assert (await client.get(f"/v2/editions/{excerpt_id}/content")).json() == "234567"
        excerpt_of = (await client.get(f"/v2/editions/{excerpt_id}")).json()["excerpt_of"]
        assert excerpt_of["spans"] == [{"start": 2, "end": 8}]
