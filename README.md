# B2B Lead, Contact, Tech-Stack & Ad-Pixel Enricher (MCP / Clay / n8n)

Zero-browser (`128 MB` RAM) B2B domain enricher built for **outbound sales teams, Clay, n8n, Make, Zapier, and AI agents (MCP)**.

## What It Extracts Per Domain
- **Contacts:** Deduplicated business emails (noise-filtered), phone numbers (`tel:`), and social profiles (`LinkedIn`, `X/Twitter`, `GitHub`, `YouTube`, `Instagram`, `Facebook`, `Telegram`).
- **25+ Technologies & Ad Pixels:** `Shopify`, `WooCommerce`, `WordPress`, `Webflow`, `Next.js`, `React`, `Stripe`, `HubSpot`, `Intercom`, `Zendesk`, `Crisp`, `Salesforce`, `Calendly`, `GTM/GA`, `Meta Pixel`, `TikTok Pixel`, `LinkedIn Insight`, `Cloudflare`, `Vercel`, `Klaviyo`, `Mailchimp`, `Segment`, `PostHog`, `Sentry`.
- **High-Intent Buying Signals:** `has_active_ad_pixels`, `is_hiring` (careers/Greenhouse/Lever/Ashby/Workable), `has_pricing_page`.
- **Website Health:** `http_status`, `load_time_ms`, `ssl_ok`, `mobile_viewport_ok` (great for web/CRO agencies finding slow or broken sites running paid ads!).
- **Compact `markdown_brief`:** Token-efficient summary ready for Claude, Cursor, LangGraph, and MCP tool calling.

## Example Input
```json
{
  "domains": ["apify.com", "stripe.com"],
  "crawlSubpages": true,
  "maxSubpagesPerDomain": 3,
  "concurrency": 6,
  "includeMarkdownBrief": true
}
```

## Transparent Pay-Per-Event (PPE) Pricing
| Event | Price | When Charged |
| --- | --- | --- |
| `actor-start` | `$0.001` | Once per run |
| `domain-enriched` | `$0.004` | Per successfully fetched & enriched domain (unreachable domains are `$0`) |
