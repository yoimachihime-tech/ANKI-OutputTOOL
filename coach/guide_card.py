"""00 予定 に「使い方」のカードを 1 枚置く(2026-12-08 のユーザーの頼み:00 から使い方のページをブラウザで開きたい)。

※ 今はこのノートを board.py が予定カードとして毎朝書く。この台本は夜の仕事から外した(残すのは戻し用・
  open_in などの部品を board が使う)。PRESS の文は戻した時だけ出る(2026-12-09 の総点検)。

- 型は 05 の合図と同じ「母艦 合図 v1」(題・すること・リンク・リンクの文字・押し方)。新しい型は作らない。
- カードは新規のまま置いておく = 00 を押せばいつでも出る(押さずに戻る)。
- 間違えてボタンを押して新規でなくなったら、夜の仕事が新規に戻す(位置は 00 の中なので順番は関係ない)。
- リンクは config.json(Git の外)の guide_url から読む(ページはユーザーだけが開ける私的な物なので、公開のリポジトリに書かない)。

既定は下見。--apply で書いて同期する。--col で写しに回す。
"""
import argparse
import html
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))
import common  # noqa: E402
import make_signal_cards as sig  # noqa: E402

DECK = "00 予定"
TITLE = "使い方"
TODO = "毎日の流れ・ボタンの押し方・フォーム・今日の 1 本・困った時をまとめたページです。"
LINK_TEXT = "使い方を開く(ブラウザ)"
PRESS = "読み終えたら、ボタンは押さずに戻ってください(押しても夜に元に戻ります)。"


def guid() -> str:
    import genanki
    return genanki.guid_for("bokan-guide", "usage")


def guide_link(cfg: dict) -> str:
    """使い方のページのリンク(board.py の予定カードも使う)"""
    url = cfg.get("guide_url") or ""
    if not url.startswith("https://"):
        raise common.CoachStop("config.json に guide_url(https の使い方のページ)が無い")
    return open_in(url, cfg)


def open_in(url: str, cfg: dict) -> str:
    """https のリンクを、config の guide_browser で選んだ iPhone のアプリで開く形に(予定カードのほかのリンクも使う)"""
    # iPhone では claude.ai のリンクが Claude のアプリで開く(2026-12-08 のユーザーの頼み = Chrome で開きたい)。
    # Chrome の iPhone 版は https:// を googlechromes:// に替えたリンクを Chrome で開く。開くアプリは config の guide_browser で選ぶ
    prefix = {"chrome": "googlechromes://"}.get(cfg.get("guide_browser") or "")
    if prefix:
        url = prefix + url[len("https://"):]
    return url


def wanted(cfg: dict) -> list:
    url = guide_link(cfg)
    return [html.escape(TITLE), html.escape(TODO), html.escape(url, quote=True), html.escape(LINK_TEXT), html.escape(PRESS)]


def plan(col, cfg):
    """(did, 足すか, 書き換える欄 or None, 新規に戻すカード id の列)"""
    did, _name = common.row_deck(col, DECK[:2])  # 00 の名前は看板で毎朝変わる
    if not col.models.by_name(sig.MODEL):
        raise common.CoachStop(f"型が無い: {sig.MODEL}(make_signal_cards.py を先に)")
    fields = wanted(cfg)
    nid = col.db.scalar("select id from notes where guid = ?", guid())
    if nid is None:
        return did, True, fields, []
    edit = fields if col.get_note(nid).fields != fields else None
    reset = col.db.list("select id from cards where nid = ? and type != 0", nid)
    return did, False, edit, reset


def main() -> None:
    if sys.stdout is not None:  # タスク スケジューラの pythonw では画面が無い(記録は coach.log へ)
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--col")
    args = ap.parse_args()
    import tts_core
    cfg = tts_core.load_config()
    if args.col:
        from anki.collection import Collection
        col, auth = Collection(args.col), None
    else:
        auth = common.load_auth()
        col = common.open_col()
    dst = None
    try:
        if auth:
            col, _ = common.sync(col, auth)
        did, add, fields, reset = plan(col, cfg)
        if add:
            common.log(f"足す: {DECK} に「{TITLE}」のカード")
        elif fields:
            common.log(f"書き換え: 「{TITLE}」のカードの中身")
        if reset:
            common.log(f"新規に戻す: 「{TITLE}」のカード {len(reset)} 枚(ボタンが押されていた)")
        if not add and not fields and not reset:
            common.log("使い方のカード: 変える物はありません")
            return
        if not args.apply:
            common.log("下見だけです(--apply で書きます)")
            return
        before = (col.card_count(), col.note_count(), col.db.scalar("select scm from col"))
        if auth:
            col, dst = common.backup(col, "before_guide_card")
        try:
            if add:
                note = col.new_note(col.models.by_name(sig.MODEL))
                note.guid = guid()
                for i, v in enumerate(fields):
                    note.fields[i] = v
                col.add_note(note, did)
            elif fields:
                note = col.get_note(col.db.scalar("select id from notes where guid = ?", guid()))
                for i, v in enumerate(fields):
                    note.fields[i] = v
                col.update_note(note)
            if reset:
                col.sched.schedule_cards_as_new(reset, restore_position=False, reset_counts=False)
            after = (col.card_count(), col.note_count(), col.db.scalar("select scm from col"))
            want = (before[0] + add, before[1] + add, before[2])
            problems = []
            if after != want:
                problems.append(f"数(カード・ノート・全同期の印)が {want} のはずが {after}")
            _d, add2, fields2, reset2 = plan(col, cfg)
            if add2 or fields2 or reset2:
                problems.append("まだ変えていない物が残っている")
            if problems:
                raise common.CoachStop("確かめで食い違い(送っていない): " + " / ".join(problems))
        except BaseException:
            if dst:
                col.close(downgrade=False)
                import tidy_cards
                tidy_cards.restore(dst)
                col = common.open_col()
            raise
        if auth:
            try:
                col, _ = common.sync(col, auth)
            except BaseException as e:
                col.close(downgrade=False)
                import tidy_cards
                tidy_cards.restore(dst)
                col = common.open_col()
                raise common.CoachStop(f"同期に失敗したので、書く前の写しへ戻しました(送っていない): {e}")
            left = common.unsent(col)
            if left:
                raise common.CoachStop(f"送っていない行が {left} 残った(使い方のカード)")
        common.log("使い方のカードを書きました" + ("・AnkiWeb へ送りました" if auth else ""))
    except common.CoachStop as e:
        common.fail(str(e))
    finally:
        col.close(downgrade=False)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except BaseException:  # noqa: BLE001 — pythonw では画面に出ないので、記録に残してから止まる
        import traceback
        common.log("止まりました(思わぬ誤り):\n" + traceback.format_exc())
        sys.exit(3)
