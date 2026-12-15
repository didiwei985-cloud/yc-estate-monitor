from collections import Counter
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
import re
from urllib.parse import urlsplit
from uuid import uuid4

from ..db import now, pack
from .yongcheng import ROOM_HEADERS, SourceError, public_link, room_from_public_list, text

GRAPH_STATUS = {
    "lfzt_ks.gif": "AVAILABLE",
    "lfzt_yyd.gif": "SUBSCRIBED",
    "lfzt_yqy.gif": "SIGNED",
    "lfzt_yba.gif": "FILED",
    "lfzt_hq.gif": "RELOCATION",
    "lfzt_zy.gif": "SELF_USE",
    "lfzt_xzfc.gif": "RESTRICTED",
}
LIST_FIELDS = ("number", "unit", "usage", "area", "interior", "raw")


def position_fields(position):
    numeric = re.fullmatch(r"(-?[1-9][0-9]?)层", position["floor_label"])
    return {"graph_position": position, "floor": int(numeric[1]) if numeric else None, "floor_basis": "graph"}


def graph_cells(page):
    for anchor in page.select(".six > table.table_xkb .lfzt a[href]"):
        tile = anchor.find_parent("td")
        row = tile.find_parent("tr") if tile else None
        subtable = row.find_parent("table") if row else None
        outer = subtable.find_parent("tr") if subtable else None
        icon = tile.find("img", src=True) if tile else None
        if not outer or not icon:
            raise SourceError("图形销控房源格结构变化")
        yield (anchor["href"], text(anchor), icon["src"], text(outer.find("td", recursive=False)),
               len(tile.find_previous_siblings(["td", "th"])), len(row.find_previous_siblings("tr")))


def match_graph(tiles, listed, at, url):
    pairs = {}
    floor_order = {}
    cells_seen = set()
    for href, door, image, floor, column, row in tiles:
        _, rid = public_link(url, href, "RoomInfo")
        icon = Path(urlsplit(image).path).name
        if rid in pairs or rid not in listed or listed[rid]["number"] != door:
            raise SourceError("图形销控与房源列表的房号或 ID 不一致")
        if not floor or len(floor) > 32 or any(type(i) is not int or not 0 <= i < 100 for i in (row, column)):
            raise SourceError("图形销控楼层或格位无效")
        cell = (floor, row, column)
        if cell in cells_seen:
            raise SourceError("图形销控格位重复")
        cells_seen.add(cell)
        position = {"floor_label": floor, "floor_order": floor_order.setdefault(floor, len(floor_order)),
                    "row_order": row, "column_order": column, "at": at, "url": url}
        observed = listed[rid]
        status = GRAPH_STATUS.get(icon)
        signed_alias = observed["status"] == "SOLD" and status == "SIGNED"
        if not signed_alias and status not in {observed["status"], observed["restriction"]}:
            raise SourceError(f"{door} 的图形状态与列表「{observed['raw']}」不一致（{icon}）")
        if not status:
            raise SourceError(f"{door} 的图形状态图标未识别（{icon}）")
        pairs[rid] = (observed, position, icon if signed_alias else None)
    if not listed or listed.keys() != pairs.keys():
        raise SourceError("图形销控与房源列表的房源集合不一致")
    return pairs


def with_graph_room(room, position, signed_icon):
    verified = {**room, **position_fields(position)}
    if signed_icon:
        verified.update(status="SIGNED", graph_status={"label": "已签约", "icon": signed_icon,
                        "at": position["at"], "url": position["url"]})
    return verified


def paired_rooms(item, building):
    if not item["list"] or item["list"][0] != [ROOM_HEADERS, None]:
        raise SourceError("房源列表表头不匹配")
    listed = {}
    for cells, href in item["list"][1:]:
        if len(cells) != len(ROOM_HEADERS) or not all((cells[0], cells[2], cells[5], href)):
            raise SourceError("房源列表出现不完整记录")
        room = room_from_public_list(building, cells, href)
        if room["id"] in listed:
            raise SourceError("房源列表 ID 重复")
        listed[room["id"]] = room
    return match_graph(item["graph"], listed, item["at"], item["url"])


def reconcile_matrix(store, journal, *, apply=False):
    """Compare only current records, then attach independently verified graphic positions."""
    items = {}
    for line in Path(journal).read_text().splitlines():
        if line.strip():
            item = json.loads(line)
            if not item.get("error"):
                items[item["building"]] = item
    summary = Counter(buildings=0, rooms=0, positions_changed=0, added_signings=0, statuses_changed=0,
                      special_floor_rooms=0, building_floors_completed=0, list_records_refreshed=0)
    errors = {}
    with store.connect(write=apply) as db:
        buildings = {b["id"]: dict(b) for b in db.execute("""
          SELECT b.*,p.url AS project_url FROM buildings b JOIN projects p ON p.id=b.project_id
          WHERE p.focus=1 AND p.listed=1
        """)}
        for bid, building in buildings.items():
            item = items.get(bid)
            if not item:
                errors[bid] = "缺少成功读取的原站双表"
                continue
            try:
                checked = datetime.fromisoformat(item["at"])
                if checked.utcoffset() is None or checked < datetime.fromisoformat(building["last_verified"]):
                    raise SourceError("原站核验时间早于本机最新有效采集")
                if any(item[key] != building[field] for key, field in
                       (("project", "project_id"), ("url", "project_url"), ("list_url", "url"))):
                    raise SourceError("原站备案或楼栋入口不匹配")
                pairs = paired_rooms(item, building)
                stored = {r["id"]: json.loads(r["payload"]) for r in db.execute(
                    "SELECT id,payload FROM rooms WHERE building_id=?", (bid,))}
                if stored.keys() != pairs.keys():
                    raise SourceError("本机与原站房源 ID 集合不一致")
            except (SourceError, ValueError) as error:
                errors[bid] = str(error)
                continue
            summary["buildings"] += 1
            summary["rooms"] += len(pairs)
            changed_list = {rid for rid, (room, _, _) in pairs.items()
                            if any(room[key] != stored[rid].get(key) for key in LIST_FIELDS)}
            summary["list_records_refreshed"] += len(changed_list)
            floors = []
            for rid, (observed, position, signed_icon) in pairs.items():
                existing = stored[rid]
                fields = position_fields(position)
                if (fields["floor"] or 0) > 0:
                    floors.append(fields["floor"])
                if (fields["floor"] or 0) <= 0:
                    summary["special_floor_rooms"] += 1
                previous_label = (existing.get("graph_position") or {}).get("floor_label")
                if previous_label is None and existing.get("floor") is not None:
                    previous_label = f"{existing['floor']}层"
                summary["positions_changed"] += position["floor_label"] != previous_label
                status = "SIGNED" if signed_icon else observed["status"]
                summary["statuses_changed"] += status != existing["status"]
                summary["added_signings"] += bool(signed_icon and existing["status"] == "SOLD")
                if apply and not changed_list:
                    payload = with_graph_room({**existing, "status": status}, position, signed_icon)
                    body = pack(payload)
                    db.execute("UPDATE rooms SET floor=?,status=?,payload=?,evidence=? WHERE id=?",
                               (payload["floor"], payload["status"], body, sha256(body.encode()).hexdigest(), rid))
            if building["floors"] is None and floors:
                summary["building_floors_completed"] += 1
                if apply and not changed_list:
                    db.execute("UPDATE buildings SET floors=? WHERE id=?", (max(floors), bid))
                building["floors"] = max(floors)
            if apply and changed_list:
                audited = [with_graph_room(*pair) for pair in pairs.values()]
                job = uuid4().hex
                at = item["at"]
                db.execute("""
                  INSERT INTO crawl_jobs(id,kind,target,state,started,finished,expected,successful,failed,building_count,room_count)
                  VALUES(?,'building',?,'success',?,?,1,1,0,1,?)
                """, (job,bid,at,now(),len(audited)))
                db.execute("INSERT INTO crawl_logs(job_id,at,level,message) VALUES(?,?,'INFO',?)",
                           (job,at,f"{building['name']}原站双表核验，更新 {len(changed_list)} 条房源列表记录"))
                store.building_observation(db,{**building,"permits":[]},audited,at,job)
                db.execute("UPDATE projects SET last_verified=MAX(COALESCE(last_verified,?),?) WHERE id=?",
                           (at,at,building["project_id"]))
        if apply and errors:
            raise SourceError("未能核验全部楼栋，已回滚本次修改：" + pack(errors))
    return {**summary, "errors": errors}
