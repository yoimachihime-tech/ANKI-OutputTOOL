"""03 の新しい型「母艦 弱点 v1」(2026-12-08 のユーザーの決め。設計書「03 の作り直し」)。

1 弱点 = 1 ノート。面は最大 4 つ。面 1 は作った時から出し、面 2〜4 は「開ける印」(Open2〜Open4)が
入った時だけカードになる(コーチが夜に育ち具合を見て印を書く)。欄も面も後から足すと全同期になるので、
予備の欄(Extra1・Extra2)と予備の面(F4)を最初から入れておく。

面の表・裏の HTML は Python が組んで FnFront・FnBack に入れる(面の形を増やしても型は変わらない)。
読み上げる英文は FnSay にだけ入れ、FnSay は裏のテンプレにしか無い(音声と隠したい答えを同じ欄に置かない = K5)。
面の形ごとの組み方は FORMS の表で決める。新しい形は関数 1 つと表 1 行。
"""
import html
import re

MODEL_ID = 1796700000020
MODEL_NAME = "母艦 弱点 v1"
N_FACES = 4
FIELDS = (["Key", "Kind", "Why", "Detail", "Source"]
          + [f"F{n}Front" for n in range(1, N_FACES + 1)]
          + [f"F{n}Back" for n in range(1, N_FACES + 1)]
          + [f"F{n}Say" for n in range(1, N_FACES + 1)]
          + [f"Open{n}" for n in range(2, N_FACES + 1)]
          + ["Extra1", "Extra2"])
FORM_LABEL = {"discriminate": "見分ける", "blank": "穴", "say": "場面で言う", "meaning": "意味"}

# 見た目は紺の形 B+C(01・02 の「母艦 物語 v1 / 声 v2」と同じ色・札・箱。03 の札の色は桃)。いつも紺の地
# (2026-12-09 のユーザーの決め card-2。DESIGN.md の「今あるカードの見た目と出し方の改修」)。
# この CSS の持ち主はここ = 取り込みのたびに型ごと上書きされるので、coach/card_look.json はここを読むだけ(二重に持たない)
CSS = """.card{font-family:-apple-system,"Helvetica Neue","Hiragino Sans","Noto Sans JP",sans-serif;font-size:18px;line-height:1.6;text-align:left;padding:10px 4px 24px;color:#e8eefa;background:#0f1626}
.nightMode.card,.night_mode.card,.nightMode .card,.night_mode .card{color:#e8eefa;background:#0f1626}
.wk{--ac:#ff9db0;max-width:560px;margin:0 auto}
.wk .tag{display:inline-block;font-size:12px;font-weight:700;padding:3px 10px;border-radius:12px;background:var(--ac);color:#0f1626;margin:0 6px 6px 0}
.wk .tag+.tag{background:transparent;border:1px solid #3d5a8a;color:#9fb0cc;font-weight:400}
.nightMode .wk .tag,.night_mode .wk .tag{background:var(--ac);color:#0f1626}
.nightMode .wk .tag+.tag,.night_mode .wk .tag+.tag{background:transparent;color:#9fb0cc}
.wk .ja{margin:14px 0 6px;font-size:15px;color:#9fb0cc}
.wk .en{font-size:20px;line-height:1.5;margin:8px 0;background:#16203a;border-radius:18px;padding:14px 16px}
.wk .en b{color:var(--ac)}
.wk .opts{margin:10px 0 0 0;padding:0;list-style:none}
.wk .opts li{margin:8px 0;border:1px solid #3d5a8a;border-radius:14px;padding:10px 14px;font-size:18px}
.wk .hint{font-size:13px;color:#9fb0cc;margin-top:8px}
.wk .topics{margin:6px 0;padding:0;list-style:none}
.wk .topics li{display:none;background:#16203a;border-radius:16px;padding:12px 14px;border-left:4px solid var(--ac)}
.wk .topics li:first-child{display:list-item}
.wk .topics.js li,.wk .topics.js li:first-child{display:none}
.wk .topics.js li.on{display:list-item}
.wk .ans{font-size:26px;font-weight:700;margin:6px 0;color:var(--ac)}
.wk .why{margin:14px 0 6px;border-left:4px solid var(--ac);background:#16203a;border-radius:0 14px 14px 0;padding:10px 14px;font-size:15px}
.wk details{margin-top:10px;font-size:14px;color:#9fb0cc}
.wk details summary{color:var(--ac);padding:6px 0}
.wk .src{font-size:12px;color:#9fb0cc;opacity:.8;margin-top:12px}
.wk .check{font-size:14px;color:#c9d6ee;padding-left:1.2em}
.wk .bk{display:flex;flex-direction:column}
.wk .bk .say{order:1;font-size:19px;overflow-wrap:anywhere;background:#173049;border-radius:18px;padding:12px 14px;margin:8px 0}
.wk .bk .more{order:2}
.wk .bk .more .en{font-size:17px;background:transparent;border:1px solid #263350}
.wk,.wk div{overflow-wrap:anywhere;max-width:100%}
hr#answer{border:none;border-top:1px solid #263350;margin:16px 0}
.replay-button svg,.soundLink svg{width:34px;height:34px}
.replay-button svg circle,.soundLink svg circle{fill:#ff9db0 !important;stroke:none !important}
.replay-button svg path,.soundLink svg path{fill:#0f1626 !important;stroke:none !important}
.btnrule{color:#9fb0cc}"""

# お題を日替わりで 1 つ出す(JS が動かなければ CSS で 1 つ目)
# 話題の切り替えは Anki の 1 日(その土地の朝 4 時)で。前は UTC の日 = 日本では朝 9 時、勉強の途中で変わった(2026-12-09 の総点検)
TOPIC_JS = """<script>(function(){var ls=document.querySelectorAll('.wk .topics');for(var i=0;i<ls.length;i++){
var it=ls[i].querySelectorAll('li');if(!it.length)continue;var d=Math.floor((Date.now()-new Date().getTimezoneOffset()*60000-14400000)/86400000);
ls[i].classList.add('js');it[d%it.length].classList.add('on');}})();</script>"""


def _front_tmpl(n: int) -> str:
    body = f'<div class="wk"><span class="tag">{{{{Kind}}}}</span>{{{{F{n}Front}}}}</div>' + TOPIC_JS
    inner = f"{{{{#F{n}Front}}}}{body}{{{{/F{n}Front}}}}"
    return inner if n == 1 else f"{{{{#Open{n}}}}}{inner}{{{{/Open{n}}}}}"


def _back_tmpl(n: int) -> str:
    return ("{{FrontSide}}<hr id=\"answer\"><div class=\"wk\">"
            f"<div class=\"bk\">{{{{F{n}Back}}}}<div class=\"say\">{{{{F{n}Say}}}}</div></div>"
            "{{#Why}}<div class=\"why\">{{Why}}</div>{{/Why}}"
            "{{#Detail}}<details><summary>くわしく</summary>{{Detail}}</details>{{/Detail}}"
            "{{#Source}}<div class=\"src\">出どころ:{{Source}}</div>{{/Source}}</div>")


TEMPLATES = [{"name": f"面{n}", "qfmt": _front_tmpl(n), "afmt": _back_tmpl(n)} for n in range(1, N_FACES + 1)]


def genanki_model():
    import genanki
    return genanki.Model(MODEL_ID, MODEL_NAME, fields=[{"name": f} for f in FIELDS],
                         templates=TEMPLATES, css=CSS)


e = html.escape
BLANK = "___"


def hint_for(answer: str) -> str:
    """答えの語ごとに頭文字+下線(turned away → t_____ a___)。"""
    # 下線の数 = 残りの文字数。1 文字の語(a・I)は頭文字が答えそのものなので下線だけ
    return " ".join("_" if len(w) == 1 else w[0] + "_" * (len(w) - 1) for w in answer.split())


def fill(sentence: str, text: str) -> str:
    if sentence.count(BLANK) != 1:
        raise ValueError(f"文の穴({BLANK})が 1 つでない")
    return sentence.replace(BLANK, text)


def _discriminate(f):
    opts = "".join(f"<li>({chr(65 + i)}) {e(o)}</li>" for i, o in enumerate(f["choices"]))
    front = (f'<span class="tag">{FORM_LABEL["discriminate"]}</span>'
             f'<div class="ja">{e(f["ja"])}</div><div class="en">{e(f["sentence"])}</div><ul class="opts">{opts}</ul>')
    k = f["choices"].index(f["answer"])
    back = f'<div class="ans">({chr(65 + k)}) {e(f["answer"])}</div>'
    return front, back, fill(f["sentence"], f["answer"])


def _blank(f):
    n = len(f["answer"].split())
    front = (f'<span class="tag">{FORM_LABEL["blank"]}</span><div class="ja">{e(f["ja"])}</div>'
             f'<div class="en">{e(fill(f["sentence"], hint_for(f["answer"])))}</div>'
             f'<div class="hint">({n} 語)</div>')
    back = f'<div class="ans">{e(f["answer"])}</div>'
    return front, back, fill(f["sentence"], f["answer"])


def _say(f):
    topics = "".join(f"<li>{e(t)}</li>" for t in f["topics"])
    front = (f'<span class="tag">{FORM_LABEL["say"]}</span><div class="en">型:{e(f["pattern"])}</div>'
             f'<div class="ja">お題(日替わり):</div><ul class="topics">{topics}</ul>'
             '<div class="hint">自分の 1 文を声に出す</div>')
    samples = "".join(f'<div class="en">{e(s)}</div>' for s in f["samples"][1:])
    checks = "".join(f"<li>{e(c)}</li>" for c in f["checks"])
    # 裏の並び:「見本」→ 1 つ目の見本(FnSay・音声つき)→ ほかの見本とチェック(.more は flex の order で後ろ)
    back = f'<div class="ja">見本</div><div class="more">{samples}<ul class="check">{checks}</ul></div>'
    return front, back, f["samples"][0]


def _meaning(f):
    front = (f'<span class="tag">{FORM_LABEL["meaning"]}</span><div class="en"><b>{e(f["word"])}</b></div>'
             f'<div class="en">{e(f["example"])}</div>')
    back = f'<div class="ans">{e(f["answer"])}</div>'
    return front, back, f["example"]


FORMS = {"discriminate": _discriminate, "blank": _blank, "say": _say, "meaning": _meaning}


def note_fields(item: dict) -> list:
    """item = {key, kind, why, detail, source, faces: [{form, ...}], open: [2, 3]}。欄の並びで返す。
    FnSay は英文の文字だけ(音声は取り込みの音声の段が足す)。"""
    faces = item["faces"]
    if not 1 <= len(faces) <= N_FACES:
        raise ValueError(f"面の数が 1〜{N_FACES} でない: {len(faces)}")
    v = dict.fromkeys(FIELDS, "")
    v.update(Key=e(item["key"]), Kind=e(item["kind"]), Why=e(item.get("why", "")),
             Detail=e(item.get("detail", "")), Source=e(item.get("source", "")))
    for n, f in enumerate(faces, 1):
        front, back, say = FORMS[f["form"]](f)
        v[f"F{n}Front"], v[f"F{n}Back"], v[f"F{n}Say"] = front, back, e(say)
    for n in item.get("open", []):
        v[f"Open{n}"] = "1"
    return [v[k] for k in FIELDS]


TAG_RE = re.compile(r'<span class="tag">([^<]*)</span>')


def face_form(values: dict, n: int) -> str:
    """ノートの欄(名前 → 値)から、面 n の形(表の札の文字 FORM_LABEL を逆に引く)。無ければ空。"""
    m = TAG_RE.search(values.get(f"F{n}Front", "") or "")
    label = html.unescape(m.group(1)) if m else ""
    return next((f for f, lb in FORM_LABEL.items() if lb == label), "")


def mid_problems(col, guids) -> list:
    """取り込んだ弱点のノート(guid)の型が MODEL_ID か(違う = 同じ名前の別の型が増えた。見直し K)。"""
    p = []
    for g in guids:
        mid = col.db.scalar("select mid from notes where guid = ?", g)
        if mid is not None and mid != MODEL_ID:
            name = (col.models.get(mid) or {}).get("name", "")
            p.append(f"弱点のノート {g} の型が {mid}({name})で、{MODEL_ID} ではない")
    return p
