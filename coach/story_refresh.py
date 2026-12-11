"""入れた週の物語のノートを、保存した JSON(coach/stories/ と %LOCALAPPDATA%\\AnkiCoach\\stories)に合わせて書き直す。

- 欄の作りは build_story_apkg.note_fields(新しく入れる週と同じ物)。
- 欄が要る音声(聞く・声に出す の MP3)がコレクションに無ければ作って入れる(会話を書き換えた話は、
  JSON の audio_rev を上げて音声の名前を替える)。合成は tts_cache に取ってあれば払わない。
- 書くのは、入れてあるノート(guid で探す)の、JSON から作った形と違う欄だけ。ノートの数・カード・
  学習の記録には触らない。
- 下見(既定)で、書く欄を「ノートの種類・話・欄」で全部出す。--apply で写しを取り、書いて、同期・音声の同期。

使い方: python story_refresh.py [--week 2026-W50] [--apply] [--col <写しの collection.anki2>]

2026-12-11: W50 第 4 話の会話(声の無い佐藤さんに話しかけていた)の書き直しと、同じ日に足して外した
名前の札を元に戻すのに使った(初めは名前の札だけを書く story_names.py だった)。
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


def plan(col, week: str = None):
    """(書く物 [(nid, 種類, 話, 欄, 新しい中身)], 要る音声 {名前: (data, ep, "listen"|"voice")})"""
    todo, media = [], {}
    media_dir = col.media.dir()
    for wk, (_path, data) in sorted(sm.load_stories().items()):
        if week and wk != week:
            continue
        for ep in data["episodes"]:
            fields, guids = bs.note_fields(data, ep), bs.note_guids(data, ep)
            found = False
            for kind in ("story", "voice"):
                nid = col.db.scalar("select id from notes where guid = ?", guids[kind])
                if not nid:
                    continue
                found = True
                note = col.get_note(nid)
                for f, new in fields[kind].items():
                    if note[f] != new:
                        todo.append((nid, kind, ep["ep"], f, new))
            if not found:
                continue  # まだ入れていない週・話
            _tag, listen_name, voice_name = bs.media_names(data, ep)
            for name, which in ((listen_name, "listen"), (voice_name, "voice")):
                if not os.path.exists(os.path.join(media_dir, name)):
                    media[name] = (data, ep, which)
    return todo, media


def main(argv=None) -> int:
    if sys.stdout is not None:
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--week")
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
            return 1
        col = common.open_col()
    dst = None
    try:
        if auth:
            col, _ = common.sync(col, auth)
        todo, media = plan(col, args.week)
        common.log(f"物語の書き直し: 書く {len(todo)} 欄({len({n for n, *_ in todo})} ノート)・作る音声 {len(media)} 個")
        for _nid, kind, n, f, _new in todo:
            common.log(f"  {kind} 第{n}話 {f}")
        for name in media:
            common.log(f"  音声 {name}")
        if not todo and not media:
            return 0
        if not args.apply:
            common.log("下見だけです(--apply で書きます)")
            return 0
        import tts_core
        cfg = tts_core.load_config()
        made = {}
        for name, (data, ep, which) in media.items():  # 書く前に作る(合成で落ちたらコレクションに触らない)
            listen_mp3, voice_mp3 = bs.episode_audio(data, ep, cfg)
            made[name] = listen_mp3 if which == "listen" else voice_mp3
        before = (col.card_count(), col.note_count(), col.db.scalar("select count() from revlog"),
                  col.db.scalar("select scm from col"))
        if auth:
            col, dst = common.backup(col, "before_story_refresh")
            common.log(f"物語の書き直し: 書く前の写し {dst}")
        for name, b in made.items():
            got = col.media.write_data(name, b)
            if got != name:
                raise common.CoachStop(f"音声 {name} が {got} という名前で入った(同じ名前の別の中身がある)")
        notes = {}
        for nid, _kind, _n, f, new in todo:
            note = notes.get(nid) or col.get_note(nid)
            note[f] = new
            notes[nid] = note
        col.update_notes(list(notes.values()))
        after = (col.card_count(), col.note_count(), col.db.scalar("select count() from revlog"),
                 col.db.scalar("select scm from col"))
        left = plan(col, args.week)
        if after != before or left[0] or left[1]:
            if dst:
                col.close(downgrade=False)
                import tidy_cards
                tidy_cards.restore(dst)
                col = common.open_col()
            raise common.CoachStop(f"確かめで食い違い(送っていない): {before} → {after}・残り {len(left[0])} 欄")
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
            if made:
                common.sync_media(col, auth)
        common.log(f"物語を書き直しました: {len(todo)} 欄・音声 {len(made)} 個" + ("・AnkiWeb へ送りました" if auth else ""))
        return 0
    except common.CoachStop as e:
        common.fail(str(e))
        return 1
    except Exception:
        common.fail("物語の書き直しで思わぬ誤り: " + traceback.format_exc())
        return 1
    finally:
        col.close(downgrade=False)


if __name__ == "__main__":
    sys.exit(main())
