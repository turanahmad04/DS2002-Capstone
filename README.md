# ACC Reality Check

**DS2002 · Fall 2026 · Capstone**

Which ACC men's basketball teams are as good as their records, and which ones have built their records on easy opponents?

## Team

| Name | GitHub | Main contributions |
|------|--------|--------------------|
| Turan Ahmad | [turanahmad04](https://github.com/turanahmad04) | Extract and transform pipeline, name crosswalk, SQLite schema and load, Q1–Q5, decision log |
| Danny Oppenheimer | [DannyOppenheimer](https://github.com/DannyOppenheimer) | Published API and PythonAnywhere deploy, Q6 |

## Summary

We combined Bart Torvik's daily team ratings with ESPN game results and box scores in a SQLite database, answered six questions with SQL, and published the results as a web API. Comparing records with schedule strength and adjusted efficiency separates teams whose records look alike: Virginia (11–1) pairs its record with an above-median schedule and the best efficiency margin in the conference (27.22, just ahead of Duke's 27.18), while Syracuse (9–2) played the weakest schedule in the ACC (average opponent Barthag 0.396) and its raw efficiency margin of 27.5 falls to 14.5 once Torvik adjusts for opponents. Louisville (8–4) faced the hardest schedule (0.688) and is rated far better than its record. The full answers, with the number of games each rests on, are in Section 4 of the notebook.

## Data sources

| Source | URL | Pulled | Notes |
|--------|-----|--------|-------|
| Bart Torvik team ratings (CSV) | https://barttorvik.com/2027_team_results.csv | Snapshots dated 2026-11-18 through 2026-12-18 (13 dates) | Team ratings, adjusted efficiency, tempo and strength of schedule. |
| ESPN scoreboard (JSON) | https://site.api.espn.com/apis/site/v2/sports/basketball/mens-college-basketball/scoreboard?groups=2&dates=YYYYMMDD&limit=200 | Pulled on each pipeline run; the current database covers every date from 2026-11-01 to 2026-12-17 | `groups=2` limits it to games involving an ACC team |
| ESPN game summary (JSON) | https://site.api.espn.com/apis/site/v2/sports/basketball/mens-college-basketball/summary?event=GAME_ID | Pulled on each pipeline run, one per finished game (215 games in the current database) | Team and player box scores |

Raw ESPN responses are saved under `raw/` and read from there on later runs. `raw/` is left out of the repository because the notebook rebuilds it from the sources.

## How to run the notebook

1. Open `Capstone.ipynb` in Colab, Kaggle, or Jupyter, with the dated `torvik_*.csv` files in the same folder.
2. Torvik refuses requests from Colab, so download each day's snapshot in a browser from the Torvik URL above and save it as `torvik_YYYY-MM-DD.csv` (the Eastern date) next to the notebook.
3. Restart the kernel and run every cell from the top. The pipeline downloads any ESPN dates it has not saved yet, rebuilds the tables, and loads `acc.db`. Rerunning it adds new games without duplicating rows.

Libraries: `pandas`, `requests`, `matplotlib`, and `sqlite3` from the standard library.

## Database (`acc.db`)

| Table | One row per | Primary key | Rows (Dec 18 run) |
|-------|-------------|-------------|------|
| `teams` | team in our games, with ESPN id, ESPN name, Torvik name, and ACC flag | `team_id` | 171 |
| `team_crosswalk` | ESPN or Torvik spelling of a team name | `source, source_name` | 341 |
| `ratings` | team per Torvik snapshot date | `team, snapshot_date` | 4,745 |
| `games` | finished game, with Eastern date, UTC start, teams, scores, neutral site | `game_id` | 215 |
| `team_games` | team per game, with margin, box score totals, and estimated possessions | `game_id, team_id` | 430 |
| `player_games` | player per game | `game_id, player_id` | 4,665 |

Every table is loaded with `INSERT OR REPLACE`, and the notebook shows that loading twice leaves every row count unchanged.

## The API

**Live address:** https://dannyoppenheimer.pythonanywhere.com, with interactive docs at https://dannyoppenheimer.pythonanywhere.com/docs

The code is in `api/` (`main.py` and `requirements.txt`). It is a FastAPI app on a free PythonAnywhere account that reads only `acc.db`, and every value from a request reaches SQL through a `?` placeholder.

| Route | What it returns | Errors |
|-------|-----------------|--------|
| `/teams` | All 18 ACC teams with record, efficiency margin, average opponent Barthag, and a label | none |
| `/teams/{team}` | One team's summary and its last five games, with opponent and margin | 404 for an unknown or non-ACC team |
| `/games?date=YYYY-MM-DD` | Every game on that Eastern date, with both teams and both scores | 400 for a malformed date |
| `/matchup?a=...&b=...` | Both teams' current ratings, the favorite (higher Barthag), and the gap between their efficiency margins | 404 for an unknown or unrated team, 400 for the same team twice |
| `/leaders?stat=...` | ACC players ranked per game by points, rebounds, assists, steals, or blocks | 400 for any other stat |

**Labels.** Each team's winning percentage and average opponent Barthag are compared with the ACC medians: *Earned it* (both at or above), *Built on easy wins* (good record, soft schedule), *Better than its record* (weaker record, hard schedule), *Losing to a soft schedule* (both below). **Leaders** count only players who appeared in at least half of their team's games.

To run it locally from the repository root: `pip install -r api/requirements.txt`, then `uvicorn main:app --app-dir api --reload`, and open http://127.0.0.1:8000/docs. Locally it reads the `acc.db` in the repository root.

To update the live site after a new pipeline run, upload the new `acc.db` to `~/my_fastapi/` on PythonAnywhere and run `pa website reload --domain dannyoppenheimer.pythonanywhere.com`.

## Reflection

Our answers to the five reflection questions are in **Section 7 of `Capstone.ipynb`**.

## Presentation

Recorded presentation (8 minutes or less): https://drive.google.com/file/d/1bQ0NLy91DPmVQpt6MFS0C-ttWdfQaHGc/view?usp=sharing
