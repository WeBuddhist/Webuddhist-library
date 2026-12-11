from typing import TYPE_CHECKING

from database.content_state import touch_edition
from database.database import Database
from database.repository import reading, writing
from models.annotation import FootnoteInput, NoteInput, NoteOutput, Span
from models.enums import NoteType

from .single_span import SingleSpanKind

if TYPE_CHECKING:
    from neo4j import AsyncManagedTransaction

NOTE = SingleSpanKind(
    label="Note",
    edge="NOTE_OF",
    type_label="NoteType",
    output=NoteOutput,
    noun="Note",
    fields="annotation.text AS text,",
    properties="text: $text, ",
    whole=True,
)


@writing
async def add(tx: AsyncManagedTransaction, edition_id: str, note: NoteInput, note_type: NoteType) -> str:
    return await NOTE.add(tx, edition_id, note, str(note_type), text=note.text)


@writing
async def add_footnote(tx: AsyncManagedTransaction, edition_id: str, note: FootnoteInput) -> str:
    point = NoteInput(span=Span(start=note.position, end=note.position), text=note.text, metadata=note.metadata)
    return await add(tx, edition_id, point, NoteType.FOOTNOTE)


@writing
async def delete(tx: AsyncManagedTransaction, note_id: str, note_type: NoteType = NoteType.DURCHEN) -> None:
    await NOTE.delete(tx, note_id, str(note_type))


@reading
async def get(tx: AsyncManagedTransaction, note_id: str, note_type: NoteType = NoteType.DURCHEN) -> NoteOutput:
    return await NOTE.get(tx, note_id, str(note_type))


@reading
async def get_all(
    tx: AsyncManagedTransaction, edition_id: str, note_type: NoteType = NoteType.DURCHEN
) -> list[NoteOutput]:
    return await NOTE.get_all(tx, edition_id, str(note_type))


async def add_durchen(db: Database, edition_id: str, note: NoteInput) -> str:
    return await add(db, edition_id, note, NoteType.DURCHEN)


@writing
async def add_durchens(tx: AsyncManagedTransaction, edition_id: str, notes: list[NoteInput]) -> list[str]:
    return [await add(tx, edition_id, note, NoteType.DURCHEN) for note in notes]


@writing
async def add_footnotes(tx: AsyncManagedTransaction, edition_id: str, notes: list[FootnoteInput]) -> list[str]:
    return [await add_footnote(tx, edition_id, note) for note in notes]


@writing
async def delete_all_footnotes(tx: AsyncManagedTransaction, edition_id: str) -> None:
    await touch_edition(tx, edition_id)
    await NOTE.delete_all(tx, edition_id, str(NoteType.FOOTNOTE))
