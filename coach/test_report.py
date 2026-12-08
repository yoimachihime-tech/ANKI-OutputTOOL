"""report(週の報告と 2 週の提案)の試験。コレクションには触らない(偽の days の辞書と、偽の溜まり・難しさ)。
答えは作る前に手で付けた(DESIGN.md の S5 の完了の条件 3)。
python coach/test_report.py
"""
import datetime as dt
import os
import sys

if sys.stdout is not None:
    sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import report  # noqa: E402

D = dt.date
RR = report.load_rules()  # 表そのものを試す(本物の report_rules.json)
# 試験の予定の表(本物の plan_rules.json が変わっても試験が揺れないように固定):月〜金 80 分・土日 0
PLAN = {"曜日の分": {"月": 80, "火": 80, "水": 80, "木": 80, "金": 80, "土": 0, "日": 0}, "日付の分": {}}
ZERO = {"01": 0, "02": 0, "03": 0, "04": 0}
bad = 0


def entry(day, rows):
    n = sum(v["枚"] for h, v in rows.items() if h != "00")
    return {"日": day.isoformat(), "学習": n > 0, "枚": n, "分": round(sum(v["分"] for v in rows.values()), 1),
            "行": {h: dict(v) for h, v in sorted(rows.items())}}


def base_rows(day, plan):
    """ふつう:02 10 枚 10 分・03 90 枚 40 分・04 100 枚 5 分(合計 200 枚 55 分)。片付けの日は 03 を 55 分(70 分)"""
    if report.board.planned_min(plan, day) == 0:
        return {}
    mon = report.board.WEEK[day.weekday()] == "月"  # 試験のデータを作るだけ(本体は曜日の名前を見ない)
    return {"02": {"枚": 10, "分": 10}, "03": {"枚": 90, "分": 55 if mon else 40}, "04": {"枚": 100, "分": 5}}


def make_days(last, *, span=42, plan=PLAN, change=None):
    """last までの span 日。change(day, rows) で日ごとに書き換える(None を返せばその日は 0 枚)"""
    out = []
    for i in range(span - 1, -1, -1):
        day = last - dt.timedelta(days=i)
        rows = base_rows(day, plan)
        if change:
            rows = change(day, rows)
        out.append(entry(day, rows or {}))
    return report.days_from_result({"切り替え時": 4, "日": out}, plan)


def facts(today, *, change=None, backlog=None, story=None, leftover=None, plan=PLAN):
    days = make_days(today - dt.timedelta(days=1), plan=plan, change=change)
    return report.facts(days, today, RR, backlog=dict(ZERO) if backlog is None else backlog,
                        story_ratio=story, leftover=leftover)


def res_of(f, line):
    return dict((r["行"], hit) for r, hit in report.evaluate(RR, f))[line]


def case(name, got, want):
    global bad
    ok = got == want
    bad += not ok
    print(("OK " if ok else "NG ") + f"{name}: {got}(欲しい {want})")


def rule(line, name, f, want):
    case(f"{line} 行目 {name}", res_of(f, line), want)


WED, TUE, MON = D(2026, 12, 23), D(2026, 12, 22), D(2026, 12, 21)


def set_row(head, n=None, m=None, days=None):
    """days(集合)の日だけ、行 head の枚・分を替える change"""
    def ch(day, rows):
        if rows and (days is None or day in days):
            r = rows.setdefault(head, {"枚": 0, "分": 0})
            if n is not None:
                r["枚"] = n
            if m is not None:
                r["分"] = m
        return rows
    return ch


def last_study(k, ending=D(2026, 12, 22)):
    """ending から前へ、月〜金の k 日"""
    out, d = [], ending
    while len(out) < k:
        if PLAN["曜日の分"][report.board.WEEK[d.weekday()]]:
            out.append(d)
        d -= dt.timedelta(days=1)
    return set(out)


def main():
    # 0. 何も当たらない土台
    f = facts(WED)
    case("土台はどれも当たらない(提案なし)", report.pick(RR, f), None)
    case("土台:物語の数は数えられない = 7・8・9 はわからない",
         [res_of(f, x) for x in ("7 上", "7 下", "8", "9")], [None, None, None, None])

    # 1 溜まり 2 日分超(休みの日・休み明けの朝は見ない)
    rule("1", "03 の溜まり 300 枚(1 日 90 枚の 3.3 日分)・ふつうの日 → 当たり", facts(WED, backlog={**ZERO, "03": 300}), True)
    rule("1", "同じ溜まりでも片付けの日(月曜の朝)→ 外れ", facts(MON, backlog={**ZERO, "03": 300}), False)
    rule("1", "溜まり 180 枚(ちょうど 2 日分)→ 外れ", facts(WED, backlog={**ZERO, "03": 180}), False)
    f = facts(WED, backlog={**ZERO, "03": 300})
    case("1 行目の提案の文に行の名前が入る", "03 の新規を 0" in report.proposal_text(RR, f), True)

    # 2 休み明けの次の朝に 1 日分超
    rule("2", "火曜の朝(昨日 = 片付けの日)・溜まり 150 枚(1.7 日分)→ 当たり", facts(TUE, backlog={**ZERO, "03": 150}), True)
    rule("2", "水曜の朝(昨日 = ふつうの日)・同じ溜まり → 外れ", facts(WED, backlog={**ZERO, "03": 150}), False)
    rule("2", "火曜の朝・溜まり 90 枚(ちょうど 1 日分)→ 外れ", facts(TUE, backlog={**ZERO, "03": 90}), False)

    # 3 直前の学習の日 98 分超、または自動の休み 2 日続き
    rule("3", "直前の学習の日 100 分 → 当たり", facts(WED, change=set_row("03", m=85, days={TUE})), True)
    rule("3", "直前の学習の日 98 分(ちょうど)→ 外れ", facts(WED, change=set_row("03", m=83, days={TUE})), False)
    two_rest = lambda d, r: None if d in (MON, TUE) else r  # noqa: E731
    rule("3", "月・火と 0 枚(自動の休み 2 日続き)→ 当たり", facts(WED, change=two_rest), True)
    rule("3", "火だけ 0 枚(1 日)→ 外れ", facts(WED, change=lambda d, r: None if d == TUE else r), False)
    rule("3", "金に 0 枚・土日は予定の休み・月に 0 枚 = 予定の日で 2 日続き → 当たり",
         facts(TUE, change=lambda d, r: None if d in (D(2026, 12, 18), MON) else r), True)

    # 4 目安を 5 分より多く超えた日が 3 日以上(ふつうの日の目安 60 分)
    hot = {D(2026, 12, 15), D(2026, 12, 16), D(2026, 12, 17)}
    rule("4", "ふつうの日 3 日が 66 分 → 当たり", facts(WED, change=set_row("03", m=51, days=hot)), True)
    rule("4", "3 日が 65 分(ちょうど +5)→ 外れ", facts(WED, change=set_row("03", m=50, days=hot)), False)
    rule("4", "2 日だけ 80 分 → 外れ", facts(WED, change=set_row("03", m=65, days=set(list(sorted(hot))[:2]))), False)
    f = facts(WED, change=set_row("03", m=51, days=hot))
    case("4 行目の提案の文に一番重い行(03)が入る", "一番重い行(03)" in report.proposal_text(RR, f), True)

    # 5 目安より 10 分以上短い日が 7 日以上 + 溜まり 0
    short7 = set(sorted(last_study(10))[-7:])
    rule("5", "7 日が 50 分(ふつうの日の目安 −10)・溜まり 0 → 当たり",
         facts(WED, change=set_row("03", m=35, days=short7)), True)
    rule("5", "同じで 03 の溜まり 1 枚 → 外れ", facts(WED, change=set_row("03", m=35, days=short7), backlog={**ZERO, "03": 1}), False)
    rule("5", "6 日だけ → 外れ", facts(WED, change=set_row("03", m=35, days=set(sorted(short7)[1:]))), False)
    rule("5", "溜まりが数えられない → わからない", report.facts(make_days(TUE, change=set_row("03", m=35, days=short7)), WED, RR, backlog=None), None)

    # 6 休み明けの復習が 2 回続けてふつうの日の 1.5 倍超(ふつうの日 200 枚 → 300 枚超)
    mons = {MON, D(2026, 12, 14)}
    rule("6", "2 回の月曜が 301 枚 → 当たり", facts(WED, change=set_row("04", n=201, days=mons)), True)
    rule("6", "直近の月曜だけ 400 枚 → 外れ", facts(WED, change=set_row("04", n=300, days={MON})), False)
    rule("6", "2 回とも 300 枚(ちょうど 1.5 倍)→ 外れ", facts(WED, change=set_row("04", n=200, days=mons)), False)

    # 7 物語の難しさの割合
    rule("7 上", "5% → 当たり", facts(WED, story=5.0), True)
    rule("7 上", "10%(ちょうど)→ 外れ", facts(WED, story=10.0), False)
    rule("7 下", "31% → 当たり", facts(WED, story=31.0), True)
    rule("7 下", "30%(ちょうど)→ 外れ", facts(WED, story=30.0), False)

    # 8 物語を増やす(すべて)
    story01 = set_row("01", n=10, m=10)
    rule("8", "01 の中央 10 分・難しさ 20%・やり残し 0・やった日 10/10 → 当たり", facts(WED, change=story01, story=20.0, leftover=0), True)
    rule("8", "01 の中央 13 分 → 外れ", facts(WED, change=set_row("01", n=10, m=13), story=20.0, leftover=0), False)
    rule("8", "やり残しが数えられない → わからない", facts(WED, change=story01, story=20.0, leftover=None), None)
    rule("8", "予定の 10 日でやった日 7(3 日 0 枚)→ 外れ",
         facts(WED, change=lambda d, r: None if d in (D(2026, 12, 15), D(2026, 12, 16), D(2026, 12, 17)) else story01(d, r),
               story=20.0, leftover=0), False)

    # 9 物語を減らす(どれか)
    rule("9", "01 の中央 19 分(やり残しは数えられない)→ 当たり", facts(WED, change=set_row("01", n=10, m=19), story=20.0), True)
    rule("9", "01 の中央 18 分・やり残し 2 → 外れ", facts(WED, change=set_row("01", n=10, m=18), story=20.0, leftover=2), False)
    rule("9", "01 の中央 18 分・やり残しは数えられない → わからない", facts(WED, change=set_row("01", n=10, m=18), story=20.0), None)
    rule("9", "やり残し 3 回 → 当たり", facts(WED, change=story01, story=20.0, leftover=3), True)

    # 10 04 が 2 週続けて 1 日 5 分超
    rule("10", "04 が毎日 6 分 → 当たり", facts(WED, change=set_row("04", m=6)), True)
    wk1 = {d for d in last_study(5)}
    rule("10", "直近の週だけ 6 分(前の週は 5 分)→ 外れ", facts(WED, change=set_row("04", m=6, days=wk1)), False)

    # 1 回に 1 つ:2 つ当たっても上の 1 つだけ
    f = facts(WED, change=lambda d, r: set_row("03", m=85, days={TUE})(d, set_row("04", m=6)(d, r)))
    hits = [r["行"] for r, h in report.evaluate(RR, f) if h]
    case("3 行目と 10 行目が両方当たる", hits, ["3", "10"])
    case("出すのは上の 1 つ(3 行目)", report.pick(RR, f)["行"], "3")
    case("提案の文は 1 行", report.proposal_text(RR, f).count("\n"), 0)
    case("当たり無しの文", report.proposal_text(RR, facts(WED)), "2 週の提案:今は変えません(どの決まりにも当たりませんでした)")

    # 提案の日:12/23 から 14 日ごと・片付けの日と休みの日を避ける
    days = make_days(D(2027, 1, 6))
    case("12/16 は最初の日より前 → いいえ", report.is_proposal_morning(days, D(2026, 12, 16), RR), False)
    case("12/23(ふつうの日)→ はい", report.is_proposal_morning(days, WED, RR), True)
    case("12/24 → いいえ(もう出した)", report.is_proposal_morning(days, D(2026, 12, 24), RR), False)
    rest22 = make_days(D(2027, 1, 6), change=lambda d, r: None if d == TUE else r)
    case("12/22 が 0 枚 → 12/23 は片付けの日なので いいえ", report.is_proposal_morning(rest22, WED, RR), False)
    case("→ 12/24 に送る はい", report.is_proposal_morning(rest22, D(2026, 12, 24), RR), True)
    case("次の回 1/6 → はい", report.is_proposal_morning(days, D(2027, 1, 6), RR), True)
    case("報告の日から見た次の提案の予定の日(12/19 → 12/23・12/26 → 1/6)",
         [report.proposal_dates(RR, D(2026, 12, 19)), report.proposal_dates(RR, D(2026, 12, 26))], [WED, D(2027, 1, 6)])

    # 週の報告(土曜の朝 12/19 = 12/12〜12/18)
    plan = {**PLAN, "日付の分": {"2026-12-17": 0}}  # 木曜を休みにした(曜日の名前を見ていないこと)

    def wk(d, r):
        if d == D(2026, 12, 12):
            return {"02": {"枚": 20, "分": 8}, "03": {"枚": 10, "分": 4}}  # 土曜にやった = おまけ
        if d == D(2026, 12, 17):
            return {"02": {"枚": 5, "分": 3}}  # 休みにした木曜にやった = おまけ
        if d == D(2026, 12, 16):
            return None  # 水曜 0 枚 = 自動の休み
        if d == D(2026, 12, 15):
            return {"03": {"枚": 90, "分": 30}, "04": {"枚": 100, "分": 5}, "00": {"枚": 1, "分": 0.1}}  # 昼の声なし
        return r
    days = make_days(D(2026, 12, 18), span=14, plan=plan, change=wk)
    n = report.week_numbers(days, D(2026, 12, 19), D(2026, 12, 18), write3={D(2026, 12, 14), D(2026, 12, 15)}, learned=7)
    case("今週 a/b(月・火・金 / 月・火・水・金)", (n["やった日"], n["予定の日"]), (3, 4))
    case("自動の休み 1(水)", n["自動の休み"], 1)
    case("おまけ = 土と、休みにした木", [x[0] for x in n["おまけ"]], [D(2026, 12, 12), D(2026, 12, 17)])
    case("1 日の中央・最大(55・70・35.1 → 55・70)", (n["中央の分"], n["最大の分"]), (55, 70))
    case("昼の声(火は 02 なし)= 2 日", n["昼の声"], 2)
    case("夜の 3 文 2 日", n["夜の 3 文"], 2)
    case("行に 00 を出さない・合計の枚 = 行の枚の和", ("00" in n["行"], n["合計の枚"] == sum(v["枚"] for v in n["行"].values())),
         (False, True))
    text = report.week_text(n, D(2026, 12, 23))
    case("文に連続・× が無い", ("連続" in text or "×" in text), False)
    case("文の 2 行目", text.split("\n")[1], "今週 3/4 日 ・ 自動の休み 1 日")
    n2 = report.week_numbers(days, D(2026, 12, 19), D(2026, 12, 15))
    case("火までしか来ていない:2/2・水と金は「まだ」(休みにしない)",
         (n2["やった日"], n2["予定の日"], n2["自動の休み"], n2["まだ"]), (2, 2, 0, [D(2026, 12, 16), D(2026, 12, 18)]))
    case("報告の日 = その週の月曜 + 5", [report.report_day_of(D(2026, 12, x)) for x in (14, 17, 20)],
         [D(2026, 12, 19)] * 3)

    print("全部 OK" if not bad else f"NG {bad}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
