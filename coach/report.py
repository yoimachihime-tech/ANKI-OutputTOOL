"""S5 週の報告と 2 週の提案(決めは DESIGN.md の「S5 週の報告と 2 週の提案」)。

- 週の報告 = 土曜の朝に、その前の 7 日(土〜金)をまとめる。学習の予定の日は plan_rules.json の目安の分で決め、
  目安の分が 0 の日に答えた分は「おまけ」(曜日の名前で場合分けしない)。連続の日数・×は出さない。
- 2 週の提案 = 表 report_rules.json の「量の決め方」の行を上から見て、最初に当たった 1 つだけ(つまみは 1 つ)。
  誰が =「自動(表示だけ)」の行は提案にせず、毎朝見て予定カードに出す(2026-12-09 の総点検)。
- 数えは count_days.count の 1 本だけ(board.Days に入れて week / planned_min / kinds_of を使い回す)。
- Anki には何も書かない。夜と朝の組では board が board_lines を呼んで予定カードと _Coach の report へつなぐ。
  手で回す時は写し(--col)だけ。

--col 写し --week-of 日付 で、画面と %LOCALAPPDATA%\\AnkiCoach\\report_YYYY-MM-DD.txt(報告の日)へ。
--propose-on 日付 で、その朝の提案の 1 行と、表の行ごとの 当たり・外れ・わからない を出す。
"""
import argparse
import datetime as dt
import json
import math
import os
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))
import board  # noqa: E402
import common  # noqa: E402
import count_days  # noqa: E402

RULES_PATH = os.path.join(HERE, "report_rules.json")
PROPOSAL_SPAN = 42  # 学習の日 10 日・2 週の 04・2 回続いた休み明けが入る長さ(連休があっても)
WEEK_SPAN = 7


def load_rules() -> dict:
    with open(RULES_PATH, encoding="utf-8") as f:
        return json.load(f)


# ---- 数え(count_days の答えを board.Days に入れる。数え方は 1 つ) ----

def days_from_result(res: dict, plan_rules: dict):
    """count_days.count の答え(または同じ形の偽の辞書)を board.Days に入れる(Days の中身は同じ形)"""
    d = board.Days.__new__(board.Days)
    d.by = {x["日"]: x for x in res["日"]}
    d.rules = plan_rules
    d.rollover = res.get("切り替え時", 4)
    return d


def days_from_col(col, last_day: dt.date, span: int, plan_rules: dict):
    return days_from_result(count_days.count(col, today=last_day, span=span), plan_rules)


def first_day(days) -> dt.date:
    return dt.date.fromisoformat(min(days.by))


def planned(days, d: dt.date) -> bool:
    return board.planned_min(days.rules, d) > 0


def studied(days, d: dt.date) -> bool:
    return days.get(d)["学習"]


def study_days(days, before: dt.date, n: int) -> list:
    """before より前の、学習の予定の日で答えた日(新しい順に n 日まで)"""
    out, d, start = [], before - dt.timedelta(days=1), first_day(days)
    while d >= start and len(out) < n:
        if planned(days, d) and studied(days, d):
            out.append(d)
        d -= dt.timedelta(days=1)
    return out


def planned_days(days, before: dt.date, n: int) -> list:
    out, d, start = [], before - dt.timedelta(days=1), first_day(days)
    while d >= start and len(out) < n:
        if planned(days, d):
            out.append(d)
        d -= dt.timedelta(days=1)
    return out


def row_val(days, d: dt.date, head: str, key: str) -> float:
    return days.get(d)["行"].get(head, {}).get(key, 0)


# ---- 週の報告 ----

def report_day_of(week_of: dt.date) -> dt.date:
    """その週(月曜はじまり)の報告の日 = 月曜 + 5 日の朝(土曜の早朝の回)"""
    return week_of - dt.timedelta(days=week_of.weekday()) + dt.timedelta(days=5)


def week_numbers(days, report_day: dt.date, until: dt.date, *, write3: set = None, learned: int = None,
                 pick: dict = None) -> dict:
    """report_day の朝から見た前の 7 日。until より後の日は「まだ」(数えない・休みにしない)"""
    start = report_day - dt.timedelta(days=WEEK_SPAN)
    last = min(report_day - dt.timedelta(days=1), until)
    a, b = days.week(start, last) if last >= start else (0, 0)
    main, extra, later = [], [], []
    d = start
    while d < report_day:
        if d > until:
            if planned(days, d):
                later.append(d)
        elif planned(days, d):
            main.append(d)
        elif studied(days, d):
            extra.append(d)
        d += dt.timedelta(days=1)
    done = [d for d in main if studied(days, d)]
    mins = [days.get(d)["分"] for d in done]
    rows = {}
    for d in main:
        for head, v in days.get(d)["行"].items():
            if head == "00":
                continue
            r = rows.setdefault(head, {"枚": 0, "分": 0.0})
            r["枚"] += v["枚"]
            r["分"] += v["分"]
    return {
        "報告の日": report_day, "始め": start, "終わり": report_day - dt.timedelta(days=1), "数えた最後": last,
        "やった日": a, "予定の日": b, "自動の休み": b - a, "まだ": later,
        "中央の分": statistics.median(mins) if mins else None, "最大の分": max(mins) if mins else None,
        "行": dict(sorted(rows.items())),
        "合計の枚": sum(days.get(d)["枚"] for d in main), "合計の分": round(sum(days.get(d)["分"] for d in main), 1),
        "昼の声": sum(1 for d in done if row_val(days, d, "02", "枚") > 0),
        "夜の 3 文": None if write3 is None else sum(1 for d in main if d in write3),
        "おまけ": [(d, days.get(d)["枚"], days.get(d)["分"]) for d in extra],
        "覚えた": learned, "今日の 1 本": pick,
    }


def md(d: dt.date) -> str:
    return f"{d.month}/{d.day}({board.WEEK[d.weekday()]})"


def n_min(x) -> str:
    return f"{int(math.floor(x + 0.5))} 分"  # 四捨五入(round は 40.5 を 40 にする)


def week_text(nums: dict, next_proposal: dt.date = None) -> str:
    n = nums
    lines = [f"週の報告 {md(n['報告の日'])}の朝 ・ {md(n['始め'])}〜{md(n['終わり'])}"]
    days_line = f"今週 {n['やった日']}/{n['予定の日']} 日 ・ 自動の休み {n['自動の休み']} 日"
    if n["まだ"]:
        days_line += f"({md(n['まだ'][0])}〜{md(n['まだ'][-1])} はまだ)"
    lines.append(days_line)
    if n["中央の分"] is not None:
        lines.append(f"1 日の合計:中央 {n_min(n['中央の分'])} ・ 最大 {n_min(n['最大の分'])}(学習の日 {n['やった日']} 日)")
    else:
        lines.append("1 日の合計:学習の日がまだありません")
    if n["行"]:
        lines.append("行ごと:" + " / ".join(f"{h} {v['枚']} 枚 {n_min(v['分'])}" for h, v in n["行"].items()))
    w3 = "—" if n["夜の 3 文"] is None else f"{n['夜の 3 文']} 日"
    lines.append(f"昼の声 {n['昼の声']} 日 ・ 夜の 3 文 {w3}")
    if n["覚えた"] is not None:
        lines.append(f"覚えたカード(03・04 で間隔が 21 日以上になった):{n['覚えた']} 枚")
    p = n["今日の 1 本"]
    if p:
        pressed = "・".join(f"{k} {v}" for k, v in p["押した"].items()) or "押していない"
        lines.append(f"今日の 1 本:{p['段']}・この週に押したボタン:{pressed}")
    if n["おまけ"]:
        lines.append("おまけ(休みの日にやった分):" + " / ".join(f"{md(d)} {c} 枚 {n_min(m)}" for d, c, m in n["おまけ"]))
    if next_proposal:
        lines.append(f"次の提案:{md(next_proposal)}から(片付けの日・休みの日なら次の日)")
    return "\n".join(lines)


# ---- 2 週の提案 ----

def kind(days, d: dt.date) -> str:
    return board.kinds_of(days, d)[0]


def facts(days, today: dt.date, rr: dict, *, backlog: dict = None, story_ratio: float = None,
          leftover: int = None) -> dict:
    """today の朝に見る数。数えられない数は None(条件は「わからない」になる)"""
    n = rr["見る学習の日"]
    target = rr["Anki の目安の分"]
    s = study_days(days, today, n)
    heads = rr["溜まりを見る行"]
    f = {"今日の種類": kind(days, today), "昨日の種類": kind(days, today - dt.timedelta(days=1)),
         "学習の日の数": len(s), "やり残し": leftover, "物語の難しさの割合": story_ratio}
    avg = {h: (sum(row_val(days, d, h, "枚") for d in s) / len(s)) if s else 0 for h in heads}
    if backlog is None:
        f["溜まりの日数の最大"] = f["溜まりの合計"] = f["溜まりの一番の行"] = None
    else:
        per = {h: (backlog.get(h, 0) / avg[h] if avg[h] else (math.inf if backlog.get(h, 0) else 0)) for h in heads}
        top = max(heads, key=lambda h: per[h])
        f["溜まりの日数の最大"], f["溜まりの一番の行"] = per[top], top
        f["溜まりの合計"] = sum(backlog.get(h, 0) for h in heads)
    f["直前の学習の日の分"] = days.get(s[0])["分"] if s else None
    run = 0
    for d in planned_days(days, today, 60):
        if studied(days, d):
            break
        run += 1
    f["続いた自動の休み"] = run
    goal = {d: target.get(kind(days, d)) for d in s}
    f["目安を 5 分より多く超えた日"] = sum(1 for d in s if goal[d] is not None and days.get(d)["分"] > goal[d] + 5)
    f["目安より 10 分以上短い日"] = sum(1 for d in s if goal[d] is not None and days.get(d)["分"] <= goal[d] - 10)
    load = {h: sum(row_val(days, d, h, "分") for d in s) for h in heads}
    f["一番重い行"] = max(heads, key=lambda h: load[h]) if s else None
    plain = [days.get(d)["枚"] for d in s if kind(days, d) == "ふつうの日"]
    if not plain:
        f["休み明けが 1.5 倍を超えた続き"] = None
    else:
        base = sum(plain) / len(plain)
        run = 0
        for d in study_days(days, today, 60):
            if kind(days, d) != "片付けの日":
                continue
            if days.get(d)["枚"] > 1.5 * base:
                run += 1
            else:
                break
        f["休み明けが 1.5 倍を超えた続き"] = run
    f["01 の分の中央"] = (statistics.median(row_val(days, d, "01", "分") for d in s)
                       if s and any(row_val(days, d, "01", "枚") for d in s) else None)
    p = planned_days(days, today, n)
    f["予定の 10 日でやった日"] = sum(1 for d in p if studied(days, d))
    weeks = []
    for k in (1, 2):
        blk = [today - dt.timedelta(days=i) for i in range(7 * (k - 1) + 1, 7 * k + 1)]
        blk = [d for d in blk if d >= first_day(days) and planned(days, d) and studied(days, d)]
        weeks.append(sum(row_val(days, d, "04", "分") for d in blk) / len(blk) if blk else None)
    f["04 の 1 日の分の少ない方の週"] = None if None in weeks else min(weeks)
    return f


def check(cond: list, f: dict):
    """True(当たる)/ False(外れ)/ None(数えられない = わからない)"""
    name, op, want = cond
    v = f.get(name)
    if v is None:
        return None
    if op == "<":
        return v < want
    if op == "<=":
        return v <= want
    if op == ">":
        return v > want
    if op == ">=":
        return v >= want
    if op == "==":
        return v == want
    if op == "in":
        return v in want
    if op == "notin":
        return v not in want
    if op == "between":
        return want[0] <= v <= want[1]
    raise ValueError(f"知らない比べ方: {op}")


def judge(rule: dict, f: dict):
    if "すべて" in rule:
        rs = [check(c, f) for c in rule["すべて"]]
        return False if False in rs else (None if None in rs else True)
    rs = [check(c, f) for c in rule["どれか"]]
    return True if True in rs else (None if None in rs else False)


def evaluate(rr: dict, f: dict) -> list:
    return [(rule, judge(rule, f)) for rule in rr["決まり"]]


DISPLAY_ONLY = "自動(表示だけ)"


def is_display_only(rule: dict) -> bool:
    """毎朝その日の予定に出すだけの行(2 週の提案・判断にしない。2026-12-09 の総点検で、提案の朝だけ見て
    判断にしていた = 当たった日に出ず、ほかの行の提案もふさいでいたのを分けた)"""
    return str(rule.get("誰が", "")).startswith(DISPLAY_ONLY)


def pick(rr: dict, f: dict):
    """上から見て最初に当たった 1 行(無ければ None)。毎朝の表示だけの行は除く"""
    return next((rule for rule, hit in evaluate(rr, f) if hit and not is_display_only(rule)), None)


def display_lines(rr: dict, f: dict) -> list:
    """今朝の数で当たった「表示だけ」の行の文(予定カードの下の段へ)"""
    return [proposal_what(rule, f) for rule, hit in evaluate(rr, f) if hit and is_display_only(rule)]


def proposal_text(rr: dict, f: dict) -> str:
    rule = pick(rr, f)
    if rule is None:
        return "2 週の提案:今は変えません(どの決まりにも当たりませんでした)"
    return f"2 週の提案:{proposal_what(rule, f)}(量の決め方の {rule['行']} 行目:{rule['見る数']}・{rule['誰が']})"


def proposal_what(rule: dict, f: dict) -> str:
    fill = {k: (v if v is not None else "?") for k, v in f.items()}
    return rule["する事"].format(**fill)


def proposal_dates(rr: dict, after: dt.date) -> dt.date:
    """after 以後の最初の、提案の予定の日(片付けの日・休みの日を避ける前)"""
    first = dt.date.fromisoformat(rr["提案の最初の日"])
    step = rr["提案の間隔の日"]
    if after <= first:
        return first
    k = -(-(after - first).days // step)
    return first + dt.timedelta(days=step * k)


def is_proposal_morning(days, today: dt.date, rr: dict) -> bool:
    """今日が提案の朝か:今の回の予定の日から、表の「提案を出す日の種類」(ふつうの日・休みの前の日)に当たる
    最初の日が今日。片付けの日・休みの日・短い日など表に無い種類は避ける(新しい種類が増えても出さない側)"""
    first = dt.date.fromisoformat(rr["提案の最初の日"])
    if today < first:
        return False
    step = rr["提案の間隔の日"]
    s = first + dt.timedelta(days=step * ((today - first).days // step))
    d = s
    while d <= today:
        if kind(days, d) in rr["提案を出す日の種類"]:
            return d == today
        d += dt.timedelta(days=1)
    return False


# ---- 写し(コレクション)から読む物 ----

def deck_rows(col) -> dict:
    return {d.id: count_days.row_of(d.name) for d in col.decks.all_names_and_ids()}


def learned_count(col, start: dt.date, last: dt.date, rollover: int, rr: dict) -> int:
    """start〜last に、間隔が 21 日未満 → 21 日以上になった 03・04 のカードの枚数(触らない・数えるだけ)。
    答えた記録だけでなく、予定の作り直しの記録(ease 0)で 21 日を越えた物も数える(写しで、作り直しで 21 日に
    なった後に答えたカードが答えの記録だけだと漏れた = 12/5〜12/7 で 3 枚)"""
    rows = deck_rows(col)
    lo = board.day_end_ms(start - dt.timedelta(days=1), rollover)
    hi = board.day_end_ms(last, rollover)
    line = rr["覚えた間隔の日"]
    hits = col.db.all("select distinct r.cid, c.did, c.odid from revlog r join cards c on c.id = r.cid "
                      "where r.id >= ? and r.id < ? and r.ivl >= ? and r.lastIvl < ?", lo, hi, line, line)
    return sum(1 for _cid, did, odid in hits if rows.get(odid or did) in rr["覚えたを数える行"])


def write3_days(col, days, ds: list) -> set:
    return {d for d in ds if board.write3_mark(col, d, days.rollover) == "○"}


def pick_info(col, state_path: str, start: dt.date, last: dt.date, rollover: int):
    """週の終わりに出ていた今日の 1 本の段と、この週に 05 の「今日の 1 本」で押したボタン"""
    import today_pick
    try:
        with open(state_path, encoding="utf-8") as f:
            state = json.load(f)
    except (OSError, ValueError):
        return None
    lo = board.day_end_ms(start - dt.timedelta(days=1), rollover)
    hi = board.day_end_ms(last, rollover)
    shown = [x for x in state.get("history", []) + [state.get("current") or {}] if x.get("at") and x["at"] < hi]
    if not shown:
        tier = "まだ出していない"
    else:
        t = shown[-1]["tier"]
        names = {x["tier"]: x["name"] for x in today_pick.load_tiers()["tiers"]}
        tier = f"段 {t}({names.get(t, '?')})"
    pressed = {}
    try:
        _nid, cid = today_pick.note_and_card(col)
    except common.CoachStop:
        cid = None
    if cid:
        for (ease,) in col.db.all("select ease from revlog where cid = ? and id >= ? and id < ? and ease between 1 and 4 "
                                  "order by id", cid, lo, hi):
            w = {1: "もう一度", 2: "難しい", 3: "正解", 4: "簡単"}[ease]
            pressed[w] = pressed.get(w, 0) + 1
    return {"段": tier, "押した": pressed}


def backlog_now(col, rr: dict) -> dict:
    """行ごとの、期日を過ぎた復習の枚数(Anki の今の数)"""
    t = col.sched.today
    out = {}
    for h in rr["溜まりを見る行"]:
        ids = board.row_dids(col, h)
        if not ids:
            out[h] = 0
            continue
        q = ",".join(str(i) for i in ids)
        # 絞り込みのデッキに入っているカードは、元の期日(odue)で見る
        out[h] = col.db.scalar(f"select count() from cards where queue = 2 and ((did in ({q}) and odid = 0 and due < ?) "
                               f"or (odid in ({q}) and odue < ?))", t, t)
    return out


def story_ratio(col, days, s: list):
    """学習の日 s の 01 の答えのうち、難しい・もう一度の割合(%)。答えが無ければ None"""
    if not s:
        return None
    rows = deck_rows(col)
    want = set(s)
    lo = board.day_end_ms(min(s) - dt.timedelta(days=1), days.rollover)
    hi = board.day_end_ms(max(s), days.rollover)
    n = hard = 0
    for rid, ease, did, odid in col.db.all("select r.id, r.ease, c.did, c.odid from revlog r join cards c on c.id = r.cid "
                                           "where r.id >= ? and r.id < ? and r.ease between 1 and 4", lo, hi):
        day = (dt.datetime.fromtimestamp(rid / 1000) - dt.timedelta(hours=days.rollover)).date()
        if day in want and rows.get(odid or did) == "01":
            n += 1
            hard += ease <= 2
    return 100.0 * hard / n if n else None


def leftover_now(state_path: str = None):
    """やり残しの話の数 = 一番新しく入れた週の leftover_eps(story_put が入れる時に、前の週までの話で行 01 に
    新規が残っている数を書く)。まだ一度も入れていなければ None(=「わからない」)。2026-12-09 の総点検で、
    いつも None だったのを story_state.json から読む形に"""
    import publish
    import story_make
    weeks = publish.read_json(state_path or story_make.STATE_PATH, {}).get("weeks") or {}
    put = [(w.get("put_at", ""), w.get("leftover_eps")) for w in weeks.values()
           if isinstance(w, dict) and w.get("put_at") and isinstance(w.get("leftover_eps"), int)]
    return max(put)[1] if put else None


def weekly_report(col, report_day: dt.date, until: dt.date, rr: dict, plan_rules: dict, state_path: str):
    """(報告の文, 数)。Anki には書かない"""
    days = days_from_col(col, report_day - dt.timedelta(days=1), WEEK_SPAN, plan_rules)
    start = report_day - dt.timedelta(days=WEEK_SPAN)
    last = min(report_day - dt.timedelta(days=1), until)
    main = [d for d in (start + dt.timedelta(days=i) for i in range(WEEK_SPAN)) if d <= last and planned(days, d)]
    nums = week_numbers(days, report_day, until,
                        write3=write3_days(col, days, main),
                        learned=learned_count(col, start, last, days.rollover, rr) if last >= start else 0,
                        pick=pick_info(col, state_path, start, last, days.rollover))
    return week_text(nums, proposal_dates(rr, report_day)), nums


def proposal_report(col, today: dt.date, rr: dict, plan_rules: dict) -> tuple:
    """(提案の 1 行, 今日が提案の朝か, 行ごとの答え, 数)"""
    days = days_from_col(col, today - dt.timedelta(days=1), PROPOSAL_SPAN, plan_rules)
    s = study_days(days, today, rr["見る学習の日"])
    f = facts(days, today, rr, backlog=backlog_now(col, rr), story_ratio=story_ratio(col, days, s),
              leftover=leftover_now())
    return proposal_text(rr, f), is_proposal_morning(days, today, rr), evaluate(rr, f), f


def write_text(path: str, text: str) -> None:
    data = (text + "\n").encode("utf-8")
    with open(path + ".tmp", "wb") as f:
        f.write(data)
    os.replace(path + ".tmp", path)


# ---- 予定カード・判断・_Coach へのつなぎ(DESIGN.md の「S5 のつなぎ」) ----

REPORT_LINE = "週の報告ができました(Web ツールの予定の画面で読めます)"
REPORT_FAIL_LINE = "週の報告が作れませんでした(記録に残しました)"


def report_paths(data_dir: str, day: dt.date) -> tuple:
    base = os.path.join(data_dir, f"report_{day.isoformat()}")
    return base + ".json", base + ".txt"


def is_report_morning(rr: dict, today: dt.date) -> bool:
    """報告の日(月曜 + 5 日)の朝で、表の「週の報告の最初の日」より前でない"""
    return today >= dt.date.fromisoformat(rr["週の報告の最初の日"]) and report_day_of(today) == today


def report_json(nums: dict, text: str, next_proposal, made_at: str) -> dict:
    """Web の予定の画面が読む形(_Coach の report。形は DESIGN.md の「S5 のつなぎ」)"""
    n = nums

    def val(x, unit):
        return "—" if x is None else f"{x} {unit}"
    lines = text.split("\n")
    return {
        "day": n["報告の日"].isoformat(),
        "heading": lines[0],
        "stats": [
            {"label": "今週", "value": f"{n['やった日']}/{n['予定の日']} 日"},
            {"label": "自動の休み", "value": f"{n['自動の休み']} 日"},
            {"label": "1 日の合計(中央)", "value": "—" if n["中央の分"] is None else n_min(n["中央の分"])},
            {"label": "1 日の合計(最大)", "value": "—" if n["最大の分"] is None else n_min(n["最大の分"])},
            {"label": "昼の声", "value": f"{n['昼の声']} 日"},
            {"label": "夜の 3 文", "value": val(n["夜の 3 文"], "日")},
            {"label": "覚えたカード", "value": val(n["覚えた"], "枚")},
        ],
        "rows": {"head": ["行", "枚", "分"],
                 "body": [[h, v["枚"], round(v["分"], 1)] for h, v in n["行"].items() if h != "00"]},
        "lines": lines[1:],
        "next_proposal": next_proposal.isoformat() if next_proposal else None,
        "made_at": made_at,
    }


def write_json_file(path: str, data) -> None:
    raw = json.dumps(data, ensure_ascii=False, indent=1).encode("utf-8")
    with open(path + ".tmp", "wb") as f:
        f.write(raw)
    os.replace(path + ".tmp", path)


def ensure_week_report(col, today: dt.date, until: dt.date, rr: dict, plan_rules: dict, *, save: bool,
                       data_dir: str, state_path: str) -> dict:
    """今日の報告。save なら一度だけ作ってファイルに置き、あればそれを読む(12:00 の回は作り直さない)"""
    jpath, tpath = report_paths(data_dir, today)
    if save and os.path.exists(jpath):
        with open(jpath, encoding="utf-8") as f:
            return json.load(f)
    text, nums = weekly_report(col, today, until, rr, plan_rules, state_path)
    ys_line = yardstick_line(os.path.join(data_dir, "answers.json"))
    if ys_line:
        text += "\n" + ys_line
    data = report_json(nums, text, proposal_dates(rr, today), dt.datetime.now().astimezone().isoformat(timespec="seconds"))
    if save:
        os.makedirs(data_dir, exist_ok=True)
        write_text(tpath, text)
        write_json_file(jpath, data)  # json が「できた」の印なので最後に
    return data


def choices_for(rr: dict, who: str) -> list:
    table = {k: v for k, v in rr["判断の選択肢"].items() if isinstance(v, list)}
    for k in sorted(table, key=len, reverse=True):
        if who.startswith(k):
            return list(table[k])
    return ["わかりました"]


def proposal_decision(rr: dict, rule: dict, f: dict, today: dt.date) -> dict:
    """2 週の提案を、予定と判断の画面の判断 1 件にする(id は日付から = 同じ朝に二重に足さない)"""
    text = proposal_text(rr, f)
    dec = {"id": f"proposal-{today.isoformat()}",
           "asked_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
           "question": "2 週の提案:" + proposal_what(rule, f),
           "detail": f"{text}。この行は PC が量の設定を書きません。答えは次の会話で Claude が読みます。",
           "choices": choices_for(rr, rule["誰が"]), "allow_note": True,
           # Claude が読む提案は、答えが無いか Claude が読み終えたら 14 日で一覧から外す(publish.all_decisions。2026-12-09 の総点検)
           "closes_after_days": 14}
    try:  # S7:表 deck_limits.json のつまみに当たる行は、答えで PC が次の朝に書く(deck_knobs.py)
        import deck_knobs
        knob = deck_knobs.knob_for_rule(rr, rule, f, today)
    except Exception as e:  # noqa: BLE001 — つまみの表が読めなくても提案は出す(Claude への判断のまま)
        common.log(f"2 週の提案:つまみの表が読めません(Claude への判断のまま): {e!r}")
        knob = None
    if knob:
        table = {k: v for k, v in rr["判断の選択肢"].items() if isinstance(v, list)}
        dec["choices"] = list(table["自動" if knob["自動"] else "提案"])
        when = (f"答えが無くても次の朝 4:30 に PC が書きます(下げる向き・{knob['回']} 回目の提案)。"
                f"「{dec['choices'][-1]}」なら書きません。" if knob["自動"] else
                f"「{dec['choices'][0]}」が届いた次の朝 4:30(まだ学んでいない時)に PC が書きます。")
        dec["detail"] = f"{text}。{knob['見込み']}。{when}書いた後に「戻しますか」を出します。答えが無いまま {knob['閉じるまでの日']} 日で閉じます(変えません)。"
        dec["knob"] = knob
    return dec


YARDSTICK_PREFIX = "yardstick-"


def yardstick_day(rr: dict, plan_rules: dict, year: int, month: int):
    """その月の外の物差しの日 = 表の「月の日」から見て最初の学習の予定の日(その月の中。無ければ None)"""
    ys = rr.get("外の物差し")
    if not ys or f"{year}-{month:02d}" < ys.get("最初の月", ""):
        return None
    d = dt.date(year, month, int(ys["月の日"]))
    while d.month == month:
        if board.planned_min(plan_rules, d) > 0:
            return d
        d += dt.timedelta(days=1)
    return None


def yardstick_decision(rr: dict, today: dt.date) -> dict:
    ys = rr["外の物差し"]
    return {"id": f"{YARDSTICK_PREFIX}{today:%Y-%m}",
            "asked_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
            "question": f"{today.month} 月の外の物差し:{ys['問']}を解いたら、点を一言に入れてください",
            "detail": f"一言の書き方:{ys['点の書き方']}。3 回の線で見て、1 回の上下では何も変えません。",
            "choices": ["解いた(点は一言に)", "今月は休む"], "allow_note": True,
            "closes_after_days": int(ys.get("閉じる日数", 14))}


def yardstick_scores(answers_path: str) -> list:
    """外の物差しの答えの点 [(月, 一言)](古い順)。答えは answers.json(Web で押した物の写し)"""
    try:
        with open(answers_path, encoding="utf-8") as f:
            answers = json.load(f)
    except (OSError, ValueError):
        return []
    out = [(str(a["id"])[len(YARDSTICK_PREFIX):], str(a.get("note", "")).strip()) for a in answers
           if isinstance(a, dict) and str(a.get("id", "")).startswith(YARDSTICK_PREFIX) and a.get("note")]
    return sorted(out)


def yardstick_line(answers_path: str):
    """週の報告の 1 行(点がまだ無ければ None)。直近 3 回を並べる"""
    sc = yardstick_scores(answers_path)
    if not sc:
        return None
    return "外の物差し:" + " → ".join(f"{m[5:].lstrip('0')}月 {note}" for m, note in sc[-3:])


def add_decision(path: str, dec: dict) -> bool:
    """decisions.json に足す(同じ id があれば足さない)。足したら True"""
    try:
        with open(path, encoding="utf-8") as f:
            cur = json.load(f)
    except FileNotFoundError:
        cur = []
    if not isinstance(cur, list):
        raise common.CoachStop("decisions.json が並びの形でない(足していない)")
    if any(isinstance(d, dict) and d.get("id") == dec["id"] for d in cur):
        return False
    write_json_file(path, cur + [dec])
    return True


def maybe_proposal_morning(rr: dict, today: dt.date) -> bool:
    """提案の予定の日から 7 日以内か(それより後は数えない。数えは重いので、明らかに違う朝は先に外す)"""
    first = dt.date.fromisoformat(rr["提案の最初の日"])
    if today < first:
        return False
    s = first + dt.timedelta(days=rr["提案の間隔の日"] * ((today - first).days // rr["提案の間隔の日"]))
    return (today - s).days < 7


def board_lines(col, today: dt.date, *, save: bool, data_dir: str = None, decisions_path: str = None,
                state_path: str = None) -> list:
    """予定カードの下の段に足す行(報告の朝・提案の朝・毎朝の「表示だけ」の決まり)。save = 本物の --apply(ファイルと判断を書く)。
    思わぬ誤りでも board を止めない(1 行で知らせて記録に残す)"""
    data_dir = data_dir or common.DATA_DIR
    # 週の報告の判断は持ち主の別のファイル(Claude の decisions.json と書く時に重ならない。2026-12-08 の完了の点検)
    decisions_path = decisions_path or os.path.join(data_dir, "decisions_report.json")
    state_path = state_path or os.path.join(data_dir, "today_pick.json")
    out = []
    try:
        rr, plan_rules = load_rules(), board.load_rules()
    except Exception:  # noqa: BLE001
        import traceback
        common.log("週の報告の表が読めません:\n" + traceback.format_exc())
        return [REPORT_FAIL_LINE] if report_day_of(today) == today else []
    until = min(today, board.anki_today(col)) - dt.timedelta(days=1)  # 写しで先の日を作る時、まだの日は数えない
    if is_report_morning(rr, today):
        try:
            ensure_week_report(col, today, until, rr, plan_rules, save=save, data_dir=data_dir, state_path=state_path)
            out.append(REPORT_LINE)
        except Exception:  # noqa: BLE001
            import traceback
            common.log("週の報告が作れませんでした:\n" + traceback.format_exc())
            out.append(REPORT_FAIL_LINE)
    try:
        if yardstick_day(rr, plan_rules, today.year, today.month) == today:
            ys = rr["外の物差し"]
            out.append(f"外の物差し:{ys['問']}。点は予定と判断の画面の判断に一言で")
            if save and add_decision(decisions_path, yardstick_decision(rr, today)):
                common.log(f"外の物差しの判断を足しました: {YARDSTICK_PREFIX}{today:%Y-%m}")
    except Exception:  # noqa: BLE001
        import traceback
        common.log("外の物差しの 1 行が作れませんでした:\n" + traceback.format_exc())
    if col is not None and any(is_display_only(r) for r in rr["決まり"]):  # col が無い = 偽物で回す試験
        try:
            days = days_from_col(col, today - dt.timedelta(days=1), PROPOSAL_SPAN, plan_rules)
            s_days = study_days(days, today, rr["見る学習の日"])
            out += display_lines(rr, facts(days, today, rr, backlog=backlog_now(col, rr),
                                           story_ratio=story_ratio(col, days, s_days), leftover=leftover_now()))
        except Exception:  # noqa: BLE001
            import traceback
            common.log("今朝の表示の決まりが見られませんでした:\n" + traceback.format_exc())
    if maybe_proposal_morning(rr, today):
        try:
            line, due, _rows, f = proposal_report(col, today, rr, plan_rules)
            rule = pick(rr, f) if due else None
            if rule is not None:
                dec = proposal_decision(rr, rule, f, today)
                if save:
                    if add_decision(decisions_path, dec):
                        common.log(f"2 週の提案を判断に足しました: {dec['id']} {dec['question']}")
                else:
                    out.append("(写し)" + line)
        except Exception:  # noqa: BLE001
            import traceback
            common.log("2 週の提案が作れませんでした:\n" + traceback.format_exc())
            out.append("2 週の提案が作れませんでした(記録に残しました)")
    return out


def main() -> None:
    if sys.stdout is not None:  # タスク スケジューラの pythonw では画面が無い(記録は coach.log へ)
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--col", help="写しのコレクション(今の回はこれだけ)")
    ap.add_argument("--week-of", help="この日を含む週の報告(YYYY-MM-DD。既定は写しの今日)")
    ap.add_argument("--propose-on", help="この朝の 2 週の提案を出す(YYYY-MM-DD)")
    ap.add_argument("--state", default=os.path.join(common.DATA_DIR, "today_pick.json"), help="今日の 1 本の記録(読むだけ)")
    ap.add_argument("--out-dir", default=common.DATA_DIR)
    args = ap.parse_args()
    if not args.col:
        common.fail("今の回は写し(--col)だけです。本物につなぐのは DESIGN の S5 のつなぐ案の後")
    from anki.collection import Collection
    col = Collection(args.col)
    try:
        rr, plan_rules = load_rules(), board.load_rules()
        today = board.anki_today(col)
        if args.propose_on:
            day = dt.date.fromisoformat(args.propose_on)
            if day > today:
                raise common.CoachStop(f"{day} はまだ来ていない朝です(写しの今日は {today})")
            line, due, rows, f = proposal_report(col, day, rr, plan_rules)
            print(f"{md(day)}の朝 ・ 提案の朝か: {'はい' if due else 'いいえ'} ・ 学習の日 {f['学習の日の数']} 日を見た"
                  "(溜まりは写しの今の数)")
            for rule, hit in rows:
                mark = {True: "当たり", False: "外れ", None: "わからない"}[hit]
                print(f"  {rule['行']:>4} {mark}  {rule['見る数']}")
            print(line)
            return
        week_of = dt.date.fromisoformat(args.week_of) if args.week_of else today
        rday = report_day_of(week_of)
        text, _nums = weekly_report(col, rday, today - dt.timedelta(days=1), rr, plan_rules, args.state)
        print(text)
        os.makedirs(args.out_dir, exist_ok=True)
        path = os.path.join(args.out_dir, f"report_{rday.isoformat()}.txt")
        write_text(path, text)
        print(f"(書きました: {path})")
    except common.CoachStop as e:
        common.fail(str(e))
    finally:
        col.close(downgrade=False)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except BaseException:  # noqa: BLE001 — pythonw では画面に出ないので、記録に残してから止まる
        import traceback
        common.log("週の報告が止まりました(思わぬ誤り):\n" + traceback.format_exc())
        sys.exit(3)
