from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src import insights as I

P = Path(__file__).resolve().parents[1] / "data" / "processed"


def _ev(gid, seq, period, elapsed, typ, side=None, pid=None, text="", made=None, points=0, margin=0):
    return {"game_id": gid, "seq": seq, "period": period, "elapsed": elapsed, "type": typ, "side": side,
            "player_id": pid, "text": text, "made": made, "points": points, "margin": margin}


def test_lineup_stints_tracks_substitutions():
    ev = [_ev(1, i, 1, 0, "sub", "home", f"h{i}", "substitution in") for i in range(5)]
    ev += [_ev(1, 10, 1, 100, "2pt", "home", "h0", made=True, points=2),
           _ev(1, 11, 1, 100, "sub", "home", "h0", "substitution out"),
           _ev(1, 12, 1, 100, "sub", "home", "x", "substitution in"),
           _ev(1, 13, 1, 300, "end")]
    st = I.lineup_stints(pd.DataFrame(ev))
    home = st[st.side == "home"]
    assert list(home.seconds) == [100, 200]
    assert home.players.iloc[0] == ("h0", "h1", "h2", "h3", "h4") and "x" in home.players.iloc[1]
    assert I.lineup_coverage(home) == 1.0


def test_imports_on_court_counts_time_shares():
    st = pd.DataFrame({"game_id": [1, 1, 1], "period": [1, 1, 1], "side": ["home"] * 3,
                       "players": [("a", "b", "c", "d", "e"), ("a", "b", "c", "d", "f"), ("a", "b")],
                       "seconds": [300, 100, 999]})
    out = I.imports_on_court(st, {"a": True, "f": True}, pd.DataFrame({"game_id": [1], "season": ["s"]}))
    assert dict(zip(out.k, out.share)) == {1: 0.75, 2: 0.25}  # 5-аас өөр тоглогчтой хэсэг тооцогдохгүй
    assert out.mean_k.iloc[0] == pytest.approx(1.25)


def test_lead_safety_and_comebacks():
    ev = []
    for gid, half, final in ((1, 8, 5), (2, 8, -2), (3, -12, -20)):
        ev += [_ev(gid, 1, 1, 0, "start"), _ev(gid, 2, 2, 1190, "2pt", margin=half),
               _ev(gid, 3, 4, 2400, "end", margin=final)]
    pbp = pd.DataFrame(ev)
    games = pd.DataFrame({"game_id": [1, 2, 3], "home_pts": [85, 78, 60], "away_pts": [80, 80, 80]})
    ls = I.lead_safety(pbp, games)
    half = ls[ls.checkpoint == "Хагас"].set_index("bin")
    assert half.loc["7–10", "n"] == 2 and half.loc["7–10", "est"] == 0.5
    assert half.loc["11–15", "est"] == 1.0
    cb = I.comebacks(pbp).set_index("game_id")
    assert cb.loc[2, "deficit"] == 8 and cb.loc[2, "trailed_at_half"] and cb.loc[1, "deficit"] == 0


def test_usage_sums_to_one_per_team():
    pg = pd.DataFrame({"game_id": [1] * 5, "team_key": ["t"] * 5, "team": ["T"] * 5, "phase": ["regular"] * 5,
                       "season": ["s"] * 5, "player_id": list("abcde"), "name": list("ABCDE"),
                       "is_import": [True, False, False, False, False], "MIN": [40] * 5, "PTS": [30, 10, 10, 10, 10],
                       "FGA": [20, 5, 5, 5, 5], "FTA": [0] * 5, "TOV": [0] * 5})
    u = I.usage_table(pg, min_minutes=0)
    assert u.usage.sum() == pytest.approx(1.0)  # 5 тоглогч бүтэн тоглосон бол ачааллын нийлбэр 100%
    assert u.set_index("player_id").loc["a", "usage"] == pytest.approx(0.5)
    assert u.set_index("player_id").loc["a", "ts"] == pytest.approx(0.75)


def test_real_data_findings_hold():
    games = pd.read_csv(P / "games.csv")
    pbp = pd.read_csv(P / "pbp.csv.gz")
    pg = pd.read_csv(P / "player_games.csv")
    stints = I.lineup_stints(pbp)
    assert I.lineup_coverage(stints) > 0.97
    ioc = I.imports_on_court(stints, pg.groupby("player_id").is_import.max().to_dict(), games)
    m = ioc.drop_duplicates(["season", "period"]).set_index(["season", "period"]).mean_k
    # 2025–26: 2, 3-р үед 1, 4-р үеэс илүү гадаад тоглогч талбай дээр байсан
    assert m["2025-2026", 2] > m["2025-2026", 1] + 0.3 and m["2025-2026", 3] > m["2025-2026", 4] + 0.3
    ls = I.lead_safety(pbp, games)
    half = ls[ls.checkpoint == "Хагас"].set_index("bin").est
    assert half["16+"] > half["1–3"]
    cb = I.comebacks(pbp)
    assert 0.1 < (cb.deficit >= 10).mean() < 0.35


def test_distance_curve_and_assisted_share_real():
    shots = pd.read_csv(P / "shots.csv")
    assists = pd.read_csv(P / "assists.csv")
    d = I.distance_curve(shots, n_boot=100)
    assert d.n.sum() == int(shots.location_ok.sum()) and (d.lo <= d.pps).all() and (d.pps <= d.hi).all()
    assert d.iloc[0].pps == d.pps.max()  # сагсны доор хамгийн үр ашигтай
    a = I.assisted_share(shots, assists)
    by_zone = a.groupby("zone", observed=True).apply(lambda g: (g.est * g.n).sum() / g.n.sum(), include_groups=False)
    assert by_zone["Булангийн 3"] > by_zone["Дунд зай"]


def test_season_stability_style_beats_efficiency():
    st = I.season_stability(pd.read_csv(P / "players_season.csv")).set_index("stat")
    assert st.loc["reb36", "r"] > 0.6 and st.loc["tpa_rate", "r"] > 0.6
    assert st.loc["ts_pct", "hi"] < st.loc["reb36", "lo"]  # оновчийн хүрээ хэв маягийнхаас бүхэлдээ доогуур
    assert (st.n >= 5).all() and np.isfinite(st.r).all()


def test_stability_pairs_reproduce_season_correlation():
    ps = pd.read_csv(P / "players_season.csv")
    st = I.season_stability(ps).set_index("stat")
    for stat in ["PPG", "ts_pct", "tp_pct"]:
        w = I.stability_pairs(ps, stat)
        assert len(w) == st.loc[stat, "n"] and w.player_id.is_unique
        assert abs(w.prev.corr(w.now) - st.loc[stat, "r"]) < 1e-12


def _toy_game():
    """Гэр: A–E эхэлнэ, 60 с-д 2 оноо, 100 с-д A гарч F орно, 200 с-д зочин 3 оноо; зочин V–Z бүтэн тоглолт."""
    ev = [("sub", "substitution in", "home", p, 0, 0, 0) for p in "ABCDE"]
    ev += [("sub", "substitution in", "away", p, 0, 0, 0) for p in "VWXYZ"]
    ev += [("2pt", "", "home", "A", 60, 2, 0), ("sub", "substitution out", "home", "A", 100, 2, 0),
           ("sub", "substitution in", "home", "F", 100, 2, 0), ("3pt", "", "away", "V", 200, 2, 3),
           ("end", "", None, None, 2400, 2, 3)]
    return pd.DataFrame([{"game_id": 1, "seq": i, "type": t, "text": x, "side": s, "player_id": p, "period": 1,
                          "elapsed": e, "home": h, "away": a} for i, (t, x, s, p, e, h, a) in enumerate(ev)])


def test_plus_minus_toy_game_exact():
    pm = I.plus_minus_games(_toy_game()).set_index("player_id")
    assert pm.loc["A", "pm"] == 2 and pm.loc["F", "pm"] == -3 and pm.loc["B", "pm"] == -1 and pm.loc["V", "pm"] == 1
    assert pm.loc["A", "sec"] == 100 and pm.loc["F", "sec"] == 2300 and pm.loc["B", "sec"] == 2400
    assert pm.valid.all()  # тал бүрт нийлбэр = 5 × эцсийн зөрүү (гэр −5, зочин +5)


def test_plus_minus_matches_box_score_minutes_and_team_margin():
    """MBA-д +/- байхгүй: явцын бичлэгээс тооцсон талбайн минут хайрцаг онооны минуттай, нийлбэр нь онооны зөрүүтэй таарах ёстой."""
    pbp = pd.read_csv(P / "pbp.csv.gz")
    pg = pd.read_csv(P / "player_games.csv")
    pmg = I.plus_minus_games(pbp)
    m = pmg.merge(pg[["game_id", "player_id", "MIN"]], on=["game_id", "player_id"])
    err = (m.sec / 60 - m.MIN).abs()
    assert err.median() < 0.5 and (err <= 1).mean() > 0.95
    assert pmg.groupby(["game_id", "side"]).valid.first().mean() > 0.85
    s = I.plus_minus_season(pmg, pg, n_boot=200)
    assert not s[["player_id", "season"]].duplicated().any()
    assert ((s.pm40_lo <= s.pm40) & (s.pm40 <= s.pm40_hi)).all()
    assert s.games.min() >= 1 and (s.minutes > 0).all()


def _comeback_toy():
    """Гэрийн баг 12 оноогоор хоцорсны дараа 17–2 гүйлтээр ялна (бүх тоо гараар тооцоологдсон)."""
    ev = [_ev(7, 0, 1, 0, "start")]
    ev += [_ev(7, 1 + i, 1, 0, "sub", "home", f"h{i}", "substitution in") for i in range(1, 6)]
    ev += [_ev(7, 6 + i, 1, 0, "sub", "away", f"a{i}", "substitution in") for i in range(1, 6)]
    seq = iter(range(20, 100))
    add = lambda *a, **k: ev.append(_ev(7, next(seq), *a, **k))
    add(1, 100, "3pt", "away", "a1", made=True, points=3, margin=-3)
    add(1, 300, "3pt", "away", "a1", made=True, points=3, margin=-6)
    add(1, 500, "3pt", "away", "a2", made=True, points=3, margin=-9)
    add(1, 600, "3pt", "away", "a2", made=True, points=3, margin=-12)   # хамгийн их хоцрогдол → эргэлт эндээс
    add(1, 650, "sub", "home", "h6", "substitution in", margin=-12)
    add(1, 650, "sub", "home", "h5", "substitution out", margin=-12)
    add(1, 700, "tov", "away", "a3", "turnover — bad pass", margin=-12)
    add(1, 700, "stl", "home", "h1", "steal", margin=-12)
    add(1, 760, "3pt", "home", "h6", made=True, points=3, margin=-9)
    add(1, 800, "2pt", "away", "a1", made=False, margin=-9)
    add(1, 805, "reb", "home", "h2", "offensive rebound", margin=-9)
    add(1, 810, "2pt", "home", "h2", made=True, points=2, margin=-7)
    add(2, 900, "2pt", "away", "a1", made=True, points=2, margin=-9)
    add(2, 1000, "ft", "home", "h1", made=True, points=1, margin=-8)
    add(2, 1000, "ft", "home", "h1", made=True, points=1, margin=-7)
    add(2, 1100, "3pt", "home", "h6", made=True, points=3, margin=-4)
    add(2, 1200, "3pt", "home", "h6", made=True, points=3, margin=-1)
    add(3, 1300, "2pt", "home", "h3", made=True, points=2, margin=1)
    add(3, 1400, "2pt", "home", "h3", made=True, points=2, margin=3)
    add(4, 2400, "end", margin=3)
    return pd.DataFrame(ev)


def test_comeback_anatomy_toy_game_exact():
    g, pl = I.comeback_anatomy(_comeback_toy(), {"h6": True}, min_deficit=10)
    r = g.iloc[0]
    assert (r.winner_side, r.deficit, r.t0_elapsed, r.t0_period, r.lead_elapsed) == ("home", 12, 600, 1, 1300)
    assert (r.w_pts, r.l_pts) == (17, 2) and r.w_pts - r.l_pts == 12 + 3  # хоцрогдол + эцсийн зөрүү
    assert (r.w_3pm, r.w_3pa, r.w_2pm, r.w_2pa, r.w_ftm, r.w_fta) == (3, 3, 3, 3, 2, 2)
    assert (r.l_tov, r.w_stl, r.w_oreb, r.l_2pa) == (1, 1, 1, 2)
    assert r.run_max == 12  # чөлөөт шидэлтээс эхлэн 2+3+3+2+2 = 12 хариугүй оноо
    assert r.top_pid == "h6" and r.top_pts == 9
    assert r.bench_share == pytest.approx(9 / 17) and r.import_share == pytest.approx(9 / 17)
    assert dict(zip(pl.player_id, pl.pts)) == {"h6": 9, "h3": 4, "h1": 2, "h2": 2}
    assert I.comeback_anatomy(_comeback_toy(), {}, min_deficit=13)[0].empty  # 12 < 13 → оруулахгүй


def test_comeback_anatomy_real_data_consistent():
    """Бодит дата: эргэлтийн цонхны онооны зөрүү = хоцрогдол + эцсийн зөрүү; тоглогчдын оноо = ялагчийн цонхны оноо."""
    pbp = pd.read_csv(P / "pbp.csv.gz")
    g, pl = I.comeback_anatomy(pbp, {}, min_deficit=10, max_deficit=23)
    assert len(g) >= 30 and g.deficit.between(10, 23).all()
    assert ((g.w_pts - g.l_pts) == g.deficit + g.final_margin).all()
    assert (pl.groupby("game_id").pts.sum().reindex(g.game_id).to_numpy() == g.w_pts.to_numpy()).all()
    assert (g.t0_elapsed < g.lead_elapsed).all()


def test_turnover_and_steal_possessions_toy():
    ev = [_ev(9, 0, 1, 0, "start"),
          _ev(9, 1, 1, 10, "tov", "home", "h1", "turnover — bad pass"),
          _ev(9, 2, 1, 10, "stl", "away", "a1", "steal"),
          _ev(9, 3, 1, 14, "2pt", "away", "a1", made=True, points=2),      # таслалтаас 2 оноо
          _ev(9, 4, 1, 14, "ft", "away", "a1", made=True, points=1),       # нэмэлт торгууль (ижил секунд)
          _ev(9, 5, 1, 30, "2pt", "home", "h2", made=False),
          _ev(9, 6, 1, 31, "reb", "away", "a2", "defensive rebound"),
          _ev(9, 7, 1, 40, "3pt", "away", "a2", made=False),
          _ev(9, 8, 1, 41, "reb", "home", "h3", "defensive rebound"),     # самбарын эзэмшил 0 оноо
          _ev(9, 9, 1, 50, "tov", "home", "h3", "travelling"),
          _ev(9, 10, 1, 60, "3pt", "away", "a3", made=True, points=3),
          _ev(9, 11, 1, 70, "end")]
    pbp = pd.DataFrame(ev).assign(team_key=lambda d: d.side)
    t = I.turnover_table(pbp)
    assert list(t.kind) == ["Буруу дамжуулалт", "Алхалт"] and list(t.live) == [True, False]
    assert list(t.opp_pts) == [3, 3] and t.stealer_id.iloc[0] == "a1"
    d = I.dreb_possessions(pbp).set_index("team_key").pts
    assert d["away"] == 0 and d["home"] == 0


def test_turnovers_and_steals_match_box_score():
    """Бичлэгийн бөмбөг алдалт/таслалт хайрцаг оноотой ойролцоо таарна; таслалтын эзэмшил самбарынхаас үр ашигтай."""
    pbp = pd.read_csv(P / "pbp.csv.gz")
    tg = pd.read_csv(P / "team_games.csv")
    t = I.turnover_table(pbp)
    d = I.dreb_possessions(pbp)
    assert abs(t.live.sum() / tg.STL.sum() - 1) < 0.03
    assert abs(len(t) / tg.TOV.sum() - 1) < 0.05
    assert t[t.live].opp_pts.mean() > d.pts.mean() + 0.15
    oo = I.defense_on_off(pbp, pd.read_csv(P / "player_games.csv"))
    ok = oo.dropna(subset=["diff_lo"])
    assert (ok.diff_lo <= ok["diff"]).all() and (ok["diff"] <= ok.diff_hi).all()
