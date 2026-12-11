from typing import TYPE_CHECKING

from database.database import Database
from database.repository import reading, writing
from models.annotation import MarkInput, MarkOutput
from models.enums import MarkType

from .single_span import SingleSpanKind

if TYPE_CHECKING:
    from neo4j import AsyncManagedTransaction

MARK = SingleSpanKind(label="Mark", edge="MARK_OF", type_label="MarkType", output=MarkOutput, noun="Mark")


@writing
async def add(tx: AsyncManagedTransaction, edition_id: str, mark: MarkInput, mark_type: MarkType) -> str:
    return await MARK.add(tx, edition_id, mark, mark_type.value)


@writing
async def delete(tx: AsyncManagedTransaction, mark_id: str) -> None:
    await MARK.delete(tx, mark_id)


@reading
async def get(tx: AsyncManagedTransaction, mark_id: str) -> MarkOutput:
    return await MARK.get(tx, mark_id)


@reading
async def get_all(
    tx: AsyncManagedTransaction, edition_id: str, mark_type: MarkType = MarkType.YIGCHUNG
) -> list[MarkOutput]:
    return await MARK.get_all(tx, edition_id, mark_type.value)


async def add_yigchung(db: Database, edition_id: str, mark: MarkInput) -> str:
    return await add(db, edition_id, mark, MarkType.YIGCHUNG)


@writing
async def add_yigchungs(tx: AsyncManagedTransaction, edition_id: str, marks: list[MarkInput]) -> list[str]:
    return [await add(tx, edition_id, mark, MarkType.YIGCHUNG) for mark in marks]
