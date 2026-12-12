# Deploy to Cloud Run from Cloud Shell (recommended)

[Cloud Shell](https://shell.cloud.google.com) is a free Linux machine in your browser with
`gcloud`, `docker`, `git` and Python already installed and already logged in to your Google
account. Nothing to install on your laptop. Your home folder (5 GB) is kept between sessions.

Paste commands one block at a time. Lines starting with `#` are comments.

```
 Cloud Shell (bash)                         Google Cloud
 ┌────────────────────┐   gcloud run deploy  ┌──────────────┐   ┌──────────────────┐
 │ git clone repo     │ ───────────────────► │ Cloud Build  │──►│ Artifact Registry│
 │ docker build/test  │                      │ (docker build│   │ (stores image)   │
 │ gcloud commands    │                      └──────────────┘   └────────┬─────────┘
 └────────────────────┘                                                  ▼
                       Secret Manager ──► Cloud Run (asia-south1) ──► Supabase + Gemini
```

---

## Step 1. Open Cloud Shell and pick your project

Create a project at https://console.cloud.google.com/projectcreate and link billing to it
(Cloud Run needs billing on, even inside the free tier). Then open https://shell.cloud.google.com:

```bash
gcloud projects list                       # find your PROJECT_ID
gcloud config set project YOUR_PROJECT_ID
gcloud config set run/region asia-south1   # Mumbai
gcloud services enable run.googleapis.com cloudbuild.googleapis.com \
  artifactregistry.googleapis.com secretmanager.googleapis.com
```

> **Learn:** each Google API must be *enabled* per project before use. `gcloud config` stores
> defaults so you don't have to pass `--project` and `--region` on every command.

## Step 2. Budget alert (before anything can cost money)

Console → Billing → **Budgets & alerts** → Create budget → **₹500** → alerts at 50%, 90%, 100%.

## Step 3. Get the code into Cloud Shell (SSH key)

Your repo is private, so Cloud Shell needs a key GitHub trusts:

```bash
ssh-keygen -t ed25519 -C "cloud-shell" -f ~/.ssh/id_ed25519 -N ""
cat ~/.ssh/id_ed25519.pub
```

Copy the printed line → GitHub → **Settings → SSH and GPG keys → New SSH key** → paste → save. Then:

```bash
git clone git@github.com:nikhilgit630/AI-Resume-Screener.git
cd AI-Resume-Screener
```

(Type `yes` if it asks about GitHub's fingerprint.)

> **Learn:** SSH keys are a key *pair*. The private half stays in Cloud Shell; GitHub only gets
> the public half, so it can check it's you without a password ever being sent.

## Step 4. A service account for the app

```bash
gcloud iam service-accounts create resume-screener --display-name "Resume Screener app"
SA="resume-screener@$(gcloud config get-value project).iam.gserviceaccount.com"
echo $SA
```

> **Learn:** a service account is a Google identity for a *program*. Cloud Run runs your app
> as this account, and it gets only the permissions you grant below ("least privilege").

## Step 5. Secrets

`read -s` asks for the value without showing it or saving it in your shell history.

```bash
# 1. Django secret key: random, generated for you
python3 -c "import secrets; print(secrets.token_urlsafe(50), end='')" | \
  gcloud secrets create django-secret-key --data-file=-

# 2. Supabase: Connect → Connection pooler → Transaction mode (port 6543), with your password filled in.
#    If the password has @ : / # ? in it, reset it to letters+numbers (or URL-encode those chars).
read -rsp "Paste Supabase pooler URL: " DB_URL; echo
printf '%s' "$DB_URL" | gcloud secrets create database-url --data-file=-

# 3. Gemini key
read -rsp "Paste Gemini API key: " GEMINI_KEY; echo
printf '%s' "$GEMINI_KEY" | gcloud secrets create gemini-api-key --data-file=-

# Let ONLY the app's service account read them
for s in django-secret-key database-url gemini-api-key; do
  gcloud secrets add-iam-policy-binding $s \
    --member="serviceAccount:$SA" --role="roles/secretmanager.secretAccessor" > /dev/null
done
gcloud secrets list
```

> **Learn:** that loop is IAM: *who* (the service account) may do *what* (read) on *which
> resource* (each secret). Secrets never go in the code, the image or git.

## Step 6. Build the image with Docker and set up the database

This builds the exact same container Cloud Run will run, then uses it to create the tables in
Supabase.

```bash
docker build -t resume-screener .

# Load the DB URL from Secret Manager (Cloud Shell forgets variables when it disconnects)
DB_URL=$(gcloud secrets versions access latest --secret=database-url)
GEMINI_KEY=$(gcloud secrets versions access latest --secret=gemini-api-key)
echo ${DB_URL:0:25}    # should print postgresql://postgres.xxx

# Create the tables in Supabase
docker run --rm -e SECRET_KEY=tmp -e DATABASE_URL="$DB_URL" resume-screener \
  python manage.py migrate

# Create your login (asks for username + password)
docker run --rm -it -e SECRET_KEY=tmp -e DATABASE_URL="$DB_URL" resume-screener \
  python manage.py createsuperuser
```

**Optional but worth it: test the container before deploying.**

```bash
docker run --rm -p 8080:8080 -e SECRET_KEY=tmp -e DATABASE_URL="$DB_URL" -e GEMINI_API_KEY="$GEMINI_KEY" \
  -e ALLOWED_HOSTS="127.0.0.1,localhost,.cloudshell.dev" -e CSRF_TRUSTED_ORIGINS="https://*.cloudshell.dev" resume-screener
```

Click **Web Preview** (the eye-shaped icon at the top of Cloud Shell) → **Preview on port 8080**,
log in and try a job. Press `Ctrl+C` to stop it.

> **Learn:** `docker build` follows the Dockerfile line by line, and each line is a cached
> *layer* (change only your code and the `pip install` layer is reused). `docker run -e` passes
> env vars, exactly how Cloud Run passes your secrets. `-p 8080:8080` connects a port on the
> machine to the container.

## Step 7. Deploy

```bash
SA="resume-screener@$(gcloud config get-value project).iam.gserviceaccount.com"
gcloud run deploy resume-screener --source . \
  --service-account "$SA" \
  --allow-unauthenticated \
  --min-instances 0 --max-instances 2 \
  --memory 512Mi --cpu 1 --timeout 300 \
  --set-secrets "SECRET_KEY=django-secret-key:latest,DATABASE_URL=database-url:latest,GEMINI_API_KEY=gemini-api-key:latest" \
  --set-env-vars "DEBUG=0,ALLOWED_HOSTS=.run.app,CSRF_TRUSTED_ORIGINS=https://*.run.app"
```

- First time it asks to create an Artifact Registry repo: answer **Y**.
- Cloud Build builds your Dockerfile in the cloud (3-5 min), then Cloud Run starts it.
- It prints `Service URL: https://resume-screener-….run.app`. Open it and log in.

```bash
URL=$(gcloud run services describe resume-screener --format 'value(status.url)')
curl "$URL/api/health/"       # {"status":"ok"}
```

> **Learn:** `--min-instances 0` scales to zero, so it costs nothing when idle. The first request
> after a quiet spell takes a few seconds (a *cold start*). `ALLOWED_HOSTS=.run.app` is safe
> because Google only routes your own URL to your container.

## Redeploying after changes

```bash
cd ~/AI-Resume-Screener && git pull
gcloud run deploy resume-screener --source .     # flags and secrets are remembered
```

If the change added migrations, run them first:

```bash
DB_URL=$(gcloud secrets versions access latest --secret=database-url)
docker build -t resume-screener . && \
docker run --rm -e SECRET_KEY=tmp -e DATABASE_URL="$DB_URL" resume-screener python manage.py migrate
```

> Cloud Shell forgets shell variables when it disconnects. If `$SA`, `$DB_URL` or `$GEMINI_KEY`
> are empty, get them back:
> `SA="resume-screener@$(gcloud config get-value project).iam.gserviceaccount.com"`,
> `DB_URL=$(gcloud secrets versions access latest --secret=database-url)`,
> `GEMINI_KEY=$(gcloud secrets versions access latest --secret=gemini-api-key)`.

---

## If something goes wrong

| Symptom | Fix |
|---|---|
| Build fails with a permission error on the Compute Engine default service account | `N=$(gcloud projects describe $(gcloud config get-value project) --format 'value(projectNumber)')` then `gcloud projects add-iam-policy-binding $(gcloud config get-value project) --member "serviceAccount:$N-compute@developer.gserviceaccount.com" --role roles/run.builder`, and deploy again |
| `Permission denied on secret` | Re-run the `for s in …` loop from step 5 |
| `git clone` says `Permission denied (publickey)` | The SSH key isn't added on GitHub yet (step 3) |
| Page shows **Bad Request (400)** | Wrong `ALLOWED_HOSTS`. Check `gcloud run services describe resume-screener` |
| **Server Error (500)** | `gcloud run services logs read resume-screener --limit 50` |
| `password authentication failed` / `could not translate host` | Wrong DB URL. Fix it: `read -rsp "URL: " DB_URL; printf '%s' "$DB_URL" \| gcloud secrets versions add database-url --data-file=-`, then redeploy |
| CSRF error on login | Use the `https://` URL |

## What this costs

At learning-project traffic, Cloud Run, Cloud Build, Artifact Registry and Secret Manager stay in
their free tiers, so expect **₹0 to a few rupees a month**. Cloud Shell itself is free. Artifact Registry
keeps every image you build, so delete old ones in the console now and then. Gemini usage is billed by
your Gemini API plan. The ₹500 budget alert is your safety net.
