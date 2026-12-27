# Istanbul Apartments — Free 4× Daily Instagram & Facebook Carousel Auto-Poster

100% free Python + GitHub Actions pipeline that:
1. Scrapes active Istanbul furnished apartments and downloads **up to 20 full-resolution photos** per listing.
2. Automatically normalizes every photo to a uniform social-media aspect ratio (**`1:1` 1080×1080** or **`4:5` 1080×1350**) and optimizes JPEGs well below Meta's 8 MB limit.
3. Applies automatic price markup:
   - Price `< 100`: **+20%**
   - Price `>= 100`: **+15%**
4. Generates clean, **brand-neutral Arabic captions & hashtags** with **zero links or mentions of the original website or company**.
5. Publishes **4 times a day** (**9:30 AM, 1:00 PM, 6:00 PM, 10:00 PM Türkiye time**) as up-to-20-image carousels on **Instagram** and multi-photo posts on **Facebook Page** using the free official Meta Graph API.

---

## Cost Breakdown: \$0 / month
- **Scraping & image processing**: Python + Pillow (open source, free).
- **Scheduling**: GitHub Actions (free tier).
- **Image hosting for Instagram**: Free GitHub raw URLs (`raw.githubusercontent.com`) when the repo is public (your secrets stay 100% encrypted & private).
- **Publishing**: Official Meta Graph API (100% free).

> **Note on Instagram 20-image carousels:** The publisher submits up to **20 images** per carousel. If your Meta app/account tier still enforces the older 10-image Graph API cap, it automatically falls back to 10 images so the post never fails. Facebook Pages always receive up to 20 photos via direct upload.

---

## Setup Guide (10 Minutes, Completely Free)

### Step 1: Prerequisites
- A **Facebook Page** you manage.
- An **Instagram Business or Creator** account linked to that Facebook Page (*Facebook Page Settings → Linked Accounts → Instagram*).
- Keep this GitHub repository **Public** so Instagram's servers can fetch the cropped JPEGs from `raw.githubusercontent.com` for free (GitHub Secrets are always encrypted and never exposed).

### Step 2: Create a Free Meta App & Get Credentials
1. Go to [Meta for Developers](https://developers.facebook.com/apps/) → **Create App**:
   - Choose **Manage everything on your Page** (or **Other → Business**).
   - *(Important: Do **not** choose "Consumer" — Page & Instagram publishing permissions are only available on Business apps.)*
2. Enable the permissions inside your App Dashboard **before** opening Graph API Explorer:
   - In the left sidebar, click **Use cases** → **Customize** on **Manage everything on your Page** (or **Add Product → Facebook Login for Business / Instagram**).
   - Click **Add** next to:
     - `pages_show_list`
     - `pages_read_engagement`
     - `pages_manage_posts`
     - `instagram_basic`
     - `instagram_content_publish`
3. Open **Graph API Explorer** (`developers.facebook.com/tools/explorer/`):
   - In the right sidebar under **Meta App**, select **your app** (not the default Graph API Explorer app).
   - Under **Permissions → Add a Permission**, select the 5 permissions above (`pages_manage_posts` is under **Events Groups Pages**).
   - Click **Generate Access Token** and approve access to your Facebook Page and linked Instagram account.
4. Run `GET me/accounts?fields=id,name,access_token,instagram_business_account`:
   - `id` → **`FB_PAGE_ID`**
   - `instagram_business_account.id` → **`IG_USER_ID`**
5. Exchange your short-lived user token for a 60-day token, then call `GET me/accounts?access_token=LONG_LIVED_USER_TOKEN` — the returned Page `access_token` **never expires** → save it as **`META_ACCESS_TOKEN`**.

### Step 3: Add GitHub Secrets
In **Settings → Secrets and variables → Actions → Secrets**, add:
- `META_ACCESS_TOKEN`
- `FB_PAGE_ID`
- `IG_USER_ID`

### Step 4: Optional Customization (Repository Variables)
In **Settings → Secrets and variables → Actions → Variables**:
- `POST_CTA`: Custom call-to-action line (default: `📩 Send us a DM for availability, dates & booking!`)
- `ASPECT_RATIO`: `1:1` (default, 1080×1080) or `4:5` (1080×1350)
- `MAX_IMAGES`: `20` (default)
- `MODEL_TYPE`: `short_term` or `long_term`
- `CITY_FILTER`: e.g. `Beyoğlu,Şişli,Beşiktaş`
- `PLATFORMS`: `instagram,facebook`

### Step 5: Test & Go Live (Right in GitHub — No Local Setup Needed)
1. Open your repository's **Actions** tab on GitHub (`github.com/MoayadShalish/istanbul-apartments-autoposter/actions`).
2. Click **Auto-Post Istanbul Apartments (4x Daily)** in the left sidebar.
3. Click **Run workflow** (on the right):
   - **Safe preview test:** Leave **Preview post and process images without publishing (`dry_run`)** checked (`true`) and click **Run workflow**. Click the run after ~30 seconds to view the generated Arabic caption and processed images in the logs.
   - **Publish a real test post:** Click **Run workflow** again, **uncheck** `dry_run` (`false`), and click **Run workflow** — it will publish immediately to your Facebook Page and Instagram!
4. Once verified, you can rely on GitHub's built-in schedule, **or** for exact-to-the-minute reliability (since GitHub Actions' built-in `schedule` cron frequently delays or drops jobs), add a free **cron-job.org** trigger below.

### Step 6 (Recommended): Exact-to-the-Minute Free Scheduling via `cron-job.org`
GitHub Actions' built-in `schedule` event is best-effort and can run hours late or skip runs, while `workflow_dispatch` starts within seconds. You can trigger `workflow_dispatch` on the **exact minute** for **\$0/month**:
1. Create a fine-grained GitHub token at `https://github.com/settings/personal-access-tokens/new`:
   - **Repository access:** Only select `istanbul-apartments-autoposter`
   - **Repository permissions → Actions:** `Read and write`
   - Generate and copy the token (`github_pat_...`).
2. Create a free account at `https://cron-job.org` (no credit card required).
3. Create **4 cronjobs** (or 1 cronjob with 4 custom times) in timezone **`Europe/Istanbul`** for **`09:30`**, **`13:00`**, **`18:00`**, and **`22:00`**:
   - **URL:** `https://api.github.com/repos/MoayadShalish/istanbul-apartments-autoposter/actions/workflows/autopost.yml/dispatches`
   - **Request method (Advanced tab):** `POST`
   - **Headers:**
     - `Accept`: `application/vnd.github+json`
     - `Authorization`: `Bearer YOUR_GITHUB_PAT`
     - `X-GitHub-Api-Version`: `2022-11-28`
     - `Content-Type`: `application/json`
   - **Request body:** `{"ref":"main"}`
   *(Duplicate-post protection via `data/slots.json` automatically prevents double-posting if GitHub's built-in cron fires later for the same slot.)*

### Optional: Run on Your Own Computer (Terminal / PowerShell)
Only needed if you want to test on your own PC instead of GitHub:
```bash
git clone https://github.com/MoayadShalish/istanbul-apartments-autoposter.git
cd istanbul-apartments-autoposter
pip install -r requirements.txt
python3 main.py --dry-run
```
