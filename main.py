"""Apify Store Actor entrypoint for B2B Lead & Tech-Stack Enricher (PPE)."""
from __future__ import annotations

import asyncio

from apify import Actor

from enricher import enrich_batch


async def _safe_charge(event_name: str, count: int = 1) -> None:
    if count <= 0:
        return
    try:
        await Actor.charge(event_name=event_name, count=count)
    except Exception as exc:  # pragma: no cover - local env compatibility
        Actor.log.debug(f"Skipping charge({event_name}, {count}): {exc}")


async def main() -> None:
    async with Actor:
        inp = await Actor.get_input() or {}
        domains = (inp.get("domains") or ["apify.com"])[:500]
        crawl_subpages = bool(inp.get("crawlSubpages", True))
        max_subpages = max(0, min(6, int(inp.get("maxSubpagesPerDomain", 3))))
        concurrency = max(1, min(15, int(inp.get("concurrency", 6))))
        include_markdown = bool(inp.get("includeMarkdownBrief", True))

        await _safe_charge("actor-start", 1)
        Actor.log.info(f"Enriching {len(domains)} domain(s) (subpages={crawl_subpages}, workers={concurrency})...")

        results = enrich_batch(
            domains=domains,
            crawl_subpages=crawl_subpages,
            max_subpages=max_subpages,
            concurrency=concurrency,
            include_markdown=include_markdown,
        )

        ok_count = sum(1 for r in results if r.get("ok"))
        if results:
            await Actor.push_data(results)
        if ok_count > 0:
            await _safe_charge("domain-enriched", ok_count)

        Actor.log.info(f"Finished: {ok_count}/{len(results)} domains enriched cleanly.")


if __name__ == "__main__":
    asyncio.run(main())
