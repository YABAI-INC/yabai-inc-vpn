-- The hosts that are online now. An entry is gone about an hour after its host was last heard of.
CREATE TABLE IF NOT EXISTS servers (
  id      TEXT PRIMARY KEY,  -- Made from the host's secret, which is not kept.
  ip      TEXT NOT NULL,
  port    INTEGER NOT NULL,
  key     TEXT NOT NULL,     -- WireGuard's public key.
  country TEXT NOT NULL,
  guests  INTEGER NOT NULL,
  most    INTEGER NOT NULL,
  speed   INTEGER NOT NULL,  -- Megabits per second, as chosen by the host.
  since   INTEGER NOT NULL,
  seen    INTEGER NOT NULL
) WITHOUT ROWID;
CREATE UNIQUE INDEX IF NOT EXISTS one_per_address ON servers (ip);

-- Hosts that are not let in: an address, or the id of a server.
CREATE TABLE IF NOT EXISTS blocked (
  who    TEXT PRIMARY KEY,
  reason TEXT NOT NULL DEFAULT ''
) WITHOUT ROWID;

-- What signed-in members saw through a server. An entry is gone after one day, or three if the
-- server was refused.
CREATE TABLE IF NOT EXISTS checks (
  service TEXT NOT NULL,
  ip      TEXT NOT NULL,     -- The address websites see. Not the user's.
  who     TEXT NOT NULL,     -- Made from the user's address and a salt that is soon thrown away.
  works   INTEGER NOT NULL,  -- 1 or 0.
  time    INTEGER NOT NULL,
  PRIMARY KEY (service, ip, who)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS checks_of ON checks (who);

CREATE TABLE IF NOT EXISTS salts (
  day  INTEGER PRIMARY KEY,
  salt TEXT NOT NULL
);
