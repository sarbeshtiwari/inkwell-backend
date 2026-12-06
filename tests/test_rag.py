"""Retrieval: embeddings, the vector store (exact-scan path), and where retrieval feeds the pipeline (company research,
job ranking, the resume the writer's prompts see). A fake encoder stands in for the model: each text becomes a count of
the "concepts" it mentions, so closeness in meaning is predictable."""
import pytest

from core.workspace import DELETED
from features.ai_jobs import evaluate, ranking
from features.research import company as research
from infra import embeddings, vectors

CONCEPTS = [
    ("ceo", "chief executive", "founder"), ("careers", "hiring", "open positions"), ("ai", "llm", "foundation model", "language model"),
    ("python", "flask"), ("nurse", "patient", "icu"), ("pricing", "plans"), ("office", "headquarters"),
]


def fake(texts):
    out = []
    for t in texts:
        t = t.lower()
        out.append([float(sum(t.count(w) for w in words)) for words in CONCEPTS] + [0.01])
    return out


@pytest.fixture
def enc():
    embeddings.use(fake, "fake-concepts")
    yield
    embeddings.use(None)


def test_embeddings_off_is_a_clear_signal():
    with pytest.raises(embeddings.Unavailable):
        embeddings.embed(["anything"])


def test_vectors_are_unit_length(enc):
    v = embeddings.embed(["Our CEO and founder", "Python and Flask"])
    assert all(abs(sum(x * x for x in row) - 1) < 1e-5 for row in v)
    assert embeddings.similarity(v[0], v[0]) == pytest.approx(1)


def test_chunks_cover_the_text_and_overlap():
    text = " ".join(f"Sentence number {i} about the company." for i in range(200))
    parts = vectors.chunk(text, size=300, overlap=60)
    assert all(len(p) <= 300 for p in parts) and len(parts) > 10
    assert parts[0].startswith("Sentence number 0") and "199" in parts[-1]
    assert parts[1][:20] in parts[0]  # consecutive chunks overlap


def test_search_ranks_by_meaning_and_never_crosses_users(enc):
    a, b = "user-a-" + "x" * 8, "user-b-" + "x" * 8
    vectors.replace(a, "company_page", "acme.example", [("Our pricing plans for teams", {"url": "/pricing"}),
                                                         ("Jane Doe is our chief executive and founder", {"url": "/about"}),
                                                         ("We are hiring: open positions in careers", {"url": "/careers"})])
    vectors.replace(b, "company_page", "acme.example", [("Bob is the CEO of another account", {"url": "/x"})])
    hits = vectors.search(a, "company_page", "who is the CEO", k=2)
    assert hits[0]["meta"]["url"] == "/about" and hits[0]["score"] > hits[1]["score"]
    assert all("Bob" not in h["text"] for h in hits)
    assert vectors.search(a, "company_page", "CEO", ref="other.example") == []
    vectors.replace(a, "company_page", "acme.example", [("Only this now", {})])  # replace drops the old chunks
    assert [h["text"] for h in vectors.search(a, "company_page", "CEO", k=5)] == ["Only this now"]


def test_chunk_text_is_encrypted_at_rest(enc):
    uid = "user-enc-xxxxxxxx"
    vectors.replace(uid, "company_page", "acme.example", [("Jane Doe is our chief executive", {})])
    row = vectors.M.chunks.find_one({"uid": uid})
    assert "Jane" not in str(row["text"]) and row["model"] == "fake-concepts" and len(row["vector"]) == len(CONCEPTS) + 1


def test_deleted_account_gets_no_new_chunks(enc):
    uid = "user-gone-xxxxxxx"
    DELETED[uid] = 1
    try:
        assert vectors.replace(uid, "company_page", "acme.example", [("text", {})]) == 0
        assert vectors.M.chunks.count_documents({"uid": uid}) == 0
    finally:
        DELETED.pop(uid)


# --- company research: retrieval picks the evidence the model reads ------------------------------------------------

FILLER = " ".join(f"Customers love feature {i} of our product suite." for i in range(400))  # ~20,000 characters
PAGES = [{"url": "https://acme.example/", "text": "Acme Labs builds tools. " + FILLER, "links": []},
         {"url": "https://acme.example/about", "text": "About Acme Labs. " + FILLER + " Jane Doe is our chief executive and founder.",
          "links": []}]


def test_research_corpus_reaches_facts_deep_in_a_page(enc):
    assert "Jane Doe" not in PAGES[1]["text"][:5000]  # the old corpus (first 5,000 characters) never showed it
    corpus = research.retrieved("user-res-xxxxxxxx", {"name": "Acme Labs"}, PAGES)
    assert "Jane Doe is our chief executive" in corpus
    assert "SOURCE https://acme.example/about" in corpus and len(corpus) < len(FILLER)


def test_research_falls_back_to_page_starts_without_embeddings(user, monkeypatch):
    seen = {}
    monkeypatch.setattr(research, "site_pages", lambda w: PAGES)
    from features.ai_jobs import models
    monkeypatch.setattr(models, "config", lambda ws: {"provider": "fake"})
    monkeypatch.setattr(models, "chat", lambda cfg, system, human, **k: seen.setdefault("human", human) and {})
    research.research_text(user["ws"], {"name": "Acme Labs", "website": "https://acme.example"})
    assert "Customers love feature 0" in seen["human"] and "Jane Doe" not in seen["human"]


# --- ranking: the same work described in other words ---------------------------------------------------------------

def job(title, text):
    return {"id": title, "title": title, "company": "Co", "text": text, "location": "", "url": "", "posted": ""}


def test_ranking_credits_the_same_work_in_other_words(enc):
    profile = {"resume": "Built LLM agents in Python", "role": "AI Engineer", "skills": [], "years": 3, "location": ""}
    jobs = [job("Engineer", "Develop applications on top of a foundation model"), job("Engineer", "Night shifts in the ICU caring for each patient")]
    with_meaning = {j["id"] + j["summary"][:9]: j["score"] for j in ranking.rank(profile, jobs)}
    embeddings.use(None)  # the suite runs with EMBEDDINGS=off: TF-IDF only, as before
    words_only = {j["id"] + j["summary"][:9]: j["score"] for j in ranking.rank(profile, jobs)}
    ai, icu = "EngineerDevelop a", "EngineerNight shi"
    assert with_meaning[ai] > words_only[ai] and with_meaning[icu] == words_only[icu]


# --- writer: the resume lines that matter for this posting ---------------------------------------------------------

def test_evidence_keeps_the_head_and_the_relevant_lines(enc):
    head = ["Jane Doe", "AI Engineer", "jane@example.com", "Summary", "Engineer with 3 years", "Experience"]
    body = [f"Organised office party number {i}" for i in range(40)] + ["Built an LLM agent platform in Python and Flask"]
    resume = "\n".join(head + body)
    out = evaluate.evidence(resume, "We need an LLM engineer who knows Python", 400)
    assert out.startswith("Jane Doe\nAI Engineer") and "Built an LLM agent platform" in out and len(out) <= 400
    assert evaluate.evidence("short resume", "anything", 400) == "short resume"


def test_evidence_without_embeddings_is_the_plain_cut():
    resume = "line\n" * 200
    assert evaluate.evidence(resume, "jd", 50) == resume[:50]


# --- the agent tool ------------------------------------------------------------------------------------------------

def test_knowledge_search_tool_is_scoped_to_the_caller(enc, user):
    from features.ai_jobs import agent_tools  # noqa: F401 - registers the tool
    from infra import tools
    from infra.tools import ToolContext
    other, _ = __import__("conftest").make_user()
    vectors.replace(user["uid"], "company_page", "acme.example", [("Jane Doe is our chief executive", {"url": "https://acme.example/about"})])
    vectors.replace(other, "company_page", "acme.example", [("Secret CEO of the other account", {"url": "https://x"})])
    ctx = ToolContext(uid=user["uid"], grants=frozenset({"knowledge.search"}), mode="shadow", agent_id="test")  # read tools run even in shadow mode
    hits = tools.call(ctx, "knowledge.search", {"query": "who is the CEO", "k": 5})["hits"]
    assert [h["url"] for h in hits] == ["https://acme.example/about"]
    with pytest.raises(Exception):
        tools.call(ctx, "knowledge.search", {"query": "x", "uid": other})  # the user can't be chosen by arguments
