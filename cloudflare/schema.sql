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
