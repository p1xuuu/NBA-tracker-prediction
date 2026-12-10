import contextlib
import io
import unittest
from datetime import date
from unittest.mock import patch
import tracker as t


class TrackerTests(unittest.TestCase):
    def setUp(self):
        self.db = t.connect(':memory:')

    def tearDown(self):
        self.db.close()

    def seed(self):
        self.season, self.today = t.seed_demo(self.db)
        self.player = t.get_player(self.db, 'Demo Player')

    def test_season(self):
        self.assertEqual(t.season_for(date(2026, 12, 11)), '2026-27')
        self.assertEqual(t.season_for(date(2027, 1, 11)), '2026-27')
        self.assertEqual(t.previous_season('2026-27'), '2025-26')

    def test_normalize_log(self):
        raw = dict(Game_ID='0022600100', GAME_DATE='DEC 10, 2026', MATCHUP='LAL @ BOS', MIN='35:30', PTS=25, REB=7, AST=6, STL=1, BLK=2, TOV=3, FGM=9, FGA=19, FG3M=2, FG3A=5, FTM=5, FTA=6)
        r=t.normalize_log(raw, 2544, '2026-27')
        self.assertEqual(r[3:8], ('2026-12-10', 'BOS', 0, 35.5, 25))

    def test_normalize_schedule(self):
        raw=dict(gameId='0022600123', gameDate='12/12/2026 00:00:00', gameDateTimeUTC='2026-12-13T00:30:00Z', gameStatus=1, homeTeam_teamId=1, awayTeam_teamId=2, homeTeam_teamTricode='AAA', awayTeam_teamTricode='BBB')
        row=t.normalize_schedule(raw, '2026-27')
        self.assertEqual(row[2], '2026-12-12')
        self.assertEqual(row[3], '2026-12-13T00:30:00+00:00')
        self.assertIsNone(t.normalize_schedule(dict(raw, gameStatusText='Postponed'), '2026-27'))
        self.assertIsNone(t.normalize_schedule(dict(raw, gameId='0062600123'), '2026-27'))

    def test_sync_with_mock_api_and_upsert(self):
        raw = dict(Game_ID='0022600100', GAME_DATE='DEC 10, 2026', MATCHUP='LAL @ BOS', MIN=35, PTS=25, REB=7, AST=6, STL=1, BLK=2, TOV=3, FGM=9, FGA=19, FG3M=2, FG3A=5, FTM=5, FTA=6)
        info = dict(DISPLAY_FIRST_LAST='Example Player', TEAM_ID=1, TEAM_ABBREVIATION='LAL')
        with patch.object(t, 'resolve_player', return_value={'id':2544}), patch.object(t, 'get_player_info', return_value=info), patch.object(t, 'get_logs', side_effect=lambda p, s: [raw] if s=='2026-27' else []), patch.object(t.time, 'sleep'), contextlib.redirect_stdout(io.StringIO()):
            t.sync_player(self.db, 'Example', '2026-27')
            t.sync_player(self.db, 'Example', '2026-27')
        self.assertEqual(len(t.history(self.db, 2544)), 1)

    def test_schedule_refresh_and_cache(self):
        raw=dict(gameId='0022600123', gameDate='12/12/2026 00:00:00', gameDateTimeUTC='2026-12-13T00:30:00Z', gameStatus=1, homeTeam_teamId=1, awayTeam_teamId=2, homeTeam_teamTricode='AAA', awayTeam_teamTricode='BBB')
        with patch.object(t, 'schedule_from_cdn', return_value=[raw]), contextlib.redirect_stdout(io.StringIO()):
            t.sync_schedule(self.db, '2026-27')
        self.assertEqual(len(t.upcoming(self.db, 1, '2026-12-11', '2026-27', '2026-12-11T00:00:00+00:00')), 1)
        with patch.object(t, 'schedule_from_cdn', side_effect=RuntimeError('offline')), patch.object(t, 'schedule_from_api', side_effect=RuntimeError('offline')), patch.object(t.time, 'sleep'):
            with self.assertRaises(RuntimeError):
                t.sync_schedule(self.db, '2026-27')
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM schedule').fetchone()[0], 1)

    def test_demo_forecast_and_backtest(self):
        self.seed()
        logs=t.history(self.db, 999999)
        self.assertEqual(len(logs), 30)
        self.assertEqual(t.backtest(logs)[0], 20)
        self.assertTrue(all(v>=0 for v in t.predict(logs, 'AAA', 1).values()))
        with contextlib.redirect_stdout(io.StringIO()):
            t.forecast(self.db, self.player, self.season, self.today, self.today+'T00:00:00+00:00')
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM forecasts').fetchone()[0], 5)

    def test_no_lookahead_and_insufficient_data(self):
        self.seed()
        logs=t.history(self.db, 999999)
        with self.assertRaises(ValueError):
            t.predict(logs[:4], 'AAA', 1)
        expected=t.predict(logs[1:], logs[0]['opponent'], logs[0]['home'])
        result=t.backtest(logs[:6])
        direct=t.predict(logs[1:6], logs[0]['opponent'], logs[0]['home'])
        self.assertAlmostEqual(result[1]['pts'], abs(logs[0]['pts']-direct['pts']))
        self.assertIsNotNone(expected)

    def test_demo_idempotent_and_separate(self):
        self.seed()
        t.seed_demo(self.db)
        self.assertEqual(len(t.history(self.db, 999999)), 30)
        with self.assertRaises(ValueError):
            t.sync_player(self.db, 'Example', '2026-27')

    def test_upcoming_limit_and_team(self):
        self.seed()
        games=t.upcoming(self.db, 999001, self.today, self.season, self.today+'T00:00:00+00:00')
        self.assertEqual(len(games), 5)
        self.assertEqual(games[0]['opponent'], 'AAA')
        self.assertEqual(games[1]['home'], 0)
        self.assertEqual(len(t.upcoming(self.db, 123, self.today, self.season)), 0)

if __name__=='__main__':
    unittest.main(verbosity=2)
