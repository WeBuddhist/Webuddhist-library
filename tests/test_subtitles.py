"""Subtitle segments checked against display segments, without a database."""

import random
from itertools import pairwise

import pytest

from database.annotation.subtitle import DisplaySegment, SubtitleError, display_reference_errors, subtitle_errors
from database.span import _adjust_continuous_entities
from models.annotation import SegmentInput

DISPLAYS = [
    DisplaySegment(id="a", reference="1-1", start=0, end=10),
    DisplaySegment(id="b", reference="1-2", start=10, end=15),
    DisplaySegment(id="c", reference="1-3", start=15, end=25),
]


def pieces(*items: tuple[str | None, int, int]) -> list[SegmentInput]:
    return [SegmentInput(reference=reference, lines=[{"start": start, "end": end}]) for reference, start, end in items]


VALID = [("1-1:1", 0, 4), ("1-1:2", 4, 10), ("1-2:1", 10, 15), ("1-3:1", 15, 22), ("1-3:2", 22, 25)]


def test_pieces_named_and_numbered_after_their_display_segment_are_accepted():
    assert subtitle_errors(DISPLAYS, pieces(*VALID)) == []


def test_pieces_with_several_lines_are_measured_from_first_to_last_line():
    subtitles = pieces(*VALID[:3])
    subtitles.append(SegmentInput(reference="1-3:1", lines=[{"start": 15, "end": 20}, {"start": 20, "end": 25}]))
    assert subtitle_errors(DISPLAYS, subtitles) == []
    subtitles[-1] = SegmentInput(reference="1-3:1", lines=[{"start": 15, "end": 20}, {"start": 20, "end": 24}])
    assert subtitle_errors(DISPLAYS, subtitles) == [
        SubtitleError(None, "Subtitle segments do not cover all of display segment '1-3'"),
    ]


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (
            {0: ("1-1:2", 0, 4), 1: ("1-1:1", 4, 10)},
            [
                SubtitleError(0, "Reference must be '1-1:1', found '1-1:2'"),
                SubtitleError(1, "Reference must be '1-1:2', found '1-1:1'"),
            ],
        ),
        ({2: ("1-1:3", 10, 15)}, [SubtitleError(2, "Reference must be '1-2:1', found '1-1:3'")]),
        ({2: ("1-2", 10, 15)}, [SubtitleError(2, "Reference must be '1-2:1', found '1-2'")]),
        ({2: (None, 10, 15)}, [SubtitleError(2, "Reference must be '1-2:1', found no reference")]),
        ({2: ("1-2:01", 10, 15)}, [SubtitleError(2, "Reference must be '1-2:1', found '1-2:01'")]),
    ],
)
def test_each_piece_must_be_named_after_its_display_segment_in_order(change, expected):
    assert subtitle_errors(DISPLAYS, pieces(*(change.get(i, item) for i, item in enumerate(VALID)))) == expected


def test_zero_width_pieces_are_rejected():
    subtitles = pieces(VALID[0], ("1-1:2", 4, 4), *VALID[1:])
    assert subtitle_errors(DISPLAYS, subtitles) == [
        SubtitleError(1, "A subtitle segment must cover at least one character"),
    ]


def test_a_crossing_piece_is_reported_once():
    subtitles = pieces(("1-1:1", 0, 4), ("1-1:2", 4, 12), ("1-2:1", 12, 15), ("1-3:1", 15, 25))
    assert subtitle_errors(DISPLAYS, subtitles) == [
        SubtitleError(1, "[4,12) does not lie inside a single display segment"),
    ]


def test_a_piece_crossing_three_display_segments_hides_none_of_the_others():
    displays = [*DISPLAYS, DisplaySegment(id="d", reference="1-4", start=25, end=30)]
    subtitles = pieces(("1-1:1", 0, 4), ("1-1:2", 4, 22), ("1-3:1", 22, 25))
    assert subtitle_errors(displays, subtitles) == [
        SubtitleError(1, "[4,22) does not lie inside a single display segment"),
        SubtitleError(None, "Display segment '1-4' has no subtitle segment"),
    ]


def test_every_display_segment_must_be_covered():
    assert subtitle_errors(DISPLAYS, pieces(*VALID[:3], ("1-3:1", 15, 20))) == [
        SubtitleError(None, "Subtitle segments do not cover all of display segment '1-3'"),
    ]
    assert subtitle_errors(DISPLAYS, pieces(*VALID[:3])) == [
        SubtitleError(None, "Display segment '1-3' has no subtitle segment"),
    ]


@pytest.mark.parametrize(
    "first, second", [(("1-1:1", 0, 4), ("1-1:2", 5, 10)), (("1-1:1", 0, 6), ("1-1:2", 4, 10))], ids=["gap", "overlap"]
)
def test_pieces_must_meet_end_to_end(first, second):
    assert subtitle_errors(DISPLAYS, pieces(first, second, *VALID[2:])) == [
        SubtitleError(None, "Subtitle segments of display segment '1-1' overlap or leave a gap"),
    ]


def test_pieces_outside_the_display_segmentation_are_rejected():
    assert subtitle_errors(DISPLAYS, pieces(*VALID, ("1-4:1", 25, 30))) == [
        SubtitleError(5, "[25,30) does not lie inside a single display segment"),
    ]
    later = [DisplaySegment(id="a", reference="1-1", start=5, end=10)]
    assert subtitle_errors(later, pieces(("1-1:1", 0, 5), ("1-1:2", 5, 10))) == [
        SubtitleError(0, "[0,5) does not lie inside a single display segment"),
        SubtitleError(1, "Reference must be '1-1:1', found '1-1:2'"),
    ]


def test_zero_width_display_segments_need_no_piece():
    displays = [DISPLAYS[0], DisplaySegment(id="heading", reference="h", start=10, end=10), *DISPLAYS[1:]]
    assert subtitle_errors(displays, pieces(*VALID)) == []


def test_display_segments_need_a_reference_to_name_their_pieces():
    displays = [DISPLAYS[0], DisplaySegment(id="b", reference=None, start=10, end=15)]
    assert subtitle_errors(displays, pieces(*VALID[:3])) == [
        SubtitleError(2, "The display segment at [10,15) it lies in has no reference"),
    ]
    assert subtitle_errors(displays, pieces(*VALID[:2])) == [
        SubtitleError(None, "Display segment at [10,15) has no subtitle segment"),
    ]


def test_display_references_cannot_contain_the_separator():
    segments = pieces(("1-1", 0, 5), ("1-1:a", 5, 10), (None, 10, 12))
    assert display_reference_errors(segments) == [SubtitleError(1, "Display reference '1-1:a' cannot contain ':'")]


def _random_layout(rng: random.Random) -> tuple[list[tuple[str, int, int]], list[tuple[str, int, int]]]:
    """Display segments and the subtitle pieces cutting them, in text order: (reference, start, end)."""
    displays, subtitles, position = [], [], 0
    for number in range(1, rng.randint(1, 5) + 1):
        cuts = [position, *sorted(rng.sample(range(position + 1, position + 12), rng.randint(0, 3))), position + 12]
        displays.append((str(number), position, cuts[-1]))
        subtitles += [(f"{number}:{piece}", left, right) for piece, (left, right) in enumerate(pairwise(cuts), 1)]
        position = cuts[-1]
    return displays, subtitles


def _edit(rng: random.Random, length: int) -> tuple[int, int, int]:
    start = rng.randint(0, length)
    end = start if rng.random() < 0.2 else rng.randint(start, length)
    return start, end, rng.choice([0, 1, 2, 3, 5, 8, 13]) if end > start else rng.randint(1, 5)


def _adjust(layouts, edit, follows):
    entities = {
        (collection, reference, False): [(f"{collection}/{reference}", left, right)]
        for collection, layout in layouts.items()
        for reference, left, right in layout
    }
    moved = _adjust_continuous_entities(entities, *edit, follows=follows)
    return {
        collection: [(reference, *moved[f"{collection}/{reference}"]) for reference, *_ in layout
                     if f"{collection}/{reference}" in moved]
        for collection, layout in layouts.items()
    }


@pytest.mark.parametrize("seed", range(20))
def test_subtitle_pieces_stay_inside_their_display_segment_through_any_edit(seed):
    """The subtitle segmentation splits where the display segmentation does, so after any insert, delete or
    replace every remaining piece lies inside the display segment it was cut from and they still cover it. The
    only way the subtitles can break is a removed piece leaving a gap in its display segment's numbering."""
    rng = random.Random(seed)
    for _ in range(500):
        displays, subtitles = _random_layout(rng)
        edit = _edit(rng, displays[-1][2])
        after = _adjust({"display": displays, "subtitle": subtitles}, edit, {"subtitle": "display"})
        display_after = {reference: (start, end) for reference, start, end in after["display"]}
        for reference, start, end in after["subtitle"]:
            parent = display_after.get(reference.split(":")[0])
            assert parent is not None and parent[0] <= start < end <= parent[1], (edit, displays, subtitles, after)

        errors = subtitle_errors(
            [DisplaySegment(reference, reference, start, end) for reference, start, end in after["display"]],
            pieces(*after["subtitle"]),
        )
        survivors = {reference for reference, *_ in after["subtitle"]}
        renumbered = any(
            f"{display}:{n}" not in survivors and f"{display}:{n + 1}" in survivors
            for display, *_ in after["display"]
            for n in range(1, 5)
        )
        assert all(error.detail.startswith("Reference must be") for error in errors), (edit, errors)
        assert bool(errors) == renumbered, (edit, displays, subtitles, after, errors)


def test_without_following_the_display_split_a_piece_can_land_in_the_next_display_segment():
    """Replacing [3,10) of `0123456789` with three characters, as in the API example."""
    layouts = {"display": [("1", 0, 5), ("2", 5, 10)], "subtitle": [("1:1", 0, 3), ("1:2", 3, 5), ("2:1", 5, 10)]}
    assert _adjust(layouts, (3, 10, 3), None) == {
        "display": [("1", 0, 3), ("2", 3, 6)],
        "subtitle": [("1:1", 0, 3), ("1:2", 3, 6)],
    }
    assert _adjust(layouts, (3, 10, 3), {"subtitle": "display"}) == {
        "display": [("1", 0, 3), ("2", 3, 6)],
        "subtitle": [("1:1", 0, 3), ("2:1", 3, 6)],
    }
