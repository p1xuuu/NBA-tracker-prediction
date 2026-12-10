"""NBA Stats Tracker: Python CLI + SQLite. Run python tracker.py --help."""
import argparse
import json
import math
import sqlite3
import statistics
import sys
import time
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

ROOT = Path(__file__).resolve().parent
METRICS = ('pts', 'reb', 'ast', 'stl', 'blk', 'tov')
DEFAULT_DB = ROOT / 'nba_tracker.db'
DEMO_DB = ROOT / 'nba_demo.db'


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def nba_today():
    try:
        return datetime.now(ZoneInfo("America/New_York")).date()
    except ZoneInfoNotFoundError:
        return datetime.now(timezone(timedelta(hours=-5))).date()


def season_for(day):
    year = day.year if day.month >= 10 else day.year - 1
    return f'{year}-{(year + 1) % 100:02d}'


def previous_season(season):
    return season_for(date(int(season[:4]) - 1, 10, 1))


def connect(path):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.executescript((ROOT / 'schema.sql').read_text(encoding='utf-8'))
    return db


def retry(fn, label):
    for attempt in range(2):
        try:
            return fn()
        except Exception as exc:
            if attempt == 1:
                raise RuntimeError(f'{label}: {exc}') from exc
            time.sleep(2)


def parse_date(value):
    s = str(value).strip()
    try:
        return date.fromisoformat(s[:10]).isoformat()
    except ValueError:
        for fmt in ('%b %d, %Y', '%B %d, %Y', '%m/%d/%Y %H:%M:%S', '%m/%d/%Y', '%m/%d/%Y %I:%M:%S %p'):
            try:
                return datetime.strptime(s.title(), fmt).date().isoformat()
            except ValueError:
                pass
    raise ValueError(f'Unknown date: {value}')


def parse_minutes(value):
    s = str(value)
    if ':' in s:
        m, sec = s.split(':', 1)
        return float(m) + float(sec) / 60
    return float(value)


def number(value):
    n = float(value)
    if not math.isfinite(n) or n < 0:
        raise ValueError(f'Invalid stat: {value}')
    return int(n)


def normalize_log(raw, player_id, season):
    matchup = str(raw['MATCHUP']).split()
    if len(matchup) != 3 or matchup[1] not in ('vs.', 'vs', '@'):
        raise ValueError(f'Unexpected matchup: {raw["MATCHUP"]}')
    mins = parse_minutes(raw['MIN'])
    if not math.isfinite(mins) or mins < 0:
        raise ValueError('Invalid minutes')
    game_id = raw.get('Game_ID', raw.get('GAME_ID'))
    if not game_id or not str(game_id).isdigit():
        raise ValueError(f'Invalid game ID: {game_id}')
    return (player_id, str(game_id).zfill(10), season,
            parse_date(raw['GAME_DATE']), matchup[-1], int(matchup[1] != '@'), mins,
            *(number(raw[k.upper()]) for k in METRICS),
            *(number(raw[k]) for k in ('FGM', 'FGA', 'FG3M', 'FG3A', 'FTM', 'FTA')))


def save_player(db, player_id, full_name, team_id, abbr):
    db.execute('''INSERT INTO players VALUES (?,?,?,?,?)
      ON CONFLICT(player_id) DO UPDATE SET full_name=excluded.full_name,
      team_id=excluded.team_id, team_abbr=excluded.team_abbr, updated_at=excluded.updated_at''',
      (player_id, full_name, team_id, abbr, utc_now()))


def save_logs(db, rows):
    db.executemany('''INSERT INTO game_logs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
       ON CONFLICT(player_id,game_id) DO UPDATE SET season=excluded.season,
       game_date=excluded.game_date, opponent=excluded.opponent, home=excluded.home,
       minutes=excluded.minutes, pts=excluded.pts, reb=excluded.reb, ast=excluded.ast,
       stl=excluded.stl, blk=excluded.blk, tov=excluded.tov, fgm=excluded.fgm, fga=excluded.fga,
       fg3m=excluded.fg3m, fg3a=excluded.fg3a, ftm=excluded.ftm, fta=excluded.fta''', rows)


def resolve_player(query):
    from nba_api.stats.static import players
    if query.isdigit():
        result = players.find_player_by_id(int(query))
        if not result:
            return {'id': int(query), 'full_name': query}
        return result
    matches = players.find_players_by_full_name(query)
    exact = [p for p in matches if p['full_name'].casefold() == query.casefold()]
    if len(exact) == 1:
        return exact[0]
    if len(matches) == 1:
        return matches[0]
    if not matches:
        raise ValueError('Player not found. Try a full name or numeric NBA player ID.')
    options = '\n'.join(f"  {p['full_name']} ({p['id']})" for p in matches[:20])
    raise ValueError('Multiple players match. Retry with the ID:\n' + options)


def get_player_info(player_id):
    from nba_api.stats.endpoints import commonplayerinfo
    endpoint = commonplayerinfo.CommonPlayerInfo(player_id=player_id, timeout=25)
    return endpoint.common_player_info.get_data_frame().iloc[0].to_dict()


def get_logs(player_id, season):
    from nba_api.stats.endpoints import playergamelog
    endpoint = playergamelog.PlayerGameLog(player_id=player_id, season=season,
                 season_type_all_star='Regular Season', timeout=25)
    return endpoint.get_data_frames()[0].to_dict('records')


def sync_player(db, query, season):
    if db.execute("SELECT 1 FROM metadata WHERE key='demo'").fetchone():
        raise ValueError('Demo databases cannot receive live data; use the default live database.')
    player = resolve_player(query)
    pid = int(player['id'])
    info = retry(lambda: get_player_info(pid), 'Player info request failed')
    current_name = info['DISPLAY_FIRST_LAST']
    rows, failures = [], []
    for s in (previous_season(season), season):
        try:
            raw = retry(lambda: get_logs(pid, s), f'{s} game logs request failed')
            batch = [normalize_log(r, pid, s) for r in raw]
            rows.extend(batch)
        except (RuntimeError, ValueError, KeyError) as exc:
            failures.append(str(exc))
        time.sleep(0.6)
    if not rows:
        raise RuntimeError('No game logs retrieved. ' + '; '.join(failures))
    with db:
        save_player(db, pid, current_name, int(info['TEAM_ID'] or 0), str(info['TEAM_ABBREVIATION'] or ''))
        save_logs(db, rows)
    print(f'Saved/refreshed {len(rows)} logs for {current_name}.')
    for error in failures:
        print('Warning:', error)
    return pid


def schedule_from_api(season):
    from nba_api.stats.endpoints import scheduleleaguev2
    endpoint = scheduleleaguev2.ScheduleLeagueV2(season=season, timeout=25)
    return endpoint.season_games.get_data_frame().to_dict('records')


def schedule_from_cdn(season):
    url = 'https://cdn.nba.com/static/json/staticData/scheduleLeagueV2_1.json'
    req = Request(url, headers={'User-Agent': 'Mozilla/5.0', 'Accept': 'application/json'})
    with urlopen(req, timeout=25) as response:
        league = json.load(response)['leagueSchedule']
    if str(league['seasonYear']) != season:
        raise ValueError(f'NBA CDN contains {league["seasonYear"]}, not {season}')
    rows = []
    for day in league['gameDates']:
        for game in day['games']:
            row = dict(game)
            row['gameDate'] = day['gameDate']
            for side in ('homeTeam', 'awayTeam'):
                for key, val in game[side].items():
                    row[f'{side}_{key}'] = val
            rows.append(row)
    return rows


def normalize_schedule(raw, season):
    gid = str(raw['gameId']).zfill(10)
    # Regular season only; excludes exhibitions and playoff placeholders.
    if not gid.startswith('002'):
        return None
    status = int(raw['gameStatus'])
    status_text = str(raw.get('gameStatusText', '')).lower()
    postponed = str(raw.get('postponedStatus', '')).strip().upper()
    if 'postpon' in status_text or 'cancel' in status_text or postponed in ('Y', 'YES', 'TRUE', 'P', 'PPD', 'POSTPONED', 'CANCELLED', 'CANCELED', '1'):
        return None
    home_id = int(raw['homeTeam_teamId'])
    away_id = int(raw['awayTeam_teamId'])
    if home_id <= 0 or away_id <= 0:
        return None
    tip = str(raw.get('gameDateTimeUTC', '') or '')
    try:
        parsed = datetime.fromisoformat(tip.replace('Z', '+00:00')) if tip else None
        tip = (parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)).astimezone(timezone.utc).isoformat() if parsed else None
    except ValueError:
        tip = None
    return (gid, season, parse_date(raw.get('gameDateEst') or raw['gameDate']), tip,
            home_id, str(raw['homeTeam_teamTricode']), away_id, str(raw['awayTeam_teamTricode']), status, utc_now())


def sync_schedule(db, season):
    if db.execute("SELECT 1 FROM metadata WHERE key='demo'").fetchone():
        raise ValueError('Demo databases cannot receive live data.')
    errors = []
    for loader in (schedule_from_cdn, schedule_from_api):
        try:
            raw = retry(lambda: loader(season), 'Schedule request failed')
            rows = [r for row in raw if (r := normalize_schedule(row, season)) is not None]
            if not rows:
                raise ValueError('No valid schedule games returned')
            with db:
                db.execute('DELETE FROM schedule WHERE season=?', (season,))
                db.executemany('INSERT OR REPLACE INTO schedule VALUES (?,?,?,?,?,?,?,?,?,?)', rows)
                db.execute('INSERT OR REPLACE INTO metadata VALUES (?,?)', ('schedule_'+season, utc_now()))
            print(f'Saved/refreshed {len(rows)} scheduled games ({season}).')
            return
        except (RuntimeError, ValueError, KeyError, TypeError) as exc:
            errors.append(str(exc))
    raise RuntimeError('Could not refresh NBA schedule. Cached schedule is unchanged. ' + '; '.join(errors))


def get_player(db, query):
    if query.isdigit():
        rows = db.execute('SELECT * FROM players WHERE player_id=?', (int(query),)).fetchall()
    else:
        rows = db.execute('SELECT * FROM players WHERE lower(full_name)=lower(?)', (query,)).fetchall()
        if not rows:
            rows = db.execute('SELECT * FROM players WHERE instr(lower(full_name),lower(?))>0', (query,)).fetchall()
    if len(rows) != 1:
        raise ValueError('Player missing or ambiguous in local database. Sync first or use exact name/ID.')
    return rows[0]


def history(db, pid, limit=None, season=None):
    sql = 'SELECT * FROM game_logs WHERE player_id=? AND minutes>0'
    args = [pid]
    if season:
        sql += ' AND season=?'
        args.append(season)
    sql += ' ORDER BY game_date DESC,game_id DESC'
    if limit:
        sql += ' LIMIT ?'
        args.append(limit)
    return db.execute(sql, args).fetchall()


def upcoming(db, team_id, today, season, now=None):
    if team_id <= 0:
        return []
    now = now or utc_now()
    return db.execute('''SELECT *, CASE WHEN home_id=? THEN away_abbr ELSE home_abbr END AS opponent,
         CASE WHEN home_id=? THEN 1 ELSE 0 END AS home
         FROM schedule WHERE (home_id=? OR away_id=?) AND game_date>=? AND season=? AND status=1
         AND (tipoff_utc IS NULL OR tipoff_utc>?)
         ORDER BY game_date,tipoff_utc,game_id LIMIT 5''',
         (team_id, team_id, team_id, team_id, today, season, now)).fetchall()


def predict(logs, opponent, home):
    """logs: newest first; use only previously completed appearances.
    Recent weighted mean + shrunken opponent and venue adjustments.
    """
    if len(logs) < 5:
        raise ValueError('At least five completed appearances are required.')
    recent = logs[:10]
    long = logs[:30]
    vs = [r for r in logs[:82] if r['opponent'] == opponent]
    venue = [r for r in long if r['home'] == home]
    result = {}
    for k in METRICS:
        weights = range(len(recent), 0, -1)
        rec = sum(w*r[k] for w, r in zip(weights, recent))/sum(weights)
        avg = statistics.mean(r[k] for r in long)
        base = 0.65*rec + 0.35*avg
        opp_adj = 0.25 * len(vs)/(len(vs)+5) * (statistics.mean(r[k] for r in vs)-avg) if vs else 0
        venue_adj = 0.20 * len(venue)/(len(venue)+8) * (statistics.mean(r[k] for r in venue)-avg) if venue else 0
        result[k] = round(max(0, base+opp_adj+venue_adj), 1)
    return result


def backtest(logs):
    """Walk-forward one-game forecasts on up to 20 most recent games; no lookahead."""
    n = min(20, len(logs)-5)
    if n < 1:
        return None
    errors = {k: [] for k in METRICS}
    baseline = {k: [] for k in METRICS}
    for i in range(n):
        target, past = logs[i], logs[i+1:]
        pred = predict(past, target['opponent'], target['home'])
        for k in METRICS:
            errors[k].append(abs(target[k]-pred[k]))
            baseline[k].append(abs(target[k]-statistics.mean(r[k] for r in past[:10])))
    return n, {k: statistics.mean(v) for k, v in errors.items()}, {k:statistics.mean(v) for k, v in baseline.items()}


def print_table(headers, rows):
    rows = [[str(v) for v in r] for r in rows]
    widths = [max(len(str(h)), *( [len(r[i]) for r in rows] or [0])) for i, h in enumerate(headers)]
    def line(values):
        return '  '.join(str(v).ljust(w) for v, w in zip(values, widths))
    print(line(headers))
    print('  '.join('-'*w for w in widths))
    for row in rows:
        print(line(row))


def show_stats(db, player, season):
    print(f'\n{player["full_name"]} | {player["team_abbr"]} | {season}')
    for label, limit in (('Season', None), ('Last 5', 5), ('Last 10', 10)):
        agg = db.execute('''SELECT COUNT(*) AS gp, AVG(minutes) AS min,
            AVG(pts) AS pts, AVG(reb) AS reb, AVG(ast) AS ast, AVG(stl) AS stl,
            AVG(blk) AS blk, AVG(tov) AS tov,
            100.0*SUM(fgm)/NULLIF(SUM(fga),0) AS fg,
            100.0*SUM(fg3m)/NULLIF(SUM(fg3a),0) AS three,
            100.0*SUM(ftm)/NULLIF(SUM(fta),0) AS ft
            FROM (SELECT * FROM game_logs WHERE player_id=? AND season=? AND minutes>0
                  ORDER BY game_date DESC,game_id DESC LIMIT ?)''', (player['player_id'], season, limit or -1)).fetchone()
        fmt = lambda v: f'{v:.1f}' if v is not None else '-'
        print(f'\n{label} ({agg["gp"]} appearances)')
        print_table(['MIN', 'PTS', 'REB', 'AST', 'STL', 'BLK', 'TOV', 'FG%', '3P%', 'FT%'], [[fmt(agg[k]) for k in ('min', *METRICS, 'fg', 'three', 'ft')]])
    print('\nLatest 10 game logs:')
    print_table(['DATE', 'OPP', 'H/A', 'MIN', *[k.upper() for k in METRICS]],
                [[r['game_date'], r['opponent'], 'H' if r['home'] else 'A', f"{r['minutes']:.1f}", *[r[k] for k in METRICS]]
                 for r in history(db, player['player_id'], 10, season)])
    print('Player info last refreshed:', player['updated_at'])


def forecast(db, player, season, today=None, now=None):
    today = today or nba_today().isoformat()
    # Only logs through the forecast date, never future data.
    logs = [r for r in history(db, player['player_id']) if r['game_date']<=today and r['season'] in (season, previous_season(season))]
    games = upcoming(db, player['team_id'], today, season, now)
    if len(logs)<5:
        raise ValueError('At least five appearances in the last two seasons required.')
    if not games:
        raise ValueError('No upcoming regular-season games in cache. Refresh schedule and player team info.')
    if len(games)<5:
        print(f'Only {len(games)} eligible scheduled games available. No games invented.')
    stamp = db.execute('SELECT value FROM metadata WHERE key=?', ('schedule_'+season,)).fetchone()
    print(f'\n{player["full_name"]} — next {len(games)} scheduled team games')
    print('Schedule refreshed:', stamp['value'] if stamp else 'unknown')
    print('Conditional on player appearing; no injury or lineup adjustment.')
    run_id = utc_now()+'-'+uuid.uuid4().hex[:8]
    rows, saved = [], []
    for g in games:
        pred = predict(logs, g['opponent'], g['home'])
        rows.append([g['game_date'], g['opponent'], 'H' if g['home'] else 'A', *[f'{pred[k]:.1f}' for k in METRICS]])
        saved.append((run_id, player['player_id'], g['game_id'], g['game_date'], g['opponent'], g['home'], *[pred[k] for k in METRICS]))
    with db:
        db.executemany('INSERT INTO forecasts VALUES (?,?,?,?,?,?,?,?,?,?,?,?)', saved)
    print_table(['DATE', 'OPP', 'H/A', *[k.upper() for k in METRICS]], rows)
    result = backtest(logs)
    if result:
        n, mae, baseline = result
        print(f'\nHistorical walk-forward MAE ({n} games; lower is better)')
        print_table(['MODEL', *[k.upper() for k in METRICS]], [['Tracker', *[f'{mae[k]:.2f}' for k in METRICS]], ['Last-10 mean', *[f'{baseline[k]:.2f}' for k in METRICS]]])
    print('Forecasts saved in SQLite. Historical error is not a guarantee of future accuracy.')


def seed_demo(db):
    # Entirely synthetic data: not real NBA game logs or future fixtures.
    season = season_for(date(2026, 12, 11))
    today = date(2026, 12, 11)
    with db:
        db.execute('INSERT OR REPLACE INTO metadata VALUES (?,?)', ('demo', 'synthetic'))
        save_player(db, 999999, 'Demo Player', 999001, 'DEM')
        rows=[]
        opps=['AAA', 'BBB', 'CCC', 'DDD', 'EEE']
        for i in range(30):
            pts=19+(i*7)%15
            reb=4+(i*3)%7
            ast=3+(i*5)%8
            fgm, fg3m = (pts-3)//2, 3
            ftm = pts-2*fgm-fg3m
            rows.append((999999, f'DEMO{i:03}', season, (today-timedelta(days=(30-i)*2)).isoformat(), opps[i%5], i%2, 31.0+i%6, pts, reb, ast, i%3, i%2, 1+i%4, fgm, fgm+8, fg3m, 7, ftm, ftm+2))
        save_logs(db, rows)
        db.execute('DELETE FROM schedule WHERE season=?', (season,))
        for i, opp in enumerate(opps):
            d=(today+timedelta(days=i*2+1)).isoformat()
            home=i%2==0
            db.execute('INSERT INTO schedule VALUES (?,?,?,?,?,?,?,?,?,?)', (f'FIX{i}', season, d, d+'T23:00:00+00:00', 999001 if home else 999010+i, 'DEM' if home else opp, 999010+i if home else 999001, opp if home else 'DEM', 1, utc_now()))
        db.execute('INSERT OR REPLACE INTO metadata VALUES (?,?)', ('schedule_'+season, utc_now()))
    return season, today.isoformat()


def menu(db):
    while True:
        print('\nNBA STATS TRACKER\n1. Sync player + season schedule\n2. View player stats\n3. Predict next five games\n4. List cached players\n5. Exit')
        choice=input('Select: ').strip()
        if choice=='5':
            return
        try:
            if choice in ('1', '2', '3'):
                query=input('Player name or NBA ID: ').strip()
                season=input(f'Season [{season_for(nba_today())}]: ').strip() or season_for(nba_today())
                if choice=='1':
                    sync_player(db, query, season)
                    sync_schedule(db, season)
                elif choice=='2':
                    show_stats(db, get_player(db, query), season)
                else:
                    forecast(db, get_player(db, query), season)
            elif choice=='4':
                list_players(db)
            else:
                print('Choose 1–5.')
        except (ValueError, RuntimeError, ImportError, sqlite3.Error) as exc:
            print('Error:', exc)


def list_players(db):
    print_table(['ID', 'PLAYER', 'TEAM', 'GAMES'], db.execute('''SELECT p.player_id,p.full_name,p.team_abbr,COUNT(g.game_id)
       FROM players p LEFT JOIN game_logs g USING(player_id) GROUP BY p.player_id ORDER BY p.full_name''').fetchall())


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', type=Path, default=DEFAULT_DB, help='SQLite database path (before command)')
    sub=parser.add_subparsers(dest='command')
    for cmd in ('sync', 'stats', 'predict'):
        p=sub.add_parser(cmd)
        p.add_argument('player')
        p.add_argument('--season', default=season_for(nba_today()))
    p=sub.add_parser('schedule')
    p.add_argument('--season', default=season_for(nba_today()))
    sub.add_parser('players')
    sub.add_parser('demo')
    args=parser.parse_args()
    try:
        if args.command=='demo':
            with connect(DEMO_DB) as db:
                season, today=seed_demo(db)
                print('SYNTHETIC DEMO — no real player stats or actual NBA fixtures.\n')
                player=get_player(db, 'Demo Player')
                show_stats(db, player, season)
                forecast(db, player, season, today, today+'T00:00:00+00:00')
        else:
            with connect(args.db) as db:
                if args.command=='sync':
                    sync_player(db, args.player, args.season)
                    sync_schedule(db, args.season)
                elif args.command=='schedule':
                    sync_schedule(db, args.season)
                elif args.command=='stats':
                    show_stats(db, get_player(db, args.player), args.season)
                elif args.command=='predict':
                    forecast(db, get_player(db, args.player), args.season)
                elif args.command=='players':
                    list_players(db)
                else:
                    menu(db)
    except (ValueError, RuntimeError, ImportError, sqlite3.Error) as exc:
        print('Error:', exc, file=sys.stderr)
        return 1
    except (EOFError, KeyboardInterrupt):
        print('\nExiting.')
        return 0
    return 0


if __name__=='__main__':
    sys.exit(main())
