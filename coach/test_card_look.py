"""card_look.py(今あるカードの見た目と出し方の改修)の試験。本物のコレクションの写しだけを使う。

C:\\Python314\\python.exe coach\\test_card_look.py [--src <コレクション>] [--out <絵の置き場>]
本物(既定 %LOCALAPPDATA%\\AnkiCoach\\collection.anki2)は開かない = 一時のフォルダへ写して(-wal があれば一緒に)写しだけで回す。
記録(coach.log)と控えも一時のフォルダへ(本物の記録・控えを汚さない)。

完了の条件(DESIGN.md の「今あるカードの見た目と出し方の改修」。結果を見る前に決めた):
1. --apply の前後で scm・col.usn・ノート・カード・記録の数が同じ。変わる型は表の型だけ。欄と面の数は同じ。2 回目は「変える物はありません」
2. Grammar v2:Pattern に英語のあるカードの表に Pattern の文が残る 0 件・裏には出る
3. 習熟用:表の音声 0・表に英文 0・表が空 0・裏の音声は前の数(前は裏 = {{FrontSide}} なので、表の音声の数)と同じ
4. パス単:表と裏の音声の数・表の例文は前と同じ
5. 見た目:型の表と裏をダミーの文で描き、紺の地・札が出る・{{ の残り 0・型の中の JS の誤り 0(node で文法を見る)。
   描いた HTML は --out に置く(目で見るのは人)
6. --revert で習熟用の型と CSS が元の文と同じになる(戻した型は次の --apply で書かない・--unrevert で書く)
7. 手で直した型(持ち主の無い型の今の文が、控えとも表の文とも前に書いた文とも違う)は書かない・控えと同じなら書く・
   表の文と同じなら変えない・表を直した後の前の文は手直しと取り違えない・--force で書く・持ち主のある型はいつも書く
8. --col の試しは本物の coach.log(common.LOG_PATH)に書かない(そのコレクションの横の coach.log へ)
"""
import argparse
import html as htmlmod
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

if sys.stdout is not None:
    sys.stdout.reconfigure(encoding="utf-8")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))
REAL_COL = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "AnkiCoach", "collection.anki2")
# 本物の控え(読むだけ)。本物はもう card_look を書いた後なので、写しを書く前の形へ戻してから比べる(12/9 12:26 に本物へ入れた)
REAL_ORIG = os.path.join(os.path.dirname(REAL_COL), "card_look_orig.json")

BAD = 0
ATSU = "ATSU方式 (音読用・TTS対応)"
GRAMMAR = "Grammar (文法・用法 v2)"
PASS = "でる順パス単"
WEAK = "母艦 弱点 v1"


def ok(name, cond, extra=""):
    global BAD
    BAD += not cond
    print(("OK " if cond else "NG ") + name + (f"  {extra}" if extra else ""))


def text_of(h: str) -> str:
    h = re.sub(r"<style.*?</style>|<script.*?</script>", "", h, flags=re.S)
    h = re.sub(r"\[sound:[^\]]*\]|\[anki:play:[qa]:\d+\]", " ", h)
    h = re.sub(r"<[^>]+>", " ", h)
    return re.sub(r"\s+", " ", htmlmod.unescape(h)).strip()


def run_look(col_path, orig, env, *extra) -> str:
    r = subprocess.run([sys.executable, os.path.join(HERE, "card_look.py"), "--col", col_path, "--orig", orig, *extra],
                       capture_output=True, text=True, encoding="utf-8", env=env)
    out = r.stdout + r.stderr
    if r.returncode:
        print(out)
    ok(f"card_look {' '.join(extra) or '(下見)'} が終わる", r.returncode == 0, f"終了コード {r.returncode}")
    return out


def snap(m):
    return {"css": m["css"], "tmpls": {t["name"]: {"qfmt": t["qfmt"], "afmt": t["afmt"]} for t in m["tmpls"]}}


def measure(col):
    """完了の条件 2〜4 で比べる数(型ごと・カードごと)"""
    out = {"grammar": [], "atsu": [], "pass": []}
    for name, key in ((GRAMMAR, "grammar"), (ATSU, "atsu"), (PASS, "pass")):
        m = col.models.by_name(name)
        if m is None:
            continue
        for cid in col.db.list("select c.id from cards c join notes n on n.id = c.nid where n.mid = ? order by c.id", m["id"]):
            c = col.get_card(cid)
            n = c.note()
            q, a = c.question(), c.answer()
            row = {"cid": cid, "q": q, "a": a, "qt": text_of(q), "at": text_of(a),
                   "qav": len(c.question_av_tags()), "aav": len(c.answer_av_tags())}
            if key == "grammar":
                row["pat"] = text_of(n["Pattern"])
                row["qc"] = text_of(n["Question"] + " " + n["Choices"])
            elif key == "atsu":
                row["en"] = [text_of(n[f"I1Ex{i}EN"]) for i in range(1, 5)]
                row["snd"] = sum(n[f].count("[sound:") for f in n.keys())
            else:
                row["ex"] = text_of(n["例文"])
            out[key].append(row)
    return out


def totals(col):
    return (col.card_count(), col.note_count(), col.db.scalar("select count() from revlog"),
            col.db.scalar("select scm from col"), col.db.scalar("select usn from col"))


def shapes(col):
    return {m["id"]: ([f["name"] for f in m["flds"]], [t["name"] for t in m["tmpls"]]) for m in col.models.all()}


# ---- 見た目の見本(ダミーの文。本物のカードの中身は使わない)----
VOCAB = {"ID": "d-0002", "Front": "postpone", "発音": "poustpóun", "Back": "を延期する;を後回しにする",
         "例文": "We had to postpone the meeting until Friday.", "和訳": "私たちは会議を金曜日まで延期しなければならなかった。",
         "Level": "3", "品詞": "動詞", "FrontAudio": "[sound:mk_dummy_w.mp3]", "例文音声": "[sound:mk_dummy_s.mp3]",
         "和訳音声": "[sound:mk_dummy_j.mp3]", "Tips": "post(後へ)+ pone(置く)。",
         "英英": "To postpone something is to arrange for it to happen at a later time.", "番号": "0001",
         "出題用の例文": "We had to {{c1::postpone}} the meeting until Friday."}
DUMMY = {
    PASS: [{"ID": "d-0001", "単語": "resilient", "品詞": "形容詞", "意味": "回復力のある、立ち直りの早い",
            "例文": "The town proved remarkably resilient after the flood.", "例文意味": "その町は洪水の後、驚くほど早く立ち直った。",
            "単語音声": "[sound:mk_dummy_w.mp3]", "例文音声": "[sound:mk_dummy_s.mp3]"}],
    "英→日 金フレ": [VOCAB], "日→英 穴埋め形式 金フレ": [VOCAB], "英→日 ターゲット1900": [VOCAB],
    ATSU: [{"DeckTitle": "習熟用", "Num": "001", "I1Badge": "001", "I1PatternEN": "It turns out (that) <mark>文</mark>",
            "I1PatternJP": "結局〜だと分かる", "I1Ex1EN": "It turns out that the shop was closed.<br>[sound:mk_dummy_s.mp3]",
            "I1Ex1JP": "結局、その店は閉まっていたと分かった。", "I1Ex2EN": "It turns out we took the wrong train.<br>[sound:mk_dummy_s.mp3]",
            "I1Ex2JP": "結局、私たちは電車を乗り間違えていた。", "I1Ex3EN": "It turned out to be a great idea.<br>[sound:mk_dummy_s.mp3]",
            "I1Ex3JP": "結局、それはとても良い考えだった。", "I1Tip": "「調べてみたら・後になって分かった」という驚きを伝える言い方。",
            "Source": "見本(ダミー)"}],
    GRAMMAR: [{"Pattern": "be supposed to do", "Question": "(指示: Construct the sentence)<br>会議は 10 時に始まることになっていた。",
               "Answer": "The meeting <b>was supposed to</b> start at ten.", "Why": "予定・取り決めを表す言い方。",
               "Example": "You are supposed to wear a helmet here.", "ExampleJA": "ここではヘルメットをかぶることになっている。"}],
    WEAK: [{"Key": "mk-dummy-1", "Kind": "文法の取り違え", "Why": "suggest の後は「人 + to do」にしない。that 節の中は動詞の元の形。",
            "Detail": "同じ形になる動詞:recommend・insist・demand など。", "Source": "見本(ダミー)",
            "F1Front": '<span class="tag">見分ける</span><div class="ja">彼は私に、早く来るよう提案した。</div>'
                       '<div class="en">He suggested that I ___ early.</div>'
                       '<ul class="opts"><li>(A) come</li><li>(B) came</li><li>(C) to come</li></ul>',
            "F1Back": '<div class="ans">(A) come</div>', "F1Say": "He suggested that I come early.[sound:mk_dummy_s.mp3]"},
           {"Key": "mk-dummy-2", "Kind": "表現", "Why": "「〜するのに慣れている」は be used to の後を -ing に。", "Source": "見本(ダミー)",
            # 場面で言う = 型 + 日本語の 1 文 → 決まった英文 1 つ(2026-12-09。weak_type._say が描く形)
            "F1Front": '<span class="tag">場面で言う</span><div class="ja">型:be used to + -ing</div>'
                       '<div class="en">私は早起きに慣れている。</div>'
                       '<div class="hint">型を使って、この日本語を英語の 1 文で言う(7 語)</div>',
            "F1Back": '<div class="ja">答え</div><div class="more">'
                      '<ul class="check"><li>to の後が -ing になっているか</li><li>be 動詞を入れたか</li></ul></div>',
            "F1Say": "I am used to getting up early.[sound:mk_dummy_s.mp3]"}],
}
# 骨組みつきの場面で言う(2026-12-09 夕方。K3 で答えが割れた面だけ・割れた語だけ頭文字)。表は weak_type が描く形を
# そのまま使う(手で写さない)。割れた語 = K3 の AI の答え She contacted me again yesterday. と違った got・back・to
import weak_type as _wt  # noqa: E402
_SKEL_FACE = {"form": "say", "pattern": "get back to + 人", "ja": "彼女は昨日私に折り返し連絡をくれた。",
              "answer": "She got back to me yesterday.", "checks": ["get back to の後に人を置いた", "昨日のことを過去の形で言った"],
              "skeleton_cues": [1, 2, 3]}
_SF, _SB, _SS = _wt.FORMS["say"](_SKEL_FACE)
DUMMY[WEAK].append({"Key": "mk-dummy-3", "Kind": "表現", "Why": "折り返しの連絡は get back to + 人。", "Source": "見本(ダミー)",
                    "F1Front": _SF, "F1Back": _SB, "F1Say": _SS + "[sound:mk_dummy_s.mp3]"})
REPLAY = ('<a class="replay-button soundLink" href="#"><svg class="playImage" viewBox="0 0 64 64" version="1.1">'
          '<circle cx="32" cy="32" r="29"></circle><path d="M56.502,32.301l-37.502,20.101l0.329,-40.804l37.173,20.703Z"></path>'
          '</svg></a>')
SCRIPT_BODY_RE = re.compile(r"<script[^>]*>(.*?)</script>", re.S)


def draw(col, out_dir: str) -> None:
    """ダミーのノートを写しに足し、型ごとに表と裏を HTML に描く(条件 5)"""
    did = col.decks.id("zz 見本(ダミー)")
    scripts, frames = [], []
    for mname, notes in DUMMY.items():
        m = col.models.by_name(mname)
        if m is None:
            ok(f"5 {mname} が写しにある", False)
            continue
        css = m["css"]
        if mname != GRAMMAR:  # Grammar は見た目を今のままにする決め(card-1)= 紺にしない
            ok(f"5 {mname}: 紺の地(#0f1626)", "#0f1626" in css)
            ok(f"5 {mname}: 暗い画面の .nightMode・.night_mode の両方を書く", ".nightMode" in css and ".night_mode" in css)
        for vals in notes:
            n = col.new_note(m)
            for k, v in vals.items():
                if k in n:
                    n[k] = v
            col.add_note(n, did)
            for c in n.cards():
                q, a = c.question(), c.answer()
                for side, h in (("表", q), ("裏", a)):
                    left = "{{" in SCRIPT_BODY_RE.sub("", h)
                    ok(f"5 {mname} {c.template()['name']} の{side}: {{{{ の残り 0", not left)
                    tagged = 'class="tag"' in h or 'class="pattern-tag"' in h or ".card:before{content" in css
                    ok(f"5 {mname} {c.template()['name']} の{side}: 札が出る", tagged)
                    scripts += [(f"{mname} {side}", s) for s in SCRIPT_BODY_RE.findall(h)]
                    body = re.sub(r"\[anki:play:[qa]:\d+\]", REPLAY, h)
                    doc = (f"<!doctype html><html><head><meta charset='utf-8'><style>{css}</style></head>"
                           f"<body class='card card{c.ord + 1} nightMode night_mode'>{body}</body></html>")
                    frames.append((f"{mname} / {c.template()['name']} / {side}", doc))
    # 骨組みつきの面:表の日本語の下に頭文字の行が出る・裏の答えの前にも残る(FrontSide)・割れた語だけ頭文字(2 文字目は出ない)
    skel = [h for t, h in frames if t.startswith(WEAK) and "頭文字:" in h]
    shown = re.search(r"頭文字:([^<]*)<", skel[0]).group(1) if skel else ""
    ok("5 母艦 弱点 v1: 骨組みつきの面の表と裏に頭文字の行", len(skel) == 2
       and htmlmod.unescape(shown) == "___ g__ b___ t_ __ _________.", htmlmod.unescape(shown))
    ok("5 母艦 弱点 v1: 骨組みの無い面には頭文字の行が無い",
       sum(1 for t, h in frames if t.startswith(WEAK) and "頭文字:" not in h) == 4)
    # JS の文法(node の new Function)。node が無い・落ちたら NG
    js_path = os.path.join(out_dir, "card_look_js.json")
    with open(js_path, "wb") as f:
        f.write(json.dumps([[k, s] for k, s in scripts], ensure_ascii=False).encode("utf-8"))
    node = shutil.which("node")
    if not node:
        ok("5 JS の文法を見る node がある", False)
    else:
        code = ("const a=JSON.parse(require('fs').readFileSync(process.argv[1],'utf8'));let ng=0;"
                "for(const [k,s] of a){try{new Function(s);}catch(e){ng++;console.log('NG '+k+': '+e);}}"
                "console.log('js '+a.length+' ng '+ng);process.exit(ng?1:0);")
        r = subprocess.run([node, "-e", code, js_path], capture_output=True, text=True, encoding="utf-8")
        ok(f"5 型の中の JS の誤り 0({len(scripts)} 個の script)", r.returncode == 0, (r.stdout + r.stderr).strip()[-300:])
    page = ["<!doctype html><html><head><meta charset='utf-8'><title>カードの見た目(ダミーの文)</title>",
            "<style>body{background:#222;color:#ddd;font-family:sans-serif}section{display:inline-block;vertical-align:top;margin:8px}"
            "iframe{width:390px;height:640px;border:1px solid #555;background:#fff}h3{font-size:13px;margin:4px 0}</style></head><body>",
            "<p>card_look の後の型で、ダミーの文を描いた物(幅 390 px = iPhone)。音声の札は描いた印。</p>"]
    for title, doc in frames:
        page.append(f"<section><h3>{htmlmod.escape(title)}</h3><iframe srcdoc=\"{htmlmod.escape(doc, quote=True)}\"></iframe></section>")
    page.append("</body></html>")
    path = os.path.join(out_dir, "card_look_mihon.html")
    with open(path, "wb") as f:
        f.write("\n".join(page).encode("utf-8"))
    print(f"   描いた HTML: {path}({len(frames)} 枚)")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default=REAL_COL)
    ap.add_argument("--out", help="描いた HTML の置き場(無ければ一時のフォルダ)")
    ap.add_argument("--src-orig", default=REAL_ORIG,
                    help="--src がもう card_look を書いた後なら、その控え(読むだけ)。写しを書く前の形へ戻してから比べる")
    args = ap.parse_args()
    work = tempfile.mkdtemp(prefix="card_look_test_")
    out_dir = args.out or work
    os.makedirs(out_dir, exist_ok=True)
    col_path = os.path.join(work, "collection.anki2")
    shutil.copy2(args.src, col_path)
    if os.path.exists(args.src + "-wal"):
        shutil.copy2(args.src + "-wal", col_path + "-wal")
    orig = os.path.join(work, "card_look_orig.json")
    env = dict(os.environ, LOCALAPPDATA=os.path.join(work, "data"))
    os.environ["LOCALAPPDATA"] = env["LOCALAPPDATA"]  # 記録を本物の coach.log に書かない
    from anki.collection import Collection
    import card_look

    table = card_look.load_table(card_look.TABLE_PATH)
    names = {r["name"] for r in table}

    col = Collection(col_path)
    try:
        # 写しを書く前の形へ(本物の控えの元の文。控えが無い = まだ書いていないコレクション)
        if args.src_orig and os.path.exists(args.src_orig):
            with open(args.src_orig, encoding="utf-8") as f:
                src_o = json.load(f)
            back = 0
            for name, s in src_o.get("型", {}).items():
                m = col.models.by_name(name)
                if m is None or snap(m) == s:
                    continue
                m["css"] = s["css"]
                for t in m["tmpls"]:
                    if t["name"] in s["tmpls"]:
                        t["qfmt"], t["afmt"] = s["tmpls"][t["name"]]["qfmt"], s["tmpls"][t["name"]]["afmt"]
                col.models.update_dict(m)
                back += 1
            print(f"   写しの {back} 型を、本物の控えの元の文へ戻してから比べます")
        t0, s0, x0 = totals(col), shapes(col), {m["id"]: snap(m) for m in col.models.all()}
        atsu_mid = col.models.by_name(ATSU)["id"]
        b = measure(col)
    finally:
        col.close(downgrade=False)

    run_look(col_path, orig, env)
    run_look(col_path, orig, env, "--apply")
    out2 = run_look(col_path, orig, env, "--apply")
    ok("1 2 回目は「変える物はありません」", card_look.NOTHING in out2)

    col = Collection(col_path)
    try:
        t1, s1 = totals(col), shapes(col)
        x1 = {m["id"]: snap(m) for m in col.models.all()}
        ok("1 scm・col.usn・ノート・カード・記録の数が同じ", t0 == t1, f"{t0} → {t1}")
        ok("1 欄と面の数・並びが同じ", s0 == s1)
        changed = {col.models.get(mid)["name"] for mid in x1 if x1[mid] != x0.get(mid)}
        ok("1 変わった型は表の型だけ", changed <= names, f"変わった {sorted(changed)}")
        ok("1 表の型は全部変わった(写しに今ある物)", changed == {n for n in names if col.models.by_name(n)},
           f"変わらなかった {sorted(names - changed)}")
        a = measure(col)

        # 2 Grammar
        eng = [(x, y) for x, y in zip(b["grammar"], a["grammar"]) if re.search(r"[A-Za-z]", x["pat"])]
        leak0 = sum(1 for x, _y in eng if x["pat"] in x["qt"] and x["pat"] not in x["qc"])
        leak1 = sum(1 for _x, y in eng if y["pat"] in y["qt"] and y["pat"] not in y["qc"])
        back_miss = sum(1 for _x, y in eng if y["pat"] not in y["at"])
        ok(f"2 Grammar: Pattern に英語のあるカード {len(eng)} 枚の表に Pattern の文が残る 0 件(前 {leak0})", leak1 == 0 and eng,
           f"後 {leak1}")
        ok("2 Grammar: 裏には Pattern が出る", back_miss == 0, f"出ない {back_miss}")

        # 3 習熟用
        at = list(zip(b["atsu"], a["atsu"]))
        q_snd = sum(y["qav"] for _x, y in at)
        q_en = sum(1 for _x, y in at if any(e and e in y["qt"] for e in y["en"]))
        empty = sum(1 for _x, y in at if not [s for s in re.findall(r'<div class="sayja"><i>\d</i><span>(.*?)</span>', y["q"])
                                              if text_of(s)])
        back_diff = sum(1 for x, y in at if y["aav"] != x["qav"])
        ok(f"3 習熟用 {len(at)} 枚: 表の音声 0(前 {sum(x['qav'] for x, _y in at)})", q_snd == 0 and at, f"後 {q_snd}")
        ok("3 習熟用: 表に英文 0", q_en == 0, f"{q_en} 枚")
        ok("3 習熟用: 表が空 0(日本語の例文が 1 つ以上)", empty == 0, f"{empty} 枚")
        ok(f"3 習熟用: 裏の音声 = 前の数(計 {sum(y['aav'] for _x, y in at)} 個)", back_diff == 0, f"違う {back_diff} 枚")

        # 4 パス単
        pz = list(zip(b["pass"], a["pass"]))
        av_diff = sum(1 for x, y in pz if (x["qav"], x["aav"]) != (y["qav"], y["aav"]))
        ex_miss0 = sum(1 for x, _y in pz if x["ex"] and x["ex"] not in x["qt"])
        ex_miss1 = sum(1 for _x, y in pz if y["ex"] and y["ex"] not in y["qt"])
        ok(f"4 パス単 {len(pz)} 枚: 表と裏の音声の数が前と同じ(表 {sum(y['qav'] for _x, y in pz)}・裏 "
           f"{sum(y['aav'] for _x, y in pz)})", av_diff == 0 and pz, f"違う {av_diff} 枚")
        ok("4 パス単: 表の例文は前と同じ(表に例文がある)", ex_miss1 == ex_miss0, f"前 {ex_miss0} → 後 {ex_miss1} 枚が表に無い")

        # 5 見た目(ダミーを写しに足すのは数を比べた後)
        draw(col, out_dir)
    finally:
        col.close(downgrade=False)

    # 6 戻す
    o = json.load(open(orig, encoding="utf-8"))
    ok("6 元の文の控えに表の型が全部ある", set(o["型"]) == changed, f"{sorted(o['型'])}")
    ok("6 控えの習熟用は書く前の文と同じ", o["型"].get(ATSU) == x0[atsu_mid])
    run_look(col_path, orig, env, "--revert", ATSU)  # 下見
    run_look(col_path, orig, env, "--revert", ATSU, "--apply")
    col = Collection(col_path)
    try:
        now = snap(col.models.by_name(ATSU))
        ok("6 --revert で習熟用の型と CSS が元の文と同じ", now == o["型"][ATSU])
        ok("6 戻した後の数・全同期の印も同じ", totals(col)[3:] == t0[3:])
    finally:
        col.close(downgrade=False)
    out3 = run_look(col_path, orig, env, "--apply")
    ok("6 戻した型は次の --apply で書かない", "戻した型なので書きません" in out3 and card_look.NOTHING in out3)
    run_look(col_path, orig, env, "--unrevert", ATSU)
    run_look(col_path, orig, env, "--apply")
    col = Collection(col_path)
    try:
        ok("6 --unrevert の後の --apply で表の文に戻る", snap(col.models.by_name(ATSU)) == x1[atsu_mid])
    finally:
        col.close(downgrade=False)

    # 7 手で直した型
    HAND = "英→日 金フレ"
    HAND_MARK = "\n/* 手で直した(試験) */"

    def set_css(name, css):
        c = Collection(col_path)
        try:
            m = c.models.by_name(name)
            m["css"] = css
            c.models.update_dict(m)
        finally:
            c.close(downgrade=False)

    def css_of(name):
        c = Collection(col_path)
        try:
            return c.models.by_name(name)["css"]
        finally:
            c.close(downgrade=False)

    hand_mid = None
    c = Collection(col_path)
    try:
        hm = c.models.by_name(HAND)
        hand_mid = hm["id"] if hm else None
    finally:
        c.close(downgrade=False)
    if hand_mid is None or hand_mid not in x1:
        ok(f"7 {HAND} が写しにある", False)
    else:
        target = x1[hand_mid]["css"]
        set_css(HAND, target + HAND_MARK)
        out7 = run_look(col_path, orig, env, "--apply")
        ok("7 手で直した型は書かない(記録に「手で直した型なので書きません」)",
           f"手で直した型なので書きません: {HAND}" in out7 and css_of(HAND) == target + HAND_MARK)
        ok("7 手で直した型だけなら「変える物はありません」(ほかの型は書かない)", card_look.NOTHING in out7)
        run_look(col_path, orig, env, "--apply", "--force", HAND)
        ok("7 --force で表の文を書く", css_of(HAND) == target)
        set_css(HAND, o["型"][HAND]["css"])
        out7b = run_look(col_path, orig, env, "--apply")
        ok("7 控え(元の文)と同じなら書く", f"{HAND}: CSS" in out7b and css_of(HAND) == target)
        out7c = run_look(col_path, orig, env, "--apply")
        ok("7 表の文と同じなら変えない", card_look.NOTHING in out7c and css_of(HAND) == target)
        # 表を直した後:前に書いた文は手直しと取り違えない(書く)。戻した表でもまた書く
        with open(card_look.TABLE_PATH, encoding="utf-8") as f:
            t2 = json.load(f)
        for r in t2["型"]:
            if r["名前"] == HAND:
                r["CSS"] = list(r["CSS"]) + [".card{letter-spacing:.01em}"]
        table2 = os.path.join(work, "card_look_table2.json")
        with open(table2, "wb") as f:
            f.write(json.dumps(t2, ensure_ascii=False).encode("utf-8"))
        out7d = run_look(col_path, orig, env, "--apply", "--table", table2)
        ok("7 表を直すと、前に書いた文の型は新しい表の文で書く",
           "手で直した型" not in out7d and css_of(HAND) == target + "\n.card{letter-spacing:.01em}")
        out7e = run_look(col_path, orig, env, "--apply")
        ok("7 表を元へ戻すと、また元の表の文で書く", "手で直した型" not in out7e and css_of(HAND) == target)
        # 「書いた文」の無い前の版の控え(本物は 12/9 にこの形)= 1 回だけ表の文で書き、その時から覚える
        with open(orig, encoding="utf-8") as f:
            od = json.load(f)
        od.pop("書いた文", None)
        with open(orig, "wb") as f:
            f.write(json.dumps(od, ensure_ascii=False).encode("utf-8"))
        set_css(HAND, target + HAND_MARK)
        out7g = run_look(col_path, orig, env, "--apply")
        with open(orig, encoding="utf-8") as f:
            od2 = json.load(f)
        ok("7 「書いた文」の無い前の版の控えでは、表の文で書いて覚える",
           "手で直した型" not in out7g and css_of(HAND) == target and HAND in od2.get("書いた文", {}))
        # 持ち主のある型は手で直しても持ち主の文で書く
        atsu_css = x1[atsu_mid]["css"]
        set_css(ATSU, atsu_css + HAND_MARK)
        out7f = run_look(col_path, orig, env, "--apply")
        ok("7 持ち主のある型は手で直しても持ち主の文で書く(記録に一言)",
           "持ち主のある型なので" in out7f and css_of(ATSU) == atsu_css)

    # 8 --col の試しは本物の coach.log に書かない
    import common as common_mod
    fake_real = os.path.join(work, "real_data", "coach.log")
    os.makedirs(os.path.dirname(fake_real), exist_ok=True)
    with open(fake_real, "w", encoding="utf-8") as f:
        f.write("本物の記録(試験の偽物)\n")
    size0 = os.path.getsize(fake_real)
    side_log = os.path.join(os.path.dirname(col_path), "coach.log")
    side0 = os.path.getsize(side_log) if os.path.exists(side_log) else 0
    saved_log = common_mod.LOG_PATH
    common_mod.LOG_PATH = fake_real
    try:
        card_look.main(["--col", col_path, "--orig", orig])
        moved = common_mod.LOG_PATH
    finally:
        common_mod.LOG_PATH = saved_log
    ok("8 --col の後、本物の coach.log(common.LOG_PATH)が増えない", os.path.getsize(fake_real) == size0)
    ok("8 --col の記録はコレクションの横の coach.log へ",
       os.path.abspath(moved) == os.path.abspath(side_log) and os.path.getsize(side_log) > side0)

    # 9 確かめで止まった回は「書いた文」を覚えない(12/9 完了の点検 S1)
    if hand_mid is not None and hand_mid in x1:
        set_css(HAND, o["型"][HAND]["css"])  # 元の文 = 書く物が出る
        with open(orig, encoding="utf-8") as f:
            od9 = json.load(f)
        od9.get("書いた文", {}).pop(HAND, None)  # 覚えていない形から(前の作りなら、ここで覚えてしまう)
        with open(orig, "wb") as f:
            f.write(json.dumps(od9, ensure_ascii=False).encode("utf-8"))
        w0 = od9.get("書いた文", {})
        saved_check = card_look.check
        card_look.check = lambda *a, **k: ["試験の偽の食い違い"]
        saved_log = common_mod.LOG_PATH
        try:
            try:
                card_look.main(["--col", col_path, "--orig", orig, "--apply"])
            except SystemExit:
                pass
        finally:
            card_look.check = saved_check
            common_mod.LOG_PATH = saved_log
        with open(orig, encoding="utf-8") as f:
            w1 = json.load(f).get("書いた文", {})
        ok("9 確かめで止まった回は「書いた文」を覚えない", w1 == w0, f"{len(w0)} → {len(w1)}")
        out9 = run_look(col_path, orig, env, "--apply")
        ok("9 次の回は手直しと取り違えずに書ける", "手で直した型" not in out9 and css_of(HAND) == x1[hand_mid]["css"], out9[-300:])

    # 試しの物の片付け(絵は --out に残す)
    if args.out:
        shutil.rmtree(work, ignore_errors=True)
    print("全部 OK" if BAD == 0 else f"NG {BAD} 件")
    return 1 if BAD else 0


if __name__ == "__main__":
    sys.exit(main())
