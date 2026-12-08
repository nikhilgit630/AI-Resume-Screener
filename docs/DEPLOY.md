# Deploy to Google Cloud Run (step by step, Windows PowerShell)

> Easier option: [DEPLOY_CLOUD_SHELL.md](DEPLOY_CLOUD_SHELL.md) does the same from your browser
> with nothing to install. Use this guide only if you want gcloud on your own Windows machine.

Every command below runs in **PowerShell**, from the repo folder, with your venv active.
Replace `YOUR_PROJECT_ID` once in step 1 and the rest uses `$P`.

What you'll end up with:

```
 browser / API client
        │  https://resume-screener-….run.app
        ▼
 ┌──────────────── Cloud Run (asia-south1, Mumbai) ────────────────┐
 │ container built from Dockerfile, gunicorn + Django              │
 │ runs as service account "resume-screener"                       │
 │ reads SECRET_KEY, DATABASE_URL, GEMINI_API_KEY from Secret Mgr  │
 └───────────┬──────────────────────────────────┬──────────────────┘
             ▼                                  ▼
   Supabase Postgres (pooler)              Gemini API
```

---

## Step 0. Install the gcloud CLI (one time)

Download the installer from https://cloud.google.com/sdk/docs/install, then open a **new** PowerShell:

```powershell
gcloud --version
```

## Step 1. Project, billing and region

Create a project at https://console.cloud.google.com/projectcreate and link a billing account
(Cloud Run needs billing on, even if you stay in the free tier).

```powershell
gcloud auth login
$P = "YOUR_PROJECT_ID"
gcloud config set project $P
gcloud config set run/region asia-south1
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com secretmanager.googleapis.com
```

> **Learn:** an *API* has to be enabled per project before you can use it. That's GCP's way of
> keeping unused services off and unbilled.

## Step 2. Budget alert (do this before anything costs money)

Console → Billing → **Budgets & alerts** → Create budget → amount **₹500** → alerts at 50%, 90%, 100%.
It emails you; it does not stop spending, but you'll know early.

## Step 3. Supabase database

1. Supabase dashboard → your project → **Connect** → **Connection pooler**, **Transaction** mode (port **6543**).
2. Copy the URI. It looks like
   `postgresql://postgres.abcd:[YOUR-PASSWORD]@aws-0-ap-south-1.pooler.supabase.com:6543/postgres`
3. Put your DB password in. If it has special characters (`@ : / # ?`), URL-encode them
   (e.g. `@` → `%40`), or simply reset the password to letters and numbers.

Create the tables from your laptop (one time, and again whenever you add migrations):

```powershell
$env:DATABASE_URL = "postgresql://postgres.abcd:PASSWORD@aws-0-ap-south-1.pooler.supabase.com:6543/postgres"
python manage.py migrate
python manage.py createsuperuser
Remove-Item Env:DATABASE_URL     # back to local SQLite
```

> **Learn:** the *pooler* sits between your app and Postgres and shares a few real connections
> among many clients. Cloud Run can start several containers at once, so without it you'd run
> out of DB connections. That's why `settings.py` uses `CONN_MAX_AGE=0`.

## Step 4. A service account for the app

The app gets its own Google identity with only the permissions it needs ("least privilege").

```powershell
gcloud iam service-accounts create resume-screener --display-name "Resume Screener app"
$SA = "resume-screener@$P.iam.gserviceaccount.com"
```

## Step 5. Secrets

Secrets never go in the code, the Docker image or git. Secret Manager stores them, and Cloud Run
injects them as environment variables at start-up.

```powershell
# Helper: create a secret from a value (writes a temp file with no trailing newline)
function New-Secret($name, $value) {
  [IO.File]::WriteAllText("$env:TEMP\s.txt", $value)
  gcloud secrets create $name --data-file="$env:TEMP\s.txt"
  Remove-Item "$env:TEMP\s.txt"
  gcloud secrets add-iam-policy-binding $name --member="serviceAccount:$SA" --role="roles/secretmanager.secretAccessor" | Out-Null
}

New-Secret django-secret-key (python -c "import secrets; print(secrets.token_urlsafe(50), end='')")
New-Secret database-url "postgresql://postgres.abcd:PASSWORD@aws-0-ap-south-1.pooler.supabase.com:6543/postgres"
New-Secret gemini-api-key "YOUR_GEMINI_KEY"

gcloud secrets list
```

> **Learn:** the `add-iam-policy-binding` line is IAM in action: *this* service account may
> *read* *this* secret. Nothing else can.

## Step 6. Deploy

```powershell
gcloud run deploy resume-screener --source . `
  --service-account $SA `
  --allow-unauthenticated `
  --min-instances 0 --max-instances 2 `
  --memory 512Mi --cpu 1 --timeout 300 `
  --set-secrets "SECRET_KEY=django-secret-key:latest,DATABASE_URL=database-url:latest,GEMINI_API_KEY=gemini-api-key:latest" `
  --set-env-vars "DEBUG=0,ALLOWED_HOSTS=.run.app,CSRF_TRUSTED_ORIGINS=https://*.run.app"
```

- The first time, it asks to create an Artifact Registry repo: answer **Y**.
- `--source .` uploads the folder (minus `.gcloudignore`), **Cloud Build** builds the Dockerfile,
  pushes the image to **Artifact Registry**, and **Cloud Run** starts it. It takes about 3-5 minutes.
- At the end it prints `Service URL: https://resume-screener-….run.app`. Open it and log in with
  the superuser from step 3.

> **Learn:** `min-instances 0` = scale to zero, so you pay nothing when idle (the first request
> after a quiet spell takes a few seconds: a *cold start*). `ALLOWED_HOSTS=.run.app` is safe
> because Google only routes your own URL to your container.

Check it:

```powershell
$URL = gcloud run services describe resume-screener --format "value(status.url)"
curl.exe "$URL/api/health/"
```

## Step 7. Redeploying after code changes

```powershell
git pull
python manage.py test
gcloud run deploy resume-screener --source .     # flags and secrets are remembered
```

If you added migrations, run step 3's `migrate` against Supabase **before** deploying.

---

## If something goes wrong

| Symptom | Fix |
|---|---|
| Build fails with a permission error on the Compute Engine default service account | `$N = gcloud projects describe $P --format "value(projectNumber)"` then `gcloud projects add-iam-policy-binding $P --member "serviceAccount:$N-compute@developer.gserviceaccount.com" --role roles/run.builder` and deploy again |
| `Permission denied on secret` | Re-run the `add-iam-policy-binding` line from step 5 for that secret |
| Page shows **Bad Request (400)** | `ALLOWED_HOSTS` is wrong. Check with `gcloud run services describe resume-screener` |
| **Server Error (500)** | Read the logs: `gcloud run services logs read resume-screener --limit 50` |
| `password authentication failed` / `could not translate host` | Wrong `database-url`. Add a new version: `[IO.File]::WriteAllText("$env:TEMP\s.txt","NEW_URL"); gcloud secrets versions add database-url --data-file="$env:TEMP\s.txt"`, then redeploy |
| Login form says CSRF failed | Make sure you're on the `https://` URL |

## What this costs

At learning-project traffic, Cloud Run, Cloud Build, Artifact Registry and Secret Manager all stay
inside their free tiers, so expect **₹0 to a few rupees a month**. Artifact Registry keeps every
image you build; delete old ones in the console now and then. Gemini usage is billed by your
Gemini API plan. The budget alert from step 2 is your safety net.

## Later (good learning steps)

- **Cloud Run Job for migrations**, so you don't run them from your laptop.
- **GitHub Actions**: run tests and deploy on every push to `main`.
- **Vertex AI instead of an API key**: set `GEMINI_USE_VERTEX=1` and grant the service account
  `roles/aiplatform.user`. No key to leak at all.
- **Custom domain** with Cloud Run domain mapping.
