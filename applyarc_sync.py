"""
ApplyArc sync - pushes Naukri bot results into the ApplyArc job tracker.
=========================================================================
Reads RESULTS_FILE (timestamp,status,job_url) written by Naukri-Edge.py,
collapses it to one row per job, converts it to ApplyArc's CSV import format:

    company,title,stage,applied_at,source,salary,url,company_domain,notes

and uploads only new jobs (or jobs whose stage moved forward) through the
ApplyArc web import page with Playwright. ApplyArc has no public API.

Usage:
    python applyarc_sync.py --login     # one time: log in to ApplyArc in a normal browser window
    python applyarc_sync.py --dry-run   # build today's CSV only
    python applyarc_sync.py             # build CSV + upload
    python applyarc_sync.py --full      # ignore state, include every job in the window
    python applyarc_sync.py --inspect   # list page controls to find the Import button

Naukri-Edge.py calls run() automatically at the end of each run when
APPLYARC_SYNC=true in .env.
"""
import argparse
import collections
import csv
import datetime as dt
import json
import logging
import os
import re
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()
logger = logging.getLogger("applyarc_sync")

# ------------------------------------------------------------
# Configuration (.env)
# ------------------------------------------------------------
RESULTS_FILE = os.getenv('RESULTS_FILE', 'naukri_results.csv')
APPLYARC_DIR = Path(os.getenv('APPLYARC_DIR', 'applyarc'))
APPLYARC_IMPORT_URL = os.getenv('APPLYARC_IMPORT_URL', 'https://applyarc.io/dashboard')
APPLYARC_LOOKBACK_DAYS = int(os.getenv('APPLYARC_LOOKBACK_DAYS', '15'))
APPLYARC_UPLOAD_STAGE_CHANGES = os.getenv('APPLYARC_UPLOAD_STAGE_CHANGES', 'true').lower() in ('1', 'true', 'yes')
APPLYARC_HEADLESS = os.getenv('APPLYARC_HEADLESS', 'true').lower() in ('1', 'true', 'yes')
SELECTORS = {
    "open_import": os.getenv('APPLYARC_SEL_OPEN_IMPORT',
                             "button:has-text('Import'), a:has-text('Import'), "
                             "[role=menuitem]:has-text('Import'), [role=button]:has-text('Import')"),
    "file_input": os.getenv('APPLYARC_SEL_FILE_INPUT', 'input[type=file]'),
    "confirm": os.getenv('APPLYARC_SEL_CONFIRM',
                         "button:has-text('Import'), button:has-text('Upload'), button:has-text('Confirm')"),
    # must NOT match review text like "what will be imported"
    "success": os.getenv('APPLYARC_SEL_SUCCESS',
                         r'text=/\d+\s+applications?\s+(were\s+|have been\s+)?(imported|added)|'
                         r'imported\s+\d+|import(ed)?\s+(complete|successful)|successfully imported/i'),
}
# Import is a wizard (attach -> Import -> review/map -> confirm). These button labels move it forward.
WIZARD_BUTTONS = os.getenv('APPLYARC_WIZARD_BUTTONS',
                           r'^\s*(import|next|continue|review|confirm|finish|done|save|upload|start import|import \d+.*)\b')
WIZARD_SKIP = r'^\s*(cancel|back|close|previous|remove|delete|download|export|template|×|x)\b'
# The button that actually commits the import (ApplyArc: "Import 11 applications")
WIZARD_FINAL = os.getenv('APPLYARC_WIZARD_FINAL', r'^\s*(import\s+\d+|confirm import|start import|finish import)')
WIZARD_MAX_STEPS = int(os.getenv('APPLYARC_WIZARD_MAX_STEPS', '8'))
# Optional clicks before the file input appears, separated by ';'
# e.g. APPLYARC_STEPS=text=Applications;button:has-text('More');text=Import CSV
APPLYARC_STEPS = [x.strip() for x in os.getenv('APPLYARC_STEPS', '').split(';') if x.strip()]
# Pages tried, in order, when no steps are set and the Import button is not on APPLYARC_IMPORT_URL
FALLBACK_PATHS = ['/app/applications', '/app/import', '/app/applications/import', '/app/new', '/app/settings', '/app/dashboard']
# Controls that open the OS file picker when there is no plain <input type=file>
FILE_TRIGGER = os.getenv('APPLYARC_SEL_FILE_TRIGGER', r'choose|browse|select (a )?file|upload|drag|drop|\.csv|csv file')
APPLYARC_BROWSER = os.getenv('APPLYARC_BROWSER', '').strip()  # optional path to google-chrome / chromium
STATE_FILE = APPLYARC_DIR / 'uploaded_state.json'
PROFILE_DIR = APPLYARC_DIR / 'browser-profile'   # login cookies live here (git-ignored)

STATUS_PRIORITY = {"applied": 0, "already": 1, "unconfirmed": 2, "manual": 3,
                   "external": 4, "error": 5, "not_found": 6}
STAGE = {"applied": "applied", "already": "applied", "unconfirmed": "applied",
         "manual": "saved", "external": "saved", "error": "saved", "not_found": "closed"}
STAGE_RANK = {"saved": 0, "applied": 1, "closed": 2}
NOTE = {
    "applied": "Applied on Naukri",
    "already": "Already applied earlier on Naukri",
    "unconfirmed": "Apply attempted on Naukri, confirmation not received - verify in Naukri applies",
    "manual": "Needs manual apply on Naukri (questionnaire/extra fields)",
    "external": "Redirects to company careers site - apply there",
    "error": "Apply attempt errored - retry",
    "not_found": "Listing no longer available on Naukri",
}
HEADER = ["company", "title", "stage", "applied_at", "source", "salary",
          "url", "company_domain", "notes"]

# ------------------------------------------------- Naukri URL -> company/title
CITIES = set("""hyderabad secunderabad bengaluru bangalore chennai pune mumbai navi thane kolkata
noida gurugram gurgaon delhi new ncr ahmedabad kochi cochin coimbatore trivandrum thiruvananthapuram
mysuru mysore jaipur indore chandigarh mohali bhubaneswar nagpur vadodara visakhapatnam vizag
vijayawada lucknow surat goa mangaluru mangalore remote hybrid all areas india kerala madurai nashik
ghaziabad faridabad greater panchkula dehradun bhopal ranchi patna guwahati raipur tirupati warangal
hubli dharwad belgaum belagavi salem tiruchirappalli trichy pondicherry puducherry gandhinagar rajkot
ludhiana amritsar kanpur agra jamshedpur durgapur siliguri kozhikode calicut thrissur kollam vellore
hosur manesar sonipat bhiwadi""".split())
STRICT = set("""engineer engineers engineering architect architects architecture lead leads manager
managers management devops devsecops sre mlops finops aiops gitops specialist consultant developer
developers administrator admin analyst head director senior sr principal staff platform aws azure gcp
kubernetes k8s eks aks gke gitlab github jenkins ci cd cicd openshift harness terraform ansible docker
java python golang sap basis hana practice policy pipeline pipelines i ii iii iv vi l1 l2 l3 l4 full
stack fde security reliability site infra infrastructure automation release build observability
monitoring linux sysops iac hiring urgent urgently immediate joiner joiners only for with and or years
yrs exp experience to plus expert professional ops dev sde sdet qa test testing backend frontend kafka
splunk datadog vp avp associate junior jr cloud is mss people tech""".split())
GENERIC = set("""pvt ltd limited private solutions solution services service technologies technology
india inc llp global systems system consulting consultants software it labs group corporation corp
company co international infotech infosystems digital""".split())
FIX = {"aws": "AWS", "gcp": "GCP", "sre": "SRE", "sr": "Sr", "ii": "II", "iii": "III", "iv": "IV",
       "vi": "VI", "ci": "CI", "cd": "CD", "iac": "IaC", "sap": "SAP", "sql": "SQL", "dba": "DBA",
       "k8s": "K8s", "devops": "DevOps", "devsecops": "DevSecOps", "mlops": "MLOps",
       "finops": "FinOps", "vp": "VP", "it": "IT", "pvt": "Pvt", "ltd": "Ltd", "llp": "LLP",
       "tcs": "TCS", "ibm": "IBM", "hcl": "HCL", "ltimindtree": "LTIMindtree", "ey": "EY",
       "pwc": "PwC", "kpmg": "KPMG", "dxc": "DXC", "ntt": "NTT", "cgi": "CGI", "ust": "UST",
       "ncr": "NCR"}


def cap(s):
    return " ".join(FIX.get(w, w.capitalize()) for w in s.split())


def split_slug(url):
    slug = url.split("/job-listings-", 1)[-1].split("?")[0]
    m = re.match(r"(.*)-(\d+)-to-(\d+)-years-(\d+)$", slug)
    if m:
        body, exp = m.group(1), f"{m.group(2)}-{m.group(3)} yrs"
    else:
        body, exp = re.sub(r"-\d{9,}$", "", slug), ""
    t = body.split("-")
    locs = []
    while t and t[-1] in CITIES:
        locs.insert(0, t.pop())
    return t, locs, exp


class UrlParser:
    def __init__(self, urls):
        self.suf = collections.Counter()
        for u in urls:
            t, _, _ = split_slug(u)
            for k in range(1, min(7, len(t)) + 1):
                self.suf[tuple(t[-k:])] += 1

    def parse(self, url):
        t, locs, exp = split_slug(url)
        if not t:
            return "Unknown", "Unknown", "", exp
        k = 0
        while k < len(t) - 1 and t[-(k + 1)] not in STRICT and not re.fullmatch(r"\d+\+?", t[-(k + 1)]):
            k += 1
        if k == 0:
            k = min(2, len(t) - 1) or 1
        while k > 1:  # trim stray title words off the front of the company name
            cur, shorter = self.suf[tuple(t[-k:])], tuple(t[-(k - 1):])
            if self.suf[shorter] > cur and cur < 2 and not all(w in GENERIC for w in shorter):
                k -= 1
            else:
                break
        title, comp = " ".join(t[:len(t) - k]), " ".join(t[len(t) - k:])
        loc = " ".join(locs)
        for a, b in (("navi mumbai", "navi_mumbai"), ("new delhi", "new_delhi"),
                     ("delhi ncr", "delhi_ncr"), ("greater noida", "greater_noida"), ("all areas", "")):
            loc = loc.replace(a, b)
        loc = ", ".join(cap(x.replace("_", " ")) for x in loc.split())
        return cap(title) or "DevOps", cap(comp) or "Unknown", loc, exp


# ------------------------------------------------------------
# Build rows
# ------------------------------------------------------------
def read_results(path=None):
    path = Path(path or RESULTS_FILE)
    if not path.exists():
        return []
    with open(path, newline='', encoding='utf-8-sig') as f:
        return [r for r in csv.DictReader(f) if (r.get('job_url') or '').strip()]


def build_rows(log, lookback_days=None, today=None):
    """One ApplyArc row per job URL, keyed by URL."""
    lookback_days = APPLYARC_LOOKBACK_DAYS if lookback_days is None else lookback_days
    today = today or dt.date.today()
    by = collections.defaultdict(list)
    for r in log:
        by[r['job_url'].strip()].append(r)
    parser = UrlParser(by.keys())
    cutoff = (today - dt.timedelta(days=lookback_days)).isoformat() if lookback_days else ''
    out = {}
    for url, rs in by.items():
        if cutoff and max(r['timestamp'] for r in rs)[:10] < cutoff:
            continue
        best = min(rs, key=lambda r: (STATUS_PRIORITY.get(r['status'], 9), r['timestamp']))
        st = best['status']
        stage = STAGE.get(st, 'saved')
        first = min(r['timestamp'] for r in rs)
        title, comp, loc, exp = parser.parse(url)
        notes = [NOTE.get(st, st)]
        if loc:
            notes.append('Location: ' + loc)
        if exp:
            notes.append('Exp: ' + exp)
        out[url] = dict(company=comp, title=title, stage=stage,
                        applied_at=(best['timestamp'] if stage == 'applied' else first)[:10],
                        source='Naukri', salary='', url=url, company_domain='',
                        notes='; '.join(notes))
    return out


def load_state():
    return json.loads(STATE_FILE.read_text()) if STATE_FILE.exists() else {}


def save_state(state):
    APPLYARC_DIR.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, indent=0))


def delta(rows, state, full=False, stage_changes=None):
    """Rows not uploaded before, plus rows whose stage moved forward."""
    stage_changes = APPLYARC_UPLOAD_STAGE_CHANGES if stage_changes is None else stage_changes
    new = []
    for url, r in rows.items():
        prev = state.get(url)
        if full or prev is None:
            new.append(r)
        elif stage_changes and STAGE_RANK[r['stage']] > STAGE_RANK.get(prev, -1):
            new.append(dict(r, notes=f"Stage update ({prev} -> {r['stage']}); " + r['notes']))
    new.sort(key=lambda r: (r['applied_at'], r['company']), reverse=True)
    return new


def write_csv(rows, path=None):
    APPLYARC_DIR.mkdir(parents=True, exist_ok=True)
    path = Path(path or APPLYARC_DIR / f"applyarc_import_{dt.date.today():%Y%m%d}.csv")
    with open(path, 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=HEADER)
        w.writeheader()
        w.writerows(rows)
    return path


# ------------------------------------------------------------
# Upload (Playwright, saved ApplyArc session)
# ------------------------------------------------------------
def find_browser():
    """Real Chrome if installed (Google trusts it), else Playwright's Chromium."""
    import shutil
    if APPLYARC_BROWSER:
        return APPLYARC_BROWSER
    for name in ('google-chrome', 'google-chrome-stable', 'chromium', 'chromium-browser'):
        path = shutil.which(name)
        if path:
            return path
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        return p.chromium.executable_path


def login():
    """
    Open a NORMAL browser window (not driven by Playwright) on a dedicated profile.
    Google blocks sign-in from automated browsers ("This browser or app may not be
    secure"), so the one-time login must happen in a plain browser. The upload step
    later reuses the same profile, so it is already logged in to ApplyArc.
    """
    import subprocess
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    browser = find_browser()
    logger.info(f"Opening {browser} with profile {PROFILE_DIR}")
    proc = subprocess.Popen([browser, f'--user-data-dir={PROFILE_DIR.resolve()}',
                             '--no-first-run', '--no-default-browser-check', APPLYARC_IMPORT_URL],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    input("Log in to ApplyArc in the opened window (Google sign-in is fine), "
          "then CLOSE that browser window and press Enter here... ")
    if proc.poll() is None:
        proc.terminate()
        proc.wait(timeout=15)
    logger.info(f"ApplyArc login saved in {PROFILE_DIR}")


def _open_browser(p):
    return p.chromium.launch_persistent_context(
        str(PROFILE_DIR.resolve()),
        executable_path=find_browser(),
        headless=APPLYARC_HEADLESS,
        ignore_default_args=['--enable-automation'],
        args=['--disable-blink-features=AutomationControlled', '--no-first-run'],
        accept_downloads=True,
    )


def _goto(page, url):
    page.goto(url, wait_until='domcontentloaded')
    try:
        page.wait_for_load_state('networkidle', timeout=15000)
    except Exception:
        pass
    if re.search(r'login|signin|sign-in|accounts\.google', page.url, re.I):
        raise RuntimeError("ApplyArc login expired. Run: python applyarc_sync.py --login")
    for txt in ('Decline', 'Accept', 'Got it'):      # cookie banner
        btn = page.locator(f"button:has-text('{txt}')")
        if btn.count() and btn.first.is_visible():
            btn.first.click()
            break


def _has_file_input(page):
    return page.locator(SELECTORS['file_input']).count() > 0


def _click_visible(page, selector, timeout=5000):
    """Click the first VISIBLE match of selector. Returns its element handle, or None."""
    loc = page.locator(selector)
    deadline = dt.datetime.now() + dt.timedelta(milliseconds=timeout)
    while dt.datetime.now() < deadline:
        for i in range(loc.count()):
            el = loc.nth(i)
            try:
                if el.is_visible() and el.is_enabled():
                    handle = el.element_handle()
                    el.click(timeout=5000)
                    page.wait_for_timeout(1500)
                    return handle
            except Exception:
                continue
        page.wait_for_timeout(500)
    return None


def _wait_file_input(page, timeout=8000):
    try:
        page.wait_for_load_state('networkidle', timeout=timeout)
    except Exception:
        pass
    try:
        page.locator(SELECTORS['file_input']).first.wait_for(state='attached', timeout=timeout)
        return True
    except Exception:
        return False


def _attach(page, csv_path):
    """Attach the CSV: plain file input, or a Choose file / drop-zone control that opens the picker."""
    if _has_file_input(page):
        page.locator(SELECTORS['file_input']).last.set_input_files(str(csv_path))
        return True
    loc = page.locator("button, [role=button], label, a, div[class*=drop], div[class*=upload]")
    for i in range(loc.count()):
        el = loc.nth(i)
        try:
            if not el.is_visible():
                continue
            text = (el.inner_text() or '').strip()
            if not re.search(FILE_TRIGGER, text, re.I):
                continue
            with page.expect_file_chooser(timeout=5000) as fc:
                el.click()
            fc.value.set_files(str(csv_path))
            logger.info(f"ApplyArc: attached file via '{text[:40]}'")
            return True
        except Exception:
            continue
    return False


def _find_import(page, csv_path, debug):
    """Reach the Import screen and attach the CSV. Returns the opener element (or True)."""
    if APPLYARC_STEPS:
        opener = True
        for step in APPLYARC_STEPS:
            opener = _click_visible(page, step, timeout=10000)
            if not opener:
                dump_clickables(page, debug)
                raise RuntimeError(f"Step not found on {page.url}: {step}")
        _wait_file_input(page)
        return opener if _attach(page, csv_path) else None
    base = re.match(r'https?://[^/]+', APPLYARC_IMPORT_URL).group(0)
    urls = [APPLYARC_IMPORT_URL] + [base + p for p in FALLBACK_PATHS if base + p != APPLYARC_IMPORT_URL]
    for i, url in enumerate(dict.fromkeys(urls)):
        if i:
            try:
                _goto(page, url)
            except RuntimeError:
                raise
            except Exception:
                continue
        dump_clickables(page, debug)
        opener = _click_visible(page, SELECTORS['open_import'], timeout=4000)
        if opener:
            _wait_file_input(page)
            dump_clickables(page, debug)
        if _attach(page, csv_path):
            logger.info(f"ApplyArc: import found on {page.url}")
            return opener or True
    return None


def dump_clickables(page, path):
    """Write every visible button/link/menu text on the page, to find the Import control."""
    items = page.eval_on_selector_all(
        "button, a, [role=button], [role=menuitem], [role=tab], label, input[type=file]",
        "els => els.filter(e => e.offsetParent !== null || e.type === 'file').map(e => "
        "[e.tagName.toLowerCase(), (e.innerText || e.getAttribute('aria-label') || e.title || '').trim()"
        ".replace(/\\s+/g,' ').slice(0,80), e.getAttribute('href') || '']).filter(x => x[1] || x[0]==='input')")
    with open(path, 'a', encoding='utf-8') as f:
        f.write(f"\n=== {page.url}\n")
        for tag, text, href in items:
            f.write(f"{tag:8} | {text} {('-> ' + href) if href else ''}\n")
    return path


def _wizard_button(page, opener, clicked):
    """Next visible button that moves the import forward (last match = primary/footer button)."""
    found = None
    loc = page.locator("button, [role=button], input[type=submit]")
    for i in range(loc.count()):
        el = loc.nth(i)
        try:
            if not (el.is_visible() and el.is_enabled()):
                continue
            text = (el.inner_text() or el.get_attribute('value') or '').strip()
        except Exception:
            continue
        if not text or re.search(WIZARD_SKIP, text, re.I) or not re.search(WIZARD_BUTTONS, text, re.I):
            continue
        if opener is not True:
            try:
                if el.evaluate("(e, o) => e === o", opener):
                    continue
            except Exception:       # opener was on a previous page (Import was a link)
                pass
        if clicked.count(text) >= 2:       # same button twice already, no progress
            continue
        found = (el, text)
    return found


def _success_visible(page):
    loc = page.locator(SELECTORS['success'])
    try:
        return loc.count() > 0 and loc.first.is_visible()
    except Exception:
        return False


def _wait_committed(page, final_el, timeout=45000):
    """After the final Import click: wait until the review step is gone (or a success message shows)."""
    deadline = dt.datetime.now() + dt.timedelta(milliseconds=timeout)
    while dt.datetime.now() < deadline:
        if _success_visible(page):
            return True
        try:
            gone = not final_el.is_visible()
        except Exception:
            gone = True                       # element detached / page navigated
        if gone:
            page.wait_for_timeout(2000)
            return True
        page.wait_for_timeout(1000)
    return False


def _run_wizard(page, opener, stamp):
    """
    Click through ApplyArc's import wizard: Import -> column mapping -> Review ->
    "Import N applications". Success = the final Import button was clicked and the
    review step went away (or a success message appeared).
    """
    clicked = []
    for step in range(1, WIZARD_MAX_STEPS + 1):
        nxt = _wizard_button(page, opener, clicked)
        if not nxt:
            break
        el, text = nxt
        final = re.search(WIZARD_FINAL, text, re.I)
        logger.info(f"ApplyArc: wizard step {step}: clicking '{text}'" + (" (final)" if final else ""))
        el.click()
        clicked.append(text)
        page.wait_for_timeout(2500)
        page.screenshot(path=str(APPLYARC_DIR / f"step_{stamp}_{step}.png"), full_page=True)
        if final:
            if _wait_committed(page, el):
                logger.info(f"ApplyArc: import committed after steps {clicked}")
                return
            raise RuntimeError(f"Clicked '{text}' but ApplyArc did not finish the import")
    if _success_visible(page):
        logger.info(f"ApplyArc: import confirmed after steps {clicked}")
        return
    raise RuntimeError(f"Final 'Import N applications' button not reached (clicked: {clicked})")


def upload(csv_path):
    from playwright.sync_api import sync_playwright
    if not PROFILE_DIR.exists():
        raise RuntimeError("No ApplyArc login yet. Run: python applyarc_sync.py --login")
    stamp = f"{dt.datetime.now():%Y%m%d_%H%M}"
    shot = APPLYARC_DIR / f"upload_{stamp}.png"
    debug = APPLYARC_DIR / f"debug_{stamp}.txt"
    with sync_playwright() as p:
        ctx = _open_browser(p)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        try:
            _goto(page, APPLYARC_IMPORT_URL)
            opener = _find_import(page, csv_path, debug)
            if not opener:
                raise RuntimeError("Import CSV control not found")
            page.wait_for_timeout(2500)
            _run_wizard(page, opener, stamp)
            page.screenshot(path=str(shot), full_page=True)
        except Exception as e:
            page.screenshot(path=str(shot), full_page=True)
            try:
                dump_clickables(page, debug)
            except Exception:
                pass
            ctx.close()
            raise RuntimeError(f"ApplyArc upload failed ({str(e).splitlines()[0]}). "
                               f"Screenshot: {shot}  Page controls: {debug}") from None
        ctx.close()
    return shot


def inspect():
    """Open ApplyArc, list the clickable controls on the main pages, keep the window open."""
    from playwright.sync_api import sync_playwright
    out = APPLYARC_DIR / f"inspect_{dt.datetime.now():%Y%m%d_%H%M}.txt"
    base = re.match(r'https?://[^/]+', APPLYARC_IMPORT_URL).group(0)
    with sync_playwright() as p:
        ctx = _open_browser(p)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        for url in dict.fromkeys([APPLYARC_IMPORT_URL] + [base + x for x in FALLBACK_PATHS]):
            _goto(page, url)
            dump_clickables(page, out)
        input(f"Controls written to {out}. Click your way to the Import CSV dialog in the window, "
              "then press Enter here to record that page too... ")
        dump_clickables(page, out)
        ctx.close()
    print(f"Saved: {out}")


# ------------------------------------------------------------
# Entry points
# ------------------------------------------------------------
def run(dry_run=False, full=False):
    """Build today's delta CSV and upload it. Returns the number of rows sent."""
    rows = build_rows(read_results())
    state = load_state()
    new = delta(rows, state, full=full)
    if not new:
        logger.info(f"ApplyArc: nothing new to upload ({len(rows)} jobs in the last {APPLYARC_LOOKBACK_DAYS} days).")
        return 0
    path = write_csv(new)
    counts = dict(collections.Counter(r['stage'] for r in new))
    logger.info(f"ApplyArc: wrote {path} with {len(new)} jobs {counts}")
    if dry_run:
        return len(new)
    shot = upload(path)
    for r in new:
        state[r['url']] = r['stage']
    save_state(state)
    logger.info(f"ApplyArc: uploaded {len(new)} jobs. Screenshot: {shot}")
    return len(new)


def main():
    logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(message)s', datefmt='%H:%M:%S')
    ap = argparse.ArgumentParser(description="Sync Naukri bot results to ApplyArc")
    ap.add_argument('--login', action='store_true', help='log in to ApplyArc and save the session')
    ap.add_argument('--dry-run', action='store_true', help='build the CSV only, do not upload')
    ap.add_argument('--full', action='store_true', help='ignore upload state')
    ap.add_argument('--inspect', action='store_true', help='list ApplyArc page controls to find the Import button')
    a = ap.parse_args()
    if a.login:
        return login()
    if a.inspect:
        return inspect()
    run(dry_run=a.dry_run, full=a.full)


if __name__ == '__main__':
    main()
