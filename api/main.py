"""
ACC Reality Check API (DS2002 capstone).

Reads only acc.db, which the notebook pipeline builds. It never calls Torvik or ESPN,
so it works on a free PythonAnywhere account and keeps working if a source goes down.

GET /teams                      all 18 ACC teams with record, efficiency margin,
                                average opponent Barthag, and a schedule label
GET /teams/{team}               one team's summary and its last five games (404 if unknown)
GET /games?date=YYYY-MM-DD      every game on that Eastern date (400 if the date is malformed)
GET /matchup?a=...&b=...        both teams' current ratings, the favorite, and the margin gap
GET /leaders?stat=...           ACC players ranked per game by points, rebounds, assists,
                                steals, or blocks (400 for any other stat)

Every value that comes from a request reaches SQL through a ? placeholder.

Run locally from the repo root:  uvicorn main:app --app-dir api --reload
then open http://127.0.0.1:8000/docs
"""
from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path
from statistics import median

from fastapi import FastAPI, HTTPException, Query

# On PythonAnywhere acc.db is uploaded next to this file. Running from the repo,
# fall back to the copy one folder up so the database is not duplicated in git.
HERE = Path(__file__).resolve().parent
DB_CANDIDATES = [HERE / "acc.db", HERE.parent / "acc.db"]

# The stat a caller may ask for, mapped to its player_games column.
# Column names cannot go through a ? placeholder, so only these fixed names reach the SQL.
LEADER_STATS = {
    "points": "points",
    "rebounds": "rebounds",
    "assists": "assists",
    "steals": "steals",
    "blocks": "blocks",
}

# Team labels: each team's record and schedule compared with the ACC medians.
# (good record, hard schedule) -> label
LABELS = {
    (True, True): "Earned it",
    (True, False): "Built on easy wins",
    (False, True): "Better than its record",
    (False, False): "Losing to a soft schedule",
}

app = FastAPI(
    title="ACC Reality Check",
    description=(
        "Which ACC men's basketball teams are as good as their records? "
        "Results from a SQLite database built from Bart Torvik's ratings and ESPN box scores."
    ),
    version="1.0.0",
)


def _db_uri() -> str:
    """Read-only URI, so a missing file is an error instead of a new empty database."""
    for path in DB_CANDIDATES:
        if path.exists():
            return path.as_uri() + "?mode=ro"
    raise HTTPException(
        status_code=503,
        detail="acc.db was not found next to main.py. Upload it and reload the site.",
    )


def query(sql: str, params: tuple = ()) -> list[dict]:
    """Run one SELECT and return its rows as dictionaries."""
    try:
        with closing(sqlite3.connect(_db_uri(), uri=True)) as conn:
            conn.row_factory = sqlite3.Row
            return [dict(row) for row in conn.execute(sql, params).fetchall()]
    except sqlite3.OperationalError as exc:
        # A 0-byte or partial acc.db opens fine but has no tables.
        raise HTTPException(
            status_code=503,
            detail=f"Database error ({exc}). Check that the full acc.db was uploaded.",
        ) from exc


# One row per ACC team, using the newest ratings snapshot for the team and its opponents.
TEAM_SUMMARY_SQL = """
    WITH latest AS (
        SELECT MAX(snapshot_date) AS snapshot_date FROM ratings
    )
    SELECT
        t.team_id,
        t.espn_name AS team,
        t.torvik_name,
        COUNT(*) AS games,
        SUM(tg.margin > 0) AS wins,
        SUM(tg.margin < 0) AS losses,
        ROUND(100.0 * SUM(tg.margin > 0) / COUNT(*), 1) AS win_pct,
        ROUND(AVG(tg.margin), 1) AS avg_margin,
        ROUND(r.adjoe - r.adjde, 2) AS efficiency_margin,
        ROUND(r.barthag, 4) AS barthag,
        ROUND(AVG(opp_r.barthag), 4) AS avg_opponent_barthag,
        COUNT(*) - COUNT(opp_r.barthag) AS unrated_opponents,
        r.record AS torvik_record,
        latest.snapshot_date AS ratings_date
    FROM team_games tg
    CROSS JOIN latest
    JOIN teams t
        ON t.team_id = tg.team_id
    JOIN teams opp
        ON opp.team_id = tg.opponent_id
    JOIN ratings r
        ON r.team = t.torvik_name
        AND r.snapshot_date = latest.snapshot_date
    LEFT JOIN ratings opp_r
        ON opp_r.team = opp.torvik_name
        AND opp_r.snapshot_date = latest.snapshot_date
    WHERE t.is_acc = 1
    GROUP BY t.team_id
    ORDER BY win_pct DESC, efficiency_margin DESC
"""


def team_summaries() -> tuple[list[dict], dict]:
    """All 18 ACC teams with their label, plus the medians the labels were cut at."""
    teams = query(TEAM_SUMMARY_SQL)
    if not teams:
        raise HTTPException(status_code=503, detail="No ACC teams found in acc.db.")

    cutoffs = {
        "median_win_pct": median(t["win_pct"] for t in teams),
        "median_avg_opponent_barthag": round(
            median(t["avg_opponent_barthag"] for t in teams), 4
        ),
    }
    for t in teams:
        good_record = t["win_pct"] >= cutoffs["median_win_pct"]
        hard_schedule = t["avg_opponent_barthag"] >= cutoffs["median_avg_opponent_barthag"]
        t["record"] = f"{t['wins']}-{t['losses']}"
        t["label"] = LABELS[(good_record, hard_schedule)]
    return teams, cutoffs


def resolve_team(name: str, acc_only: bool) -> dict:
    """
    Find a team by its ESPN spelling, its Torvik spelling (both via team_crosswalk),
    or its ESPN id, ignoring case. Hyphens and underscores may stand in for spaces,
    so /teams/north-carolina works as well as /teams/North%20Carolina.
    """
    spaced = name.replace("-", " ").replace("_", " ")
    rows = query(
        """
        SELECT DISTINCT t.team_id, t.espn_name, t.torvik_name, t.is_acc
        FROM teams t
        LEFT JOIN team_crosswalk c
            ON c.team_id = t.team_id
        WHERE (
                lower(c.source_name) = lower(?)
                OR lower(c.source_name) = lower(?)
                OR t.team_id = ?
              )
          AND (t.is_acc = 1 OR ? = 0)
        """,
        (name, spaced, name, int(acc_only)),
    )
    if not rows:
        what = "ACC team" if acc_only else "team"
        raise HTTPException(status_code=404, detail=f"No {what} named '{name}'.")
    return rows[0]


@app.get("/")
def root():
    """Where to start."""
    return {
        "message": "ACC Reality Check API. Open /docs to try every route.",
        "routes": [
            "/teams",
            "/teams/{team}",
            "/games?date=YYYY-MM-DD",
            "/matchup?a=...&b=...",
            "/leaders?stat=points|rebounds|assists|steals|blocks",
        ],
    }


@app.get("/teams")
def list_teams():
    """
    All 18 ACC teams with record, efficiency margin (Torvik adjoe - adjde), average
    opponent Barthag from our own games, and a label comparing record and schedule
    with the ACC medians.
    """
    teams, cutoffs = team_summaries()
    return {
        "ratings_date": teams[0]["ratings_date"],
        "label_rule": {
            **cutoffs,
            "labels": {
                "Earned it": "win_pct >= median and avg_opponent_barthag >= median",
                "Built on easy wins": "win_pct >= median and avg_opponent_barthag < median",
                "Better than its record": "win_pct < median and avg_opponent_barthag >= median",
                "Losing to a soft schedule": "win_pct < median and avg_opponent_barthag < median",
            },
        },
        "count": len(teams),
        "teams": teams,
    }


@app.get("/teams/{team}")
def one_team(team: str):
    """One ACC team's summary and its last five games, newest first. Unknown team: 404."""
    found = resolve_team(team, acc_only=True)
    teams, _ = team_summaries()
    summary = next(t for t in teams if t["team_id"] == found["team_id"])

    last_five = query(
        """
        SELECT
            tg.game_id,
            tg.game_date,
            opp.espn_name AS opponent,
            tg.location,
            tg.points_for,
            tg.points_against,
            tg.margin,
            CASE WHEN tg.margin > 0 THEN 'W' ELSE 'L' END AS result
        FROM team_games tg
        JOIN games g
            ON g.game_id = tg.game_id
        JOIN teams opp
            ON opp.team_id = tg.opponent_id
        WHERE tg.team_id = ?
        ORDER BY g.start_utc DESC
        LIMIT 5
        """,
        (found["team_id"],),
    )
    return {**summary, "last_five_games": last_five}


@app.get("/games")
def games_on(
    date_: str = Query(..., alias="date", description="Eastern date, YYYY-MM-DD"),
):
    """Every game in the database on that Eastern date, with both teams and both scores."""
    try:
        day = date.fromisoformat(date_)
    except ValueError:
        raise HTTPException(
            status_code=400,
            detail=f"date must be written YYYY-MM-DD, got '{date_}'.",
        )

    games = query(
        """
        SELECT
            g.game_id,
            g.game_date,
            g.start_utc,
            home.espn_name AS home_team,
            g.home_score,
            away.espn_name AS away_team,
            g.away_score,
            g.neutral_site,
            CASE WHEN g.home_score > g.away_score
                 THEN home.espn_name ELSE away.espn_name END AS winner
        FROM games g
        JOIN teams home
            ON home.team_id = g.home_id
        JOIN teams away
            ON away.team_id = g.away_id
        WHERE g.game_date = ?
        ORDER BY g.start_utc
        """,
        (day.isoformat(),),
    )
    for g in games:
        g["neutral_site"] = bool(g["neutral_site"])
    return {"date": day.isoformat(), "count": len(games), "games": games}


def current_rating(name: str) -> dict:
    """Newest Torvik row for a team named by any spelling the crosswalk knows."""
    team = resolve_team(name, acc_only=False)
    rows = query(
        """
        SELECT
            r.team AS torvik_name,
            r.snapshot_date AS ratings_date,
            r.record,
            ROUND(r.barthag, 4) AS barthag,
            ROUND(r.adjoe, 2) AS adjoe,
            ROUND(r.adjde, 2) AS adjde,
            ROUND(r.adjoe - r.adjde, 2) AS efficiency_margin,
            ROUND(r.adjt, 1) AS adjt
        FROM ratings r
        WHERE r.team = ?
          AND r.snapshot_date = (SELECT MAX(snapshot_date) FROM ratings)
        """,
        (team["torvik_name"],),
    )
    if not rows:
        raise HTTPException(
            status_code=404,
            detail=f"'{team['espn_name']}' has no Torvik rating (not a Division I team).",
        )
    return {"team": team["espn_name"], **rows[0]}


@app.get("/matchup")
def matchup(
    a: str = Query(..., description="First team, e.g. Virginia"),
    b: str = Query(..., description="Second team, e.g. Duke"),
):
    """
    Both teams' current ratings, the favorite (higher Barthag), and the gap between their
    efficiency margins. Unknown or unrated team: 404. The same team twice: 400.
    """
    team_a = current_rating(a)
    team_b = current_rating(b)
    if team_a["torvik_name"] == team_b["torvik_name"]:
        raise HTTPException(status_code=400, detail="a and b must be two different teams.")

    if team_a["barthag"] > team_b["barthag"]:
        favorite = team_a["team"]
    elif team_b["barthag"] > team_a["barthag"]:
        favorite = team_b["team"]
    else:
        favorite = None

    return {
        "ratings_date": team_a["ratings_date"],
        "a": team_a,
        "b": team_b,
        "favorite": favorite,
        "efficiency_margin_gap": round(
            abs(team_a["efficiency_margin"] - team_b["efficiency_margin"]), 2
        ),
    }


@app.get("/leaders")
def leaders(
    stat: str = Query(..., description="points, rebounds, assists, steals, or blocks"),
    limit: int = Query(10, ge=1, le=100, description="How many players to return"),
):
    """
    ACC players ranked by the stat per game played. A player qualifies after appearing
    in at least half of his team's games. Any other stat: 400.
    """
    column = LEADER_STATS.get(stat.lower())
    if column is None:
        raise HTTPException(
            status_code=400,
            detail=f"stat must be one of {', '.join(LEADER_STATS)}; got '{stat}'.",
        )

    # column comes from LEADER_STATS, never from the request; limit goes through ?.
    players = query(
        f"""
        WITH team_counts AS (
            SELECT team_id, COUNT(*) AS team_games
            FROM team_games
            GROUP BY team_id
        ),
        players AS (
            SELECT
                p.player_id,
                p.player_name,
                t.espn_name AS team,
                COUNT(*) AS games,
                tc.team_games,
                SUM(p.{column}) AS total,
                AVG(p.{column}) AS raw_per_game
            FROM player_games p
            JOIN teams t
                ON t.team_id = p.team_id
            JOIN team_counts tc
                ON tc.team_id = p.team_id
            WHERE t.is_acc = 1
            GROUP BY p.player_id, p.team_id
        )
        SELECT
            RANK() OVER (ORDER BY raw_per_game DESC) AS rank,
            player_id,
            player_name,
            team,
            games,
            team_games,
            total,
            ROUND(raw_per_game, 2) AS per_game
        FROM players
        WHERE 2 * games >= team_games
        ORDER BY raw_per_game DESC, total DESC
        LIMIT ?
        """,
        (limit,),
    )
    return {
        "stat": column,
        "qualifying_rule": "played in at least half of the team's games",
        "count": len(players),
        "players": players,
    }
