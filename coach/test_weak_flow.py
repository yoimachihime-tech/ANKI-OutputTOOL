"""03 の弱点の型の残りの作り(種類の表・取り込みへのつなぎ・音声の欄・面を開ける・作り直し)の試験。
本物の AI・TTS・シート・本物のコレクションには触らない(偽の AI と、一時のフォルダに作る小さなコレクションだけ)。
正解は作る前に手で付けた(当たり = 落ちる・開ける・候補になる / 当たりでない = 通る・開けない・候補にならない)。

python coach/test_weak_flow.py
"""
import copy
import importlib.util
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import zipfile

sys.stdout.reconfigure(encoding="utf-8")
TMP = tempfile.mkdtemp(prefix="test_weak_flow_")
os.environ["LOCALAPPDATA"] = TMP  # 記録・帳面は一時のフォルダへ(本物の AnkiCoach に書かない)
os.environ.setdefault("SHEETS_WRITER_CREDENTIALS", "dummy")
HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(1, REPO)
import capture  # noqa: E402
import common  # noqa: E402
import gemini_client as gc  # noqa: E402
import weak_make as wm  # noqa: E402
import weak_open as wo  # noqa: E402
import weak_rebuild as wr  # noqa: E402
import weak_type as wt  # noqa: E402

assert common.DATA_DIR.startswith(TMP)
BAD = 0


def ok(name, cond, extra=""):
    global BAD
    BAD += not cond
    print(("OK " if cond else "NG ") + name + (f"  ({extra})" if extra and not cond else ""))


# ---------------------------------------------------------------------------
# 偽の AI:頼まれた面の形ごとに、関所を通る面を返す
# ---------------------------------------------------------------------------
GOOD = {
    "discriminate": {"ja": "住民は新しい料金に反対した。", "sentence": "The residents ___ the new fee.",
                     "choices": ["objected", "opposed to", "opposed"], "answer": "opposed"},
    "blank": {"ja": "会場が満員だったので何百人も断られた。", "sentence": "Hundreds of people were ___ because the hall was full.",
              "answer": "turned away"},
    "say": {"pattern": "get back to + 人", "ja": "彼女は昨日私に折り返し連絡をくれた。", "answer": "She got back to me yesterday.",
            "checks": ["人を入れた", "過去の形にした"]},
    "meaning": {"word": "get back to", "example": "Let me get back to you later.", "answer": "後で連絡する"},
}


def forms_of(schema):
    faces = schema["properties"]["faces"]
    return faces["required"]


def solve_answer(schema, known=None, **over):
    """K3(AI に表だけ解かせる)の偽の答え。既定は正解どおり・食い違い無し(known = 形 → 面。無ければ GOOD)。
    over で形ごとの答えを上書き(例: blank={"mismatch": True})。"""
    out = {}
    for f in forms_of(schema):
        face = (known or {}).get(f) or GOOD[f]
        out[f] = dict({"answer": face.get("answer", ""), "two_correct": False, "two_correct_reason": "",
                       "mismatch": False, "mismatch_reason": ""}, **over.get(f, {}))
    return json.dumps({"faces": out}, ensure_ascii=False)


def good_answer(schema, **over):
    if wm.is_solve_schema(schema):
        return solve_answer(schema)
    d = {"faces": {f: copy.deepcopy(over.get(f, GOOD[f])) for f in forms_of(schema)}}
    if "key" in schema["properties"]:
        d.update(key="oppose", why="なぜ", detail="くわしく")
    return json.dumps(d, ensure_ascii=False)


class Script:
    """答えを順に返す偽の AI。答えは関数(schema → 文字列)か文字列。呼ばれた頼みを覚える。
    K3(表だけ解かせる)の呼び出しは別に数える(k3_prompts)。K3 の答えは k3=[...] の順(無ければ、最後に返した面の
    正解どおり・食い違い無し)。"""
    def __init__(self, *answers, k3=()):
        self.answers = list(answers)
        self.k3 = list(k3)
        self.prompts, self.schemas, self.k3_prompts, self.k3_schemas = [], [], [], []
        self.known = {}

    def __call__(self, prompt, api_key, model, response_schema=None):
        if wm.is_solve_schema(response_schema):
            self.k3_prompts.append(prompt)
            self.k3_schemas.append(response_schema)
            a = self.k3.pop(0) if self.k3 else None
            if a is None:
                return solve_answer(response_schema, self.known)
            return a(response_schema) if callable(a) else a
        self.prompts.append(prompt)
        self.schemas.append(response_schema)
        a = self.answers.pop(0) if self.answers else (lambda s: good_answer(s))
        text = a(response_schema) if callable(a) else a
        try:
            for f, face in (json.loads(text).get("faces") or {}).items():
                if isinstance(face, dict):
                    self.known[f] = face
        except (ValueError, AttributeError):
            pass
        return text


TABLE = wm.load_table()


def mk(script, kind="文法の取り違え", **kw):
    return wm.make_item(kind, "材料の文 MATERIAL-X", "k", "m", guid_src="src-1", call=script, table=TABLE, **kw)


def t_table():
    print("--- 種類の表と経路")
    want = {"単語": "今の型", "表現": "表現", "英文の正しい文": "記録だけ", "英文の誤り": "あなたの英文の誤り",
            "文法の質問": "文法の取り違え", "Tips": "今の型", "表に無い種類": "今の型"}
    got = {k: wm.route(k, TABLE) for k in want}
    ok("経路の選び 7 通り", got == want, str(got))
    for name, k in TABLE["kinds"].items():
        ok(f"頼みの文がある: {name}", os.path.exists(os.path.join(HERE, k["prompt"])))
    bad = copy.deepcopy(TABLE)
    bad["routes"]["表現"] = "無い種類"
    p = os.path.join(TMP, "bad_kinds.json")
    with open(p, "w", encoding="utf-8") as f:
        json.dump(bad, f, ensure_ascii=False)
    try:
        wm.load_table(p)
        ok("経路の行き先が無い表は読めない", False)
    except ValueError:
        ok("経路の行き先が無い表は読めない", True)
    bad = copy.deepcopy(TABLE)
    bad["kinds"]["表現"]["faces"] = ["blank", "draw"]
    with open(p, "w", encoding="utf-8") as f:
        json.dump(bad, f, ensure_ascii=False)
    try:
        wm.load_table(p)
        ok("知らない面の形の表は読めない", False)
    except ValueError:
        ok("知らない面の形の表は読めない", True)
    # 新しい種類は表に 1 行+頼みの文 1 つで足せる(コードは直さない)
    new = copy.deepcopy(TABLE)
    new["kinds"]["前置詞"] = {"prompt": "prompts/weak_grammar_mixup.txt", "faces": ["blank"]}
    new["routes"]["文法の質問"] = "前置詞"
    s = Script()
    item = wm.make_item("前置詞", "m", "k", "m", guid_src="x", call=s, table=new)
    ok("新しい種類が表だけで作れる", [f["form"] for f in item["faces"]] == ["blank"] and wm.route("文法の質問", new) == "前置詞")


def t_tts_fields():
    print("--- 音声の欄(名前が Say で終わる欄 + 今の選び)")
    want = {
        "Vocab (単語 v1)": (["Word", "Reading", "POS", "Meaning", "Example", "ExampleJA", "ExampleBlank", "Note"], {"Example"}),
        "Grammar Multi": (["Pattern", "Question", "Choices", "Answer", "Example", "ExampleJA", "Why", "WhyNot", "ExampleBlank",
                           "AnswerPlain", "AnswerJA"], {"Answer", "Example"}),
        "ATSU 習熟用 v2": (["DeckTitle", "Num", "I1Badge", "I1PatternEN", "I1PatternJP", "I1Ex1EN", "I1Ex1JP", "I1Ex2EN", "I1Ex2JP",
                          "I1Ex3EN", "I1Ex3JP", "I1Ex4EN", "I1Ex4JP", "I1Tip", "Source", "AllAudio"],
                         {"I1Ex1EN", "I1Ex2EN", "I1Ex3EN", "I1Ex4EN"}),
        "DailyConversation": (["Pattern", "Question", "Choices", "Answer", "Example", "ExampleJA", "Why", "WhyNot", "Score"],
                              {"Answer", "Example"}),
        "母艦 Tips v1": (["English", "Memo", "Source"], {"English"}),
        "母艦 弱点 v1": (wt.FIELDS, {"F1Say", "F2Say", "F3Say", "F4Say"}),
    }
    for name, (fields, w) in want.items():
        got = {f for f in fields if capture.is_tts_field(f)}
        ok(f"音声の欄: {name}", got == w, str(sorted(got)))


def t_make_item():
    print("--- 関所と 1 回の作り直し(偽の AI)")
    s = Script()
    it = mk(s)
    ok("1 回目で通る: 呼び 1 回・面 3", len(s.prompts) == 1 and [f["form"] for f in it["faces"]] == ["discriminate", "blank", "say"]
       and not it["dropped"] and not it["redone"])
    ok("頼みに材料・面の説明・共通の決まりが入る", "MATERIAL-X" in s.prompts[0] and "面 3「say」" in s.prompts[0]
       and "英検 2 級" in s.prompts[0] and "{{" not in s.prompts[0])
    ok("答えの形は面の形から組む", forms_of(s.schemas[0]) == ["discriminate", "blank", "say"])
    leak = dict(GOOD["blank"], sentence="We were turned away, and they were ___ too.")
    s = Script(lambda sc: good_answer(sc, blank=leak))
    it = mk(s)
    ok("穴の面が K1 で落ち、作り直しで直る: 呼び 2 回・面 3", len(s.prompts) == 2 and len(it["faces"]) == 3
       and it["redone"] == ["blank"] and not it["dropped"])
    ok("作り直しの頼みは落ちた面だけ", forms_of(s.schemas[1]) == ["blank"] and "K1" in s.prompts[1]
       and "key" not in s.schemas[1]["properties"])
    s = Script(lambda sc: good_answer(sc, blank=leak), lambda sc: good_answer(sc, blank=leak))
    it = mk(s)
    ok("作り直しでも落ちた面は外す: 面 2(見分ける・場面で言う)", [f["form"] for f in it["faces"]] == ["discriminate", "say"]
       and it["dropped"][0][0] == "blank")
    nochoice = dict(GOOD["discriminate"], answer="disagreed")
    s = Script(lambda sc: good_answer(sc, discriminate=nochoice), lambda sc: good_answer(sc, discriminate=nochoice))
    it = mk(s)
    ok("面 1 が外れたら後ろが繰り上がる", it["faces"][0]["form"] == "blank" and len(it["faces"]) == 2)
    allbad = {"discriminate": nochoice, "blank": leak, "say": {"pattern": "x"}}
    s = Script(lambda sc: good_answer(sc, **allbad), lambda sc: good_answer(sc, **allbad))
    try:
        mk(s)
        ok("全部の面が落ちたら失敗(ValueError)", False)
    except ValueError:
        ok("全部の面が落ちたら失敗(ValueError)", len(s.prompts) == 2)
    s = Script()
    it = mk(s, kind="あなたの英文の誤り", original="i saw the movie", corrected="I saw the movie.")
    ok("K6 大小・句読点だけの直しは AI を呼ばずに作らない", it.get("skip", "").startswith("K6") and not s.prompts)
    s = Script(lambda sc: good_answer(sc, say={"pattern": "x", "topics": []}))
    it = mk(s)
    ok("形が崩れた面(欄が足りない)は作り直す", len(s.prompts) == 2 and it["redone"] == ["say"] and len(it["faces"]) == 3)
    s = Script(lambda sc: good_answer(sc, blank=leak), "これは JSON ではない")
    it = mk(s)
    ok("作り直しの答えが読めなければその面を外す", len(s.prompts) == 2 and [f["form"] for f in it["faces"]] == ["discriminate", "say"])
    dup = dict(GOOD["say"], answer="Hundreds of people were turned away because the hall was full.", pattern="turn away + 人")
    s = Script(lambda sc: good_answer(sc, say=dup))
    it = mk(s)
    ok("K4 ほかの面と同じ文は作り直す", it["redone"] == ["say"] and len(it["faces"]) == 3)
    s = Script(lambda sc: good_answer(sc, discriminate=dict(GOOD["discriminate"], ja="<b>住民</b>は反対した。")))
    it = mk(s)
    ok("HTML の飾りは外す", it["faces"][0]["ja"] == "住民は反対した。")
    a = mk(Script())["faces"][0]["choices"]
    b = mk(Script())["faces"][0]["choices"]
    ok("選択肢の並びは鍵から決まる(呼ぶたびに同じ)・答えを含む", a == b and "opposed" in a and sorted(a) == sorted(GOOD["discriminate"]["choices"]))
    try:
        mk(Script("壊れた答え"))
        ok("1 回目の答えが読めなければ行の失敗(ValueError)", False)
    except ValueError:
        ok("1 回目の答えが読めなければ行の失敗(ValueError)", True)

    def raise_call(*a, **k):
        raise gc.GeminiCallError("上限")
    try:
        mk(raise_call)
        ok("呼ぶ段の失敗はそのまま投げる(行の失敗に数えない)", False)
    except gc.GeminiCallError:
        ok("呼ぶ段の失敗はそのまま投げる(行の失敗に数えない)", True)


# ---------------------------------------------------------------------------
# 取り込みへのつなぎ
# ---------------------------------------------------------------------------
FAKE = {
    "word": {"word": "get on with", "reading": "", "pos": "phrasal verb", "meaning": "仲良くやる",
             "example": "We get on with them.", "example_ja": "仲良くしている。", "example_blank": "", "note": ""},
    "shu": {"pattern": "be into ~", "meaning": "~にはまっている", "examples": [["I'm into jazz.", "ジャズにはまっている。"]],
            "expl": "", "source_label": "", "source_key": ["sentence", "i'm into jazz."]},
    "grammar": [{"pattern": "選択問題", "question": "q?", "choices": "", "answer": "(A) a", "example": "", "example_ja": "",
                 "why": "", "whynot": "", "topic_key": "since for", "note_index": 0, "batch_key": "b1"}],
}
CORR = [
    {"original": "I'm into jazz.", "corrected": "I'm into jazz.", "category": "誤りなし", "explanation": ""},
    {"original": "I have lived here since three years.", "corrected": "I have lived here for three years.",
     "category": "文法", "explanation": "期間は for", "similar_expressions": []},
    {"original": "I saw teh movie.", "corrected": "I saw the movie.", "category": "語彙", "explanation": "つづり",
     "similar_expressions": []},
]


class FakeGC:
    def __init__(self):
        self.calls = []

    def install(self):
        def rec(name, value):
            def f(*a, **k):
                self.calls.append(name)
                return copy.deepcopy(value)
            return f
        self.saved = {n: getattr(gc, n) for n in ("generate_vocab_cards_from_words", "generate_shuujuku_item_from_phrases",
                                                   "generate_grammar_multi_items_from_question", "translate_to_japanese",
                                                   "correct_english_text", "generate_shuujuku_items_from_sentences", "call_gemini")}
        gc.generate_vocab_cards_from_words = rec("vocab", [FAKE["word"]])
        gc.generate_shuujuku_item_from_phrases = rec("phrase", FAKE["shu"])
        gc.generate_grammar_multi_items_from_question = rec("grammar", FAKE["grammar"])
        gc.translate_to_japanese = rec("translate", ["メモ"])
        gc.correct_english_text = rec("correct", CORR)
        gc.generate_shuujuku_items_from_sentences = rec("sentences", [FAKE["shu"]])
        gc.call_gemini = rec("group", '{"groups": [[1], [2]]}')
        self.saved_default = wm._default_call

        def weak_call(prompt, api_key, model, response_schema=None):
            self.calls.append("weak")
            return good_answer(response_schema)
        wm._default_call = weak_call
        return self

    def restore(self):
        for n, v in self.saved.items():
            setattr(gc, n, v)
        wm._default_call = self.saved_default


ROWS = [
    {"kind": "単語", "text": "get on with", "context": "", "source": "s"},
    {"kind": "表現", "text": "get back to", "context": "I'll get back to you.", "source": "s"},
    {"kind": "表現", "text": "be into\nbe keen on", "context": "", "source": "s"},
    {"kind": "文法の質問", "text": "since と for の違いは?", "context": "", "source": "s"},
    {"kind": "Tips", "text": "Read aloud.", "context": "", "source": "s"},
    {"kind": "英文", "text": "I'm into jazz. I have lived here since three years. I saw teh movie.", "context": "", "source": "s"},
]
CFG = {"gemini_api_key": "k", "gemini_model": "m", "sheets_sheet_name": "添削結果"}


def strip_ids(made):
    s = json.dumps(made, ensure_ascii=False, sort_keys=True)
    return re.sub(r"preview-[0-9a-f-]+", "preview-ID", s)


def load_old_capture():
    """直す前の capture.py(この枝の元のコミット)"""
    src = subprocess.run(["git", "show", "80fd3e6:coach/capture.py"], cwd=REPO, capture_output=True, check=True).stdout
    p = os.path.join(TMP, "capture_old.py")
    with open(p, "wb") as f:
        f.write(src)
    spec = importlib.util.spec_from_file_location("capture_old", p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def new_col(name):
    from anki.collection import Collection
    col = Collection(os.path.join(TMP, name))
    col.decks.id(capture.CAPTURE_DECK)
    return col


def apkg_notes(path):
    d = tempfile.mkdtemp(dir=TMP)
    with zipfile.ZipFile(path) as z:
        z.extract("collection.anki2", d)
    con = sqlite3.connect(os.path.join(d, "collection.anki2"))
    rows = sorted(con.execute("select guid, flds, tags from notes").fetchall())
    con.close()
    return rows


def t_capture():
    print("--- 取り込みへのつなぎ(偽の AI)")
    fake = FakeGC().install()
    try:
        made = {}
        for i, r in enumerate(ROWS):
            fake.calls.clear()
            made[i] = capture.generate_for_row(dict(r), CFG, None, False)
            made[i]["_calls"] = list(fake.calls)
        ok("単語は今の型", "word" in made[0] and "weak" not in made[0])
        ok("表現 1 つ → 新しい型 1・習熟用の AI は呼ばない", len(made[1]["weak"]) == 1 and "phrase" not in made[1]["_calls"]
           and "shuujuku" not in made[1])
        ok("表現 2 つ(別々の組)→ 新しい型 2", len(made[2]["weak"]) == 2 and made[2]["_calls"].count("group") == 1)
        ok("文法の質問 → 新しい型(文法の取り違え)", made[3]["weak"][0]["kind"] == "文法の取り違え" and "grammar" not in made[3])
        ok("Tips は今の型", "tips" in made[4] and "weak" not in made[4])
        m5 = made[5]
        ok("英文: 正しい文は記録だけ(U1)", "shuujuku" not in m5 and len(m5.get("done_records", [])) == 1)
        ok("英文: 大きい誤りは新しい型・小さい直し(1 回目)は記録だけ", len(m5["weak"]) == 1 and m5["weak"][0]["kind"] == "あなたの英文の誤り"
           and len(m5.get("slips", [])) == 1)
        ok("英文: 添削結果の印は 2 行分・DailyConversation のカードは作らない",
           len(m5["daily_mark_ids"]) == 2 and "daily_rows" not in m5)
        ok("英文: 誤りの面の頼みに元の文が入る", m5["weak"][0]["original"] == "I have lived here since three years.")

        # 追記より前に新しい型の AI を呼ぶ(追記の後で止まる窓を広げない)
        order = []
        import sheets_writer
        saved_append = sheets_writer.append_correction_rows
        sheets_writer.append_correction_rows = lambda *a, **k: (order.append("append"), ["id1", "id2"])[1]
        saved_call = wm._default_call
        wm._default_call = lambda p, k, m, response_schema=None: (
            order.append("k3" if wm.is_solve_schema(response_schema) else "weak"), good_answer(response_schema))[1]

        class Sheet:
            spreadsheet_id = "x"
        try:
            out = capture.generate_for_row(dict(ROWS[5]), CFG, Sheet(), True, before_append=lambda: order.append("before"))
        finally:
            sheets_writer.append_correction_rows = saved_append
            wm._default_call = saved_call
        ok("英文の誤り: 新しい型の AI(作る・K3)→ 追記の順", order == ["weak", "k3", "before", "append"]
           and out["daily_mark_ids"] == ["id1", "id2"],
           str(order))

        # 今の動きを変えない:経路を全部「今の型」にすると、直す前の capture.py と同じ中身(条件 6)
        old = load_old_capture()
        all_old = copy.deepcopy(TABLE)
        all_old["routes"] = {k: "今の型" for k in all_old["routes"]}
        saved_load = wm.load_table
        wm.load_table = lambda path=None: all_old
        try:
            same = True
            olds = []
            for r in ROWS:
                fake.calls.clear()
                a = capture.generate_for_row(dict(r), CFG, None, False)
                ca = list(fake.calls)
                fake.calls.clear()
                b = old.generate_for_row(dict(r), CFG, None, False)
                cb = list(fake.calls)
                olds.append(b)
                if strip_ids(a) != strip_ids(b) or ca != cb:
                    same = False
                    print("   違い:", r["kind"], strip_ids(a)[:200], "|", strip_ids(b)[:200])
            ok("経路が全部今の型なら、直す前と同じ中身・同じ AI の呼び方(6 種類)", same)
        finally:
            wm.load_table = saved_load
        col = new_col("build.anki2")
        try:
            entries = [(dict(r), m) for r, m in zip(ROWS, olds)]
            pa, pb = os.path.join(TMP, "a.apkg"), os.path.join(TMP, "b.apkg")
            ca, ra = capture.build_apkg(entries, col, pa, "2026-12-08")
            cb, rb = old.build_apkg(entries, col, pb, "2026-12-08")
            ok("今の型の .apkg のノート(guid・欄・札)が直す前と同じ", apkg_notes(pa) == apkg_notes(pb) and ca == cb,
               f"{ca} / {cb}")
            # 新しい型の組み立て
            entries = [(dict(ROWS[1]), made[1]), (dict(ROWS[5]), {k: v for k, v in made[5].items() if k != "_calls"})]
            pc = os.path.join(TMP, "c.apkg")
            cc, rc = capture.build_apkg(entries, col, pc, "2026-12-08")
            notes = apkg_notes(pc)
            weak_notes = [n for n in notes if len(n[1].split("\x1f")) == len(wt.FIELDS)]
            ok("新しい型のノート 2・札が付く", cc == {"弱点": 2} and len(weak_notes) == 2
               and all("あなたが追加::2026-12-08" in n[2] for n in notes), str(cc))
            k5 = capture.row_key(ROWS[5])
            ok("印の文に小さい直しの数", "小さい直しを記録 1" in capture.status_text(rc[k5]))
            f = dict(zip(wt.FIELDS, weak_notes[0][1].split("\x1f")))
            ok("面 1 だけ表がある(開ける印は空)・Say は英文", f["F1Front"] and not f["Open2"] and f["F1Say"] and "<" not in f["F1Say"])
            # 同じ物をもう一度:前からあるノートは入れない
            from anki.collection import ImportAnkiPackageRequest, ImportAnkiPackageOptions
            col.import_anki_package(ImportAnkiPackageRequest(package_path=pc, options=ImportAnkiPackageOptions()))
            cd, rd = capture.build_apkg(entries, col, os.path.join(TMP, "d.apkg"), "2026-12-08")
            ok("2 回目は前からある(増えるノート 0)", not cd and rd[capture.row_key(ROWS[1])]["existing"] == 1)
            # 帳面:英文の誤りの印(daily_mark_ids)を「Anki出力済み」の待ちに入れる
            st = {capture.row_key(ROWS[5]): {}}
            capture.save_state = lambda s: None
            capture.write_pending_marks = lambda *a, **k: 0
            capture.mark_done([(dict(ROWS[5], status=""), made[5])], rc, st, None, CFG)
            ok("帳面の Anki出力済み の待ちに英文の誤り 2 行", st[k5]["daily_pending"] == made[5]["daily_mark_ids"])
        finally:
            col.close()
    finally:
        fake.restore()


# ---------------------------------------------------------------------------
# 面を開ける決まり(手で作った様子)
# ---------------------------------------------------------------------------
def t_open_rules():
    print("--- 面を開ける決まり")
    rules = wo.load_rules()
    r2, r3 = rules["open"]["2"], rules["open"]["3"]
    S = lambda stab, eases, lapses=0, type_=2, queue=2: {"stability": stab, "eases": eases, "lapses": lapses,  # noqa: E731
                                                         "type": type_, "queue": queue}
    cases = [
        ("面 2: 安定度 8・直近 良い", r2, S(8, [3]), True),
        ("面 2: 安定度 7 ちょうど・直近 良い", r2, S(7.0, [1, 3]), True),
        ("面 2: 安定度 10・直近 簡単", r2, S(10, [4]), True),
        ("面 2: 安定度 6.9", r2, S(6.9, [3]), False),
        ("面 2: 直近 難しい", r2, S(10, [3, 2]), False),
        ("面 2: 直近 もう一度", r2, S(10, [3, 1]), False),
        ("面 2: 答えが無い", r2, S(10, []), False),
        ("面 2: 保留", r2, S(10, [3], queue=-1), False),
        ("面 2: まだ新規", r2, S(10, [3], type_=0, queue=0), False),
        ("面 3: 安定度 25・忘れ 0", r3, S(25, [3]), True),
        ("面 3: 忘れ 1", r3, S(25, [3], lapses=1), False),
        ("面 3: 安定度 20", r3, S(20, [3]), False),
    ]
    for name, rule, st, want in cases:
        ok(name, wo.should_open(rule, st) == want)
    for name, eases, want in [("続けて良い 2 回", [3, 3], True), ("最後の 2 回 簡単と良い", [1, 4, 3], True),
                              ("間に難しい", [3, 2, 3], False), ("1 回だけ", [4], False)]:
        ok("今日の型の候補: " + name, wo.good_streak({"eases": eases, "queue": 2}, 2) == want)
    ok("面 4 は決まりが無い = 開けない", "4" not in rules["open"])


# ---------------------------------------------------------------------------
# 小さなコレクションで:開ける・作り直しの選び・作り直しの書き込み
# ---------------------------------------------------------------------------
def weak_item(kind, src, n_faces=3):
    forms = TABLE["kinds"][kind]["faces"][:n_faces]
    return {"key": src, "kind": kind, "why": "w", "detail": "d", "source": "s", "guid_src": src,
            "faces": [dict(GOOD[f], form=f) for f in forms]}


def build_small_col():
    """03 の行・04 の行。弱点の型のノート 4・Grammar Multi 5・表に無い型 1。"""
    import genanki
    import grammar_multi_builder as gmb
    import build_grammar_multi_v1_updated as gm
    col = new_col("small.anki2")
    for name in ("03 すきま・自分の弱点::文法・用法", "04 帳"):
        col.decks.id(name)
    d00 = genanki.Deck(col.decks.id_for_name(capture.CAPTURE_DECK), capture.CAPTURE_DECK)
    d03 = genanki.Deck(col.decks.id_for_name("03 すきま・自分の弱点::文法・用法"), "03 すきま・自分の弱点::文法・用法")
    d04 = genanki.Deck(col.decks.id_for_name("04 帳"), "04 帳")
    for n, it in enumerate([weak_item("文法の取り違え", f"w{i}") for i in range(4)]):
        for note in wm.build_notes([it], []):
            d00.add_note(note)
    gm_items = [{"pattern": "選択問題", "question": f"Q{i}", "answer": f"A{i}", "topic_key": f"t{i}", "note_index": 0}
                for i in range(6)]
    gdeck = gmb.build_deck(gm_items)
    for i, note in enumerate(gdeck.notes):
        (d04 if i == 5 else d03).add_note(note)
    basic = genanki.Model(1796700099999, "表に無い型", fields=[{"name": "Front"}, {"name": "Back"}],
                          templates=[{"name": "c", "qfmt": "{{Front}}", "afmt": "{{Back}}"}])
    d03.add_note(genanki.Note(model=basic, fields=["x", "y"], guid="nomodel"))
    p = os.path.join(TMP, "small.apkg")
    genanki.Package([d00, d03, d04]).write_to_file(p)
    import import_apkg
    import_apkg.do_import(col, p)
    _ = gm
    return col


def set_card(col, nid, ord_, *, stab=None, lapses=0, eases=(), queue=2):
    from anki.cards import FSRSMemoryState
    cid = col.db.scalar("select id from cards where nid = ? and ord = ?", nid, ord_)
    c = col.get_card(cid)
    c.type, c.queue, c.ivl, c.lapses = 2, queue, int(stab or 1), lapses
    c.due = col.sched.today + 5
    if stab is not None:
        c.memory_state = FSRSMemoryState(stability=stab, difficulty=5.0)
    col.update_card(c)
    for i, e in enumerate(eases):
        col.db.execute("insert into revlog (id, cid, usn, ease, ivl, lastIvl, factor, time, type) values (?,?,?,?,?,?,?,?,?)",
                       1700000000000 + cid % 100000 * 10 + i, cid, -1, e, 1, 1, 0, 1000, 1)
    return cid


def t_small_col():
    print("--- 小さなコレクション:面を開ける・作り直し")
    col = build_small_col()
    try:
        m = col.models.by_name(wt.MODEL_NAME)
        wnids = sorted(col.db.list("select id from notes where mid = ?", m["id"]))
        gnids = sorted(col.db.list("select id from notes where mid = ?", col.models.by_name("Grammar Multi (文法・複数出題形式)")["id"]))
        col.set_config("fsrs", True)
        # 面を開ける:w0 = 開ける(安定度 9・良い)/ w1 = 開けない(安定度 3)/ w2 = 面 2 を開けて済み・面 2 が育った → 面 3
        # w3 = 面 3 まで開けて済み・面 3 で続けて良い → 今日の型の候補
        set_card(col, wnids[0], 0, stab=9, eases=[3, 3])
        set_card(col, wnids[1], 0, stab=3, eases=[3])
        for nid, opens in ((wnids[2], [2]), (wnids[3], [2, 3])):
            note = col.get_note(nid)
            for n in opens:
                note[f"Open{n}"] = "1"
            col.update_note(note)
        set_card(col, wnids[2], 0, stab=30, eases=[3])
        set_card(col, wnids[2], 1, stab=22, eases=[3])
        set_card(col, wnids[3], 2, stab=5, eases=[3, 4])
        rules = wo.load_rules()
        opens, tags = wo.plan(col, rules)
        ok("開ける: w0 の面 2 と w2 の面 3 だけ", sorted(opens) == sorted([(wnids[0], 2), (wnids[2], 3)]), str(opens))
        ok("今日の型の候補: w3 だけ", tags == [wnids[3]], str(tags))
        before = wo.totals(col)
        wo.write(col, opens, tags, rules)
        ok("書いた後の確かめ(カード +2・ノート・記録・全同期の印は同じ・残り 0)", wo.check(col, before, opens, rules) == [],
           str(wo.check(col, before, opens, rules)))
        ok("2 回目は変える物なし", wo.plan(col, rules) == ([], []))

        # 作り直しの選び:g0 忘れ 3 = 候補 / g1 忘れ 2 = 違う / g2 忘れ 5 保留 = 違う / g3 忘れ 4 済みの札 = 違う
        # g4 忘れ 6 = 候補 / g5 忘れ 7 だが 04 帳 = 違う / 表に無い型 忘れ 9 = 違う
        # 弱点の型:w0 の面 1 忘れ 3 = 違う(開けた面だけ)/ w2 の面 2 忘れ 2 = 候補
        set_card(col, gnids[0], 0, stab=2, lapses=3)
        set_card(col, gnids[1], 0, stab=2, lapses=2)
        set_card(col, gnids[2], 0, stab=2, lapses=5, queue=-1)
        set_card(col, gnids[3], 0, stab=2, lapses=4)
        note = col.get_note(gnids[3])
        note.add_tag("母艦::作り直し済み")
        col.update_note(note)
        set_card(col, gnids[4], 0, stab=2, lapses=6)
        set_card(col, gnids[5], 0, stab=2, lapses=7)
        set_card(col, col.db.scalar("select id from notes where guid = 'nomodel'"), 0, stab=2, lapses=9)
        set_card(col, wnids[0], 0, stab=2, lapses=3)
        set_card(col, wnids[2], 1, stab=2, lapses=2)
        # E4:表の行は 03・04。04 帳の g5 も候補(忘れ 7 で先頭・行き先は 04 帳)。03 の動きは行を 03 だけにして前と同じに見る
        # 本物の表は、04 の分け方と行き先のユーザーの答えまで 03 だけ(2026-12-09)= 試験の中で 03・04 にして見る
        ok("E4 表の範囲の行は並びで、03 を含む", "03" in rules["rebuild"]["rows"], str(rules["rebuild"].get("rows")))
        rules_t = copy.deepcopy(rules)
        rules_t["rebuild"]["rows"] = ["03", "04"]
        c34 = wr.candidates(col, rules_t, {})
        ok("E4 04 帳の g5 も候補(先頭・行き先は 04 帳)", [c["nid"] for c in c34] == [gnids[5], gnids[4], gnids[0], wnids[2]]
           and c34[0]["did"] == col.decks.id_for_name("04 帳"), str([(c["nid"], c["did"]) for c in c34]))
        rules = copy.deepcopy(rules_t)
        rules["rebuild"]["rows"] = ["03"]
        cands = wr.candidates(col, rules, {})
        want = [gnids[4], gnids[0], wnids[2]]
        ok("作り直しの候補(忘れの多い順): g4・g0・w2", [c["nid"] for c in cands] == want, str([(c["nid"], c["lapses"]) for c in cands]))
        rules2 = copy.deepcopy(rules)
        rules2["rebuild"]["max_per_day"] = 2  # 1 日の上限の仕組みを 2 で確かめる(表の値は 8 = U2)
        picks, n_all, done = wr.pick(col, rules2, {}, "2026-12-08")
        ok("1 日 2 ノートまで", [c["nid"] for c in picks] == want[:2] and n_all == 3 and done == 0)
        st = {col.get_note(gnids[4]).guid: {"fails": 3}}
        ok("3 回作れなかったノートは飛ばす", [c["nid"] for c in wr.candidates(col, rules, st)] == want[1:])

        # 作り直しの書き込み(偽の AI)
        s = Script()
        made = wr.make_items(col, picks, rules, CFG, {}, call=s, table=TABLE)
        ok("作り直しの AI は候補ごとに 1 回・頼みに元のカードの中身", len(s.prompts) == 2 and "Q4" in s.prompts[0])
        apkg = os.path.join(TMP, "rebuild.apkg")
        wr.build_apkg(made, rules, apkg)
        before = wr.totals(col)
        w = wr.write(col, made, apkg, rules, "2026-12-08")
        probs = wr.check(col, before, made, w, rules)
        ok("作り直しの確かめ(ノート +2・カード +2・元は保留+札・同じデッキ・全同期の印は同じ)", probs == [], str(probs))
        picks2, _n, done2 = wr.pick(col, rules2, {}, "2026-12-08")
        ok("同じ日の 2 回目は 0(今日もう 2)", picks2 == [] and done2 == 2)
        picks3, _n, _d = wr.pick(col, rules2, {}, "2026-12-09")
        ok("次の日は残りの w2", [c["nid"] for c in picks3] == [wnids[2]])
        # 弱点の型の作り直しは同じ種類(Kind の欄)
        made3 = wr.make_items(col, picks3, rules, CFG, {}, call=Script(), table=TABLE)
        ok("弱点の型の作り直しは同じ種類", made3 and made3[0][1]["kind"] == "文法の取り違え")
    finally:
        col.close()


def t_scripts_guard():
    print("--- 新しい台本の守り(pythonw・思わぬ誤り)")
    for name in ("weak_open.py", "weak_rebuild.py"):
        src = open(os.path.join(HERE, name), encoding="utf-8").read()
        ok(f"{name}: pythonw の守り", "if sys.stdout is not None:" in src)
        ok(f"{name}: 思わぬ誤りを traceback で残し 3 で止まる", "traceback.format_exc()" in src and "sys.exit(3)" in src)
    # 本物の台本を pythonw と同じ形(画面なし)で、壊れた写しに回して、終了コード 3 と記録を見る
    bad = os.path.join(TMP, "not_a_col.anki2")
    with open(bad, "w") as f:
        f.write("x")
    env = dict(os.environ, LOCALAPPDATA=TMP)
    code = ("import sys,runpy; sys.stdout=None; sys.argv=['weak_open.py','--col',%r]; "
            "runpy.run_path(%r, run_name='__main__')") % (bad, os.path.join(HERE, "weak_open.py"))
    r = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True)
    log = open(os.path.join(TMP, "AnkiCoach", "coach.log"), encoding="utf-8").read()
    ok("画面なしで思わぬ誤り → 終了コード 3・記録に traceback", r.returncode == 3 and "Traceback" in log, f"code {r.returncode}")


# ---------------------------------------------------------------------------
# 置く前の見直しの直し(S1・S2・A・C・D・F)とユーザーの決め(U1・U2)。2026-12-08 夜
# 直す前の作りでは落ち、直した後に通る(正解は直す前に手で付けた)
# ---------------------------------------------------------------------------
def guard(name, fn):
    try:
        fn()
    except Exception as e:  # noqa: BLE001 — 直す前の作りは例外で落ちる = NG として数える
        ok(name, False, f"{type(e).__name__}: {e}")


class FakeSheet:
    spreadsheet_id = "x"


def import_notes(col, deck_name, notes):
    import genanki
    import import_apkg
    d = genanki.Deck(col.decks.id(deck_name), deck_name)
    for n in notes:
        d.add_note(n)
    p = os.path.join(TMP, f"imp_{abs(hash(deck_name)) % 10**8}_{len(notes)}_{col.note_count()}.apkg")
    genanki.Package([d]).write_to_file(p)
    import_apkg.do_import(col, p)


def gm_notes(prefix, n):
    import grammar_multi_builder as gmb
    items = [{"pattern": "選択問題", "question": f"{prefix}Q{i}", "answer": f"A{i}", "topic_key": f"{prefix}t{i}",
              "note_index": 0} for i in range(n)]
    return gmb.build_deck(items).notes


def to_filtered(col, cid, fid):
    col.db.execute("update cards set odid = did, did = ? where id = ?", fid, cid)


def t_s1():
    print("--- S1 選択肢と答えの大小の食い違い")

    def a():
        it = mk(Script(lambda sc: good_answer(sc, discriminate=dict(GOOD["discriminate"], answer="Opposed"))))
        face = it["faces"][0]
        ok("S1 答えの大小を選択肢の文字に合わせる(Opposed → opposed)", face["answer"] == "opposed", face["answer"])
        wt.note_fields(it)
        ok("S1 描ける(note_fields が落ちない)", True)
    guard("S1 答えの大小を選択肢の文字に合わせる", a)

    def b():
        broken = {"key": "k", "kind": "文法の取り違え", "guid_src": "b", "faces": [
            {"form": "discriminate", "ja": "j", "sentence": "I ___ it.", "choices": ["do", "did"], "answer": "done"}]}
        good = {"key": "k", "kind": "文法の取り違え", "guid_src": "g", "faces": [dict(GOOD["blank"], form="blank")]}
        ok("S1 描けない中身の行を組み立ての前に見つける", bool(capture.weak_render_error({"weak": [broken]}))
           and capture.weak_render_error({"weak": [good]}) == "" and capture.weak_render_error({"word": [1]}) == "")
    guard("S1 描けない中身の行を組み立ての前に見つける", b)

    def c():
        # 関所は通るが描けない面(答えが選択肢に大小違いで 2 つ以上 = 作り直しても直らない)は面ごと外す
        orig = wt.FORMS["blank"]
        calls = []

        def boom(f):
            calls.append(1)
            raise ValueError("描けない")
        wt.FORMS["blank"] = boom
        try:
            it = mk(Script())
        finally:
            wt.FORMS["blank"] = orig
        ok("S1 描けない面は関所の「形が崩れている」で外す(他の面は残る)",
           [f["form"] for f in it["faces"]] == ["discriminate", "say"] and it["dropped"][0][0] == "blank", str(it.get("dropped")))
    guard("S1 描けない面は関所で外す", c)


def slips_lines():
    p = os.path.join(common.DATA_DIR, "small_slips.jsonl")
    if not os.path.exists(p):
        return []
    return [json.loads(x) for x in open(p, encoding="utf-8") if x.strip()]


def t_s2():
    print("--- S2 小さい直しは記録して数える")
    fake = FakeGC().install()
    import sheets_writer
    saved_append = sheets_writer.append_correction_rows
    sheets_writer.append_correction_rows = lambda *a, **k: [f"id-{len(a[2])}"] * len(a[2])
    try:
        def run(ts, original, corrected, apply=True):
            gc.correct_english_text = lambda *a, **k: [{"original": original, "corrected": corrected, "category": "文法",
                                                       "explanation": "三単現", "similar_expressions": []}]
            row = {"kind": "英文", "text": original, "context": "", "source": "s", "timestamp": ts}
            return capture.generate_for_row(row, CFG, FakeSheet(), apply), capture.row_key(row)

        def a():
            n0 = len(slips_lines())
            out1, k1 = run("t1", "He go to school.", "He goes to school.")
            lines = slips_lines()
            ok("S2 1 回目は記録だけ(カードにしない・記録 1 行)", not out1.get("weak") and len(out1.get("slips", [])) == 1
               and len(lines) == n0 + 1, str(out1.keys()))
            last = lines[-1]
            ok("S2 記録の欄(直す前の語・直した後の語・文・日時・元の行の id)",
               last.get("before") == "go" and last.get("after") == "goes" and last.get("sentence") == "He go to school."
               and last.get("at") and last.get("id") == k1, str(last))
            out1b, _ = run("t1", "He go to school.", "He goes to school.")
            ok("S2 同じ行(同じ id)をもう一度作っても二重に数えない・書かない",
               not out1b.get("weak") and len(slips_lines()) == n0 + 1)
            out2, _ = run("t2", "He Go to school.", "He goes to school.")
            ok("S2 2 回目(別の行・大小違いの同じ組)はカードにする", len(out2.get("weak", [])) == 1 and not out2.get("slips")
               and out2["weak"][0]["kind"] == "あなたの英文の誤り", str(out2.keys()))
            ok("S2 2 回目も記録に足す", len(slips_lines()) == n0 + 2)
        guard("S2 1 回目は記録・2 回目でカード", a)

        def b():
            p = os.path.join(common.DATA_DIR, "small_slips.jsonl")
            import datetime as dt
            old = (dt.datetime.now() - dt.timedelta(days=100)).isoformat(timespec="seconds")
            with open(p, "a", encoding="utf-8") as f:
                f.write(json.dumps({"before": "walk", "after": "walked", "sentence": "I walk there.", "at": old,
                                    "id": "old-row"}, ensure_ascii=False) + "\n")
            out, _ = run("t3", "I walk there yesterday.", "I walked there yesterday.")
            ok("S2 日数を越えた古い記録は数えない(記録だけ)", not out.get("weak") and len(out.get("slips", [])) == 1)
            n = len(slips_lines())
            out, _ = run("t4", "I have two cat.", "I have two cats.", apply=False)
            ok("S2 下見は記録を書かない", len(slips_lines()) == n and len(out.get("slips", [])) == 1)
            rules = wo.load_rules()
            ok("S2 回数と日数は表の値", rules.get("小さい直しをカードにする回数") == 2 and rules.get("小さい直しを数える日数") == 60)
        guard("S2 古い記録・下見・表の値", b)

        def d():
            out, k = run("t6", "i like it", "I like it.")
            ok("S2 大小・句読点だけの直しは作らない(記録もしない)", not out.get("weak") and not out.get("slips")
               and len(out.get("weak_skipped", [])) == 1)
            r = {"kind": "英文", "text": "x", "context": "", "timestamp": "t1x"}
            per = {"new": 0, "existing": 0, "slips": 1}
            ok("S2 印の文に小さい直しを記録した数", "小さい直しを記録 1" in capture.status_text(per))
            _ = r
        guard("S2 大小だけの直し・印の文", d)
    finally:
        sheets_writer.append_correction_rows = saved_append
        fake.restore()


def t_u1():
    print("--- U1 正しかった英文はカードにせず「できた」記録")

    def a():
        ok("U1 経路: 英文の正しい文 → 記録だけ(表の records にある行き先)",
           wm.route("英文の正しい文", TABLE) == "記録だけ" and bool(wm.record_dest("記録だけ", TABLE)))
    guard("U1 経路", a)
    fake = FakeGC().install()
    try:
        def b():
            fake.calls.clear()
            gc.correct_english_text = lambda *a, **k: [dict(CORR[0])]
            row = {"kind": "英文", "text": "I'm into jazz.", "context": "", "source": "s", "timestamp": "u1"}
            out = capture.generate_for_row(row, CFG, None, False)
            ok("U1 正しい文だけの行: カード無し・習熟用の AI を呼ばない・記録 1",
               not out.get("shuujuku") and not out.get("weak") and "sentences" not in fake.calls
               and [r["text"] for r in out.get("done_records", [])] == ["I'm into jazz."], str(out))
            st = {capture.row_key(row): {}}
            capture.mark_done([(dict(row, status=""), out)], {}, st, None, CFG)
            p = os.path.join(common.DATA_DIR, "done_sentences.jsonl")
            mine = capture.row_key(row)
            lines = [d for d in (json.loads(x) for x in open(p, encoding="utf-8") if x.strip()) if d["id"] == mine]
            ok("U1 done_sentences.jsonl に 1 行(文・日時・種類・元の行の id)・行は済み",
               len(lines) == 1 and lines[0]["text"] == "I'm into jazz." and lines[0]["at"] and lines[0]["kind"] == "英文の正しい文"
               and lines[0]["id"] == capture.row_key(row) and st[capture.row_key(row)]["done"], str(lines))
            capture.mark_done([(dict(row, status=""), out)], {}, st, None, CFG)
            lines = [x for x in open(p, encoding="utf-8") if x.strip() and json.loads(x)["id"] == mine]
            ok("U1 同じ id は二重に記録しない", len(lines) == 1)
            col = new_col("u1.anki2")
            try:
                counts, per = capture.build_apkg([(dict(row), out)], col, os.path.join(TMP, "u1.apkg"), "2026-12-08")
                ok("U1 組み立てでノート 0・印の文に「できた記録」", not counts
                   and "できた記録 1" in capture.status_text(per[capture.row_key(row)]), capture.status_text(per[capture.row_key(row)]))
            finally:
                col.close()
        guard("U1 正しい文の記録", b)
    finally:
        fake.restore()


def t_open_filtered():
    print("--- A 面を開ける確かめは家のデッキで比べる")

    def a():
        col = new_col("filt_open.anki2")
        try:
            col.set_config("fsrs", True)
            import_notes(col, capture.CAPTURE_DECK, wm.build_notes([weak_item("文法の取り違え", "fo1")], []))
            nid = col.db.scalar("select id from notes")
            cid = set_card(col, nid, 0, stab=9, eases=[3, 3])
            fid = col.decks.new_filtered("フィルター A")
            to_filtered(col, cid, fid)
            rules = wo.load_rules()
            opens, tags = wo.plan(col, rules)
            before = wo.totals(col)
            wo.write(col, opens, tags, rules)
            probs = wo.check(col, before, opens, rules)
            ok("A フィルターデッキの面 1 でも確かめが通る", opens == [(nid, 2)] and probs == [], str(probs))
        finally:
            col.close()
    guard("A フィルターデッキ", a)


def rebuild_col(name):
    col = new_col(name)
    col.set_config("fsrs", True)
    import_notes(col, "03 すきま・自分の弱点::文法・用法", gm_notes(name, 3))
    return col


def t_rebuild_fixes():
    print("--- C・D・F・U2 作り直し")
    rules = wo.load_rules()
    ok("U2 作り直しは 1 日 8 ノートまで(表の値)", rules["rebuild"]["max_per_day"] == 8)

    def c():
        col = rebuild_col("rb_c.anki2")
        try:
            nids = sorted(col.db.list("select id from notes"))
            for nid in nids:
                set_card(col, nid, 0, stab=2, lapses=3)
            g0 = col.get_note(nids[0]).guid
            it = weak_item("文法の取り違え", "already")
            it["guid"] = wr.new_guid(g0)
            import_notes(col, "03 すきま・自分の弱点::文法・用法", wm.build_notes([it], []))
            got = sorted(c_["nid"] for c_ in wr.candidates(col, rules, {}))
            ok("C 新しい guid のノートがもうある候補は外す(AI を呼ぶ前)", got == nids[1:], str(got))
        finally:
            col.close()
    guard("C 既存の guid", c)

    def d():
        col = rebuild_col("rb_d.anki2")
        try:
            home = col.decks.id_for_name("03 すきま・自分の弱点::文法・用法")
            nids = sorted(col.db.list("select id from notes"))
            cids = [set_card(col, nid, 0, stab=2, lapses=3 + i) for i, nid in enumerate(nids)]
            f_in = col.decks.new_filtered("03 すきま・自分の弱点::フィルター")
            f_out = col.decks.new_filtered("フィルター 外")
            to_filtered(col, cids[1], f_in)
            to_filtered(col, cids[2], f_out)
            ok("D 03 の下のデッキからフィルターデッキを除く", f_in not in wr.row_dids(col, ["03"]))
            cands = wr.candidates(col, rules, {})
            ok("D 候補はフィルターデッキの中のカードも拾い、家のデッキを行き先にする",
               sorted(x["nid"] for x in cands) == nids and all(x["did"] == home for x in cands), str(cands))
            made = wr.make_items(col, cands, rules, CFG, {}, call=Script(), table=TABLE)
            apkg = os.path.join(TMP, "rb_d.apkg")
            wr.build_apkg(made, rules, apkg)
            before = wr.totals(col)
            w = wr.write(col, made, apkg, rules, "2026-12-08")
            probs = wr.check(col, before, made, w, rules)
            new_dids = set(col.db.list("select c.did from cards c join notes n on n.id = c.nid where n.tags like '%母艦::作り直し %'"))
            ok("D 新しいノートは家のデッキへ・確かめが通る", probs == [] and new_dids == {home}, f"{probs} {new_dids}")
        finally:
            col.close()
    guard("D フィルターデッキ", d)

    def f():
        import datetime as dt

        class Sched:
            day_cutoff = int(dt.datetime(2026, 12, 9, 4, 0).timestamp())

        class Col:
            sched = Sched()
        ok("F Anki の日(区切り 4 時): 12/9 2 時は 12/8", wr.anki_day(Col()) == "2026-12-08")
        Sched.day_cutoff = int(dt.datetime(2026, 12, 10, 4, 0).timestamp())
        ok("F 12/9 5 時は 12/9", wr.anki_day(Col()) == "2026-12-09")
        src = open(os.path.join(HERE, "weak_rebuild.py"), encoding="utf-8").read()
        ok("F 台本は date.today() を使わない", "date.today()" not in src)
        col = new_col("rb_f.anki2")
        try:
            want = dt.date.fromtimestamp(col.sched.day_cutoff - 86400).isoformat()
            ok("F 本物のコレクションでも区切りから決まる", wr.anki_day(col) == want)
        finally:
            col.close()
    guard("F Anki の日", f)


# ---------------------------------------------------------------------------
# 残りの直し(K3・K4 の足し・B・E・G・I・J・K・L・M・O)。2026-12-08 夜
# 直す前の作りでは落ち、直した後に通る(正解は直す前に手で付けた)。AI・同期は偽物
# ---------------------------------------------------------------------------
def t_k3():
    print("--- K3 AI に表だけ解かせる(偽の AI)")

    def k3():
        s = Script()
        it = mk(s)
        ok("K3 作り直しが無ければ呼び出しは 2 回(作る 1・K3 1)", len(s.prompts) == 1 and len(s.k3_prompts) == 1
           and len(it["faces"]) == 3 and not it["dropped"], f"{len(s.prompts)} {len(s.k3_prompts)}")
        ok("K3 にかけるのは見分ける・穴・場面で言う(2026-12-09 から決まった 1 文)",
           forms_of(s.k3_schemas[0]) == ["discriminate", "blank", "say"])
        p = s.k3_prompts[0]
        ok("K3 の頼みに穴の答え・見本・作る頼みを入れない(表に見える物だけ)",
           "turned away" not in p and "She got back to me yesterday." not in p and "MATERIAL-X" not in p
           and "t_____ a___" in p and "{{" not in p, p[-300:])
        s = Script(k3=[lambda sc: solve_answer(sc, blank={"mismatch": True, "mismatch_reason": "主語が違う"})])
        it = mk(s)
        ok("K3 で落ちた面(訳の食い違い)は作り直しで直る: 作る 2 回・K3 2 回・面 3", len(s.prompts) == 2 and len(s.k3_prompts) == 2
           and it["redone"] == ["blank"] and len(it["faces"]) == 3 and it["k3"]["fails"][0][0] == "blank")
        ok("K3 の作り直しの頼みは落ちた面だけ・理由が入る", forms_of(s.schemas[1]) == ["blank"] and "主語が違う" in s.prompts[1]
           and forms_of(s.k3_schemas[1]) == ["blank"])
        bad2 = lambda sc: solve_answer(sc, discriminate={"two_correct": True, "two_correct_reason": "A と B"})  # noqa: E731
        s = Script(k3=[bad2, bad2])
        it = mk(s)
        ok("K3 で作り直しても落ちる面は外す(正解 2 つ)", [f["form"] for f in it["faces"]] == ["blank", "say"]
           and it["dropped"][0][0] == "discriminate" and "K3 正解になりうる" in it["dropped"][0][1][0])
        s = Script(k3=[lambda sc: solve_answer(sc, blank={"answer": "sent away"})])
        it = mk(s)
        ok("K3 AI の答えが正解と違えば作り直す", it["redone"] == ["blank"] and "K3 AI の答え" in s.prompts[1])
        s = Script(k3=["これは JSON ではない"])
        it = mk(s)
        ok("K3 の答えが読めない時は落とさない(判定できず)", len(it["faces"]) == 3 and not it["redone"]
           and it["k3"]["unjudged"] == ["discriminate", "blank", "say"])
        s = Script()
        it = mk(s, kind="表現")
        ok("表現は穴と場面で言うを K3 に", forms_of(s.k3_schemas[0]) == ["blank", "say"] and len(it["faces"]) == 2)
        # 場面で言う = 型 + 日本語の 1 文 → 英文 1 つ(2026-12-09)
        p = s.k3_prompts[0]
        ok("K3 の場面で言うは型・日本語・語の数だけを見せる(答えとチェックは見せない)",
           "get back to + 人" in p and "彼女は昨日私に折り返し連絡をくれた。" in p and "(6 語)" in p
           and "She got back to me yesterday." not in p and "人を入れた" not in p, p[-300:])
        s = Script(k3=[lambda sc: solve_answer(sc, say={"answer": "she got back to me yesterday"})])
        it = mk(s, kind="表現")
        ok("K3 場面で言うの大小・句読点の違いは同じ(作り直さない)", not it["redone"] and len(it["faces"]) == 2, str(it["k3"]))
        other = lambda sc: solve_answer(sc, say={"answer": "She contacted me again yesterday."})  # noqa: E731
        # 頭文字の骨組み(2026-12-09 夕方のユーザーの決め):答えが割れた場面で言うは作り直さず、骨組みを足してもう 1 回 K3
        s = Script(k3=[other])
        it = mk(s, kind="表現")
        say = [f for f in it["faces"] if f["form"] == "say"]
        ok("骨組み K3 で答えが割れた場面で言うは作り直さず骨組みを足す: 作る 1・K3 2・面 2", len(s.prompts) == 1
           and len(s.k3_prompts) == 2 and not it["redone"] and len(it["faces"]) == 2 and say
           and say[0].get("skeleton_cues") == [1, 2, 3] and it["k3"]["hinted"] == ["say"], str(it["k3"]))
        # 割れた語(AI の答え She contacted me again yesterday. と違った got・back・to)だけ頭文字、ほかの語は下線だけ
        ok("骨組み もう 1 回の K3 は骨組みの面だけ・表の骨組みは割れた語だけ頭文字(答えの本文は見せない)",
           forms_of(s.k3_schemas[1]) == ["say"] and "頭文字の骨組み: ___ g__ b___ t_ __ _________." in s.k3_prompts[1]
           and "She got back to me yesterday." not in s.k3_prompts[1] and "頭文字の骨組み: " not in s.k3_prompts[0],
           s.k3_prompts[1][-200:])
        front = wt.note_fields(it)[wt.FIELDS.index("F2Front")]
        ok("骨組み カードの表の日本語の下に 1 行(K3 と同じ骨組み)", "頭文字:___ g__ b___ t_ __ _________." in front
           and front.index("昨日私に") < front.index("頭文字:") < front.index("型を使って"), front)
        s = Script()
        it = mk(s, kind="表現")
        front = wt.note_fields(it)[wt.FIELDS.index("F2Front")]
        ok("骨組み 割れない面には付けない(表は前と同じ)", not any("skeleton_cues" in f for f in it["faces"])
           and "頭文字" not in front and len(s.k3_prompts) == 1 and it["k3"]["hinted"] == [], front)
        s = Script(k3=[other, other])
        it = mk(s, kind="表現")
        ok("骨組み 骨組みを足しても割れれば外す(作り直さない)", [f["form"] for f in it["faces"]] == ["blank"]
           and it["dropped"][0][0] == "say" and "K3 AI の答え" in it["dropped"][0][1][0] and not it["redone"]
           and len(s.prompts) == 1 and len(s.k3_prompts) == 2, str(it["dropped"]))
        flag = lambda sc: solve_answer(sc, say={"answer": "She contacted me again yesterday.", "mismatch": True,  # noqa: E731
                                                "mismatch_reason": "時が違う"})
        s = Script(k3=[flag])
        it = mk(s, kind="表現")
        ok("骨組み 訳の食い違いの旗が立った場面で言うは今のまま作り直す(骨組みは付けない)", it["redone"] == ["say"]
           and not any("skeleton_cues" in f for f in it["faces"]) and "時が違う" in s.prompts[1], str(it["k3"]))
        both = lambda sc: solve_answer(sc, blank={"mismatch": True, "mismatch_reason": "主語が違う"},  # noqa: E731
                                       say={"answer": "She contacted me again yesterday."})
        s = Script(k3=[both])
        it = mk(s, kind="表現")
        say = [f for f in it["faces"] if f["form"] == "say"]
        ok("骨組み 穴の作り直しと骨組みが同じ回: 作り直しは穴だけ・もう 1 回の K3 は 1 回に 2 面・呼び出しは 4 回まで",
           it["redone"] == ["blank"] and forms_of(s.schemas[1]) == ["blank"] and forms_of(s.k3_schemas[1]) == ["blank", "say"]
           and len(s.prompts) + len(s.k3_prompts) == 4 and say and say[0].get("skeleton_cues") == [1, 2, 3], str(it["k3"]))
        # 割れた語が半分を越える(6 語のうち 6 語)= 手がかりが多すぎる → 骨組みを付けず、作り直さずに外す
        far = lambda sc: solve_answer(sc, say={"answer": "We called him last week."})  # noqa: E731
        s = Script(k3=[far])
        it = mk(s, kind="表現")
        ok("骨組み 割れた語が半分を越えれば骨組みを付けずに外す(作り直さない・K3 は 1 回)", [f["form"] for f in it["faces"]] == ["blank"]
           and it["dropped"][0][0] == "say" and "多すぎて" in it["dropped"][0][1][-1] and not it["redone"]
           and len(s.prompts) == 1 and len(s.k3_prompts) == 1 and it["k3"]["hint_over"] == ["say"]
           and it["k3"]["hinted"] == [], str(it["dropped"]))
        # 割れた語が無い(AI が語を足しただけ)= 骨組みを付けず今のまま作り直す
        extra = lambda sc: solve_answer(sc, say={"answer": "She got back to me late yesterday."})  # noqa: E731
        s = Script(k3=[extra])
        it = mk(s, kind="表現")
        ok("骨組み 割れた語が無ければ骨組みを付けず作り直す", it["redone"] == ["say"] and it["k3"]["hinted"] == []
           and not any("skeleton_cues" in f for f in it["faces"]) and len(s.prompts) == 2, str(it["k3"]))
        # 骨組みを足した面が 2 回目の K3 で判定できなければ外す(見直しの指摘 1)
        s = Script(k3=[other, "これは JSON ではない"])
        it = mk(s, kind="表現")
        ok("骨組み 骨組みの面が 2 回目の K3 で判定できなければ外す", [f["form"] for f in it["faces"]] == ["blank"]
           and it["dropped"][0][0] == "say" and "判定できなかった" in it["dropped"][0][1][0]
           and it["k3"]["redo_unjudged"] == ["say"], str(it["dropped"]))
        # 作り直した面が 2 回目で判定できない時は今のまま残す(骨組みの面だけ外す)
        s = Script(k3=[lambda sc: solve_answer(sc, blank={"mismatch": True, "mismatch_reason": "主語が違う"}),
                       "これは JSON ではない"])
        it = mk(s, kind="表現")
        ok("骨組み 作り直した面(骨組みでない)は 2 回目の判定なしでも残す", [f["form"] for f in it["faces"]] == ["blank", "say"]
           and not it["dropped"], str(it["dropped"]))
        for name, k3s in (("全部割れる", [other, other]), ("1 回目だけ割れる", [other]), ("割れない", []),
                          ("穴も落ちる", [both, both])):
            s = Script(k3=list(k3s))
            try:
                mk(s, kind="表現")
            except ValueError:
                pass  # 全部の面が落ちた(数えるのは呼び出しだけ)
            ok(f"骨組み 1 件の呼び出しは 4 回まで({name})", len(s.prompts) + len(s.k3_prompts) <= 4,
               f"{len(s.prompts)} + {len(s.k3_prompts)}")
        faces = [("say", dict(GOOD["say"], form="say", skeleton_cues=[1]))]
        ok("骨組み もう骨組みのある面は骨組みの候補にしない(2 回足さない)",
           wm.split_say(faces, {0: ["K3 AI の答え「x」が正解「y」と違う"]}, {0: "x"}) == ({}, []))
        wm.reset_stats()
        mk(Script(k3=[other]), kind="表現")  # 骨組み・通る
        mk(Script(k3=[other, other]), kind="表現")  # 骨組み・外す
        mk(Script(k3=[other, "これは JSON ではない"]), kind="表現")  # 骨組み・判定なし = 通ったに数えない(見直しの指摘 2)
        mk(Script(k3=[far]), kind="表現")  # 頭文字が多すぎて外す
        line = wm.stats_line("試し")
        ok("骨組み 関所の数の 1 行に骨組みの面・通った数(判定なしは数えない)・多すぎて外した数",
           "骨組み 3 面(通った 1・頭文字が多すぎて外した 1)" in line, line)
        wm.reset_stats()
        face = dict(GOOD["say"], form="say")
        ok("K3 場面で言うの答えが無ければ判定できず(None)", wm.judge_solved(face, {"answer": ""}) is None)
        ok("K3 場面で言うの言い換えは違う", wm.judge_solved(face, {"answer_text": "She called me back yesterday."}) != [])
        face = dict(GOOD["discriminate"], form="discriminate", choices=["objected", "opposed", "opposed to"])
        ok("K3 記号だけの答え(B)は見せた並びの選択肢", wm.judge_solved(face, {"answer": "B"}) == []
           and wm.judge_solved(face, {"answer": "(A)"})[0].startswith("K3 AI の答え「objected」"))
        face = dict(GOOD["discriminate"], form="discriminate", choices=["a", "the"], answer="a")
        ok("K3 選択肢そのものが 1 文字(a)なら記号と取り違えない", wm.judge_solved(face, {"answer": "a"}) == [])
        face = dict(GOOD["blank"], form="blank")
        ok("K3 穴の頭文字を除いた答え(urned way)は同じ答え", wm.judge_solved(face, {"answer": "urned way"}) == [])
        ok("K3 答えの無い面は判定できず(None)", wm.judge_solved(face, {"answer": ""}) is None)

        def raise_call(*a, **k):
            if wm.is_solve_schema(k.get("response_schema")):
                raise gc.GeminiCallError("上限")
            return good_answer(k.get("response_schema"))
        try:
            mk(raise_call)
            ok("K3 の呼ぶ段の失敗はそのまま投げる(行の失敗に数えない)", False)
        except gc.GeminiCallError:
            ok("K3 の呼ぶ段の失敗はそのまま投げる(行の失敗に数えない)", True)
    guard("K3", k3)

    def k4():
        dup = dict(GOOD["blank"], sentence="Many fans were ___ at the gate.", ja="多くのファンが入り口で断られた。",
                   answer="opposed")
        s = Script(lambda sc: good_answer(sc, blank=dup))
        it = mk(s)
        ok("K4 2 つの面が同じ答えの語(opposed)なら後の面(穴)を作り直す", it["redone"] == ["blank"]
           and "K4 ほかの面と同じ答えの語" in s.prompts[1])
    guard("K4 答えの語", k4)


def t_j():
    print("--- J 種類の表・頼みの文が読めない時は回全体を止める")

    def j():
        p = os.path.join(TMP, "broken_kinds.json")
        with open(p, "w", encoding="utf-8") as f:
            f.write("{ 壊れている")
        try:
            wm.load_table(p)
            ok("J 壊れた kinds.json は SetupError", False)
        except wm.SetupError:
            ok("J 壊れた kinds.json は SetupError", True)
        try:
            wm.load_table(os.path.join(TMP, "無い.json"))
            ok("J 無い kinds.json は SetupError", False)
        except wm.SetupError:
            ok("J 無い kinds.json は SetupError", True)
        t = copy.deepcopy(TABLE)
        t["kinds"]["表現"]["prompt"] = "prompts/無い頼み.txt"
        try:
            wm.check_setup(t)
            ok("J 頼みの文が無いと check_setup が SetupError", False)
        except wm.SetupError:
            ok("J 頼みの文が無いと check_setup が SetupError", True)
        ok("J 今の表と頼みの文は読める", bool(wm.check_setup()))

        # 取り込みの本体:行の途中で表が読めなくなっても、行の失敗(fails)に数えず回全体を止める
        rows = [{"kind": "表現", "text": "get back to", "context": "", "source": "s", "sheet_row": 2, "status": ""}]
        state = {}
        written = []

        class Sheet:
            spreadsheet_id = "x"

            def __init__(self, cfg):
                pass

            def read_rows(self, write_header=True):
                return [dict(r) for r in rows]

            def write_status(self, d):
                written.append(d)

        saved = {n: getattr(capture, n) for n in ("FormSheet", "load_state", "save_state", "write_pending_marks", "generate_for_row")}
        capture.FormSheet = Sheet
        capture.load_state = lambda: state
        capture.save_state = lambda s: None
        capture.write_pending_marks = lambda *a, **k: 0

        def broken(*a, **k):
            raise wm.SetupError("kinds.json を読めません: 偽")
        capture.generate_for_row = broken
        argv = sys.argv
        sys.argv = ["capture.py", "--apply"]
        code = None
        try:
            capture.main()
        except SystemExit as e:
            code = e.code
        finally:
            sys.argv = argv
            for n, v in saved.items():
                setattr(capture, n, v)
        st = state.get(capture.row_key(rows[0]), {})
        ok("J 取り込み: 行の途中で表が読めない → 回全体を止める(終了 2)・行の失敗に数えない・印を書かない",
           code == 2 and not st.get("fails") and not written, f"code {code} st {st} written {written}")
    guard("J", j)


def t_k():
    print("--- K 取り込んだ弱点のノートの型(mid)の確かめ")

    def k():
        import genanki
        col = new_col("mid_k.anki2")
        try:
            other = genanki.Model(1796700099998, wt.MODEL_NAME, fields=[{"name": f} for f in wt.FIELDS],
                                  templates=wt.TEMPLATES, css=wt.CSS)
            it = weak_item("文法の取り違え", "midk")
            g = wm.guid(it)
            import_notes(col, capture.CAPTURE_DECK, [genanki.Note(model=other, fields=wt.note_fields(it), guid=g)])
            entries = [({"kind": "文法の質問"}, {"weak": [it]})]
            p = capture.weak_mid_problems(col, entries)
            ok("K 別の型(同じ名前)で入った弱点のノートを見つける", len(p) == 1 and str(wt.MODEL_ID) in p[0], str(p))
            it2 = weak_item("文法の取り違え", "midk2")
            import_notes(col, capture.CAPTURE_DECK, wm.build_notes([it2], []))
            ok("K 正しい型のノートは通る", capture.weak_mid_problems(col, [({}, {"weak": [it2]})]) == [])
        finally:
            col.close()
    guard("K", k)


def dc_note(question_tail, answer, guid):
    import genanki
    import build_grammar_dailyconv_v1_final as dc
    q = "<b>指示:</b> 以下の英文には誤りがあります。誤りを見つけて訂正してください。<br><br>" + question_tail
    return genanki.Note(model=dc.GRAMMAR_DC_MODEL, fields=["誤り訂正問題", q, "", answer, "", "", "説明", "", ""], guid=guid)


def t_l():
    print("--- L DailyConversation の元の文の欄(作り直し)")

    def l_():
        col = new_col("dc_l.anki2")
        try:
            col.set_config("fsrs", True)
            import_notes(col, "03 すきま・自分の弱点::DailyConversation",
                         [dc_note("I have went to school yesterday.", "I went to school yesterday.", "dcl1"),
                          dc_note("i went to school yesterday", "I went to school yesterday.", "dcl2")])
            nids = sorted(col.db.list("select id from notes"))
            for nid in nids:
                set_card(col, nid, 0, stab=2, lapses=3)
            rules = wo.load_rules()
            cands = {c_["nid"]: c_ for c_ in wr.candidates(col, rules, {})}
            s1 = wr.source_of(col, cands[nids[0]], rules)
            ok("L 元の文は Question の区切りの後ろだけ", s1["original"] == "I have went to school yesterday."
               and s1["corrected"] == "I went to school yesterday.", str(s1))
            s = Script()
            st = {}
            made = wr.make_items(col, [cands[nids[1]]], rules, CFG, st, call=s, table=TABLE)
            ok("L 大小・句読点だけの直し(K6)は AI を呼ばずに作り直さない", made == [] and not s.prompts and not s.k3_prompts
               and st[cands[nids[1]]["guid"]]["fails"] == rules["rebuild"]["max_fails"], str(st))
        finally:
            col.close()
    guard("L", l_)


def ease_log(col, cid, eases, type_):
    for i, e in enumerate(eases):
        col.db.execute("insert into revlog (id, cid, usn, ease, ivl, lastIvl, factor, time, type) values (?,?,?,?,?,?,?,?,?)",
                       1710000000000 + cid % 100000 * 10 + i + type_ * 3, cid, -1, e, 1, 1, 0, 1000, type_)


def t_b_g():
    print("--- B 印を書き直した面・G 今日の型の候補は形と復習の答えで")

    def b():
        col_path = os.path.join(TMP, "open_b.anki2")
        col = new_col("open_b.anki2")
        try:
            col.set_config("fsrs", True)
            import_notes(col, capture.CAPTURE_DECK, wm.build_notes([weak_item("文法の取り違え", "ob1")], []))
            nid = col.db.scalar("select id from notes")
            note = col.get_note(nid)
            note["Open2"] = "1"
            col.update_note(note)
            note = col.get_note(nid)
            note["Open2"] = ""
            col.update_note(note)  # 印を消しても面 2 のカードは残る
            set_card(col, nid, 0, stab=9, eases=[3, 3])
            ok("B 前置き: 印は空・面 2 のカードは残っている", col.db.scalar("select count() from cards where nid = ?", nid) == 2)
        finally:
            col.close()
        argv = sys.argv
        sys.argv = ["weak_open.py", "--col", col_path, "--apply"]
        code = 0
        try:
            wo.main()
        except SystemExit as e:
            code = e.code
        finally:
            sys.argv = argv
        from anki.collection import Collection
        col = Collection(col_path)
        try:
            ok("B 印を書き直した面は増えに数えず、止まらずに書く", code in (0, None)
               and col.get_note(nid)["Open2"] == "1" and col.card_count() == 2, f"code {code}")
        finally:
            col.close()
    guard("B", b)

    def g():
        col = new_col("open_g.anki2")
        try:
            col.set_config("fsrs", True)
            phrase = weak_item("表現", "gp")  # 面 1 穴・面 2 場面で言う
            phrase["open"] = [2]
            mix = weak_item("文法の取り違え", "gm")  # 面 3 場面で言う
            mix["open"] = [2, 3]
            import_notes(col, capture.CAPTURE_DECK, wm.build_notes([phrase, mix], []))
            gp = col.db.scalar("select id from notes where flds like '%gp%'")
            gm = col.db.scalar("select id from notes where flds like '%gm%'")
            for nid, ord_, type_ in ((gp, 1, 1), (gm, 2, 2)):
                cid = col.db.scalar("select id from cards where nid = ? and ord = ?", nid, ord_)
                c = col.get_card(cid)
                c.type, c.queue, c.ivl = 2, 2, 5
                col.update_card(c)
                ease_log(col, cid, [3, 3], type_)
            rules = wo.load_rules()
            _o, tags = wo.plan(col, rules)
            ok("G 場面で言うが面 2 のノートも候補(復習の答えが続けて良い)", gp in tags, str(tags))
            ok("G 学び直しの答え(type 2)だけで続けて良いでも候補にしない", gm not in tags, str(tags))
        finally:
            col.close()
    guard("G", g)


def t_e():
    print("--- E 新しいカードは家のデッキの新規の先頭(ほかは動かさない)")

    def e_open():
        col = new_col("e_open.anki2")
        try:
            col.set_config("fsrs", True)
            import_notes(col, capture.CAPTURE_DECK, wm.build_notes([weak_item("文法の取り違え", f"eo{i}") for i in range(3)], []))
            nids = sorted(col.db.list("select id from notes"))
            set_card(col, nids[0], 0, stab=9, eases=[3, 3])
            set_card(col, nids[1], 0, stab=9, eases=[3, 3])
            others = dict(col.db.all("select id, due from cards where type = 0"))  # 残りの新規(eo2 の面 1)
            rules = wo.load_rules()
            opens, tags = wo.plan(col, rules)
            before_ids = set(col.db.list("select id from cards"))
            wo.write(col, opens, tags, rules)
            new = [c for c in col.db.list("select id from cards order by nid") if c not in before_ids]
            wo.place_first(col, new)
            dues = [col.db.scalar("select due from cards where id = ?", c) for c in new]
            low = min(others.values())
            ok("E 開けた面のカードは新規の先頭(元の順)・ほかの新規は動かない",
               len(new) == 2 and dues == sorted(dues) and max(dues) < low
               and dict(col.db.all(f"select id, due from cards where id in ({','.join(map(str, others))})")) == others,
               f"{dues} / {others}")
        finally:
            col.close()
    guard("E 開ける", e_open)

    def e_rebuild():
        col = rebuild_col("e_rb.anki2")
        try:
            import_notes(col, "03 すきま・自分の弱点::文法・用法", gm_notes("new", 2))  # ほかの新規カード
            home = col.decks.id_for_name("03 すきま・自分の弱点::文法・用法")
            rules = wo.load_rules()
            nids = sorted(col.db.list("select id from notes"))[:3]
            for i, nid in enumerate(nids):
                set_card(col, nid, 0, stab=2, lapses=3 + i)
            others = dict(col.db.all("select id, due from cards where type = 0 and did = ?", home))
            cands = wr.candidates(col, rules, {})
            made = wr.make_items(col, cands, rules, CFG, {}, call=Script(), table=TABLE)
            apkg = os.path.join(TMP, "e_rb.apkg")
            wr.build_apkg(made, rules, apkg)
            before = wr.totals(col)
            w = wr.write(col, made, apkg, rules, "2026-12-08")
            probs = wr.check(col, before, made, w, rules)
            order = [col.db.scalar("select c.due from cards c join notes n on n.id = c.nid where n.guid = ?", it["guid"])
                     for _c, it in made]
            ok("E 作り直したカードは家のデッキの新規の先頭(候補の順)・ほかの新規は動かない・確かめが通る",
               probs == [] and order == sorted(order) and max(order) < min(others.values())
               and dict(col.db.all(f"select id, due from cards where id in ({','.join(map(str, others))})")) == others,
               f"{probs} {order} {others}")
        finally:
            col.close()
    guard("E 作り直し", e_rebuild)


# 本物の台本(main)を、作り物のコレクション(common.COL_PATH = 一時の場所)と偽の同期で回す
class FakeSync:
    """mode: "fail2" = 2 回目で落ちる / "noop" = 何も送らない / "send" = 送った形(usn を 0 に)"""
    def __init__(self, mode):
        self.mode, self.n = mode, 0

    def __call__(self, col, auth, **k):
        self.n += 1
        if self.mode == "fail2" and self.n >= 2:
            raise RuntimeError("偽の同期の失敗")
        if self.mode == "send":
            for t in ("cards", "notes", "revlog"):
                col.db.execute(f"update {t} set usn = 0 where usn = -1")
        return col, "NO_CHANGES"


def run_main(module, argv, sync, logs=None):
    saved = {n: getattr(common, n) for n in ("load_auth", "sync", "sync_media", "log")}
    common.load_auth = lambda: object()
    common.sync = sync
    common.sync_media = lambda col, auth, **k: None
    if logs is not None:
        common.log = lambda m: (logs.append(m), saved["log"](m))
    old = sys.argv
    sys.argv = argv
    code = 0
    try:
        module.main()
    except SystemExit as e:
        code = e.code
    finally:
        sys.argv = old
        for n, v in saved.items():
            setattr(common, n, v)
    return code


def make_real_col(build):
    """common.COL_PATH(一時の場所)に作り物のコレクションを作る。"""
    from anki.collection import Collection
    for ext in ("", "-wal", "-shm"):
        if os.path.exists(common.COL_PATH + ext):
            os.remove(common.COL_PATH + ext)
    os.makedirs(common.DATA_DIR, exist_ok=True)
    col = Collection(common.COL_PATH)
    col.decks.id(capture.CAPTURE_DECK)
    col.set_config("fsrs", True)
    try:
        return build(col)
    finally:
        col.close()


def t_scripts_sync():
    print("--- I 写しから戻す道・O 送った後の送っていない行・M 作り直しの帳面と音声のキー")
    from anki.collection import Collection

    def open_col_state():
        col = Collection(common.COL_PATH)
        try:
            return (col.card_count(), col.note_count(), col.db.scalar("select count() from cards where queue = -1"),
                    sorted(col.db.list("select flds from notes")))
        finally:
            col.close()

    def build_open(col):
        import_notes(col, capture.CAPTURE_DECK, wm.build_notes([weak_item("文法の取り違え", "io1")], []))
        nid = col.db.scalar("select id from notes")
        set_card(col, nid, 0, stab=9, eases=[3, 3])
        return nid

    def i_open():
        make_real_col(build_open)
        before = open_col_state()
        code = run_main(wo, ["weak_open.py", "--apply"], FakeSync("fail2"))
        ok("I 面を開ける: 2 回目の同期で落ちたら書く前の状態(カード数・Open の印)に戻る・終了 2",
           code == 2 and open_col_state() == before, f"code {code}")
        logs = []
        code = run_main(wo, ["weak_open.py", "--apply"], FakeSync("noop"), logs)
        ok("O 面を開ける: 送った後に送っていない行が残れば止める(終了 2)", code == 2
           and any("送っていない行" in m for m in logs), f"code {code}")
        make_real_col(build_open)
        code = run_main(wo, ["weak_open.py", "--apply"], FakeSync("send"))
        ok("O 面を開ける: 送れた形なら通る", code in (0, None) and open_col_state()[0] == before[0] + 1, f"code {code}")
    guard("I・O 面を開ける", i_open)

    def build_rb(col):
        import_notes(col, "03 すきま・自分の弱点::文法・用法", gm_notes("io", 2))
        for nid in sorted(col.db.list("select id from notes")):
            set_card(col, nid, 0, stab=2, lapses=3)

    def i_rebuild():
        if os.path.exists(wr.STATE_PATH):
            os.remove(wr.STATE_PATH)
        make_real_col(build_rb)
        before = open_col_state()
        s = Script()
        saved_call = wm._default_call
        wm._default_call = s
        try:
            code = run_main(wr, ["weak_rebuild.py", "--apply", "--no-audio"], FakeSync("fail2"))
            ok("I 作り直し: 2 回目の同期で落ちたら書く前の状態(カード数・ノート・保留)に戻る・終了 2",
               code == 2 and open_col_state() == before and len(s.prompts) == 2, f"code {code} {len(s.prompts)}")
            st = wr.load_state()
            ok("M 作った中身は帳面に残る", sum(1 for v in st.values() if v.get("made")) == 2, str(list(st.values()))[:200])
            s2 = Script()
            wm._default_call = s2
            logs = []
            code = run_main(wr, ["weak_rebuild.py", "--apply", "--no-audio"], FakeSync("send"), logs)
            after = open_col_state()
            ok("M 次の晩は帳面の中身を使い AI を呼ばない・送れたら帳面から消す",
               code in (0, None) and not s2.prompts and not s2.k3_prompts and after[1] == before[1] + 2
               and not any(v.get("made") for v in wr.load_state().values()), f"code {code} {after}")
            # M 下見も帳面を読む(3 回作れなかった候補は出さない)
            make_real_col(build_rb)
            col = Collection(common.COL_PATH)
            g0 = col.db.scalar("select guid from notes order by id limit 1")
            col.close()
            wr.save_state({g0: {"fails": 3}})
            logs = []
            code = run_main(wr, ["weak_rebuild.py"], FakeSync("send"), logs)
            ok("M 下見も帳面を読み、3 回作れなかった候補は出さない", code in (0, None)
               and any("候補 1 ノート" in m for m in logs), " / ".join(m for m in logs if "候補" in m))
            # M 音声のキーが無ければ AI を呼ぶ前に止める
            os.remove(wr.STATE_PATH)
            import tts_core
            saved_cfg = tts_core.load_config
            tts_core.load_config = lambda: {"gemini_api_key": "k", "gemini_model": "m", "voice": "en-US-Chirp3-HD-Iapetus"}
            s3 = Script()
            wm._default_call = s3
            logs = []
            try:
                code = run_main(wr, ["weak_rebuild.py", "--apply"], FakeSync("send"), logs)
            finally:
                tts_core.load_config = saved_cfg
            ok("M 音声のキーが無ければ AI を呼ぶ前に止める(終了 2)", code == 2 and not s3.prompts
               and any("音声の API キー" in m for m in logs), f"code {code}")
            # O 送った後に送っていない行が残れば止める
            if os.path.exists(wr.STATE_PATH):
                os.remove(wr.STATE_PATH)
            make_real_col(build_rb)
            wm._default_call = Script()
            logs = []
            code = run_main(wr, ["weak_rebuild.py", "--apply", "--no-audio"], FakeSync("noop"), logs)
            ok("O 作り直し: 送った後に送っていない行が残れば止める(終了 2)", code == 2
               and any("送っていない行" in m for m in logs), f"code {code}")
            # J 作り直し: 表が読めなければ AI を呼ぶ前に回全体を止める
            if os.path.exists(wr.STATE_PATH):
                os.remove(wr.STATE_PATH)
            make_real_col(build_rb)
            s4 = Script()
            wm._default_call = s4
            saved_path = wm.KINDS_PATH
            wm.KINDS_PATH = os.path.join(TMP, "無い.json")
            logs = []
            try:
                code = run_main(wr, ["weak_rebuild.py", "--apply", "--no-audio"], FakeSync("send"), logs)
            finally:
                wm.KINDS_PATH = saved_path
            ok("J 作り直し: kinds.json が読めなければ AI を呼ばずに止める(帳面の失敗に数えない)", code == 2 and not s4.prompts
               and not any(v.get("fails") for v in wr.load_state().values()), f"code {code}")
        finally:
            wm._default_call = saved_call
    guard("I・O・M・J 作り直し", i_rebuild)


# ---------------------------------------------------------------------------
# 見直しの一覧の 10 件(2026-12-08 夜、cfef587 の置く前の見直し)。直す前は落ち、直した後に通る
# ---------------------------------------------------------------------------
def t_r1():
    print("--- R1 作り直し: 1 件ごとに帳面へ・時間の予算を越えたら残りは次の晩")
    rules = wo.load_rules()
    ok("R1 表に時間の予算(分)があり、夜の上限 30 分より短い",
       0 < rules["rebuild"].get("time_budget_min", 0) < 30, str(rules["rebuild"].get("time_budget_min")))

    def a():
        import time as _t
        col = rebuild_col("r1_a.anki2")
        try:
            for i, nid in enumerate(sorted(col.db.list("select id from notes"))):
                set_card(col, nid, 0, stab=2, lapses=3 + i)
            cands = wr.candidates(col, rules, {})
            saves = []
            made = wr.make_items(col, cands, rules, CFG, {}, call=Script(), table=TABLE,
                                 save=lambda s_: saves.append(sum(1 for v in s_.values() if v.get("made"))))
            ok("R1 1 件作るたびに帳面を書く(作れた数が 1・2・3 と増える)", len(made) == 3 and saves[:3] == [1, 2, 3], str(saves))
            st2, s2 = {}, Script()
            made2 = wr.make_items(col, cands, rules, CFG, st2, call=s2, table=TABLE, deadline=lambda: 0.0)
            ok("R1 予算を越えていれば AI を呼ばずに抜ける(残りは次の晩・失敗に数えない)",
               made2 == [] and not s2.prompts and not any(v.get("fails") for v in st2.values()), str(st2))
            box = {"d": _t.monotonic() + 3600}
            s3 = Script()

            def call(prompt, api_key, model, response_schema=None):
                if not wm.is_solve_schema(response_schema):
                    box["d"] = 0.0  # 1 件目を作っている間に予算を使い切った形
                return s3(prompt, api_key, model, response_schema)
            st3 = {}
            made3 = wr.make_items(col, cands, rules, CFG, st3, call=call, table=TABLE, deadline=lambda: box["d"])
            ok("R1 途中で予算を越えたら、作れた分は残して抜ける", len(made3) == 1
               and sum(1 for v in st3.values() if v.get("made")) == 1, f"{len(made3)}")
        finally:
            col.close()
    guard("R1 帳面と予算", a)


def t_r2():
    print("--- R2・R9 作り直しの取り置き: 使う前に描く・期限・候補外は消す・組めなければ捨てる")
    import datetime as dt
    rules = wo.load_rules()
    ok("R2 表に取り置きの期限(日)がある", rules["rebuild"].get("made_keep_days", 0) > 0)

    def a():
        col = rebuild_col("r2_a.anki2")
        try:
            for i, nid in enumerate(sorted(col.db.list("select id from notes"))):
                set_card(col, nid, 0, stab=2, lapses=3 + i)
            cands = wr.candidates(col, rules, {})[:1]
            st = {}
            wr.make_items(col, cands, rules, CFG, st, call=Script(), table=TABLE)
            g = cands[0]["guid"]
            ok("R2 作った時刻(made_at)を帳面に付ける", bool(st[g].get("made_at")), str(st[g].keys()))
            # R9 描き直せない取り置き(選択肢に無い答え)は使わず、AI で作り直す
            broken = copy.deepcopy(st)
            for f in broken[g]["made"]["faces"]:
                if f["form"] == "discriminate":
                    f["answer"] = "選択肢に無い答え"
            bad_item = copy.deepcopy(broken[g]["made"])  # make_items が帳面を書き換える前に控える
            s = Script()
            made = wr.make_items(col, cands, rules, CFG, broken, call=s, table=TABLE)
            ok("R9 描けない取り置きは捨てて作り直す(AI を 1 回呼ぶ・できた物は描ける)",
               len(s.prompts) == 1 and len(made) == 1 and wt.note_fields(made[0][1]), f"{len(s.prompts)}")
            old = copy.deepcopy(st)
            old[g]["made_at"] = (dt.datetime.now() - dt.timedelta(days=rules["rebuild"]["made_keep_days"] + 1)).isoformat()
            s = Script()
            wr.make_items(col, cands, rules, CFG, old, call=s, table=TABLE)
            ok("R2 期限の過ぎた取り置きは使わない(AI を呼び直す)", len(s.prompts) == 1, f"{len(s.prompts)}")
            fresh = copy.deepcopy(st)
            s = Script()
            wr.make_items(col, cands, rules, CFG, fresh, call=s, table=TABLE)
            ok("R2 期限の内の描ける取り置きは使う(AI を呼ばない)", not s.prompts)
            pr = {g: copy.deepcopy(st[g]), "ghost": copy.deepcopy(st[g])}
            n = wr.prune_made(pr, {g}, rules)
            ok("R2 候補から外れたノートの取り置きは帳面から消す", n == 1 and "made" not in pr["ghost"] and "made" in pr[g])
            # R2 build_apkg が落ちたら、組めない取り置きを捨てて止める
            stb = {g: {"made": bad_item, "made_at": st[g]["made_at"]}}
            stopped = False
            try:
                wr.build_apkg_safe([(cands[0], bad_item)], rules, os.path.join(TMP, "r2.apkg"), stb)
            except common.CoachStop:
                stopped = True
            ok("R2 .apkg を組めなければ止めて、その取り置きを帳面から消す", stopped and "made" not in stb[g], str(stb[g].keys()))
        finally:
            col.close()
    guard("R2 取り置き", a)

    def b():
        from anki.collection import Collection

        def build(col):
            import_notes(col, "03 すきま・自分の弱点::文法・用法", gm_notes("r2", 1))
            for nid in col.db.list("select id from notes"):
                set_card(col, nid, 0, stab=2, lapses=3)
        make_real_col(build)
        col = Collection(common.COL_PATH)
        g = col.db.scalar("select guid from notes")
        col.close()
        wr.save_state({"ghost": {"made": {"guid": "x"}, "made_at": dt.datetime.now().isoformat()}})
        saved_call = wm._default_call
        wm._default_call = Script()
        try:
            code = run_main(wr, ["weak_rebuild.py", "--apply", "--no-audio"], FakeSync("send"))
        finally:
            wm._default_call = saved_call
        st = wr.load_state()
        ok("R2 本物の台本で、候補から外れた取り置きが消える", code in (0, None) and "made" not in st.get("ghost", {})
           and "made" not in st.get(g, {}), f"code {code} {st}")
    guard("R2 台本で消す", b)


def t_r3():
    print("--- R3・R9 答えが空でも旗は効く・R4 空の返事は判定なし・R5 記号は見せた数で、本文で比べる・R10 数の 1 行")
    disc = dict(GOOD["discriminate"], form="discriminate", choices=["objected", "opposed", "opposed to"])

    def r3():
        got = wm.judge_solved(disc, {"answer": "", "two_correct": True, "two_correct_reason": "A と B"})
        ok("R9 答えが空で正解 2 つの旗あり = 落とす", bool(got) and got[0].startswith("K3 正解になりうる"), str(got))
        got = wm.judge_solved(dict(GOOD["blank"], form="blank"), {"answer": "", "mismatch": True, "mismatch_reason": "人"})
        ok("R9 答えが空で訳の食い違いの旗あり = 落とす", bool(got) and got[0].startswith("K3 日本語訳と英文"), str(got))
        ok("R3 答えが空で旗も無い = 判定なし(None)", wm.judge_solved(disc, {"answer": "", "two_correct": False}) is None)
    guard("R3 旗", r3)

    def r4():
        def empty(*a, **k):
            raise gc.GeminiClientError("Gemini の返事が空でした(安全の止め)")
        fs = [("discriminate", disc), ("blank", dict(GOOD["blank"], form="blank"))]
        probs, unj, called = wm.solve_problems(fs, [0, 1], empty, "k", "m", TABLE)
        ok("R4 K3 の空の返事・安全の止め(GeminiClientError)は判定なし", probs == {} and unj == [0, 1] and called)
        s = Script(k3=[lambda sc: (_ for _ in ()).throw(gc.GeminiClientError("空"))])
        it = mk(s)
        ok("R4 作る途中の K3 で空の返事でも、そのノートは作れる", len(it["faces"]) == 3
           and it["k3"]["unjudged"] == ["discriminate", "blank", "say"])

        def call_err(*a, **k):
            raise gc.GeminiCallError("上限")
        try:
            wm.solve_problems(fs, [0, 1], call_err, "k", "m", TABLE)
            ok("R4 呼ぶ段の失敗(GeminiCallError)はそのまま投げる", False)
        except gc.GeminiCallError:
            ok("R4 呼ぶ段の失敗(GeminiCallError)はそのまま投げる", True)
    guard("R4 空の返事", r4)

    def r5():
        five = dict(GOOD["discriminate"], form="discriminate", choices=["a1", "b2", "c3", "d4", "opposed"], answer="opposed")
        ok("R5 選択肢が 5 つなら記号 E まで読む", wm.judge_solved(five, {"answer": "E"}) == [],
           str(wm.judge_solved(five, {"answer": "E"})))
        ok("R5 「(E) 本文」の記号も外す", wm.judge_solved(five, {"answer": "(E) opposed"}) == [])
        three = dict(disc)
        got = wm.judge_solved(three, {"answer": "D"})
        ok("R5 見せていない記号(3 つで D)は選択肢に読まない = 違う答え", bool(got) and "K3 AI の答え「D」" in got[0], str(got))
        ok("R5 本文(answer_text)があれば本文で比べる(記号が食い違っても)",
           wm.judge_solved(disc, {"answer": "A", "answer_text": "opposed"}) == [])
        got = wm.judge_solved(disc, {"answer": "B", "answer_text": "objected"})
        ok("R5 本文が違えば落とす(記号は正解の位置でも)", bool(got) and "objected" in got[0], str(got))
        sch = wm.solve_schema(["discriminate"])["properties"]["faces"]["properties"]["discriminate"]
        ok("R5 K3 の答えの形に answer_text(必須)", "answer_text" in sch["properties"] and "answer_text" in sch["required"])
        p = open(os.path.join(HERE, "prompts", "weak_solve.txt"), encoding="utf-8").read()
        ok("R5 K3 の頼みの文に answer_text の書き方", "answer_text" in p)
    guard("R5 記号と本文", r5)

    def r10():
        wm.reset_stats()
        s = Script(k3=["これは JSON ではない"])
        mk(s)
        dup = dict(GOOD["blank"], sentence="Many fans were ___ at the gate.", ja="多くのファンが入り口で断られた。",
                   answer="opposed")
        mk(Script(lambda sc: good_answer(sc, blank=dup)), kind="あなたの英文の誤り")
        line = wm.stats_line("試し")
        ok("R10 関所の数の 1 行: 件数・判定なし・K4 の作り直し・種類ごと(あなたの英文の誤り)",
           "AI で作った 2 件" in line and "判定なし 3" in line and "K4 作り直し 1 面" in line
           and "あなたの英文の誤り 1 件: 作り直し 1 面" in line, line)
        wm.reset_stats()
        ok("R10 何も作らなければ 1 行を出さない", wm.stats_line("試し") == "")
        src = open(os.path.join(HERE, "capture.py"), encoding="utf-8").read()
        ok("R10 取り込みが毎晩 1 行を書く", 'stats_line("取り込み")' in src)

        def build(col):
            import_notes(col, "03 すきま・自分の弱点::文法・用法", gm_notes("r10", 1))
            for nid in col.db.list("select id from notes"):
                set_card(col, nid, 0, stab=2, lapses=3)
        if os.path.exists(wr.STATE_PATH):
            os.remove(wr.STATE_PATH)
        make_real_col(build)
        saved_call = wm._default_call
        wm._default_call = Script()
        logs = []
        try:
            run_main(wr, ["weak_rebuild.py", "--apply", "--no-audio"], FakeSync("send"), logs)
        finally:
            wm._default_call = saved_call
        ok("R10 作り直しの台本が 1 行を書く", sum(1 for m in logs if m.startswith("関所の数(作り直し)")) == 1,
           " / ".join(logs[-5:]))
    guard("R10 数", r10)


def t_r6():
    print("--- R6・R7 新規の先頭: 本物のスケジューラで先頭に出る・フィルターデッキの新規は家での位置(odue)で比べる")
    rules = wo.load_rules()
    deck = "03 すきま・自分の弱点::文法・用法"

    def setup(name):
        col = rebuild_col(name)
        import_notes(col, deck, gm_notes(name[:4] + "n", 3))  # ほかの新規カード
        home = col.decks.id_for_name(deck)
        nids = sorted(col.db.list("select id from notes"))[:3]
        for i, nid in enumerate(nids):
            set_card(col, nid, 0, stab=2, lapses=3 + i)
        return col, home

    def rebuild(col, name):
        cands = wr.candidates(col, rules, {})
        made = wr.make_items(col, cands, rules, CFG, {}, call=Script(), table=TABLE)
        apkg = os.path.join(TMP, name + ".apkg")
        wr.build_apkg(made, rules, apkg)
        before = wr.totals(col)
        w = wr.write(col, made, apkg, rules, "2026-12-08")
        new = [col.db.scalar("select c.id from cards c join notes n on n.id = c.nid where n.guid = ?", it["guid"])
               for _c, it in made]
        return new, wr.check(col, before, made, w, rules)

    def queued(col, did, n):
        col.decks.select(did)
        q = col.sched.get_queued_cards(fetch_limit=n)
        return [c.card.id for c in q.cards]

    def a():
        col, home = setup("r6_a.anki2")
        try:
            new, probs = rebuild(col, "r6_a")
            got = queued(col, home, len(new) + 2)
            ok("R7 本物のスケジューラで、作り直したカードが家のデッキの先頭に(候補の順)", probs == [] and got[:len(new)] == new,
               f"{probs} {got} {new}")
        finally:
            col.close()
    guard("R7 スケジューラ", a)

    def b():
        col, home = setup("r6_b.anki2")
        try:
            others = col.db.list("select id from cards where type = 0 and did = ? order by due", home)
            low = col.db.scalar("select min(due) from cards where type = 0 and did = ?", home)
            fid = col.decks.new_filtered("03 すきま・自分の弱点::フィルター r6")
            fc = others[-1]
            # フィルターデッキの中の新規:家での位置(odue)は一番前・フィルターの中の due は大きい
            col.db.execute("update cards set odid = did, did = ?, odue = ?, due = ? where id = ?", fid, low - 20, 999999, fc)
            new, probs = rebuild(col, "r6_b")
            odue = col.db.scalar("select odue from cards where id = ?", fc)
            dues = [col.db.scalar("select due from cards where id = ?", c) for c in new]
            ok("R6 フィルターデッキの新規があっても、家での位置(odue)より前に置く", probs == [] and max(dues) < odue,
               f"{probs} {dues} odue {odue}")
            col.sched.empty_filtered_deck(fid)
            got = queued(col, home, len(new) + 3)
            ok("R7 フィルターデッキを空にして家へ戻っても、作り直したカードが先頭(本物のスケジューラ)", got[:len(new)] == new,
               f"{got} {new} back {fc}")
        finally:
            col.close()
    guard("R6・R7 フィルターデッキ", b)


def t_r8():
    print("--- R8 書く前の写しは作った時刻(今)を持ち、間引きで作った直後の写しを消さない")
    import time as _t

    def a():
        make_real_col(lambda col: None)
        old = _t.time() - 30 * 86400
        os.utime(common.COL_PATH, (old, old))  # 長く書いていないコレクション(写すと時刻が昔になる)
        if os.path.isdir(common.BACKUP_DIR):
            shutil.rmtree(common.BACKUP_DIR)
        os.makedirs(common.BACKUP_DIR)
        for i in range(common.MAX_BACKUPS - 1):  # ほかの写し(数日前)で一杯にしておく
            p = os.path.join(common.BACKUP_DIR, f"collection_x_{i:03d}.anki2")
            open(p, "wb").close()
            t = _t.time() - 86400 * 3 + i
            os.utime(p, (t, t))
        from anki.collection import Collection
        col = Collection(common.COL_PATH)
        os.utime(common.COL_PATH, (old, old))
        col, first = common.backup(col, "r8a")
        ok("R8 写しの時刻は今(元のファイルの昔の時刻ではない)", abs(os.path.getmtime(first) - _t.time()) < 120,
           f"{os.path.getmtime(first) - _t.time():.0f} 秒")
        os.utime(common.COL_PATH, (old, old))
        _t.sleep(1.1)
        col, second = common.backup(col, "r8b")
        col.close()
        ok("R8 次の写しを作っても、作った直後の写しは消えない(古い物から消す)", os.path.exists(first) and os.path.exists(second)
           and len([p for p in os.listdir(common.BACKUP_DIR) if p.endswith(".anki2")]) == common.MAX_BACKUPS)
        # 12/9 一覧 8:日数で消す(7 日を過ぎた物は数に余裕があっても消す・6 日前は残す)
        shutil.rmtree(common.BACKUP_DIR)
        os.makedirs(common.BACKUP_DIR)
        olds = {}
        for name, days in (("d8", 8), ("d6", 6)):
            p = os.path.join(common.BACKUP_DIR, f"collection_{name}.anki2")
            open(p, "wb").close()
            t = _t.time() - 86400 * days
            os.utime(p, (t, t))
            olds[name] = p
        col = Collection(common.COL_PATH)
        col, third = common.backup(col, "r8c")
        ok("R8 本数が少ない時(長く止まった後)は 7 日を過ぎた写しも残す", os.path.exists(olds["d8"]) and os.path.exists(third))
        saved_min = common.MIN_BACKUPS
        common.MIN_BACKUPS = 2  # 新しい方から 2 本(今の写し + 1 本)だけ必ず残す
        try:
            _t.sleep(1.1)
            col, fourth = common.backup(col, "r8d")
        finally:
            common.MIN_BACKUPS = saved_min
        col.close()
        ok("R8 本数に余裕がある時は 7 日を過ぎた写しを消し、6 日前と新しい写しは残る",
           not os.path.exists(olds["d8"]) and os.path.exists(olds["d6"]) and os.path.exists(third) and os.path.exists(fourth))
    guard("R8 写し", a)


def t_e4():
    print("--- E4 04 の帳も作り直す・作り直せなかった物は元を保留で止める")
    from anki.collection import Collection

    def build(col):
        import_notes(col, "03 すきま・自分の弱点::文法・用法", gm_notes("e3", 2))
        import_notes(col, "04 帳::子", gm_notes("e4", 2))
        nids = sorted(col.db.list("select id from notes"))
        for i, nid in enumerate(nids):
            set_card(col, nid, 0, stab=2, lapses=3 + i)
        return nids

    def a():
        if os.path.exists(wr.STATE_PATH):
            os.remove(wr.STATE_PATH)
        nids = make_real_col(build)  # 03: n0(忘れ 3)・n1(4) / 04: n2(5)・n3(6)
        col = Collection(common.COL_PATH)
        try:
            g = {nid: col.get_note(nid).guid for nid in nids}
            d04 = col.decks.id_for_name("04 帳::子")
        finally:
            col.close()
        # n0 = もう 3 回落ちた(止める)/ n1 = 小さい直しで作らなかった(止めない)/ n2 = 2 回落ちていて今夜も落ちる(止める)
        wr.save_state({g[nids[0]]: {"fails": 3}, g[nids[1]]: {"fails": 3, "skipped": True}, g[nids[2]]: {"fails": 2}})
        logs = []
        code = run_main(wr, ["weak_rebuild.py"], FakeSync("send"), logs)
        ok("E4 下見:候補は 04 の 2 つ・止める予定 1・型ごとの数", code in (0, None)
           and any("候補 2 ノート" in m and "止める 1" in m for m in logs)
           and any("型ごとの候補: Grammar Multi (文法・複数出題形式) 2" in m for m in logs), " / ".join(logs[:4]))
        s = Script(lambda sc: good_answer(sc), "こわれた返事")  # n3 = 作れる / n2 = 読めない返事で 3 回目の失敗
        saved = wm._default_call
        wm._default_call = s
        logs = []
        try:
            code = run_main(wr, ["weak_rebuild.py", "--apply", "--no-audio"], FakeSync("send"), logs)
        finally:
            wm._default_call = saved
        col = Collection(common.COL_PATH)
        try:
            susp = {nid: col.db.scalar("select count() from cards where nid = ? and queue <> -1", nid) for nid in nids}
            tags = {nid: col.db.scalar("select tags from notes where id = ?", nid) for nid in nids}
            new_nid = col.db.scalar("select id from notes where guid = ?", wr.new_guid(g[nids[3]]))
            new_did = col.db.scalar("select did from cards where nid = ?", new_nid) if new_nid else None
            dest = col.decks.id_for_name("03 すきま・自分の弱点::04 の作り直し")
            d03 = col.decks.id_for_name("03 すきま・自分の弱点")
            same_conf = dest and col.decks.get(dest)["conf"] == col.decks.get(d03)["conf"]
        finally:
            col.close()
        st = wr.load_state()
        ok("E4 04 の n3 は作り直し(新しいノートは 03 の下の「04 の作り直し」・プリセットは 03 と同じ・元は保留)",
           code in (0, None) and dest and new_did == dest and new_did != d04 and same_conf and susp[nids[3]] == 0,
           f"code {code} did {new_did} dest {dest} conf {same_conf} {susp}")
        ok("E4 3 回作れなかった n0 と今夜 3 回目の n2 は保留+札「母艦::作り直せず」", susp[nids[0]] == 0 and susp[nids[2]] == 0
           and "母艦::作り直せず" in tags[nids[0]] and "母艦::作り直せず" in tags[nids[2]], f"{susp} {tags}")
        ok("E4 小さい直しの n1 は止めない", susp[nids[1]] == 1 and "作り直せず" not in tags[nids[1]], str(tags[nids[1]]))
        ok("E4 止めたことは帳面(stopped)と coach.log に", st[g[nids[0]]].get("stopped") and st[g[nids[2]]].get("stopped")
           and not st[g[nids[1]]].get("stopped")
           and sum("保留で止めました" in m for m in logs) == 2 and any("止めた 2 ノート" in m for m in logs),
           " / ".join(m for m in logs if "止め" in m))
        logs = []
        code = run_main(wr, ["weak_rebuild.py", "--apply", "--no-audio"], FakeSync("send"), logs)
        ok("E4 2 晩目は止める物も作る物も無い", code in (0, None) and any("候補 0 ノート" in m and "止める 0" in m for m in logs),
           " / ".join(logs[:3]))
    import weak_open
    ok("E4 本物の表は 03・04・分け合い 4/4・04 の行き先は 03 の下", weak_open.load_rules()["rebuild"]["rows"] == ["03", "04"]
       and weak_open.load_rules()["rebuild"]["share"] == {"03": 4, "04": 4}
       and weak_open.load_rules()["rebuild"]["dest"]["04"] == {"行": "03", "名前": "04 の作り直し"})
    guard("E4", a)

    # eff-4a の分け合い(03 を 4・04 を 4・余れば相手へ・並びは忘れの多い順)
    rb = {"rows": ["03", "04"], "share": {"03": 4, "04": 4}}

    def cands(n3, n4):
        cs = [{"nid": 100 + i, "row": "04", "lapses": 50 - i} for i in range(n4)]
        cs += [{"nid": 200 + i, "row": "03", "lapses": 10 - i} for i in range(n3)]
        return sorted(cs, key=lambda c: -c["lapses"])
    got = wr.share_pick(cands(40, 373), rb, 8)
    ok("E4a 両方多い:03 が 4・04 が 4", [c["row"] for c in got].count("03") == 4 and [c["row"] for c in got].count("04") == 4
       and [c["lapses"] for c in got] == sorted([c["lapses"] for c in got], reverse=True))
    got = wr.share_pick(cands(1, 373), rb, 8)
    ok("E4a 03 が 1 だけ:余りは 04 へ(03 が 1・04 が 7)", [c["row"] for c in got].count("03") == 1 and len(got) == 8)
    got = wr.share_pick(cands(40, 2), rb, 8)
    ok("E4a 04 が 2 だけ:余りは 03 へ(03 が 6・04 が 2)", [c["row"] for c in got].count("04") == 2 and len(got) == 8)
    got = wr.share_pick(cands(40, 373), rb, 3)
    ok("E4a 枠が 3(今日もう 5 作った):前の行から順に 3", len(got) == 3 and all(c["row"] == "03" for c in got))
    ok("E4a share の無い表は今までどおり忘れの多い順", [c["nid"] for c in wr.share_pick(cands(40, 373), {"rows": ["03", "04"]}, 8)]
       == [c["nid"] for c in cands(40, 373)[:8]])


def t_say_label():
    """場面で言うを決まった 1 文にした(2026-12-09)。札の文字はそのまま = 見分ける所は今のまま動く。"""
    print("--- 場面で言う(決まった 1 文)の札と見分け")

    def label():
        import ast
        import glob
        face = dict(GOOD["say"], form="say")
        front, back, say = wt.FORMS["say"](face)
        ok("表は型・日本語の 1 文・語の数。お題と答えは無い", "get back to + 人" in front and "彼女は昨日私に折り返し連絡をくれた。" in front
           and "(6 語)" in front and "topics" not in front and "got back to me" not in front, front)
        ok("裏は答えの見出しとチェック・FnSay は答えの英文", "答え" in back and "人を入れた" in back and say == face["answer"], back)
        v = {f"F{n}Front": "" for n in range(1, 5)}
        v["F2Front"] = front
        ok("札の文字で今も「場面で言う」と見分けられる", wt.face_form(v, 2) == "say")
        users = []
        for path in sorted(glob.glob(os.path.join(HERE, "*.py"))):
            if os.path.basename(path).startswith("test_"):
                continue
            tree = ast.parse(open(path, encoding="utf-8").read())
            users += [(os.path.basename(path), n.lineno) for n in ast.walk(tree)
                      if isinstance(n, ast.Constant) and n.value == "場面で言う"]
        ok("札の文字「場面で言う」をコードで使うのは weak_type だけ(FORM_LABEL)",
           [u[0] for u in users] == ["weak_type.py"], str(users))
    guard("場面で言うの札", label)


def main():
    for t in (t_table, t_tts_fields, t_make_item, t_capture, t_open_rules, t_small_col, t_scripts_guard,
              t_s1, t_s2, t_u1, t_open_filtered, t_rebuild_fixes, t_k3, t_j, t_k, t_l, t_b_g, t_e, t_scripts_sync,
              t_r1, t_r2, t_r3, t_r6, t_r8, t_e4, t_say_label):
        t()
    print("全部 OK" if not BAD else f"NG {BAD}")
    shutil.rmtree(TMP, ignore_errors=True)
    return 1 if BAD else 0


if __name__ == "__main__":
    sys.exit(main())
