import re

from ..db import now
from .matrix_audit import graph_cells, match_graph, with_graph_room
from .yongcheng import AccessRestricted, FOCUS, SourceError, Stopped


def collect(source, emit, *, kind="focus", target="", known=None, detail_ids=(), verified_signings=(), known_positions=None):
    """Emit only complete project observations and observable progress."""
    known = known or {}
    detail_ids = set(detail_ids)
    verified_signings = set(verified_signings)
    if kind == "project":
        projects = [known[target]] if target in known else []
    elif kind == "focus":
        projects = source.discover_projects(FOCUS, lambda page: emit("log", {
            "message": f"目录第 {page.index}/{page.pages} 页，来源声明 {page.total} 条"}))
    else:
        raise SourceError("只支持汉风项目采集")
    projects = [project for project in projects if project["focus"]]
    if not projects:
        raise SourceError("没有符合条件的公开备案记录")
    emit("catalog", projects)
    projects.sort(key=lambda p: ("（10层）" not in p["name"], -int(p["id"])))
    permits_seen = {}
    successful = 0
    for project in projects:
        source.checkpoint()
        identifier = project["id"]
        emit("log", {"message": f"采集 {project['name']}（{identifier}）"})
        try:
            buildings, permits, expected = source.fetch_project(project)
            observations = []
            for building in buildings:
                rooms = source.fetch_rooms(building)
                if building["id"] in known.get("building_counts", {}) and len(rooms) < known["building_counts"][building["id"]]:
                    emit("suspect", {"building":building, "rooms":rooms})
                    raise SourceError("楼栋公开房源减少，保留最近有效记录")
                if known_positions is not None and any(known_positions.get(room["id"]) != room["number"] for room in rooms):
                    try:
                        graph = source.fetch_room_graph(building)
                        pairs = match_graph(graph_cells(graph), {room["id"]:room for room in rooms}, now(), project["url"])
                        rooms = [with_graph_room(*pair) for pair in pairs.values()]
                    except (AccessRestricted, Stopped):
                        raise
                    except SourceError as err:
                        emit("log", {"level":"WARNING", "message":f"{building['name']} 图形位置待核实：{err}"})
                for index, room in enumerate(rooms):
                    candidate = (project["focus"] and room["status"] == "AVAILABLE" and room["usage"] == "住宅"
                                 and building["floors"] == 10 and room["floor"] == 9 and 130 <= (room["area"] or 0) <= 160)
                    needs_signing_check = (project["focus"] and room.get("raw") == "已售" and room["status"] == "SOLD"
                                           and room["id"] not in verified_signings)
                    if not (candidate or needs_signing_check or room["id"] in detail_ids):
                        continue
                    try:
                        rooms[index] = source.fetch_room_detail(room)
                    except (AccessRestricted, Stopped):
                        raise
                    except SourceError as err:
                        emit("log", {"level": "WARNING", "message": f"房源 {room['id']} 明细待核实：{err}"})
                observations.append({"building": building, "rooms": rooms})
            if expected and sum(len(observation["rooms"]) for observation in observations) < expected:
                raise SourceError(f"销控表房源数低于备案记录核准套数 {expected}")
            for permit in permits:
                if permit["id"] not in permits_seen:
                    try:
                        permits_seen[permit["id"]] = source.fetch_permit(permit)
                    except (AccessRestricted, Stopped):
                        raise
                    except SourceError as err:
                        emit("log", {"level": "WARNING", "message": f"预售证详情待核实：{err}"})
            emit("observation", {"project": project, "buildings": observations, "expected": expected,
                                 "permits": [permits_seen.get(permit["id"], permit) for permit in permits]})
            successful += 1
        except (AccessRestricted, Stopped):
            raise
        except SourceError as err:
            emit("log", {"level": "WARNING", "message": f"{project['name']}：{err}"})
    return {"expected": len(projects), "successful": successful, "failed": len(projects) - successful}
