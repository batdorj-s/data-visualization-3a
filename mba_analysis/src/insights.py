"""Сагсан бөмбөгийн нэмэлт олдворуудын тооцоо (график, dashboard хоёулаа эндээс авна).

Функц бүр цэвэр хүснэгт буцаана; тодорхой бус байдлыг Wilson (хувь), Fisher (хамаарал) эсвэл тоглолтоор
дахин түүвэрлэх аргаар тооцно. Дата хангалтгүй бүлгийг хасахын оронд n-ийг нь хамт буцаана.
"""
import numpy as np
import pandas as pd

from src.pbp import ZONES
from src.uncertainty import fisher_ci, wilson_ci

SEED = 42
LEAD_BINS = [0, 3, 6, 10, 15, 100]
LEAD_LABELS = ["1–3", "4–6", "7–10", "11–15", "16+"]
CHECKPOINTS = {"1-р үеийн төгсгөл": 600, "Хагас": 1200, "3-р үеийн төгсгөл": 1800}
DIST_EDGES = [0, 1, 2, 3, 4, 5, 6, 6.75, 7.5, 8.5, 30]  # сүүлийн интервал: 8.5 м-ээс цааш бүгд


# ---------- Талбай дээрх тоглогчид (солилтоос сэргээнэ) ----------
def lineup_stints(pbp: pd.DataFrame) -> pd.DataFrame:
    """Солилтын бичлэгээс тал бүрийн талбай дээрх тоглогчдыг сэргээж, өөрчлөгдөөгүй хугацааны хэсэг (stint) болгоно.

    Мөр: game_id, period, side, players (эрэмбэлсэн tuple), seconds. Зөвхөн үндсэн 4 үе.
    """
    rows = []
    for gid, d in pbp.sort_values(["game_id", "seq"]).groupby("game_id", sort=False):
        on = {"home": set(), "away": set()}
        prev_t, prev_p = None, None
        for typ, text, side, pid, period, t in zip(d.type, d.text, d.side, d.player_id, d.period, d.elapsed):
            if prev_t is not None and period == prev_p and period <= 4 and t > prev_t:
                for s in ("home", "away"):
                    rows.append((gid, period, s, tuple(sorted(on[s])), t - prev_t))
            if typ == "sub" and isinstance(pid, str) and side in on:
                (on[side].add if "in" in str(text) else on[side].discard)(pid)
            prev_t, prev_p = t, period
    return pd.DataFrame(rows, columns=["game_id", "period", "side", "players", "seconds"])


def imports_on_court(stints: pd.DataFrame, is_import: dict, games: pd.DataFrame) -> pd.DataFrame:
    """Улирал × үе бүрт талбай дээр хэдэн гадаад тоглогч байсан хугацааны хуваарь (зөвхөн яг 5 тоглогчтой хэсэг)."""
    s = stints[stints.players.map(len) == 5].copy()
    s["k"] = s.players.map(lambda ps: sum(bool(is_import.get(p, False)) for p in ps))
    s = s.merge(games[["game_id", "season"]], on="game_id")
    sec = s.groupby(["season", "period", "k"]).seconds.sum().rename("seconds").reset_index()
    tot = sec.groupby(["season", "period"]).seconds.transform("sum")
    sec["share"] = sec.seconds / tot
    mean = (sec.k * sec.seconds).groupby([sec.season, sec.period]).sum() / sec.groupby(["season", "period"]).seconds.sum()
    return sec.merge(mean.rename("mean_k").reset_index(), on=["season", "period"])


def lineup_coverage(stints: pd.DataFrame) -> float:
    """Нийт хугацааны хэдэн хувьд талбай дээр яг 5 тоглогч сэргээгдсэн бэ (сэргээлтийн чанар)."""
    return float(stints.loc[stints.players.map(len) == 5, "seconds"].sum() / stints.seconds.sum())


def import_points_by_period(pbp: pd.DataFrame, is_import: dict, games: pd.DataFrame) -> pd.DataFrame:
    e = pbp[pbp.type.isin(["2pt", "3pt", "ft"]) & (pbp.made == True) & (pbp.period <= 4)]  # noqa: E712
    e = e.assign(imp=e.player_id.map(is_import).fillna(False).astype(bool)).merge(games[["game_id", "season"]], on="game_id")
    g = e.groupby(["season", "period"]).apply(lambda d: d.loc[d.imp, "points"].sum() / d.points.sum(), include_groups=False)
    return g.rename("import_pts_share").reset_index()


# ---------- Тэргүүлэл ба эргэлт ----------
def _margin_at(pbp: pd.DataFrame, t: int) -> pd.Series:
    return pbp[pbp.elapsed <= t].sort_values(["game_id", "seq"]).groupby("game_id").margin.last()


def lead_safety(pbp: pd.DataFrame, games: pd.DataFrame) -> pd.DataFrame:
    """Үеийн төгсгөлд N оноогоор тэргүүлсэн баг хэдэн хувьд нь ялсан бэ (Wilson 95%)."""
    g = games.set_index("game_id")
    home_won = g.home_pts > g.away_pts
    rows = []
    for name, t in CHECKPOINTS.items():
        m = _margin_at(pbp, t)
        m = m[m != 0]
        won = np.where(m > 0, home_won.reindex(m.index), ~home_won.reindex(m.index))
        df = pd.DataFrame({"lead": m.abs().to_numpy(), "won": won})
        df["bin"] = pd.cut(df.lead, LEAD_BINS, labels=LEAD_LABELS)
        for b, part in df.groupby("bin", observed=True):
            ci = wilson_ci(int(part.won.sum()), len(part))
            rows.append({"checkpoint": name, "bin": str(b), "n": len(part), "est": ci.est, "lo": ci.lo, "hi": ci.hi})
    return pd.DataFrame(rows)


def comebacks(pbp: pd.DataFrame) -> pd.DataFrame:
    """Тоглолт бүрт ялсан баг хамгийн ихдээ хэдэн оноогоор хоцорч байсан бэ."""
    rows = []
    for gid, d in pbp.sort_values(["game_id", "seq"]).groupby("game_id", sort=False):
        final = d.margin.iloc[-1]
        if final == 0:
            continue
        m = d.margin.to_numpy() * (1 if final > 0 else -1)
        half = m[np.searchsorted(d.elapsed.to_numpy(), 1200, side="right") - 1]
        rows.append({"game_id": gid, "deficit": int(max(0, -m.min())), "final_margin": int(abs(final)),
                     "trailed_at_half": bool(half < 0)})
    return pd.DataFrame(rows)


# ---------- Шидэлт ----------
def _pts(shots: pd.DataFrame) -> pd.Series:
    return shots.made.astype(int) * (2 + shots.three.astype(int))


def distance_curve(shots: pd.DataFrame, n_boot: int = 1000, seed: int = SEED) -> pd.DataFrame:
    """Сагснаас зайн интервал бүрт шидэлт бүрт ногдох оноо; хүрээг тоглолтоор дахин түүвэрлэнэ."""
    s = shots[shots.location_ok].assign(pts=_pts)
    s["bin"] = pd.cut(s.dist, DIST_EDGES, include_lowest=True)
    games = s.game_id.unique()
    idx = np.random.default_rng(seed).integers(0, len(games), (n_boot, len(games)))
    per = s.groupby(["game_id", "bin"], observed=False).pts.agg(["sum", "size"])
    rows = []
    for b in s.bin.cat.categories:
        tot = per["sum"].xs(b, level="bin").reindex(games, fill_value=0).to_numpy()
        n = per["size"].xs(b, level="bin").reindex(games, fill_value=0).to_numpy()
        boots = tot[idx].sum(1) / np.maximum(n[idx].sum(1), 1)
        part = s[s.bin == b]
        rows.append({"lo_m": b.left if b.left > 0 else 0.0, "hi_m": b.right, "mid": (max(b.left, 0) + min(b.right, 10.0)) / 2,
                     "n": int(n.sum()), "fg": float(part.made.mean()), "three_share": float(part.three.mean()),
                     "pps": float(tot.sum() / max(n.sum(), 1)), "lo": float(np.percentile(boots, 2.5)),
                     "hi": float(np.percentile(boots, 97.5))})
    return pd.DataFrame(rows)


def assisted_share(shots: pd.DataFrame, assists: pd.DataFrame) -> pd.DataFrame:
    """Оносон шидэлтийн хэд нь дамжуулалтаас гарсан бэ: бүс × тоглогчийн төрөл (Wilson 95%).

    Дамжуулалтын зөвхөн шидэлттэй холбогдсон хэсэг тоологдох тул хувь нь доод тооцоо.
    """
    made = shots[shots.location_ok & shots.made & shots.is_import.notna()].merge(
        assists[["game_id", "seq"]].assign(assisted=True), on=["game_id", "seq"], how="left")
    made["assisted"] = made.assisted.fillna(False).astype(bool)
    rows = []
    for (zone, imp), part in made.groupby(["zone", made.is_import.astype(bool)]):
        ci = wilson_ci(int(part.assisted.sum()), len(part))
        rows.append({"zone": zone, "is_import": bool(imp), "n": len(part), "est": ci.est, "lo": ci.lo, "hi": ci.hi})
    out = pd.DataFrame(rows)
    out["zone"] = pd.Categorical(out.zone, ZONES)
    return out.sort_values(["zone", "is_import"]).reset_index(drop=True)


# ---------- Баг ----------
def team_ratings(team_games: pd.DataFrame) -> pd.DataFrame:
    """Баг-улирал бүрийн 100 довтолгоонд авсан/алдсан оноо, хурд (довтолгоо/тоглолт), ялалтын хувь (үндсэн шат)."""
    reg = team_games[team_games.phase == "regular"]
    return reg.groupby(["season", "team_key", "team"]).agg(
        ortg=("ortg", "mean"), drtg=("drtg", "mean"), pace=("poss", "mean"), win=("win", "mean"),
        games=("win", "size")).reset_index()


# ---------- Тоглогч ----------
def usage_table(player_games: pd.DataFrame, min_minutes: float = 200) -> pd.DataFrame:
    """Довтолгооны ачаалал (талбай дээр байх үедээ багийн довтолгооны хэдийг дуусгадаг) ба шидэлтийн оновч.

    Ачаалал = (шидэлт + 0.44·торгууль + бөмбөг алдалт) × (багийн минут / 5) / (тоглогчийн минут × багийн нийлбэр).
    """
    p = player_games[player_games.phase == "regular"].copy()
    p["use"] = p.FGA + 0.44 * p.FTA + p.TOV
    team = p.groupby(["game_id", "team_key"]).agg(t_use=("use", "sum"), t_min=("MIN", "sum")).reset_index()
    p = p.merge(team, on=["game_id", "team_key"])
    a = p.groupby(["player_id", "season"]).agg(
        name=("name", "first"), team=("team", "last"), is_import=("is_import", "max"), gp=("MIN", "size"),
        minutes=("MIN", "sum"), use=("use", "sum"), t_use=("t_use", "sum"), t_min=("t_min", "sum"), pts=("PTS", "sum"),
        fga=("FGA", "sum"), fta=("FTA", "sum")).reset_index()
    a = a[a.minutes >= min_minutes].copy()
    a["usage"] = a.use * (a.t_min / 5) / (a.minutes * a.t_use)
    a["ts"] = a.pts / (2 * (a.fga + 0.44 * a.fta))
    a["ppg"] = a.pts / a.gp
    a["name"] = a.name.str.title()
    return a[["player_id", "season", "name", "team", "is_import", "gp", "minutes", "usage", "ts", "ppg"]]


STABILITY_STATS = {"reb36": "Самбар (36 минутад)", "ast36": "Дамжуулалт (36 минутад)", "tpa_rate": "3 оноогоор шидсэн хувь",
                   "PPG": "Оноо / тоглолт", "MIN": "Минут / тоглолт", "pts36": "Оноо (36 минутад)",
                   "ts_pct": "Шидэлтийн оновч", "tp_pct": "3 онооны оновч"}


def stability_pairs(players_season: pd.DataFrame, col: str, min_tsa: float = 50, min_tpa: float = 30) -> pd.DataFrame:
    """Хоёр улиралд хоёуланд нь тоглосон тоглогч бүрийн тухайн үзүүлэлтийн өмнөх (prev) ба сүүлийн (now) улирлын утга.
    Цөөн шидэлттэй тоглогчийг хасна (3 онооны оновчид 30+ гурвын шидэлт, бусдад 50+ шидэлтийн оролдлого)."""
    ps = players_season[players_season.eligible.astype(bool)].copy()
    ps["tsa"] = ps.FGA + 0.44 * ps.FTA
    ps["tp_pct"] = ps.TPM / ps.TPA.where(ps.TPA > 0)
    seasons = sorted(ps.season.unique())[-2:]
    d = ps[(ps.TPA >= min_tpa) if col == "tp_pct" else (ps.tsa >= min_tsa)]
    w = d.pivot_table(index="player_id", columns="season", values=col, aggfunc="first").reindex(columns=seasons).dropna()
    info = ps.sort_values("season").drop_duplicates("player_id", keep="last").set_index("player_id")
    return pd.DataFrame({"player_id": w.index, "player_name": info.player_name.reindex(w.index).to_numpy(),
                         "team": info.team.reindex(w.index).to_numpy(), "prev": w[seasons[0]].to_numpy(),
                         "now": w[seasons[1]].to_numpy(), "prev_season": seasons[0], "season": seasons[1]})


def season_stability(players_season: pd.DataFrame, min_tsa: float = 50, min_tpa: float = 30) -> pd.DataFrame:
    """Хоёр улиралд хоёуланд нь тоглосон тоглогчийн үзүүлэлт улирал хооронд хэр хадгалагддаг вэ (хамаарал, Fisher 95%)."""
    rows = []
    for col, label in STABILITY_STATS.items():
        w = stability_pairs(players_season, col, min_tsa, min_tpa)
        if len(w) < 5:
            continue
        r = float(w.prev.corr(w.now))
        ci = fisher_ci(r, len(w))
        rows.append({"stat": col, "label": label, "n": len(w), "r": r, "lo": ci.lo, "hi": ci.hi})
    return pd.DataFrame(rows).sort_values("r", ascending=False).reset_index(drop=True)


# ---------------------------------------------------------------- +/- (Plus/Minus) ба on/off
GAME_SEC = 2400  # FIBA: 4 × 10 минут


def plus_minus_games(pbp: pd.DataFrame) -> pd.DataFrame:
    """Тоглогч-тоглолт бүрийн талбай дээр байсан хугацаа (sec) ба тэр хугацаанд багийн онооны зөрүү (pm, +/-).

    MBA-ийн хайрцаг оноонд +/- байхгүй тул тоглолтын явцын бичлэгээс тооцно: солилтын бичлэгээр талбай дээрх тоглогчдыг
    сэргээж, хоёр бичлэгийн хоорондох онооны өөрчлөлтийг тэр үед талбай дээр байсан тоглогч бүрт өгнө (нэмэлт цаг орно).
    valid = тухайн тал дээр 5 тоглогчийн +/--ийн нийлбэр 5 × эцсийн онооны зөрүүтэй яг тэнцүү (солилтын бичлэг бүрэн).
    """
    rows = []
    for gid, d in pbp.sort_values(["game_id", "seq"]).groupby("game_id", sort=False):
        on = {"home": set(), "away": set()}
        pt = pp = ph = pa = None
        for typ, text, side, pid, per, t, h, a in zip(d.type, d.text, d.side, d.player_id, d.period, d.elapsed, d.home, d.away):
            if pt is not None and per == pp and t >= pt:
                diff = (h - ph) - (a - pa)
                for s, sign in (("home", 1), ("away", -1)):
                    for p in on[s]:
                        rows.append((gid, s, p, t - pt, sign * diff))
            if typ == "sub" and isinstance(pid, str) and side in on:
                (on[side].add if "in" in str(text) else on[side].discard)(pid)
            pt, pp, ph, pa = t, per, h, a
    out = (pd.DataFrame(rows, columns=["game_id", "side", "player_id", "sec", "pm"])
           .groupby(["game_id", "side", "player_id"], as_index=False).sum())
    final = pbp.groupby("game_id").agg(h=("home", "last"), a=("away", "last"), game_sec=("elapsed", "max"))
    out = out.merge(final, left_on="game_id", right_index=True)
    out["team_margin"] = np.where(out.side == "home", out.h - out.a, out.a - out.h)
    team_sum = out.groupby(["game_id", "side"]).pm.transform("sum")
    out["valid"] = team_sum == 5 * out.team_margin
    return out.drop(columns=["h", "a"])


def plus_minus_season(pmg: pd.DataFrame, player_games: pd.DataFrame, n_boot: int = 1000, seed: int = SEED) -> pd.DataFrame:
    """Тоглогч-улирал бүрийн +/- (зөвхөн солилтын бичлэг бүрэн тоглолтоор).

    pm40     = талбай дээр байхад 40 минутад ногдох багийн онооны зөрүү (95% хүрээ: тоглолтоор дахин түүвэрлэж)
    on_off40 = тоглогч талбай дээр байх үеийн pm40 − сэлгээнд байх үеийн багийн онооны зөрүү (40 минутад)
    """
    info = player_games[["game_id", "player_id", "season", "team", "is_import"]].drop_duplicates(["game_id", "player_id"])
    d = pmg[pmg.valid & (pmg.sec > 0)].merge(info, on=["game_id", "player_id"], how="inner")
    d = d.assign(off_sec=(d.game_sec - d.sec).clip(lower=0), off_pm=d.team_margin - d.pm)
    rng = np.random.default_rng(seed)
    rows = []
    for (pid, season), g in d.groupby(["player_id", "season"]):
        pm, sec = g.pm.to_numpy(float), g.sec.to_numpy(float)
        idx = rng.integers(0, len(g), (n_boot, len(g)))
        boot = pm[idx].sum(1) / np.maximum(sec[idx].sum(1), 1) * GAME_SEC
        pm40 = pm.sum() / sec.sum() * GAME_SEC
        off_sec = g.off_sec.sum()
        off40 = g.off_pm.sum() / off_sec * GAME_SEC if off_sec >= 600 else np.nan  # 10-аас цөөн минут сэлгээнд бол тооцохгүй
        rows.append({"player_id": pid, "season": season, "team": g.team.iloc[-1], "is_import": bool(g.is_import.iloc[0]),
                     "games": len(g), "minutes": sec.sum() / 60, "pm": int(pm.sum()), "pm_per_game": pm.sum() / len(g),
                     "pm40": pm40, "pm40_lo": float(np.percentile(boot, 2.5)), "pm40_hi": float(np.percentile(boot, 97.5)),
                     "off40": off40, "on_off40": pm40 - off40})
    return pd.DataFrame(rows)


# ---------- Эргэлтийн задаргаа ----------
def _side_stats(e: pd.DataFrame, side: str) -> dict:
    """Нэг талын үзүүлэлт: оноо, 2/3 оноо ба торгуулийн оносон/шидсэн, бөмбөг алдалт, таслалт, самбар, алдаа, эзэмшил."""
    s = e[e.side == side]
    made = s.made.astype(str).str.lower() == "true"
    out = {"pts": int(s.points.sum())}
    for typ, key in (("2pt", "2p"), ("3pt", "3p"), ("ft", "ft")):
        t = s.type == typ
        out[f"{key}m"], out[f"{key}a"] = int((t & made).sum()), int(t.sum())
    reb = s[s.type == "reb"].text.astype(str)
    out.update(tov=int((s.type == "tov").sum()), stl=int((s.type == "stl").sum()), blk=int((s.type == "blk").sum()),
               oreb=int(reb.str.contains("offensive").sum()), dreb=int(reb.str.contains("defensive").sum()),
               fouls=int((s.type == "foul").sum()))
    out["poss"] = out["2pa"] + out["3pa"] + 0.44 * out["fta"] - out["oreb"] + out["tov"]
    return out


def comeback_anatomy(pbp: pd.DataFrame, imp: dict, min_deficit: int = 10, max_deficit: int = 99
                     ) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Ялагч баг min_deficit–max_deficit оноогоор хоцорч байгаад ялсан тоглолт бүрийн эргэлтийг задлана.

    Эргэлтийн цонх = ялагч хамгийн их хоцрогдолдоо СҮҮЛД хүрсэн мөчөөс тоглолтын төгсгөл хүртэл. Цонхонд хоёр
    талын шидэлт, бөмбөг алдалт, самбар, хамгийн урт хариугүй гүйлт (run), хэн оноо авсан (сэлгээ / гадаад тоглогчийн
    хувь) зэргийг тоолно. Цонхны өмнөх хэсгийг (pre_*) харьцуулахад ашиглана. Буцаана: (тоглолтын хүснэгт,
    тоглогч бүрийн цонхны оноо).
    """
    games, players = [], []
    for gid, d in pbp.sort_values(["game_id", "seq"]).groupby("game_id", sort=False):
        final = int(d.margin.iloc[-1])
        if final == 0:
            continue
        sign = 1 if final > 0 else -1
        w, l = ("home", "away") if sign > 0 else ("away", "home")
        wm = d.margin.to_numpy() * sign
        deficit = int(max(0, -wm.min()))
        if not (min_deficit <= deficit <= max_deficit):
            continue
        # Онооны багана нэг секундэд болсон үйл явдлуудын (алдаа → торгууль) эхнийх дээр шинэчлэгддэг тул дарааллыг
        # секундээр нь нэгтгэнэ: секунд бүрийн эцсийн оноогоор хоцрогдлыг тодорхойлно.
        tm = d.groupby("elapsed", sort=True).margin.last() * sign
        at_min = (tm == tm.min()).to_numpy()
        arrive = at_min & ~np.r_[False, at_min[:-1]]  # хамгийн их хоцрогдолд ХҮРСЭН секундүүд
        t0_sec = int(tm.index[np.flatnonzero(arrive)[-1]])  # сүүлд хүрсэн секунд = эргэлтийн эхлэл
        t0 = d[d.elapsed == t0_sec].iloc[-1]
        win, pre = d[d.elapsed > t0_sec], d[d.elapsed <= t0_sec]
        lead_t = tm[(tm.index > t0_sec) & (tm > 0)]
        # гарааны тоглогчид: 1-р үеийн 0 секундын солилтоос
        start = d[(d.period == d.period.min()) & (d.elapsed == 0) & (d.type == "sub") & (d.side == w)]
        starters: set = set()
        for pid, text in zip(start.player_id, start.text.astype(str)):
            (starters.add if "in" in text else starters.discard)(pid)
        ws, ls = _side_stats(win, w), _side_stats(win, l)
        pts_by = win[(win.side == w) & (win.points > 0)].groupby("player_id").points.sum().sort_values(ascending=False)
        run = best = 0
        for side, pts in zip(win.side, win.points):
            if pts > 0:
                run = run + pts if side == w else 0
                best = max(best, run)
        end = int(d.elapsed.max())
        row = {"game_id": gid, "winner_side": w, "deficit": deficit, "final_margin": abs(final),
               "t0_elapsed": int(t0.elapsed), "t0_period": int(t0.period),
               "lead_elapsed": int(lead_t.index[0]) if len(lead_t) else np.nan,
               "window_sec": end - int(t0.elapsed), "pre_sec": int(t0.elapsed), "run_max": int(best),
               "top_pid": pts_by.index[0] if len(pts_by) else None, "top_pts": int(pts_by.iloc[0]) if len(pts_by) else 0,
               "bench_share": float(pts_by[[p not in starters for p in pts_by.index]].sum() / max(ws["pts"], 1)),
               "import_share": float(pts_by[[bool(imp.get(p, False)) for p in pts_by.index]].sum() / max(ws["pts"], 1))}
        row.update({f"w_{k}": v for k, v in ws.items()})
        row.update({f"l_{k}": v for k, v in ls.items()})
        row.update({f"pre_w_{k}": v for k, v in _side_stats(pre, w).items()})
        row.update({f"pre_l_{k}": v for k, v in _side_stats(pre, l).items()})
        games.append(row)
        players += [{"game_id": gid, "player_id": p, "pts": int(v), "starter": p in starters,
                     "is_import": bool(imp.get(p, False))} for p, v in pts_by.items()]
    return pd.DataFrame(games), pd.DataFrame(players, columns=["game_id", "player_id", "pts", "starter", "is_import"])


CB_FACTORS = [  # (түлхүүр, шошго, ялагч давуу гэх нөхцөл цонхонд, бүх тоглолтын суурь нөхцөл team_games дээр)
    ("efg", "Шидэлтийн оновч өндөр"), ("tov", "Бөмбөг алдалт бага"), ("fta", "Торгууль олон шидсэн"),
    ("tpm", "3 оноо олон оносон"), ("stl", "Таслалт олон"), ("oreb", "Довтолгооны самбар олон"),
]


def _wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return np.nan, np.nan
    p = k / n
    c = (p + z * z / (2 * n)) / (1 + z * z / n)
    h = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return float(c - h), float(c + h)


def comeback_factors(g: pd.DataFrame, team_games: pd.DataFrame) -> pd.DataFrame:
    """Эргэлтийн цонхонд ялагч хэдэн хувийн тоглолтод тухайн үзүүлэлтээр давуу байсан (95% Wilson хүрээ), мөн суурь
    болгон бүх тоглолтын ялагч бүтэн тоглолтын турш хэдэн хувьд давуу байсныг харьцуулна (цонх ≠ бүтэн тоглолт)."""
    def efg(p):
        return (g[f"{p}_2pm"] + 1.5 * g[f"{p}_3pm"]) / (g[f"{p}_2pa"] + g[f"{p}_3pa"]).clip(lower=1)
    win = {"efg": efg("w") > efg("l"),
           "tov": g.w_tov / g.w_poss.clip(lower=1) < g.l_tov / g.l_poss.clip(lower=1),
           "fta": g.w_fta > g.l_fta, "tpm": g.w_3pm > g.l_3pm, "stl": g.w_stl > g.l_stl, "oreb": g.w_oreb > g.l_oreb}
    w = team_games[team_games.win == 1].set_index("game_id")
    l = team_games[team_games.win == 0].set_index("game_id")
    ix = w.index.intersection(l.index)
    w, l = w.loc[ix], l.loc[ix]
    base = {"efg": w.efg > l.efg, "tov": w.tov_pct < l.tov_pct, "fta": w.FTA > l.FTA, "tpm": w.TPM > l.TPM,
            "stl": w.STL > l.STL, "oreb": w.OREB > l.OREB}
    rows = []
    for key, label in CB_FACTORS:
        k, n = int(win[key].sum()), len(g)
        lo, hi = _wilson(k, n)
        rows.append({"factor": key, "label": label, "share": k / n if n else np.nan, "lo": lo, "hi": hi, "n": n,
                     "base_share": float(base[key].mean()), "base_n": len(ix)})
    return pd.DataFrame(rows)


# ---------- Хамгаалалт ба бөмбөг булаалт ----------
TOV_KINDS = [("bad pass", "Буруу дамжуулалт"), ("ball handling", "Бөмбөг эзэмшил"), ("travel", "Алхалт"),
             ("offensive foul", "Довтолгооны алдаа"), ("out of bounds", "Талбайгаас гаргасан"),
             ("24-second", "24 секунд"), ("", "Бусад")]


def _tov_kind(text: str) -> str:
    t = str(text).lower()
    return next(label for key, label in TOV_KINDS if key in t)


def _possession_points(types, sides, texts, times, points, i: int, team: str, max_sec: int = 35) -> int:
    """i-р үйл явдлын дараа `team` эзэмшсэн довтолгоонд авсан оноо. Довтолгоо дуусах: багийн бөмбөг алдалт, өрсөлдөгчийн
    хамгаалалтын самбар эсвэл ямар нэг шидэлт, үе дуусах, эсвэл оносон шидэлт (тэр секундийн нэмэлт торгуулийг оруулна)."""
    pts, scored_t, t0 = 0, None, times[i]
    for j in range(i + 1, len(types)):
        typ, side, t = types[j], sides[j], times[j]
        if scored_t is not None and t != scored_t:
            break
        if typ in ("end", "start") or t - t0 > max_sec:
            break
        if side == team:
            if typ == "tov":
                break
            if points[j] > 0:
                pts += points[j]
                if typ in ("2pt", "3pt"):
                    scored_t = t
        elif side in ("home", "away"):
            if (typ == "reb" and "defensive" in str(texts[j])) or typ in ("2pt", "3pt", "ft"):
                break
    return pts


def turnover_table(pbp: pd.DataFrame) -> pd.DataFrame:
    """Бөмбөг алдалт бүр: хэн, ямар төрөл, таслуулсан эсэх (live), өрсөлдөгч тэр эзэмшлээс хэдэн оноо авсан (opp_pts)."""
    rows = []
    for gid, d in pbp.sort_values(["game_id", "seq"]).groupby("game_id", sort=False):
        ty, si, tx, ti, po = (d[c].to_numpy() for c in ("type", "side", "text", "elapsed", "points"))
        tk, pid = d.team_key.to_numpy(), d.player_id.to_numpy()
        for i in np.flatnonzero(ty == "tov"):
            if si[i] not in ("home", "away"):
                continue
            opp = "away" if si[i] == "home" else "home"
            near = [j for j in range(max(0, i - 3), min(len(ty), i + 4)) if ty[j] == "stl" and si[j] == opp and ti[j] == ti[i]]
            rows.append({"game_id": gid, "elapsed": int(ti[i]), "side": si[i], "team_key": tk[i], "player_id": pid[i],
                         "kind": _tov_kind(tx[i]), "live": bool(near),
                         "stealer_id": pid[near[0]] if near else None,
                         "opp_pts": _possession_points(ty, si, tx, ti, po, max(near) if near else i, opp)})
    return pd.DataFrame(rows)


def dreb_possessions(pbp: pd.DataFrame) -> pd.DataFrame:
    """Хамгаалалтын самбар бүрийн дараах эзэмшлийн оноо — таслалтыг харьцуулах суурь."""
    rows = []
    for gid, d in pbp.sort_values(["game_id", "seq"]).groupby("game_id", sort=False):
        ty, si, tx, ti, po = (d[c].to_numpy() for c in ("type", "side", "text", "elapsed", "points"))
        tk = d.team_key.to_numpy()
        for i in np.flatnonzero((ty == "reb") & (np.char.find(tx.astype(str), "defensive") >= 0)):
            if si[i] in ("home", "away"):
                rows.append({"game_id": gid, "team_key": tk[i], "pts": _possession_points(ty, si, tx, ti, po, i, si[i])})
    return pd.DataFrame(rows)


def defense_on_off(pbp: pd.DataFrame, player_games: pd.DataFrame, min_off_sec: int = 600, n_boot: int = 1000,
                   seed: int = SEED) -> pd.DataFrame:
    """Тоглогч-улирал бүрт: талбай дээр байхад өрсөлдөгчийн 40 минутад авсан оноо (opp40_on), сэлгээнд байхад
    (opp40_off), ялгаа (diff = on − off; сөрөг = тоглогч байхад баг бага оноо алдсан). Солилтын бичлэг бүрэн
    тоглолтыг л (plus_minus_games-ийн valid) ашиглана."""
    valid = plus_minus_games(pbp)
    ok = set(map(tuple, valid[valid.valid][["game_id", "side"]].drop_duplicates().to_numpy()))
    rows = []
    for gid, d in pbp.sort_values(["game_id", "seq"]).groupby("game_id", sort=False):
        on = {"home": set(), "away": set()}
        pt = pp = ph = pa = None
        for typ, text, side, pid, per, t, h, a in zip(d.type, d.text, d.side, d.player_id, d.period, d.elapsed, d.home, d.away):
            if pt is not None and per == pp and t >= pt:
                for s, opp_gain in (("home", a - pa), ("away", h - ph)):
                    for p in on[s]:
                        rows.append((gid, s, p, t - pt, opp_gain))
            if typ == "sub" and isinstance(pid, str) and side in on:
                (on[side].add if "in" in str(text) else on[side].discard)(pid)
            pt, pp, ph, pa = t, per, h, a
    pg = (pd.DataFrame(rows, columns=["game_id", "side", "player_id", "sec", "opp"])
          .groupby(["game_id", "side", "player_id"], as_index=False).sum())
    pg = pg[[(g, s) in ok for g, s in zip(pg.game_id, pg.side)]]
    final = pbp.groupby("game_id").agg(h=("home", "last"), a=("away", "last"), game_sec=("elapsed", "max"))
    pg = pg.merge(final, left_on="game_id", right_index=True)
    pg["opp_total"] = np.where(pg.side == "home", pg.a, pg.h)
    info = player_games[["game_id", "player_id", "season", "team", "is_import"]].drop_duplicates(["game_id", "player_id"])
    pg = pg[pg.sec > 0].merge(info, on=["game_id", "player_id"], how="inner")
    rng = np.random.default_rng(seed)
    out = []
    for (pid, season), g in pg.groupby(["player_id", "season"]):
        sec = g.sec.to_numpy(float)
        offs = (g.game_sec - g.sec).clip(lower=0).to_numpy(float)
        opp_on, opp_off = g.opp.to_numpy(float), (g.opp_total - g.opp).to_numpy(float)
        on40 = opp_on.sum() / sec.sum() * GAME_SEC
        ok_off = offs.sum() >= min_off_sec
        off40 = opp_off.sum() / offs.sum() * GAME_SEC if ok_off else np.nan
        lo = hi = np.nan
        if ok_off and len(g) >= 3:  # тоглолтоор дахин түүвэрлэж ялгааны 95% хүрээ
            idx = rng.integers(0, len(g), (n_boot, len(g)))
            boot = (opp_on[idx].sum(1) / sec[idx].sum(1) - opp_off[idx].sum(1) / np.maximum(offs[idx].sum(1), 1)) * GAME_SEC
            lo, hi = np.percentile(boot, [2.5, 97.5])
        out.append({"player_id": pid, "season": season, "team": g.team.iloc[-1], "is_import": bool(g.is_import.iloc[0]),
                    "games": len(g), "minutes": sec.sum() / 60, "off_minutes": offs.sum() / 60, "opp40_on": on40,
                    "opp40_off": off40, "diff": on40 - off40, "diff_lo": lo, "diff_hi": hi})
    return pd.DataFrame(out)
