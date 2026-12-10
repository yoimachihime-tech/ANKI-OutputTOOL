"""05 の「書く:今日の 3 文」に、今日の材料と 3 つの問いを載せる(2026-12-10 のユーザーの選び A+C)。

朝に読んだ物語を夜に手がかりなしで思い出せない、への手当て(設計書「書くカードに今日の材料を載せる」)。
- 持つのは書くカード(make_signal_cards の write3)の「すること」の欄だけ。make_signal_cards はこの欄を触らない。
- 今日の物語 = ①今日学んだ物語のうち最後の物 ②無ければ次の新規(位置の小さい順)③無ければ最後に学んだ物。
  学びの記録と札から決めるので、週・話が替わってもコードは直さない。
- 手がかり = 話の題 + 元データ(story_make.load_stories)の retell_keywords。見本の言い直しは答えになるので載せない。
- 今日の 1 本 = today_pick.json の今の題。

朝の組(4:30・12:00)で声の待ちの後に回す。既定は下見。--apply で写しを取ってから書き、確かめ、同期する。
--col <path>(写し)と --pick(今日の 1 本の記録)で本物に触らずに回せる。
"""
import argparse
import html
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))
import common  # noqa: E402
import make_signal_cards as sig  # noqa: E402

KEY = "write3"
FIELD = 1  # 「すること」
STORY_MODEL = "母艦 物語 v1"
WEEK_TAG = re.compile(r"^mokan_(\d{4})w(\d{1,2})$", re.I)
PICK_PATH = os.path.join(common.DATA_DIR, "today_pick.json")
QUESTIONS = ("何の話か(1 文で要約)", "一番残ったこと", "自分の考え・自分ならどうするか")


def _text(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()


def today_story(col):
    """今日の物語のノート id(無ければ None)と、どう選んだか。"""
    m = col.models.by_name(STORY_MODEL)
    if not m:
        return None, "物語の型が無い"
    start_ms = (col.sched.day_cutoff - 86400) * 1000
    nid = col.db.scalar(
        "select c.nid from revlog r join cards c on c.id = r.cid join notes n on n.id = c.nid"
        " where n.mid = ? and r.id >= ? order by r.id desc limit 1", m["id"], start_ms)
    if nid:
        return nid, "今日学んだ話"
    nid = col.db.scalar(
        "select c.nid from cards c join notes n on n.id = c.nid"
        " where n.mid = ? and c.type = 0 and c.queue = 0 order by c.due, c.ord limit 1", m["id"])
    if nid:
        return nid, "これから出る次の話"
    nid = col.db.scalar(
        "select c.nid from revlog r join cards c on c.id = r.cid join notes n on n.id = c.nid"
        " where n.mid = ? order by r.id desc limit 1", m["id"])
    return (nid, "最後に学んだ話") if nid else (None, "物語のノートが無い")


def story_cue(col, nid, stories: dict) -> dict:
    """{"title", "keywords"}。元データが見つからなければ keywords は空。"""
    note = col.get_note(nid)
    names = [f["name"] for f in col.models.get(note.mid)["flds"]]
    title_html = note.fields[names.index("Title")] if "Title" in names else ""
    parts = [_text(x) for x in re.findall(r'class="(?:series|ep)">(.*?)</div>', title_html, re.S)]
    title = " ".join(p for p in parts if p) or _text(title_html)
    keywords = []
    m = re.search(r"第\s*(\d+)\s*話", title)
    for t in note.tags:
        w = WEEK_TAG.match(t)
        if not (w and m):
            continue
        week = f"{w.group(1)}-W{int(w.group(2)):02d}"
        data = (stories.get(week) or (None, {}))[1]
        for ep in data.get("episodes") or []:
            if str(ep.get("ep")) == m.group(1):
                keywords = [str(k).strip() for k in ep.get("retell_keywords") or [] if str(k).strip()]
    return {"title": title, "keywords": keywords}


def pick_title(path: str) -> str:
    try:
        with open(path, encoding="utf-8") as f:
            cur = (json.load(f) or {}).get("current") or {}
    except (OSError, ValueError):
        return ""
    return str(cur.get("title") or "").strip()


def build_todo(story, news: str) -> str:
    """「すること」の欄の HTML(中身はすべて escape する)。"""
    e = html.escape
    out = ["今日の材料を見て、英語で 3 文書いて、フォームで送る(種類は「英文」)。"
           "今夜コーチが添削し、明日 03 に直した文のカードが出ます。"]
    cue = []
    if story:
        cue.append(f"<b>今日の物語</b>:{e(story['title'])}")
        if story["keywords"]:
            cue.append("キーワード(話の順):" + " · ".join(e(k) for k in story["keywords"]))
    if news:
        cue.append(f"<b>今日の 1 本</b>:{e(news)}")
    if cue:
        out.append("<br><br>" + "<br>".join(cue) + "<br>(どちらか 1 つについて書けば十分)")
    out.append("<br><br>" + "<br>".join(f"{i}. {e(q)}" for i, q in enumerate(QUESTIONS, 1)))
    return "".join(out)


def plan(col, stories: dict, pick_path: str):
    """(ノート id, 新しい欄の文 or None, 記録の一言)。"""
    nid = col.db.scalar("select id from notes where guid = ?", sig.guid_for(KEY))
    if nid is None:
        raise common.CoachStop("05 の「書く:今日の 3 文」のカードが無い(make_signal_cards.py を先に)")
    snid, why = today_story(col)
    story = story_cue(col, snid, stories) if snid else None
    todo = build_todo(story, pick_title(pick_path))
    what = f"{why}: {story['title'] if story else 'なし'}(キーワード {len(story['keywords']) if story else 0})"
    if col.get_note(nid).fields[FIELD] == todo:
        return nid, None, what
    return nid, todo, what


def main(argv=None) -> None:
    if sys.stdout is not None:  # pythonw(朝のタスク)では stdout が無い
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--col")
    ap.add_argument("--pick", default=PICK_PATH, help="今日の 1 本の記録(試し用)")
    args = ap.parse_args(argv)
    import story_make as sm
    stories = sm.load_stories()
    if args.col:
        from anki.collection import Collection
        col, auth = Collection(args.col), None
        common.LOG_PATH = os.path.join(os.path.dirname(os.path.abspath(args.col)), "coach.log")
    else:
        try:
            auth = common.load_auth()
        except common.CoachStop as e:
            common.fail(str(e))
            return
        col = common.open_col()
    dst = None
    try:
        if auth:
            col, _ = common.sync(col, auth)
        nid, todo, what = plan(col, stories, args.pick)
        common.log(f"書くカードの材料: {what}")
        if todo is None:
            common.log("書くカードの材料: 変える物はありません")
            return
        if not args.apply:
            common.log("下見だけです(--apply で書きます)")
            return
        before = (col.card_count(), col.note_count(), col.db.scalar("select count() from revlog"),
                  col.db.scalar("select scm from col"))
        if auth:
            col, dst = common.backup(col, "before_write_cue")
        note = col.get_note(nid)
        note.fields[FIELD] = todo
        col.update_note(note)
        after = (col.card_count(), col.note_count(), col.db.scalar("select count() from revlog"),
                 col.db.scalar("select scm from col"))
        if after != before or col.get_note(nid).fields[FIELD] != todo:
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
            pending = col.db.scalar("select (select count() from notes where usn = -1)"
                                    " + (select count() from cards where usn = -1)")
            if pending:
                raise common.CoachStop(f"送っていないノート・カードが {pending} 個残った")
        common.log("書くカードの材料を書きました" + ("・AnkiWeb へ送りました" if auth else ""))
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
        common.log("書くカードの材料: 止まりました(思わぬ誤り):\n" + traceback.format_exc())
        sys.exit(3)
