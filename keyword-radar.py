#!/usr/bin/env python3
"""Keyword radar: AnswerThePublic-style autocomplete fan-out.

Google only autocompletes queries people actually type, ranked by popularity,
so every suggestion is a real demand signal. This fans a seed keyword out
against a-z suffixes, question words and prepositions, on both Google web
search and YouTube, and prints the deduped universe of real queries.

Usage:
  python3 keyword-radar.py "seed keyword" ["another seed" ...]

No keys, no cost. Rate-limited to stay polite. Volumes are NOT included
(autocomplete has none); cross-check promising intents with a keyword tool
for volume and competition before building pages.
"""

import json
import sys
import time
import urllib.parse
import urllib.request

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"

# Expansion sets: the same trick AnswerThePublic uses.
LETTERS = [chr(c) for c in range(ord("a"), ord("z") + 1)]
QUESTIONS = ["how", "what", "why", "when", "which", "who", "can", "is", "are", "best", "top"]
PREPOSITIONS = ["for", "with", "to", "about", "like", "vs"]


def suggest(query, source):
    """One autocomplete request. source: 'google' or 'youtube'."""
    params = {"client": "firefox", "q": query}
    if source == "youtube":
        params["ds"] = "yt"
    url = "https://suggestqueries.google.com/complete/search?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            data = json.loads(r.read().decode("utf-8", "replace"))
            return data[1] if len(data) > 1 else []
    except Exception:
        return []


def fan_out(seed, source):
    """Seed x (bare, a-z, questions-prefix, prepositions-suffix)."""
    queries = [seed]
    queries += [f"{seed} {l}" for l in LETTERS]
    queries += [f"{q} {seed}" for q in QUESTIONS]
    queries += [f"{seed} {p}" for p in PREPOSITIONS]

    found = {}  # suggestion -> best (earliest) rank seen
    for q in queries:
        for rank, s in enumerate(suggest(q, source)):
            s = s.strip().lower()
            if s and s != seed and (s not in found or rank < found[s]):
                found[s] = rank
        time.sleep(0.15)
    return found


def main():
    seeds = sys.argv[1:]
    if not seeds:
        print("Usage: python3 keyword-radar.py \"seed keyword\" [more seeds ...]")
        sys.exit(1)
    for seed in seeds:
        for source in ("google", "youtube"):
            found = fan_out(seed, source)
            # rank-0 suggestions are the strongest demand signals
            ordered = sorted(found.items(), key=lambda kv: (kv[1], kv[0]))
            print(f"\n=== {seed} | {source} | {len(ordered)} unique real queries ===")
            for s, rank in ordered:
                marker = "*" if rank == 0 else " "
            # print top-ranked first, mark rank-0
                print(f" {marker} {s}")


if __name__ == "__main__":
    main()
