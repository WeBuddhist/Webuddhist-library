from itertools import pairwise
from typing import Annotated, Self

from pydantic import Field, model_validator

from .annotation import Span
from .base import LocalizedString, NonEmptyStr, OpenPechaModel, _dedupe
from .enums import EditionType

SCRIPT_CODE_PATTERN = r"^[A-Z][a-z]{3}$"
type ScriptCode = Annotated[
    str, Field(pattern=SCRIPT_CODE_PATTERN, description="ISO 15924 script code, such as Latn, Hant or Tibt")
]


class ExcerptSource(OpenPechaModel):
    """Spans of one edition, in that edition's positions, joined in order to make up an excerpt edition."""

    edition_id: NonEmptyStr
    spans: list[Span] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_spans(self) -> Self:
        if any(span.start == span.end for span in self.spans):
            raise ValueError("a span must cover at least one character")
        if any(b.start < a.end for a, b in pairwise(sorted(self.spans, key=lambda span: span.start))):
            raise ValueError("spans must not overlap")
        return self


class TransliterationSource(OpenPechaModel):
    """The edition a transliteration renders. Each transliteration segment names a source segment's reference."""

    edition_id: NonEmptyStr


class TransliterationOutput(TransliterationSource):
    stale: bool = Field(description="True when the source edition's content changed after the transliteration was made")


class EditionBase(OpenPechaModel):
    bdrc: NonEmptyStr | None = None
    wiki: NonEmptyStr | None = None
    type: EditionType
    script: ScriptCode | None = Field(
        default=None, description="For type 'transliteration': the script it is written in, as an ISO 15924 code"
    )
    phonetics_for: NonEmptyStr | None = Field(
        default=None,
        description="For type 'transliteration': who it is written for, such as en or fr. A plain value that the "
        "library stores and returns as given, not checked against the languages list",
    )
    source: NonEmptyStr | None = None
    colophon: NonEmptyStr | None = None
    incipit_title: LocalizedString | None = None
    alt_incipit_titles: list[LocalizedString] | None = None

    @model_validator(mode="after")
    def validate_edition(self) -> Self:
        if self.type == EditionType.DIPLOMATIC and not self.bdrc:
            raise ValueError("When type is 'diplomatic', bdrc must be provided")
        if self.type is EditionType.CRITICAL and self.bdrc:
            raise ValueError("When type is 'critical', bdrc should not be provided")
        if (self.type is EditionType.TRANSLITERATION) != (self.script is not None):
            raise ValueError("Editions of type 'transliteration', and only they, take a script")
        if (self.type is EditionType.TRANSLITERATION) != (self.phonetics_for is not None):
            raise ValueError("Editions of type 'transliteration', and only they, take phonetics_for")
        if self.alt_incipit_titles and self.incipit_title is None:
            raise ValueError("alt_incipit_titles can only be set when incipit_title is also provided")
        return self

    @model_validator(mode="after")
    def remove_duplicate_alt_incipit_titles(self) -> Self:
        if self.incipit_title is not None and self.alt_incipit_titles is not None:
            self.alt_incipit_titles = _dedupe(list(self.alt_incipit_titles), self.incipit_title) or None
        return self


class EditionInput(EditionBase):
    pass


class EditionOutput(EditionBase):
    id: NonEmptyStr
    text_id: NonEmptyStr
    excerpt_of: ExcerptSource | None = None
    transliteration_of: TransliterationOutput | None = None
    transliterations: list[str] = Field(
        default_factory=list, description="IDs of the transliteration editions that render this edition"
    )
