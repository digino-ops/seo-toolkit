# SEO Toolkit

Working tools extracted from a live SEO operation I run: a WordPress content site with an automated publishing pipeline (n8n plus the Claude API, 25 SEO posts per week with HowTo, FAQPage and Article schema) and a programmatic Next.js site indexed through Google Search Console. These are sanitized copies of the scripts that do the daily work. Site-specific credentials and configuration are stripped; everything runs from environment variables.

## What Is Here

### keyword-radar.py

AnswerThePublic-style keyword research from Google and YouTube autocomplete, with no API keys and no cost.

Google only autocompletes queries people actually type, so every suggestion is a real demand signal. The script fans a seed keyword out against a-z suffixes, question prefixes (how, what, why, best...) and preposition suffixes (for, with, vs...), on both Google web search and YouTube, then prints the deduped universe of real queries with the strongest demand signals marked.

```
python3 keyword-radar.py "standing desk"
```

Pure standard library, rate-limited to stay polite.

### wp-interlink.py

Automated internal linking for WordPress over the REST API.

It fetches every published post, extracts topic entities from each body, scores post-to-post relatedness by entity overlap, then inserts 3 to 5 contextual internal links per post. Anchors are placed at natural in-sentence mentions, never inside headings, and never duplicate an existing link. It deliberately prefers linking to newer posts, which need inbound links most. A JSON log prevents re-touching a post within 30 days, so it can run on a schedule against a growing site.

```
WP_USER=... WP_APP_PASSWORD=... WP_BASE=https://example.com/wp-json/wp/v2 python3 wp-interlink.py
```

Pure standard library. The entity patterns are tuned for an AI-tools niche; swap them for your own site's entity set.

### gsc-mcp-server/

A Model Context Protocol server that exposes Google Search Console to AI agents (Claude Code, Claude Desktop, or any MCP client).

Tools:

- get_search_performance: clicks, impressions, CTR and position by query, page, country or device
- list_sitemaps: submitted sitemaps with indexed counts
- inspect_url: indexing verdict, coverage state, last crawl, canonical
- submit_url_for_indexing: push a URL to the Indexing API

I use it so an agent can run the daily SEO ops loop (check rankings, verify indexing on new posts, push updated URLs) without opening a browser.

```
cd gsc-mcp-server && npm install
GOOGLE_SERVICE_ACCOUNT=/path/to/sa.json GSC_SITE_URL=https://example.com/ node index.js
```

## The Bigger System

These scripts are the extractable pieces of a larger pipeline that stays private because it contains business data:

- An n8n workflow constellation that pulls automation templates from a public API daily, dedupes them into Airtable, classifies them with the Claude API, and publishes schema-marked SEO posts to WordPress on a weekday schedule
- A programmatic Next.js site (fully static, deployed on Vercel) built from the same content system, including a middleware fix for a Next.js bug that returned 500s to crawler user agents and blocked indexing
- Custom MCP servers for WordPress and Gmail that let AI agents publish and manage content end to end
