"""Keep the live database scoped to Hanfeng while leaving a recoverable archive."""

def prune_outside_focus(store):
    with store.connect(write=True) as db:
        db.execute("CREATE TEMP TABLE outside_projects AS SELECT id FROM projects WHERE focus=0")
        total = db.execute("SELECT COUNT(*) FROM outside_projects").fetchone()[0]
        if not total:
            return 0
        db.execute("CREATE TEMP TABLE outside_buildings AS SELECT id FROM buildings WHERE project_id IN (SELECT id FROM outside_projects)")
        db.execute("CREATE TEMP TABLE outside_rooms AS SELECT id FROM rooms WHERE building_id IN (SELECT id FROM outside_buildings)")
        for table in ("room_status_changes","room_snapshots","pending_missing","room_manual","room_notes","price_records"):
            db.execute(f"DELETE FROM {table} WHERE room_id IN (SELECT id FROM outside_rooms)")
        db.execute("DELETE FROM watchlists WHERE (kind='room' AND target_id IN (SELECT id FROM outside_rooms)) "
                   "OR (kind='project' AND target_id IN (SELECT id FROM outside_projects))")
        db.execute("""CREATE TEMP TABLE outside_notifications AS
            SELECT id FROM notifications n WHERE
                EXISTS (SELECT 1 FROM outside_rooms r WHERE n.dedupe='new-room:'||r.id OR n.dedupe LIKE r.id||':%')
                OR EXISTS (SELECT 1 FROM outside_projects p WHERE n.dedupe LIKE 'permit:'||p.id||':%')
                OR EXISTS (SELECT 1 FROM crawl_jobs j WHERE j.kind IN ('city','catalog') AND n.dedupe='job:'||j.id||':failure')
        """)
        db.execute("DELETE FROM notification_deliveries WHERE notification_id IN (SELECT id FROM outside_notifications)")
        db.execute("DELETE FROM notifications WHERE id IN (SELECT id FROM outside_notifications)")
        db.execute("DELETE FROM building_snapshots WHERE building_id IN (SELECT id FROM outside_buildings)")
        db.execute("DELETE FROM building_permits WHERE building_id IN (SELECT id FROM outside_buildings)")
        db.execute("DELETE FROM project_permits WHERE project_id IN (SELECT id FROM outside_projects)")
        db.execute("DELETE FROM rooms WHERE id IN (SELECT id FROM outside_rooms)")
        db.execute("DELETE FROM buildings WHERE id IN (SELECT id FROM outside_buildings)")
        db.execute("DELETE FROM projects WHERE id IN (SELECT id FROM outside_projects)")
        db.execute("DELETE FROM permits WHERE NOT EXISTS (SELECT 1 FROM project_permits t WHERE t.permit_id=permits.id) "
                   "AND NOT EXISTS (SELECT 1 FROM building_permits t WHERE t.permit_id=permits.id)")
        db.execute("DELETE FROM crawl_logs WHERE job_id IN (SELECT id FROM crawl_jobs WHERE kind IN ('city','catalog'))")
        db.execute("""DELETE FROM crawl_jobs WHERE kind IN ('city','catalog')
            AND NOT EXISTS (SELECT 1 FROM building_snapshots s WHERE s.job_id=crawl_jobs.id)
            AND NOT EXISTS (SELECT 1 FROM room_status_changes c WHERE c.job_id=crawl_jobs.id)
        """)
        return total
