from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import sqlite3
from zoneinfo import ZoneInfo

from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from .room_position import room_position

BASE = Path(__file__).resolve().parents[2]
DATA = Path(os.environ.get("ESTATE_DATA_DIR", BASE / "data")).resolve()
TZ = ZoneInfo("Asia/Shanghai")
MIGRATIONS = Path(__file__).with_name("migrations")


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def local_day(value=None):
    return datetime.fromisoformat(value or now()).astimezone(TZ).date().isoformat()


def day_window(day):
    begin = datetime.fromisoformat(day).replace(tzinfo=TZ)
    return tuple(value.astimezone(timezone.utc).isoformat(timespec="seconds")
                 for value in (begin, begin + timedelta(days=1)))


def pack(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.engine = create_engine("sqlite+pysqlite://", creator=self.open, poolclass=NullPool)
        with self.connect() as db:
            db.execute("PRAGMA journal_mode = WAL")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            for migration in sorted(MIGRATIONS.glob("*.sql")):
                target = int(migration.name.split("_", 1)[0])
                if target > version:
                    db.executescript(f"BEGIN IMMEDIATE;\n{migration.read_text()}\nPRAGMA user_version = {target};\nCOMMIT;")

    def open(self):
        db = sqlite3.connect(self.path, timeout=20, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        db.create_function("observed_floor", 2, lambda number, floors: room_position(number, floors=floors)[1],
                           deterministic=True)
        db.create_function("observed_unit", 2, lambda number, unit: room_position(number, unit)[0],
                           deterministic=True)
        return db

    @contextmanager
    def connect(self, write=False):
        db = self.engine.raw_connection()
        try:
            if write:
                db.execute("BEGIN IMMEDIATE")
            yield db
            if write:
                db.commit()
        except BaseException:
            if write:
                db.rollback()
            raise
        finally:
            db.close()

    def rows(self, sql, params=()):
        with self.connect() as db:
            return [dict(row) for row in db.execute(sql, params)]

    def one(self, sql, params=()):
        with self.connect() as db:
            row = db.execute(sql, params).fetchone()
            return dict(row) if row else None

    def execute(self, sql, params=()):
        with self.connect(write=True) as db:
            return db.execute(sql, params).lastrowid

    def settings(self):
        return {row["key"]: json.loads(row["value"]) for row in self.rows("SELECT * FROM system_settings")}

    def setting(self, key, value):
        self.execute("""INSERT INTO system_settings VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value""",
                     (key, pack(value)))

    @staticmethod
    def put_projects(db, projects, at):
        db.executemany("""
          INSERT INTO projects(id,name,developer,address,url,focus,first_seen,last_seen)
          VALUES(:id,:name,:developer,:address,:url,:focus,:at,:at)
          ON CONFLICT(id) DO UPDATE SET name=excluded.name,developer=excluded.developer,address=excluded.address,
            url=excluded.url,focus=excluded.focus,listed=1,last_seen=excluded.last_seen
        """, [{**p, "at": at} for p in projects])

    def catalog(self, projects, kind, at, job):
        with self.connect(write=True) as db:
            if kind in {"focus", "catalog", "city"}:
                condition = " WHERE focus=1" if kind == "focus" else ""
                db.execute("UPDATE projects SET listed=0" + condition)
            self.put_projects(db, projects, at)
            db.execute("UPDATE crawl_jobs SET expected=? WHERE id=?", (len(projects), job))

    @staticmethod
    def notify(db, key, title, message, at, event=None):
        if event:
            setting = db.execute("SELECT value FROM system_settings WHERE key='notification_events'").fetchone()
            if setting and event not in json.loads(setting[0]):
                return
        db.execute("INSERT OR IGNORE INTO notifications(dedupe,title,message,at) VALUES(?,?,?,?)", (key, title, message, at))

    def suspect(self, entry, at, job):
        with self.connect(write=True) as db:
            return self.note_missing(db, entry["building"], entry["rooms"], at, job)

    @staticmethod
    def note_missing(db, building, rooms, at, job):
        previous = {row["id"]: row for row in db.execute(
            "SELECT id,status,last_verified FROM rooms WHERE building_id=?", (building["id"],))}
        missing = previous.keys() - {room["id"] for room in rooms}
        for rid in missing:
            if db.execute("INSERT OR IGNORE INTO pending_missing VALUES(?,?)", (rid, at)).rowcount:
                db.execute("""
                  INSERT OR IGNORE INTO room_status_changes(room_id,job_id,at,kind,previous_at,previous,confirmed)
                  VALUES(?,?,?,'MISSING',?,?,0)
                """, (rid, job, at, previous[rid]["last_verified"], previous[rid]["status"]))
        if missing:
            db.execute("INSERT INTO crawl_logs(job_id,at,level,message) VALUES(?,?,'WARNING',?)",
                       (job, at, f"{building['name']} 缺少 {len(missing)} 套原有房源，保留最近有效快照"))
        return len(missing)

    def observation(self, item, at, job):
        project, buildings = item["project"], item["buildings"]
        if not buildings or len({entry["building"]["id"] for entry in buildings}) != len(buildings):
            raise ValueError("采集项目的楼栋列表为空或重复")
        if any(not entry["rooms"] or len({room["id"] for room in entry["rooms"]}) != len(entry["rooms"])
               for entry in buildings):
            raise ValueError("楼栋房源为空或出现重复标识")
        with self.connect(write=True) as db:
            missing_counts = [self.note_missing(db, entry["building"], entry["rooms"], at, job) for entry in buildings]
            if any(missing_counts):
                return False
            self.put_projects(db, [project], at)
            db.execute("UPDATE projects SET last_verified=? WHERE id=?", (at, project["id"]))
            for permit in item["permits"]:
                db.execute("""
                  INSERT INTO permits VALUES(:id,:number,:url,:issued,:scope)
                  ON CONFLICT(id) DO UPDATE SET number=excluded.number,url=excluded.url,
                    issued=COALESCE(excluded.issued,permits.issued),scope=COALESCE(excluded.scope,permits.scope)
                """, {"issued": None, "scope": None, **permit})
                inserted = db.execute("INSERT OR IGNORE INTO project_permits VALUES(?,?)",
                                      (project["id"], permit["id"])).rowcount
                if inserted and db.execute("SELECT 1 FROM watchlists WHERE kind='project' AND target_id=?",
                                           (project["id"],)).fetchone():
                    self.notify(db, f"permit:{project['id']}:{permit['id']}", "关注项目公开预售证",
                                f"{project['name']} · {permit['number']}", at, "permit")
            for entry in buildings:
                self.building_observation(db, entry["building"], entry["rooms"], at, job)
            db.execute("""UPDATE crawl_jobs SET successful=successful+1,
              building_count=building_count+?,room_count=room_count+? WHERE id=?""",
                       (len(buildings), sum(len(entry["rooms"]) for entry in buildings), job))
        return True

    def building_observation(self, db, building, rooms, at, job):
        identifier = building["id"]
        old_building = db.execute("SELECT project_id FROM buildings WHERE id=?", (identifier,)).fetchone()
        if old_building and old_building["project_id"] != building["project_id"]:
            raise ValueError("来源楼栋 ID 对应多个备案记录，需核验")
        db.execute("""
          INSERT INTO buildings VALUES (:id,:project_id,:name,:url,:floors,:at)
          ON CONFLICT(id) DO UPDATE SET name=excluded.name,url=excluded.url,
             floors=COALESCE(excluded.floors,buildings.floors),last_verified=excluded.last_verified
        """, {**building, "at": at})
        for permit in building["permits"]:
            db.execute("INSERT OR IGNORE INTO building_permits VALUES(?,?)", (identifier, permit["id"]))
        previous = {row["id"]: row for row in db.execute("SELECT * FROM rooms WHERE building_id=?", (identifier,))}
        snapshot = db.execute("INSERT INTO building_snapshots(building_id,job_id,at,room_count) VALUES(?,?,?,?)",
                              (identifier, job, at, len(rooms))).lastrowid
        for room in rooms:
            rid = room["id"]
            old = previous.get(rid)
            other = db.execute("SELECT building_id FROM rooms WHERE id=?", (rid,)).fetchone() if not old else None
            if other:
                raise ValueError("来源房源 ID 对应多个楼栋，需核验")
            room = {**room}
            old_payload = json.loads(old["payload"]) if old else {}
            from_detail = room.pop("details_verified", False) or "layout" in room
            same_list_sale = room.get("raw") == old_payload.get("raw") == "已售"
            if from_detail:
                room["details_at"] = at
            elif old:
                if (room["status"] == "SOLD" and old["status"] == "SIGNED" and same_list_sale
                        and (old_payload.get("detail_sale_raw") or old_payload.get("graph_status"))):
                    room["status"] = "SIGNED"
                    if old_payload.get("detail_sale_raw"):
                        room["detail_sale_raw"] = old_payload["detail_sale_raw"]
                for key in ("layout", "public_price", "details_at", "mortgage", "restriction"):
                    if room.get(key) is None and old_payload.get(key) is not None:
                        room[key] = old_payload[key]
            if same_list_sale and room["status"] == "SIGNED" and old_payload.get("graph_status") and not room.get("graph_status"):
                room["graph_status"] = old_payload["graph_status"]
            if old and room["number"] == old["number"] and old_payload.get("graph_position") and not room.get("graph_position"):
                for key in ("graph_position", "floor", "floor_basis"):
                    room[key] = old_payload[key]
            evidence = hashlib.sha256(pack(room).encode()).hexdigest()
            available_since = (old["available_since"] if old and old["status"] == "AVAILABLE" else at
                               ) if room["status"] == "AVAILABLE" else None
            payload = pack(room)
            db.execute("""
              INSERT INTO rooms VALUES(:id,:building_id,:number,:unit,:floor,:area,:usage,:status,:restriction,
                 :mortgage,:at,:at,:available_since,:evidence,:payload)
              ON CONFLICT(id) DO UPDATE SET number=excluded.number,unit=excluded.unit,floor=excluded.floor,
                 area=excluded.area,usage=excluded.usage,status=excluded.status,restriction=excluded.restriction,
                 mortgage=excluded.mortgage,last_verified=excluded.last_verified,available_since=excluded.available_since,
                 evidence=excluded.evidence,payload=excluded.payload
            """, {**room, "at": at, "available_since": available_since, "evidence": evidence, "payload": payload})
            db.execute("INSERT INTO room_snapshots VALUES(?,?,?,?)", (snapshot, rid, payload, evidence))
            if not old:
                if previous and room["usage"] == "住宅" and room["status"] == "AVAILABLE" and room["area"]:
                    prefs = db.execute("SELECT value FROM system_settings WHERE key='preferences'").fetchone()
                    prefs = json.loads(prefs[0]) if prefs else {}
                    if (prefs.get("min_area", 130) <= room["area"] <= prefs.get("max_area", 160)
                            and room["floor"] == prefs.get("floor", 9) and building["floors"] == prefs.get("floors", 10)
                            and room["restriction"] in (None, "CLEAR") and room["mortgage"] not in ("MORTGAGED",)):
                        self.notify(db, f"new-room:{rid}", "新公开候选房源",
                                    f"{building['name']} · {room['number']} · {room['area']}㎡", at, "new_room")
                continue
            db.execute("DELETE FROM pending_missing WHERE room_id=?", (rid,))
            for key, kind in (("status", "SALE"), ("mortgage", "MORTGAGE"), ("restriction", "RESTRICTION")):
                before, after = old[key], room.get(key)
                if before in (None, "UNKNOWN") or after is None or before == after:
                    continue
                if (kind == "SALE" and {before, after} == {"SOLD", "SIGNED"}
                        and same_list_sale):
                    continue
                db.execute("""
                  INSERT INTO room_status_changes(room_id,snapshot_id,job_id,at,kind,previous_at,previous,current,confirmed)
                  VALUES(?,?,?,?,?,?,?,?,?)
                """, (rid, snapshot, job, at, kind, old["last_verified"], before, after, int(after != "UNKNOWN")))
                watched = db.execute("SELECT 1 FROM watchlists WHERE (kind='room' AND target_id=?) "
                                     "OR (kind='project' AND target_id=?)", (rid, building["project_id"])).fetchone()
                if watched and after != "UNKNOWN":
                    self.notify(db, f"{rid}:{snapshot}:{kind}", "关注房源状态变化",
                                f"{building['name']} · {room['number']} · {label(before)} → {label(after)}", at, "room")

    def backup(self):
        path = self.path.parent.parent / "backups"
        path.mkdir(exist_ok=True, mode=0o700)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        target = path / f"{self.path.stem}-{stamp}.sqlite"
        try:
            with self.connect() as source, sqlite3.connect(target) as dest:
                source.driver_connection.backup(dest)
                if dest.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                    raise ValueError("备份完整性检查失败")
        except BaseException:
            target.unlink(missing_ok=True)
            raise
        target.chmod(0o600)
        threshold = (datetime.now(timezone.utc) - timedelta(days=30)).timestamp()
        for old in path.glob(f"{self.path.stem}-*.sqlite"):
            if old.stat().st_mtime < threshold:
                old.unlink()
        return target


LABELS = {
    "AVAILABLE": "可售", "SUBSCRIBED": "已预定", "SIGNED": "已签约", "FILED": "已备案", "SOLD": "已售",
    "RELOCATION": "回迁", "SELF_USE": "自用", "UNKNOWN": "未知", "CLEAR": "无此标记",
    "MORTGAGED": "抵押", "SEALED": "查封", "RESTRICTED": "限制销售",
}


def label(value):
    return LABELS.get(value, "待核实")


def stores():
    result = {mode: Store(DATA / "database" / f"{mode}.sqlite") for mode in ("live", "demo")}
    for mode, store in result.items():
        store.setting("database_mode", mode)
    return result
