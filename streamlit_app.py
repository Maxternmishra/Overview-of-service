"""
Streamlit Community Cloud entrypoint — USC Multi-Sheet Live Ticket, BaaS/COCO & SMS Monitor.
Deploy on https://share.streamlit.io with Main file path: streamlit_app.py
"""

from __future__ import annotations

import os
import sys
import threading
import time
import urllib.parse
from datetime import datetime, timedelta

import pandas as pd
import streamlit as st

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

import db
import sync_and_sms

st.set_page_config(
    page_title="USC Live Ticket & BaaS/COCO Control Tower",
    page_icon="⚡",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# Subtle clean polish
st.markdown(
    """
    <style>
      .block-container { padding-top: 1.2rem; padding-bottom: 2rem; }
      div[data-testid="stMetric"] {
        background: #f8fafc;
        border: 1px solid #e2e8f0;
        border-radius: 10px;
        padding: 10px 14px;
      }
      .baas-pill {
        display: inline-block; background: #fef3c7; color: #92400e;
        border: 1px solid #f59e0b; border-radius: 999px;
        padding: 2px 8px; font-size: 11px; font-weight: 700;
      }
    </style>
    """,
    unsafe_allow_html=True,
)


def _wa_link(phone: str, msg: str) -> str:
    digits = db.normalize_phone(phone)
    if not digits:
        return ""
    return f"https://wa.me/91{digits}?text={urllib.parse.quote(msg)}"


def _sms_link(phone: str, msg: str) -> str:
    digits = db.normalize_phone(phone)
    if not digits:
        return ""
    return f"sms:+91{digits}?body={urllib.parse.quote(msg)}"


def _single_msg(t: dict) -> str:
    name = t.get("usc_name") or t.get("assignee_employee_id") or "Team"
    uid = t.get("usc_id_norm") or t.get("assignee_employee_id") or ""
    if t.get("is_priority_baas") == 1:
        return (
            f"PRIORITY BaaS/COCO SMART TICKET ALERT!\n"
            f"Namaste {name} ({uid}), URGENT Ticket: {t['slug']} | "
            f"Driver: {t.get('complainant_id','-')} | {t.get('issue_category','-')} - {t.get('issue','-')} | "
            f"Zone: {t.get('zone','-')} | Status: {t.get('status','-')} ({t.get('remaining_time','-')}).\n"
            f"Kripya TURANT action lekar is ticket ko CLOSE karein!"
        )
    return (
        f"Namaste {name} ({uid}), Pending Ticket: {t['slug']} | "
        f"Driver: {t.get('complainant_id','-')} | Type: {t.get('issue_category','-')} | "
        f"Kaam: {t.get('issue','-')} | Zone: {t.get('zone','-')} | "
        f"Status: {t.get('status','-')} ({t.get('remaining_time','-')}). Kripya jaldi close karein."
    )


@st.cache_resource
def _start_background_engine() -> bool:
    """Ensure DB exists and start ONE daemon thread for auto-sync, 30m SMS & 3hr/6PM reports."""
    db.init_db()

    def _loop():
        time.sleep(5)
        last_sync = time.time()
        while True:
            try:
                settings = db.get_all_settings(mask_secrets=False)
                now = datetime.now()

                if settings.get("auto_sync_enabled", "1") == "1":
                    sync_mins = max(1, int(settings.get("auto_sync_minutes") or 5))
                    if (time.time() - last_sync) >= sync_mins * 60:
                        last_sync = time.time()
                        sync_and_sms.sync_all_configured_sources()

                if settings.get("reminder_enabled", "1") == "1":
                    next_str = settings.get("next_reminder_run_at", "")
                    due = not next_str
                    if next_str:
                        try:
                            due = now >= datetime.strptime(next_str, "%Y-%m-%d %H:%M:%S")
                        except ValueError:
                            due = True
                    if due:
                        sync_and_sms.run_reminder_cycle(force=False)

                sync_and_sms.check_scheduled_reports()
            except Exception:
                pass
            time.sleep(30)

    t = threading.Thread(target=_loop, daemon=True, name="st-control-tower-bg")
    t.start()
    return True


_start_background_engine()
data = db.get_dashboard_data()
s = data["summary"]
settings = data["settings"]

# ---------------- Header ----------------
h1, h2, h3, h4 = st.columns([4, 1.3, 1.3, 1.1])
with h1:
    st.title("⚡ USC Live Ticket & BaaS/COCO Control Tower")
    last_sync = settings.get("last_sync_at") or "Initial Snapshot"
    st.caption(
        f"Last Sync: **{last_sync}** ({settings.get('last_sync_source', 'Snapshot')}) · "
        f"SMS Mode: **{settings.get('sms_provider', 'queue').upper()}** · "
        f"Interval: **Every {settings.get('reminder_interval_minutes', '30')} min**"
    )
with h2:
    if st.button("↻ Sync All Sheets", use_container_width=True):
        res = sync_and_sms.sync_all_configured_sources()
        if not res["results"]:
            st.warning("Set Published CSV URLs in 'Sheets & SMS Setup' tab first.")
        else:
            ok_n = sum(1 for x in res["results"] if x["ok"])
            st.success(f"Synced {ok_n}/{len(res['results'])} sheet(s)!")
            st.rerun()
with h3:
    if st.button("⚡ Run 30m SMS", type="primary", use_container_width=True):
        res = sync_and_sms.run_reminder_cycle(force=True)
        st.success(
            f"Done: {res['processed_groups']} group(s) "
            f"(⚡{res['baas_groups']} BaaS/COCO) — "
            f"{res['sent_count']} sent, {res['queued_count']} queued"
        )
        st.rerun()
with h4:
    if st.button("🔄 Refresh", use_container_width=True):
        st.rerun()

# KPI Row
k1, k2, k3, k4, k5, k6 = st.columns(6)
k1.metric("Open Pending", s["open_tickets"], f"{s['mapped_open_tickets']} mapped")
k2.metric("⚡ BaaS / COCO", s["baas_open_tickets"], f"{s['baas_breached_tickets']} breached", delta_color="inverse")
k3.metric("Breached TAT", s["breached_tickets"], "Urgent", delta_color="inverse")
k4.metric("In TAT", s["in_tat_tickets"], f"{s['closed_tickets']} closed")
k5.metric("Saved USCs", s["total_uscs"], f"{s['unmapped_usc_count']} missing no.")
k6.metric("SMS Queue", s["queued_reminders"], f"{s['sent_today']} sent today")

# Missing phone alert banner
if data["unmapped_uscs"]:
    missing_list = ", ".join(f"{u['usc_id']} ({u['open_count']})" for u in data["unmapped_uscs"][:10])
    st.warning(
        f"⚠ **{len(data['unmapped_uscs'])} USC-ID(s) missing phone numbers:** {missing_list} — "
        f"go to **USC Directory** tab to add their numbers!"
    )

# Main Tabs
tab_tickets, tab_analytics, tab_reports, tab_directory, tab_reminders, tab_setup = st.tabs([
    f"📋 Live Tickets ({s['open_tickets']})",
    f"📊 USC Analytics ({len(data['usc_analytics'])})",
    f"🕕 3hr & 6PM Reports ({len(data['reports'])})",
    f"👥 USC Directory ({s['total_uscs']})",
    f"📨 SMS Log & Queue ({s['queued_reminders']})",
    "⚙ Sheets, BaaS SMS & Setup",
])

# ---------------- TAB 1: LIVE TICKETS ----------------
with tab_tickets:
    stream_opts = {"All Sheets": "all", "⚡ BaaS / COCO Smart Only": "baas"}
    for ds in data["data_sources"]:
        stream_opts[f"{ds['name']} ({ds['open_tickets'] or 0})"] = ds["slug"]

    c1, c2, c3, c4, c5 = st.columns([2, 1.5, 1.5, 1.5, 2])
    stream_label = c1.selectbox("Sheet Stream", list(stream_opts.keys()))
    stream_val = stream_opts[stream_label]
    state_val = c2.selectbox("Status Filter", ["Open Only", "⚡ BaaS/COCO Open", "Breached Only", "In TAT Only", "Closed Only", "All"])
    cats = ["All"] + sorted({t["issue_category"] for t in data["tickets"] if t.get("issue_category")})
    cat_val = c3.selectbox("Category", cats)
    zones = ["All"] + sorted({t["zone"] for t in data["tickets"] if t.get("zone")})
    zone_val = c4.selectbox("Zone", zones)
    search_q = c5.text_input("Search", placeholder="Slug, Driver, Issue, USC, FOM...")

    filtered = []
    for t in data["tickets"]:
        is_open = t["is_open"] == 1
        is_br = "breach" in (t.get("status") or "").lower()
        is_b = t.get("is_priority_baas") == 1
        src = t.get("source_id") or "main"

        if stream_val == "baas" and not is_b:
            continue
        if stream_val not in ("all", "baas") and src != stream_val:
            continue
        if state_val == "Open Only" and not is_open:
            continue
        if state_val == "⚡ BaaS/COCO Open" and not (is_open and is_b):
            continue
        if state_val == "Breached Only" and not (is_open and is_br):
            continue
        if state_val == "In TAT Only" and not (is_open and not is_br):
            continue
        if state_val == "Closed Only" and is_open:
            continue
        if cat_val != "All" and t.get("issue_category") != cat_val:
            continue
        if zone_val != "All" and t.get("zone") != zone_val:
            continue
        if search_q:
            hay = " ".join(str(t.get(k, "")) for k in ("slug", "complainant_id", "issue_category", "issue", "zone", "assignee_employee_id", "usc_name", "fom", "status")).lower()
            if search_q.lower() not in hay:
                continue
        filtered.append(t)

    st.caption(f"Showing **{len(filtered)}** of {len(data['tickets'])} ticket(s)")

    if filtered:
        df_t = pd.DataFrame([
            {
                "Slug": t["slug"],
                "Stream": t.get("source_id") or "main",
                "Priority": "⚡ BaaS/COCO" if t.get("is_priority_baas") == 1 else "Normal",
                "Driver": t.get("complainant_id", ""),
                "Category": t.get("issue_category", ""),
                "Work (Kaam)": t.get("issue", ""),
                "Zone": t.get("zone", ""),
                "FOM": t.get("fom", ""),
                "USC-ID": t.get("usc_id_norm") or t.get("assignee_employee_id", ""),
                "USC Name": t.get("usc_name") or "⚠ Missing Phone",
                "Phone": t.get("usc_phone") or "",
                "Status": "Closed" if t["is_open"] == 0 else t.get("status", ""),
                "Remaining": t.get("remaining_time", "") if t["is_open"] == 1 else t.get("closed_at", ""),
                "Efforts": t.get("no_of_efforts", 0),
                "Reminded": f"{t.get('reminder_count', 0)}x",
            }
            for t in filtered
        ])
        st.dataframe(df_t, use_container_width=True, hide_index=True)

        with st.expander("Quick Actions per Ticket (1-Click WhatsApp / SMS / Close)"):
            for t in filtered[:30]:
                cols = st.columns([2.2, 2.5, 1.5, 1, 1, 1])
                bflag = "⚡" if t.get("is_priority_baas") == 1 else ""
                cols[0].markdown(f"**{bflag} `{t['slug']}`**<br/><small>{t.get('usc_name') or t.get('assignee_employee_id')} ({t.get('usc_phone') or 'No No.'})</small>", unsafe_allow_html=True)
                cols[1].markdown(f"`{t.get('issue_category','')}` — {t.get('issue','')}<br/><small>{t.get('status','')} ({t.get('remaining_time','')})</small>", unsafe_allow_html=True)
                msg = _single_msg(t)
                if t.get("usc_phone") and t["is_open"] == 1:
                    cols[2].link_button("WhatsApp", _wa_link(t["usc_phone"], msg), use_container_width=True)
                    cols[3].link_button("SMS", _sms_link(t["usc_phone"], msg), use_container_width=True)
                    if cols[4].button("Remind", key=f"rem_{t['slug']}", use_container_width=True):
                        sync_and_sms.run_reminder_cycle(force=True, target_slug=t["slug"])
                        st.toast(f"Reminder triggered for {t['slug']}")
                        st.rerun()
                if t["is_open"] == 1:
                    if cols[5].button("Close", key=f"cl_{t['slug']}", use_container_width=True):
                        db.set_ticket_closed(t["slug"], True)
                        st.toast(f"{t['slug']} closed — reminders stopped!")
                        st.rerun()
                else:
                    if cols[5].button("Reopen", key=f"ro_{t['slug']}", use_container_width=True):
                        db.set_ticket_closed(t["slug"], False)
                        st.rerun()
    else:
        st.info("No tickets match current filters.")

# ---------------- TAB 2: USC ANALYTICS & WORK ----------------
with tab_analytics:
    ch1, ch2 = st.columns(2)
    with ch1:
        st.subheader("Ticket Type Breakdown (Categories)")
        if data["category_totals"]:
            dfc = pd.DataFrame(data["category_totals"]).set_index("name")[["open", "breached", "closed"]]
            st.bar_chart(dfc)
    with ch2:
        st.subheader("Zone-wise Open Load")
        if data["zone_totals"]:
            dfz = pd.DataFrame(data["zone_totals"]).set_index("name")[["open", "breached"]]
            st.bar_chart(dfz)

    st.subheader("USC-wise Total Assigned, Ticket Types & Work Details")
    df_a = pd.DataFrame([
        {
            "USC-ID": u["usc_id_norm"],
            "Name": u["name"],
            "Area": u["area"],
            "Phone": u["phone"] or "Missing",
            "Total Assigned": u["total_assigned"],
            "Open": u["open_count"],
            "⚡ BaaS/COCO": u["baas_open"],
            "Breached": u["breached_count"],
            "Closed": u["closed_count"],
            "Kis Type Ke Ticket": ", ".join(f"{k} ({v})" for k, v in sorted(u["categories"].items(), key=lambda x: -x[1])) or "-",
            "Kya-Kya Kaam Raha": " | ".join(f"{k} ({v})" for k, v in sorted(u["work_items"].items(), key=lambda x: -x[1])) or "-",
            "Reminders": f"{u['total_reminders']}x",
        }
        for u in data["usc_analytics"]
    ])
    st.dataframe(df_a, use_container_width=True, hide_index=True)
    st.download_button(
        "↓ Download USC Analytics CSV",
        df_a.to_csv(index=False).encode("utf-8-sig"),
        file_name="usc_ticket_analytics.csv",
        mime="text/csv",
    )

    st.subheader("Top Work Items (All Sheets)")
    if data["work_totals"]:
        st.bar_chart(pd.DataFrame(data["work_totals"][:10]).set_index("name")["count"])

# ---------------- TAB 3: 3HR & 6PM REPORTS ----------------
with tab_reports:
    st.subheader("Auto Work Monitor — Every 3 Hours & 6:00 PM Daily Closing Report")
    rc1, rc2, rc3 = st.columns([2, 2, 2])
    if rc1.button("+ Generate Instant Overall Report", type="primary", use_container_width=True):
        db.generate_work_report("MANUAL", f"{db.today_str()}-{datetime.now().strftime('%H%M')}")
        st.success("Instant report saved!")
        st.rerun()
    if rc2.button("🕕 Generate 6:00 PM EOD Closing Report", use_container_width=True):
        db.generate_work_report("6PM_EOD", f"{db.today_str()}-18")
        st.success("6:00 PM EOD Closing Report saved!")
        st.rerun()

    with st.expander("Report Schedule & Boss/Admin Digest Settings"):
        rh = st.text_input("Auto-Report Hours (24h, comma-separated)", value=settings.get("report_hours", "9,12,15,18,21"))
        ap = st.text_input("Admin / Boss Phone (optional auto-digest)", value=settings.get("admin_report_phone", ""))
        c_a, c_b, c_c = st.columns(3)
        r3 = c_a.checkbox("Auto 3-Hour Report", value=settings.get("auto_report_3hr_enabled", "1") == "1")
        r6 = c_b.checkbox("Auto 6:00 PM Closing Report", value=settings.get("auto_report_6pm_enabled", "1") == "1")
        rsms = c_c.checkbox("Auto-send via SMS provider", value=settings.get("send_admin_report_sms", "0") == "1")
        if st.button("Save Report Schedule"):
            db.update_settings({
                "report_hours": rh, "admin_report_phone": ap,
                "auto_report_3hr_enabled": "1" if r3 else "0",
                "auto_report_6pm_enabled": "1" if r6 else "0",
                "send_admin_report_sms": "1" if rsms else "0",
            })
            st.success("Report schedule saved!")
            st.rerun()

    if data["reports"]:
        df_rep = pd.DataFrame(data["reports"])
        st.download_button(
            "↓ Download All Reports CSV",
            df_rep.to_csv(index=False).encode("utf-8-sig"),
            file_name="work_monitor_reports.csv",
            mime="text/csv",
        )
        for rep in data["reports"]:
            badge = "🕕 EOD CLOSING" if rep["report_type"] == "6PM_EOD" else "📊 MONITOR"
            with st.expander(f"{badge} — {rep['title']} (Open: {rep['total_open']} | Breached: {rep['breached_count']} | ⚡BaaS: {rep['baas_open']})", expanded=(rep == data["reports"][0])):
                st.code(rep["summary_text"], language=None)
                wa_share = f"https://wa.me/?text={urllib.parse.quote(rep['summary_text'])}"
                st.link_button("📲 Share on WhatsApp", wa_share)
    else:
        st.info("Abhi koi report save nahi hui hai. Upar **Generate Instant Report** ya **6:00 PM EOD** click karo — ya schedule pe 9, 12, 15, 18, 21 baje khud banegi!")

# ---------------- TAB 4: USC DIRECTORY ----------------
with tab_directory:
    st.subheader("Add / Edit USC Contact")
    usc_map_edit = {f"{u['usc_id']} — {u['name']} ({u['area']})": u for u in data["uscs"]}
    edit_choice = st.selectbox("Select existing USC to edit (or leave as Add New)", ["+ Add New USC"] + list(usc_map_edit.keys()))
    cur_u = usc_map_edit.get(edit_choice)

    with st.form("usc_form", clear_on_submit=(cur_u is None)):
        f1, f2, f3, f4 = st.columns(4)
        area = f1.text_input("Area", value=cur_u["area"] if cur_u else "")
        uid = f2.text_input("USC-ID *", value=cur_u["usc_id"] if cur_u else "")
        uname = f3.text_input("Name *", value=cur_u["name"] if cur_u else "")
        uphone = f4.text_input("Contact Number (10 digits) *", value=cur_u["phone"] if cur_u else "")
        sms_on = st.checkbox("Enable automatic 30-min SMS reminders", value=(cur_u["sms_enabled"] == 1 if cur_u else True))
        b_save, b_del = st.columns([2, 1])
        submitted = b_save.form_submit_button("💾 Save USC", type="primary")
        deleted = b_del.form_submit_button("🗑 Delete Selected") if cur_u else False
        if submitted:
            try:
                db.upsert_usc(
                    {"area": area, "usc_id": uid, "name": uname, "phone": uphone, "sms_enabled": 1 if sms_on else 0},
                    usc_pk=cur_u["id"] if cur_u else None,
                )
                st.success("USC saved!")
                st.rerun()
            except Exception as e:
                st.error(str(e))
        if deleted and cur_u:
            db.delete_usc(cur_u["id"])
            st.success("USC deleted!")
            st.rerun()

    df_u = pd.DataFrame([
        {
            "Area": u["area"], "USC-ID": u["usc_id"], "Matches": u["usc_id_norm"],
            "Name": u["name"], "Phone": u["phone"],
            "SMS": "ON" if u["sms_enabled"] else "PAUSED",
            "Open Tickets": u["open_count"], "⚡BaaS": u["baas_open"], "Breached": u["breached_count"],
        }
        for u in data["usc_analytics"] if u["is_mapped"]
    ])
    st.dataframe(df_u, use_container_width=True, hide_index=True)

# ---------------- TAB 5: SMS LOG & QUEUE ----------------
with tab_reminders:
    logs = data["reminder_logs"]
    lf = st.selectbox("Filter Logs", ["All", "QUEUED", "⚡ BaaS/COCO Special", "SENT", "MANUAL_SENT", "FAILED", "SKIPPED"])
    show_logs = [
        l for l in logs
        if lf == "All"
        or (lf == "⚡ BaaS/COCO Special" and l.get("is_priority_baas") == 1)
        or l["status"] == lf
    ]
    if show_logs:
        st.download_button(
            "↓ Download Reminder Logs CSV",
            pd.DataFrame(show_logs).to_csv(index=False).encode("utf-8-sig"),
            file_name="reminder_logs.csv",
            mime="text/csv",
        )
        for l in show_logs[:40]:
            btag = "⚡ BaaS/COCO | " if l.get("is_priority_baas") == 1 else ""
            with st.expander(f"{btag}[{l['status']}] {l['usc_name']} ({l['usc_id_norm']}) — {l['ticket_count']} tkt(s) — {l['created_at']}"):
                st.code(l["message"], language=None)
                a1, a2, a3 = st.columns(3)
                if l.get("phone"):
                    a1.link_button("📲 Send WhatsApp", _wa_link(l["phone"], l["message"]), use_container_width=True)
                    a2.link_button("💬 Send SMS", _sms_link(l["phone"], l["message"]), use_container_width=True)
                if l["status"] in ("QUEUED", "FAILED"):
                    if a3.button("✓ Mark Sent", key=f"ms_{l['id']}", use_container_width=True):
                        sync_and_sms.mark_log_sent(l["id"])
                        st.rerun()
    else:
        st.info("No reminder logs yet. Click **⚡ Run 30m SMS** in the header!")

# ---------------- TAB 6: SHEETS, BaaS SMS & SETUP ----------------
with tab_setup:
    col_l, col_r = st.columns(2)

    with col_l:
        st.subheader("1. Multi-Sheet Live Sources (Main + COCO/BaaS + Service)")
        st.caption("View-only sheet ke liye apni sheet mein `=IMPORTRANGE(...)` lagao → File → Share → Publish to web → CSV → URL paste karo:")
        st.code('=IMPORTRANGE("https://docs.google.com/spreadsheets/d/1d9fHuIveuatOSbgPy1Sd1zdTy-f0iFfRnFalFbsd3l0/edit","Ticket Pendence!A:M")')

        for ds in data["data_sources"]:
            with st.expander(f"{ds['name']} ({ds['slug']}) — {ds['open_tickets'] or 0} open", expanded=False):
                with st.form(f"src_{ds['id']}"):
                    sn = st.text_input("Name", value=ds["name"])
                    st_tab = st.text_input("Tab Name", value=ds.get("tab_name", ""))
                    s_csv = st.text_input("Published CSV URL (for Live Sync)", value=ds.get("csv_url", ""))
                    s_baas = st.checkbox("Mark all tickets as ⚡ Priority BaaS/COCO", value=(ds["default_priority_baas"] == 1))
                    s_auto = st.checkbox("Auto-Sync Enabled", value=(ds["auto_sync_enabled"] == 1))
                    cs1, cs2 = st.columns(2)
                    if cs1.form_submit_button("Save URL"):
                        db.upsert_data_source({
                            "name": sn, "slug": ds["slug"], "tab_name": st_tab,
                            "csv_url": s_csv, "sheet_url": ds.get("sheet_url", ""),
                            "color": ds.get("color", "#2563eb"),
                            "default_priority_baas": 1 if s_baas else 0,
                            "auto_sync_enabled": 1 if s_auto else 0,
                        }, source_pk=ds["id"])
                        st.success("Saved!")
                        st.rerun()
                    if cs2.form_submit_button("Sync Now"):
                        try:
                            res = sync_and_sms.fetch_and_sync_source(ds["slug"], override_url=s_csv, tab_name=st_tab)
                            st.success(res["message"])
                            st.rerun()
                        except Exception as e:
                            st.error(str(e))

        st.subheader("2. Instant Paste Sync (Any Sheet)")
        src_choices = {ds["name"]: ds["slug"] for ds in data["data_sources"]}
        p_src_lbl = st.selectbox("Target Sheet Stream (Paste)", list(src_choices.keys()))
        paste_txt = st.text_area("Ctrl+A, Ctrl+C from Google Sheet & paste here", height=130)
        mark_cl = st.checkbox("Auto-close missing tickets in this stream", value=True)
        if st.button("Sync Pasted Rows", type="primary"):
            rows = sync_and_sms.parse_text_data(paste_txt)
            if not rows:
                st.error("No valid ticket rows found.")
            else:
                res = db.sync_tickets_rows(rows, f"Paste: {p_src_lbl}", mark_missing_closed=mark_cl, source_id=src_choices[p_src_lbl])
                st.success(res["message"])
                st.rerun()

        st.subheader("3. Upload CSV / Excel (.xlsx)")
        u_src_lbl = st.selectbox("Target Sheet Stream (Upload)", list(src_choices.keys()))
        up = st.file_uploader("Choose CSV or XLSX export", type=["csv", "tsv", "xlsx", "xlsm"])
        if up and st.button("Import Uploaded File"):
            try:
                rows = sync_and_sms.parse_uploaded_bytes(up.name, up.getvalue())
                if not rows:
                    st.error("No valid rows found in file.")
                else:
                    res = db.sync_tickets_rows(rows, f"Upload ({up.name})", mark_missing_closed=True, source_id=src_choices[u_src_lbl])
                    st.success(res["message"])
                    st.rerun()
            except Exception as e:
                st.error(str(e))

    with col_r:
        st.subheader("4. Auto SMS Provider & ⚡ BaaS/COCO Special Alert")
        providers = ["queue", "webhook", "fast2sms", "msg91", "twilio"]
        cur_p = settings.get("sms_provider", "queue")
        p_choice = st.selectbox("SMS Provider", providers, index=providers.index(cur_p) if cur_p in providers else 0,
                                help="queue = free 1-click WA/SMS; webhook = free Android SIM (TextBee); fast2sms = India Quick SMS")
        extra_updates = {}
        if p_choice == "webhook":
            extra_updates["webhook_url"] = st.text_input("Android Gateway Webhook URL (e.g. TextBee)", value=settings.get("webhook_url", ""))
            extra_updates["webhook_api_key"] = st.text_input("Webhook API Key", value="", placeholder="Leave blank to keep existing")
        elif p_choice == "fast2sms":
            extra_updates["fast2sms_api_key"] = st.text_input("Fast2SMS API Key", value="", placeholder="Leave blank to keep existing")
            extra_updates["fast2sms_route"] = st.selectbox("Route", ["q", "dlt"], index=0 if settings.get("fast2sms_route", "q") == "q" else 1)
        elif p_choice == "msg91":
            extra_updates["msg91_auth_key"] = st.text_input("MSG91 Auth Key", value="", placeholder="Leave blank to keep existing")
            extra_updates["msg91_template_id"] = st.text_input("MSG91 Template ID", value=settings.get("msg91_template_id", ""))
            extra_updates["msg91_sender_id"] = st.text_input("MSG91 Sender ID", value=settings.get("msg91_sender_id", ""))
        elif p_choice == "twilio":
            extra_updates["twilio_account_sid"] = st.text_input("Twilio Account SID", value=settings.get("twilio_account_sid", ""))
            extra_updates["twilio_from_number"] = st.text_input("Twilio From Number", value=settings.get("twilio_from_number", ""))
            extra_updates["twilio_auth_token"] = st.text_input("Twilio Auth Token", value="", placeholder="Leave blank to keep existing")

        sc1, sc2 = st.columns(2)
        rem_int = sc1.number_input("Regular Interval (min)", min_value=1, max_value=240, value=int(settings.get("reminder_interval_minutes", 30) or 30))
        baas_int = sc2.number_input("⚡ BaaS/COCO Interval (min)", min_value=1, max_value=240, value=int(settings.get("baas_reminder_interval_minutes", 30) or 30))
        rem_on = st.checkbox("Auto 30-Min Reminder Active", value=settings.get("reminder_enabled", "1") == "1")
        baas_on = st.checkbox("⚡ Special BaaS/COCO Urgent Closure Alert", value=settings.get("baas_special_enabled", "1") == "1")
        baas_kw = st.text_input("BaaS/COCO Keywords", value=settings.get("baas_keywords", ""))
        tpl_baas = st.text_area("Special BaaS/COCO Message Template", value=settings.get("msg_template_baas", ""), height=100)
        tpl_grp = st.text_area("Regular Grouped Template", value=settings.get("msg_template_grouped", ""), height=90)

        if st.button("💾 Save SMS & BaaS/COCO Settings", type="primary", use_container_width=True):
            upd = {
                "sms_provider": p_choice,
                "reminder_interval_minutes": str(rem_int),
                "baas_reminder_interval_minutes": str(baas_int),
                "reminder_enabled": "1" if rem_on else "0",
                "baas_special_enabled": "1" if baas_on else "0",
                "baas_keywords": baas_kw,
                "msg_template_baas": tpl_baas,
                "msg_template_grouped": tpl_grp,
            }
            for k, v in extra_updates.items():
                if v:
                    upd[k] = v
            db.update_settings(upd)
            nxt = (datetime.now() + timedelta(minutes=int(rem_int))).strftime("%Y-%m-%d %H:%M:%S")
            db.update_settings({"next_reminder_run_at": nxt})
            st.success("All SMS & BaaS/COCO settings saved!")
            st.rerun()

        st.subheader("5. Test SMS")
        tp = st.text_input("10-digit mobile number for test")
        if st.button("Send Test Message"):
            try:
                res = sync_and_sms.send_test_sms(tp)
                st.success(f"Result: {res['status']} — {res['response']}")
            except Exception as e:
                st.error(str(e))
