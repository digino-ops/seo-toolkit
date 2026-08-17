#!/usr/bin/env python3
"""WordPress internal linking engine.

Fetches every published post over the WordPress REST API, extracts topic
entities from each post body, scores post-to-post relatedness by topic
overlap, then inserts 3-5 contextual internal links per post at natural
anchor phrases (never inside headings, never duplicating an existing link).
Prefers linking to newer posts, which need inbound links most. A local JSON
log prevents re-processing the same post within 30 days, so the script can
run on a schedule against a growing site.

Run: python3 wp-interlink.py
Env (all required):
  WP_USER          WordPress username
  WP_APP_PASSWORD  WordPress application password
  WP_BASE          e.g. https://example.com/wp-json/wp/v2

The topic patterns and anchor hints below are tuned for an AI-tools/online
income niche; swap them for your own site's entity set.
"""

import json
import os
import re
import sys
from datetime import datetime, timezone, timedelta
from html.parser import HTMLParser

import urllib.request
import urllib.parse
import base64

# ── Config ──────────────────────────────────────────────────────────────────
WP_USER = os.environ.get("WP_USER")
WP_APP_PASSWORD = os.environ.get("WP_APP_PASSWORD")
WP_BASE = os.environ.get("WP_BASE")
if not (WP_USER and WP_APP_PASSWORD and WP_BASE):
    sys.exit("Set WP_USER, WP_APP_PASSWORD and WP_BASE environment variables.")

LOG_PATH = os.environ.get("INTERLINK_LOG", "interlinking-log.json")
MAX_POSTS_PER_RUN = 15
SKIP_RECENT_DAYS = 30
MIN_AGE_DAYS = 7
LINKS_PER_POST = (3, 5)  # min, max

# ── HTTP helpers ────────────────────────────────────────────────────────────
_auth = base64.b64encode(f"{WP_USER}:{WP_APP_PASSWORD}".encode()).decode()
_headers = {"Authorization": f"Basic {_auth}", "Content-Type": "application/json"}


def _request(method, url, body=None):
    data = json.dumps(body).encode() if body else None
    req = urllib.request.Request(url, data=data, headers=_headers, method=method)
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode())


def wp_get(path):
    return _request("GET", f"{WP_BASE}{path}")


def wp_post(path, body):
    return _request("POST", f"{WP_BASE}{path}", body)


# ── HTML utilities ──────────────────────────────────────────────────────────
class _TagStripper(HTMLParser):
    def __init__(self):
        super().__init__()
        self.text = []

    def handle_data(self, data):
        self.text.append(data)

    def get_text(self):
        return " ".join(self.text)


def strip_html(html):
    p = _TagStripper()
    p.feed(html)
    return p.get_text()


def already_linked(content, url):
    """True if the URL already appears anywhere in the content."""
    return url in content


# ── Post fetching ───────────────────────────────────────────────────────────
def fetch_all_posts():
    posts = []
    page = 1
    while True:
        batch = wp_get(
            f"/posts?status=publish&per_page=100&page={page}"
            "&_fields=id,title,link,content,date_gmt"
        )
        if not batch:
            break
        posts.extend(batch)
        if len(batch) < 100:
            break
        page += 1
    return posts


# ── Topic / entity extraction ───────────────────────────────────────────────
# Entities to key on for relatedness matching. Tune per site.
_TOOL_PATTERNS = re.compile(
    r"\b(ChatGPT|GPT-4o?|Claude|Gemini|Midjourney|DALL-E|Stable Diffusion|"
    r"Sora|Runway|ElevenLabs|Synthesia|HeyGen|Descript|CapCut|"
    r"n8n|Make\.com|Zapier|Airtable|Notion|Webflow|Framer|"
    r"Gumroad|LemonSqueezy|Stripe|Shopify|Etsy|Fiverr|Upwork|"
    r"YouTube|TikTok|Instagram|Pinterest|LinkedIn|Twitter|X\.com|"
    r"Perplexity|Cursor|Replit|Bolt|Lovable|v0|Vercel|Supabase|"
    r"WordPress|Ghost|Substack|Beehiiv|ConvertKit|Mailchimp|"
    r"affiliate|dropship|print.on.demand|faceless|automation|"
    r"passive income|side hustle|freelance|agency|SaaS|newsletter|"
    r"prompt engineer|AI agent|chatbot|voiceover|video automation|"
    r"SEO|content farm|niche site|digital product|template)\b",
    re.IGNORECASE,
)


def extract_topics(html_content):
    text = strip_html(html_content)
    return set(m.lower() for m in _TOOL_PATTERNS.findall(text))


# ── Relatedness scoring ─────────────────────────────────────────────────────
def relatedness(topics_a, topics_b):
    if not topics_a or not topics_b:
        return 0
    shared = topics_a & topics_b
    return len(shared) / max(len(topics_a), len(topics_b))


# ── Link insertion ──────────────────────────────────────────────────────────
_HEADING = re.compile(r"<h[23][^>]*>.*?</h[23]>", re.IGNORECASE | re.DOTALL)

# Phrases that look like natural anchor candidates for a given topic keyword
_ANCHOR_HINTS = {
    "chatgpt": ["chatgpt", "gpt", "openai's chatbot", "ai chatbot"],
    "claude": ["claude", "anthropic"],
    "n8n": ["n8n", "workflow automation", "automation workflow"],
    "make.com": ["make.com", "make", "integromat"],
    "zapier": ["zapier", "zap", "automation tool"],
    "youtube": ["youtube", "youtube channel", "video content"],
    "tiktok": ["tiktok", "short-form video", "tiktok videos"],
    "midjourney": ["midjourney", "ai image", "ai art", "image generation"],
    "elevenlabs": ["elevenlabs", "ai voice", "text-to-speech", "voiceover"],
    "affiliate": ["affiliate", "affiliate marketing", "commission"],
    "faceless": ["faceless", "faceless youtube", "faceless channel"],
    "automation": ["automate", "automation", "automated"],
    "passive income": ["passive income", "passive revenue", "earn passively"],
    "side hustle": ["side hustle", "side project", "extra income"],
    "newsletter": ["newsletter", "email list", "subscribers"],
    "saas": ["saas", "software as a service", "subscription tool"],
    "seo": ["seo", "search engine", "rank on google", "google traffic"],
    "digital product": ["digital product", "digital download", "ebook", "template"],
    "ai agent": ["ai agent", "autonomous agent", "agentic"],
    "print on demand": ["print.on.demand", "print on demand", "pod store"],
}


def _find_anchor_span(content, hint_phrases):
    """Return (start, end) char indices of the first match in a non-heading sentence."""
    # Strip heading regions so we never match inside headings
    heading_ranges = {(m.start(), m.end()) for m in _HEADING.finditer(content)}

    for phrase in hint_phrases:
        pattern = re.compile(re.escape(phrase), re.IGNORECASE)
        for m in pattern.finditer(content):
            in_heading = any(s <= m.start() < e for s, e in heading_ranges)
            if not in_heading:
                return m.start(), m.end()
    return None, None


def insert_link(content, topic, url, anchor_text=None):
    """
    Wrap the first natural mention of `topic` in `content` with a link to `url`.
    Returns updated content, or original content if no safe anchor found.
    """
    hints = _ANCHOR_HINTS.get(topic, [topic])
    start, end = _find_anchor_span(content, hints)
    if start is None:
        return content, False
    original_phrase = content[start:end]
    text = anchor_text or original_phrase
    linked = f'<a href="{url}">{text}</a>'
    return content[:start] + linked + content[end:], True


# ── Log helpers ─────────────────────────────────────────────────────────────
def load_log():
    try:
        with open(LOG_PATH) as f:
            return {e["post_id"]: e for e in json.load(f)}
    except FileNotFoundError:
        return {}


def save_log(log_map):
    with open(LOG_PATH, "w") as f:
        json.dump(list(log_map.values()), f, indent=2)


def recently_linked(log_map, post_id):
    entry = log_map.get(post_id)
    if not entry:
        return False
    last = datetime.fromisoformat(entry["last_linked"])
    return (datetime.now() - last).days < SKIP_RECENT_DAYS


# ── Main ────────────────────────────────────────────────────────────────────
def main():
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    print("Fetching all published posts…")
    raw_posts = fetch_all_posts()
    total_posts = len(raw_posts)
    print(f"  Found {total_posts} published posts")

    # Build enriched post map
    posts = {}
    for p in raw_posts:
        pid = p["id"]
        html = p["content"]["rendered"]
        posts[pid] = {
            "id": pid,
            "title": p["title"]["rendered"],
            "link": p["link"],
            "content": html,
            "date_gmt": p["date_gmt"],
            "topics": extract_topics(html),
        }

    log_map = load_log()
    now_utc = datetime.now(timezone.utc)
    cutoff_new = now_utc - timedelta(days=MIN_AGE_DAYS)

    # Sort posts oldest→newest so we process older ones first
    ordered = sorted(posts.values(), key=lambda p: p["date_gmt"])

    candidates = []
    for p in ordered:
        pid = p["id"]
        pub = datetime.fromisoformat(p["date_gmt"].replace("Z", "+00:00"))
        if pub > cutoff_new:
            continue  # too new
        if recently_linked(log_map, pid):
            continue  # skip — done recently
        candidates.append(p)

    skipped = total_posts - len(candidates)
    to_process = candidates[:MAX_POSTS_PER_RUN]
    print(f"  Skipped {skipped} (too new or already processed recently)")
    print(f"  Processing {len(to_process)} posts this run\n")

    total_links_added = 0
    failed = []

    for post in to_process:
        pid = post["id"]
        title = post["title"]
        pub_date = post["date_gmt"][:10]
        print(f"[{pid}] {title[:60]}  ({pub_date})")

        # Find related posts — prefer NEWER ones (need inbound links most)
        scored = []
        for other in posts.values():
            if other["id"] == pid:
                continue
            score = relatedness(post["topics"], other["topics"])
            if score > 0:
                scored.append((score, other))
        scored.sort(key=lambda x: (x[0], x[1]["date_gmt"]), reverse=True)

        # Pick up to LINKS_PER_POST[1] candidates not already linked
        targets = []
        for _score, candidate in scored:
            if already_linked(post["content"], candidate["link"]):
                continue
            targets.append(candidate)
            if len(targets) >= LINKS_PER_POST[1]:
                break

        if len(targets) < LINKS_PER_POST[0]:
            print(f"  → only {len(targets)} related posts found, skipping")
            continue

        updated_content = post["content"]
        links_added = 0
        used_urls = set()

        for target in targets:
            if target["link"] in used_urls:
                continue
            # Find the shared topic with the highest specificity
            shared = post["topics"] & target["topics"]
            for topic in sorted(shared):  # deterministic order
                new_content, inserted = insert_link(
                    updated_content, topic, target["link"]
                )
                if inserted:
                    updated_content = new_content
                    used_urls.add(target["link"])
                    links_added += 1
                    print(f"  + linked → [{target['id']}] {target['title'][:50]}  (topic: {topic})")
                    break

        if links_added == 0:
            print("  → no natural anchor points found, skipping")
            continue

        # Push update to WordPress
        try:
            wp_post(f"/posts/{pid}", {"content": updated_content})
            total_links_added += links_added
            log_map[pid] = {
                "post_id": pid,
                "last_linked": today,
                "links_added": links_added,
            }
            print(f"  ✓ {links_added} link(s) added and saved")
        except Exception as exc:
            print(f"  ✗ API update failed: {exc}")
            failed.append(pid)

    # Save log
    save_log(log_map)
    print(f"\nLog saved to {LOG_PATH}")

    # ── Report ──────────────────────────────────────────────────────────────
    print("\n" + "=" * 60)
    print("INTERLINK REPORT")
    print("=" * 60)
    print(f"Total published posts found : {total_posts}")
    print(f"Posts processed this run    : {len(to_process)}")
    print(f"Posts skipped               : {skipped}")
    print(f"Total internal links added  : {total_links_added}")
    if failed:
        print(f"Failed post IDs             : {failed}")
    else:
        print("Failed posts                : none")


if __name__ == "__main__":
    main()
