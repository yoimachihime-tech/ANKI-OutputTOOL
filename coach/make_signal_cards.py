"""05 夜・出口に「合図」のカードを置く(2026-12-08 のユーザーの決め:7 ア)。

合図のカード = 毎晩 1 回出て、押すとすることを始める入口(計画書の ⑤ 書く合図・⑥ 外の合図)。
何を置くかは下の表 SIGNALS だけで決める。次の合図を足す時も、表に 1 行足すだけでコードは直さない。
リンク先は config.json(Git の外)から読む:書く合図 = capture_form(夜のコーチが添削するフォーム)、
外の 1 本 = signal_cards.outside_url / outside_name(ユーザーが番組を決めたら入れる。無ければリンク無しで置き、
入れた後にもう一度回すとカードの中身だけ書き換える)。

05 には専用のプリセット「母艦 05 合図」を当てる:最大間隔 1 日・新規の学習の段なし・再学習の段は 1 日×2
(押せばどのボタンでも翌日に出る。見直しで、復習・再学習のどの段でも 4 つのボタンが 1 日になるのを写しで確かめた)。新規は 1 日に合図の数まで。

デッキの設定を書き換えるので、iPhone がその日まだ学んでいない時(朝いちばん・夜)に送る
(設計書「巻き戻りの元と守り」)。送った後は「iPhone で同期してから学ぶ」。
既定は下見。--apply で写しを取ってから書き、確かめ、同期する。確かめで止まったら写しへ戻す。
--col <path> は試し用(同期しない・写しを取らない)。
"""
import argparse
import html
import os
import sys
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))
import common  # noqa: E402

DECK = "05 夜・出口"
PRESET = "母艦 05 合図"
MODEL = "母艦 合図 v1"
FIELDS = ["題", "すること", "リンク", "リンクの文字", "押し方"]
# 再学習の段。空だと FSRS の「もう一度」に最大間隔 1 が効かず 5〜10 日先に飛ぶ(見直しで写しで確かめた)。
# 1 日を 2 つにすると、どの段でも 4 つのボタンが全部 1 日になる(1 つだと再学習中の「難しい」が 2 日)
LAPSE_DELAYS = [1440.0, 1440.0]
# 押し方(2026-12-08 のユーザーの決め = ボタンの意味をすべてのデッキでそろえる。button_rule.py と同じ意味)。
# しなかった日は押さない = コーチが夜に記録から見分ける。どのボタンでも明日また出る。
PRESS = ("できたら「正解」(きつかったら「難しい」・楽すぎたら「簡単」)。やってみたができなかったら「もう一度」。"
         "しなかった日は押さずにそのままで大丈夫です。")
PRESS_OUTSIDE = ("ちょうどよければ「正解」・難しすぎたら「難しい」・易しすぎたら「簡単」・聞いたがほとんど分からなかったら"
                 "「もう一度」。聞かなかった日は押さずにそのままで大丈夫です(難しさは次の 1 本に生かします)。")
# (鍵, 題, すること, リンクの作り方)。リンクの作り方: "form" = 取り込みのフォーム / "outside" = 外の 1 本
SIGNALS = [
    ("write3", "書く:今日の 3 文",
     "今日読んだ・聞いた物の感想を英語で 3 文書いて、フォームで送る(種類は「英文」)。"
     "今夜コーチが添削し、明日 03 に直した文のカードが出ます。", "form"),
    ("outside1", "今日の 1 本",
     "決めた番組を 10〜20 分、聞く(見る)。字幕・文字起こしは見てよい。分からない所は飛ばす。", "outside"),
]
# 中身の一部を today_pick.py が毎晩書き換える合図(ここは作る時と、題・押し方だけを書く)
PICK_OWNS = {"outside1"}
# 「すること」の欄を write_cue.py が毎朝書き換える合図(2026-12-10。今日の材料と 3 つの問い)
CUE_OWNS = {"write3"}
FRONT = """<div class="sig"><div class="t">{{題}}</div><div class="d">{{すること}}</div>
{{#リンク}}<a class="go" href="{{リンク}}">{{リンクの文字}}</a>{{/リンク}}
<div class="p">{{押し方}}</div></div>"""
CSS = """.card{font-family:-apple-system,sans-serif;font-size:19px;line-height:1.6;text-align:left;padding:12px}
.sig .t{font-size:22px;font-weight:bold;margin-bottom:8px}
.sig .go{display:inline-block;margin:14px 0;padding:10px 18px;border-radius:10px;background:#2f6fde;color:#fff;text-decoration:none}
.sig .p{font-size:15px;opacity:.75}"""


def link_for(kind: str, cfg: dict) -> tuple:
    if kind == "form":
        form = cfg.get("capture_form") or {}
        if not form.get("url"):
            raise common.CoachStop("config.json に capture_form.url が無い(取り込みのフォームを先に作る)")
        src = (form.get("entries") or {}).get("source")
        url = form["url"] + ("?usp=pp_url&" + urllib.parse.urlencode({src: "05 夜・書く"}) if src else "")
        return url, "フォームを開く"
    sc = cfg.get("signal_cards") or {}
    url = sc.get("outside_url") or ""
    return url, (sc.get("outside_name") or "番組を開く") if url else ""


def wanted(cfg: dict) -> list:
    out = []
    for key, title, todo, kind in SIGNALS:
        url, text = link_for(kind, cfg)
        if kind == "outside" and not url:
            todo += "(番組はまだ決まっていません。決めたら PC で設定します)"
        out.append((key, [html.escape(title), html.escape(todo), html.escape(url, quote=True),
                          html.escape(text), html.escape(PRESS_OUTSIDE if kind == "outside" else PRESS)]))
    return out


def guid_for(key: str) -> str:
    import genanki
    return genanki.guid_for("bokan-signal", key)


def plan(col, cfg):
    did = col.decks.id_for_name(DECK)
    if not did:
        raise common.CoachStop(f"デッキが無い: {DECK}")
    model = col.models.by_name(MODEL)
    adds, edits = [], []
    for key, fields in wanted(cfg):
        nid = col.db.scalar("select id from notes where guid = ?", guid_for(key))
        if nid is None:
            adds.append((key, fields))
            continue
        cur = col.get_note(nid).fields
        if key in PICK_OWNS:
            # 「すること・リンク・リンクの文字」の持ち主は today_pick.py(毎晩書き換える)。ここでは触らない
            fields = [fields[0]] + cur[1:4] + fields[4:]
        elif key in CUE_OWNS:
            # 「すること」の持ち主は write_cue.py(毎朝、今日の材料を載せる)。ここでは触らない
            fields = [fields[0], cur[1]] + fields[2:]
        if cur != fields:
            edits.append((nid, key, fields))
    conf = {c["name"]: c for c in col.decks.all_config()}.get(PRESET)
    preset = bool(conf is None or col.decks.get(did).get("conf") != conf["id"]
                  or conf["rev"].get("maxIvl") != 1 or conf["new"].get("delays")
                  or list(conf["lapse"].get("delays") or []) != LAPSE_DELAYS
                  or conf["new"].get("perDay") != len(SIGNALS))
    return did, model, adds, edits, preset


def ensure_model(col):
    model = col.models.by_name(MODEL)
    if model:
        return model
    mm = col.models
    model = mm.new(MODEL)
    for f in FIELDS:
        mm.add_field(model, mm.new_field(f))
    t = mm.new_template("合図")
    t["qfmt"], t["afmt"] = FRONT, "{{FrontSide}}"
    mm.add_template(model, t)
    model["css"] = CSS
    mm.add(model)
    return mm.by_name(MODEL)


def apply_preset(col, did):
    conf = {c["name"]: c for c in col.decks.all_config()}.get(PRESET)
    if conf is None:
        conf = col.decks.get_config(col.decks.add_config_returning_id(
            PRESET, clone_from=col.decks.config_dict_for_deck_id(did)))
    conf["new"]["perDay"] = len(SIGNALS)
    conf["new"]["delays"] = []
    conf["lapse"]["delays"] = list(LAPSE_DELAYS)
    conf["rev"]["maxIvl"] = 1
    col.decks.update_config(conf)
    deck = col.decks.get(did)
    deck["conf"] = conf["id"]
    col.decks.save(deck)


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
        did, model, adds, edits, preset = plan(col, cfg)
        for key, fields in adds:
            common.log(f"足す: {DECK} に「{html.unescape(fields[0])}」({key}・リンク {'あり' if fields[2] else '無し'})")
        for _nid, key, fields in edits:
            common.log(f"書き換え: 「{html.unescape(fields[0])}」({key}・リンク {'あり' if fields[2] else '無し'})")
        if not model and adds:
            common.log(f"型を作る: {MODEL}(欄 {len(FIELDS)}・面 1)")
        if preset:
            common.log(f"プリセット: 「{PRESET}」を {DECK} に当てる(最大間隔 1 日・学習の段なし・新規 {len(SIGNALS)})")
        if not adds and not edits and not preset:
            common.log("変える物はありません")
            return
        if not args.apply:
            common.log("下見だけです(--apply で書きます)")
            return
        before = (col.card_count(), col.note_count(), col.db.scalar("select count() from revlog"),
                  col.db.scalar("select scm from col"))
        if auth:
            col, dst = common.backup(col, "before_signal_cards")
            common.log(f"写しを取りました: {dst}")
        try:
            if adds:
                model = ensure_model(col)
                for key, fields in adds:
                    note = col.new_note(model)
                    note.guid = guid_for(key)
                    for i, v in enumerate(fields):
                        note.fields[i] = v
                    col.add_note(note, did)
            for nid, _key, fields in edits:
                note = col.get_note(nid)
                for i, v in enumerate(fields):
                    note.fields[i] = v
                col.update_note(note)
            if preset:
                apply_preset(col, did)
            after = (col.card_count(), col.note_count(), col.db.scalar("select count() from revlog"),
                     col.db.scalar("select scm from col"))
            want = (before[0] + len(adds), before[1] + len(adds), before[2], before[3])
            problems = []
            if after != want:
                problems.append(f"数(カード・ノート・記録・全同期の印)が {want} のはずが {after}")
            if plan(col, cfg)[2:] != ([], [], False):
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
        common.log(f"確かめ OK: カード・ノートが {len(adds)} 増え、記録と全同期の印は前と同じ")
        if auth:
            try:
                col, _ = common.sync(col, auth)
            except BaseException as e:
                # 送れなかった変更を残すと、次の台本の同期が時刻を選ばずに送る。書く前の写しへ戻す
                col.close(downgrade=False)
                import tidy_cards
                tidy_cards.restore(dst)
                col = common.open_col()
                raise common.CoachStop(f"同期に失敗したので、書く前の写しへ戻しました(送っていない): {e}")
            pending = col.db.scalar("select (select count() from decks where usn = -1)"
                                    " + (select count() from deck_config where usn = -1)"
                                    " + (select count() from notes where usn = -1)"
                                    " + (select count() from cards where usn = -1)"
                                    " + (select count() from notetypes where usn = -1)")
            if pending:
                raise common.CoachStop(f"送っていない物が {pending} 個残った(1 回目の同期は済み)")
            if plan(col, cfg)[2:] != ([], [], False):
                raise common.CoachStop("同期の後に、変えたはずの物が戻っている(巻き戻り。手で確かめる)")
            common.log("AnkiWeb へ送りました。iPhone は同期してから学んでください。")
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
