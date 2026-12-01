from typing import TYPE_CHECKING

from database.repository import reading, writing
from models.annotation import BibliographicMetadataInput, BibliographicMetadataOutput

from .single_span import SingleSpanKind

if TYPE_CHECKING:
    from neo4j import AsyncManagedTransaction

BIBLIOGRAPHY = SingleSpanKind(
    label="BibliographicMetadata",
    edge="BIBLIOGRAPHY_OF",
    type_label="BibliographyType",
    output=BibliographicMetadataOutput,
    noun="Bibliographic metadata",
    fields="annotation_type.name AS type,",
)


@writing
async def add(tx: AsyncManagedTransaction, edition_id: str, item: BibliographicMetadataInput) -> str:
    return await BIBLIOGRAPHY.add(tx, edition_id, item, item.type.value)


@writing
async def delete(tx: AsyncManagedTransaction, bibliographic_id: str) -> None:
    await BIBLIOGRAPHY.delete(tx, bibliographic_id)


@reading
async def get(tx: AsyncManagedTransaction, bibliographic_id: str) -> BibliographicMetadataOutput:
    return await BIBLIOGRAPHY.get(tx, bibliographic_id)


@reading
async def get_all(tx: AsyncManagedTransaction, edition_id: str) -> list[BibliographicMetadataOutput]:
    return await BIBLIOGRAPHY.get_all(tx, edition_id)
