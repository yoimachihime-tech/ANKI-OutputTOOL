#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
grammar_multi_builder.py
-------------------------
「Grammar Multi (文法・複数出題形式)」ノートタイプ向けの、
grammar_multi_stock.pyのitem dictからgenankiデッキを組み立てる橋渡し役
(deck_builder.py/build_shuujuku_v1.build_deck()と同じ位置づけ)。

build_grammar_multi_v1_updated.py(正典、claude.ai側からの2026-07-27時点の
コピー)自体はModel定義とCSS・qfmt/afmt・choice()/whynot_item()/example_en()/
example_ja()ヘルパー関数だけを提供し、「notes_data はこのファイルを流用する
各バッチスクリプト側で定義し、genanki.Note(...)で1ノート=1カードとして
追加すること」とコメントされている(Deck/Noteの組み立ては呼び出し側の責務)。
このモジュールがその「呼び出し側」にあたる。

【デッキ】
02.単語・MindTips::文法・用法 (DECK_ID 1907231458999)。
claude.aiプロジェクトのメモリーに記録された値で、build_grammar_multi_v1_
updated.py自体には含まれていない(Model定義のみのファイルのため)。

【guid】
`genanki.guid_for("grammar-multi-v1", topic_key, str(note_index))`。
1つの質問(トピック)につき独立した複数ノート(既定3枚: 選択問題/誤り訂正問題/
記述式・書き換え問題)を作るため、topic_key(質問文を正規化したもの)と
note_index(そのトピック内での通し番号)の組でノートごとに一意にする。
"""

import genanki

import build_grammar_multi_v1_updated as canon

DECK_ID = 1907231458999
import deck_names  # noqa: E402

DECK_NAME = deck_names.DECK_NAMES["grammar_multi"]


def build_guid(topic_key: str, note_index: int, batch_key: str = None) -> str:
    """ノートのguidを返す。

    `batch_key`(2026-08-29追加)は**値が入っているときだけ**末尾に足す。
    空・Noneなら足さないので、このキーを持たない既存ノートのguidは1ビットも
    変わらない(足してしまうと genanki.guid_for は要素を "__" で連結するため
    "…__0" と "…__0__" が別のハッシュになり、Anki側で既存ノートの更新では
    なく新規追加になって重複が量産される)。
    Web側 docs/lib/guid.js の guidByCompoundKeys() と同じ条件にすること。

    【なぜbatch_keyが要るか】以前は guid が「質問文 + 問題番号」だけで
    決まっていた。同じ質問を投げ直しても重複カードを作らないための設計
    だったが、Geminiは毎回**違う問題**を生成するため、実際には
    「同じもの」ではなく「違うものが同じ番地に来る」状態になっていた。
    その結果、後から生成した問題を別のapkgで取り込むと**既存ノートと同じ
    guidと判定されて取り込まれず、黙って捨てられていた**(2026-08-29に、
    まっさらなコレクションへ順に取り込む実験で確認)。
    """
    values = ["grammar-multi-v1", topic_key, str(note_index)]
    if batch_key:
        values.append(str(batch_key))
    return genanki.guid_for(*values)


def build_deck(items: list, start_num: int = 1) -> genanki.Deck:
    """grammar_multi_stock.get_pending()が返すitemのリストから、
    「Grammar Multi」デッキを1つ組み立てて返す。書き出しは呼び出し側の責務
    (deck.write_to_file())。

    item dictのキー: pattern, question, choices, answer, example, example_ja,
    why, whynot, example_blank, answer_plain, answer_ja(いずれも
    canon.GRAMMAR_MODELのフィールド値として渡すHTML/テキスト文字列)、
    topic_key, note_index(guid計算用)。

    start_num: cards.due(Ankiの新規カードの位置)の開始番号(既定1、呼び出し元が
    省略した場合は1始まりの通し番号)。以前は`enumerate(items)`の0始まりの
    インデックスをそのままdueにしていたため、出力のたびに0から振り直され、
    別バッチのカードとAnki側で位置が衝突していた(2026-08-20、片桐からの
    指摘: 「1つの質問から作った3問がまとまって出題されず、他の生成カードと
    同じ出題形式でまとまって出てしまう」)。呼び出し元(tts_gui.py)が
    due_counter.get_next_due("grammar_multi")で続き番号を渡す。
    build_shuujuku_v1.build_deck()のstart_numと同じ設計。
    """
    deck = genanki.Deck(DECK_ID, DECK_NAME)
    for offset, item in enumerate(items):
        due = start_num + offset
        note = genanki.Note(
            model=canon.GRAMMAR_MODEL,
            fields=[
                item.get("pattern", ""),
                item.get("question", ""),
                item.get("choices", ""),
                item.get("answer", ""),
                item.get("example", ""),
                item.get("example_ja", ""),
                item.get("why", ""),
                item.get("whynot", ""),
                # 2026-08-21追加。穴あき版の例文(音声タグを持たない)。
                # canon.GRAMMAR_MODELのフィールド順の末尾に対応する。
                item.get("example_blank", ""),
                # 2026-08-29追加。選択肢ラベル「(A) 」も音声タグも持たない
                # 正解文(2026-09-08にord=2を作り直して以降、テンプレートからは
                # 参照されていないが、フィールドの並びを崩さないため残す)。
                item.get("answer_plain", ""),
                # 2026-09-08追加。正解文の日本語訳。「2. セルフチェック」の
                # 表に出す。canon.GRAMMAR_MODELのフィールド順の末尾に対応する。
                item.get("answer_ja", ""),
            ],
            guid=build_guid(
                item["topic_key"], item["note_index"], item.get("batch_key")
            ),
            due=due,
        )
        deck.add_note(note)
    return deck
