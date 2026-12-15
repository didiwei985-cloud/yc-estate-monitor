from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import fcntl
import json
import os
import sqlite3
from pathlib import Path
import time
from uuid import uuid4

import httpx

from .crawler.collect import collect
from .crawler.yongcheng import AccessRestricted, SourceError, Stopped, YongchengHousingSourceAdapter
from .db import TZ, day_window, local_day, now


class JobBusy(RuntimeError):
    pass


@contextmanager
def lock(store):
    path = store.path.with_suffix(".crawl.lock")
    with path.open("a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise JobBusy("已有采集任务运行") from error
        yield


def add_log(store, job, payload, at=None):
    store.execute("INSERT INTO crawl_logs(job_id,at,level,message) VALUES(?,?,?,?)",
                  (job, at or now(), payload.get("level", "INFO"), payload["message"]))


def recover_jobs(store):
    with lock(store), store.connect(write=True) as db:
        db.execute("""UPDATE crawl_jobs SET state='interrupted',finished=?
                    WHERE (state IN ('running','paused','canceling') AND id<>'first-live-observation')
                    OR (state='queued' AND started<?)""",
                   (now(), (datetime.now(timezone.utc)-timedelta(minutes=5)).isoformat(timespec="seconds")))


def add_job(store, kind, target):
    targets = {
        "project": "SELECT id FROM projects WHERE focus=1 AND listed=1 AND (id=? OR name=?)",
        "building": "SELECT b.id FROM buildings b JOIN projects p ON p.id=b.project_id WHERE p.focus=1 AND b.id=?",
        "room": """SELECT r.id FROM rooms r JOIN buildings b ON b.id=r.building_id
                  JOIN projects p ON p.id=b.project_id WHERE p.focus=1 AND r.id=?""",
    }
    if kind != "focus":
        sql = targets.get(kind)
        found = store.rows(sql, (target,target) if kind=="project" else (target,)) if sql else []
        if len(found) != 1:
            raise SourceError("只支持采集汉风文旅产业园及已收录楼栋、房源")
        target = found[0]["id"]
    recover_jobs(store)
    with lock(store), store.connect(write=True) as db:
        if db.execute("SELECT 1 FROM crawl_jobs WHERE state='queued' LIMIT 1").fetchone():
            raise JobBusy("已有待运行任务")
        identifier = uuid4().hex
        db.execute("INSERT INTO crawl_jobs(id,kind,target,state,started) VALUES(?,?,?,'queued',?)",
                   (identifier, kind, target, now()))
    return identifier


def sent_alerts(store):
    # Only configured endpoints are contacted. Never store endpoint or response body in logs.
    bark = os.environ.get("ESTATE_BARK_URL")
    webhook = os.environ.get("ESTATE_WEBHOOK_URL")
    endpoints = [(url, channel) for url, channel in ((bark, "bark"), (webhook, "webhook"))
                 if url and url.startswith("https://")]
    if not endpoints:
        return
    settings = store.settings()
    if settings.get("push_enabled") is not True:
        return
    start, end = settings.get("quiet_start", 22), settings.get("quiet_end", 8)
    hour = datetime.now(TZ).hour
    if (start <= hour < end if start < end else hour >= start or hour < end if start != end else False):
        return
    for item in store.rows("SELECT * FROM notifications WHERE pushed_at IS NULL ORDER BY id LIMIT 10"):
        all_ok = True
        for url, channel in endpoints:
            if store.one("SELECT 1 FROM notification_deliveries WHERE notification_id=? AND channel=?", (item["id"],channel)):
                continue
            data = {"title": item["title"], "body": item["message"], "id": item["dedupe"], "at": item["at"]}
            try:
                response = httpx.post(url, json=data, timeout=10, follow_redirects=False)
                if response.is_success:
                    store.execute("INSERT OR IGNORE INTO notification_deliveries VALUES(?,?,?)", (item["id"],channel,now()))
                else:
                    all_ok = False
            except httpx.HTTPError:
                all_ok = False
        if all_ok:
            store.execute("UPDATE notifications SET pushed_at=? WHERE id=?", (now(), item["id"]))


def daily_digest(store):
    yesterday = (datetime.now(TZ).date() - timedelta(days=1)).isoformat()
    begin, end = day_window(yesterday)
    observed = store.one("""SELECT COUNT(DISTINCT b.id) AS n FROM building_snapshots s JOIN buildings b ON b.id=s.building_id
                          JOIN projects p ON p.id=b.project_id WHERE p.focus=1 AND s.at>=? AND s.at<?""",(begin,end))["n"]
    if not observed:
        return
    changes = store.one("""SELECT COUNT(*) AS n FROM room_status_changes c JOIN rooms r ON c.room_id=r.id
                         JOIN buildings b ON r.building_id=b.id JOIN projects p ON p.id=b.project_id
                         WHERE p.focus=1 AND c.kind='SALE' AND c.confirmed=1 AND c.at>=? AND c.at<?""",(begin,end))["n"]
    with store.connect(write=True) as db:
        store.notify(db, f"digest:{yesterday}", "汉风每日观察摘要",
                     f"{yesterday} 有效快照覆盖 {observed} 栋，观察到 {changes} 条销售状态变化。", now(), "daily")


def finish(store, job, summary, response_ms=None):
    status = "success" if not summary["failed"] else "partial" if summary["successful"] else "failed"
    store.execute("""UPDATE crawl_jobs SET state=?,finished=?,expected=?,successful=?,failed=?,response_ms=?
                     WHERE id=?""", (status, now(), summary["expected"], summary["successful"], summary["failed"], response_ms, job))
    add_log(store, job, {"message": f"{summary['successful']}/{summary['expected']} 条备案记录采集完成"})
    return status


def run_job(store, identifier):
    with lock(store):
        job = store.one("SELECT * FROM crawl_jobs WHERE id=?", (identifier,))
        if not job or job["state"] != "queued":
            return
        store.execute("UPDATE crawl_jobs SET state='running',started=? WHERE id=?", (now(), identifier))

        def checkpoint():
            while True:
                state = store.one("SELECT state FROM crawl_jobs WHERE id=?", (identifier,))["state"]
                if state in {"canceling", "cancelled"}:
                    raise Stopped("用户取消")
                if state != "paused":
                    return
                time.sleep(1)

        def emit(kind, payload):
            at = now()
            if kind == "log":
                add_log(store, identifier, payload, at)
            elif kind == "catalog":
                store.catalog(payload, job["kind"], at, identifier)
            elif kind == "suspect":
                store.suspect(payload, at, identifier)
            elif kind == "observation":
                try:
                    if not store.observation(payload, at, identifier):
                        raise SourceError("原有房源缺失，保留最近有效快照")
                except (ValueError, sqlite3.IntegrityError) as error:
                    raise SourceError("数据库校验失败，保留最近有效记录") from error

        relevant = "SELECT * FROM projects WHERE focus=1"
        known = {p["id"]: p for p in store.rows(relevant)}
        known["building_counts"] = {r["building_id"]: r["n"] for r in store.rows(
            "SELECT building_id, COUNT(*) AS n FROM rooms GROUP BY building_id")}
        verified_signings = [row["id"] for row in store.rows("""
          SELECT id FROM rooms WHERE status='SIGNED' AND json_extract(payload,'$.raw')='已售'
          AND (json_extract(payload,'$.detail_sale_raw') IS NOT NULL OR json_extract(payload,'$.graph_status.label')='已签约')
        """)]
        known_positions = {row["id"]:row["number"] for row in store.rows("""
          SELECT id,number FROM rooms WHERE json_extract(payload,'$.floor_basis')='graph'
        """)}
        ids = [r["target_id"] for r in store.rows("SELECT target_id FROM watchlists WHERE kind='room'")]
        try:
            with YongchengHousingSourceAdapter(checkpoint) as source:
                kind, target = job["kind"], job["target"]
                if kind == "building":
                    building = store.one("SELECT project_id FROM buildings WHERE id=?", (target,))
                    if not building:
                        raise SourceError("楼栋未收录")
                    # A project is the unit of validation when it contains multiple buildings.
                    kind, target = "project", building["project_id"]
                if kind == "room":
                    room = store.one("""SELECT b.project_id FROM rooms r JOIN buildings b ON r.building_id=b.id
                                        WHERE r.id=?""", (target,))
                    if not room:
                        raise SourceError("房源未收录")
                    ids.append(target)
                    kind, target = "project", room["project_id"]
                summary = collect(source, emit, kind=kind, target=target, known=known, detail_ids=ids,
                                  verified_signings=verified_signings, known_positions=known_positions)
                finish(store, identifier, summary, source.last_ms)
        except (Stopped, SourceError) as error:
            status = "cancelled" if isinstance(error, Stopped) else "blocked" if isinstance(error, AccessRestricted) else "failed"
            store.execute("UPDATE crawl_jobs SET state=?,finished=?,error=? WHERE id=?",
                          (status, now(), str(error), identifier))
            add_log(store, identifier, {"level": "ERROR", "message": str(error)})
            if status != "cancelled":
                with store.connect(write=True) as db:
                    store.notify(db, f"job:{identifier}:failure", "数据采集异常", str(error), now(), "failure")
        except Exception as error:
            message = f"采集任务中断（{type(error).__name__}）"
            store.execute("UPDATE crawl_jobs SET state='failed',finished=?,error=? WHERE id=?", (now(), message, identifier))
            add_log(store, identifier, {"level": "ERROR", "message": message})
            raise
    sent_alerts(store)


def run_new(store, kind, target=""):
    identifier = add_job(store, kind, target)
    run_job(store, identifier)
    return identifier


def import_initial(store, path):
    """Import an append-only observation journal once, preserving source observation times."""
    path = Path(path)
    job = "first-live-observation"
    with lock(store):
        existing = store.one("SELECT state FROM crawl_jobs WHERE id=?", (job,))
        if existing and existing["state"] != "running":
            return job
        store.execute("INSERT OR IGNORE INTO crawl_jobs(id,kind,target,state,started) VALUES(?,'focus','','running',?)",
                      (job, now()))
        offset = store.settings().get("initial_journal_offset", 0)
        with path.open("rb") as journal:
            journal.seek(offset)
            while line := journal.readline():
                if not line.endswith(b"\n"):
                    break
                entry = json.loads(line)
                kind, item, at = entry["kind"], entry["data"], entry["at"]
                at = datetime.fromisoformat(at).isoformat(timespec="seconds")
                if not offset:
                    store.execute("UPDATE crawl_jobs SET started=? WHERE id=?", (at, job))
                if kind == "log":
                    add_log(store, job, item, at)
                elif kind == "catalog":
                    store.catalog(item, "focus", at, job)
                elif kind == "observation":
                    first = item["buildings"][0]["building"]["id"]
                    if not store.one("SELECT id FROM building_snapshots WHERE job_id=? AND building_id=?", (job, first)):
                        try:
                            store.observation(item, at, job)
                        except ValueError:
                            add_log(store, job, {"level": "WARNING", "message": "数据库校验未通过，保留最近有效记录"}, at)
                elif kind == "summary":
                    row = store.one("SELECT successful FROM crawl_jobs WHERE id=?", (job,))
                    item = {**item, "successful": row["successful"], "failed": item["expected"] - row["successful"]}
                    finish(store, job, item)
                store.setting("initial_journal_offset", journal.tell())
                offset = journal.tell()
    return job


def next_focus(store, hours=6):
    row = store.one("SELECT started FROM crawl_jobs WHERE kind='focus' AND state NOT IN ('cancelled','interrupted') ORDER BY started DESC LIMIT 1")
    if not row:
        return now()
    return (datetime.fromisoformat(row["started"]) + timedelta(hours=hours)).isoformat(timespec="seconds")
