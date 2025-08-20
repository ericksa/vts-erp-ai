import mysql.connector
import os, sys, time, json, requests
from datetime import date, timedelta
import logging
logging.basicConfig(
    format="%(asctime)s %(levelname)s %(message)s",
    level=logging.INFO,
)
log = logging.getLogger("sam-ingestor")

URL = os.getenv("SAM_SEARCH_URL", "https://api.sam.gov/opportunities/v2/search")
KEY = os.getenv("SAM_API_KEY", "")
NAICS = os.getenv("SAM_NAICS", "")
try:
    POLL = int(os.getenv("SAM_POLL_SECONDS") or 1800)
except ValueError:
    POLL = 1800

def window_days(d=30):
    to = date.today().strftime("%m/%d/%Y")
    frm = (date.today() - timedelta(days=d)).strftime("%m/%d/%Y")
    return frm, to
def db_conn():
    return mysql.connector.connect(
        host=os.getenv("DB_HOST","db"),
        port=int(os.getenv("DB_PORT","3306")),
        user=os.getenv("DB_USER","root"),
        password=os.getenv("DB_PASSWORD",""),
        database=os.getenv("DB_NAME","contracts"),
        autocommit=True,
    )

def norm(it):
    return {
        "notice_id": (it.get("noticeId") or it.get("notice_id") or it.get("id")),
        "solicitation_number": it.get("solicitationNumber") or "",
        "title": (it.get("title") or it.get("opportunityTitle") or ""),
        "posted_date": (it.get("postedDate") or it.get("publishDate") or None),
        "type": it.get("type") or "",
        "naics": (it.get("naicsCode") or it.get("naics") or ""),
        "set_aside": it.get("setAside") or "",
        "set_aside_code": it.get("setAsideCode") or "",
        "place_state": ((it.get("placeOfPerformance") or {}).get("state",{}).get("name","")),
        "ui_link": (it.get("uiLink") or it.get("uiLinkUrl") or it.get("url") or ""),
    }

def upsert(rows):
    if not rows: return
    cn = db_conn()
    cur = cn.cursor()
    sql = """
    INSERT INTO sam_opps
      (notice_id, solicitation_number, title, posted_date, type, naics, set_aside, set_aside_code, place_state, ui_link)
    VALUES
      (%(notice_id)s, %(solicitation_number)s, %(title)s,
       %(posted_date)s, %(type)s, %(naics)s, %(set_aside)s, %(set_aside_code)s, %(place_state)s, %(ui_link)s)
    ON DUPLICATE KEY UPDATE
      title=VALUES(title),
      posted_date=VALUES(posted_date),
      type=VALUES(type),
      naics=VALUES(naics),
      set_aside=VALUES(set_aside),
      set_aside_code=VALUES(set_aside_code),
      place_state=VALUES(place_state),
      ui_link=VALUES(ui_link);
    """
    cur.executemany(sql, rows)
    cur.close(); cn.close()
def fetch(frm, to, offset=0, limit=1000):
    q = {
        "api_key": KEY,
        "postedFrom": frm,
        "postedTo": to,
        "limit": str(limit),
        "offset": str(offset),
    }
    if NAICS:
        q["ncode"] = NAICS
    r = requests.get(URL, params=q, headers={"accept": "application/json"}, timeout=60)
    r.raise_for_status()
    return r.json()

def run_once():
    frm, to = window_days(30)
    total, offset, got = 0, 0, 0
    while True:
        data = fetch(frm, to, offset=offset)
        items = data.get("opportunitiesData") or data.get("data") or []
        rows = [norm(it) for it in items]
        upsert(rows)
        if offset == 0 and not items:
            try:
                # on schema hint
                # print(f"[sam] schema keys={list(data.keys())}", file=sys.stderr)
                log.info("schema keys=%s", list(data.keys()))
            except Exception:
                pass
        if not items:
            break
        got += len(items)
        total = data.get("totalRecords", total)
        for it in items[:5]:
            #print(json.dumps({
            log.info(json.dumps({
                "noticeId": (it.get("noticeId") or it.get("notice_id") or it.get("id")),
                "title": (it.get("title") or it.get("opportunityTitle")),
                "postedDate": (it.get("postedDate") or it.get("publishDate")),
                "naics": (it.get("naicsCode") or it.get("naics")),
                "uiLink": (it.get("uiLink") or it.get("uiLinkUrl") or it.get("url")),
            }, ensure_ascii=False))
        offset += len(items)
        if len(items) < 1000:
            break
    # on success summary
    # print(f"[sam] pulled {got} records (reported total={total})", file=sys.stderr)
    log.info("pulled %s records (reported total=%s)", got, total)

if __name__ == "__main__":
    if not KEY:
        print("SAM_API_KEY missing", file=sys.stderr); sys.exit(1)
    while True:
        try:
            run_once()
        except Exception as e:
            # on exception
            # print(f"[sam] error: {e}", file=sys.stderr)
            log.error("error: %s", e)
        time.sleep(POLL)
