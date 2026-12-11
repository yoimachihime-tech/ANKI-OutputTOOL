"""1 週分の物語(coach/stories/*.json)から .apkg を作る。

- 「母艦 物語 v1」(1 話 = 聞く・読む の 2 枚)→ デッキ「01 朝・物語(聞く・読む)」
- 「母艦 声 v2」(1 話 = 1 枚・シャドーイング)→ デッキ「02 昼・声に出す」(2026-12-08 に「母艦 言い直す v1」から替えた)
- 聞くの音声は話し手ごとに声を変え、文の間に無音を挟んで 1 つの MP3 にする。
- 合成した音声は %LOCALAPPDATA%\\AnkiCoach\\tts_cache に取っておき、作り直しで再び払わない。

使い方: python build_story_apkg.py <stories.json> [--check](--check は語数だけ数えて音声を作らない)
出力: リポジトリの output/<series>_<week>.apkg(Google ドライブ経由で iPhone の AnkiMobile で開く)
"""
import argparse
import hashlib
import html
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, REPO)

STORY_MODEL_ID = 1796700000001
RETELL_MODEL_ID = 1796700000002
STORY_DECK = ("01 朝・物語(聞く・読む)", 1796700000101)
RETELL_DECK = ("02 昼・声に出す", 1796700000102)
RULES_PATH = os.path.join(HERE, "story_rules.json")  # 語数の範囲は段の表(S6。2026-12-08 夜に表へ移した)
GAP_SECONDS = 0.6
CACHE_DIR = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "AnkiCoach", "tts_cache")

VOICE_MODEL_ID = 1796700000003  # 「母艦 声 v2」(2026-12-08 のユーザーの決め:02 はシャドーイング)

# 見た目は 2026-12-08 にユーザーが決めた形(デザイン案 B の紺の地+C の吹き出し・音声ボタンは 1 つ)。
# いつも暗い地にする(B は暗い地で決めた)。音声ボタンは Anki の再生ボタン(.replay-button)を
# 横長の札の全面に広げ、札のどこを押しても鳴るようにする。
CSS = """
.card{font-family:-apple-system,"Helvetica Neue","Hiragino Sans","Noto Sans JP",sans-serif;font-size:17px;line-height:1.6;color:#e8eefa;background:#0f1626;text-align:left;padding:10px 4px 24px}
.nightMode.card,.night_mode .card{color:#e8eefa;background:#0f1626}
.hd{display:flex;justify-content:space-between;align-items:center;margin-bottom:14px}
.tag{font-size:12px;font-weight:700;border-radius:12px;padding:3px 10px;color:#0f1626;background:#7cc4ff}
.tag.t02{background:#ffb454;color:#1a1205}
.wk{font-size:13px;color:#9fb0cc}
.series{font-size:14px;font-weight:700;color:#7cc4ff;letter-spacing:.04em}
.ep{font-size:24px;font-weight:700;line-height:1.35;margin:4px 0 8px}
.bar{display:flex;gap:6px;align-items:center;font-size:12px;color:#9fb0cc}
.bar i{display:inline-block;width:36px;height:6px;border-radius:3px;background:#263350}
.bar i.on{background:#7cc4ff}
.panel{border-radius:24px;background:#16203a;padding:22px 18px;margin:18px 0;text-align:center}
.who2{display:flex;gap:12px;justify-content:center;margin-bottom:16px}
.av{display:inline-flex;align-items:center;justify-content:center;width:30px;height:30px;flex-shrink:0;border-radius:15px;font-size:12px;font-weight:700}
.av.big{width:52px;height:52px;border-radius:26px;font-size:20px}
.av.m{background:#ffb454;color:#1a1205}.av.k{background:#7cc4ff;color:#0f1626}.av.n{background:#9fb0cc;color:#0f1626}
.play{position:relative;display:flex;align-items:center;justify-content:center;gap:10px;height:56px;border-radius:28px;background:#7cc4ff;color:#0f1626;font-weight:700;font-size:16px;margin:8px auto 0;max-width:320px}
.play.t02{background:#ffb454;color:#1a1205}
.play .replay-button,.play .soundLink{position:absolute;top:0;left:0;right:0;bottom:0;display:block;opacity:0;z-index:2}
.play .tri{width:0;height:0;border-left:15px solid currentColor;border-top:9px solid transparent;border-bottom:9px solid transparent}
.hint{font-size:14px;color:#9fb0cc;margin-top:14px;line-height:1.7}
.lbl{font-size:12px;color:#9fb0cc;margin:16px 0 8px}
.chips span{display:inline-block;margin:0 6px 6px 0;padding:5px 13px;border-radius:18px;border:1px solid #3d5a8a;font-size:15px}
.front .wm{display:none}
.wm div{font-size:14px;line-height:1.7;margin:6px 0}.wm b{color:#ffb454}.wm i{color:#9fb0cc}
.msgs{display:flex;flex-direction:column;gap:10px}
.msg{display:flex;gap:8px;align-items:flex-end}
.msg.r{flex-direction:row-reverse}
.bb{border-radius:18px 18px 18px 6px;background:#1f2b47;padding:10px 13px;font-size:16px;line-height:1.45;max-width:80%}
.msg.r .bb{border-radius:18px 18px 6px 18px;background:#173049}
.bb b{color:#ffb454}.msg.r .bb b{color:#7cc4ff}
.tr{font-size:12px;color:#9fb0cc;margin-top:4px}
.read{border-radius:20px;background:#16203a;padding:16px 16px;font-size:17px;line-height:1.75}
.read b{color:#ffb454}
details{margin-top:12px;color:#9fb0cc;font-size:14px}
summary{color:#7cc4ff}
.notes{border-radius:20px;border:1px solid #263350;padding:16px;margin-top:16px}
.notes .h{font-size:12px;font-weight:700;color:#7cc4ff;margin-bottom:6px}
.notes div{font-size:14px;line-height:1.7;margin:6px 0}.notes b{color:#ffb454}
hr{border:none;border-top:1px solid #263350;margin:16px 0}
.cap{display:flex;justify-content:flex-end;margin-top:18px;border-top:1px solid #263350;padding-top:14px}
.capbtn{display:inline-flex;align-items:center;height:40px;padding:0 16px;border-radius:20px;border:1px solid #8fd3c1;color:#8fd3c1;font-size:14px;font-weight:700;text-decoration:none}
.capbtn.on{background:#8fd3c1;color:#0d2420}
"""

# 「＋ 追加」の札(2026-12-08 のユーザーの決め:案ア)。押すと、取り込みのフォームを入力済みで開く。
# 指で選んだ語を selectionchange で覚えておく(押した瞬間に選びが外れても語が残るように)。
# AnkiMobile は次のカードでもページを使い回すので、document への受け口は 1 回だけ付け、
# 中で今のカードの関数(window.__mkcap)を呼ぶ。フォームの URL と欄の番号は config.json の capture_form。
# 出どころ: 題(.series/.ep)がそのカードの面に無い時(01 聞く の裏など)は、Anki が埋めるデッキの名前
# ({{Subdeck}})を使う(2026-12-08 iPhone から届いた 1 行目が「01 聞く · 」で終わっていた。型ごとに場合分けしない)。
CAPTURE_JS = r"""<div class="cap"><a id="mkcapa" class="capbtn" href="#">＋ 追加</a><span class="capdeck" style="display:none">{{Subdeck}}</span></div>
<script>(function(){
var F=__FORM__,L=__LABEL__,a=document.getElementById('mkcapa');if(!a)return;var sel='',ctx='';
function t(q){var e=document.querySelector(q);return e?(e.innerText||e.textContent).replace(/\s+/g,' ').trim():'';}
function link(){var c=ctx||t('.read')||t('.msgs');c=c.slice(0,400);
var w=[t('.series'),t('.ep')].filter(Boolean).join(' ')||t('.capdeck');var s=w?L+' · '+w:L;
var p='usp=pp_url&'+F.text+'='+encodeURIComponent(sel)+'&'+F.context+'='+encodeURIComponent(c)+'&'+F.source+'='+encodeURIComponent(s);
return F.url+(F.url.indexOf('?')<0?'?':'&')+p;}
function upd(){var g=window.getSelection?window.getSelection():null,s=g?String(g).replace(/\s+/g,' ').trim():'';
if(s&&s.length<=80){sel=s;var n=g.anchorNode,el=n&&(n.nodeType===1?n:n.parentElement),b=el&&el.closest?el.closest('.bb,.read,.notes div,.wm div'):null;ctx=b?(b.innerText||b.textContent).replace(/\s+/g,' ').trim():'';}
a.textContent=sel?'＋ 追加('+sel+')':'＋ 追加';a.className='capbtn'+(sel?' on':'');a.href=link();}
window.__mkcap=upd;if(!window.__mkcapOn){window.__mkcapOn=1;document.addEventListener('selectionchange',function(){if(window.__mkcap)window.__mkcap();});}
a.addEventListener('touchstart',upd);upd();})();</script>"""


def capture_chip(cfg: dict, label: str) -> str:
    """フォームが決まっていれば札の HTML を返す(無ければ空 = 札を出さない)。"""
    form = (cfg or {}).get("capture_form") or {}
    entries = form.get("entries") or {}
    if not form.get("url") or not all(entries.get(k) for k in ("text", "context", "source")):
        return ""
    return (CAPTURE_JS.replace("__FORM__", json.dumps({"url": form["url"], **{k: entries[k] for k in ("text", "context", "source")}}))
            .replace("__LABEL__", json.dumps(label, ensure_ascii=False)))


def with_capture(templates: list, cfg: dict, labels: dict) -> list:
    """裏(afmt)の終わりに札を足した写しを返す。labels: 型の名前 → 出どころの頭(例: 01 読む)。"""
    out = []
    for t in templates:
        chip = capture_chip(cfg, labels.get(t["name"], ""))
        out.append(dict(t, afmt=t["afmt"] + chip))
    return out

BACK_PLAY_JS = """<script>(function(){var b=document.getElementById('bkp'),t=document.getElementById('bkpt'),
s=document.querySelector('.lsrc');if(!b)return;if(!s||!s.getAttribute('data-src')){b.style.display='none';return;}
var a=new Audio(s.getAttribute('data-src'));a.onended=function(){t.textContent='もう一度聞く';};
b.onclick=function(){if(a.paused){a.currentTime=0;a.play();t.textContent='止める';}else{a.pause();t.textContent='もう一度聞く';}};})();</script>"""

STORY_TEMPLATES = [
    {
        "name": "1. 聞く",
        "qfmt": '<div class="front"><div class="hd"><span class="tag">01 聞く</span></div>{{Title}}'
                '<div class="panel">{{ListenAudio}}'
                '<div class="hint">文字を見ずに 2 回聞く。だれが・何を・なぜ、を思い浮かべたら裏へ。</div></div>'
                '<div class="lbl">今日の語</div>{{Words}}</div>',
        # 裏の再生ボタン(2026-12-08 のユーザーの頼み)。01 のプリセットは自動再生が入っているので、裏に [sound:] を置くと
        # めくるたびに鳴る。全文の欄の見えない印(.lsrc の data-src = 音声のファイル名)を JS が読み、押した時だけ鳴らす。
        "afmt": '<div class="hd"><span class="tag">01 聞く · 答え合わせ</span><span class="wk">会話の全文</span></div>'
                '<div id="bkp" class="play"><span class="tri"></span><span id="bkpt">もう一度聞く</span></div>'
                '{{Listen}}<div class="lbl">今日の語</div>{{Words}}' + BACK_PLAY_JS,
    },
    {
        "name": "2. 読む",
        "qfmt": '<div class="front"><div class="hd"><span class="tag">01 読む</span></div>{{Title}}'
                '<div class="read">{{Read}}</div>'
                '<div class="hint">続きを読む。意味の取れない文があれば「難しい」。</div></div>',
        "afmt": '{{FrontSide}}<details><summary>日本語</summary><div>{{ReadJA}}</div></details>'
                '<div class="lbl">今日の語</div>{{Words}}',
    },
]
VOICE_TEMPLATES = [
    {
        "name": "1. 声に出す",
        "qfmt": '<div class="hd"><span class="tag t02">02 声に出す</span><span class="wk">{{Count}}</span></div>{{Title}}'
                '<div style="margin-top:16px">{{Lines}}</div>'
                '<div class="play t02"><span class="tri"></span>声に重ねて言う{{Audio}}</div>'
                '<div class="hint">見本に重ねて、最後まで言えたら「正解」。</div>',
        "afmt": '{{FrontSide}}<div class="notes"><div class="h">構文のメモ</div>{{Notes}}</div>',
    },
]
# 「母艦 言い直す v1」(RETELL_MODEL_ID)は、もう作らない。コレクションに残っている型は消さない
# (型を消すと全同期になる)。v1 のノートは、ユーザーの OK の後に消す。


def words_in(text: str) -> int:
    t = re.sub(r"<[^>]+>", " ", text)
    return len(re.findall(r"[A-Za-z][A-Za-z'’\-]*", t))


def load_rules(path: str = None) -> dict:
    with open(path or RULES_PATH, encoding="utf-8") as f:
        return json.load(f)


def word_ranges(data: dict, rules: dict = None) -> tuple:
    """(聞くの範囲, 読むの範囲)。週の JSON に tier があればその段、無ければ表の今の段"""
    rules = rules or load_rules()
    tier = rules["段"][data.get("tier") or rules["今の段"]]
    return tuple(tier["聞くの語数"]), tuple(tier["読むの語数"])


def check(data: dict, rules: dict = None, quiet: bool = False) -> list:
    rules = rules or load_rules()
    listen_range, read_range = word_ranges(data, rules)
    problems = []
    for ep in data["episodes"]:
        n_listen = sum(words_in(line) for _, line in ep["listen"])
        n_read = words_in(ep["read"])
        lo, hi = listen_range
        if not lo <= n_listen <= hi:
            problems.append(f"第{ep['ep']}話 聞く {n_listen} 語(範囲 {lo}〜{hi})")
        lo, hi = read_range
        if not lo <= n_read <= hi:
            problems.append(f"第{ep['ep']}話 読む {n_read} 語(範囲 {lo}〜{hi})")
        body = " ".join(line for _, line in ep["listen"]) + " " + ep["read"]
        for w, _ja, _ex in ep["target_words"]:
            if w.lower() not in body.lower():
                problems.append(f"第{ep['ep']}話 狙いの語 {w} が本文に無い")
        if len(ep["retell_keywords"]) != rules["言い直すの語の数"]:
            problems.append(f"第{ep['ep']}話 言い直すの語が {rules['言い直すの語の数']} つでない")
        if not quiet:
            print(f"第{ep['ep']}話 聞く {n_listen} 語 / 読む {n_read} 語 / 見本 {words_in(ep['retell_model'])} 語")
    return problems


def cache_path(text: str, voice: str, cfg: dict) -> str:
    """取ってある音声の場所(作る前に、払う字数を数えるのにも使う)"""
    key = hashlib.sha256(f"{voice}|{cfg.get('volume_gain_db', 0.0)}|{text}".encode("utf-8")).hexdigest()[:24]
    return os.path.join(CACHE_DIR, key + ".wav")


def audio_lines(data: dict) -> list:
    """音声にする (文, 声) の並び(聞くと声に出すは同じ文なので、聞くの行だけ)"""
    return [(line, data["voices"][who]) for ep in data["episodes"] for who, line in ep["listen"]]


def tts_wav(text: str, voice: str, cfg: dict) -> bytes:
    import tts_core

    path = cache_path(text, voice, cfg)
    if os.path.exists(path):
        with open(path, "rb") as f:
            return f.read()
    lang = "-".join(voice.split("-")[:2])
    wav = tts_core.call_google_tts_wav(text, voice, lang, tts_core.tts_api_key_for_voice(voice, cfg),
                                       volume_gain_db=float(cfg.get("volume_gain_db", 0.0)))
    os.makedirs(CACHE_DIR, exist_ok=True)
    with open(path + ".tmp", "wb") as f:
        f.write(wav)
    os.replace(path + ".tmp", path)
    return wav


def to_mp3(wavs: list, cfg: dict) -> bytes:
    import tts_core

    combined = tts_core.concat_wav_with_silence(wavs, GAP_SECONDS)
    return tts_core.wav_bytes_to_mp3(combined, int(cfg.get("mp3_bitrate", 96)))


def _who_class(who: str, first: str) -> tuple:
    """話し手の印(頭文字・色)と、吹き出しの向き。最初に話す人を左、ほかを右に置く。"""
    if who.lower() == "narrator":
        return "N", "n", False
    return who[:1].upper(), ("m" if who == first else "k"), who != first


def _highlight(line_html: str, words: list) -> str:
    for w in sorted(words, key=len, reverse=True):
        line_html = re.sub(r"(?i)\b(" + re.escape(html.escape(w)) + r")", r"<b>\1</b>", line_html, count=1)
    return line_html


# 話し手の名前の札(2026-12-11 のユーザーの声「名前が無いので、どれが話し手なのか分からない」)。
# 型の CSS を変えると全部のノートの型の書き直しが要るので、札の見た目は文の中に書く
NAME_STYLE = "font-size:11px;font-weight:700;opacity:.75;margin-bottom:3px"


def speaker_names(data: dict, ep: dict) -> dict:
    """話し手 → 画面に出す名前(カタカナ)。登場人物の表(cast)が元。無ければ listen_ja の行の頭
    (「ミア:…」)を同じ行の話し手に当てる。語りは「語り」。どれでも取れなければ英語の名前のまま"""
    names = {c["name"]: c.get("ja_name") or c["name"] for c in data.get("cast") or [] if c.get("name")}
    rows = [r.strip() for r in re.split(r"<br\s*/?>", ep.get("listen_ja", ""))]
    for (who, _line), row in zip(ep["listen"], rows):
        m = re.match(r"^([^:：]{1,6})[:：]", row)
        if m and who not in names:
            names[who] = m.group(1).strip()
    names.setdefault("narrator", "語り")
    return {who: names.get(who, who) for who, _ in ep["listen"]}


def _name_tag(who: str, names: dict) -> str:
    if not names:
        return ""
    return f'<div style="{NAME_STYLE}">{html.escape(names.get(who, who))}</div>'


def bubbles(lines: list, ja_lines: list, first: str, hl_words: list, names: dict = None) -> str:
    out = []
    for i, (who, line) in enumerate(lines):
        mark, cls, right = _who_class(who, first)
        ja = f'<div class="tr">{html.escape(ja_lines[i])}</div>' if i < len(ja_lines) and ja_lines[i] else ""
        out.append(f'<div class="msg{" r" if right else ""}"><span class="av {cls}">{mark}</span>'
                   f'<div class="bb">{_name_tag(who, names)}{_highlight(html.escape(line), hl_words)}{ja}</div></div>')
    return '<div class="msgs">' + "".join(out) + "</div>"


def media_names(data: dict, ep: dict) -> tuple:
    tag = f"mokan_{data['week'].replace('-', '').lower()}"
    return tag, f"{tag}_ep{ep['ep']}_listen.mp3", f"{tag}_ep{ep['ep']}_voice.mp3"


def note_fields(data: dict, ep: dict, names: bool = True) -> dict:
    """1 話のノートの欄(音声は作らない)。入れる時と、入れた週の書き直し(story_names.py)で同じ物を使う。
    names=False は名前の札の無い形(2026-12-11 より前に入れた形)"""
    _tag, listen_name, _voice_name = media_names(data, ep)
    first = ep["listen"][0][0]
    nm = speaker_names(data, ep) if names else None
    ja = split_ja(ep["listen_ja"])
    targets = [w for w, _ja, _ex in ep["target_words"]]
    cast = []
    for who in dict.fromkeys(w for w, _ in ep["listen"]):
        mark, cls, _ = _who_class(who, first)
        circle = f'<span class="av big {cls}">{mark}</span>'
        if nm:
            circle = (f'<span style="display:inline-flex;flex-direction:column;align-items:center;gap:4px">'
                      f'{circle}<span style="{NAME_STYLE}">{html.escape(nm[who])}</span></span>')
        cast.append(circle)
    shadow = [ep["listen"][s["line"]] for s in ep["shadow"]]
    shadow_ja = [ja[s["line"]] if s["line"] < len(ja) else "" for s in ep["shadow"]]
    return {
        "Listen": bubbles(ep["listen"], ja, first, targets, nm)
        + f'<span class="lsrc" data-src="{listen_name}" style="display:none"></span>',
        "ListenAudio": (f'<div class="who2">{"".join(cast)}</div>'
                        f'<div class="play"><span class="tri"></span>会話を聞く[sound:{listen_name}]</div>'),
        "Lines": bubbles(shadow, shadow_ja, first, [s["hl"] for s in ep["shadow"]], nm),
    }


def split_ja(listen_ja: str) -> list:
    """「ミア:…<br>ケン:…」を行ごとに分け、頭の話し手の名前を外す。"""
    rows = [r.strip() for r in re.split(r"<br\s*/?>", listen_ja)]
    return [re.sub(r"^[^:：]{1,6}[:：]\s*", "", r) for r in rows]


def title_html(data: dict, ep: dict) -> str:
    n, total = ep["ep"], len(data["episodes"])
    name = ep["title"].replace(data["series"], "").strip()
    bar = "".join(f'<i class="on"></i>' if i < n else "<i></i>" for i in range(total))
    return (f'<div class="series">{html.escape(data["series"].upper())}</div>'
            f'<div class="ep">{html.escape(name)}</div>'
            f'<div class="bar">{bar}<span>&nbsp;今週 {n} / {total} 話</span></div>')


def build(data: dict, out_path: str, start_due: dict = None) -> None:
    """start_due = {"story": 行 01 の始まりの位置, "voice": 行 02 の始まりの位置}(S6。入れる晩に
    行ごとの新規の位置の最大 + 1 を渡す)。渡さなければ今までどおり 位置 = 話の番号。
    同じ話の 聞く・読む は同じ位置"""
    import genanki
    import tts_core

    if not tts_core.LAMEENC_AVAILABLE:
        # SystemExit だと夜の台本の守り(except SystemExit: raise)を素通りし、pythonw では記録に残らない
        # = 台本が受けて記録する CoachStop にする(2026-12-09 の総点検)
        import common
        raise common.CoachStop("lameenc が無いので MP3 を作れません")
    cfg = tts_core.load_config()
    voices = data["voices"]
    # 欄の名前と並びは v1 のまま(変えると取り込みで別の型ができ、全同期の元にもなる)。
    story_model = genanki.Model(
        STORY_MODEL_ID, "母艦 物語 v1",
        fields=[{"name": n} for n in ("Title", "Listen", "ListenJA", "ListenAudio", "Read", "ReadJA", "Words")],
        templates=with_capture(STORY_TEMPLATES, cfg, {"1. 聞く": "01 聞く", "2. 読む": "01 読む"}), css=CSS)
    voice_model = genanki.Model(
        VOICE_MODEL_ID, "母艦 声 v2",
        fields=[{"name": n} for n in ("Title", "Count", "Lines", "Audio", "Notes")],
        templates=with_capture(VOICE_TEMPLATES, cfg, {"1. 声に出す": "02 声"}), css=CSS)
    story_deck = genanki.Deck(STORY_DECK[1], STORY_DECK[0])
    voice_deck = genanki.Deck(RETELL_DECK[1], RETELL_DECK[0])
    media_dir = os.path.join(CACHE_DIR, "media")
    os.makedirs(media_dir, exist_ok=True)
    media = []
    tag = media_names(data, data["episodes"][0])[0]
    def due_of(kind: str, i: int, n: int) -> int:
        return (start_due or {}).get(kind, 0) + i if (start_due or {}).get(kind) else n

    for i, ep in enumerate(data["episodes"]):
        n = ep["ep"]
        listen_mp3 = to_mp3([tts_wav(line, voices[who], cfg) for who, line in ep["listen"]], cfg)
        shadow = [ep["listen"][s["line"]] for s in ep["shadow"]]
        voice_mp3 = to_mp3([tts_wav(line, voices[who], cfg) for who, line in shadow], cfg)
        _tag, listen_name, voice_name = media_names(data, ep)
        for name, b in ((listen_name, listen_mp3), (voice_name, voice_mp3)):
            p = os.path.join(media_dir, name)
            with open(p, "wb") as f:
                f.write(b)
            media.append(p)
        targets = [w for w, _ja, _ex in ep["target_words"]]
        f = note_fields(data, ep)
        words_html = ('<div class="chips">' + "".join(f"<span>{html.escape(w)}</span>" for w in targets) + "</div>"
                      + '<div class="wm">' + "".join(
                          f"<div><b>{html.escape(w)}</b> {html.escape(m)}<br><i>{html.escape(ex)}</i></div>"
                          for w, m, ex in ep["target_words"]) + "</div>")
        story_deck.add_note(genanki.Note(
            model=story_model,
            fields=[title_html(data, ep), f["Listen"], ep["listen_ja"],
                    f["ListenAudio"], _highlight(ep["read"], targets), ep["read_ja"], words_html],
            guid=genanki.guid_for("mokan-story", data["series"], data["week"], n),
            due=due_of("story", i, n), tags=["母艦::物語", tag]))
        notes_html = "".join(f"<div><b>{html.escape(p)}</b> {html.escape(m)}</div>" for p, m in ep["shadow_notes"])
        voice_deck.add_note(genanki.Note(
            model=voice_model,
            fields=[title_html(data, ep), f"{len(shadow)} 文", f["Lines"],
                    f"[sound:{voice_name}]", notes_html],
            guid=genanki.guid_for("mokan-voice", data["series"], data["week"], n),
            due=due_of("voice", i, n), tags=["母艦::物語", tag]))
        print(f"第{n}話: 音声 2 つ")
    pkg = genanki.Package([story_deck, voice_deck])
    pkg.media_files = media
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    pkg.write_to_file(out_path)
    print("書き出しました:", out_path)


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("json")
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    with open(args.json, encoding="utf-8") as f:
        data = json.load(f)
    problems = check(data)
    if problems:
        print("語数などの外れ:\n  " + "\n  ".join(problems))
        raise SystemExit(1)
    if args.check:
        return
    build(data, apkg_path(data))


def apkg_path(data: dict) -> str:
    import unicodedata
    ascii_name = unicodedata.normalize("NFKD", data["series"]).encode("ascii", "ignore").decode()
    name = re.sub(r"[^A-Za-z0-9]+", "_", ascii_name).strip("_")
    return os.path.join(REPO, "output", f"{name}_{data['week']}.apkg")


if __name__ == "__main__":
    main()
