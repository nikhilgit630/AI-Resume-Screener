# Deploy from your Windows laptop (gcloud + Docker Desktop)

Your laptop builds the Docker image, tests it, pushes it to Google's image store
(**Artifact Registry**), and tells **Cloud Run** to run it. gcloud is the "remote control".

```
 Your laptop (PowerShell)                      Google Cloud (asia-south1)
 ┌──────────────────────────┐   docker push   ┌────────────────────┐
 │ docker build             │ ──────────────► │ Artifact Registry  │
 │ docker run (local test)  │                 │ (stores the image) │
 │ gcloud run deploy ───────┼───────────────► └─────────┬──────────┘
 └──────────────────────────┘                          ▼
                     Secret Manager ──► Cloud Run ──► Supabase + Gemini
```

All commands run in **PowerShell**, from the repo folder. Lines starting with `#` are comments.

> First time on a brand-new project? The service account, secrets and Supabase tables are created
> in steps 4-6 of [DEPLOY_CLOUD_SHELL.md](DEPLOY_CLOUD_SHELL.md). You've already done those, so
> they're not repeated here.

---

## Part A. One-time laptop setup

### A1. Install the gcloud CLI

Download and run the Windows installer from https://cloud.google.com/sdk/docs/install (keep the
default options). Then open a **new** PowerShell window:

```powershell
gcloud --version
docker --version      # Docker Desktop must be running
```

### A2. Log in and pick the project

```powershell
gcloud auth login                                   # opens the browser, log in as your Google account
gcloud config set project gen-lang-client-0348434112
gcloud config set run/region asia-south1
gcloud config list                                  # check account + project + region
```

### A3. Create an image repository and let Docker push to it

```powershell
gcloud services enable artifactregistry.googleapis.com run.googleapis.com secretmanager.googleapis.com
gcloud artifacts repositories create resume-screener --repository-format=docker --location=asia-south1 --description="Resume screener images"
gcloud auth configure-docker asia-south1-docker.pkg.dev
```

> **Learn:** Artifact Registry is like Docker Hub, but private and inside your project.
> `configure-docker` tells Docker to use your gcloud login when pushing to `asia-south1-docker.pkg.dev`.

### A4. Check that the earlier setup is there

```powershell
gcloud secrets list                       # django-secret-key, database-url, gemini-api-key
gcloud iam service-accounts list          # resume-screener@...
gcloud billing projects describe gen-lang-client-0348434112   # billingEnabled: True
```

---

## Part B. Every session: load the variables

PowerShell variables are gone when you close the window, so run this block each time you open one:

```powershell
$P      = gcloud config get-value project
$SA     = "resume-screener@$P.iam.gserviceaccount.com"
$REPO   = "asia-south1-docker.pkg.dev/$P/resume-screener"
$DB_URL = gcloud secrets versions access latest --secret=database-url
$GEMINI_KEY = gcloud secrets versions access latest --secret=gemini-api-key
"DB_URL length: $($DB_URL.Length)   GEMINI_KEY length: $($GEMINI_KEY.Length)"    # neither should be 0
```

---

## Part C. Build, test, push, deploy

### C1. Build the image

```powershell
docker build -t resume-screener .
```

The first build downloads the Python base image. After that, only the layers you changed are rebuilt.

### C2. Test it on your laptop

```powershell
docker run --rm -p 8080:8080 -e DEBUG=1 -e SECRET_KEY=tmp `
  -e DATABASE_URL="$DB_URL" -e GEMINI_API_KEY="$GEMINI_KEY" `
  -e ALLOWED_HOSTS="localhost,127.0.0.1" resume-screener
```

Type it as **one line** if you're not pasting it: a backtick only continues a command when it's the
last character on a line.

The start-up log must show both of these. If it says FAKE or SQLite instead, `$DB_URL` /
`$GEMINI_KEY` are empty in this window, so run Part B again:

```
AI mode: gemini (model=gemini-3.5-flash-lite, ...)
Database: PostgreSQL at aws-...pooler.supabase.com:6543
```

Open http://localhost:8080 and check that the header badge says **AI: Gemini**. Stop it with `Ctrl+C` (once).

> ⚠️ This uses the **real Supabase database**, so anything you create here also shows up in the
> deployed app. That's fine for a learning project.

If you changed models (new migrations), apply them before deploying:

```powershell
docker run --rm -e SECRET_KEY=tmp -e DATABASE_URL="$DB_URL" resume-screener python manage.py migrate
```

### C3. Tag and push to Artifact Registry

Tag each image with the git commit, so you always know which code is running:

```powershell
$TAG = git rev-parse --short HEAD
docker tag resume-screener "$REPO/app:$TAG"
docker push "$REPO/app:$TAG"
```

The first push uploads about 200 MB. Later pushes only upload changed layers.

> **Learn:** an image *tag* is a label like `app:3f9c2a1`. Using the git commit as the tag links
> every deployment to the exact code in GitHub.

### C4. Deploy to Cloud Run

First deploy (all the settings):

```powershell
gcloud run deploy ai-resume-screener --image "$REPO/app:$TAG" `
  --service-account $SA `
  --allow-unauthenticated `
  --min-instances 0 --max-instances 2 `
  --memory 512Mi --cpu 1 --timeout 300 `
  --set-secrets "SECRET_KEY=django-secret-key:latest,DATABASE_URL=database-url:latest,GEMINI_API_KEY=gemini-api-key:latest" `
  --set-env-vars "DEBUG=0,ALLOWED_HOSTS=.run.app,CSRF_TRUSTED_ORIGINS=https://*.run.app"
```

> The service name (`ai-resume-screener`) becomes your URL:
> `https://ai-resume-screener-<project-number>.asia-south1.run.app`.

It prints `Service URL: https://ai-resume-screener-…run.app`. Open it and log in.

```powershell
$URL = gcloud run services describe ai-resume-screener --format "value(status.url)"
curl.exe "$URL/api/health/"          # {"status":"ok","ai_mode":"gemini"}
```

Later deploys only need the new image. The other settings are remembered:

```powershell
gcloud run deploy ai-resume-screener --image "$REPO/app:$TAG"
```

> **Learn:** every deploy creates a new **revision**. If a deploy breaks something, roll back in
> the Console: Cloud Run → ai-resume-screener → **Revisions** → pick the previous one → **Manage traffic**.

---

## The everyday loop

```powershell
git checkout main; git pull
docker build -t resume-screener .
# (test with C2 if you like)
$TAG = git rev-parse --short HEAD
docker tag resume-screener "$REPO/app:$TAG"; docker push "$REPO/app:$TAG"
gcloud run deploy ai-resume-screener --image "$REPO/app:$TAG"
```

If your internet upload is slow, skip build and push and run `gcloud run deploy ai-resume-screener --source .`
instead. That uploads only the code (about 100 KB) and Cloud Build builds it in Mumbai.

## Where to see everything in the browser

| What | Console location |
|---|---|
| Your pushed images | **Artifact Registry → resume-screener → app** |
| Running service, URL, revisions | **Cloud Run → ai-resume-screener** |
| Env vars and secrets in use | Cloud Run → ai-resume-screener → **Revisions** → **Variables & Secrets** |
| App logs | Cloud Run → ai-resume-screener → **Logs** (or `gcloud run services logs read ai-resume-screener --limit 50`) |
| Secret values | **Secret Manager** → secret → version → **⋮ → View secret value** |

## If something goes wrong

| Symptom | Fix |
|---|---|
| `docker push` says `denied` or `unauthenticated` | Run `gcloud auth configure-docker asia-south1-docker.pkg.dev` again |
| `docker push` says the repository isn't found | Step A3 `repositories create` was skipped, or `$REPO` is empty (run Part B) |
| `Permission denied on secret` | `gcloud secrets add-iam-policy-binding <secret> --member "serviceAccount:$SA" --role roles/secretmanager.secretAccessor` |
| Page shows **Bad Request (400)** | Wrong `ALLOWED_HOSTS`. Check with `gcloud run services describe ai-resume-screener` |
| **Server Error (500)** | `gcloud run services logs read ai-resume-screener --limit 50` |
| `exec format error` in Cloud Run logs | The image was built for ARM. Rebuild with `docker build --platform linux/amd64 -t resume-screener .` |

## Cost

Artifact Registry gives 0.5 GB of storage free, which is about two images. Delete old image tags in
the Console now and then (Artifact Registry → resume-screener → app → select old ones → Delete).
Cloud Run stays in its free tier at learning-project traffic.
