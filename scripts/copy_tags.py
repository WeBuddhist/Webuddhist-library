# ruff: noqa: T201
"""Seed an application's tags from another application's.

Every tag of --from (its title and description) is copied as a new Tag owned by --to, and the
works and segments carrying the original get the copy too. From then on the two applications'
tags are independent: tagging, untagging or deleting in one never changes the other.

Run it once, on a target application that has no tags yet. It refuses otherwise, so a second
run cannot re-add works the target has untagged since.

Usage:
    python -m scripts.copy_tags --from webuddhist --to lbdfi --dry-run
    python -m scripts.copy_tags --from webuddhist --to lbdfi

Requires NEO4J_URI, NEO4J_USERNAME, NEO4J_PASSWORD. When OPENSEARCH_ENDPOINT is set, the
catalog-search documents of the tagged texts are refreshed so tag filters find them; otherwise
run scripts.reindex afterwards.
"""

import argparse
import asyncio
import sys
from typing import LiteralString, Protocol

from config import check_environment, settings
from database import Database, tag
from errors import OpenPechaError
from search.catalog import CatalogSearchService
from search.client import create_search_client

PREVIEW_QUERY: LiteralString = """
CALL () {
    MATCH (source_tag:Tag)-[:BELONGS_TO]->(:Application {id: $source})
    RETURN count(source_tag) AS tags,
           sum(count { (:Work)-[:HAS_TAG]->(source_tag) }) AS work_links,
           sum(count { (:Segment)-[:HAS_TAG]->(source_tag) }) AS segment_links
}
RETURN tags, work_links, segment_links,
       count { (:Tag)-[:BELONGS_TO]->(:Application {id: $target}) } AS target_tags,
       [application IN [$source, $target] WHERE NOT EXISTS { (:Application {id: application}) }] AS missing
"""
WORK_TEXT_IDS_QUERY: LiteralString = """
MATCH (t:Text)-[:TEXT_OF]->(w:Work) WHERE w.id IN $work_ids
RETURN t.id AS id ORDER BY id
"""


class CatalogIndex(Protocol):
    async def index_entity(self, kind: str, entity_id: str, db: Database) -> None: ...


async def preview(db: Database, source: str, target: str) -> dict:
    [record] = await db.query(PREVIEW_QUERY, source=source, target=target)
    return dict(record)


async def copy(db: Database, source: str, target: str, catalog: CatalogIndex | None) -> tuple[tag.TagCopy, list[str]]:
    """Copy the tags, then refresh the catalog documents of the texts whose works gained a tag.

    Returns the copy and the IDs of texts whose search refresh failed. The copy is already
    committed by then; scripts.reindex repairs a failed refresh.
    """
    result = await tag.copy_to_application(db, source, target)
    failed: list[str] = []
    if catalog is None or not result.work_ids:
        return result, failed
    for record in await db.query(WORK_TEXT_IDS_QUERY, work_ids=result.work_ids):
        try:
            await catalog.index_entity("text", record["id"], db)
        except Exception:  # noqa: BLE001 - report every text that needs a reindex
            failed.append(record["id"])
    return result, failed


async def run(source: str, target: str, *, dry_run: bool) -> int:
    check_environment(settings)
    async with Database.from_settings(settings) as db:
        if dry_run:
            counts = await preview(db, source, target)
            if counts["missing"]:
                print(f"\n❌ Application(s) not found: {', '.join(counts['missing'])}\n")
                return 1
            if source == target:
                print("\n❌ Source and target application must differ\n")
                return 1
            print(f"\nWould copy {counts['tags']} tag(s) from '{source}' to '{target}'.")
            print(f"   Work links:    {counts['work_links']}")
            print(f"   Segment links: {counts['segment_links']}")
            if counts["target_tags"]:
                print(f"\n❌ '{target}' already has {counts['target_tags']} tag(s); the copy would be refused.\n")
                return 1
            print()
            return 0

        if not settings.opensearch_endpoint:
            return _report(source, target, *await copy(db, source, target, None), searched=False)
        async with create_search_client(settings) as client:
            catalog = CatalogSearchService(client=client, index_name=settings.opensearch_catalog_index)
            return _report(source, target, *await copy(db, source, target, catalog), searched=True)


def _report(source: str, target: str, result: tag.TagCopy, failed: list[str], *, searched: bool) -> int:
    print(f"\n✅ Copied {result.tags} tag(s) from '{source}' to '{target}'.")
    print(f"   Work links:    {result.work_links} ({len(result.work_ids)} work(s))")
    print(f"   Segment links: {result.segment_links}")
    if not searched:
        print("\n⚠️  OPENSEARCH_ENDPOINT is not set; run scripts.reindex so tag filters in search find these texts.\n")
        return 0
    if failed:
        print(f"\n⚠️  Search refresh failed for {len(failed)} text(s); run scripts.reindex to repair:")
        print("   " + ", ".join(failed) + "\n")
        return 1
    print("   Catalog search refreshed.\n")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Seed an application's tags with a copy of another application's tags.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  %(prog)s --from webuddhist --to lbdfi --dry-run
  %(prog)s --from webuddhist --to lbdfi
        """,
    )
    parser.add_argument("--from", dest="source", required=True, help="Application whose tags are copied")
    parser.add_argument("--to", dest="target", required=True, help="Application that receives the copies")
    parser.add_argument("--dry-run", action="store_true", help="Show what would be copied without writing")
    args = parser.parse_args()
    try:
        sys.exit(asyncio.run(run(args.source.strip().lower(), args.target.strip().lower(), dry_run=args.dry_run)))
    except OpenPechaError as e:
        print(f"\n❌ {e}\n")
        sys.exit(1)


if __name__ == "__main__":
    main()
