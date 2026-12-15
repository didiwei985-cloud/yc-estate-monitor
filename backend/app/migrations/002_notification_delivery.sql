CREATE TABLE IF NOT EXISTS notification_deliveries (
  notification_id INTEGER NOT NULL REFERENCES notifications(id),
  channel TEXT NOT NULL,
  delivered_at TEXT NOT NULL,
  PRIMARY KEY (notification_id, channel)
);
