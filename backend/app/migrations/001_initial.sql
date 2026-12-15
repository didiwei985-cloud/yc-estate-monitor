CREATE TABLE IF NOT EXISTS projects (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, developer TEXT, address TEXT, url TEXT NOT NULL,
  focus INTEGER NOT NULL DEFAULT 0, listed INTEGER NOT NULL DEFAULT 1,
  first_seen TEXT NOT NULL, last_seen TEXT NOT NULL, last_verified TEXT
);
CREATE INDEX IF NOT EXISTS projects_focus ON projects(focus, listed);
CREATE TABLE IF NOT EXISTS buildings (
  id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id), name TEXT NOT NULL,
  url TEXT NOT NULL, floors INTEGER, last_verified TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS buildings_project ON buildings(project_id);
CREATE TABLE IF NOT EXISTS permits (
  id TEXT PRIMARY KEY, number TEXT NOT NULL, url TEXT NOT NULL, issued TEXT, scope TEXT
);
CREATE TABLE IF NOT EXISTS project_permits (
  project_id TEXT NOT NULL REFERENCES projects(id), permit_id TEXT NOT NULL REFERENCES permits(id),
  PRIMARY KEY (project_id, permit_id)
);
CREATE TABLE IF NOT EXISTS building_permits (
  building_id TEXT NOT NULL REFERENCES buildings(id), permit_id TEXT NOT NULL REFERENCES permits(id),
  PRIMARY KEY (building_id, permit_id)
);
CREATE TABLE IF NOT EXISTS crawl_jobs (
  id TEXT PRIMARY KEY, kind TEXT NOT NULL, target TEXT NOT NULL, state TEXT NOT NULL,
  started TEXT NOT NULL, finished TEXT, expected INTEGER, successful INTEGER DEFAULT 0, failed INTEGER,
  building_count INTEGER NOT NULL DEFAULT 0, room_count INTEGER NOT NULL DEFAULT 0,
  response_ms INTEGER, error TEXT
);
CREATE TABLE IF NOT EXISTS crawl_logs (
  id INTEGER PRIMARY KEY, job_id TEXT NOT NULL REFERENCES crawl_jobs(id), at TEXT NOT NULL,
  level TEXT NOT NULL, message TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS crawl_logs_job ON crawl_logs(job_id, id);
CREATE TABLE IF NOT EXISTS rooms (
  id TEXT PRIMARY KEY, building_id TEXT NOT NULL REFERENCES buildings(id), number TEXT NOT NULL,
  unit TEXT, floor INTEGER, area REAL, usage TEXT, status TEXT NOT NULL, restriction TEXT, mortgage TEXT,
  first_seen TEXT NOT NULL, last_verified TEXT NOT NULL, available_since TEXT,
  evidence TEXT NOT NULL, payload TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS rooms_building ON rooms(building_id);
CREATE INDEX IF NOT EXISTS rooms_filters ON rooms(status, usage, floor, area);
CREATE TABLE IF NOT EXISTS building_snapshots (
  id INTEGER PRIMARY KEY, building_id TEXT NOT NULL REFERENCES buildings(id),
  job_id TEXT NOT NULL REFERENCES crawl_jobs(id), at TEXT NOT NULL, room_count INTEGER NOT NULL,
  UNIQUE (building_id, job_id)
);
CREATE INDEX IF NOT EXISTS building_snapshots_dates ON building_snapshots(building_id, at);
CREATE TABLE IF NOT EXISTS room_snapshots (
  snapshot_id INTEGER NOT NULL REFERENCES building_snapshots(id), room_id TEXT NOT NULL REFERENCES rooms(id),
  payload TEXT NOT NULL, hash TEXT NOT NULL, PRIMARY KEY (snapshot_id, room_id)
);
CREATE INDEX IF NOT EXISTS room_snapshots_room ON room_snapshots(room_id, snapshot_id);
CREATE TABLE IF NOT EXISTS room_status_changes (
  id INTEGER PRIMARY KEY, room_id TEXT NOT NULL REFERENCES rooms(id), snapshot_id INTEGER REFERENCES building_snapshots(id),
  job_id TEXT NOT NULL REFERENCES crawl_jobs(id), at TEXT NOT NULL, kind TEXT NOT NULL,
  previous_at TEXT NOT NULL, previous TEXT, current TEXT, confirmed INTEGER NOT NULL DEFAULT 1,
  UNIQUE (room_id, job_id, kind)
);
CREATE INDEX IF NOT EXISTS room_changes_at ON room_status_changes(at);
CREATE TABLE IF NOT EXISTS pending_missing (
  room_id TEXT PRIMARY KEY REFERENCES rooms(id), at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS watchlists (
  id INTEGER PRIMARY KEY, kind TEXT NOT NULL, target_id TEXT NOT NULL, at TEXT NOT NULL,
  UNIQUE (kind, target_id)
);
CREATE TABLE IF NOT EXISTS room_manual (
  room_id TEXT PRIMARY KEY REFERENCES rooms(id), position TEXT, orientation TEXT, layout TEXT, at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS room_notes (
  id INTEGER PRIMARY KEY, room_id TEXT NOT NULL REFERENCES rooms(id), note TEXT NOT NULL, at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS price_records (
  id INTEGER PRIMARY KEY, room_id TEXT NOT NULL REFERENCES rooms(id), unit_price REAL NOT NULL,
  discount REAL NOT NULL, category TEXT NOT NULL, source TEXT NOT NULL, at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS notifications (
  id INTEGER PRIMARY KEY, dedupe TEXT UNIQUE NOT NULL, title TEXT NOT NULL, message TEXT NOT NULL,
  at TEXT NOT NULL, read INTEGER NOT NULL DEFAULT 0, pushed_at TEXT
);
CREATE TABLE IF NOT EXISTS system_settings (
  key TEXT PRIMARY KEY, value TEXT NOT NULL
);
