// Google Search Console MCP server.
//
// Exposes GSC as tools to any MCP client (Claude Code, Claude Desktop, etc.):
// search performance queries, sitemap listing, URL inspection, and indexing
// submission via the Indexing API. Lets an AI agent run the daily SEO ops
// loop (check rankings, verify indexing, push new URLs) without a browser.
//
// Env (both required):
//   GOOGLE_SERVICE_ACCOUNT  path to a service account JSON with Search
//                           Console + Indexing API access to the property
//   GSC_SITE_URL            the property URL, e.g. https://example.com/

import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { StdioServerTransport } from "@modelcontextprotocol/sdk/server/stdio.js";
import { z } from "zod";
import { google } from "googleapis";
import { readFileSync } from "fs";

const SA_PATH = process.env.GOOGLE_SERVICE_ACCOUNT;
const SITE_URL = process.env.GSC_SITE_URL;
if (!SA_PATH || !SITE_URL) {
  console.error("Set GOOGLE_SERVICE_ACCOUNT and GSC_SITE_URL environment variables.");
  process.exit(1);
}

function getAuth() {
  const key = JSON.parse(readFileSync(SA_PATH, "utf8"));
  return new google.auth.GoogleAuth({
    credentials: key,
    scopes: ["https://www.googleapis.com/auth/webmasters.readonly",
             "https://www.googleapis.com/auth/webmasters"]
  });
}

const server = new McpServer({ name: "searchconsole", version: "1.0.0" });

server.tool("get_search_performance", "Get Google Search Console performance data (clicks, impressions, CTR, position)", {
  days: z.number().optional().describe("Number of days back to fetch (default 28)"),
  dimension: z.enum(["query", "page", "country", "device"]).optional().describe("Group by dimension (default: query)"),
  limit: z.number().optional().describe("Max rows to return (default 20)")
}, async ({ days = 28, dimension = "query", limit = 20 }) => {
  const auth = getAuth();
  const sc = google.searchconsole({ version: "v1", auth });

  const endDate = new Date();
  const startDate = new Date();
  startDate.setDate(endDate.getDate() - days);
  const fmt = d => d.toISOString().split("T")[0];

  const res = await sc.searchanalytics.query({
    siteUrl: SITE_URL,
    requestBody: {
      startDate: fmt(startDate),
      endDate: fmt(endDate),
      dimensions: [dimension],
      rowLimit: limit
    }
  });

  const rows = res.data.rows || [];
  if (!rows.length) return { content: [{ type: "text", text: "No data found." }] };

  const lines = rows.map(r => {
    const key = r.keys[0];
    const clicks = r.clicks;
    const impr = r.impressions;
    const ctr = (r.ctr * 100).toFixed(1) + "%";
    const pos = r.position.toFixed(1);
    return `${key} | ${clicks} clicks | ${impr} impr | CTR ${ctr} | Pos ${pos}`;
  });

  return { content: [{ type: "text", text: lines.join("\n") }] };
});

server.tool("list_sitemaps", "List all sitemaps submitted to Google Search Console", {}, async () => {
  const auth = getAuth();
  const sc = google.searchconsole({ version: "v1", auth });

  const res = await sc.sitemaps.list({ siteUrl: SITE_URL });
  const maps = res.data.sitemap || [];
  if (!maps.length) return { content: [{ type: "text", text: "No sitemaps found." }] };

  const lines = maps.map(s =>
    `${s.path} | ${s.type} | submitted: ${s.lastSubmitted?.slice(0, 10)} | indexed: ${s.contents?.[0]?.indexed ?? "?"}`
  );
  return { content: [{ type: "text", text: lines.join("\n") }] };
});

server.tool("inspect_url", "Check indexing status of a URL in Google Search Console", {
  url: z.string().describe("Full URL to inspect e.g. https://example.com/some-post/")
}, async ({ url }) => {
  const auth = getAuth();
  const sc = google.searchconsole({ version: "v1", auth });

  const res = await sc.urlInspection.index.inspect({
    requestBody: {
      inspectionUrl: url,
      siteUrl: SITE_URL
    }
  });

  const r = res.data.inspectionResult;
  const idx = r.indexStatusResult;
  const lines = [
    `URL: ${url}`,
    `Verdict: ${idx.verdict}`,
    `Coverage: ${idx.coverageState}`,
    `Crawled: ${idx.lastCrawlTime?.slice(0, 10) || "never"}`,
    `Indexing allowed: ${idx.robotsTxtState} | ${idx.indexingState}`,
    `Canonical: ${idx.googleCanonical || "none"}`
  ];
  return { content: [{ type: "text", text: lines.join("\n") }] };
});

server.tool("submit_url_for_indexing", "Request Google to crawl and index a URL", {
  url: z.string().describe("Full URL to submit e.g. https://example.com/some-post/")
}, async ({ url }) => {
  const indexing = google.indexing({ version: "v3", auth: new google.auth.GoogleAuth({
    credentials: JSON.parse(readFileSync(SA_PATH, "utf8")),
    scopes: ["https://www.googleapis.com/auth/indexing"]
  })});

  await indexing.urlNotifications.publish({
    requestBody: { url, type: "URL_UPDATED" }
  });

  return { content: [{ type: "text", text: `Submitted ${url} for indexing.` }] };
});

const transport = new StdioServerTransport();
await server.connect(transport);
