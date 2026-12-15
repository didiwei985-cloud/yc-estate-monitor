import asyncio
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, timezone
import hmac
import json
import os
from pathlib import Path
import secrets
from typing import Annotated, Literal

from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import APIRouter, BackgroundTasks, Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field, model_validator

from . import analytics as A
from .crawler.yongcheng import SOURCE, SourceError
from .db import BASE, DATA, TZ, day_window, local_day, now, stores
from .demo import seed
from .exports import pdf_response, table_response
from .room_position import with_room_position
from .jobs import JobBusy, add_job, daily_digest, import_initial, next_focus, recover_jobs, run_job, run_new, sent_alerts

Mode = Literal["live", "demo"]
DEFAULTS = {"schedule_enabled": True, "focus_hours": 6,
            "push_enabled": False, "quiet_start": 22, "quiet_end": 8, "preferences": A.PREFERENCES,
            "notification_events": ["room","new_room","permit","failure","daily"]}


def latest(store):
    row = store.one("SELECT MAX(last_verified) AS at FROM buildings")
    return row["at"] if row else None


JOB_SCOPE = "kind NOT IN ('catalog','city')"


def scheduled(store):
    cfg = {**DEFAULTS, **store.settings()}
    if not cfg["schedule_enabled"]:
        return
    recent_status = store.one(f"SELECT state FROM crawl_jobs WHERE {JOB_SCOPE} AND finished IS NOT NULL ORDER BY finished DESC LIMIT 1")
    if recent_status and recent_status["state"] == "blocked":
        return
    if datetime.fromisoformat(next_focus(store, cfg["focus_hours"])) > datetime.now(timezone.utc):
        return
    if store.one("SELECT 1 FROM crawl_jobs WHERE id='first-live-observation' AND state='running'"):
        return
    try:
        run_new(store, "focus")
    except JobBusy:
        return


@asynccontextmanager
async def lifespan(app):
    app.state.stores = stores()
    seed(app.state.stores["demo"])
    worker = None
    if os.getenv("ESTATE_ALLOW_LIVE") == "1" and os.getenv("ESTATE_SCHEDULER") == "1":
        live = app.state.stores["live"]
        try:
            recover_jobs(live)
        except JobBusy:
            pass
        worker = BackgroundScheduler(timezone=TZ, job_defaults={"coalesce": True, "max_instances": 1})
        worker.add_job(scheduled, "interval", minutes=5, args=(live,), id="focus")
        journal = DATA / "first-collection.jsonl"
        initial_job = live.one("SELECT state FROM crawl_jobs WHERE id='first-live-observation'")
        if journal.is_file() and (not initial_job or initial_job["state"]=="running"):
            def reconcile_initial():
                try:
                    import_initial(live, journal)
                except JobBusy:
                    return
                item = live.one("SELECT state FROM crawl_jobs WHERE id='first-live-observation'")
                if item and item["state"]!="running":
                    worker.remove_job("initial")
            worker.add_job(reconcile_initial, "interval", seconds=12, id="initial",
                           next_run_time=datetime.now(TZ))
        worker.add_job(live.backup, "cron", hour=2, minute=15, id="backup")
        worker.add_job(daily_digest, "cron", hour=8, minute=15, args=(live,), id="digest")
        worker.add_job(sent_alerts, "interval", minutes=10, args=(live,), id="push")
        worker.start()
    yield
    if worker:
        worker.shutdown(wait=False)


app = FastAPI(title="永城房产观察", version="0.1.0", lifespan=lifespan)
router = APIRouter(prefix="/api/v1")
DIST = Path(os.getenv("ESTATE_FRONTEND_DIR", BASE / "frontend" / "dist")).resolve()


@app.middleware("http")
async def require_private_access(request: Request, call_next):
    if os.getenv("ESTATE_LAN") == "1":
        import base64
        token = os.getenv("ESTATE_LAN_PASSWORD", "")
        supplied = request.headers.get("authorization", "")
        expected = "Basic " + base64.b64encode(f"estate:{token}".encode()).decode()
        if not token or not hmac.compare_digest(supplied.encode(), expected.encode()):
            return JSONResponse({"detail": "请使用局域网访问凭据"}, status_code=401,
                                headers={"WWW-Authenticate": 'Basic realm="Estate Monitor", charset="UTF-8"',
                                         "Cache-Control": "no-store"})
    elif request.url.hostname not in {"localhost","127.0.0.1","::1","testserver"}:
        if request.url.hostname != os.getenv("ESTATE_TAILSCALE_HOST", ""):
            return JSONResponse({"detail":"仅允许本机访问"},status_code=400)
        # In this mode the app listens on loopback. Serve replaces these headers
        # with verified tailnet identity and marks requests arriving via Funnel.
        expected_login = os.getenv("ESTATE_TAILSCALE_LOGIN", "").encode()
        supplied_login = request.headers.get("Tailscale-User-Login", "").encode()
        if (not expected_login or "Tailscale-Funnel-Request" in request.headers
                or not hmac.compare_digest(supplied_login, expected_login)):
            return JSONResponse({"detail":"请使用已授权的 Tailscale 账号访问"},status_code=403,
                                headers={"Cache-Control":"no-store"})
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        origin = request.headers.get("Origin")
        host = request.headers.get("Host")
        if origin and origin not in {f"http://{host}", f"https://{host}", "http://localhost:17942", "http://127.0.0.1:17942"}:
            return JSONResponse({"detail": "请求来源与服务地址不一致"}, status_code=403)
    response = await call_next(request)
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


def database(request: Request, mode: Mode = "demo"):
    if mode == "live" and os.getenv("ESTATE_ALLOW_LIVE") != "1":
        raise HTTPException(403, "当前服务仅开放演示数据")
    return request.app.state.stores[mode]


DB = Annotated[object, Depends(database)]


def missing(value, message="记录未找到"):
    if not value:
        raise HTTPException(404, message)
    return value


def page(rows, offset, limit):
    return {"items": rows[offset:offset+limit], "total": len(rows), "offset": offset, "limit": limit}


@app.get("/health")
def health():
    return {"ok": True, "timezone": str(TZ)}


@router.get("/system/status")
@router.get("/source/health")
def system(store: DB, mode: Mode = "demo"):
    job = store.one(f"SELECT * FROM crawl_jobs WHERE {JOB_SCOPE} ORDER BY started DESC,rowid DESC LIMIT 1")
    verified = latest(store)
    last_ok = store.one(f"SELECT finished FROM crawl_jobs WHERE {JOB_SCOPE} AND state IN ('success','partial') ORDER BY finished DESC LIMIT 1")
    last_error = store.one(f"SELECT finished,error FROM crawl_jobs WHERE {JOB_SCOPE} AND state IN ('failed','blocked','partial','interrupted') ORDER BY finished DESC LIMIT 1")
    cfg = {**DEFAULTS, **store.settings()}
    return {"mode": mode, "allow_live": os.getenv("ESTATE_ALLOW_LIVE") == "1", "source": SOURCE, "updated": verified, "job": job, "last_success": last_ok,
            "last_error": last_error,
            "stale": bool(verified and datetime.fromisoformat(verified) < datetime.now(timezone.utc) - timedelta(hours=12)),
            "next_focus": next_focus(store, cfg["focus_hours"]) if mode == "live" and os.getenv("ESTATE_SCHEDULER") == "1" and cfg["schedule_enabled"] else None,
            "source_state": "demo" if mode == "demo" else "error" if job and job["state"] in {"failed","blocked"} else
                "online" if verified else "pending"}


class Preferences(BaseModel):
    min_area: float = Field(100, gt=0, le=10000)
    max_area: float = Field(160, gt=0, le=10000)
    ideal_area: float = Field(120, gt=0, le=10000)
    floor: int = Field(9, ge=1, le=100)
    floors: int = Field(10, ge=1, le=100)
    position: str = Field("东边户", min_length=1, max_length=30)
    orientation: str = Field("南", min_length=1, max_length=30)
    min_price: float = Field(5000, ge=0)
    max_price: float = Field(10000, ge=0)

    @model_validator(mode="after")
    def validate_ranges(self):
        if self.min_area > self.max_area or self.min_price > self.max_price or self.floor > self.floors:
            raise ValueError("偏好条件的范围有误")
        return self


class SettingsInput(BaseModel):
    schedule_enabled: bool | None = None
    focus_hours: int | None = Field(None, ge=6, le=168)
    push_enabled: bool | None = None
    quiet_start: int | None = Field(None, ge=0, le=23)
    quiet_end: int | None = Field(None, ge=0, le=23)
    preferences: Preferences | None = None
    notification_events: list[Literal["room","new_room","permit","failure","daily"]] | None = Field(None,max_length=5)


@router.get("/system/settings")
def settings(store: DB):
    current = store.settings()
    return {key: current.get(key,value) for key,value in DEFAULTS.items()}


@router.patch("/system/settings")
def set_settings(payload: SettingsInput, store: DB):
    for key, value in payload.model_dump(exclude_none=True).items():
        store.setting(key, value)
    return settings(store)


@router.get("/projects")
@router.get("/projects/search")
def projects(store: DB, q: str = Query("", max_length=120), focus: bool = False,
             developer: str = Query("", max_length=120), usage: str = Query("",max_length=40), sort: Literal["source", "name", "available", "rate"] = "source",
             offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=500)):
    sql = """SELECT p.*, COUNT(DISTINCT b.id) AS buildings,
           COUNT(CASE WHEN r.usage='住宅' THEN 1 END) AS homes,
           COUNT(CASE WHEN r.usage='住宅' AND r.status='AVAILABLE' THEN 1 END) AS available,
           COUNT(CASE WHEN r.usage='住宅' AND r.status IN ('SIGNED','FILED') THEN 1 END) AS signed,
           EXISTS(SELECT 1 FROM watchlists WHERE kind='project' AND target_id=p.id) AS watched
           FROM projects p LEFT JOIN buildings b ON p.id=b.project_id LEFT JOIN rooms r ON b.id=r.building_id
           WHERE p.listed=1 AND (NOT ? OR p.focus=1) AND
           (NOT ? OR instr(p.name,?) OR instr(p.developer,?) OR EXISTS(
               SELECT 1 FROM project_permits pp JOIN permits t ON t.id=pp.permit_id
               WHERE pp.project_id=p.id AND instr(t.number,?))) AND (NOT ? OR instr(p.developer,?))
           AND (NOT ? OR EXISTS(SELECT 1 FROM buildings bu JOIN rooms ru ON ru.building_id=bu.id
                                WHERE bu.project_id=p.id AND ru.usage=?))
           GROUP BY p.id ORDER BY CAST(p.id AS INTEGER) DESC,p.id"""
    rows = store.rows(sql, (focus, q, q, q, q, developer, developer, usage, usage))
    for row in rows:
        row["rate"] = round(100 * row["signed"] / row["homes"], 2) if row["homes"] else None
    if sort != "source":
        rows.sort(key=(lambda row: row["name"]) if sort == "name" else (lambda row: -(row[sort] if row[sort] is not None else -1)))
    return page(rows, offset, limit)


@router.get("/projects/{identifier}")
def project(identifier: str, store: DB):
    return missing(store.one("SELECT * FROM projects WHERE id=?", (identifier,)), "备案项目未收录")


@router.get("/projects/{identifier}/statistics")
def project_stats(identifier: str, store: DB, usage: str = "住宅"):
    project(identifier, store)
    return A.statistics(A.room_list(store, project=identifier), usage)


@router.get("/projects/{identifier}/permits")
def project_permits(identifier: str, store: DB):
    project(identifier, store)
    return store.rows("""SELECT z.* FROM permits z JOIN project_permits pp ON z.id=pp.permit_id
                         WHERE pp.project_id=? ORDER BY z.number""", (identifier,))


@router.get("/permits")
def permits(store: DB, focus: bool = False):
    return store.rows("""SELECT z.*,group_concat(DISTINCT b.name) AS buildings FROM permits z
       JOIN project_permits pp ON z.id=pp.permit_id JOIN projects p ON pp.project_id=p.id
       LEFT JOIN building_permits bp ON z.id=bp.permit_id LEFT JOIN buildings b ON b.id=bp.building_id
       WHERE NOT ? OR p.focus=1 GROUP BY z.id ORDER BY z.number DESC""", (focus,))


def building_rows(store, project_id=None, focus=False):
    return store.rows("""SELECT b.*,p.name AS project_name,p.url AS project_url,p.focus,p.developer,p.address,
        COUNT(r.id) AS rows,COUNT(CASE WHEN r.usage='住宅' THEN 1 END) AS homes,
        COUNT(CASE WHEN r.usage='住宅' AND r.status='AVAILABLE' THEN 1 END) AS available,
        COUNT(CASE WHEN r.usage='住宅' AND r.status IN ('SIGNED','FILED') THEN 1 END) AS signed,
        (SELECT group_concat(z.number, '、') FROM building_permits bp JOIN permits z ON bp.permit_id=z.id
           WHERE bp.building_id=b.id) AS permits
        FROM buildings b JOIN projects p ON p.id=b.project_id LEFT JOIN rooms r ON r.building_id=b.id
        WHERE (? IS NULL OR p.id=?) AND (NOT ? OR (p.focus=1 AND p.listed=1))
        GROUP BY b.id ORDER BY CAST(b.id AS INTEGER) DESC,b.id""", (project_id, project_id, focus))


@router.get("/buildings")
def buildings(store: DB, focus: bool = False):
    return building_rows(store, focus=focus)


@router.get("/buildings/area-profiles")
def building_area_profiles(store: DB):
    return store.rows("""
      SELECT b.id AS building_id,r.usage,r.area,COUNT(*) AS rooms,
             SUM(CASE WHEN r.status='AVAILABLE' THEN 1 ELSE 0 END) AS available
      FROM rooms r JOIN buildings b ON b.id=r.building_id JOIN projects p ON p.id=b.project_id
      WHERE p.focus=1 AND p.listed=1 AND r.area>0
      GROUP BY b.id,r.usage,r.area
      ORDER BY b.id,CASE WHEN r.usage='住宅' THEN 0 ELSE 1 END,r.usage,r.area
    """)


@router.get("/projects/{identifier}/buildings")
def project_buildings(identifier: str, store: DB):
    project(identifier, store)
    return building_rows(store, project_id=identifier)


@router.get("/buildings/{identifier}")
def building(identifier: str, store: DB):
    return missing(store.one("""SELECT b.*, p.url AS project_url FROM buildings b JOIN projects p ON p.id=b.project_id
                                WHERE b.id=?""", (identifier,)), "楼栋未收录")


@router.get("/buildings/{identifier}/statistics")
def building_stats(identifier: str, store: DB, usage: str = "住宅"):
    building(identifier, store)
    return A.statistics(A.room_list(store, building=identifier), usage)


@router.get("/buildings/{identifier}/snapshots")
def snapshots(identifier: str, store: DB):
    building(identifier, store)
    return store.rows("SELECT id,at,room_count FROM building_snapshots WHERE building_id=? ORDER BY at DESC,id DESC", (identifier,))


@router.get("/buildings/{identifier}/matrix")
@router.get("/buildings/{identifier}/rooms")
def matrix(identifier: str, store: DB, day: date | None = None):
    info = building(identifier, store)
    snapshot = None
    if day:
        begin, end = day_window(day.isoformat())
        snapshot = store.one("""SELECT id,at,room_count FROM building_snapshots WHERE building_id=? AND at>=? AND at<?
                                ORDER BY at DESC,id DESC LIMIT 1""", (identifier, begin, end))
        if not snapshot:
            nearest = store.one("""SELECT id,at,room_count FROM building_snapshots WHERE building_id=?
                                   ORDER BY ABS(julianday(at)-julianday(?)),id DESC LIMIT 1""", (identifier, begin))
            return {"building": info, "items": [], "snapshot": None, "nearest": nearest,
                    "nearest_day": local_day(nearest["at"]) if nearest else None}
    items = A.room_list(store, building=identifier, date_snapshot=snapshot["id"] if snapshot else None)
    if snapshot:
        for item in items:
            item["last_verified"] = snapshot["at"]
            item["available_since"] = None
    return {"building":info, "items":items, "snapshot":snapshot, "nearest":None}


@router.get("/rooms")
def rooms(store: DB, q: str = Query("", max_length=120), project_id: str | None = None, building_id: str | None = None,
          status: str | None = None, usage: str | None = None, floor: int | None = None, unit: str | None = None,
          min_area: float | None = Query(None, ge=0), max_area: float | None = Query(None, ge=0), watched: bool = False,
          focus: bool = False, offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=500)):
    return page(A.room_list(store, project_id, building_id, q, status, usage, floor, unit, min_area, max_area, watched, focus),
                offset, limit)


def one_room(identifier, store):
    return missing(next(iter(A.room_list(store, ids=[identifier])), None), "房源未收录")


class CompareInput(BaseModel):
    ids: list[str] = Field(min_length=2, max_length=6)


@router.post("/rooms/compare")
def compare(payload: CompareInput, store: DB):
    if len(set(payload.ids)) != len(payload.ids):
        raise HTTPException(422, "请提供不同的房源")
    prefs = {**A.PREFERENCES, **store.settings().get("preferences", {})}
    items = []
    for identifier in payload.ids:
        room = one_room(identifier, store)
        peer = A.statistics(A.room_list(store, building=room["building_id"], min_area=max(0, (room["area"] or 0) - 5),
                                        max_area=(room["area"] or 0) + 5))
        quote = A.budget(room["area"], room["effective_price"], 1, .3, .03, 30) if room["area"] and room["effective_price"] else {}
        items.append({**room, **A.score(room, prefs), "available_days": A.available_days(room),
                      "total_quote":quote.get("total"),"down_payment":quote.get("down_payment"),"payment":quote.get("payment"),
                      "building_rate": building_stats(room["building_id"], store)["rate"], "peer_rate": peer["rate"],
                      "notes": store.rows("SELECT * FROM room_notes WHERE room_id=? ORDER BY id DESC", (identifier,))})
    return items


@router.get("/rooms/{identifier}")
def room_details(identifier: str, store: DB):
    room = one_room(identifier, store)
    return {**room, "available_days": A.available_days(room),
            "history": A.changed(store, days=36500, target=identifier),
            "notes": store.rows("SELECT * FROM room_notes WHERE room_id=? ORDER BY id DESC", (identifier,))}


@router.get("/rooms/{identifier}/history")
def room_history(identifier: str, store: DB):
    room = one_room(identifier, store)
    return [dict(at=row["at"], hash=row["hash"], **with_room_position(json.loads(row["payload"]), room["floors"]))
            for row in store.rows(
                """SELECT b.at,s.hash,s.payload FROM room_snapshots s JOIN building_snapshots b ON s.snapshot_id=b.id
                   WHERE s.room_id=? ORDER BY b.at DESC,b.id DESC LIMIT 365""", (identifier,))]


class ManualInput(BaseModel):
    position: str | None = Field(None, max_length=50)
    orientation: str | None = Field(None, max_length=50)
    layout: str | None = Field(None, max_length=50)


@router.patch("/rooms/{identifier}/manual-information")
def save_manual(identifier: str, payload: ManualInput, store: DB):
    one_room(identifier, store)
    previous = store.one("SELECT position,orientation,layout FROM room_manual WHERE room_id=?", (identifier,)) or {}
    fields = {"position":None, "orientation":None, "layout":None, **previous, **payload.model_dump(exclude_unset=True)}
    store.execute("""INSERT INTO room_manual VALUES(?,?,?,?,?) ON CONFLICT(room_id) DO UPDATE SET
                  position=excluded.position,orientation=excluded.orientation,layout=excluded.layout,at=excluded.at""",
                  (identifier, fields["position"], fields["orientation"], fields["layout"], now()))
    return one_room(identifier, store)


class NoteInput(BaseModel):
    note: str = Field(min_length=1, max_length=2000)


@router.post("/rooms/{identifier}/notes")
def save_note(identifier: str, payload: NoteInput, store: DB):
    one_room(identifier, store)
    return {"id": store.execute("INSERT INTO room_notes(room_id,note,at) VALUES(?,?,?)", (identifier, payload.note, now()))}


class PriceInput(BaseModel):
    unit_price: float = Field(gt=0, le=1e8)
    discount: float = Field(1, gt=0, le=1)
    category: Literal["售楼处报价","优惠后报价","用户录入","未核实"] = "用户录入"
    source: str = Field(min_length=1, max_length=200)


@router.get("/rooms/{identifier}/prices")
def prices(identifier: str, store: DB):
    one_room(identifier, store)
    return store.rows("SELECT * FROM price_records WHERE room_id=? ORDER BY id DESC", (identifier,))


@router.post("/rooms/{identifier}/prices")
def save_price(identifier: str, payload: PriceInput, store: DB):
    one_room(identifier, store)
    return {"id": store.execute("INSERT INTO price_records(room_id,unit_price,discount,category,source,at) VALUES(?,?,?,?,?,?)",
                               (identifier, payload.unit_price,payload.discount,payload.category,payload.source,now()))}


@router.get("/prices")
def all_prices(store: DB):
    return store.rows("""SELECT pr.*,r.number,b.name AS building FROM price_records pr JOIN rooms r ON pr.room_id=r.id
                         JOIN buildings b ON r.building_id=b.id ORDER BY pr.id DESC""")


@router.get("/analytics/dashboard")
def dashboard(store: DB, focus: bool = False, usage: str = "住宅"):
    all_buildings = building_rows(store, focus=focus)
    stats = A.statistics(A.room_list(store, focus=focus), usage)
    scope = " AND focus=1" if focus else ""
    count = store.one(f"SELECT COUNT(*) AS total,COUNT(last_verified) AS covered FROM projects WHERE listed=1{scope}")
    records = store.one(f"SELECT MIN(first_seen) AS since,MAX(last_verified) AS updated FROM projects WHERE listed=1{scope}")
    events = [c for c in A.changed(store, days=30, focus=focus) if not usage or c["usage"] == usage]
    stats.update(projects=count["total"], covered=count["covered"], buildings=len(all_buildings), **records)
    stats["seven"] = sum(local_day(c["at"]) >= (datetime.now(TZ).date()-timedelta(days=6)).isoformat() and
                         c["kind"] == "SALE" and c["current"] in A.SIGNED and c["previous"] not in A.SIGNED for c in events)
    stats["thirty"] = sum(c["kind"] == "SALE" and c["current"] in A.SIGNED and c["previous"] not in A.SIGNED for c in events)
    stats["watched"] = store.one("SELECT COUNT(*) AS n FROM watchlists WHERE kind='room'")["n"]
    stats["changes"] = events[:10]
    stats["recent_available"] = sum(c["kind"] == "SALE" and c["current"] == "AVAILABLE" and c["previous"] in
                                    {"SUBSCRIBED","SIGNED","FILED","SOLD"} for c in events)
    return stats


@router.get("/analytics/trends")
def trends(store: DB, days: int = Query(30, ge=1, le=365), focus: bool = False, project_id: str | None = None,
           start: date | None = None, end: date | None = None):
    stop = end or datetime.now(TZ).date()
    begin = start or stop - timedelta(days=days-1)
    if (stop - begin).days not in range(365):
        raise HTTPException(422, "请选择有效的日期区间，最多 365 天")
    lower = day_window(begin.isoformat())[0]
    upper = day_window(stop.isoformat())[1]
    points = {}
    for row in store.rows("""SELECT s.building_id,s.at,s.room_count,
         SUM(CASE WHEN json_extract(rs.payload,'$.usage')='住宅' THEN 1 ELSE 0 END) AS homes,
         SUM(CASE WHEN json_extract(rs.payload,'$.usage')='住宅' AND json_extract(rs.payload,'$.status')='AVAILABLE' THEN 1 ELSE 0 END) AS available,
         SUM(CASE WHEN json_extract(rs.payload,'$.usage')='住宅' AND json_extract(rs.payload,'$.status') IN ('SIGNED','FILED') THEN 1 ELSE 0 END) AS signed
         FROM building_snapshots s JOIN buildings b ON s.building_id=b.id JOIN projects p ON b.project_id=p.id
         JOIN room_snapshots rs ON rs.snapshot_id=s.id WHERE s.at>=? AND s.at<? AND (NOT ? OR p.focus=1)
         AND (? IS NULL OR p.id=?) GROUP BY s.id ORDER BY s.at,s.id""", (lower, upper, focus, project_id, project_id)):
        points.setdefault(local_day(row["at"]), {})[row["building_id"]] = row
    events = A.changed(store, focus=focus, project=project_id, start=lower, end=upper)
    result = []
    for d, observations in sorted(points.items()):
        changes = [c for c in events if c["confirmed"] and c["kind"] == "SALE" and c["usage"] == "住宅" and local_day(c["at"]) == d]
        available = sum(r["available"] for r in observations.values())
        homes = sum(r["homes"] for r in observations.values())
        signed = sum(r["signed"] for r in observations.values())
        new = sum(c["current"] in A.SIGNED and c["previous"] not in A.SIGNED for c in changes)
        lost = sum(c["previous"] in A.SIGNED and c["current"] not in A.SIGNED for c in changes)
        result.append({"day":d, "covered_buildings":len(observations), "available":available, "signed":signed,
                       "homes":homes,"rate":round(100*signed/homes,2) if homes else None,
                       "new":new, "new_signed":sum(c["current"]=="SIGNED" and c["previous"] not in A.SIGNED for c in changes), "net":new-lost,
                       "filed":sum(c["current"]=="FILED" for c in changes),
                       "reavailable":sum(c["current"]=="AVAILABLE" and c["previous"] in {"SUBSCRIBED","SIGNED","FILED","SOLD"} for c in changes)})
    return result


@router.get("/analytics/inventory")
def inventory(store: DB, focus: bool = False, project_id: str | None = None):
    stats = A.statistics(A.room_list(store, focus=focus, project=project_id))
    history = trends(store, 31, focus, project_id)
    net = sum(point["net"] for point in history[1:])
    complete = len(history) == 31 and all(point["covered_buildings"] == history[-1]["covered_buildings"] for point in history)
    return {**stats, "buildings":building_rows(store, project_id, focus), "net_30_days":net if complete else None,
            "estimated_months":round(stats["available"]/net,2) if complete and net > 0 else None}


@router.get("/analytics/area-distribution")
@router.get("/analytics/floor-distribution")
def distributions(request: Request, store: DB, focus: bool = False, project_id: str | None = None):
    items = A.room_list(store, focus=focus, project=project_id, usage="住宅")
    bins = {}
    by_floor = request.url.path.endswith("floor-distribution")
    for item in items:
        if by_floor:
            key = f"{item['floor']} 层" if item["floor"] else "未知"
        else:
            area = item["area"]
            key = ("未知" if area is None else "100㎡以下" if area < 100 else "100–120㎡" if area < 120 else
                   "120–140㎡" if area < 140 else "140–160㎡" if area < 160 else "160㎡及以上")
        bins.setdefault(key, []).append(item)
    return [{"label":key, **A.statistics(value)} for key,value in sorted(bins.items(), key=lambda kv: (
        int(kv[0].split()[0]) if by_floor and kv[0] != "未知" else kv[0] if not by_floor else 999))]


@router.get("/analytics/reavailable")
def reavailable(store: DB, focus: bool = False):
    return [row for row in A.changed(store, focus=focus, days=90)
            if row["kind"] == "SALE" and row["current"] == "AVAILABLE" and row["previous"] in {"SUBSCRIBED","SIGNED","FILED","SOLD"}]


@router.get("/analytics/long-term-available")
def long_available(store: DB, days: Literal[30, 60, 90, 180] = 30, focus: bool = False):
    return [{**room, "available_days":A.available_days(room)}
            for room in A.room_list(store, focus=focus, usage="住宅",status="AVAILABLE")
            if (A.available_days(room) or 0) >= days]


@router.post("/analytics/match-rooms")
def match(store: DB, payload: Preferences | None = None, focus: bool = True, limit: int = Query(100, ge=1, le=500)):
    prefs = payload.model_dump() if payload else {**A.PREFERENCES, **store.settings().get("preferences", {})}
    items = A.room_list(store, focus=focus, usage="住宅", status="AVAILABLE",
                        min_area=prefs["min_area"], max_area=prefs["max_area"])
    candidates = [{**room, **A.score(room,prefs)} for room in items if room.get("restriction") in (None,"CLEAR") and
                  room.get("mortgage") != "MORTGAGED" and not room.get("missing")]
    candidates.sort(key=lambda r: (-r["score"],abs(r["area"]-prefs["ideal_area"]),-r["completeness"]))
    return page(candidates,0,limit)


@router.get("/analytics/selection-inventory")
def selection_inventory(store: DB):
    # All residential doors are needed to resolve the building's plan layout before filtering.
    fields = ("id", "building_id", "building_name", "number", "unit", "floor", "floors", "usage",
              "area", "status", "status_label", "restriction", "mortgage", "missing", "watched")
    return {"items": [{key: room.get(key) for key in fields}
                      for room in A.room_list(store, focus=True, usage="住宅")]}


class BudgetInput(BaseModel):
    area: float = Field(gt=0, le=1e5)
    price: float = Field(gt=0, le=1e8)
    discount: float = Field(1, gt=0, le=1)
    down: float = Field(.3, ge=0, le=1)
    rate: float = Field(.03, ge=0, le=1)
    years: int = Field(30, ge=1, le=50)


@router.post("/analytics/budget")
def calculate(payload: BudgetInput):
    return A.budget(**payload.model_dump())


class ReportInput(BaseModel):
    room_id: str | None = None
    project_id: str | None = None
    compare_ids: list[str] = Field(default_factory=list, max_length=6)


@router.post("/analytics/negotiation-report")
def negotiation(payload: ReportInput, store: DB):
    room = one_room(payload.room_id,store) if payload.room_id else None
    if payload.project_id:
        project(payload.project_id, store)
    project_id = room["project_id"] if room else payload.project_id
    focus = project_id is None
    stats = dashboard(store,focus) if focus else project_stats(project_id,store)
    comparable = [] if not room or not room["area"] else [p for p in A.room_list(
        store, usage="住宅",status="AVAILABLE", focus=bool(room["focus"]),
        min_area=max(0,room["area"]-5),max_area=room["area"]+5) if p["id"] != room["id"] and p["restriction"] in {None,"CLEAR"}]
    peers = comparable[:15]
    events = [c for c in A.changed(store, focus=focus, project=project_id) if c["confirmed"] and c["kind"] == "SALE"]
    recent = sum(c["current"] in A.SIGNED and c["previous"] not in A.SIGNED for c in events)
    return {"room":room,"statistics":stats,"recent_signed":recent,
            "released":sum(c["current"]=="AVAILABLE" and c["previous"] in {"SIGNED","FILED","SOLD","SUBSCRIBED"} for c in events),
            "available_days":A.available_days(room) if room else None,
            "same_building_available":sum(p["building_id"]==room["building_id"] for p in comparable) if room else None,
            "same_floor_available":sum(p["floor"]==room["floor"] and p["project_id"]==room["project_id"] for p in comparable) if room and room["floor"] else None,
            "peers":peers,"quotes":prices(room["id"],store) if room else [],
            "questions":["待确认现场认购和最新可售情况","核对户型图、朝向和边户位置","询问报价有效期、折扣条件及附加费用"],
            "source":room["url"] if room else SOURCE}


@router.get("/changes")
@router.get("/projects/{identifier}/changes")
def changes(store: DB, identifier: str | None = None, days: int = Query(30, ge=1, le=3650), focus: bool = False,
            offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=500)):
    if identifier:
        project(identifier,store)
    return page(A.changed(store,days,identifier,focus=focus),offset,limit)


@router.get("/projects/{identifier}/timeline")
def timeline(identifier: str, store: DB):
    project(identifier,store)
    return store.rows("""SELECT s.at,s.room_count,b.name,b.id AS building_id FROM building_snapshots s
       JOIN buildings b ON s.building_id=b.id WHERE b.project_id=? ORDER BY s.at DESC LIMIT 1000""", (identifier,))


class WatchInput(BaseModel):
    kind: Literal["room","project"] = "room"
    target_id: str = Field(min_length=1,max_length=50)


@router.get("/watchlists")
def watchlists(store: DB):
    return {"items":store.rows("SELECT * FROM watchlists ORDER BY at DESC"),
            "rooms":A.room_list(store,watched=True),
            "projects":store.rows("SELECT p.* FROM projects p JOIN watchlists w ON w.target_id=p.id WHERE w.kind='project'")}


@router.post("/watchlists")
def watch(payload: WatchInput, store: DB):
    (one_room if payload.kind == "room" else project)(payload.target_id,store)
    store.execute("INSERT OR IGNORE INTO watchlists(kind,target_id,at) VALUES(?,?,?)",(payload.kind,payload.target_id,now()))
    return store.one("SELECT * FROM watchlists WHERE kind=? AND target_id=?",(payload.kind,payload.target_id))


@router.delete("/watchlists/{identifier}")
def unwatch(identifier: int, store: DB):
    store.execute("DELETE FROM watchlists WHERE id=?",(identifier,))
    return {"ok":True}


class NotificationInput(BaseModel):
    read: bool


@router.get("/notifications")
def notifications(store: DB, offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=500)):
    return page(store.rows("SELECT id,title,message,at,read,pushed_at FROM notifications ORDER BY id DESC"),offset,limit)


@router.patch("/notifications/{identifier}")
def mark_notification(identifier: int, payload: NotificationInput, store: DB):
    missing(store.one("SELECT id FROM notifications WHERE id=?",(identifier,)))
    store.execute("UPDATE notifications SET read=? WHERE id=?",(payload.read,identifier))
    return {"ok":True}


@router.post("/notifications/test")
def test_notification(store: DB):
    with store.connect(write=True) as db:
        store.notify(db,secrets.token_hex(12),"测试通知","应用内通知测试",now())
    return {"ok":True}


class JobInput(BaseModel):
    kind: Literal["focus","project","building","room"]
    target: str = Field("",max_length=120)


@router.post("/crawl/jobs",status_code=202)
def start_job(payload: JobInput, background: BackgroundTasks, store: DB, mode: Mode = "demo"):
    if mode == "demo":
        raise HTTPException(409,"演示模式无法运行真实采集")
    if payload.kind in {"project","building","room"} and not payload.target.strip():
        raise HTTPException(422,"请指定采集目标")
    if store.one("SELECT 1 FROM crawl_jobs WHERE id='first-live-observation' AND state='running'"):
        raise HTTPException(409,"首次基线正在采集")
    try:
        identifier = add_job(store,payload.kind,payload.target.strip())
    except JobBusy as error:
        raise HTTPException(409,str(error)) from error
    except SourceError as error:
        raise HTTPException(422,str(error)) from error
    background.add_task(run_job,store,identifier)
    return {"id":identifier,"state":"queued"}


@router.get("/crawl/jobs")
def jobs(store: DB, offset: int = Query(0,ge=0),limit: int = Query(30,ge=1,le=100)):
    return page(store.rows(f"SELECT * FROM crawl_jobs WHERE {JOB_SCOPE} ORDER BY started DESC,rowid DESC"),offset,limit)


@router.get("/crawl/jobs/{identifier}")
def job_info(identifier: str,store: DB):
    return missing(store.one(f"SELECT * FROM crawl_jobs WHERE {JOB_SCOPE} AND id=?",(identifier,)))


@router.post("/crawl/jobs/{identifier}/{action}")
def control_job(identifier: str, action: Literal["cancel","pause","resume"], store: DB):
    valid = {"pause":({"running"},"paused"),"resume":({"paused"},"running"),
             "cancel":({"queued","running","paused"},"canceling")}
    if identifier == "first-live-observation":
        raise HTTPException(409,"首次采集由本地初始化进程执行")
    job_info(identifier,store)
    sources, dest = valid[action]
    with store.connect(write=True) as db:
        status = db.execute("SELECT state FROM crawl_jobs WHERE id=?",(identifier,)).fetchone()[0]
        if status not in sources:
            raise HTTPException(409,"当前状态无法执行此操作")
        db.execute("UPDATE crawl_jobs SET state=?,finished=? WHERE id=?",
                   ("cancelled" if status=="queued" else dest,now() if status=="queued" else None,identifier))
    return job_info(identifier,store)


@router.get("/crawl/jobs/{identifier}/logs")
def logs(identifier: str,store: DB, after: int = Query(0,ge=0)):
    job_info(identifier,store)
    return store.rows("SELECT * FROM crawl_logs WHERE job_id=? AND id>? ORDER BY id LIMIT 500",(identifier,after))


@router.get("/crawl/jobs/{identifier}/stream")
async def stream(identifier: str,request: Request,store: DB):
    job_info(identifier,store)
    try:
        cursor = max(0,int(request.headers.get("Last-Event-ID","0")))
    except ValueError:
        cursor = 0
    async def events():
        nonlocal cursor
        while not await request.is_disconnected():
            for row in await asyncio.to_thread(logs,identifier,store,cursor):
                cursor = row["id"]
                yield f"id: {cursor}\ndata: {json.dumps(row,ensure_ascii=False)}\n\n"
            job = await asyncio.to_thread(job_info,identifier,store)
            if job["state"] not in {"queued","running","paused","canceling"}:
                yield f"event: finished\ndata: {json.dumps(job,ensure_ascii=False)}\n\n"
                return
            yield ": connected\n\n"
            await asyncio.sleep(2)
    return StreamingResponse(events(),media_type="text/event-stream",headers={"X-Accel-Buffering":"no"})


def export_room(room):
    return {"备案项目":room["project_name"],"楼栋":room["building_name"],"单元":room["unit"],"房号":room["number"],
            "楼层":room["floor"] if room["floor"] is not None else (room.get("graph_position") or {}).get("floor_label"),
            "楼层来源":room.get("floor_basis"),"建筑面积":room["area"],"套内面积":room["interior"],
            "用途":room["usage"],"标准状态":room["status_label"],"原始状态":room["raw"],"抵押":room["mortgage"],
            "交易限制":room["restriction"],"最近观察":room["last_verified"],"来源":room["url"]}


class SelectionExportRoom(BaseModel):
    district: str | None = Field(None, max_length=12)
    building: str = Field(max_length=140)
    number: str = Field(max_length=80)
    unit: str | None = Field(None, max_length=40)
    floor: int | None = None
    floors: int | None = None
    sale_area: float | None = Field(None, gt=0, le=1e7)
    public_area: float | None = Field(None, gt=0, le=1e7)
    wing: str | None = Field(None, max_length=16)
    side: str | None = Field(None, max_length=16)
    building_side: str | None = Field(None, max_length=16)
    position_basis: Literal["已确认", "按图推排", "模拟户位"] | None = None
    status: str = Field(max_length=40)
    restriction: str | None = Field(None, max_length=40)
    mortgage: str | None = Field(None, max_length=40)
    missing: bool = False


class SelectionExport(BaseModel):
    items: list[SelectionExportRoom] = Field(min_length=1, max_length=10000)


@router.post("/export/selection")
def export_selection(payload: SelectionExport, store: DB, mode: Mode = "demo"):
    sale_area_label = "模拟出售面积（㎡）" if mode == "demo" else "筛选面积（㎡）"
    rows = [{
        "分区": room.district, "楼栋": room.building, "单元": room.unit, "房号": room.number,
        "楼层": room.floor, "楼栋总层数": room.floors, sale_area_label: room.sale_area,
        "公示建筑面积（㎡）": room.public_area, "单元位置": room.wing, "单元户位": room.side,
        "整栋位置": room.building_side, "户位依据": room.position_basis, "销售状态": room.status,
        "交易限制": room.restriction, "抵押": room.mortgage, "最近缺失": "待核实" if room.missing else None,
    } for room in payload.items]
    return table_response("selection", rows, "xlsx", mode, latest(store), notes=(
        ("导出范围", "智能选房当前筛选结果，包含全部分页"),
        ("面积来源", "模拟出售面积与模拟备案面积均为虚构" if mode == "demo" else "按公开建筑面积筛选"),
        ("户位依据", "按已确认位置或按图推排"),
    ))


@router.get("/export/{resource}")
def export(resource: Literal["projects","rooms","changes","statistics","comparison"], store: DB, mode: Mode = "demo",
           format: Literal["csv","xlsx"] = "csv", building_id: str | None = None, focus: bool = False,
           ids: str = Query("",max_length=500), day: date | None = None):
    if resource=="rooms":
        identifiers = [value for value in ids.split(",") if value][:6]
        items = matrix(building_id,store,day)["items"] if building_id and day else A.room_list(store,building=building_id,focus=focus,ids=identifiers)
        rows = [export_room(item) for item in items]
    elif resource=="comparison":
        identifiers = [value for value in ids.split(",") if value]
        if not 2 <= len(identifiers) <= 6:
            raise HTTPException(422,"请选择 2–6 套房源")
        rows = [{**export_room(room), "人工边户":room["manual_position"], "人工朝向":room["manual_orientation"],
                 "户型":room["manual_layout"] or room.get("layout"),"楼栋总层数":room["floors"],
                 "优惠后单价":room["effective_price"],"优惠后总价":room["total_quote"],"首付款（30%）":room["down_payment"],
                 "月供（年利率3%，30年）":room["payment"],"连续可售观测天数":room["available_days"],
                 "楼栋网签备案率（%）":room["building_rate"],"同面积段网签备案率（%）":room["peer_rate"],
                 "选房匹配":room["score"],"数据完整度":room["completeness"],
                 "个人备注":"；".join(note["note"] for note in room["notes"])}
                for room in compare(CompareInput(ids=identifiers),store)]
    elif resource=="projects":
        rows = store.rows("SELECT id,name,developer,address,url,last_verified FROM projects WHERE listed=1 AND (NOT ? OR focus=1)",(focus,))
    elif resource=="changes":
        rows = A.changed(store,days=36500,focus=focus)
    else:
        rows = [dashboard(store,focus)]
        rows = [{key:value for key,value in row.items() if not isinstance(value,(list,dict))} for row in rows]
    return table_response(resource,rows,format,mode,latest(store))


@router.post("/export/report")
def export_report(payload: ReportInput, store: DB, mode: Mode = "demo"):
    if payload.compare_ids:
        if len(payload.compare_ids) < 2:
            raise HTTPException(422,"至少需要两套房源")
        items = compare(CompareInput(ids=payload.compare_ids),store)
        return pdf_response("compare","购房对比报告",["数据模式：" + ("演示" if mode=="demo" else "公开信息及标明的人工录入"),now(),
            *[f"{item['building_name']} · {item['number']}｜{item['area']}㎡｜{item['status_label']}｜偏好评分 {item['score']}" for item in items],
            *[item["url"] for item in items if item["url"]]])
    report = negotiation(payload,store)
    stats = report["statistics"]
    return pdf_response("analysis","购房观察报告",["数据模式：" + ("演示" if mode=="demo" else "公开观察"),
        f"生成时间 {now()} · 最近有效采集 {latest(store) or '待采集'}",
        f"已覆盖住宅 {stats['total']} 套，公开状态可售 {stats['available']} 套",
        f"已签约或备案 {stats['signed']} 套。已售单列。", "近30天新观察到的签约或备案 " + str(report["recent_signed"]),
        *report["questions"],report["source"]])


@router.post("/system/backup")
def backup(store: DB):
    return {"name":store.backup().name}


app.include_router(router)


@app.get("/{path:path}",include_in_schema=False)
def frontend(path: str):
    if path.startswith(("api/","assets/")) and not (DIST / path).is_file():
        raise HTTPException(404)
    target = (DIST / path).resolve()
    if DIST in target.parents and target.is_file():
        return FileResponse(target)
    index = DIST / "index.html"
    if index.is_file():
        return FileResponse(index)
    raise HTTPException(404,"前端构建尚未安装，请运行 make build")
