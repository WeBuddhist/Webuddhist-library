"""Subtitle segments cut an edition's display segments into pieces short enough to show on screen.

Each subtitle segment lies inside one display segment and is named after it: `1-3:2` is the second piece of display
segment `1-3`, and an unsplit segment becomes `1-3:1`. The pieces of a display segment are numbered from 1 in order
and together cover it exactly, end to end without gaps or overlaps, so the subtitles cover the same text as the
display segmentation.
"""

from bisect import bisect_left, bisect_right
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import pairwise

from models.annotation import SegmentInput, SegmentOutput

SEPARATOR = ":"
MAX_REPORTED = 100


@dataclass(frozen=True)
class DisplaySegment:
    """Where a display segment lies: from its first line's start to its last line's end."""

    id: str
    reference: str | None
    start: int
    end: int


@dataclass(frozen=True)
class SubtitleError:
    """One mismatch; `index` is the subtitle segment's position in the request, or None for a display segment."""

    index: int | None
    detail: str


def _label(segment: DisplaySegment) -> str:
    return f"'{segment.reference}'" if segment.reference else f"at [{segment.start},{segment.end})"


def subtitle_errors(
    displays: Sequence[DisplaySegment], subtitles: Sequence[SegmentInput | SegmentOutput]
) -> list[SubtitleError]:
    """Check subtitle segments against the edition's display segments, both in text order.

    A piece that crosses display boundaries is reported once; the display segments it overlaps are not also reported
    as uncovered.
    """
    parents = [segment for segment in displays if segment.start < segment.end]
    starts = [segment.start for segment in parents]
    pieces: dict[str, list[SegmentInput | SegmentOutput]] = {}
    overlapped: set[str] = set()
    errors: list[SubtitleError] = []
    for index, subtitle in enumerate(subtitles):
        span = subtitle.span
        if span.start == span.end:
            errors.append(SubtitleError(index, "A subtitle segment must cover at least one character"))
            continue
        first = bisect_right(starts, span.start) - 1
        parent = parents[first] if first >= 0 else None
        if parent is None or span.end > parent.end:
            last = bisect_left(starts, span.end) - 1
            overlapped.update(segment.id for segment in parents[max(first, 0) : last + 1])
            errors.append(
                SubtitleError(index, f"[{span.start},{span.end}) does not lie inside a single display segment")
            )
            continue
        siblings = pieces.setdefault(parent.id, [])
        siblings.append(subtitle)
        if parent.reference is None:
            errors.append(SubtitleError(index, f"The display segment {_label(parent)} it lies in has no reference"))
            continue
        expected = f"{parent.reference}{SEPARATOR}{len(siblings)}"
        if subtitle.reference != expected:
            found = f"'{subtitle.reference}'" if subtitle.reference else "no reference"
            errors.append(SubtitleError(index, f"Reference must be '{expected}', found {found}"))
    for parent in parents:
        if parent.id in overlapped:
            continue
        covered = pieces.get(parent.id)
        if not covered:
            errors.append(SubtitleError(None, f"Display segment {_label(parent)} has no subtitle segment"))
        elif covered[0].span.start != parent.start or covered[-1].span.end != parent.end:
            errors.append(
                SubtitleError(None, f"Subtitle segments do not cover all of display segment {_label(parent)}")
            )
        elif any(after.span.start != before.span.end for before, after in pairwise(covered)):
            errors.append(
                SubtitleError(None, f"Subtitle segments of display segment {_label(parent)} overlap or leave a gap")
            )
    return errors


def display_reference_errors(segments: Sequence[SegmentInput]) -> list[SubtitleError]:
    """A critical edition's display references cannot contain the separator that subtitle references add."""
    return [
        SubtitleError(index, f"Display reference '{segment.reference}' cannot contain '{SEPARATOR}'")
        for index, segment in enumerate(segments)
        if segment.reference and SEPARATOR in segment.reference
    ]
