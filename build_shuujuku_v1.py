# -*- coding: utf-8 -*-
# ==================================================================
# 習熟用(音読方式) — 正式ファイル (v2)
# 元は「ATSU方式(PDF再現・音読用)」の引き継ぎプロンプトをベースに、
# 以下2点を変更した:
#   1. 1項目=1カード(旧: 2項目=1カード)
#   2. 出力先デッキを固定(旧: 依頼のたびに可変)
#
# 【v2(2026-08-20)での変更: 1文=1フィールド構成へ】
# v1は `Num` / `Content` の2フィールドで、Contentに英語例文・和訳・意味・
# 解説・出典をすべてHTMLで詰め込んでいた。このため
#   - フィールド単位でTTSをかけると日本語まで英語音声で読み上げてしまい、
#     Contentを解析して英文だけ抜き出す専用ロジック(tts_core.pyの
#     analyze_shuujuku_sentence_targets等)が必要だった
#   - HyperTTS等、フィールド単位で動く一般的なアドオンが使えなかった
# という問題があった。
#
# v2では「ATSU表現・構文120選 (音読用・TTS対応)」と同じ**1文=1フィールド**の
# 様式に合わせ、英文と和訳を別々のフィールドに分けた。これにより
# 英文フィールドだけをTTS対象に選べば済むようになり、上記の専用ロジックは
# 不要になった(tts_core.py側で撤去済み)。
#
# 様式の出所と、参照元との違い:
#   - フィールド名・テンプレート・CSSは「ATSU表現・構文120選 (音読用・TTS対応)」
#     (model_id 1901020500001)からコピーした。フィールド名の `I1` 接頭辞も
#     そのまま残してある(将来120選デッキとフィールドをコピーし合ったり、
#     HyperTTSのプリセットを使い回したりできるようにするため)。
#   - 参照元は2項目=1カードだが**こちらは1項目=1カードなので `I2*` は持たない**。
#   - 参照元は例文が3つまでだが、既存の習熟用ノートに例文4つのものが
#     あったため `I1Ex4EN/JP` を足してある(テンプレート側は
#     `{{#I1Ex4EN}}` の条件分岐なので、3つ以下のカードの見た目は参照元と同じ)。
#   - 参照元に無い `Source`(出典表示)を足してある(v1の `source-tag` 相当)。
#
# model ID: 1787203000001 (v1の1901020103491とは**別物**。フィールド構成が
#   まったく違うため、同じIDのまま出力するとAnki側で既存ノートタイプと
#   衝突するため新しいIDにした。既存50ノートは tools/migrate_shuujuku_notetype.py
#   でこのノートタイプへ移行する)
# deck: 02.単語・MindTips::習熟用 (固定、v1から変更なし)
#
# 「表裏同一・出題形式にしない」ルールはクイズ形式ではなく、
# 表示された内容をそのまま音読して練習するためのルール。
# 答えを隠す・当てさせる設計は一切しないこと。
# ※ 2026-12-09〜12-23 はユーザーの決め(card-4)で、この決まりを 2 週だけ外して
#    「表 = 型と日本語 → 英語で言う、裏 = 英文と音声」を試している(下の BASE_CSS の上の注を参照)。
#
# 入口は2つ、どちらもこのファイルのbuild_deck()を使う:
#   a) 直接チャット入力(PDF・質問・表現などをAIが都度items化)
#   b) DailyConversationのシート行(AIが解説を読み、文法パターンを
#      抽象化し、新しい例文を書き起こしてitems化)
#      → 類似表現(英文)をそのまま流用しない。あくまで同じ文法の
#        別の文章を新しく考えて examples に入れること。
# ==================================================================
import genanki
import html
import re

MODEL_ID = 1787203000001  # v2で新規採番(v1: 1901020103491)
DECK_ID = 1907280020001   # 「習熟用」固定デッキ(v1から変更なし)
DECK_NAME = '02.単語・MindTips::習熟用'
MODEL_NAME = 'ATSU方式 (音読用・TTS対応)'

# 1カードに載せられる例文の最大数。参照元(120選)は3つまでだが、既存の
# 習熟用ノートに4つ持つものがあったため4にしてある。これを増やす場合は
# FIELD_ITEM_KEYS と FRONT_TMPL の両方に Ex5 を足すこと。
MAX_EXAMPLES = 4

# NOTE(2026-07-24): 貼り付け時の文字化けから機械的に復元。以下は復元確度が
# 低いため、実際にAnkiで表示を見て違和感があれば修正すること
# (影響はpattern/meaning内のハイライト表示のみで、データ構造・notetype・
# デッキには一切影響しない)。
PLACEHOLDER_TOKENS = ["動詞/代名詞", "否定文", "形容詞", "代名詞", "主語", "動詞", "名詞", "時制", "数"]
PLACEHOLDER_RE = re.compile("(" + "|".join(re.escape(t) for t in PLACEHOLDER_TOKENS) + r"|\bX\b|\bY\b)")

# Ankiフィールド名 → item(build_deck に渡す dict)から値を作るときのキー名。
# 並び順がそのままノートタイプのフィールド順になる。
# item_key は card_defs.py / tools/export_shared_card_defs.py / docs/lib/shuujuku.js
# が共有する「フィールド確定済みitem」のキー名でもある(3者で必ず揃えること)。
FIELD_ITEM_KEYS = [
    ("DeckTitle", "deck_title"),
    ("Num", "num"),
    ("I1Badge", "badge"),
    ("I1PatternEN", "pattern_en"),
    ("I1PatternJP", "pattern_jp"),
    ("I1Ex1EN", "ex1_en"),
    ("I1Ex1JP", "ex1_jp"),
    ("I1Ex2EN", "ex2_en"),
    ("I1Ex2JP", "ex2_jp"),
    ("I1Ex3EN", "ex3_en"),
    ("I1Ex3JP", "ex3_jp"),
    ("I1Ex4EN", "ex4_en"),
    ("I1Ex4JP", "ex4_jp"),
    ("I1Tip", "tip"),
    ("Source", "source"),
    ("AllAudio", "all_audio"),
]
FIELD_NAMES = [name for name, _key in FIELD_ITEM_KEYS]

# ソートフィールドはNum(参照元と同じ2番目のフィールド)。1番目のDeckTitleは
# 全ノートで同じ値になるため、ここを0のままにするとAnkiのブラウザ上で
# ソート列が全部同じ文字列になってしまう。
SORT_FIELD_INDEX = FIELD_NAMES.index("Num")

# 見た目は紺の形 B+C(01・02 の「母艦 物語 v1 / 声 v2」と同じ色・札・箱。02 の札の色は橙)。いつも紺の地。
# 2026-12-09 のユーザーの決め card-4(coach/DESIGN.md の「今あるカードの見た目と出し方の改修」):
# 2 週だけ(12/10〜12/23)「表 = 型と日本語 → 英語で言う、裏 = 英文と音声」を試す。表に音声は置かない
# (音声と隠したい答えを同じ面に出さない)。12/24 に「難しい」の割合・1 枚の秒で、続けるか戻すかを判断に出す。
# 戻す時は、本物の帳の型を coach/card_look.py --revert で戻し、ここの BASE_CSS・FRONT_TMPL・BACK_TMPL を
# この試しの前の版(git の履歴。表裏同一の「Read it aloud!」の形)へ戻す(ここだけ戻すと、次の取り込みで試しの形に戻るため)。
# 本物の帳の型は coach/card_look.json がここを読んで書く(二重に持たない)。
BASE_CSS = """.card{font-family:-apple-system,"Helvetica Neue","Hiragino Sans","Noto Sans JP",sans-serif;font-size:17px;line-height:1.6;color:#e8eefa;background:#0f1626;text-align:left;padding:10px 4px 24px}
.nightMode.card,.night_mode.card,.nightMode .card,.night_mode .card{color:#e8eefa;background:#0f1626}
.mk{--ac:#7cc4ff;--ink:#0f1626;max-width:560px;margin:0 auto}
.mk.r02{--ac:#ffb454}
.mk .hd{display:flex;justify-content:space-between;align-items:center;margin-bottom:14px;gap:8px}
.mk .tag{font-size:12px;font-weight:700;border-radius:12px;padding:3px 10px;color:var(--ink);background:var(--ac)}
.mk .wk{font-size:13px;color:#9fb0cc}
.mk .panel{border-radius:20px;background:#16203a;padding:14px 16px;margin:14px 0}
.mk .pat{font-size:21px;font-weight:700;color:var(--ac)}
.mk .tr{font-size:14px;color:#9fb0cc;margin-top:6px}
.mk .lbl{font-size:12px;color:#9fb0cc;margin:0 0 6px}
.mk .ex{font-size:18px;line-height:1.55}
.mk .sayja{display:flex;gap:10px;align-items:flex-start;background:#16203a;border-radius:16px;padding:12px 14px;margin:8px 0;font-size:17px}
.mk .sayrow{background:#16203a;border-radius:16px;padding:12px 14px;margin:8px 0}
.mk .sayrow .ex{display:flex;gap:10px;align-items:flex-start}
.mk .sayrow .ex br{display:none}
.mk .sayja i,.mk .sayrow i{font-style:normal;flex-shrink:0;width:24px;height:24px;border-radius:12px;background:var(--ac);color:var(--ink);font-size:13px;font-weight:700;display:inline-flex;align-items:center;justify-content:center}
.mk .note{border-left:4px solid var(--ac);background:#16203a;border-radius:0 14px 14px 0;padding:10px 14px;margin:14px 0;font-size:15px}
.mk .hint{font-size:13px;color:#9fb0cc;margin-top:14px}
.mk .au{text-align:center;margin:6px 0}
.mk mark{background:#3a2c12;color:#ffd08a;border-radius:4px;padding:0 3px}
.mk u{text-decoration-color:var(--ac)}
.mk hr,hr#answer{border:none;border-top:1px solid #263350;margin:16px 0}
.replay-button svg,.soundLink svg{width:30px;height:30px}
.replay-button svg circle,.soundLink svg circle{fill:#ffb454 !important;stroke:none !important}
.replay-button svg path,.soundLink svg path{fill:#0f1626 !important;stroke:none !important}
.btnrule{color:#9fb0cc}"""

_HEAD = ('<div class="hd"><span class="tag">02 声に出す · 言ってから確かめ</span>'
         '<span class="wk">{{DeckTitle}} No.{{Num}}</span></div>')
_PATTERN = '<div class="panel"><div class="pat">{{I1PatternEN}}</div><div class="tr">{{I1PatternJP}}</div></div>'


def _example_front(n: int) -> str:
    """表の例文 1 件 = 日本語だけ(英文の欄は条件にだけ使い、表に出さない)。"""
    return (f'{{{{#I1Ex{n}EN}}}}<div class="sayja"><i>{n}</i><span>{{{{I1Ex{n}JP}}}}</span></div>'
            f'{{{{/I1Ex{n}EN}}}}')


def _example_back(n: int) -> str:
    """裏の例文 1 件 = 英文(音声つき)と日本語。英文の欄が空なら和訳ごと省く。"""
    return (f'{{{{#I1Ex{n}EN}}}}<div class="sayrow"><div class="ex"><i>{n}</i><span>{{{{I1Ex{n}EN}}}}</span></div>'
            f'<div class="tr">{{{{I1Ex{n}JP}}}}</div></div>{{{{/I1Ex{n}EN}}}}')


FRONT_TMPL = (
    '<div class="mk r02">' + _HEAD + _PATTERN
    + '<div class="lbl">この型で、英語で言う(型が言えれば正解)</div>'
    + "".join(_example_front(n) for n in range(1, MAX_EXAMPLES + 1))
    # 2026-12-10 ユーザーの選び(A):型の練習なので、程度の語(とても・かなり)の有無や
    # 語の選び方(user-friendly と easy to use)は違ってよい = 細部で「難しい」にしない
    + '<div class="hint">型が言えたら正解。「とても・かなり」の有無や、user-friendly と easy to use'
      ' のような語の選び方は違ってよい。言えたら裏へ。裏で音声に重ねてもう 1 回。</div></div>'
)
BACK_TMPL = (
    '<div class="mk r02">' + _HEAD + _PATTERN + '<hr id="answer">'
    + "".join(_example_back(n) for n in range(1, MAX_EXAMPLES + 1))
    + '{{#I1Tip}}<div class="note">{{I1Tip}}</div>{{/I1Tip}}'
    '{{#Source}}<div class="hint">{{Source}}</div>{{/Source}}'
    '{{#AllAudio}}<div class="au">{{AllAudio}}</div>{{/AllAudio}}</div>'
)

SHUUJUKU_MODEL = genanki.Model(
    MODEL_ID,
    MODEL_NAME,
    fields=[{'name': name} for name in FIELD_NAMES],
    templates=[{'name': 'カード 1', 'qfmt': FRONT_TMPL, 'afmt': BACK_TMPL}],
    css=BASE_CSS,
    sort_field_index=SORT_FIELD_INDEX,
)


def esc(s):
    return html.escape(s, quote=False)


def mark_placeholders(text_escaped):
    return PLACEHOLDER_RE.sub(lambda m: f"<u>{m.group(0)}</u>", text_escaped)


def mark_pattern(text_escaped):
    return PLACEHOLDER_RE.sub(lambda m: f"<mark>{m.group(0)}</mark>", text_escaped)


def highlight_example_en(en_text, hl_words):
    out = esc(en_text)
    if not hl_words:
        return out
    for w in hl_words:
        w = w.strip().strip(',').strip()
        if not w:
            continue
        pat = re.compile(re.escape(esc(w)), re.IGNORECASE)
        out = pat.sub(lambda m: f"<mark>{m.group(0)}</mark>", out, count=1)
    return out


def build_fields_dict(item_num, item, deck_title_label="習熟用", example_audio_tags=None):
    """itemを「フィールド確定済みitem」(FIELD_ITEM_KEYSのitem_keyをキーに
    した dict)へ変換する。build_deck()とプレビュー表示の両方から使う。

    example_audio_tags: item['examples']と同じ順序の`[sound:...]`タグ文字列の
    リスト。渡すと対応する英文フィールドの末尾に `<br>` 区切りで追記する
    (フィールド末尾にタグを足すのは、tts_core.generate_tts_for_collection()が
    通常のフィールドに対して行うのと同じ形)。省略時(None)は音声無し。

    docs/lib/shuujuku.js の buildFieldsReadyItem() と**同じ出力**になるよう
    保つこと(tools/verify_web_parity.mjs が突き合わせている)。
    """
    num_str = f"{item_num:03d}"
    values = {
        "deck_title": esc(deck_title_label),
        "num": num_str,
        "badge": num_str,
        "pattern_en": mark_pattern(esc(item["pattern"])),
        "pattern_jp": mark_placeholders(esc(item["meaning"])) if item.get("meaning") else "",
        "tip": esc(item["expl"]) if item.get("expl") else "",
        "source": esc(item["source_label"]) if item.get("source_label") else "",
        # 通し音声(HyperTTS等で後から付ける前提)。このツールからは埋めない。
        "all_audio": "",
    }
    examples = item.get("examples") or []
    for n in range(1, MAX_EXAMPLES + 1):
        i = n - 1
        if i < len(examples):
            ex = examples[i]
            en, jp = ex[0], ex[1]
            hl_words = ex[2] if len(ex) > 2 else None
            en_html = highlight_example_en(en, hl_words)
            tag = example_audio_tags[i] if example_audio_tags and i < len(example_audio_tags) else ""
            values[f"ex{n}_en"] = f"{en_html}<br>{tag}" if tag else en_html
            values[f"ex{n}_jp"] = esc(jp)
        else:
            values[f"ex{n}_en"] = ""
            values[f"ex{n}_jp"] = ""
    return values


def build_guid(item):
    """item['source_key'] は呼び出し側が用意する形式の目安:
    - 直接チャット入力: ('chat', pattern文字列などの一意な値)
    - DailyConversation由来: ('dailyconv', シートのID列の値)

    v2でフィールド構成を変えても**guidの計算方法は変えていない**。
    ここを変えるとAnki側で「既存ノートの更新」ではなく「別ノートの追加」に
    なってしまい、ストックの重複判定・再出力時の上書きが壊れるため。
    """
    kind, key = item['source_key']
    return genanki.guid_for('shuujuku', kind, key)


def build_deck(items, deck_title_label="習熟用", start_num=1):
    """items: 1項目=1カードで生成される。各itemは以下の形式:
        {
            "pattern": str,
            "meaning": str または None,
            "examples": [(en, jp) または (en, jp, [ハイライト語句]), ...],
            "expl": str または None,
            "source_key": ("chat"|"dailyconv", 一意な文字列),
            "source_label": str または None (カード右下の出典表示、任意),
        }

    examples が MAX_EXAMPLES を超える分は捨てられる(v2でフィールド数が
    固定になったため。既存データの最大は4件)。

    start_num: Numフィールド(ソートフィールド)の開始番号(既定1、呼び出し元が
    省略した場合は従来通りの挙動)。呼び出し元(tts_gui.py)が
    shuujuku_stock.get_next_num()で「これまでにAnkiへ出力した総数+1」を渡す
    ことで、出力するたびに001から採番し直して既存ノートと番号が重複する
    (2026-07-28、片桐からの指摘)のを避けられる。このファイル自体はこの
    引数を受け取って使うだけで、続き番号の管理はしない(正典との差分を
    最小限にするための局所的な変更)。
    """
    deck = genanki.Deck(DECK_ID, DECK_NAME)
    for offset, item in enumerate(items):
        idx = start_num + offset
        values = build_fields_dict(idx, item, deck_title_label)
        note = genanki.Note(
            model=SHUUJUKU_MODEL,
            fields=[values[key] for _name, key in FIELD_ITEM_KEYS],
            guid=build_guid(item),
            due=idx,
        )
        deck.add_note(note)
    return deck
