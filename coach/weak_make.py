"""03 の新しい型「母艦 弱点 v1」のノートを作る(設計書「03 の作り直し」の残りの作り)。

- 種類の表 kinds.json:種類 → 頼みの文・面の並び。取り込みの種類 → 型(routes)。
- 頼みの文は coach/prompts/ の下(読み込みは gemini_client と同じ作り = {{name}} の差し込み)。
- 答えは構造化出力。答えの形(スキーマ)は面の形の表(FORM_SCHEMAS)から組む = 新しい種類はコードを直さずに足せる。
- 関所(weak_gates):K6(大小・句読点・空白だけの直し)は AI を呼ぶ前。面の関所で落ちた面だけを 1 回作り直し、まだ落ちる面は外す。
"""
from __future__ import annotations

import hashlib
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
KINDS_PATH = os.path.join(HERE, "kinds.json")
COMMON_PROMPT = os.path.join(HERE, "prompts", "weak_common.txt")
REDO_PROMPT = os.path.join(HERE, "prompts", "weak_redo.txt")
OLD = "今の型"
GUID_PREFIX = "bokan-weak"

S = {"type": "STRING"}
LIST = {"type": "ARRAY", "items": {"type": "STRING"}}
# 面の形ごとの答えの形(weak_type.FORMS の関数が読む欄と同じ)。新しい形は weak_type に関数 1 つと、ここに 1 行
FORM_SCHEMAS = {
    "discriminate": {"ja": S, "sentence": S, "choices": LIST, "answer": S},
    "blank": {"ja": S, "sentence": S, "answer": S},
    "say": {"pattern": S, "ja": S, "answer": S, "checks": LIST},  # 型 + 日本語の 1 文 → 英文 1 つ(2026-12-09)
    "meaning": {"word": S, "example": S, "answer": S},
}
MIN_LIST = {"choices": 2, "checks": 1}
BOOL = {"type": "BOOLEAN"}
# K3 の答えの形(面ごと)。AI に表だけを解かせる(2026-12-08 夜)
SOLVE_FACE = {"answer": S, "answer_text": S, "two_correct": BOOL, "two_correct_reason": S, "mismatch": BOOL, "mismatch_reason": S}


class SetupError(ValueError):
    """種類の表・頼みの文が読めない(行の中身ではなく設定の失敗)。取り込み・作り直しは回全体を止める(見直し J)。"""


def _read(path: str) -> str:
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError as e:
        raise SetupError(f"頼みの文を読めません: {path}: {e}") from e


def load_table(path: str = None) -> dict:
    try:
        with open(path or KINDS_PATH, encoding="utf-8") as f:
            t = json.load(f)
    except (OSError, ValueError) as e:
        raise SetupError(f"kinds.json を読めません: {e}") from e
    if not isinstance(t, dict) or not isinstance(t.get("kinds"), dict) or not isinstance(t.get("forms"), dict):
        raise SetupError("kinds.json に kinds・forms がありません")
    for name, k in t["kinds"].items():
        for form in k["faces"]:
            if form not in FORM_SCHEMAS:
                raise SetupError(f"kinds.json: 種類「{name}」の面の形「{form}」がありません")
        if not 1 <= len(k["faces"]) <= 4:
            raise SetupError(f"kinds.json: 種類「{name}」の面が 1〜4 でない")
        if len(set(k["faces"])) != len(k["faces"]):
            raise SetupError(f"kinds.json: 種類「{name}」に同じ面の形が 2 つある")  # 答えの形は面の形で引くため
    records = t.get("records", {})
    for name, r in records.items():
        if name in t["kinds"] or name == OLD:
            raise SetupError(f"kinds.json: 記録の行き先「{name}」が種類と同じ名前")
        if not (isinstance(r, dict) and r.get("file")):
            raise SetupError(f"kinds.json: 記録の行き先「{name}」に file がありません")
    for src, dst in t.get("routes", {}).items():
        if dst != OLD and dst not in t["kinds"] and dst not in records:
            raise SetupError(f"kinds.json: 経路「{src}」の行き先「{dst}」が種類にも記録にもありません")
    solve = t.get("solve")
    if solve is not None:
        if not (isinstance(solve, dict) and solve.get("prompt") and isinstance(solve.get("forms"), list)):
            raise SetupError("kinds.json: solve に prompt・forms がありません")
        for form in solve["forms"]:
            if form not in FORM_SCHEMAS:
                raise SetupError(f"kinds.json: solve の面の形「{form}」がありません")
    return t


def check_setup(table: dict = None) -> dict:
    """AI を呼ぶ前に、種類の表と使う頼みの文を全部読んで確かめる(読めなければ SetupError = 回全体を止める。見直し J)。"""
    table = table or load_table()
    paths = [COMMON_PROMPT, REDO_PROMPT] + [os.path.join(HERE, k["prompt"]) for k in table["kinds"].values()]
    if table.get("solve"):
        paths.append(os.path.join(HERE, table["solve"]["prompt"]))
    for p in paths:
        _read(p)
    return table


def record_dest(to: str, table: dict):
    """行き先が「記録だけ」の物(表の records)なら、その書き先 {file}。違えば None(2026-12-08 夜 U1)。"""
    return table.get("records", {}).get(to)


def route(capture_kind: str, table: dict) -> str:
    """取り込みの種類(単語・表現・英文の正しい文・英文の誤り・文法の質問・Tips)を、どの型で作るか。
    表に無ければ今の型(今の動きのまま)。"""
    return table.get("routes", {}).get(capture_kind, OLD)


# ---------------------------------------------------------------------------
# 頼みと答え
# ---------------------------------------------------------------------------
def response_schema(forms: list, with_head: bool = True) -> dict:
    faces = {"type": "OBJECT", "properties": {f: {"type": "OBJECT", "properties": FORM_SCHEMAS[f],
                                                   "required": list(FORM_SCHEMAS[f])} for f in forms},
             "required": list(forms)}
    if not with_head:
        return {"type": "OBJECT", "properties": {"faces": faces}, "required": ["faces"]}
    return {"type": "OBJECT", "properties": {"key": S, "why": S, "detail": S, "faces": faces},
            "required": ["key", "why", "detail", "faces"]}


def face_spec(forms: list, table: dict, numbers: list = None) -> str:
    numbers = numbers or list(range(1, len(forms) + 1))
    return "\n".join(f"- 面 {n}「{f}」: {table['forms'][f]}" for n, f in zip(numbers, forms))


def _prompt(path: str, **values) -> str:
    import gemini_client as gc
    return gc._fill_placeholders(_read(path), **values)


def _default_call(prompt, api_key, model, response_schema=None):
    import gemini_client as gc
    return gc.call_gemini(prompt, api_key, model, timeout=120, response_schema=response_schema)


def _parse(text: str) -> dict:
    try:
        d = json.loads(text)
    except (TypeError, ValueError) as e:
        raise ValueError(f"AI の答えを JSON として読めませんでした: {str(text)[:80]}") from e
    if not isinstance(d, dict):
        raise ValueError("AI の答えが JSON のオブジェクトでない")
    return d


TAG_RE = re.compile(r"<[^>]+>")


def _clean(v) -> str:
    return re.sub(r"\s+", " ", TAG_RE.sub("", v).replace("**", "")).strip() if isinstance(v, str) else ""


def normalize_face(form: str, raw, seed: str):
    """AI の面を weak_type が読む形に。欄が足りない・形が違う時は None(関所の「形が崩れている」)。"""
    if not isinstance(raw, dict):
        return None
    face = {"form": form}
    for k, t in FORM_SCHEMAS[form].items():
        if t is LIST:
            v = raw.get(k)
            items = [_clean(x) for x in v if _clean(x)] if isinstance(v, list) else []
            if len(items) < MIN_LIST.get(k, 1):
                return None
            face[k] = items
        else:
            v = _clean(raw.get(k))
            if not v:
                return None
            face[k] = v
    if form == "discriminate" and face["answer"] not in face["choices"]:
        # 答えの大小が選択肢と違う(do と Do)と描く所で落ちる(見直し S1)。大小を無視して合う選択肢の文字にそろえる
        same = [c for c in face["choices"] if c.lower() == face["answer"].lower()]
        if same:
            face["answer"] = same[0]
    if form == "discriminate":
        # 答えの位置が偏らないように、鍵から決まる並びにする(呼ぶたびに変わらない)
        face["choices"] = sorted(face["choices"], key=lambda c: hashlib.sha1((seed + "\x1f" + c).encode("utf-8")).hexdigest())
    return face


def face_problems(faces: list, original: str = "") -> dict:
    """faces: [(形, 面 or None)]。{位置: [理由]}。"""
    import weak_gates as g
    import weak_type as wt
    probs = {}
    for i, (_form, f) in enumerate(faces):
        if f is None:
            probs[i] = ["形が崩れている(欄が足りない)"]
            continue
        try:
            r = g.check_face(f)
            wt.FORMS[f["form"]](f)  # 試しに描く(描けない面は形の崩れ。見直し S1)
        except (KeyError, ValueError, TypeError, IndexError) as e:
            r = [f"形が崩れている({e})"]
        if r:
            probs[i] = r
    valid = [(i, f) for i, (_form, f) in enumerate(faces) if f is not None and i not in probs]
    for n, rs in g.check_item({"faces": [f for _i, f in valid], "original": original}).items():
        if n:
            probs.setdefault(valid[n - 1][0], []).extend(rs)
    return probs


# ---------------------------------------------------------------------------
# K3:AI に表だけ解かせる(2026-12-08 夜)
# ---------------------------------------------------------------------------
def solve_schema(forms: list) -> dict:
    face = {"type": "OBJECT", "properties": SOLVE_FACE, "required": list(SOLVE_FACE)}
    return {"type": "OBJECT", "properties": {"faces": {"type": "OBJECT", "properties": {f: face for f in forms},
                                                       "required": list(forms)}}, "required": ["faces"]}


def is_solve_schema(schema) -> bool:
    try:
        faces = schema["properties"]["faces"]["properties"]
        return bool(faces) and all("two_correct" in v["properties"] for v in faces.values())
    except (KeyError, TypeError, AttributeError):
        return False


def solve_text(face: dict) -> str:
    """表に見える物だけ(答え・裏・見本は渡さない)。"""
    import weak_type as wt
    f = face["form"]
    head = f"### {f}({wt.FORM_LABEL.get(f, f)})"
    if f == "discriminate":
        opts = " ".join(f"({chr(65 + i)}) {c}" for i, c in enumerate(face["choices"]))
        return f"{head}\n日本語訳: {face['ja']}\n英文: {face['sentence']}\n選択肢: {opts}\n問い: ___ に入る物を選択肢から 1 つ選ぶ"
    if f == "blank":
        n = len(face["answer"].split())
        return (f"{head}\n日本語訳: {face['ja']}\n英文: {wt.fill(face['sentence'], wt.hint_for(face['answer']))}\n"
                f"問い: 頭文字と下線の所に入る語({n} 語)を答える")
    if f == "say":
        n = len(face["answer"].split())
        return (f"{head}\n型: {face['pattern']}\n日本語: {face['ja']}\n"
                f"問い: 型を使って、この日本語を英語の 1 文({n} 語)で言う")
    raise ValueError(f"K3 で解けない面の形: {f}")


def read_choice(face: dict, got: str) -> str:
    """K3 の答えの文字を、見せた選択肢の本文に読む。記号(A・(C) など)は見せた選択肢の数の分だけ読む
    (選択肢が 5 つなら E まで。見直しの一覧 5)。記号が選択肢の本文と同じ(a など)なら本文のまま。"""
    if face["form"] != "discriminate":
        return got
    choices = face["choices"]
    letters = "".join(chr(65 + i) for i in range(min(len(choices), 26)))
    if not letters:
        return got
    cls = f"[{letters}{letters.lower()}]"
    letter = re.fullmatch(rf"\s*\(?({cls})\)?\.?\s*", got)
    if letter and got.strip().lower() not in [c.lower() for c in choices]:
        return choices[ord(letter.group(1).upper()) - 65]  # 記号だけで答えた = 見せた並びの選択肢
    return re.sub(rf"^\s*\(?{cls}\)\s*", "", got)  # 「(A) 本文」の記号を外す


def judge_solved(face: dict, r) -> list:
    """K3 の 1 つの面の答え → 落ちる理由(空なら通る)。答えが無く旗も立っていなければ None(判定できず)。
    答えは本文(answer_text)で比べ、無ければ answer(記号でもよい)を見せた選択肢で読む(見直しの一覧 5)。
    答えが空でも、正解が 2 つ・訳の食い違いの旗は効かせる(見直しの一覧 3)。"""
    import weak_gates as g
    if not isinstance(r, dict):
        return None
    flags = []
    if face["form"] == "discriminate" and r.get("two_correct") is True:
        flags.append(f"K3 正解になりうる選択肢が 2 つ以上: {_clean(r.get('two_correct_reason'))}")
    if r.get("mismatch") is True:
        flags.append(f"K3 日本語訳と英文の食い違い: {_clean(r.get('mismatch_reason'))}")
    raw = _clean(r.get("answer_text")) or _clean(r.get("answer"))
    if not raw:
        return flags or None
    got = read_choice(face, raw)
    if face["form"] == "say":
        # 決まった 1 文:大小・句読点・空白・短縮形の違いだけなら同じ(weak_gates.same_sentence。言い換えは違う)
        return flags + ([] if g.same_sentence(got, face["answer"]) else
                        [f"K3 AI の答え「{got}」が正解「{face['answer']}」と違う(日本語から 1 通りに決まらない)"])
    why = []
    want_w, got_w = g.WORD_RE.findall(face["answer"].lower()), g.WORD_RE.findall(got.lower())
    if face["form"] == "blank" and len(got_w) == len(want_w) and all(
            len(w) > 1 and x == w[1:] for x, w in zip(got_w, want_w)):
        got_w = want_w  # 頭文字を除いた下線の所だけで答えた(c_______ → ommutes)= 同じ答え
    if got_w != want_w:
        why.append(f"K3 AI の答え「{got}」が正解「{face['answer']}」と違う")
    return why + flags


def solve_problems(faces: list, positions, call, api_key: str, model: str, table: dict) -> tuple:
    """faces: [(形, 面 or None)]。positions の面のうち表の solve.forms の物を、1 回の呼び出しでまとめて解かせる。
    返り値 ({位置: [理由]}, [判定できなかった位置], 呼んだか)。呼ぶ段の失敗(上限・回線)はそのまま投げる。"""
    spec = table.get("solve")
    if not spec:
        return {}, [], False
    todo = [i for i in positions if faces[i][1] is not None and faces[i][0] in spec["forms"]]
    if not todo:
        return {}, [], False
    forms = [faces[i][0] for i in todo]
    text = _prompt(os.path.join(HERE, spec["prompt"]), faces="\n\n".join(solve_text(faces[i][1]) for i in todo))
    try:
        raw = _parse(call(text, api_key, model, response_schema=solve_schema(forms)))
    except Exception as e:  # noqa: BLE001
        import gemini_client as gc
        if isinstance(e, ValueError) or (isinstance(e, gc.GeminiClientError) and not isinstance(e, gc.GeminiCallError)):
            # 答えが読めない・空の返事・安全の止め = 落とさない(判定できず。見直しの一覧 4)
            return {}, list(todo), True
        raise  # 呼ぶ段の失敗(上限・回線)はそのまま
    got = raw.get("faces") if isinstance(raw.get("faces"), dict) else {}
    probs, unjudged = {}, []
    for i in todo:
        why = judge_solved(faces[i][1], got.get(faces[i][0]))
        if why is None:
            unjudged.append(i)
        elif why:
            probs[i] = why
    return probs, unjudged, True


def small_fix(original: str, corrected: str) -> str:
    """K6(大小・句読点・空白だけの直し)に当たれば理由。AI を呼ぶ前に見る。小さい直しの数えは取り込み(capture)。"""
    import weak_gates as g
    if not (original and corrected):
        return ""
    r = g.check_item({"faces": [], "original": original, "corrected": corrected}).get(0)
    return r[0] if r else ""


# 今夜の関所の数(台本ごとに 1 行で coach.log へ。K4 の当て方・「あなたの英文の誤り」を緩めるかは数を見て決める。
# 見直しの一覧 3・10)。値は台本 1 回の間だけ(reset_stats で 0 に)
# 種類ごと(あなたの英文の誤り など。種類の名前は表から来るので、新しい種類もコードを直さずに数える)
STATS = {}


def reset_stats() -> None:
    STATS.clear()
    STATS.update(items=0, k3_fail=0, k3_dropped=0, k3_unjudged=0, k4_redo=0, k4_dropped=0, kinds={})


reset_stats()


def _count(kind, first_probs, redone, dropped, k3_log, k3_bad, all_failed) -> None:
    STATS["items"] += 1
    STATS["k3_fail"] += len(k3_log.get("fails", []))
    STATS["k3_dropped"] += len(k3_bad)
    STATS["k3_unjudged"] += len(k3_log.get("unjudged", []))
    STATS["k4_redo"] += sum(1 for rs in first_probs.values() if any(str(r).startswith("K4") for r in rs))
    STATS["k4_dropped"] += sum(1 for _f, rs in dropped if any(str(r).startswith("K4") for r in rs))
    k = STATS["kinds"].setdefault(kind, {"items": 0, "redo": 0, "dropped": 0, "all_failed": 0})
    k["items"] += 1
    k["redo"] += len(redone)
    k["dropped"] += len(dropped)
    k["all_failed"] += bool(all_failed)


def stats_line(label: str) -> str:
    """今夜の関所の数の 1 行(作った数が 0 なら空)。"""
    s = STATS
    if not s.get("items"):
        return ""
    kinds = " / ".join(f"{n} {k['items']} 件: 作り直し {k['redo']} 面・外した {k['dropped']} 面・全部落ち {k['all_failed']} 件"
                       for n, k in sorted(s["kinds"].items()))
    return (f"関所の数({label}): AI で作った {s['items']} 件 / K3 落ちた面 {s['k3_fail']}・外した面 {s['k3_dropped']}・"
            f"判定なし {s['k3_unjudged']} / K4 作り直し {s['k4_redo']} 面・外した {s['k4_dropped']} 面 / {kinds}")


def make_item(kind: str, material: str, api_key: str, model: str, *, guid_src: str, source: str = "",
              original: str = "", corrected: str = "", call=None, table: dict = None) -> dict:
    """1 つの弱点のノートの中身(JSON にできる形)。K6 に当たれば {"skip": 理由}。
    呼ぶ段の失敗(上限・回線)はそのまま投げる。面が全部落ちたら ValueError。"""
    table = table or load_table()
    call = call or _default_call
    spec = table["kinds"][kind]
    forms = list(spec["faces"])
    k6 = small_fix(original, corrected)
    if k6:
        return {"skip": k6, "kind": kind, "guid_src": guid_src}
    common = _prompt(COMMON_PROMPT)
    prompt = _prompt(os.path.join(HERE, spec["prompt"]), common_rules=common, face_spec=face_spec(forms, table),
                     material=material)
    raw = _parse(call(prompt, api_key, model, response_schema=response_schema(forms)))
    seed = guid_src
    raw_faces = raw.get("faces") if isinstance(raw.get("faces"), dict) else {}
    faces = [(f, normalize_face(f, raw_faces.get(f), seed)) for f in forms]
    probs = face_problems(faces, original)
    # K3:機械の関所を通った面を、まとめて 1 回 AI に解かせる
    k3, unjudged, _called = solve_problems(faces, [i for i in range(len(faces)) if i not in probs], call, api_key, model,
                                           table)
    k3_log = {"fails": [[forms[i], k3[i]] for i in sorted(k3)], "unjudged": [forms[i] for i in unjudged]}
    for i, rs in k3.items():
        probs.setdefault(i, []).extend(rs)
    redone = []
    k3_bad = {}
    first_probs = {i: list(rs) for i, rs in probs.items()}  # 数え用(1 回目の関所で落ちた面と理由)
    if probs:
        bad = sorted(probs)
        redone = [forms[i] for i in bad]
        current = {f: face for f, face in faces if face}
        text = _prompt(REDO_PROMPT, common_rules=common,
                       face_spec=face_spec(redone, table, [i + 1 for i in bad]),
                       problems="\n".join(f"- 面 {i + 1}「{forms[i]}」: {' / '.join(probs[i])}" for i in bad),
                       item_json=json.dumps(current, ensure_ascii=False), material=material)
        try:
            raw2 = _parse(call(text, api_key, model, response_schema=response_schema(redone, with_head=False)))
        except ValueError:
            raw2 = {}  # 作り直しの答えが読めない = 落ちた面はそのまま外す
        raw2_faces = raw2.get("faces") if isinstance(raw2.get("faces"), dict) else {}
        for i in bad:
            faces[i] = (forms[i], normalize_face(forms[i], raw2_faces.get(forms[i]), seed))
        # 作り直した面のうち機械の関所を通った物だけ、もう 1 回 K3(まだ落ちれば外す)
        after = face_problems(faces, original)
        k3_bad, unj2, _called = solve_problems(faces, [i for i in bad if i not in after], call, api_key, model, table)
        k3_log["redo_fails"] = [[forms[i], k3_bad[i]] for i in sorted(k3_bad)]
        k3_log["unjudged"] += [forms[i] for i in unj2]
    # まだ落ちる面を外す。先に K3 で落ちた面、次に機械の関所(1 つずつ外して見直す = 外した面との K4 で落ちていた面は残る)
    dropped = [[faces[i][0], k3_bad[i]] for i in sorted(k3_bad)]
    for i in sorted(k3_bad, reverse=True):
        faces.pop(i)
    while True:
        probs = face_problems(faces, original)
        if not probs:
            break
        i = min(probs)
        dropped.append([faces[i][0], probs[i]])
        faces.pop(i)
    _count(kind, first_probs, redone, dropped, k3_log, k3_bad, all_failed=not faces)
    if not faces:
        raise ValueError("関所で全部の面が落ちました: " + " / ".join(f"{f}: {' '.join(r)}" for f, r in dropped))
    item = {"key": _clean(raw.get("key")) or guid_src[:30], "kind": kind, "why": _clean(raw.get("why")),
            "detail": _clean(raw.get("detail")), "source": source, "faces": [f for _form, f in faces],
            "original": original, "guid_src": guid_src, "redone": redone, "dropped": dropped, "k3": k3_log}
    try:
        import weak_type as wt
        wt.note_fields(item)  # 組み立ての前に試しに描く。落ちたらこの行の失敗(ほかの行は続く。見直し S1)
    except (KeyError, ValueError, TypeError, IndexError) as e:
        raise ValueError(f"作った中身をカードに描けませんでした: {e}") from e
    return item


# ---------------------------------------------------------------------------
# ノート
# ---------------------------------------------------------------------------
def norm(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip().lower()


def guid(item: dict, prefix: str = GUID_PREFIX) -> str:
    import genanki
    return genanki.guid_for(prefix, item["kind"], norm(item["guid_src"]))


def build_notes(items: list, tags: list) -> list:
    import genanki
    import weak_type as wt
    model = wt.genanki_model()
    return [genanki.Note(model=model, fields=wt.note_fields(i), guid=i.get("guid") or guid(i), tags=list(tags))
            for i in items if not i.get("skip")]


# 取り込みの行から材料の文を作る(頼みの文の {{material}})
def material_phrase(phrases: list, context: str) -> str:
    return f"学ぶ表現: {' / '.join(phrases)}\n見つけた文脈: {context or 'なし'}"


def material_question(question: str, context: str) -> str:
    return f"文法の質問: {question}\n文脈: {context or 'なし'}"


def material_error(c: dict) -> str:
    return (f"学ぶ人が書いた英文: {c.get('original', '')}\n直した文: {c.get('corrected', '')}\n"
            f"誤りの説明: {c.get('explanation', '')}\n誤りの種類: {c.get('category', '')}")
