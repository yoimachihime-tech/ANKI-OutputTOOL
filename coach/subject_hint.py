"""習熟用の例文の訳に、省かれた主語を括弧で添える(2026-12-11 のユーザーの声「訳の主語が省かれていて当てられない」)。

表は日本語の訳だけを見て英語で言う形(習熟用の 2 週の試し)。日本語は主語を省くので、
We / I / You … のどれで言うかが表から分からない。
- 英文が代名詞の主語(I・We・You・He・She・They)で始まり、訳にその主語の語が無い文だけ、
  訳の頭に「(私たちは)」のように添える。直すのは訳の欄(I1ExnJP)だけ。英文と音声には触らない。
- It で始まる文(形式主語)・型(I1PatternEN)そのものが同じ代名詞で始まる文・もう括弧で添えた文は触らない。
- これから作る例文は、作る頼みの「例文の書き方」で訳に主語を書かせる(docs/shared/shuujuku_*_prompt.txt)。

既定は下見。--apply で写しを取ってから書き、確かめ、同期する。--col <path> は試し用(同期しない)。
"""
import argparse
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))
import common  # noqa: E402

MODEL = "ATSU方式 (音読用・TTS対応)"
MAX_EXAMPLES = 4
# 代名詞 → (訳に出ていれば添えない語, 添える文字)。数え方の決まり(英語の代名詞は閉じた種類)
SUBJECTS = {
    "i": (("私", "僕", "俺", "自分", "わたし"), "(私は)"),
    "we": (("私たち", "僕たち", "僕ら", "我々", "私達", "うちら", "みんな"), "(私たちは)"),
    "you": (("あなた", "君", "きみ", "お前"), "(あなたは)"),
    "he": (("彼",), "(彼は)"),
    "she": (("彼女",), "(彼女は)"),
    "they": (("彼ら", "彼女ら", "彼女たち", "あの人たち", "その人たち"), "(彼らは)"),
}
SUBJ_RE = re.compile(r"^\s*(I|We|You|He|She|They)(?![A-Za-z])", re.I)


def _plain(s: str) -> str:
    s = re.sub(r"\[sound:[^\]]*\]", "", s or "")
    return re.sub(r"<[^>]+>", "", s).strip()


def hint_for(en: str, jp: str, pattern: str):
    """添える文字(要らなければ None)。"""
    m = SUBJ_RE.match(_plain(en))
    if not m:
        return None
    key = m.group(1).lower()
    p = SUBJ_RE.match(_plain(pattern))
    if p and p.group(1).lower() == key:
        return None
    words, hint = SUBJECTS[key]
    text = _plain(jp)
    if not text or text.startswith("(") or text.startswith("("):
        return None
    if any(w in text for w in words):
        return None
    return hint


def plan(col):
    m = col.models.by_name(MODEL)
    if not m:
        raise common.CoachStop(f"型が無い: {MODEL}")
    names = [f["name"] for f in m["flds"]]
    out = []  # (nid, 欄の名前, 前, 後)
    for nid in col.db.list("select id from notes where mid = ?", m["id"]):
        note = col.get_note(nid)
        pattern = note["I1PatternEN"] if "I1PatternEN" in names else ""
        for i in range(1, MAX_EXAMPLES + 1):
            en_f, jp_f = f"I1Ex{i}EN", f"I1Ex{i}JP"
            if en_f not in names or jp_f not in names:
                continue
            hint = hint_for(note[en_f], note[jp_f], pattern)
            if hint:
                out.append((nid, jp_f, note[jp_f], hint + note[jp_f].lstrip()))
    return out


def main(argv=None) -> None:
    if sys.stdout is not None:
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--col")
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
        p = plan(col)
        common.log(f"習熟用の訳の主語: 添える {len(p)} 文({len({n for n, *_ in p})} ノート)")
        for _nid, _f, old, new in p[:8]:
            common.log(f"  {_plain(old)} → {_plain(new)}")
        if not p:
            return
        if not args.apply:
            common.log("下見だけです(--apply で書きます)")
            return
        before = (col.card_count(), col.note_count(), col.db.scalar("select count() from revlog"),
                  col.db.scalar("select scm from col"))
        if auth:
            col, dst = common.backup(col, "before_subject_hint")
            common.log(f"習熟用の訳の主語: 書く前の写し {dst}")
        notes = {}
        for nid, f, _old, new in p:
            note = notes.get(nid) or col.get_note(nid)
            note[f] = new
            notes[nid] = note
        col.update_notes(list(notes.values()))
        after = (col.card_count(), col.note_count(), col.db.scalar("select count() from revlog"),
                 col.db.scalar("select scm from col"))
        if after != before or plan(col):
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
        common.log(f"習熟用の訳の主語を添えました: {len(p)} 文" + ("・AnkiWeb へ送りました" if auth else ""))
    except common.CoachStop as e:
        common.fail(str(e))
    finally:
        col.close(downgrade=False)


if __name__ == "__main__":
    main()
