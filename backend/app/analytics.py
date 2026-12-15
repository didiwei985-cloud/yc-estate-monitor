from collections import Counter
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
import re

from .db import label, now
from .room_position import room_position, with_room_position


PREFERENCES = {"min_area": 100, "max_area": 160, "ideal_area": 120, "floor": 9, "floors": 10,
               "position": "东边户", "orientation": "南", "min_price": 5000, "max_price": 10000}
SIGNED = {"SIGNED", "FILED"}


def decode(row):
    item = with_room_position(json.loads(row["payload"]), row.get("floors"))
    return {**item, **{key: row[key] for key in ("first_seen", "last_verified", "available_since", "evidence")
                       if key in row}, "status_label": label(item["status"])}


def statistics(rooms, usage="住宅"):
    scoped = [room for room in rooms if not usage or room["usage"] == usage]
    statuses = Counter(room["status"] for room in scoped)
    return {"total": len(scoped), "available": statuses["AVAILABLE"], "signed": statuses["SIGNED"] + statuses["FILED"],
            "filed": statuses["FILED"], "sold_only": statuses["SOLD"], "unknown": statuses["UNKNOWN"],
            "rate": round(100 * (statuses["SIGNED"] + statuses["FILED"]) / len(scoped), 2) if scoped else None,
            "statuses": dict(statuses), "usage": usage, "usage_values": sorted({room["usage"] for room in rooms if room["usage"]})}


def score(room, pref):
    area, floor = room.get("area"), room.get("floor")
    position, orientation = room.get("manual_position"), room.get("manual_orientation")
    price = room.get("effective_price") or room.get("public_price")
    criteria = [
        ("面积", area, 25, lambda a: pref["min_area"] <= a <= pref["max_area"]),
        ("楼层", floor if room.get("floors") else None, 25, lambda f: f == pref["floor"] and room["floors"] == pref["floors"]),
        ("边户", position, 20, lambda p: p == pref["position"]),
        ("朝向", orientation, 15, lambda o: pref["orientation"] in o),
        ("价格", price, 15, lambda p: pref["min_price"] <= p <= pref["max_price"]),
    ]
    return {"score": sum(weight for _, value, weight, check in criteria if value is not None and check(value)),
            "completeness": sum(weight for _, value, weight, _ in criteria if value is not None),
            "unverified": [name for name, value, _, _ in criteria if value is None]}


def budget(area, price, discount, down, rate, years):
    area, price, discount, down, rate = (Decimal(str(value)) for value in (area, price, discount, down, rate))
    months = years * 12
    subtotal = area * price
    total = subtotal * discount
    principal = total * (1 - down)
    monthly_rate = rate / 12
    power = (1 + monthly_rate)**months
    equal_payment = principal / months if rate == 0 else principal * monthly_rate * power / (power - 1)
    first_payment = principal / months + principal * monthly_rate
    last_payment = (principal / months) * (1 + monthly_rate)
    result = {"original": subtotal, "saving": subtotal - total, "effective_price": price * discount,
              "total": total, "down_payment": total * down, "principal": principal,
              "payment": equal_payment, "interest": equal_payment * months - principal,
              "first_payment": first_payment, "last_payment": last_payment,
              "principal_interest": principal * monthly_rate * (months + 1) / 2,
              "per_100": area * 100}
    return {k: float(round(v, 2)) for k, v in result.items()}


def room_list(store, project=None, building=None, q="", status=None, usage=None, floor=None, unit=None, min_area=None,
              max_area=None, watched=False, focus=False, ids=(), date_snapshot=None):
    where, params = [], []
    joined = " FROM rooms r JOIN buildings b ON r.building_id=b.id JOIN projects p ON b.project_id=p.id"
    floor_expression = """CASE WHEN json_extract(r.payload,'$.floor_basis')='graph' THEN r.floor
                              ELSE COALESCE(r.floor,observed_floor(r.number,b.floors)) END"""
    unit_expression = "observed_unit(r.number,r.unit)"
    unit = room_position(None, unit)[0] if unit else None
    for sql, value in (
        ("b.project_id=?", project), ("r.building_id=?", building), ("r.status=?", status), ("r.usage=?", usage),
        (floor_expression + "=?", floor), (unit_expression + "=?", unit), ("r.area>=?", min_area), ("r.area<=?", max_area),
    ):
        if value is not None and value != "":
            where.append(sql)
            params.append(value)
    if watched:
        where.append("EXISTS (SELECT 1 FROM watchlists WHERE kind='room' AND target_id=r.id)")
    if focus:
        where.append("p.focus=1 AND p.listed=1")
    if ids:
        where.append("r.id IN (" + ",".join("?" for _ in ids) + ")")
        params.extend(ids)
    for word in q.split()[:8]:
        known_status = next((key for key in ("AVAILABLE", "SUBSCRIBED", "SIGNED", "FILED", "SOLD", "UNKNOWN") if label(key) == word), None)
        floor_word = re.fullmatch(r"(\d+)层", word)
        unit_word = re.fullmatch(r"([0-9]{1,3})单元", word)
        area_word = re.fullmatch(r"(\d+(?:\.\d+)?)(?:[-—–~至](\d+(?:\.\d+)?))?[㎡]?", word) if "㎡" in word else None
        if known_status:
            where.append("r.status=?")
            params.append(known_status)
        elif floor_word:
            where.append(floor_expression + "=?")
            params.append(int(floor_word[1]))
        elif unit_word:
            where.append(unit_expression + "=?")
            params.append(str(int(unit_word[1])))
        elif area_word:
            lo = float(area_word[1])
            hi = float(area_word[2]) if area_word[2] else lo + 1
            where.append("r.area BETWEEN ? AND ?")
            params.extend((lo if area_word[2] else lo - 1, hi))
        else:
            where.append("""(instr(p.name,?) OR instr(p.developer,?) OR instr(b.name,?) OR instr(r.number,?)
                OR instr(r.unit,?) OR EXISTS(SELECT 1 FROM building_permits bp JOIN permits z ON z.id=bp.permit_id
                    WHERE bp.building_id=b.id AND instr(z.number,?)))""")
            params.extend([word] * 6)
    snapshot_join = ""
    payload = "r.payload"
    if date_snapshot is not None:
        snapshot_join = " JOIN room_snapshots s ON r.id=s.room_id AND s.snapshot_id=?"
        payload = "s.payload"
        params.insert(0, date_snapshot)
    sql = f"""SELECT r.id, {payload} AS payload, r.first_seen,r.last_verified,r.available_since,r.evidence,
               b.name AS building_name,b.floors,p.name AS project_name,p.focus,
               m.position AS manual_position,m.orientation AS manual_orientation,m.layout AS manual_layout,
               pr.unit_price*pr.discount AS effective_price,
               EXISTS(SELECT 1 FROM watchlists WHERE kind='room' AND target_id=r.id) AS watched,
               EXISTS(SELECT 1 FROM pending_missing WHERE room_id=r.id) AS missing,
               EXISTS(SELECT 1 FROM room_status_changes c WHERE c.room_id=r.id AND c.confirmed=1 AND c.at>=?) AS recent
               {joined}{snapshot_join} LEFT JOIN room_manual m ON m.room_id=r.id
               LEFT JOIN price_records pr ON pr.id=(SELECT MAX(id) FROM price_records WHERE room_id=r.id)
               {"WHERE " + " AND ".join(where) if where else ""}
               ORDER BY b.name,{floor_expression} DESC,CAST({unit_expression} AS INTEGER),r.number"""
    recent = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat(timespec="seconds")
    result = []
    for row in store.rows(sql, (recent, *params)):
        fields = {key: value for key, value in row.items() if key != "payload"}
        result.append({**fields, **decode(row)})
    return result


def changed(store, days=30, project=None, target=None, focus=False, start=None, end=None):
    since = start or (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")
    where, params = ["c.at>=?"], [since]
    if project:
        where.append("r.building_id IN (SELECT id FROM buildings WHERE project_id=?)")
        params.append(project)
    if target:
        where.append("c.room_id=?")
        params.append(target)
    if focus:
        where.append("p.focus=1")
    if end:
        where.append("c.at<?")
        params.append(end)
    rows = store.rows(f"""SELECT c.*, r.number, b.name AS building, b.project_id,p.name AS project,r.usage FROM room_status_changes c
                           JOIN rooms r ON c.room_id=r.id JOIN buildings b ON r.building_id=b.id JOIN projects p ON p.id=b.project_id
                           WHERE {" AND ".join(where)} ORDER BY c.at DESC,c.id DESC LIMIT 5000""", params)
    return [{**row, "previous_label": label(row["previous"]),
             "current_label": label(row["current"]), "previous": row["previous"], "current": row["current"]} for row in rows]


def available_days(room):
    if not room.get("available_since"):
        return None
    last = datetime.fromisoformat(room["last_verified"])
    first = datetime.fromisoformat(room["available_since"])
    return max((last - first).days, 0)
