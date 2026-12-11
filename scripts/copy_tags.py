# ruff: noqa: T201
"""Copy an application's tags and their work and segment links to an application with no tags.

Each copy has its own title and description. After seeding, each application can tag,
untag or delete independently. The script refuses a target that already has tags so a
rerun cannot restore links the target has removed.

Requires NEO4J_URI, NEO4J_USERNAME and NEO4J_PASSWORD. Set OPENSEARCH_ENDPOINT to
refresh the affected texts so search filters can find them by their new tags. If the
refresh is skipped or fails, the tags stay copied. Run scripts.reindex to repair search.

Usage examples
    python -m scripts.copy_tags --from webuddhist --to lbdfi --dry-run
    python -m scripts.copy_tags --from webuddhist --to lbdfi
"""

import argparse
import asyncio
import sys
from dataclasses import dataclass
from typing import TYPE_CHECKING, LiteralString, Protocol

from config import check_environment, settings
from database import Database, tag
from database.locking import lock_nodes
from errors import DataConflictError, DataNotFoundError, DataValidationError, OpenPechaError
from models.tag import TagInput
from search.catalog import CatalogSearchService
from search.client import create_search_client

if TYPE_CHECKING:
    from collections.abc import Mapping

    from neo4j import AsyncManagedTransaction

REINDEX_HELP = (
    "With OpenSearch configured and API/import writes paused, run\n    python -m scripts.reindex --writes-paused"
)

TAG_SCOPE: LiteralString = """
WITH COLLECT { MATCH (t:Tag)-[:BELONGS_TO]->(:Application {id: $source}) RETURN t } AS tags,
     count { (:Tag)-[:BELONGS_TO]->(:Application {id: $target}) } AS target_tags,
     [id IN [$source, $target] WHERE NOT EXISTS { (:Application {id: id}) }] AS missing
"""
PREVIEW_QUERY: LiteralString = (
    TAG_SCOPE
    + """
RETURN size(tags) AS tags, target_tags, missing,
       count { UNWIND tags AS t MATCH (:Work)-[:HAS_TAG]->(t) } AS work_links,
       count { UNWIND tags AS t MATCH (:Segment)-[:HAS_TAG]->(t) } AS segment_links
"""
)
COPY_LINKS_QUERY: LiteralString = """
UNWIND $pairs AS pair
MATCH (owner:Work|Segment)-[:HAS_TAG]->(:Tag {id: pair.source}), (copy:Tag {id: pair.target})
MERGE (owner)-[:HAS_TAG]->(copy)
WITH CASE WHEN owner:Work THEN owner.id END AS work_id, CASE WHEN owner:Segment THEN owner END AS segment
RETURN count(work_id) AS work_links, count(segment) AS segment_links,
       apoc.coll.sort(collect(DISTINCT work_id)) AS work_ids
"""
WORK_TEXT_IDS_QUERY: LiteralString = """
MATCH (t:Text)-[:TEXT_OF]->(w:Work) WHERE w.id IN $work_ids
RETURN t.id AS id ORDER BY id
"""


@dataclass(frozen=True)
class TagCopy:
    tags: int
    work_links: int
    segment_links: int
    work_ids: list[str]


class CatalogIndex(Protocol):
    async def index_entity(self, kind: str, entity_id: str, db: Database) -> None: ...


def _check_applications(source: str, target: str, scope: Mapping) -> None:
    if source == target:
        raise DataValidationError("Source and target application must differ")
    if missing := scope["missing"]:
        raise DataNotFoundError(f"Application(s) {', '.join(map(repr, missing))} not found")
    if count := scope["target_tags"]:
        raise DataConflictError(f"Application '{target}' already has {count} tag(s). Choose a target with no tags.")


async def preview(db: Database, source: str, target: str) -> dict:
    [record] = await db.query(PREVIEW_QUERY, source=source, target=target)
    return dict(record)


async def _copy_tags(tx: AsyncManagedTransaction, source: str, target: str) -> TagCopy:
    await lock_nodes(tx, "Application", [source, target])
    query = TAG_SCOPE + "RETURN [t IN tags | t.id] AS source_ids, target_tags, missing"
    scope = await (await tx.run(query, source=source, target=target)).single(strict=True)
    _check_applications(source, target, scope)
    await lock_nodes(tx, "Tag", scope["source_ids"])

    pairs = []
    for original in await tag.get_all(tx, source):
        values = TagInput(title=original.title, description=original.description)
        pairs.append({"source": original.id, "target": await tag.create(tx, values, target)})
    links = await (await tx.run(COPY_LINKS_QUERY, pairs=pairs)).single(strict=True)
    return TagCopy(tags=len(pairs), **links)


async def copy(
    db: Database, source: str, target: str, catalog: CatalogIndex | None = None
) -> tuple[TagCopy, list[str]]:
    """Commit the graph copy, then refresh affected texts and return any failed text IDs."""
    result = await db.write(_copy_tags, source, target)
    failed = []
    if catalog is not None and result.work_ids:
        for row in await db.query(WORK_TEXT_IDS_QUERY, work_ids=result.work_ids):
            try:
                await catalog.index_entity("text", row["id"], db)
            except Exception:  # noqa: BLE001 - continue refreshing the remaining texts
                failed.append(row["id"])
    return result, failed


async def run(source: str, target: str, *, dry_run: bool) -> int:
    check_environment(settings)
    async with Database.from_settings(settings) as db:
        if dry_run:
            counts = await preview(db, source, target)
            print(f"\nDry run from '{source}' to '{target}'.")
            print(f"   Source tags:   {counts['tags']}")
            print(f"   Work links:    {counts['work_links']}")
            print(f"   Segment links: {counts['segment_links']}")
            try:
                _check_applications(source, target, counts)
            except OpenPechaError as exc:
                print(f"\n❌ The copy would be refused. {exc}")
                return 1
            print("Run again without --dry-run to copy these tags and links.")
            return 0

        if settings.opensearch_endpoint:
            async with create_search_client(settings) as client:
                catalog = CatalogSearchService(client=client, index_name=settings.opensearch_catalog_index)
                result, failed = await copy(db, source, target, catalog)
        else:
            result, failed = await copy(db, source, target)

    print(f"\n✅ Copied {result.tags} tag(s) from '{source}' to '{target}'.")
    print(f"   Work links:    {result.work_links} ({len(result.work_ids)} work(s))")
    print(f"   Segment links: {result.segment_links}")
    if failed:
        print(f"\n⚠️  Tags were copied. Search refresh failed for {len(failed)} text(s).")
        print("   " + ", ".join(failed))
        print(REINDEX_HELP)
        return 1
    if settings.opensearch_endpoint:
        print("Catalog search refreshed.")
    else:
        print("\n⚠️  OPENSEARCH_ENDPOINT is unset. Reindex so search filters find texts by their new tags.")
        print(REINDEX_HELP)
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--from", dest="source", required=True, help="Application whose tags are copied")
    parser.add_argument("--to", dest="target", required=True, help="Application that receives the copies")
    parser.add_argument("--dry-run", action="store_true", help="Show what would be copied without writing")
    args = parser.parse_args()
    try:
        sys.exit(asyncio.run(run(args.source.strip().lower(), args.target.strip().lower(), dry_run=args.dry_run)))
    except OpenPechaError as exc:
        sys.exit(f"❌ {exc}")


if __name__ == "__main__":
    main()
