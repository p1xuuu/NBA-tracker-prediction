# NBA Stats Tracker

A command-line Python and SQLite project for tracking NBA player stats and forecasting performance in the next five scheduled regular-season games.

## Features

- Search players by name or NBA ID and sync two seasons of game logs.
- View season, last 5 and last 10 game averages, including shooting percentages.
- Store player stats, schedules and forecasts in SQLite.
- Predict points, rebounds, assists, steals, blocks and turnovers for upcoming games.
- Compare historical prediction errors with a last-10-game average baseline.

## Setup

Requires Python 3.10+ and an internet connection for live data. No API key or separate database server is needed.

```bash
python -m pip install -r requirements.txt
python tracker.py
```

On macOS, use `python3` if `python` is unavailable. On Windows, `py` also works. Use the same interpreter for installation and execution.

## Usage

```bash
python tracker.py sync "Stephen Curry"
python tracker.py stats "Stephen Curry"
python tracker.py predict "Stephen Curry"
python tracker.py players
```

The season defaults to the current NBA season. To specify one, add `--season 2026-27` to the sync, stats or predict command. Re-run sync to update stats and team information. If only the schedule request fails, run `python tracker.py schedule`.

The app creates `nba_tracker.db` automatically. The database is not committed to the repository.

## Prediction method

For each statistic, the model combines a recency-weighted average of the last 10 appearances (65%) with the mean of the last 30 (35%). It then adjusts for past games against the opponent and home/away performance. Adjustments are reduced for small samples.

This is a fixed statistical model, not a trained machine learning model. Each of the five forecasts uses the same available historical data, with matchup-specific adjustments. Walk-forward testing evaluates one-game-ahead MAE on up to 20 past games and compares it with a last-10-game mean. Lower MAE is better; this does not establish five-game-ahead accuracy.

## Tests and offline demo

```bash
python -m unittest -v
python tracker.py demo
```

The demo uses synthetic data in a separate SQLite database. Tests cover API response parsing, mocked sync, duplicate prevention, schedule filtering, cache preservation and forecasts.

## Files

| File | Purpose |
| --- | --- |
| `tracker.py` | API integration, statistics, forecasts and CLI |
| `schema.sql` | SQLite tables and indexes |
| `queries.sql` | Example SQL queries |
| `test_tracker.py` | Automated tests |
| `requirements.txt` | Python dependencies |

## Limitations

Forecasts assume the player participates and do not account for injuries, lineup changes or projected minutes. A minimum of five completed appearances is required. The app returns fewer forecasts if fewer than five scheduled regular-season games are available. API requests may time out or be throttled; cached data remains available. Refresh regularly for schedule and roster changes.

## Data source

Uses the community-maintained [nba_api](https://github.com/swar/nba_api) Python package and the [NBA public schedule feed](https://cdn.nba.com/static/json/staticData/scheduleLeagueV2_1.json). This is an independent educational project, not affiliated with the NBA.
