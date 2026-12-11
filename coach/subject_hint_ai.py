"""習熟用の例文の訳に、省かれた・すり替わった主語を括弧で添える(AI で見る版。2026-12-11)。

subject_hint.py は代名詞の主語だけを語で見分けた。名詞の主語(例: "Up to what age can children enter …" の
訳「遊園地は何歳まで…」)は語の表では拾えないので、AI に 1 文ずつ「訳だけを見て英文の主語が決まるか・
決まらなければ訳の頭に何を添えるか」を答えさせる(設計書「習熟用の訳に主語を添える」)。
- --ask:AI に聞いて答えを %LOCALAPPDATA%/AnkiCoach/subject_hint_ai.json に溜める(英文と訳が同じ間は聞き直さない)。
- 引数なし:溜めた答えで下見(添える文を全部出す)。--apply:写しを取ってから訳の欄だけを書き、確かめ、同期する。
- 書くのは訳の欄(I1ExnJP)だけ。英文と音声には触らない。もう括弧で始まる訳は触らない。
--col <path> は試し用(同期しない)。
"""
import argparse
import hashlib
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))
import common  # noqa: E402
import subject_hint as sh  # noqa: E402

CACHE = os.path.join(common.DATA_DIR, "subject_hint_ai.json")
BATCH = 25
MAX_HINT = 14
PROMPT = """英語学習のカードの点検です。カードの表には日本語訳だけが出て、学習者はそれを見て英文を声に出して言います。
下の各組について、「日本語訳だけを見て、英文の文の主語(主節の主語)を学習者が決められるか」を判断してください。

- 決められる時(訳に主語に当たる語がある・命令文・形式主語の it / there 構文・疑問詞が主語)は hint を空文字にする。
- 決められない時(訳で主語が省かれている・訳の主語が英文の主語と別の物になっている)は、訳の頭に添える
  短い括弧書きを hint に入れる。形は「(子どもたちは)」「(その会社が)」のように、全角の括弧で囲んだ
  日本語の主語 + 助詞だけ(英語は入れない・12 字まで)。
- 英文の主語は subject_en に英語のまま書く。

{items}

各組の index と同じ index を付けて、全部の組について答えてください。"""
SCHEMA = {
    "type": "ARRAY",
    "items": {"type": "OBJECT", "properties": {
        "index": {"type": "INTEGER"}, "subject_en": {"type": "STRING"}, "hint": {"type": "STRING"}},
        "required": ["index", "subject_en", "hint"]},
}


def _key(en: str, jp: str) -> str:
    return hashlib.sha1((sh._plain(en) + "\n" + sh._plain(jp)).encode("utf-8")).hexdigest()


def examples(col):
    """[(nid, 訳の欄, 英文, 訳)] = 訳がまだ括弧で始まらない例文。"""
    m = col.models.by_name(sh.MODEL)
    if not m:
        raise common.CoachStop(f"型が無い: {sh.MODEL}")
    names = [f["name"] for f in m["flds"]]
    out = []
    for nid in col.db.list("select id from notes where mid = ? order by id", m["id"]):
        note = col.get_note(nid)
        for i in range(1, sh.MAX_EXAMPLES + 1):
            en_f, jp_f = f"I1Ex{i}EN", f"I1Ex{i}JP"
            if en_f not in names or jp_f not in names:
                continue
            en, jp = note[en_f], note[jp_f]
            text = sh._plain(jp)
            if sh._plain(en) and text and not text.startswith(("(", "(")):
                out.append((nid, jp_f, en, jp))
    return out


def load_cache(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def save_cache(path: str, data: dict) -> None:
    b = json.dumps(data, ensure_ascii=False, indent=1).encode("utf-8")
    with open(path + ".tmp", "wb") as f:
        f.write(b)
    os.replace(path + ".tmp", path)


def valid_hint(h: str) -> str:
    h = (h or "").strip().replace("(", "(").replace(")", ")")
    if not h:
        return ""
    if not (h.startswith("(") and h.endswith(")")) or len(h) > MAX_HINT or re.search(r"[A-Za-z]", h):
        return ""
    return h


def ask(rows, cache: dict, call) -> int:
    todo = [r for r in rows if _key(r[2], r[3]) not in cache]
    for s in range(0, len(todo), BATCH):
        part = todo[s:s + BATCH]
        items = "\n".join(f"[{i}] 英文: {sh._plain(en)}\n    訳: {sh._plain(jp)}"
                          for i, (_n, _f, en, jp) in enumerate(part, 1))
        got = json.loads(call(PROMPT.format(items=items), SCHEMA))
        by = {int(g.get("index", 0)): g for g in got if isinstance(g, dict)}
        for i, (_n, _f, en, jp) in enumerate(part, 1):
            g = by.get(i)
            if g is not None:  # 答えの無い組は溜めない = 次の --ask でもう一度聞く
                cache[_key(en, jp)] = {"subject_en": str(g.get("subject_en", "")), "hint": str(g.get("hint", ""))}
        common.log(f"習熟用の訳の主語(AI): {min(s + BATCH, len(todo))}/{len(todo)} 件を聞きました")
    return len(todo)


PARTICLE_TAIL = re.compile(r"(?:は|が|も|には|からは|により|によって|のおかげで|で|に)$")


def already_there(hint: str, subject_en: str, jp: str) -> bool:
    """AI が添えると答えても、訳にもう主語がある時は添えない(12/11 の下見で AI が多く取り違えた)。"""
    text = sh._plain(jp)
    core = PARTICLE_TAIL.sub("", hint[1:-1]).strip()
    if core and core in text:
        return True
    m = sh.SUBJ_RE.match(subject_en or "")
    if m and (subject_en or "").strip().lower() == m.group(1).lower():
        return any(w in text for w in sh.SUBJECTS[m.group(1).lower()][0])
    return False


def plan(rows, cache: dict):
    out = []
    for nid, f, en, jp in rows:
        c = cache.get(_key(en, jp)) or {}
        h = valid_hint(c.get("hint", ""))
        if h and already_there(h, c.get("subject_en", ""), jp):
            h = ""
        if h:
            out.append((nid, f, jp, h + jp.lstrip(), sh._plain(en)))
    return out


def main(argv=None) -> None:
    if sys.stdout is not None:
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--ask", action="store_true")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--col")
    ap.add_argument("--cache", default=CACHE)
    args = ap.parse_args(argv)
    if args.col:
        from anki.collection import Collection
        col, auth = Collection(args.col), None
        common.LOG_PATH = os.path.join(os.path.dirname(os.path.abspath(args.col)), "coach.log")
    else:
        try:
            auth = common.load_auth()
        except common.CoachStop as e:
            common.fail(str(e))
            return
        col = common.open_col()
    dst = None
    try:
        if auth:
            col, _ = common.sync(col, auth)
        rows = examples(col)
        cache = load_cache(args.cache)
        if args.ask:
            import gemini_client as gc
            import tts_core
            cfg = tts_core.load_config()
            key, model = cfg.get("gemini_api_key", ""), cfg.get("gemini_model") or "gemini-flash-latest"
            # 混んでいる時は予備のモデルへ(capture・story_make と同じ入れ方。入れないと 503 で止まる)
            gc.FALLBACK_MODEL = cfg.get("gemini_fallback_model", gc.DEFAULT_FALLBACK_MODEL)
            n = ask(rows, cache, lambda p, s: gc.call_gemini(p, key, model, timeout=120, response_schema=s))
            save_cache(args.cache, cache)
            common.log(f"習熟用の訳の主語(AI): 聞いた {n} 件・溜めた答え {len(cache)} 件")
        p = plan(rows, cache)
        missing = sum(1 for r in rows if _key(r[2], r[3]) not in cache)
        common.log(f"習熟用の訳の主語(AI): 添える {len(p)} 文・まだ聞いていない {missing} 文")
        for _n, _f, _old, new, en in p:
            common.log(f"  {en} → {sh._plain(new)}")
        if not p or not args.apply:
            if p:
                common.log("下見だけです(--apply で書きます)")
            return
        before = (col.card_count(), col.note_count(), col.db.scalar("select count() from revlog"),
                  col.db.scalar("select scm from col"))
        if auth:
            col, dst = common.backup(col, "before_subject_hint_ai")
            common.log(f"習熟用の訳の主語(AI): 書く前の写し {dst}")
        notes = {}
        for nid, f, _old, new, _en in p:
            note = notes.get(nid) or col.get_note(nid)
            note[f] = new
            notes[nid] = note
        col.update_notes(list(notes.values()))
        after = (col.card_count(), col.note_count(), col.db.scalar("select count() from revlog"),
                 col.db.scalar("select scm from col"))
        if after != before or plan(examples(col), cache):
            if dst:
                col.close(downgrade=False)
                import tidy_cards
                tidy_cards.restore(dst)
                col = common.open_col()
            raise common.CoachStop(f"確かめで食い違い(送っていない): {before} → {after}")
        if auth:
            try:
                col, _ = common.sync(col, auth)
            except BaseException as e:
                col.close(downgrade=False)
                import tidy_cards
                tidy_cards.restore(dst)
                col = common.open_col()
                raise common.CoachStop(f"同期に失敗したので、書く前の写しへ戻しました(送っていない): {e}")
            pending = col.db.scalar("select (select count() from notes where usn = -1)"
                                    " + (select count() from cards where usn = -1)")
            if pending:
                raise common.CoachStop(f"送っていないノート・カードが {pending} 個残った")
        common.log(f"習熟用の訳の主語(AI)を添えました: {len(p)} 文" + ("・AnkiWeb へ送りました" if auth else ""))
    except common.CoachStop as e:
        common.fail(str(e))
    finally:
        col.close(downgrade=False)


if __name__ == "__main__":
    main()
