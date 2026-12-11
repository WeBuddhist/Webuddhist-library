"""Annotations on one span of an edition: notes, marks and bibliographic metadata.

Each kind has its own label, edge to the edition and lookup type (for example NoteType 'durchen'). The queries
take `$type` as an optional filter on that lookup type; None matches every type.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING, LiteralString

from database.content_state import touch_edition
from database.excerpt import read_annotations
from database.repository import create_id, fetch_one
from identifier import generate_id
from models.annotation import SingleSpanAnnotation

if TYPE_CHECKING:
    from neo4j import AsyncManagedTransaction


@dataclass(frozen=True)
class SingleSpanKind[T: SingleSpanAnnotation]:
    label: LiteralString
    edge: LiteralString
    type_label: LiteralString
    output: type[T]
    noun: str
    # Extra RETURN columns and CREATE properties, each ending in ", ".
    fields: LiteralString = ""
    properties: LiteralString = ""
    # An excerpt edition shows only the annotations lying wholly inside one of its spans.
    whole: bool = False

    @property
    def _by_id(self) -> LiteralString:
        return f"MATCH (annotation:{self.label} {{id: $id}})-[:{self.edge}]->(edition:Edition)"

    @property
    def _by_edition(self) -> LiteralString:
        return f"MATCH (annotation:{self.label})-[:{self.edge}]->(edition:Edition {{id: $edition_id}})"

    @property
    def _of_type(self) -> LiteralString:
        return f"WHERE $type IS NULL OR EXISTS {{ (annotation)-[:HAS_TYPE]->(:{self.type_label} {{name: $type}}) }}"

    def _read(self, match: LiteralString) -> LiteralString:
        return f"""
            {match}
            MATCH (annotation)-[:HAS_TYPE]->(annotation_type:{self.type_label})
            WHERE $type IS NULL OR annotation_type.name = $type
            MATCH (span:Span)-[:SPAN_OF]->(annotation), (edition)-[:EDITION_OF]->(text:Text)
            RETURN {self.fields}
                annotation.id AS id,
                edition.id AS edition_id,
                text.id AS text_id,
                {{start: span.start, end: span.end}} AS span,
                [(annotation)-[:HAS_METADATA]->(metadata:AnnotationMetadata) | metadata {{.name}}][0] AS metadata
            ORDER BY span.start, span.end, id
        """

    @staticmethod
    def _delete(match: LiteralString) -> LiteralString:
        return f"""
            {match}
            OPTIONAL MATCH (span:Span)-[:SPAN_OF]->(annotation)
            OPTIONAL MATCH (annotation)-[:HAS_METADATA]->(metadata:AnnotationMetadata)
            DETACH DELETE span, metadata, annotation
            FINISH
        """

    @property
    def get_query(self) -> LiteralString:
        return self._read(self._by_id)

    @property
    def get_all_query(self) -> LiteralString:
        return self._read(self._by_edition)

    @property
    def create_query(self) -> LiteralString:
        return f"""
            MATCH (edition:Edition {{id: $edition_id}})
            // The type is an enum value checked by the request model, so create its lookup node if it is missing.
            MERGE (annotation_type:{self.type_label} {{name: $type}})
            CREATE (annotation:{self.label} {{{self.properties}id: $annotation_id}})-[:{self.edge}]->(edition),
                (annotation)-[:HAS_TYPE]->(annotation_type),
                (:Span {{start: $span_start, end: $span_end}})-[:SPAN_OF]->(annotation)
            CALL (*) {{
                WHEN $metadata_id IS NOT NULL THEN {{
                    CREATE (annotation)-[:HAS_METADATA]
                        ->(:AnnotationMetadata {{id: $metadata_id, name: $metadata_name}})
                }}
            }}
            RETURN annotation.id AS id
        """

    @property
    def edition_query(self) -> LiteralString:
        return f"{self._by_id}\n{self._of_type}\nRETURN edition.id AS edition_id"

    @property
    def delete_query(self) -> LiteralString:
        """Run after `edition_query` has checked the type in the same transaction."""
        return self._delete(self._by_id)

    @property
    def delete_all_query(self) -> LiteralString:
        return self._delete(f"{self._by_edition}\n{self._of_type}")

    async def add(
        self,
        tx: AsyncManagedTransaction,
        edition_id: str,
        annotation: SingleSpanAnnotation,
        annotation_type: str,
        **properties: str,
    ) -> str:
        state = await touch_edition(tx, edition_id)
        state.validate_span(annotation.max_end)
        metadata = annotation.metadata
        return await create_id(
            tx,
            self.create_query,
            "id",
            edition_id=edition_id,
            annotation_id=generate_id(),
            type=annotation_type,
            span_start=annotation.span.start,
            span_end=annotation.span.end,
            metadata_id=generate_id() if metadata is not None else None,
            metadata_name=metadata.name if metadata is not None else None,
            **properties,
        )

    async def get(self, tx: AsyncManagedTransaction, annotation_id: str, annotation_type: str | None = None) -> T:
        not_found = f"{self.noun} with ID '{annotation_id}' not found"
        return await fetch_one(tx, self.get_query, self.output, not_found, id=annotation_id, type=annotation_type)

    async def get_all(
        self, tx: AsyncManagedTransaction, edition_id: str, annotation_type: str | None = None
    ) -> list[T]:
        return await read_annotations(
            tx, edition_id, self.get_all_query, self.output, whole=self.whole, type=annotation_type
        )

    async def delete(self, tx: AsyncManagedTransaction, annotation_id: str, annotation_type: str | None = None) -> None:
        """Delete the annotation if it exists and has the given type."""
        result = await tx.run(self.edition_query, id=annotation_id, type=annotation_type)
        record = await result.single()
        if record is None:
            return
        await touch_edition(tx, record["edition_id"])
        await tx.run(self.delete_query, id=annotation_id)

    async def delete_all(
        self, tx: AsyncManagedTransaction, edition_id: str, annotation_type: str | None = None
    ) -> None:
        await tx.run(self.delete_all_query, edition_id=edition_id, type=annotation_type)
