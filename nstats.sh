# --- Naukri bot: one command for all stats ---
nstats() {
  local BOT=~/Naukri-autoapply-bot
  local DAY=${1:-$(date +%F)}
  ( cd "$BOT" && source venv/bin/activate 2>/dev/null
    python3 - "$DAY" <<'PY'
import csv, collections, datetime as dt, json, os, sys, glob, re
day = sys.argv[1]
d0 = dt.date.fromisoformat(day)
week = {(d0 - dt.timedelta(days=i)).isoformat() for i in range(7)}
rows = list(csv.DictReader(open('naukri_results.csv', encoding='utf-8'))) if os.path.exists('naukri_results.csv') else []
order = ['applied','already','unconfirmed','manual','external','error','not_found']
t = collections.Counter(r['status'] for r in rows if r['timestamp'][:10] == day)
w = collections.Counter(r['status'] for r in rows if r['timestamp'][:10] in week)
tu = len({r['job_url'] for r in rows if r['timestamp'][:10] == day})
wu = len({r['job_url'] for r in rows if r['timestamp'][:10] in week})
line = '-' * 46
print(f"\n NAUKRI BOT STATS  ({day})\n{line}")
print(f" {'status':<13}{'today':>8}{'last 7 days':>14}")
for k in order + sorted((set(t) | set(w)) - set(order)):
    if t[k] or w[k]:
        print(f" {k:<13}{t[k]:>8}{w[k]:>14}")
print(f" {'attempts':<13}{sum(t.values()):>8}{sum(w.values()):>14}")
print(f" {'unique jobs':<13}{tu:>8}{wu:>14}")
print(f" {'all time':<13}{len(rows):>8} attempts, {len({r['job_url'] for r in rows})} unique jobs")

# experience bands applied today (catch junior roles)
bands = collections.Counter()
for r in rows:
    if r['timestamp'][:10] == day and r['status'] == 'applied':
        m = re.search(r'-(\d+)-to-(\d+)-years-', r['job_url'])
        if m:
            lo = int(m.group(1))
            bands['0-4 yrs min' if lo < 5 else '5-9 yrs min' if lo < 10 else '10+ yrs min'] += 1
if bands:
    print(f" applied by min exp: " + ", ".join(f"{k} {v}" for k, v in sorted(bands.items())))

# ApplyArc sync
st = json.load(open('applyarc/uploaded_state.json')) if os.path.exists('applyarc/uploaded_state.json') else {}
csvs = sorted(glob.glob('applyarc/applyarc_import_*.csv'))
print(f"\n APPLYARC\n{line}")
print(f" jobs uploaded (all time) : {len(st)}  {dict(collections.Counter(st.values()))}")
if csvs:
    n = sum(1 for _ in open(csvs[-1])) - 1
    print(f" last import file         : {os.path.basename(csvs[-1])} ({n} jobs)")
fails = sorted(glob.glob('applyarc/debug_*.txt'))
if fails:
    print(f" last failure debug       : {os.path.basename(fails[-1])}")

# latest daily log
logs = sorted(glob.glob('logs/daily_*.log'))
print(f"\n LAST RUN LOG\n{line}")
if logs:
    txt = open(logs[-1], encoding='utf-8', errors='ignore').read().splitlines()
    print(f" file: {logs[-1]}")
    keys = re.compile(r'=== .*(Naukri run|ApplyArc sync|done)|Applied \(confirmed\)|Total processed|'
                      r'Daily apply quota|import committed|upload failed|nothing new|uploaded \d+ jobs|Traceback|ERROR')
    for l in txt:
        if keys.search(l):
            print(" " + l.strip()[:110])
else:
    print(" no daily log yet")
PY
  )
  # Windows scheduled task
  if command -v powershell.exe >/dev/null; then
    echo -e "\n SCHEDULED TASK\n----------------------------------------------"
    powershell.exe -NoProfile -Command \
      "\$i=Get-ScheduledTaskInfo -TaskName 'Naukri Bot + ApplyArc' -ErrorAction SilentlyContinue; if(\$i){\$c=@{0='OK';267009='running';267011='not run yet'}[[int]\$i.LastTaskResult]; if(-not \$c){\$c='FAILED'}; ' last run : {0}  result: {1} ({2})' -f \$i.LastRunTime,\$i.LastTaskResult,\$c; ' next run : {0}' -f \$i.NextRunTime}else{' task not found'}" 2>/dev/null | tr -d '\r'
  fi
  echo
}
