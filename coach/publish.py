"""Web ツールの「予定と判断」の画面との受け渡し(決めは DESIGN.md の「Web ツールを「予定と判断」の画面に」)。

場所 = 添削結果と同じスプレッドシートの隠しタブ _Coach(A 列 = キー、B 列 = JSON)。欄の持ち主は 1 つ:
- PC(この台本)が書く:today・decisions・roadmap・kinds・published_at・report(週の報告)・status(看板が作れたか)
- Web ツールが書く:answers・calendar(この台本は読むだけ)

  --pull     answers と calendar を読んで %LOCALAPPDATA%/AnkiCoach の answers.json・calendar.json に写す(朝の組の最初・夜の組の最初)
  --push     今日の看板と予定カード・判断・完了までの予定を書く(朝の組の board の後・夜の組の最後)
  --answers  まだ読んでいない答えを出して「読んだ」の印を付ける(会話の最初に Claude が回す)
  --dry      --push で書く中身を出すだけ(シートに書かない)

判断の中身と完了までの予定は %LOCALAPPDATA%/AnkiCoach の decisions.json・roadmap.json(公開のリポジトリに置かない。足すのは Claude)。
"""
import argparse
import datetime as dt
import html
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))
import common  # noqa: E402

TAB = "_Coach"
PC_KEYS = ("today", "decisions", "roadmap", "kinds", "published_at", "report", "status")
WEB_KEYS = ("answers", "calendar")
DECISIONS_PATH = os.path.join(common.DATA_DIR, "decisions.json")
ROADMAP_PATH = os.path.join(common.DATA_DIR, "roadmap.json")
ANSWERS_PATH = os.path.join(common.DATA_DIR, "answers.json")
CALENDAR_PATH = os.path.join(common.DATA_DIR, "calendar.json")
BOARD_STATE_PATH = os.path.join(common.DATA_DIR, "board_state.json")  # board.py が本物の --apply で通った日
REPORT_DIR = common.DATA_DIR  # report_YYYY-MM-DD.json(board.py が報告の朝に置く)
CELL_LIMIT = 45000  # Sheets の 1 セル 50,000 字(_AppSync と同じ余裕)


def read_json(path: str, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def write_json(path: str, data) -> None:
    raw = json.dumps(data, ensure_ascii=False, indent=1).encode("utf-8")
    with open(path + ".tmp", "wb") as f:
        f.write(raw)
    os.replace(path + ".tmp", path)


class CoachTab:
    """_Coach のタブ。service は googleapiclient の spreadsheets の入口(試験では偽物を渡す)"""

    def __init__(self, service, spreadsheet_id: str):
        self.service, self.sid = service, spreadsheet_id

    @classmethod
    def open(cls, cfg: dict):
        import sheets_writer
        cred = os.environ.get("SHEETS_WRITER_CREDENTIALS", "")
        if not cred:
            raise common.CoachStop("環境変数 SHEETS_WRITER_CREDENTIALS がありません")
        sid = cfg.get("sheets_spreadsheet_id", "")
        if not sid:
            raise common.CoachStop("config.json に sheets_spreadsheet_id がありません")
        return cls(sheets_writer._get_service(cred), sid)

    def ensure(self) -> None:
        meta = self.service.spreadsheets().get(spreadsheetId=self.sid, fields="sheets.properties.title").execute()
        if TAB not in [s["properties"]["title"] for s in meta.get("sheets", [])]:
            self.service.spreadsheets().batchUpdate(spreadsheetId=self.sid, body={"requests": [
                {"addSheet": {"properties": {"title": TAB, "hidden": True}}}]}).execute()

    def rows(self) -> dict:
        """キー → (行番号 1 始まり, 中身)。行の位置ではなく A 列のキーで引く"""
        res = self.service.spreadsheets().values().get(spreadsheetId=self.sid, range=f"'{TAB}'!A:B").execute()
        out = {}
        for n, raw in enumerate(res.get("values", []), start=1):
            if raw and raw[0]:
                out.setdefault(raw[0], (n, raw[1] if len(raw) > 1 else ""))
        return out

    def read(self) -> dict:
        out = {}
        for k, (_n, v) in self.rows().items():
            try:
                out[k] = json.loads(v) if v else None
            except ValueError:
                out[k] = None
                common.log(f"受け渡し: {TAB} の {k} が JSON として読めません(写さない)")
        return out

    def write(self, values: dict) -> None:
        """PC の持ち主のキーだけを書く(その行だけを update。無ければ末尾に足す)"""
        bad = [k for k in values if k not in PC_KEYS]
        if bad:
            raise common.CoachStop(f"PC の持ち物でないキーを書こうとした: {bad}")
        cells = {k: json.dumps(v, ensure_ascii=False) for k, v in values.items()}
        big = [k for k, s in cells.items() if len(s) > CELL_LIMIT]
        if big:
            raise common.CoachStop(f"{TAB} の {big} が 1 セルに入りません(書いていない)")
        now = self.rows()
        data, new = [], []
        for k, s in cells.items():
            if k in now:
                data.append({"range": f"'{TAB}'!B{now[k][0]}", "values": [[s]]})
            else:
                new.append([k, s])
        if data:
            self.service.spreadsheets().values().batchUpdate(
                spreadsheetId=self.sid, body={"valueInputOption": "RAW", "data": data}).execute()
        if new:
            self.service.spreadsheets().values().append(
                spreadsheetId=self.sid, range=f"'{TAB}'!A:B", valueInputOption="RAW",
                insertDataOption="INSERT_ROWS", body={"values": new}).execute()


def pull(tab: CoachTab) -> tuple:
    """answers と calendar を写す。answers は id ごとに新しい方を残し、Claude が読んだ印は残す"""
    tab.ensure()
    got = tab.read()
    old = {a["id"]: a for a in read_json(ANSWERS_PATH, [])}
    n_new = 0
    for a in got.get("answers") or []:
        if not isinstance(a, dict) or not a.get("id"):
            continue
        prev = old.get(a["id"])
        if prev and prev.get("at", "") >= a.get("at", ""):
            continue
        n_new += 1
        old[a["id"]] = dict(a, read=False)
    write_json(ANSWERS_PATH, sorted(old.values(), key=lambda a: a.get("at", "")))
    cal = got.get("calendar") or {}
    cal = {k: v for k, v in cal.items() if re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(k)) and isinstance(v, str)}
    write_json(CALENDAR_PATH, cal)
    return n_new, len(cal)


def plain(s: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", s)).strip()


def today_from_col(col) -> dict:
    """看板(00 のデッキの名前)と予定カードの中身を、文字だけにして出す(board.py が書いた物を読むだけ)"""
    import guide_card
    _did, name = common.row_deck(col, "00")
    nid = col.db.scalar("select id from notes where guid = ?", guide_card.guid())
    if nid is None:
        return {"board": name, "title": "", "lines": [], "foot": []}
    f = col.get_note(nid).fields
    top, _sep, foot = f[1].partition("<hr>")
    return {"board": name, "title": plain(f[0]),
            "lines": [plain(x) for x in top.split("<br>") if plain(x)],
            "foot": [plain(x) for x in foot.split("<br>") if plain(x)]}


def board_ran_on(day: dt.date) -> bool:
    """今日の看板と予定カードが、board.py の本物の回で作れたか(見直しの一覧 8)"""
    try:
        st = read_json(BOARD_STATE_PATH, {})
    except ValueError:
        return False
    return isinstance(st, dict) and st.get("day") == day.isoformat()


def latest_report():
    """一番新しい週の報告(無ければ None)。次の土曜まで同じ物を出す"""
    try:
        names = sorted(n for n in os.listdir(REPORT_DIR) if re.fullmatch(r"report_\d{4}-\d{2}-\d{2}\.json", n))
    except FileNotFoundError:
        return None
    for n in reversed(names):
        try:
            return read_json(os.path.join(REPORT_DIR, n), None)
        except ValueError:
            common.log(f"受け渡し: {n} が読めません(前の報告を見ます)")
    return None


BOARD_FAIL = "看板が作れませんでした({day} の朝の看板の回が終わっていません。coach.log を見てください)"
BOARD_FIRST = "看板はまだ一度も作っていません(初回は次の朝 4:30 の回です)"


def push_values(col, today: dt.date = None) -> dict:
    """書く中身。今日の看板が作れていなければ today と published_at を書かない(古い看板を新しい時刻で出さない)"""
    import board
    rules = board.load_rules()
    now = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    day = today or board.anki_today(col)
    card = today_from_col(col)
    ok = board_ran_on(day)
    if not ok and not os.path.exists(BOARD_STATE_PATH):
        # 記録を書く board がまだ一度も回っていない間(入れた直後)は、予定カードの題の日付で見る(題 = 「12/9(水) …」)
        ok = card.get("title", "").startswith(f"{day.month}/{day.day}(")
    message = "" if ok else BOARD_FAIL.format(day=day)
    if not ok and not os.path.exists(BOARD_STATE_PATH):
        message = BOARD_FIRST  # まだ一度も看板を作っていない = 失敗ではない(入れた日の夜に「作れませんでした」と出さない)
    values = {"decisions": all_decisions(),
              "roadmap": read_json(ROADMAP_PATH, []),
              "kinds": rules.get("カレンダーの種類", []),
              "report": latest_report(),
              "status": {"ok": ok, "day": day.isoformat(), "message": message, "at": now}}
    if ok:
        values["today"] = dict(card, at=now)
        values["published_at"] = now
    return values


def all_decisions() -> list:
    """判断の一覧:持ち主ごとのファイル(deck_knobs.DECISION_FILES = Claude・量の自動・物語・週の報告)を合わせる。
    答えが無いまま閉じた判断(deck_knobs の帳面)と、closes_after_days を過ぎて答えの無い知らせは出さない。
    合わせるのは読む所だけ(ファイルの持ち主は別)"""
    import deck_knobs
    folder = os.path.dirname(DECISIONS_PATH)
    closed = deck_knobs.closed_ids(folder)
    answered = {a.get("id") for a in read_json(os.path.join(folder, os.path.basename(ANSWERS_PATH)), [])
                if isinstance(a, dict)}
    out, seen = [], set()
    lists = [read_json(DECISIONS_PATH, [])] + [read_json(os.path.join(folder, n), [])
                                               for k, n in deck_knobs.DECISION_FILES.items() if k != "decisions"]
    if any(not isinstance(x, list) or any(not isinstance(d, dict) for d in x) for x in lists):
        raise ValueError("判断の一覧の形が崩れている(並びでない・辞書でない行がある)")
    for d in [d for x in lists for d in x]:
        if d.get("id") in seen or d.get("id") in closed or (expired(d) and d.get("id") not in answered):
            continue
        seen.add(d.get("id"))
        out.append(d)
    return out


def expired(decision: dict, today: dt.date = None) -> bool:
    """closes_after_days(知らせの判断が持つ)を過ぎたか。持たない判断は閉じない"""
    days = decision.get("closes_after_days")
    if not isinstance(days, int) or not decision.get("asked_at"):
        return False
    try:
        asked = dt.datetime.fromisoformat(decision["asked_at"]).date()
    except ValueError:
        return False
    return ((today or dt.date.today()) - asked).days > days


# つまみ(量の自動)の答えと「戻しますか」の答え = PC(deck_limits.py)が次の朝 4:30 に書く。Claude は手で変えない(S7・見直しの 4)
PC_ANSWER_MARK = "[PC が処理する答え(Claude は手で変えない):次の朝 4:30 に deck_limits.py が書きます]"
PC_ANSWER_PREFIX = "undo-"  # 戻しますか(deck_knobs.UNDO_PREFIX)。閉じて一覧から消えた後に答えが来ても印を付ける


def is_pc_answer(decision: dict, answer_id) -> bool:
    """PC の台本がその答えを使うか:量の自動(knob・undo)と、判断に pc が付いた物(物語の入れる/作り直す など)"""
    return bool(decision.get("knob") or decision.get("undo") or decision.get("pc")
                or str(answer_id).startswith(PC_ANSWER_PREFIX))


def show_answers() -> int:
    """まだ読んでいない答えを出して、読んだ印を付ける。PC が処理する答えには印を付けて出す"""
    answers = read_json(ANSWERS_PATH, [])
    qs = {d.get("id"): d for d in all_decisions()}
    unread = [a for a in answers if not a.get("read")]
    if not unread:
        print("まだ読んでいない答えはありません(answers.json の最後の写し:"
              + (dt.datetime.fromtimestamp(os.path.getmtime(ANSWERS_PATH)).isoformat(timespec="minutes")
                 if os.path.exists(ANSWERS_PATH) else "まだ無い") + ")")
        return 0
    for a in unread:
        d = qs.get(a["id"], {})
        q = d.get("question", "(判断の一覧に無い id)")
        print(f"- {a['id']}: {q}\n  答え: {a.get('choice', '')}" + (f" / 一言: {a['note']}" if a.get("note") else "")
              + f"(押した時刻 {a.get('at', '')})")
        if is_pc_answer(d, a["id"]):
            print("  " + PC_ANSWER_MARK)
        a["read"] = True
    write_json(ANSWERS_PATH, answers)
    return len(unread)


def main() -> None:
    if sys.stdout is not None:  # pythonw では画面が無い
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--pull", action="store_true")
    g.add_argument("--push", action="store_true")
    g.add_argument("--answers", action="store_true")
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--col")
    ap.add_argument("--today", help="試し用:この日の看板の回を見る(YYYY-MM-DD)")
    args = ap.parse_args()
    if args.answers:
        show_answers()
        return
    import tts_core
    cfg = tts_core.load_config()
    try:
        if args.pull:
            n, c = pull(CoachTab.open(cfg))
            common.log(f"受け渡し: 新しい答え {n} 件・カレンダーの日 {c} 件を写しました")
            return
        if args.col:
            from anki.collection import Collection
            col = Collection(args.col)
        else:
            col = common.open_col()  # board.py が書いて送った後の手元の写しを読むだけ(同期しない・書かない)
        try:
            values = push_values(col, dt.date.fromisoformat(args.today) if args.today else None)
        finally:
            col.close(downgrade=False)
        if args.dry:
            print(json.dumps(values, ensure_ascii=False, indent=1))
            return
        tab = CoachTab.open(cfg)
        tab.ensure()
        tab.write(values)
        if not values["status"]["ok"]:
            common.log("受け渡し: " + values["status"]["message"] + "(今日の看板と書いた時刻は書いていない)")
        common.log(f"受け渡し: {'今日・' if values['status']['ok'] else ''}判断 {len(values['decisions'])} 件・"
                   f"予定 {len(values['roadmap'])} 行・週の報告 {(values['report'] or {}).get('day', 'なし')} を書きました")
    except common.CoachStop as e:
        common.fail(str(e))


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except BaseException:  # noqa: BLE001 — pythonw では画面に出ないので、記録に残してから止まる
        import traceback
        common.log("止まりました(思わぬ誤り):\n" + traceback.format_exc())
        sys.exit(3)
