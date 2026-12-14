# Naukri-Autoapply-Bot

> Automation that applies to jobs on Naukri.com automatically for faster job hunting. Uses **Selenium** for browser automation and **BeautifulSoup** for parsing job listings.

## 📋 Features

- ✅ Automatically logs in to Naukri.com
- ✅ **Multi-tab parallel search** — Opens each keyword category in its own browser tab simultaneously
- ✅ Searches for jobs by keywords and location (updated for 2026 Naukri redesign)
- ✅ Visits job listings and clicks "Apply" / "Apply on company site"
- ✅ Handles custom first/last name fields and "Submit and Apply" flow
- ✅ Detects daily application quota limits
- ✅ Saves results (passed/failed) to a CSV file
- ✅ Uses **Microsoft Edge** browser
- ✅ Uses `webdriver-manager` for automatic driver download (no manual setup!)

## 🚀 How Multi-Tab Parallel Search Works

Instead of processing each keyword one-by-one (slow), the bot **opens every keyword search page in its own browser tab simultaneously**:

```
Keyword: "python developer"  → Tab 1 (Page 1) + Tab 2 (Page 2)
Keyword: "data analyst"     → Tab 3 (Page 1) + Tab 4 (Page 2)
Keyword: "software engineer" → Tab 5 (Page 1) + Tab 6 (Page 2)
...all open at the same time!
```

**Benefits:**
- ⚡ **Much faster** — all keyword searches load in parallel instead of waiting sequentially
- 📊 **More jobs found** — each keyword gets equal attention
- 🔄 **Smart deduplication** — duplicate job links across keywords are automatically removed before applying

## 🚀 Quick Start

### Prerequisites
- **Python 3.7+** installed on your system
- **Microsoft Edge** browser installed
- A valid **Naukri.com** account

### 1. Clone the repository

```bash
git clone https://github.com/lordzohar/Naukri-autoapply-bot.git
cd Naukri-autoapply-bot
```

### 2. Install dependencies

It's recommended to use a virtual environment:

```bash
# Create a virtual environment (optional but recommended)
python -m venv venv

# Activate it:
# On Windows:
venv\Scripts\activate
# On macOS/Linux:
source venv/bin/activate

# Install required packages
pip install -r requirements.txt
```

### 3. Configure your credentials

```bash
# Copy the example environment file
copy .env.example .env
```

Then edit **`.env`** (⚠️ NEVER commit this file) with your details:

```ini
# Your Naukri.com login credentials
NAUKRI_EMAIL=your_email@example.com
NAUKRI_PASSWORD=your_password

# Your personal details
FIRSTNAME=YourFirstName
LASTNAME=YourLastName

# Job search keywords (comma-separated)
KEYWORDS=python developer, data analyst, software engineer

# Location (leave empty for all locations, or specify a city like "bangalore", "mumbai", "remote")
LOCATION=bangalore

# Number of search result pages to scrape per keyword (default: 2)
PAGES_PER_KEYWORD=2

# Maximum applications per run (Naukri allows ~100/day)
MAX_APPLICATIONS=50
```

### 4. Run the bot

```bash
python Naukri-Edge.py
```

> **Note:** The script uses `webdriver-manager` to automatically download the correct EdgeDriver. No manual driver setup needed!

### 5. Check results

After running, results are saved to **`naukriapplied.csv`** with two columns:
- `passed` — URLs of jobs successfully applied to
- `failed` — URLs where the apply attempt failed

## 📤 ApplyArc Sync (daily tracker upload)

Every run's results (`naukri_results.csv`) can be pushed to [ApplyArc](https://applyarc.io) in its CSV import format:

```
company,title,stage,applied_at,source,salary,url,company_domain,notes
Accenture Solutions Pvt Ltd,DevOps Engineer,applied,2026-12-12,Naukri,,https://www.naukri.com/job-listings-...,,"Applied on Naukri; Location: Bengaluru; Exp: 7-12 yrs"
```

| Bot status | ApplyArc stage | Note added |
|---|---|---|
| applied, already, unconfirmed | `applied` | unconfirmed → "verify in Naukri applies" |
| manual, external, error | `saved` | what you still need to do |
| not_found | `closed` | listing removed |

Company, title, location and experience are parsed from the Naukri URL. Only jobs **not uploaded before**, or whose stage moved forward (saved → applied), are sent. State lives in `applyarc/uploaded_state.json`.

ApplyArc has no public API, so the upload drives its web **Import CSV** page with Playwright. The one-time login runs in a normal (non-automated) browser window, because Google blocks sign-in from automated browsers; the upload reuses that browser profile (`applyarc/browser-profile/`).

### One-time setup
```bash
pip install -r requirements.txt
playwright install --with-deps chromium
python applyarc_sync.py --login      # normal browser opens, log in (Google OK), close it, press Enter
python applyarc_sync.py --dry-run    # check applyarc/applyarc_import_YYYYMMDD.csv
```
In `.env` set `APPLYARC_IMPORT_URL` to the ApplyArc page that has the Import button and `APPLYARC_SYNC=true`.
Run once with `APPLYARC_HEADLESS=false` to watch it; if it clicks the wrong thing, set the `APPLYARC_SEL_*` selectors.

### Commands
| Command | What it does |
|---|---|
| `python Naukri-Edge.py` | apply, then sync (when `APPLYARC_SYNC=true`) |
| `python Naukri-Edge.py --no-sync` | apply only |
| `python applyarc_sync.py` | sync only |
| `python applyarc_sync.py --full` | resend every job in the lookback window |

### Schedule it daily

**Windows Task Scheduler (recommended – starts WSL itself):**
```powershell
$a = New-ScheduledTaskAction -Execute "wsl.exe" -Argument "-d Ubuntu -- /home/<user>/naukri-autoapply-bot/run_daily.sh"
$t = New-ScheduledTaskTrigger -Daily -At 9:00AM
$s = New-ScheduledTaskSettingsSet -StartWhenAvailable -WakeToRun
Register-ScheduledTask -TaskName "Naukri Bot + ApplyArc" -Action $a -Trigger $t -Settings $s
Start-ScheduledTask -TaskName "Naukri Bot + ApplyArc"     # test now
```
If you use Windows Edge (`REMOTE_DRIVER_URL`), add a second action before it that starts `C:\tools\msedgedriver.exe --port=9515`.

**cron inside WSL (only runs while WSL is up):**
```bash
sudo service cron start
crontab -e
0 9 * * * /home/<user>/naukri-autoapply-bot/run_daily.sh
```
`run_daily.sh` runs the bot, then the sync, and logs to `logs/daily_YYYYMMDD.log`.

### Stats
```bash
echo 'source ~/Naukri-autoapply-bot/nstats.sh' >> ~/.bashrc && source ~/.bashrc
nstats              # today
nstats 2026-12-13   # any day
```
Shows today / last-7-days counts per status, applied jobs by minimum experience, ApplyArc upload totals, key lines of the last run log and the Windows scheduled task result.

### Troubleshooting
| Issue | Fix |
|---|---|
| `ApplyArc login expired` | `python applyarc_sync.py --login` |
| Google: "This browser or app may not be secure" | install Google Chrome in WSL (`sudo apt install ./google-chrome-stable_current_amd64.deb`) or set `APPLYARC_BROWSER`, then `--login` again |
| `upload failed` / Import not found | run `python applyarc_sync.py --inspect`, click to the Import dialog, then set `APPLYARC_STEPS` from `applyarc/inspect_*.txt` |
| Duplicates in ApplyArc | set `APPLYARC_UPLOAD_STAGE_CHANGES=false` |
| Sync failed | the bot run is not affected; rerun `python applyarc_sync.py` |

## 🔧 2026 Naukri.com Update

The bot has been updated to work with Naukri.com's 2026 redesign. Key changes:

| Old (original script) | New (updated) |
|----------------------|---------------|
| Job cards: `article.jobTuple.bgWhite.br4.mb-8` | Job cards: `div.srp-jobtuple-wrapper > div.cust-job-tuple` |
| Title links: `a.title.fw500.ellipsis` | Title links: `a.title` (inside `h2`) |
| Search URL: `/{keyword}-{page}` | Search URL: `/{keyword}-jobs` or `/{keyword}-jobs-in-{location}` |
| Apply button: `//*[text()='Apply']` | Apply button: `//button[contains(text(),'Apply on company site')]` |
| Page structure: `article` tags | Page structure: React/Next.js app using `div` with hashed CSS classes |

## 📁 Project Structure

```
Naukri-autoapply-bot/
├── .env.example          # Example environment configuration (copy to .env)
├── .gitignore            # Files to exclude from git
├── requirements.txt      # Python dependencies
├── README.md             # This file
├── Naukri-Edge.py        # Main bot script for Microsoft Edge browser
├── applyarc_sync.py      # Converts results and uploads them to ApplyArc
├── run_daily.sh          # Daily runner: bot + ApplyArc sync (cron / Task Scheduler)
├── Naukri autoapply jobs.ipynb  # Jupyter Notebook version (legacy)
└── naukriapplied.csv     # Output: applied/failed job links (auto-generated)
```

## 🔧 Troubleshooting

| Issue | Solution |
|-------|----------|
| `ModuleNotFoundError` | Run `pip install -r requirements.txt` |
| Browser driver not found | `webdriver-manager` handles this automatically. Ensure you're connected to the internet on first run. |
| Login failed | Double-check your `NAUKRI_EMAIL` and `NAUKRI_PASSWORD` in `.env` |
| No jobs found | Try broader keywords or remove the location filter |
| "Daily quota expired" | Naukri limits daily applications. Try again the next day. |
| Script too fast/slow | Adjust the `time.sleep()` values in the script if needed |
| "Apply on company site" opens external site | This is expected — many Naukri jobs now redirect to company career pages |

## ⚠️ Disclaimer

- Use this bot responsibly and in accordance with Naukri.com's Terms of Service
- The bot mimics human behavior but excessive automation may lead to account restrictions
- This project is for educational purposes

## 🔗 Original Repository

[github.com/lordzohar/Naukri-autoapply-bot](https://github.com/lordzohar/Naukri-autoapply-bot)