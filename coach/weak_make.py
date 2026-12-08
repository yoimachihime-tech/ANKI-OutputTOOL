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
    "say": {"pattern": S, "topics": LIST, "samples": LIST, "checks": LIST},
    "meaning": {"word": S, "example": S, "answer": S},
}
MIN_LIST = {"choices": 2, "topics": 1, "samples": 1, "checks": 1}


def load_table(path: str = None) -> dict:
    with open(path or KINDS_PATH, encoding="utf-8") as f:
        t = json.load(f)
    for name, k in t["kinds"].items():
        for form in k["faces"]:
            if form not in FORM_SCHEMAS:
                raise ValueError(f"kinds.json: 種類「{name}」の面の形「{form}」がありません")
        if not 1 <= len(k["faces"]) <= 4:
            raise ValueError(f"kinds.json: 種類「{name}」の面が 1〜4 でない")
    records = t.get("records", {})
    for name, r in records.items():
        if name in t["kinds"] or name == OLD:
            raise ValueError(f"kinds.json: 記録の行き先「{name}」が種類と同じ名前")
        if not (isinstance(r, dict) and r.get("file")):
            raise ValueError(f"kinds.json: 記録の行き先「{name}」に file がありません")
    for src, dst in t.get("routes", {}).items():
        if dst != OLD and dst not in t["kinds"] and dst not in records:
            raise ValueError(f"kinds.json: 経路「{src}」の行き先「{dst}」が種類にも記録にもありません")
    return t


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
    return gc._fill_placeholders(gc._load_shared_prompt(path), **values)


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


def small_fix(original: str, corrected: str) -> str:
    """K6(大小・句読点・空白だけの直し)に当たれば理由。AI を呼ぶ前に見る。小さい直しの数えは取り込み(capture)。"""
    import weak_gates as g
    if not (original and corrected):
        return ""
    r = g.check_item({"faces": [], "original": original, "corrected": corrected}).get(0)
    return r[0] if r else ""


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
    redone = []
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
    # まだ落ちる面を外す(1 つずつ外して見直す = 外した面との K4 で落ちていた面は残る)
    dropped = []
    while True:
        probs = face_problems(faces, original)
        if not probs:
            break
        i = min(probs)
        dropped.append([faces[i][0], probs[i]])
        faces.pop(i)
    if not faces:
        raise ValueError("関所で全部の面が落ちました: " + " / ".join(f"{f}: {' '.join(r)}" for f, r in dropped))
    item = {"key": _clean(raw.get("key")) or guid_src[:30], "kind": kind, "why": _clean(raw.get("why")),
            "detail": _clean(raw.get("detail")), "source": source, "faces": [f for _form, f in faces],
            "original": original, "guid_src": guid_src, "redone": redone, "dropped": dropped}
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
