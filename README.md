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

# Ranked shortlist
curl -H "Authorization: Api-Key $KEY" "http://127.0.0.1:8000/api/jobs/1/shortlist/?top=10&min_score=50"
```

| Method | Path | What it does |
|---|---|---|
| GET | `/api/health/` | Health check (no auth) |
| GET / POST | `/api/jobs/` | List / create jobs |
| GET / DELETE | `/api/jobs/{id}/` | One job |
| POST | `/api/jobs/{id}/resumes/` | Upload resumes (multipart, field `files`) |
| GET | `/api/jobs/{id}/shortlist/` | Ranked candidates (`top`, `min_score`) |

Tip: open `/api/jobs/` in the browser while logged in. DRF gives you a clickable API explorer.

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
| `screener/web_views.py` + `templates/` | Server-rendered dashboard, forms, login, CSRF |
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

Region `asia-south1` is Mumbai. Replace `PROJECT_ID` with yours.

### a) One-time setup

```bash
gcloud auth login
gcloud config set project PROJECT_ID
gcloud config set run/region asia-south1
gcloud services enable run.googleapis.com cloudbuild.googleapis.com \
  artifactregistry.googleapis.com secretmanager.googleapis.com aiplatform.googleapis.com
```

**Budget alert first:** Billing > Budgets & alerts > create one at ₹500/month. This is the
single best habit for a learning project.

### b) Database (Supabase)

In Supabase: Project Settings > Database > **Connection pooler**, transaction mode (port 6543).
Copy that URL. Run migrations once from your laptop:

```bash
DATABASE_URL='postgresql://postgres.xxxx:PASS@aws-0-ap-south-1.pooler.supabase.com:6543/postgres' \
  python manage.py migrate
DATABASE_URL='...same...' python manage.py createsuperuser
```

### c) Secrets (never put them in the image or in git)

```bash
python -c "import secrets; print(secrets.token_urlsafe(50))" | \
  gcloud secrets create django-secret-key --data-file=-
printf '%s' 'postgresql://...pooler url...' | gcloud secrets create database-url --data-file=-

# Let Cloud Run's service account read them
SA=$(gcloud projects describe PROJECT_ID --format='value(projectNumber)')-compute@developer.gserviceaccount.com
for s in django-secret-key database-url; do
  gcloud secrets add-iam-policy-binding $s --member=serviceAccount:$SA --role=roles/secretmanager.secretAccessor
done
# Let it call Gemini through Vertex AI (no API key needed on GCP)
gcloud projects add-iam-policy-binding PROJECT_ID --member=serviceAccount:$SA --role=roles/aiplatform.user
```

### d) Deploy

```bash
gcloud run deploy resume-screener --source . \
  --allow-unauthenticated \
  --min-instances 0 --max-instances 2 --memory 512Mi \
  --set-secrets SECRET_KEY=django-secret-key:latest,DATABASE_URL=database-url:latest \
  --set-env-vars DEBUG=0,GEMINI_USE_VERTEX=1,GOOGLE_CLOUD_PROJECT=PROJECT_ID,GOOGLE_CLOUD_LOCATION=global
```

`--source .` uploads the folder, Cloud Build builds the Dockerfile, and Cloud Run runs it.
When it finishes it prints a URL like `https://resume-screener-xxxx.a.run.app`. Add that host:

```bash
URL=https://resume-screener-xxxx.a.run.app
gcloud run services update resume-screener \
  --update-env-vars ALLOWED_HOSTS=${URL#https://},CSRF_TRUSTED_ORIGINS=$URL
```

`min-instances 0` means it scales to zero when idle, so you pay nothing when nobody's using it.
The trade-off is a few seconds' cold start on the first request.

### e) What it should cost

For a learning project, roughly **₹0/month** if you stay within free tiers: Cloud Run's free
monthly allowance, Supabase's free plan (it pauses after a week of no activity), and light Gemini
use. Check the current Gemini pricing page before running big batches. The budget alert catches surprises.

---

## 6. Known limits of this MVP (good next steps)

- **Uploads are processed inside the request.** 20 resumes × 3 AI calls can take a while.
  Next step: return immediately and process in the background with **Cloud Tasks**.
- **Resume files aren't stored**, only their text. Add **Cloud Storage** if you need originals.
- **Scanned PDFs** (images) have no text. Gemini can read PDFs directly as a fallback.
- **Similarity is computed in Python.** At scale, use **pgvector** in Supabase.
- **Weights are fixed** (`SCORE_WEIGHTS` in settings). Make them per-job.
- **CI/CD:** a GitHub Actions workflow that runs tests and deploys on push to `main`.
