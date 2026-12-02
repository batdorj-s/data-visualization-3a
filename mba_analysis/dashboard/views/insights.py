import pandas as pd
import streamlit as st

import coach
from data_access import current_filters, load, team_logos
from src.insights import stability_pairs
from plots import (cb_flip_table, possession_value, pot_table, px_def_onoff, px_possession_value, px_pot, px_stl_tov,
                   px_tov_kinds, px_assisted, px_cb_factors, px_cb_flip, px_cb_heroes, px_cb_timing, px_comebacks, px_distance, px_imports_on_court, px_lead_safety, px_off_def, px_stability,
                   px_stability_pairs, px_usage)
from ui import chart_note, coach as coach_box, findings, page_header, scoreboard, section, show_chart

f = current_filters()
season_txt = f.season.replace("-20", "–")
page_header("Олдворууд",
            "Датаас гарсан сагсан бөмбөгийн 8 олдвор. Таб бүр нэг сэдвийг хамарна: график бүрийн дээр асуулт, доор нь унших заавар "
            "ба дасгалжуулагчийн дүгнэлт бий.",
            eyebrow=f"Олдворууд · {season_txt}")

imports = load("ins_imports")
lead = load("ins_lead")
cb = load("ins_comebacks")
cbg = load("ins_cb_games")
dist = load("ins_distance")
assisted = load("ins_assisted")
ratings = load("ins_ratings")
usage = load("ins_usage")
stab = load("ins_stability")

half = lead[lead.checkpoint == "Хагас"].set_index("bin").est
mid = dist[(dist.lo_m >= 2) & (dist.hi_m <= 6)]
mid_pps = (mid.pps * mid.n).sum() / mid.n.sum()
style = stab[~stab.stat.isin(["ts_pct", "tp_pct"])]
eff = stab[stab.stat.isin(["ts_pct", "tp_pct"])]
findings([
    f"Хагаст 7–10 оноогоор тэргүүлсэн баг **{half['7–10']:.0%}** тохиолдолд ялдаг. Гэсэн ч ялагч багуудын "
    f"**{(cb.deficit >= 10).mean():.0%}** нь тоглолтын явцад 10 ба түүнээс олон оноогоор хоцорч байсан.",
    f"Сагснаас 2–6 м зайнаас шидэх нь хамгийн бага үр ашигтай (шидэлт бүрт **{mid_pps:.2f}** оноо); сагсны доороос болон "
    "3 онооны шугамын цаанаас шидэх нь илүү ашигтай.",
    f"Тоглогчийн хэв маяг улирлаас улиралд хадгалагддаг (хамаарал {style.r.min():.2f}–{style.r.max():.2f}), "
    f"харин оновч хадгалагддаггүй ({eff.r.mean():.2f}).",
])

BOX_COLS = {"name": "Тоглогч", "MIN": "Минут", "PTS": "Оноо", "REB": "Самбар", "AST": "Дамж.", "STL": "Таслалт",
            "BLK": "Хаалт", "TOV": "Алдалт", "FG": "Шидэлт", "3P": "3 оноо", "FT": "Торгууль"}


def _game_label(r) -> str:
    winner = r.home_team if r.home_pts > r.away_pts else r.away_team
    return f"{r.home_team} {r.home_pts}–{r.away_pts} {r.away_team} · {winner} {r.deficit} оноогоор хоцорч байгаад ялсан"


def game_box(gid: int) -> None:
    """Сонгосон тоглолтын онооны самбар ба хоёр багийн тоглогчдын хайрцаг оноо."""
    g = cb.set_index("game_id").loc[gid]
    scoreboard(g.home_team, g.away_team, int(g.home_pts), int(g.away_pts), team_logos(),
               f"{g.date} · ялагч хамгийн ихдээ {int(g.deficit)} оноогоор хоцорч байсан"
               + (" · хагаст хоцорч байсан" if g.trailed_at_half else ""))
    anatomy_card(gid)
    pg = load("player_games")
    pg = pg[(pg.game_id == gid) & ~pg.dnp.astype(bool)]
    if pg.empty:
        st.info("Энэ тоглолтын тоглогчийн статистик алга.")
        return
    pg = pg.assign(FG=pg.FGM.astype(int).astype(str) + "/" + pg.FGA.astype(int).astype(str),
                   **{"3P": pg.TPM.astype(int).astype(str) + "/" + pg.TPA.astype(int).astype(str),
                      "FT": pg.FTM.astype(int).astype(str) + "/" + pg.FTA.astype(int).astype(str)})
    cols = st.columns(2, gap="large")
    for col, team, pts in ((cols[0], g.home_team, g.home_pts), (cols[1], g.away_team, g.away_pts)):
        t = pg[pg.team == team].sort_values("PTS", ascending=False)
        with col:
            st.markdown(f"**{team}** — {int(pts)} оноо")
            st.dataframe(t[list(BOX_COLS)].rename(columns=BOX_COLS), hide_index=True, width="stretch",
                         column_config={"Минут": st.column_config.NumberColumn(format="%.0f")})


def anatomy_card(gid: int) -> None:
    """10–23 оноогоор хоцорч байгаад ялсан тоглолтын эргэлтийн задаргаа: хэзээ, ямар гүйлтээр, юу нь өөрчлөгдсөн."""
    r = cbg[cbg.game_id == gid]
    if r.empty:
        return
    r = r.iloc[0]
    mm, ss = divmod(int(r.t0_elapsed) - 600 * (int(r.t0_period) - 1) if r.t0_period <= 4 else 0, 60)
    def efg(p):
        return (r[f"{p}_2pm"] + 1.5 * r[f"{p}_3pm"]) / max(r[f"{p}_2pa"] + r[f"{p}_3pa"], 1)
    rows = [("Оноо", r.w_pts, r.l_pts, "{:.0f}"), ("Шидэлтийн оновч", efg("w"), efg("l"), "{:.0%}"),
            ("3 оноо (оносон/шидсэн)", f"{r.w_3pm}/{r.w_3pa}", f"{r.l_3pm}/{r.l_3pa}", "{}"),
            ("Торгууль (оносон/шидсэн)", f"{r.w_ftm}/{r.w_fta}", f"{r.l_ftm}/{r.l_fta}", "{}"),
            ("Бөмбөг алдалт", r.w_tov, r.l_tov, "{:.0f}"), ("Таслалт", r.w_stl, r.l_stl, "{:.0f}"),
            ("Довтолгооны самбар", r.w_oreb, r.l_oreb, "{:.0f}")]
    st.markdown(f"**Эргэлтийн задаргаа** — {int(r.t0_period)}-р үеийн {mm}:{ss:02d}-д {r.deficit} оноогоор хоцорсон "
                f"мөчөөс тоглолтын төгсгөл хүртэл ({r.window_sec / 60:.0f} минут). Хамгийн урт хариугүй гүйлт "
                f"**{r.run_max}–0**; эргэлтэд хамгийн их оноо авсан нь **{r.top_name}** ({r.top_pts} оноо); "
                f"гадаад тоглогчдын хувь {r.import_share:.0%}, сэлгээний тоглогчдын хувь {r.bench_share:.0%}.")
    st.dataframe(pd.DataFrame({"Үзүүлэлт (эргэлтийн үед)": [x[0] for x in rows],
                               r.winner: [x[3].format(x[1]) for x in rows], r.loser: [x[3].format(x[2]) for x in rows]}),
                 hide_index=True, width="stretch")


@st.fragment
def comeback_drilldown() -> None:
    left, right = st.columns([3, 2], gap="large")
    with left:
        ev = show_chart(px_comebacks(cb), on_select="rerun", selection_mode="points", key="cb_chart")
        chart_note("Багана = ялагч баг тоглолтын явцад хамгийн ихдээ тухайн хэмжээгээр хоцорч байсан тоглолтын тоо. "
                   "0 = хэзээ ч хоцроогүй. Улаан-улбар = 10 ба түүнээс олон оноо. Багана дээр дарж тоглолтуудыг жагсааж, "
                   "жагсаалтаас тоглолт сонгоход хоёр багийн тоглогчдын статистик гарна; дахин дарвал сонголт цуцлагдана.",
                   f"MBA тоглолтын явцын бичлэг, {len(cb)} тоглолт; ялагч багуудын {cb.trailed_at_half.mean():.0%} нь хагаст хоцорч байсан. "
                   "Тоглогчийн статистик — MBA хайрцаг оноо.",
                   kind="Багана график (histogram) + хүснэгт, дарж задлах", files=["pbp", "games", "player_games"])
    pts = ev.selection.points if ev and ev.selection else []
    with right:
        # Баганан дээр дарах эсвэл энд сонгох — хоёулаа ажиллана (график дээр дарах нь зарим төхөөрөмжид бүртгэгдэхгүй байж болно)
        values = [int(v) for v in sorted(cb.deficit.unique())]
        clicked = int(pts[0]["x"]) if pts else None
        if clicked != st.session_state.get("_cb_clicked"):  # шинэ дарсан багана цэсийг дагуулна
            st.session_state["_cb_clicked"] = clicked
            st.session_state["cb_deficit"] = clicked if clicked in values else None
        deficit = st.selectbox("Хоцорсон оноогоор шүүх", [None, *values], key="cb_deficit",
                               format_func=lambda v: "Хамгийн том 5 эргэлт" if v is None else
                               f"{v} оноогоор хоцорч байгаад ялсан")
        if deficit is None:
            st.markdown("**Хамгийн том 5 эргэлт**")
            games = cb.sort_values("deficit", ascending=False).head(5)
        else:
            games = cb[cb.deficit == deficit].sort_values("date", ascending=False)
            st.markdown(f"**{deficit} оноогоор хоцорч байгаад ялсан {len(games)} тоглолт**"
                        if deficit else f"**Ялагч нь хэзээ ч хоцроогүй {len(games)} тоглолт**")
        if games.empty:
            st.info("Энэ баганад тоглолт алга.")
            return
        show = games.assign(Тоглолт=games.home_team + " " + games.home_pts.astype(str) + "–" + games.away_pts.astype(str)
                            + " " + games.away_team)[["date", "Тоглолт", "deficit"]]
        sel = st.dataframe(show.rename(columns={"date": "Огноо", "deficit": "Хоцорсон оноо"}), hide_index=True,
                           width="stretch", on_select="rerun", selection_mode="single-row",
                           key=f"cb_games::{deficit}", height=min(38 + 35 * len(show), 320))
        rows = sel.selection.rows if sel and sel.selection else []
        st.caption("Баганан дээр дарж эсвэл дээрх цэснээс сонгоод, мөр сонговол тоглолтын статистик доор гарна.")
    if rows:
        gid = int(games.iloc[rows[0]].game_id)
        st.markdown(f"#### {_game_label(games.iloc[rows[0]])}")
        game_box(gid)


tab_game, tab_shot, tab_team, tab_def, tab_import = st.tabs(["Тоглолтын явц", "Шидэлт ба дамжуулалт", "Баг ба тоглогч",
                                                             "Хамгаалалт", "Гадаад тоглогч"])

with tab_game:
    section("Тэргүүлж байгаа баг хэр найдвартай ялдаг вэ?")
    show_chart(px_lead_safety(lead, f.show_ci), width="stretch")
    chart_note("Хэвтээ тэнхлэг = тухайн мөчид хэдэн оноогоор тэргүүлж байсан, босоо = тэр баг эцэст нь ялсан хувь. Бараан "
               "шугам = тоглолтын хожуу үе. Босоо зураас = 95% магадлалтай хүрээ: цөөн тоглолттой бүлэгт өргөн.",
               "MBA тоглолтын явцын бичлэг, 2025–26 ба 2026–27 улирлын 252 тоглолт.",
               kind="Шугаман график, цэгтэй (line chart)", files=["pbp", "games"])
    coach_box(coach.lead_safety(lead))
    section("Хоцорч байгаад ялах нь хэр их тохиолддог вэ?", "Баганан дээр дарвал тухайн тоглолтууд, тоглолтоо сонговол "
            "статистик нь доор гарна.")
    comeback_drilldown()
    coach_box(coach.comebacks(cb))

    section(f"Эргэлтийг юу авчирдаг вэ? ({cbg.deficit.min()}–{cbg.deficit.max()} оноогоор хоцорч байгаад ялсан {len(cbg)} тоглолт)",
            "Эргэлтийн цонх = ялагч хамгийн их хоцрогдолдоо сүүлд хүрсэн мөчөөс тоглолтын төгсгөл хүртэл. Тэр хугацааны "
            "хоёр багийн үзүүлэлтийг тоглолтын явцын бичлэгээс тоолсон.")
    show_chart(px_cb_flip(cbg), width="stretch")
    chart_note("Хоосон тойрог = эргэлтийн өмнөх, дүүрэн = эргэлтийн үеийн үзүүлэлт (бүх тоглолтын нийлбэрээр); ногоон = "
               "ялагч, саарал = ялагдагч. Шугамын урт = өөрчлөлтийн хэмжээ.",
               f"MBA тоглолтын явцын бичлэг, {len(cbg)} тоглолт.", kind="Гантель график (dumbbell), 4 хэсэгтэй",
               files=["pbp", "games"])
    coach_box(coach.cb_flip(cb_flip_table(cbg)))
    left, right = st.columns(2, gap="large")
    with left:
        cbf = load("ins_cb_factors")
        show_chart(px_cb_factors(cbf, f.show_ci), width="stretch")
        chart_note("Багана = эргэлтийн цонхонд ялагч тухайн үзүүлэлтээр өрсөлдөгчөөсөө давуу байсан тоглолтын хувь, зураас = "
                   "95% хүрээ; хар ромб = бүх ялалтын суурь (бүтэн тоглолтын хайрцаг оноогоор). Багана ромбоос их байх тусам "
                   "тэр хүчин зүйл эргэлтэд онцгой.",
                   f"тоглолтын явцын бичлэг ({len(cbg)} эргэлт) ба хайрцаг оноо ({int(cbf.base_n.iloc[0])} тоглолт). "
                   "Цонх ба бүтэн тоглолт ижил хугацаа биш тул суурийг чиглэл төдийд харьцуулна.",
                   kind="Хэвтээ багана график, 95% хүрээтэй + суурь цэг", files=["pbp", "team_games"])
        coach_box(coach.cb_factors(cbf))
    with right:
        show_chart(px_cb_timing(cbg), width="stretch")
        chart_note("Цэг бүр 1 эргэлт: хэвтээ = эргэлт эхэлсэн минут, босоо = хоцорсон оноо, том тойрог = эргэлтийн доторх "
                   "хамгийн урт хариугүй гүйлт. Хулганаа аваачвал тоглолт ба гол тоглогчийг харуулна.",
                   f"MBA тоглолтын явцын бичлэг, {len(cbg)} тоглолт.", kind="Тойргон цэгэн график (bubble chart)",
                   files=["pbp", "games"])
        coach_box(coach.cb_timing(cbg))
    cbp = load("ins_cb_players")
    show_chart(px_cb_heroes(cbp), width="stretch")
    pgs = load("player_games")
    lis = float(pgs[pgs.is_import.astype(bool)].PTS.sum() / pgs.PTS.sum())
    chart_note("Багана = эргэлтийн цонхонд авсан нийт оноо (бүх эргэлтээр), улаан-улбар = гадаад, цэнхэр = дотоод тоглогч.",
               f"MBA тоглолтын явцын бичлэг, {len(cbg)} тоглолт.", kind="Хэвтээ багана график", files=["pbp", "player_games"])
    coach_box(coach.cb_heroes(cbg, cbp, lis))

with tab_shot:
    section("Хэр холоос шидэх нь ашигтай вэ?")
    league_pps = float((dist.pps * dist.n).sum() / dist.n.sum())
    show_chart(px_distance(dist, league_pps, f.show_ci), width="stretch")
    chart_note("Дээр: тэр зайнаас шидэхэд дунджаар хэдэн оноо авсан (цэнхэр = 2 оноо, улаан-улбар = 3 оноо). Доор: хэдэн удаа "
               "шидсэн. 3 онооны шидэлт 2 онооныхоос бага онодог ч 1.5 дахин үнэтэй тул дунд зайн шидэлтээс ашигтай.",
               f"MBA тоглолтын хуудасны шидэлтийн байршил, байршил бүртгэгдсэн тоглолтуудын {int(dist.n.sum()):,} шидэлт "
               "(2025 оны 10-р сарын 29 тоглолтод байршил бүртгэгдээгүй тул хассан).",
               kind="Шугаман график (дээр) + багана график (доор)", files=["shots"])
    coach_box(coach.distance(dist))
    section("Оноо хамтын тоглолтоос гардаг уу, бие даасан тоглолтоос уу?")
    show_chart(px_assisted(assisted, f.show_ci), width="stretch")
    chart_note("Цэг = тухайн бүсээс оносон шидэлтийн хэдэн хувь нь багийн андын дамжуулалтаас гарсан. Баруун тийш = хамтын "
               "тоглолт, зүүн тийш = тоглогч өөрөө бүтээсэн.",
               f"шидэлтийн байршил ба тоглолтын явцын бичлэг, {int(assisted.n.sum()):,} оносон шидэлт; дамжуулалтын 87%-ийг "
               "шидэлттэй нь холбож чадсан тул бодит хувь арай өндөр байж болно.",
               kind="Цэгэн график, 95% хүрээтэй (dot plot)", files=["shots", "assists"])
    coach_box(coach.assisted(assisted))

with tab_team:
    section("Аль баг довтолгоогоор, аль нь хамгаалалтаар хүчтэй вэ?")
    r = ratings[ratings.season == f.season]
    show_chart(px_off_def(r, f.highlight_team, team_logos()), width="stretch")
    chart_note("Тойрог бүр 1 баг (дотор нь багийн лого): баруун тийш = сайн довтолгоо, дээшээ = сайн хамгаалалт; тойргийн өнгө цэнхэр = өндөр ялалтын хувь, улаан = бага. "
               "Тасархай шугам = лигийн дундаж. «Онцлох баг» сонговол зузаан хүрээтэй харагдана.",
               f"тоглолтын хайрцаг оноо, {season_txt} улирлын үндсэн шат, {len(r)} баг; довтолгооны тоог хайрцаг онооноос тооцоолсон; "
               "лого — MBA-ийн албан ёсны сайт.",
               kind="Тойргон цэгэн график, багийн логотой (bubble chart)", files=["team_games", "team_logos"])
    coach_box(coach.off_def(r))
    section("Их ачаалалтай тоглогч оновчтой байж чаддаг уу?")
    u = usage[usage.season == f.season]
    if f.teams:
        u = u[u.team.isin(f.teams)]
    if f.import_status != "Бүгд":
        u = u[u.is_import.astype(bool) == (f.import_status == "Гадаад")]
    if u.empty:
        st.info("Энэ шүүлтүүрт 200-аас олон минут тоглосон тоглогч алга.")
    else:
        show_chart(px_usage(u, f.highlight_team), width="stretch")
        med = u.groupby(u.is_import.astype(bool))[["usage", "ts"]].median()
        extra = (f" Голч ачаалал: гадаад {med.loc[True, 'usage']:.0%}, дотоод {med.loc[False, 'usage']:.0%}."
                 if {True, False} <= set(med.index) else "")
        chart_note("Цэг бүр 1 тоглогч, том цэг = олон минут. Баруун дээд булан = олон довтолгоо дуусгадаг мөртлөө оновчтой "
                   "(хамгийн үнэ цэнтэй тоглогчид). Цэг дээр хулганаа аваачвал нэрийг харуулна." + extra,
                   f"тоглолтын хайрцаг оноо, {season_txt} улирлын үндсэн шат, 200-аас олон минут тоглосон {len(u)} тоглогч.",
                   kind="Тойргон цэгэн график (bubble chart)", files=["player_games"])
        coach_box(coach.usage(u))
    section("Тоглогчийн юу нь улирлаас улиралд хадгалагддаг вэ?")
    n_both = int(stab.n.max())
    st.markdown(f"2025–26 ба 2026–27 улиралд хоёуланд нь тоглосон **{n_both}** тоглогчийн үзүүлэлт бүрийг хоёр улирлаар "
                "харьцуулав. Асуулт: **өмнөх улиралд өндөр байсан тоглогч энэ улиралд ч өндөр байна уу?** Хэрэв тийм бол "
                "тэр үзүүлэлт тоглогчийн жинхэнэ чадвар, хэв маягийг илэрхийлдэг — тоглогч сонгохдоо найдаж болно. Үгүй бол "
                "нэг улирлын дүн нь ихэвчлэн санамсаргүй тохиолдол (аз).")
    show_chart(px_stability(stab, f.show_ci), width="stretch")
    chart_note("Мөр бүр = 1 үзүүлэлт. Цэг баруун тийш (1 рүү) байх тусам өмнөх улирлын утгаар энэ улирлынхыг сайн "
               "таана; 0-д ойр = таах боломжгүй. Хаалтанд = харьцуулсан тоглогчийн тоо. Шугам = 95% магадлалтай "
               "хүрээ: 0-ийг дайрч байвал холбоо батлагдаагүй. Цэнхэр = тоглогчийн хэв маяг, тоглох хэмжээ; "
               "улаан-улбар = шидэлтийн оновч.",
               f"хоёр улиралд хоёуланд нь тоглосон {n_both} тоглогч (оновчид улирал бүрт 50-аас олон шидэлттэй, 3 онооны "
               "оновчид 30-аас олон гурвын шидэлттэй нь); 2026–27 улирал дуусаагүй.",
               kind="Цэгэн график, 95% хүрээтэй (dot plot)", files=["players"])
    coach_box(coach.stability(stab))
    opts = stab.set_index("stat")
    stat = st.selectbox("Тоглогч бүрийг харах үзүүлэлт", list(opts.index), format_func=lambda c: opts.label[c],
                        key="stab_stat", help="Дээрх графикийн аль ч мөрийг сонгож, тоглогч бүрээр задалж харна")
    pairs = stability_pairs(load("players"), stat)
    show_chart(px_stability_pairs(pairs, stat, opts.label[stat], opts.r[stat], f.highlight_team), width="stretch")
    chart_note("Цэг бүр 1 тоглогч: хэвтээ = өмнөх улирлын, босоо = энэ улирлын утга. Тасархай шугам дээр байвал "
               "хоёр улиралд яг ижил. Цэгүүд шугамын дагуу нарийн байрласан бол үзүүлэлт тогтвортой (жишээ нь самбар); "
               "тараагдсан бол тогтворгүй (жишээ нь шидэлтийн оновч). Хулганаа аваачвал тоглогчийн нэрийг харуулна.",
               "MBA тоглогчийн улирлын статистик, 2025–26 ба 2026–27.", kind="Цэгэн график (scatter plot)",
               files=["players"])
    coach_box(coach.stability_pairs(pairs, opts.label[stat]))
    st.info(f"**Дүгнэлт:** {', '.join(style.label.head(3).str.lower())} зэрэг тоглогчийн хэв маяг, үүрэг дараа улиралд ч "
            f"давтагддаг (хамаарал {style.r.min():.2f}–{style.r.max():.2f}). Харин шидэлтийн оновч бараг давтагддаггүй "
            f"({eff.r.min():.2f}–{eff.r.max():.2f}): нэг улиралд оновч өндөр байсан тоглогч дараа улиралд дундаж руу "
            "буцах нь элбэг. Тиймээс тоглогч сонгохдоо нэг улирлын оновчид бус, тоглолтын хэв маягт нь найдах нь зөв.")

@st.fragment
def defense_onoff_section() -> None:
    section("Тоглогч талбай дээр байхад өрсөлдөгч хэдэн оноо авсан бэ?",
            "Хамгаалалтын «талбай дээр − сэлгээнд»: сөрөг утга = тэр тоглогч байхад баг бага оноо алдсан.")
    c1, c2 = st.columns(2)
    min_minutes = c1.slider("Хамгийн багадаа хэдэн минут тоглосон", 100, 800, 300, step=50, key="def_min")
    n = c2.slider("Дээд ба доод талаас хэдэн тоглогч", 3, 15, 8, key="def_n")
    o = load("ins_def_onoff")
    o = o[(o.season == f.season) & (o.minutes >= min_minutes) & (o.off_minutes >= 150) & o["diff"].notna()]
    if f.teams:
        o = o[o.team.isin(f.teams)]
    if f.import_status != "Бүгд":
        o = o[o.is_import.astype(bool) == (f.import_status == "Гадаад")]
    if o.empty:
        st.info("Энэ шүүлтүүрт хангалттай минут тоглосон тоглогч алга. Минутын доод хязгаарыг бууруулна уу.")
        return
    sel = pd.concat([o.nsmallest(n, "diff"), o.nlargest(n, "diff")]).drop_duplicates("player_id")
    show_chart(px_def_onoff(sel, f.show_ci), width="stretch")
    chart_note("Цэг = тоглогч талбай дээр байх үед өрсөлдөгчийн 40 минутад авсан оноо − тэр сэлгээнд байх үеийнх; "
               "зураас = 95% хүрээ (тоглолтоор дахин түүвэрлэж). Зүүн (сөрөг) = тоглогч байхад баг бага оноо алдсан. "
               "Улаан-улбар = гадаад, цэнхэр = дотоод.",
               f"MBA тоглолтын явцын бичлэг, {season_txt}; талбай дээрх 5 тоглогчийг солилтоос сэргээсэн, солилтын бичлэг "
               f"бүрэн тоглолтууд; {min_minutes}+ минут тоглож, 150+ минут сэлгээнд байсан {len(o)} тоглогч.",
               kind="Цэгэн график, 95% хүрээтэй (dot plot)", files=["pbp", "player_games"])
    coach_box(coach.def_onoff(o))


with tab_def:
    tov_s = load("ins_tov")
    tov_s = tov_s[tov_s.season == f.season]
    games_s = load("games")
    games_s = games_s[games_s.season == f.season]
    section("Бөмбөг алдалтаас хэн илүү оноо авдаг вэ?",
            "Ногоон = өрсөлдөгчийн алдалтаас авсан оноо, саарал = өөрийн алдалтаас алдсан оноо; ромб = цэвэр зөрүү.")
    pt = pot_table(tov_s, games_s)
    show_chart(px_pot(pt), width="stretch")
    chart_note("Бөмбөг алдалт бүрийн дараах эзэмшилд өрсөлдөгч хэдэн оноо авсныг тоолж, багаар нэгтгэн тоглолтод хуваасан. "
               "Ромб баруун тийш = баг өрсөлдөгчийн алдалтаас өөрийнхөөсөө илүү оноо авдаг.",
               f"MBA тоглолтын явцын бичлэг, {season_txt}, {len(tov_s):,} бөмбөг алдалт. Эзэмшил дуусах: оносон шидэлт, "
               "өрсөлдөгчийн хамгаалалтын самбар, дахин бөмбөг алдалт эсвэл үе дуусах.",
               kind="Хоёр талт хэвтээ багана график + ромб", files=["pbp", "games"])
    coach_box(coach.pot(pt))
    left, right = st.columns([2, 3], gap="large")
    with left:
        dreb_s = load("ins_dreb")
        pv = possession_value(tov_s, dreb_s[dreb_s.season == f.season])
        show_chart(px_possession_value(pv, f.show_ci), width="stretch")
        chart_note("Довтолгоо юунаас эхэлснээр нэг эзэмшилд дунджаар хэдэн оноо авсан; зураас = 95% хүрээ. Таслалтын "
                   "дараах довтолгоо ихэвчлэн хамгаалалт бүрдээгүй үед хурдан явагддаг.",
                   f"MBA тоглолтын явцын бичлэг, {season_txt}.", kind="Хэвтээ багана график, 95% хүрээтэй",
                   files=["pbp"])
        coach_box(coach.possession_value(pv))
    with right:
        show_chart(px_tov_kinds(tov_s), width="stretch")
        chart_note("Мөр бүр = 1 багийн бөмбөг алдалтыг төрлөөр нь задалсан хувь (нийлбэр 100%); дээд мөр нь лигийн дундаж.",
                   f"MBA тоглолтын явцын бичлэгийн бөмбөг алдалтын тайлбар, {season_txt}.",
                   kind="Овоолсон хэвтээ багана график (100%)", files=["pbp"])
        coach_box(coach.tov_kinds(tov_s))
    defense_onoff_section()
    section("Хэн бөмбөг булааж, хэн алддаг вэ?")
    st_ = load("ins_stl_tov")
    st_ = st_[(st_.season == f.season) & (st_.minutes >= 300)]
    if f.teams:
        st_ = st_[st_.team.isin(f.teams)]
    if f.import_status != "Бүгд":
        st_ = st_[st_.is_import.astype(bool) == (f.import_status == "Гадаад")]
    if st_.empty:
        st.info("Энэ шүүлтүүрт 300-аас олон минут тоглосон тоглогч алга.")
    else:
        show_chart(px_stl_tov(st_), width="stretch")
        chart_note("Цэг бүр 1 тоглогч, том цэг = олон минут. Хэвтээ = 36 минутад таслалт, босоо = 36 минутад бөмбөг алдалт; "
                   "тасархай шугам = голч. Баруун доод булан = олон булааж, цөөн алддаг.",
                   f"MBA хайрцаг оноо, {season_txt}, 300+ минут тоглосон {len(st_)} тоглогч.",
                   kind="Тойргон цэгэн график (bubble chart)", files=["player_games"])
        coach_box(coach.stl_tov(st_))

with tab_import:
    section("Гадаад тоглогч тоглолтын аль үед талбай дээр байдаг вэ?")
    show_chart(px_imports_on_court(imports), width="stretch")
    m = imports.drop_duplicates(["season", "period"]).set_index(["season", "period"]).mean_k
    seasons = sorted(imports.season.unique())
    chart_note("Багана = тухайн үеийн хугацааны хэдэн хувьд нэг баг 0, 1, 2, 3 гадаад тоглогчтой тоглосон. Баганын дээр: "
               "дундаж тоо ба тэр үеийн онооны хэдэн хувийг гадаад тоглогч авсан. "
               f"{seasons[0].replace('-20', '–')}-д 2, 3-р үед дунджаар {(m[seasons[0], 2] + m[seasons[0], 3]) / 2:.1f}, "
               f"1, 4-р үед {(m[seasons[0], 1] + m[seasons[0], 4]) / 2:.1f} байсан бол {seasons[-1].replace('-20', '–')}-д бүх үед "
               "ойролцоо болсон.",
               f"тоглолтын явцын бичлэг; талбай дээрх 5 тоглогчийг солилтоос сэргээсэн (хугацааны {imports.coverage.iloc[0]:.1%}-д "
               "амжилттай). Гадаад эсэхийг MBA-ийн профайлын шошгоор тодорхойлсон; лигийн дүрмийн албан бичвэрээр "
               "баталгаажуулаагүй, зөвхөн датанд ажиглагдсан хэв маяг.",
               kind="Овоолсон багана график (stacked bar chart)", files=["pbp", "player_games", "games"])
    coach_box(coach.imports_on_court(imports))
