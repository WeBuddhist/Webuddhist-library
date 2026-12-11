"""Transliteration editions: their own content and segments, matched to a source edition's segments by reference."""

from typing import TYPE_CHECKING, LiteralString

from database.content_state import advance_revision
from database.locking import lock_nodes
from database.repository import fetch_record, require_node, writing
from errors import DataConflictError, DataValidationError
from models.enums import EditionType

if TYPE_CHECKING:
    from neo4j import AsyncManagedTransaction

    from models.annotation import SegmentationInput
    from models.edition import TransliterationSource

SOURCE_QUERY: LiteralString = """
MATCH (source:Edition {id: $edition_id})-[:EDITION_OF]->(text:Text)
RETURN text.id AS text_id, source.content_key AS content_key,
       [(source)-[:HAS_TYPE]->(type:EditionType) | type.name][0] AS type
"""
CREATE_QUERY: LiteralString = """
MATCH (edition:Edition {id: $edition_id}), (source:Edition {id: $source_id})
CREATE (edition)-[:TRANSLITERATION_OF {content_key: $content_key}]->(source)
FINISH
"""
SOURCE_OF_QUERY: LiteralString = """
MATCH (:Edition {id: $edition_id})-[:TRANSLITERATION_OF]->(source:Edition) RETURN source.id AS id
"""
TRANSLITERATIONS_OF_QUERY: LiteralString = """
MATCH (:Edition {id: $edition_id})<-[:TRANSLITERATION_OF]-(edition:Edition) RETURN edition.id AS id ORDER BY id
"""
MISSING_REFERENCES_QUERY: LiteralString = """
UNWIND $references AS reference
WITH reference WHERE NOT EXISTS {
    (:Edition {id: $source_id})-[:HAS_SEGMENTATION]->(:Segmentation)<-[:SEGMENT_OF]-(:Segment {reference: reference})
}
RETURN reference
"""
UNMATCHED_REFERENCES_QUERY: LiteralString = """
MATCH (:Edition {id: $edition_id})-[:TRANSLITERATION_OF]->(source:Edition),
      (:Edition {id: $edition_id})-[:HAS_SEGMENTATION]->(:Segmentation)<-[:SEGMENT_OF]-(segment:Segment)
WHERE NOT EXISTS {
    (source)-[:HAS_SEGMENTATION]->(:Segmentation)<-[:SEGMENT_OF]-(:Segment {reference: segment.reference})
}
RETURN segment.reference AS reference ORDER BY reference
"""
CONFIRM_QUERY: LiteralString = """
MATCH (:Edition {id: $edition_id})-[link:TRANSLITERATION_OF]->(source:Edition)
SET link.content_key = source.content_key
FINISH
"""
_LISTED_MISSING = 10


def _listed(values: list[str]) -> str:
    return ", ".join(values[:_LISTED_MISSING]) + (", ..." if len(values) > _LISTED_MISSING else "")


async def add(tx: AsyncManagedTransaction, edition_id: str, text_id: str, source: TransliterationSource) -> None:
    """Link a new transliteration to the critical edition it renders, recording that edition's current content."""
    await lock_nodes(tx, "Edition", [source.edition_id])
    record = await fetch_record(
        tx, SOURCE_QUERY, f"Edition with ID '{source.edition_id}' not found", edition_id=source.edition_id
    )
    if record["text_id"] != text_id:
        raise DataValidationError("A transliteration must belong to the same text as the edition it renders")
    if record["type"] != EditionType.CRITICAL:
        raise DataValidationError(
            f"Edition '{source.edition_id}' is a {record['type']} edition; transliterations render the critical edition"
        )
    await tx.run(CREATE_QUERY, edition_id=edition_id, source_id=source.edition_id, content_key=record["content_key"])


async def source_of(tx: AsyncManagedTransaction, edition_id: str) -> str | None:
    record = await (await tx.run(SOURCE_OF_QUERY, edition_id=edition_id)).single()
    return None if record is None else record["id"]


async def transliterations_of(tx: AsyncManagedTransaction, edition_id: str) -> list[str]:
    result = await tx.run(TRANSLITERATIONS_OF_QUERY, edition_id=edition_id)
    return await result.value("id")


async def validate_segmentation(tx: AsyncManagedTransaction, edition_id: str, segmentation: SegmentationInput) -> None:
    """A transliteration's segments must each name a segment of its source by reference."""
    source_id = await source_of(tx, edition_id)
    if source_id is None:
        return
    references = [segment.reference for segment in segmentation.segments]
    if None in references:
        raise DataValidationError("Every transliteration segment needs the reference of the source segment it renders")
    result = await tx.run(MISSING_REFERENCES_QUERY, source_id=source_id, references=references)
    if missing := await result.value("reference"):
        raise DataValidationError(
            f"{len(missing)} segment reference(s) are not segments of source edition '{source_id}': {_listed(missing)}"
        )


@writing
async def confirm(tx: AsyncManagedTransaction, edition_id: str) -> None:
    """Mark a transliteration as matching its source's current content, once each segment matches a source segment.

    A source content edit makes its transliterations stale and may remove segments they still name. An editor
    updates the transliteration, then confirms it.
    """
    await require_node(tx, "Edition", edition_id)
    source_id = await source_of(tx, edition_id)
    if source_id is None:
        raise DataValidationError(f"Edition '{edition_id}' is not a transliteration")
    await lock_nodes(tx, "Edition", [edition_id, source_id])
    if unmatched := await (await tx.run(UNMATCHED_REFERENCES_QUERY, edition_id=edition_id)).value("reference"):
        raise DataConflictError(
            f"Transliteration '{edition_id}' has segment(s) {_listed(unmatched)} that source edition '{source_id}' "
            "no longer has. Edit or re-segment the transliteration, then confirm it."
        )
    await advance_revision(tx, edition_id)
    await tx.run(CONFIRM_QUERY, edition_id=edition_id)
