# CI/CD with GitHub Actions

The workflow lives in [`.github/workflows/ci-cd.yml`](../.github/workflows/ci-cd.yml). It replaces the
manual build → push → deploy loop in [DEPLOY.md](DEPLOY.md).

```
 git push (any branch / PR)                     merge to main
 ┌──────────────────────────┐                   ┌─────────────────────────────────────────────┐
 │ job "test" (CI)          │ ── passes ──────► │ job "deploy" (CD)                           │
 │  pip install             │                   │  log in to GCP (Workload Identity, no key)  │
 │  manage.py check         │                   │  docker build  → push to Artifact Registry  │
 │  makemigrations --check  │                   │  manage.py migrate (Supabase)               │
 │  manage.py test          │                   │  gcloud run deploy  → curl /api/health/     │
 └──────────────────────────┘                   └─────────────────────────────────────────────┘
```

- **CI** runs on every push and pull request. Tests use `AI_MODE=fake` and SQLite, so no keys are needed.
- **CD** runs only on a push to `main` (i.e. when you merge `dev` → `main`), and only if the tests passed.
- A red ❌ on a PR means the tests failed: don't merge until it's green.

## How GitHub logs in to Google Cloud (Workload Identity Federation)

The old way is to download a service-account **JSON key** and paste it into GitHub secrets. That key
works forever for anyone who gets it. Workload Identity Federation (WIF) avoids keys completely:

1. When the deploy job runs, GitHub gives it a short-lived signed token (an **OIDC token**) that says
   "I am a workflow in repo `nikhilgit630/AI-Resume-Screener`, branch `main`".
2. Google checks the signature against GitHub's public keys (the **provider** below) and checks the
   repo name (the **attribute condition**).
3. If it matches, Google hands back a 1-hour token for the `github-deployer` service account.

Nothing secret is stored in GitHub. That's why the provider and service-account names are written
directly in the workflow file.

## One-time Google Cloud setup (≈5 minutes)

Run these in **PowerShell**, one line at a time.

### 1. Variables

```powershell
$P = "gen-lang-client-0348434112"
$PN = gcloud projects describe $P --format "value(projectNumber)"
$REPO = "nikhilgit630/AI-Resume-Screener"
$DEPLOYER = "github-deployer@$P.iam.gserviceaccount.com"
"Project number: $PN"
```

The project number should be `911324215433`. If it isn't, change `WIF_PROVIDER` in the workflow file.

### 2. Turn on the APIs WIF needs

```powershell
gcloud services enable iam.googleapis.com iamcredentials.googleapis.com sts.googleapis.com --project $P
```

### 3. Create the deployer service account

This is a separate identity from `resume-screener` (which the app *runs* as). `github-deployer` can
only *deploy*.

```powershell
gcloud iam service-accounts create github-deployer --display-name "GitHub Actions deployer" --project $P
```

### 4. Give it only the permissions it needs

```powershell
gcloud projects add-iam-policy-binding $P --member "serviceAccount:$DEPLOYER" --role roles/artifactregistry.writer --condition None
```
```powershell
gcloud projects add-iam-policy-binding $P --member "serviceAccount:$DEPLOYER" --role roles/run.developer --condition None
```
```powershell
gcloud iam service-accounts add-iam-policy-binding "resume-screener@$P.iam.gserviceaccount.com" --member "serviceAccount:$DEPLOYER" --role roles/iam.serviceAccountUser --project $P
```
```powershell
gcloud secrets add-iam-policy-binding database-url --member "serviceAccount:$DEPLOYER" --role roles/secretmanager.secretAccessor --project $P
```

| Role | Why |
|---|---|
| `artifactregistry.writer` | push the image |
| `run.developer` | create new Cloud Run revisions |
| `iam.serviceAccountUser` on `resume-screener` | the new revision runs as `resume-screener`, so the deployer must be allowed to "act as" it |
| `secretmanager.secretAccessor` on `database-url` only | run migrations against Supabase |

### 5. Create the identity pool and the GitHub provider

```powershell
gcloud iam workload-identity-pools create github --location global --display-name "GitHub Actions" --project $P
```
```powershell
gcloud iam workload-identity-pools providers create-oidc github-provider --location global --workload-identity-pool github --display-name "GitHub" --issuer-uri "https://token.actions.githubusercontent.com" --attribute-mapping "google.subject=assertion.sub,attribute.repository=assertion.repository" --attribute-condition "assertion.repository=='$REPO'" --project $P
```

- **Pool** = a group of outside identities Google may trust.
- **Provider** = "trust tokens signed by GitHub".
- **Attribute condition** = "…but only from this one repo". Without it, any GitHub repo could try.
  It's case-sensitive, so it must be `AI-Resume-Screener` exactly as GitHub spells it.

### 6. Let workflows from this repo act as `github-deployer`

```powershell
gcloud iam service-accounts add-iam-policy-binding $DEPLOYER --role roles/iam.workloadIdentityUser --member "principalSet://iam.googleapis.com/projects/$PN/locations/global/workloadIdentityPools/github/attribute.repository/$REPO" --project $P
```

### 7. Check it

```powershell
gcloud iam workload-identity-pools providers describe github-provider --location global --workload-identity-pool github --project $P --format "value(name,state)"
```

It should print `projects/911324215433/locations/global/workloadIdentityPools/github/providers/github-provider  ACTIVE`.
IAM changes can take a few minutes to apply, so if the first run fails with `Permission denied`, wait
5 minutes and click **Re-run jobs**.

## Day to day

1. Claude (or you) pushes to `dev` → the **test** job runs. See it under the repo's **Actions** tab.
2. Open a PR `dev` → `main` → the test result shows on the PR.
3. Merge it → **test** runs again on `main`, then **deploy** ships it. Takes about 3-5 minutes.
4. The deploy log ends with the Cloud Run URL and `{"status":"ok",...}` from `/api/health/`.

To redeploy without a code change: **Actions → CI/CD → Run workflow** on `main`.

## If something goes wrong

| Symptom in the Actions log | Fix |
|---|---|
| `google-github-actions/auth` fails: `Permission 'iam.serviceAccounts.getAccessToken' denied` | Step 6 missing, or the repo name in step 5/6 has the wrong case. Wait 5 min after changes. |
| `The given credential is rejected by the attribute condition` | The repo name in step 5 doesn't match. Fix with `gcloud iam workload-identity-pools providers update-oidc github-provider ... --attribute-condition "..."` |
| `docker push` denied | Step 4, `artifactregistry.writer` |
| `Permission denied on secret` during migrate | Step 4, `secretAccessor` on `database-url` |
| `gcloud run deploy`: `iam.serviceaccounts.actAs` denied | Step 4, `serviceAccountUser` on `resume-screener` |
| Tests fail | Run `python manage.py test` locally to reproduce |

## Cost

- GitHub Actions: private repos get **2,000 free minutes/month**. One full run is about 4-5 minutes, so
  that's hundreds of deploys. ₹0 at this scale.
- Artifact Registry: every deploy adds an image (~200 MB) and the free tier is 0.5 GB. Delete old
  tags now and then (Artifact Registry → resume-screener → app), or set a **cleanup policy** there to
  keep only the 3 most recent versions.
