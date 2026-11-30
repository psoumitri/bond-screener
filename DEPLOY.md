# Deploying the bond screener on Google Cloud Run

Cloud Run runs the app from the `Dockerfile` in this repo. No API keys or
secrets are needed. Personal use should stay inside Cloud Run's free tier
(2 million requests, 180,000 vCPU-seconds and 360,000 GiB-seconds a month),
but **a billing account must be attached to the project** even to use the
free tier — set a budget alert so nothing surprises you.

## 0. Prerequisites

- A Google account and the [Google Cloud CLI (`gcloud`)](https://cloud.google.com/sdk/docs/install)
  installed on your machine.
- Pick a project id, e.g. `soumitri-screeners`, and a region close to you:
  `europe-west2` (London).

## 1. One-time Google Cloud setup

```bash
gcloud auth login
gcloud projects create soumitri-screeners --name="Screeners"
gcloud config set project soumitri-screeners

# Link a billing account (find its id with: gcloud billing accounts list)
gcloud billing projects link soumitri-screeners \
  --billing-account=BILLING_ACCOUNT_ID

# Enable the APIs Cloud Run needs
gcloud services enable run.googleapis.com \
  artifactregistry.googleapis.com cloudbuild.googleapis.com

# A place to store the built container images
gcloud artifacts repositories create screeners \
  --repository-format=docker --location=europe-west2
```

## 2. Deploy the bond screener

From this repo's root:

```bash
# Build the image (uses the Dockerfile here)
gcloud builds submit \
  --tag europe-west2-docker.pkg.dev/soumitri-screeners/screeners/bond-screener .

# Deploy it (2 GiB RAM: the FINRA tab holds ~300k bonds in memory;
# 300s timeout: the first FINRA fetch takes ~15s)
gcloud run deploy bond-screener \
  --image europe-west2-docker.pkg.dev/soumitri-screeners/screeners/bond-screener \
  --region europe-west2 \
  --port 8080 \
  --allow-unauthenticated \
  --memory 2Gi --cpu 1 \
  --timeout 300 \
  --min-instances 0 --max-instances 2
```

`gcloud` prints the service URL, e.g.
`https://bond-screener-xxxxxxxxxx-ew.a.run.app`. That is the live app.
`--min-instances 0` means it scales to zero when idle (free), with a
cold start of roughly 10–30 seconds on the next visit.

## 3. Updating the app

After pushing new code to `main`, re-run the two commands in step 2.
(For automatic deploys on every push, add a Cloud Build trigger linked
to this repo — `gcloud builds triggers create github` — and point it at
the same build + deploy steps.)

## 4. If it does not start

```bash
gcloud run services logs read bond-screener --region europe-west2 --limit 50
```

Common causes: the image failed to build (see the `gcloud builds submit`
output), or the container ran out of memory (raise `--memory`).
