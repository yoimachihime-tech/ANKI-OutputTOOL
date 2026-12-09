"""新しい型の関所(設計書「03 の作り直し」K1〜K6)。面の中身(HTML にする前の dict)を見て、落ちる理由の一覧を返す。

数の線は表 LIMITS だけに置く(判定で直す時もコードは直さない)。
K3 の「AI に表だけ解かせて答えと合うか」は呼び出しが要るので weak_make.solve_problems(ここでは機械で決まる所 = 穴の語数・選択肢の中に答えが 1 つ)。
K5(音声は裏だけ)は型で守る(weak_type の表のテンプレに Say の欄が無い。試験で確かめる)。
"""
import difflib
import re

import weak_type as wt

LIMITS = {
    "front_chars": {"discriminate": 140, "blank": 120, "say": 160, "meaning": 120},  # K2
    "blank_max_words": 3,  # K3
    "small_fix_chars": 2,  # K6:元の文と直した文の違い(大小・句読点を除く)がこの文字数以下 = 小さい直し(数えて決める)
    "same_sentence_ratio": 0.85,  # K4:これ以上似た文は「同じ文」
    # 場面で言う(型 + 日本語の 1 文 → 英文 1 つ。2026-12-09 のユーザーの頼み)
    "say_max_words": 18,  # K2:答えの英文の語の数
    "pattern_min_word": 4,  # K3:型の英語の語のうち、この文字数以上の語を「型の語」として答えの中に探す
    "pattern_min_hits": 1,  # K3:型の語が答えにこの数以上あれば「型を使っている」(型にそういう語が無ければ見ない)
    "skeleton_max_cue_ratio": 0.5,  # K3:骨組みで頭文字を出す語(割れた語)が答えの語のこの割合を越えたら骨組みを付けず外す
}
WORD_RE = re.compile(r"[A-Za-z']+")


def _words(text: str) -> list:
    return [w.lower() for w in WORD_RE.findall(text)]


def _leaks(answer: str, shown: str) -> list:
    """答えの語(と変化形)が見える文字に出ているか。短い語(4 文字以下)はそのままの語、長い語は語幹で見る。"""
    shown_words = _words(shown)
    out = []
    for w in _words(answer):
        if len(w) <= 4:
            hit = w in shown_words
        else:
            stem = w[:max(4, len(w) - 2)]
            hit = any(s.startswith(stem) for s in shown_words)
        if hit:
            out.append(w)
    return out


def shown_front(face: dict) -> str:
    """面の表に見える文字のうち、答えが出てはいけない所(選択肢と型は除く)。"""
    f = face["form"]
    if f == "discriminate":
        return face["ja"] + " " + face["sentence"]
    if f == "blank":
        return face["ja"] + " " + wt.fill(face["sentence"], wt.hint_for(face["answer"]))
    if f == "say":
        return face["ja"]  # 型は見せて使う物なので外す。日本語の 1 文に答えの英語が出てはいけない(頭文字の骨組みも外す = 頭文字 t・i を答えの語と取り違えない。骨組みは skeleton_ok で別に見る)
    return ""  # meaning(英語の語が問い)は K1 の外


def _front_len(face: dict) -> int:
    f = face["form"]
    if f == "discriminate":
        return len(face["ja"]) + len(face["sentence"]) + sum(len(c) for c in face["choices"])
    if f == "blank":
        return len(face["ja"]) + len(face["sentence"])
    if f == "say":
        return len(face["pattern"]) + len(face["ja"])  # 骨組みは数えない(長さは say_max_words で決まる。数えると骨組みを足しただけで落ちる)
    return len(face["word"]) + len(face["example"])


def _sentences(face: dict) -> list:
    f = face["form"]
    if f in ("discriminate", "blank"):
        return [wt.fill(face["sentence"], face["answer"])]
    if f == "say":
        return [face["answer"]]
    return [face["example"]]


ANSWER_FIELD = {"discriminate": "answer", "blank": "answer", "meaning": "word"}  # 面の形 → 答えの語の欄(場面で言うは無い)


def answer_words(face: dict) -> str:
    """面が問う答えの語(大小・句読点を外した語の並び)。答えの決まらない形は空。"""
    k = ANSWER_FIELD.get(face.get("form"))
    return " ".join(_words(face.get(k, ""))) if k else ""


def _similar(a: str, b: str) -> bool:
    return difflib.SequenceMatcher(None, " ".join(_words(a)), " ".join(_words(b))).ratio() >= LIMITS["same_sentence_ratio"]


SENTENCE_BREAK_RE = re.compile(r"[.!?]+[\"')]*\s+\S")


def pattern_words(pattern: str) -> list:
    """型の英語の語のうち、答えの中に探す語(LIMITS の pattern_min_word 文字以上。置き場の印は日本語で書く決まり)。"""
    return [w for w in _words(pattern) if len(w.strip("'")) >= LIMITS["pattern_min_word"]]


def uses_pattern(pattern: str, answer: str) -> bool:
    """答えが型を使っているか。型の語の頭 max(3, 長さ−2) 文字で答えの語を探す(lend → lends・lent、
    alleged → allege… = 語の変化を表で持たない)。型の語が pattern_min_hits 以上あれば使っている。型の語が無ければ見ない。"""
    want = pattern_words(pattern)
    if not want:
        return True
    have = _words(answer)
    hits = sum(1 for w in want if any(h.startswith(w[:max(3, len(w) - 2)]) for h in have))
    return hits >= min(LIMITS["pattern_min_hits"], len(want))


def _say_problems(face: dict) -> list:
    why = []
    n = len(face["answer"].split())
    if n > LIMITS["say_max_words"]:
        why.append(f"K2 答えが長い: {n} 語")
    if SENTENCE_BREAK_RE.search(face["answer"].strip()):
        why.append("K3 答えが 1 文でない")
    if not uses_pattern(face["pattern"], face["answer"]):
        why.append(f"K3 答えに型の語が無い: {', '.join(pattern_words(face['pattern']))}")
    if "skeleton_cues" in face and not skeleton_ok(face["answer"], face["skeleton_cues"]):
        why.append("K1 頭文字の骨組みに、割れた語の頭文字のほかの綴りが出る")
    return why


def _showable(word: str) -> bool:
    """骨組みで頭文字を出せる語(英数字 2 文字以上。1 文字の語 I・a は頭文字が答えそのもの)。"""
    return sum(ch.isalnum() for ch in word) >= 2


def skeleton_ok(answer: str, cues) -> bool:
    """骨組み(weak_type.skeleton)に出る英数字が、cues の語の頭文字だけか(ほかの語・2 文字目からは下線)。
    cues は答えの語の番号の並び(範囲の外・数でない物があれば NG。頭文字を 1 つも出さない骨組みも NG)。
    骨組みは K1(表に答えの語が見えるか)の外 = 頭文字の t や i を答えの語 the・I と取り違えないよう、ここで別に見る。"""
    words = wt.SKEL_WORD_RE.findall(answer)
    if not isinstance(cues, list) or not all(isinstance(i, int) and not isinstance(i, bool) and 0 <= i < len(words)
                                             for i in cues):
        return False
    want = [words[i][0] for i in sorted(set(cues)) if _showable(words[i])]
    got = [ch for ch in wt.skeleton(answer, cues) if ch.isalnum()]
    return bool(want) and got == want


def skeleton_cues(answer: str, got: str) -> list:
    """K3 の AI の答え got と正解 answer の語の並びを比べ、正解側で置き換え・足しになった語の番号(頭文字を出せる語だけ)。
    AI が余分な語を足しただけ(正解側に違う語が無い)なら空 = 骨組みを付けない。大小は見ない。"""
    want = [w.lower() for w in wt.SKEL_WORD_RE.findall(answer)]
    have = [w.lower() for w in wt.SKEL_WORD_RE.findall(got or "")]
    words = wt.SKEL_WORD_RE.findall(answer)
    out = []
    for op, _i1, _i2, j1, j2 in difflib.SequenceMatcher(None, have, want, autojunk=False).get_opcodes():
        if op in ("replace", "insert"):
            out += [j for j in range(j1, j2) if _showable(words[j])]
    return out


def skeleton_too_many(answer: str, cues) -> bool:
    """頭文字を出す語が答えの語の LIMITS の割合を越える = 手がかりが多すぎる(骨組みを付けずに外す)。"""
    n = len(wt.SKEL_WORD_RE.findall(answer))
    return not n or len(cues) > LIMITS["skeleton_max_cue_ratio"] * n


# 同じ英文とみなす決まり(場面で言うの K3。2026-12-09)。大小・句読点・空白を外し、短縮形を開く。
# 開き方が 2 つ以上ある短縮形('d・'s)は、どれかで合えば同じ。英語の書き方の決まりなので、新しい語が出ても足さない
CONTRACTION_WHOLE = {"won't": [("will", "not")], "can't": [("can", "not")], "cannot": [("can", "not")],
                     "shan't": [("shall", "not")]}
CONTRACTION_TAIL = [("n't", [("not",)]), ("'ll", [("will",)]), ("'re", [("are",)]), ("'ve", [("have",)]),
                    ("'m", [("am",)]), ("'d", [("would",), ("had",)]), ("'s", [None, ("is",), ("has",), ("us",)])]
MAX_READINGS = 256  # 開き方の組の数の上限(越えたら残りの短縮形は 1 つ目の開き方だけ)


def _token_readings(tok: str) -> list:
    if tok in CONTRACTION_WHOLE:
        return CONTRACTION_WHOLE[tok]
    for tail, alts in CONTRACTION_TAIL:
        if tok.endswith(tail) and len(tok) > len(tail):
            base = tok[: -len(tail)]
            return [(tok,) if a is None else (base,) + a for a in alts]
    return [(tok,)]


def sentence_readings(text: str) -> set:
    """英文を、比べる語の並びの組(短縮形の開き方ごと)にする。"""
    t = (text or "").lower().replace("’", "'").replace("‘", "'")
    tokens = [w.strip("'") for w in re.findall(r"[a-z0-9]+(?:'[a-z]+)*", t)]
    out = [()]
    for tok in tokens:
        alts = _token_readings(tok)
        if len(out) * len(alts) > MAX_READINGS:
            alts = alts[:1]
        out = [o + a for o in out for a in alts]
    return set(out)


def same_sentence(a: str, b: str) -> bool:
    """2 つの英文を同じとみなすか(大小・句読点・空白・短縮形の違いだけなら同じ)。"""
    return bool(sentence_readings(a) & sentence_readings(b))


def check_face(face: dict) -> list:
    """1 つの面の関所(K1・K2・K3)。落ちる理由の一覧(空なら通る)。"""
    why = []
    if face["form"] in ("discriminate", "blank") and face["sentence"].count(wt.BLANK) != 1:
        return [f"K3 文の穴({wt.BLANK})が 1 つでない"]  # 崩れた面はほかの関所を見ずに落とす
    leaks = _leaks(face.get("answer", ""), shown_front(face)) if face["form"] in ("discriminate", "blank", "say") else []
    if leaks:
        why.append(f"K1 表に答えの語が見える: {', '.join(leaks)}")
    n = _front_len(face)
    if n > LIMITS["front_chars"][face["form"]]:
        why.append(f"K2 表が長い: {n} 字")
    if face["form"] == "say":
        why += _say_problems(face)
    if face["form"] == "blank" and len(face["answer"].split()) > LIMITS["blank_max_words"]:
        why.append(f"K3 穴が {len(face['answer'].split())} 語")
    if face["form"] == "discriminate":
        if [c.lower() for c in face["choices"]].count(face["answer"].lower()) != 1:
            why.append("K3 選択肢の中に答えがちょうど 1 つでない")
        if len({c.lower() for c in face["choices"]}) != len(face["choices"]):
            why.append("K3 同じ選択肢が 2 つある")
    return why


def check_item(item: dict) -> dict:
    """ノートの関所。{面の番号: [理由]}(通った面は入れない)と、ノート全体の理由(キー 0)。"""
    out = {}
    for n, face in enumerate(item["faces"], 1):
        why = check_face(face)
        if why:
            out[n] = why
    # K4 同じ文を 2 回使わない(面どうし・元の文と)。同じ答えの語を 2 つの面で問わない(後の面を作り直しへ。2026-12-08 夜)
    seen = []
    seen_answers = set()
    origin = item.get("original", "")
    for n, face in enumerate(item["faces"], 1):
        a = answer_words(face)
        if a and a in seen_answers:
            out.setdefault(n, []).append("K4 ほかの面と同じ答えの語")
        if a:
            seen_answers.add(a)
        for s in _sentences(face):
            if origin and _similar(s, origin):
                out.setdefault(n, []).append("K4 元の文と同じ文")
            if any(_similar(s, t) for t in seen):
                out.setdefault(n, []).append("K4 ほかの面と同じ文")
            seen.append(s)
    # K6 大小・句読点・空白だけの直しはカードにしない(あなたの文だけ)。小さい直しは取り込みが数えて決める(fix_kind)
    if fix_kind(item.get("original", ""), item.get("corrected", "")) == "same":
        out.setdefault(0, []).append("K6 大小・句読点・空白だけの直し")
    return out


def _letters(text: str) -> str:
    return re.sub(r"[\W_]+", "", (text or "").lower())


def _plain(text: str) -> str:
    """大小・句読点を外し、空白を 1 つにした文(直しの文字数を数える元)。"""
    return " ".join(re.sub(r"[^\w\s']+", " ", (text or "").lower()).split())


def fix_kind(original: str, corrected: str) -> str:
    """直しの分け(2026-12-08 夜 S2)。"same" = 大小・句読点・空白だけ / "small" = 違いが small_fix_chars 文字以下 /
    "" = 大きい直し(または元か直しが空)。"""
    if not (original and corrected):
        return ""
    if _letters(original) == _letters(corrected):
        return "same"
    a, b = _plain(original), _plain(corrected)
    diff = sum(max(i2 - i1, j2 - j1) for op, i1, i2, j1, j2 in
               difflib.SequenceMatcher(None, a, b).get_opcodes() if op != "equal")
    return "small" if diff <= LIMITS["small_fix_chars"] else ""


def slip_pair(original: str, corrected: str) -> tuple:
    """小さい直しの「直す前の語 → 直した後の語」(大小を無視した語の並びの違う所。2 か所以上は / でつなぐ)。"""
    a, b = _words(original), _words(corrected)
    segs = [(" ".join(a[i1:i2]), " ".join(b[j1:j2]))
            for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b).get_opcodes() if op != "equal"]
    return (" / ".join(x for x, _y in segs), " / ".join(y for _x, y in segs))

