-- Example player ID: 201939 (Stephen Curry). Run against nba_tracker.db.
-- All cached players and number of appearances.
SELECT p.full_name, p.team_abbr, COUNT(g.game_id) AS games
FROM players p LEFT JOIN game_logs g USING(player_id)
GROUP BY p.player_id ORDER BY p.full_name;

-- Season averages and shooting efficiency.
SELECT season, COUNT(*) AS gp, ROUND(AVG(pts),2) AS ppg,
       ROUND(AVG(reb),2) AS rpg, ROUND(AVG(ast),2) AS apg,
       ROUND(100.0*SUM(fgm)/NULLIF(SUM(fga),0),2) AS fg_pct
FROM game_logs WHERE player_id=201939 AND minutes>0 GROUP BY season;

-- Latest ten completed appearances.
SELECT game_date, opponent, home, pts, reb, ast, stl, blk, tov
FROM game_logs WHERE player_id=201939 AND minutes>0
ORDER BY game_date DESC, game_id DESC LIMIT 10;

-- Opponent-specific averages.
SELECT opponent, COUNT(*) AS games, ROUND(AVG(pts),2) AS ppg,
       ROUND(AVG(reb),2) AS rpg, ROUND(AVG(ast),2) AS apg
FROM game_logs WHERE player_id=201939 AND minutes>0
GROUP BY opponent ORDER BY games DESC;

-- Compare saved prediction with actual game stats once available.
SELECT f.run_id, f.game_date, f.opponent, f.pts AS predicted_pts,
       g.pts AS actual_pts, ROUND(ABS(f.pts-g.pts),2) AS absolute_error
FROM forecasts f JOIN game_logs g ON f.player_id=g.player_id AND f.game_id=g.game_id
WHERE f.player_id=201939 ORDER BY f.run_id DESC, f.game_date;
