import json
from datetime import datetime
from hashlib import sha256
from pathlib import Path

from ..db import pack

SIGNED_ICON = "lfzt_yqy.gif"


def reconcile_graph_signings(store, journal):
    """Reconcile fresh graph evidence with the current public list, without recording a sale event."""
    observations = [json.loads(line) for line in Path(journal).read_text().splitlines() if line.strip()]
    accepted = skipped = 0
    with store.connect(write=True) as db:
        for item in observations:
            if item.get("error"):
                continue
            checked_at = datetime.fromisoformat(item["at"])
            if checked_at.utcoffset() is None:
                raise ValueError("图形销控核验时间缺少时区")
            for result in item["checked"]:
                if result.get("icon") != SIGNED_ICON:
                    continue
                existing = db.execute("""
                  SELECT r.id,r.number,r.status,r.payload,r.last_verified,p.url
                  FROM rooms r JOIN buildings b ON b.id=r.building_id JOIN projects p ON p.id=b.project_id
                  WHERE r.id=? AND b.id=?
                """, (result["id"], item["building"])).fetchone()
                if (not existing or existing["url"] != item["url"] or existing["number"] != result["number"]
                        or existing["status"] != "SOLD"):
                    skipped += 1
                    continue
                payload = json.loads(existing["payload"])
                changed_since = db.execute("""
                    SELECT 1 FROM room_snapshots r JOIN building_snapshots b ON b.id=r.snapshot_id
                    WHERE r.room_id=? AND b.at>? AND COALESCE(json_extract(r.payload,'$.raw'),'')<>'已售'
                    LIMIT 1
                """, (existing["id"],item["at"])).fetchone()
                missing_since = db.execute("SELECT 1 FROM pending_missing WHERE room_id=?", (existing["id"],)).fetchone()
                if payload.get("raw") != "已售" or changed_since or missing_since:
                    skipped += 1
                    continue
                payload.update(status="SIGNED", graph_status={"label": "已签约", "icon": SIGNED_ICON,
                               "at": item["at"], "url": item["url"]})
                body = pack(payload)
                db.execute("UPDATE rooms SET status=?,payload=?,evidence=? WHERE id=?",
                           ("SIGNED", body, sha256(body.encode()).hexdigest(), existing["id"]))
                accepted += 1
    return {"buildings": len(observations), "accepted": accepted, "skipped": skipped}
