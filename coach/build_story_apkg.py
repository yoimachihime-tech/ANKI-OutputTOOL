"""1 週分の物語(coach/stories/*.json)から .apkg を作る。

- 「母艦 物語 v1」(1 話 = 聞く・読む の 2 枚)→ デッキ「01 朝・物語(聞く・読む)」
- 「母艦 言い直す v1」(1 話 = 1 枚)→ デッキ「02 昼・声に出す」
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
LISTEN_WORDS = (80, 120)
READ_WORDS = (150, 250)
GAP_SECONDS = 0.6
CACHE_DIR = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "AnkiCoach", "tts_cache")

CSS = """
.card{font-family:"Hiragino Sans","Noto Sans JP",sans-serif;font-size:19px;line-height:1.7;color:#141a2b;background:#fff;text-align:left;padding:4px 6px}
.nightMode.card,.night_mode .card{color:#e9ecf5;background:#0f1424}
.ttl{font-size:14px;font-weight:700;color:#1f3a93;margin-bottom:8px}
.nightMode .ttl,.night_mode .ttl{color:#8ea8ff}
.ask{font-size:15px;color:#566080;margin:10px 0}
.line{margin:2px 0}.who{font-weight:700;color:#e8502a;margin-right:6px}
.ja{font-size:15px;color:#566080;margin-top:10px}
.words{margin-top:12px;font-size:15px;border-top:1px solid #d5dbee;padding-top:8px}
.words b{color:#1f3a93}
.kw{display:inline-block;margin:4px 6px 4px 0;padding:4px 10px;border-radius:999px;background:#eef2fc;color:#1f3a93;font-weight:700}
.nightMode .kw,.night_mode .kw{background:#18203a;color:#8ea8ff}
details{margin-top:8px}
"""

STORY_TEMPLATES = [
    {
        "name": "1. 聞く",
        "qfmt": '<div class="ttl">{{Title}}・聞く</div>{{ListenAudio}}'
                '<div class="ask">文字を見ずに聞いて、だれが・何を・なぜ、を思い浮かべる。分からなければもう一度聞く。</div>',
        "afmt": '<div class="ttl">{{Title}}・聞く</div>{{Listen}}'
                '<details><summary>日本語</summary><div class="ja">{{ListenJA}}</div></details>'
                '<div class="words">{{Words}}</div>',
    },
    {
        "name": "2. 読む",
        "qfmt": '<div class="ttl">{{Title}}・読む</div>{{Read}}'
                '<div class="ask">続きを読む。意味の取れない文があれば「難しい」。</div>',
        "afmt": '{{FrontSide}}<hr><details><summary>日本語</summary><div class="ja">{{ReadJA}}</div></details>'
                '<div class="words">{{Words}}</div>',
    },
]
RETELL_TEMPLATES = [
    {
        "name": "1. 言い直す",
        "qfmt": '<div class="ttl">{{Title}}・言い直す</div>'
                '<div class="ask">この 5 つを使って、話の流れを英語で 1 分で言う(声に出す)。</div>{{Keywords}}',
        "afmt": '{{FrontSide}}<hr><div class="ask">見本(音声に重ねて言う)</div>{{ModelAudio}}<div>{{Model}}</div>',
    },
]


def words_in(text: str) -> int:
    t = re.sub(r"<[^>]+>", " ", text)
    return len(re.findall(r"[A-Za-z][A-Za-z'’\-]*", t))


def check(data: dict) -> list:
    problems = []
    for ep in data["episodes"]:
        n_listen = sum(words_in(line) for _, line in ep["listen"])
        n_read = words_in(ep["read"])
        lo, hi = LISTEN_WORDS
        if not lo <= n_listen <= hi:
            problems.append(f"第{ep['ep']}話 聞く {n_listen} 語(範囲 {lo}〜{hi})")
        lo, hi = READ_WORDS
        if not lo <= n_read <= hi:
            problems.append(f"第{ep['ep']}話 読む {n_read} 語(範囲 {lo}〜{hi})")
        body = " ".join(line for _, line in ep["listen"]) + " " + ep["read"]
        for w, _ja, _ex in ep["target_words"]:
            if w.lower() not in body.lower():
                problems.append(f"第{ep['ep']}話 狙いの語 {w} が本文に無い")
        if len(ep["retell_keywords"]) != 5:
            problems.append(f"第{ep['ep']}話 言い直すの語が 5 つでない")
        print(f"第{ep['ep']}話 聞く {n_listen} 語 / 読む {n_read} 語 / 見本 {words_in(ep['retell_model'])} 語")
    return problems


def tts_wav(text: str, voice: str, cfg: dict) -> bytes:
    import tts_core

    key = hashlib.sha256(f"{voice}|{cfg.get('volume_gain_db', 0.0)}|{text}".encode("utf-8")).hexdigest()[:24]
    path = os.path.join(CACHE_DIR, key + ".wav")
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


def build(data: dict, out_path: str) -> None:
    import genanki
    import tts_core

    if not tts_core.LAMEENC_AVAILABLE:
        raise SystemExit("lameenc が無いので MP3 を作れません")
    cfg = tts_core.load_config()
    voices = data["voices"]
    story_model = genanki.Model(
        STORY_MODEL_ID, "母艦 物語 v1",
        fields=[{"name": n} for n in ("Title", "Listen", "ListenJA", "ListenAudio", "Read", "ReadJA", "Words")],
        templates=STORY_TEMPLATES, css=CSS)
    retell_model = genanki.Model(
        RETELL_MODEL_ID, "母艦 言い直す v1",
        fields=[{"name": n} for n in ("Title", "Keywords", "Model", "ModelAudio")],
        templates=RETELL_TEMPLATES, css=CSS)
    story_deck = genanki.Deck(STORY_DECK[1], STORY_DECK[0])
    retell_deck = genanki.Deck(RETELL_DECK[1], RETELL_DECK[0])
    media_dir = os.path.join(CACHE_DIR, "media")
    os.makedirs(media_dir, exist_ok=True)
    media = []
    tag = f"mokan_{data['week'].replace('-', '').lower()}"
    for ep in data["episodes"]:
        n = ep["ep"]
        listen_mp3 = to_mp3([tts_wav(line, voices[who], cfg) for who, line in ep["listen"]], cfg)
        model_mp3 = to_mp3([tts_wav(ep["retell_model"], voices["narrator"], cfg)], cfg)
        listen_name = f"{tag}_ep{n}_listen.mp3"
        model_name = f"{tag}_ep{n}_retell.mp3"
        for name, b in ((listen_name, listen_mp3), (model_name, model_mp3)):
            p = os.path.join(media_dir, name)
            with open(p, "wb") as f:
                f.write(b)
            media.append(p)
        listen_html = "".join(
            f'<div class="line"><span class="who">{html.escape(who)}</span>{html.escape(line)}</div>'
            for who, line in ep["listen"])
        words_html = "<br>".join(
            f"<b>{html.escape(w)}</b> {html.escape(ja)} — <i>{html.escape(ex)}</i>"
            for w, ja, ex in ep["target_words"])
        kw_html = "".join(f'<span class="kw">{html.escape(k)}</span>' for k in ep["retell_keywords"])
        story_deck.add_note(genanki.Note(
            model=story_model,
            fields=[ep["title"], listen_html, ep["listen_ja"], f"[sound:{listen_name}]",
                    ep["read"], ep["read_ja"], words_html],
            guid=genanki.guid_for("mokan-story", data["series"], data["week"], n),
            due=n, tags=["母艦::物語", tag]))
        retell_deck.add_note(genanki.Note(
            model=retell_model,
            fields=[ep["title"], kw_html, html.escape(ep["retell_model"]), f"[sound:{model_name}]"],
            guid=genanki.guid_for("mokan-retell", data["series"], data["week"], n),
            due=n, tags=["母艦::物語", tag]))
        print(f"第{n}話: 音声 2 つ")
    pkg = genanki.Package([story_deck, retell_deck])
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
    import unicodedata
    ascii_name = unicodedata.normalize("NFKD", data["series"]).encode("ascii", "ignore").decode()
    name = re.sub(r"[^A-Za-z0-9]+", "_", ascii_name).strip("_")
    build(data, os.path.join(REPO, "output", f"{name}_{data['week']}.apkg"))


if __name__ == "__main__":
    main()
