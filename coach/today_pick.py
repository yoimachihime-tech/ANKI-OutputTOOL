"""「今日の 1 本」を毎晩選び、05 の合図カード(outside1)の中身を書き換える(2026-12-08 のユーザーの決め)。

- 素材 = 段の表 listen_tiers.json の番組(外へ出るのは RSS を取る通信だけ。学習の記録は外へ出さない)。
- 最初は段 1(英検 2 級程度 = News in Levels の level 2 → 3)。
- 手ごたえ = 05 のカードのボタン(すべてのデッキと同じ意味):
    簡単 = 易しすぎた / 正解 = ちょうど / 難しい = 難しすぎた / もう一度 = 聞いたがほとんど分からなかった
  簡単が 2 回続いたら 1 段上げる。難しい・もう一度が 2 回続いたら 1 段下げる。正解で数え直し。
- 押さなかった = 聞かなかった(ユーザーはしなかった日は押さない)。段は動かさず、同じ 1 本を残す。
  KEEP_DAYS 晩たっても押されなければ、同じ段の新しい 1 本に替える(ニュースが古くなるため)。
- どの 1 本を出したか・段・数は PC の記録(%LOCALAPPDATA%/AnkiCoach/today_pick.json)だけに残す。

既定は下見。--apply で書いて同期する。--col(写し)・--state(記録の場所)・--feed-file(RSS の代わりの
ファイル。試験用)で本物に触らずに回せる。
"""
import argparse
import html
import json
import os
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import common  # noqa: E402
import make_signal_cards as sig  # noqa: E402

KEY = "outside1"
TIERS_PATH = os.path.join(HERE, "listen_tiers.json")
STATE_PATH = os.path.join(common.DATA_DIR, "today_pick.json")
KEEP_DAYS = 3
STREAK = 2
HISTORY = 200


def load_tiers() -> dict:
    with open(TIERS_PATH, encoding="utf-8") as f:
        return json.load(f)


def load_state(path: str, tiers: dict) -> dict:
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except ValueError as e:
            # 壊れた記録で段を最初に戻さない(進み具合を失う)= 止めて記録に残す(2026-12-09 の総点検)
            raise common.CoachStop(f"今日の 1 本の記録が読めません({path}): {e}") from e
    return {"tier": tiers["start_tier"], "easy": 0, "hard": 0, "current": None, "history": []}


def save_state(path: str, state: dict) -> None:
    data = json.dumps(state, ensure_ascii=False, indent=1).encode("utf-8")
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def fetch_items(feed: str, feed_file: str = None) -> list:
    """[(題, リンク)] を新しい順に。"""
    if feed_file:
        with open(feed_file, "rb") as f:
            data = f.read()
    else:
        req = urllib.request.Request(feed, headers={"User-Agent": "Mozilla/5.0 (AnkiCoach)"})
        data = urllib.request.urlopen(req, timeout=30).read()
    root = ET.fromstring(data)
    return [((it.findtext("title") or "").strip(), (it.findtext("link") or "").strip())
            for it in root.findall("./channel/item")]


def safe_link(link: str, hosts: list) -> str:
    """表の hosts の場所だけ使う。http は https にそろえる。"""
    u = urllib.parse.urlparse(link)
    if u.scheme not in ("http", "https") or u.hostname not in hosts:
        return ""
    return urllib.parse.urlunparse(u._replace(scheme="https"))


def answers_since(col, cid: int, since_ms: int) -> list:
    """since_ms より後に押したボタン(1〜4)を古い順に。"""
    return [r[0] for r in col.db.all(
        "select ease from revlog where cid = ? and id > ? and ease between 1 and 4 order by id", cid, since_ms)]


def judge(state: dict, eases: list, n_tiers: int) -> str:
    """押したボタンで段を動かす。返す文は記録に書く理由。"""
    if not eases:
        return "押していない(聞かなかった)"
    ease = eases[-1]  # 同じ 1 本で何度か押したら最後の 1 回
    word = {1: "もう一度", 2: "難しい", 3: "正解", 4: "簡単"}[ease]
    if ease == 4:
        state["easy"], state["hard"] = state["easy"] + 1, 0
    elif ease in (1, 2):
        state["easy"], state["hard"] = 0, state["hard"] + 1
    else:
        state["easy"] = state["hard"] = 0
    moved = ""
    if state["easy"] >= STREAK and state["tier"] < n_tiers:
        state["tier"] += 1
        moved = f" → 段 {state['tier']} へ上げる"
    elif state["hard"] >= STREAK and state["tier"] > 1:
        state["tier"] -= 1
        moved = f" → 段 {state['tier']} へ下げる"
    if moved:
        state["easy"] = state["hard"] = 0
    return f"「{word}」{moved}"


def choose(state: dict, tiers: dict, feed_file: str = None):
    tier = next(t for t in tiers["tiers"] if t["tier"] == state["tier"])
    used = {h["link"] for h in state["history"]}
    if state.get("current"):
        used.add(state["current"]["link"])  # 今出している回も出した回(3 晩押さずに替える時に同じ回を選ばない)
    for title, link in fetch_items(tier["feed"], feed_file):
        link = safe_link(link, tier["hosts"])
        if link and link not in used:
            return tier, title, link
    raise common.CoachStop(f"段 {tier['tier']} の番組に、まだ出していない回が無い({tier['name']})")


def card_fields(tier: dict, title: str, link: str) -> list:
    todo = f"{tier['todo']}(段 {tier['tier']}:{tier['name']} / {title})"
    return [html.escape(todo), html.escape(link, quote=True), html.escape(tier["link_text"])]


def note_and_card(col):
    nid = col.db.scalar("select id from notes where guid = ?", sig.guid_for(KEY))
    if nid is None:
        raise common.CoachStop("05 の「今日の 1 本」のカードが無い(make_signal_cards.py を先に)")
    return nid, col.db.scalar("select id from cards where nid = ?", nid)


def plan(col, state: dict, tiers: dict, now_ms: int, feed_file: str = None):
    """(新しい記録, 書き換える 3 欄 or None, 理由)。state は書き換えない。"""
    st = json.loads(json.dumps(state))
    _nid, cid = note_and_card(col)
    cur = st["current"]
    if cur is None:
        tier, title, link = choose(st, tiers, feed_file)
        reason = f"初めて: 段 {st['tier']} から"
    else:
        eases = answers_since(col, cid, cur["at"])
        why = judge(st, eases, len(tiers["tiers"]))
        cur["result"] = why
        age_days = (now_ms - cur["at"]) / 86400000
        if not eases and age_days < KEEP_DAYS - 0.5:
            return st, None, f"{why}: 同じ 1 本を残す({cur['title']})"
        try:
            tier, title, link = choose(st, tiers, feed_file)
        except (OSError, ET.ParseError, common.CoachStop) as e:
            # 番組が取れない晩は今の 1 本を残す。押した分は数えない(次の晩にもう一度数える = 2 度数えない)
            return json.loads(json.dumps(state)), None, f"{why}: 番組が取れないので今の 1 本を残す({e})"
        reason = why + ("" if eases else f": {KEEP_DAYS} 晩たったので同じ段の新しい 1 本へ")
        st["history"] = (st["history"] + [cur])[-HISTORY:]
    st["current"] = {"at": now_ms, "tier": tier["tier"], "title": title, "link": link,
                     "day": time.strftime("%Y-%m-%d", time.localtime(now_ms / 1000))}
    return st, card_fields(tier, title, link), reason


def main() -> None:
    if sys.stdout is not None:  # タスク スケジューラの pythonw では画面が無い(記録は coach.log へ)
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--col")
    ap.add_argument("--state", default=STATE_PATH)
    ap.add_argument("--feed-file")
    ap.add_argument("--now-ms", type=int, help="試験用の今の時刻")
    args = ap.parse_args()
    if args.col and args.state == STATE_PATH:
        ap.error("--col(写し)の時は --state(一時の記録)も指定してください(本物の記録を進めないため)")
    tiers = load_tiers()
    try:
        state = load_state(args.state, tiers)
    except common.CoachStop as e:
        common.fail(str(e))
        return
    if args.col:
        from anki.collection import Collection
        col, auth = Collection(args.col), None
    else:
        auth = common.load_auth()
        col = common.open_col()
    dst = None
    try:
        if auth:
            col, _ = common.sync(col, auth)
        now_ms = args.now_ms or int(time.time() * 1000)
        new_state, fields, reason = plan(col, state, tiers, now_ms, args.feed_file)
        common.log(f"今日の 1 本: {reason}")
        if fields is None:
            if args.apply:
                save_state(args.state, new_state)
            return
        common.log(f"今日の 1 本: 段 {new_state['current']['tier']}「{new_state['current']['title']}」")
        if not args.apply:
            common.log("下見だけです(--apply で書きます)")
            return
        nid, _cid = note_and_card(col)
        before = (col.card_count(), col.note_count(), col.db.scalar("select count() from revlog"),
                  col.db.scalar("select scm from col"))
        if auth:
            col, dst = common.backup(col, "before_today_pick")
        note = col.get_note(nid)
        for i, v in zip((1, 2, 3), fields):
            note.fields[i] = v
        col.update_note(note)
        after = (col.card_count(), col.note_count(), col.db.scalar("select count() from revlog"),
                 col.db.scalar("select scm from col"))
        if after != before or col.get_note(nid).fields[1:4] != fields:
            if dst:
                col.close(downgrade=False)
                import tidy_cards
                tidy_cards.restore(dst)
                col = common.open_col()
            raise common.CoachStop(f"確かめで食い違い(送っていない): {before} → {after}")
        if auth:
            try:
                col, _ = common.sync(col, auth)
            except BaseException as e:
                col.close(downgrade=False)
                import tidy_cards
                tidy_cards.restore(dst)
                col = common.open_col()
                raise common.CoachStop(f"同期に失敗したので、書く前の写しへ戻しました(送っていない): {e}")
            # 送り切れたかを数える(ほかの夜の台本と同じ確かめ。2026-12-09 の総点検)
            pending = col.db.scalar("select (select count() from notes where usn = -1)"
                                    " + (select count() from cards where usn = -1)")
            if pending:
                raise common.CoachStop(f"送っていないノート・カードが {pending} 個残った(記録は進めない)")
        save_state(args.state, new_state)  # 書けて送れた後だけ記録を進める
        common.log("今日の 1 本を書き換えました" + ("・AnkiWeb へ送りました" if auth else ""))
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
