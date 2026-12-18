# Event setup: Gemini key, Antigravity and Cloud Run

The organizer's instruction:

> Ensure you have access to Google AI Studio (ai.studio/build) or your local Antigravity setup, along with your Gemini API key and Google Cloud account ready for Cloud Run deployment.

That is three things to have ready:

| # | Requirement | Section |
|---|---|---|
| 1 | AI Studio **or** Antigravity (one is enough) | [Step 1](#step-1-ai-studio-or-antigravity) |
| 2 | A Gemini API key | [Step 2](#step-2-gemini-api-key) |
| 3 | A Google Cloud account that can deploy to Cloud Run | [Steps 3 to 5](#step-3-google-cloud-account) |

Use the same Google account for all of them. Do steps 1 to 4 before the event, and ideally one full test deploy (step 5) too.

## Step 1: AI Studio or Antigravity

**For this project, use Antigravity to edit the code.** AI Studio Build makes React and Node.js apps, and Shadow's backend is Python, so it can't be developed there as it is. AI Studio is still where you get the API key.

### AI Studio (2 minutes)

1. Open https://ai.studio/build and sign in with your Google account.
2. Accept the terms if asked.
3. You have access if you see a box to type a prompt for a new app.

### Antigravity on Ubuntu

1. Download the Linux x64 file from https://antigravity.google/download.
2. In the folder you downloaded it to, run:

   ```bash
   tar -xzf Antigravity.tar.gz
   ```

3. Open the extracted folder and run `./Antigravity`.
4. Choose **Continue with Google** and sign in.
5. Click the **New Project** icon (a folder with a plus), then **Add Folder**. Pick this `gemini-event` folder and click **Create**.
6. Type a small request, such as "Explain what this project does". If it asks for a mode, choose **Local**. If it answers, you are ready.

## Step 2: Gemini API key

1. Open https://aistudio.google.com/apikey.
2. Click **Create API key** and pick a project. If your Google Cloud project isn't listed, import it first under **Dashboard > Projects > Import projects**.
3. Copy the key into `.env` in this folder:

   ```
   GEMINI_API_KEY=your-key-here
   ```

4. Test the app, then open http://localhost:5173:

   ```bash
   ./run.sh
   ```

A new key can take about a minute to start working. If you get a 401 error, wait and try again.

**Never share the key or commit `.env`.** It is already in `.gitignore`.

**Quota:** the free tier has small daily limits, which a live demo can use up. To raise them, click **Set up billing** next to your project at https://aistudio.google.com/projects. Google may ask for a prepayment of at least $5. The $300 Google Cloud free trial can't be spent on Gemini API calls, so ask the organizer whether they provide credits and what those cover.

## Step 3: Google Cloud account

1. Open https://console.cloud.google.com and sign in.
2. Create a project with the project picker at the top of the page. Note its **project ID**, which can differ from its name.
3. Open https://console.cloud.google.com/billing and link a billing account to the project. This needs a payment card or credits from the organizer.
4. Recommended: create a small budget alert under **Billing > Budgets & alerts**. It emails you, but it does not stop spending.

## Step 4: Google Cloud command-line tool

Install it and sign in:

```bash
sudo snap install google-cloud-cli --classic
gcloud auth login
```

Set your project and region. Replace `YOUR_PROJECT_ID`, and pick a region near the event:

```bash
export PROJECT_ID=YOUR_PROJECT_ID
export REGION=asia-south1        # Mumbai. Another example: us-central1
gcloud config set project $PROJECT_ID
gcloud config set run/region $REGION
```

Turn on the services Cloud Run needs:

```bash
gcloud services enable run.googleapis.com cloudbuild.googleapis.com \
  artifactregistry.googleapis.com secretmanager.googleapis.com compute.googleapis.com
```

Allow Google's default service account to build the app:

```bash
export SA=$(gcloud projects describe $PROJECT_ID --format='value(projectNumber)')-compute@developer.gserviceaccount.com

gcloud projects add-iam-policy-binding $PROJECT_ID \
  --member="serviceAccount:$SA" --role=roles/run.builder
```

This permission can take a couple of minutes to take effect.

If you open a new terminal later, run the three `export` lines again.

## Step 5: Deploy Shadow to Cloud Run

Run everything in this section from the `gemini-event` folder.

### 5a. Deployment files (already in the repo)

You don't need to create anything. The repo already has:

- [Dockerfile](Dockerfile): builds the frontend, installs the backend and ffmpeg, and copies in the four demo procedures from `backend/data/procedures`.
- [.gcloudignore](.gcloudignore) and [.dockerignore](.dockerignore): keep `.env`, coaching sessions, `videos/`, `deck/` and installed packages out of the upload.

If you add a new procedure locally and want it in the deployed app, commit its folder under `backend/data/procedures` and deploy again.

### 5b. Store the API key as a secret (once)

This reads the key from `.env` without showing it:

```bash
sed -n 's/^GEMINI_API_KEY=//p' .env | tr -d '"\n' | \
  gcloud secrets create gemini-api-key --data-file=-

gcloud secrets add-iam-policy-binding gemini-api-key \
  --member="serviceAccount:$SA" --role=roles/secretmanager.secretAccessor
```

### 5c. Deploy

```bash
gcloud run deploy shadow --source . --region $REGION \
  --allow-unauthenticated \
  --set-secrets GEMINI_API_KEY=gemini-api-key:1 \
  --set-env-vars CAPTURE_FALLBACK_MODEL=gemini-3.5-flash \
  --memory 2Gi --no-cpu-throttling \
  --min-instances 1 --max-instances 1
```

Answer **Y** if it offers to create an Artifact Registry repository. At the end it prints a **Service URL** starting with `https://`. Run the same command again whenever you change the code.

Keep these settings, because the app depends on them:

- `--max-instances 1`: procedures and reports are saved as files inside one running copy. A second copy would not see them.
- `--no-cpu-throttling`: Gemini reads an uploaded video after the upload request has finished. Without this, that work can stall.
- `--min-instances 1`: keeps the app running between visitors. It also means you pay while it is idle.

### 5d. Check it

1. Open `https://YOUR-SERVICE-URL/api/health`. It should show `"ok":true` and `"api_key_set":true`.
2. Open the Service URL in Chrome. The library should list the four demo procedures: breadboard LED, ferrule crimping, pour-over coffee and bike inner tube.
3. Optional: upload `videos/breadboard-led.mp4` to check that Gemini can read a new video. This uses some quota.
4. Start a coaching session and allow the camera and microphone. This also works on a phone, because Cloud Run uses `https`.

## Know before the demo

- **Uploads must be under 32 MB.** This is a Cloud Run limit for this kind of server. `breadboard-led.mp4` (3.4 MB) and `ferrule-crimping.mp4` (8.1 MB) fit. `bike-inner-tube.mp4` and `pour-over-coffee.mp4` are too big unless you compress them.
- **The four demo procedures always come back.** They are built into the app, so every restart or redeploy starts with them as they are in the repo.
- **Everything else can disappear.** Cloud Run can restart the app at any time, and every redeploy restarts it. That erases coaching reports, new uploads and any edits to the demo procedures. Make lasting edits locally, commit them and deploy again, and don't redeploy just before presenting.
- **The expert video player may not play the coffee and bike videos** in the editor, because they are over Cloud Run's 32 MB response limit. Coaching doesn't use those videos, only the reference pictures, so it is unaffected.
- **Anyone with the link can use your Gemini quota,** and can see or delete what is saved. The app has no login, so share the link only with the people who need it.
- **Have a backup.** Keep `./run.sh` working on your laptop in case the venue network or Cloud Run has trouble.

## After the event

Delete the service to stop its charges and take the link offline:

```bash
gcloud run services delete shadow --region $REGION
```

## If something fails

| Problem | Fix |
|---|---|
| `PERMISSION_DENIED` during the build | Wait a few minutes after step 4, then deploy again. Check that billing is linked. |
| Permission denied on the secret | Run the second command in 5b again, then redeploy. |
| `SA`, `REGION` or `PROJECT_ID` is empty | Run the three `export` lines in step 4 again. |
| The organization blocks public access | Work and college accounts often do this. Use a project on a personal Google account. |
| The container failed to start | Run `gcloud run services logs read shadow --region $REGION` and read the last lines. |
| 429 or "Quota exceeded" | The Gemini daily limit is used up. Set up billing (step 2). |
| 413 error on upload | The video is over 32 MB. Use a smaller one. |
| The four demo procedures are missing | Check that `backend/data/procedures` is in the repo and not listed in `.gcloudignore`, then deploy again. |

## Ready checklist

- [ ] I can open ai.studio/build, or Antigravity opens this project
- [ ] `./run.sh` works with my Gemini key
- [ ] My Google Cloud project has billing linked
- [ ] `gcloud auth list` shows my account
- [ ] I did one test deploy and opened the link on my phone
- [ ] The deployed app lists the four demo procedures

## Official pages

- [Gemini API keys](https://aistudio.google.com/docs/api-key) and [Gemini billing](https://aistudio.google.com/docs/billing)
- [AI Studio Build mode](https://aistudio.google.com/docs/aistudio-build-mode)
- [Antigravity: get started](https://antigravity.google/docs/get-started)
- [Install the gcloud command-line tool](https://docs.cloud.google.com/sdk/docs/install-sdk)
- [Deploy to Cloud Run from source](https://docs.cloud.google.com/run/docs/deploying-source-code)
- [Cloud Run secrets](https://docs.cloud.google.com/run/docs/configuring/services/secrets), [billing settings](https://docs.cloud.google.com/run/docs/configuring/billing-settings) and [limits](https://docs.cloud.google.com/run/quotas)
