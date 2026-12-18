import re
from typing import Self

from pydantic import Field, field_validator, model_validator

from .annotation import (
    PaginationInput,
    SegmentationInput,
)
from .base import LANGUAGE_TAG_PATTERN, LanguageFilter, NonEmptyStr, OpenPechaModel
from .edition import EditionInput, ExcerptSource, TransliterationSource
from .enums import EditionType, LicenseType


class PaginationParams(OpenPechaModel):
    limit: int = Field(default=20, ge=1, le=100, description="Maximum number of items to return")
    offset: int = Field(default=0, ge=0, description="Number of items to skip")


class AnnotationSegmentsPaginationParams(PaginationParams):
    limit: int = Field(default=500, ge=1, le=500, description="Maximum number of segments to return")


class TextFacetFilter(OpenPechaModel):
    category_id: str | None = None
    tag_id: list[str] = Field(
        default=[],
        description="Application tag IDs. Repeat the parameter for groups that must all match; "
        "within a group, comma-separated IDs are alternatives. `tag_id=A,B&tag_id=C` means (A or B) and C.",
    )
    author_id: str | None = None
    bdrc: str | None = None
    wiki: str | None = None
    license: list[LicenseType] = Field(default=[], description="Repeat the parameter to match any of several licenses.")

    @field_validator("tag_id")
    @classmethod
    def validate_tag_id(cls, value: list[str]) -> list[str]:
        if any(not tag_id.strip() for group in value for tag_id in group.split(",")):
            raise ValueError("each tag_id must be a comma-separated list of non-empty tag IDs")
        return value

    @property
    def tag_groups(self) -> list[list[str]]:
        return [[tag_id.strip() for tag_id in group.split(",")] for group in self.tag_id]


class TextFilter(TextFacetFilter):
    language: LanguageFilter | None = None
    title: NonEmptyStr | None = Field(default=None, min_length=2, description="Filter by title, minimum 2 characters")


class TextsQueryParams(PaginationParams, TextFilter):
    pass


class PersonFilter(OpenPechaModel):
    name: NonEmptyStr | None = Field(
        default=None, min_length=2, description="Filter by person name, minimum 2 characters"
    )
    bdrc: str | None = Field(None, description="Filter by BDRC ID")
    wiki: str | None = Field(None, description="Filter by Wiki ID")


class PersonsQueryParams(PaginationParams, PersonFilter):
    pass


class EditionsQueryParams(OpenPechaModel):
    edition_type: EditionType | None = Field(None, description="Filter by edition type")


class RelatedSegmentsFilter(OpenPechaModel):
    text_id: str | None = Field(default=None, description="Filter related segments by text ID")
    edition_id: str | None = Field(default=None, description="Filter related segments by edition ID")
    language: LanguageFilter | None = Field(default=None, description="Filter related segments by text language")
    license: list[LicenseType] = Field(default=[], description="Repeat the parameter to match any of several licenses.")


class DirectRelatedSegmentsQueryParams(PaginationParams, RelatedSegmentsFilter):
    pass


class EditionRequestModel(OpenPechaModel):
    metadata: EditionInput
    pagination: PaginationInput | None = None
    segmentation: SegmentationInput | None = None
    content: NonEmptyStr | None = None
    excerpt_of: ExcerptSource | None = Field(
        default=None, description="For type 'excerpt': the edition and its ordered spans that make up the content"
    )
    transliteration_of: TransliterationSource | None = Field(
        default=None,
        description="For type 'transliteration': the critical edition of the same text that it renders. "
        "Each segment's reference must name a segment of that edition.",
    )

    @model_validator(mode="after")
    def validate_content_source(self) -> Self:
        if (self.content is None) == (self.excerpt_of is None):
            raise ValueError("Provide either content or excerpt_of")
        if (self.excerpt_of is not None) != (self.metadata.type is EditionType.EXCERPT):
            raise ValueError("Editions of type 'excerpt', and only they, take excerpt_of")
        if self.excerpt_of is not None and (self.segmentation or self.pagination):
            raise ValueError("Excerpt editions take their annotations from their source edition")
        return self

    @model_validator(mode="after")
    def validate_transliteration(self) -> Self:
        if (self.transliteration_of is not None) != (self.metadata.type is EditionType.TRANSLITERATION):
            raise ValueError("Editions of type 'transliteration', and only they, take transliteration_of")
        if self.transliteration_of is None:
            return self
        if self.segmentation is None or self.pagination is not None:
            raise ValueError("Transliteration editions take a segmentation and no pagination")
        if any(segment.reference is None for segment in self.segmentation.segments):
            raise ValueError("Every transliteration segment needs the reference of the source segment it renders")
        return self

    @model_validator(mode="after")
    def validate_spans_within_content(self) -> Self:
        if self.content is None:
            return self
        for annotation in (self.segmentation, self.pagination):
            if annotation is not None and annotation.max_end > len(self.content):
                raise ValueError(
                    f"annotation spans extend to {annotation.max_end} but content is {len(self.content)} characters; "
                    "spans must be Unicode code point offsets into the submitted content"
                )
        return self

    @model_validator(mode="after")
    def validate_annotation(self) -> Self:
        if self.metadata.type is EditionType.CRITICAL:
            if not self.segmentation:
                raise ValueError("Critical editions must have segmentation_annotation")
            if self.pagination:
                raise ValueError("Critical editions must not have pagination_annotation")
        elif self.metadata.type is EditionType.DIPLOMATIC and not self.pagination:
            raise ValueError("Diplomatic editions must have pagination_annotation")

        return self


class LanguageCreateRequest(OpenPechaModel):
    code: NonEmptyStr = Field(description="A language such as zh, or a variant of one such as zh-Hant")
    name: NonEmptyStr

    @model_validator(mode="after")
    def validate_variant_code(self) -> Self:
        if "-" in self.code and not re.fullmatch(LANGUAGE_TAG_PATTERN, self.code):
            raise ValueError("A variant code is a language code followed by subtags, such as zh-Hant or en-US")
        return self


class ApplicationCreateRequest(OpenPechaModel):
    name: NonEmptyStr
