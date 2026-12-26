"""Pure-stdlib B2B Lead, Contact, Tech-Stack & Buying-Signals Enricher."""
from __future__ import annotations

import argparse
import concurrent.futures
import gzip
import html
import json
import re
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

USER_AGENT = (
    "Mozilla/5.0 (compatible; B2BLeadTechEnricher/1.0; +https://apify.com/dmkwon)"
)

EMAIL_RE = re.compile(r"\b[a-zA-Z0-9._%+\-]{1,64}@[a-zA-Z0-9.\-]{1,253}\.[a-zA-Z]{2,12}\b")
PHONE_RE = re.compile(r"(?:tel:|href=[\"']tel:)([+\d][\d\s().\-]{6,22}\d)", re.IGNORECASE)
TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)
META_DESC_RE = re.compile(
    r'<meta[^>]+name=["\']description["\'][^>]+content=["\']([^"\']*)["\']',
    re.IGNORECASE,
)
META_DESC_ALT_RE = re.compile(
    r'<meta[^>]+content=["\']([^"\']*)["\'][^>]+name=["\']description["\']',
    re.IGNORECASE,
)
VIEWPORT_RE = re.compile(r'<meta[^>]+name=["\']viewport["\']', re.IGNORECASE)
HREF_RE = re.compile(r'href=["\']([^"\'#]+)["\']', re.IGNORECASE)

NOISE_EMAIL_EXT = (".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".css", ".js", ".woff", ".woff2")
NOISE_EMAIL_DOMAINS = (
    "example.com",
    "example.org",
    "sentry.io",
    "sentry-next.wixpress.com",
    "wixpress.com",
    "w3.org",
    "schema.org",
    "yourdomain.com",
    "domain.com",
)

SOCIAL_PATTERNS: dict[str, re.Pattern[str]] = {
    "linkedin": re.compile(r"https?://(?:www\.)?linkedin\.com/(?:company|in)/[A-Za-z0-9\-_%]+", re.I),
    "twitter_x": re.compile(r"https?://(?:www\.)?(?:twitter\.com|x\.com)/[A-Za-z0-9_]{2,30}", re.I),
    "github": re.compile(r"https?://(?:www\.)?github\.com/[A-Za-z0-9\-_]+", re.I),
    "youtube": re.compile(r"https?://(?:www\.)?youtube\.com/(?:@[A-Za-z0-9\-_.]+|channel/[A-Za-z0-9\-_]+|c/[A-Za-z0-9\-_]+)", re.I),
    "instagram": re.compile(r"https?://(?:www\.)?instagram\.com/[A-Za-z0-9_.]{2,30}", re.I),
    "facebook": re.compile(r"https?://(?:www\.)?facebook\.com/[A-Za-z0-9.\-_]{2,60}", re.I),
    "telegram": re.compile(r"https?://t\.me/[A-Za-z0-9_]{3,40}", re.I),
}

SOCIAL_IGNORE = {"share", "sharer", "intent", "home", "login", "signup", "watch", "privacy", "terms", "plugins"}

TECH_SIGNATURES: dict[str, tuple[str, list[str]]] = {
    "Shopify": ("ecommerce", ["cdn.shopify.com", "myshopify.com", "shopify-section"]),
    "WooCommerce": ("ecommerce", ["woocommerce", "wc-blocks"]),
    "WordPress": ("cms", ["wp-content/", "wp-includes/"]),
    "Webflow": ("cms", ["assets.website-files.com", "data-wf-site", "webflow.js"]),
    "Next.js": ("framework", ["__next_data__", "/_next/static/"]),
    "React": ("framework", ["data-reactroot", "react-dom", "__next_data__"]),
    "Stripe": ("payments", ["js.stripe.com", "checkout.stripe.com"]),
    "HubSpot": ("crm", ["js.hs-scripts.com", "hsforms.net", "hubspot"]),
    "Intercom": ("support", ["widget.intercom.io", "intercomsettings"]),
    "Zendesk": ("support", ["static.zdassets.com", "zendesk.com/embeddable"]),
    "Crisp": ("support", ["client.crisp.chat"]),
    "Drift": ("support", ["js.driftt.com"]),
    "Salesforce": ("crm", ["force.com", "pardot.com"]),
    "Calendly": ("scheduling", ["assets.calendly.com", "calendly.com/"]),
    "Google Analytics / GTM": ("analytics", ["googletagmanager.com", "gtag(", "google-analytics.com"]),
    "Meta Pixel": ("ads", ["connect.facebook.net", "fbq("]),
    "TikTok Pixel": ("ads", ["analytics.tiktok.com", "ttq.load"]),
    "LinkedIn Insight": ("ads", ["snap.licdn.com", "_linkedin_partner_id"]),
    "Cloudflare": ("infra", ["__cf_bm", "cdnjs.cloudflare.com", "cloudflareinsights"]),
    "Vercel": ("infra", ["x-vercel-id", "vercel-insights", "_vercel/insights"]),
    "Netlify": ("infra", ["x-nf-request-id", "netlify"]),
    "AWS CloudFront": ("infra", ["cloudfront.net", "x-amz-cf-id"]),
    "Klaviyo": ("marketing", ["static.klaviyo.com", "klaviyo.com"]),
    "Mailchimp": ("marketing", ["chimpstatic.com", "list-manage.com"]),
    "Segment": ("analytics", ["cdn.segment.com/analytics.js"]),
    "PostHog": ("analytics", ["us.i.posthog.com", "eu.i.posthog.com", "posthog"]),
    "Sentry": ("monitoring", ["browser.sentry-cdn.com", "ingest.sentry.io"]),
}

AD_TECH_NAMES = {"Meta Pixel", "TikTok Pixel", "LinkedIn Insight"}
SUBPAGE_HINTS = ("/contact", "/about", "/team", "/careers", "/jobs", "/pricing", "/support")
HIRING_HINTS = ("/careers", "/jobs", "greenhouse.io", "lever.co", "ashbyhq.com", "workable.com", "breezy.hr")


def normalize_url(raw: str) -> tuple[str, str]:
    s = (raw or "").strip()
    if not s:
        return "", ""
    if not s.startswith(("http://", "https://")):
        s = "https://" + s
    parsed = urllib.parse.urlparse(s)
    domain = (parsed.netloc or parsed.path.split("/")[0]).lower().removeprefix("www.")
    if not domain:
        return "", ""
    clean_url = f"{parsed.scheme}://{parsed.netloc}{parsed.path or '/'}"
    return domain, clean_url


def _fetch_page(url: str, timeout: int = 12) -> tuple[int, str, str, int, dict[str, str], bool]:
    t0 = time.monotonic()
    ctx = ssl.create_default_context()
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8",
            "Accept-Encoding": "gzip, identity",
            "Accept-Language": "en-US,en;q=0.9",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
            raw = resp.read(700_000)
            if resp.headers.get("Content-Encoding", "").lower() == "gzip":
                try:
                    raw = gzip.decompress(raw)
                except OSError:
                    pass
            charset = resp.headers.get_content_charset() or "utf-8"
            body = raw.decode(charset, errors="replace")
            headers = {k.lower(): v for k, v in resp.headers.items()}
            return (
                int(resp.status),
                resp.geturl(),
                body,
                int((time.monotonic() - t0) * 1000),
                headers,
                resp.geturl().startswith("https://"),
            )
    except urllib.error.HTTPError as exc:
        return exc.code, url, "", int((time.monotonic() - t0) * 1000), {}, url.startswith("https://")
    except Exception:
        return 0, url, "", int((time.monotonic() - t0) * 1000), {}, False


def _clean_emails(text: str) -> set[str]:
    found: set[str] = set()
    for m in EMAIL_RE.findall(text):
        em = m.lower().strip(".")
        if any(em.endswith(ext) for ext in NOISE_EMAIL_EXT):
            continue
        dom = em.split("@", 1)[1]
        if dom in NOISE_EMAIL_DOMAINS or any(dom.endswith("." + d) for d in NOISE_EMAIL_DOMAINS):
            continue
        found.add(em)
    return found


def _extract_socials(text: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for net, pat in SOCIAL_PATTERNS.items():
        urls = []
        seen = set()
        for raw_u in pat.findall(text):
            u = raw_u.rstrip("/.,;\"'")
            tail = u.rsplit("/", 1)[-1].lower()
            norm_key = re.sub(r"^https?://(?:www\.)?", "", u.lower())
            if tail in SOCIAL_IGNORE or norm_key in seen:
                continue
            seen.add(norm_key)
            urls.append(u)
            if len(urls) >= 3:
                break
        if urls:
            out[net] = urls
    return out


def _detect_tech(combined_lower: str, headers: dict[str, str]) -> list[dict[str, str]]:
    header_blob = " ".join(f"{k}:{v}" for k, v in headers.items()).lower()
    haystack = combined_lower + "\n" + header_blob
    detected: list[dict[str, str]] = []
    for tech_name, (category, markers) in TECH_SIGNATURES.items():
        if any(mk in haystack for mk in markers):
            detected.append({"name": tech_name, "category": category})
    return detected


def enrich_domain(
    raw_input: str,
    crawl_subpages: bool = True,
    max_subpages: int = 3,
    include_markdown: bool = True,
) -> dict[str, Any]:
    domain, start_url = normalize_url(raw_input)
    if not domain:
        return {"input": raw_input, "ok": False, "error": "Invalid domain or URL"}

    status, final_url, body, load_ms, headers, ssl_ok = _fetch_page(start_url)
    if status == 0 and start_url.startswith("https://"):
        status, final_url, body, load_ms, headers, ssl_ok = _fetch_page(
            start_url.replace("https://", "http://", 1)
        )

    if status == 0 or status >= 400 and not body:
        return {
            "domain": domain,
            "input": raw_input,
            "ok": False,
            "http_status": status,
            "final_url": final_url,
            "load_time_ms": load_ms,
            "ssl_ok": ssl_ok,
            "error": f"Failed to fetch (HTTP {status})",
        }

    title_m = TITLE_RE.search(body)
    title = html.unescape(re.sub(r"\s+", " ", title_m.group(1)).strip()) if title_m else ""
    desc_m = META_DESC_RE.search(body) or META_DESC_ALT_RE.search(body)
    meta_desc = html.unescape(desc_m.group(1).strip()) if desc_m else ""
    mobile_ok = bool(VIEWPORT_RE.search(body))

    all_html = body
    subpages_checked: list[str] = []
    base_host = urllib.parse.urlparse(final_url).netloc.lower()

    candidate_links: list[str] = []
    seen_links: set[str] = set()
    has_pricing_page = False
    is_hiring = False

    for href in HREF_RE.findall(body):
        hl = href.lower()
        if any(h in hl for h in HIRING_HINTS):
            is_hiring = True
        if "/pricing" in hl:
            has_pricing_page = True
        if crawl_subpages and any(h in hl for h in SUBPAGE_HINTS):
            abs_url = urllib.parse.urljoin(final_url, href)
            p = urllib.parse.urlparse(abs_url)
            if p.scheme in ("http", "https") and p.netloc.lower() == base_host:
                norm = f"{p.scheme}://{p.netloc}{p.path}"
                if norm not in seen_links and norm != final_url:
                    seen_links.add(norm)
                    candidate_links.append(norm)

    if crawl_subpages and max_subpages > 0:
        for sub_url in candidate_links[:max_subpages]:
            s_code, _, s_body, _, _, _ = _fetch_page(sub_url, timeout=8)
            if s_code == 200 and s_body:
                subpages_checked.append(sub_url)
                all_html += "\n" + s_body

    emails = sorted(_clean_emails(all_html))[:15]
    phones = sorted({p.strip() for p in PHONE_RE.findall(all_html)})[:8]
    socials = _extract_socials(all_html)
    tech_stack = _detect_tech(all_html.lower(), headers)
    tech_names = [t["name"] for t in tech_stack]
    has_ad_pixels = any(n in AD_TECH_NAMES for n in tech_names)

    result: dict[str, Any] = {
        "domain": domain,
        "ok": True,
        "final_url": final_url,
        "http_status": status,
        "load_time_ms": load_ms,
        "ssl_ok": ssl_ok,
        "mobile_viewport_ok": mobile_ok,
        "title": title,
        "meta_description": meta_desc[:320],
        "emails": emails,
        "phones": phones,
        "socials": socials,
        "tech_stack": tech_stack,
        "tech_names": tech_names,
        "buying_signals": {
            "has_active_ad_pixels": has_ad_pixels,
            "is_hiring": is_hiring,
            "has_pricing_page": has_pricing_page,
            "detected_tech_count": len(tech_names),
        },
        "subpages_checked": subpages_checked,
    }

    if include_markdown:
        soc_list = ", ".join(f"{k}: {v[0]}" for k, v in socials.items()) or "none"
        signals = []
        if has_ad_pixels:
            signals.append("ACTIVE_ADS")
        if is_hiring:
            signals.append("HIRING")
        if has_pricing_page:
            signals.append("PRICING_PAGE")
        result["markdown_brief"] = "\n".join(
            [
                f"## {title or domain} (`{domain}`)",
                f"- **Health:** HTTP {status} | {load_ms} ms | SSL: {'YES' if ssl_ok else 'NO'} | Mobile: {'YES' if mobile_ok else 'NO'}",
                f"- **Emails ({len(emails)}):** {', '.join(emails[:5]) or 'none found'}",
                f"- **Phones:** {', '.join(phones[:3]) or 'none found'}",
                f"- **Tech ({len(tech_names)}):** {', '.join(tech_names[:10]) or 'none detected'}",
                f"- **Buying Signals:** {', '.join(signals) or 'none'}",
                f"- **Socials:** {soc_list}",
            ]
        )

    return result


def enrich_batch(
    domains: list[str],
    crawl_subpages: bool = True,
    max_subpages: int = 3,
    concurrency: int = 6,
    include_markdown: bool = True,
) -> list[dict[str, Any]]:
    workers = max(1, min(15, concurrency))
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
        futures = [
            ex.submit(enrich_domain, d, crawl_subpages, max_subpages, include_markdown)
            for d in domains
            if str(d).strip()
        ]
        return [f.result() for f in futures]


def _cli() -> int:
    ap = argparse.ArgumentParser(description="Live test CLI for B2B Lead & Tech Enricher.")
    ap.add_argument("--domains", nargs="+", default=["apify.com", "dimondimon48-droid.github.io"])
    ap.add_argument("--max-subpages", type=int, default=2)
    args = ap.parse_args()
    out = enrich_batch(args.domains, True, args.max_subpages, 4, True)
    print(json.dumps({"count": len(out), "results": out}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(_cli())
