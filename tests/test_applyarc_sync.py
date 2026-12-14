import os
import sys
import datetime as dt

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import applyarc_sync as s  # noqa: E402

U1 = ("https://www.naukri.com/job-listings-devops-engineer-accenture-solutions-pvt-ltd-"
      "bengaluru-7-to-12-years-220926939680")
U2 = ("https://www.naukri.com/job-listings-aws-devops-lead-tata-consultancy-services-"
      "kolkata-hyderabad-bengaluru-8-to-13-years-280926013562")
U3 = ("https://www.naukri.com/job-listings-devops-architect-accenture-solutions-pvt-ltd-"
      "hyderabad-12-to-17-years-280926925606")
TODAY = dt.date(2026, 12, 14)


def log(*rows):
    return [dict(timestamp=t, status=st, job_url=u) for t, st, u in rows]


def test_parse_company_title_location_experience():
    p = s.UrlParser([U1, U2, U3])
    assert p.parse(U1) == ("DevOps Engineer", "Accenture Solutions Pvt Ltd", "Bengaluru", "7-12 yrs")
    title, comp, loc, exp = p.parse(U2)
    assert (title, comp, exp) == ("AWS DevOps Lead", "Tata Consultancy Services", "8-13 yrs")
    assert loc == "Kolkata, Hyderabad, Bengaluru"


def test_best_status_wins_and_dates():
    rows = s.build_rows(log(
        ("2026-12-10 09:00:00", "external", U1),
        ("2026-12-12 09:00:00", "applied", U1),
        ("2026-12-11 09:00:00", "manual", U2),
    ), lookback_days=15, today=TODAY)
    assert rows[U1]["stage"] == "applied" and rows[U1]["applied_at"] == "2026-12-12"
    assert rows[U2]["stage"] == "saved" and rows[U2]["applied_at"] == "2026-12-11"
    assert list(rows[U1]) == s.HEADER


def test_lookback_window_drops_old_jobs():
    rows = s.build_rows(log(("2026-10-01 09:00:00", "applied", U3)), lookback_days=15, today=TODAY)
    assert rows == {}


def test_delta_only_new_or_promoted():
    rows = s.build_rows(log(
        ("2026-12-12 09:00:00", "applied", U1),
        ("2026-12-12 09:00:00", "manual", U2),
        ("2026-12-12 09:00:00", "applied", U3),
    ), lookback_days=15, today=TODAY)
    state = {U1: "applied", U3: "saved"}
    new = {r["url"]: r for r in s.delta(rows, state, stage_changes=True)}
    assert set(new) == {U2, U3}
    assert new[U3]["notes"].startswith("Stage update (saved -> applied)")
    assert {r["url"] for r in s.delta(rows, state, stage_changes=False)} == {U2}


def test_write_csv_header(tmp_path):
    path = s.write_csv([], tmp_path / "out.csv")
    assert path.read_text().splitlines()[0] == ",".join(s.HEADER)
