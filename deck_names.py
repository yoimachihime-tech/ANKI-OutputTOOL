"""このツールが .apkg に書く出力先のデッキ名(ここが唯一の置き場)。

2026-12-08: 英語学習の母艦の行に合わせて、自作の 4 デッキを「03 すきま・自分の弱点」の下へ移した。
Anki は .apkg を取り込むときにデッキを名前で探す(無ければ作る)ため、ここを Anki 側の名前とそろえておく。
名前を変えるときは、ここを直して `python tools/export_shared_card_defs.py` を回す(Web 版の
docs/shared/card_defs.json もここから書き出される)。Anki 側のデッキの名前替えは coach/rename_decks.py。

正典の写し(build_*.py。正典は claude.ai 側)は書き換えない。読み込んだ後に apply() で
モジュールの DECK_NAME を差し替える(build_deck() は呼ばれた時に DECK_NAME を読むので効く)。
"""

ROW = "03 すきま・自分の弱点"

DECK_NAMES = {
    "word": f"{ROW}::単語",
    "grammar_multi": f"{ROW}::文法・用法",
    # 2026-12-08 夜: 習熟用は声に出す物なので 02 の行へ(Anki 側は coach/move_shuujuku.py が 12/9 4:30 に 1 回だけ移す。
    # それより前に取り込みでこの名前ができても、台本がカードを移して元のプリセットを引き継ぐ)
    "shuujuku": "02 昼・声に出す::習熟用",
    "daily": f"{ROW}::DailyConversation",
}

# 2026-12-08 より前の名前(Anki 側の名前替えと、古い名前が残っていないかの確かめに使う)
OLD_DECK_NAMES = {
    "word": "02.単語・MindTips::単語",
    "grammar_multi": "02.単語・MindTips::文法・用法",
    "shuujuku": "02.単語・MindTips::習熟用",
    "daily": "02.単語・MindTips::DailyConversation",
}

_CANON_MODULES = {
    "word": "build_word_v1",
    "shuujuku": "build_shuujuku_v1",
    "daily": "build_grammar_dailyconv_v1_final",
}


def apply() -> None:
    """正典の写しのモジュールの DECK_NAME をここの名前に差し替える。genanki が無い環境では何もしない。"""
    import importlib

    for key, mod_name in _CANON_MODULES.items():
        try:
            mod = importlib.import_module(mod_name)
        except ImportError:
            continue
        mod.DECK_NAME = DECK_NAMES[key]
