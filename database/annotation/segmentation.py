from typing import TYPE_CHECKING, LiteralString

from neo4j.exceptions import ResultNotSingleError

from database.content_state import advance_revision, lock_connected_editions, touch_edition
from database.cypher import segment_lines
from database.database import Database
from database.excerpt import read_edition
from database.repository import create_id, fetch_all, fetch_one, writing
from errors import DataConflictError, DataNotFoundError, DataValidationError
from identifier import generate_id
from models.annotation import SegmentationInput, SegmentationOutput, SegmentOutput
from models.enums import SegmentationType

from .subtitle import MAX_REPORTED, DisplaySegment, SubtitleError, display_reference_errors, subtitle_errors

if TYPE_CHECKING:
    from neo4j import AsyncManagedTransaction, AsyncResult

    from database.excerpt import ExcerptMap


GET_BY_EDITION_ID_QUERY: LiteralString = """
MATCH (edition:Edition {id: $edition_id})-[:HAS_SEGMENTATION]->(segmentation:Segmentation {type: $type})
MATCH (edition)-[:EDITION_OF]->(text:Text)
RETURN segmentation.id AS id,
       edition.id AS edition_id,
       text.id AS text_id,
       segmentation.type AS type,
       [(segmentation)-[:HAS_METADATA]->(m:AnnotationMetadata) | m {.name}][0] AS metadata
"""
_EDITION_SEGMENT_LINES: LiteralString = f"""
MATCH (:Edition {{id: $edition_id}})-[:HAS_SEGMENTATION]->(segmentation:Segmentation {{type: $type}})
MATCH (segment:Segment)-[:SEGMENT_OF]->(segmentation)
{segment_lines("segment")}
WITH segment, lines, min_start
WHERE size(lines) > 0
"""
_SEGMENTS_RETURN: LiteralString = """
ORDER BY min_start, lines[-1].end, segment.id
RETURN segment.id AS id, segment.type AS type, segment.reference AS reference, lines
"""
GET_SEGMENTS_IN_RANGE_QUERY: LiteralString = f"""
{_EDITION_SEGMENT_LINES}
  AND min_start <= $end AND lines[-1].end >= $start
{_SEGMENTS_RETURN}
"""
GET_SEGMENTS_QUERY: LiteralString = f"""
{_EDITION_SEGMENT_LINES}
{_SEGMENTS_RETURN}
SKIP $offset
"""
CREATE_QUERY: LiteralString = """
MATCH (edition:Edition {id: $edition_id})
WITH edition
WHERE NOT EXISTS { (edition)-[:HAS_SEGMENTATION]->(:Segmentation {type: $type}) }
CREATE (edition)-[:HAS_SEGMENTATION]->(segmentation:Segmentation {id: $segmentation_id, type: $type})
WITH segmentation
FOREACH (metadata IN $metadata |
    CREATE (segmentation)-[:HAS_METADATA]->(:AnnotationMetadata {id: metadata.id, name: metadata.name})
)
WITH segmentation
UNWIND $segments AS segment_data
CREATE (segment:Segment {id: segment_data.id})-[:SEGMENT_OF]->(segmentation)
SET segment.reference = segment_data.reference,
    segment.type = segment_data.type
WITH segmentation, segment, segment_data
UNWIND segment_data.lines AS line
CREATE (:Span {start: line.start, end: line.end})-[:SPAN_OF]->(segment)
RETURN DISTINCT segmentation.id AS id
"""
DELETE_BY_EDITION_ID_QUERY: LiteralString = """
MATCH (edition:Edition {id: $edition_id})
OPTIONAL MATCH (edition)-[:HAS_SEGMENTATION]->(segmentation:Segmentation)
WHERE $type IS NULL OR segmentation.type = $type
OPTIONAL MATCH (segment:Segment)-[:SEGMENT_OF]->(segmentation)
OPTIONAL MATCH (span:Span)-[:SPAN_OF]->(segment)
OPTIONAL MATCH (segmentation)-[:HAS_METADATA]->(metadata:AnnotationMetadata)
DETACH DELETE span, segment, metadata, segmentation
FINISH
"""
EXISTS_QUERY: LiteralString = """
RETURN EXISTS { (:Edition {id: $edition_id})-[:HAS_SEGMENTATION]->(:Segmentation {type: $type}) } AS found
"""
DISPLAY_BOUNDS_QUERY: LiteralString = """
MATCH (:Edition {id: $edition_id})-[:HAS_SEGMENTATION]->(:Segmentation {type: 'display'})
      <-[:SEGMENT_OF]-(segment:Segment)<-[:SPAN_OF]-(line:Span)
WITH segment, min(line.start) AS start, max(line.end) AS end
RETURN segment.id AS id, segment.reference AS reference, start, end
ORDER BY start, end, id
"""
IS_CRITICAL_QUERY: LiteralString = """
RETURN EXISTS { (:Edition {id: $edition_id})-[:HAS_TYPE]->(:EditionType {name: 'critical'}) } AS found
"""
ALIGNED_EDITIONS_QUERY: LiteralString = """
MATCH (:Edition {id: $edition_id})-[:HAS_SEGMENTATION]->(:Segmentation {type: $type})<-[:SEGMENT_OF]-(:Segment)
      -[:ALIGNED_TO]-(:Segment)-[:SEGMENT_OF]->(:Segmentation)<-[:HAS_SEGMENTATION]-(edition:Edition)
RETURN DISTINCT edition.id AS id
"""


async def _found(result: AsyncResult) -> bool:
    return (await result.single(strict=True))["found"]


async def _is_critical(tx: AsyncManagedTransaction, edition_id: str) -> bool:
    return await _found(await tx.run(IS_CRITICAL_QUERY, edition_id=edition_id))


async def _exists(tx: AsyncManagedTransaction, edition_id: str, segmentation_type: SegmentationType) -> bool:
    return await _found(await tx.run(EXISTS_QUERY, edition_id=edition_id, type=segmentation_type))


def _reject(message: str, errors: list[SubtitleError], pointer: str) -> None:
    if not errors:
        return
    reported = [
        {"detail": error.detail, "pointer": pointer if error.index is None else f"{pointer}/segments/{error.index}"}
        for error in errors[:MAX_REPORTED]
    ]
    if len(errors) > MAX_REPORTED:
        reported.append({"detail": f"{len(errors) - MAX_REPORTED} more problems not listed", "pointer": pointer})
    raise DataValidationError(f"{message}: {errors[0].detail}", reported)


async def check_subtitles_after_edit(tx: AsyncManagedTransaction, edition_id: str, start: int, end: int) -> None:
    """After a content edit, re-check the subtitle pieces of every display segment touching `[start, end]`.

    Subtitle boundaries move with the display boundaries (`span.adjust_spans`), so pieces stay inside their display
    segment, but an edit can remove a piece and leave a gap in the numbering. Pieces the edit only shifted are not
    re-checked. Positions are the edited content's.
    """
    if not await _exists(tx, edition_id, SegmentationType.SUBTITLE):
        return
    touched = await fetch_all(
        tx,
        GET_SEGMENTS_IN_RANGE_QUERY,
        SegmentOutput,
        edition_id=edition_id,
        type=SegmentationType.DISPLAY,
        start=start,
        end=end,
    )
    if not touched:
        return
    displays = [DisplaySegment(s.id, s.reference, s.span.start, s.span.end) for s in touched]
    low, high = displays[0].start, displays[-1].end
    nearby = await fetch_all(
        tx,
        GET_SEGMENTS_IN_RANGE_QUERY,
        SegmentOutput,
        edition_id=edition_id,
        type=SegmentationType.SUBTITLE,
        start=low,
        end=high,
    )
    pieces = [piece for piece in nearby if piece.span.start < high and low < piece.span.end]
    errors = [
        error
        if error.index is None
        else SubtitleError(None, f"Subtitle segment '{pieces[error.index].reference}': {error.detail}")
        for error in subtitle_errors(displays, pieces)
    ]
    _reject(
        "The edit breaks the subtitle segmentation; delete it, edit the content, then add it again", errors, "#/body"
    )


@writing
async def add(
    tx: AsyncManagedTransaction,
    edition_id: str,
    segmentation: SegmentationInput,
    segmentation_type: SegmentationType = SegmentationType.DISPLAY,
    *,
    pointer: str = "#/body",
) -> str:
    """Only a critical edition has a subtitle segmentation, and only once its display segmentation exists.

    Subtitle segments must cut the display segments as `subtitle.subtitle_errors` describes, and a critical
    edition's display references cannot contain the separator. `pointer` locates the segmentation in the request
    for reported problems.
    """
    state = await touch_edition(tx, edition_id)
    state.validate_span(segmentation.max_end)
    if segmentation_type is SegmentationType.SUBTITLE:
        if not await _is_critical(tx, edition_id):
            raise DataConflictError(
                f"Edition with ID '{edition_id}' is not a critical edition; only critical editions have a subtitle "
                "segmentation"
            )
        if not await _exists(tx, edition_id, SegmentationType.DISPLAY):
            raise DataConflictError(
                f"Edition with ID '{edition_id}' needs a display segmentation before a subtitle segmentation"
            )
        result = await tx.run(DISPLAY_BOUNDS_QUERY, edition_id=edition_id)
        displays = [DisplaySegment(**record) async for record in result]
        _reject(
            "Subtitle segments do not match the display segmentation",
            subtitle_errors(displays, segmentation.segments),
            pointer,
        )
    elif await _is_critical(tx, edition_id):
        _reject("Invalid display references", display_reference_errors(segmentation.segments), pointer)
    segmentation_id = generate_id()
    segments_data = [seg.model_dump(mode="json") | {"id": generate_id()} for seg in segmentation.segments]
    metadata = [{"id": generate_id(), "name": segmentation.metadata.name}] if segmentation.metadata else []
    try:
        return await create_id(
            tx,
            CREATE_QUERY,
            "id",
            edition_id=edition_id,
            segmentation_id=segmentation_id,
            type=segmentation_type,
            segments=segments_data,
            metadata=metadata,
        )
    except ResultNotSingleError as exc:
        raise DataConflictError(
            f"Edition with ID '{edition_id}' already has a {segmentation_type} segmentation"
        ) from exc


async def _get_by_edition(
    tx: AsyncManagedTransaction, edition_id: str, segmentation_type: SegmentationType
) -> SegmentationOutput:
    return await fetch_one(
        tx,
        GET_BY_EDITION_ID_QUERY,
        SegmentationOutput,
        f"{segmentation_type.capitalize()} segmentation for edition '{edition_id}' not found",
        edition_id=edition_id,
        type=segmentation_type,
    )


async def _segments(
    tx: AsyncManagedTransaction,
    edition_id: str,
    segmentation_type: SegmentationType = SegmentationType.DISPLAY,
    *,
    offset: int = 0,
    limit: int | None = None,
) -> list[SegmentOutput]:
    query = GET_SEGMENTS_QUERY if limit is None else GET_SEGMENTS_QUERY + " LIMIT $limit"
    segments = await fetch_all(
        tx, query, SegmentOutput, edition_id=edition_id, type=segmentation_type, offset=offset, limit=limit
    )
    if not segments:
        await _get_by_edition(tx, edition_id, segmentation_type)
    return segments


@writing
async def delete_by_edition(
    tx: AsyncManagedTransaction,
    edition_id: str,
    segmentation_type: SegmentationType | None = SegmentationType.DISPLAY,
) -> None:
    """Delete one type of segmentation, or every segmentation of the edition when the type is None.

    The display segmentation stays while a subtitle segmentation depends on it. Excerpt editions read only the
    display segmentation, so deleting a subtitle segmentation changes only the editions aligned to its segments.
    """
    related = await lock_connected_editions(tx, edition_id)
    await touch_edition(tx, edition_id)
    if segmentation_type is SegmentationType.DISPLAY and await _exists(tx, edition_id, SegmentationType.SUBTITLE):
        raise DataConflictError(
            f"Edition with ID '{edition_id}' cannot delete its display segmentation while a subtitle segmentation "
            "exists; delete the subtitle segmentation first"
        )
    if segmentation_type is SegmentationType.SUBTITLE:
        result = await tx.run(ALIGNED_EDITIONS_QUERY, edition_id=edition_id, type=segmentation_type)
        related = await result.value("id")
    for related_id in related:
        await advance_revision(tx, related_id)
    await tx.run(DELETE_BY_EDITION_ID_QUERY, edition_id=edition_id, type=segmentation_type)


def _source_only(excerpt: ExcerptMap, segmentation_type: SegmentationType) -> None:
    if segmentation_type is not SegmentationType.DISPLAY:
        raise DataNotFoundError(
            f"Excerpt edition '{excerpt.edition_id}' reads only its source edition's display segmentation"
        )


async def get_by_edition(
    db: Database, edition_id: str, segmentation_type: SegmentationType = SegmentationType.DISPLAY
) -> SegmentationOutput:
    """An excerpt edition's segmentation is its source's display segmentation, identified by the excerpt edition."""

    async def read(tx: AsyncManagedTransaction, source_id: str, excerpt: ExcerptMap | None) -> SegmentationOutput:
        if excerpt is not None:
            _source_only(excerpt, segmentation_type)
        segmentation = await _get_by_edition(tx, source_id, segmentation_type)
        if excerpt is None:
            return segmentation
        return segmentation.model_copy(update=excerpt.owner | {"id": excerpt.edition_id})

    return await db.read(read_edition, edition_id, read)


async def get_segments_by_edition(
    db: Database,
    edition_id: str,
    segmentation_type: SegmentationType = SegmentationType.DISPLAY,
    *,
    offset: int,
    limit: int,
) -> list[SegmentOutput]:
    """An excerpt edition gets its source edition's display segments overlapping each of its spans, trimmed to it."""

    async def read(tx: AsyncManagedTransaction, source_id: str, excerpt: ExcerptMap | None) -> list[SegmentOutput]:
        if excerpt is None:
            return await _segments(tx, source_id, segmentation_type, offset=offset, limit=limit)
        _source_only(excerpt, segmentation_type)
        await _get_by_edition(tx, source_id, segmentation_type)
        segments: list[SegmentOutput] = []
        for piece in excerpt.slices:
            found = await fetch_all(
                tx,
                GET_SEGMENTS_IN_RANGE_QUERY,
                SegmentOutput,
                edition_id=source_id,
                type=segmentation_type,
                start=piece.start,
                end=piece.end,
            )
            segments += piece.project_segments(found)
        return segments[offset : offset + limit]

    return await db.read(read_edition, edition_id, read)
