"""Dashboard-д хэрэгтэй бүх тооцоог урьдчилан хийж dashboard/data/*.parquet болгоно (spec §9.1)."""
import json
import shutil
from pathlib import Path

import numpy as np
import pandas as pd

from src.uncertainty import CI

ROOT = Path(__file__).resolve().parents[1]
EXPECTED = ["players", "player_ci", "player_games", "team_games", "games", "standings", "pareto_league",
            "pareto_team", "clusters", "team_meta", "elo_coefs", "hypotheses", "quality_missing",
            "quality_matches", "cleaning_log", "model_metrics"]
LEVELS = {"95": 0.05, "80": 0.20, "50": 0.50}


def player_ci_fast(pts: np.ndarray, fga: np.ndarray, fta: np.ndarray, n_boot: int = 2000,
                   seed: int = 42) -> dict[str, CI]:
    """Нэг тоглогчийн тоглолт бүр нэг мөр тул мөрөөр bootstrap = тоглолтоор cluster bootstrap."""
    n = len(pts)
    idx = np.random.default_rng(seed).integers(0, n, (n_boot, n))
    ppg = pts[idx].mean(axis=1)
    denom = 2 * (fga[idx].sum(axis=1) + 0.44 * fta[idx].sum(axis=1))
    with np.errstate(divide="ignore", invalid="ignore"):
        ts = np.where(denom > 0, pts[idx].sum(axis=1) / denom, np.nan)
    tsa = 2 * (fga.sum() + 0.44 * fta.sum())
    ts_est = pts.sum() / tsa if tsa > 0 else np.nan
    out = {"ppg": CI(float(pts.mean()), *map(float, np.percentile(ppg, [2.5, 97.5])))}
    if np.isfinite(ts_est):
        lo, hi = np.nanpercentile(ts, [2.5, 97.5])
        out["ts_pct"] = CI(float(ts_est), float(min(lo, ts_est)), float(max(hi, ts_est)))
    return out


def win_probability(elo_a: float, elo_b: float, coefs: np.ndarray) -> tuple[float, float, float]:
    """P(A ялна) = sigmoid(β·(Elo_A − Elo_B)); β-ийн bootstrap дээжээс 95% интервал."""
    diff = elo_a - elo_b
    point = 1 / (1 + np.exp(-np.median(coefs) * diff))
    samples = 1 / (1 + np.exp(-coefs * diff))
    lo, hi = np.percentile(samples, [2.5, 97.5])
    return float(point), float(lo), float(hi)


def elo_coefficients(game_matrix: pd.DataFrame, n_boot: int = 500, seed: int = 42) -> np.ndarray:
    from sklearn.linear_model import LogisticRegression

    x = game_matrix[["elo_diff"]].to_numpy(float)
    y = game_matrix.y.to_numpy()
    rng = np.random.default_rng(seed)
    coefs = []
    for _ in range(n_boot):
        i = rng.integers(0, len(y), len(y))
        if len(np.unique(y[i])) == 2:
            coefs.append(LogisticRegression(fit_intercept=False, C=1e6).fit(x[i], y[i]).coef_[0, 0])
    return np.array(coefs)


def _team_games(tg: pd.DataFrame) -> pd.DataFrame:
    from src.charts.timeline import cumulative_winpct
    from src.uncertainty import wilson_ci

    parts = []
    for season in sorted(tg.season.unique()):
        c = cumulative_winpct(tg, season)
        for lvl, alpha in LEVELS.items():
            cis = [wilson_ci(int(w), int(n), alpha=alpha) for w, n in zip(c.wins, c.games)]
            c[f"lo{lvl}"], c[f"hi{lvl}"] = [x.lo for x in cis], [x.hi for x in cis]
        parts.append(c)
    return pd.concat(parts, ignore_index=True)


def _pbp_tables(p: Path, r: Path, games: pd.DataFrame, pg: pd.DataFrame, metrics: dict) -> dict[str, pd.DataFrame]:
    """Шидэлт, дамжуулалт, тоглолтын явцын хүснэгтүүд (файл байхгүй бол хоосон)."""
    if not (p / "shots.csv").exists() or "inplay" not in metrics:
        return {}
    from src.charts.shots import lead_changes

    names = pg.drop_duplicates("player_id").set_index("player_id").name.str.title()
    teams = dict(zip(pg.team_key, pg.team))
    gi = games[["game_id", "season", "phase", "date"]]
    shots = pd.read_csv(p / "shots.csv").merge(gi, on="game_id")
    shots = shots.assign(player_name=shots.player_id.map(names), team=shots.team_key.map(teams),
                         pts=shots.made.astype(int) * (2 + shots.three.astype(int)))[
        ["game_id", "season", "phase", "team", "player_id", "player_name", "is_import", "made", "three", "court_x",
         "court_y", "dist", "zone", "location_ok", "pts"]]
    assists = pd.read_csv(p / "assists.csv").merge(gi, on="game_id")
    assists = assists.assign(team=assists.team_key.map(teams), passer=assists.passer_id.map(names),
                             scorer=assists.scorer_id.map(names))
    pbp = pd.read_csv(p / "pbp.csv.gz")
    # Онооны зөрүү өөрчлөгдсөн мөч ба үеийн заагуудыг л хадгална (графикт хангалттай, файл жижиг)
    pbp = pbp.sort_values(["game_id", "seq"])
    changed = pbp.groupby("game_id").margin.diff().fillna(1).ne(0) | pbp.type.isin(["start", "end"])
    flow = pbp.loc[changed, ["game_id", "elapsed", "period", "home", "away", "margin"]]
    lc = pbp.groupby("game_id").apply(lead_changes, include_groups=False).rename("lead_changes")
    game_list = games[["game_id", "season", "phase", "date", "home_team", "away_team", "home_pts", "away_pts",
                       "elo_pre_home", "elo_pre_away"]].merge(lc, left_on="game_id", right_index=True)
    params = metrics["inplay"]["params"]
    from src import insights as I

    imp = pg.groupby("player_id").is_import.max().to_dict()
    stints = I.lineup_stints(pbp)
    ioc = I.imports_on_court(stints, imp, games).merge(I.import_points_by_period(pbp, imp, games), on=["season", "period"])
    ps_all = pd.read_csv(p / "players_season.csv")
    insight = {
        "ins_imports": ioc.assign(coverage=I.lineup_coverage(stints)),
        "ins_lead": I.lead_safety(pbp, games),
        **_comeback_tables(I, pbp, imp, pg, games, names, pd.read_csv(p / "team_games.csv")),
        **_defense_tables(I, pbp, pg, games, names),
        "ins_comebacks": I.comebacks(pbp).merge(games[["game_id", "season", "date", "home_team", "away_team", "home_pts",
                                                       "away_pts"]], on="game_id"),
        "ins_distance": I.distance_curve(pd.read_csv(p / "shots.csv")),
        "ins_assisted": I.assisted_share(pd.read_csv(p / "shots.csv"), pd.read_csv(p / "assists.csv")).astype({"zone": str}),
        "ins_ratings": I.team_ratings(pd.read_csv(p / "team_games.csv")),
        "ins_usage": I.usage_table(pg),
        "ins_stability": I.season_stability(ps_all),
        "plus_minus": I.plus_minus_season(I.plus_minus_games(pbp), pg).assign(
            player_name=lambda d: d.player_id.map(names)),
    }
    from src import imports as IM

    bg_path = ROOT / "data" / "raw" / "import_background_raw.csv"
    if bg_path.exists():
        bg = pd.read_csv(bg_path)
        im = IM.import_table(ps_all, pg, bg)
        ret = IM.retention(ps_all, im)
        insight.update({
            "imp_players": im[["player_id", "season", "player_name", "team", "position", "GP", "MIN", "PPG", "RPG", "APG",
                               "ts_pct", "usage", "pts36", "reb36", "ast36", "tpa_rate", "height_cm", "age", "level",
                               "nationality", "last_league", "nba_games", "source_url"]],
            "imp_background": bg[["player_id", "mba_name", "status", "nationality", "level", "last_league", "last_year",
                                  "pre_draft", "source_url"]],
            "imp_retention": ret[["player_id", "player_name", "team", "PPG", "MIN", "usage", "ts_pct", "age", "stayed",
                                  "next_team", "same_team"]],
            "imp_ret_cmp": IM.compare_groups(ret, ret.stayed, IM.RET_METRICS),
            "imp_position": IM.position_minutes(ps_all), "imp_conc": IM.position_concentration(ps_all),
            "imp_hypotheses": IM.hypotheses(ps_all, im),
        })
    return {
        **insight,
        "shots": shots, "assists": assists, "game_flow": flow, "game_list": game_list,
        "inplay_minute": pd.read_csv(r / "inplay_minute.csv"),
        "inplay_params": pd.DataFrame([{"intercept": params["intercept"], **params["coef"]}]),
    }


def _team_meta(p: Path) -> pd.DataFrame:
    """Багийн мета + албан ёсны логоны URL (team_logos.csv байхгүй бол логогүй — dashboard үсгэн тэмдэг харуулна)."""
    meta = pd.read_csv(p / "team_meta.csv")
    logos = p / "team_logos.csv"
    if logos.exists():
        meta = meta.merge(pd.read_csv(logos)[["team_key", "logo_url", "team_url"]], on="team_key", how="left")
    else:
        meta = meta.assign(logo_url=None, team_url=None)
    return meta


def _defense_tables(I, pbp, pg, games, names) -> dict:
    """Бөмбөг алдалт/таслалтын эзэмшил, хамгаалалтын самбарын суурь, хамгаалалтын талбай дээр/сэлгээнд, тоглогчийн таслалт ба
    бөмбөг алдалт (36 минутад)."""
    season = games.set_index("game_id").season
    team = pg.drop_duplicates(["game_id", "team_key"]).set_index(["game_id", "team_key"]).team
    tov = I.turnover_table(pbp)
    tov = tov.assign(season=tov.game_id.map(season), team=[team.get((g, k)) for g, k in zip(tov.game_id, tov.team_key)],
                     player_name=tov.player_id.map(names), stealer_name=tov.stealer_id.map(names))
    dreb = I.dreb_possessions(pbp)
    dreb = dreb.assign(season=dreb.game_id.map(season), team=[team.get((g, k)) for g, k in zip(dreb.game_id, dreb.team_key)])
    onoff = I.defense_on_off(pbp, pg).assign(player_name=lambda d: d.player_id.map(names))
    played = pg[~pg.dnp.astype(bool)]
    tot = (played.groupby(["player_id", "season"], as_index=False)
           .agg(minutes=("MIN", "sum"), stl=("STL", "sum"), tov=("TOV", "sum"), team=("team", "last"),
                is_import=("is_import", "max"), games=("game_id", "nunique")))
    tot = tot.assign(stl36=tot.stl / tot.minutes.clip(lower=1) * 36, tov36=tot.tov / tot.minutes.clip(lower=1) * 36,
                     player_name=tot.player_id.map(names))
    return {"ins_tov": tov, "ins_dreb": dreb, "ins_def_onoff": onoff, "ins_stl_tov": tot}


def _comeback_tables(I, pbp, imp, pg, games, names, team_games) -> dict:
    """10–23 оноогоор хоцорч байгаад ялсан тоглолтын эргэлтийн задаргаа (тоглолт, тоглогч, хүчин зүйл)."""
    g, pl = I.comeback_anatomy(pbp, imp, min_deficit=10, max_deficit=23)
    info = games[["game_id", "season", "date", "home_team", "away_team", "home_pts", "away_pts"]]
    g = g.merge(info, on="game_id").assign(
        winner=lambda d: np.where(d.winner_side == "home", d.home_team, d.away_team),
        loser=lambda d: np.where(d.winner_side == "home", d.away_team, d.home_team),
        top_name=lambda d: d.top_pid.map(names))
    team = pg.drop_duplicates(["game_id", "player_id"]).set_index(["game_id", "player_id"]).team
    pl = pl.assign(player_name=pl.player_id.map(names),
                   team=[team.get((gm, p)) for gm, p in zip(pl.game_id, pl.player_id)])
    return {"ins_cb_games": g, "ins_cb_players": pl,
            "ins_cb_factors": I.comeback_factors(g, team_games)}


def build(processed_dir: Path, reports_dir: Path, out_dir: Path, n_boot: int = 2000) -> dict[str, int]:
    from src.charts.comparison import pareto_ci, pareto_table

    p, r, out = Path(processed_dir), Path(reports_dir), Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    ps = pd.read_csv(p / "players_season.csv")
    clusters = pd.read_csv(r / "clusters.csv")
    ps = ps.merge(clusters[["player_id", "season", "team_key", "cluster_name", "coassign", "pc1", "pc2"]],
                  on=["player_id", "season", "team_key"], how="left", validate="one_to_one")
    games = pd.read_csv(p / "games.csv")
    pg = pd.read_csv(p / "player_games.csv")
    pg["is_import"] = pg.is_import.astype(bool)
    pg_reg = pg[pg.phase == "regular"]

    ci_rows = []
    for (pid, season), d in pg_reg.groupby(["player_id", "season"]):
        for metric, ci in player_ci_fast(d.PTS.to_numpy(float), d.FGA.to_numpy(float), d.FTA.to_numpy(float),
                                         n_boot=n_boot).items():
            ci_rows.append({"player_id": pid, "season": season, "metric": metric, "gp": len(d),
                            "est": ci.est, "lo": ci.lo, "hi": ci.hi})

    pareto_rows, team_rows = [], []
    for season, d in pg_reg.groupby("season"):
        t = pareto_table(d.groupby("player_id").PTS.sum())
        lo, hi = pareto_ci(d, n_boot=max(100, n_boot // 4))
        imp = d.drop_duplicates("player_id").set_index("player_id").is_import
        pareto_rows.append(t.assign(season=season, lo=lo, hi=hi, is_import=imp.reindex(t.label).to_numpy(),
                                    rank=np.arange(1, len(t) + 1)))
        for team, dt in d.groupby("team_key"):
            tt = pareto_table(dt.groupby("player_id").PTS.sum())
            team_rows.append(tt.assign(season=season, team_key=team, rank=np.arange(1, len(tt) + 1)))

    names = ps.drop_duplicates("player_id", keep="last").set_index("player_id").player_name
    metrics = json.loads((r / "metrics.json").read_text(encoding="utf-8"))
    gm = pd.read_csv(r / "game_matrix.csv")
    tables = {
        "players": ps,
        "player_ci": pd.DataFrame(ci_rows),
        "player_games": pg.merge(games[["game_id", "home_team", "away_team"]], on="game_id", how="left"),
        "team_games": _team_games(pd.read_csv(p / "team_games.csv")),
        "games": games,
        "standings": pd.read_csv(p / "standings_hist.csv"),
        "pareto_league": pd.concat(pareto_rows, ignore_index=True).assign(player_name=lambda d: d.label.map(names)),
        "pareto_team": pd.concat(team_rows, ignore_index=True).assign(player_name=lambda d: d.label.map(names)),
        "clusters": clusters.assign(player_name=clusters.player_id.map(names)),
        "team_meta": _team_meta(p),
        "elo_coefs": pd.DataFrame({"coef": elo_coefficients(gm, n_boot=max(100, n_boot // 4))}),
        "hypotheses": pd.read_csv(r / "hypotheses.csv"),
        "quality_missing": pd.read_csv(r / "missing.csv"),
        "quality_matches": pd.read_csv(r / "name_matches.csv"),
        "cleaning_log": pd.read_csv(r / "cleaning_log.csv"),
        "model_metrics": pd.DataFrame(metrics["win_cv"]).T.reset_index(names="model"),
    }
    tables.update(_pbp_tables(p, r, games, pg, metrics))
    counts = {}
    for name, df in tables.items():
        df.to_parquet(out / f"{name}.parquet", index=False)
        counts[name] = len(df)
    geo = ROOT / "data" / "raw" / "geo" / "mng_adm1.geojson"
    if geo.exists():
        shutil.copy(geo, out / "mng_adm1.geojson")
    (out / "snapshot.txt").write_text(
        next((l.split(": ", 1)[1] for l in (ROOT / "data" / "raw" / "SNAPSHOT.md").read_text(encoding="utf-8").splitlines()
              if l.startswith("- Татсан огноо")), "2026-11-12")[:10], encoding="utf-8")
    return counts


if __name__ == "__main__":
    c = build(ROOT / "data" / "processed", ROOT / "reports", ROOT / "dashboard" / "data")
    print(c)
