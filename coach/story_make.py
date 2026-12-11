"""S6 物語を作る段(決めは DESIGN.md の「S6 物語の自動」。数え方の値は表 story_rules.json)。

作る曜日の夜に、次の週の JSON がまだ無ければ AI に作らせる → 関所 → 落ちた話だけ作り直し →
通ったら %LOCALAPPDATA%\\AnkiCoach\\stories に保存(公開のリポジトリに弱点の語を置かない)→ 音声と .apkg を
output/ に作る(位置は話の番号のまま。入れる晩に story_put.py が位置を振り直して作り直す)→ 予定と判断の画面に判断を 1 件。
coach/stories/ に手で置いた JSON(その週の week を持つ物)があれば、AI を呼ばずにそれを使う(逃げ道)。

既定は下見(何も書かず、AI も呼ばない)。--apply で作る。
"""
from __future__ import annotations

import argparse
import datetime as dt
import glob
import json
import os
import contextlib
import re
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(1, REPO)
import common  # noqa: E402
import build_story_apkg as bs  # noqa: E402
import publish  # noqa: E402

RULES_PATH = bs.RULES_PATH
STORIES_DIR = os.path.join(HERE, "stories")  # 読む所(手で置いた JSON も)
# 作った JSON・取り置き(_set_aside)を置く所 = 公開のリポジトリの外(物語には弱点の語が入る。見本・試験では別の場所)
SAVE_DIR = os.path.join(common.DATA_DIR, "stories")
OUTPUT_DIR = os.path.join(REPO, "output")
PROMPT_PATH = os.path.join(HERE, "prompts", "story_week.txt")
STATE_PATH = os.path.join(common.DATA_DIR, "story_state.json")
# 物語の判断は持ち主の別のファイル(Claude の decisions.json と書く時に重ならない。publish.all_decisions が合わせて読む)
DECISIONS_PATH = os.path.join(os.path.dirname(publish.DECISIONS_PATH), "decisions_story.json")
ANSWERS_PATH = publish.ANSWERS_PATH
NOTICE_CLOSE_DAYS = 14  # 「わかりました」だけの知らせは、答えが無ければ 14 日で一覧から外す(量の自動の閉じるまでの日と同じ)
WEEKDAYS = "月火水木金土日"
JA_RE = re.compile(r"[぀-ヿ㐀-鿿]")
# 敬称付きの呼びかけ(文頭か読点の後の「Mr. Sato.」「Ms. Lee,」)。敬称は閉じた種類の語 = 数え方の決まり
VOCATIVE_RE = re.compile(r"(?:^|,\s*)((?:Mr|Mrs|Ms|Dr)\.?\s+)([A-Z][a-z]+)\s*(?=[.!?,]|$)")
# 予備のモデルへ切り替えた時に AI の回数を 1 回足す所(generate の間だけ置く)。gemini_client の中の同じモデルへの
# やり直し(1 回につき最大 2 回)は数えない(DESIGN.md の S6「AI の回数の数え方」)
EXTRA_CALL = None


def redirect(work: str) -> None:
    """見本・試験用:書く所を全部 work の下へ(本物の %LOCALAPPDATA%\\AnkiCoach とリポジトリに書かない)"""
    global SAVE_DIR, OUTPUT_DIR, STATE_PATH, DECISIONS_PATH, ANSWERS_PATH
    SAVE_DIR = os.path.join(work, "stories")
    OUTPUT_DIR = os.path.join(work, "output")
    STATE_PATH = os.path.join(work, "story_state.json")
    DECISIONS_PATH = os.path.join(work, "decisions_story.json")
    ANSWERS_PATH = os.path.join(work, "answers.json")
    bs.CACHE_DIR = os.path.join(work, "tts_cache")


# ---- 週・日 ----

def week_id(d: dt.date) -> str:
    y, w, _ = d.isocalendar()
    return f"{y}-W{w:02d}"


def week_monday(week: str) -> dt.date:
    y, w = week.split("-W")
    return dt.date.fromisocalendar(int(y), int(w), 1)


def weekday_name(d: dt.date) -> str:
    return WEEKDAYS[d.weekday()]


def week_index(rules: dict, week: str) -> int:
    """自動の最初の週から何週目か(0 始まり。前なら負)"""
    return (week_monday(week) - week_monday(rules["自動の最初の週"])).days // 7


def make_target(today: dt.date) -> str:
    """作る晩の「次の週」= 明日から 7 日のうちの月曜の週"""
    return week_id(today + dt.timedelta(days=7 - today.weekday()))


# ---- 読み書き ----

def load_rules(path: str = None) -> dict:
    return bs.load_rules(path or RULES_PATH)


def load_state() -> dict:
    st = publish.read_json(STATE_PATH, {})
    st.setdefault("weeks", {})
    return st


def save_state(st: dict) -> None:
    os.makedirs(os.path.dirname(STATE_PATH), exist_ok=True)
    publish.write_json(STATE_PATH, st)


def week_state(st: dict, week: str) -> dict:
    ws = st["weeks"].setdefault(week, {})
    for k, v in (("ai_calls", 0), ("tts_chars", 0), ("version", 1)):
        ws.setdefault(k, v)
    return ws


def load_stories(dirs: list = None) -> dict:
    """週 → (場所, 中身)。壊れたファイルは記録して飛ばす。同じ週が 2 つあれば名前の順で後の物"""
    out = {}
    for d in dirs or list(dict.fromkeys([STORIES_DIR, SAVE_DIR])):
        for p in sorted(glob.glob(os.path.join(d, "*.json"))):
            try:
                with open(p, encoding="utf-8") as f:
                    data = json.load(f)
                out[data["week"]] = (p, data)
            except (OSError, ValueError, KeyError, TypeError) as e:
                common.log(f"物語の JSON が読めません(飛ばします): {p} {e!r}")
    return out


def add_decision(dec: dict) -> bool:
    """decisions.json に 1 件足す(同じ id があれば足さない)。足したら True"""
    cur = publish.read_json(DECISIONS_PATH, [])
    if not isinstance(cur, list):
        raise common.CoachStop("decisions.json が並びの形でない(足していない)")
    if any(isinstance(d, dict) and d.get("id") == dec["id"] for d in cur):
        return False
    os.makedirs(os.path.dirname(DECISIONS_PATH), exist_ok=True)
    publish.write_json(DECISIONS_PATH, cur + [dec])
    return True


def answer_of(dec_id: str):
    """その判断の答えの選択肢(無ければ None)"""
    if not dec_id:
        return None
    hits = [a for a in publish.read_json(ANSWERS_PATH, []) if isinstance(a, dict) and a.get("id") == dec_id]
    return sorted(hits, key=lambda a: a.get("at", ""))[-1].get("choice") if hits else None


def _now() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def notify(week: str, key: str, question: str, detail: str) -> bool:
    return add_decision({"id": f"story-{week}-{key}", "asked_at": _now(), "question": question,
                         "detail": detail, "choices": ["わかりました"], "allow_note": True,
                         "closes_after_days": NOTICE_CLOSE_DAYS})


# ---- 続きの元(シリーズ・登場人物・前の話)----

def cast_of(data: dict) -> list:
    """登場人物 [{name, ja_name, slot}]。手で作った JSON(cast が無い)は listen_ja の頭の名前から拾う"""
    if data.get("cast"):
        return data["cast"]
    ja = {}
    for ep in data["episodes"]:
        rows = [r.strip() for r in re.split(r"<br\s*/?>", ep.get("listen_ja", ""))]
        for (who, _line), row in zip(ep["listen"], rows):
            m = re.match(r"^([^:：]{1,6})[:：]", row)
            if m and who not in ja:
                ja[who] = m.group(1)
    ja.setdefault("narrator", "語り")
    return [{"name": n, "ja_name": ja.get(n, n), "slot": ""} for n in data["voices"]]


def plan_series(target: str, stories: dict, rules: dict) -> dict:
    """続けるか新しく始めるか。返り値: new・series・shelf・voices・cast・previous(前の話の題と要約)"""
    prev = sorted(w for w in stories if w < target)
    shelves = rules["棚"]
    if prev:
        last = stories[prev[-1]][1]
        same = []
        for w in reversed(prev):
            if stories[w][1].get("series") != last.get("series"):
                break
            same.append(stories[w][1])
        if len(same) < rules["1 シリーズの週の数"]:
            lines = []
            for d in reversed(same):
                for ep in d["episodes"]:
                    lines.append(f"- {d['week']} ep{ep['ep']} \"{ep['title']}\": {ep.get('retell_model', '')}")
            return {"new": False, "series": last["series"], "shelf": last["shelf"], "voices": last["voices"],
                    "cast": cast_of(last), "previous": "\n".join(lines[-12:]), "sentences": sentences_of(same)}
        names = [s["名前"] for s in shelves]
        i = names.index(last["shelf"]) + 1 if last.get("shelf") in names else 0
        shelf = shelves[i % len(shelves)]
    else:
        shelf = shelves[0]
    return {"new": True, "series": "", "shelf": shelf["名前"], "voices": {}, "cast": [],
            "previous": "(This is the first week of a new series.)", "sentences": set()}


def _norm_sentence(s: str) -> str:
    return re.sub(r"[^a-z0-9 ]+", "", re.sub(r"<[^>]+>", " ", s).lower()).strip()


def sentences_of(datas: list) -> set:
    out = set()
    for d in datas:
        for ep in d["episodes"]:
            for _who, line in ep["listen"]:
                out.add(_norm_sentence(line))
            for s in re.split(r"(?<=[.!?])\s+", ep.get("read", "")):
                out.add(_norm_sentence(s))
    return {s for s in out if len(s.split()) >= 4}  # 短い挨拶(Thank you. など)は同じでよい


# ---- 弱点の語 ----

def weak_words(col, rules: dict, today: dt.date) -> list:
    """直近の取り込みの札のノートと、行の忘れの多いノートの並べ替えの欄のうち、英字だけの短い語句"""
    m = rules["混ぜる語"]
    since_ms = int(dt.datetime.combine(today - dt.timedelta(days=m["取り込みの日数"]), dt.time()).timestamp() * 1000)
    head = m["取り込みの札の頭"]
    rows = col.db.all("select id, sfld from notes where id >= ? and (' ' || tags || ' ') like ? order by id desc",
                      since_ms, f"% {head}%")
    try:
        did, _name = common.row_deck(col, m["忘れを見る行"])
        ids = list(col.decks.deck_and_child_ids(did))
        q = ",".join("?" * len(ids))
        rows += col.db.all(f"select n.id, n.sfld from notes n where n.id in (select nid from cards where "
                           f"(did in ({q}) or odid in ({q})) and lapses >= ?) order by n.id desc",
                           *ids, *ids, m["忘れの回数の下限"])
    except common.CoachStop:
        pass
    out, seen = [], set()
    for _nid, sfld in rows:
        s = re.sub(r"\s+", " ", re.sub(r"<[^>]+>|\[sound:[^\]]*\]", " ", str(sfld))).strip()
        if not re.fullmatch(r"[A-Za-z][A-Za-z' \-]*", s) or len(s.split()) > m["語の最大語数"]:
            continue
        if s.lower() not in seen:
            seen.add(s.lower())
            out.append(s)
    return out[: m["候補の最大数"]]


# ---- AI ----

def read_weak_words(col_path, rules: dict, today: dt.date) -> list:
    from anki.collection import Collection
    try:
        col = Collection(col_path) if col_path else common.open_col()
    except Exception as e:  # noqa: BLE001 — 語が読めなくても物語は作る(AI が段に合った語を選ぶ)
        common.log(f"物語を作る: 弱点の語を読めません({e!r})")
        return []
    try:
        return weak_words(col, rules, today)
    finally:
        col.close(downgrade=False)


def response_schema() -> dict:
    s, i = {"type": "STRING"}, {"type": "INTEGER"}

    def obj(props, req=None):
        return {"type": "OBJECT", "properties": props, "required": req or list(props)}

    ep = obj({"ep": i, "title": s,
              "listen": {"type": "ARRAY", "items": obj({"who": s, "line": s, "ja": s})},
              "read": s, "read_ja": s,
              "target_words": {"type": "ARRAY", "items": obj({"word": s, "ja": s, "example": s})},
              "retell_keywords": {"type": "ARRAY", "items": s}, "retell_model": s,
              "shadow": {"type": "ARRAY", "items": obj({"line": i, "hl": s})},
              "shadow_notes": {"type": "ARRAY", "items": obj({"pattern": s, "meaning": s})}})
    return obj({"series": s, "cast": {"type": "ARRAY", "items": obj({"name": s, "ja_name": s, "slot": s})},
                "episodes": {"type": "ARRAY", "items": ep}})


def build_prompt(plan: dict, rules: dict, ep_numbers: list, n_total: int, words: list) -> str:
    import gemini_client as gc
    tier = rules["段"][rules["今の段"]]
    shelf = next((s for s in rules["棚"] if s["名前"] == plan["shelf"]), {"名前": plan["shelf"], "向き": ""})
    slots = [k for k in rules["声の組"] if k != "narrator"]
    if plan["new"]:
        series_line = ("Create a NEW series. Give it a short English name (2 to 4 words) in \"series\". "
                       "Return the characters in \"cast\".")
        cast_line = (f"Create {len(slots)} main characters, one for each slot: {', '.join(slots)}. Each has a short "
                     "English first name, a katakana name (ja_name, up to 5 characters) and its slot.")
        name_rule = "<series name>"
    else:
        series_line = f"Continue the series \"{plan['series']}\". Return the same series name and cast."
        cast_line = "; ".join(f"{c['name']} ({c['ja_name']})" for c in plan["cast"])
        name_rule = plan["series"]
    tw, sh = rules["狙いの語の数"], rules["シャドーイングの行の数"]
    with open(PROMPT_PATH, encoding="utf-8") as f:
        tmpl = f.read()
    return gc._fill_placeholders(
        tmpl, tier=tier["説明"], shelf=shelf["名前"], shelf_hint=shelf["向き"], series_line=series_line,
        cast_line=cast_line, previous=plan["previous"], ep_numbers=", ".join(map(str, ep_numbers)),
        n_total=n_total, series_name_rule=name_rule, listen_min=tier["聞くの語数"][0],
        listen_max=tier["聞くの語数"][1], read_min=tier["読むの語数"][0], read_max=tier["読むの語数"][1],
        tw_min=tw[0], tw_max=tw[1], retell_n=rules["言い直すの語の数"], sh_min=sh[0], sh_max=sh[1],
        weak_words=", ".join(words) if words else "(none — choose words that suit the level)",
        weak_per_ep=rules["混ぜる語"]["1 話に何語まで"])


def _on_fallback(a, b, r) -> None:
    common.log(f"AI のモデルを {a} から {b} へ切り替えました({r}。AI の回数に 1 回足します)")
    if EXTRA_CALL:
        EXTRA_CALL()


def default_call(prompt: str, schema: dict) -> str:
    import gemini_client as gc
    import tts_core
    cfg = tts_core.load_config()
    gc.FALLBACK_MODEL = cfg.get("gemini_fallback_model", gc.DEFAULT_FALLBACK_MODEL)
    gc.ON_MODEL_FALLBACK = _on_fallback
    return gc.call_gemini(prompt, cfg.get("gemini_api_key", ""), cfg.get("gemini_model") or "gemini-flash-latest",
                          timeout=180, response_schema=schema)


def parse_answer(text: str) -> dict:
    try:
        d = json.loads(text)
    except (TypeError, ValueError) as e:
        raise ValueError(f"AI の答えを JSON として読めませんでした: {str(text)[:60]}") from e
    if not isinstance(d, dict) or not isinstance(d.get("episodes"), list):
        raise ValueError("AI の答えに episodes が無い")
    return d


def to_episode(raw: dict, ja_names: dict) -> dict:
    """AI の答えの 1 話を、手で作った JSON(w01)と同じ形にする"""
    listen = [[str(x.get("who", "")).strip(), str(x.get("line", "")).strip()] for x in raw.get("listen") or []]
    ja = [str(x.get("ja", "")).strip() for x in raw.get("listen") or []]
    return {
        "ep": raw.get("ep"), "title": str(raw.get("title", "")).strip(),
        "target_words": [[t.get("word", ""), t.get("ja", ""), t.get("example", "")] for t in raw.get("target_words") or []],
        "listen": listen,
        "listen_ja": "<br>".join(f"{ja_names.get(w, w)[:6]}:{j}" for (w, _l), j in zip(listen, ja)),
        "read": str(raw.get("read", "")).strip(), "read_ja": str(raw.get("read_ja", "")).strip(),
        "retell_keywords": list(raw.get("retell_keywords") or []),
        "retell_model": str(raw.get("retell_model", "")).strip(),
        "shadow": [{"line": s.get("line"), "hl": s.get("hl", "")} for s in raw.get("shadow") or []],
        "shadow_notes": [[s.get("pattern", ""), s.get("meaning", "")] for s in raw.get("shadow_notes") or []],
    }


# ---- 関所 ----

def episode_problems(ep: dict, voices: dict, rules: dict, old_sentences: set = frozenset(), tier: str = None) -> list:
    """1 話の外れ(空なら通る)。数え方の値は表"""
    p = []
    try:
        p += bs.check({"tier": tier, "episodes": [ep]}, rules, quiet=True)
    except (KeyError, TypeError, ValueError) as e:
        return [f"第{ep.get('ep')}話 形が崩れている({e!r})"]
    n = ep.get("ep")
    lo, hi = rules["狙いの語の数"]
    if not lo <= len(ep["target_words"]) <= hi:
        p.append(f"第{n}話 狙いの語が {len(ep['target_words'])} つ(範囲 {lo}〜{hi})")
    lines = ep["listen"]
    rows = [r for r in re.split(r"<br\s*/?>", ep.get("listen_ja", ""))]
    if len(rows) != len(lines):
        p.append(f"第{n}話 listen_ja の行が {len(rows)}(聞くは {len(lines)} 行)")
    for i, r in enumerate(rows):
        if not JA_RE.search(re.sub(r"^[^:：]{1,6}[:：]", "", r)):
            p.append(f"第{n}話 listen_ja の {i + 1} 行目に日本語が無い")
    for who, _line in lines:
        if who not in voices:
            p.append(f"第{n}話 声の無い話し手 {who}")
            break
    # 声の無い人に呼びかける会話 = その人が場面にいるのに話さず、ほかの人が言葉を伝える形になる
    # (2026-12-11 のユーザーの声:W50 第 4 話「佐藤に挨拶して手帳を渡した後、佐藤を除いた 2 人で話が進み時系列が飛ぶ」)
    for i, (_who, line) in enumerate(lines):
        for m in VOCATIVE_RE.finditer(line):
            if not any(m.group(2) in str(v) for v in voices):
                p.append(f"第{n}話 聞くの {i + 1} 行目で声の無い人「{m.group(1)}{m.group(2)}」に話しかけている")
                break
    lo, hi = rules["シャドーイングの行の数"]
    if not lo <= len(ep["shadow"]) <= hi:
        p.append(f"第{n}話 シャドーイングの行が {len(ep['shadow'])}(範囲 {lo}〜{hi})")
    if len(ep["shadow_notes"]) != len(ep["shadow"]):
        p.append(f"第{n}話 構文のメモの数がシャドーイングの行の数と違う")
    for s in ep["shadow"]:
        k = s.get("line")
        if not isinstance(k, int) or not 0 <= k < len(lines):
            p.append(f"第{n}話 shadow の行の番号 {k} が聞くの外")
        elif not s.get("hl") or s["hl"].lower() not in lines[k][1].lower():
            p.append(f"第{n}話 shadow の語句「{s.get('hl')}」が {k} 行目に無い")
    english = [line for _w, line in lines] + [ep["read"], ep["retell_model"]] + list(ep["retell_keywords"]) \
        + [t[0] for t in ep["target_words"]]
    if any(JA_RE.search(str(x)) for x in english):
        p.append(f"第{n}話 英語の欄に日本語がある")
    japanese = [ep["read_ja"]] + [t[1] for t in ep["target_words"]] + [m for _p, m in ep["shadow_notes"]]
    if any(not JA_RE.search(str(x)) for x in japanese):
        p.append(f"第{n}話 日本語の欄が英語だけ")
    again = sentences_of([{"episodes": [ep]}]) & set(old_sentences)
    if again:
        p.append(f"第{n}話 前の話と同じ文がある({len(again)} 文)")
    return p


def week_problems(data: dict, rules: dict, old_sentences: set = frozenset()) -> list:
    p = []
    nums = [ep.get("ep") for ep in data["episodes"]]
    if nums != list(range(1, len(nums) + 1)):
        p.append(f"話の番号が 1〜{len(nums)} の並びでない: {nums}")
    if len(nums) < rules["話の数の下限"]:
        p.append(f"話の数が {len(nums)}(下限 {rules['話の数の下限']})")
    seen = set(old_sentences)
    for ep in data["episodes"]:
        p += episode_problems(ep, data["voices"], rules, seen, data.get("tier"))
        seen |= sentences_of([{"episodes": [ep]}])
    return p


# ---- 作る ----

def draft_path(week: str) -> str:
    return os.path.join(os.path.dirname(STATE_PATH), f"story_draft_{week}.json")


def generate(target: str, plan: dict, rules: dict, words: list, ws: dict, call, apply: bool,
             save=None) -> dict | None:
    """AI に作らせ、関所を通った話を下書きに足す。全部そろえば 1 週の JSON を返す(そろわなければ None)。
    AI の回数は呼ぶ前に足して save()(途中で止められても数え漏れない)。予備のモデルへの切り替えも 1 回と数える"""
    global EXTRA_CALL
    save = save or (lambda: None)

    def extra():
        ws["ai_calls"] += 1
        save()

    EXTRA_CALL = extra
    try:
        return _generate(target, plan, rules, words, ws, call, apply, save)
    finally:
        EXTRA_CALL = None


def _generate(target, plan, rules, words, ws, call, apply, save):
    n_total = rules["1 週の話の数"]
    draft = publish.read_json(draft_path(target), None) if apply else None
    if not draft or draft.get("version") != ws["version"]:
        draft = {"version": ws["version"], "series": plan["series"], "shelf": plan["shelf"],
                 "voices": plan["voices"], "cast": plan["cast"], "episodes": {}}
    lim = rules["上限"]
    night_calls = 0
    while True:
        missing = [n for n in range(1, n_total + 1) if str(n) not in draft["episodes"]]
        if not missing:
            break
        if night_calls >= lim["AI の 1 晩の回数"]:
            common.log(f"物語 {target}: 今夜の AI の回数 {night_calls} に達しました(残り {missing} 話は次の晩)")
            break
        if ws["ai_calls"] >= lim["AI の 1 週の回数"]:
            common.log(f"物語 {target}: この週の AI の回数が上限 {lim['AI の 1 週の回数']} に達しました。止めます")
            if apply:
                notify(target, "limit-ai", f"{target} の物語:AI の回数が上限に達しました",
                       f"AI を {ws['ai_calls']} 回呼んでも {len(missing)} 話がそろいませんでした。"
                       "この週の物語は入れません(01 は前の週の残りが出ます)。次の会話で Claude が見ます。")
            break
        chunk = missing[: rules["1 回に作る話の数"]]
        cur = dict(plan, series=draft["series"] or plan["series"], cast=draft["cast"] or plan["cast"],
                   new=plan["new"] and not draft["series"])
        prompt = build_prompt(cur, rules, chunk, n_total, words)
        night_calls += 1
        ws["ai_calls"] += 1
        save()
        try:
            raw = parse_answer(call(prompt, response_schema()))
        except ValueError as e:
            common.log(f"物語 {target}: {e}")
            continue
        except Exception as e:  # noqa: BLE001 — AI が混んでいる・時間切れ・上限(呼べない)= 今夜はここまで。通った話は下書きに残っている
            common.log(f"物語 {target}: AI を呼べませんでした({e!r})。通った話は取っておき、残り {missing} 話は次の晩に")
            break
        if not draft["series"]:  # 新しいシリーズ:名前と登場人物は最初に通った答えで決める
            cast = [c for c in raw.get("cast") or [] if c.get("name")]
            voices = {}
            for c in cast:
                v = rules["声の組"].get(str(c.get("slot", "")).strip().lower())
                if v:
                    voices[c["name"]] = v
            if not str(raw.get("series", "")).strip() or len(voices) < 2:
                common.log(f"物語 {target}: 新しいシリーズの名前か登場人物が足りない(作り直し)")
                continue
            if "narrator" in rules["声の組"]:
                voices.setdefault("narrator", rules["声の組"]["narrator"])
            draft.update(series=str(raw["series"]).strip(), cast=cast, voices=voices)
        ja_names = {c["name"]: c.get("ja_name") or c["name"] for c in draft["cast"]}
        ja_names.setdefault("narrator", "語り")
        seen = set(plan["sentences"])
        for e in draft["episodes"].values():
            seen |= sentences_of([{"episodes": [e]}])
        got = [to_episode(r, ja_names) for r in raw["episodes"] if isinstance(r, dict)]
        if sorted(e["ep"] for e in got) != chunk and len(got) == len(chunk):
            # 番号の付け方の違い(シリーズの通し番号で返す等)は、頼んだ数と同じなら並びで振り直す
            common.log(f"物語 {target}: 話の番号 {[e['ep'] for e in got]} を {chunk} に振り直します")
            for e, n in zip(got, chunk):
                e["ep"] = n
                e["title"] = re.sub(r"第\s*\d+\s*話", f"第{n}話", e["title"])
        for ep in got:
            if ep["ep"] not in chunk or str(ep["ep"]) in draft["episodes"]:
                common.log(f"物語 {target}: 頼んでいない話の番号 {ep['ep']}(頼んだのは {chunk})")
                continue
            probs = episode_problems(ep, draft["voices"], rules, seen)
            if probs:
                common.log(f"物語 {target}: 関所で落ちた: " + " / ".join(probs[:4]))
                continue
            draft["episodes"][str(ep["ep"])] = ep
            seen |= sentences_of([{"episodes": [ep]}])
            common.log(f"物語 {target}: 第{ep['ep']}話 通った「{ep['title']}」")
            if apply:  # 通った話は 1 話ごとに下書きへ(後で止まっても、呼んだ分の成果を捨てない。2026-12-09 の総点検)
                os.makedirs(os.path.dirname(draft_path(target)), exist_ok=True)
                publish.write_json(draft_path(target), draft)
    if apply:
        os.makedirs(os.path.dirname(draft_path(target)), exist_ok=True)
        publish.write_json(draft_path(target), draft)
    if any(str(n) not in draft["episodes"] for n in range(1, n_total + 1)):
        return None
    return {"week": target, "tier": rules["今の段"], "shelf": draft["shelf"], "series": draft["series"],
            "voices": draft["voices"], "cast": draft["cast"], "made_by": "story_make",
            "episodes": [draft["episodes"][str(n)] for n in range(1, n_total + 1)]}


def tts_chars_needed(data: dict) -> int:
    import tts_core
    cfg = tts_core.load_config()
    seen, n = set(), 0
    for text, voice in bs.audio_lines(data):
        if (text, voice) not in seen and not os.path.exists(bs.cache_path(text, voice, cfg)):
            n += len(text)
        seen.add((text, voice))
    return n


def audio_ok(week: str, data: dict, ws: dict, rules: dict, apply: bool) -> bool:
    """音声の 1 週の字数の上限を越えないか(越えるなら知らせて False)"""
    need = tts_chars_needed(data)
    lim = rules["上限"]["音声の 1 週の字数"]
    if ws["tts_chars"] + need > lim:
        common.log(f"物語 {week}: 音声が {ws['tts_chars']} + {need} 字で上限 {lim} を越えるので止めます")
        if apply:
            notify(week, "limit-tts", f"{week} の物語:音声の字数が上限を越えます",
                   f"これまで {ws['tts_chars']} 字・今回 {need} 字(上限 {lim} 字)。この週の物語は入れません。"
                   "次の会話で Claude が見ます。")
        return False
    ws["_need"] = need
    return True


def out_apkg(data: dict, suffix: str = "") -> str:
    base = os.path.splitext(os.path.basename(bs.apkg_path(data)))[0]
    return os.path.join(OUTPUT_DIR, base + suffix + ".apkg")


def needs_yes(week: str, ws: dict, rules: dict) -> bool:
    """「入れる」の答えを待つか。最初の数週と、「作り直す」の後の版(2 版目から。何週目でも)"""
    return week_index(rules, week) < rules["はいを待つ週の数"] or ws.get("version", 1) > 1


@contextlib.contextmanager
def counting_tts(ws: dict, save):
    """音声を 1 文作るごとに字数を足して保存する(途中で止まっても払った分が残る)。取ってある音声は数えない"""
    orig = bs.tts_wav

    def counted(text, voice, cfg):
        fresh = not os.path.exists(bs.cache_path(text, voice, cfg))
        wav = orig(text, voice, cfg)
        if fresh:
            ws["tts_chars"] += len(text)
            save()
        return wav

    bs.tts_wav = counted
    try:
        yield
    finally:
        bs.tts_wav = orig


def decision_for(week: str, data: dict, ws: dict, rules: dict) -> dict:
    first_wait = needs_yes(week, ws, rules)
    ch = rules["判断の選択肢"]["はいを待つ週" if first_wait else "そのほかの週"]
    ep1 = data["episodes"][0]
    titles = " / ".join(ep["title"] for ep in data["episodes"])
    words = ", ".join(t[0] for ep in data["episodes"] for t in ep["target_words"])
    head = " ".join(f"{who}: {line}" for who, line in ep1["listen"][:3])
    when = ("作り直した版なので、" if ws.get("version", 1) > 1 else "") + \
        "「入れる」を押した時だけ、日曜の夜に入れます(作ったその晩は入れません)" if first_wait else \
        "「今週は入れない」「作り直す」を押さなければ、日曜の夜に入れます(次の週はまた作ります)"
    return {"id": f"story-{week}-v{ws['version']}", "asked_at": _now(),
            "question": f"{week} の物語「{data['series']}」({len(data['episodes'])} 話)を入れますか",
            "detail": f"{when}。題:{titles}。狙いの語:{words}。第 1 話の最初の 3 行:{head}",
            "choices": list(ch), "allow_note": True, "pc": True,  # pc = 答えは story_put が使う(publish の印)
            "closes_after_days": NOTICE_CLOSE_DAYS}  # その週が過ぎたら要らない(答えても答えなくても 14 日で外す)


def run_make(today: dt.date, *, apply: bool, col=None, col_path: str = None, call=None, rules: dict = None) -> int:
    """col を渡さなければ、AI を呼ぶ時だけ col_path(無ければコーチの写し)を開いて弱点の語を読む(読むだけ)"""
    rules = rules or load_rules()
    call = call or default_call
    if weekday_name(today) not in rules["作る曜日"]:
        common.log(f"物語を作る: 今日({weekday_name(today)})は作る曜日でない")
        return 0
    target = make_target(today)
    if week_index(rules, target) < 0:
        common.log(f"物語を作る: {target} は自動の最初の週 {rules['自動の最初の週']} より前")
        return 0
    st = load_state()
    ws = week_state(st, target)
    if ws.get("put_at"):
        common.log(f"物語を作る: {target} はもう入れてある")
        return 0
    stories = load_stories()
    # 「作り直す」の答え:その週の JSON を脇へ移し、版を進める(同じ答えで 2 回移さない)
    ans = answer_of(ws.get("decision_id"))
    if ans in rules["判断の選択肢"]["作り直す答え"] and ws.get("redo_for") != ws.get("decision_id"):
        common.log(f"物語 {target}: 答えが「{ans}」なので作り直します")
        if apply:
            if target in stories:
                aside = os.path.join(SAVE_DIR, "_set_aside")  # 手で置いた物も、リポジトリの外へ
                os.makedirs(aside, exist_ok=True)
                shutil.move(stories[target][0], os.path.join(aside, f"v{ws['version']}_" +
                                                             os.path.basename(stories[target][0])))
            ws["redo_for"] = ws.pop("decision_id")
            ws["version"] += 1
            ws.pop("built", None)
            stories = load_stories()
    if target in stories:
        path, data = stories[target]
        common.log(f"物語 {target}: JSON があるので AI は呼びません({os.path.basename(path)})")
    else:
        if not apply:
            common.log(f"物語 {target}: 下見(--apply で AI に作らせます。この週の AI {ws['ai_calls']} 回目まで済み)")
            return 0
        plan = plan_series(target, stories, rules)
        words = weak_words(col, rules, today) if col is not None else read_weak_words(col_path, rules, today)
        common.log(f"物語 {target}: {'新しいシリーズ' if plan['new'] else plan['series'] + ' の続き'}・"
                   f"棚 {plan['shelf']}・混ぜる語の候補 {len(words)}")
        try:
            data = generate(target, plan, rules, words, ws, call, apply, save=lambda: save_state(st))
        finally:
            save_state(st)
        if data is None:
            return 0
        probs = week_problems(data, rules, plan["sentences"])
        if probs:  # 話ごとに通っているので、ここで落ちるのは週の形だけ
            common.log(f"物語 {target}: 週の関所で落ちた: {probs[:3]}")
            return 1
        os.makedirs(SAVE_DIR, exist_ok=True)
        slug = os.path.basename(bs.apkg_path(data))[: -len(f"_{target}.apkg")].lower()  # é → e(.apkg と同じ名前の作り)
        path = os.path.join(SAVE_DIR, f"{target}_{slug}.json")
        publish.write_json(path, data)
        common.log(f"物語 {target}: 保存しました {path}")
        if os.path.exists(draft_path(target)):
            os.remove(draft_path(target))
    probs = week_problems(data, rules)
    if probs:
        common.log(f"物語 {target}: JSON が関所を通りません(入れません): {probs[:3]}")
        return 1
    if not ws.get("built"):
        if not audio_ok(target, data, ws, rules, apply):
            save_state(st)
            return 0
        if not apply:
            common.log(f"物語 {target}: 下見(音声 {ws.pop('_need')} 字を作って .apkg にします)")
            return 0
        ws.pop("_need", None)
        with counting_tts(ws, lambda: save_state(st)):
            bs.build(data, out_apkg(data))
        ws["built"] = _now()
        save_state(st)
    if not ws.get("decision_id") and apply:
        dec = decision_for(target, data, ws, rules)
        add_decision(dec)
        ws["decision_id"] = dec["id"]
        save_state(st)
        common.log(f"物語 {target}: 判断を出しました {dec['id']}")
    return 0


def main() -> int:
    if sys.stdout is not None:  # タスク スケジューラの pythonw では画面が無い(記録は coach.log へ)
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--today", help="試し:今日の日付(YYYY-MM-DD)")
    ap.add_argument("--col", help="弱点の語を読むコレクション(既定はコーチの写し。読むだけ)")
    args = ap.parse_args()
    today = dt.date.fromisoformat(args.today) if args.today else dt.date.today()
    try:
        return run_make(today, apply=args.apply, col_path=args.col)
    except common.CoachStop as e:
        common.log("物語を作る: 止まりました: " + str(e))
        return 2


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except BaseException:  # noqa: BLE001 — pythonw では画面に出ないので、記録に残してから止まる
        import traceback
        common.log("物語を作るが止まりました(思わぬ誤り):\n" + traceback.format_exc())
        sys.exit(3)
