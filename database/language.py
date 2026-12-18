from typing import TYPE_CHECKING, LiteralString

from errors import DataValidationError, InvalidRequestError
from models.base import base_language_code
from models.responses import LanguageResponse

from .database import Database
from .repository import (
    create_id,
    fetch_all,
    fetch_record,
    on_constraint_violation,
    raise_if_blockers,
    reading,
    writing,
)

if TYPE_CHECKING:
    from neo4j import AsyncManagedTransaction

GET_ALL_QUERY: LiteralString = """
MATCH (l:Language)
RETURN l.code AS code, l.name AS name
ORDER BY l.code
"""
CREATE_QUERY: LiteralString = """
CREATE (l:Language {code: $code, name: $name})
RETURN l.code AS code
"""
LOCK_QUERY: LiteralString = """
MATCH (l:Language) WHERE toLower(l.code) = toLower($code)
CALL apoc.lock.nodes([l])
FINISH
"""
# A variant has no relationships of its own: texts and audio link to its base language and carry the variant
# as their `bcp47` tag, so its uses are counted through those tags.
DELETE_CHECK_QUERY: LiteralString = """
MATCH (l:Language {code: $code})
RETURN count { ()-[:HAS_LANGUAGE]->(l) } AS reference_count,
       CASE WHEN l.code CONTAINS '-' THEN count {
           (:Text|Audio)-[r:HAS_LANGUAGE]->(:Language {code: $base_code}) WHERE toLower(r.bcp47) = toLower(l.code)
       } ELSE 0 END AS use_count,
       count { MATCH (variant:Language) WHERE variant.code STARTS WITH l.code + '-' } AS variant_count
"""
FIND_CODE_QUERY: LiteralString = """
MATCH (l:Language) WHERE toLower(l.code) = toLower($code)
RETURN l.code AS code
"""
DELETE_QUERY: LiteralString = """
MATCH (l:Language {code: $code})
DELETE l
RETURN $code AS code
"""
_MISSING_LANGUAGE_CODES_QUERY: LiteralString = """
UNWIND $codes AS code
OPTIONAL MATCH (l:Language {code: code})
WITH collect(DISTINCT CASE WHEN l IS NULL THEN code END) AS missing
RETURN missing,
       CASE WHEN size(missing) > 0
         THEN COLLECT { MATCH (lang:Language) WITH lang ORDER BY lang.code RETURN lang.code }
         ELSE []
       END AS available
"""


@reading
async def validated_language_code(tx: AsyncManagedTransaction, tag: str | None) -> str | None:
    if tag is None:
        return None
    code = base_language_code(tag)
    await validate_language_code_exists(tx, code)
    return code


async def _missing_language_codes(tx: AsyncManagedTransaction, codes: list[str]) -> tuple[list[str], list[str]]:
    """Return the codes with no Language node and, only when some are missing, every available code."""
    result = await tx.run(_MISSING_LANGUAGE_CODES_QUERY, codes=codes)
    record = await result.single(strict=True)
    return (record["missing"], record["available"])


async def validate_language_code_exists(tx: AsyncManagedTransaction, language_code: str) -> None:
    """Raise InvalidRequestError listing the available codes if the base language code does not exist."""
    missing, available = await _missing_language_codes(tx, [language_code])
    if not missing:
        return
    if not available:
        raise InvalidRequestError(f"Language '{language_code}' is not present in Neo4j. No languages found.")
    raise InvalidRequestError(
        f"Language '{language_code}' is not present in Neo4j. Available languages: {', '.join(available)}"
    )


async def validate_language_codes_exist(tx: AsyncManagedTransaction, language_codes: list[str]) -> None:
    """Validate that all given base language codes exist. Raises InvalidRequest listing missing and available."""
    missing, available = await _missing_language_codes(tx, [c.lower() for c in language_codes])
    if missing:
        raise InvalidRequestError(
            f"Languages {', '.join(missing)} are not present in Neo4j. Available languages: {', '.join(available)}"
        )


@reading
async def get_all(tx: AsyncManagedTransaction) -> list[LanguageResponse]:
    return await fetch_all(tx, GET_ALL_QUERY, LanguageResponse)


async def _find_code(tx: AsyncManagedTransaction, code: str) -> str | None:
    """The stored spelling of a language or variant code, matched without regard to case."""
    record = await (await tx.run(FIND_CODE_QUERY, code=code)).single()
    return None if record is None else record["code"]


async def resolve_tag(tx: AsyncManagedTransaction, tag: str) -> tuple[str, str]:
    """Return the base language code and the tag to store for a text's or audio's language.

    A tag with a dash names a variant, which must have been created; it is matched without regard to case and
    stored as created. The variant is locked before it is read, so it cannot be deleted while it is being assigned.
    Take this lock after locking the text or audio.
    """
    base_code = base_language_code(tag)
    await validate_language_code_exists(tx, base_code)
    if "-" not in tag:
        return base_code, base_code
    await (await tx.run(LOCK_QUERY, code=tag)).consume()
    variant = await _find_code(tx, tag)
    if variant is None:
        raise InvalidRequestError(f"Language variant '{tag}' has not been created; create it with POST /v2/languages")
    return base_code, variant


async def create(db: Database, code: str, name: str) -> str:
    """Create a language or a variant of one. A variant needs its language, and is stored with that code's case."""

    async def create_transaction(tx: AsyncManagedTransaction) -> str:
        new_code = code
        if "-" in code:
            base_code = base_language_code(code)
            await (await tx.run(LOCK_QUERY, code=base_code)).consume()
            await validate_language_code_exists(tx, base_code)
            new_code = base_code + code[len(base_code) :]
        if existing := await _find_code(tx, new_code):
            raise DataValidationError(f"Language with code '{existing}' already exists")
        return await create_id(tx, CREATE_QUERY, "code", code=new_code, name=name)

    with on_constraint_violation(DataValidationError, f"Language with code '{code}' already exists"):
        return await db.write(create_transaction)


@writing
async def delete(tx: AsyncManagedTransaction, code: str) -> None:
    await (await tx.run(LOCK_QUERY, code=code)).consume()
    not_found = f"Language with code '{code}' not found"
    record = await fetch_record(tx, DELETE_CHECK_QUERY, not_found, code=code, base_code=base_language_code(code))
    raise_if_blockers(
        f"Language '{code}' is referenced by",
        {
            "HAS_LANGUAGE relationship(s)": record["reference_count"],
            "text or audio language tag(s)": record["use_count"],
            "variant(s)": record["variant_count"],
        },
    )
    await tx.run(DELETE_QUERY, code=code)
