"""S2+S3 00 の看板と予定カード(毎朝 4:30 の回。決めは DESIGN.md の「S2+S3 00 の看板と予定カード」)。

- 看板 = 一番上のデッキ「00 …」の名前を、昨日の分と今週の日数に書き換える(デッキの名前 1 行だけ)。
- 予定カード = 00 の中の 1 枚(使い方のカードのノートを作り替える = 足す・消すは無い)。
- 日の種類と予定の行の文は表 plan_rules.json から決める(曜日の名前で場合分けしない)。
- 数えるのは count_days.count(答えた記録だけ。00 は数えない)。

既定は下見。--apply で書いて同期する。--col で写しに回す。--replay 日付 … で、その朝の看板の文だけを出す(書かない)。
"""
import argparse
import datetime as dt
import html
import json
import os
import sys
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))
import common  # noqa: E402
import count_days  # noqa: E402
import guide_card  # noqa: E402
import make_signal_cards as sig  # noqa: E402

RULES_PATH = os.path.join(HERE, "plan_rules.json")
PICK_PATH = os.path.join(common.DATA_DIR, "today_pick.json")
WEEK = "月火水木金土日"
SPAN = 21  # 先週の分(月曜の朝に 11 日前まで)と、1 枚あたりの秒(学習の日 10 日)が入る長さ
LINK_TEXT = "使い方 ›"
PRESS = "読んだら、ボタンは押さずに戻ってください(押しても次の朝に元に戻ります)。"


CALENDAR_PATH = os.path.join(common.DATA_DIR, "calendar.json")  # Web ツールの予定の画面で押した日(publish.py --pull が写す)


def load_rules() -> dict:
    """表に、Web のカレンダーで押した日を重ねる(日付の分・前倒しの日)。種類の意味は表の「カレンダーの種類」"""
    with open(RULES_PATH, encoding="utf-8") as f:
        rules = json.load(f)
    try:
        with open(CALENDAR_PATH, encoding="utf-8") as f:
            cal = json.load(f) or {}
    except (OSError, ValueError):
        cal = {}
    kinds = {k["name"]: k for k in rules.get("カレンダーの種類", [])}
    over = dict(rules.get("日付の分") or {})
    ahead = set()
    for day, name in cal.items():
        k = kinds.get(name)
        if k is None:
            continue  # 知らない種類は使わない(表に無い物で予定を変えない)
        if k.get("minutes") is None:
            ahead.add(day)
        else:
            over[day] = int(k["minutes"])
    rules["日付の分"], rules["前倒しの日"] = over, ahead
    return rules


def planned_min(rules: dict, day: dt.date) -> int:
    over = rules.get("日付の分") or {}
    if day.isoformat() in over:
        return int(over[day.isoformat()])
    return int(rules["曜日の分"][WEEK[day.weekday()]])


def md(day: dt.date) -> str:
    return f"{day.month}/{day.day}{WEEK[day.weekday()]}"


class Days:
    """count_days の数えを日付で引く形にした物(today の朝から見た過去)"""

    def __init__(self, col, today: dt.date, rules: dict):
        res = count_days.count(col, today=today - dt.timedelta(days=1), span=SPAN)
        self.by = {d["日"]: d for d in res["日"]}
        self.rules = rules
        self.rollover = res["切り替え時"]

    def get(self, day: dt.date) -> dict:
        return self.by.get(day.isoformat(), {"学習": False, "枚": 0, "分": 0, "行": {}})

    def rest(self, day: dt.date) -> bool:
        """休み = 予定の休み、または答えが 0 枚の日(自動の休み)"""
        return planned_min(self.rules, day) == 0 or not self.get(day)["学習"]

    def week(self, monday: dt.date, until: dt.date) -> tuple:
        """monday から until(含む)までの、学習の予定の日の数 b と、そのうち答えた日の数 a"""
        a = b = 0
        d = monday
        while d <= until:
            if planned_min(self.rules, d) > 0:
                b += 1
                a += 1 if self.get(d)["学習"] else 0
            d += dt.timedelta(days=1)
        return a, b


def row_dids(col, head: str) -> list:
    return [d.id for d in col.decks.all_names_and_ids() if d.name.split("::")[0].startswith(head + " ")]


def row_first_card_ms(col, head: str):
    dids = row_dids(col, head)
    if not dids:
        return None
    q = ",".join(str(i) for i in dids)
    return col.db.scalar(f"select min(id) from cards where did in ({q}) or odid in ({q})")


def day_end_ms(day: dt.date, rollover: int) -> int:
    return int(dt.datetime.combine(day + dt.timedelta(days=1), dt.time(rollover)).timestamp() * 1000)


def done_mark(col, days: Days, day: dt.date) -> str:
    """○ = その日に 02 と 01 の両方で答えた。その日にまだカードが無かった行は求めない"""
    rows = days.get(day)["行"]
    if not days.get(day)["学習"]:
        return ""
    for head in ("01", "02"):
        first = row_first_card_ms(col, head)
        if first is None or first >= day_end_ms(day, days.rollover):
            continue
        if rows.get(head, {}).get("枚", 0) == 0:
            return ""
    return "○"


def kinds_of(days: Days, today: dt.date) -> list:
    """今日の日の種類(先が主)。片付けと休みの前の両方なら 2 つ"""
    rules = days.rules
    if planned_min(rules, today) == 0:
        return ["休みの日"]
    if planned_min(rules, today) < max(int(v) for v in rules["曜日の分"].values()):
        return ["短い日"]  # Web のカレンダーで「短い日」を押した日など(分が目安より少ない日)
    out = []
    if days.rest(today - dt.timedelta(days=1)):
        out.append("片付けの日")
    if planned_min(rules, today + dt.timedelta(days=1)) == 0 or today.isoformat() in rules.get("前倒しの日", ()):
        out.append("休みの前の日")
    return out or ["ふつうの日"]


def board_name(col, days: Days, today: dt.date) -> str:
    y = today - dt.timedelta(days=1)
    monday = today - dt.timedelta(days=today.weekday())
    a, b = days.week(monday, y)
    kinds = kinds_of(days, today)
    if b == 0:  # 週の頭(今週の学習の予定がまだ無い)= 先週を出す
        la, lb = days.week(monday - dt.timedelta(days=7), monday - dt.timedelta(days=1))
        return f"00 {md(today)} {kinds[0]} 先週{la}/{lb}日"
    mark = done_mark(col, days, y)
    if kinds[0] == "休みの日":
        return f"00 {md(today)} 休みの日 今週{a}/{b}日{mark}"
    yd = days.get(y)
    if yd["学習"]:
        return f"00 {md(today)} 昨日{int(round(yd['分']))}分{mark} 今週{a}/{b}日"
    return f"00 {md(today)} 昨日 休み 今週{a}/{b}日"


def sec_per_card(days: Days, today: dt.date, heads: tuple) -> float:
    """行 heads の、直近の学習の日 N 日の 1 枚あたりの秒(無ければ 20 秒)"""
    n = days.rules["秒を数える学習の日"]
    cards = mins = 0.0
    d = today - dt.timedelta(days=1)
    seen = 0
    while seen < n and d >= today - dt.timedelta(days=SPAN):
        x = days.get(d)
        if x["学習"]:
            seen += 1
            for h in heads:
                cards += x["行"].get(h, {}).get("枚", 0)
                mins += x["行"].get(h, {}).get("分", 0)
        d -= dt.timedelta(days=1)
    return mins * 60 / cards if cards else 20.0


def due_counts(col) -> dict:
    """行ごとの今日の (新規, 学習中, 復習)。Anki の上限を通した数"""
    out = {}
    for node in col.sched.deck_due_tree().children:
        head = node.name[:2]
        if head.isdigit() and node.name[2:3] == " ":
            out[head] = (node.new_count, node.learn_count, node.review_count)
    return out


def ahead_info(col, days: Days, today: dt.date) -> tuple:
    """休みの前の日の「先の復習」:(日数 N, 04 の古いカードの枚数, 分)"""
    rules = days.rules
    n = 0
    d = today + dt.timedelta(days=1)
    while planned_min(rules, d) == 0 and n < rules["前倒しの上限日"]:
        n += 1
        d += dt.timedelta(days=1)
    if n == 0 and today.isoformat() in rules.get("前倒しの日", ()):
        n = rules.get("前倒しの日数(休みが無い時)", 2)  # カレンダーで「前倒し」を押した日で、先に休みが無い時
    dids = row_dids(col, "04")
    if not n or not dids:
        return n, 0, 0
    q = ",".join(str(i) for i in dids)
    t = col.sched.today
    cnt = col.db.scalar(f"select count() from cards where did in ({q}) and queue = 2 and due > ? and due <= ? and ivl >= ?",
                        t, t + n, rules["古いカードの倍"] * n)
    return n, cnt, int(round(cnt * sec_per_card(days, today, ("04",)) / 60))


def carry_info(col, days: Days, today: dt.date) -> tuple:
    """休みの日:(次の学習の日, その前の日までに期日が来る 01〜04 の復習)"""
    gap = 1
    while planned_min(days.rules, today + dt.timedelta(days=gap)) == 0 and gap < 14:
        gap += 1
    nxt = today + dt.timedelta(days=gap)
    dids = [i for h in ("01", "02", "03", "04") for i in row_dids(col, h)]
    if not dids:
        return nxt, 0
    q = ",".join(str(i) for i in dids)
    cnt = col.db.scalar(f"select count() from cards where did in ({q}) and queue = 2 and due <= ?",
                        col.sched.today + gap - 1)
    return nxt, cnt


def pick_title() -> str:
    try:
        with open(PICK_PATH, encoding="utf-8") as f:
            cur = (json.load(f) or {}).get("current") or {}
    except (OSError, ValueError):
        return ""
    return f"({cur['title']})" if cur.get("title") else ""


def write3_mark(col, day: dt.date, rollover: int) -> str:
    """05 の「書く:今日の 3 文」を、その日に 難しい・正解・簡単 で押したか"""
    nid = col.db.scalar("select id from notes where guid = ?", sig.guid_for("write3"))
    if nid is None:
        return "なし"
    start = day_end_ms(day - dt.timedelta(days=1), rollover)
    hit = col.db.scalar("select count() from revlog r join cards c on c.id = r.cid where c.nid = ? "
                        "and r.id >= ? and r.id < ? and r.ease >= 2", nid, start, day_end_ms(day, rollover))
    return "○" if hit else "なし"


def knob_lines(today: dt.date) -> list:
    """S7:量の自動で変えた・戻した知らせ(書いた日から表の日数)。帳面が読めなくても看板と予定カードは止めない"""
    try:
        import deck_knobs
        return deck_knobs.board_lines(today)
    except Exception as e:  # noqa: BLE001
        common.log(f"量の自動の知らせが読めません: {e!r}")
        return []


def decision_lines() -> list:
    """判断の待ちと、Claude がまだ読んでいない答えの数(中身は Web ツールの予定の画面に出す)"""
    try:  # 一覧が壊れていても、朝の看板と予定カードは止めない(見直しの 1 番)
        import publish
        asked = [d.get("id") for d in publish.all_decisions()]
        answers = {a.get("id"): a for a in publish.read_json(publish.ANSWERS_PATH, [])}
        waiting = sum(1 for i in asked if i not in answers)
        unread = sum(1 for a in answers.values() if not a.get("read"))
    except Exception as e:  # noqa: BLE001
        common.log(f"判断の一覧が読めません: {e!r}")
        return ["判断の一覧が読めません(次の会話で Claude が直します)"]
    out = []
    if waiting:
        out.append(f"判断 {waiting} 件が待っています(Web ツールの予定の画面で答えられます)")
    if unread:
        out.append(f"答え {unread} 件は、次の会話で Claude が読みます")
    return out


DECISION_LINE_HEADS = ("判断 ", "答え ", "判断の一覧が読めません")


def is_decision_line(text: str) -> bool:
    """decision_lines が出した行か(publish が Web の ① から外す。数は Web の ② が今の物を出すため)"""
    return text.startswith(DECISION_LINE_HEADS) and ("件" in text or "読めません" in text)


def link_lines(rules: dict, cfg: dict) -> list:
    """予定カードの下の段のリンク(表 plan_rules.json の「リンク」= 1 行 1 つ。次のリンクも表に足すだけ)。
    開くアプリは使い方のリンクと同じ(config の guide_browser)。https でない行は出さない"""
    out = []
    for r in rules.get("リンク") or []:
        url, text = (r or {}).get("url") or "", (r or {}).get("文字") or ""
        if url.startswith("https://") and text:
            href = html.escape(guide_card.open_in(url, cfg), quote=True)
            out.append(f'<a href="{href}">{html.escape(text)}</a>')
    return out


def card_fields(col, days: Days, today: dt.date, cfg: dict, extra: list = ()) -> list:
    rules = days.rules
    kinds = kinds_of(days, today)
    lines = list(rules["日の種類"][kinds[0]])
    if len(kinds) > 1:
        lines += [x for x in rules["日の種類"][kinds[1]] if x[0] == rules["重ねる時の字"]]
    due = due_counts(col)
    have = {h for h in ("01", "02", "03", "04", "05") if row_first_card_ms(col, h) is not None}
    vals = {"pick": pick_title()}
    if "片付けの日" in kinds:
        n = sum(due.get(h, (0, 0, 0))[2] for h in ("03", "04"))
        vals["review_n"], vals["review_min"] = n, int(round(n * sec_per_card(days, today, ("03", "04")) / 60))
    if "休みの前の日" in kinds:
        vals["ahead_days"], vals["ahead_n"], vals["ahead_min"] = ahead_info(col, days, today)
    if "休みの日" in kinds:
        nxt, vals["carry_n"] = carry_info(col, days, today)
        vals["next_day"] = f"{nxt.month}/{nxt.day}({WEEK[nxt.weekday()]})"
    out = []
    for when, head, text in lines:
        if head and head not in have:
            continue
        keys = [k for k in vals if "{" + k + "}" in text]
        # 出さないのは枚数(名前が _n で終わる値)が 0 の行だけ。分は 1〜2 枚だと 0 に丸まるので見ない(見直しの一覧 1)
        if any(k.endswith("_n") and vals[k] == 0 for k in keys):
            continue
        s = html.escape(text.format(**{k: vals.get(k, "") for k in ("pick", "review_n", "review_min", "ahead_days",
                                                                    "ahead_n", "ahead_min", "next_day", "carry_n")}))
        out.append(f"<b>{html.escape(when)}</b> {s}" if when else s)
    y = today - dt.timedelta(days=1)
    monday = today - dt.timedelta(days=today.weekday())
    a, b = days.week(monday, y)
    yd = days.get(y)
    foot = []
    if b == 0:
        la, lb = days.week(monday - dt.timedelta(days=7), monday - dt.timedelta(days=1))
        foot.append(f"先週 {la}/{lb} 日")
    if yd["学習"]:
        foot.append(f"昨日 {int(round(yd['分']))} 分 {done_mark(col, days, y)}".rstrip()
                    + ("" if b == 0 else f" 今週 {a}/{b} 日"))
    elif planned_min(rules, y) > 0:
        foot.append("昨日は休みに数えました(答えが 0 枚)" + ("" if b == 0 else f" 今週 {a}/{b} 日"))
    elif b:
        foot.append(f"今週 {a}/{b} 日")
    if planned_min(rules, y) > 0:
        voice = "○" if yd["行"].get("02", {}).get("枚", 0) else "なし"
        foot.append(f"昼の声 {voice} 夜の 3 文 {write3_mark(col, y, days.rollover)}")
    foot += list(extra)  # 週の報告・2 週の提案(report.board_lines。報告の朝・提案の朝だけ)
    foot += knob_lines(today)
    foot += decision_lines()
    body = "<br>".join(out) + "<hr>" + "<br>".join([html.escape(x) for x in foot] + link_lines(rules, cfg))
    title = f"{today.month}/{today.day}({WEEK[today.weekday()]}) {' ・ '.join(kinds)}"
    url = guide_card.guide_link(cfg)
    out = [html.escape(title), body, html.escape(url, quote=True), html.escape(LINK_TEXT), html.escape(PRESS)]
    # Anki はノートを保存する時に NFC にそろえる。そろえずに比べると、NFD の題で毎朝「まだ残っている」で止まる(見直しの一覧 2)
    return [unicodedata.normalize("NFC", x) for x in out]


def report_lines(col, today: dt.date, save: bool) -> list:
    """週の報告と 2 週の提案の行(DESIGN.md の「S5 のつなぎ」)。どんな誤りでも看板と予定カードは止めない"""
    try:
        import report
        return report.board_lines(col, today, save=save)
    except Exception as e:  # noqa: BLE001
        common.log(f"週の報告のつなぎが止まりました: {e!r}")
        return []


BOARD_STATE_PATH = os.path.join(common.DATA_DIR, "board_state.json")  # publish --push が見る(見直しの一覧 8)


def write_state(today: dt.date, result: str) -> None:
    """本物の --apply で終わりまで通った印(今日の看板と予定カードが今の物になった)"""
    data = json.dumps({"day": today.isoformat(), "at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
                       "result": result}, ensure_ascii=False).encode("utf-8")
    with open(BOARD_STATE_PATH + ".tmp", "wb") as f:
        f.write(data)
    os.replace(BOARD_STATE_PATH + ".tmp", BOARD_STATE_PATH)


def plan(col, cfg, today: dt.date, save: bool = False):
    """(did, 今の名前, 新しい名前, ノート id, 書き換える欄 or None, 新規に戻すカード id の列)"""
    rules = load_rules()
    did, name = common.row_deck(col, "00")
    days = Days(col, today, rules)
    new_name = board_name(col, days, today)
    nid = col.db.scalar("select id from notes where guid = ?", guide_card.guid())
    if nid is None:
        raise common.CoachStop("予定カードのノート(使い方のカード)が無い: guide_card.py --apply を先に")
    note = col.get_note(nid)
    if note.note_type()["name"] != sig.MODEL:
        raise common.CoachStop(f"予定カードの型が {sig.MODEL} でない")
    fields = card_fields(col, days, today, cfg, report_lines(col, today, save))
    edit = fields if note.fields != fields else None
    reset = col.db.list("select id from cards where nid = ? and type != 0", nid)
    wrong_deck = col.db.list("select id from cards where nid = ? and did != ?", nid, did)
    if wrong_deck:
        raise common.CoachStop("予定カードが 00 の外にある(手で戻してください)")
    return did, name, new_name, nid, edit, reset


def anki_today(col) -> dt.date:
    rollover = int(col.get_config("rollover", 4) or 4)
    return (dt.datetime.now() - dt.timedelta(hours=rollover)).date()


def main() -> None:
    if sys.stdout is not None:  # タスク スケジューラの pythonw では画面が無い(記録は coach.log へ)
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--col")
    ap.add_argument("--today", help="試し用:この日の朝として作る(YYYY-MM-DD。--col の時だけ)")
    ap.add_argument("--replay", nargs="*", help="試し用:その朝の看板の文だけを出す(書かない。--col の時だけ)")
    args = ap.parse_args()
    if (args.today or args.replay is not None) and not args.col:
        common.fail("--today と --replay は写し(--col)の時だけ")
    import tts_core
    cfg = tts_core.load_config()
    if args.col:
        from anki.collection import Collection
        col, auth = Collection(args.col), None
    else:
        auth = common.load_auth()
        col = common.open_col()
    dst = None
    try:
        if args.replay is not None:
            rules = load_rules()
            for s in args.replay:
                day = dt.date.fromisoformat(s)
                print(s, board_name(col, Days(col, day, rules), day))
            return
        if auth:
            col, _ = common.sync(col, auth)
            res = count_days.count(col)  # 週の報告(S5)が読む直近 14 日も、この回で書いておく
            data = json.dumps(res, ensure_ascii=False, indent=1).encode("utf-8")
            with open(count_days.OUT_PATH + ".tmp", "wb") as f:
                f.write(data)
            os.replace(count_days.OUT_PATH + ".tmp", count_days.OUT_PATH)
        today = dt.date.fromisoformat(args.today) if args.today else anki_today(col)
        save = bool(args.apply and not args.col)  # 報告のファイルと判断を書くのは本物の --apply だけ
        did, name, new_name, nid, fields, reset = plan(col, cfg, today, save)
        if name != new_name:
            common.log(f"看板: 「{name}」→「{new_name}」")
        if fields:
            common.log("予定カード: " + html.unescape(fields[0]) + " / "
                       + html.unescape(fields[1].replace("<br>", " / ").replace("<hr>", " // ").replace("<b>", "").replace("</b>", "")))
        if reset:
            common.log(f"新規に戻す: 予定カード {len(reset)} 枚(ボタンが押されていた)")
        if name == new_name and not fields and not reset:
            common.log("看板と予定カード: 変える物はありません")
            if save:
                write_state(today, "変える物なし")
            return
        if not args.apply:
            common.log("下見だけです(--apply で書きます)")
            return
        before = (col.card_count(), col.note_count(), col.db.scalar("select scm from col"))
        if auth:
            col, dst = common.backup(col, "before_board")
        try:
            if name != new_name:
                col.decks.rename(did, new_name)
            if fields:
                note = col.get_note(nid)
                for i, v in enumerate(fields):
                    note.fields[i] = v
                col.update_note(note)
            if reset:
                col.sched.schedule_cards_as_new(reset, restore_position=False, reset_counts=False)
            after = (col.card_count(), col.note_count(), col.db.scalar("select scm from col"))
            problems = []
            if after != before:
                problems.append(f"数(カード・ノート・全同期の印)が {before} のはずが {after}")
            _d, name2, new2, _n, fields2, reset2 = plan(col, cfg, today, save)
            if name2 != new2 or fields2 or reset2:
                problems.append("まだ変えていない物が残っている")
            if problems:
                raise common.CoachStop("確かめで食い違い(送っていない): " + " / ".join(problems))
        except BaseException:
            if dst:
                col.close(downgrade=False)
                import tidy_cards
                tidy_cards.restore(dst)
                col = common.open_col()
            raise
        if auth:
            try:
                col, _ = common.sync(col, auth)
            except BaseException as e:
                col.close(downgrade=False)
                import tidy_cards
                tidy_cards.restore(dst)
                col = common.open_col()
                raise common.CoachStop(f"同期に失敗したので、書く前の写しへ戻しました(送っていない): {e}")
            left = common.unsent(col)
            if left:
                raise common.CoachStop(f"送っていない行が {left} 残った(看板・予定カード)")
        common.log("看板と予定カードを書きました" + ("・AnkiWeb へ送りました" if auth else ""))
        if save:
            write_state(today, "書きました")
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
        common.log("止まりました(思わぬ誤り):\n" + traceback.format_exc())
        sys.exit(3)
