/

> 共通の決まり(Z01_common-setting の AGENTS.md・RULES.md)に従う。原本は読むだけ。
> このプロジェクトだけの決まり: 下の本文(特に「変更時の注意」・`docs/` を変えたら `cd tools && npm test`・
> 実データの JSON は試験で一時ファイルへ差し替える・Anki コレクションの移行は下見 → `--apply`)。
> 【会話の最初に】`C:\Python314\python.exe coach\publish.py --answers` で、ユーザーが Web ツールの「予定と判断」の画面で答えた判断を読む
> (まだ読んでいない物だけ出る。答えどおりに処理し終えた判断は、言われなくても同じ会話で
> `coach\publish.py --close <id>` で閉じて `--push` する = 2026-12-09 のユーザーの決め。PC が使う答えは持ち主の台本が閉じる。判断の足し方・完了までの予定は %LOCALAPPDATA%\AnkiCoach の decisions.json・roadmap.json。決めは coach/DESIGN.md の「Web ツールを「予定と判断」の画面に」)。
> 画面の行き来(リンク・ボタン)は、設計書に「どこから・どこへ・何の文字で」を言葉で書き、完了の条件と試験に 1 行ずつ入れる(「›」などの記号だけで書かない = 2026-12-09 に予定カードから判断の画面へのリンクが抜けた)。

## エフォートの対応表(決まりの元 = 共通の RULES.md の C21・写さない)

| このプロジェクトの仕事 | エフォート | モデル |
| --- | --- | --- |
| Anki コレクションを書き換える移行スクリプト(`tools/migrate_*.py`・`repair_sync_usn.py`・`backfill_*.py`)の置く前の別の目 / 同期(`_AppSync`・tombstone)や guid の変更の別の目 | xhigh | 会話と同じ |
| 2 回直しても直らない不具合の元を辿る調べ(例: テスト再生が鳴らない件) | xhigh | 会話と同じ |
| 設計・元を辿る調べ・置く前の別の目(Web 版 `docs/`・Worker・ローカルの TTS ツール)・完了の点検(completion-review)・APIキーや認証(`/appconfig`・OAuth)の確かめ | high | 会話と同じ |
| 実データを読んで数えるだけの調べ(apkg・コレクションのノート数/カード数/保留の数)・CLAUDE.md や記録への書き込み・決まった形の台本 | low | haiku でよい |
| 上のどれでもない仕事(ふつうの実装・試験を回す等) | 指定しない | 会話と同じ |

# CLAUDE.md — anki_tts_tool

このファイルは、このフォルダ(`anki_tts_tool`)でClaude Codeが作業する際の
引き継ぎ資料です。作業を始める前に必ず読んでください。

## プロジェクト概要

「添削結果」スプレッドシートの内容をAnkiカード化し、Google Cloud
Text-to-Speech(Chirp 3: HD対応)で音声を自動追加するデスクトップGUIツール。
片桐が日常的に使うローカルツールで、Windows上で `ANKI出力ツール.bat` から
`pythonw` 経由で起動する。**2026-07-27に「ANKI出力ツール」へ改称**
(TTS音声追加専用のツールではなくなった実態に合わせたもの。ウィンドウ
タイトル・起動用バッチファイル名・ビルド成果物名を変更。Pythonの内部
クラス名`AnkiTTSApp`は変更していない)。

もともと `anki_tts_gui.py` という1ファイル(約1270行)にGUIとバックエンド処理が
すべて混在していたが、責務ごとに分割済み。**分割後のファイル(`tts_gui.py` /
`tts_core.py` ほか)が正典**。参照用に残していた旧版 `_old_anki_tts_gui.py` は、
編集対象の誤認を招くため2026-08-05に削除した(必要になった場合は
`git show 25dc499:_old_anki_tts_gui.py` でgit履歴から取り出せる)。

### 全体ワークフロー

```text
① Googleフォームで英文入力 → Apps Script → Gemini API で添削・採点
   (このプロジェクトの範囲外。「添削結果」シートに結果が書き込まれるだけ)
   ※ 2026-07-27〜、DailyConversationタブに直接英文入力する代替経路も追加
     (下記「① Googleフォームを介さない直接入力経路」を参照。Apps Scriptを
     置き換えるものではなく、片桐の選択で使い分けられる並行経路)
② [このソフト] シートの「Anki出力済み」が空の行を読み込み、Ankiデッキを生成
③ [このソフト] TTS音声を追加
④ [このソフト] Ankiに直接インポート、成功した行をシートの「Anki出力済み」にマーク
```

②〜④まで一貫してこのソフト内で完結する。②のカード生成ロジック(ノートタイプ・
デッキ定義)は元々別のclaude.aiチャットで行われていたが、実体はLLMを使わない
機械的な変換処理だったため、`build_grammar_dailyconv_v1_final.py`を移植して
このソフトに組み込んだ(詳細は後述)。

### ① Googleフォームを介さない直接入力経路(2026-07-27追加)

DailyConversationタブに、英文を直接入力してAIに添削・採点させ、「添削結果」
シートに新規行として追記できる機能を追加した(`on_daily_correct_clicked`、
`self.daily_input_text`)。従来のGoogleフォーム経路を置き換えるものではなく、
**並行して使える代替入力経路**という位置づけ(フォーム自体は今後も使える)。

- 実現できた理由: 片桐からApps Script側の実際のコード(`onFormSubmit`→
  `callGeminiForCorrection`→`writeToResultSheet`)の提供を受け、その
  system_instruction・responseSchema(Gemini構造化出力/JSON Mode)を
  そのまま`gemini_client.correct_english_text()`に移植できたため。
  **採点基準を意図的にズラすと、Googleフォーム経由の行とこのアプリ経由の行で
  「添削結果」シート上の評価基準が食い違ってしまうため、
  system_instruction/responseSchemaはApps Script側の
  実装と意味的に同一になるよう保つこと**(Apps Script側が変更された場合は
  片桐に確認の上、このコピーも追従させる。position的には
  `build_grammar_dailyconv_v1_final.py`の「正典はclaude.ai側」と同種の
  「正典は別システム側」パターン)。2026-07-29のWeb版対応時に、両者は
  他のプロンプトと同じ理由(Web版と片方だけ直して不一致になる事故を防ぐ)で
  `docs/shared/correction_system_instruction.txt` /
  `docs/shared/correction_response_schema.json`へ切り出し済み。
- `gemini_client.correct_english_text(text, api_key, model)`: 複数文・複数
  段落をまとめて渡しても、Geminiの構造化出力(`responseSchema`が`ARRAY`)が
  文ごとに自動分割して返す(Apps Scriptの「1フォーム送信=1englishText」でも
  結果的に複数行に分かれるのと同じ挙動)。戻り値はcorrections(dictのリスト)で、
  シートへの書き込みは行わない(責務分離)。
- `sheets_writer.append_correction_rows(...)`: correctionsを「添削結果」
  シートに新規行として追記する。ID列はuuid4で新規採番、日時列は
  `valueInputOption="USER_ENTERED"`で書き込むことでApps ScriptのnewDate()と
  同様にシート側で日時として認識される。**列の並びはシートの実ヘッダー行を
  読み取って動的に対応させており、固定の列順を決め打ちしていない**(手元で
  シートの列を並べ替えていても壊れない)。`mark_rows_as_exported`(既存行の
  「Anki出力済み」列のみ書き込む)とは別関数で、互いの担当範囲(新規行追加/
  既存行の特定列更新)には踏み込まない。
- UI側は、追記後に自動で②の「シートから読み込む」処理へ連鎖させていない
  (Sheets API反映タイミングとの競合を避けるため)。片桐が改めて
  「シートから未出力行を読み込んでデッキ生成」ボタンを押す想定。

## ファイル構成と役割

```text
tts_core.py       バックエンドロジック(tkinter非依存)
tts_gui.py        tkinter GUI層(tts_coreを呼ぶだけの薄い層)
sheets_reader.py  スプレッドシートの読み取り専用モジュール(実装済み)
sheets_writer.py  「Anki出力済み」列への書き込み専用モジュール(実装済み)
deck_builder.py   sheets_readerの行データ→genankiデッキ生成の橋渡し(実装済み)
build_grammar_dailyconv_v1_final.py
                  ノートタイプ・デッキ定義の実体(コピー、下記「正典について」参照)
gemini_client.py  Gemini API呼び出しの薄いラッパー(仮実装、実装済み)
shuujuku_stock.py 「習熟用」候補のファイル永続化ストック(実装済み)
build_shuujuku_v1.py
                  「習熟用」ノートタイプ・デッキ定義の実体(コピー、下記「習熟用
                  (ATSU方式)カード生成との関係」参照)
word_stock.py     「単語」候補のファイル永続化ストック(習熟用とは完全に別、実装済み)
daily_pending_exclusions.py
                  DailyConversationの「シート上の未出力行」一覧から、重複などの
                  理由で出力対象外にしたい行IDをローカルに記録するモジュール
                  (2026-07-27追加、実装済み)
build_grammar_multi_v1_updated.py
                  ノートタイプ「Grammar Multi (文法・複数出題形式)」の定義
                  (CSS・カードテンプレート・choice()/whynot_item()/example_en()/
                  example_ja()ヘルパー関数)の実体(コピー、下記「Grammar Multi
                  カード生成との関係」参照)
grammar_multi_builder.py
                  grammar_multi_stockのitem→genankiデッキ生成の橋渡し
                  (2026-07-27追加、実装済み)
grammar_multi_stock.py
                  「AIに質問」タブの候補のファイル永続化ストック(習熟用とは
                  完全に別、2026-07-27追加、実装済み)
due_counter.py    新規カードの位置(cards.due)の続き番号をカード種別ごとに
                  永続化するモジュール(2026-08-20追加、実装済み。下記
                  「新規カードの位置(cards.due)の採番」を参照)
tools/fix_anki_new_order.py
                  Ankiコレクションを直接読んで、デッキごとの位置の最大値と
                  「次の開始番号」を表示する/位置を振り直すスクリプト
                  (2026-08-20追加。due_counter.pyへ入れる番号を調べる用)
tools/migrate_shuujuku_notetype.py
                  既存の習熟用ノートを、v1(Num/Content)からv2(1文=1フィールド)へ
                  **学習履歴を保ったまま**移行するスクリプト(2026-08-20追加、
                  実行済み。下記「習熟用(ATSU方式)カード生成との関係」を参照)
tools/migrate_grammar_multi_answerja.py
                  Grammar Multiに AnswerJA(正解文の日本語訳)を足し、ord=2を
                  「3. 理由想起」から「3. 誤答理由の想起」へ作り直す移行
                  スクリプト(2026-09-08追加。--translateでGeminiに訳を作らせ、
                  --applyでコレクションを書き換える2段階。下記「答えの表出と
                  ヒント不足の解消」を参照)
tools/migrate_grammar_multi_retire_card3.py
                  Grammar Multiのカード3「3. 誤答理由の想起」をテンプレートごと
                  削除する移行スクリプト(2026-10-07追加・実行済み。下記
                  「カード3の廃止と意味・本質問題」を参照)
tools/backfill_meaning_questions.py
                  Ankiにある未出題の「AIに質問」に、意味・本質問題を後から作って
                  コレクションへ直接追加するスクリプト(2026-10-07追加・実行済み。
                  --generateでGeminiに作らせ、--applyで追加する2段階。--alignで
                  元の問題の組の直後へ並べ直す)
tools/repair_sync_usn.py
                  「同期のたびに大量ダウンロードが発生する」状態(col.usnと
                  行のusnの不整合)を直すスクリプト(2026-08-20追加。上記の
                  移行スクリプトの初版が作ってしまった不具合の復旧用)
build_word_v1.py  「単語」ノートタイプ・デッキ定義の実体(2026-07-27時点では
                  card_defs.jsonの初期シード元としてのみ使用。下記「単語カード
                  生成との関係」参照)
card_defs.py      各タブ出力用ノートタイプ定義(フィールド・テンプレート・CSS)の
                  JSON永続化(⚙設定「カード定義」タブから編集、実装済み)
card_def_builder.py
                  card_defsの定義から動的にgenanki Model/Deckを組み立てる
                  汎用モジュール(実装済み)
tab_notes_state.py
                  各タブが「まとめてノート一覧に出力」した内容を、アプリを
                  再起動しても保持するための永続化モジュール(2026-07-28追加、
                  下記「ノート一覧の永続化」参照)
json_store.py     上記の永続化JSON(ストック・カード定義・タブ状態・除外リスト)を
                  安全に読み書きする共通モジュール(2026-08-05追加、下記
                  「永続化JSONの安全な読み書き」参照)
test_json_store.py
                  json_store.pyと、それを使う6モジュールの回帰テスト
                  (`python test_json_store.py`、2026-08-05追加)
test_tts_engines.py
                  TTSの音声エンジン(Cloud / Gemini TTS)・音量ゲイン・config.jsonの
                  アトミック保存・ローカルTTSツールの補助関数の回帰テスト
                  (`C:\Python314\python.exe test_tts_engines.py`、2026-10-05追加。
                  APIも実config.jsonも触らない。anki が要るのでCIでは動かさない)
test_gemini_fallback.py
                  gemini_client の予備のモデルへの切り替えの試験(2026-11-13追加。
                  本物のGeminiは呼ばない)
config.json       APIキー・音声設定などの保存先(平文注意・Git管理対象外)
backup/           自動バックアップされた.apkgの保存先
pending_decks/    各タブの「まとめてノート一覧に出力」が生成する作業用デッキ
                  (タブごとに固定名 <tab>.apkg。④のTTS生成成功時に削除される)
output/           ④のTTS音声生成の最終成果物(Ankiに取り込むapkg)の既定の
                  置き場所。pending_decks/(作業用)とは意図的に分けてある
ANKI出力ツール.bat 起動用バッチファイル(pythonw tts_gui.py を実行)
local_tts_server.py
                  「既存のapkgにTTS音声を付ける」だけを行うローカルサーバー
                  (2026-08-19追加。画面もこのサーバーが配信する。下記
                  「ローカルのTTSツール」を参照)
local_tts_page.html
                  上記が配信する画面(1枚のHTML。外部依存なし)
apkgにTTS音声を付ける.bat
                  local_tts_server.py の起動用バッチ(ブラウザも自動で開く)
tools/localhost_cors_check.py
                  「GitHub Pagesのページからローカルへfetchできるか」を確かめる
                  ための使い捨ての疎通確認サーバー(2026-08-19追加。結論は
                  「できない」。下記「ローカルのTTSツール」を参照)
tools/register_local_tts_protocol.py
                  Web版の「🔊 PCのTTSツールを起動する」ボタンを効かせるための
                  カスタムURLスキーム(ankitts:)登録スクリプト(2026-08-19追加。
                  PCごとに1回だけ実行する。HKCUのみ・管理者権限不要)
TTSボタンを使えるようにする.bat
                  上記の登録スクリプトをダブルクリックで実行するためのバッチ
                  (2026-10-05追加。中身はASCIIのみ)
```

### 永続化JSONの安全な読み書き(json_store.py、2026-08-05追加)

`word_stock.py` / `shuujuku_stock.py` / `grammar_multi_stock.py` /
`card_defs.py` / `tab_notes_state.py` / `daily_pending_exclusions.py` の6つは、
いずれも自分専用のJSONファイルを持つが、**読み書きの実体は`json_store.py`に
集約してある**。新しく永続化ファイルを増やす場合も、直接`open()`せず
`json_store.read_json()` / `json_store.write_json()` を使うこと。

- **なぜ集約したか**: それまで6モジュールとも
  `with open(path, "w") as f: json.dump(...)` という同じ書き方をしていた。
  `open(path, "w")`は**開いた時点で既存の中身を切り捨てる**ため、書き込み中に
  プロセスが落ちる・Google Driveの同期がファイルをロックすると、中途半端な
  JSONだけが残る。さらに読み込み側の`json.load()`にも例外処理が無かったため、
  一度壊れると次回以降`JSONDecodeError`で起動時から操作不能になり、
  **片桐の実データ(未出力の単語・習熟用候補など)が失われる**構成だった。
  このフォルダがGoogle Drive同期下にあること、テストで実データを壊す事故を
  過去に2回起こしていることを踏まえた対応。
- `write_json(path, data)`: 同じフォルダの一時ファイルへ書き切ってから
  `os.replace()`で置き換える。`os.replace()`はWindowsでも上書きが
  アトミックであることが保証されているため、途中で落ちても**旧版が丸ごと
  残る**。一時ファイルを**同じフォルダに**作るのは、別ボリュームだと
  `os.replace()`がアトミックにならないため。`fsync()`まで行う。
- `read_json(path, default)`: 壊れていた場合は例外を投げず、そのファイルを
  `<path>.corrupt`へ退避してから`default`を返す。黙って空にせず退避するのは、
  末尾が切れただけなら手作業で中身を救出できる余地を残すため。
  **読めなかっただけ(Driveのロック・権限など、JSONの中身とは無関係なOSError)は
  壊れている扱いにしない**(2026-10-26)。少し待って3回まで読み直し、駄目なら
  例外にする。以前はこれも`default`を返していたため、次の保存で本物の
  ファイル(ストック・config.jsonのAPIキー)を空の内容で上書きしうる構成だった。
- テストは`test_json_store.py`(`python test_json_store.py`、21件)。
  **各モジュールの`STOCK_PATH`等を一時フォルダへ差し替えてから実行する**
  (実データに触れないため。この差し替えは必ず最初に行うこと)。

### ノート一覧の永続化(tab_notes_state.py、2026-07-28追加)

「まとめてノート一覧に出力」した内容は、アプリを再起動しても保持される。
④の「TTS音声を生成する」が**成功した時点でノート一覧から消える**
(キャンセル時は消さず、途中状態を保持して再開できるようにする)。

- 作業用デッキの実体は`pending_decks/<tab>.apkg`(タブごとに固定名で上書き)。
  OSのtempフォルダはクリーンアップで消える可能性があるため使わない。
- メタデータ(apkg/出力先/row_map/ストックの出力済みマーク待ち)は
  `tab_notes_state.json`に保存する。対象は
  `PERSISTED_TAB_KEYS`(daily/shuujuku/word/ai_ask)のみで、apkgインポート
  タブは対象外(外部apkgを都度手動で読み込む使い方のため)。
- `AnkiTTSApp._snapshot_tab_output_state` / `_restore_tab_output_state` /
  `_clear_tab_output_state` が入口。タブ切り替え時と起動時に復元される。
- **`run_generate`は開始時点で`generated_apkg_path`と`generated_tab_key`を
  ローカル変数に固定すること**(2026-07-28修正)。TTS生成は数分かかるため、
  完了時に`self.source_tab_var.get()`を読む方式だと、その間に別タブへ
  切り替えられていた場合に無関係なタブのノート一覧を消してしまう。
- **記録されたapkgが実在しない場合は未出力タブと同じ扱いにフォールバック
  すること**(2026-07-28修正)。このフォルダはGoogle Drive同期下にあり、
  `pending_decks/`内のapkgが同期の都合で消えることがあるため、存在確認を
  しないと起動直後に「読み込みエラー」ダイアログが出てしまう。

### tts_core.py

TTS呼び出し、HTML→読み上げテキスト整形、文分割、Ankiコレクションの読み込み・
走査・TTSタグ書き込み、バックアップ管理など、**tkinterに一切依存しない**関数群。

- `generate_tts_for_collection(...)` が実際のTTS書き込みメインループ。
  `log` / `on_progress` / `should_cancel` をコールバックとして受け取る設計なので、
  将来CLI化する場合もこの関数をそのまま呼べばよい。
- **TTS対象フィールドの複数化(2026-07-27)**: 従来の「読み上げ元(Source)」
  「タグ追加先(Target)」という2つの別フィールド選択を廃止し、
  `analyze_targets(col, nt_name, field_indices: list, force_regen, source_transform=None)`
  / `generate_tts_for_collection(col, nt_name, to_process, *, ...)` の2関数とも
  「TTSを適用するフィールドのインデックスのリスト」を受け取る形に変更した
  (読み上げ元とタグ追加先は常に同じフィールドで、そのフィールド自身に
  `[sound:...]`タグを追記する)。`to_process`の要素は`(note_id, field_idx)`の
  ペアになり、1ノートに複数フィールドを指定した場合はフィールドごとに
  独立して「音声済みスキップ」「空欄スキップ」が判定される。生成される
  音声ファイル名も`tts_{note_id}_{field_idx}.mp3`のように`field_idx`を含める
  よう変更した(同一ノートの複数フィールドを処理する際のファイル名衝突を
  避けるため)。
- `export_collection(col, output_path)` は col の状態をapkgとして書き出すだけ。
  ここでは Sheets 側の「Anki出力済み」マークなどは一切行わない(責務外)。
- `load_row_map(path)` / `match_sheet_row_ids(col, note_ids, row_map)`:
  ノートのguidからスプレッドシートの行ID(ID列の値)を逆引きするための関数。
  詳細は下記「row_map.jsonによるスプレッドシート連携」を参照。
- `parse_shuujuku_content_html(content_html)`(2026-07-24追加、**現在は旧v1
  ノート専用**): 習熟用v1(`Num`/`Content`の2フィールド)の`Content`から、
  CSSクラス名(`pattern-line`/`gloss-line`/`ex-en`/`ex-jp`/`expl-label`/
  `source-tag`)を頼りに正規表現でPattern/Meaning/Examples/Explanation/Sourceを
  逆抽出する。2026-08-20の習熟用v2(1文=1フィールド)以降、新しく出力される
  ノートにこの構造は現れないので、**v1で出力されたノート以外に使わないこと**。
  残してあるのは`tools/migrate_shuujuku_notetype.py`が既存ノートの移行に使う
  ため(と、手元に残っている旧形式apkgを読む必要が出たときのため)。
  対になっていた`extract_shuujuku_tts_text` /
  `analyze_shuujuku_sentence_targets` /
  `generate_shuujuku_sentence_tts_for_collection`はv2化で不要になり撤去済み。
- `analyze_targets(...)` / `generate_tts_for_collection(...)`にキーワード専用引数
  `source_transform`を追加(2026-07-24): 渡すと、`strip_sound_tags`後・
  `strip_html_for_tts`前のSourceフィールド生テキストに対して適用される。
  習熟用ノートのようにフィールド内に英語例文と日本語(意味・解説)が混在する
  notetype向けに、TTSに渡す前だけテキストを絞り込むためのフック。
  `tts_gui.py`側の`_get_source_transform_for()`が実際の関数を選択する。
- `contains_japanese(text)` / `strip_japanese_sentences(raw_field_text)`
  (2026-07-27追加): HTML構造に一切依存しない**汎用**のsource_transform
  (2026-08-20時点では、これが唯一のsource_transform)。`split_into_sentences`で文単位に分割し、ひらがな/
  カタカナ/漢字(半角カタカナ含む、`_JAPANESE_CHAR_RE`)を含む文を丸ごと
  除外して`<br>`で再結合するだけ(1文内の部分的な日本語だけを取り除くこと
  はしない)。単語タブの`Example`フィールドのように、そもそも構造的に
  英日混在しない設計のフィールドでも、AIがプロンプト指示に反して日本語を
  混ぜて返してきた場合の保険として使える。`tts_gui.py`の
  `self.exclude_japanese_var`(③のチェックボックス)がONの時だけ、
  `_get_source_transform_for()`がこれを返す(OFFならNone)。
- **TTS APIエラーの分類(`_classify_tts_error` / `TtsApiError`、2026-07-28追加)**:
  以前は`call_google_tts` / `call_google_tts_wav`がHTTPエラーを一律3回
  リトライし、生のJSONを`RuntimeError`で投げていた。(a)割り当て超過・課金
  停止・キー設定ミスは待っても回復しないのにリトライで無駄に割り当てを
  消費する、(b)何が起きたか利用者に伝わらない、の2点を解消するため、
  HTTPステータスと本文から原因を判定して日本語の説明を返すようにした
  (`gemini_client._post_gemini_request`と同じ考え方)。
  リトライするのは「短期のレート制限」と「5xx(Google側の一時障害)」だけで、
  それ以外(429の長期割り当て超過・403の課金停止/リファラー制限/API未有効/
  APIの制限/キー無効)は**1回で打ち切る**。
  実際のHTTP呼び出しは`_call_tts_api()`に一本化してあり、mp3版・WAV版の
  どちらも同じ経路を通る(以前は同じリトライ処理が2箇所に重複していた)。
  `TtsApiError`は`str(e)`で「利用者向けの説明 + 詳細(生のレスポンス)」を
  返すため、`tts_gui.py`側は従来どおり`str(e)`をそのまま表示すればよい。
- **音量ゲイン(`volume_gain_db`)**(2026-07-27追加): 「TTSの音声が小さい場合が
  ある」への対応。`call_google_tts` / `call_google_tts_wav` / `synthesize_per_sentence`
  / `synthesize_with_gaps` / `generate_tts_for_collection`すべてに
  `volume_gain_db: float = 0.0`引数を追加し、Google Cloud TTSの
  `audioConfig.volumeGainDb`(有効範囲-96.0〜+16.0dB、UIでは-20.0〜+16.0dBに
  絞っている)へそのまま渡す。ローカルでPCM波形を後から増幅するのではなく
  合成時点でGoogle側にゲインを掛けさせる方式にしたのは、クリッピング(音割れ)
  のリスクを避けるため。`tts_gui.py`の`self.volume_gain_db_var`(既定0.0、
  `config.json`の`"volume_gain_db"`キーに保存)が実際の値の起点で、
  ⚙設定「TTS」タブのスライダーと、`on_preview_play_clicked`(試聴)・
  `run_generate`(本番生成)の両方に同じ値が使われる。
- **見出しラベルの結合(2026-07-27) → 除去(2026-08-21)**: 「Ex1. ...」
  「2. ...」のような見出しラベル付きの文(AIに質問/DailyConversationの
  Example、単語タブのExample等で使われる形式)は、単純な句点区切りだと
  `"Ex1."`単体が1つの「文」として切り出されてしまい、TTS生成時にラベルだけの
  極小mp3が大量発生してAnkiコレクションを圧迫していた。2026-07-27はこれを
  「次の断片(実際の文)へ**結合**する」ことで回避していたが、**結合ではラベル
  ごと読み上げられる**という別の問題が残っていた。2026-08-21に**除去**へ
  変更した(下記)。`_LABEL_ONLY_RE`(英字0〜6文字+数字1〜3文字+句点)は
  少なくとも1桁の数字を要求しているため、"Yes." "No."のような正当な短文を
  ラベルと誤認することはない。
- **「表示のためだけの文字」を読み上げから外す(2026-08-21追加、A案)**:
  片桐から**「AIに質問タブで生成したカードにTTS音声を付けると、『ex2』などの
  近辺で描画されていない文字の読み上げが入ってしまう」**と報告を受けての修正。

  原因は、カードの見た目のためにフィールドへ焼き込まれている文字が、そのまま
  TTSのソーステキストになっていたこと。`strip_html_for_tts`は`<[^>]+>`で
  タグを消すが、**`<span class="ex-num">Ex1.</span>`の`<span>`が消えても中身の
  「Ex1.」は残る**。片桐のコレクション内の生成済みmp3を実測すると:

  | 読み上げ内容 | 語数 | 長さ |
  | --- | --- | --- |
  | Ex1. She avoids eating late at night. | 6語+ラベル | 3.98秒 |
  | You should avoid driving in the heavy snow. | 8語 | 2.09秒 |

  語数が少ないほうが倍近く長く、差の約1.9秒がラベルの読み上げ("E X one"+
  文末ポーズ)だった。Grammar Multiの155ノート全件にラベルが入っており、
  うち82件はEx2以降まである。Answerも88件が「(B) 」で始まり、"B"が
  読まれていた。

  対策として`strip_display_only_markup()`を追加し、**タグ除去より前に**
  次の3つを落とすようにした:

  - 例文の採番ラベル`<span class="ex-num">Ex1.</span>`(タグごと中身を削除)
  - Answer先頭の選択肢記号「(B) 」(選択肢は(A)〜(D)しか使わないので、
    "(I) am ..." のような正当な文を巻き込まないよう範囲を絞ってある)
  - spanで囲まれていない素の見出しラベル(`_LEADING_LABEL_RE`)

  あわせて`<br>`・`</div>`の扱いも直した。以前は無条件に`". "`へ置換して
  いたため「…nothing.<br>…」が「…nothing.. Ex2.…」と句点が二重になり、
  **Ex2の直前だけ余分な間が空いていた**。直前が「.」「!」「?」で
  終わっている場合は句点を足さない。

  実装上の要点として、`strip_html_for_tts`と`split_into_sentences`の実体を
  `_tts_sentences_from_html()`1つに統合した。**片方だけ直すと、実際の
  読み上げ内容と`analyze_targets`の文字数見積もりがずれる**ため
  (`local_tts_server._tts_text`のコメントも同じ注意を書いている)。

  Web版`docs/lib/tts.js`にも同じ`stripDisplayOnlyMarkup()`/
  `ttsSentencesFromHtml()`を入れてある。回帰テストは
  **`test_tts_core.py`(Python)と`tools/test_tts.mjs`の[1]/[1b](Web版)**に
  同じ固定ケースで置いた。どちらかを変えたら必ず両方を更新すること。

  **なお、これはフィールドの中身を書き換える修正ではない**(読み上げに渡す
  テキストだけを変える)。カード上の「Ex1.」「Ex2.」の表示はこれまでどおり
  残る。既存ノートの音声を作り直したい場合は、④で「音声を作り直す
  (force_regen)」を使う。
- **習熟用ノートの例文ごと個別TTS+インラインタグ挿入(2026-07-27追加、
  2026-08-20撤去)**: 習熟用v1では`Content`という1フィールドに例文がまとまって
  いたため、例文ごとに個別のMP3を作ってタグを`<div class="ex-en">`の内側へ
  埋め込む専用関数(`analyze_shuujuku_sentence_targets` /
  `generate_shuujuku_sentence_tts_for_collection`)を持っていた。
  習熟用v2で1文=1フィールド(`I1Ex1EN`…)になり、通常の
  `analyze_targets`/`generate_tts_for_collection`(選んだフィールドを読み上げ、
  そのフィールド末尾にタグを追記)で同じことができるようになったため、
  この2関数と`extract_shuujuku_tts_text`は撤去した。②のフィールド選択も
  無視されなくなり、既定値が英文フィールドになるだけになった
  (`_default_tts_fields`)。
- **`strip_sound_tags`の汎用化(2026-07-27修正)**: 以前は文字列**末尾**の
  `<br>[sound:...]`しか除去できなかったが、習熟用ノートの例文ごとインライン
  タグ挿入方式(上記)ではタグがフィールドの途中(各`ex-en`divの中)に複数箇所
  現れるため、出現位置を問わず`(<br>)?[sound:...]`を全て除去するよう
  一般化した(`force_regen`時に古いタグ・余分な`<br>`を残さないため)。
  従来の「フィールド末尾にまとめて追記」方式にも問題なく使える(後方互換)。
- **テスト再生用の合成・波形計算関数**(2026-07-27追加、⚙設定「TTS」タブの
  「テスト再生」機能で使用):
  - `TEST_SAMPLE_SENTENCES`: 固定の短い英語サンプル文2つ(文と文の間隔設定を
    耳で確認できるよう意図的に2文)。
  - `synthesize_test_sample_wav(voice_name, language_code, api_key, gap_seconds, volume_gain_db=0.0)`: 上記2文を現在の音声・言語・間隔・音量ゲインの設定で
    合成し、常にWAV(LINEAR16)で返す(mp3変換を挟まないのは、そのまま
    `winsound`で再生できるようにするため)。
  - `compute_amplitude_envelope(wav_bytes, buckets=40)`: WAVの生PCMサンプルから
    バケットごとのRMS(実効値)を計算し、0.0〜1.0に正規化したリストを返す。
    **リアルタイムの音声解析(録音デバイスからのキャプチャ)は一切行わない**
    ——再生前に全サンプルから概形を事前計算しておき、再生開始からの経過時間で
    その配列を参照しながらCanvasに描画する方式(多くの音楽プレイヤー・
    波形ビューアが使う手法と同じ)。numpy等の追加パッケージは使わず、標準の
    `wave`/`struct`のみで完結させている。
  - `wav_duration_seconds(wav_bytes)`: 再生時間(秒)を返す。アニメーションの
    経過割合(`elapsed / duration`)の計算に使う。

**変更時の注意**: このファイルに tkinter の import (`import tkinter`, `from tkinter import ...`)
を混ぜないこと。GUI非依存であることがこのファイルの存在意義。

### tts_gui.py

tkinterウィジェットの構築・イベントハンドラ・見た目だけを担当する薄い層。
ロジックは全て `tts_core` の関数を呼び出す形にする。

- **readonly Comboboxのマウスホイール無効化(2026-07-27追加)**: tkinterの
  既定動作では、readonly Comboboxにマウスホバー中にホイールスクロールすると
  選択値が変わってしまう。画面を上下スクロールしただけでノートタイプや
  TTS対象フィールドの選択が意図せず変わる事故を防ぐため、`__init__`で
  `self.bind_class("TCombobox", "<MouseWheel>", lambda e: "break")`を1回
  呼ぶだけで全Comboboxに適用している。クラスバインドなので、後から動的に
  作成されるCombobox(TTS対象フィールドの行、カード定義エディタのテンプレート
  選択等)にも自動的に効く。
- **3ペインレイアウト**(Outlook風): 左=設定列(①入力元/①結果のapkg/②フィールド/
  ③出力・オプション/④実行、縦スクロール)、中央=ノート一覧(#+先頭2フィールドの
  要約)、右=プレビューペイン(選択中ノートの全フィールドを縦に表示、TTS対象
  フィールドには`[TTS対象]`バッジ付き)。下段に進捗バーとログ(トグルボタンで
  折りたたみ可)。
  TTS設定・Gemini API設定は「一度設定したらそのまま」の性質なので、メイン画面
  常設ではなくヘッダーの「⚙ 設定」ボタンから開く独立ダイアログにまとめてある
  (詳細は後述)。
  - ノート一覧・プレビューは各ヘッダーの「隠す」ボタンで縮小できる。縮小中は
    細い縦書きタブが**左側(設定列のすぐ右)にまとめて**残り、クリックで再展開
    (`_toggle_mid_pane` / `_toggle_right_pane`)。縮小するとウィンドウ幅も
    その分だけ狭まり、再表示すると元に戻る(`_pane_layout_refresh`が
    毎回「設定列幅+各ペインの保存幅+余白」の合計から幅とサッシ位置を
    決定的に再計算する方式。差分の足し引きではないので誤差が蓄積しない)。
  - ペインの表示状態・保存幅・ウィンドウサイズは`config.json`
    (`show_notes_pane` / `show_preview_pane` / `notes_pane_width` /
    `preview_pane_width` / `window_geometry`)に保存され、次回起動時に復元される
    (終了時保存は`WM_DELETE_WINDOW`→`_on_close`)。
- 「🔍 カードをプレビュー」ボタン(`on_open_card_in_browser`): **右のプレビュー
  ペインに現在表示されている内容**(`self._preview_source`)を、実際のカード
  テンプレート+CSSで`tts_core.render_card_preview_html`によりHTML化し、
  `tts_core.open_html_preview_window`でAnki風の**タブ・アドレスバー無しの小窓**
  として開く(簡易mustache展開による近似レンダリング)。
  - `self._preview_source`は`{"kind": "note", ...}`(ノート一覧選択時、
    `update_preview`が設定)か`{"kind": "shuujuku", "item": item}`(習熟用
    ストック選択時、`_show_shuujuku_item_preview`が設定)のどちらか。
    ノート一覧が空でも、習熟用ストックを選択していればプレビューできる
    (2026-07-24修正: 以前はノート一覧の選択に固定されていた)。
    shuujuku側は`build_shuujuku_v1.build_fields_dict()`でフィールド値を作り、
    `FRONT_TMPL`/`BACK_TMPL`/`BASE_CSS`でレンダリングする(実際に`build_deck()`が
    生成するのと同じ見た目。Num/I1Badgeには`shuujuku_stock.get_next_num()`の
    値を仮に使う)。
  - 実装はEdge/Chromeの`--app`モード(`_find_app_mode_browser`が実行ファイルを
    探索)を`subprocess.Popen`で直接起動する方式で、新規の依存パッケージは
    不要(Ankiが内部で使っているのと同じChromiumエンジンなので再現度も高い)。
    見つからない場合は`open_with_default_player`(既定ブラウザでの通常表示)に
    フォールバックする。
- **習熟用(ATSU方式)ノートのプレビュー構造化**(2026-07-24追加、2026-08-20撤去):
  習熟用v1では`update_preview`が`Content`の生HTMLの代わりに
  `tts_core.parse_shuujuku_content_html()`で分解した内容を描画していた。
  v2で1文=1フィールドになり、通常の全フィールド表示がそのまま
  Pattern/Examples/Tip…の一覧になるため、この分岐は不要になった。
  ストック選択時のプレビュー(`_show_shuujuku_item_preview` →
  `_render_shuujuku_fields_to_pane`)は、item dict(pattern/meaning/examples/
  expl/source_label)を表示するものなので今までどおり残っている。
- **習熟用ノートのTTS対象を英文例文のみに限定**(2026-07-24追加、2026-08-20に
  役目を終えた): v1では`Content`に英語例文と日本語が混在していたため、
  `_get_source_transform_for()`が習熟用ノートのときだけ英文抽出関数を返して
  いた。v2で英文が独立したフィールド(`I1ExnEN`)になったので、
  そのフィールドを選ぶだけで済むようになり、この分岐は撤去した
  (`_get_source_transform_for()`に残っているのは③の「日本語を含む文を除外」
  チェックだけ)。
- **②のTTS対象フィールドは複数選択・可変(2026-07-27変更)**: 従来あった
  「読み上げ元(Source)」「タグ追加先(Target)」という2つの別フィールド選択は
  廃止した(読み上げ元とタグ追加先は常に同じフィールドで良いという指示による。
  `tts_core.py`の項も参照)。代わりに`self.tts_field_vars`(`tk.StringVar`の
  リスト)で複数フィールドを選択でき、`self.tts_fields_frame`内に1フィールド
  1行のComboboxとして表示される。「＋ フィールドを追加」ボタン
  (`_add_tts_field_row`)で行を増やし、各行の「－」ボタン(`_remove_tts_field_row`。
  最後の1行は無効化され0件にはできない)で減らせる。`on_notetype_selected`が
  ノートタイプ切替時の既定値を`_default_tts_fields(fields)`から決める
  (2026-08-20にメソッドとして切り出し。一括出力タブがノートタイプごとに
  同じ既定値を使うため):
  - `I\d+Ex\d+EN`にマッチするフィールド(習熟用v2・ATSU表現120選の英文)が
    あれば、それを全部選ぶ。和訳(`〜JP`)やプレースホルダー混じりのパターン行を
    含めないため。②には案内ラベル`self.shuujuku_tts_hint_label`を出す。
  - 無ければ`Answer`と`Example`(Grammar DailyConversationでの主な使い方に
    合わせ、「類似表現」のExampleフィールドも既定でTTS対象にする)。
  - どちらも無ければ先頭フィールド。

  行のUI再構築は`_rebuild_tts_field_rows`が毎回`self.tts_field_vars`から
  作り直す(差分更新ではない)。「🔊試聴」(`on_preview_play_clicked`)は
  複数フィールド選択時でも先頭のフィールドのみを対象にする(簡易実装)。
- **`load_fields`が0件のapkgを読み込んだ場合の`notetype_var`クリア
  (2026-07-27修正)**: 以前は、読み込んだapkgにノートが1件も無い場合
  (例: DailyConversationのシート取得結果が全て「誤りなし」/ID重複で
  フィルタされ0件になった場合)、`self.notetype_var`を更新せず**直前に
  選択していた別のノートタイプ名を残したまま**にしていた。そのため例えば
  単語タブで作業した直後にこの状況が起きると、②のノートタイプ選択が
  実際には無関係な「Vocab (単語 v1)」を指したまま残り、④のTTS生成が
  誤ったノートタイプ・ストックに対して走ってしまう可能性があった
  (「DailyConversationのTTS生成でストックの単語が意図せず出力済みになった」
  という報告の一因と考えられる)。`names`が空の場合は`self.notetype_var. set("")`で明示的にクリアするよう修正し、`on_dry_run_clicked`/
  `run_generate`側にも`nt_name`が空文字の場合の明示的なエラー
  (「ノートタイプが選択されていません」)を追加した(以前は`col.models. by_name("")`がNoneを返し、その後の`nt["flds"]`で分かりにくい
  `TypeError`になっていた)。
- 見た目には `sv-ttk`(Windows 11 Fluent風の丸みのあるダーク/ライトテーマ)を採用。
  未インストールでも動作するようフォールバックあり(`SV_TTK_AVAILABLE`判定)。
- テーマ(ダーク/ライト)切り替えは、⚙ 設定ダイアログの「全般」タブにある
  Radiobutton(`self.theme_var`にvalue="light"/"dark"で直接バインド)から行う
  (2026-07-27にヘッダーの🌙/☀ボタンから移動。他の「一度設定したらそのまま」
  項目と同じ理由)。選択は`command=self.on_theme_setting_changed`で即座に
  `_apply_theme`/`_apply_titlebar_theme`/`_style_text_widgets`を呼んで反映し、
  `config.json`の`"theme"`キーに保存されて次回起動時に復元される
  (以前の「ヘッダーのボタンを押すたびに反転」という`on_toggle_theme`の実装は、
  Radiobuttonがcommand実行前に既に`theme_var`をセットしてくれるため不要になり、
  `on_theme_setting_changed`に置き換えた)。
  - Windowsのタイトルバーもテーマに連動する(`_apply_titlebar_theme`。
    DWM APIの`DwmSetWindowAttribute`属性20/19をctypesで直接呼ぶ。失敗時は無視)。
  - `tk.Text`(ログ・プレビュー)はttkテーマ対象外のため、`_style_text_widgets`で
    配色を手動同期している。新しく`tk.Text`を足す場合はここに登録すること。
- `tkinterdnd2` はドラッグ&ドロップ用(任意)。`lameenc` はMP3圧縮用(任意)。
  どちらも未インストールで動作するようフォールバックがあるので、
  必須依存にしないこと。

**変更時の注意**: このファイルに新しいバックエンドロジック(TTS呼び出しの
リトライ処理など)を直接書かないこと。`tts_core.py` に足してからimportする。

- 「① 入力元を選択」セクション(画面最上部): タブ切替式、**5タブ**。入力源が
  増えてもタブを追加するだけで済むように設計している(どのタブで生成しても
  結果は`self.apkg_path`に集約され、②以降は共通)。
  - **タブ選択は固定ヘッダー**: `ttk.Notebook`ではなく、タブ選択ボタン
    (`_source_tab_buttons`)を左ペインのスクロール領域(`left_canvas`)の**外**、
    `left_outer`直下の`source_tabbar`に配置し、タブの中身(`_source_tab_frames`
    の5枚のFrame、`self.source_tabs_container`配下)だけをスクロール領域内に
    置く2層構成にしてある。これにより左ペインを下までスクロールしてもタブ
    ボタンは常に見える。`_switch_source_tab(key)`が表示切替+選択中タブの
    ボタンを`Accent.TButton`スタイルにするハイライトを行う。
  - **タブの並び順**(`self._source_tab_labels`の辞書順=表示順、2026-07-24に
    「出力導線が分かるように」との指示で並べ替え済み、2026-07-27に`word`を
    `shuujuku`の直後へ追加):
    `daily`(DailyConversation)→`ai_ask`(AIに質問)→`shuujuku`(習熟用、
    前の2つが供給元)→`word`(単語、独立したAI生成→ストック→まとめて出力の
    流れを持つが習熟用とは無関係)→`apkg_import`(独立した手動経路)。
  - **DailyConversationタブ**(実装済み): 「シートから未出力行を読み込んで
    デッキ生成」ボタン(`on_fetch_from_sheet_clicked`。`self.fetch_sheet_btn`、
    生成中は無効化+「読み込み中...」表示になる)と「エクスポート後、対応する
    行をAnki出力済みにする」チェック(`self.sheets_update_var`)だけが
    このタブにある。スプレッドシートID・シート(タブ)名(`self.sheets_ spreadsheet_id_var` / `self.sheets_sheet_name_var`)自体は「一度設定したら
    そのまま」の項目のため、2026-07-27に「⚙ 設定」ダイアログの
    「スプレッドシート」タブへ移動した(下記「設定ダイアログ」参照。このタブ
    には案内文言だけが残っている)。ボタンを押すと`sheets_reader. fetch_pending_rows`が未出力行を取得→`deck_builder`でデッキ生成→一時.apkgに
    書き出して`self.apkg_path`に自動セットし、guid対応表を`self._current_row_map`
    にメモリ保持する(row_map.jsonファイルは経由しない)。
    続けて`_generate_shuujuku_candidates_from_rows`が、実際にデッキへ採用された
    行(row_mapに含まれる行)ごとに自動でGemini APIを呼び、習熟用ストックへ
    候補を追加する(Gemini APIキー未設定なら黙ってスキップ)。**Gemini呼び出しは
    行ごとに直列で、数秒〜十数秒かかることがある**ため、デッキ生成完了のログ
    (「①以降に読み込みました」)が出た直後に習熟用タブを確認しても、まだ
    候補が反映されていないことがある(生成完了時に`messagebox.showinfo`で
    追加件数を通知するので、それを待つこと)。
    - **候補が0件のときの挙動**(2026-07-27に「読み込んでも習熟用タブに
      追加されない」と報告された挙動への対応): `process_sheet_rows()`
      (`build_grammar_dailyconv_v1_final.py`)は「誤りなし」カテゴリの行・
      ID重複行をデッキから除外する仕様のため、取得した行が全てそれに
      該当すると`row_map`に1件も入らず、習熟用候補の生成対象
      (`target_rows`)も0件になる(そもそも「誤りの背景にある文法パターン」を
      抽出する機能なので、誤りが無い行は対象外というのは仕様として妥当)。
      以前はこの場合`_generate_shuujuku_candidates_from_rows`が無言で
      returnしており、なぜ増えないのか分からなかった。現在はログに理由
      (「取得した行はすべて『誤りなし』またはID重複などの理由でデッキから
      除外されたため」)を出力する。また、対象行はあってもGemini呼び出しが
      **全件失敗**した場合(APIキー・モデル名の設定ミス、プロンプト精度の
      問題など)もログだけだと見落としやすいため、`messagebox.showwarning`
      でも通知するようにした。
    - **英文の直接入力(2026-07-27追加)**: シート読み込みボタンの下に区切り線
      を挟んで、英文を直接入力できるテキストボックス(`self.daily_input_text`)
      +「AIに添削させてシートに追加」ボタン(`on_daily_correct_clicked`)を
      追加した。Googleフォームを介さず、`gemini_client.correct_english_text()`
      で添削・採点させた結果を`sheets_writer.append_correction_rows()`で
      「添削結果」シートに新規行として追記する(詳細は各モジュールの項を参照)。
      複数文・複数段落をまとめて入力してよい(Gemini側が自動で文ごとに分割)。
      **2026-07-27に「Googleフォームはもう使わずこちらをメインで使う」運用へ
      切り替えたのに合わせ、追記成功後は自動的に②の`on_fetch_from_sheet_ clicked`(シートから未出力行を読み込んでデッキ生成)まで連鎖実行する
      よう変更した**(以前は「Sheets APIの反映タイミングとの競合を避ける」
      理由で自動連鎖させず、片桐が改めてボタンを押す設計だったが、
      「確認導線が上下バラバラになる」との指摘を受けての変更。Sheets APIの
      追記は基本的に読み取り直後から反映されるため、通常は問題ない想定)。
    - **シート上の未出力行の確認用一覧(2026-07-27追加)**: 単語/AIに質問と
      同じ「生成した内容をすぐ確認したい」ニーズへの対応。ただし
      DailyConversationの候補の実体はローカルのストックファイルではなく
      「添削結果」シート自体(Anki出力済み列が空の行)なので、ローカルに
      複製せず`sheets_reader.fetch_pending_rows()`の結果をそのまま
      `self.daily_pending_listbox`に表示する(`refresh_daily_pending_view`)。
      ネットワークアクセスが要るため起動時には自動実行せず、「更新」ボタン
      または`on_daily_correct_clicked`の追加成功時にのみ取得する。選択時は
      `_render_daily_row_preview`で原文・添削後・解説・カテゴリ・類似表現・
      スコアを右のプレビューペインに表示する(実カードテンプレートでの
      レンダリングは行わない。deck_builder経由のノート化が必要になり
      この簡易確認用一覧の範囲を超えるため、`_preview_source`は更新しない
      = 「🔍 カードをプレビュー」ボタンはこの一覧の選択には対応しない)。
      永続化はシート側の「Anki出力済み」列が唯一の実体のため、ソフトを
      再起動しても自然に一覧へ復元される(ローカルの状態は一切持たない)。
      **選択項目を削除(2026-07-27追加)**: Googleフォーム経由・直接入力経由で
      同内容が重複してシートに追加されてしまった場合などに、一覧から選択して
      「削除」できるようにした(`on_delete_selected_daily_pending_item_ clicked`)。ただし「添削結果」シート自体は`sheets_reader.py`(読み取り
      専用)・`sheets_writer.py`(「Anki出力済み」列書き込みと新規行追記のみが
      責務)のどちらからも直接削除できないため、実体はシートの削除ではなく
      **`daily_pending_exclusions.py`(新設)による行IDのローカル除外登録**。
      `refresh_daily_pending_view`のシート再取得時、および`on_fetch_from_ sheet_clicked`(②のデッキ生成)の両方で`daily_pending_exclusions. filter_out_excluded()`を通すため、削除した行は一覧表示からもデッキ
      生成対象からも外れる(シート上のデータそのものは一切変更されない)。
  - **AIに質問タブ**(実装済み・仮実装、**2026-07-27に出力先変更**): 質問を
    入力して「AIに生成させる(3問セットを生成)」を押すと、`gemini_client. generate_grammar_multi_items_from_question`がGemini APIで独立ノート3件分
    (出題形式を分散: 選択問題/誤り訂正問題/記述式・書き換え問題が基本)を生成し、
    その場でapkgは作らず**grammar_multi_stock(独立ストック)に追加するだけ**
    (`on_ai_ask_clicked`)。実際のTTS→Anki出力は、このタブ自身の
    「まとめてGrammar Multiとして出力」(`on_export_grammar_multi_stock_ clicked`)で行う(単語/習熟用タブの「まとめて出力」と同じ2段階設計:
    ④のapkg出力が実際に成功するまで`mark_exported`を呼ばない)。
    **以前はshuujuku_stock.json(習熟用/ATSU方式、音読練習用)に追加していたが、
    「習熟用タブに飛ぶ内容と同じでダブっている」との指摘を受けて変更した**。
    習熟用は「音読による習熟」、Grammar Multiは「知識を深める」出題形式
    (選択問題・誤り訂正問題・記述式)であり目的が異なるため、詳細は下記
    「Grammar Multiカード生成との関係」を参照。
    **生成済み一覧(2026-07-27追加)**: `self.ai_ask_listbox`が
    `grammar_multi_stock.get_pending()`の全件をそのまま表示する
    (以前のshuujuku_stock.jsonをsource_key[0]=="chat"で絞り込む方式と違い、
    このストックの中身は全てこのタブ由来のため絞り込みは不要)。選択時の
    プレビュー(`on_ai_ask_item_selected`→`_show_grammar_multi_item_preview`)・
    「選択項目を削除」(`on_delete_selected_ai_ask_item_clicked`→
    `grammar_multi_stock.remove_pending_at`)も専用実装を持つ。
    永続化(ソフト再起動しても保持)・出力済み管理はgrammar_multi_stock.py側
    完結のため、他のストックと同様「apkg出力するまでは消えない」。
  - **習熟用(音読)タブ**(実装済み・仮実装): 下記「習熟用(ATSU方式)カード生成
    との関係」を参照。タブボタン自体に現在のストック件数がバッジ表示される
    (`refresh_shuujuku_stock_view`が`self._source_tab_buttons["shuujuku"]`の
    テキストを「習熟用(音読) (N)」のように更新)。ストック一覧
    (`shuujuku_listbox`。選択すると`on_shuujuku_item_selected`→
    `_show_shuujuku_item_preview`で右のプレビューペインにPattern/Meaning/
    Examples/Explanation/Sourceを表示する)・「まとめて習熟用として出力」
    (`on_export_shuujuku_stock_clicked`。`build_shuujuku_v1.build_deck()`で
    一時.apkgを生成し`self.apkg_path`にセット。**`shuujuku_stock.mark_exported`は
    ここでは呼ばない(2026-07-27変更)**。デッキの骨組み(音声無し)を作った
    段階でストックから消してしまうと、②③④(TTS生成・apkg出力)を完了しない
    まま片桐がアプリを再起動した場合に、実際にAnkiへ取り込めたのか・候補が
    消えてしまっただけなのか区別が付かなくなる(「どこまでカード出力が
    進んでいるか分からなくなる」)という指摘への対応。代わりに
    `self._pending_shuujuku_stock_items`に候補を保持しておき、`run_generate`が
    `tts_core.export_collection`(④の実際のapkg出力)まで成功した時点で
    初めて`mark_exported`を呼ぶ。`_set_apkg_path`は(このタブ経由に限らず)
    別のapkgに切り替えるたびにこの保留変数をクリアするため、④を経ずに
    別の入力元へ切り替えた場合は、候補はストックに残ったままになる
    (`self.apkg_path`自体はconfig.jsonに保存されず再起動で消えるが、それでも
    候補はストック側に残っているため、改めて「まとめて出力」からやり直せる)。
    **安全策(2026-07-27追加)**: 「DailyConversationのTTS生成でストックの
    単語が意図せず出力済みになった」という報告を受け、`self._pending_ shuujuku_stock_items`(および`self._pending_word_stock_items`)の値を
    `(その時点のapkg_path, items)`のタプルに変更した。`run_generate`は、
    今回処理したapkg_path(実行開始時に`generated_apkg_path`としてローカル
    変数に固定)がこの記録と完全一致する場合だけ`mark_exported`を呼ぶ。
    `_set_apkg_path`のクリアだけでも通常は十分なはずだが、万一クリア漏れ・
    タイミングのズレがあっても、apkg_pathの完全一致を追加の必須条件にする
    ことで誤って無関係なストックを出力済みにしないようにする二重の安全策。
    ボタン文言は2026-07-24に
    「まとめて習熟用として出力(下の①に自動入力)」から「まとめて習熟用として出力」
    へ修正済み — apkg欄が独立した「① 結果のapkg」セクションとして下に
    存在した頃の文言が、apkgインポートタブへの統合後も残っていたため)・
    「選択項目を削除」(`on_delete_selected_shuujuku_item_clicked`、
    2026-07-27追加。一覧で選択した1件だけを`shuujuku_stock.remove_pending_at`で
    削除する。重複していても常に追加する仕様に変更したため、⚠表示されている
    不要な重複をここから間引く用途)・「ストックをクリア」
    (`on_clear_shuujuku_stock_clicked`。出力済みにはせず全件破棄、要確認ダイアログ)。
  - **単語タブ**(実装済み、2026-07-27追加): 下記「単語カード生成との関係」を
    参照。UI構造・ハンドラ名は習熟用(音読)タブとほぼ同じパターン(入力欄→
    「AIに生成させる」→ストック一覧→「まとめて単語カードとして出力」)だが、
    **`word_stock.py`(word_stock.json)という完全に別のストックファイルを使い、
    `shuujuku_stock.py`には一切書き込まない**(片桐の明示的な指示)。
    入力は`self.word_pairs_text`(複数行テキスト)。**2026-07-27に単語1件ずつの
    入力から、「単語 | 文脈」ペアを複数行まとめて入力できる形に変更**した
    (読書中に複数の未知語をまとめて調べたいニーズへの対応)。1行1件、
    `_parse_word_pairs`が`|`区切りでパースする(`|`が無ければ文脈は空文字、
    空行はスキップ)。**文脈は完全な英文である必要はない**(句動詞や単語の
    組み合わせのみでもよい。空欄も可。この方針は`gemini_client.py`の
    プロンプト内でも明記してあり、AIが無理に1つの完全な文として解釈しよう
    としないようにしてある)。`on_word_generate_clicked`が全ペアをまとめて
    `gemini_client.generate_vocab_cards_from_words`に渡し(2026-08-06に
    1件ずつ直列で呼ぶ方式から変更。下記「まとめて生成(バッチ)」参照)、生成できたものを
    まとめて`word_stock.add_pending_items`でストックに追加する。**全件成功
    した場合だけ**入力欄をクリアする(一部失敗時は、どの行が失敗したか
    片桐が見て判断できるよう入力内容を残す)。対象行が全件失敗した場合は
    `_generate_shuujuku_candidates_from_rows`と同様に`messagebox.showwarning`
    で通知する。**生成には成功したのに追加件数が0件になるケース
    (2026-07-27、片桐から「AIに生成させるボタンを押して成功してもストックに
    上がってこない」と報告)**: `word_stock.add_pending_items`は、正規化した
    単語キー(前後空白除去・小文字化)が既にpendingまたは`exported_keys`
    (過去に出力済み)に存在する場合、黙ってスキップする仕様のため、
    以前一度でも生成・出力したことのある単語を再度入力すると「生成成功」の
    ログが出ても実際にはストックに何も増えない。原因が分からないと
    バグに見えるため、`_generate_shuujuku_candidates_from_rows`と同様に
    ログで通知する対応を入れたが、同日中にさらに「静かにスキップされて
    気づけない」こと自体が問題だという指摘を受け、**重複していても常に
    追加する仕様に変更**した(`add_pending_items`の項は`shuujuku_stock.py`の
    項を参照。単語タブでも「選択項目を削除」ボタン
    (`on_delete_selected_word_item_clicked`→`word_stock.remove_pending_at`)で
    ⚠表示された重複を手動で間引ける)。「まとめて単語カードとして出力」(`on_export_word_stock_ clicked`)は`card_defs.get_def("word")` + `card_def_builder.build_deck_ from_def()`で一時.apkgを生成し`self.apkg_path`にセット(下記「単語カード
    生成との関係」のcard_defs移行の項を参照)。**`word_stock.mark_exported`は
    ここでは呼ばない(2026-07-27変更)**。習熟用タブの`on_export_shuujuku_ stock_clicked`と全く同じ理由・同じ設計で、`self._pending_word_stock_items`
    に候補を保持しておき、`run_generate`が④のapkg出力まで成功した時点で
    初めてmark_exportedを呼ぶ(詳細は習熟用タブの項を参照)。タブボタンの
    バッジ表示・ストック一覧選択時の
    プレビュー(`_show_word_item_preview`/`_render_word_fields_to_pane`)・
    「🔍 カードをプレビュー」対応(`on_open_card_in_browser`の`kind == "word"`
    分岐)も習熟用タブと同じ構成で実装してある。
  - **apkgインポートタブ**(実装済み、2026-07-24追加): 外部(別チャット等)で
    生成された`.apkg`を手動で読み込むための独立タブ。apkg欄(参照/ドラッグ&
    ドロップ)・row_map.json欄・「エクスポート後、Anki出力済みにする」
    チェックがここにある。DailyConversation/習熟用/AIに質問は自前でapkgを
    生成するためこのタブを経由しないので、「apkgファイルを参照する」という
    UIをこの1タブに閉じ込め、他タブをapkg入力に依存させない設計にした。
    apkgを手動選択した場合、同じファイル名で拡張子だけ`.row_map.json`にした
    ファイルが同じフォルダにあれば自動検出してrow_map.json欄に入力する
    (`_set_apkg_path`。このとき`self._current_row_map`はクリアされる)。
  - 「エクスポート後、対応する行をAnki出力済みにする」チェック
    (`self.sheets_update_var`。DailyConversationタブとapkgインポートタブの
    両方に同じ変数へバインドしたCheckbuttonがある): TTS生成→エクスポート
    完了後に`sheets_writer`を呼んで書き戻す(`_update_sheets_export_status`)。
    実書き込み前に必ず確認ダイアログを挟む。row_idsの組み立ては
    `self._current_row_map`(DailyConversationタブでの読み込み時)を優先し、
    無ければ`row_map_path`(apkgインポートタブでの手動指定、下記参照)を使う。
  - `SHEETS_WRITER_CREDENTIALS`環境変数が未設定、またはスプレッドシートIDが
    空なら黙ってスキップする(エラーにはしない)。

**設定ダイアログ**(ヘッダーの「⚙ 設定」ボタン、`_build_settings_dialog` /
`_open_settings_dialog`): 「一度設定したらそのまま」の性質の項目をメイン画面
から追い出し、ワークフロー関連の項目(入力元タブの操作ボタン・②フィールド・
③のチェックボックス類)だけをメイン画面に残すための独立`tk.Toplevel`。
2026-07-27に、それまで縦積みだった2つのLabelFrame(TTS設定/Gemini API設定)を
`ttk.Notebook`によるカテゴリ別の横タブに再構成し、他の画面から以下の項目も
ここへ移動した(現在6タブ、`notebook.add()`の順が表示順)。
**ウィンドウのデフォルトサイズは固定値の決め打ちではない(2026-07-27変更)**:
以前は`480x620`を決め打ちしていたが、横幅の広いTTSタブなどで文字が見切れる
ことがあったため、全タブを組み立てた後に`dlg.update_idletasks()` +
`winfo_reqwidth()`/`winfo_reqheight()`で実際に必要なサイズを計算し、それを
`geometry()`とminsize両方に使う方式に変更した(画面サイズは超えないよう
クランプ)。「カード定義」タブだけ専用のスクロール可能なCanvasに載っている
ため、このタブの内容がどれだけ長くても要求サイズはビューポート分に収まる
(実際の高さはこのタブでは決まらない)。

- **全般**タブ(2026-07-27新設): テーマ(ダーク/ライト)のRadiobutton
  (`self.theme_var`にvalue="light"/"dark"で直接バインド、
  `command=self.on_theme_setting_changed`)。元はヘッダーの🌙/☀ボタンだった
  ものを移動(詳細は上記「見た目には `sv-ttk`」の項を参照)。
- **TTS**タブ: Google Cloud APIキー・言語コード・音声名・文と文の間隔・
  MP3ビットレート・文ごとにタグを分けるか(既存)に加え、2026-07-27に
  「音量ゲイン(dB)」スライダー(`self.volume_gain_db_var`、`ttk.Scale`
  `self.volume_gain_scale`)と「テスト再生」機能(下記参照)を追加。
- **Gemini API**タブ: APIキー・モデル名コンボボックス`gemini_model_combo`・
  「モデル一覧を取得」ボタン(既存)。
- **スプレッドシート**タブ(2026-07-27新設): スプレッドシートID
  (`sheets_spreadsheet_id_var`)・シート(タブ)名(`sheets_sheet_name_var`)。
  元はDailyConversationタブ内にあったが、生成のたびに触るものではないため
  ここへ移動(DailyConversationタブ側には案内文言だけが残る)。
- **出力先**タブ(2026-07-27新設): 出力先パス(`output_path`)の編集用
  Entry+参照ボタン。元は③ 出力・オプション内にあったが、同様の理由で移動。
  ③側には編集不可の現在値表示(ラベル、`textvariable=self.output_path`)
  だけを残し、値そのものは`_set_apkg_path`が apkg選択のたびに自動更新する
  ため、設定ダイアログを開かなくても③を見れば現在の出力先は確認できる。
- **カード定義**タブ(2026-07-27新設): 「単語」タブなどが出力するノートタイプの
  定義(フィールド・カードテンプレート・CSS)をコード編集無しに直接編集する
  ためのタブ。詳細は下記「カード定義エディタ」を参照。他タブと違い縦に長く
  なるため、専用のスクロール可能なCanvasに載せてある。

**テスト再生機能**(⚙設定「TTS」タブ、2026-07-27追加。「TTSの音声が小さい
場合がある」「文と文の間隔も確認したい」という要望への対応):
`on_test_play_clicked`が、現在の音声・言語コード・文と文の間隔・音量ゲインの
設定で`tts_core.TEST_SAMPLE_SENTENCES`(固定の短い2文)を合成し、再生しながら
波形を`self.test_waveform_canvas`(`tk.Canvas`)にアニメーション表示する。

- **再生方式は`winsound`(標準ライブラリ、Windows専用)**。他のプレビュー機能
  (🔊試聴・🔍カードをプレビュー)が使っている`os.startfile`(既定の外部
  プレイヤーを起動するだけ)ではアプリ側が再生開始タイミングを把握できず、
  波形を再生に同期させられないため、この機能に限って`winsound.PlaySound(path, SND_FILENAME | SND_ASYNC)`による内部再生に切り替えている。未インストール
  環境向けのフォールバックと同じパターンで`WINSOUND_AVAILABLE`判定を持ち、
  非Windows環境ではボタンを無効化するだけでアプリ自体は起動できる。
- **波形は事前計算+経過時間アニメーション方式**(録音デバイスからのリアルタイム
  解析は行わない): 合成したWAVから`tts_core.compute_waveform_minmax()`で
  バケットごとの最小値・最大値(40バケット、-1.0〜+1.0正規化)を再生前に
  計算しておき、`winsound`で再生開始した`time.monotonic()`を基準に
  `self.after(40, ...)`ループ(`_animate_test_waveform`)で経過時間から
  再生位置の割合を求め、そこまでのバーをアクセントカラーに塗り分ける
  (`_draw_test_waveform`)。再生時間は`tts_core.wav_duration_seconds()`から
  求める(既知の固定値なので、実際の音声デバイス側の遅延・ドリフトは
  考慮していない)。

  - **波形はbipolar表示**(2026-07-27変更。以前はRMSベースの棒グラフ
    だったが、Audacity等の一般的な音声波形ビューアと同じ、中心(0点)を
    挟んで上下に振れる表示に変更した。`compute_waveform_minmax`は
    RMS(実効値)ではなく各バケットの実際のサンプル値の[最小値, 最大値]を
    そのまま返す)。
- **0dBクリッピング検出**(2026-07-27追加): `tts_core.compute_peak_amplitude()`
  で合成音声の最大絶対振幅(0.0〜1.0、1.0=16bit PCMのフルスケール=0dBFS)を
  測り、`tts_core.is_clipped()`(閾値`CLIPPING_THRESHOLD = 0.999`)で
  0dBを超えた(音割れの可能性がある)かどうかを判定する。テスト再生中に
  クリッピングを検出すると、ステータス表示(`self.test_play_status_label`)に
  警告文を出し、波形も警告色(赤系)で描画する(`_draw_test_waveform`の
  `clipped`引数)。
- **音量の自動調整**(2026-07-27追加、「デフォルトで自動的に0dBを超えない
  範囲までゲインを上げたい」という要望への対応): TTSタブの「自動調整」
  ボタン(`self.auto_gain_btn` → `on_auto_gain_clicked`)が
  `tts_core.find_safe_volume_gain_db()`を呼ぶ。この関数は、まずゲイン0.0dBで
  テストサンプルを合成してベースのピーク振幅を測り、目標ピーク
  (0dBFSから既定1.0dBの余裕を持たせた値)まで引き上げるのに必要なゲインを
  20*log10比で計算した上で、実際にそのゲインで合成し直してまだ音割れして
  いれば1dBずつ下げて再検証する(TTSエンジン内部のAGC等により、ゲインと
  実際の振幅の関係が厳密に線形とは限らないための安全策。最大4回試行)。
  結果は`self.volume_gain_db_var`にそのままセットされ、スライダー・
  本番生成(`run_generate`)にも即座に反映される。
- 音量ゲインはローカルでのPCM後処理ではなく、Google Cloud TTSの
  `audioConfig.volumeGainDb`に渡す合成時点のゲイン(上記tts_core.pyの項参照)。
  この設定はテスト再生だけでなく、🔊試聴・本番生成(`run_generate`)にも
  そのまま使われる。
- 再生中に再度「テスト再生」を押した場合は、`winsound.PlaySound(None, SND_PURGE)`で前の再生を止めてからやり直す。アプリ終了時(`_on_close`)にも
  同様にpurgeし、進行中の波形アニメーションループ(`self.after`)も
  `_stop_test_waveform_animation`でキャンセルする(ウィジェット破棄後に
  `after`コールバックが発火してエラーになるのを防ぐため)。
- **起動時に1回だけ構築し、`withdraw()`で隠しておくだけ**(閉じるボタン・
  ウィンドウの✕も`destroy`ではなく`withdraw`にしてある)。毎回作り直す設計に
  すると、ダイアログを閉じている間は`self.voice_combo`等のウィジェット参照が
  失われ、`on_fetch_voices`/`on_fetch_gemini_models`などダイアログの外から
  (起動時の自動取得や言語コード変更時のイベントから)呼ばれるコードが壊れる
  ため、この方式にしている。
- Gemini APIキーが設定済みなら、起動時に`on_fetch_voices`と同様に
  `on_fetch_gemini_models(silent=True)`を自動実行する。`config.json`に保存
  されているモデル名が実在しない/廃止されていても、一覧取得時に
  「現在の値が一覧に無ければ先頭を選び直す」ロジック(`on_fetch_gemini_models`
  内)で自動的に有効なモデルへ補正される。

### sheets_reader.py

「添削結果」シートから、**「Anki出力済み」列が空の行だけ**を読み取り専用で
取得するモジュール(`sheets_writer.py`の対)。`fetch_pending_rows(spreadsheet_id, sheet_name, credentials_path, ...)`が、`build_grammar_dailyconv_v1_final.build_deck()`
がそのまま受け取れる形式(`id`, `original`, `corrected`, `similar_en_list`など)の
dictのリストを返す。書き込みは一切行わない。

- 「類似表現(英文)」「類似表現(解説)」列は`\n`区切りで複数件入っているため、
  行ごとに分割してリスト化する(実データで確認済み)。
- スコア列(文法/自然さ/伝わりやすさ)は文字列の数値なので`int`に変換する。
  空欄の場合は`None`(build_deck側の「4項目揃っていなければScoreを出さない」
  ロジックに対応するため)。

### deck_builder.py

`sheets_reader`が返した行データから、genankiでAnkiデッキを組み立てる橋渡し役。
`build_deck_and_row_map(raw_rows)`が`build_grammar_dailyconv_v1_final.py`の
`process_sheet_rows()` / `build_deck()`を**そのまま呼び出すだけ**で、ノートタイプの
フィールド構成などの内部構造には一切依存しない(下記「正典について」の理由)。
同時に`{genanki.guid_for('dailyconv', id): id}`のrow_mapをメモリ上に作る。

- `genanki` / `build_grammar_dailyconv_v1_final.py`が無い環境でも`tts_gui.py`
  自体は起動できるよう、importは`try/except`で保護してあり
  (`DECK_BUILDER_AVAILABLE`)、実際に「シートから読み込む」を使ったときだけ
  `DeckBuilderError`を投げる(`sheets_writer.py`/`sheets_reader.py`の
  `GOOGLE_API_AVAILABLE`と同じパターン)。

### build_grammar_dailyconv_v1_final.py

ノートタイプ「Grammar DailyConversation (日次英作文添削 v1)」の定義
(CSS・カードテンプレート・9フィールド)と、`process_sheet_rows()` /
`build_deck()`が入った、**genankiによるデッキ生成の実体**。

**正典についての重要な注意**: このファイルの正典(source of truth)は
**claude.ai側のプロジェクト知識ベース**にあり、ここにあるのは2026-07-22時点の
コピー。claude.ai側が更新されても、このローカルコピーは自動同期されない。
そのため、`deck_builder.py`をはじめこのリポジトリの他のコードは、
**`process_sheet_rows()` / `build_deck()`を呼び出す以外の形でこのファイルの
内部構造(フィールド順序・model_id・CSS等)に依存しないこと**。ズレがあった
場合は片桐に正典との差分を確認すること。
guidの計算方法(`genanki.guid_for('dailyconv', シートのID列の値)`)はこの
ファイル内で「変更しないこと」と明記されたルールなので、`deck_builder.py`が
row_map生成に使っても問題ない。

**乖離チェックの手順**(ローカルコピーが正典と一致しているか確認したいとき):

1. 現在のローカルコピーのSHA256(2026-07-22時点):
   `56DC56855D329F0FDC6A2E8DBE8D776F5FA79715BB9E1B737DBBAEC82D8BEC30`
   確認コマンド:
   `Get-FileHash build_grammar_dailyconv_v1_final.py -Algorithm SHA256`
   このハッシュが上と違う場合、ローカルコピーが(意図的か事故かを問わず)
   書き換わっている。git管理外なので、このハッシュが唯一の改変検知手段。
2. claude.ai側の正典と比較する場合: 該当チャットで最新版を出力してもらい、
   `_canon_latest.py` などの名前でこのフォルダに保存して
   `git diff --no-index build_grammar_dailyconv_v1_final.py _canon_latest.py`
   (またはVSCodeの「ファイルの比較」)で差分を確認。差分があれば正典側を
   このローカルコピーに上書きし、このCLAUDE.mdのハッシュ値と日付を更新する。
3. 更新後は `deck_builder.py` 経由のデッキ生成が通ることを確認する
   (`process_sheet_rows()` / `build_deck()` のシグネチャが変わっていた場合は
   `deck_builder.py` の追従が必要)。

### sheets_writer.py

「添削結果」シートへの書き込みを行うモジュール。もともとは「Anki出力済み」列
への書き込みだけだったが、2026-07-27にDailyConversationタブの直接入力機能
向けに新規行の追記も追加した。それぞれの関数は自分が担当する列・操作の範囲外
には一切触れない。

- `mark_rows_as_exported(spreadsheet_id, sheet_name, row_ids, credentials_path, ...)`
  を呼ぶと、ID列から対象行を特定し、「Anki出力済み」列に書き込み時刻
  (`YYYY-MM-DD HH:MM:SS`)を`batchUpdate`で書き込む(他の列には触れない)。
- `append_correction_rows(spreadsheet_id, sheet_name, corrections, credentials_path, ...)`
  (2026-07-27追加): `gemini_client.correct_english_text()`の戻り値(dictの
  リスト)を、Apps Script(`writeToResultSheet`)と同じ列構成でシートに新規行
  として追記する。ID列はuuid4で新規採番、日時列は現在時刻を
  `valueInputOption="USER_ENTERED"`で書き込む(Apps ScriptのnewDate()と同様に
  シート側で日時として認識される)。**列の並びはシートの実ヘッダー行
  (`_fetch_headers`)を読み取って動的に対応させており、固定の列順を決め打ち
  していない**(`_CORRECTION_COLUMN_BUILDERS`がヘッダー名→値の対応表)。
  戻り値は追記した各行のID列の値のリスト。
- 認証は**サービスアカウント**方式のみ(OAuthは未対応)。JSONキーのパスは
  `credentials_path` 引数で渡す。呼び出し側が環境変数
  (`SHEETS_WRITER_CREDENTIALS`)から読んで渡す想定で、このモジュール自体は
  `config.json` や特定の環境変数名に依存しない。`sheets_reader.py`も同じ
  環境変数・同じサービスアカウントJSON(編集者権限)を読み取り専用スコープで使う。
- `dry_run=True` を渡すと実際には書き込まず、書き込み予定の行番号・値を
  `log` コールバックに出すだけ。本番実行前に必ずこれで確認すること
  (`append_correction_rows`も対応)。
- 依存パッケージ: `google-api-python-client`, `google-auth`, `genanki`
  (インストール済み。未インストールの場合は各モジュールが専用の例外を送出)。
- `tts_gui.py`の「スプレッドシート連携」セクションから呼ばれる
  (`_update_sheets_export_status`)。`append_correction_rows`は
  `on_daily_correct_clicked`から呼ばれる。

### gemini_client.py

Gemini API(Generative Language API)への呼び出しをまとめたモジュール。
`tts_core.py`のGoogle Cloud TTS呼び出しと同様、`urllib.request`で直接REST APIを
叩く方式で、公式SDKへの依存は持たない。

- `generate_shuujuku_items_from_rows(rows, api_key, model)`: DailyConversationの
  シート行から、文法パターンの抽象化・新規例文の創作をGeminiにやらせ、
  `build_shuujuku_v1.build_deck()`向けのitem dictを**まとめて**返す
  (2026-08-06にバッチ化。戻り値は`rows`と同じ長さで、生成できなかった件は
  `None`。下記「まとめて生成(バッチ)」参照)。
- `generate_grammar_multi_items_from_question(question, api_key, model)`:
  「AIに質問」タブの質問文から、Grammar Multi(文法・複数出題形式)の独立
  ノート3件分のitem dictを返す(2026-07-27追加。以前あった
  `answer_question_as_shuujuku_item`は、習熟用ストックとの内容重複を解消する
  ためこの関数に置き換えて削除した。詳細は「Grammar Multiカード生成との
  関係」を参照)。
- `list_gemini_models(api_key)`: `generateContent`に対応しているモデル名一覧
  (`models/`プレフィックスは除去済み)を返す。`tts_gui.py`の「モデル一覧を取得」
  ボタンから呼ばれる(`on_fetch_gemini_models`)。
- どちらもプロンプトでJSON形式での出力を指示し、`_extract_json`で
  (` ```json ` フェンス付きでも)パースする。パース失敗時は`GeminiClientError`。
- **429(レート制限/無料枠上限)時のリトライ**(2026-07-27追加): 実際に
  「無料枠は1日20件まで」のような厳しいモデルで`RESOURCE_EXHAUSTED`が
  頻発したことへの対応。`call_gemini`/`correct_english_text`は内部で共通の
  `_post_gemini_request()`を通しており、429が返るとGoogle側が示す
  `retryDelay`(無ければ既定5秒、上限60秒)だけ待って最大3回リトライする
  (`tts_core.call_google_tts`の3回リトライと同じ考え方)。無料枠の上限は
  「1日あたり」であることが多く、短いリトライでは解決しないことがあるため、
  3回失敗した時点で「レート制限または無料枠の1日あたりのリクエスト数上限に
  達しました」という分かりやすいメッセージの`GeminiClientError`にして
  打ち切る(生のJSONエラーをそのまま見せない)。
- **503(一時的な過負荷)時のリトライ**(2026-07-28追加): 片桐の環境で
  `"This model is currently experiencing high demand. Spikes in demand are usually temporary. Please try again later."`(503 UNAVAILABLE)が発生した際、
  それまで429しかリトライしておらず生のJSONエラーがそのまま表示されていた
  ことへの対応。`_post_gemini_request()`(`gemini_client.py`)・
  `callGemini()`(`docs/lib/gemini.js`)の両方に、429と同じ`_MAX_RETRIES`回数
  だけ短い固定間隔(2秒×試行回数)でリトライする分岐を追加した。429と違い
  長期の割り当て超過ではなく数秒〜数十秒で解消することが多いため、
  `retryDelay`の抽出は行わず単純な固定間隔にしてある。リトライしても解消
  しない場合は「Gemini APIが一時的に混雑しています」という分かりやすい
  メッセージで打ち切る。Web版の検証は`tools/test_gemini.mjs`(新設、
  `npm run test:gemini`)がfetchモックで行う(503リトライ成功/リトライ尽き、
  および429の既存挙動に回帰が無いことを確認)。
- `correct_english_text(text, api_key, model)`(2026-07-27追加): DailyConversation
  タブへの直接入力機能向け。片桐から提供を受けたApps Script
  (`onFormSubmit`→`callGeminiForCorrection`)の`system_instruction`・
  `responseSchema`をそのまま移植した。**2026-07-29のWeb版対応時に、この2つは
  他のプロンプトと同じ理由(Web版と片方だけ直して不一致になる事故を防ぐ)で
  `docs/shared/correction_system_instruction.txt` /
  `docs/shared/correction_response_schema.json`へ切り出した**
  (Python側は`_load_shared_prompt()`/`_load_shared_json()`、Web側は
  `docs/lib/gemini.js`の`correctEnglishText()`が同じ2ファイルを読む。
  以前あったモジュール定数`CORRECTION_SYSTEM_INSTRUCTION`/
  `CORRECTION_RESPONSE_SCHEMA`は廃止し、パス定数
  `CORRECTION_SYSTEM_INSTRUCTION_PATH`/`CORRECTION_RESPONSE_SCHEMA_PATH`に
  置き換えてある)。他の関数と違い、プロンプトでJSON出力を
  「指示」するのではなく、Geminiの`generationConfig.responseMimeType= "application/json"` + `responseSchema`(構造化出力/JSON Mode)を使っており、
  `_extract_json`によるフェンス除去は不要(`json.loads`に直接渡せる)。
  `responseSchema`が`ARRAY`なので、複数文・複数段落をまとめて渡しても
  Gemini側が文ごとに自動分割して配列で返す。**採点基準がApps Script側と
  ズレると「添削結果」シート上でGoogleフォーム経由の行とこのアプリ経由の
  行の基準が食い違ってしまうため、system_instruction/responseSchemaは
  Apps Script側の実装と意味的に同一になるよう保つこと**(Apps Script側が
  更新されたら片桐に確認の上、このコピーも追従させる)。戻り値のdictは
  シートへの書き込みは行わない(`sheets_writer.append_correction_rows`の責務)。
- **2026-07-24時点で「仮実装」**: AI APIはGemini APIを暫定選択(Claude APIも
  候補だったが未決定のため保留)。プロンプトの精度・モデル名(既定
  `gemini-2.0-flash`)は今後の調整が前提。
- APIキー(`gemini_api_key`)・モデル名(`gemini_model`)は`config.json`に平文保存
  (既存のGoogle Cloud TTSの`api_key`と同じ方針)。このモジュール自体は
  `config.json`に依存せず、呼び出し側(`tts_gui.py`)が読んで渡す。

### shuujuku_stock.py

「習熟用(音読)」カードの候補(item dict)を、まとめて出力するまでファイルに
貯めておくモジュール。DailyConversationタブ(自動)・AIに質問タブ(手動操作後
自動)の両方から候補が追加され、習熟用タブの「まとめて出力」でまとめて
`build_shuujuku_v1.build_deck()`に渡す。

- 永続化先: このフォルダの`shuujuku_stock.json`(アプリを閉じても保持される。
  2026-07-24時点でのユーザー方針)。
- **重複の扱い(2026-07-27変更)**: 以前は`item['source_key']`
  (`("chat"|"dailyconv", 値)`)を文字列化したものをキーに、現在ストック中・
  過去に出力済み(`exported_keys`、無期限保持)の両方と重複する場合は
  `add_pending_items`が黙ってスキップしていた。しかし「AIによる生成には
  成功したのにストックに増えない」状態が分かりにくく誤解を招く(実際に
  複数回問い合わせを受けた)ため、**重複していても常に追加する**方式に変更。
  代わりに`find_duplicate_pending_indices()`が重複しているインデックスの
  集合を返し、`tts_gui.py`の`refresh_shuujuku_stock_view`が該当行を
  `⚠ [重複]`表示+琥珀色ハイライト(`DUPLICATE_HIGHLIGHT_BG`)にする。
  不要な重複は「選択項目を削除」ボタン(`on_delete_selected_shuujuku_item_ clicked`→`remove_pending_at(index)`)で1件ずつ手動削除できる
  (出力済みにはせず、単純にpendingから取り除くだけ)。
- **patternの類似度による重複検出(2026-07-27追加)**: 「AIに質問」タブで
  似た内容の質問を言い回しを変えて複数回試した場合など、`source_key`
  (質問文そのもの、またはシート行ID)は互いに異なるのに、AIが生成する
  `pattern`(穴埋め形式の英語パターン)がほぼ同じ内容になり、ATSU方式の
  音読カードとしては実質重複というケースが報告された。
  `find_duplicate_pending_indices()`はsource_key完全一致だけでなく、
  pending内の他の項目と`pattern`(大文字小文字・空白差を無視して正規化した
  もの)が`difflib.SequenceMatcher`比率0.8以上で酷似している場合も重複候補
  として検出するよう拡張した。exact重複と同じ扱いで一覧に⚠表示されるだけ
  (自動削除はしない。黙ってスキップする方式へ戻すと「生成成功なのに
  増えない」問題が再発するため)。
- `get_pending()`で読み取り→呼び出し側が`build_deck()`でapkgを実際に生成
  できた後に初めて`mark_exported(items)`を呼ぶ、という2段階设计にしてある
  (生成に失敗した場合にストックが消えないようにするため)。
- **実装上の注意**: 各関数の`path`引数は`= None`にして関数内で
  `if path is None: path = STOCK_PATH`と解決すること。`path: str = STOCK_PATH`
  のように関数定義時点のデフォルト引数として束縛すると、モジュール読み込み後に
  `shuujuku_stock.STOCK_PATH`を書き換えても(テストでの差し替え等)反映されない
  バグを一度踏んでいる。
- **重要: `shuujuku_stock.json`には2026-07-24時点で片桐の実データが入っている**
  (AIに質問・DailyConversation双方から生成された、未出力の習熟用候補)。
  Claude Codeがこのモジュールをテストする際は、必ず`shuujuku_stock.STOCK_PATH`
  を一時ファイルに差し替えてから行うこと(`tts_core.CONFIG_PATH`の差し替えと
  同様)。このファイルをテストで上書き・削除する事故を過去に2回起こしている。

## row_map.json(外部生成apkgとの互換用フォールバック)

`sheets_reader.py`/`deck_builder.py`が実装される前は、カード生成が別の
claude.aiチャット(`build_grammar_dailyconv_v1_final.py`の`build_deck()`を
手動実行)でしか行えず、genankiのguidが`genanki.guid_for('dailyconv', シートの ID列の値)`という一方向ハッシュのため、`.apkg`だけからはノート→スプレッドシート
行の対応を復元できないという問題があった。この対応表を`row_map.json`という
サイドカーファイルとして受け渡す設計にしていた(ノートタイプにフィールドを
追加する案は、genankiのmodel_id不整合で既存の学習履歴に影響するリスクが
あるため不採用)。

現在は②のシート読み込みがこのソフト内で完結するため、`self._current_row_map`
でメモリ上に保持でき、row_map.jsonファイルは**不要**になった。ただし、
片桐が今後も別チャット側で`.apkg`を生成する場合に備え、フォールバックとして
`row_map_path`欄と`tts_core.load_row_map` / `match_sheet_row_ids`は残してある。

- **形式**: `{ "<ノートのguid>": "<シートのID列の値>", ... }` という単純なJSON
- **命名規則**: `tts_gui.py`はapkgを手動選択した際、同じ場所にある同名
  (拡張子だけ`.row_map.json`)のファイルを自動検出する。例:
  `foo.apkg` → `foo.row_map.json`

## 習熟用(ATSU方式)カード生成との関係

「習熟用(音読)」カードは、DailyConversationとは別のnotetype/デッキで、
2026-07-24にこのソフトウェアへ**Gemini APIを使った仮実装**として統合済み。

- notetype: **ATSU方式 (音読用・TTS対応) / MODEL_ID 1787203000001**(v2、2026-08-20〜)
  フィールド(16個、1項目=1カード):
  `DeckTitle / Num / I1Badge / I1PatternEN / I1PatternJP /
  I1Ex1EN / I1Ex1JP / I1Ex2EN / I1Ex2JP / I1Ex3EN / I1Ex3JP / I1Ex4EN / I1Ex4JP /
  I1Tip / Source / AllAudio`
  - 旧v1は「ATSU方式 (PDF再現・音読用) / MODEL_ID 1901020103491」で、
    `Num` / `Content` の2フィールドしか無く、Contentに英文・和訳・意味・解説・
    出典をまとめたHTMLが入っていた。**このv1は廃止**(下記「v2への移行」参照)。
- デッキ: 02.単語・MindTips::習熟用(v1から変更なし)→ 2026-12-08 から
  `02 昼・声に出す::習熟用`(名前の正典は `deck_names.py`。既存のデッキは朝の回の
  `coach/move_shuujuku.py` が 1 回だけ移し、専用のプリセット「母艦 02 習熟用」を付ける)
- 正典ファイル: `build_shuujuku_v1.py`(claude.ai側のプロジェクト知識ベースが本体。
  このフォルダにあるのは2026-07-24時点の参照用コピー。
  `build_grammar_dailyconv_v1_final.py`と同じく「正典はclaude.ai側」という
  位置づけなので、上記の乖離チェックの考え方が同様に適用される)
- 表面と裏面は同一内容(クイズ化しない、答えを隠す設計は一切しない)
  ← **2026-12-09〜12-23 は試し中で、この決めとは逆**:表 = 型と日本語、裏 = 英文と音声
  (自分で英文を言ってから裏で確かめる。ユーザーの判断 card-4)。12/24 に続けるか戻すかを
  ユーザーに聞く。試しの間に「表と裏が違う」と見て元へ「直さない」こと。
  決めと戻し方は coach/DESIGN.md の「今あるカードの見た目と出し方の改修」

**このローカルコピーについての注記**: チャットへの貼り付け時に文字化け
(UTF-8をLatin-1として誤解釈し、さらに一部バイトが消失)しており、機械的な
検証(「元の単語をUTF-8化→特定バイト範囲だけ除去した結果」が実際の文字化け
文字列と一致するか)でMODEL_ID・DECK_ID・デッキ名・notetype名・コード構造は
確定させたが、`PLACEHOLDER_TOKENS`(ハイライト表示用の文法用語リスト)のうち
1項目だけ確度の低い推測が残っている(ファイル冒頭のNOTEコメント参照)。
影響はカード内の下線・ハイライト表示のみで、notetype・デッキ・データ構造には
影響しない。

### v2への移行: 1文=1フィールド化(2026-08-20)

v1(`Num`/`Content`)は、1つのフィールドに英文と日本語が混在していたため

- フィールド単位でTTSをかけると日本語まで英語音声で読み上げてしまい、
  Contentを正規表現で解析して英文だけ抜き出す**習熟用専用のTTS経路**
  (`tts_core.analyze_shuujuku_sentence_targets` /
  `generate_shuujuku_sentence_tts_for_collection` / `extract_shuujuku_tts_text`)
  を持つ必要があった
- HyperTTS等、フィールド単位で動く一般的なアドオンが使えなかった

という問題があった。そこで「ATSU表現・構文120選 (音読用・TTS対応)」
(MODEL_ID 1901020500001)と同じ**1文=1フィールド**の様式へ作り直した。

- フィールド名の`I1`接頭辞は参照元に合わせてそのまま残してある
  (将来120選デッキとフィールドをコピーし合ったり、HyperTTSのプリセットを
  使い回したりできるようにするため)。参照元は2項目=1カードなので`I2*`を
  持つが、習熟用は1項目=1カードなので持たない。
- 参照元は例文3つまでだが、既存ノートに例文4つのものがあったため
  `I1Ex4EN/JP`を追加してある(テンプレートは`{{#I1Ex4EN}}`の条件分岐なので、
  3つ以下のカードの見た目は参照元と同じ)。上限は
  `build_shuujuku_v1.MAX_EXAMPLES`。
- 参照元に無い`Source`(出典表示、v1の`source-tag`相当)を追加してある。
- **guidの計算方法(`genanki.guid_for('shuujuku', kind, key)`)は変えていない**。
  変えるとAnki側で「既存ノートの更新」ではなく「別ノートの追加」になり、
  ストックの重複判定・再出力時の上書きが壊れるため。
- フィールド名とitem_keyの対応の正典は`build_shuujuku_v1.FIELD_ITEM_KEYS`。
  `card_defs.py`の`seed_default_shuujuku_def_if_missing()`と
  `tools/export_shared_card_defs.py`はここを参照するだけにしてある
  (並びを再掲すると片方だけ古くなるため)。Web版(`docs/lib/shuujuku.js`の
  `buildFieldsReadyItem()`)はPython側の`build_fields_dict()`と同じ値を作る
  ことを`tools/verify_web_parity.mjs`が突き合わせている。

**専用TTS経路は撤去済み**。習熟用ノートも他のノートタイプと同じ
`analyze_targets` / `generate_tts_for_collection`(選んだフィールドを読み上げ、
そのフィールド末尾に`[sound:...]`を追記する)で処理される。②のTTS対象
フィールドの既定値は`AnkiTTSApp._default_tts_fields()`が決め、
`I\d+Ex\d+EN`にマッチするフィールド(=英文)があればそれを全部選ぶ。
`tts_core.parse_shuujuku_content_html()`だけは**旧v1ノートの解析用**として
残してある(下記の移行スクリプトが使う)。

#### 既存ノートの移行(`tools/migrate_shuujuku_notetype.py`)

フィールド構成を変えたapkgを作り直してインポートしても、Ankiのインポータは
新しいguidのノートを「新規」として取り込み、cardsのスケジューリングとrevlogは
復元されない(2026-08-20に120選デッキで確認済み)。そのため移行スクリプトは
**notesテーブルの`mid`/`flds`/`sfld`/`csum`だけを書き換え、cards/revlogには
一切触らない**。ノートIDもカードIDも変わらないので学習履歴は100%残る。

- 実行は`anki`パッケージのある環境で(`AnkiProgramFiles\.venv\Scripts\python.exe`)。
  genankiは使わない(ノートタイプ定義は`docs/shared/card_defs.json`から読む)。
- 既定は下見のみ。`--apply`で実際に書き換える(実行前に`backup/`へ
  コレクションを丸ごと退避する)。Ankiが起動中はロックを検出して何もしない。
- ノートタイプの追加は`col.models.add_dict()`(Ankiのバックエンドは`id=0`を
  要求する)→**直後にSQLで`notetypes`/`fields`/`templates`のidを
  MODEL_IDへ書き換える**、という手順。ここを合わせておかないと、次にこの
  ツールが出力したapkgをインポートしたときに同名の別ノートタイプが増える。
- 2026-08-20に実行済み: 50ノート(うち学習履歴あり15枚・revlog 72件)を移行し、
  Content内の`[sound:...]`126個すべてを対応する`I1ExnEN`へ引き継いだ。
  実行後の同期は**「アップロード」**を選ぶこと(スキーマ変更のため)。
  空になった旧ノートタイプはAnki側に残してある(手動で削除してよい)。

#### 【重要】colテーブルのusnは絶対に触らないこと(2026-08-20の不具合)

移行スクリプトの初版が、スキーマ変更を知らせるつもりで
`update col set scm=?, mod=?, usn=-1` と**colのusnまで-1にしてしまった**。

- notes/cards/revlogの`usn = -1`は「ローカルで変更した、未アップロード」の印。
- **colテーブルのusnは意味がまったく違い、「最後に同期が成功した時点の
  サーバ側USN」**を覚えておく値。

ここを-1にすると「この端末はUSN -1の時点までしか同期していない」状態になり、
以後の同期のたびにサーバが「それより新しい行」=コレクションのほぼ全体を
送り直してくる。片桐の環境では `col.usn = 5` に対して usn がそれより大きい行が
**175,166件**(notes 6,153 / cards 8,399 / revlog 160,614)あり、
「同期が毎回数分かかる。直後にもう一度同期すると速いが、しばらく経つとまた
長くなる」という症状になった。移行前のバックアップでは
`col.usn = 15613` / 行のusn最大 = 15611 で、
**`col.usn >= すべての行のusn`** という関係が保たれていた。

復旧は `tools/repair_sync_usn.py`(下見が既定、`--apply`で実行)。行側のusnを
`col.usn`まで下げて上の関係を戻し、`col.scm`を進めて全同期を要求させる。
**サーバ側にも古いusnの行が残っているのでローカルを直すだけでは再発する**。
必ず「アップロード」でサーバを作り直すこと(2026-08-20 16:58の全同期が効か
なかったのはこのため——あのときアップロードしたファイル自体が、
col.usnだけ小さく行のusnは大きいという不整合を抱えたままだった)。
usnは同期の記帳専用の列で、カードの内容・スケジューリング・復習履歴には
一切関係しない(修復スクリプトはusn以外の全列が変わらないことを検証済み)。

### 重要な制約: この変換は完全自動化できない(AI呼び出しが必須)

DailyConversationのシート行(または直接入力された質問等)から習熟用カードを
作る際は、以下のAIの判断が毎回必要になる。

1. 解説文から、誤りの背景にある文法パターンを抽象化する
   (例: 「三人称単数の否定はdoesn't」→ pattern: "She doesn't 動詞")
2. その文法パターンを使った、元の文とは別の新しい例文を2〜3個その場で考える
   (シートの「類似表現」列をそのまま examples に流用するのは禁止。
   言い換え文であってパターン練習用の例文ではないため)

`build_grammar_dailyconv_v1_final.py`のときのような「実は機械的変換だった」
ケースとは異なり、これは実際にAI呼び出しが必要なため、`gemini_client.py`を
新設してGemini APIに丸投げする設計にした(詳細は`gemini_client.py`の項を参照)。

### 統合後のフロー

```text
DailyConversationタブでの読み込み ─┐
                                    ├→ shuujuku_stock.json(ストック、永続化)
AIに質問タブでの生成 ──────────────┘
                                    ↓
                 習熟用タブ「まとめて出力」
                                    ↓
                 build_shuujuku_v1.build_deck() → 一時.apkg → ①へ自動セット
                                    ↓
                        (以降は②③④⑤、他の入力源と共通)
```

DailyConversation由来のitemの`source_key`は`("dailyconv", シートのID列の値)`、
AIに質問由来は`("chat", 質問文そのもの)`。どちらも`shuujuku_stock.py`の重複防止
キーとして使われ、同じ行・同じ質問から二重に候補が作られることはない。

## 単語カード生成との関係

「単語」タブ(読書中に出会った未学習の英単語をAnkiカード化する機能)は、
2026-07-27にGemini APIを使って統合済み。**習熟用(音読)とは完全に無関係**
(文法パターンの音読練習ではなく単語単体の記憶定着が目的)であり、
`word_stock.py`/`word_stock.json`という専用のストックを使う
(`shuujuku_stock.json`には一切書き込まない。片桐の明示的な指示)。

- notetype: `Vocab (単語 v1)` / MODEL_ID `1907245001123`
  フィールド(8個、この順序): `Word` / `Reading` / `POS` / `Meaning` /
  `Example` / `ExampleJA` / `ExampleBlank` / `Note`
- デッキ: `02.単語・MindTips::単語`(固定、DECK_ID `1785112749312`)
- カードテンプレート2種: 「1. 意味想起(英→日)」「2. 語彙想起(文脈→英単語)」
- 正典ファイル: `build_word_v1.py`。DailyConversation/習熟用と異なり、
  このファイルは「claude.ai側が正典」ではなく、**片桐の実際のAnki上に
  既に存在していたノートタイプを、エクスポートしたapkgから直接読み取って
  複製したもの**(下記「ノートタイプ確認の経緯」参照)。よってズレの心配は
  基本的に無い。
- **2026-07-27追記: 実行時の参照元は`build_word_v1.py`ではなく
  `card_defs.json`(`card_defs.get_def("word")`)に変わった。** `build_word_v1.py`
  自体は、`card_defs.json`が存在しない初回起動時に一度だけ内容をコピーする
  「シード元」としてのみ使われる(`card_defs.seed_default_word_def_if_missing()`、
  `AnkiTTSApp.__init__`から呼ばれる)。以降、`tts_gui.py`の単語タブの出力
  (`on_export_word_stock_clicked`)・プレビュー(`on_open_card_in_browser`の
  `kind == "word"`分岐)はどちらも`card_defs.get_def("word")` +
  `card_def_builder.build_deck_from_def()`経由になっており、**片桐が⚙設定の
  「カード定義」タブでフィールドやテンプレートを編集すると、その内容が
  そのまま次回出力に反映される**(コード変更は不要)。この切り替え時、
  `card_def_builder.build_deck_from_def()`で生成したapkgが
  `build_word_v1.build_deck()`の出力と(model_id・フィールド名・テンプレート・
  CSS・ノートのguid まで)完全一致することを検証済み。

### ノートタイプ確認の経緯(重要な教訓)

片桐から最初に提示されたのは「ANKI Term」という名前の5フィールド
(タイトル/表面/裏面/裏面(例文)/日本語解説)向けの巨大なプロンプトだった。
しかし実際に片桐が「選択中のノート.apkg」としてエクスポートし、
`tts_core.load_collection`で読み込んで中身を確認したところ、
**「ANKI Term」という名前のノートタイプは存在せず**、実際にAnki上で
使われていたのは全く別の`Vocab (単語 v1)`(8フィールド、既にTTS音声タグが
埋め込まれたノートが1件実在)だった。この食い違いを片桐に確認したところ、
`Vocab (単語 v1)`が正しいという回答を得た。

**教訓**: 「既存のノートタイプに合わせて実装してほしい」という依頼を受けた
場合、名称や仕様の伝聞だけを信用せず、可能であれば実際のapkgエクスポートを
読み込んで(`tts_core.load_collection` + `col.models`)フィールド名・
カードテンプレート・CSS・model_id・デッキ名を直接確認すること。
`build_word_v1.py`作成後は、実際に`build_deck()`で生成したapkgを
`tts_core.load_collection`で再度読み込み、元のapkgから抽出した
CSS/テンプレート(qfmt/afmt)/フィールド名と完全一致することを検証してある
(ラウンドトリップ検証。差分があれば`build_word_v1.py`の転記ミス)。

### AI生成プロンプトの設計

`gemini_client.generate_vocab_cards_from_words(pairs, api_key, model)`が、
当初の「ANKI Term」プロンプトのスタイルルール(アスタリスク禁止・
強調は`<b></b>`・半角角括弧禁止・言語分離・`<br>`で改行)を踏襲しつつ、
実際の8フィールド構成に合わせてプロンプトを再設計したもの。`word`フィールドは
AIに生成させず、入力された単語をそのまま使う(表記ゆれ防止のため)。
JSON形式(`_extract_json_array`と同じ抽出方式)で、1件につき
index/reading/pos/meaning/example/example_ja/example_blank/noteの8キーを持つ
オブジェクトの配列を受け取る(2026-08-06にバッチ化。下記
「まとめて生成(バッチ)」参照)。

### ストックの重複の扱い・出力の流れ

`word_stock.py`は`shuujuku_stock.py`と全く同じ設計(2段階の出力フロー、
`path`引数の遅延解決パターン、**重複していても常に追加しハイライト+手動削除で
対応する方式**(2026-07-27変更、詳細は`shuujuku_stock.py`の項を参照)など)を
採用しているが、重複判定キーは単語テキスト(前後空白除去・小文字化)のみを
使う。`card_def_builder.build_guid()`も同じキー生成ロジック
(`genanki.guid_for(card_def["key"], 正規化した値)`。「単語」の場合
`card_def["dedup_key"] == "word"`なので実質`genanki.guid_for('word', 正規化した 単語)`となり、`build_word_v1.build_guid()`と完全に同じ結果になる)を使っており、
同じ単語を複数回生成して出力しても既存ノートの学習履歴を壊さない(重複を
ストックに残す方式に変更しても、guidが同じなのでAnki側では上書き更新される
だけであり問題ない)。

## 新規カードの位置(cards.due)の採番(2026-08-20追加)

Ankiの新規カードは「位置」(`cards.due`)の順に出題される。このソフトが
出力する.apkgにはその値を書き込んでいるが、**2026-08-20より前は出力の
たびに0から振り直していた**:

| カード種別 | 旧 due | 問題 |
| --- | --- | --- |
| word | 指定なし(genankiの既定値0) | 全ノートが同じ位置 |
| grammar_multi | `enumerate(items)`の0始まり | バッチごとに0から重複 |
| daily | `enumerate(rows)`の0始まり | バッチごとに0から重複 |
| shuujuku | `due=idx`(Numフィールドと同じ) | 問題なし(既に続き番号) |

### 何が起きていたか(片桐からの報告)

「1つの質問から作った3問が、まとまって出題されずに他の生成カードと同じ
出題形式でまとまって出てしまう」。原因は2つあった。

1. **Anki側のデッキ設定**「新規カードの並び順」が既定の
   `カードの種類、その後集めた順`だと、集めた新規カードを**テンプレート番号順に
   並べ替える**。dueをどう振ってもこの設定のままでは形式ごとにまとまる。
   → `集めた順番`(protobufの`new_card_sort_order = NO_SORT`)へ変更が必要。
2. **位置の重複**。上記のとおり出力のたびに0から振り直していたため、別々の
   バッチのカードが同じ位置に居座り、その番号のカード同士が交互に出題された。

実測(Anki 25.09.4のスケジューラを直接動かして確認)では、位置がノートを
またいで重複していなければ、**1ノート1番号(兄弟カードが同じ位置)でも
ブロックは保たれる**。必要な条件は「ノート間で位置が重複しないこと」だけ。

### 対応

`due_counter.py`(Web版は`docs/lib/dueCounter.js`)がカード種別ごとに
「次の開始番号」を永続化し、`due = 開始番号 + itemsの並び順`で採番する。
番号を進めるのは**apkgの出力が実際に成功した後だけ**(`mark_exported`と
同じ2段階設計。失敗したバッチで番号を消費すると、Anki側に存在しない番号が
飛んでしまうため)。

- 共有定義の`due_scheme`は`{"type": "sequence"}`
  (`tools/export_shared_card_defs.py`が書き出す)。旧`index`/`fixed_zero`は
  後方互換のため`apkg.js`/`dueFor()`に残してあるが、どの定義も使っていない。
- Python側の既定`start_num`とJS側の既定`startDue`は**どちらも1**にすること。
  ズレると同じitemsから別のdueのapkgが出てしまう。
  `tools/verify_web_parity.mjs`は`PARITY_START_DUE = 500`(1以外の値)で
  両者を突き合わせ、採番式そのものの一致を固定している。
- 単体テスト: `tools/test_due_counter.mjs`(Web版) / `test_due_counter.py`
  (デスクトップ版)。`npm test`に含めてある。

### 【重要】Ankiコレクション側とは同期しない

この番号はローカルのカウンタでしかなく、Ankiの実際の位置を見ていない。
**初回、およびAnki側で位置を振り直した後は、⚙設定「新規カードの位置」タブ
(Web版は設定画面の同じ項目)へ手で入れ直すこと**。入れるべき値は

```text
<Ankiのvenv>/python.exe tools/fix_anki_new_order.py "<collection.anki2>" --deck "02.単語・MindTips" --show
```

の「次の開始番号」列。このコマンドはAnki起動中でも実行できる(WALごと一時
コピーして読むため)。「位置衝突」列が0でなければ、その分のノートが交互に
出題される状態なので`--append`等で直す。

なお、Ankiの「忘れる」でカードを新規に戻すと位置が
「元の位置を復元」ONなら作成当時の古い値、OFFならコレクション共通の
`nextPos`(片桐の環境では999948〜)になり、いずれもデッキの連番から外れる。
その場合も`--show`で確認して入れ直す。

## Grammar Multiカード生成との関係(2026-07-27追加)

「AIに質問」タブの出力先。**習熟用(音読・ATSU方式)とは目的が異なる**
(習熟用は文法パターンの音読による習熟、Grammar Multiは選択問題・誤り訂正
問題・記述式問題による「知識を深める」ための出題)。以前は「AIに質問」の
回答も習熟用ストックに追加していたが、「習熟用タブに飛ぶ内容と同じで
ダブっている」との指摘を受け出力先を分離した。

- notetype: `Grammar Multi (文法・複数出題形式)` / MODEL_ID `1907250010123`
  フィールド(8個、この順序): `Pattern` / `Question` / `Choices` / `Answer` /
  `Example` / `ExampleJA` / `Why` / `WhyNot`
- デッキ: `02.単語・MindTips::文法・用法`(固定、DECK_ID `1907231458999`)
- カードテンプレートは**「1. 判断問題」の1つのみ**(片桐が既にAnki GUI側で
  テンプレート2〜4「セルフチェック/理由想起/例文穴埋め」を削除済みのため。
  以後、正典ファイルもテンプレート1つのみを定義する)
  ← **この記述は古い**。実際には4本残っていたので2026-08-21に4本へ戻し、
  2026-10-07にカード3を廃止して、現在は**3本**(1. 判断問題 / 2. セルフチェック /
  4. 例文穴埋め)。下記「カード3の廃止と意味・本質問題」を参照
- 正典ファイル: `build_grammar_multi_v1_updated.py`(claude.aiプロジェクト
  「●ANKI出力」側からの2026-07-27時点のコピー。`build_grammar_dailyconv_v1_ final.py`/`build_shuujuku_v1.py`と同じ「正典は別環境」パターン)。
  CSS・カードテンプレートHTML・`choice()`/`whynot_item()`/`core()`/
  `example_en()`/`example_ja()`ヘルパー関数は記憶から再構築せずこのファイルの
  定義をそのままインポートして使うこと。
  **このファイルはModel定義・CSS・ヘルパー関数のみを提供し、Deck/Noteの
  組み立て(genanki.Deck/genanki.Noteの生成)は呼び出し側の責務**(ファイル末尾に
  「notes_data はこのファイルを流用する各バッチスクリプト側で定義し…」と
  明記されている)。DECK_ID/DECK_NAMEもこのファイル自体には含まれておらず、
  claude.aiプロジェクトのメモリー記録から補った値を`grammar_multi_builder.py`
  側で持つ。

### カード生成ルール(1ノート=1カード、独立ノート3枚が基本)

- 1つの質問から複数の練習問題を作る場合も「1ノートから複数カードを生成する
  方式」は禁止。必ず独立したノートを複数(既定3枚)作成する。
- 3枚は出題形式を分散させる(選択問題/誤り訂正問題/記述式・書き換え問題が
  基本、状況に応じて空所補充等に入れ替えてもよいが3問とも同じ形式にはしない)。
- `Pattern`フィールドには出題形式のラベルのみ(例: 選択問題、誤り訂正問題)。
  文法項目名や正解のヒントになる語は絶対に入れない。`Question`本文も、
  選択肢が出る前に正解を示唆・特定できる書き方をしない。
- 完全な日本語→英語の全文翻訳問題は禁止(パラフレーズのリスクがあるため)。
  多肢選択の穴埋め・誤り訂正形式を優先する。

### 実装

- `gemini_client.generate_grammar_multi_items_from_question(question, api_key, model)`: 1回のGemini呼び出しで、上記ルールに従った3ノート分のJSON配列を
  生成させ(`_GRAMMAR_MULTI_PROMPT`、構造化出力ではなく他のgemini_client
  関数と同じ「プロンプトでJSON指示+```json フェンス除去」方式)、
  `choices`/`whynot`/`examples`は`build_grammar_multi_v1_updated`の
  `choice()`/`whynot_item()`/`example_en()`/`example_ja()`でHTML化してから
  item dictに詰める。各itemは`topic_key`(質問文を正規化したもの)・
  `note_index`(0始まりの通し番号)・`batch_key`(この1回の生成を識別する値、
  2026-08-29追加)・`source_key`
  (`("chat_grammar", f"{topic_key}::{note_index}::{batch_key}")`)を持つ
  (`Pattern`フィールドは出題形式ラベルに過ぎず内容の識別に使えないため、
  `shuujuku_stock.py`のようなpattern類似度による重複検出はここでは行わない。
  詳細は`grammar_multi_stock.py`の項を参照)。
- `grammar_multi_stock.py`: word_stock.py/shuujuku_stock.pyと全く同じ設計
  (2段階の出力フロー、`path`引数の遅延解決パターン、重複していても常に追加し
  ハイライト+手動削除で対応する方式)。重複判定キーは
  `topic_key::note_index[::batch_key]`。
- `grammar_multi_builder.py`: `build_grammar_multi_v1_updated.GRAMMAR_MODEL`と
  DECK_ID/DECK_NAMEから`genanki.Deck`を組み立てる橋渡し役
  (`deck_builder.py`/`build_shuujuku_v1.build_deck()`と同じ位置づけ)。
  guidは`genanki.guid_for("grammar-multi-v1", topic_key, str(note_index))`
  (`batch_key`があればその後ろに足す。下記「同じ質問を投げ直すと、後から
  生成した問題が取り込まれなかった件」を参照)。
  `due`は`start_num + itemsのリスト順`。**2026-08-20より前は0始まりの
  インデックスをそのまま使っていた**が、出力のたびに0から振り直されるため
  別バッチのカードとAnki側で位置が衝突していた(詳細は下記「新規カードの位置
  (cards.due)の採番」)。開始番号は`due_counter.get_next_due("grammar_multi")`
  が払い出し、出力成功時に件数分だけ進む。
- `tts_gui.py`の「AIに質問」タブ: `on_ai_ask_clicked`→
  `gemini_client.generate_grammar_multi_items_from_question`→
  `grammar_multi_stock.add_pending_items`。「まとめてGrammar Multiとして
  出力」(`on_export_grammar_multi_stock_clicked`)は単語/習熟用タブの
  「まとめて出力」と同じ2段階設計(`self._pending_grammar_multi_stock_items`
  に`(apkg_path, items)`を保持し、`run_generate`が④のapkg出力に成功して
  初めて`mark_exported`を呼ぶ。apkg_pathの完全一致チェックも同様)。
- **Questionフィールドの改行位置検出に連番ラベル「(1)」「(2)」を追加
  (2026-07-29修正)**: `_format_question_html`(`gemini_client.py`)/
  `formatQuestionHtml`(`docs/lib/gemini.js`)は、日本語の指示文と英文の間・
  英文が複数文にわたる場合の文と文の間に`<br>`を挿入する処理だが、
  次の断片の先頭が引用符または英大文字であることしか境界として認識して
  いなかった。「記述式・書き換え問題」でGeminiが引用符を使わず
  「(1) Good lighting helps. (2) It makes the room look spacious.」の
  ように連番ラベルだけで複数文を並べて返すケースがあり、この形式だと
  日本語指示文・(1)・(2)がすべて改行なしの1段落として出力されてしまう
  不具合が実機で報告された。`_SENTENCE_BOUNDARY_LOOKAHEAD`(Python)/
  `SENTENCE_BOUNDARY_LOOKAHEAD`(JS)という共通の先読みパターンに切り出し、
  引用符・英大文字に加えて`\(\d+\)`(半角括弧+数字+半角括弧)も境界として
  マッチするよう両実装に追加した。`tools/verify_grammar_multi_parity.mjs`
  の記述式・書き換え問題フィクスチャに、この実例をそのまま追加してPython版・
  Web版の一致を固定してある。
- **Questionフィールドが全文英語になり改行も入らない不具合(2026-07-29修正)**:
  片桐から「問題文の改行が入らない、指示文まで含めてすべて英文になっている」
  との報告。原因は`_format_question_html`/`formatQuestionHtml`側ではなく
  `docs/shared/grammar_multi_prompt.txt`(Python/Web共有プロンプト)側にあった
  ——questionフィールドを「日本語の指示文+英語の対象文」の2部構成にする
  という前提を、規則として明文化しておらず、JSON出力例のquestion値も
  すべて`"..."`のプレースホルダーのままで具体例を示していなかったため、
  Geminiが指示文まで含めて英語だけで書いてしまうことがあった(指示文が
  日本語の句読点「。」を含まなければ、`_JA_EN_BOUNDARY_RE`が改行位置を
  検出できないのは仕様どおりで、後処理ロジック自体にバグは無い)。
  対応として、新規ルール(「questionフィールドは日本語の指示文+単一引用符
  `'...'`で囲んだ英語の対象文の2部構成にすること、質問文全体を英語だけで
  書くのは禁止」)を追加し、JSON出力例の3問すべてのquestion値を
  (`_JA_EN_BOUNDARY_RE`/`_EN_SENTENCE_BREAK_RE`が実際に改行できる)
  具体的な日本語+英語混在の例文に置き換えた。後処理ロジックのコード変更は
  無し(プロンプトのみの修正)。共有ファイルのため、この修正はデスクトップ版・
  Web版の両方に自動的に効く。プロンプト内容の変更のみで`_format_question_html`
  等の入出力契約に変更は無いため、`npm test`(6本)は無変更で通過する
  (`verify_grammar_multi_parity.mjs`は固定の生JSONで後処理だけを検証して
  いるため、プロンプトの文面自体はテスト対象外。実際にGeminiがこの新しい
  指示に従って改善された出力を返すかは実機での確認が必要)。

### 同じ質問を投げ直すと、後から生成した問題が取り込まれなかった件(2026-08-29)

片桐から**「中身が違うはずなのに重複扱いになってしまう」**と報告を受けた
(「AIに質問」タブの一覧で4件が⚠重複になっていた)。調査した結果、
**警告は正しく、その裏でカードが黙って捨てられていた**。

同期シート(`_AppSync`)の実データで確認したところ、原因は
**まったく同じ質問を2回投げていた**ことだった:

| 生成時刻(JST) | Geminiが返した問題数 |
| --- | --- |
| 10:44 | 2問(選択・誤り訂正) |
| 12:17 | 3問(選択・誤り訂正・記述式) |

重複キーもguidも`質問文 + 問題番号`から決まるため、`Q::0`と`Q::1`が2回ずつ
現れて4件がフラグされ、12:17の`Q::2`(記述式)だけ単独なのでフラグされて
いなかった——報告された画面と完全に一致する。

**本当の問題はguidの衝突のほう**。空のコレクションへ順に取り込む実験で、
次のことを確認した:

```text
① 10:44分のapkgを取り込む  → ノート1件(10:44の内容)
② 12:17分のapkgを取り込む  → ノート1件のまま。中身も10:44のまま
```

つまり**後から生成した問題は、既存ノートと同じguidと判定されて取り込まれず、
エラーも出ずに捨てられていた**(同一apkg内に両方を入れた場合は2件とも残る
ので、「別々に出力して取り込む」という通常の使い方でだけ起きる)。

**なぜこうなっていたか**: guidを「質問文+問題番号」にしたのは*同じ質問を
投げ直しても重複カードを作らない*ためだった。しかしGeminiは毎回**違う問題**を
生成するので、その前提が成り立っていなかった——「同じもの」ではなく
「違うものが同じ番地に来る」状態になっていた。

**対策**: itemに`batch_key`(生成1回ぶんを識別する値。Python版は
`uuid.uuid4().hex[:12]`、Web版は`crypto.randomUUID()`ベース)を持たせ、
guidの末尾に足す。

- **`batch_key`は値が入っているときだけ足す**(`grammar_multi_builder.build_guid`
  / `docs/lib/guid.js`の`guidByCompoundKeys`)。空・未設定なら足さないので、
  **このキーを持たない既存itemのguidは1ビットも変わらない**。
  `genanki.guid_for`は要素を`__`で連結するため、無条件に足すと`…__0`と
  `…__0__`が別のハッシュになり、既存ノートの更新ではなく新規追加になって
  Anki側で重複が量産される。**この条件はPython版とWeb版で必ず揃えること。**
- 共有定義では`guid_scheme.optional_item_keys`という新しい項目で表す
  (`item_keys`と違い、空の要素は計算に含めない)。カード種別ごとの分岐を
  JS側に持ち込まない、という既存の方針どおり。
- `grammar_multi_stock._item_key()`と`app.js`の`aiAskDuplicateIndices()`も
  同じ条件で足す。**キーの形を無条件に変えると、既に記録済みの
  `exported_keys`と一致せず、出力済みの候補が未出力として復活する。**
- `batch_key`はitemに保存され、以後変わらない(guidの安定性がこれに依存する
  ので、**あとから振り直さないこと**)。同期のバックアップ復元がidを振り直す
  のとは別物なので、`id`を流用してはいけない。

**Ankiコレクションの移行は不要**(既存ノートのguidが変わらないため)。
報告時点の5件はすべて未出力でAnkiにも入っていなかったので、実害は出て
いない(10:44の2件を手で削除して整理した)。

**回帰テスト**: `verify_web_parity.mjs`のgrammar_multiフィクスチャに、
`topic_key`と`note_index`が1件目とまったく同じで`batch_key`だけ違うitemを
足してある。上の2件は`batch_key`を持たないので、**1回の実行で
「従来どおりの3要素guid」と「batch_key入りの4要素guid」の両方**をPython版と
突き合わせる。`verify_grammar_multi_parity.mjs`は固定の`batch_key`を両側へ
渡して照合する(値そのものは実行環境ごとに独立採番されるため、テストからは
固定値を渡さないと突き合わせられない)。

## 一括出力タブ(2026-08-20追加)

各タブに溜まっている未出力の候補を、**1回の操作で1つのapkgにまとめて**出力する
ためのタブ(`_source_tab_labels`の`"bulk"`)。個々のタブの「まとめてノート一覧に
出力」を順番に押していく手間を省くためのもので、②③④の流れと出力済みマークの
付き方は各タブから出力した場合とまったく同じ。

- **集める対象**: 各ストックの未出力候補から、`find_duplicate_pending_indices()`が
  重複として返すインデックスを除いたもの。**重複クラスタは片方だけ残さず丸ごと
  対象外にする**(どちらを残すべきかはソフトには判断できず、勝手に選ぶと意図
  しない方が出力されるため)。各タブの一覧で琥珀色にハイライトされているものと
  完全に同じ集合なので、そのタブで削除して整理してから一括出力すればよい。
  除外した件数はタブ上部の要約に出す。
- **DailyConversation**: 候補の実体がローカルのストックではなくスプレッドシート
  なので、チェックボックスで含める/含めないを選べる。設定不足・読み込み失敗の
  場合はそこだけ飛ばして他のタブぶんは出力する(全部が道連れにならないように)。
  カテゴリ「誤りなし」・ID重複の除外は従来どおり`deck_builder`側で行われる。
- **デッキの組み立て**: 各タブと同じビルダー(`build_shuujuku_v1.build_deck` /
  `grammar_multi_builder.build_deck` / `card_def_builder.build_deck_from_def` /
  `deck_builder.build_deck_and_row_map`)をそのまま呼び、
  `card_def_builder.write_decks_to_apkg()`(= `genanki.Package`)で1ファイルに
  まとめる。**デッキはタブごとに分かれたまま**なので、Anki側では今までどおり
  別々のデッキに入る。Numやcards.dueの採番も各タブ単独のときと同じ。
- **出力済みマーク**: `_pending_word_stock_items`等の4系統すべてに同じapkgパスを
  記録しておく。`run_generate`の完了処理は元々この4系統を独立に見ているので、
  そのまま流用できる(④が成功した時点で各ストックがまとめて出力済みになる)。
- **タブの状態**: `pending_decks/bulk.apkg` +
  `tab_notes_state.PERSISTED_TAB_KEYS`の`"bulk"`。他のタブとまったく同じ扱い。

Web版にも同じタブがある(下記「Web版の一括出力タブ」を参照)。

### ④のTTS生成が複数ノートタイプに対応した(2026-08-20)

一括出力のapkgには3〜4種類のノートタイプが入るため、`run_generate`は
**ノートタイプごとにループする**ようになった(単独タブの場合はこのリストが
1件になるだけで、処理内容は従来と同じ)。

- 対象ノートタイプ: `_tts_target_notetypes()`。一括出力タブならノートを持つ
  ノートタイプすべて、それ以外は②で選択されている1つだけ。
- TTS対象フィールド: `_tts_field_indices_for()`。一括出力タブでは②の選択を
  使わず、ノートタイプごとに`_default_tts_fields()`の既定値を使う
  (②のUIは1ノートタイプぶんしか持てないため)。この挙動は②に注意書き
  (`bulk_tts_hint_label`)で明示している。
- プログレスバーはapkg全体で1本(ノートタイプごとに0へ戻らないよう、
  それまでの件数を足した位置を表示する)。
- スプレッドシートへの書き戻し対象は、全ノートタイプぶんの処理済みペアを
  足し合わせた`processed_pairs`から求める。

### Web版の一括出力タブ(2026-08-21追加)

デスクトップ版と同じ考え方でWeb版(`docs/`)にも用意した。違いは実装上の
制約から来る次の2点だけ。

- **DailyConversationはシートを読みに行かない**。デスクトップ版は一括出力の
  中でシートを読むが、Web版はGoogleログイン(OAuth)が絡むため、ネットワーク
  アクセスと再ログインを一括出力の副作用にしたくない。DailyConversationタブの
  ②で読み込み済みの行(`dailyPendingRows`)だけを対象にする。
- **シートの「Anki出力済み」列へのマークも行わない**(ローカルの出力済みIDは
  `dailyconv.addExportedIds()`で記録する)。必要ならDailyConversationタブから。

複数種別を1つのapkgにまとめるのは`docs/lib/apkg.js`の
`buildApkg({groups: [{cardDef, items, startDue}, ...]})`。従来の
単体指定(`cardDef`/`items`/`startDue`)は「1件だけのgroups」として正規化される
ので、既存の呼び出し側と`tools/verify_web_parity.mjs`は無変更のまま通る。
ノートIDは**種別をまたいで通し番号**にすること(種別ごとに振り直すと衝突する)。

回帰テストは`tools/test_web_ui.mjs`の[19](buildApkgを直接呼び、2デッキ・
2ノートタイプ・3カードが1つのapkgに入ることを確認)と[20](タブのUIと
書き出し、出力後にストックと内訳が更新されること)。

### Web版の設定画面の見やすさ(2026-08-21)

デスクトップ版と同じ指摘への対応。Web版は元から`<h3>`+`<hr>`でグループ分け
されていたが、(a)先頭2グループ(Gemini APIキー/モデル、TTS音声)に見出しが
無く、(b)`h3`が本文と同じ大きさ・色で切れ目に見えなかった。

- 不足していた見出しを追加(`Gemini APIキーとモデル` / `TTS音声(Cloud
  Text-to-Speech)`)。
- `#settings h3`をアクセント色+太字にし、上に余白と区切り線を置いた
  (`docs/style.css`)。`#settings .hint`は左に余白を入れて一段下げ、直前の
  項目にぶら下がって見えるようにした。**説明文の中身は減らしていない**。

## ⚙設定ダイアログの見た目(2026-08-20整理)

「設定内の文字が全体的に多く、どこの項目がどこまで続いているのか分かりづらい」
という指摘への対応。**説明文の中身は減らさず、見た目の優先度だけを下げて
区切りを入れる**方針にしてある。

- `_settings_section(parent, row, title)`: グループの見出し(太字・アクセント色)
  + 区切り線を置き、次に使うrowを返す。
- `_settings_hint(parent, row, text)`: 補足説明を1段小さく・淡色・字下げして
  置き、次に使うrowを返す。それまで設定項目と同じ見た目で並んでいた説明文を
  すべてこちらに移した。
- 色とフォントはテーマ連動。style名(`SettingsSection.TLabel` /
  `SettingsHint.TLabel`)だけ定数で持ち、実際の値は`_style_settings_labels()`が
  設定する(`_style_text_widgets()`から呼ばれる)。
- 各タブの行番号は`row`変数を進めながら振ること。項目を足すたびに以降の行番号を
  振り直す必要が無いようにするため(以前は数値リテラル直書きだった)。
- あわせて`_style_text_widgets()`の呼び出しを`_build_settings_dialog()`の
  **後**に移し、設定ダイアログ内のtk.Text/tk.Listbox(カード定義タブの編集欄・
  定義一覧)と各タブのストック一覧もダークモードに追従するようにした
  (それまでこれらだけ白いまま残っていた)。

## カード定義エディタ(⚙設定「カード定義」タブ)

2026-07-27に「各タブが出力するカードタイプ・フィールド情報を、コード編集
無しに直接編集・作成したい」との要望を受けて追加。当初は「単語」タブのみを
対象にしていたが、同日中に「既存のタブに使用されるカードタイプを設定内で
網羅してほしい」との追加要望を受け、DailyConversation・習熟用の定義も
一覧に載せるよう拡張した。ただし**実際に編集して出力に反映できるのは
「単語」のみ**で、DailyConversation・習熟用は`"editable": False`を持つ
**参照専用**の定義として登録してある(単純なフィールド値の詰め替えでは
ない複雑な独自レンダリングロジックを持つため、この汎用ビルダー
(`card_def_builder.py`)経由の出力にはまだ移行していない。詳細は
`card_defs.py`のdocstring参照)。

- **一覧**(`self.carddef_listbox`): `card_defs.list_defs()`をkey順に表示
  (`refresh_carddef_listbox`)。選択すると`on_carddef_selected`→
  `_load_carddef_into_form`でフォームに反映される。起動時に
  `seed_default_word_def_if_missing`/`seed_default_daily_def_if_missing`/
  `seed_default_shuujuku_def_if_missing`(いずれも`AnkiTTSApp.__init__`から
  呼ばれる)が、未登録の定義があればそれぞれの`build_*.py`から一度だけ
  自動シードする。
- **参照専用(`editable: False`)の扱い**(2026-07-27追加): DailyConversation・
  習熟用の定義を選択すると、キー欄の下に赤字の警告
  (`self.carddef_readonly_warning`。「編集して保存しても、このタブの実際の
  出力には反映されません」)が表示され、「保存」ボタン(`self.carddef_save_btn`)
  も無効化される(`_load_carddef_into_form`)。`on_carddef_save_clicked`側にも
  `self._carddef_current_editable`が`False`なら保存を拒否する二重チェックを
  入れてある(ボタン無効化を過信しない防御的な実装)。新規作成・apkg読み込みで
  作った定義は既定で`editable: True`。
- **使用タブの明示**(2026-07-27追加): 「このカードタイプがどのタブの機能に
  属するか分かりにくい」という指摘への対応。一覧の各行に`[○○タブ]`または
  `[未接続]`を付記するほか(`refresh_carddef_listbox`)、フォーム上部のキー欄
  直下にも`self.carddef_tab_usage_label`で同じ内容を表示する
  (`_tab_usage_text_for_key`。`card_def["key"]`が`self._source_tab_labels`の
  キーと一致するかどうかで判定する単純なルックアップ)。
- **フィールド編集**(`self.carddef_fields_text`): 1行1フィールドを
  「Ankiフィールド名 = 内部項目名」というテキスト形式で編集する(Treeview等の
  複雑な行編集UIを避け、テキストのparse/joinだけで済ませる設計)。内部項目名は
  AIが生成するitem dictのキー名(例: 単語なら`word`/`reading`/`pos`...)と
  一致させる必要がある。
- **テンプレート編集**: 1つのノートタイプが複数カードテンプレートを持てる
  (「単語」は2つ)ため、`self.carddef_template_combo`で選択中のテンプレートだけ
  を`self.carddef_template_name_var`/`carddef_qfmt_text`/`carddef_afmt_text`に
  表示する方式。テンプレート切り替え時は必ず`_save_current_template_widgets_ to_memory()`で編集中の内容を`self._carddef_templates`(メモリ上のリスト)へ
  退避してから次のテンプレートを読み込む(でないと切り替えた瞬間に編集内容が
  失われる)。「保存」を押すまでは`card_defs.json`には書き込まれない。
- **「apkgから読み込む...」**(`on_carddef_import_apkg_clicked`): 片桐が
  「単語」ノートタイプ確認時に手動で行った作業(apkgをエクスポート→
  `tts_core.load_collection`で読み込み→フィールド/テンプレート/CSS/デッキ名を
  直接確認)をGUIから直接できるようにしたもの。実際にノートが存在する
  ノートタイプだけを候補にする(Anki標準の`Basic`/`Cloze`等は apkg に自動的に
  同梱されるが対象外にするため)。候補が複数ある場合は`_ask_pick_from_list`
  (簡易モーダル)で選ばせる。フィールドの内部項目名は、同じキーの既存定義が
  あればそれを引き継ぎ、無ければAnkiフィールド名からキャメルケース→
  スネークケースへの機械的変換で仮の値を入れる(片桐が手直しする前提)。
- **新規作成**(`on_carddef_new_clicked`): `tkinter.simpledialog.askstring`で
  キー名だけ聞き、空のテンプレート1枚を持つ雛形をフォームに読み込む。
  model_id/deck_idは`_generate_new_ids()`(現在時刻ミリ秒ベース)で自動採番。
- キー(`self.carddef_key_var`)は常に読み取り専用Entry。既存の定義のキーを
  誤って書き換えて他のタブとの対応が壊れる事故を防ぐため、キーの変更は
  「新規作成」または「apkgから読み込む」経由でのみ行える。
- **テスト時の注意**: `on_carddef_save_clicked`/`on_carddef_new_clicked`等は
  内部で`messagebox.showinfo`等を呼ぶため、他のGUIテストと同様
  `tts_gui.messagebox.*`を事前にモックすること(`test_carddef_editor.py`参照)。
  また`card_defs.DEFS_PATH`も`tts_core.CONFIG_PATH`等と同じく、テスト実行前に
  一時ファイルへ差し替えること(実`card_defs.json`を汚さないため)。

## 実行環境について

- Pythonは `C:\Python314\python.exe`(3.14)を使用。`anki` / `sv-ttk` などは
  `AppData\Roaming\Python\Python314\site-packages` にユーザー単位でインストール
  されている。
- Claude Codeがサンドボックス環境でこのコードを検証する場合、`tkinter` が
  使えない(display無し)ことがある。GUIの目視確認は片桐の実機で行う前提とし、
  Claude Code側では構文チェックや `tts_core.py` の純粋関数のテストに留める。
  (2026-07-24追記: この環境ではtkinterが実際に使え、実ウィンドウでの
  自動テストが可能だった。使えるかどうかは環境依存なので、まず軽く
  `tk.Tk()`を試してから判断すること。)
- **GUIを自動テストする際は、`messagebox.showinfo`/`askyesno`等を必ずモックすること**。
  `on_fetch_from_sheet_clicked`のワーカースレッド経由なら実アプリでは問題ないが、
  `_generate_shuujuku_candidates_from_rows`や`on_export_shuujuku_stock_clicked`
  のような、内部でmessageboxを呼ぶ関数をテストコードから**直接同期呼び出し**すると、
  本物のダイアログが表示されて誰も操作しないため無期限にハングする
  (2026-07-24に実際に踏んだ)。`tts_gui.messagebox.showinfo = lambda *a, **k: None`
  のように上書きしてから呼ぶこと。

## 過去の経緯・注意点(TTS音声関連)

- `[sound:...]` タグを付ける対象は、**その文脈で読み上げるべき1文だけ**に限定する。
  例文+追加解説+和訳をまとめて1フィールドに書き、音声もそこに1つ、という
  作り方は過去に「解説文まで読み上げられる」問題を起こしたため禁止。
- Anki側のレンダリングエンジンは `[sound:]` タグをCSS/JSより先に処理するため、
  CSSで答えを隠していても音声で答えが漏れることがある(表示層での対策は不可)。
  音声が入るフィールドと、隠したい答えが入るフィールドは物理的に分離すること。
  - **2026-08-21: このルールに違反していた箇所を実際に見つけて直した**。
    Grammar Multiの「4. 例文穴埋め」は、表で `{{Example}}` を `.masked` 付きで
    出し、CSSで `<b>` を透明にして空所に見せていたが、**音声タグも同じ
    Example フィールドに入る**ため、隠した語が音声で丸聞こえだった
    (片桐のコレクションで41ノートが該当。実レンダリングで、表の
    `question_av_tags` に音声が1件、透明化される語が `['were','would',…]` と
    確認)。対策は下の「例文穴埋めの作り直し」を参照。

### 「4. 例文穴埋め」の作り直しと、テンプレート構成の統一(2026-08-21)

片桐から「別件も修正したい」との指示を受けての対応。実データを調べたところ、
このテンプレートは**2つの向きに壊れていた**:

| 経路 | ノート数 | 症状 |
| --- | --- | --- |
| 旧AwesomeTTS/HyperTTS製 | 41 | `<b>` があるので語は透明になるが、同じフィールドの音声が答えを読み上げる |
| 本ツール製 | 90 | Example に `<b>` が**1つも無い**ため穴が開かず、表に完全な例文と音声がそのまま出る |

さらに、テンプレート3・4にあった
`<div id="qb-source" style="display:none">{{Question}}</div>` + JSのヒント抽出は、
目印 `<b>状況:</b>` が**本ツール製ノートに1件も無い**(0/90。旧アドオン製は
62/65)ため常に空振りし、`blank-hint` は常に空だった。Questionフィールド全体を
非表示でDOMに置くのは、②でQuestionを読み上げ対象に選んだときに
「画面に無いのに読まれる」事故のもとでもある。

**採った対策(片桐の判断)**:

1. **`ExampleBlank` フィールドを末尾に追加**(音声タグを持たない穴あき版)。
   「4. 例文穴埋め」の表はこれだけを出し、完全版の `{{Example}}` と音声は
   **裏にだけ**置く。単語ノートタイプが既に採っている `ExampleBlank` 方式と
   同じ考え方で、隠したい答えと音声を物理的に分離した。
   - `req` は `all[ExampleBlank]` になるので、**穴あき版が無いノートでは
     4枚目のカードがそもそも作られない**(穴が開かないのに出題する事故を
     構造的に防ぐ)。
   - 生成は `example_blank()`。Geminiに例文中の学習対象語を `<b>` で囲ませ
     (共有プロンプトの規則7)、`<b>…</b>` を `<span class="blank">____</span>`
     へ置き換える。`<b>` が1つも無ければ**空文字を返す**。
   - **フィールドは必ず末尾に足すこと**。途中に挿入すると既存ノートの
     フィールド順がずれ、中身が別のフィールドへ移動してしまう。
2. **`qb-source` + JS のヒント抽出を撤去**。穴埋めの表は
   `{{ExampleBlank}}` + `{{ExampleJA}}`(日本語訳が事実上のヒントになる)で
   完結するので、専用のヒントフィールドは足していない。
3. **裏は `{{FrontSide}}` を使う**。旧afmtは `{{Example}}` を2箇所に出して
   いたため、**同じ音声が裏で2回鳴っていた**(`answer_av_tags` に同じファイルが
   2件)。`{{FrontSide}}` はAnkiが `[sound:]` を取り除くので二重再生しない。
4. **テンプレート構成を実態(4本)に統一**。このファイルには長らく
   「片桐がGUIでテンプレート2〜4を削除したので1本だけ」と書いてあったが、
   **実際のコレクションには4つとも残っていた**。その食い違いのせいで、
   2026-08-20〜21に作った24ノートは1枚しか生えず、それ以前の131ノートは
   4枚、という不揃いな状態だった(カード2〜4はノート作成の最大22.3日後に
   後から生成されていた)。`build_grammar_multi_v1_updated.py` に4本とも
   定義し直した。

**!! 新しいapkgを取り込む前に、必ず移行を先に済ませること !!**
ツールが出力するノートタイプは9フィールドになった。**移行していない
コレクション(8フィールド)に新しいapkgを取り込むと、Ankiは同じ名前で別IDの
ノートタイプ「Grammar Multi (文法・複数出題形式)+」を作ってしまう**
(2026-08-21に実データのコピーで確認: 元の155ノートは旧ノートタイプに残り、
新しい1ノートだけが「+」側へ入った)。移行を先に済ませてから取り込めば
ノートタイプは1つのまま(同コピーで 155→156 ノート、id は不変を確認済み)。

**既存コレクションの移行**: `tools/migrate_grammar_multi_blank.py`。
`migrate_shuujuku_notetype.py` と同じ方針で、notes と notetype 定義だけを
変更し cards/revlog は直接触らない(ノートID・カードIDが変わらないので
間隔・FSRSの状態・復習履歴はそのまま残る)。既定は下見で、`--apply` で実行。
Anki起動中は何もせず終了し、実行前に backup/ へ自動退避する。
実行後は**同期で必ず「アップロード」を選ぶこと**(フィールド追加=スキーマ変更)。

片桐のコレクションでの下見結果(2026-08-21):

```
ノート数: 155
  ExampleBlank を埋める        : 61 件   (Example に <b> があるもの)
  <b> が無く穴あき版を作れない  : 94 件
  → 空カードになる「4. 例文穴埋め」: 70 枚(失われる復習履歴 0 回)
```

空カードは**放置すると復習時に「The front of this card is blank.」として
出題されてしまう**ので、[ツール]→[空のカードを削除] で消すこと。
上記のとおりこの70枚に復習履歴は付いていないため、削除しても失うものは無い。

**回帰テスト**: `tools/test_web_ui.mjs` の [10] で、テンプレートごとの
カード枚数(`expectedOrdCounts`)を固定した——「穴あき版が無いノートには
穴埋めカードが生えない」ことがこれで守られる(期待値は2026-08-29の
カード2・3の作り直しで `{0:3, 1:1, 2:3, 3:1}` に変わった。下記参照)。
`tools/verify_grammar_multi_parity.mjs` は `example_blank` も照合対象に加え、
固定ケースの例文に `<b>` を入れて実際に穴あき版が作られる経路を通してある。

### カード2・3の作り直し(2026-08-29)

片桐から**「AIに質問タブで生成したカードの2〜3枚目が、答えが最初から出て
いたり選択肢がそもそも出てこなかったりで勉強に支障がある。1問目は問題無い」**
と報告を受けての修正。実データ(170ノート)を調べたところ、**テンプレート2・3が
旧・手書きノート向けの設計のまま**で、ツール製ノートに合っていなかった。

| 経路 | 件数 | Question | Answer |
| --- | --- | --- | --- |
| 旧アドオン/手書き | 65 | 「指示: … 状況: …」の自己完結した長文 | 正解の**全文** + `(A) — ` |
| 本ツール製 | 105 | 「選択肢から選びなさい」= 選択肢前提 | `(A) ` + 文(語句だけのことも) |

**カード2「2. セルフチェック」は、どちらに転んでも壊れていた**:

- 選択肢ありのノート(94件): 表に `Choices` を出さない設計なので、
  「選択肢から選びなさい」と書いてあるのに**選択肢が出ず答えようがない**。
  裏の「Why not the others?」も、一度も見ていない選択肢の話をしていた。
- 選択肢なしのノート(76件): `Choices` が空だと**カード1側の `{{#Choices}}`
  ブロックも消える**ため、カード1と表・裏がまったく同一の重複カードだった。

**カード3「3. 理由想起」は表に答えと"答えの音声"が出ていた**。表が
`{{Answer}}` だけで `Question` を出さないため、
`Answer` が「(A) of」のようなノート(10件)では表が
「選択問題 / (A) of / Why is this correct?」だけになっていた。さらに
**170件すべての `Answer` に `[sound:]` が入っている**(TTS対象が Answer+Example)
ので、**表を開いた瞬間に正解が読み上げられていた**。裏は `{{FrontSide}}` で
Ankiが音声を除去するため、**音声だけが表にある**という逆転が起きていた。

2026-08-21に「テンプレート構成を実態(4本)に統一」した際、**中身がツール製
データに合うかまでは検証しなかった**のが原因。

**対策**(片桐の選択):

1. **`AnswerPlain` フィールドを末尾に追加**(正解ラベル `(A) ` も `[sound:]` も
   持たない正解文)。TTSの既定選択は名前が完全一致する `Answer`/`Example` だけ
   (`_default_tts_fields` / `TTS_FIELD_KEYS.ai_ask`)なので、**音声は付かない**。
   **フィールドは必ず末尾に足すこと**(途中に挿入すると既存ノートの中身が
   別のフィールドへ移動する)。
2. **カード2の qfmt 全体を `{{#Choices}}` で囲む** → `req` が `all[Choices]` に
   なり、選択肢のあるノートにだけ生える(重複が構造的に消える)。見出しも
   `Self-Check (no options)` から**日本語**の「選択肢を見ずに答える」へ
   ——選択肢が出ないのが仕様だと伝わっていなかったため。**裏では選択肢も
   見せる**(でないと「Why not the others?」が意味を持たない)。
3. **カード3の表を `Question` + `AnswerPlain` にする**。`req` は
   `all[AnswerPlain]`。**音声の入る `Answer` は表に出さない**。

これで4枚の役割が重ならなくなる: 1=答えは?(再認) / 2=答えは?(想起、
選択肢ありのみ) / 3=なぜ?(理由) / 4=空所補充。

**既存コレクションの移行**: `tools/migrate_grammar_multi_answerplain.py`
(`migrate_grammar_multi_blank.py` と同じ方針。notes と notetype 定義だけを
変更し cards/revlog は触らない)。既定は下見、`--apply` で実行。
**新しいapkgを取り込む前に必ずこの移行を先に済ませること**(9フィールドの
コレクションに10フィールドのapkgを入れると、Ankiが「Grammar Multi
(文法・複数出題形式)+」という別ノートタイプを作ってしまう)。

片桐のコレクションのコピーで実行して検証済み(2026-08-29):

```
AnswerPlain を埋める : 170件(Answerが空で埋められないものは0件)
既存カード 541枚: 学習状態(ivl/due/queue/type/reps/lapses/factor)の変化 0枚 /
                  削除 0枚 / revlog 536件も不変
新規に生えたカード 20枚: ord2 が15枚(AnswerPlainが入ったノート)、
                        ord1 が5枚(Choicesを持つのに未生成だったノート)
空カードになる「2. セルフチェック」: 66枚(失われる復習履歴 21回)
```

空カードは**放置すると復習時に「The front of this card is blank.」として
出題される**ので、[ツール]→[空のカードを削除] で消すこと。この66枚は
カード1とまったく同じ内容だった重複カードなので、消して差し支えない。
実行後の同期は**「アップロード」**を選ぶこと(フィールド追加=スキーマ変更)。

**あわせてプロンプト(`docs/shared/grammar_multi_prompt.txt`)も直した**:

- 規則6: `answer` は**必ず完全な英文1文**にする(選択問題で空所に入る語だけを
  返すのを禁止)。実データで「(A) involved」のような語句だけの回答が出ており、
  カード1の裏・カード3の表がどちらも文脈を失っていたため。
- 規則7: `examples` を必須にし、**`<b>` で囲むのは任意ではなく必須**だと
  明記した。囲まれないと穴埋めカードが作られず、実際に61枚しか生えて
  いなかった(155ノート中)。
- JSON出力例の `answer` と `examples` も、規則が要求する形の**具体値**に
  置き換えた(プレースホルダーのままだと従わない、という前例があるため)。

### 答えの表出とヒント不足の解消(2026-09-08)

片桐から**「直近数ヶ月内に追加した問題」について2点**の報告を受けた。

- 「選択問題の表面に答えが出てきてしまっている」
- 「答えの候補がない状態で答える問題形式の場合、空白に入る単語の候補が
  多すぎで絞れない。最低限日本語訳を載せて貰えれば想定出来る状態」

**あわせて「問題になっていないカードを保留状態にしている」**との申し出があり、
これが決定的な手がかりになった。エクスポートしたapkgを
`ImportAnkiPackageOptions(with_scheduling=True)` で読むと保留(queue=-1)も
復元できるので、**片桐がどのカードを捨てたか**をそのまま数えられる
(既定の`tts_core.load_collection`はスケジューリングを読まないため
queueが全部0になる。この種の調査では必ずオプションを付けること)。

| テンプレート | 保留 | 回答してから保留 | 保留せず回答済み | 新規 |
| --- | --- | --- | --- | --- |
| 1. 判断問題 | 4 | 0 | 96 | 78 |
| 2. セルフチェック | 15 | 0 | 12 | 61 |
| 3. 理由想起 | **47** | 1 | 14 | 114 |
| 4. 例文穴埋め | 9 | 0 | 5 | 60 |

**保留された75枚のうち74枚が reps=0**、つまり**一度も回答せずに保留**されて
いた。見た瞬間に出題として成立していないと判断された、ということ。
カード1だけが健全(目にした100枚中4枚しか捨てられていない)で、
カード3は目にした61枚中47枚(77%)が捨てられていた。

#### (1) カード3 → 「3. 誤答理由の想起」へ作り直し

原因は設計そのもの。2026-08-29に**意図して**表へ答えを出した
(Question + Choices + AnswerPlain で「なぜこの答えになるのか説明できますか?」)
が、選択肢と正解が同時に並ぶため、選択問題として見ると答えが書いてある。

**表から答えを外すと「1. 判断問題」と同一内容になる**ため、答えを外すのでは
なく出題形式ごと差し替えた(片桐の選択: 「削除して他の出題方法を検討」)。
新形式は表が Question + Choices のみで、問いは
「正解を選び、他の選択肢がなぜ誤りかを説明できますか?」。裏で Answer +
WhyNot + Why を出す。**誤答がなぜ誤りかを言語化する**技能は他の3枚のどれも
テストしていないので、重複にならない。

- **テンプレートは削除せずスロット(ord=2)を作り直した**。削除して別のものを
  足すと ord がずれ、既存175枚のカードIDと復習履歴を捨てることになる。
  作り直しなら選択問題の87枚はカードIDのまま新形式に変わり、履歴も残る。
- 新しい ord=2 は `req` が all[Choices] になるので、**選択肢を持たない
  ノート(誤り訂正45・記述式45)の ord=2 は空カードになる**(実データで88枚、
  そのうち復習履歴があるのは11回分だけ)。移行後に
  [ツール]→[空のカードを削除] で消すこと。
- `AnswerPlain` はどのテンプレートからも参照されなくなったが、**フィールドは
  残す**(消すと後続フィールドの ord がずれ、既存ノートの中身が別の
  フィールドへ移動する)。生成側も出力し続ける。

#### (2) カード2 → `AnswerJA`(正解文の日本語訳)を表に出す

カード2「2. セルフチェック」は表が Question だけで、選択肢も日本語訳も無い。
実例:

```text
選択肢を見ずに答える
空所に入る最も適切なものを選択肢から1つ選びなさい。
'The suspect strongly denied ___ the stolen painting to the collector.'
```

selling / stealing / taking / hiding … と候補が絞れない。保留15枚は
**すべて選択問題**で、症状の範囲と完全に一致していた。

**`ExampleJA` を流用してはいけない** —— あれは `Example`(別の例文)の訳で
あって問題文の訳ではないので、別の文の意味をヒントとして見せることになる。
問題文の訳を持つフィールドが存在しないことが根本原因なので、
**`AnswerJA` をフィールド末尾に追加**した(11フィールドになった)。

- 表示するのは**カード2の表だけ**(片桐の選択)。カード1は選択肢があるので
  絞れるし、日本語訳を足すと文法問題としては易化する。カード2は req が
  all[Choices] なので、そもそも選択問題にしか生えない = 狙った範囲にだけ効く。
- **TTS対象にはならない**。`_default_tts_fields`(デスクトップ)と
  `TTS_FIELD_KEYS.ai_ask`(Web)はどちらも `Answer`/`Example` の**完全一致**で
  選ぶので、`AnswerJA` は拾われない。カードの表に置くものなので、ここが
  崩れると日本語がカードの表で読み上げられることになる。

#### Gemini側の変更(共有プロンプト)

`docs/shared/grammar_multi_prompt.txt` に**規則7として `answer_ja` を追加**
(以降の規則番号を1つ繰り下げ、7→8 … 11→12)。JSON出力例3問すべてにも
具体値を入れた —— プレースホルダー(`"..."`)のままだと従わないという前例が
2026-07-29にあるため。規則の要点:

- `answer` の英文の**自然な日本語訳を必ず入れる**(空文字にしない)。
- **文全体を訳す**。答えの語だけを抜き出したり「〜が入る」のような解説を
  書いたりしない。
- `<b>` などのHTMLタグを入れない(`shuujuku.js` と違い `renderItem` の
  エスケープは通らないが、訳文にタグが混ざると表示が崩れる)。

共有ファイルなのでデスクトップ版・Web版の両方に効く。受け取り側は
`gemini_client.py` の `generate_grammar_multi_items_from_question` と
`docs/lib/gemini.js` の同等関数で、どちらも `answer_ja` を item に詰める
(空なら空文字。**カード自体は作られる**ので、Geminiが返さなかった場合は
従来どおり日本語訳なしの表になるだけ)。

#### 既存コレクションの移行

`tools/migrate_grammar_multi_answerja.py`。`migrate_grammar_multi_blank.py` /
`migrate_grammar_multi_answerplain.py` と同じ方針で、notes と notetype 定義
だけを変更し cards/revlog は直接触らない。**2段階になっている**のが従来の
移行スクリプトとの違い:

1. `--translate` … Geminiに日本語訳を作らせ、`temp/grammar_multi_answerja.json`
   へ保存する。**コレクションには一切触らない**ので、Ankiを起動したままでも
   `--apkg` にエクスポート済みapkgを渡せば動く。普通のPython
   (`C:\Python314\python.exe`)で実行する。
2. `--apply` … Ankiを終了してからコレクションを書き換える。キャッシュから
   `AnswerJA` を埋める。`anki`パッケージのある実行環境で実行する。

- **分けた理由**: 翻訳はGeminiの1日あたり上限に当たりうる。バッチごとに
  キャッシュへ書き出すので、途中で失敗しても成功分は残り、**同じコマンドを
  再実行すれば足りない分だけ**を取りに行く(翌日に続きから再開できる)。
  コレクションを開いたまま数分のネットワーク待ちをする構成も避けられる。
- 翻訳するのは**選択肢を持つノート(選択問題)88件だけ**。AnswerJA を出す
  カード2は選択肢のないノートには生えないので、他の90件を訳しても
  表示されるところが無く、呼び出しを無駄にするだけ。
  `--batch-size` 既定30 なので **3回**で済む。
- 翻訳にかける英文は `source_sentence()` が作る。`AnswerPlain` があれば
  それを、無ければ `Answer` から**正解ラベル「(A) 」・`&mdash;`・`[sound:]`
  タグ・HTMLタグ**を剥がしたものを使う(実データでは3件だけ AnswerPlain が
  空だった。ここを手を抜くと `AnswerJA` が「(A) I'm running late, …」の訳に
  なり、**カード2の表に正解の選択肢記号が出てしまう**)。
- `gemini_client.translate_to_japanese()` は他のバッチ処理と同じく
  **`index`(1始まり)で対応付ける**。配列の位置をそのまま信じると、モデルが
  1件飛ばした・順序を入れ替えたときに**別の英文の訳が付いたカードが静かに
  出来上がる**(字面だけでは気づきにくい)。`batch_size` の既定が他より大きい
  (30)のは、1件あたりの出力が訳1文だけで出力トークン上限に当たりにくいため。
- **回答が「語句だけ」のノートは、Question の空所を埋めてから訳すこと**
  (`fill_blank_from_question`、2026-09-08の実行中に判明して追加)。
  実行してみると88件中**9件**が、`AnswerPlain` が完全な英文ではなく
  **空所に入る語句だけ**だった(共有プロンプトの規則6を「必ず完全な英文1文」に
  したのは2026-08-29で、それ以前に生成されたもの)。そのまま訳すと:

  | AnswerPlain | 訳 | カード2の表に出るもの |
  | --- | --- | --- |
  | `of` | 「の」 | 文の意味にならない |
  | `once again` | 「もう一度」 | **正解の語の和訳そのもの** |
  | `before` | 「〜の前に」 | 同上 |

  文のヒントにならないうえ、選択肢を伏せている意味が無くなる。そこで
  **`AnswerPlain` が選択肢のどれかと一致したら**(=語句だけだと判定できる)、
  Question 側の英文の空所にその語句を入れて文を組み立ててから訳す。
  `of` → `The table is made of wood.` → 「そのテーブルは木でできている。」
  空所の形は実データで4種類あった(`___` / `________` / `(     )` / `( )`)ので
  `BLANK_RE` でまとめて拾う。**長い形から順に並べること** ——「( )」を先に
  当てると「(     )」の括弧だけが消えて空白が残る。
  英文の取り出しは「最初の `'` から最後の `'` まで」(共有プロンプトの規則4で
  英文は単一引用符で囲む決まりのため)。引用符も空所も見つからなければ
  空文字を返し、呼び出し側が従来どおり `AnswerPlain` を使う。
- テンプレートは**ordの順に**当てること。ord=2 は名前が変わるので、
  `migrate_grammar_multi_answerplain.py` のように名前で引くと見つからない。

**!! 新しいapkgを取り込む前に、必ずこの移行を先に済ませること !!**
ツールが出力するノートタイプは11フィールドになった。移行していない
コレクション(10フィールド)に取り込むと、Ankiは同じ名前で別IDの
「Grammar Multi (文法・複数出題形式)+」を作ってしまう。

実データのコピー(apkgから復元した178ノート・1304カード・revlog 8,309件)で
検証済み(2026-09-08):

```text
AnswerJA を埋める(選択問題) : 88 件 / 選択肢が無いので対象外: 90 件
既存カード 1304枚: 削除 0枚 / スケジューリングの変化 0枚 / revlog 8,309件も不変
col.usn も不変
新しく生えたカード: 1枚(2026-09-01のノート。AnswerPlainが空で ord=2 を
  持っていなかったが、新しい req = all[Choices] を満たすため生えた)
空カードになる ord=2: 88枚(実レンダリングが
  「The front of this card is blank.」になることを確認。失われる復習履歴 11回)
ord=2 の表に正解文が出るカード: 0枚
  (AnswerPlainが「once again」「being」のように**語句だけ**の9件では、
   その語が選択肢として表に出る。これは表示すべき選択肢そのもので、
   どれが正解かは示していない。原因は規則6違反の既存データ側)
ord=1 の表: 88枚すべてに日本語訳が出て、選択肢記号も音声も出ない
```

実行後の同期は**「アップロード」**を選ぶこと(フィールド追加=スキーマ変更)。

#### 片桐のコレクションへ実行済み(2026-09-08)

Ankiを終了した状態で `--translate` → 下見 → `--apply` まで実行済み。
実行前に `backup/collection_manual_before_answerja_20260908_143757.anki2` へ
手動退避してある(スクリプト自身も `--apply` 時に別途退避する)。

```text
翻訳: 88件 / Gemini呼び出し 4回(30件×3 + 組み立て直した9件で1回)
コレクション全体 9,724ノート・10,305カード・revlog 165,670件:
  既存カードの削除 0枚 / スケジューリングの変化 0枚 / revlog 不変
  ノートのid・guid・mid 不変 / col.usn = 236 のまま不変
  新しく生えたカード 1枚(2026-09-01のノート。AnswerPlainが空で ord=2 を
    持っていなかったが、新しい req = all[Choices] を満たすため)
AnswerJA を埋めた: 88件(選択問題) / 選択肢が無く対象外: 90件
実レンダリング: カード2の表 88枚すべてに日本語訳が出る。選択肢記号・音声は出ない
              カード3の表に正解を示すものは無い(AnswerPlainが語句だけの9件では
              その語が選択肢として並ぶが、どれが正解かは示していない)
```

**片桐に残っている作業は2つ**:

1. Ankiを起動して [ツール]→[空のカードを削除]。**88枚**が対象
   (選択肢を持たないノートの ord=2)。失われる復習履歴は13回だけ。
   放置すると「The front of this card is blank.」として出題されてしまう。
2. 同期は**必ず「アップロード」**を選ぶ(フィールド追加=スキーマ変更のため、
   `col.schema_changed()` が真になっていることを確認済み)。

#### 回帰テスト

- `tools/test_web_ui.mjs` の [10] の `expectedOrdCounts` を
  `{0:3, 1:1, 2:3, 3:1}` → `{0:3, 1:1, 2:1, 3:1}` に更新した。
  **ord2 が3に戻っていたら、答えを表に出す旧版へ退行している。**
- `tools/verify_grammar_multi_parity.mjs` / `verify_web_parity.mjs` の
  フィクスチャに `answer_ja` を入れ、Python版とWeb版で同じ値が同じ
  フィールドへ入ることを固定した。
- `gemini_client.translate_to_japanese()` は `_post_gemini_request` を
  差し替えたモックで検証済み(7件/batch_size=3 → 3回、順序を逆にして
  1件落として返しても入力と対応が保たれ、落ちた分だけNoneになる)。

#### 保留中: 穴埋めカードが作られていない100ノート(2026-09-08、片桐の判断で保留)

2026-08-29に規則7を「`<b>` は必須」と強めたのは効いていて、それ以降(2026-09)に
生成した25件は**全件 `<b>` あり**。しかしそれ以前に生成されたツール製100件は
`Example` に `<b>` が無く、`ExampleBlank` が空 = **カード4が1枚も生えていない**。

移行後のコレクションで実測した内訳(178ノート):

| 出自 | 件数 | `<b>` あり | 穴埋めカード |
| --- | --- | --- | --- |
| 旧アドオン/手書き(Questionに「状況」を含む) | 53 | 49 | 49枚 |
| 本ツール製・2026-09(規則7強化後) | 25 | 25 | 25枚 |
| 本ツール製・2026-07〜08(規則7強化前) | 100 | 0 | **0枚** |

100件の内訳は 誤り訂正34 / 選択33 / 記述式33。作成月は2026-07が17、2026-08が83。

**「別のカードタイプ・別の作りで生成されている」わけではない**(片桐の懸念点。
実データで確認済み):

- ノートタイプは178件とも同一(`mid=1907250010123`、11フィールド・
  テンプレート4本)。**別ノートタイプは1つも無く**、今回の移行も全件へ同じように
  効いている。
- `Example` のHTML構造も同一
  (`<span class="ex-num">Ex1.</span> 英文<br>[sound:...]`)。class の和集合は
  両群とも `ex-num` のみ。**差は `<b>` の有無だけ**。
- 100件とも `Example` は空でなく、`ExampleJA`(和訳)も `[sound:]`(音声)も全件揃う。
- `Example` の1文目が `Question` に出現するものは0件
  (=穴埋めにしても問題文と重複しない)。
- CSS に `<b>` を隠す規則は残っていない(`b { color: inherit; }` のみ。
  旧`.masked`方式は2026-08-21に撤去済み)。

**やるなら**: Geminiに「どの語句を囲むか」を選ばせる1パスが要る
(`--translate` と同じ2段階構成)。ただし**これまでの移行と決定的に違う点が1つ**
—— AnswerPlain/AnswerJA/ExampleBlank はいずれも**新規フィールドを足すだけ**
だったが、これは**既に中身のあるフィールド(`Example`)を書き換える**初めての
ケースになる。100件すべての `Example` に `[sound:]` が入っているので、
**壊すとTTSを100件分作り直すことになる**。

そのため、実装するなら**Geminiには囲む語句の文字列だけを答えさせ、
書き換えはPython側が元のHTMLに対して1箇所だけ置換する**こと
(書き換え後のHTML全文をモデルに返させない)。こうすれば音声タグに触れる経路が
構造的に存在しなくなる。例文が2本あるノートでは1本目だけを囲む
(`example_blank()` は `<b>` を全部 `<span class="blank">` に換えるため、
両方囲むと穴が2つになる)。

**保留の理由(2026-09-08、片桐の判断。技術的リスクではない)**: この100件は
既にカード1で出題されており(選択問題33件はカード2・3も)、穴埋めが増えても
出題形式が1つ増えるだけ。一方で新規カードが100枚キューに入る。まず今回の
カード2・3の作り直しが実際に機能しているか(また保留が増えないか)を
使って確かめるほうが先、という判断。**再開する場合は上の実測値をそのまま
使ってよい**(移行後のコレクションで測った値)。

### カード3の廃止と意味・本質問題(2026-10-07)

片桐から「カード3が1つ目と被っている。3つ目を、語句の本質的な意味を問う形に
したい」との提案を受けた。例として示された形:

```text
unless otherwise instructed(別段の指示がない限り)における otherwise の
本質的な意味として最も適切なものはどれ?
(A) 完全に無視して (B) それ(本来のルールや現在の状態)とは別の方法で (C) …
```

カード3「3. 誤答理由の想起」は表が Question + Choices で、カード1と最後の1行
しか違わなかった(2026-08-29・09-08と2度作り直したが、どちらも表がカード1と
重なる形から抜け出せなかった)。

#### 採った設計(片桐が選んだ「案B」)

- **カード3はテンプレートごと廃止**。ノートタイプは3テンプレート
  (1. 判断問題 / 2. セルフチェック / 4. 例文穴埋め)になり、「4. 例文穴埋め」の
  ord は 3 → 2 になった。**名前は変えていない**(欠番の「3」が廃止を示す)。
- **意味・本質問題は独立したノート**として、1つの質問につき0〜3問足す
  (`Pattern` = `"意味・本質問題"`)。既存のフィールドにそのまま収まる:
  Question=問題文 / Choices=日本語の3択 / Answer=「(B) 正解の文」 /
  Example=例文 / Why=コアイメージ / WhyNot=誤答の理由 / AnswerJA=空。
  描画は「1. 判断問題」のテンプレートで足り、選択肢があるので
  「2. セルフチェック」(=意味を自分の言葉で言う)、例文に `<b>` があれば
  「4. 例文穴埋め」も作られる。**フィールドは増えていない**。
- 1つの質問から3ノートで同じ語句を問うと重複するので、各ノートに付ける
  (案A)のではなく、**問える語句の数だけ**作る形にした(合わない質問では0問)。

#### 生成(プロンプト・応答の構造・品質の判定)

- プロンプトは共有の `docs/shared/grammar_multi_prompt.txt` に
  「意味・本質問題」の節(規則 M1〜M6)を足した。出力は
  `{"problems": [3問], "meaning": [0〜3問]}`。以前の形(3問の配列だけ)が
  返ってきても読める(`_parse_grammar_multi_response` / `parseGrammarMultiResponse`)。
- **応答は構造化出力(responseSchema)で受け取る**。スキーマは
  `docs/shared/grammar_multi_response_schema.json`(Python版・Web版で共有)。
  出力が長くなり、JSONを「頼む」だけでは壊れるようになったため:
  gemini-3.5-flash-lite で指定なしだと2回中1回、`responseMimeType` だけでも
  3回中1回壊れた。スキーマを付けてからは壊れていない(入れ子の配列
  `examples: [[en, ja]]` もそのまま通る)。`call_gemini(response_schema=...)` /
  `callGemini(..., {responseSchema})`。
- 試作(4テーマ×2回)で、**プロンプトで頼むだけでは守られなかった**ものは、
  後処理で機械的に確かめて捨てる・直す
  (`gemini_client._meaning_note_from_raw` / `gemini.js` の `meaningNoteFromRaw`):

  | 試作で起きたこと | 後処理 |
  | --- | --- |
  | 正解の位置が(B)に偏る(9問中7問) | 選択肢を並べ替える(`_seeded_permutation`。batch_keyから決まる) |
  | 接頭辞・接尾辞や語源の説明が作り話になる | target が `-` で始まる/終わるものを捨てる |
  | 問題文に英語の語句が入らない | 「」の中に英語の語句が無ければ捨てる |
  | 正解の選択肢だけが長く詳しい | 誤答の平均の1.4倍以上、かつ5字以上長ければ捨てる(2026-12-10に差の下限を足した) |
  | 例文の英語が誤っている(unless が抜けた) | 問題文の英語を含まない例文は捨てる |
  | 誤答の理由のキー名が "text" になる | "reason" が無ければ "text" を読む |

  **並べ替えは乱数ライブラリを使わない**(言語ごとに系列が違うので)。文字列
  ハッシュ+MINSTD(乗数48271)の線形合同法で Fisher-Yates を回し、Python版と
  Web版で同じ並びになる。3000回試して A/B/C がほぼ均等。
- 「AIに質問」の一般の選択問題は並べ替えていない(「答えがすべてA」の件は
  保留中で、指示なく着手しない方針のため)。

#### 音声(日本語の解答には付けない)

意味・本質問題は**解答が日本語**なので、英語の音声で読み上げてはいけない。

- Web版: `embedTtsAudioIntoItems` が `isMeaningItem(item)` の解答を飛ばす
  (例文は英文なので付ける)。
- PC版・ローカルのTTSツール: `tts_core.default_source_transform(nt_name, exclude_japanese)`
  が、**Grammar Multi では日本語を含む文を外す**(英文の解答・例文には影響しない。
  意味・本質問題の解答は空になり音声が付かない)。tts_gui と local_tts_server は
  ノートタイプごとにこの関数で変換を選ぶ。
- **全ノートタイプで日本語を外す、にはしないこと**。言語コードは ja-JP や zh-CN も
  選べるので、日本語を読み上げたい使い方を壊す(最初はそう実装しかけた)。

#### テスト

- `tools/verify_grammar_multi_parity.mjs`: Python側を、後処理を書き写したコード
  ではなく**実装そのもの**(`gemini_client.build_grammar_multi_items`)の呼び出しに
  変えた。意味・本質問題は「採用/接尾辞で捨てる/例文だけ捨てる(+"text"の読み替え)/
  英語なしで捨てる/正解記号の誤りで捨てる/正解だけ長くて捨てる/上限で捨てる」を
  1つずつ固定し、Web版と一致すること・狙いどおりであることの両方を見る。
- `tools/test_web_ui.mjs`: [10]と[33]の期待値を3テンプレートに更新、[35]で
  生成→出力→音声(日本語を読まないこと)を通しで確認。`dumpApkgAndCheck` に
  `mediaCount` を足した(音声入りの .apkg も検査できるように)。
- `test_tts_core.py` [6]: `default_source_transform` の振る舞い。

#### 既存コレクションへの反映(2026-10-07、片桐の依頼で実行済み)

**順番が重要**: スマホの復習を取り込まずにスキーマ変更→アップロードすると、
その復習が消える。実際、作業の途中で片桐から「スマホ版と同期できていなかった」
と申告があり、**スマホで同期 → PCで同期 → Anki終了**を済ませてから実行した。

1. Python の anki パッケージを本体と同じ **26.9.2** へ上げた
   (`C:\Python314\python.exe -m pip install --user anki==26.9.2`)。
2. `tools/migrate_grammar_multi_retire_card3.py --apply`: カード3を97枚削除
   (未出題33 / 未出題のまま保留38 / 回答あり26・復習74回)。残りのカードは
   学習状態・復習履歴とも変化0、col.usn も不変(515)。
3. `tools/backfill_meaning_questions.py --generate`: 未出題の問題75件を29組に
   まとめ、Gemini(gemini-3.5-flash-lite、6回)で24問作成。判定で捨てたのは
   「正解だけ長い」2問(those / in)、同じ語句の重複2問。
4. 下見で内容を確かめ、**元の問題と食い違う2問を `--skip-target` で外した**:
   - so as to … 元の問題は「so loud as to wake(〜するほど)」で程度・結果なのに、
     「目的」を正解にしており、誤答の「結果」のほうが元の問題での意味だった
   - due to … 「is due to arrive(到着予定)」の正解が「当然支払われるべき」で、
     電車の到着に合わない。「〜のせいで」の due to とも取り違えやすい
5. `--apply`: 18ノート・54枚を「文法・用法」デッキの末尾(位置712〜729)に追加。
   例文18件に音声(PC版の設定: en-US-Chirp3-HD-Iapetus)。解答には音声なし。
   1件(five fish の例文)は2文あり、per_sentence_tags=True のため音声が2つ付く。
   **末尾に入れたのは誤りだった**: 片桐は「質問して生成したカード群と同じ順番で
   出題したい」。元の3問は組ごとに連番の位置(例: 675〜677)にあるのに、意味・
   本質問題だけが離れて出題される状態になっていた(片桐が位置の番号を見て指摘)。
   → `--align --apply` を追加して実行し、各意味・本質問題を**元の組の最後の
   問題の直後**へ移した。振り直したのは「文法・用法」の位置487以降だけで、
   それより前と、元の組どうしの順番は変えていない。変わったのは新規カード192枚の
   位置だけ(学習状態・復習履歴・ノートは不変、位置衝突0)。位置の最大は572に
   なったので、Web版の 730 はそのままで重ならない。`--apply` も今は追加の後に
   同じ並べ直しをする。
   デッキのオプションは「集めた順番」(new_card_sort_order = NO_SORT)・
   「デッキ順に集める」で、位置の番号順に出題される(確認済み)。今後 Web版で
   生成する分は、3問と意味・本質問題が続き番号で出力されるので同じ組のまま出る。
6. PC版の `due_counter.json` の grammar_multi を 439(古い値で既存と衝突していた)
   → 730 に揃えた。**Web版の⚙設定「新規カードの位置」(AIに質問)も 730 に
   する必要がある**(ブラウザ側の値なのでこちらからは変えられない)。

バックアップ: `backup/collection_manual_before_meaning_20261007_115548.anki2`
(スマホ同期後・作業前)ほか、各スクリプトが自動で取ったもの。

- 未出題でも、**カードがすべて保留のノートは対象外**にした(片桐が「問題に
  なっていない」として退けたもの)。
- 2026-07-16の手書き形式5件(仮定法の助動詞)は、Geminiが0問と判断した。
- 内容が辞書的で易しめのもの(reason / invite / decide)と、説明がやや粗いもの
  (Try as I might の might = 「現実離れした仮定や控えめな推量」)は入れてある。
  不要なら片桐がAnkiで保留・削除する想定。

## 2026-10-05の改修(TTS音声エンジン・不具合修正・使い勝手)

片桐から「不具合やユーザーフレンドリーでない部分の修正、レイアウトと使い勝手の
改善を重点的に。Googleから新しいTTS音声が出たので選べるように。テスト音声の
再生もちゃんとできるように」との依頼を受けての改修。

### 新しいTTS音声(Gemini TTS)

- **2026年9月に Gemini 3.8 Flash TTS / Flash-Lite TTS が公開された**。これらは
  Cloud Text-to-Speech API ではなく **Gemini API(generateContent)** から使う。
  片桐のGeminiキーで `gemini-3.8-flash-tts` / `gemini-3.8-flash-lite-tts` /
  `gemini-3.1-flash-tts-preview` / `gemini-2.5-*-preview-tts` が使えることを
  モデル一覧で確認し、実際に1回呼んで応答形式を確かめた:
  `candidates[0].content.parts[0].inlineData = {mimeType: 'audio/wav', data}`、
  RIFFヘッダー付きの WAV(24kHz・モノラル・16bit)。リクエストは従来どおり
  `speechConfig.voiceConfig.prebuiltVoiceConfig.voiceName`。
  読み方の指示は part の `speechMetadata: {style}`(3.8で動作確認済み。3.8より
  古いモデルには送らない = `geminiTtsSupportsStyle` / `gemini_tts_supports_style`)。
  古いプレビュー版はヘッダー無しPCM(`audio/L16;codec=pcm;rate=24000`)を返すので
  WAVに包み直す。
- **Web版**: ⚙設定「TTS音声」に「音声エンジン」(Cloud TTS / Gemini TTS)を追加。
  Gemini TTS はカード生成と同じ Gemini APIキーを使い、呼び出しは
  `lib/gemini.js` の `generateSpeech`(`postGeminiRequest` に `maxRetries` を
  足して4回までリトライ)。`.apkg` には **lamejs(cdnjs、SRI付き)で MP3 に
  圧縮して入れる**(使うときだけ読み込む。読めなければ WAV のまま。
  テストでは `globalThis.lamejs = null` で無効化できる)。音量ゲインは
  Gemini に指定が無いので `applyGainToWav` で PCM に掛け、ピーク0.965を
  超える分は自動で抑える(Geminiは呼ぶたびに音量が少し変わるため)。
- **音声名・言語は自由入力からプルダウンに変えた**。Cloud は Chirp 3: HD の
  30種を最初から出し、「一覧を取得」で Neural2 等も足す。voices.list に混ざる
  **言語コードの無い名前("Kore" 等)は除く**——Cloud経由の Gemini 用で、
  Vertex AI の権限が要り APIキーだけでは合成できない。
- **Cloud TTS の言語コードは音声名の先頭(en-GB-…)を優先する**(Web/Python
  とも)。食い違うと400「リクエスト内容に誤りがあります」になり原因が
  分からなかった。
- **PC側(tts_core / ローカルTTSツール / tts_gui)**: 既存の関数の引数を
  増やさないよう、音声名を **`"gemini:<モデル>:<音声>"`** で表し、
  `call_google_tts` / `call_google_tts_wav` が振り分ける(`parse_gemini_voice`)。
  **このときの api_key は Gemini のキー**なので、呼び出し側は
  `tts_core.tts_api_key_for_voice(voice, cfg)`(GUIは `_tts_api_key()`)で選ぶ。
  読み方の指示はモジュール変数 `tts_core.GEMINI_TTS_STYLE`。Gemini の音声を
  .apkg 用に MP3 にするには lameenc が要る(無ければ分かりやすいエラー)。
  デスクトップ版の音声プルダウンは `tts_core.voice_choices()` で
  「Cloudの音声 + Gemini 3.8 の60音声」になる。

### テスト再生の作り直し

- 「波形は出るが音が鳴らない」の疑わしい要因だった **Web Audio API
  (AudioContext / decodeAudioData)を一切使わない形にした**。iOS では
  AudioContext を作ると音声セッションの扱いが変わり `<audio>` と干渉しうる。
  テスト用の音声は最初から WAV で受け取り(Cloud は LINEAR16)、`parseWav()` で
  PCM を直接読んで波形・ピークを出す。再生は従来どおり「無音WAVで要素を解禁
  → src差し替え」方式。
- 再生が終わると「再生しました(ピーク -x dBFS、n秒)」に戻り、再生中は
  ボタンが「■ 停止」になる(以前は「再生中...」が残り続けた)。読み上げる文を
  入力できる(空なら既定のサンプル文)。キーが無いと、そのキーの欄へ案内する。
- **実ブラウザで確認済み**(headless Chrome + CDP、`--autoplay-policy=
  no-user-gesture-required`): Cloud TTS(Chirp3-HD Iapetus)・Gemini 3.8 Flash
  TTS とも最後まで再生され `ended` まで到達。Gemini の自動調整も動作。
  lamejs の MP3 も Chrome でデコードできることを確認。
- ローカルTTSツール(`local_tts_page.html`)にも音声エンジン・音声の一覧と
  テスト再生(`POST /api/test-tts`、`<audio controls>` で再生)を追加し、
  Gemini 3.8 で実際に再生できることを確認した。③(音声とオプション)は
  apkg を読み込む前から表示する(以前は apkg を選ぶまで音声を試せず、しかも
  apkg を選び直すたびに画面の設定が config.json の値に戻っていた)。
  「この音声・設定を次回も使う」で config.json に保存できる(APIキーには
  触れない。保存した音声は PC版とも共通)。

### 見つけて直した不具合

| 場所 | 内容 |
| --- | --- |
| Web 起動 | 既定モデルが提供終了の `gemini-2.0-flash` で、新しい端末の最初の生成が必ず失敗 → `gemini-flash-latest`(最新Flashの別名)に |
| Web モデル一覧 | `listModels` がページ送りせず後ろのモデルが消えていた / TTS・画像用モデルまで文章生成の候補に出ていた → 両方修正(Pythonの`list_gemini_models`も) |
| Web 設定 | APIキー未設定時に `$('settings').hidden = false` で、通常画面が隠れず重なって出ていた → `openSettingsAt()` でキー欄へ案内 |
| Web 設定 | 「起動時に自動で読み込む」が `class="check"` でチェックボックスが横幅いっぱいに伸びていた |
| Web 全体 | `<select>` だけ未スタイル / `a.button-like` の display が hidden に勝ち、スマホで隠すはずの「🔊 TTS」が常に表示 |
| Web 構造 | `init()` をモジュール冒頭で呼んでおり、後ろに置いた const が TDZ になる構造だった → **末尾で呼ぶよう移動**(定数の置き場所の制約が消えた) |
| Python | `save_config` が非アトミック、`load_config` は壊れると黙って `{}` → 次の保存で**APIキーごと消える** → `json_store` 経由に(壊れた中身は `config.json.corrupt` に退避) |
| ローカルツール | 生成中に「TTSを生成する」を再度押すと409をエラー扱いし、生成中なのにキャンセルボタンが消えた / apkg読み込みのたびにクリック処理が重複登録 / `<a><button>` の入れ子 / ツール終了後もポーリングが失敗し続けた / 出力をファイルへ向けて起動すると cp932 で落ちた |
| デスクトップ | 起動時の音声一覧の自動取得が、Gemini の音声を選んでいても Cloud の先頭へ戻していた(Gemini 対応に伴う修正) |

### 使い勝手・レイアウト

- ⚙設定をグループごとのブロックに分け、先頭に目次(ボタン)を置いた。Escで閉じる。
  閉じると開く前のスクロール位置に戻る。
- タブに「まだ出力していない件数」のバッジ(`updateTabBadges`)。PC幅ではタブを
  1段に並べる(以前は 30% 固定で必ず2段)。
- 各タブの③と⚙設定に「いまの設定で音声が付くか」を1行で表示(`data-tts-summary`)。
  音声が付かなかった出力の完了メッセージにも理由を添える(`ttsSkipNote`)。
- 一覧に「すべて選択」(`data-select-all`)。
- プレビューで、ノートから作られる**すべてのカード**を切り替えて見られる
  (`openCardPreview`。表面が空になるテンプレートは出さない)。
- 入力欄の下書きを端末に保存(`anki_tool_draft_<id>`)。**プログラムから
  入力欄を変えるときは `setInputValue()` を通すこと**(下書きも揃えるため)。
- 入力欄で Ctrl+Enter(⌘+Enter)で生成。スマホでは表示を隠す。
- スマホのヘッダーはボタンを均等幅で並べる。

### テスト

- `tools/test_tts.mjs` [6][7]: WAVの読み書き・ゲイン/リミッター・MP3圧縮・
  エンジンの振り分け・Geminiの自動調整(1回で済む)・音声一覧の除外。
- `tools/test_gemini.mjs` [4]: モデル一覧のページ送り・モデルの分類。
- `tools/test_web_ui.mjs` [30]〜[33]: エンジン/音声の選択肢、Gemini TTS 付きの
  .apkg(WAV/MP3 の両経路)、すべて選択・件数バッジ・下書き・Ctrl+Enter・
  設定への案内・Esc、プレビューのカード切り替え。既定モデルの期待値も更新。
- `test_tts_engines.py`(新設、上記ファイル一覧参照)。
- **G:ドライブ(Google Drive)上で `npm test` を回すと非常に遅い**(UIテストが
  10分以上終わらない)。ローカルディスクへコピーして回すと数十秒で終わる。

## 2026-10-26の総点検(UI・不具合・使い勝手)

片桐から「UI・ダメ潰し・バグの総点検と、運用上の使い勝手の提案・導入」を
依頼されての対応。Web版(主に使われている)・ローカルのTTSツール・
デスクトップ版の3つを点検し、実ブラウザ(headless Chrome + CDP)でスマホ幅/PC幅の
画面も確認した。横はみ出し・JSの例外は無かった。直した内容の詳細は各ファイルの
コメントに書いてあり、ここは索引。

### Web版

| 内容 | 場所 |
| --- | --- |
| 習熟用の単語・表現カードの例文が4枠を超えて黙って捨てられていた(最大10を要求) → 上限4 | `lib/gemini.js` `MAX_PHRASE_EXAMPLES` |
| AIの examples の形が崩れていると習熟用タブ全体が出力不能 → 生成時に整形 | `normalizeShuujukuExamples` |
| まとめて生成の2回目以降が失敗すると、1回目の成功分(料金済み)まで捨てていた | `runBatches`(`batchError`) |
| `alignBatchResults`: index の重複・0始まりで内容が別の項目へずれた | 同上(Python版も同じ規則) |
| Cloud TTS の「1分あたり」の429を「回復しない」と誤判定し出力全体が停止 | `classifyTtsError` / `ttsRetryWaitMs`(Python版も) |
| 出力をやり直すたびに音声を作り直して料金を払っていた → ページ内で合成結果を再利用 | `lib/tts.js` `speechCache` |
| Gemini/TTS の応答待ちに上限が無く、止まり続けることがあった・通信エラーで即失敗 | `timeoutSignal`(Gemini 180秒/TTS 60秒、通信エラーはリトライ) |
| 生成の待ち時間中に打った次の入力が、成功時に消えていた | `removeSubmittedInput`(全タブ共通) |
| 習熟用の生成で後の段階が失敗すると、前の段階の成果も捨てていた | `onShuujukuGenerate` の `stageErrors` |
| 全文が正しいと「習熟用候補の生成はすべて失敗しました(0件)」と出ていた | `generateShuujukuCandidatesFromRows` |
| エラーの通知が閉じられず、画面上端に貼り付いたままだった → タップで閉じる | `#notice-banner .notice` |
| 「ログイン済みです」が起動・同期のたびに出て、画面が上下していた → 状態が変わったときだけ | `updateGoogleAuthStatus` |
| プレビューの iframe にサンドボックスが無く、シートの内容のスクリプトがAPIキーを読めた | `index.html` `sandbox="allow-scripts"` |
| プレビューで表面が2回表示されていた(裏面の {{FrontSide}}) | `openCardPreview` |
| 同期: 壊れたリモートを空として扱い、書き戻しで他端末のカードを消しうる → 書き戻し中止 | `isUnreadableJsonArray` |
| 同期の分割で絵文字(サロゲートペア)を割っていた | `splitIntoChunks` |
| 文頭が `= + - @` の原文・解説がシートで数式(#ERROR!)になっていた | `asLiteralText`(Python版 `_as_literal_text`) |
| スコア "87.5" をWeb版だけ 87 と読み、Web/デスクトップでカードの中身が食い違った | `toIntOrNull` |
| 出力済みの記録をオブジェクトの参照で照合しており、出力中の同期で印が付かなかった | `exportedSet` を id で照合 |
| sql.js の読み込みに1回失敗すると、再読み込みまで出力できなかった | `loadSqlJs` |
| 起動時に共有ファイルの読み込みに失敗すると、各タブが「少し待って」と言い続けた | `notReadyMessage` / `fetchText` のリトライ |
| 文言の食い違い(同じ質問の扱い・「文の数だけAIを呼ぶ」・「画面右上」等) | `index.html` |
| 新しい端末でキーが無いと手入力へ誘導していた → ログインへ案内(ログイン済みならその場で取得) | `geminiKeyOrOpenSettings` |
| 単語の区切りに全角の縦棒(U+FF5C)、文末に全角の「。？！」・閉じ引用符を受け付ける | `parseWordPairs` / `SENTENCE_END_RE` |
| 音量ゲインの手入力が範囲外(例: 50dB)でも送られ 400 になっていた | `clampVolumeGainDb` |
| 学習した上限が別名(gemini-flash-latest)の回数と別の行に分かれていた | `learnDailyQuotaLimit` |

**追加した使い勝手**: 出力中は画面を消さない(Wake Lock)・出力/生成中にページを
離れようとしたら確認、最後に開いていたタブを覚える、「出力後シートにマーク」
「一括出力にDailyConversationも含める」を覚える、一覧の行は本文を押しても選択
できる(チェックボックスも大きく)、「AIに質問」で同じ質問を送り直した項目に
「↻ 同じ質問」の目印、DailyConversationの読み込み結果をボタンの直下に表示、
**一括出力した行などをシートの「Anki出力済み」にマークだけするボタン**
(`onDailyMarkRecordedExported`。以前は印を外して音声ごと出力し直すしかなかった)、
タブのアイコン(favicon)。

**同期を通すUIテストが無かった**ため、`isUnreadableJsonArray` を app.js で
import し忘れても全テストが通ってしまった(独立レビューで発覚。同期を押すたびに
ReferenceError になる状態だった)。`test_web_ui.mjs` の[36]で、偽の `_AppSync` を
使って「隠しタブの作成・書き込み / 他端末のカードの取り込み / 壊れたリモートでの
書き戻し中止」を通すようにした(修正前のコードで失敗することも確認済み)。

**`?v=` はすべて `20261026a` に揃えた**。lib 側で新しい export を足したため、
古いキャッシュと組み合わさると import が失敗してアプリ全体が起動しなくなる。
今回、`?v=` が付いていなかった `sync.js` / `quota.js` / `dailyconv.js` /
`dueCounter.js` / `guid.js` にも付けた。**同じモジュールを読むすべての import で
同じ文字列にすること**(sync.js は app.js と lib/sheets.js、quota.js は app.js と
lib/gemini.js、gemini.js は app.js と lib/tts.js から読まれている)。

### ローカルのTTSツール

| 内容 |
| --- |
| 生成中に①でファイルを選ぶと、生成中のコレクションを閉じて作業ファイルを消し、生成分が失われた → 409 で断る(テスト再生・終了・テンプレート調整も) |
| 「ツールを終了する」で生成スレッド(daemon)ごと止まり、書き出されなかった → 生成中は終了しない・スレッドを daemon にしない |
| 画面を再読み込みすると、生成中なのに空の画面になった → `/api/progress` から生成中のジョブにつなぎ直す(終わっていれば結果を表示) |
| 進み具合の取得が1回失敗しただけで止まっていた → 10回まで待つ |
| ノートタイプの切れ目でキャンセルすると「完了しました」と出た |
| 「書き出してあります」を書き出していないとき(書き出し失敗・0件キャンセル)にも出していた |
| 書き出しだけ失敗すると救う手段が無かった → 「書き出しだけやり直す」(`/api/export`) |
| `deck_TTS.apkg` から再開すると `deck_TTS_TTS.apkg` になった / 書き出し途中で落ちると前の出力が壊れた → 名前を揃え、一時ファイル経由で置き換え |
| 元のapkgを読み込むと、前回の途中までの出力を黙って上書きした → 読み込み時に「前回の出力があります」と案内 |
| バッチの二度押しで同じポートに2つ起動できた(SO_REUSEADDR) / 別のプログラムがポートを使っていると黙って終わった → `allow_reuse_address = False`。**SO_EXCLUSIVEADDRUSE は付けないこと**(終了直後の TIME_WAIT で bind できず、すぐ起動し直すと失敗する。bind に失敗して誰も待ち受けていなければ少し待って再試行する) |
| pythonw では anki の import 失敗が見えず「押しても何も起きない」 → メッセージボックスで知らせる |
| 習熟用の `I1PatternEN`(「動詞」等の日本語入り)を既定で選んでいた → 日本語を含むフィールドに「日本語あり」の印、既定では選ばない |
| APIキー未設定の警告が「件数を数える」で消えた / Gemini TTS で lameenc が無いと1件目(料金済み)の後で失敗した |
| 確認ダイアログに件数・API呼び出し回数・音声・書き出し先を出す(先に件数を数える)。ドライランに API呼び出しの見積もり列 |
| 作業用コレクションを Googleドライブ上ではなく `%LOCALAPPDATA%\AnkiTTSTool\work` に置き、読み込むたびに片付ける |
| Host ヘッダーの検査(DNSリバインディング対策)、大きなapkgの受信が遅かった(bytes の連結) |
| 「保存先フォルダを開く」ボタン、残り時間の目安、数値欄の範囲チェック、読み込み前から②の案内を出す |

検証は TTS を偽物に差し替えたサーバー(API料金なし)を実ブラウザで操作して行った
(生成中の読み込み・テスト再生・終了が409になること、再読み込みで進み具合に
つながること、キャンセルで書き出されること、続きからの出力名)。

### デスクトップ版

- ④の生成中は入力元のタブを切り替えられないようにした(生成の終わりに出力先・
  ストックの印・シートの対応表を読むため、途中で切り替えると別タブの状態で
  書き出していた)。`_set_source_tabs_enabled`
- ④がTTSのエラー(上限など)で止まっても、作れた分は書き出す(ストック・シートの
  出力済みの印は付けない)。`run_generate` の `generation_error`。続きから作るには、
  その出力を「apkgインポート」タブで読み込んで④を実行する(そのままやり直すと
  元の音声無しのapkgから全部作り直す)——エラーのダイアログにもそう書いてある。
- ④の出力先とストックの出力済みマークの対象(`_pending_*`)は**開始時点で固定**する
  (`snap_*`)。生成中にこのタブの「まとめて出力」等を押すと入れ替わっていた。
- 起動時の例外(設定ファイルが同期中で読めない等)をダイアログで知らせる
  (pythonw で起動するため、以前は何も表示されずに終わっていた)。
- 想定外の例外でボタンが押せないまま固まっていた → `_start_worker`(単語・AIに質問・
  添削・シート読み込み)
- 「文と文の間隔」の欄を空にすると設定が保存されず④も失敗していた → `_sentence_gap_seconds`
- シートを読み込むたびに、未出力のすべての行で習熟用候補をAIに作らせ直していた
  → 作成済みの行は飛ばす(`shuujuku_stock.known_source_keys`)
- 既定モデルを `gemini-flash-latest` に、モデル一覧から音声・画像用のモデルを除外
- ダークモードで DailyConversation・単語の入力欄だけ白かった

### 追記: Gemini TTS の上限で出力できなかった件(同日、片桐から報告)

「Geminiの使用制限が掛かったので別のモデルを選択しても .apkg の生成に失敗する」
(`gemini-3.8-flash-tts: 今日 19/10回`)。**上限に当たっていたのは音声合成(TTS)の
モデルで、カードの文章を作るモデルとは別の設定(⚙設定 → TTS音声 → モデル)・
別の上限**。エラー文が「⚙設定でより上限の大きいモデルに」としか言わないため、
文章用のモデルを切り替えて直らなかった。無料枠のTTSモデルは1モデルあたり1日10回
程度(1フィールド=1回)で、数枚出力すると当たる。

- TTSモデルの上限のときは、TTS音声の設定と Cloud TTS への切り替えを案内する
  (`postGeminiRequest` の `isGeminiTtsModel` 分岐)。文章用の文言も設定名を明記。
- 音声の失敗で .apkg の出力全体を止めない: 作れた音声はそのまま入れ、残りを音声なしで
  出力するか1回だけ確かめる(`synthesizeOrSkip` / `exportAudio`。一括出力でも1回)。
  完了メッセージに、音声なしの件数と後から音声を付ける方法を出す(`ttsSkipNote`)。
- 各タブの「音声: …」の行に Gemini TTS の今日の使用回数を出し、上限に達していれば
  出力の前に警告する(`ttsSummaryText`)。⚙設定の Gemini TTS の欄にも注意書きを追加。
- `?v=` を `20261026b` に更新。テストは `test_web_ui.mjs` の[37]。

### 見送ったもの(理由)

- シート名の A1 表記のクォート: 実際のシート名(添削結果)は空白を含まず、動いている
  本番の経路の範囲指定を変える利点が小さい。
- 音声ファイル名(`tts_word_0_example.mp3` 等)が出力をまたいで同じ: 現行の Anki
  (デスクトップ/AnkiMobile/AnkiDroid 2.16以降)は取り込み時に中身の違う同名ファイルを
  別名にするため実害が無い。
- デスクトップ版のバックグラウンド処理(シート読み込み・一括出力)が、別のタブを
  開いている間に完了したときの扱い: Web版を主に使っており、変更範囲が大きい。

## 選んだモデルが使えないときの予備のモデル(2026-11-13)

片桐から「アプリでGEMINIが呼び出せずエラーになる」と報告。実測(同日):

| モデル | AIに質問の生成 | 英文の添削 |
| --- | --- | --- |
| gemini-3.5-flash | 120秒で時間切れ | 60秒で時間切れ |
| gemini-flash-latest(Web版の既定) | 120秒で時間切れ | 66秒で時間切れ |
| gemini-3.5-flash-lite | 10.1秒で成功 | 1.5秒で成功 |
| gemini-flash-lite-latest | 3.7秒で成功 | — |

途中で 503「This model is currently experiencing high demand」も返った。
**アプリの故障ではなく Google 側で Flash 系が混んでいた**。しかしアプリは
同じ混んだモデルへやり直すだけで、Web版は時間切れのとき 180秒×3回
(約9分)待ってから失敗していた。

**同じ種類の過去の件**(=「選んだモデルがいま使えない」): 503の混雑
(2026-07-28)・1日の上限(2026-08-06)・応答待ちの打ち切り(2026-10-26)。
どれも「⚙設定でモデルを切り替えて」と案内するだけで、毎回手で直す作りだった。

**直し方**: Gemini を呼ぶ共通の処理(Web版 `postGeminiRequest`、PC版
`_post_gemini_request`)で、**混雑(5xx)・時間切れ・文章用モデルの
1日の上限**のときは、予備のモデルへ1回だけ切り替えて呼び直す。
時間切れ以外の通信失敗(回線が無い・名前が引けない)は切り替えない
(予備でも同じように失敗するため。最初は「通信失敗」も入れると書いたが、
点検で作りとの食い違いを見つけて設計の方を直した)。

**一度切り替えたら、しばらくは最初から予備を使う**(点検で追加): 1日の上限なら
その日のうち(太平洋時間)、混雑・時間切れなら5分間。毎回まず選んだモデルを
試すと、上限ではむだな429を投げ続け、時間切れでは呼ぶたびに90秒待たされ、
知らせも何度も出るため。Web版はページを開き直すと、PC版はアプリを起動し直すと
消える。予備のモデルを変えたときも使わない。

- 予備のモデルは設定で選べる(Web版 ⚙設定「予備のモデル」、同期対象。
  PC版 `config.json` の `gemini_fallback_model`)。既定は
  `gemini-flash-lite-latest`(Google が最新の Flash-Lite を指す別名。
  版を書き込まないので、モデルが入れ替わってもコードを直さずに済む)。
  「使わない」を選べば今までどおり。
- **切り替えないもの**: 前払いクレジット切れ(プロジェクトの問題でモデルを
  変えても直らない)・400/403 などの設定の誤り・音声合成(TTS)のモデル
  (文章用の予備に替えると音声が返らない)・予備が空か選んだモデルと同じとき。
- 予備があるときは、選んだモデルへのやり直しを減らす(時間切れはやり直さず
  すぐ予備へ、5xx は1回だけやり直す)。予備が無いときは今までどおり。
- 切り替えたことは画面(Web版は通知バナーとログ)に出す。黙って替えると、
  出来上がったカードの質の違いの理由が分からなくなるため。
- 呼び出し回数は実際に呼んだモデルの分として数える(上限はモデルごと)。

**完了の条件と確かめ方**(結果を見る前に決めた):

1. 試験(偽の通信): 503が続く / 時間切れ / 文章用の1日の上限 の3つで、
   直す前は3つとも失敗、直した後は3つとも予備で成功すること。前払い切れ・
   TTSモデル・予備なし・予備が同じ の4つでは切り替えないこと。
2. 本物: 混んでいるモデル(gemini-3.5-flash / gemini-flash-latest)を選んだ
   まま、Web版の生成処理(Node から lib/gemini.js)とPC版の両方で
   「AIに質問」の生成が予備で成功し、カードが作られること。
3. `cd tools && npm test` が全部通ること。

**結果**(2026-11-13):

- 物差し(偽の通信、予備で救えた形): Web版 `test_gemini.mjs` [6] と PC版
  `test_gemini_fallback.py` とも **直す前 0/3 → 直した後 3/3**。切り替えては
  いけない5つの形はどちらも切り替えない。
- 本物(混雑中に実測、AIに質問の生成):

  | 版 | 選んだモデル | 起きたこと | かかった時間 | カード |
  | --- | --- | --- | --- | --- |
  | Web | gemini-flash-latest | 503 → 予備で成功 | 16.2秒 | 4枚 |
  | Web | gemini-3.5-flash | 90秒で切り上げ → 予備で成功 | 95.0秒 | 4枚 |
  | PC | gemini-flash-latest | 503 → 予備で成功 | 29.0秒 | 4枚 |
  | PC | gemini-3.5-flash | そのまま成功 | 16.7秒 | 4枚 |

- 直す前は同じ条件で「60〜120秒で時間切れ」、Web版の時間切れは最大約9分。
- 予備があるとき、Web版は選んだモデルを**90秒**で切り上げる
  (`PRIMARY_TIMEOUT_WITH_FALLBACK_MS`)。最初は180秒のまま試したが、
  gemini-flash-latest が145秒かけて答え、打ち切り間際だったため短くした。
  予備のモデル自身は180秒まで待つ。
- 画面の試験: `test_web_ui.mjs` [38](既定値・混雑時に予備で生成されて
  カードが増えること・画面上端の知らせ・「使わない」の保存)。
- PC版には画面の欄は無い(`config.json` の `gemini_fallback_model`)。
  切り替えたことは画面下のログに出る。`_save_current_config` は config.json を
  丸ごと書き直すので、**この項目も保存する辞書に入れてある**(入れないと
  手で足しても次の保存で消える)。
- `?v=` は `20261113a` にそろえた(gemini.js に関数を足したため)。

**完了の点検**(2026-11-13、別の目の調べ役+自分で確かめ直し): 6件見つけて全部直した。

| 見つけた物 | 直したこと |
| --- | --- |
| PC版のTTS判定が `endswith("-tts")` で `gemini-3.1-flash-tts-preview` を見逃す | `is_gemini_tts_model`(Web版と同じ正規表現)。両版に試験 |
| 切り替えが1回の呼び出しの中だけで、毎回まず混んだモデルを試す | 一度切り替えたら、上限ならその日・それ以外は5分間、最初から予備 |
| 設計書の「通信失敗も切り替える」が作りと違う | 設計書を作りに合わせた(時間切れ以外の通信失敗は切り替えない) |
| 知らせが予備を呼ぶ前なのに「生成しました」 | 「生成します」+予備を使い続ける期間を書いた |
| 完了の文の使用回数が選んだモデルの分だけ | 予備を今日使っていればその回数も並べる(`quotaSuffix`) |
| PC版の新しい試験がCIで回らない・接続の時間切れの形が無い | CIに `test_gemini_fallback.py` を足し、URLError の形と「回線の失敗は切り替えない」を試験に |

**置いた後の確かめ**(同日): 公開した画面で版 20261113a・予備のモデルの欄
(既定 gemini-flash-lite-latest)・エラー無しを確かめた。そのとき説明の文に
余計な空白(「このモデルに␣切り替えて」)を見つけた。**日本語の文の途中で
HTMLを改行すると、ブラウザはそこを空白として表示する**。同じ形が index.html
全体に83か所あったので、改行と字下げだけを取り除いて0にし、`test_web_ui.mjs`
の[1]で0か所であることを確かめるようにした。**index.html に説明文を足すときは、
日本語の文の途中で改行しないこと**(句点の後や英数字の前後なら害は無い)。

残り: 同期(`mergeRemoteSettings`)で予備の「使わない」を取り込む経路の画面の
試験は無い(コードを読んで確かめただけ)。本物のブラウザでの設定画面の目視は、
このPCではブラウザから手元のサーバーにつながらずできなかった(置いた後に
公開した画面で確かめる)。

## Gitリポジトリ・GitHub連携

2026-07-27に`git init`してGitHub管理下に置いた。**このフォルダはGoogle Drive
同期フォルダの中にある**ため、`.git`ディレクトリ自体もDrive同期対象になる点に
注意(通常は問題ないが、大量の細かいファイルを含む`.git`をDrive側が同期し切る
までに時間がかかることがある)。

- `.gitignore`で以下を除外している(実行時に自動生成される・平文の秘密情報を
  含む・個人の学習内容を含む、のいずれかに該当するため):
  - `config.json`(Google Cloud TTS/Gemini APIキーを平文保存)
  - `shuujuku_stock.json` / `word_stock.json` / `card_defs.json`
    (実行時に生成される片桐の実データ)
  - `*serviceaccount*.json` / `*credentials*.json` / `*-key.json`等の
    認証情報っぽい命名パターン(サービスアカウントキーが万一このフォルダに
    置かれた場合の保険。ただし2026-07-27時点で実際にはこのフォルダの外
    (`【JSON-KEY】ANKI_TTS_GUI`フォルダ)に置かれていることを確認済み)
  - `*.apkg` / `*.row_map.json`(個人の学習内容を含む生成物)
  - `backup/`・`__pycache__/`・`*.anki2`系(作業用の一時ファイル)
  - `.claude/settings.local.json`(Claude Codeのローカル権限設定。慣習的に
    `.local.json`は個人環境向けのためコミット対象外)
  - **意図的に`*.json`の一括除外はしていない**(将来Web版との共有プロンプト
    ファイル等、正当にコミットしたいJSONが増える可能性があるため、上記の
    具体的なファイル名/パターンだけを列挙する方式にしてある)。
- コミットのauthor情報(`user.name`/`user.email`)は、このリポジトリの
  ローカル設定(`git config`に`--global`を付けない)のみに設定してあり、
  PC全体のgit設定は変更していない。
- リモートは設定済み(2026-07-28確認):
  `origin` = `https://github.com/yoimachihime-tech/ANKI-OutputTOOL.git`(**非公開**)。
  この環境に`gh` CLIは無いため、pushは通常の`git push`で行う
  (認証情報が無い場合は片桐がGitHub Desktop等で行う)。
  **非公開リポジトリだが、Web版をGitHub Pages等で公開する場合、公開される
  ページのJavaScriptは誰でも読めるため、APIキーをソースに埋め込んでは
  いけない**(下記「Web版」の項を参照)。

## 次にやること(2026-07-29時点の引き継ぎ)

**Web版フェーズ1は完了**(2026-07-28)。単語カード生成・AIに質問
(Grammar Multi)・習熟用(音読)・**TTS音声の自動埋め込み**のすべてが実装・
push済みで、GitHub Pagesで公開・片桐による実機確認も完了している。URL:
`https://yoimachihime-tech.github.io/ANKI-OutputTOOL/`

**2026-07-29: DailyConversation(シート連携)のWeb対応も実装完了**
(下記「Web版のDailyConversation(スプレッドシート連携)」を参照)。
`npm test`(6本、190アサーション)は全て通過している。**片桐の実機確認は
ログイン(GISテストユーザー追加後)・シート読み込み・英文添削→シート追記・
apkg出力→Anki出力済みマークすべて完了済み**(2026-07-29)。一覧の
スクロール化・重複/誤りなしフィルターも同日追加済み(下記「実装上の注意」
参照)。同日さらに、単語・AIに質問・DailyConversationの3タブに
「出力済みタグ管理」(出力済みカードを削除せず`✓ 出力済み`タグを付けて
残し、フィルターで隠す/リセットできる機能。単語・AIに質問では
`.apkg`の出力対象が「まだ出力していない項目だけ」になるよう変更した)を
追加(下記「出力済みタグ管理」参照)。

### 片桐側で完了済み

- Google Cloud のAPIキー構成(Gemini用/TTS用、開発用/本番用)の作成と、
  「アプリケーションの制限」「APIの制限」の設定
- Cloud Text-to-Speech の割り当て(All requests per minute /
  Chirp3-HD voices per minute)の引き下げ
- 単語カード生成・AIに質問(Grammar Multi)の実機動作確認(生成→apkg出力→
  Ankiへの取り込みまで確認済み)
- **TTS音声の自動埋め込みの実機動作確認**(2026-07-28、正常動作を確認)
- リポジトリを公開(Public)に変更し、GitHub Pagesを有効化(Settings → Pages
  → Source「Deploy from a branch」、Branch `master` / `/docs`)
- **本番用Gemini APIキーは、AI Studioで新しいプロジェクトを作って発行し直した
  もの**を使用(それ以前のキーは前払いクレジット切れの429エラーが出たため。
  詳細は下記「Gemini APIキーの運用に関する注意」を参照)。ウェブサイト制限
  (`https://yoimachihime-tech.github.io/*`)・APIの制限(Gemini APIのみ)
  とも設定済み

### 未実施(次にやること、どれを先にやるかは片桐に確認すること)

- **【2026-08-19】ローカルのTTSツール(既存apkgへの音声付け)を追加した**。
  実装・自動テストは完了(下記「ローカルのTTSツール」を参照)。残りは
  (a) 片桐の実機で `apkgにTTS音声を付ける.bat` から起動して475件の本番実行、
  (b) それが問題なければ `tts_gui.py` をこの機能だけに単純化する作業。

- **【提案済み・片桐の判断待ち】2026-08-05のバグ検査で挙がった改善案の残り**:
  同日の検査で見つかったバグ8件は修正済み(下記「2026-08-05のバグ修正」)。
  併せて提案した改善案6件のうち、**5件は同日実装済み**
  (「起動時の自動読み込み」「バックアップ(書き出し/読み込み)」
  「tombstoneの刈り込み」「GitHub ActionsでのCI」、および
  `_old_anki_tts_gui.py`の削除)。提案した6件はこれで全て決着した(5件実装・1件見送り)。

  - **デスクトップ版とWeb版のストック統合は「見送り」で確定(2026-08-05)**。
    片桐から「**Web版をメインに使う**ので見送ってほしい」との回答を得た。
    以下は、将来必要になった場合のための調査記録。
    - 形式の隔たり: 習熟用は デスクトップ`source_key: ["dailyconv","<id>"]`
      に対しWebは`source_kind`/`source_topic`(平坦)。変換自体は機械的。
    - **本当の難所は「出力済み」の考え方の違い**: デスクトップは
      「出力したらpendingから消して`exported_keys`にキーだけ残す」、Webは
      「`exported_at`を付けて項目は残す」。揃えるにはどちらかの挙動を
      変えるか、変換時に情報を捨てる判断が要る。
    - デスクトップ側に**削除の記録(tombstone)が無い**ため、そのまま繋ぐと
      デスクトップで削除した項目がWebから復活し続ける。デスクトップの
      削除処理にもtombstone記録を足す必要がある。
    - 認証は問題にならない: デスクトップのサービスアカウントは同じ
      スプレッドシートに編集者権限を持つので`_AppSync`を読み書きできる。
- **【完了】Googleログインを長持ちさせる対応(2026-08-05)**:
  「ログインが1時間で切れるのを改善したい」との要望を受け、Cloudflare Worker
  経由の認可コードフロー+リフレッシュトークン方式を実装した。実装・デプロイ・
  設定・**片桐の実機での動作確認まですべて完了**(2026-08-05、
  「ログインは問題なく保持されていた」との報告を得た)。

  - Worker URL: `https://anki-tool-oauth.anki-tool-oauth-worker.workers.dev`
    (Web版の⚙設定 →「ログイン維持用 Worker の URL」に設定済み)
  - 同意画面は片桐の選択で「テスト」ステータスのままのため、
    **リフレッシュトークンは7日で失効する**(週1回のログインは残る。
    1時間ごとよりは大幅な改善)。無期限にしたい場合は「本番環境」への
    公開が別途必要で、その場合は初回に「確認されていません」警告が出る。
    **2026-08-12前後に「またログインを求められる」と報告があった場合、
    不具合ではなくこの7日失効である可能性が高い**(まずそれを疑うこと)。
  - Worker URLを空欄に戻せば従来方式(B)へ即座に戻せる。Workerが落ちた・
    Cloudflare側の障害といった場合の退避路として覚えておくこと。
- **Web版DailyConversationの実機確認は完了**(2026-07-29、ログイン・シート
  読み込み・英文添削→シート追記・apkg出力→Anki出力済みマークまで確認済み)。
- **習熟用(ATSU方式)カードの様式改修は不要と判断された(2026-07-29)**:
  片桐から「DailyConversationでカードを作った場合も習熟用に追加してほしい、
  ただしその前に習熟用カードの様式(ATSU方式)自体を改修したい」との要望が
  あったが、現行apkgの実データ確認結果(下記)を踏まえ、「DailyConversationの
  類似問題がATSU式カードタイプになって習熟用に入ることが前提となっている
  ならば、それで問題無い」との回答を得た。**様式は現状維持のままでよい**、
  という結論。

  - **現行フォーマットの実データ確認(2026-07-29)**: 片桐が実機の習熟用デッキを
    エクスポートしたapkg(`【TemporaryFile】\02.単語・MindTips__習熟用.apkg`、
    Google Drive同期フォルダ内・リポジトリ外)を`tts_core.load_collection`で
    読み込んで確認した。ノートタイプ名・フィールド(`Num`/`Content`/
    `EnglishText`/`JapaneseText`、後2つは常に空欄で未使用)・カードテンプレート
    (`カード 1`、表裏とも`{{Content}}`のみで裏面に追加情報無し)・CSS
    (`deck-title`/`item-card`/`item-head`/`item-num`/`pattern-line`/
    `gloss-line`/`ex-row`/`ex-en`/`ex-jp`/`expl-box`/`expl-label`/
    `source-tag`)いずれも、このフォルダの`build_shuujuku_v1.py`(正典コピー)の
    定義と完全に一致しており、ローカルコピーの乖離は無い。
- **Web版のDailyConversation→習熟用連携を実装完了(2026-07-29)**: 上記の
  結論を受け、デスクトップ版が既に持つ連携
  (`_generate_shuujuku_candidates_from_rows`、①シートから読み込む→採用された
  行ごとにGemini APIを呼び習熟用ストックへ追加)をWeb版にも追加した。
  詳細は下記「Web版のDailyConversation→習熟用連携」を参照。
- exeの再ビルド、サービスアカウントJSONキーの保管場所移動(下記「今後の
  拡張候補」を参照)
- **デスクトップ版にあってWeb版に無かった機能(TTS試聴・日本語除外オプション・
  自動ゲイン調整・波形表示)は2026-07-29にすべて実装完了**(下記「Web版の
  TTS試聴・日本語除外オプション」「Web版のTTS波形表示・自動音量調整」を参照)。

### Web版TTS音声の埋め込み(2026-07-28実装・実機確認・push済み)

`docs/lib/tts.js`(新設)がGoogle Cloud Text-to-SpeechをブラウザからCall
する(`tts_core.py`の`call_google_tts`/`split_into_sentences`/
`_classify_tts_error`の移植)。⚙設定に「Cloud Text-to-Speech APIキー」欄を
追加し、**設定されている場合のみ**、単語/AIに質問/習熟用(音読)/
DailyConversationいずれの
`.apkg`出力時にも自動で音声を合成して埋め込む(未設定なら従来どおり音声
無しで出力する、他のAI呼び出しと同じ「未設定なら黙ってスキップ」方針)。

- **音声の分割単位(2026-07-28、片桐の指示で確定。当初は全タブで文ごとに
  分けていたのを修正した)**:
  - 単語 / AIに質問 / DailyConversation … **フィールド全体で1つのMP3・
    1つの`[sound:]`タグ**
    (`synthesizeFieldWithTags`)。複数文が含まれていても文ごとには分けない。
  - 習熟用(音読) … **例文ごとに個別のMP3・タグ**
    (`synthesizeExampleAudioTags`)。音読練習で1文ずつ再生したいため、この
    タブだけ細かく分ける。
    この変更に伴い、`tts_core.split_into_sentences()`の移植だった
    `splitIntoSentences`はどの経路からも使われなくなったため`tts.js`から削除
    した(将来「文と文の間に無音を挟んで1つの音声にする」機能を足す場合は
    再度移植が必要。「Ex1.」等の見出しラベルを次の文へ結合する処理を含むため
    単純な句点分割では代用できない点に注意)。
- **デスクトップ版との方式の違い**: デスクトップ版が持つ「複数文を無音で
  結合し1つの音声にする」方式(`synthesize_with_gaps`)は、WAVで受け取って
  結合しlameencでMP3へ再エンコードする実装で、ブラウザに同等のエンコーダが
  無いため実装していない。Web版はデスクトップ版の`gap_seconds <= 0`のときと
  同じく、平文をそのまま1回のTTS呼び出しに渡す(文間隔の調整は未対応)。
- 対象フィールドはデスクトップ版の既定選択("Answer"+"Example"がある場合は
  その2つ、単語のように"Answer"が無ければ"Example"のみ)と揃えた
  (`app.js`の`TTS_FIELD_KEYS`。DailyConversationは添削後の文(Answer)と
  類似表現(Example)の2つ)。習熟用(音読)は例文(`ex-en`)ごとの
  個別音声を各例文の直下に挿入する(デスクトップ版の
  `generate_shuujuku_sentence_tts_for_collection()`と同じ挿入位置。
  `docs/lib/shuujuku.js`の`renderItem`/`buildContentHtml`/
  `buildFieldsReadyItems`に`exampleAudioTags`引数を追加して対応、省略時は
  従来どおり音声無しで動くため既存呼び出しは無変更)。
- ストックの生item自体は変更せず、`buildApkg()`に渡す直前のコピーにのみ
  音声タグを追記する(`app.js`の`embedTtsAudioIntoItems()`/
  `embedShuujukuTtsAudio()`。再エクスポート時に二重タグが付くのを防ぐため)。
- 詳細・音声名/言語コードの既定値は`docs/README.md`の「TTS音声の自動埋め込み」
  節を参照。
- **テスト**: `tools/test_tts.mjs`(新設、`npm run test:tts`)が`lib/tts.js`を
  fetchモックで単体検証する(詳細は上記「引き継ぎ時の注意」のテスト一覧を
  参照)。`tools/test_web_ui.mjs`にはTTS APIキーを設定した場合の通しテスト
  (実際に音声タグがapkgに埋め込まれるか)はまだ追加していない
  (`test_tts.mjs`側でfetchモックによる音声埋め込みの単体検証は済み)。
- **実機確認済み(2026-07-28)**: 片桐の環境で、実際のCloud Text-to-Speech
  APIキーを設定してカード生成→apkg出力まで行い、**TTS音声が問題なく生成
  された**ことを確認済み。上記の「フィールド全体で1つのMP3」への変更後にも
  改めて確認し、**正常に動作している**(=Web版フェーズ1のTTS埋め込みは
  実装・実機確認とも完了)。
- **未検証**: 音量ゲイン・音声名の既定値がスマホ実機で妥当か。

### Web版のTTS試聴・日本語除外オプション(2026-07-29実装)

デスクトップ版にあってWeb版に無かった機能のうち2つを追加した(片桐の指示で
「1〜2個」実装候補として選定、⚙設定のTTSセクションに追加)。

- **テスト再生(`docs/lib/tts.js`の`synthesizeTestSample`/`TEST_SAMPLE_SENTENCES`、
  `app.js`の`onTestPlay`)**: `tts_core.synthesize_test_sample_wav`+
  デスクトップ版の`winsound`再生に対応するWeb版。実装当初(2026-07-29)は
  `<audio>`要素で再生するだけの簡略版だったが、同日中に波形表示・
  0dBクリッピング検出・自動音量調整を追加したため、現在は「デスクトップ版が
  持つ「文と文の間隔を空けて結合」(`synthesize_with_gaps`、WAV結合+lameenc
  再エンコード)だけがWeb版に無い」という状態になっている
  (ブラウザにlameenc相当のエンコーダが無く、そもそもWeb版のTTS埋め込み自体が
  「文と文の間隔調整は未対応」の設計であるため、テスト再生だけこれに対応する
  意味が薄いと判断。それ以外の機能は下記「Web版のTTS波形表示・自動音量調整」
  を参照)。固定の2文(`TEST_SAMPLE_SENTENCES`)を1回のTTS呼び出しでMP3化する
  部分は変更なし。連打時は前の再生を止めてからやり直す。
- **日本語除外オプション(`docs/lib/tts.js`の`splitIntoSentences`/
  `containsJapanese`/`stripJapaneseSentences`、⚙設定の
  「TTSで日本語を含む文を除外する」チェックボックス`tts-exclude-japanese`、
  既定OFF)**: `tts_core.split_into_sentences`(見出しラベル結合ロジック
  `_LABEL_ONLY_RE`込み)/`contains_japanese`/`strip_japanese_sentences`を
  そのまま移植した。`getTtsOptions()`が返すopts経由で
  `synthesizeFieldWithTags()`に伝わり、ONの場合はTTS対象テキストを組み立てる
  直前(`stripHtmlForTts`より前)にフィールドの生HTMLへ適用する
  (`[sound:...]`タグの追記先である元のフィールド自体は変更しない)。
  **単語/AIに質問/DailyConversationタブの音声生成にのみ効く**
  (`synthesizeFieldWithTags`経由のもの)。**習熟用(音読)タブは対象外**:
  `synthesizeExampleAudioTags`(例文ごとの個別音声)には配線していない。
  習熟用の例文(`ex-en`)はAI生成時点から英日を構造的に分離した別々の文字列
  (`examples`配列)であり、デスクトップ版の`extract_shuujuku_tts_text`
  (HTML構造ベースの抽出)に相当する分離が既になされているため、文単位の
  日本語除外を重ねて適用する必要性がデスクトップ版ほど高くないと判断した。
- 実装は`docs/lib/tts.js`・`docs/app.js`・`docs/index.html`のみ(共有カード
  定義・apkg組み立てには影響しないため`tools/export_shared_card_defs.py`の
  再実行は不要)。`tools/test_tts.mjs`の既存テストに変更は加えていないが、
  `npm test`(6本)全てがこの変更後も通過することを確認済み(2026-07-29)。

### Web版のTTS波形表示・自動音量調整(2026-07-29実装)

デスクトップ版にあってWeb版に無かった残り2機能(波形表示・自動ゲイン調整)を
同日中に追加実装した(片桐から続けて依頼を受けたため)。

- **波形デコードの方式がデスクトップ版と異なる**: デスクトップ版は
  `call_google_tts_wav`でCloud TTSから直接WAV(LINEAR16)を取得しPCMを
  `wave`/`struct`で解析するが、Web版のテスト再生はMP3合成のみの設計
  (`synthesizeTestSample`)なので、代わりにWeb Audio APIの
  `AudioContext.decodeAudioData()`でMP3をデコードし、`AudioBuffer`
  (チャンネルごとに既に-1.0〜+1.0へ正規化されたFloat32Array)を得る方式にした
  (`docs/lib/tts.js`の`decodeAudioSamples()`)。16bit PCMの32768除算のような
  正規化が不要な分、デスクトップ版よりむしろ単純になっている。
- **`computeWaveformMinMax(audioBuffer, buckets=40)`** /
  **`computePeakAmplitude(audioBuffer)`** / **`isClipped(peak)`**
  (`CLIPPING_THRESHOLD = 0.999`、いずれも`docs/lib/tts.js`)が、それぞれ
  `tts_core.compute_waveform_minmax` / `compute_peak_amplitude` / `is_clipped`
  に対応する。`AudioBuffer.getChannelData(0)`を受け取る形にしてあるため、
  `tools/test_tts.mjs`では`{getChannelData: () => samples}`という最小限の
  フェイクで単体テストできる(実ブラウザのFloat32Arrayでなく普通の配列を
  渡しても、添字アクセスと`.length`しか使わないため動作は同一。丸め誤差を
  避けるためテストでは意図的にFloat32Arrayを使っていない)。
- **再生は`<audio>`要素、波形解析だけWeb Audio API(2026-07-29、実機で
  「テスト音声が再生されない」と報告されすぐ修正)**: 実装当初は
  `AudioBufferSourceNode`で再生も行う設計にしていたが、`AudioContext`は
  生成直後「suspended」状態になることがあり、ユーザー操作(クリック)と
  `source.start()`の間に`await`(TTS合成・デコード)を挟むと、ブラウザに
  よっては「ユーザー操作起因」と見なされず自動でrunning状態に遷移しない
  (=無音のまま何も鳴らない、エラーも出ない)ことが実機で判明した。
  `<audio>`要素の`play()`は同様のオートプレイ制限があっても失敗時に
  明確にPromiseがrejectされる(=エラーとして検知できる)ため、再生自体は
  `<audio>`要素+`URL.createObjectURL`に戻した(`playTestWaveform()`)。
  波形解析(`decodeAudioSamples`等)は再生の成否と無関係にWeb Audio APIの
  デコード機能だけを使うため変更なし(結果としてMP3を「解析用」
  `decodeAudioData`と「再生用」`<audio>`要素の2つのデコーダで二重に
  デコードすることになるが、テスト再生というたまにしか使わない機能の
  ための小さなオーバーヘッドとして許容している)。波形アニメーションは
  `<audio>`要素の`currentTime`(0〜`audioBuffer.duration`)を
  `requestAnimationFrame`ループで参照して進める(デスクトップ版の
  `self.after(40,...)`+`time.monotonic()`に相当)。
- **`findSafeVolumeGainDb(opts, {...})`**(`docs/lib/tts.js`)が
  `tts_core.find_safe_volume_gain_db`に対応する。アルゴリズムは同一
  (ゲイン0dBでの基準ピークを測る→目標ピーク(0dBFSから既定1.0dBの余裕)まで
  引き上げるゲインを20*log10比で計算→実際にそのゲインで再合成しまだ
  クリッピングしていれば1dBずつ下げて最大4回再検証)。デスクトップ版と違い
  `gap_seconds`(文間隔)引数は無い(Web版のテスト再生に文間隔調整機能が
  無いため、`synthesizeTestSample`と同じ理由)。⚙設定の音量ゲイン入力の隣の
  「自動調整」ボタン(`app.js`の`onAutoGain()`)から呼ばれ、結果はスライダーの
  値とlocalStorageの両方に即座に反映される。
  **`findSafeVolumeGainDb`自体の単体テストは無い**(内部で実際のTTS合成+
  Web Audio APIデコードを行うため、fetchモックだけでは完結せずjsdomに
  無い`AudioContext`が必要になる。デスクトップ版の
  `find_safe_volume_gain_db`にも同様の理由でPython側の単体テストが無く、
  実機での動作確認に委ねる方針と揃えてある)。
- 実装は`docs/lib/tts.js`・`docs/app.js`・`docs/index.html`・`docs/style.css`
  (`.waveform`キャンバスのスタイル)のみ。`tools/test_tts.mjs`に
  `computeWaveformMinMax`/`computePeakAmplitude`/`isClipped`の単体テストを
  追加し、`npm test`(6本)全てが通過することを確認済み(2026-07-29)。
- **未検証**: 実機(特にモバイルSafari)でのWeb Audio API・
  オートプレイポリシー周りの挙動。

#### テスト再生が無音になる不具合の追加修正(2026-07-29〜2026-07-30)

`<audio>`要素方式に切り替えた後も、モバイル実機で問題が2段階で見つかり
それぞれ対応した。

1. **NotAllowedErrorで再生自体が拒否される(2026-07-29)**: クリックから
   TTS合成完了(ネットワーク待ちで数秒かかることがある)までの間に
   「ユーザー操作起因」の許可の有効期限が切れ、その後の`audio.play()`が
   `NotAllowedError`で拒否されることが判明。対策として、クリックハンドラの
   同期部分(await前)でまず無音WAVを即座に再生開始してその`<audio>`要素を
   "解禁"しておき、TTS合成後は同じ要素のsrcを実際の音声に差し替えて
   再度`play()`するだけにする方式(`onTestPlay`/`playTestWaveform`)にした。
2. **エラーは出ないが依然無音のまま(2026-07-30、片桐から「波形は表示される
   ようになったが音声はまだ再生されない」と再報告)**: 上記1の対策を入れても
   まだ鳴らない場合があった。原因は無音WAV(`createSilentWavBlobUrl`)が
   サンプル1個(8000Hzで約0.125ミリ秒)しかなく、再生を開始した端から
   即座に「再生終了」してしまうため、TTS合成待ちの数秒間"再生中"の状態を
   維持できていなかったことだと考えられる(ブラウザによっては、短すぎる
   音声が一瞬で終わった時点で「ユーザー操作起因」の解禁状態を失効させる
   ことがある)。対応として、(a) 無音WAVを0.25秒に伸ばした上で
   `audio.loop = true`でTTS合成が終わるまでループさせ続け、常に"再生中"の
   状態を保つようにし、(b) `new Audio()`で作った要素がDOMツリーに
   属していないと一部のモバイルブラウザで再生が不安定になることがあるため
   `document.body`へ明示的に追加するようにした(`controls`属性が無いため
   画面上には何も表示されない。`stopTestPlayback()`が後片付けとして
   `parentNode`から取り除く)。`playTestWaveform()`側で本番の音声へsrcを
   差し替える際は`audio.loop = false`に戻す。
   - この時点では実機での再検証はまだ行っていない(次回片桐に確認して
     もらう)。もし依然として鳴らない場合、iPhone本体の「着信/サイレント」
     物理スイッチがオンになっている可能性を疑うこと(`<audio>`要素は
     iOS上でこのスイッチの影響を受けるのが仕様上の既定動作であり、
     アプリ側のコードでは制御できない)。

### Web版のDailyConversation→習熟用連携(2026-07-29実装)

デスクトップ版の`_generate_shuujuku_candidates_from_rows`(①シートから
読み込む→採用された行ごとにGemini APIを呼び習熟用ストックへ追加)に対応する
機能をWeb版にも追加した。上記「習熟用(ATSU方式)カードの様式改修は不要と
判断された」を受けて着手。

- **プロンプトの共有化**: 従来`gemini_client.py`内にのみあったインライン
  プロンプト`_ROW_TO_ITEM_PROMPT`を、他の共有プロンプトと同じ理由
  (Web版と片方だけ直して不一致になる事故を防ぐ)で
  `docs/shared/shuujuku_dailyconv_prompt.txt`へ切り出した。Python側は
  `gemini_client.ROW_TO_ITEM_PROMPT_PATH`(旧`_ROW_TO_ITEM_PROMPT`定数を
  置き換え)経由で`_load_shared_prompt()`+`_fill_placeholders()`で読み、
  Web側の`docs/lib/gemini.js`の`generateShuujukuItemsFromRows({rows, apiKey, model, promptTemplate})`が同じファイルを読む。既存の
  `shuujuku_prompt.txt`(「AIに質問」タブの4問目用、質問文ベース)とは
  プレースホルダが異なる別ファイル(`{{original}}`/`{{corrected}}`/
  `{{explanation}}`、行ベース)であり、混同しないこと。
- **トリガーのタイミング(2026-07-29、実装当日中に片桐の指示で変更)**:
  当初は④の`.apkgをダウンロード`(`onDailyExport()`)時点で発火する実装に
  していたが、「AIに質問タブは生成させた時点で習熟用タブに飛ばしている」
  ことと足並みを揃えたいとの指示を受け、**②「AIに添削させてシートに追加」
  (`onDailyCorrect()`)の成功直後**に変更した。これはデスクトップ版の
  実質的な挙動(直接入力→①シートから読み込むへの自動連鎖)にも一致する
  タイミングであり、「AIに質問」タブの4問目生成(`onAiAskGenerate()`が
  3問生成の直後に習熟用4問目も生成する)と同じ即時性になった。
  `generateShuujukuCandidatesFromRows(rows, status)`(`app.js`)は
  `onDailyCorrect()`内、`correctEnglishText()`→`appendCorrectionRows()`→
  `refreshDailyPending()`の後に呼ばれ、対象行は「今回シートへ追記した行
  (`corrections`と`appendCorrectionRows()`が返す`newIds`をゼップして
  組み立てる)のうち`category !== '誤りなし'`のもの」(誤りが無ければ
  抽出すべき文法パターンが無いため)。`onDailyExport()`側の呼び出しは
  削除済み(重複呼び出しにしない。1つのイベントでのみ発火する設計)。
- **非ブロッキング**: Gemini APIキー未設定、または行ごとの生成失敗があっても
  シート追記自体は成功として扱う(「AIに質問」タブの4問目生成と同じ設計)。
  成功件数・失敗件数はステータス文言に追記される。
- **重複の扱いはデスクトップ版と同じく「常に追加、一覧で警告表示」方式**:
  `app.js`の`shuujukuDuplicateIndices()`(source_topic基準)が既存の仕組みで
  検出・⚠表示する(pattern類似度によるファジー重複検出はデスクトップ版のみで
  Web版には元々無く、これは今回のスコープ外)。
- **テスト**: `tools/test_web_ui.mjs`のセクション[17](②添削→シート追記)に、
  シート追記成功直後にGeminiが呼ばれ、習熟用(音読)ストックに
  `source_kind: 'dailyconv'` / `source_topic: 追記した行のID`を持つ項目が
  追加されることを検証するアサーションを追加した(`FAKE_SHUUJUKU_FROM_ROW`)。
  **添削(`correctEnglishText`)と習熟用候補生成(`callGemini`)は同一tick内で
  連続して発火しうるため、`geminiCalls`(全体の呼び出し回数)を経過観察する
  poll中に「添削は1回だけ」を検証しようとすると値のスナップショットが
  レースする(実際に一度このレースで誤って失敗させてしまった)。添削の
  リクエストボディだけが`system_instruction`(構造化出力)を含むことを目印に
  `correctionCalls`という別カウンタで区別するようにした**。`npm test`
  (6本)全てが通過することを確認済み(2026-07-29)。

### Web版のDailyConversation(スプレッドシート連携、2026-07-29実装)

Web版から「添削結果」スプレッドシートを直接読み書きできるようにしたもの。
デスクトップ版のDailyConversationタブと同じ①〜④の流れをブラウザだけで行う
(①Googleログイン → ②英文入力→AI添削→シートへ追記 → ③未出力行の一覧 →
④.apkg出力→「Anki出力済み」マーク)。実装・自動テストは完了しており、
**①②(ログイン・シート読み込み)は片桐の実機で動作確認済み**(2026-07-29)。
③④(添削→シート追記、apkg出力→Anki出力済みマーク)の実機確認はまだ。

#### 認証方式(2026-08-05に(A)を追加。現在は2方式が併存)

⚙設定の「ログイン維持用 Worker の URL」(`oauth-worker-url`)が設定されて
いるかどうかで、`getAccessToken()`が自動的に切り替える。

- **(A) 認可コードフロー + PKCE + リフレッシュトークン**(Worker URL設定時、推奨)
- **(B) GIS token client**(Worker URL が空。2026-07-29〜の従来方式、フォールバック)

**(B)を最初に選んだ理由と、その限界**: Googleの「ウェブ アプリケーション」型
クライアントは認可コード→トークン交換に client_secret を要求する
(client_secretをブラウザに置くことはできない)。「Desktop/Installed app」型なら
PKCEのみで交換できるが、リダイレクトURIがlocalhostに限られるためGitHub Pages
では使えない。そのため、client_secret不要でバックエンドも不要な唯一の正規
ルートである`google.accounts.oauth2.initTokenClient`を採用した(2026-07-29、
片桐が選択)。ただし**この方式は仕様上リフレッシュトークンが発行されない**ため、
アクセストークンの寿命(約1時間)が切れるたびに実質ログインし直しになる。
「1時間しか持たない」のはコード側では解消できない仕様上の制約であり、
2026-08-05に片桐から改善要望を受けて(A)を追加した。

**(A)の構成**: client_secretを預かるだけの小さな中継(Cloudflare Worker、
リポジトリの`worker/`)を置くことで認可コードフローが成立し、リフレッシュ
トークンを受け取れる。アクセストークンが切れても利用者の操作なしに裏で
取り直せるため、ログインが長持ちする。

1. ログインボタン→Googleの同意画面へ**ページ遷移**(`beginAuthCodeFlow`)
2. `?code=...`を付けてこのページへ戻る
3. `completeAuthCodeFlowIfReturning()`(`init()`から呼ばれる)がWorkerの
   `/token`へcodeを送り、アクセストークン+リフレッシュトークンを得る
4. 以降、期限切れ時は`/refresh`で無言で再取得(`refreshAccessToken`)

- **`access_type=offline`と`prompt=consent`の両方が必須**。どちらかが欠けると
  Googleはリフレッシュトークンを返さず、症状としては「ログインし直しても
  結局すぐ切れる」という分かりにくい形で現れる(`test_sheets.mjs`の[6]で
  この組み合わせを固定してある)。
- **リダイレクトURIはGoogle Cloud Console の「承認済みのリダイレクト URI」に
  完全一致で登録が必要**(末尾スラッシュまで)。(B)では不要だった項目なので、
  (A)へ移行する際の最初のつまずきどころ。値は`redirectUri()`が返す
  「クエリ・ハッシュを落とした現在のページ」。
- **トークンの保管場所**: アクセストークンは**メモリ上のみ**(両方式共通、
  期限の1分前`EXPIRY_MARGIN_MS`には切れたものとして扱う)。リフレッシュ
  トークンだけは**localStorage**(`anki_tool_google_refresh_token`)。
  ページを閉じてもログインを保つには永続化が避けられないための判断で、
  XSSで持ち出されうるトレードオフは受け入れている。
  `clearAccessToken()`(401時、アクセストークンのみ破棄)と
  `signOut()`(ログアウト、リフレッシュトークンごと破棄)を**別関数にして
  ある**ので、混同しないこと。
- **`invalid_grant`を受けたら保存済みリフレッシュトークンを必ず捨てる**
  (`refreshAccessToken`)。捨てないと以後ずっと同じエラーを繰り返して
  復帰できなくなる。**OAuth同意画面が「テスト」ステータスのままだと、
  Googleの仕様でリフレッシュトークンは7日で失効する**(片桐は2026-08-05
  時点で「テスト」のまま進める選択をした。なくすには「本番環境」への公開が
  必要で、その場合は初回に「確認されていません」警告画面が出る)。
- **クライアントIDの出所**: (A)ではWorkerの`GET /config`が唯一の出所
  (アプリ側の`google-client-id`欄は(B)専用)。両方に同じ値を設定させると
  食い違う事故が起きるため、意図的に一本化してある。
- ページ遷移をまたぐため、`app.js`の`saveStateBeforeAuthRedirect()`/
  `restoreStateAfterAuthRedirect()`が「開いていたタブ」と
  「DailyConversationの入力途中の英文」をsessionStorageへ待避する
  (ストック類はlocalStorageなので失われない)。
- スコープは両方式とも`https://www.googleapis.com/auth/spreadsheets`
  (readonlyではないのは、添削結果の追記と「Anki出力済み」のマークを行うため)。
- **Worker側**: `worker/src/index.js`(`/config`・`/token`・`/refresh`の3本、
  ステートレス)、`worker/wrangler.toml`、デプロイ手順は`worker/README.md`。
  `GOOGLE_CLIENT_SECRET`は`wrangler secret put`で登録し、**リポジトリには
  絶対に置かない**(`.gitignore`で`worker/.dev.vars`等も除外済み)。
  CORSの許可オリジンは`ALLOWED_ORIGINS`で絞ってある。
- **デプロイ状況(2026-08-05)**: (a) Cloudflareアカウント作成、
  (b) OAuthクライアントへの**リダイレクトURI**追加(`/`と`/index.html`の2つ)、
  (c) Workerのデプロイとシークレット登録、まで完了済み。
  URLは `https://anki-tool-oauth.anki-tool-oauth-worker.workers.dev`
  (本番で`/config`の応答・CORSの絞り込み・404を確認済み)。
  残りは (d) Web版の⚙設定へこのURLを入力するだけ。
  **`workers.dev`のサブドメインがWorker名と紛らわしい**点に注意
  (Worker名`anki-tool-oauth`に対しサブドメインが`anki-tool-oauth-worker`で、
  同じ語が2回続く。実際「URLが出てこない」という報告があったが、
  デプロイは最初から成功しており、手順書の例
  `anki-tool-oauth.<サブドメイン>.workers.dev`と見比べて気づけなかっただけ
  だった)。(A)を使わない場合は従来どおり(B)のまま動く。
- **リダイレクトURIは2つ登録してもらうこと**(2026-08-05): `redirectUri()`は
  「いま開いているページのURL(クエリ・ハッシュを除く)」をそのまま使うため、
  `.../ANKI-OutputTOOL/`と`.../ANKI-OutputTOOL/index.html`で**別々の値**に
  なる。ブックマークやホーム画面のアイコンがどちらの形かは分かりにくく、
  片方しか登録していないと「PCでは入れるのにスマホでは`redirect_uri_mismatch`」
  という切り分けにくい失敗になる。`worker/README.md`に両方を記載済み。
- **401時のアクセストークン自動リトライ**(`sheetsFetch`、2026-08-05追加):
  Worker方式はリフレッシュトークンを持っているのに、以前は401のたびに
  「もう一度同じ操作をしてください」と手動の再実行を求めており、長い操作
  (添削→シート追記→習熟用生成)の途中で期限が切れると最初からやり直しに
  なっていた(「ログインが長持ちする」という(A)の狙いが体験として完成して
  いなかった)。`sheetsFetch`が401を受けたら`clearAccessToken()`→
  `refreshAccessToken()`→**新しいトークンで1回だけ再送**する。
  - 取り直す条件は`canSilentlyReauth()`(Worker URLが設定済み **かつ**
    リフレッシュトークンを保存済み)。**従来方式(B)では自動リトライしない**
    ——取り直しに同意画面・ポップアップが要るため、利用者が操作していない
    のに勝手にポップアップが出ることになる。
  - `getAccessToken()`が`lastAuthOptions`(workerUrl/clientId)をモジュール
    変数に覚えており、`sheetsFetch`はそれを見て判断する(API部の関数は
    accessTokenを引数で受け取る純粋な関数、という既存の設計を崩さないため)。
  - リトライは**1回だけ**。それでも401なら従来どおり`SheetsAuthError`を
    投げる(無限ループにしない)。`describeSheetsError`の401メッセージも
    「自動での取り直しに失敗した状態」を前提に、手動での再ログインを
    案内する文面へ変更した。
- **`isSignedIn()`には現在のWorker URLを渡すこと**(2026-08-05): 引数無しだと
  「Worker URLを消した/変えた後に残っているリフレッシュトークン」だけで
  ログイン済みと表示してしまい、実際は方式(B)へ落ちるため表示と挙動が
  食い違う。リフレッシュトークンはWorker経由でしか使えないため、Worker URLが
  空のときはアクセストークンの有無だけで判定する。
- **403 `ACCESS_TOKEN_SCOPE_INSUFFICIENT`は「シートの共有設定」の問題ではない**
  (2026-08-13、実機で発生)。Googleの同意画面は**権限ごとにチェックボックスが
  分かれており**、スプレッドシートの項目をオフのまま「続行」を押すと
  `openid email`だけのトークンが発行され、シートを読む段階でこの403になる。
  同意画面が「テスト」ステータスのためリフレッシュトークンは7日で失効する
  ——つまり**この取り違えは週1回のログインのたびに起こりうる**。
  - **自力では復帰できない形だった**: 発行されたリフレッシュトークンも同じ
    足りないスコープを持つため、無言の取り直しが延々と同じ403を返す。
    しかも403は`sheetsFetch`の401自動リトライの対象外。そこで
    `isScopeInsufficient()`(`docs/lib/sheets.js`)で判定し、
    **`signOut()`で保存済みリフレッシュトークンごと捨ててから
    `SheetsAuthError`を投げる**(次のログインで同意画面をやり直させる)。
  - `describeSheetsError`の403分岐は、汎用の`insufficient`/`permission`より
    **前に**このスコープ判定を置くこと。順序を戻すと、以前と同じ
    「シートの共有設定とアカウントを確認してください」という**対処しても
    直らない案内**に戻る(実際にこれで片桐を共有設定の確認へ誘導してしまった)。
  - 回帰テストは`test_sheets.mjs`の[2]。

#### 新規デバイスの設定を最小化する仕組み(2026-08-05追加)

片桐から「APIやスプレッドシートIDなどを全部個別に入力するのが、新規デバイスで
かなり面倒」との指摘を受けた対応。以前は新しいPC・スマホで使い始めるたびに
**最大8項目**を手入力する必要があった。現在は**ページを開いてログインを
押すだけ**で使える。

- **鶏と卵の問題**: 同期でまとめて配れば済むように見えるが、
  「Worker URL」と「スプレッドシートID」だけはログイン・同期より前に必要なため
  同期では解決できない。この2つをどう配るかが設計の要点だった。
- **Worker URL はアプリに埋め込む**(`DEFAULT_OAUTH_WORKER_URL`、`docs/app.js`)。
  公開しても害が無い(URLを知っているだけでは秘密は取り出せない)。
  ⚙設定の入力欄で上書きでき、Cloudflare障害時に従来方式へ退避できる。
- **残りは Worker の `GET /appconfig` が配る**(`worker/src/index.js`)。
  スプレッドシートID・シート名・Gemini APIキー・Cloud TTS APIキーを
  Workerのシークレットとして登録しておき、ログイン後に受け取る
  (`sheets.fetchAppConfig` → `app.ensureAppConfigLoaded` → `applyRemoteAppConfig`)。
- **なぜ`_AppSync`(スプレッドシート)ではなくWorkerに置くのか**: あのシートには
  デスクトップ版のサービスアカウントが編集者権限を持っており、その鍵JSONは
  Google Drive同期フォルダに仮置きのまま(「今後の拡張候補」参照)。課金対象の
  APIキーは秘密情報用に作られた場所(Cloudflareのシークレットストア)に置く。
  副次的な利点として、**キーの入れ替えがWorker側の1箇所で済む**。
- **`/appconfig` は必ず本人確認を通してから返す**(`verifyAccessToken`)。
  `/config`(クライアントIDのみ)と違い秘密を返すため。CORSはブラウザ内の
  JavaScriptしか縛れず、curl等の直接呼び出しは防げない(実際に本番の
  `/config`をcurlで叩けることを確認済み)。Googleの`tokeninfo`で
  (1)トークンが有効 (2)**このアプリのクライアントID向けに発行された**
  (aud/azpの照合) (3)メールが`ALLOWED_EMAIL`と一致し確認済み、の3点を検証する。
  - **`ALLOWED_EMAIL`未設定なら誰にも返さない(fail closed)**。ここが開いていると
    「ログインさえすれば誰でもAPIキーを取得できる」状態になる。
  - このためスコープに`openid email`を追加した(`OAUTH_SCOPE`、`docs/lib/sheets.js`)。
    **スコープを増やすと同意画面がもう一度出る**(追加時の一度きり)。
    これが欠けるとtokeninfoがメールを返さず本人確認できないため、
    `test_sheets.mjs`でスコープに含まれることを固定してある。
  - Worker側で未登録の項目は`null`を返し、**アプリ側は反映しない**
    (端末で手入力した値を消さないため)。
- **「画面で調整する設定」はWorkerに入れない**(Geminiモデル名・TTS音声/言語/
  音量ゲイン/日本語除外)。Workerに入れると変更のたびに再デプロイが必要になる。
  これらは秘密ではないので`_AppSync`の`app_settings`行で同期する
  (`SYNCED_SETTING_FIELDS`/`collectLocalSettings`/`mergeRemoteSettings`)。
  ストックと違い**項目ごとのマージはせず**`updated_at`が新しい方をまとめて
  採用する(数個の独立した値であり、複雑なマージに見合う利点が無いため)。
- **チェック順序の変更に注意**: `requireSheetsAccess`/`runSync`/
  `autoPullOnStartup`は、以前「スプレッドシートIDの有無 → ログイン」の順で
  見ていたが、IDがログイン後に配られるようになったため**順序を逆にした**。
  この順序を戻すと、新しい端末での初回だけ必ず失敗する。
- **`/appconfig`の失敗を黙って握り潰さないこと(2026-08-19修正)**: 「スマホの
  Chromeでログインしても必要なAPIキーなどが自動で入ってこない」と報告された。
  調査の結果、**Worker側は正常**(本番の`/appconfig`はダミートークンに401を
  返し=`ALLOWED_EMAIL`登録済み、`wrangler secret list`で`SPREADSHEET_ID`/
  `GEMINI_API_KEY`/`TTS_API_KEY`も登録済みであることを確認)。問題は
  `ensureAppConfigLoaded`(`docs/app.js`)側にあり、失敗しても
  `console.warn`だけで**画面には一切出さず**、しかも`appConfigLoaded = true`を
  立てて諦めていた。この2つが重なると次のようになる:
  - 利用者から見ると「ログインは成功したのに設定が入らない、理由も分からない」
    という手詰まりになる(原因はどれも端末側で対処できるものなのに、
    どれなのかが分からない)。
  - 起動直後の1回が失敗すると、そのページを開いている間は
    **「🔄 同期」を押しても DailyConversation を使っても二度と取りに行かない**。
    再ログインしても直らないため、ページを開き直すしかなかった。
  - 修正: 失敗時は`appConfigLoaded`を立てず、代わりに`appConfigFailed`を立てる。
    **このフラグを見るのは`autoPullOnStartup`(`{auto: true}`で呼ぶ)だけ**で、
    片桐が押した操作(`runSync`/`requireSheetsAccess`)からは何度でも再試行する。
    失敗理由は`appConfigErrorMessage()`で通知バナー(`header-auth-status`、
    `data-log`付きなので⚙設定の「ログ」にも残る)へ出す。
    `onHeaderSignOut`は両フラグを倒す(別アカウントで入り直したときに、前の
    アカウントでの結果を引きずらないため)。
  - **スマホで最も疑わしいのは「別のGoogleアカウントでログインしている」**
    (Chromeの既定アカウントがPCと違うことが多い)。この場合Worker側は
    `ALLOWED_EMAIL`と一致しないトークンを403で拒否する——シートの共有設定や
    APIキーの問題ではないので、403の文言はアカウントの確認へ誘導している。
    次点は**ブラウザが古いapp.jsをキャッシュしている**ケース(⚙設定の先頭に
    出る版で切り分ける)。
  - UI操作・実機依存のため自動テストは追加していない(2026-08-05のD/E/F/Hと
    同じ扱い)。Worker側の本人確認は`test_worker.mjs`の[5]で既に固定済み。
- **`/appconfig`がブラウザから一度も成功していなかった(2026-08-19、真の原因)**:
  上の「黙って握り潰さない」修正で理由が画面に出るようになり、正体が分かった。
  **Workerの`corsHeaders()`の`Access-Control-Allow-Headers`が`Content-Type`
  だけで、`Authorization`が抜けていた**。
  - `GET /appconfig`は`Authorization: Bearer ...`を付けるため単純リクエストに
    ならず、ブラウザは先に`OPTIONS`でプリフライトを投げて
    `Access-Control-Request-Headers: authorization`の許可を求める。許可リストに
    無いので**ブラウザが本リクエストを送る前に握り潰す**。アプリ側には
    `fetch`の失敗(「Workerへ接続できませんでした: Failed to fetch」)としか
    見えず、CORSが原因だと分からなかった。
  - つまり**追加(2026-08-05)から2026-08-19まで、この経路は一度も動いていない**。
    気づけなかったのは、PCには既に手入力済みの値がlocalStorageにあって
    困らなかったから。新しいスマホが初めてこの経路に依存して発覚した。
  - **curlでの疎通確認では絶対に見つからない**(curlはCORSを無視するので
    `/appconfig`は普通に401/200を返す)。実際、調査の最初にcurlで叩いて
    「Worker側は正常」と判断しかけた。**検証するときは必ず`OPTIONS`を、
    `Origin`と`Access-Control-Request-Headers: authorization`を付けて
    投げること。**
  - 回帰テストは`test_worker.mjs`の[1]。Nodeから`worker.fetch()`を直接呼ぶ
    だけではCORSの強制が働かないため、**返ってくるヘッダーの中身そのものを
    見る**しかない(このテストがヘッダー文字列を検査しているのはそのため。
    実際に元のコードへ戻すと落ちることを確認済み)。
  - 併せて`Access-Control-Max-Age`を86400→600へ下げた。同種の取り違えを
    直しても、その間ブラウザが古い許可リストを使い続けて「直したのに直らない」
    ことになるため(Chromeは最大2時間に丸めるとはいえ、待たされる理由が
    分かりにくい)。このアプリの呼び出し回数ならプリフライトが増えても無視できる。

#### 実装(Web版DailyConversation)

- `docs/lib/sheets.js`: 認証部とAPI部を明確に分けてある。API部
  (`fetchPendingRows`/`appendCorrectionRows`/`markRowsAsExported`)は
  accessTokenを引数で受け取る純粋な関数なので、`test_sheets.mjs`が
  GISを一切読み込まずにfetchモックだけで検証できる。
  **デスクトップ版と同じ責務分担を守ること**: このモジュールは読み取りと
  「Anki出力済み」列の書き込み・新規行の追記だけを行い、行の削除・他の列の
  書き換えは一切しない。
- `docs/lib/dailyconv.js`: `processSheetRows()`(「誤りなし」除外+ID重複
  除去)・`buildFieldsReadyItems()`(9フィールドへの合成)と、ローカル除外
  リスト(`daily_pending_exclusions.py`のWeb版、保存先はlocalStorage)。
- `docs/lib/gemini.js`: `correctEnglishText()`/
  `consolidateNoErrorCorrections()`を追加。この対応で、リトライ・エラー
  日本語化を担う`postGeminiRequest()`を`callGemini()`から切り出し、
  構造化出力(system_instruction+responseSchema)のリクエストも同じ経路を
  通るようにした。
- `docs/app.js`: DailyConversationタブは**他タブと共通の
  `TAB_CONFIG`/`onExport`/`onDeleteSelected`の枠組みに載せていない**。
  候補の実体がlocalStorageのストックではなくシートそのものであり、
  「削除」の意味(ローカル除外)も「出力」の後処理(シートへのマーク)も
  他タブと異なるため。デスクトップ版のtts_gui.pyが同じ理由で
  DailyConversationタブだけ別実装を持っているのと同じ判断。
- **共有カード定義に`daily`を追加**(`tools/export_shared_card_defs.py`の
  `build_daily_def()`)。guidは`genanki.guid_for('dailyconv', シートのID列)`
  で**値を正規化しない**ため、word等の`dedup_key`方式(小文字化+trimする)
  ではなくcompound方式(`item_keys: ["id"]`)で表現している。
  またこのカード種別だけがノートにタグ(`source::gemini_dailyconv`)を持つ
  ため、`card_def.tags`という項目を新設して`docs/lib/apkg.js`の
  `tagsFieldFor()`がデータ駆動で読むようにした(JS側にカード種別ごとの
  分岐を持ち込まないため。guid_scheme/due_schemeと同じ考え方)。

#### 注意点(Web版DailyConversation)

- **`.apkg`の生成に成功してから「Anki出力済み」をマークする**(デスクトップ版
  と同じ2段階設計)。順序を入れ替えると、生成に失敗した行が出力済みになって
  二度と一覧に出てこなくなる。
- **`onDailyExport()`の後処理は生成本体とは別の`try`に分けてある**
  (2026-08-05修正)。以前は同じ`try`に入っており、`markRowsAsExported`が
  401やネットワークで失敗すると「.apkgの生成に失敗しました」と表示されて
  いた。実際にはファイルはダウンロード済みなので、片桐が「失敗した」と
  読んで再出力する導線に乗りやすく、無駄なTTS/Gemini消費や二重マークに
  つながる。**後処理側のエラーメッセージは「apkgは出力済み」を先に伝える
  こと**(再出力しなくてよいと分かるように)。
- `tools/dump_python_apkg.py`は`--card-def daily`のときだけ、標準入力で
  受け取るのが「生成済みのitem」ではなく**シートの生の行**になる
  (`process_sheet_rows`による除外もPython側で行われる)。そのため
  `verify_web_parity.mjs`の`verifyCardDef()`には、ラベル表示用の配列を
  別に渡す`labelItems`引数を追加してある(ノートiと入力items[i]が
  1対1に対応しないため)。
- `process_sheet_rows()`はID重複時に`print()`で警告を出すため、
  `dump_python_apkg.py`は`contextlib.redirect_stdout(sys.stderr)`で
  囲んでいる(でないと出力するJSONが壊れる)。
- **実機確認(2026-07-29)でログイン・シート読み込みまで動作することを
  確認した**。片桐から「一覧の物量が増えるのでスクロール可能にしたい、
  重複や誤りなしなどをフィルターできるようにしたい」という追加要望を
  受け、以下を実装した:
  - **一覧のスクロール化**: `.stock`クラス(単語/AIに質問/習熟用/
    DailyConversationの4タブが共有する`<ul>`)に`max-height`+
    `overflow-y: auto`を追加。1箇所の変更で4タブ全てに効く。
  - **原文重複の検出とフィルター**: `app.js`の`dailyDuplicateOriginalIds()`
    が、「原文」を正規化(trim+空白圧縮+小文字化)して複数行に一致する
    ものを検出する(IDはuuid4のため通常重複しないが、Googleフォーム経由・
    直接入力経由で同じ英文が二重投稿されることがあるための対応、
    `daily_pending_exclusions.py`が対処している問題と同種)。一覧上部の
    チェックボックス2つ(「誤りなしを隠す」「重複の可能性がある行のみ
    表示」、既定は両方OFF)で表示だけを絞り込める(シート・除外登録には
    一切影響しない、`renderDailyPending()`内で毎回再計算)。
  - **選択のID化**: フィルターで表示行が絞られると描画順序と
    `dailyPendingRows`のインデックスが一致しなくなるため、
    `buildStockRow`の各行チェックボックスに`data-row-id`を持たせ、
    `checkedRowIdsOf()`(新設)でID経由で選択項目を特定するよう
    `onDailyExcludeSelected()`を変更した。**2026-07-29に単語/AIに質問タブへも
    出力済みフィルターを追加した際、同じ問題(フィルターで表示行が絞られると
    位置ベースでは壊れる)がこの2タブにも波及したため、位置ベースだった
    `checkedIndicesOf`は廃止し、`onDeleteSelected()`(単語/AIに質問/習熟用
    共通)も含め全タブを`checkedRowIdsOf()`に統一した**(習熟用はフィルターを
    持たないが、統一のため`rowId`は付与している)。

### 出力済みタグ管理・フィルター永続化・リセット(2026-07-29追加)

片桐から「単語・AIに質問タブでは`.apkg`出力してもストックからカードが
消えず、次に別の単語・質問を生成して再度出力すると既出力分と新規分が
毎回一緒にバンドルされて紛らわしい」との指摘を受けて追加した
(習熟用タブは出力成功時にストックを空にする既存の2段階設計のままでよいとの
回答だったため変更していない)。

- **`onExport(tabKey)`の変更(単語/AIに質問、核心の修正)**: 出力対象を
  `cfg.stock`全体ではなく`cfg.stock.filter(item => !item.exported_at)`
  (まだ出力していない項目)に変更した。`buildApkg()`が成功した後、対象に
  なった項目(`.filter()`が返す同一オブジェクト参照の`Set`で判定、
  インデックス計算は不要)へ`exported_at`(ISO文字列)を設定して
  `cfg.setStock()`→`cfg.render()`する2段階設計(デスクトップ版の
  `mark_exported`と同じ考え方。生成に失敗した項目は次回も出力対象に残る)。
  カード自体は削除しない。
- **`buildStockRow()`の`tags`を拡張**: 従来は文字列配列(すべて警告色
  `.dup-tag`)だったが、`{text, kind: 'done'}`形式も受け付けるようにし、
  `kind === 'done'`のときは警告色ではない`.done-tag`(`--sub`系の配色)を
  使う。「✓ 出力済み」は問題ではなく単なる状態表示のため、既存の
  「⚠ 重複」等と視覚的に区別している。
- **「出力済みを隠す」フィルター**(単語/AIに質問、既定ON): `item.exported_at`が
  真の項目を`render*Stock()`で非表示にする。全件フィルターに隠れた場合は
  「すべて出力済みです。」という専用の空表示メッセージを出す(でないと
  理由不明の空リストになる)。
- **「出力済み履歴をリセット」ボタン**(`onResetExported(tabKey)`): 確認の後
  ストック内全項目の`exported_at`を消す(分割代入`const {exported_at, ...rest} = item`)。カードは削除しない。
- **DailyConversationの3つ目のフィルター**: シート側の「Anki出力済み」列
  マーク(④のチェックボックス、`markRowsAsExported`)とは独立に、
  「このブラウザで少なくとも一度は`.apkg`に含めて出力した」ことを
  `dailyconv.js`の`loadExportedIds`/`addExportedIds`/`clearExportedIds`
  (localStorageキー`anki_tool_daily_exported_ids`、既存の除外リストと
  並行する実装)でローカル記録する。④のチェックボックスをOFFにして
  出力した場合やシート書き込みが失敗した場合でも、③の一覧に残り続ける
  行のうち「実は既に一度カード化した」ものを「出力済み(このブラウザで
  記録)を隠す」フィルター(既定ON)で見分けられるようにするための保険。
  `onDailyExport()`は`.apkg`生成に成功した直後、④のチェックボックスの
  状態に関わらず必ずこの記録を行う。「出力済みの印を外す」ボタンは
  このローカル記録だけを消し、シートの「Anki出力済み」列には一切触れない。
- **DailyConversationの出力対象も「まだ出力していない行だけ」に揃えた
  (2026-08-06)**: それまで`onDailyExport()`は`dailyPendingRows`(表示
  フィルター適用**前**)を丸ごと出力しており、**一度出力して一覧から
  消えた行が毎回また出力され、TTSも作り直されていた**(「出力済み(この
  ブラウザで記録)を隠す」が既定ONなので、通常運用でほぼ必ず該当した。
  Anki側はguidが同じで上書き更新されるため実害は無いが、時間とAPI料金が
  毎回かかる)。画面の説明「ここに出ているものが③の出力対象です」とも
  食い違っていたため、単語/AIに質問の`onExport`と同じく
  `loadExportedIds()`で除いてから`processSheetRows()`に渡す方式に変更。
  除いた件数は完了メッセージに出す。もう一度出したい場合は②の
  「出力済みの印を外す」で戻せる(この逃げ道が実際に効くことも
  `test_web_ui.mjs`の[23]で固定した)。
- **フィルターチェックボックスの永続化(全タブ共通)**: 新設の
  `bindPersistentCheckbox(id, defaultValue, onChange)`(`app.js`)が
  localStorageキー`anki_tool_filter_<id>`で状態を保存・復元する。
  `bindEvents()`内、各タブの初回描画(`render*Stock`/`renderDailyPending`)
  より前に呼ぶ必要がある(復元した値を初回描画に反映させるため)。
  (※以前はここに「`FILTER_STORAGE_PREFIX`定数は`init()`呼び出しより前に
  置くこと」というTDZの注意があったが、**2026-10-05に`init()`の呼び出しを
  `app.js`の末尾へ移した**ので、モジュール直下の定数はどこに置いてもよく
  なった。下記「2026-10-05の改修」を参照。)

### 習熟用タブの直接入力(2026-08-06追加、Web版のみ)

「文章を載せたら、**それが正しい場合に限り**、同じ文法の別の文章を2つ生成して
カードにしたい」との要望への対応。習熟用タブに初めて直接の入力欄ができた
(従来は「AIに質問」の4問目とDailyConversationの添削からしか増えなかった)。

- **正誤の判定は`correctEnglishText()`を使い回す**(`onShuujukuGenerate`、
  `app.js`)。`category === '誤りなし'`の文だけを`generateShuujukuItemFromSentence()`
  (`lib/gemini.js`、プロンプトは`docs/shared/shuujuku_sentence_prompt.txt`)へ
  渡す。**ここに独自の正誤判定を作らないこと**——添削の`system_instruction`は
  Apps Script(Googleフォーム経路)と意味的に同一に保つルールがあり、独自判定を
  足すと3つ目の採点基準が生まれて「DailyConversationでは誤り、習熟用では正しい」
  という食い違いが起きる。副産物として、弾いた文の理由(explanation・カテゴリ)を
  そのまま表示できる。
- **`consolidateNoErrorCorrections()`は通さないこと**(実装中に踏みかけた罠)。
  あれは「誤りなし」の複数文を`original`を改行で連結して**1行にまとめる**関数で、
  シートに「1送信=1行」で書き込むためのもの。ここで通すと、正しい文を3つ
  入力しても「3文が連結された1枚」のカードになる。
- **examples は「入力文 + 生成された別の例文2つ」の3つ**(片桐の指示で元の文脈も
  残す)。**入力文はAIの出力からではなく、渡した文字列をそのまま先頭に置く**
  ——AIに「入力文もそのまま返して」と頼むと言い換え・大文字小文字の変更の
  余地が残るため、日本語訳(`sentence_ja`)だけを受け取って組み合わせる。
- `source_kind`に3つ目の値`'sentence'`が増えた(既存は`'chat'`/`'dailyconv'`)。
  `source_topic`は正規化した入力文。guidは
  `compound(prefix='shuujuku', keys=[source_kind, source_topic])`なので
  **カード定義もapkg側も無変更**で、重複検出(`source_topic`基準)・同期も
  そのまま効く。
- 誤りのある文は**カードにせず、DailyConversationタブの入力欄へ転記する**
  (`transferToDailyInput()`、2026-08-06に片桐の指示で告知だけ→自動転記に変更)。
  あちらに「添削→シート追記→習熟用カード自動生成」の導線が既にあり、ここに
  「添削後の文で作る」まで持たせると機能が重複するため、誤り文の受け皿は
  あちらに寄せる。あちらは元々「自分の誤りを記録する場所」なので、
  誤り文がそこに入るのは自然な流れという判断。
  - **タブの自動切り替えはしない**(結果メッセージを読んでいる最中に画面が
    飛ぶのを避ける)。転記した旨をメッセージで伝えるに留める。
  - **既存の入力内容は消さずに追記**する(打ちかけの文を失わないため)。
    ログインは不要(テキストを入れるだけ)。
  - **二重転記の防止は2つ必要**(2026-08-06のレビューで判明。当初は
    「入力欄の現在の中身に同じ**行**があるか」だけを見ており不十分だった。
    根本原因は、転記済みかどうかの記憶を入力欄の現在値だけに頼っていたこと):
    1. `transferredToDaily`(このセッション中に転記した文の集合)。添削に
       成功すると`onDailyCorrect`が入力欄を空にするため、これが無いと
       習熟用タブに残った誤り文でもう一度生成したときに**同じ文が再び転記され、
       シートに重複行ができる**(無駄なGemini呼び出しにもなる)。ページを
       再読み込みすれば消えるが、その時は両方の入力欄も空なので取りこぼさない
       (localStorageに残すと、意図して消した文を二度と転記できなくなる)。
    2. 行単位ではなく**正規化した本文への部分一致**で判定する。このタブは
       「複数文を1行にまとめて入力」を明示的に認めているため、行比較では
       その中に含まれる同じ文を検出できない。
  - **`onDailyCorrect`は入力欄を無条件に空にしないこと**(同レビューで判明)。
    添削は数十秒かかることがあり、その待ち時間中に習熟用タブが転記していると、
    それごと消えてしまう(習熟用タブ側は「転記しました」と表示したまま)。
    転記は末尾への追記なので、**送った分は先頭に残っている**——その分だけを
    取り除く。判別できない形(待ち時間中に片桐自身が編集した等)なら、
    消さずにそのまま残す(勝手に消して入力を失わせるより安全)。
- ボタン名は「カードを生成する」、その直下に赤字(`.caution`)で「正しい場合のみ
  生成する」旨を常設する(片桐の指示。押す前に条件が分かっていないと
  「入力したのにカードが増えない」と誤解されるため)。
- 複数文をまとめて入力できる(構造化出力が文ごとに分割する)。**判定は
  何文でも1回のAI呼び出し**。カード生成も2026-08-06にバッチ化したので、
  入力が何行でもAI呼び出しは**最大3回**(判定1回 + 英文のカード生成1回 +
  単語・表現のカード生成1回。10件を超えると`BATCH_SIZE`ごとに分かれる)。

#### 単語・句動詞など「完全な文ではないもの」の入力(2026-08-06追加)

片桐から「習熟タブで単語や句動詞など、完全な文ではないものが入力されたとき、
その表現を同じ文法構成で使ったサンプル英文を作って出力したい。ただし文法構造が
同じでも内容は別のものにしてほしい」との要望への対応。

**それまでの問題**: 単語・句動詞をそのまま`correctEnglishText()`にかけると、
文ではないので必ず「誤り」と判定され、カードにならずDailyConversationタブへ
転記されてしまっていた(この機能を入れる前の挙動)。

- 入力を行ごとに振り分ける(`looksLikePhrase()`、`docs/app.js`)。
  **文末に`.`/`!`/`?`があれば「文」、無ければ5語以下(`PHRASE_MAX_WORDS`)を
  「表現」**とする。語数の条件があるのは、句読点を打たずに文を書いても
  長ければ文として扱われるようにするため。
- **なぜAIに分類させずローカルで判定するのか**: 添削へ送る**前**に振り分ける
  必要があり(送ってしまうと必ず「誤り」になる)、AIに分類させると呼び出しが
  1回増えて、呼び出し回数を減らしてきた方針と逆行するため。取り違えは
  起こりうるので、**結果メッセージにどちらとして扱ったかを必ず出す**
  (気づいたら文末に「.」を付けて出し直せる。この逃げ道は画面の説明にも
  書いてあり、`test_web_ui.mjs`の[29]で固定してある)。
- プロンプトは`docs/shared/shuujuku_phrase_prompt.txt`(バッチ形式)。
  `generateShuujukuItemsFromPhrases()`(`docs/lib/gemini.js`)が使う。
- **入力表現は例文に流用しない**。文の経路(`generateShuujukuItemsFromSentences`)
  は入力文をそのまま1つ目の例文に置くが、単語・句動詞は文ではないので
  例文にできない。代わりに**その表現を含む例文を生成させる**(本数は下記)。
- 「同じ文法構造でも内容は別のもの」という要望は、プロンプトで
  「例文どうしは文法構成が同じでも内容(主語・場面・話題・語彙)をそれぞれ
  まったく別にすること」と明示し、**悪い例**(主語と目的語だけ差し替えた3文)
  まで書いて指示してある。
- **入力した単語・句動詞は、何件でもまとめて1枚のカードにする**
  (2026-08-06。当初は「1件=1枚」で実装したが、実機で2件入れて2枚できたのを見て
  片桐から「1つのカードで、例文の数が語句の数によって変わる想定だった」との
  指摘を受けて変更した。**英文の経路は従来どおり1文=1枚**)。
  例文数は`phraseExampleCount(件数)` = `min(max(3, 件数 + 2), 4)`で、
  1件→3 / 2件以上→4。
  プロンプトで「入力した表現が全体を通して必ず1回以上登場すること」を指示する。
  - **2026-10-26に上限を10から4へ戻した**(下の2026-08-06の記述は経緯として残す)。
    習熟用のノートタイプは2026-08-20のv2化で例文欄が I1Ex1〜I1Ex4 の**4枠**に
    なっており、5つ目以降はカードに載らずに黙って捨てられ、音声だけは合成して
    料金を払っていた。表現が多いときは1つの例文に複数の表現を入れさせる
    (共有プロンプトに明記)。1文に2つまでが目安なので、`phraseExamplesMayOmit()`は
    8件を超えたら警告する。AIの返す examples は`normalizeShuujukuExamples()`が
    `[[英文, 和訳], ...]`へ揃えて4つに切り詰める(オブジェクトや文字列が返ると
    出力時に例外になり、習熟用タブ全体が出力できなくなっていたため)。
  - (2026-08-06の記述)**上限を5から10へ引き上げた**。5だったのは「N枚×最大5例文」で応答が
    出力トークン上限を超える懸念からで、1枚にまとめた今その根拠はほぼ無い。
    むしろ**5のままだと6件以上入れたときに一度も例文に出てこない語句が出る**
    ——入力したものが黙って消えるのは、このアプリで一貫して避けている挙動。
  - 8件を超えると全語句を載せきれないため、`phraseExamplesMayOmit()`が
    結果に「一部の表現が例文に出てこない可能性があります」と警告する。
  - **`pattern`/`meaning`に改行やHTMLタグを入れさせないこと**。
    `shuujuku.js`の`renderItem`が`esc()`してから描画するので、`<br>`は
    そのまま文字として表示されてしまう。複数の表現は` / `区切りで1行に並べる
    ようプロンプトで指示している。
  - `source_topic`は各語句を正規化して**並べ替えてから**` | `で連結する
    (同じ語句を順番だけ変えて入れ直したときに、別カード扱いで二重に
    できないため)。
  - 出力はJSON配列ではなく**オブジェクト1つ**。1枚しか作らないので
    `alignBatchResults`によるindex対応付けもチャンク分割も不要になった。
  - テスト(`test_web_ui.mjs`の[29])は**送信したプロンプトの中身**と
    **カードが1枚にまとまること**を検証する。

- **区切りは改行のみ**(2026-08-06、片桐の選択)。カンマ・スラッシュを区切りと
  して扱う案もあったが、`ready, willing, and able` のようにカンマを含んで
  正しく1つである成句が壊れるため採らなかった(単語タブが既に「1行1件」で
  統一されていることとも揃う)。

  - ただし`give up, look forward to, put off`のように1行へ並べてしまうことは
    起こりうる。**この例外を入れないと語数が6を超えて「文」と判定され、
    添削で「誤り」になってDailyConversationタブへ転記され、カードが1枚も
    できない**という一番分かりにくい失敗になる。そのため
    `looksLikePhrase`は区切り記号(`,` `、` `/` `・`)を含む行を語数に
    関わらず「表現」として扱い、少なくとも1枚は作る。そのうえで
    `looksLikeMultipleEntries`が結果に「1行に複数の語句が並んでいるように
    見えます。区切りは改行のみです」と案内する。
  - この扱いなら**行き止まりが無い**: 誤って並べた場合は案内を見て入力し直せる
    し、カンマを含む正しい成句はそのまま1枚になる。長い文にカンマがあっても
    文末に「.」を付ければ従来どおり添削へ回る。
- デスクトップ版には入れていない(直接入力の機能自体がWeb版のみのため)。

#### すべて大文字の入力の自動修正(2026-08-06追加)

片桐から「習熟用タブですべて大文字だと誤り扱いになる。スペルが合っているなら
小文字に自動修正してカード生成を進めたい」との要望への対応
(補足で「小文字に自動修正というのは**カード生成時の話**」)。

- **添削へ送る前にこちら側で表記を直す**(`isAllUpperCase` /
  `normalizeAllCaps`、`docs/app.js`)。他の手が使えないための選択:
  添削のカテゴリは「文法 / 語彙 / 自然さ / 誤りなし」の4つだけで
  (`docs/shared/correction_response_schema.json`)、**大文字小文字の表記だけを
  表すカテゴリが無い**ため「大文字が理由の誤りだけ見逃す」という選び方が
  できない。かつ`system_instruction`はApps Script(Googleフォーム経路)と
  意味的に同一に保つルールがあるので、添削側に手を入れる選択肢も無い。
  送る前に直せば、スペルが正しければ素直に「誤りなし」になる。
- **単純な`toLowerCase()`では駄目**。文の場合
  `I HAVE BEEN WORKING HERE SINCE 2020.` → `i have been working here since 2020.`
  となり、**文頭の小文字と一人称の`i`という別の誤りを新たに作ってしまう**。
  `normalizeAllCaps(text, {asSentence})`が、文として扱う行では文頭
  (および`.`/`!`/`?`の後)を大文字に戻し、`\bi\b`を`I`へ直す
  (`\b`は`'`を語境界とみなすので`i'm`/`i've`/`i'll`/`i'd`もこの1行で直る)。
  単語・句動詞は小文字のままでよいので`asSentence: false`。
- **固有名詞は復元できない**(`TOKYO` → `tokyo`)。ローカルの規則では判別
  できないため、直した内容を必ず結果メッセージに「元 → 直した後」の形で
  出して確認できるようにしてある。
- **入力欄そのものは書き換えない**(打った内容が勝手に変わる驚きを避ける)。
  直した表記が使われるのはAIへ送る本文とカードの内容だけ。
- 小文字が1文字でも混ざっていれば手を触れない(`Give UP`はそのまま)。
  意図的な大文字表記を勝手に潰さないため。
- 単語側の`source_topic`は元々小文字へ正規化しているので、`GIVE UP`と
  `give up`のguidは元から同じ。この変更で重複カードが増えることはない。
- テストは`test_web_ui.mjs`の[29]。**添削・カード生成へ実際に送った本文**を
  検証する(直したつもりで送っていない、という取り違えを防ぐため)。
- デスクトップ版には入れていない(片桐の指示で「取り敢えずWeb版のみ」)。
  プロンプトは共有フォルダに置いてあるので、後から移植しても不一致は起きない。
- テストは`test_web_ui.mjs`の[28]。

### .apkg出力の同時実行を禁止(2026-08-06)

片桐から「**AIに質問でapkgを出力しながら習熟用タブでも同時に出力すると、
AIに質問の方がちゃんと出力されないのに『出力済み』になる**」と報告された。
調査の結果、原因の異なる2つの問題が重なっていた。

- **(A) ダウンロードの成否を確認する手段が無い**: ブラウザは1つのページが
  短時間に複数のファイルをダウンロードしようとすると、2つ目以降を確認
  プロンプトで止めたり黙って破棄したりする(Chromeの「複数のファイルの
  ダウンロード」許可、iOS Safariの不安定さ)。`downloadBlob`の`a.click()`は
  **破棄されても例外を投げない**ため、アプリからは成功と区別が付かず、
  そのまま`exported_at`を付けてしまう。**ダウンロード完了を知るブラウザAPIは
  無い**ので、そもそも同時に走らせないのが唯一の確実な対処。
  `beginApkgExport()`/`endApkgExport()`(`app.js`)で、出力中は
  `EXPORT_BUTTON_IDS`の4つ(単語/AIに質問/習熟用/DailyConversation)を
  まとめて押せない状態にし、モジュール変数`apkgExportInProgress`でも弾く。
  **呼び出し側は`beginApkgExport`がtrueを返したら必ず`finally`で
  `endApkgExport()`を呼ぶこと**(でないと以後どのタブからも出力できなくなる)。
  - **`disabled`属性は使わず`aria-disabled="true"`+CSS(`button[aria-disabled]`)で
    見た目だけ無効に揃えている(2026-08-06、片桐の指示)**。当初は`disabled`に
    していたが、「押せなくなるのは良いが、**その場合のみ**同時出力できない旨の
    メッセージを出してほしい」との要望を受けて変更した。ブラウザは無効な
    formコントロールへのクリックを**イベントとして配送しない**(祖先にも
    上がらない)ため、`disabled`のままでは押しても本当に何も起きず、理由を
    伝える機会が無い(=ただの反応しないボタンに見える)。`aria-disabled`なら
    クリックを受け取れるので、ハンドラ側の`rejectWhileExporting()`が
    そのタブのステータス欄に理由を出せる。支援技術にも「操作できない」と
    正しく伝わる。
  - `rejectWhileExporting()`は各出力関数の**先頭**で呼ぶこと。「カードが
    ありません」等の事前チェックより後ろに置くと、たまたま条件を満たさない
    タブを押したときに出力中であることが伝わらない。
- **(B) `onExportShuujuku`が出力中に増えた項目まで消していた**(同時に発見・
  修正): 後始末で`shuujukuStock`(現在値)をそのまま空にしていたが、習熟用
  ストックは「AIに質問」の4問目生成・DailyConversationの添削から**非同期に
  増える**。TTS付きの生成は数分かかることがあり、その間に増えた項目まで
  「出力済み」として削除し、**打ち消し記録にまで載せて他の端末からも消す**
  データ消失の恐れがあった(バックアップからしか戻せない)。開始時点の
  スナップショット`targets`を出力対象とし、後始末も参照比較で
  `targets`のぶんだけ取り除くよう修正した。単語/AIに質問の`onExport`は
  元からこの形(`pendingItems`のSetで参照比較)なので変更していない。

テストは`test_web_ui.mjs`の[27]。(a)出力中は全タブのボタンが`aria-disabled`に
なること、(b)`disabled`属性は**付けない**こと(付けるとクリックを検知できず
理由を出せないため、退行防止として明示的に固定してある)、(c)押すと理由が
その場に表示されること、(d)拒否された側のストックが消えないこと、
(e)終了後は再び押せるようになり、直列にやり直せば出力できること、を確認する。
**`disabled`を使っていた最初の実装では「押しても何も起きない」ため、
クリック後にメッセージを期待したテストが失敗した**——この失敗が、そもそも
利用者にも理由が伝わらないことを示していた。

### 2026-08-06の文言整合性の点検(まとめ)

片桐から「ソフト内の文言がシステムの挙動と整合しているか確認してほしい」との
依頼を受け、Web版の全画面文言を実装と突き合わせた。見つかった7件のうち、
1件は**文言ではなく挙動のほうを直した**(上記のDailyConversationの出力対象)。
残りは文言修正:

- DailyConversationタブの「事前に⚙設定でクライアントID・スプレッドシートID・
  シート名の設定も必要」→ 2026-08-05の「新規デバイスの設定を最小化する仕組み」
  以降は不要になっており、⚙設定冒頭の「ふつうは何も入力する必要はありません」と
  矛盾していた。
- 習熟用(音読)タブ①「『AIに質問』タブで質問を送信すると追加される」→
  DailyConversationの添削経由(`generateShuujukuCandidatesFromRows`)が
  抜けていた。②の重複説明も同様に片側だけだった。
- DailyConversationタブ①に、添削後に習熟用候補も自動生成する(=行数ぶん
  Geminiを呼ぶので時間がかかる)ことが書かれていなかった。
- AIに質問タブ③「例文の音声」→ `TTS_FIELD_KEYS.ai_ask`は`['answer', 'example']`で解答も読み上げる。
- TTSの「自動調整」→「引き上げます」と書いてあったが、
  `findSafeVolumeGainDb`は`20*log10(target/baseline)`なので既に大きい
  音声では下げる。
- ⚙設定「ログインを押すと自動設定されます」→ `ensureAppConfigLoaded`の
  呼び出し口は`autoPullOnStartup`/`runSync`/`requireSheetsAccess`の3つで、
  「起動時に自動で読み込む」をOFFにしていると同期かDailyConversationを
  使うまで反映されない。
- 「出力済みを削除」の確認文「復元できません」→ ⚙設定のバックアップから
  復元できる(設定側は「実行前に書き出しを推奨」と案内していた)。
- Worker URLの説明に、同意画面が「テスト」ステータスのため
  **リフレッシュトークンが7日で失効する**ことを追記した(「またログインを
  求められる」と報告される前に自己解決できるようにするため)。

**ボタンの名前と並びも整理した**(片桐から「『すべて削除』はログも消えるのか、
どのボタンがどう作用するか分かりづらい」との指摘)。原因は、カードごと消える
操作と印だけ変える操作が同じ行に並んでいたこと、および「リセット」「削除」
「クリア」と語彙が揺れていたこと。役割ごとに行を分け(`.btn-group-label`)、
名前を動作そのままにした:

| 旧                             | 新                                               |
| ------------------------------ | ------------------------------------------------ |
| 選択項目を削除                 | 選択したカードを削除                             |
| すべて削除                     | すべてのカードを削除                             |
| 出力済みを削除(同期の容量節約) | 出力済みのカードを削除                           |
| 出力済み履歴をリセット         | 出力済みの印を外す(もう一度出力できるようにする) |

- **「出力済み」の記録の持ち方がタブで違う**点は、この機会に明記しておく:
  単語/AIに質問は**カード1件ずつが持つ`exported_at`フィールド**なので、
  「すべてのカードを削除」すると印も一緒に消える(独立した「履歴」は
  存在しない)。DailyConversationだけは行の実体がシート側にあるため、
  出力済み記録が独立したlocalStorage(`anki_tool_daily_exported_ids`)に
  ある。旧名「出力済み履歴をリセット」は、前者にも独立した履歴が
  あるかのように読めるのが分かりづらさの一因だった。

### Gemini APIの使用状況カウンタ / まとめて生成(バッチ)(2026-08-06追加)

片桐の環境で `gemini-3.5-flash` の無料枠(**20リクエスト/日**)にぶつかり、
「使用しているAPIの使用率を見えるようにするにはどうすれば良いか」との
相談を受けての対応。続けて**「AIの上限はすぐに変更になることが多いので、
カウンターだと無意味になる可能性が高い」**という重要な指摘があり、それを
設計の出発点にしてある。

#### 上限値をソースに書かない(lib/quota.js)

陳腐化するのは**上限値だけ**で、「今日何回呼んだか」という数字自体は
古くならない。そこでこの2つを分離した:

- 回数 … `docs/lib/quota.js` が「日付 × モデル」ごとに数える(常に正しい)
- 上限 … **Googleが429の応答本文で自分から教えてくれる値**
  (`details[].violations[].quotaValue`)を学習する

`postGeminiRequest`(`docs/lib/gemini.js`)が429を受けるたびに
`learnDailyQuotaLimit()`を呼ぶので、Googleが上限を変更しても、次に一度
ぶつかった時点で自動的に新しい値へ入れ替わる。**アプリ側には上限の数字を
一切持たせないこと**(持たせた瞬間に、片桐が懸念したとおり陳腐化する)。

- **日次(quotaIdに`PerDay`を含む)の上限だけを学習する**。分あたりの
  レート制限(RPM)の値を日次の分母として覚えると、実際よりずっと小さい
  分母が表示され誤解を招く。
- **リトライも1回として数える**(`recordRequest`は`fetch`のたびに呼ぶ)。
  Google側は失敗したリクエストも割り当てとして数えるため、成功した論理
  呼び出しだけを数えると実際より少なく出る。
- **日付は太平洋時間で切る**(`quotaDateString()`)。無料枠のRPDは太平洋時間の
  深夜にリセットされるため、端末のローカル日付で切ると「日付が変わったのに
  Google側のカウンタはまだ戻っていない」という食い違いが毎日起きる。
- カウントは日付が変わると捨てるが、**学習した上限は持ち越す**(毎日
  ぶつかり直さないと分母が出ない、では意味がない)。
- 表示は⚙設定の「Gemini APIの使用状況」(`renderQuotaUsage()`、設定を
  開くたびに描き直す)と、生成完了時のメッセージ末尾(`quotaSuffix()`)。
  **上限を観測していないモデルでは分母を出さない**——推測の数字を出すのは、
  古い上限を信じさせるのと同じことなので。
- `globalThis.localStorage` へのアクセスはすべて try/catch で包み、
  モジュール読み込み時には触らない。`tools/test_gemini.mjs` などが
  jsdom無しの素のNodeで`gemini.js`を読み込むため。
- テストは`tools/test_quota.mjs`(`npm run test:quota`)。

#### 消費そのものを減らす(まとめて生成)

上限がいくつであれ効くので、こちらのほうが対策として本質的。以前は
「単語N件 → N回」「添削結果N行 → N回」と1件ずつ直列に呼んでいた。

- `generateVocabCards({pairs, ...})` / `generate_vocab_cards_from_words(pairs, ...)`
- `generateShuujukuItemsFromRows({rows, ...})` / `generate_shuujuku_items_from_rows(rows, ...)`

**プロンプトはWeb版と共有しているため、片方だけをバッチ化することはできない**
(`docs/shared/word_card_prompt.txt` /
`shuujuku_dailyconv_prompt.txt` は入力が複数件・出力がJSON配列という前提に
書き換わっている)。そのため今回はデスクトップ版(`gemini_client.py` /
`tts_gui.py`)も同時に変更してある。プロンプトを別ファイルに分けて
片方だけバッチ化する案は、CLAUDE.mdが繰り返し警告している「片方だけ直して
不一致になる」状況を自分から作ることになるので採らなかった。

- `BATCH_SIZE = 10`(両実装で同じ値に保つこと)。全件を1回に詰めないのは、
  件数が増えると応答が出力トークン上限で途中で切れ、**そのバッチが丸ごと
  失敗する**ため。10件ずつなら被害がそのバッチに限定される。
- **`index`(1始まり)で対応付ける**(`alignBatchResults` /
  `_align_batch_results`)。配列の位置をそのまま信じないのは、モデルが
  1件飛ばす・順序を入れ替えることがあり、そうなると**別の単語の解説が
  付いたカードが静かに出来上がる**ため(内容が入れ替わっても字面だけでは
  気づきにくい)。`index`が使えない要素だけ、埋まっていない位置へ順に詰める。
- 戻り値は入力と同じ長さで、**生成できなかった件は`None`/`null`**
  (詰めない)。どの単語・どの行が落ちたかを利用者に伝えられるようにするため。
  個別のリトライはしない(それをやると呼び出し回数を減らした意味が薄れる)。
- バッチ全体が失敗した場合(APIキー不正・上限到達・応答が壊れている等)は
  個別の件に切り分けられないので、まとめて1件の失敗として扱う。
- 効果: 「単語10語 + 習熟用5行 + AIに質問3回」が **21回 → 8回**。
- **「AIに質問」の3問生成と習熟用4問目はバッチ化していない**。前者は1つの
  質問から3件を作る呼び出しで既に1回、後者も1質問=1件なので、まとめる
  対象が無い。
- 回帰テスト: `test_web_ui.mjs`の[3]で「2行の入力でも呼び出しは1回」を
  固定してある(ここが2に戻っていたら元の方式へ退行している)。
  モック側は`fakeBatchArray()`がプロンプト内の`[1]` `[2]` …を数えて
  要求件数ぶんの配列を返す(app.js側が組み立てる書式に依存するので、
  書式を変えたらここも追従すること)。

#### モデル選択を`<select>`に変更(2026-08-06)

片桐から「モデル欄は入力した文字に適合する一覧しか出てこない。何を入力して
いても一覧を全部表示したい」との指摘。原因はアプリの不具合ではなく
**`<datalist>`の仕様**で、`<input list>`の候補は入力欄の文字で必ず絞り込まれる
(「gemini-3.6-flash」と入っていると候補がその1件だけになり、別のモデルへ
切り替えるにはまず文字を消す必要があった)。`docs/index.html`の
`<input type="text" id="model" list="model-list">` + `<datalist>`を
`<select id="model">`に置き換えた。

- **`<select>`は options に無い値を`.value`に代入しても入らない**(空文字に
  なる)。保存済みのモデル名を復元する`init()`と、設定同期の
  `mergeRemoteSettings()`は保存値をそのまま代入するため、必ず
  `renderModelOptions()`/`ensureModelOption()`を通すこと。ここを直接代入に
  戻すと、**モデル名が空のままAPIを呼ぶ**という分かりにくい壊れ方をする。
- `renderModelOptions(names, current)`は、`current`が`names`に無くても必ず
  候補に含める(一覧を取得していない端末でも保存済みのモデルが消えないため)。
- 一覧に無いモデル名は「直接入力…」(番兵`MODEL_CUSTOM_VALUE = '__custom__'`)
  から`prompt()`で追加する。取り消した場合は元の選択に戻すこと——番兵が
  選ばれたままだとその値がモデル名としてAPIへ送られる。
- **`MODEL_CUSTOM_VALUE`は`FILTER_STORAGE_PREFIX`と同じ理由でモジュール
  先頭側に置くこと**。`init()`はモジュール読み込み直後に即時実行され、その中の
  `renderModelOptions()`がこの値を参照するため、定義が後ろにあると`const`の
  TDZで`init()`がそこで止まりアプリ全体が中途半端な状態になる(実際にこの
  順序を誤って一度踏んだ。テスト[1]の「Worker URLの既定値が入っていること」
  が検知してくれた)。
- 「一覧を取得」の結果は`localStorage`(`STORAGE.modelList`)に保存するよう
  にした。以前はdatalistへ流し込むだけで、ページを開き直すたびに候補が空に
  戻っていた(毎回押し直す必要があった)。
- 回帰テストは`test_web_ui.mjs`の[1]。

#### 無料枠超過を「前払いクレジット切れ」と誤判定していた不具合(同時に修正)

上記のテストを書いている最中に判明した。`isBillingError`
(`docs/lib/gemini.js`)/`_is_billing_error`(`gemini_client.py`)が
**単なる `"billing"` という語だけで判定していた**が、Googleが無料枠の
上限超過で返す標準の文面にも `"please check your plan and billing details"`
が含まれる。そのため**ただの20回/日の超過なのに「前払いクレジットが
尽きている、新しいプロジェクトでキーを作り直してください」という、
そのとおりに操作しても解決しない案内**が表示されていた(2026-08-06に片桐が
実際に受け取ったのがこのメッセージ)。前払いクレジット切れの実際の文面は
`"Your prepayment credits are depleted."` なので、`prepayment` または
`credit`+`deplet` だけで十分に判定できる。`"billing"` 単独の条件を両実装から
削除した。回帰テストは`test_gemini.mjs`の[3]。

### 2026-08-05のバグ修正(まとめ)

片桐から「バグの検査や追加機能の提案を行ってほしい」との依頼を受けて全体を
検査し、見つかった8件を優先度順に修正した。**詳細は各機能の項に書いてあり、
ここは索引**(同じ内容を二重にメンテしないため)。

| # | 内容                                                                     | 詳細の場所                            |
| - | ------------------------------------------------------------------------ | ------------------------------------- |
| A | 永続化JSONの書き込みが非アトミックでデータ消失リスク(Python 6モジュール) | 「永続化JSONの安全な読み書き」        |
| G | Worker方式なのに401で手動再操作を求めていた → 自動リトライ              | 「認証方式」                          |
| B | 同期のセル上限(50,000文字)に事前ガードが無かった                         | 「セル容量%の表示と上限の事前ガード」 |
| C | `readSyncState`が行の位置だけで読みストック取り違えの危険              | 「実装(複数端末間の同期)」            |
| D | apkg生成成功後の失敗を「.apkgの生成に失敗」と誤表示                      | 「注意点(Web版DailyConversation)」    |
| E | 同期エラー時に空でない入力欄へフォーカスしていた                         | `firstEmptySheetsSettingField()`    |
| F | テスト再生で無音WAVのBlob URLをsrc差し替え前にrevoke                     | `onTestPlay`/`playTestWaveform`   |
| H | `isSignedIn()`が古いリフレッシュトークンでログイン済みと表示           | 「認証方式」                          |

- **F について**: 実機で未解決の「波形は出るが音が鳴らない」に対する
  切り分けの一手であり、**原因の特定ではない**。本命は依然として
  iPhone本体のサイレントスイッチ(アプリ側のコードでは制御できない)。
  この修正で直らなければ、まずそちらを確認してもらうこと。
- 検査時点で`npm test`(7本)と`test_json_store.py`(17件)はすべて通過
  (その後 `test_worker.mjs` を足して8本になった)。
  A・G・B・C には回帰テストを追加済み(D/E/F/H はUI操作・実機依存のため
  テストは追加していない)。

### Gemini APIキーの運用に関する注意(2026-07-28)

#### 「前払いクレジットが尽きている」(429)が出たら、まずキーを作り直す

**先に確認すること(2026-08-06追記)**: このメッセージが出ていても、実際には
**ただの無料枠の1日あたり上限**であることがある。2026-08-06まで
`isBillingError`/`_is_billing_error`が単なる`"billing"`という語だけで
判定しており、Googleが無料枠超過で返す標準の文面
(`"please check your plan and billing details"`)まで前払いクレジット切れと
誤判定していた(判定は修正済み)。エラー本文の`quotaId`に`PerDay`が含まれて
いれば無料枠の日次上限であり、**キーを作り直しても解決しない**
(太平洋時間の深夜まで待つか、上限の大きいモデルへ切り替える)。
以下は本物の前払いクレジット切れ(`"Your prepayment credits are depleted."`)
の場合の対処。

`"Your prepayment credits are depleted. Please go to AI Studio ... to manage your project and billing."`(429 RESOURCE_EXHAUSTED)というエラーが出ることが
ある。文面は課金を促す内容だが、**課金は必須ではない**。

**対処: `https://aistudio.google.com/apikey`で「APIキーを作成」する際、
既存のプロジェクトではなく新しいプロジェクトを選んでキーを作り直す。**
これで解決する(2026-07-28、片桐の環境で実証済み。クレジットカードは
一切登録していない)。キーはlocalStorage(Web版)/config.json(デスクトップ版)
に保存するだけなので、コード変更・再デプロイは不要。

**経緯・注意点**:

- 片桐の環境では、AI Studioが自動生成した"Default Gemini Project"が、
  請求先アカウント「My Billing Account」に紐づいた「有料1」ティア
  (階層の上限$250)・支払い方式は前払い(プリペイド)・クレジット残高¥0、
  という状態になっており、このプロジェクトのキーが常にこのエラーを返した。
  **片桐はクレジットカードを登録した記憶が無く、なぜこの状態になったのかは
  未解明**(新規プロジェクトでは起きなかったため、このプロジェクト固有の
  問題と考えられる)。
- **調査時にAI Studioの「利用額」ページの表示を信用しないこと**。このページ
  では「無料枠」バッジ+「このプロジェクトには現在、請求先が設定されて
  いません」と表示されていたが、「請求額」ページを見ると実際には請求先
  アカウントが紐づいていた。2つのページで表示が食い違うため、判断は
  「請求額」ページ側で行う。
- 発行元(Google Cloud Console / AI Studio)による違いは**無い**。以前は
  「AI Studio発行のキーなら無料枠で問題なく動く」と記録していたが、
  実際にはAI Studio発行の本番キーでもこのエラーが発生した。**問題は
  発行元ではなくプロジェクト**。
- アプリ側のエラーメッセージ(`gemini_client._is_billing_error` /
  `docs/lib/gemini.js`の`isBillingError`)は、Google側が返す
  `"prepayment credits are depleted"`を正しく検出して専用メッセージを
  表示できており、コードの不具合ではない。

#### APIキーの制限設定(新しいキーを作ったら毎回設定すること)

AI Studio発行のキーも実体はCloud ConsoleのAPIキーであり、
「アプリケーションの制限」「APIの制限」による保護を同様に設定できる。
Web版公開用のキーには次を設定する:

- アプリケーションの制限 → ウェブサイト: `https://yoimachihime-tech.github.io/*`
- APIの制限: Gemini APIのみ

ただしAI Studioが自動的にキーを紐づけるプロジェクトは、Cloud Console側で
普段使っているプロジェクトとは別(例: "Default Gemini Project"のような
自動生成プロジェクト)になっていることがあり、Cloud Console側で見当たらない
場合は`https://console.cloud.google.com/apis/credentials?project=<AI Studio のプロジェクト一覧に表示されているID>`のように**プロジェクトIDを直接URLに
指定してアクセスする**と確実(Cloud Console右上のアカウントが、AI Studioで
使っているGoogleアカウントと一致しているかも合わせて確認すること)。

なお、Gemini APIキーは他のAPIと組み合わせた制限ができないため、
**Gemini用とCloud Text-to-Speech用でキーを分ける必要がある**。

## ローカルのTTSツール(既存apkgへの音声付け、2026-08-19追加)

「既存のapkgにTTS音声を付ける」機能をブラウザから使えるようにしたもの
(`local_tts_server.py` + `local_tts_page.html` + `apkgにTTS音声を付ける.bat`)。
Web版に無い唯一の機能がこれだったため、片桐の「PC版をこの機能だけに単純化し、
ブラウザから起動できるようにしたい」という提案を受けて着手した。

### 設計の経緯: なぜ「ローカルが画面ごと配信する」形なのか

当初は **GitHub Pagesのページから `http://127.0.0.1` を fetch する**
(ローカルツールをWeb版のバックエンドにする)設計で進めようとしたが、
**実測の結果それは成立しないことが分かった**。Chrome 151 を DevTools Protocol で
自動操作して本番ページ上で検証した結果:

| 条件 | 結果 |
| --- | --- |
| 通常のChrome(GitHub Pages → localhost) | ❌ `LocalNetworkAccessPermissionDenied` |
| ＋ `Browser.grantPermissions('localNetworkAccess')` / userGesture 付き | ❌ 変わらず |
| ＋ `--disable-features=LocalNetworkAccessChecks` | ✅ 成功 |
| **ローカルツール自身が配信したページから**(制限は有効のまま) | ✅ 成功 |
| ローカルページから外部API(Google TTS)へ | ✅ 到達(403=キー無しなので正常) |
| GitHub Pages から**リンク**でローカルへ遷移 | ✅ 成功 |

- リクエスト自体はサーバーに届いており(`Origin` も正しい)、CORSヘッダーも
  返っている。制限を切ると通ることから、**CORS・混在コンテンツ・localhostの
  扱いはいずれも問題ではない**。唯一の障壁が Chrome の Local Network Access
  権限で、プログラムからの権限付与も効かなかった。
- そのため、**画面もローカルツールが配信する**(同一オリジンにする)方式に変更した。
  Web版からは⚙設定の「既存のapkgにTTS音声を付ける(PCのみ)」にある**リンク**で
  繋ぐ(トップレベル遷移は制限を受けない)。
- **curlでは絶対に検証できない**(curlはCORSもLNAも無視する)。Workerの
  `Access-Control-Allow-Headers` に `Authorization` を入れ忘れて2週間気づかなかった
  のと同じ種類の落とし穴なので、この手の確認は必ず実ブラウザで行うこと。
  疎通確認用のサーバーは `tools/localhost_cors_check.py` に残してある。
- **副作用**: GitHub Pages とは別オリジンなので localStorage は共有されない。
  ただしこの機能はストック・Gemini・シートを一切使わないため実害は無い
  (TTSキーは PC 側の `config.json` から読む)。

### 実装(ローカルのTTSツール)

- **TTSのロジックは書かない**。`tts_core.analyze_targets` /
  `generate_tts_for_collection` / `export_collection` を呼ぶだけの層で、
  `tts_gui.py` と同じ約束(ロジックは `tts_core.py` に置く)を守ること。
- 待ち受けは `127.0.0.1` のみ。POSTは `Origin` を検査する。
  **APIキーはブラウザへ送らない**(`/api/settings` は `has_api_key` の真偽だけを返し、
  生成時は常に `config.json` の値を使う)。持ち出さなければ漏れようが無いため。
- エンドポイント: `GET /`(画面) / `GET /api/settings` / `POST /api/open`(apkgを
  そのままリクエストボディで受ける。`cgi` モジュールは Python 3.13 で削除済みなので
  multipart は使わない) / `POST /api/analyze`(ドライラン) / `POST /api/generate`
  (別スレッドで実行) / `GET /api/progress` / `POST /api/cancel` / `GET /api/download`。
- **2回目以降の読み込みでは、前回のCollectionを必ず閉じること**
  (`_prepare_work_col_path`)。`tts_core.load_collection` は作業ファイルを
  `os.remove` してから作り直すため、開いたままだとWindowsでは
  `WinError 32`(別のプロセスが使用中)になる。**実際に踏んだ**ので、
  閉じたうえで、それでも消せない場合は別名にフォールバックする。
- **成功・キャンセル・エラーのいずれでも、生成できた分は必ず書き出す**
  (`_run_generate`。PC版の「キャンセル時も途中状態を保持する」設計を、
  エラーで止まった場合にも広げたもの)。当初はエラーで例外が飛ぶと書き出しごと
  飛ばしていたため、**何百件生成した分がまるごと失われ、次回また同じ料金を
  払い直す**ことになる作りだった。生成済みのノートは既にcol側へ書き込まれて
  いるので、書き出しさえすれば無駄にならない。書き出し自体にも失敗した場合は、
  生成側のエラーを消さずに併記する(原因の切り分けができなくなるため)。
- **再開は「もう一度実行するだけ」**。`[sound:...]` が入ったフィールドは
  `analyze_targets` が「音声済み」として飛ばすため、続きから進む
  (ツールを終了してしまった場合も、書き出したapkgを①で読み込み直せば同じ)。
  実測: 8件生成済みのapkgを読み直すと「これから生成=0件 / 音声済みで飛ばす=8件」。
- **コンソール(黒い画面)を出さずに常駐する**。`apkgにTTS音声を付ける.bat` は
  `pythonw.exe` で起動する。**pythonwでは `sys.stdout` / `sys.stderr` が
  `None` になり、`print()` が `AttributeError` で落ちる**(`_log` がprintを使う)
  ため、`main()` の先頭で `local_tts_server.log` へ差し替えている。ここを
  外すと、生成のたびに例外で落ちるようになるので注意。
- **二重起動しても失敗しない**。`_already_running()` が先にポートを確認し、
  既に動いていれば画面だけ開いて終了する(バッチを何度押しても安全)。
- 終了はブラウザの画面の「ツールを終了する」(`POST /api/shutdown`)から。
  `serve_forever` を回しているスレッドから `shutdown()` を呼ぶと自分自身を
  待って固まるため、別スレッドから呼ぶこと。
- 終了時に `window.close()` で**タブも閉じる**(2026-08-19、片桐の要望)。
  ブラウザは原則これを拒否するが、HTML仕様の script-closable
  (そのタブが一度も他のページへ移動していない = `history.length === 1`)に
  当てはまれば閉じられる。ツールが自分で開いたタブはこれに当てはまる
  (実測で閉じることを確認済み)。当てはまらない場合に備え、400ms後に
  「手で閉じてください」と出す(閉じられた場合は誰も見ないので害はない)。
- **`.bat` の中身はASCIIのみにしてある**。cmdはcp932で読むため、UTF-8で
  日本語コメントを書くと文字化けする(`@echo off` なので表示はされないが、
  無用なリスクを避ける)。ファイル名の日本語は問題ない(Explorerからの
  ダブルクリックはUnicodeで解決される)。

### PC版(tts_gui.py)より良くした点

片桐のATSU用apkg(3ノートタイプ・英語フィールドが1ノートに8〜12個)を実際に
処理しようとすると、既存GUIでは次の3つで詰まることが分かったため、この画面では
最初から解消してある。

1. **既定の選択が危険だった**: `on_notetype_selected` は `Answer`/`Example` が
   無ければ**先頭フィールド**を選ぶ。ATSUのノートタイプの先頭は `DeckTitle`
   (日本語のデッキ名)なので、気づかず実行すると日本語を英語音声で読み上げる。
   新しい画面は「名前が `EN` で終わる」「`Answer`」「`Example`」のみを既定選択し、
   **該当が無ければ何も選ばない**。
2. **フィールド選択が1行ずつだった**: 3ノートタイプで合計30回の追加操作が必要
   だった。新しい画面は全フィールドをチェックリストで一覧表示し、
   「ENで終わるもの/すべて/解除」を一括で切り替えられる。
3. **ノートタイプごとに3回実行が必要だった**: `analyze_targets` は
   `note:"..."` で1ノートタイプずつ処理する。新しい画面は複数ノートタイプの
   指定をまとめて受け取り、1回の実行で順に処理する。

加えて、フィールドごとに**「中身のあるノート数」「既に音声がある件数」
「サンプル文字列」**を表示する。上記1のような取り違えは、サンプルが見えていれば
起こらない(`DeckTitle` の例に日本語が出る)。全ノートで空欄のフィールドは
チェックボックス自体を無効化する。

### 音声の再生ボタンが2つ並ぶ件(2026-08-19、片桐から報告)

生成したapkgをAnkiで見ると、一部のカードで**再生ボタンが2つ並ぶ**という報告。
不具合ではなく、`config.json` の `per_sentence_tags`(「文ごとにタグを分ける」)が
`true` になっているためで、この設定は**文の数だけmp3と`[sound:]`タグを作る**
(`tts_core.synthesize_per_sentence`)。

- 実データでの内訳: 英語フィールド475件のうち、**2文以上あるのは5件だけ**
  (例: `Pretty good. How are you?` → タグ2つ)。残り470件は1つ。
- 1つにまとめたい場合は「文ごとにタグを分ける」をOFFにする。`sentence_gap` の
  分だけ無音を挟んで1つの音声にする(`synthesize_with_gaps`)。この環境は
  `lameenc` が入っているのでMP3のまま出る(無ければWAVになり容量が増える)。
- **既に作った分を直すために全件を`force_regen`しないこと**。大半を占める
  1文だけのフィールドまで作り直すことになり、時間と割り当ての無駄になる。
  そのために `redo_multi_audio`(画面では「音声が2つ以上あるフィールドだけ
  作り直す」)を用意してある。`_build_plan` が force_regen で全件を取り直した
  あと、`[sound:` が2つ以上あるフィールドだけに絞る(実測で 475件 → 1件)。
- 同じ驚きを繰り返さないよう、**ドライランの時点で予告する**。
  「文ごとにタグを分ける」がONのとき、`_build_plan` が2文以上になる件数を
  数えて `multi_sentence` として返し、画面が警告色で表示する。
- ドライランと本番は**同じ `_build_plan` を使う**こと(以前は
  `analyze()` と `_run_generate()` が別々に `analyze_targets` を呼んでいた)。
  数えた件数と実際に処理される件数が食い違うと、この種の予告が信用できなくなる。

### 再生ボタンが2つ出る本当の原因: テンプレートの `{{tts}}`(2026-08-19)

片桐から「TTS音声を入れていない状態でもボタンがある(タグが無いのにボタンがある)」
との指摘で判明した。ATSUのノートタイプのテンプレートには
`<span class="tts-btn">{{tts en_US:I1BaseEN}}</span>` が**英語フィールドの数だけ**
入っている(実データで 12 + 10 + 8 = 30個)。

- `{{tts ...}}` は **Anki本体が端末の音声で読み上げる**ための標準タグで、
  フィールドに `[sound:...]` が無くてもボタンが出る。このツールが埋め込む
  Cloud TTS の音声と並ぶので、**全フィールドで再生ボタンが2つ**になる。
- **先に「文ごとにタグを分ける」が原因と説明したが、それは別件**(2文以上ある
  5件だけが対象)。全カードで2つ出ていた主因はこちら。両方が重なると3つになる。
- 片方が鳴らないように見えるのは、`{{tts}}` が端末側の音声エンジンを使うため
  (Windows版Ankiで en_US の音声が入っていないと無音になる)。
- 対処は `local_tts_server.strip_template_tts()`(画面の⑤「カードテンプレートの
  調整」)。**テンプレートだけを書き換え、ノートの中身と音声には触らない**。
  `<span class="tts-btn">…</span>` の包みごと消すので空のspanも残らない。
  実測: 30個 → 0個、ノート77件はそのまま。
- **元のapkgを作り直す必要はない**。作り直すと `[sound:]` が消えて475件の
  TTSを再生成することになる(時間と割り当ての無駄)。生成済みのapkgを
  読み込んで⑤を実行すれば、音声はそのままでボタンだけ1つになる。
- ダウンロードは `STATE.last_output` を見る。TTS生成と⑤のどちらの後でも
  同じ「.apkgをダウンロード」で取れるようにするため。
- **⑤の単独実行だけでは順番を間違える**(2026-08-19に実際に起きた)。⑤は
  「いま読み込んでいるコレクション」に効くので、その後にapkgを読み直して
  生成すると元のテンプレートのまま書き出される。そのため③に
  「Anki標準の再生ボタン({{tts}})も取り除く」(`strip_template_tts`)を用意し、
  **書き出しの直前**に適用するようにした。`{{tts}}` を含むapkgを読み込んだ
  ときは既定でONになる。⑤は「もう生成し終わったapkgを直す」用に残してある。
- **Anki側は取り込みでノートタイプを更新しないことがある**。同じmodel_idの
  ノートタイプが既にあると、テンプレートが古いまま残りうる(片桐の環境で、
  取り込み後もテンプレートに `{{tts}}` が残っていた)。その場合は Anki の
  「ノートタイプを管理 → カード」で表面テンプレートを貼り替えるのが確実
  (貼り替えれば全カードに即座に反映される)。

### 同じ名前で上書きしたapkgが読み込まれない(2026-08-19、片桐から報告)

「apkgを作り直して同じファイルに上書きし、①で選び直したのに『対象がありません』
になる」という報告。原因は**ブラウザが同じパスの再選択では`change`を発火しない**
こと。新しい中身が一切読み込まれず、**前回の生成済みコレクションが残ったまま**
なので「全フィールドが音声済み=対象0件」になる。

- 対処は `input.value = ''`(`local_tts_page.html` の `#file` のハンドラ冒頭)。
  **Web版(`docs/app.js` のバックアップ読み込み)では既に対処済みで、CLAUDE.mdにも
  書いてあった罠を、このローカル画面に入れ忘れていた**。新しく
  `input[type=file]` を足すときは必ず同じ対処を入れること。
- 気づけるように、読み込み結果の表示に**「既に音声があるフィールド N件」と
  読み込み時刻**を出すようにした。読み込み直せていれば0件になるので、
  古いまま処理を続けていないかが一目で分かる。
- 「対象が0件です」のメッセージにも、音声済みで飛ばした件数と
  「①で選び直す/『既存の音声を作り直す』をONにする」の案内を入れた。
- 回帰テスト: `scratchpad/cdp_reload_test.py` 相当(実ブラウザで同じパスの
  中身を差し替えて選び直し、読み直せることを確認)。実測で
  「音声0件 → 7件」と表示が更新されることを確認済み。

### Web版からPC上のツールを起動する(カスタムURLスキーム、2026-08-19追加)

片桐から「Web版の画面からこのBATを実行できるボタンが欲しい」との要望。
**Webページから直接プログラムを起動する手段はブラウザに存在しない**
(あれば、どのサイトも勝手にPCのプログラムを実行できてしまう)。唯一の正規の
方法がカスタムURLスキームで、Zoomの `zoommtg:` やSlackの `slack:` と同じ仕組み。

- `tools/register_local_tts_protocol.py` が
  `HKCU\Software\Classes\ankitts` に「このURLを開いたら pythonw で
  `local_tts_server.py` を起動する」と登録する(**管理者権限は不要**。
  取り消しは `--unregister`、確認は `--show`)。
- Web版に `<a href="ankitts://start">` を置く。押すとツールが起動し、
  ツール自身がブラウザでローカル画面を開く。**置き場所はヘッダー**
  (`header-launch-tts`)。最初は⚙設定の中だけに置いたが、設定の下の方に
  埋もれて「ボタンが無い」と報告されたため表に出した(⚙設定の中にも、
  登録方法の説明と一緒に残してある)。スマホでは動かないので、
  `isMobileBrowser()` が偽のときだけ `hidden` を外す。
  回帰テストは `test_web_ui.mjs` の[1]。
- **PCごとに1回だけ登録が必要**。登録していないPC・スマホでは押しても
  何も起きない(その旨を画面の説明に明記してある)。
- ブラウザは初回に「このサイトは ankitts を開こうとしています」と確認する。
  これはブラウザ側の安全機構でありこちらからは消せない(「常に許可」で次回から出ない)。
- 実測(2026-08-19): サーバー0プロセスの状態から `ankitts://start` を開くと
  1プロセス起動し、`http://127.0.0.1:8765/` が200を返すことを確認。
  `%1` として渡る `ankitts://start/` は `local_tts_server.py` が無視する。
- **未登録のPCで押しても何も起きない問題(2026-10-05)**: 片桐から「一番上の
  TTSボタンを押しても何も起こらない」と報告された。原因は**そのPCに ankitts: が
  登録されていなかった**こと(HKCU にキーが無く、`--show` も「未登録」)。
  登録の無いスキームは**ブラウザが何も言わずに無視する**ので、壊れている
  ようにしか見えない。画面の説明は⚙設定の奥にしか無く、ヘッダーのボタンから
  は辿れなかった。
  - 対処: 押した直後に「起動しています」と出し、**10秒たってもページから
    フォーカスが外れなければ**(ブラウザの確認ダイアログも、ツールが開く
    新しいタブも出なければ)登録方法を通知バナーに出す(`onLaunchLocalTool`)。
    ブラウザに登録の有無を調べるAPIは無いので、これが唯一の判断材料。
    待ち時間は実測の起動時間(約4秒。Googleドライブ上なので初回はもっと
    かかりうる)に余裕を持たせた値。起動を待っている間の押し直しは止める
    (2つ目が同じポートを取り合うため)。
  - 登録は `TTSボタンを使えるようにする.bat` のダブルクリックで済むようにした
    (以前はコマンドを打つ必要があった)。
  - 回帰テストは `test_web_ui.mjs` の[34]。テストでは
    `globalThis.localToolLaunchWaitMs` で待ち時間を短くしている。なお
    このテストファイルは**先頭で `HTMLAnchorElement.prototype.click` を空に
    している**(ダウンロードを捕まえるため)ので、リンクを押すテストは
    `dispatchEvent(new MouseEvent('click'))` で行うこと(`a.click()` では
    何も起きず、実装の不具合と取り違える)。
  - Claude Code で作業しているPCは2026-10-05に登録した。登録したコマンドを
    pythonw で実行してツールが約4秒で応答することも確認済み。

### 検証状況(2026-08-19)

`ATSU_日常英会話完全マスター講座_音読用_TTS対応.apkg`(77ノート)で確認済み。
UI操作もCDPで自動化して通した(ファイル選択は `DOM.setFileInputFiles`)。

- 読み込み → 3ノートタイプを検出、EN終わりの28フィールドを自動選択、
  `DeckTitle` は選ばれない、空欄フィールド2つは無効化
- ドライラン → **475件 / 10,048文字**(独立に数えた値と一致)
- 実生成 → 最小範囲(8件)だけ実行し、出力apkgを検証:
  `collection.anki21` に77ノート・うち8件に `[sound:...]`、
  メディア8件が実体のあるMP3、タグは対象フィールドの末尾に `<br>` 付きで追記。
  **`collection.anki2` の方は1ノートしか無いが、これは `legacy=True` 出力に
  含まれる旧クライアント向けのプレースホルダで、正常**(検証時にこちらを見て
  「ノートが1件しかない」と誤読しかけた)。
- **未実施**: 475件の本番実行(実行すればAPI呼び出しが475回発生する)。
  片桐が毎分の割り当てを下げているため、そこが律速になる見込み。
- **未着手**: PC版(`tts_gui.py`、4,604行)をこの機能だけに単純化する作業。
  **削るのはGUIであって、モジュールではない**点に注意 —— `card_defs.py` /
  `card_def_builder.py` / `build_*.py` は `tools/export_shared_card_defs.py` と
  `npm run verify` が依存しており、消すとWeb版のカード定義が生成できなくなる。
  ⚙設定の「カード定義」タブを消す場合は、Web版のカード定義を編集する手段を
  先に用意すること。

### 引き継ぎ時の注意

- **`docs/`配下を変更したら必ず`cd tools && npm test`を通すこと**
  (初回のみ`npm install`)。guidやフィールドがズレると、再インポート時に
  既存カードが更新されず重複が量産され、学習履歴が壊れる。
- Cloud TTSの割り当ては**すべて「1分あたり」**で、総額の上限にはならない。
  「一定額で自動停止」を実現するには予算アラート+Cloud Functionで課金自体を
  切る構成が必要(未実施)。現状は予算アラートで気付く運用。
- Gemini APIキーが「前払いクレジット(prepayment credits)」切れで429を
  返すことがある(片桐の環境で実際に発生)。レート制限とは違い待っても
  回復しないが、**課金は必須ではなく、AI Studioで新しいプロジェクトを選んで
  APIキーを作り直せば解決する**(上記「Gemini APIキーの運用に関する注意」を
  参照)。デスクトップ版(`gemini_client._is_billing_error`)・Web版
  (`docs/lib/gemini.js`の`isBillingError`)の両方で判定済みで、専用の
  エラーメッセージを表示する。

## 今後の拡張候補(未着手)

- **「AIに質問」の回答に関する調査(2026-07-27、片桐の指示により保留中)**:
  「AI質問時に生成される問題の答えがすべて『A』になる」という報告があった。
  コードを調査したが、該当するロジックはこのリポジトリ内に見つかっていない
  ——`build_grammar_dailyconv_v1_final.py`のDailyConversationノートタイプには
  `Choices`/`WhyNot`という多肢選択(A/B/C/D)向けらしきフィールドが定義済みだが、
  実際の`build_deck()`ではどちらも常に空文字が設定されており、選択式の問題は
  そもそも生成されていない。この現象がこのソフトのどの画面で起きているのか
  (またはCLAUDE.md冒頭の「①Googleフォーム→Apps Script→Gemini添削」という
  このプロジェクトの範囲外のパイプライン側の話なのか)、片桐から詳細確認待ち。
  **保留中につき、指示なく調査・修正に着手しないこと。**
- **Web版(2026-07-28に方針確定。フェーズ1は完了・push済み)**:
  以下は方針決定時の記録。実装状況は上記「Web版の実装状況」と
  「次にやること」を参照。
  - 進め方は「まずAI生成だけの軽量版を作り、後でapkg生成を追加」を採用
    (片桐が選択)。フェーズ1: サーバー不要の静的Webページとして、ブラウザ
    から直接Gemini/Google Cloud TTS APIを呼ぶ(GitHub Pages等の無料
    ホスティングを想定)。フェーズ2: Cloud Run等の無料枠でPython
    バックエンドを追加し、apkg生成(genanki/ankiパッケージ)まで対応。
  - **フェーズ1の対象機能(2026-07-28に片桐が選択)**: 単語カード生成 /
    AIに質問(Grammar Multi 3問生成) / 習熟用(音読)カード生成 /
    TTS音声の試聴 の4つ。いずれもAPI呼び出しだけで完結するため、
    バックエンド無しで実現できる。
  - **DailyConversation(シート連携)は当初フェーズ1の対象外だったが、
    2026-07-29に実装した**(下記「Web版のDailyConversation(スプレッドシート
    連携)」を参照)。当時の記録: `sheets_reader.py`/`sheets_writer.py`は
    **サービスアカウント方式**の認証を使っており、その秘密鍵(JSON)を
    ブラウザに置くことは絶対にできない(鍵を持つ者はスプレッドシートを
    自由に読み書きできてしまう)。ブラウザから使うには (a) OAuthで
    Googleログインさせる、(b) Cloud Run等のバックエンドに鍵を置いて中継する、
    のいずれかが必要 → **2026-07-29に片桐が(a)を選択**。
  - **APIキーの扱い(2026-07-28に片桐が選択)**: 利用者が自分のAPIキーを
    ページ上で入力し、ブラウザの`localStorage`に保存する方式。
    **リポジトリにもページのソースにもAPIキーを一切含めないこと。**
    リポジトリ自体は非公開だが、GitHub Pagesで公開したページのJavaScriptは
    誰でも閲覧できるため、ハードコードは鍵の流出・不正課金に直結する。
  - **配置場所(2026-07-28に片桐が選択)**: 同じリポジトリの`docs/`フォルダ。
    GitHub Pagesは`docs/`をそのまま公開できるため、gh-pagesブランチへの
    コピー等の手間が不要。
  - **プロンプトの共有(2026-07-28に片桐が合意)**: `gemini_client.py`内の
    `_WORD_TO_ITEM_PROMPT`等をリポジトリ内の共有ファイル(`prompts/*.txt`)に
    切り出し、Python側は`open()`で、Web側は`fetch()`で同じファイルを読む。
    プロンプトを改善したときに、片方だけ直して不一致になる事故を防ぐため。

### Web版の実装状況(2026-07-29、単語+AIに質問+習熟用+TTS+DailyConversation)

`docs/`配下に静的Webページとして実装済み。詳細は`docs/README.md`を参照。
**単語入力→AI生成→プレビュー→apkgダウンロード**、**AIに質問(3問生成)→
プレビュー→apkgダウンロード**、**習熟用(音読、AIに質問の4問目として自動
追加)→プレビュー→apkgダウンロード**、**DailyConversation(Googleログイン→
英文入力→AI添削→シートへ追記→未出力行一覧→apkgダウンロード→
「Anki出力済み」マーク)**のいずれもブラウザだけで完結し、バックエンドは不要。
⚙設定でCloud Text-to-SpeechのAPIキーを設定していれば、どのタブのapkg出力でも
**TTS音声を自動で合成して埋め込む**(上記「Web版TTS音声の埋め込み」の項を
参照)。画面はタブ切り替え式
(単語 / AIに質問 / 習熟用(音読) / DailyConversation)。既定の表示タブは
「単語」のままにしてある(DailyConversationは最後のタブとして追加した)。

```text
docs/
  index.html / style.css / app.js   画面・UI(タブ切替、ストックはlocalStorage)
  lib/gemini.js                     Gemini呼び出し(gemini_client.pyのWeb版)。
                                     単語カード生成・Grammar Multi(3問生成)の
                                     後処理(改行整形・正解記号付与・HTML化)・
                                     習熟用4問目の生成(generateShuujukuItem)・
                                     英文添削(correctEnglishText)を持つ
  lib/guid.js                       genanki.guid_for()と同一のguid生成。
                                     card_def.guid_scheme(dedup_key方式/
                                     compound方式)を読んで計算方法を切り替える
                                     (下記参照)
  lib/apkg.js                       .apkgの組み立て(sql.js + JSZip)。
                                     card_def.due_scheme(fixed_zero/index/field)・
                                     card_def.tagsもデータ駆動にしてある
  lib/shuujuku.js                    習熟用(音読)のContentフィールド組み立て
                                     (build_shuujuku_v1.render_item()のWeb版)+
                                     続き番号(Num)管理(localStorage)
  lib/tts.js                        Cloud Text-to-Speech呼び出し(tts_core.pyの
                                     call_google_tts/strip_html_for_tts/
                                     _classify_tts_errorのWeb版)+ apkgへの
                                     [sound:]タグ埋め込み
  lib/sheets.js                     Googleログイン(GIS token client)+
                                     「添削結果」シートの読み書き
                                     (sheets_reader.py/sheets_writer.pyのWeb版、
                                     2026-07-29追加)
  lib/dailyconv.js                  シートの行→DailyConversationの9フィールドへの
                                     変換 + ローカル除外リスト
                                     (build_grammar_dailyconv_v1_final.pyの
                                     process_sheet_rows/build_deckと
                                     daily_pending_exclusions.pyのWeb版、
                                     2026-07-29追加)
  lib/sync.js                       複数端末間の同期のマージロジック(id単位の
                                     和集合+打ち消し記録、通信は持たない純粋
                                     関数のみ、2026-07-30追加。詳細は下記
                                     「Web版の複数端末間の同期」を参照)
  lib/quota.js                      Gemini APIの呼び出し回数カウンタ。上限値は
                                     持たず、429応答から学習する(2026-08-06追加。
                                     詳細は「Gemini APIの使用状況カウンタ /
                                     まとめて生成(バッチ)」を参照)
  lib/coach.js                      「予定と判断」の画面(2026-12-08追加)の
                                     部品。隠しタブ _Coach の欄の持ち主
                                     (PC 7 つ / Web 2 つ)・答えとカレンダーの
                                     合わせ方・曜日の休み(任意のキー week)。
                                     通信は lib/sheets.js。決めは
                                     coach/DESIGN.md の「Web ツールを「予定と
                                     判断」の画面に」
  shared/                           デスクトップ版と共有する資産
tools/
  export_shared_card_defs.py        docs/shared/*.json を生成
                                     (word/grammar_multi/shuujuku/daily)
  dump_python_apkg.py               検証用にPython版のapkg中身を出力
                                     (--card-def word|grammar_multi|shuujuku|daily)
  verify_web_parity.mjs             両者のapkgが一致するか検証(npm run verify)
  verify_grammar_multi_parity.mjs   Grammar Multiの後処理(改行整形・正解記号)が
                                     一致するか検証(npm run verify:grammar-multi)
  test_web_ui.mjs                   jsdom上でUI操作を通しで検証(npm run test:ui)
  test_tts.mjs                      lib/tts.jsの単体テスト(npm run test:tts)
  test_gemini.mjs                   lib/gemini.jsのリトライ・エラー処理の
                                     単体テスト(npm run test:gemini)
  test_sheets.mjs                   lib/sheets.js / lib/dailyconv.jsの単体テスト
                                     (npm run test:sheets、2026-07-29追加)
  test_sync.mjs                     lib/sync.js(マージロジック)+ lib/sheets.jsの
                                     同期用関数(隠しタブの読み書き・自動作成)の
                                     単体テスト(npm run test:sync、2026-07-30追加)
  test_quota.mjs                    lib/quota.js(呼び出し回数の記録・429からの
                                     上限の学習)の単体テスト
                                     (npm run test:quota、2026-08-06追加)
worker/                             Googleログインを長持ちさせるための
                                     Cloudflare Worker(2026-08-05追加)。
                                     client_secretを預かりトークン交換だけを
                                     中継する。docs/配下ではないのでGitHub
                                     Pagesからは配信されない(別ドメインで動く)
  src/index.js                      /config・/token・/refresh の3本、ステートレス
  wrangler.toml                     クライアントID・許可オリジン
                                     (client_secretはwrangler secretで登録し
                                      ここには書かない)
  README.md                         片桐向けのデプロイ手順
```

- **共有資産を`docs/shared/`に置いている理由**: GitHub Pagesは`docs/`配下
  しか配信しないため。リポジトリ直下の`prompts/`等に置くとWeb版から
  `fetch()`できない。プロンプト(`word_card_prompt.txt`/
  `grammar_multi_prompt.txt`/`shuujuku_prompt.txt`)はPython側の
  `gemini_client._load_shared_prompt()`も同じファイルを読む。プレース
  ホルダは`str.format()`ではなく`{{word}}`形式の単純置換にしてある
  (format()だとJSON例の波括弧を`{{`にエスケープする必要があり、JS側と
  文面が一致しなくなるため)。
- **`docs/shared/card_defs.json` / `anki_schema.json`は自動生成物**。
  ⚙設定「カード定義」タブでノートタイプを編集したら
  `python tools/export_shared_card_defs.py`を実行して再生成すること
  (でないとWeb版とデスクトップ版でカードの見た目がズレる)。
  ノートタイプJSON(`req`やfldsのord/font等を含む)はgenankiに組み立てさせた
  結果をそのまま運ぶ設計で、JS側では再構築しない。
- **guid/dueの計算方法をカード種別ごとにハードコードせず、共有JSON側に
  記述させる設計(2026-07-28、AIに質問追加時に導入、習熟用追加時に
  due_schemeへ第3のパターンを追加)**: word(単語)は
  `card_def_builder.build_guid()`(1フィールドの正規化値からguid、
  due常に0)、grammar_multi(AIに質問)は`grammar_multi_builder.build_guid()`
  (`topic_key`+`note_index`の複合キーからguid、dueはitemsのリスト内
  インデックス)、shuujuku(習熟用)は`build_shuujuku_v1.build_guid()`
  (`source_kind`+`source_topic`の複合キーからguid、dueはNumフィールドと
  同じ続き番号)と、Python側の生成経路自体がカード種別ごとに異なる
  (grammar_multi・shuujuku とも`card_defs.json`を経由しない独立実装、
  「Grammar Multiカード生成との関係」「習熟用(ATSU方式)カード生成との
  関係」の項を参照)。この違いをWeb側の`lib/guid.js`/`lib/apkg.js`が種別
  ごとに分岐するのではなく、`card_def.guid_scheme`
  (`{"type": "dedup_key", ...}` または `{"type": "compound", ...}`)・
  `card_def.due_scheme`(`{"type": "fixed_zero"}` / `{"type": "index"}` /
  `{"type": "field", "key": ...}`)という形で`tools/export_shared_card_defs.py`
  が共有JSONに埋め込み、Web側はそれを読んで計算する。新しいカード種別を
  追加する際も、この2ファイルを直接編集する必要は基本的にない
  (実際、shuujuku追加時は`due_scheme`に`"field"`タイプを1つ足しただけで
  word/grammar_multiのコードは無変更のまま通った)。
- **習熟用(shuujuku)だけはguid/due以外にも特殊事情がある**:
  ストックに貯めるitem(pattern/meaning/examples/expl/source_label)は
  Ankiのフィールドと1対1に対応せず、しかもDeckTitle/Num/I1Badge/dueは出力時点で
  払い出す続き番号(Ankiのソートフィールド衝突を避けるため)に依存する。
  そのためWeb側は生のitemをそのまま`buildApkg()`に渡すのではなく、
  `docs/lib/shuujuku.js`の`buildFieldsReadyItems(items, startNum)`で先に
  フィールドを確定させてから渡す
  (※2026-08-20の習熟用v2までは、ここで`Num`と、HTMLを合成した`Content`の
  2フィールドだけを作っていた。v2で1文=1フィールドになり、
  `buildFieldsReadyItem()`がPython側の`build_fields_dict()`と同じ16個の値を
  作るようになった。上の「習熟用(ATSU方式)カード生成との関係」を参照)
  (`docs/app.js`の`onExportShuujuku()`を参照)。続き番号は
  `getNextNum()`/`advanceNextNum()`がlocalStorageで管理し、apkg生成が
  実際に成功した時点で初めて進める(デスクトップ版の
  `shuujuku_stock.get_next_num()`/`mark_exported()`と同じ2段階設計)。
- **習熟用タブには直接の入力欄が無い**。デスクトップ版と同じく、
  「AIに質問」タブで質問を送信すると、Grammar Multiの3問生成
  (`generateGrammarMultiItems`)に続けて習熟用4問目の生成
  (`generateShuujukuItem`)が呼ばれ、成功すれば習熟用ストックへ1件追加
  される。この4問目生成の失敗は3問の生成成功を無効にしない(非ブロッキング、
  `docs/app.js`の`onAiAskGenerate()`を参照)。
- **`docs/`配下を変更したら必ず`cd tools && npm test`を通すこと**
  (初回のみ`npm install`。`tools/node_modules/`はGit管理外)。中身は11本
  (2026-08-06時点は9本・387アサーション。その後 `test_due_counter.mjs` と
  予定と判断の画面の `test_coach_ui.mjs` が増えた)。
  **2026-08-05にGitHub Actions(`.github/workflows/test.yml`)を追加した**ので、
  push/PRのたびに自動でも回る(手元での実行が不要になったわけではない。
  失敗に気づくのが早いほうがよいため、手元でも通してからpushすること)。
  外部サービスには一切アクセスしないので、CI側にシークレットの設定は不要。
  - **`card_defs.json`はGit管理外**(実データを含みうるため)。クリーンな
    チェックアウトでは存在せず、そのままだと`verify`が
    「カード定義が見つかりません」で落ちる。そのため
    `tools/dump_python_apkg.py`が、デスクトップ版の起動時と同じ
    `card_defs.seed_default_*_if_missing()`を自前で呼ぶようにしてある
    (2026-08-05追加)。CIだけでなく、新しい開発環境でも同じ理由で必要。
  - CIに必要なPythonパッケージは`genanki`のみ(anki本体・tkinter・sv-ttk
    などGUI側の依存は、ここで動かすテストには要らない)。
    内訳:
  - `npm run verify`(`verify_web_parity.mjs`): 同じ入力からデスクトップ版
    (genanki)とWeb版それぞれでapkgを生成し(word・grammar_multi・shuujuku・
    dailyの4種別)、guid・フィールド・タグ・カード構成・ノートタイプ定義を
    突き合わせる。
    実装中に実際に複数の差異(cards.dueの採番、models.modの扱い)を検出して
    おり、これを省くと気付かないまま学習履歴を壊す変更が入る。shuujukuは
    Python側の生item(`source_key`が`[kind, topic]`の2要素配列)と、
    Web側の`buildApkg()`に渡すitem(`buildFieldsReadyItems()`済み、
    `source_kind`/`source_topic`がフラット)の形が異なるため、
    `verifyCardDef()`に`webItems`引数(省略時は`items`をそのまま使う)を
    追加して吸収している。
  - `npm run verify:grammar-multi`(`verify_grammar_multi_parity.mjs`):
    Grammar Multi固有の後処理(`_format_question_html`相当の改行整形、
    `_prefix_answer_with_correct_opt`相当の正解記号付与、choices/whynot/
    exampleのHTML化)が、固定した生のGemini応答JSONに対してPython版と
    一致するかを検証する。
  - `npm run test:ui`(`test_web_ui.mjs`): jsdom上で`index.html`+`app.js`を
    実際に動かし、単語タブ・AIに質問タブ(3問+習熟用4問目)・習熟用(音読)
    タブそれぞれで 生成→一覧→プレビュー→apkg出力→削除 の通し動作を
    確認する(タブ切り替え自体も検証する)。習熟用タブの出力確認では、
    apkg生成成功後にストックが空になること・続き番号カウンタが進むこと
    (`localStorage`の`anki_tool_shuujuku_next_num`)も検証している。
    **Gemini APIはfetchをモックするのでAPIキー・割り当てを消費しない**
    (その代わり、実際のGeminiが期待どおりのJSONを返すかはこのテストの
    対象外で、実機確認が必要)。生成中のローディング表示(スピナー)は
    fetchモックの応答が速すぎるため、`.click()`が同期的に実行する
    最初のawait直前(showLoading呼び出し)の時点、つまりclick()直後に
    確認する必要がある(sleepを挟むと生成そのものが終わってしまう)。
    sql.jsのwasmはブラウザではCDNから読むが、Nodeではローカルパスとして
    解決しようとして失敗するため、テスト側で`locateFile`を無視させている。
    2026-08-05に[24]バックアップの書き出し/読み込み(特に**削除済みの項目も
    復元できること**)と、[25]起動時の自動読み込みの設定の永続化を追加した。
    **`geminiMode = 'grammar_multi'`で生成するセクションを足す場合は、
    直前に`geminiCalls = 0`を入れること**——このモックは「1回目=3問、
    2回目以降=習熟用4問目」を累積カウンタで判別しているため、リセットを
    忘れるといきなり4問目の応答が返り`parsed.map is not a function`になる
    (実際に一度踏んだ)。
  - `npm run test:tts`(`test_tts.mjs`): `lib/tts.js`の単体テスト。
    `stripHtmlForTts`の変換結果、Cloud Text-to-Speechのエラー分類
    (429のQuota超過・5xxのリトライ・403のリファラー制限)、
    **音声の分割単位**(単語/AIに質問はフィールド全体で1つのMP3・タグ、
    習熟用は例文ごとに個別)をfetchモックで固定しているほか、
    2026-07-29に`computeWaveformMinMax`/`computePeakAmplitude`/`isClipped`
    (波形表示・0dBクリッピング検出)の単体テストを追加した(`AudioBuffer`は
    `{getChannelData: () => samples}`という最小限のフェイクで代用。
    `findSafeVolumeGainDb`は実際のWeb Audio APIデコードを要するためこの
    ファイルでは検証していない、上記「Web版のTTS波形表示・自動音量調整」
    参照)。
  - `npm run test:gemini`(`test_gemini.mjs`): `lib/gemini.js`の
    `callGemini()`のリトライ・エラー処理の単体テスト(503の自動リトライ、
    429の既存挙動の回帰確認)をfetchモックで行う。
  - `npm run test:sheets`(`test_sheets.mjs`、2026-07-29追加):
    `lib/sheets.js`(未出力行の取得・添削結果の追記・「Anki出力済み」列の
    マーク・401/403のエラー分類)と`lib/dailyconv.js`のローカル除外リストを
    fetchモックで単体テストする。**実際のスプレッドシートにもGoogle
    アカウントにも一切アクセスしない**。特に「シートの実ヘッダー行の並びに
    合わせて列を配置する(固定の列順を決め打ちしていない)」ことと、
    「markRowsAsExportedがAnki出力済み列のセルだけを対象にする」ことを
    固定している。
    2026-08-05に**認可コードフロー(ログイン維持用Worker方式)の検証[6]を
    追加**した(PKCE/stateの照合、`access_type=offline`+`prompt=consent`、
    `/refresh`での無言の再取得、`invalid_grant`時のトークン破棄など)。
    `window.location`はjsdomだと実際の遷移を伴い`assign()`が使えないため、
    このセクションだけ`globalThis.window`を必要な範囲だけの偽物に差し替えて
    いる(`fakeWindow()`)。**`access_type=offline`と`prompt=consent`の
    両方を検証しているのは意図的**で、どちらかが欠けるとGoogleはリフレッシュ
    トークンを返さず、「ログインし直しても結局すぐ切れる」という分かりにくい
    症状になるため。
    2026-08-05に**401時の自動リトライの検証[7]を追加**した(Worker方式では
    401→`/refresh`→新しいトークンで再送まで自動で通ること、リトライは1回
    だけで打ち切ること、従来方式(B)では自動リトライしないこと)。
    **(B)の検証で`getAccessToken({workerUrl: ''})`を素で呼ぶとテストが
    止まる**——GISのスクリプト読み込み(`loadGisScript`)がjsdomでは永久に
    解決しないため。先に有効なアクセストークンを持たせてから呼ぶと、
    `hasValidAccessToken()`の早期returnでGISに触れずに`lastAuthOptions`だけ
    切り替えられる(テスト内のコメント参照)。
  - `npm run test:sync`(`test_sync.mjs`、2026-07-30追加): `lib/sync.js`の
    `mergeStock`(id単位の和集合、updated_at基準のLWW、tombstoneによる
    削除の伝播)・`ensureItemIds`(既存ストックへの移行)・`capacityPercent`と、
    `lib/sheets.js`の`readSyncState`/`writeSyncState`(隠しタブ`_AppSync`が
    無ければ`hidden:true`で自動作成し、固定レンジ`A1:B6`で読み書きすること)を
    fetchモックで検証する。詳細は下記「Web版の複数端末間の同期」を参照。
    2026-08-05に[5]`readSyncState`がA列のキー名で引くこと(行の並びが
    `SYNC_ROW_KEYS`と違っても取り違えないこと)と、[6]`exceedsCellLimit`/
    `CAPACITY_WARN_PERCENT`の判定を追加した。
  - `npm run test:worker`(`test_worker.mjs`、2026-08-05追加): `worker/src/index.js`
    (Googleのトークン交換を中継するCloudflare Worker)の単体テスト。
    **Cloudflareの実行環境もwranglerも不要**——Workerのエントリポイントは
    `export default { fetch(request, env) }` という素のWeb標準APIなので、
    Nodeからそのままimportして呼べる。Googleのトークンエンドポイントへの
    通信だけをfetchモックで差し替えており、実際のGoogleにもCloudflareにも
    アクセスしない。固定しているのは CORS の絞り込み・`/config`が
    **client_secretを一切返さないこと**・`/token`が`client_secret`を
    Worker側で付与すること・`Cache-Control: no-store`・**`invalid_grant`を
    握り潰さずそのまま透過させること**(アプリ側の`refreshAccessToken`が
    これを見て保存済みトークンを捨てるため、ここが変わると
    「ログインし直しても復帰できない」状態になる)など。
    2026-08-05に`GET /appconfig`の検証[5]を追加した。**秘密情報を返す
    エンドポイントなので、本人確認を通さずに返してしまわないことが最重要**:
    トークン無し/別アカウント/別アプリ向け/期限切れ/メール未確認をすべて
    拒否し、かつ**`ALLOWED_EMAIL`未設定なら誰にも返さない(fail closed)**
    ことを固定してある。
  - `npm run test:quota`(`test_quota.mjs`、2026-08-06追加): `lib/quota.js`の
    単体テスト。**上限値をソースに持たない**設計の要点を固定してある
    (429応答の`quotaValue`からの学習、日次(PerDay)だけを学習し分あたり
    (PerMinute)は学習しないこと、日付が変わってもカウントは0に戻すが学習した
    上限は忘れないこと、リトライも1回として数えること)。最小限の
    `localStorage`を用意してから`gemini.js`を読み込むので、
    `callGemini()`経由での記録・学習まで通しで検証できる。
    `localStorage`が使えない環境で例外にならないことも確認している。
  - **`verify`系2本が呼ぶPythonは環境変数`ANKI_TOOL_PYTHON`で差し替えられる**
    (2026-08-29追加。既定は従来どおり`python3`)。この2本は
    `execFileSync('python3', ...)`とハードコードされており、`python3`という
    名前で起動できるPythonが無い環境ではここだけ失敗していた。片桐のWindows
    実機では**WindowsAppsのスタブ**が先に見つかり、genankiの入った
    `C:\Python314\python.exe`とは別物になる(`exit status 9009`)。

        ANKI_TOOL_PYTHON=/c/Python314/python.exe npm test

    以前は「この2ファイルの`'python3'`を実際に使えるコマンドに直すこと」と
    書いていたが、それだと毎回ソースを書き換えることになり、その状態で
    コミットしてしまう事故のもとだったため環境変数に変えた。
- 実装時に判明した注意点:
  - `card_def_builder.build_deck_from_def()`は`due`を指定しないため、
    全カードの`due`は0になる(due_scheme: `{"type": "fixed_zero"}`)。
  - `grammar_multi_builder.build_deck()`は`due`にitemsのリスト内インデックス
    を使う(due_scheme: `{"type": "index"}`)。
  - `build_shuujuku_v1.build_deck()`は`due`にNumフィールドと同じ続き番号を
    使う(due_scheme: `{"type": "field", "key": "num"}`)。
  - `models.mod`はgenankiが書き出し時刻で埋める値。共有JSONには固定値
    (0)で入っているので、apkg生成時に現在時刻で上書きしている。
  - 日本語Windowsでは標準入出力の既定がcp932になるため、検証スクリプトは
    いずれもPython呼び出し時に`PYTHONUTF8=1`を渡している。

### Web版の複数端末間の同期(2026-07-30実装)

「作業内容(単語/AIに質問/習熟用の各ストック)を別のPC・スマホ間で同期したい」
という要望への対応。片桐から「今のGoogleログインの流用でなんとかならないか」
と聞かれ、調査の結果、**DailyConversation機能で既に使っている`spreadsheets`
スコープのGoogleログインをそのまま流用する形で実現した**(Drive APIへの
スコープ追加・再同意は不要)。保存先は「添削結果」スプレッドシート内に
自動作成する、片桐の目に触れない隠しタブ`_AppSync`(`docs/lib/sheets.js`の
`SYNC_SHEET_NAME`)。

**同期対象は単語/AIに質問/習熟用の3ストックのみ**。DailyConversationの
「未出力行」はシートそのものが実体のため、この3つと違って端末間で既に
自動的に同じ内容が見える(そもそもローカルに複製していない)。ローカルの
除外リスト(`daily_pending_exclusions`相当)・出力済み記録は端末ごとの
表示フィルターに過ぎず「作業内容」ではないと判断し、今回のスコープからは
意図的に外した。

#### トレードオフの緩和(単純な「後勝ち上書き」にしなかった理由)

同期を「リモートの内容で丸ごと上書き」する設計だと、同期し忘れた端末が
古いスナップショットで上書きし、他端末が追加した内容を消してしまう
リスクがある。これを緩和するため、**id単位の和集合マージ**
(`docs/lib/sync.js`の`mergeStock`)にした:

- 各ストック項目に生成時点で`id`(`newSyncId()`、UUID)と`updated_at`を
  持たせる(既存データには移行処理`ensureItemIds`が初回読み込み時に
  1回だけ付与する)。
- 同期のたびに「ローカルの内容」と「シートから読んだ内容」をidをキーに
  和集合で結合する。同じidが両側にあれば`updated_at`(無ければ
  `generated_at`)が新しい方を採用する単純なLast-Write-Wins。
  **フィールド単位の3-wayマージまでは行わない**(片桐一人が順番に
  端末を使う想定であれば実用上十分と判断)。
- 削除(選択削除・ストッククリア・習熟用の出力成功によるクリア)は
  「打ち消し記録(tombstone)」としてidを記録し(`onDeleteSelected`/
  `onClearStock`/`onExportShuujuku`が`addTombstoneIds`を呼ぶ)、
  同期時にローカル・リモート双方のtombstoneの和集合を取ってから
  マージ後の項目を除外する。**これが無いと、削除前の古いスナップショットを
  持つ端末が同期するたびに削除済み項目が復活してしまう**。
- 出力済み(`exported_at`)フラグのリセット(`onResetExported`)・出力成功時の
  `exported_at`付与(`onExport`)は、単なるフィールド変更として
  `updated_at`を打ち直すことで「新しい変更」として優先されるようにしてある
  (tombstoneは使わない。項目自体は消えないため)。
- 単語/AIに質問/習熟用ストックが既に持つ「重複していても常に追加→一覧で
  ⚠表示→手動で選んで削除」という設計と相性が良く、同期の衝突が起きても
  基本的にデータ消失ではなく「一覧に一時的に重複して見える」形に倒れ、
  既存の重複検出・手動削除UIでそのまま解消できる。

#### 同期データの分割保存(2026-08-05追加)

片桐から「**AIに質問の占有率が50%近く、すぐ100%になってしまう**」と報告を
受けての対応。実データで測ると Grammar Multi は**1件あたり約1,020文字**
(内訳の大半は`<div class="whynot-item">`等のHTML定型部分)で、1セル
50,000文字では**約49件 = 質問16回分**しか入らなかった。

- **Sheetsの50,000文字制限は「1セルあたり」で、シート全体ではない**
  (1シートは1,000万セルまで持てる)。そこで1キーの値を複数セルへ分けて書き、
  読むときに連結する。A列がキー名、**B列以降がチャンク**という構成。
  `sync.js`の`splitIntoChunks`/`joinChunks`、`sheets.js`の
  `readSyncState`/`writeSyncState`が担当する。
- `SYNC_CHUNK_SIZE = 45000`(50,000ちょうどにしないのは、Googleが数える
  「文字数」とJavaScriptの`String.length`(UTF-16のコード単位数)が絵文字などの
  BMP外文字でずれるため)、`SYNC_MAX_CHUNKS = 20` → **1キーあたり
  900,000文字 ≒ Grammar Multi で約880件(質問290回分)**。
  **増やす副作用はほとんど無い**(使わないセルは空文字で書かれるだけ)ので、
  逼迫したら`SYNC_MAX_CHUNKS`を増やせばよい。
- **下位互換**: 読み取りは「B列以降を全部連結する」だけなので、分割対応より
  前に書かれたデータ(1キー=1セル)もそのまま読める。片桐の既存データに
  移行作業は不要(`test_sync.mjs`の[4.5]で固定してある)。
- **使わないチャンク列も必ず空文字で埋めること**。短い行を書くとSheetsは
  足りない分を「変更なし」として扱うため、前回より短くなったときに古い
  チャンクが残り、読み直したとき壊れたJSONになる。
- 上限を超えた場合は**切り詰めずに例外を投げる**(切り詰めると読み直した
  ときにJSONとして壊れるため)。通常は`app.js`の`runSync`が
  `exceedsSyncLimit`で事前に止める。
- `capacityPercent`の分母は1セル(50,000)ではなく`SYNC_VALUE_LIMIT`(900,000)に
  変更した。`exceedsCellLimit`は`exceedsSyncLimit`へ改名してある。
- **圧縮は見送った**(2026-08-05)。実データでgzip+base64を測ると約3.7分の1に
  なる(HTMLの定型部分が繰り返されるためよく縮む)が、分割保存で既に20倍の
  余裕があり、単体では16回→52回にしかならない。中身がシート上で読めなく
  なる・`CompressionStream`非対応環境へのフォールバックが要る、という
  デメリットに見合わないと判断した。将来さらに逼迫した場合は、まず
  `SYNC_MAX_CHUNKS`を増やすこと。それでも足りなければ圧縮を検討する。

#### セル容量%の表示と上限の事前ガード

片桐から「シートの1セルあたりの文字数上限(50,000文字)にどれだけ近づいて
いるか可視化したい」との要望があり、`docs/lib/sync.js`の
`capacityPercent(jsonString)`が同期のたびに各ストックのJSON文字列長を
50,000文字に対する割合(%)として計算し、同期完了時のステータス表示
(⚙設定「複数端末間の同期」)に「単語 x% / AIに質問 y% / 習熟用 z%」の形で出す。

**2026-08-05に、書き込み前の上限チェックと事前警告を追加した**。それまで
`capacityPercent`は計算していたものの、表示するのは`writeSyncState`が
**成功した後**だった。使用率が100%を超えた瞬間、Sheets APIが素の400を返して
同期が丸ごと止まり、しかもどのストックが原因か分からないメッセージになる
(「AIに質問が19.6%」という報告が既に出ており、到達しうる状態だった)。

- `exceedsCellLimit(jsonString)`: 上限超過の判定。`runSync`が`writeSyncState`の
  **前**に全ストックを検査し、超えていたら書き戻しを中止して、原因のストック名と
  対処方法(各タブの「出力済みを削除」)を添えたメッセージを出す。
  **このときリモートの取り込み(マージ)自体は既に完了している**ので、その旨も
  明記する(データが失われたと誤解されないため)。
- `CAPACITY_WARN_PERCENT`(70%): この使用率を超えたら、まだ書き込めるうちに
  警告する。上限に達してからでは「同期が一切通らない」うえに、復旧手段を
  実行するために開くアプリ自体が同期できないという手詰まりになりやすいため、
  余裕のあるうちに知らせる設計にした。

#### 実装(複数端末間の同期)

- `docs/lib/sync.js`(新設): `mergeStock`/`ensureItemIds`/`capacityPercent`/
  `parseIdArray`/`newSyncId`/`exceedsCellLimit`。通信を一切持たない純粋関数
  のみで、`tools/test_sync.mjs`が単体テストする。
- `docs/lib/sheets.js`: `readSyncState`/`writeSyncState`(+ 内部の
  `ensureSyncSheetExists`)を追加。`_AppSync`タブが無ければ
  `spreadsheets.batchUpdate`の`addSheet`(`hidden: true`)で自動作成し、
  固定レンジ`A1:B6`(`SYNC_ROW_KEYS`、3ストック×items/tombstonesの6行)を
  1回のAPI呼び出しでまとめて読み書きする(往復回数・書き込みレースの窓を
  小さくするため)。
  - **`readSyncState`はA列のキー名で引くこと**(2026-08-05修正)。以前は
    `values[i][1]`と**行の位置だけ**で読んでおり、A列に書いてあるキー名を
    一切照合していなかった。将来`SYNC_ROW_KEYS`の順序が変わる・途中にキーが
    増えると、既にシートを持っている端末が「単語のJSONを習熟用として
    読み込む」取り違えを起こす——エラーにならず静かにストックが混ざり、
    次の書き戻しで他端末にも伝播するため気づいたときには手遅れになる。
    キーで引いておけば順序の変更に対して無害になる。
- `docs/app.js`: ⚙設定の「🔄 今すぐ同期」ボタン(`onSyncNow`)が
  ログイン→`readSyncState`→3ストックそれぞれ`mergeStock`→ローカル反映・
  再描画→`writeSyncState`を1回の操作で行う(pull-merge-pushをまとめることで
  レースの窓を小さくする設計。真の同時書き込みは想定していない)。
  単語/AIに質問/習熟用の生成箇所(`onWordGenerate`/`onAiAskGenerate`の
  3問生成・4問目の習熟用生成/`generateShuujukuCandidatesFromRows`)は
  すべて生成時に`id`/`updated_at`を付与するよう修正した。
  一覧のチェックボックスの`data-row-id`(`checkedRowIdsOf`が読む)も、
  この3タブについては配列インデックス(`String(i)`)からこの`id`に
  切り替えた(tombstone記録にそのまま使うため)。
- 同期は**自動実行ではなく手動ボタン**(端末を切り替える前後に押す運用を
  ⚙設定の説明文で案内している)。
- **Googleログインの窓口をヘッダーに一本化(2026-07-30)**: 同期機能を追加した
  当初、Googleログインの導線がDailyConversationタブの中にしか無く、他のタブ・
  ⚙設定を開いた状態から同期するにはわざわざDailyConversationタブを
  開いてログインし直す必要があった。片桐の指摘を受け、まずヘッダー
  (`⚙設定`ボタンの左)に常設のログインボタン(`header-signin`)を追加。
  さらに続けて「DailyConversationタブ側のログインUIは(ヘッダーと二重に
  なって)無駄なので削除、ただしログインしないと使えないことは明示してほしい」
  との指示を受け、DailyConversationタブの「① Googleにログイン」カード
  (ボタン2つ+ステータス表示)を完全に削除し、ログイン/ログアウトとも
  ヘッダー(`header-signin`/`header-signout`)だけに一本化した。
  - タブ削除に伴い見出し番号を繰り上げた: 旧②(英文入力)→①、
    旧③(未出力行一覧)→②、旧④(apkg出力)→③。本文中の相互参照
    (「②の一覧」「③のチェックボックス」等)もこれに合わせて修正した。
  - タブの先頭に警告色(`--warn-bg`、`.login-required-hint`)の注意書きを
    常設し、「ログインが必要」であることを明示した(削除前は「① Google
    にログイン」という見出し自体がその役割を兼ねていたため、単純に節を
    消すだけだと明示性が失われてしまう)。
  - ログイン状態の管理は`updateGoogleAuthStatus()`(旧`updateDailyAuthStatus`
    から改名。もうDailyConversationタブの要素を一切触らないため)に
    一本化してあり、`onHeaderSignIn`/`onHeaderSignOut`/
    `requireSheetsAccess`/`onSyncNow`等、ログイン状態が変わりうる箇所は
    全てこれを呼ぶだけでよい。
- **同期ボタンもヘッダーに追加(2026-07-30)**: ⚙設定を開かなくても同期できる
  よう、ログインボタンと同じ列に「🔄 同期」ボタン(`header-sync-now`)を
  追加した。⚙設定内の既存ボタン(`sync-now`、容量%の説明文と一緒に置いて
  あるため、そちらは削除せず残した)と実処理を共有できるよう、
  `onSyncNow`の中身を`runSync(statusEl, btnEl)`に切り出し、
  `onSyncNow`/`onHeaderSyncNow`はそれぞれ自分の表示先(`sync-status`/
  `header-sync-status`)を渡すだけにしてある。
- **ログイン/同期の状態表示は「ページ上端の通知バナー」、ログ本体は⚙設定
  (2026-08-06、置き場所の4度目にして最後の変更)**: この状態表示
  (`header-auth-status`/`header-sync-status`)は、ヘッダーの枠の中の文字 →
  「🗒 ログ」ボタン直下の`position:absolute`ポップアップ → 画面右上の
  `position:fixed`トースト、と短期間に3度置き場所を変えたが、いずれも
  「ヘッダーのボタンに被って読みづらい」という問題が残った。**画面に
  浮かせる方式である限り、下にある何かは必ず隠れる**というのが結論。
  現在はページの一番上に横いっぱいで差し込まれるバナー(`#notice-banner`、
  `position: sticky; top: 0`)にしてある。stickyは通常のレイアウトに参加
  するため、表示された分だけ下の内容(ヘッダー・タブ)が押し下げられて
  **何とも重ならない**うえ、スクロールしても画面上端に残る。
  中身の`<p>`が全て`hidden`(=`display:none`)のときは高さ0になるので、
  何も出ていない間はページの見た目に一切影響しない(そのため余白は土台側の
  padding/gapではなく、個々の`.notice`のmarginで付けている)。
  - **同時に「🗒 ログ」ボタンを廃止し、ログ本体を⚙設定の「ログ」節へ
    移した**(`#app-log`、`appendAppLog()`)。旧ボタンは「自動で隠れた
    直前の1件をもう一度出す」だけのもので、履歴を追えなかった。現在は
    `data-log`属性を持つ状態表示の文言を`setStatus`が履歴として積む
    (最大`APP_LOG_MAX`=50件、新しいものが上、保存はせずページ再読み込みで
    消える)。`showLoading`の経過表示(「〜中...」)は積まない——結果は必ず
    最後の`setStatus`で記録されるため、積むとログが読みにくくなるだけ。
  - **ヘッダーの枠(`.header-actions`)からoverflow指定をまるごと撤去した**。
    「枠の高さを一定に保つ」ため`flex-wrap: nowrap` + `overflow-x: auto`で
    横スクロールに逃がしていたが、狭い画面でボタンが見切れ、スクロール
    しないと全部を見られない状態になっていた(片桐の指摘)。加えて、
    **CSSの仕様上`overflow-x`だけを指定すると`overflow-y`も`auto`扱いに
    なる**ため、`overflow-y: visible`を明示しても⋮メニュー(下へ飛び出す
    `position:absolute`)のクリップを防げていなかった。素直に折り返す方式に
    変更し、`.toolbar-group`も`flex-shrink: 1`にした(枠ごと画面外へ
    はみ出してページが横スクロールするのを防ぐため)。ログボタンが減った
    ことで、通常の画面幅ではそもそも折り返さない。
  - `.status[hidden] { display: none; }`をCSSに明示してある。`.status.loading`が
    `display:flex`を直接指定しているため、これが無いと`hidden`属性が効かない
    (`.header-menu-panel[hidden]`と同じパターン)。目立つ位置にあるバナーで
    「消えるべきものが消えない」は分かりやすい不具合になるので念のため。
  - **この変更の直後に実機で「⋮メニューが開かない」「OAuthクライアントID
    またはWorker URLを設定してください、と出てログインできない」という
    2つの症状が同時に出た(2026-08-06)**。原因は**ブラウザが古い`app.js`を
    キャッシュしたまま新しい`index.html`を読み込んだこと**(この変更で
    `header-status-reveal`を削除し`app-log-clear`を追加したため、
    どちらが古くてもIDが食い違う)。`bindEvents()`が
    `$('id').addEventListener(...)`を素で並べていたため、**1つでもIDが
    見つからないとそこで例外になり、`bindEvents()`の残り全部と、それを
    先頭で呼ぶ`init()`の残り全部(Worker URLの既定値の設定など)が丸ごと
    実行されない**という壊れ方をしていた——症状が2つに見えたのはこのため
    (⋮のイベント登録が飛ぶ + Worker URLが空のまま)。対策は2つ:
    - `on(id, type, handler)`ヘルパーを追加し、`bindEvents()`内の登録を
      すべてこれ経由にした(要素が無ければ警告を出して**その1件だけ**
      飛ばす)。`bindPersistentCheckbox`も同様。多少の食い違いでアプリ
      全体が使えなくなることはもう無い。
    - `index.html`の`style.css`/`app.js`の参照に`?v=YYYYMMDD<連番>`を
      付けた。**`docs/`配下を変更したらこの値も必ず更新すること**
    - **`?v=`だけでは足りない(2026-08-06に再発)**。GitHub Pagesは
      **HTML自体を約10分キャッシュする**ため、`index.html`が古いと
      **古い`?v=`のapp.jsを要求する**——つまり両方が揃って古いままになる。
      「すべて大文字の語句が誤り扱いされる」と報告を受けて調べたところ、
      配信物は新版(`curl`で`?v=`と新関数の存在を確認)で、ブラウザだけが
      旧版を読んでいた。**この失敗は挙動からは区別が付かない**ので、
      ⚙設定の先頭に**いま動いているapp.jsの版**を表示するようにした
      (`APP_VERSION`。`import.meta.url`のクエリから読むので二重管理不要。
      `console.info`にも出す)。同種の報告を受けたら、まずこの値を
      確認してもらうこと。回帰テストは`test_web_ui.mjs`の[1]。
      (更新し忘れると同じ食い違いが再発しうる。`app.js`が`import`する
      `lib/*.js`を変更した場合は、そちらにも同じ考え方が要る点に注意)。
    - **実際に3度目の再発(2026-08-20)**。習熟用のフィールド構成をv2へ
      変えたとき、`docs/`配下を変更したのに`?v=`を更新し忘れ、ブラウザが
      古い`app.js`と`lib/shuujuku.js`を読み続けて**旧Num/Content形式の
      カードが出力され続けた**。対策として`?v=`の適用範囲を広げた:
      - `lib/shuujuku.js`の`import`にも`?v=`を付けた(`lib/sheets.js`と
        同じ方式。**他から`import`されていないモジュールにだけ付けること**
        ——同じモジュールを別々のURLで読むと実体が2つできる)。
      - `shared/`配下(プロンプト・`card_defs.json`・`anki_schema.json`)は
        `fetchText()`が`APP_VERSION`を付けて取りに行くようにした。
        `card_defs.json`が古いまま新しい`lib/*.js`と組み合わさると、
        フィールドが空のカードが出力されてしまうため。版は`app.js`自身の
        `?v=`から取るので、`index.html`の値を更新すれば一緒に切り替わる
        (開発時=`?v=`無しの場合は`(開発版)`になるので付けない)。
    - 回帰テスト: `test_web_ui.mjs`の[1]に「Worker URLの既定値が入って
      いること」(=`init()`が最後まで進んだ目印)を追加した。
- **ヘッダーの⋮メニューを廃止し、「⚙ 設定」を直接置いた(2026-08-06)**:
  2026-07-30に「ログイン周りがごちゃごちゃしている」との指摘を受けて
  設定を格納するために作ったメニューだが、状態表示とログをこの枠から
  追い出してボタンが減り幅に余裕ができたため、片桐の指示で表に戻した
  (中身が「設定」1つだけのメニューは、ワンクッション増やすだけで
  意味が無くなっていた)。`openHeaderMenu`/`closeHeaderMenu`/
  `onHeaderMenuToggle`と、外側クリック・Escapeで閉じる`document`
  レベルのリスナー、`.header-menu`/`.header-menu-panel`のCSSは
  まるごと撤去済み。
- **既存のDailyConversationの認証・スプレッドシート設定(クライアントID・
  スプレッドシートID)をそのまま流用する**ため、同期専用の新しい設定項目は
  無い(シート名の設定は同期には使わない。`_AppSync`という固定タブ名を使う)。
- テスト: `tools/test_sync.mjs`(新設、`npm run test:sync`)が
  `mergeStock`の和集合・LWW・tombstone除外・`ensureItemIds`の移行・
  `capacityPercent`の計算・`readSyncState`/`writeSyncState`の隠しタブ
  自動作成をfetchモックで検証する。既存の`test_web_ui.mjs`等6本も
  この変更後に全て通過することを確認済み(2026-07-30)。

#### 起動時の自動読み込み(2026-08-05追加)

同期は手動ボタンのみだったため、押し忘れると「古い状態の端末で作業を始めて
しまう」という、衝突のいちばんの原因が残っていた。ページを開いたときに
シートの内容を**読み込むだけ**の同期を自動で行うようにした
(`autoPullOnStartup()`、`docs/app.js`)。

- **書き戻し(push)は自動化しない**。利用者が何も操作していないのにこの端末の
  内容でシートを上書きすることになり、意図しない伝播(例: 別端末で追加された
  直後に、古い端末を開いただけで巻き戻る)が起きうるため。マージ自体は
  和集合なので pull だけでもデータは失われない。
- `runSync`(pull-merge-push)との共通部分は`mergeRemoteIntoLocal(remote)`に
  切り出してある。戻り値の`newState`は`writeSyncState`にそのまま渡せる形で、
  pullのみの経路では使わないだけ。`added`(増えた件数)は「何件取り込んだか」の
  表示に使う。
- **非ブロッキング**: 未ログイン・設定未入力・通信失敗のいずれでも静かに
  諦めてアプリの起動を続ける。`init()`からは**awaitせずに**呼ぶ(通信を待つ間
  アプリが使えないと不便なため)。取り込みが0件のときは何も表示しない
  (毎回の起動でメッセージが出るとノイズになる)。
- **起動時に勝手にログインさせない**: `isSignedIn()`が偽なら何もしない。
  でないと、ページを開いただけで同意画面のポップアップやページ遷移が
  起きてしまう。
- ⚙設定「複数端末間の同期」の「起動時に自動で読み込む」チェックボックス
  (`sync-auto-pull`、既定ON)で切れる。`bindPersistentCheckbox`で永続化して
  おり、**`bindEvents()`内の登録は`init()`末尾の`autoPullOnStartup()`より
  前に行われる必要がある**(復元した値を見て判断するため。`bindEvents()`は
  `init()`の先頭で呼ばれるので現状は問題ない)。

#### バックアップ(書き出し / 読み込み、2026-08-05追加)

デスクトップ版はapkg生成のたびに`backup/`へ自動保存するが、Web版は
`downloadBlob()`がブラウザのダウンロード機構を呼ぶだけで、アプリ側は生成物を
一切保持していない(File System Access APIによる保存先固定はモバイルでの
対応状況が不安定なため見送られている)。つまり**ストックの項目こそが「Ankiに
取り込む前の内容」を再現できる唯一のコピー**であり、「出力済みを削除」や
ブラウザのデータ削除で失うと復元できない。この非対称性を埋めるための、
依存を増やさない最小の手当て(⚙設定の「バックアップ」節)。

- **複数端末間の同期とは役割が違う**。同期はシート上に1セット(=最新の状態)
  しか持たないため、誤って削除した内容は同期しても戻ってこない(むしろ削除が
  他端末へ伝播する)。バックアップは「その時点のスナップショットをファイルと
  して手元に残す」もの。
- 書き出し(`onBackupExport`): 3ストックの内容 + 習熟用の続き番号
  (`shuujuku_next_num`)を1つのJSONにして`downloadBlob`で保存する。
  `format: 'anki-tool-backup'`と`version`を持たせてあり、読み込み側が
  無関係なJSONを弾ける。
- 読み込み(`onBackupFileSelected`): **現在の内容に足し合わせる**
  (既存項目は消さない)。**削除済み(打ち消し記録にあるid)の項目は、
  新しいidを振り直して復元する**——これが実装上の要点で、元のidのまま
  マージすると`mergeStock`が打ち消し記録を見て除外し、「バックアップから
  戻したのに復活しない」という一番困る挙動になる。打ち消し記録から
  取り除く方式は、リモート側の記録が残っている限り次の同期でまた消える
  ため解決にならない。新しいidにすれば他端末へも普通の新規追加として
  伝わる。同じ内容が二重に見えることはあるが、このアプリは元々
  「重複は常に追加して⚠表示し、手動で間引く」方針で統一されており、
  既存の重複検出UIでそのまま解消できる。
- 習熟用の続き番号は**既存の値とバックアップの値の大きい方**を採用する
  (小さい方に戻すと、既にAnkiにあるカードとNumが衝突しうるため)。
- `input[type=file]`は同じ値の再選択では`change`が起きないため、
  ハンドラの先頭で必ず`input.value = ''`しておくこと。

#### 打ち消し記録(tombstone)の刈り込み(2026-08-05追加)

削除のたびにidが1つ増え、**無期限に増え続ける**設計だった。tombstoneは
itemsと同じ50,000文字のセル上限を持つ別の行に入るため、UUID(36文字)+
引用符・カンマで1件約39バイトとして1,280件ほどで書き込めなくなる。

- `sync.js`の`pruneTombstoneIds(ids, max = MAX_TOMBSTONES)`が上限
  (`MAX_TOMBSTONES = 500`、約20KB = セル上限の約39%)を超えたぶんを
  **古い方から**捨てる。`mergeStock`の戻り値と、`app.js`の
  `saveTombstoneIds`の両方を通す。
- **「古い」は配列の並び順で判断している**。記録はid文字列だけで時刻を
  持たない(時刻を持たせると1件あたりの容量が倍近くなり、容量を減らすという
  目的と衝突する)。そのため**ソートしてはいけない**——2026-08-05に
  `mergeStock`と`saveTombstoneIds`の両方から`.sort()`を外した。ソートすると
  並びがUUIDの辞書順になり、刈り込みの判断材料としての意味を失う。
  `Set`は挿入順を保つので、重複除去だけなら順序は壊れない。
- **捨てても安全な理由**: 打ち消し記録は「古いスナップショットを持つ端末が
  同期しても復活させるな」という目印であり、全端末が同期を終えた後は不要に
  なる。問題が起きるのは「非常に古い削除を、まだ一度も同期していない端末が
  持っている」場合だけ。万一復活しても**データ消失ではなく一覧に重複が
  現れるだけ**で、既存の「⚠ 重複」表示から手動で消せる(このアプリ全体の
  設計方針と同じ)。

#### 出力済みカードの削除(セル容量対策、2026-07-30追加)

片桐から「AIに質問のセル使用率が19.6%とかなり高い」と報告を受けて対応した。
**原因**: `onExport`(単語/AIに質問の`.apkg`出力)は出力後もカードを削除せず
`exported_at`を付けてストックに残し続ける設計(2026-07-29、「出力済みタグ
管理」の項を参照)だが、`runSync`は出力済みも含めた**ストック全体**を
`_AppSync`タブへ書き込むため、出力済みカードが積み上がるほど同期のセル
使用率も際限なく増えていく。特にGrammar Multi(AIに質問)は
Question/Choices/Answer/Example/ExampleJA/Why/WhyNotと単語よりフィールド数・
HTML量が多く、影響を受けやすい。

- **対応**: 単語/AIに質問タブに「出力済みを削除」ボタン
  (`word-delete-exported`/`ai-ask-delete-exported`→`onDeleteExported(tabKey)`)
  を追加した。既存の「出力済み履歴をリセット」(`exported_at`フラグだけを
  消す、カードは残る)とは別物で、こちらは`exported_at`が付いたカードを
  **ストックから完全に削除**する。削除したidは`onClearStock`/
  `onDeleteSelected`と同じく打ち消し記録(tombstone)に残すため、次回の同期で
  リモート側からも取り除かれ、実際にセル使用率が下がる。
- **バックアップに関する検討(片桐からの指摘を受けた設計判断)**: 「デスクトップ版は
  `backup/`フォルダに生成apkgを自動保存しているが、Web版はどうなっているか」
  という指摘を受け調査した。**Web版には自動バックアップの仕組みが無い**
  ——`downloadBlob()`がブラウザの通常のダウンロード機構を呼ぶだけで、
  アプリ側は生成物を一切保持しない(File System Access APIで保存先フォルダを
  固定する案も検討したが、モバイルブラウザでの対応状況が不安定なため
  見送った。この点はデスクトップ版に対する明確な弱点として残る)。
  つまり「ストックの項目」こそが、Ankiへ取り込む前の内容を再現できる
  唯一のコピーであり、削除すると復元できない。この非対称性を踏まえ、
  `onDeleteExported`は**片桐が明示的にボタンを押した場合のみ**実行され、
  確認ダイアログで「ダウンロードした.apkgが実際にAnkiへ取り込み済みで
  あることを確認してから実行すること」「取り消せないこと」を明示する
  (`onResetExported`のように自動連鎖では絶対に呼ばない)。
- 習熟用(音読)タブには同種のボタンを追加していない。習熟用は元々
  `onExportShuujuku`が出力成功時にストック全体を空にする設計
  (2026-07-27時点の既存仕様、出力済みを残さない)のため、この問題自体が
  発生しない。
- テスト: `tools/test_web_ui.mjs`の単語タブのセクション[6.9]に、削除後に
  ストックが空になること・削除したidが打ち消し記録
  (`anki_tool_word_tombstones`)に残ることを検証するアサーションを追加した。

#### 「設定済みのはずなのに同期がスプレッドシートID未設定エラーになる」報告(2026-07-30)

片桐からスマホで報告。`runSync`は`sheetsConfig()`が入力欄から直接`.value`を
読むだけの単純な実装で、コード上の不具合は見つかっていない
(2026-08-05のログイン維持対応で、必須項目の判定は`missingAuthConfigMessage()`
経由になった——Worker URLを設定していればクライアントIDは不要になったため
——が、「入力欄の値をそのまま読む」という基本構造は変わっていない)。
**最も疑わしいのは以下のいずれか**
(コードのバグというより、この2値が同期対象外という設計とUIの分かりにくさに
起因する可能性が高い):

- クライアントID・スプレッドシートIDは(APIキーと同様に)意図的に**複数端末間の
  同期の対象外**にしてある(実データではなく秘密情報に準ずる設定値のため、
  「Web版の複数端末間の同期」の項を参照)。そのため、PCで設定していても
  スマホ側では別途入力しない限り空のまま。
- スプレッドシートIDの入力欄にはプレースホルダーとして
  `1ruIEHQk8J0rjjQQdiaT2Nvnje...`という(実物そっくりの)灰色の例文が
  入っており、実際の値が未入力でもスマホの小さい画面では一見「入力済み」に
  見えてしまう可能性がある。
- **対応**: `runSync`がこのエラーになった際、⚙設定を自動的に開き、
  空になっている方の入力欄(ログイン設定優先、次にスプレッドシートID)へ
  `scrollIntoView`+`focus()`する処理を追加した。実際にその場でフィールドが
  空かどうか(プレースホルダーの薄い文字か、入力済みの濃い文字か)を
  一目で確認できるようにするための対応で、根本原因の特定ではなく
  「次に同じ状況になったときに自己診断しやすくする」ための改善。
  エラー文言にも「これらの値はブラウザごとに別々に保存される」ことを
  明記した。
- 引き続き実機での再現確認待ち。もしフィールドが実際に空だった場合は
  単純な未設定(スマホ側で改めて入力すれば解決)、濃い文字で値が入って
  いるのにこのエラーが出る場合は追加調査が必要(その場合はブラウザの種類・
  「ホーム画面に追加」で開いているか等の情報が手がかりになる)。

#### 未検証・既知の限界

- 片桐の実機での動作確認(実際にPC/スマホ間でシートを介した同期が
  意図通り動くか)はまだ行っていない。
- 真に同時(秒未満)に複数端末が同じ項目を編集した場合のフィールド単位の
  3-wayマージまでは行わない(item全体を`updated_at`で比較するだけ)。
- 打ち消し記録(tombstone)のidリストは無期限に増え続ける(デスクトップ版の
  `exported_keys`と同じ設計判断)。セル容量%の表示があるため、将来
  上限に近づいた場合は片桐が気づける想定だが、現時点で圧縮・古い記録の
  刈り込みは実装していない。

### ブラウザだけでのapkg生成(2026-07-28に実現可能と確認)

「apkgをスマホで完結できないか」という片桐の質問を受けて調査し、
**バックエンド無しでも実現可能**であることを確認した。これが成立するなら
フェーズ2で想定していたCloud Runバックエンドは不要になる。

- 技術構成: `sql.js`(SQLiteのWebAssembly版)でAnkiのSQLite DBを組み立て、
  `JSZip`等でmedia(TTSのmp3)と一緒にzip化すれば`.apkg`になる
  (`.apkg`の実体は「SQLite DB + mediaのJSON対応表 + 連番のメディア
  ファイル」を固めたzip)。
- **guidの互換性は実証済み(最重要)**: `genanki.guid_for()`は
  「SHA256の先頭8バイト→整数→独自base91テーブル」という単純な処理で、
  ブラウザ標準の`crypto.subtle.digest`と`BigInt`だけで再現できる。
  Node.jsで書いた実装とPythonの`genanki.guid_for()`が、片桐の実データの
  行IDを含む4ケースすべてで完全一致することを確認した(2026-07-28)。
  **guidが一致しないと再インポート時に既存カードが更新されず重複が量産され、
  学習履歴が壊れるため、Web版を実装する際は必ずPython側との一致テストを
  用意すること。**
- 未検証の残作業: AnkiのSQLiteスキーマ(genankiが生成するのは旧スキーマ11。
  現行のAnkiはインポート時に自動アップグレードする)の再現、mediaの埋め込み、
  iOS Safari/Androidでのダウンロード→AnkiMobile/AnkiDroidで開く導線。
- **カード定義の共有が前提条件**: Web版が同じ見た目のカードを出すには、
  CSS・テンプレート・model_idをPython版と共有する必要がある。既に
  `card_defs.json`(`card_defs.py`)という汎用の定義形式があるので、
  現在`build_*.py`側にしか無いDailyConversation/習熟用/Grammar Multiの
  定義もここへ寄せていくのが自然(単語タブは既に移行済み)。
  ただしDailyConversation・習熟用は単純なフィールド値の詰め替えではない
  独自レンダリングロジックを持つため、移行には設計検討が必要
  (`card_defs.py`のdocstring参照)。
  - 制約として片桐に伝達済み: Anki本体への直接投入(今の`auto_open_anki_var`
    のような一発連携)はスマホでは再現できず、「.apkgをダウンロード→
    AnkiMobile/AnkiDroidで開く」という一手間が残る。
- 「習熟用」「AIに質問」のGemini仮実装の本実装化: プロンプトの精度検証
  (実際にGemini APIキーを設定して動作確認していない、2026-07-24時点)、
  モデル名(`gemini-2.0-flash`)の妥当性確認、必要ならClaude APIへの切り替え検討
  (TTS音声が英文以外まで読み上げてしまうリスク自体は`extract_shuujuku_tts_text`
  による英文抽出で対応済み、2026-07-24。ただしGeminiが`examples`のen側に
  日本語混じりの文を返すなど、抽出前提が崩れるケースまでは防げないので、
  実データでの検証は引き続き必要)
- `PLACEHOLDER_TOKENS`の1項目の確認(上記「習熟用(ATSU方式)カード生成との関係」
  のローカルコピー注記を参照。低優先度)
- exeの再ビルド: `README_BUILD.txt`/`ANKI出力ツール.spec`は`tts_gui.py`+
  スプレッドシート連携対応に更新済みだが、実際のビルド・動作確認は未実施
  (現状は`ANKI出力ツール.bat`からpythonw起動で運用中のため急ぎではない)
- サービスアカウントJSONキーの保管場所がGoogle Drive同期フォルダ内のまま
  (片桐いわく仮置き。ローカル専用フォルダへの移動と、移動後の
  `SHEETS_WRITER_CREDENTIALS`環境変数の更新が必要)
