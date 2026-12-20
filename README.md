# AI Resume Screener

A recruiter pastes a job description, uploads resumes (PDF / DOCX / TXT), and gets back a
**ranked shortlist** with a 0-100 score, matched and missing skills, and reasons.
It works through a **web dashboard** and a **public REST API** with API keys.

Stack: Django + Django REST Framework, Gemini (AI), Postgres on Supabase, Docker, Google Cloud Run.

```
           ┌────────────┐   ┌──────────────┐   ┌───────────────┐   ┌───────────┐
 upload ─► │ extract.py │─► │    ai.py     │─► │  scoring.py   │─► │ shortlist │
 PDF/DOCX  │ file→text  │   │ Gemini: JSON │   │ 50% skills    │   │  (API +   │
           └────────────┘   │ + embeddings │   │ 30% similarity│   │ dashboard)│
                            │ (cached)     │   │ 20% LLM judge │   └───────────┘
                            └──────────────┘   └───────────────┘
```

**Live:** https://ai-resume-screener-911324215433.asia-south1.run.app (log in, or call the API with a key)

## Architecture

```mermaid
flowchart LR
    R[Recruiter<br/>browser + login] --> WEB[Web dashboard<br/>session auth]
    C[API client<br/>X-API-Key header] --> API[REST API<br/>API key auth, 60/min]
    subgraph CR[Cloud Run, asia-south1: Django + gunicorn]
        WEB --> SVC[Service layer<br/>extract, parse, embed, score]
        API --> SVC
    end
    SVC --> DB[(Supabase Postgres<br/>via pooler)]
    SVC --> AI[Gemini<br/>structured JSON + embeddings]
    GH[GitHub Actions<br/>test, then deploy on main] -->|image| AR[Artifact Registry]
    AR --> CR
    SM[Secret Manager] -->|env vars| CR
```

- **Two front doors, one engine.** The dashboard and the API both call `screener/services.py`,
  so a resume scores the same whichever way it arrives.
- **Hybrid score.** `0.5 × skill overlap + 0.3 × embedding similarity + 0.2 × LLM experience judgement`.
  The LLM extracts and explains, but most of the score is deterministic and explainable.
- **AI results are cached** by a hash of the input and the model name, so re-uploads cost nothing.
- **Security.** API keys are stored only as SHA-256 hashes; every query is filtered by the owner;
  secrets come from Secret Manager; the app runs as its own service account; GitHub deploys
  with Workload Identity Federation (no stored keys).
- **Ops.** Scales to zero (min instances 0). Every push runs checks and tests; a merge to `main`
  builds, migrates, deploys and smoke-tests ([docs/CICD.md](docs/CICD.md)).

---

## 1. Run it locally (5 minutes, free, no API key needed)

```bash
python3 -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                 # DEBUG=1, SQLite, AI_MODE=fake

python manage.py migrate
python manage.py createsuperuser     # pick a username + password
python manage.py runserver
```

Open http://127.0.0.1:8000, log in, create a job from `samples/job_backend.txt`, and upload the
three `samples/resume_*.txt` files. Priya should rank first, Kavya last.

The home page is a **dashboard**: totals, how many resumes were shortlisted / sent to review /
rejected, a score histogram, top candidates and a per-job breakdown. On a job's page you can drag
the **shortlist threshold** slider to preview who makes the cut, filter by bucket, search, sort,
and export the shortlist as CSV.

With no `GEMINI_API_KEY`, the app runs in **fake mode**: a keyword matcher stands in for the AI.
That keeps development and tests free and offline. To use real Gemini, get a key at
https://aistudio.google.com/apikey, put it in `.env` as `GEMINI_API_KEY=...`, and restart.

Run the tests (they always use fake mode):

```bash
python manage.py test
```

## 2. Use the API

```bash
python manage.py create_api_key <your-username>     # or use the "API keys" page
export KEY=rs_xxxxxxxx

# Create a job (the AI pulls out required skills, years, education)
curl -H "Authorization: Api-Key $KEY" -H "Content-Type: application/json" \
  -d '{"title":"Backend Engineer","description":"3+ years Python, Django, PostgreSQL, Docker..."}' \
  http://127.0.0.1:8000/api/jobs/

# Upload resumes to job 1 (repeat -F for more files, max 20)
curl -H "Authorization: Api-Key $KEY" \
  -F files=@samples/resume_priya.txt -F files=@samples/resume_arjun.txt \
  http://127.0.0.1:8000/api/jobs/1/resumes/

# Ranked shortlist (only candidates at or above the job's threshold)
curl -H "Authorization: Api-Key $KEY" "http://127.0.0.1:8000/api/jobs/1/shortlist/?bucket=shortlisted&top=10"

# Change the shortlist threshold (default 70)
curl -X PATCH -H "Authorization: Api-Key $KEY" -H "Content-Type: application/json" \
  -d '{"shortlist_threshold": 65}' http://127.0.0.1:8000/api/jobs/1/

# Totals across all your jobs
curl -H "Authorization: Api-Key $KEY" http://127.0.0.1:8000/api/stats/
```

**Shortlist buckets.** Each job has a `shortlist_threshold` (0-100, default 70). Every scored
resume lands in one bucket: **shortlisted** (score ≥ threshold), **review** (up to 20 points
below it), or **rejected** (lower). Resumes that couldn't be read are **failed**. The counts are
done in the database with conditional aggregation (`screener/stats.py`).

| Method | Path | What it does |
|---|---|---|
| GET | `/api/health/` | Health check (no auth) |
| GET | `/api/stats/` | Totals per bucket, average score, score histogram, top candidates |
| GET / POST | `/api/jobs/` | List / create jobs (each with `counts` per bucket) |
| GET / PATCH / DELETE | `/api/jobs/{id}/` | One job / change `shortlist_threshold` / delete |
| POST | `/api/jobs/{id}/resumes/` | Upload resumes (multipart, field `files`) |
| GET | `/api/jobs/{id}/shortlist/` | Ranked candidates (`top`, `min_score`, `bucket`) |

Tip: open `/api/jobs/` in the browser while logged in. DRF gives you a clickable API explorer.

**Postman:** import [docs/postman_collection.json](docs/postman_collection.json). It has a
"Gemini key check" folder that tests your Gemini key directly against Google, and an "App API"
folder for this app. Get an app API key from the **API keys** page in the dashboard.

---

## 3. Code map (read in this order)

| File | What it teaches |
|---|---|
| `config/settings.py` | 12-factor config from env vars, SQLite vs Postgres switch, Supabase pooler settings, WhiteNoise, DRF setup |
| `screener/models.py` | Django ORM, JSONField, hashing API keys like passwords, an AI result cache table |
| `screener/extract.py` | Pulling text out of PDF and DOCX files, handling bad input |
| `screener/ai.py` | Calling Gemini, **structured output** (JSON that matches a Pydantic schema), **embeddings**, caching, a fake backend for tests |
| `screener/scoring.py` | Set overlap, cosine similarity, weighted scoring. Pure functions, easy to test |
| `screener/services.py` | The pipeline. Keeps views thin so API and dashboard share one code path |
| `screener/auth.py` | Writing a custom DRF authentication class (API keys) |
| `screener/api_views.py` | DRF ViewSets, custom actions, file uploads, per-user data isolation, rate limiting |
| `screener/stats.py` | Dashboard numbers: `Count(filter=Q(...))` conditional aggregation, `F()` expressions, a histogram |
| `screener/web_views.py` + `templates/` | Server-rendered dashboard, forms, login, CSRF, CSV export, a little vanilla JS (live threshold slider, tabs, search, drag-and-drop upload, dark mode) |
| `screener/tests.py` | Unit tests + an end-to-end API test |
| `Dockerfile` | Container images, layer caching, gunicorn, non-root user |

## 4. Suggested build order (learning path)

Don't just read the finished code. Rebuild it in this order (or `git checkout` step by step), and
make sure each step works before moving on.

1. **Django basics.** `startproject`, `startapp`, the `Job` and `Resume` models, admin.
   *Learn:* ORM, migrations, admin.
2. **File parsing.** `extract.py` + the upload form on the job page.
   *Learn:* multipart uploads, PDF/DOCX parsing, validation.
3. **Rule-based scoring first.** Fake mode in `ai.py` + `scoring.py`.
   *Learn:* why you build a baseline before adding AI, writing tests.
4. **Add Gemini.** `parse_job` / `parse_resume` with structured output.
   *Learn:* prompts, JSON schemas, Pydantic validation, handling AI errors.
5. **Embeddings.** `embed()` + cosine similarity.
   *Learn:* what vectors are and why "semantic" similarity beats keyword matching.
6. **LLM as judge.** `judge_experience`.
   *Learn:* using an LLM for fuzzy judgement, bias instructions, temperature.
7. **Caching.** `AICache`.
   *Learn:* hashing inputs, why caching AI calls saves real money.
8. **Public API.** DRF ViewSets + API keys + throttling.
   *Learn:* REST design, auth, rate limits, multi-tenant data isolation.
9. **Postgres on Supabase.** Set `DATABASE_URL`, run `migrate`.
   *Learn:* connection poolers, env-based config.
10. **Docker + Cloud Run.** Section 5 below.
    *Learn:* containers, serverless deploys, secrets, IAM.

---

## 5. Deploy to Google Cloud Run

- **[docs/DEPLOY.md](docs/DEPLOY.md)**: from your Windows laptop. Docker Desktop builds the image,
  you push it to Artifact Registry, and gcloud deploys it.
- **[docs/DEPLOY_CLOUD_SHELL.md](docs/DEPLOY_CLOUD_SHELL.md)**: everything in the browser, with
  nothing to install. It also covers the one-time setup (service account, secrets, Supabase tables).

The short version: the Supabase URL, Gemini key and Django secret live in **Secret Manager**; the
app runs as its own **service account** that can read only those secrets; **Cloud Run** runs the
image in Mumbai (`asia-south1`) and scales to zero when idle.

---

## 6. Known limits of this MVP (good next steps)

- **Uploads are processed inside the request.** 20 resumes × 3 AI calls can take a while.
  Next step: return immediately and process in the background with **Cloud Tasks**.
- **Resume files aren't stored**, only their text. Add **Cloud Storage** if you need originals.
- **Scanned PDFs** (images) have no text. Gemini can read PDFs directly as a fallback.
- **Similarity is computed in Python.** At scale, use **pgvector** in Supabase.
- **Weights are fixed** (`SCORE_WEIGHTS` in settings). Make them per-job.
- **Rate limiting is per instance** (in-memory cache). Use a shared cache such as Redis for a global limit.
- **No retries on Gemini errors.** A failed call marks that resume `failed`; a queue with retries fixes it.
