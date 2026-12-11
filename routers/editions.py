import logging
from typing import Annotated

from fastapi import APIRouter, Body, Query, status

from content_service import edit_content, read_content, sign_edition_content_url
from database import alignment, edition, recording, transliteration
from database.annotation import bibliographic, mark, pagination, segmentation, table_of_contents
from database.annotation import note as note_database
from dependencies import DatabaseDep, StorageDep
from models.alignment import EditionAlignmentOutput
from models.annotation import (
    BibliographicMetadataInput,
    BibliographicMetadataOutput,
    FootnoteInput,
    FootnoteOutput,
    MarkInput,
    MarkOutput,
    NoteInput,
    NoteOutput,
    PaginationInput,
    PaginationOutput,
    SegmentationInput,
    SegmentationOutput,
    SegmentOutput,
    TableOfContentsInput,
    TableOfContentsOutput,
)
from models.content_operation import ContentOperation
from models.edition import EditionOutput, ScriptCode
from models.enums import NoteType
from models.recording import RecordingOutput
from models.requests import AnnotationSegmentsPaginationParams
from models.responses import IdResponse, PaginatedResponse, PresignedUrlResponse
from routers.params import EditionId
from search.updates import SearchUpdatesDep

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/v2/editions", tags=["Editions"])


@router.get("/{edition_id}", summary="Get edition metadata", description="Retrieve metadata for a specific edition.")
async def get_metadata(edition_id: EditionId, db: DatabaseDep) -> EditionOutput:
    logger.info("Fetching metadata for edition %s", edition_id)
    return await edition.get(db, edition_id=edition_id)


@router.get(
    "/{edition_id}/content", summary="Get edition content", description="Retrieve the base text content of an edition."
)
async def get_content(
    edition_id: EditionId,
    db: DatabaseDep,
    storage: StorageDep,
    span_start: Annotated[int | None, Query(description="Start position for text slice")] = None,
    span_end: Annotated[int | None, Query(description="End position for text slice")] = None,
) -> str:
    return await read_content(db, storage, edition_id, span_start=span_start, span_end=span_end)


@router.get(
    "/{edition_id}/content/url",
    summary="Get edition content URL",
    description="Generate a short-lived presigned URL for downloading the full base text directly from storage.",
)
async def get_content_url(edition_id: EditionId, db: DatabaseDep, storage: StorageDep) -> PresignedUrlResponse:
    return await sign_edition_content_url(db, storage, edition_id)


@router.get(
    "/{edition_id}/segmentation",
    summary="Get edition segmentation",
    description="Retrieve the edition's segmentation.",
    response_model_exclude_none=True,
)
async def get_segmentation_annotation(edition_id: EditionId, db: DatabaseDep) -> SegmentationOutput:
    return await segmentation.get_by_edition(db, edition_id)


@router.post(
    "/{edition_id}/segmentation",
    status_code=status.HTTP_201_CREATED,
    summary="Add edition segmentation",
    description="Add the edition's segmentation.",
)
async def post_segmentation_annotation(
    search: SearchUpdatesDep, edition_id: EditionId, data: SegmentationInput, db: DatabaseDep
) -> IdResponse:
    annotation_id = await segmentation.add(db, edition_id, data)
    search.schedule("edition", edition_id)
    return IdResponse(id=annotation_id)


@router.get(
    "/{edition_id}/segmentation/segments",
    summary="Get edition segmentation segments",
    description="Retrieve paginated segments for the edition's segmentation.",
    response_model_exclude_none=True,
)
async def get_segmentation_segments(
    edition_id: EditionId, params: Annotated[AnnotationSegmentsPaginationParams, Query()], db: DatabaseDep
) -> PaginatedResponse[SegmentOutput]:
    segments = await segmentation.get_segments_by_edition(db, edition_id, offset=params.offset, limit=params.limit + 1)
    return PaginatedResponse.from_items(segments, offset=params.offset, limit=params.limit)


@router.delete(
    "/{edition_id}/segmentation",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete edition segmentation",
    description="Delete the edition's segmentation.",
)
async def delete_segmentation_annotation(search: SearchUpdatesDep, edition_id: EditionId, db: DatabaseDep) -> None:
    await segmentation.delete_by_edition(db, edition_id)
    search.schedule("edition", edition_id)


@router.get(
    "/{edition_id}/alignments",
    summary="Get edition alignments",
    description="Retrieve directional alignment contexts that include this edition.",
)
async def get_alignment_annotations(edition_id: EditionId, db: DatabaseDep) -> list[EditionAlignmentOutput]:
    return await alignment.get_all_for_edition(db, edition_id)


@router.get(
    "/{edition_id}/pagination",
    summary="Get pagination annotations",
    description="Retrieve pagination annotation for an edition.",
)
async def get_pagination_annotation(edition_id: EditionId, db: DatabaseDep) -> PaginationOutput | None:
    return await pagination.get_all(db, edition_id)


@router.post(
    "/{edition_id}/pagination",
    status_code=status.HTTP_201_CREATED,
    summary="Add pagination annotation",
    description="Add a pagination annotation to an edition.",
)
async def post_pagination_annotation(edition_id: EditionId, data: PaginationInput, db: DatabaseDep) -> IdResponse:
    return IdResponse(id=await pagination.add(db, edition_id, data))


@router.get(
    "/{edition_id}/table-of-contents",
    summary="Get table of contents annotations",
    description="Retrieve all table of contents annotations for an edition.",
    response_model_exclude_none=True,
)
async def get_table_of_contents_annotations(edition_id: EditionId, db: DatabaseDep) -> list[TableOfContentsOutput]:
    return await table_of_contents.get_all(db, edition_id)


@router.post(
    "/{edition_id}/table-of-contents",
    status_code=status.HTTP_201_CREATED,
    summary="Add table of contents annotation",
    description="Add a table of contents annotation to an edition.",
)
async def post_table_of_contents_annotation(
    edition_id: EditionId, data: TableOfContentsInput, db: DatabaseDep
) -> IdResponse:
    return IdResponse(id=await table_of_contents.add(db, edition_id, data))


@router.get(
    "/{edition_id}/bibliographic",
    summary="Get bibliographic metadata annotations",
    description="Retrieve all bibliographic metadata annotations for an edition.",
)
async def get_bibliographic_annotations(edition_id: EditionId, db: DatabaseDep) -> list[BibliographicMetadataOutput]:
    return await bibliographic.get_all(db, edition_id)


@router.post(
    "/{edition_id}/bibliographic",
    status_code=status.HTTP_201_CREATED,
    summary="Add bibliographic metadata annotation",
    description="Add bibliographic metadata annotation to an edition.",
)
async def post_bibliographic_annotation(
    edition_id: EditionId, data: BibliographicMetadataInput, db: DatabaseDep
) -> IdResponse:
    return IdResponse(id=await bibliographic.add(db, edition_id, data))


@router.get(
    "/{edition_id}/durchens",
    summary="Get durchen annotations",
    description="Retrieve all durchen annotations for an edition.",
)
async def get_durchen_annotations(edition_id: EditionId, db: DatabaseDep) -> list[NoteOutput]:
    return await note_database.get_all(db, edition_id, NoteType.DURCHEN)


@router.post(
    "/{edition_id}/durchens",
    status_code=status.HTTP_201_CREATED,
    summary="Add durchen annotations",
    description="Atomically add one or more durchen annotations to an edition.",
)
async def post_durchen_annotations(
    edition_id: EditionId, data: Annotated[list[NoteInput], Body(min_length=1)], db: DatabaseDep
) -> list[IdResponse]:
    annotation_ids = await note_database.add_durchens(db, edition_id, data)
    return [IdResponse(id=annotation_id) for annotation_id in annotation_ids]


@router.get(
    "/{edition_id}/footnotes",
    summary="Get footnote annotations",
    description="Retrieve all footnotes (citations, author's notes, etc.) for an edition, ordered by position.",
)
async def get_footnote_annotations(edition_id: EditionId, db: DatabaseDep) -> list[FootnoteOutput]:
    notes = await note_database.get_all(db, edition_id, NoteType.FOOTNOTE)
    return [FootnoteOutput.from_note(note) for note in notes]


@router.post(
    "/{edition_id}/footnotes",
    status_code=status.HTTP_201_CREATED,
    summary="Add footnote annotations",
    description=(
        "Atomically add one or more footnotes to an edition. `position` is a gap index from 0 (before the "
        "first character) to the content length (after the last character); the marker sits before the "
        "character at `position`. Adding footnotes does not change the content."
    ),
)
async def post_footnote_annotations(
    edition_id: EditionId, data: Annotated[list[FootnoteInput], Body(min_length=1)], db: DatabaseDep
) -> list[IdResponse]:
    annotation_ids = await note_database.add_footnotes(db, edition_id, data)
    return [IdResponse(id=annotation_id) for annotation_id in annotation_ids]


@router.delete(
    "/{edition_id}/footnotes",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete all footnote annotations",
    description="Delete every footnote on an edition in one transaction. Durchen notes are not affected.",
)
async def delete_footnote_annotations(edition_id: EditionId, db: DatabaseDep) -> None:
    await note_database.delete_all_footnotes(db, edition_id)


@router.get(
    "/{edition_id}/yigchungs",
    summary="Get yigchung annotations",
    description="Retrieve all yigchung mark annotations for an edition.",
)
async def get_yigchung_annotations(edition_id: EditionId, db: DatabaseDep) -> list[MarkOutput]:
    return await mark.get_all(db, edition_id)


@router.post(
    "/{edition_id}/yigchungs",
    status_code=status.HTTP_201_CREATED,
    summary="Add yigchung annotations",
    description="Atomically add one or more span-only yigchung mark annotations to an edition.",
)
async def post_yigchung_annotations(
    edition_id: EditionId, data: Annotated[list[MarkInput], Body(min_length=1)], db: DatabaseDep
) -> list[IdResponse]:
    annotation_ids = await mark.add_yigchungs(db, edition_id, data)
    return [IdResponse(id=annotation_id) for annotation_id in annotation_ids]


@router.get(
    "/{edition_id}/recordings",
    summary="Get edition recordings",
    description="Retrieve the recordings that follow an edition, for follow-along playback.",
    response_model_exclude_none=True,
)
async def get_recordings(edition_id: EditionId, db: DatabaseDep) -> list[RecordingOutput]:
    return await recording.get_all_by_edition(db, edition_id)


@router.get(
    "/{edition_id}/related", summary="Get related editions", description="Find editions related to a given edition."
)
async def get_related_editions(edition_id: EditionId, db: DatabaseDep) -> list[EditionOutput]:
    logger.info("Finding related editions for edition ID: %s", edition_id)
    return await edition.get_related(db, edition_id)


@router.get(
    "/{edition_id}/transliterations",
    summary="Get edition transliterations",
    description=(
        "List the transliteration editions that render this edition, such as stored phonetics. Each one's "
        "segments carry the reference of the segment they render, `script` and `phonetics_for` give its script "
        "and who it is written for, and `transliteration_of.stale` is true when this edition's content "
        "changed after the transliteration was made."
    ),
)
async def get_transliterations(
    edition_id: EditionId,
    db: DatabaseDep,
    script: Annotated[
        ScriptCode | None, Query(description="Only transliterations in this ISO 15924 script, such as Latn")
    ] = None,
    phonetics_for: Annotated[
        str | None,
        Query(min_length=1, description="Only transliterations with exactly this phonetics_for value, such as fr"),
    ] = None,
) -> list[EditionOutput]:
    return await edition.get_transliterations(db, edition_id, script, phonetics_for)


@router.post(
    "/{edition_id}/transliteration/confirm",
    summary="Confirm a transliteration",
    description=(
        "Mark a transliteration edition as matching its source edition's current content, so "
        "`transliteration_of.stale` becomes false. After the source's content changes, update the "
        "transliteration if needed, then confirm it. Returns `409`, listing them, while any of its segments names "
        "a reference the source no longer has, and `422` for an edition that is not a transliteration."
    ),
)
async def confirm_transliteration(edition_id: EditionId, db: DatabaseDep) -> EditionOutput:
    await transliteration.confirm(db, edition_id)
    return await edition.get(db, edition_id=edition_id)


@router.delete(
    "/{edition_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete edition",
    description="Delete edition metadata and associated annotations. Delete any recordings that follow it first.",
)
async def delete_edition(search: SearchUpdatesDep, edition_id: EditionId, db: DatabaseDep) -> None:
    logger.info("Deleting edition with edition ID: %s", edition_id)
    await edition.delete(db, edition_id)
    search.schedule("edition", edition_id)


@router.patch(
    "/{edition_id}/content",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Patch edition content",
    description="Apply a text operation (INSERT, DELETE, or REPLACE) to the edition's content.",
)
async def patch_content(
    search: SearchUpdatesDep, edition_id: EditionId, data: ContentOperation, db: DatabaseDep, storage: StorageDep
) -> None:
    await edit_content(db, storage, edition_id, data)
    search.schedule("edition", edition_id)
