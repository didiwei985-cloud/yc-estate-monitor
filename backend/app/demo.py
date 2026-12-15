from datetime import datetime, timedelta, timezone

from .db import now


def seed(store):
    with store.connect(write=True) as db:
        if db.execute("SELECT 1 FROM projects LIMIT 1").fetchone():
            return
        db.execute("INSERT OR IGNORE INTO crawl_jobs(id,kind,target,state,started) VALUES('demo-base','focus','','running',?)", (now(),))
    project = dict(id="demo-hanfeng", name="汉风文旅产业园 · 演示", developer="演示置业", address="河南 · 永城",
                   focus=True, url="")
    base = datetime.now(timezone.utc) - timedelta(days=8)
    for day in range(9):
        at = (base + timedelta(days=day)).isoformat(timespec="seconds")
        job = f"demo-{day}"
        store.execute("INSERT OR IGNORE INTO crawl_jobs(id,kind,target,state,started,finished,expected) VALUES(?,'focus','','success',?,?,1)",
                      (job, at, at))
        buildings = []
        # Building codes and sale sizes correspond to the fictional SVG only.
        for building_no, (code, outer, inner) in enumerate([
            ("A1",132,142), ("A2",118,128), ("B1",108,118), ("B2",132,142),
            ("C1",118,128), ("C2",142,156), ("D1",142,156), ("D2",108,118),
        ], 1):
            building = dict(id=f"demo-b{building_no}", name=f"示例 {code}号楼", project_id=project["id"], url="", floors=10,
                            permits=[])
            rooms = []
            for floor in range(1, 11):
                for door in range(1, 5):
                    status = ("AVAILABLE", "FILED", "AVAILABLE", "SOLD", "AVAILABLE", "SUBSCRIBED", "SIGNED")[
                        (floor * 7 + floor * floor + building_no * 3 + door * 11) % 7]
                    if (floor + door + building_no) % 7 == day - 2:
                        status = "SIGNED"
                    rooms.append(dict(id=f"{building['id']}-{floor:02d}{door:02d}", building_id=building["id"],
                                      project_id=project["id"], number=str(floor * 100 + door), unit=str(1 + (door - 1) // 2),
                                      floor=floor, floor_basis="demo", area=(outer if door in (1,4) else inner) - 2.5,
                                      interior=None, usage="住宅", status=status, raw=status, raw_color=None,
                                      restriction="CLEAR", mortgage="CLEAR", url="", layout="演示户型"))
            buildings.append(dict(building=building, rooms=rooms))
        store.observation(dict(project=project, permits=[], buildings=buildings), at, job)
    store.execute("DELETE FROM crawl_jobs WHERE id='demo-base'")
