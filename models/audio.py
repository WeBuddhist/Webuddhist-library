from typing import Annotated

from pydantic import MISSING, Field, ValidateAs

from .base import LocalizedString, NonEmptyStr, OpenPechaModel, PatchModel
from .contribution import AIContribution, ContributionOutputItem, PersonContributionInput
from .enums import ContributorRole, LicenseType, PerformerRole

_Role = Annotated[ContributorRole, ValidateAs(PerformerRole, ContributorRole)]


class PersonPerformer(PersonContributionInput, from_attributes=True):
    role: _Role


class AIPerformer(AIContribution, from_attributes=True):
    role: _Role


type Performer = Annotated[PersonPerformer | AIPerformer, Field(discriminator="type")]
PerformerContributions = Annotated[list[Performer], Field(min_length=1)]


class AudioBase(OpenPechaModel):
    title: LocalizedString | None = None
    language: NonEmptyStr | None = None
    license: LicenseType = LicenseType.PUBLIC_DOMAIN_MARK
    date: NonEmptyStr | None = None


class AudioInput(AudioBase):
    """One performance of a text. `language` defaults to the language of the recited text."""

    contributions: PerformerContributions


class AudioPatch(PatchModel):
    title: LocalizedString | MISSING = MISSING
    language: NonEmptyStr | MISSING = MISSING
    license: LicenseType | MISSING = MISSING
    date: NonEmptyStr | MISSING = MISSING
    contributions: PerformerContributions | MISSING = MISSING


class AudioOutput(AudioBase):
    id: NonEmptyStr
    text_id: NonEmptyStr
    contributions: list[ContributionOutputItem]
    recordings: list[NonEmptyStr]
