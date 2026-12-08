"""Freeze the job pool for the ranking eval: real postings from public Greenhouse/Lever/Ashby boards,
30 jobs picked by role family so every persona has relevant and irrelevant jobs to rank.
Run once; the eval reads eval/fixtures/jobs.jsonl, so results don't change when the boards do."""

import json
import os
import random
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from features.ai_jobs.sources import safe_board_jobs  # noqa: E402

BOARDS = [("greenhouse", b) for b in ("stripe", "gitlab", "databricks", "coinbase", "airbnb", "samsara", "okta", "anthropic")] + \
         [("ashby", b) for b in ("openai", "notion", "elevenlabs")] + [("lever", b) for b in ("palantir",)]

FAMILIES = {  # first match wins; the pool takes 5 of each
    "ai_ml": r"\b(machine learning|ml engineer|ai engineer|applied ai|llm|research engineer|applied scientist|genai|generative)\b",
    "data": r"\b(data engineer|analytics engineer|data scientist|data analyst)\b",
    "frontend": r"\b(front[- ]?end|ui engineer|web engineer|ios|android|mobile)\b",
    "devops": r"\b(site reliability|sre|devops|infrastructure engineer|platform engineer|cloud engineer)\b",
    "backend": r"\b(back[- ]?end|software engineer|full[- ]?stack|api)\b",
    "non_eng": r"\b(account executive|sales|recruiter|marketing|counsel|finance|designer)\b",
}

if __name__ == "__main__":
    random.seed(7)
    jobs = [j for ats, b in BOARDS for j in safe_board_jobs(ats, b) if len(j.get("text", "")) > 800]
    picked = []
    for fam, pat in FAMILIES.items():
        pool = [j for j in jobs if re.search(pat, j["title"], re.I) and j not in picked
                and not any(re.search(p, j["title"], re.I) for f, p in FAMILIES.items() if list(FAMILIES).index(f) < list(FAMILIES).index(fam))]
        picked += [dict(j, family=fam) for j in random.sample(pool, min(5, len(pool)))]
    with open(os.path.join(os.path.dirname(__file__), "fixtures", "jobs.jsonl"), "w") as f:
        for j in picked:
            f.write(json.dumps({k: j.get(k, "") for k in ("id", "title", "company", "location", "url", "posted", "family", "text")}) + "\n")
    print(len(jobs), "fetched,", len(picked), "picked:", {f: sum(j["family"] == f for j in picked) for f in FAMILIES})
