"""Ranking eval: how well each matcher orders a fixed pool of real postings for five resume personas.

Data (eval/fixtures): jobs.jsonl is 30 postings frozen from public Greenhouse/Lever/Ashby boards (build_pool.py);
personas.json is five synthetic resumes; labels.csv grades every job for every persona: 2 = a good fit,
1 = related or a stretch, 0 = not a fit. Labels were written from the title, level and description before
any ranker was run.

Rankers compared:
  tfidf     TF-IDF cosine of resume vs posting (shared words only)
  embedding model2vec cosine of resume vs posting (meaning)
  hybrid    the production rank() score: role fit + skills + experience + max(TF-IDF, embedding)

Metrics, averaged over personas: precision@5 (share of the top 5 graded >= 1), strict P@5 (graded 2),
nDCG@10 with gains 2^grade - 1. Run:  python eval/ranking_eval.py [--json out.json]"""

import csv
import json
import math
import os
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from features.ai_jobs import ranking  # noqa: E402
from features.ai_jobs.common import J  # noqa: E402
from infra import embeddings  # noqa: E402

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")


def load():
    jobs = [json.loads(line) for line in open(os.path.join(HERE, "jobs.jsonl"))]
    personas = json.load(open(os.path.join(HERE, "personas.json")))
    rows = list(csv.DictReader(open(os.path.join(HERE, "labels.csv"))))
    labels = {p["id"]: {int(r["job"]): int(r[p["id"]]) for r in rows} for p in personas}
    return jobs, personas, labels


def tfidf_scores(resume, jobs):
    docs = [ranking.tokens(f"{j['title']} {j['text']}") for j in jobs]
    r = ranking.tokens(resume)
    df = Counter(w for d in docs + [r] for w in set(d))
    n = len(docs) + 1
    idf = {w: math.log((n + 1) / (c + 1)) + 1 for w, c in df.items()}
    return [ranking.cosine(r, d, idf) for d in docs]


def embedding_scores(resume, jobs):
    v = embeddings.embed([resume[:4000]] + [f"{j['title']}\n{j['text'][:3000]}" for j in jobs])
    return [embeddings.similarity(v[0], x) for x in v[1:]]


def hybrid_scores(persona, jobs):
    profile = {"resume": persona["resume"], "role": persona["role"], "years": persona["years"], "location": persona["location"],
               "company": "", "skills": J().skill_hits(persona["resume"], J().SKILLS)}
    ranked = ranking.rank(profile, [dict(j, posted="") for j in jobs])
    by_id = {r["id"]: r["score"] for r in ranked}
    return [by_id[j["id"]] for j in jobs]


def order(scores):
    return sorted(range(len(scores)), key=lambda i: (-scores[i], i))


def p_at(order_, grades, k, need=1):
    return sum(grades[i] >= need for i in order_[:k]) / k


def ndcg_at(order_, grades, k):
    dcg = sum((2 ** grades[i] - 1) / math.log2(r + 2) for r, i in enumerate(order_[:k]))
    ideal = sorted(grades.values(), reverse=True)[:k]
    idcg = sum((2 ** g - 1) / math.log2(r + 2) for r, g in enumerate(ideal))
    return dcg / idcg if idcg else 0.0


def main():
    jobs, personas, labels = load()
    rankers = {"tfidf": lambda p: tfidf_scores(p["resume"], jobs),
               "embedding": lambda p: embedding_scores(p["resume"], jobs),
               "hybrid": lambda p: hybrid_scores(p, jobs)}
    results, per_persona = {}, {}
    for name, fn in rankers.items():
        rows = []
        for p in personas:
            o, g = order(fn(p)), labels[p["id"]]
            rows.append({"persona": p["id"], "p@5": p_at(o, g, 5), "strict_p@5": p_at(o, g, 5, need=2), "ndcg@10": ndcg_at(o, g, 10),
                         "top5": [jobs[i]["title"][:50] for i in o[:5]]})
        per_persona[name] = rows
        results[name] = {m: round(sum(r[m] for r in rows) / len(rows), 3) for m in ("p@5", "strict_p@5", "ndcg@10")}
    print(f"{'ranker':<10} {'P@5':>6} {'strict P@5':>11} {'nDCG@10':>8}")
    for name, r in results.items():
        print(f"{name:<10} {r['p@5']:>6.2f} {r['strict_p@5']:>11.2f} {r['ndcg@10']:>8.2f}")
    print(f"\n{len(jobs)} jobs x {len(personas)} personas, embedding model {embeddings.model_id()}")
    if "--json" in sys.argv:
        json.dump({"summary": results, "per_persona": per_persona, "model": embeddings.model_id()},
                  open(sys.argv[sys.argv.index("--json") + 1], "w"), indent=1)


if __name__ == "__main__":
    main()
