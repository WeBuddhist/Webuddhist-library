"""Subtitle segments checked against source segments, without a database."""

import pytest

from database.annotation.subtitle import SourceSegment, SubtitleError, source_reference_errors, subtitle_errors
from models.annotation import SegmentInput

SOURCES = [
    SourceSegment(id="a", reference="1-1", start=0, end=10),
    SourceSegment(id="b", reference="1-2", start=10, end=15),
    SourceSegment(id="c", reference="1-3", start=15, end=25),
]


def pieces(*items: tuple[str | None, int, int]) -> list[SegmentInput]:
    return [SegmentInput(reference=reference, lines=[{"start": start, "end": end}]) for reference, start, end in items]


VALID = [("1-1:1", 0, 4), ("1-1:2", 4, 10), ("1-2:1", 10, 15), ("1-3:1", 15, 22), ("1-3:2", 22, 25)]


def test_pieces_named_and_numbered_after_their_source_segment_are_accepted():
    assert subtitle_errors(SOURCES, pieces(*VALID)) == []


def test_pieces_with_several_lines_are_measured_from_first_to_last_line():
    subtitles = pieces(*VALID[:3])
    subtitles.append(SegmentInput(reference="1-3:1", lines=[{"start": 15, "end": 20}, {"start": 20, "end": 25}]))
    assert subtitle_errors(SOURCES, subtitles) == []
    subtitles[-1] = SegmentInput(reference="1-3:1", lines=[{"start": 15, "end": 20}, {"start": 20, "end": 24}])
    assert subtitle_errors(SOURCES, subtitles) == [
        SubtitleError(None, "Subtitle segments do not cover all of source segment '1-3'"),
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
def test_each_piece_must_be_named_after_its_source_segment_in_order(change, expected):
    assert subtitle_errors(SOURCES, pieces(*(change.get(i, item) for i, item in enumerate(VALID)))) == expected


def test_zero_width_pieces_are_rejected():
    subtitles = pieces(VALID[0], ("1-1:2", 4, 4), *VALID[1:])
    assert subtitle_errors(SOURCES, subtitles) == [
        SubtitleError(1, "A subtitle segment must cover at least one character"),
    ]


def test_a_crossing_piece_is_reported_once():
    subtitles = pieces(("1-1:1", 0, 4), ("1-1:2", 4, 12), ("1-2:1", 12, 15), ("1-3:1", 15, 25))
    assert subtitle_errors(SOURCES, subtitles) == [
        SubtitleError(1, "[4,12) does not lie inside a single source segment"),
    ]


def test_a_piece_crossing_three_source_segments_hides_none_of_the_others():
    sources = [*SOURCES, SourceSegment(id="d", reference="1-4", start=25, end=30)]
    subtitles = pieces(("1-1:1", 0, 4), ("1-1:2", 4, 22), ("1-3:1", 22, 25))
    assert subtitle_errors(sources, subtitles) == [
        SubtitleError(1, "[4,22) does not lie inside a single source segment"),
        SubtitleError(None, "Source segment '1-4' has no subtitle segment"),
    ]


def test_every_source_segment_must_be_covered():
    assert subtitle_errors(SOURCES, pieces(*VALID[:3], ("1-3:1", 15, 20))) == [
        SubtitleError(None, "Subtitle segments do not cover all of source segment '1-3'"),
    ]
    assert subtitle_errors(SOURCES, pieces(*VALID[:3])) == [
        SubtitleError(None, "Source segment '1-3' has no subtitle segment"),
    ]


@pytest.mark.parametrize(
    "first, second", [(("1-1:1", 0, 4), ("1-1:2", 5, 10)), (("1-1:1", 0, 6), ("1-1:2", 4, 10))], ids=["gap", "overlap"]
)
def test_pieces_must_meet_end_to_end(first, second):
    assert subtitle_errors(SOURCES, pieces(first, second, *VALID[2:])) == [
        SubtitleError(None, "Subtitle segments of source segment '1-1' overlap or leave a gap"),
    ]


def test_pieces_outside_the_source_segmentation_are_rejected():
    assert subtitle_errors(SOURCES, pieces(*VALID, ("1-4:1", 25, 30))) == [
        SubtitleError(5, "[25,30) does not lie inside a single source segment"),
    ]
    later = [SourceSegment(id="a", reference="1-1", start=5, end=10)]
    assert subtitle_errors(later, pieces(("1-1:1", 0, 5), ("1-1:2", 5, 10))) == [
        SubtitleError(0, "[0,5) does not lie inside a single source segment"),
        SubtitleError(1, "Reference must be '1-1:1', found '1-1:2'"),
    ]


def test_zero_width_source_segments_need_no_piece():
    sources = [SOURCES[0], SourceSegment(id="heading", reference="h", start=10, end=10), *SOURCES[1:]]
    assert subtitle_errors(sources, pieces(*VALID)) == []


def test_source_segments_need_a_reference_to_name_their_pieces():
    sources = [SOURCES[0], SourceSegment(id="b", reference=None, start=10, end=15)]
    assert subtitle_errors(sources, pieces(*VALID[:3])) == [
        SubtitleError(2, "The source segment at [10,15) it lies in has no reference"),
    ]
    assert subtitle_errors(sources, pieces(*VALID[:2])) == [
        SubtitleError(None, "Source segment at [10,15) has no subtitle segment"),
    ]


def test_source_references_cannot_contain_the_separator():
    segments = pieces(("1-1", 0, 5), ("1-1:a", 5, 10), (None, 10, 12))
    assert source_reference_errors(segments) == [SubtitleError(1, "Source reference '1-1:a' cannot contain ':'")]
