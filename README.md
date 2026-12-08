# Inkwell API (backend)

Built and maintained by **[Sarbesh Kumar Tiwari](https://sarbeshtiwari.vercel.app)** · [GitHub](https://github.com/sarbeshtiwari)

**Live app:** [reachout-web.netlify.app](https://reachout-web.netlify.app) · **Frontend repo:** [inkwell-frontend](https://github.com/sarbeshtiwari/inkwell-frontend)

[![CI](https://github.com/sarbeshtiwari/inkwell-backend/actions/workflows/ci.yml/badge.svg)](https://github.com/sarbeshtiwari/inkwell-backend/actions/workflows/ci.yml)

## Results

Measured on 2026-12-08 with the scripts in [`eval/`](eval/); the data, labels and raw outputs are committed next to them.

**Job matching**: 30 real postings frozen from public Greenhouse, Lever and Ashby boards, ranked for 5 resume personas
(AI, data, frontend, SRE, backend). Every job is graded for every persona (2 = good fit, 1 = related, 0 = not a fit).

| Ranker | Precision@5 | Strict P@5 (good fit only) | nDCG@10 |
|---|---|---|---|
| TF-IDF cosine | 0.84 | 0.48 | 0.76 |
| Embedding cosine (model2vec, local) | 0.64 | 0.28 | 0.69 |
| **Hybrid (production `rank()`)** | 0.80 | **0.52** | **0.86** |

The hybrid ranker orders jobs best (nDCG@10 +0.10 over TF-IDF) because role, level and experience checks push
over-senior and wrong-family jobs down. Embeddings alone are the weakest signal on this pool, so they are only one
input to the score. Labels were written by hand before the rankers ran; with 150 judgements the numbers are a
sanity check, not a benchmark. Reproduce: `python eval/ranking_eval.py`.

**Company research (RAG) faithfulness**: the research agent run end to end on 12 public company sites with the
production model (Claude, opus). 10 finished; Infosys served no readable pages and Zerodha's identity page could not be
re-fetched, so both were skipped.

| Claims returned by the model | On the page it cited | Kept after the grounding check | Unsupported claims shown to users |
|---|---|---|---|
| 35 | 33 (**94.3%**) | 33 | **0** |

The grounding check re-reads every cited page and drops a fact unless its value is on it, so the 2 unsupported claims
never reached a user. Reproduce: `python eval/research_eval.py`.

**Tests**: 471 pytest tests in CI (MongoDB service, Docker build).

## Architecture

```mermaid
flowchart LR
    UI[React app / Chrome extension] --> API[Flask API]
    API --> SUP[Supervisor graph<br/>LangGraph]
    SUP --> ORC[Orchestrator]
    ORC --> SC[Job Scout] --> AN[Job Analyst] --> RS[Researcher] --> WR[Writer] --> AP[Applicant]
    SUP --> OTH[Inbox, Outreach, Communicator,<br/>Email finder, Alerts, Digest, Morning]
    SC -->|jobs.search| BOARDS[110+ job-board readers]
    AN -->|jobs.rank| RANK[Hybrid ranker<br/>TF-IDF + embeddings + fit rules]
    RS -->|chunk, embed, retrieve| VEC[(Atlas $vectorSearch<br/>chunks)]
    RS --> GROUND[Grounding check:<br/>re-read cited page]
    AP -->|interrupt: human approval| PW[Playwright form fill]
    AN & RS & WR --> GW[Model gateway<br/>budgets, retries, spans]
    GW --> LLM[Claude / OpenAI-compatible / Ollama]
    SUP -.checkpoints.-> DB[(MongoDB<br/>checkpoints, encrypted data, traces)]
```

Every agent is a LangGraph state machine with a MongoDB checkpointer, so a run survives restarts and pauses at an
`interrupt()` until the user approves any external action (send, submit). Model calls go through one gateway that
enforces token and cost budgets and records a trace span for each call.

Inkwell helps people run their outreach and job search from one place:

- **Outreach**: import contacts, write one message with `{name}`/`{company}` placeholders, and send everyone a
  personal copy by email (and optionally WhatsApp), with attachments, from their **own** accounts.
- **AI job match** (Inkwell AI): reads the user's resume, searches company career sites (Greenhouse, Lever,
  Ashby) and public job boards (no keys), ranks every opening with Inkwell's own matching engine (run by the
  Job Scout and Job Analyst agents; the Super Admin's model adds a second opinion when one is set) and, with the user's consent, auto-applies on public Greenhouse/Lever/Ashby forms with
  Playwright. No logins, no made-up answers, stops at CAPTCHAs, at most 20 applications a day.
  - **Watch mode** (on your own computer): auto-apply opens a visible Chrome window, one tab per job, and pauses with a bar at the bottom of the page (Continue / Skip) whenever you're needed: signing in or creating an account, questions only you can answer (outlined in red), a CAPTCHA. **Fill & finish** does the same for one job. A live view on the page shows each step.
  - **My answers** (supervised learning): answers to application questions, typed by you or learned from forms you filled in. Learned and drafted answers wait for your approval; only approved ones are ever filled. Company-specific answers (e.g. "Why Notion?") only go to that company; `{company}` is replaced in general ones. Rewordings of a question match, different questions don't.
  - **Cover letter**: attached when a form has a cover letter upload, or pasted where it asks for the text; never sent otherwise. Choose it in the auto-apply settings (automatic = the file with "cover" in its name, a specific file, or none).
  - **Sites that reject automated submissions** (e.g. Ashby's "flagged as possible spam"): Inkwell stops, never retries or hides itself, stops automating that job board, and offers **Apply in my browser**: the form link plus your details and answers, ready to copy (or use the extension).
  - **Evaluation, after [career-ops](https://github.com/santifer/career-ops)** (Evaluate on a job, or Evaluate top 10): a report scored out of 5 from five dimensions (resume match, fit with the roles you target, pay, culture signals, red flags), each marked supported / partial / unknown, plus how sure it is. Blocks: A role summary (kind of role, level, remote, pay), B requirement-by-requirement match quoting your real resume lines, with gaps and how to handle them, C level and strategy, D pay, E tailoring (summary for this job, what to move up, ATS keyword coverage), F interview plan (STAR outlines from your resume, likely questions), G is the posting real and open (age, still listed, specificity, reposts, pay shown, fee scams, contractor wording, six-point role clarity), H drafted answers (to My answers, for review) and a one-page cover letter you edit and can attach to that job. Below 4.0/5 it recommends against applying. The local model writes the prose parts when it runs; every block also has a plain version without it. Lines in a posting aimed at AI tools are shown to you and ignored.
  - **Liveness gate:** a posting is checked before it's evaluated or applied to; closed ones are marked Closed and never applied to.
  - **More sources:** Workable, SmartRecruiters and Recruitee company boards, and the **Remote job boards** source (Remotive, Remote OK, Himalayas, Arbeitnow, Jobicy); the same job from several sources is shown once.
  - **Statuses** per job (Evaluated, Applied, Responded, Assessment, Interview, Offer, Rejected, Discarded, Skip, Hired), **Follow-ups** (after 7 days, twice at most, replies within a day, thank-you after an interview; drafts only, you send them).
  - **Job boards** (`features/ai_jobs/boards/`, one small module per board, after career-ops' providers): 108 public, no-login readers, each tested live. 50 company job systems (Workday, SuccessFactors, Oracle Recruiting Cloud, Taleo, iCIMS, Eightfold, Cornerstone, PeopleSoft, Jobvite, BambooHR, Deel, Teamtailor, Personio, school-district systems, WordPress job sites, public Telegram job channels…) and 58 search boards (Hacker News, Built In, We Work Remotely, Remotive, the a16z talent network, JustJoin, NoFluffJobs, Bulldogjob, Prace.cz, Arbeitsagentur, Platsbanken, The Hub, Job Bank Canada, JobStreet, Kalibrr, ITviec, CareerViet, Yourator, Magneto, Manfred, Remotli, Joinup, HigherEdJobs, Amazon, Google, Apple, IBM, Atlassian…). Boards for other countries run only when your location is there, and boards that serve several countries search yours. **My companies**: paste a company's careers link (or type its name) and its board is recognised, checked live and read on every search.
  - **Indian and startup boards** (find-only; you open the job and apply on the site yourself, they are never auto-applied): **Hirist** (public search page, read in a headless browser), **Cutshort** and **Wellfound** (public listing pages), **Y Combinator** startups (the job posts YC companies publish on Hacker News), and Hacker News "Who is hiring" filtered to posts someone in India can take. Instahyre blocks automated reading, so it isn't included; Naukri jobs come from your Naukri alert emails.
- **Any company's own website** (`sitejobs.py`): when a careers page isn't on a known job system, Inkwell looks around it like a person would: the job board it embeds or links (a Greenhouse frame, a Workday link, the board its page loads in the background), its "Open roles" pages, the JobPosting data careers pages publish for Google, or its own job feed. Pages drawn by scripts are opened in a headless browser; it stops at bot checks instead of getting round them.
- **Applying on company websites** (`siteapply.py`): auto-apply now also works on a company's own site. From the job page it finds the form behind the Apply button (or in a frame), fills it, and hands back anything only you can do. Sites that want an account first (Workday, iCIMS, Taleo…) are done in Watch mode, where you sign in yourself. It remembers per site which button worked and which sites always need you. LinkedIn, Naukri, Indeed and similar boards are never auto-applied to.
- **Companies near me** (`features/nearby.py`, page `Nearby.jsx`): share your location once (or type country, city and area) and every company mapped around it shows on a map and in a list, filterable by kind of company, hiring, HR email and distance, with a chart of the kinds of company. **Check** looks up each one's careers page, open jobs (and how many are in your city) and the hiring email it publishes on its own site; then get directions, save the email as a contact, or **Track** the company in AI job match. Places come from OpenStreetMap (Photon and Nominatim, about one request a second), plus **Google Places** when you add your own Google Cloud key (merged with OpenStreetMap, one pin per company, capped at 60 Google searches a day); your position is rounded to about 100 m. Only role addresses (careers@, hr@, info@…) are kept, never a person's.
  - **More from career-ops:** tailored resume per job (see below; choose to send it for that job), interview and offer-negotiation prep, save the posting as PDF, closing dates, your earlier applications to the company, similar jobs you already evaluated, a warning when your resume changed after an evaluation, skills worth learning (Insights), closing applications silent for 60+ days, and a Monday digest notification.
- **Learning** (`features/learning/`): a **90-day interview course** in three tracks (AI & machine learning, system design, full-stack) plus a **daily DSA** lesson, with a beginner explanation, worked example, task, glossary and interview material for every day, a weekly notebook and lab, 13 weekly projects and **564 interview questions** with model answers and follow-ups. Finishing a day schedules its questions for **spaced review** (FSRS-4.5), so each comes back just before you'd forget it; grade them Again / Hard / Good / Easy. One course day per calendar day (a missed day never skips a lesson), with streaks, XP, levels and badges. Also a course map and a searchable question bank.
- **Morning briefing** (`features/learning/briefing.py`, also on the Dashboard): built once a day after 07:00 in your time zone, with a notification. Today's lesson and DSA topic, reviews due, follow-ups due and strong matches you haven't applied to; two new AI papers (arXiv), tech news (Hacker News front page) and new GitHub repositories. With the platform model it adds a short "focus for today" and one line on why each paper and repo matters, written only from those items. Papers and repos aren't repeated within 14 days.
- **Tailored resumes, by order only** (`features/ai_jobs/tailor_rules.py`, `latex.py`): the AI may reorder skills within a category and bullets within a role, and reword the summary using only words, tools and numbers already on your resume. Anything that adds, drops or changes something else is rejected and the original kept. Each tailored resume shows **What the job needs** (direct / transferable / adjacent / gap) and **Why this order**. Where a LaTeX compiler is installed (`brew install tectonic`), it is typeset with **LaTeX**: upload your own `.tex` resume in Files to keep your exact layout (with a subtitle line, a `\section{Summary}` paragraph, `{\bfseries Category:} items` skill lines and itemize bullets), or Inkwell fills a clean template from your PDF resume. A version that runs longer than the original keeps the original summary; if LaTeX isn't available or fails, the HTML PDF is used. A `.tex` that uses commands able to run programs or read other files is refused.
- **Company research** (`features/research/`): the **Research** button (on Companies near me, a job evaluation and an application) finds the website, careers page, public hiring email and phone, CEO, CTO, hiring contact, size, industry, location and LinkedIn page. With Claude Code it searches the web; otherwise it reads the company's own site (home, about, careers, contact, team). Every fact is re-checked against the page it came from (public addresses only, at most 16 pages per company) and shown with a quote cut from that page; claims the page doesn't support are dropped, and a namesake company is refused. Reading the site is retrieval-augmented: every page is split into chunks, embedded and stored in the vector store, and for each field the model reads only the chunks closest in meaning to it, so a fact deep in a long page is found, not just what's in each page's first 5,000 characters. Statuses: found, partial, nothing found, failed (three tries, five minutes apart).
- **GitHub contributions** (`features/github.py`): fork a repository (or bring your fork up to date), read and list issues with their threads, comment, open issues, and open a pull request from your fork, all with the GitHub token connected in Inkwell; commits can use your private noreply address. Nothing is posted without you asking for it.
- The course, spaced review, briefing structure, tailoring rules, LaTeX template, research checks and the YC/HN parsing are adapted from [Morrow](https://github.com/GuptaSoujanya/Morrow) (MIT licence, `features/learning/LICENSE-morrow`).
- **Inkwell Autofill (Chrome extension).** Fills job applications in the user's own browser with their details, resume,
  location, cover letter and approved answers; the user checks the form and presses Submit (it never submits, and is not a bot).
  Source in `frontend/extension/`, downloadable from AI job match → Browser extension (`/downloads/inkwell-autofill.zip`).
  It signs in with a personal extension key (create/revoke in the app), which only opens `/api/ext/*`: read application
  details, download the resume, match answers to a form's questions, and save typed answers for review.
  After changing the extension: `cd frontend/extension && zip -qr ../public/downloads/inkwell-autofill.zip . -x ".*"`.
- **Email finder**: give company websites (typed in or as a CSV/Excel list) and Inkwell reads each site's
  pages for the HR and careers addresses it publishes (hr@, careers@, jobs@…), ready to save as contacts.
- **Replies**: reads the user's mailbox read-only, matches replies to what they sent, works out what the person
  wants (interested, asks for résumé, wants a call…) and suggests an answer they can send from the app.
- **Career**: turns application emails (applied → review → assessment → interview → offer) into one timeline per
  job, and scores job-alert emails against the user's profile.
- **Website**: a one-page website builder with themes, SEO and a contact form; messages land in **Leads**.
- **Integrations**: GitHub (repos, files, PRs), LinkedIn (official sign-in and sharing), Naukri.

This repository is the **Python API** behind it. The app UI and the public landing pages are separate repositories:

| Repository | What | Hosted on |
|---|---|---|
| **reachout-backend** (this one) | Flask API, background jobs, public user websites (`/p/<name>`) | Render (Docker) |
| reachout-frontend | React app: `/app`, `/login`, `/signup` | Netlify |
| reachout-web | Landing, contact, privacy and terms pages | Netlify |

```
Browser ──► Netlify (app site) ──signed proxy──► Render (this API) ──► MongoDB Atlas
        └─► Netlify (landing)  ──signed proxy──┘        │
                                                         ├─► user's mailbox (IMAP read-only / SMTP)
                                                         └─► GitHub, LinkedIn, web push, Sentry
```

The browser only ever talks to Netlify. Netlify forwards `/api/*` (and `/p/*`) here and signs each request
with `NETLIFY_PROXY_SECRET`; this server refuses anything unsigned. That keeps the login cookie first-party and
makes the API unreachable directly.

---

## Architecture at a glance

- **Flask 3 API** (app.py) wires the shared building blocks in core/ (config, MongoDB access, Fernet encryption, mail sending, storage, security, validation) to the HTTP routes in routes/ and the feature blueprints in features/, and starts the background workers.
- **AI job matching** (features/ai_jobs/): 100+ job-board and ATS connectors in boards/; resume-based evaluation and ranking built on LangChain (langchain-core), with the AI model the Super Admin sets for the platform; reorder-only tailored resumes typeset with LaTeX (tectonic); consent-based auto-apply on public application forms with Playwright.
- **Retrieval (RAG)** (infra/embeddings.py, infra/vectors.py): text is embedded with a small local model (model2vec `minishlab/potion-base-8M`, 256 dimensions, numpy only, no API key) and stored in the `chunks` collection, text encrypted, vectors searchable. Search uses MongoDB Atlas Vector Search (`$vectorSearch`, filtered by user) on Atlas and an exact cosine scan on a plain mongod. It feeds company research (top chunks per field), ranking (semantic similarity blended with TF-IDF, so the same work described in other words scores) and the writer (the resume lines closest to the posting go into the prompt instead of the resume cut at a fixed length). Agents can query it with the read-only `knowledge.search` tool. `EMBEDDINGS=off` turns it off; every step falls back to how it worked before.
- **Learning and research** (features/learning/, features/research/): a 90-day course with FSRS spaced review and a daily briefing from public feeds (arXiv, Hacker News, GitHub); company research where every fact is re-checked against its source page.
- **Outreach and inbox**: personal email and optional WhatsApp sends from the user's own accounts, reply detection and bounce handling.
- **Data protection**: MongoDB with sensitive fields encrypted at rest (Fernet); uploaded files are stored in Cloudinary as still-encrypted objects.
- **Delivery**: Docker image and render.yaml for Render, CI in GitHub Actions; the React + Vite frontend is deployed separately on Netlify.

## Tech

Python 3.12 · Flask 3 · MongoDB (pymongo) · Fernet encryption (cryptography) · gunicorn · Playwright (Chromium,
for WhatsApp Web and job auto-apply) · openpyxl / pypdf (imports) · pywebpush (browser notifications) · Sentry (optional) · LangChain (langchain-core) and LangGraph for the agents · model2vec + numpy (local embeddings) and MongoDB Atlas Vector Search (retrieval) · tectonic (optional, LaTeX resumes).

## Project layout

```
app.py              Entry point: wires core/ and routes/ together, registers feature blueprints, starts workers
core/               Building blocks shared by everything
  config.py         Environment settings, limits and fixed texts
  crypto.py         Encryption key, seal/unseal, keyed lookup hashes
  http.py           The Flask app object, session cookie settings, Sentry
  db.py             MongoDB connection (M)
  storage.py        File storage: Cloudinary (encrypted) with GridFS fallback
  accounts.py       Users, login sessions, account deletion, startup checks
  validation.py     Input validation and the Invalid error
  workspace.py      Per-user encrypted workspace (contacts, templates, settings, documents)
  security.py       Rate limits, Netlify signed proxy, CSRF, security headers/CSP, login_required, error handlers
  mail.py           System emails, the user's SMTP/IMAP connections
  tables.py         CSV/Excel import, Excel export, {field} templates
  whatsapp_store.py WhatsApp login storage, 2-hour expiry, browser linking
  bounces.py        Domain checks and bounce detection
  sentmail.py       Importing past sends from the Sent folder
  sending.py        Campaign send jobs
  pages.py          HTML page serving helpers (cookies, source tracking)
routes/             HTTP API and pages, by area: auth, contacts, workspace_api, send, whatsapp, leads, site_pages
migrations.py       One-off SQLite → MongoDB migration
infra/              Platform services: locks, task queue, agents runtime, approvals, audit, budgets, model gateway;
                    embeddings.py (local text embeddings) and vectors.py (the `chunks` vector store and search)
bridge.py           Shared plumbing feature modules use (bridge.C = the core helpers, HTTP helper, timers, deadlines)
whatsapp.py         WhatsApp Web automation (Playwright); also a standalone CLI
features/
  apps/             Applications tracker + the one mail sync (statuses, noise, extract, mailbox, sync, routes, naukri, overview)
  replies.py        Reply detection, intent reading, suggested answers, sending replies in-thread
  inbox.py          Inbox insights: emails grouped by company and category
  jobs.py           Job alerts → scored job matches; scheduled email queue; hiring posts
  github.py         GitHub workspace (repos, files, commits, PRs)
  linkedin.py       LinkedIn sign-in and posting (official API only)
  notify.py         Notifications: live stream (SSE), browser push, Mac alerts
  portfolio.py      Projects for the website (from GitHub) + Git publishing
  site.py           Website builder: themes, sections, renderer, SEO, public pages, contact form
  finder.py         Email finder: HR/careers addresses from company websites → contacts
  ai_jobs/          AI job match (sources, providers, ranking, runs, answers, forms, apply, watch, routes,
                    signals, evaluate, tracker, models, portals, extras, tailor_rules, latex,
                    sitejobs, siteapply, agents, agent_tools; boards/ = job board readers)
  learning/         90-day course, daily DSA, spaced review (course.py), morning briefing (briefing.py);
                    content/ = the course itself, from Morrow (MIT)
  research/         Company research with evidence (company.py) and the bounded public-page reader (public_web.py)
  nearby.py         Companies near me: places around a location (OpenStreetMap, Google Places), careers, openings, emails
  extension.py      API for the Inkwell Autofill Chrome extension (personal extension key)
tests/              pytest suite (security regressions + core flows)
Dockerfile          The image Render runs
render.yaml         Render blueprint
```

Each feature module exposes a Flask blueprint `bp`, registered at the bottom of `app.py`. Modules reach shared
helpers through `bridge.C` (the `app` module, which looks names up live in `core/`) rather than importing them directly.

## How data is stored

- **MongoDB.** Most per-user data lives in the `kv` collection as one document per user and key
  (`<uid>:recipients`, `<uid>:applications`, `<uid>:website`…), read and written with `Workspace.load()` /
  `Workspace.save()`. Event-like data has its own collections: `send_log`, `mail_index`, `replies`, `leads`,
  `notifications`, `queue`, `sessions`, `otps`, `ratelimits`, `site_*`, and `chunks` (retrieval: each text chunk sealed, with its embedding vector in plain form so it can be searched; deleted with the account, expires after 30 days). Files (documents, the WhatsApp login) go to Cloudinary as private, still-encrypted objects and
  MongoDB keeps only a reference; website images are served from Cloudinary's CDN. Without `CLOUDINARY_URL`
  they stay in GridFS. Move existing GridFS files with `python app.py move-files-to-cloudinary`.
- **Everything is encrypted** with Fernet before it's stored (`seal()` / `unseal()`). Emails are looked up by a
  keyed HMAC (`lookup_hash()`), never stored in plain text. The key comes from `SECRET_KEY`, or `data/secret.key`
  if that's not set. **Losing the key makes all data unreadable; leaking it with a database dump exposes it.**
  Keep it in a password manager, never next to a backup.
- **Concurrency.** `Workspace.save()` replaces the whole document, so read-modify-write must hold `ws.lock`.
  Locks, in-memory caches and background jobs live in one process: run **one worker** (threads are fine).

## Security model

- Sign-in by one-time email code (no passwords). Codes are HMAC-hashed, single-use, attempt-limited, with a
  daily lock after repeated wrong codes. Sessions: random token in an HttpOnly cookie, hash stored server-side,
  7 days idle / 30 days max, "log out everywhere" supported.
- CSRF: every state-changing `/api/` call needs `X-Requested-With: fetch` and a JSON body.
- Rate limits are stored in MongoDB (shared, survive restarts, expire automatically).
- Strict security headers and a CSP on every page; published user sites get their own nonce-based CSP.
- Outbound requests are restricted: custom mail servers must be public hosts on mail ports, push endpoints must
  be real push services, links from emails/data are checked before use.
- Every user's data is scoped by `uid`; account deletion removes everything and stops running jobs.

## Run locally

Needs Python 3.12 and MongoDB on `127.0.0.1:27017`, running as a one-node replica set (account changes are saved
in MongoDB transactions; Atlas is always a replica set). With Homebrew: `brew install mongodb-community`, start
`mongod --replSet rs0 --bind_ip 127.0.0.1 --dbpath <folder>`, then run `python tools/local_replset.py` once. With Docker:
`docker run -d -p 127.0.0.1:27017:27017 mongo:8 --replSet rs0`, then the same script.

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt -c requirements.lock.txt
.venv/bin/playwright install chromium      # only if you want WhatsApp
.venv/bin/python app.py                     # → http://127.0.0.1:5050
```

Without `SMTP_HOST`, sign-in codes are printed in the terminal instead of emailed. The API runs on its own;
for the UI, run the frontend repo's `npm run dev` (it proxies `/api` to `:5050`).

## Tests

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q tests
```

Uses a throwaway database with a random name (dropped afterwards); never touches `reachout`. Tests never call
a real AI model (fake providers stand in where needed) and never load the embedding model (`EMBEDDINGS=off`; the retrieval tests in `tests/test_rag.py` use a fake encoder). Page tests skip
when the `web/` pages aren't next to this folder. GitHub Actions runs lint, tests (against MongoDB) and the
Docker build on every push.

## Configuration

Copy `.env.example` to `.env` for local use; on Render set these in the dashboard.

| Variable | Default | What it does |
|---|---|---|
| `SECRET_KEY` | `data/secret.key` | Encryption + session key. **Must stay the same forever** for existing data. |
| `MONGODB_URI` / `MONGODB_DB` | local / `reachout` | Database connection and name |
| `CLOUDINARY_URL` | empty | `cloudinary://<key>:<secret>@<cloud>` from Cloudinary → API Keys; file storage (empty = GridFS) |
| `WA_SESSION_HOURS` | `2` | A saved WhatsApp login is deleted this many hours after linking; the user gets a notification |
| `SITE_URL` | request host | Public address of the **app** site (links, sitemap, share cards) |
| `LANDING_URL` | — | Public address of the landing site (split hosting) |
| `NETLIFY_PROXY_SECRET` | — | When set, only Netlify-signed requests are accepted (except `/healthz`) |
| `APP_ENV` | — | `production` turns on secure cookies, HSTS and startup checks |
| `COOKIE_SECURE` | `1` in production | HTTPS-only cookies |
| `TRUST_PROXY` | — | Trust `X-Forwarded-*` from the load balancer (Render: `1`) |
| `ADMIN_EMAILS` | — | Comma-separated; can see enquiries from the main Inkwell site |
| `SMTP_HOST` `SMTP_PORT` `SMTP_USER` `SMTP_PASSWORD` `MAIL_FROM` | — | Server email for sign-in codes |
| `ALLOW_SIGNUP` | `1` | `0` closes new sign-ups |
| `DAILY_LIMIT` | `100` | Messages per user per day (campaigns + replies + queue) |
| `MAX_CONTACTS` / `MAX_FILES_MB` | `5000` / `25` | Per-user limits |
| `WHATSAPP_ENABLED` | `1` | `0` removes WhatsApp sending everywhere |
| `MIN_WA_DELAY` / `MAX_BROWSERS` | `20` / `3` | WhatsApp pacing and concurrent browsers |
| `SENTRY_DSN` | — | Error reports (no cookies, bodies or form data are sent) |
| `STREAM_SECONDS` / `STREAM_SLOTS` | `50` / `4` | Live notification connection length and cap (Netlify: `20`) |
| `LINKEDIN_CLIENT_ID` / `LINKEDIN_CLIENT_SECRET` | — | LinkedIn app (or set by an admin in the app) |
| `VAPID_EMAIL` | — | Contact address for browser push |
| `OPERATOR_NAME` / `JURISDICTION` | — | Shown on the privacy and terms pages |
| `EMBEDDINGS` | `local` | `off` turns retrieval off (ranking, research and drafts work as before) |
| `EMBED_MODEL` | `minishlab/potion-base-8M` | Embedding model (the Docker image ships this one, so the server never downloads it) |
| `DATA_DIR` | `./data` | Where `secret.key` lives if `SECRET_KEY` isn't set |
| `PORT` / `HOST` | `5050` / `127.0.0.1` | Local server address |

## Deploy to Render

1. **Make a shared secret** (also used on both Netlify sites):
   `python3 -c "import secrets; print(secrets.token_urlsafe(48))"`
2. Render → **New → Blueprint** → pick this repository. It reads `render.yaml` (Docker, health check on
   `/healthz`, plan `starter`).
3. Fill in the values it asks for:
   - `SECRET_KEY`: **your existing key** if you're moving existing data (a new key can't read it)
   - `SITE_URL` = `https://<app>.netlify.app`, `LANDING_URL` = `https://<landing>.netlify.app`
   - `NETLIFY_PROXY_SECRET` (step 1), `MONGODB_URI`, `ADMIN_EMAILS`, `SMTP_*`, optional `SENTRY_DSN`
4. MongoDB Atlas → **Network Access**: allow Render's outbound IPs (or `0.0.0.0/0` with a strong password),
   and turn on **backups**.
5. Deploy, then check `https://<service>.onrender.com/healthz` returns `ok`. Any other URL opened directly
   returns "Not found": that's the signed-proxy protection working.
6. Put the Render address into both Netlify repos' `netlify.toml` and redeploy them.

Notes:
- Keep **one gunicorn worker** (see `Dockerfile`). Background jobs need an instance that doesn't sleep.
- WhatsApp is off in `render.yaml`. Turning it on needs the `standard` plan (Chrome needs memory) and carries
  the risk that WhatsApp restricts the user's number.
- Point an uptime monitor at `/healthz`; it also checks the database.

## Adding a feature

1. Create `features/<name>.py` with `bp = Blueprint("<name>", __name__)` and routes under `/api/<name>/…`.
2. Protect routes with `@login_required` (from `bridge`), which passes a `Workspace`; read/write user data with
   `ws.load()` / `ws.save()` inside `with ws.lock:`, and validate input with `C().v_text()`, `v_email()`, `v_int()`.
3. Raise `C().Invalid("message", "field")` for user errors; the frontend shows it next to the field.
4. Register the blueprint at the bottom of `app.py`, add any new collection to `USER_COLLECTIONS` (in `core/accounts.py`) so account
   deletion removes it, and add tests in `tests/`.
