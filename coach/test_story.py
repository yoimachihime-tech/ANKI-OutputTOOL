"""S6 物語の自動(story_make.py・story_put.py・build_story_apkg.py の位置)の試験。

本物のコレクション・%LOCALAPPDATA%\\AnkiCoach・AI・音声には触らない(一時の場所・作り物のコレクション・
偽の AI・偽の音声)。答えは DESIGN.md の「S6 物語の自動」の完了の条件 1〜4 で、結果を見る前に決めた。
使い方: C:\\Python314\\python.exe coach/test_story.py(全部 OK なら終了コード 0)
"""
import copy
import datetime as dt
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import common  # noqa: E402
import build_story_apkg as bs  # noqa: E402
import story_make as sm  # noqa: E402
import story_put as sp  # noqa: E402
import tidy_cards  # noqa: E402

FAILS = []
W50_PATH = os.path.join(HERE, "stories", "w01_downstairs_cafe.json")
DEFAULT_SAVE_DIR = sm.SAVE_DIR  # redirect の前の、本番の置き場
MORNING = dt.time(4, 30)


def at(d, t=MORNING):
    return dt.datetime.combine(d, t)


def morning(d, t=MORNING):
    """朝の組の時刻(直す前の run_put は now を受けないので、その時は渡さない = 直す前の形でも先へ進める)"""
    import inspect
    return {"now": at(d, t)} if "now" in inspect.signature(sp.run_put).parameters else {}


def safe(fn, *a, **k):
    """直す前の形(引数が無い等)で落ちても、試験の NG として数えて先へ進む"""
    try:
        return fn(*a, **k)
    except Exception as e:  # noqa: BLE001
        return e


def put_manual(week, suffix=None, decision=True):
    """手で置いた JSON(Claude が coach/stories/ に置く物の代わり)と、判断が出た印"""
    d = copy.deepcopy(w50())
    d["week"] = week
    if suffix:
        for ep in d["episodes"]:
            ep["listen"] = [[w, l + " " + suffix] for w, l in ep["listen"]]
    sm.publish.write_json(os.path.join(sm.STORIES_DIR, f"manual_{week}.json"), d)
    if decision:
        st = sm.load_state()
        sm.week_state(st, week)["decision_id"] = f"story-{week}-v1"
        sm.save_state(st)
    return d


def ok(cond, name, info=""):
    print(("OK  " if cond else "NG  ") + name + (f"  {info}" if info and not cond else ""))
    if not cond:
        FAILS.append(name)


def fake_wav(text, voice, cfg):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(24000)
        w.writeframes(b"\x00\x00" * 2400)
    path = bs.cache_path(text, voice, cfg)  # 本物と同じく取っておく(2 回目は払わない)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(buf.getvalue())
    return buf.getvalue()


def vary(data, a="Well,", b="So"):
    """前の週と同じ文にならないよう、文の頭を変える(語数は 1 語ずつ増えるだけ)"""
    d = copy.deepcopy(data)
    for ep in d["episodes"]:
        ep["listen"] = [[w, a + " " + l] for w, l in ep["listen"]]
        ep["read"] = " ".join(b + " " + x for x in re.split(r"(?<=[.!?])\s+", ep["read"]))
    return d


def w50():
    with open(W50_PATH, encoding="utf-8") as f:
        d = json.load(f)
    # 入れた W50 の第 4 話は、声の無い Mr. Sato に話しかける形(2026-12-11 のユーザーの声で見つかった外れ)。
    # 本物の JSON は Anki のノートと同じに残し、見本としてだけ呼びかけを外す
    line = d["episodes"][3]["listen"][0]
    line[1] = line[1].replace("Good morning, Mr. Sato. Ken found your notebook.",
                              "Good morning. Ken found Mr. Sato's notebook.")
    return d


def raw_answer(data, series="Test Café"):
    """W50 の話を、AI の答えの形に戻す(新しいシリーズとして)"""
    eps = []
    for ep in data["episodes"]:
        ja = [r.split(":", 1)[-1].split("：", 1)[-1] for r in ep["listen_ja"].split("<br>")]
        eps.append({"ep": ep["ep"], "title": ep["title"],
                    "listen": [{"who": w, "line": l, "ja": j} for (w, l), j in zip(ep["listen"], ja)],
                    "read": ep["read"], "read_ja": ep["read_ja"],
                    "target_words": [{"word": a, "ja": b, "example": c} for a, b, c in ep["target_words"]],
                    "retell_keywords": ep["retell_keywords"], "retell_model": ep["retell_model"],
                    "shadow": ep["shadow"], "shadow_notes": [{"pattern": a, "meaning": b} for a, b in ep["shadow_notes"]]})
    return {"series": series, "cast": [{"name": "Mia", "ja_name": "ミア", "slot": "woman"},
                                       {"name": "Ken", "ja_name": "ケン", "slot": "man"}], "episodes": eps}


class FakeAI:
    def __init__(self, answers):
        self.answers, self.n, self.prompts = list(answers), 0, []

    def __call__(self, prompt, schema):
        self.n += 1
        self.prompts.append(prompt)
        a = self.answers.pop(0) if self.answers else "not json"
        return a if isinstance(a, str) else json.dumps(a, ensure_ascii=False)


def setup(work):
    sm.redirect(work)
    sm.STORIES_DIR = os.path.join(work, "repo_stories")  # リポジトリの coach/stories/ の代わり(手で置く所)
    os.makedirs(sm.SAVE_DIR, exist_ok=True)
    os.makedirs(sm.STORIES_DIR, exist_ok=True)
    common.LOG_PATH = os.path.join(work, "coach.log")
    bs.tts_wav = fake_wav


def decisions():
    return sm.publish.read_json(sm.DECISIONS_PATH, [])


def answer(dec_id, choice):
    cur = sm.publish.read_json(sm.ANSWERS_PATH, [])
    sm.publish.write_json(sm.ANSWERS_PATH, cur + [{"id": dec_id, "choice": choice, "at": sm._now()}])


def gates():
    print("[1] 関所")
    r = sm.load_rules()
    good = w50()
    ok(sm.week_problems(good, r) == [], "W50 は通る", sm.week_problems(good, r))

    def bad(name, f):
        d = copy.deepcopy(good)
        f(d["episodes"][0], d)
        p = sm.week_problems(d, r)
        ok(bool(p), f"落ちる: {name}", p)

    bad("語数の外れ", lambda e, d: e.__setitem__("read", "Too short."))
    bad("狙いの語が無い", lambda e, d: e["target_words"].__setitem__(0, ["xylophone", "木琴", "a xylophone"]))
    bad("言い直すの語が 4 つ", lambda e, d: e["retell_keywords"].pop())
    bad("listen_ja の行が 1 つ少ない", lambda e, d: e.__setitem__("listen_ja", e["listen_ja"].rsplit("<br>", 1)[0]))
    bad("shadow の番号が外", lambda e, d: e["shadow"][0].__setitem__("line", 99))
    bad("hl の語がその行に無い", lambda e, d: e["shadow"][0].__setitem__("hl", "zebra crossing"))
    bad("声の無い話し手", lambda e, d: e["listen"][0].__setitem__(0, "Bob"))
    bad("声の無い人に呼びかける", lambda e, d: e["listen"][0].__setitem__(1, "Good morning, Mr. Sato. Here is your notebook."))
    d2 = copy.deepcopy(good)
    d2["episodes"][0]["listen"][0][1] = "Mr. Sato called me yesterday."
    ok(not any("話しかけて" in x for x in sm.week_problems(d2, r)), "声の無い人を話題に出すだけなら落ちない")
    bad("日本語の欄が英語だけ", lambda e, d: e.__setitem__("read_ja", "This is English only."))
    bad("話の番号の並び", lambda e, d: e.__setitem__("ep", 5))
    try:
        sm.parse_answer("{broken")
        ok(False, "壊れた JSON の答えは誤り")
    except ValueError:
        ok(True, "壊れた JSON の答えは誤り")
    olds = sm.sentences_of([good])
    ok(bool(sm.episode_problems(good["episodes"][1], good["voices"], r, olds)), "前の週と同じ文は落ちる")


def make_col(work):
    """W50(位置 1〜4)を入れた作り物のコレクション"""
    from anki.collection import Collection
    os.makedirs(work, exist_ok=True)
    path = os.path.join(work, "c.anki2")
    col = Collection(path)
    apkg = os.path.join(work, "w50.apkg")
    bs.build(w50(), apkg)
    sp.import_apkg.do_import(col, apkg)
    m = col.models.by_name("Basic")
    did = col.decks.id("03 すきま・自分の弱点::00 あなたが追加")
    for text, tag in (("give up", "あなたが追加::2026-12-07"), ("見る", "あなたが追加::2026-12-07"),
                      ("look forward to", "other")):
        n = col.new_note(m)
        n["Front"] = text
        n.tags = [tag]
        col.add_note(n, did)
    col.close(downgrade=False)
    return path


def positions_and_flow(work):
    print("[2][3][4] 位置・時刻・答え・上限")
    r = sm.load_rules()
    colp = make_col(work)
    from anki.collection import Collection
    col = Collection(colp)
    words = sm.weak_words(col, r, dt.date(2026, 12, 9))
    ok(words == ["give up"], "弱点の語は取り込みの札の英字の語だけ", words)
    col.close(downgrade=False)

    # 作らない日・W50 より前
    ai = FakeAI([])
    sm.run_make(dt.date(2026, 12, 8), apply=True, call=ai, col_path=colp, rules=r)  # 火
    sm.run_make(dt.date(2026, 12, 2), apply=True, call=ai, col_path=colp, rules=r)  # 水だが次の週は W50
    ok(ai.n == 0, "火曜・W50 の週は AI を呼ばない", ai.n)

    # 水曜:W51 を作る(1 回目は壊れた答え → 作り直しで通る)
    ai = FakeAI(["{broken", raw_answer(w50())])
    rc = sm.run_make(dt.date(2026, 12, 9), apply=True, call=ai, col_path=colp, rules=r)
    st = sm.load_state()["weeks"]["2026-W51"]
    ok(rc == 0 and ai.n == 2 and st["ai_calls"] == 2, "W51 を作った(AI 2 回)", (rc, ai.n, st))
    ok("give up" in ai.prompts[0], "頼みの文に弱点の語が入る")
    ok(os.path.exists(sm.out_apkg(sm.load_stories()["2026-W51"][1])), ".apkg を作った")
    ok([d["id"] for d in decisions()] == ["story-2026-W51-v1"], "判断が 1 件", decisions())
    ok(decisions()[0]["choices"] == r["判断の選択肢"]["はいを待つ週"], "最初の週の選択肢")
    ai = FakeAI([])
    sm.run_make(dt.date(2026, 12, 10), apply=True, call=ai, col_path=colp, rules=r)
    ok(ai.n == 0 and len(decisions()) == 1, "JSON があれば AI を呼ばない・判断は二重にならない")

    # 日曜の夜:答えが無い → 入れない / 「入れる」→ 入れる
    sp.run_put(dt.date(2026, 12, 13), "夜", apply=True, col_path=colp, rules=r)
    ok(not sm.load_state()["weeks"]["2026-W51"].get("put_at"), "最初の週は答えが無いと入れない")
    answer("story-2026-W51-v1", "入れる")
    col = Collection(colp)
    scm0, usn0, n01 = col.db.scalar("select scm from col"), col.db.scalar("select usn from col"), col.card_count()
    rev0 = col.db.scalar("select count() from revlog")
    col.close(downgrade=False)
    sp.run_put(dt.date(2026, 12, 13), "夜", apply=True, col_path=colp, rules=r)
    col = Collection(colp)
    ws = sm.load_state()["weeks"]["2026-W51"]
    ok(bool(ws.get("put_at")), "「入れる」で入れた")
    ok(col.card_count() - n01 == 12, "+12 枚(01 に 8・02 に 4)", col.card_count() - n01)
    ok(col.db.scalar("select scm from col") == scm0 and col.db.scalar("select usn from col") == usn0
       and col.db.scalar("select count() from revlog") == rev0, "全同期の印・col.usn・記録は同じ")
    ok(ws["starts"] == {"story": 5, "voice": 5}, "位置は最大 + 1 から", ws.get("starts"))
    ok(ws["leftover_eps"] == 4, "やり残しの話 = W50 の 4 話", ws.get("leftover_eps"))
    for head in ("01", "02"):
        did, _ = sp.common.row_deck(col, head)
        rows = col.db.all("select n.tags, c.due from cards c join notes n on n.id = c.nid where c.did = ? "
                          "and c.type = 0", did)
        w51 = sorted(d for t, d in rows if "mokan_2026w51" in t)
        old = {d for t, d in rows if "mokan_2026w51" not in t}
        want = [5, 5, 6, 6, 7, 7, 8, 8] if head == "01" else [5, 6, 7, 8]
        ok(w51 == want and not (set(w51) & old), f"行 {head} の位置がぶつからない", (w51, sorted(old)))
    col.close(downgrade=False)
    sp.run_put(dt.date(2026, 12, 14), "朝", apply=True, col_path=colp, rules=r, **morning(dt.date(2026, 12, 14)))
    col = Collection(colp)
    ok(col.card_count() - n01 == 12, "月曜の朝はもう入れてあるので何もしない")
    col.close(downgrade=False)

    # W52(2 週目):手で置いた JSON を使う。日曜を逃し、月曜の朝に入れる
    d52 = copy.deepcopy(w50())
    d52["week"] = "2026-W52"
    sm.publish.write_json(os.path.join(sm.STORIES_DIR, "manual_w52.json"), d52)
    ai = FakeAI([])
    sm.run_make(dt.date(2026, 12, 16), apply=True, call=ai, col_path=colp, rules=r)
    ok(ai.n == 0 and "story-2026-W52-v1" in [d["id"] for d in decisions()], "手で置いた JSON は AI 無しで判断まで")
    answer("story-2026-W52-v1", "入れる")
    sp.run_put(dt.date(2026, 12, 21), "朝", apply=True, col_path=colp, rules=r, **morning(dt.date(2026, 12, 21)))
    ok(bool(sm.load_state()["weeks"]["2026-W52"].get("put_at")), "日曜を逃したら月曜の朝に入れる")
    sp.run_put(dt.date(2026, 12, 22), "朝", apply=True, col_path=colp, rules=r,
               **morning(dt.date(2026, 12, 22)))  # 火曜の朝は入れる日でない

    # W53(3 週目):答えが無くても入れる / W54:「止める」で入れない
    for wk, mon, choice in (("2026-W53", dt.date(2026, 12, 28), None), ("2027-W01", dt.date(2027, 1, 4), "止める")):
        d = copy.deepcopy(w50())
        d["week"] = wk
        sm.publish.write_json(os.path.join(sm.STORIES_DIR, f"manual_{wk}.json"), d)
        sm.run_make(mon - dt.timedelta(days=5), apply=True, call=FakeAI([]), col_path=colp, rules=r)
        dec = [x for x in decisions() if x["id"] == f"story-{wk}-v1"]
        ok(dec and dec[0]["choices"] == r["判断の選択肢"]["そのほかの週"], f"{wk} は 3 週目からの選択肢")
        if choice:
            answer(f"story-{wk}-v1", choice)
        sp.run_put(mon - dt.timedelta(days=1), "夜", apply=True, col_path=colp, rules=r)
        put = bool(sm.load_state()["weeks"][wk].get("put_at"))
        ok(put == (choice is None), f"{wk}: 答え {choice} → {'入れる' if choice is None else '入れない'}")

    # 「作り直す」→ JSON を脇へ移して作り直す(AI を呼ぶ)
    answer("story-2027-W01-v1", "作り直す")
    ai = FakeAI([raw_answer(vary(w50()), "Other Café")])
    sm.run_make(dt.date(2026, 12, 30), apply=True, call=ai, col_path=colp, rules=r)
    ws = sm.load_state()["weeks"]["2027-W01"]
    ok(ws["version"] == 2 and ai.n == 1 and "story-2027-W01-v2" in [d["id"] for d in decisions()],
       "作り直すで版が進み、作り直して新しい判断", ws)
    ok(os.path.isdir(os.path.join(sm.SAVE_DIR, "_set_aside"))
       and not os.path.exists(os.path.join(sm.STORIES_DIR, "_set_aside")),
       "[②] 古い JSON は脇へ = リポジトリの外の置き場(手で置いた物も)")
    # [15] 作り直した版は、3 週目以降でも「入れる」の答えを待つ(その晩は入れない)
    v2 = [x for x in decisions() if x["id"] == "story-2027-W01-v2"]
    ok(v2 and v2[0]["choices"] == r["判断の選択肢"]["はいを待つ週"], "[15] 作り直した版の判断は「入れる」を待つ選択肢")
    sp.run_put(dt.date(2027, 1, 3), "夜", apply=True, col_path=colp, rules=r)
    ok(not sm.load_state()["weeks"]["2027-W01"].get("put_at"), "[15] 作り直した版は 3 週目以降でも答えが無いと入れない")
    answer("story-2027-W01-v2", "入れる")
    sp.run_put(dt.date(2027, 1, 3), "夜", apply=True, col_path=colp, rules=r)
    ok(bool(sm.load_state()["weeks"]["2027-W01"].get("put_at")), "[15] 「入れる」の答えで入れる")
    ok(any(os.path.basename(p).startswith("2027-W01_downstairs_cafe") for p, _d in sm.load_stories().values()),
       "保存の名前は .apkg と同じ作り(é → e)", [os.path.basename(p) for p, _d in sm.load_stories().values()])

    # 話の番号をシリーズの通し番号で返しても、頼んだ数と同じなら並びで振り直して通す
    raw = raw_answer(vary(w50(), "Okay,", "Then"))
    for e in raw["episodes"]:
        e["ep"] += 8
    r3 = copy.deepcopy(r)
    r3["自動の最初の週"] = "2027-W10"
    ai = FakeAI([raw])
    sm.run_make(dt.date(2027, 3, 3), apply=True, call=ai, col_path=colp, rules=r3)
    d10 = sm.load_stories().get("2027-W10")
    ok(ai.n == 1 and d10 and [e["ep"] for e in d10[1]["episodes"]] == [1, 2, 3, 4]
       and "第1話" in d10[1]["episodes"][0]["title"], "通し番号の答えは振り直して通す")

    # 上限:AI が壊れた答えばかり → 1 晩 3 回・1 週 6 回で止まり、知らせは 1 件
    ai = FakeAI([])
    for day in (dt.date(2027, 1, 6), dt.date(2027, 1, 7), dt.date(2027, 1, 8)):
        sm.run_make(day, apply=True, call=ai, col_path=colp, rules=r)
    ok(ai.n == 6, "AI は 1 晩 3 回・1 週 6 回まで", ai.n)
    lim = [d for d in decisions() if d["id"] == "story-2027-W02-limit-ai"]
    ok(len(lim) == 1, "AI の上限の知らせは 1 件", len(lim))
    # 音声の上限:表の上限を小さくすると止まり、知らせが出る
    r2 = copy.deepcopy(r)
    r2["上限"]["音声の 1 週の字数"] = 10
    d = copy.deepcopy(w50())
    d["week"] = "2027-W03"
    for ep in d["episodes"]:
        ep["listen"] = [[w, l + " Right."] for w, l in ep["listen"]]  # 取ってない音声にする
    sm.publish.write_json(os.path.join(sm.STORIES_DIR, "manual_w03.json"), d)
    sm.run_make(dt.date(2027, 1, 13), apply=True, call=FakeAI([]), col_path=colp, rules=r2)
    ok(not sm.load_state()["weeks"]["2027-W03"].get("built")
       and any(x["id"] == "story-2027-W03-limit-tts" for x in decisions()), "音声の上限で止まり知らせる")


def storage():
    print("[②] 置き場")
    data = os.path.normcase(os.path.abspath(common.DATA_DIR))
    save = os.path.normcase(os.path.abspath(DEFAULT_SAVE_DIR))
    ok(save.startswith(data) and not save.startswith(os.path.normcase(os.path.dirname(HERE))),
       "作った物語の置き場は %LOCALAPPDATA%\\AnkiCoach の下(リポジトリの外)", DEFAULT_SAVE_DIR)
    repo = os.path.dirname(HERE)

    def ignored(rel):
        return subprocess.run(["git", "-C", repo, "check-ignore", "-q", "--no-index", rel]).returncode == 0
    ok(ignored("coach/stories/2026-W51_downstairs_cafe.json") and ignored("coach/stories/_set_aside/v1_x.json"),
       ".gitignore: coach/stories/ の 2*.json と _set_aside/ は入れない")
    ok(not ignored("coach/stories/w01_downstairs_cafe.json"), ".gitignore: 手で作った W50 の JSON は入れる")


def counts_saved(work):
    print("[13][14] AI の回数・音声の字数はすぐ保存")
    r = sm.load_rules()

    class DiskAI(FakeAI):
        """呼ばれた時に、保存された回数を読む。1 回目は予備のモデルへの切り替えを起こす"""
        def __init__(self):
            super().__init__([])
            self.disk = []

        def __call__(self, prompt, schema):
            self.disk.append(sm.publish.read_json(sm.STATE_PATH, {}).get("weeks", {}).get("2027-W05", {}).get("ai_calls"))
            hook = getattr(sm, "EXTRA_CALL", None)
            if self.n == 0 and hook:
                hook()
            return super().__call__(prompt, schema)

    ai = DiskAI()
    sm.run_make(dt.date(2027, 1, 27), apply=True, call=ai, col_path=os.path.join(work, "none.anki2"), rules=r)
    ws = sm.load_state()["weeks"]["2027-W05"]
    ok(ai.disk[:1] == [1], "[13] AI を呼ぶ前に回数を保存してある", ai.disk)
    ok(ws["ai_calls"] == 4, "[13] 予備のモデルへの切り替えも 1 回と数える(3 回 + 1)", ws["ai_calls"])

    d = put_manual("2027-W06", "Indeed.", decision=False)
    fresh = []

    def failing(text, voice, cfg):
        if not os.path.exists(bs.cache_path(text, voice, cfg)):
            fresh.append(text)
            if len(fresh) == 3:
                raise RuntimeError("音声が途中で止まった(試し)")
        return fake_wav(text, voice, cfg)

    bs.tts_wav = failing
    try:
        safe(sm.run_make, dt.date(2027, 2, 3), apply=True, call=FakeAI([]), col_path=os.path.join(work, "none.anki2"),
             rules=r)
    finally:
        bs.tts_wav = fake_wav
    want = len(fresh[0]) + len(fresh[1])
    got = sm.load_state()["weeks"].get("2027-W06", {}).get("tts_chars", 0)
    ok(got == want, "[14] 音声の字数は 1 文作るごとに足して保存(途中で止まっても残る)", (got, want))

    # [14b] 2026-12-09 の総点検:1 回目で 2 話通り、2 回目で AI が混んで呼べない → 通った 2 話は下書きに残り、止まらない
    class BusyAI(FakeAI):
        def __call__(self, prompt, schema):
            if self.n >= 1:
                self.n += 1
                raise RuntimeError("Gemini APIが一時的に混雑しています(試し)")
            return super().__call__(prompt, schema)

    r2 = dict(r, **{"1 回に作る話の数": 2})
    half = raw_answer(w50(), series="Busy Café")
    half["episodes"] = half["episodes"][:2]
    busy = BusyAI([half])
    rc = safe(sm.run_make, dt.date(2027, 2, 17), apply=True, call=busy, col_path=os.path.join(work, "none.anki2"),
              rules=r2)
    draft = sm.publish.read_json(sm.draft_path("2027-W08"), None) or {}
    ok(sorted((draft.get("episodes") or {}).keys()) == ["1", "2"],
       "[14b] AI が混んで呼べなくても、通った話は下書きに残る", sorted((draft.get("episodes") or {}).keys()))
    ok(busy.n == 2 and not isinstance(rc, Exception) and rc != 3, "[14b] 呼べなかった所でその晩は止め、思わぬ誤りにしない", (busy.n, rc))


def col_trial_no_write(work):
    print("[12] --col の試しは story_state.json を書かない")
    colp = make_col(os.path.join(work, "trial"))
    put_manual("2027-W07")
    real_state = sm.STATE_PATH
    before = open(real_state, "rb").read()
    old = sys.argv
    try:
        sys.argv = ["story_put.py", "--col", colp, "--apply", "--today", "2027-02-14", "--set", "夜"]
        rc = safe(sp.main)
    finally:
        sys.argv = old
    ok(rc == 0 and open(real_state, "rb").read() == before, "[12] --data-dir が無ければ本物の状態を書かない", rc)
    d = os.path.join(work, "dd")
    os.makedirs(d)
    shutil.copy2(sm.STATE_PATH, os.path.join(d, "story_state.json"))
    rc = safe(sp.main, ["--col", colp, "--apply", "--today", "2027-02-14", "--set", "夜", "--data-dir", d])
    dd = sm.publish.read_json(os.path.join(d, "story_state.json"), {})
    ok(rc == 0 and open(real_state, "rb").read() == before
       and bool(dd.get("weeks", {}).get("2027-W07", {}).get("put_at")),
       "[12] --data-dir を渡した時はその場所に書く", rc)
    # main が置き場を差し替えたので戻す
    sm.redirect(work)


def morning_guard(work):
    print("[16] 朝の組は 4:30 だけ・学んだ後は入れない")
    r = sm.load_rules()
    colp = make_col(os.path.join(work, "morning"))
    put_manual("2027-W08")
    mon = dt.date(2027, 2, 22)
    safe(sp.run_put, mon, "朝", apply=True, col_path=colp, rules=r, **morning(mon, dt.time(12, 0)))
    ok(not sm.load_state()["weeks"]["2027-W08"].get("put_at"), "[16] 12:00 の朝の組では入れない")
    from anki.collection import Collection
    col = Collection(colp)
    cid = col.db.scalar("select id from cards limit 1")
    ms = int(dt.datetime.combine(mon, dt.time(4, 10)).timestamp() * 1000)
    col.db.execute("insert into revlog (id, cid, usn, ease, ivl, lastIvl, factor, time, type) "
                   "values (?, ?, -1, 3, 1, 0, 2500, 1000, 0)", ms, cid)
    col.close(downgrade=False)
    safe(sp.run_put, mon, "朝", apply=True, col_path=colp, rules=r, **morning(mon))
    ok(not sm.load_state()["weeks"]["2027-W08"].get("put_at"), "[16] 今日もう学んでいたら朝でも入れない")
    col = Collection(colp)
    col.db.execute("delete from revlog where id = ?", ms)
    col.close(downgrade=False)
    safe(sp.run_put, mon, "朝", apply=True, col_path=colp, rules=r, **morning(mon))
    ok(bool(sm.load_state()["weeks"]["2027-W08"].get("put_at")), "[16] 4:30 で学ぶ前なら入れる")


def real_path(work):
    print("[10][11] 本物の流れ(同期は偽物):落ちたら写しへ戻す・同期の後に送っていない行が残れば止める")
    r = sm.load_rules()
    wr = os.path.join(work, "real")
    os.makedirs(wr)
    colp = make_col(wr)
    saved = {k: getattr(common, k) for k in ("COL_PATH", "BACKUP_DIR", "load_auth", "sync", "sync_media")}
    orig_put, orig_restore = sp.put_into, tidy_cards.restore
    restored = []
    mode = {"sync": "ok"}

    imported = []

    def fake_sync(col, auth, **k):
        if mode["sync"] == "raise" and imported:
            raise RuntimeError("同期が切れた(試し)")
        if mode["sync"] == "ok":
            for t in ("notes", "cards", "decks", "notetypes", "graves"):
                col.db.execute(f"update {t} set usn = 0 where usn = -1")
        return col, "NORMAL_SYNC"

    def cards():
        from anki.collection import Collection
        c = Collection(colp)
        try:
            return c.card_count()
        finally:
            c.close(downgrade=False)

    def boom(col, data, rules, out):
        orig_put(col, data, rules, out)
        raise RuntimeError("取り込みの後に落ちた(試し)")

    def full_mark(col, data, rules, out):
        return dict(orig_put(col, data, rules, out), 全同期の印が進んだ=True)

    def marked(col, data, rules, out):
        imported.append(1)
        return orig_put(col, data, rules, out)

    common.COL_PATH, common.BACKUP_DIR = colp, os.path.join(wr, "backup")
    common.load_auth = lambda: "auth"
    common.sync, common.sync_media = fake_sync, (lambda col, auth, **k: None)
    tidy_cards.restore = lambda dst: (restored.append(dst), orig_restore(dst))
    sun = dt.date(2027, 2, 28)
    put_manual("2027-W09")
    try:
        mode["sync"] = "ok"
        sm_ok = cards()
        for name, put, sync_mode, kind in (("取り込みの後に落ちた", boom, "ok", "[10]"),
                                           ("全同期の印が進んだ", full_mark, "ok", "[11]"),
                                           ("同期が切れた", marked, "raise", "[10]")):
            mode["sync"] = sync_mode
            imported.clear()
            sp.put_into = put
            n0, k0 = cards(), len(restored)
            e = safe(sp.run_put, sun, "夜", apply=True, rules=r)
            ok(isinstance(e, Exception) and cards() == n0 and len(restored) == k0 + 1
               and not os.path.exists(colp + "-wal") and not sm.load_state()["weeks"]["2027-W09"].get("put_at"),
               f"{kind} {name} → 写しへ戻す(tidy_cards.restore)・入れた印なし", (e, cards(), n0, restored))
        sp.put_into = orig_put
        mode["sync"] = "keep"  # 同期しても usn -1 が残る
        e = safe(sp.run_put, sun, "夜", apply=True, rules=r)
        ok(isinstance(e, common.CoachStop) and not sm.load_state()["weeks"]["2027-W09"].get("put_at"),
           "[10] 同期の後に送っていない行が残れば止める・入れた印なし", e)
        mode["sync"] = "ok"
        e = safe(sp.run_put, sun, "夜", apply=True, rules=r)
        ok(e == 0 and bool(sm.load_state()["weeks"]["2027-W09"].get("put_at")) and cards() > sm_ok,
           "[10] 送り切れたら入れた印を付ける", e)
    finally:
        for k, v in saved.items():
            setattr(common, k, v)
        sp.put_into, tidy_cards.restore = orig_put, orig_restore


def pythonw_guard(work):
    print("[5] pythonw の守り")
    old, argv = sys.stdout, sys.argv
    try:
        sys.stdout = None
        sys.argv = ["story_make.py", "--today", "2026-12-08"]
        rc = sm.main()
        sys.argv = ["story_put.py", "--today", "2026-12-08"]
        rc2 = sp.main()
    finally:
        sys.stdout, sys.argv = old, argv
    ok(rc == 0 and rc2 == 0, "stdout が無くても止まらない", (rc, rc2))


def names_tags(work):
    print("[名前の札] 話し手の名前(2026-12-11)")
    import story_names
    from anki.collection import Collection
    d = w50()
    ok(bs.speaker_names(d, d["episodes"][0]) == {"Mia": "ミア", "Ken": "ケン"},
       "listen_ja の行の頭から名前を取る", bs.speaker_names(d, d["episodes"][0]))
    d2 = copy.deepcopy(d)
    d2["cast"] = [{"name": "Mia", "ja_name": "ミア2"}]
    ok(bs.speaker_names(d2, d2["episodes"][0])["Mia"] == "ミア2", "登場人物の表があればそれを先に使う")
    f = bs.note_fields(d, d["episodes"][0])
    ok(">ミア</div>" in f["Listen"] and ">ケン</span>" in f["ListenAudio"] and ">ミア</div>" in f["Lines"],
       "聞くの吹き出し・表の丸・声の吹き出しに名前が出る")
    ok("ミア" not in bs.note_fields(d, d["episodes"][0], names=False)["ListenAudio"], "names=False は札なし")
    w = os.path.join(work, "names")
    path = make_col(w)
    sm.publish.write_json(os.path.join(sm.STORIES_DIR, "w50_names.json"), d)
    try:
        col = Collection(path)
        todo, odd = story_names.plan(col)
        ok(not todo and not odd, "新しく作った週は札があるので書く物が無い", (len(todo), odd))
        old = bs.note_fields(d, d["episodes"][1], names=False)
        guid = story_names.genanki.guid_for("mokan-story", d["series"], d["week"], 2)
        nid = col.db.scalar("select id from notes where guid = ?", guid)
        note = col.get_note(nid)
        note["Listen"], note["ListenAudio"] = old["Listen"], "手で直した中身"
        col.update_notes([note])
        todo, odd = story_names.plan(col)
        ok(len(todo) == 1 and todo[0][1] == "Listen" and len(odd) == 1,
           "札の無い形は書く・作った時と違う欄は書かずに出す", (todo, odd))
        col.close(downgrade=False)
        story_names.main(["--col", path, "--apply"])
        col = Collection(path)
        note = col.get_note(nid)
        ok(">ミア</div>" in note["Listen"] and note["ListenAudio"] == "手で直した中身",
           "--apply で札の無い欄だけ書いた")
        col.close(downgrade=False)
    finally:
        os.remove(os.path.join(sm.STORIES_DIR, "w50_names.json"))


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    work = tempfile.mkdtemp(prefix="story_test_")
    try:
        setup(work)
        for name, fn in (("関所", gates), ("置き場", storage), ("位置と流れ", lambda: positions_and_flow(work)),
                         ("回数と字数", lambda: counts_saved(work)), ("--col", lambda: col_trial_no_write(work)),
                         ("朝の組", lambda: morning_guard(work)), ("本物の流れ", lambda: real_path(work)),
                         ("pythonw", lambda: pythonw_guard(work)),
                         ("名前の札", lambda: names_tags(work))):
            try:
                fn()
            except Exception as e:  # noqa: BLE001 — 1 つが落ちても残りを回す(落ちた物は NG に数える)
                ok(False, f"{name} の試験が途中で落ちた", repr(e))
    finally:
        shutil.rmtree(work, ignore_errors=True)
    print(f"\n{'全部 OK' if not FAILS else f'NG {len(FAILS)} 件: {FAILS}'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
