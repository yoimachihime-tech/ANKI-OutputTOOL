"""publish.py と、board.py のカレンダーの重ねの試験(偽のシート・一時の場所。本物のシートとコレクションに触らない)。

  C:\\Python314\\python.exe test_publish.py
"""
import datetime as dt
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))
import board  # noqa: E402
import common  # noqa: E402
import publish  # noqa: E402

FAILS = []


def check(name: str, ok: bool) -> None:
    print(("OK  " if ok else "NG  ") + name)
    if not ok:
        FAILS.append(name)


class FakeSheets:
    """spreadsheets() の入口だけを真似る。_Coach の A:B を 2 次元の並びで持ち、書いた範囲を記録する"""

    def __init__(self, rows=None, tabs=("添削結果",)):
        self.rows = [list(r) for r in (rows or [])]
        self.tabs = list(tabs)
        self.writes = []  # (範囲, 値)
        self.added = []

    def spreadsheets(self):
        return self

    def values(self):
        return self

    def get(self, spreadsheetId=None, range=None, fields=None):
        if fields:
            return _Exec({"sheets": [{"properties": {"title": t}} for t in self.tabs]})
        return _Exec({"values": [list(r) for r in self.rows]})

    def batchUpdate(self, spreadsheetId=None, body=None):
        if "requests" in body:
            for rq in body["requests"]:
                p = rq["addSheet"]["properties"]
                self.added.append(p)
                self.tabs.append(p["title"])
            return _Exec({})
        for d in body["data"]:
            n = int(d["range"].split("!B")[1])
            self.writes.append((d["range"], d["values"][0][0]))
            self.rows[n - 1][1:2] = [d["values"][0][0]]
        return _Exec({})

    def append(self, spreadsheetId=None, range=None, valueInputOption=None, insertDataOption=None, body=None):
        for r in body["values"]:
            self.writes.append(("append:" + r[0], r[1]))
            self.rows.append(list(r))
        return _Exec({})


class _Exec:
    def __init__(self, v):
        self.v = v

    def execute(self):
        return self.v


def _closed_ids_check(tmp: str) -> bool:
    import deck_knobs
    folder = os.path.join(tmp, "closed")
    os.makedirs(folder, exist_ok=True)
    publish.write_json(os.path.join(folder, "deck_knobs.json"),
                       {"判断": {"a": {"状態": "閉じた(答え無し)"}, "b": {"状態": "入れた"}, "c": {}}, "値": {}, "記録": []})
    return deck_knobs.closed_ids(folder) == {"a", "b"}


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    tmp = tempfile.mkdtemp()
    try:
        for name in ("DECISIONS_PATH", "ROADMAP_PATH", "ANSWERS_PATH", "CALENDAR_PATH"):
            setattr(publish, name, os.path.join(tmp, name.lower() + ".json"))
        board.CALENDAR_PATH = publish.CALENDAR_PATH
        common.LOG_PATH = os.path.join(tmp, "coach.log")  # 本物の記録に書かない(見直しの 7 番)

        # 1. タブが無ければ隠しタブで作る
        fake = FakeSheets()
        tab = publish.CoachTab(fake, "SID")
        tab.ensure()
        check("無ければ _Coach を隠しで作る", fake.added == [{"title": "_Coach", "hidden": True}])

        # 2. pull:answers は id ごとに新しい方・読んだ印を残す・壊れた行は飛ばす・calendar は日付だけ
        publish.write_json(publish.ANSWERS_PATH, [{"id": "q1", "choice": "はい", "at": "2026-12-09T07:00", "read": True}])
        fake = FakeSheets([
            ["answers", json.dumps([{"id": "q1", "choice": "はい", "at": "2026-12-09T07:00"},
                                    {"id": "q2", "choice": "いいえ", "note": "あとで", "at": "2026-12-09T07:05"},
                                    {"choice": "id が無い"}], ensure_ascii=False)],
            ["calendar", json.dumps({"2026-12-18": "休み", "x": "休み", "2026-12-22": 3}, ensure_ascii=False)],
            ["today", "{壊れた"],
        ], tabs=("_Coach",))
        n, c = publish.pull(publish.CoachTab(fake, "SID"))
        got = {a["id"]: a for a in publish.read_json(publish.ANSWERS_PATH, [])}
        check("新しい答えは 1 件(同じ時刻の q1 は数えない)", n == 1)
        check("q1 の読んだ印は残る", got["q1"].get("read") is True)
        check("q2 は読んでいない印で入る", got["q2"].get("read") is False and got["q2"]["note"] == "あとで")
        check("カレンダーは日付の形の物だけ", c == 1 and publish.read_json(publish.CALENDAR_PATH, {}) == {"2026-12-18": "休み"})
        check("pull はシートに書かない", fake.writes == [])

        # 3. write:PC の行だけ・ある行は update・無い行は末尾へ・Web の行に書かない
        before_answers = fake.rows[0][1]
        tab = publish.CoachTab(fake, "SID")
        tab.write({"today": {"board": "00 12/9水"}, "decisions": [], "published_at": "x"})
        ranges = [r for r, _v in fake.writes]
        check("today は今ある 3 行目を update", "'_Coach'!B3" in ranges)
        check("decisions・published_at は末尾に足す", "append:decisions" in ranges and "append:published_at" in ranges)
        check("answers・calendar の行は変わらない", fake.rows[0][1] == before_answers and fake.rows[1][0] == "calendar")
        try:
            tab.write({"answers": []})
            check("Web の持ち物を書こうとしたら止まる", False)
        except common.CoachStop:
            check("Web の持ち物を書こうとしたら止まる", True)

        # 4. 答えを読む:読んでいない物だけ出して印を付ける
        publish.write_json(publish.DECISIONS_PATH, [{"id": "q2", "question": "試しの問い"}])
        check("読んでいない答えは 1 件", publish.show_answers() == 1)
        check("2 回目は 0 件", publish.show_answers() == 0)

        # 4b. つまみの答え・戻しますかの答えには「PC が処理する答え」の印(見直しの 4)。ふつうの答えには付けない
        import contextlib
        import io
        publish.write_json(publish.DECISIONS_PATH, [
            {"id": "p-knob", "question": "03 の新規を上げますか", "knob": {"つまみ": "03 の新規", "向き": 1}},
            {"id": "q-plain", "question": "ふつうの問い"}])
        publish.write_json(publish.ANSWERS_PATH, [
            {"id": "p-knob", "choice": "はい", "read": False}, {"id": "undo-p-old", "choice": "戻す", "read": False},
            {"id": "q-plain", "choice": "いいえ", "read": False}])
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            publish.show_answers()
        blocks = {b.split(":")[0]: b for b in ("\n" + buf.getvalue()).split("\n- ")[1:]}
        mark = "PC が処理する答え(Claude は手で変えない)"
        check("つまみの答えに PC が処理する印", mark in blocks.get("p-knob", ""))
        check("戻しますかの答え(一覧から消えた後でも)に PC が処理する印", mark in blocks.get("undo-p-old", ""))
        check("ふつうの答えには印を付けない", "q-plain" in blocks and mark not in blocks["q-plain"])

        # 2b. 総点検(12/9):時計の遅い端末の「変える」も取る・同じキーの 2 行は合わせる・読めない行は写さない
        publish.write_json(publish.ANSWERS_PATH, [{"id": "q1", "choice": "はい", "at": "2026-12-09T07:00", "read": True}])
        publish.write_json(publish.CALENDAR_PATH, {"2026-12-18": "休み"})
        fake = FakeSheets([
            ["answers", json.dumps([{"id": "q1", "choice": "いいえ", "at": "2026-12-09T06:00"}], ensure_ascii=False)],
            ["answers", json.dumps([{"id": "q3", "choice": "はい", "at": "2026-12-09T08:00"}], ensure_ascii=False)],
            ["calendar", "{壊れた"],
        ], tabs=("_Coach",))
        n, c = publish.pull(publish.CoachTab(fake, "SID"))
        got = {a["id"]: a for a in publish.read_json(publish.ANSWERS_PATH, [])}
        check("時刻が古くても中身が違えばシートの答えを取る", got["q1"]["choice"] == "いいえ" and got["q1"]["read"] is False)
        check("同じキーの 2 行目の答えも取る", "q3" in got and n == 2)
        check("読めない calendar は手元を消さない", publish.read_json(publish.CALENDAR_PATH, {}) == {"2026-12-18": "休み"} and c == 1)
        fake = FakeSheets([["answers", "{壊れた"]], tabs=("_Coach",))
        publish.pull(publish.CoachTab(fake, "SID"))
        check("読めない answers は手元を消さない", len(publish.read_json(publish.ANSWERS_PATH, [])) == 2)
        check("帳面で処理し終えた判断(閉じた以外の状態も)を閉じた扱い", _closed_ids_check(tmp))
        check("判断の数の行を見分ける", board.is_decision_line("判断 2 件が待っています(…)")
              and board.is_decision_line("判断の一覧が読めません(…)") and not board.is_decision_line("判断力の練習"))

        # 5. board:カレンダーの重ね
        publish.write_json(publish.CALENDAR_PATH, {"2026-12-16": "休み", "2026-12-17": "短い日", "2026-12-15": "前倒し",
                                                   "2026-12-21": "知らない種類"})
        rules = board.load_rules()
        check("休みは日付の分 0", board.planned_min(rules, dt.date(2026, 12, 16)) == 0)
        check("短い日は日付の分 30", board.planned_min(rules, dt.date(2026, 12, 17)) == 30)
        check("前倒しは分を変えず前倒しの日に", board.planned_min(rules, dt.date(2026, 12, 15)) == 80
              and "2026-12-15" in rules["前倒しの日"])
        check("知らない種類は使わない", board.planned_min(rules, dt.date(2026, 12, 21)) == 80)

        class D:  # board.Days の代わり(学んだ日だけを返す)
            def __init__(self, r):
                self.rules = r

            def rest(self, day):
                return board.planned_min(self.rules, day) == 0

        d = D(rules)
        check("休みの日", board.kinds_of(d, dt.date(2026, 12, 16)) == ["休みの日"])
        check("短い日", board.kinds_of(d, dt.date(2026, 12, 17)) == ["短い日"])
        check("押した休みの前の日 = 休みの前の日(12/15 は前倒しも押した)", board.kinds_of(d, dt.date(2026, 12, 15)) == ["休みの前の日"])
        # 12/18(金)は短い日の次。短い日は休みに数えないので片付けの日ではなく、土曜の前なので休みの前の日
        check("短い日の次の日は片付けの日にならない", board.kinds_of(d, dt.date(2026, 12, 18)) == ["休みの前の日"])
        check("休みの次の日は片付けの日", board.kinds_of(D(dict(rules, **{"日付の分": {"2026-12-16": 0}})), dt.date(2026, 12, 17))
              == ["片付けの日"])

        # 6. 予定カードの判断の行
        publish.write_json(publish.DECISIONS_PATH, [{"id": "q1"}, {"id": "q2"}, {"id": "q3"}])
        publish.write_json(publish.ANSWERS_PATH, [{"id": "q1", "read": True}, {"id": "q2", "read": False}])
        lines = board.decision_lines()
        check("待ち 1 件・読んでいない答え 1 件", lines == ["判断 1 件が待っています(Web ツールの予定の画面で答えられます)",
                                                   "答え 1 件は、次の会話で Claude が読みます"])
        with open(publish.DECISIONS_PATH, "w", encoding="utf-8") as f:
            f.write('[{"id": 1}, "文字だけ"]')  # 形が崩れた一覧
        check("一覧が崩れても止まらず 1 行で知らせる", board.decision_lines() == ["判断の一覧が読めません(次の会話で Claude が直します)"])
        check("試験の記録は一時の場所へ", os.path.exists(common.LOG_PATH) and common.LOG_PATH.startswith(tmp))

        # 6a. 予定カードのリンク(2026-12-09 の頼み「00 に判断を行うページへ飛ぶリンクがない」)
        links = board.link_lines({"リンク": [{"文字": "予定と判断を開く ›", "url": "https://example.com/a?b=1&c=2"},
                                           {"文字": "http は出さない", "url": "http://example.com/"}]},
                                 {"guide_browser": "chrome"})
        check("リンクは Chrome で開く形・& は書き換え・https でない行は出さない",
              links == ['<a href="googlechromes://example.com/a?b=1&amp;c=2">予定と判断を開く ›</a>'])
        real = board.link_lines(board.load_rules(), {})
        check("本物の表に予定と判断の画面のリンクがある",
              any("yoimachihime-tech.github.io/ANKI-OutputTOOL/" in x and "予定と判断" in x for x in real))

        # 6b. S7:decisions_auto.json(量の自動)も合わせて読む・答えが無いまま閉じた判断は出さない
        folder = os.path.dirname(publish.DECISIONS_PATH)
        publish.write_json(publish.DECISIONS_PATH, [{"id": "proposal-a"}, {"id": "proposal-b"}])
        publish.write_json(os.path.join(folder, "decisions_auto.json"), [{"id": "undo-proposal-x"}, {"id": "proposal-a"}])
        publish.write_json(os.path.join(folder, "deck_knobs.json"),
                           {"判断": {"proposal-b": {"状態": "閉じた(答え無し)"}}, "値": {}, "記録": []})
        check("合わせて読み・同じ id は 1 つ・閉じた判断は出さない",
              [d["id"] for d in publish.all_decisions()] == ["proposal-a", "undo-proposal-x"])
        publish.write_json(publish.ANSWERS_PATH, [])
        check("判断の待ちは量の自動の分も数える", board.decision_lines()[0].startswith("判断 2 件が待っています"))
        for n in ("decisions_auto.json", "deck_knobs.json"):
            os.remove(os.path.join(folder, n))

        # 6c. 完了の点検:物語・週の報告は持ち主の別のファイル・知らせは 14 日で閉じる・物語の判断は PC の印
        old = (dt.date.today() - dt.timedelta(days=20)).isoformat() + "T21:00:00+09:00"
        new = dt.date.today().isoformat() + "T21:00:00+09:00"
        publish.write_json(publish.DECISIONS_PATH, [{"id": "q-claude"}])
        publish.write_json(os.path.join(folder, "decisions_story.json"), [
            {"id": "story-W51-v1", "pc": True, "asked_at": old},
            {"id": "story-W51-old-note", "asked_at": old, "closes_after_days": 14},
            {"id": "story-W51-new-note", "asked_at": new, "closes_after_days": 14},
            {"id": "story-W51-answered-note", "asked_at": old, "closes_after_days": 14},
            {"id": "story-W51-read-note", "asked_at": old, "closes_after_days": 14},
            {"id": "story-W51-pc-old", "pc": True, "asked_at": old, "closes_after_days": 14}])
        publish.write_json(os.path.join(folder, "decisions_report.json"), [{"id": "report-1"}])
        publish.write_json(publish.ANSWERS_PATH, [{"id": "story-W51-answered-note", "choice": "わかりました"},
                                                  {"id": "story-W51-read-note", "choice": "わかりました", "read": True},
                                                  {"id": "story-W51-pc-old", "choice": "入れる"}])
        ids = [d["id"] for d in publish.all_decisions()]
        check("物語・週の報告の別のファイルも合わせて読む",
              ids == ["q-claude", "story-W51-v1", "story-W51-new-note", "story-W51-answered-note", "report-1"])
        check("答えの無い古い知らせ(14 日を過ぎた)は出さない・答えた物は残す", "story-W51-old-note" not in ids)
        check("期限を過ぎて Claude が読み終えた物・PC の答えは出さない",
              "story-W51-read-note" not in ids and "story-W51-pc-old" not in ids)
        check("物語の判断(pc)は PC が使う答えの印", publish.is_pc_answer({"pc": True}, "story-W51-v1")
              and not publish.is_pc_answer({}, "q-claude"))
        import story_make
        check("物語の判断の書き先は別のファイル", os.path.basename(story_make.DECISIONS_PATH) == "decisions_story.json")
        for n in ("decisions_story.json", "decisions_report.json"):
            os.remove(os.path.join(folder, n))
        publish.write_json(publish.ANSWERS_PATH, [])

        # 6d. 済んだ判断を閉じる(2026-12-09 のユーザーの決め):Claude の一覧からだけ外す
        publish.write_json(publish.DECISIONS_PATH, [{"id": "c1"}, {"id": "c2"}])
        done, other = publish.close_decisions(["c1", "story-x"])
        check("閉じるは Claude の一覧からだけ・ほかの持ち主の id は触らない",
              done == ["c1"] and other == ["story-x"] and publish.read_json(publish.DECISIONS_PATH, []) == [{"id": "c2"}])
        week = publish.plain_week()
        check("week は表そのままの曜日の分・日付の分", set(week) == {"曜日の分", "日付の分"} and bool(week["曜日の分"]))

        # 7. push の中身:看板の記録が今日の時だけ today・published_at(見直しの一覧 8)・report・status
        check("PC の持ち物に report と status", "report" in publish.PC_KEYS and "status" in publish.PC_KEYS
              and not set(publish.PC_KEYS) & set(publish.WEB_KEYS))
        publish.write_json(publish.DECISIONS_PATH, [])
        publish.BOARD_STATE_PATH = os.path.join(tmp, "board_state.json")
        publish.REPORT_DIR = os.path.join(tmp, "reports")
        os.makedirs(publish.REPORT_DIR)
        card = {"board": "00 12/19土 休みの日 今週4/5日", "title": "12/19(土) 休みの日", "lines": [], "foot": []}
        saved_card = publish.today_from_col
        publish.today_from_col = lambda col: dict(card)
        try:
            day = dt.date(2026, 12, 19)
            v = publish.push_values(None, day)
            check("記録が一度も無い間は、予定カードの題の日付で見る(入れた直後の夜)", v["status"]["ok"] is True and "today" in v)
            v = publish.push_values(None, dt.date(2026, 12, 20))
            check("記録が無く題の日付も違う → today を書かない", v["status"]["ok"] is False and "today" not in v)
            check("→ 初回前は「作れませんでした」ではなく「まだ一度も作っていません」",
                  v["status"]["message"] == publish.BOARD_FIRST)
            publish.write_json(publish.BOARD_STATE_PATH, {"day": "2026-12-18", "at": "x"})
            v = publish.push_values(None, day)
            check("看板の記録が昨日 → today と published_at を書かない", "today" not in v and "published_at" not in v)
            check("→ status に「看板が作れませんでした」", v["status"]["ok"] is False
                  and v["status"]["message"].startswith("看板が作れませんでした") and v["status"]["day"] == "2026-12-19")
            check("→ 判断・予定・種類・報告は書く", {"decisions", "roadmap", "kinds", "report", "status"} <= set(v))
            check("→ 書く鍵は全部 PC の持ち物", set(v) <= set(publish.PC_KEYS))
            publish.write_json(publish.BOARD_STATE_PATH, {"day": "2026-12-19", "at": "x"})
            v = publish.push_values(None, day)
            check("看板の記録が今日 → today・published_at を書く", v["status"]["ok"] is True and v["today"]["board"] == card["board"]
                  and v["published_at"] == v["today"]["at"] and v["status"]["message"] == "")
            check("報告が無い時は report = null", v["report"] is None)
            publish.write_json(os.path.join(publish.REPORT_DIR, "report_2026-12-12.json"), {"day": "2026-12-12"})
            publish.write_json(os.path.join(publish.REPORT_DIR, "report_2026-12-19.json"), {"day": "2026-12-19"})
            publish.write_json(os.path.join(publish.REPORT_DIR, "report_2026-12-19.txt.json.bak"), {"day": "x"})
            check("report = 一番新しい報告", publish.push_values(None, day)["report"] == {"day": "2026-12-19"})
            with open(os.path.join(publish.REPORT_DIR, "report_2026-12-26.json"), "w", encoding="utf-8") as f:
                f.write("{壊れた")
            check("一番新しいのが壊れていたら 1 つ前", publish.push_values(None, day)["report"] == {"day": "2026-12-19"})
            with open(publish.BOARD_STATE_PATH, "w", encoding="utf-8") as f:
                f.write("{壊れた")
            check("看板の記録が壊れていたら作れなかった扱い", publish.push_values(None, day)["status"]["ok"] is False)
            fake = FakeSheets(tabs=("_Coach",))
            vv = publish.push_values(None, day)
            publish.CoachTab(fake, "SID").write(vv)
            check("失敗の日にシートへ書く行に today・published_at が無い",
                  {r[0] for r in fake.rows} == {"decisions", "roadmap", "kinds", "report", "status", "week"})
        finally:
            publish.today_from_col = saved_card
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("全部 OK" if not FAILS else f"NG {len(FAILS)} 件")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
