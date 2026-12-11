"""入れた週の物語のノートに、話し手の名前の札を足す(2026-12-11 のユーザーの声
「名前が無いので、どれが話し手なのか分からない」)。

- 欄の作りは build_story_apkg.note_fields(新しく入れる週と同じ物)。音声には触らない。
- 書き直す前に、名前の札の無い形(names=False)で作った欄が、今のノートの欄とぴったり同じかを確かめる。
  違うノート(入れた後に別の台本が書き換えた等)は書き直さずに記録へ出す。
- 書くのは 物語 の Listen・ListenAudio と 声 の Lines だけ。

使い方: python story_names.py [--apply] [--col <写しの collection.anki2>]
"""
import argparse
import os
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))

import build_story_apkg as bs  # noqa: E402
import common  # noqa: E402
import story_make as sm  # noqa: E402

import genanki  # noqa: E402

STORY_FIELDS = ("Listen", "ListenAudio")
VOICE_FIELDS = ("Lines",)


def targets():
    """(guid, 欄の名前, 名前の札の無い形, 名前の札のある形) の並び。全部の保存した週から"""
    out = []
    for _week, (_path, data) in sorted(sm.load_stories().items()):
        for ep in data["episodes"]:
            old, new = bs.note_fields(data, ep, names=False), bs.note_fields(data, ep, names=True)
            key = (data["series"], data["week"], ep["ep"])
            for f in STORY_FIELDS:
                out.append((genanki.guid_for("mokan-story", *key), f, old[f], new[f]))
            for f in VOICE_FIELDS:
                out.append((genanki.guid_for("mokan-voice", *key), f, old[f], new[f]))
    return out


def plan(col):
    """(書く物 [(nid, 欄, 新しい中身)], 食い違い [文]) 。もう札のある欄は書かない"""
    todo, odd = [], []
    for guid, f, old, new in targets():
        nid = col.db.scalar("select id from notes where guid = ?", guid)
        if not nid:
            continue  # まだ入れていない週
        note = col.get_note(nid)
        if note[f] == new:
            continue
        if note[f] != old:
            odd.append(f"ノート {nid} の {f} が作った時の形と違う(書き直さない)")
            continue
        todo.append((nid, f, new))
    return todo, odd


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
        todo, odd = plan(col)
        for o in odd:
            common.log(f"物語の名前の札: {o}")
        common.log(f"物語の名前の札: 書く {len(todo)} 欄({len({n for n, *_ in todo})} ノート)")
        if not todo:
            return
        if not args.apply:
            common.log("下見だけです(--apply で書きます)")
            return
        before = (col.card_count(), col.note_count(), col.db.scalar("select count() from revlog"),
                  col.db.scalar("select scm from col"))
        if auth:
            col, dst = common.backup(col, "before_story_names")
            common.log(f"物語の名前の札: 書く前の写し {dst}")
        notes = {}
        for nid, f, new in todo:
            note = notes.get(nid) or col.get_note(nid)
            note[f] = new
            notes[nid] = note
        col.update_notes(list(notes.values()))
        after = (col.card_count(), col.note_count(), col.db.scalar("select count() from revlog"),
                 col.db.scalar("select scm from col"))
        if after != before or plan(col)[0]:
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
        common.log(f"物語の名前の札を足しました: {len(todo)} 欄" + ("・AnkiWeb へ送りました" if auth else ""))
    except common.CoachStop as e:
        common.fail(str(e))
    except Exception:
        common.fail("物語の名前の札で思わぬ誤り: " + traceback.format_exc())
    finally:
        col.close(downgrade=False)


if __name__ == "__main__":
    main()
