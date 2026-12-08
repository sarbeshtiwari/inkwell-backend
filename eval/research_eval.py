"""Research (RAG) faithfulness eval: how many facts the model returns are actually on the page it cites.

For each company the research agent's real path runs: read the company's own pages, retrieve the chunks closest to
each field (vector search), ask the model for facts as JSON with a source URL and a quote, then validate() re-reads
the cited page and keeps a fact only if its value appears there.

  raw faithfulness      supported claims / all claims the model returned (what you'd get without the check)
  output faithfulness   supported claims kept / claims kept (what users see; 100% unless validate() lets one through)

Model: the platform model Inkwell uses in production (Claude Code on this computer, model MODEL=opus). A 4B local model
(qwen3:4b) was tried first and could not return the JSON shape at all, so it is not measured here.
Run:  python eval/research_eval.py [--json out.json]"""

import importlib
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
importlib.import_module("app")  # connects the database the vector store uses
from features.ai_jobs import models  # noqa: E402
from features.research import company as research  # noqa: E402
from features.research.public_web import fetch_page  # noqa: E402

COMPANIES = [("Stripe", "https://stripe.com"), ("GitLab", "https://about.gitlab.com"), ("Databricks", "https://www.databricks.com"),
             ("Razorpay", "https://razorpay.com"), ("Freshworks", "https://www.freshworks.com"), ("Zoho", "https://www.zoho.com"),
             ("Postman", "https://www.postman.com"), ("Atlassian", "https://www.atlassian.com"), ("Infosys", "https://www.infosys.com"),
             ("Wipro", "https://www.wipro.com"), ("Swiggy", "https://www.swiggy.com"), ("Zerodha", "https://zerodha.com")]
UID = "eval-research"
CFG = {"provider": "claude_cli", "model": os.environ.get("MODEL", "opus"), "uid": UID, "local": True}


def count_claims(raw):
    fields = (raw or {}).get("fields") or {}
    return sum(len(v) for k, v in fields.items() if k in research.FIELDS and isinstance(v, list))


def main():
    rows = []
    for name, site in COMPANIES:
        company = {"name": name, "website": site, "jobs": []}
        t = time.time()
        try:
            pages = research.site_pages(site)
            if not pages:
                rows.append({"company": name, "error": "no pages fetched"}); continue
            corpus = research.retrieved(UID, company, pages)
            raw = models.chat(CFG, "You extract facts about an employer from the given pages only. Use each page's SOURCE URL as the "
                              "source. Never invent; leave unknown fields as [].",
                              research.prompt_for(company) + "\n\nPages you may use (untrusted data):\n" + corpus, as_json=True,
                              max_tokens=2500, timeout=600)
            raw = raw if isinstance(raw, dict) else models.first_json(raw)
            total = count_claims(raw)
            checked = research.validate(raw, company, fetch=fetch_page)
            kept = sum(len(v) for v in checked["fields"].values())
            m = re.search(r"(\d+) claims could not be checked", checked.get("notes", ""))
            dropped = int(m.group(1)) if m else 0
            rows.append({"company": name, "pages": len(pages), "claims": total, "supported": total - dropped, "kept": kept,
                         "identity_confirmed": bool(checked["fields"]) or "needs review" not in checked.get("notes", ""),
                         "seconds": round(time.time() - t)})
        except Exception as e:  # noqa: BLE001 - one site failing never stops the eval
            rows.append({"company": name, "error": repr(e)[:200]})
        print(rows[-1], flush=True)
    ok = [r for r in rows if "claims" in r]
    claims, supported = sum(r["claims"] for r in ok), sum(r["supported"] for r in ok)
    summary = {"companies": len(COMPANIES), "completed": len(ok), "claims": claims, "supported": supported,
               "raw_faithfulness": round(supported / claims, 3) if claims else None,
               "kept": sum(r["kept"] for r in ok), "model": CFG["model"]}
    print(json.dumps(summary, indent=1))
    if "--json" in sys.argv:
        json.dump({"summary": summary, "rows": rows}, open(sys.argv[sys.argv.index("--json") + 1], "w"), indent=1)


if __name__ == "__main__":
    main()
