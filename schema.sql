PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS players (
    player_id INTEGER PRIMARY KEY,
    full_name TEXT NOT NULL,
    team_id INTEGER NOT NULL,
    team_abbr TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS game_logs (
    player_id INTEGER NOT NULL REFERENCES players(player_id),
    game_id TEXT NOT NULL,
    season TEXT NOT NULL,
    game_date TEXT NOT NULL,
    opponent TEXT NOT NULL,
    home INTEGER NOT NULL CHECK(home IN (0,1)),
    minutes REAL NOT NULL CHECK(minutes >= 0),
    pts INTEGER NOT NULL CHECK(pts >= 0),
    reb INTEGER NOT NULL CHECK(reb >= 0),
    ast INTEGER NOT NULL CHECK(ast >= 0),
    stl INTEGER NOT NULL CHECK(stl >= 0),
    blk INTEGER NOT NULL CHECK(blk >= 0),
    tov INTEGER NOT NULL CHECK(tov >= 0),
    fgm INTEGER NOT NULL, fga INTEGER NOT NULL,
    fg3m INTEGER NOT NULL, fg3a INTEGER NOT NULL,
    ftm INTEGER NOT NULL, fta INTEGER NOT NULL,
    PRIMARY KEY(player_id, game_id)
);
CREATE INDEX IF NOT EXISTS idx_logs_player_date ON game_logs(player_id, game_date);
CREATE TABLE IF NOT EXISTS schedule (
    game_id TEXT PRIMARY KEY,
    season TEXT NOT NULL,
    game_date TEXT NOT NULL,
    tipoff_utc TEXT,
    home_id INTEGER NOT NULL,
    home_abbr TEXT NOT NULL,
    away_id INTEGER NOT NULL,
    away_abbr TEXT NOT NULL,
    status INTEGER NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_schedule_date ON schedule(game_date);
CREATE TABLE IF NOT EXISTS forecasts (
    run_id TEXT NOT NULL,
    player_id INTEGER NOT NULL REFERENCES players(player_id),
    game_id TEXT NOT NULL,
    game_date TEXT NOT NULL,
    opponent TEXT NOT NULL,
    home INTEGER NOT NULL,
    pts REAL NOT NULL, reb REAL NOT NULL, ast REAL NOT NULL,
    stl REAL NOT NULL, blk REAL NOT NULL, tov REAL NOT NULL,
    PRIMARY KEY(run_id, player_id, game_id)
);
CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
