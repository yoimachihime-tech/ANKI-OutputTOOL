#!/usr/bin/env python3
"""
tts_gui.py
----------
「ANKI出力ツール」のGUI本体。スプレッドシート/AI生成によるAnkiカード作成
(DailyConversation・習熟用・単語)と、apkgへのGoogle Cloud TTS(Chirp 3: HD
対応)音声自動追加、Ankiへの出力までをまとめて扱う。バックエンド処理は
tts_core.py に分離されており、このファイルは tkinterウィジェットの構築・
イベント処理・見た目(テーマ)だけを担当する。

必要なライブラリ:
    pip install anki
    pip install sv-ttk              (モダンな丸みのあるダーク/ライトテーマ)
    pip install tkinterdnd2         (apkgのドラッグ&ドロップに使用。任意)
    pip install lameenc              (MP3圧縮に使用。任意)

実行方法:
    python tts_gui.py

APIキーは「このPCに保存する」にチェックしておくと、次回以降は
tts_core.CONFIG_PATH (config.json) に保存され自動入力されます
(平文で保存されるので、共有PCでは注意してください)。

Windows用の.exeにする方法(README_BUILD.txtも参照):
    pip install pyinstaller
    pyinstaller --onefile --windowed --name ANKI出力ツール tts_gui.py
    -> dist フォルダの中に ANKI出力ツール.exe ができます
"""

import datetime
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import traceback
import tkinter as tk
import tkinter.font as tkfont
from tkinter import filedialog, messagebox, simpledialog, ttk

import card_def_builder
import due_counter
import card_defs
import daily_pending_exclusions
import deck_builder
import gemini_client
import grammar_multi_stock
import sheets_reader
import sheets_writer
import shuujuku_stock
import tab_notes_state
import tts_core
import word_stock

try:
    import build_shuujuku_v1
    SHUUJUKU_AVAILABLE = True
except ImportError:
    SHUUJUKU_AVAILABLE = False

try:
    import grammar_multi_builder
    GRAMMAR_MULTI_AVAILABLE = True
except ImportError:
    GRAMMAR_MULTI_AVAILABLE = False

try:
    import build_word_v1
    WORD_AVAILABLE = True
except ImportError:
    WORD_AVAILABLE = False

try:
    import build_grammar_dailyconv_v1_final
    DAILY_BUILDER_AVAILABLE = True
except ImportError:
    DAILY_BUILDER_AVAILABLE = False

# 「1文=1フィールド」型ノートタイプの英文フィールド名(I1Ex1EN、I2Ex3EN など)。
# 習熟用v2と「ATSU表現・構文120選 (音読用・TTS対応)」がこの命名なので、
# ②のTTS対象フィールドの既定値をノートタイプ名ではなくこの形で決める
# (どちらのノートタイプでも、和訳(〜JP)や日本語混じりのパターン行を
# 読み上げ対象に含めないようにするため)。
EN_SENTENCE_FIELD_RE = re.compile(r"^I\d+Ex\d+EN$")

# UIフォントの候補(優先順)。コード中の font=("", ...) という書き方は
# 「Tkの既定フォント family を継承する」のではなく実際には "Arial" に
# 解決され、日本語部分はWindowsのフォントリンク機能でPCごとに異なる代替
# フォントへ置き換わる(2026-07-27に発覚。PCによって見た目が違う原因)。
# そのためこのリストから実在するフォントを1つ選び、全箇所で明示的に使う。
UI_FONT_FAMILY_CANDIDATES = ["Yu Gothic UI", "Meiryo UI", "Meiryo", "Yu Gothic", "MS PGothic"]

try:
    from tkinterdnd2 import DND_FILES, TkinterDnD
    DND_AVAILABLE = True
except ImportError:
    DND_AVAILABLE = False

try:
    import sv_ttk
    SV_TTK_AVAILABLE = True
except ImportError:
    SV_TTK_AVAILABLE = False

try:
    import winsound
    WINSOUND_AVAILABLE = True
except ImportError:
    # Windows専用(標準ライブラリ)。⚙設定の「テスト再生」機能でのみ使う
    # (アプリ内で再生位置を把握できる方式が必要なため、os.startfileでの
    # 外部プレイヤー起動には切り替えられない。非Windows環境では機能を
    # 無効化するだけで、アプリ自体は起動できる)。
    WINSOUND_AVAILABLE = False


# tkinterdnd2 がある場合は TkinterDnD.Tk を、無ければ通常の tk.Tk をベースクラスにする
_BaseTk = TkinterDnD.Tk if DND_AVAILABLE else tk.Tk


class AnkiTTSApp(_BaseTk):
    def __init__(self):
        super().__init__()
        self.title("ANKI出力ツール")
        self.geometry("1380x860")
        # ペイン縮小時はウィンドウ幅も連動して狭くなるため、最小幅は
        # 「設定列+縦タブ2本」が収まる程度まで許容する(この値がペイン両方を
        # 縮小したときの実際の幅より大きいと、minsizeでウィンドウが強制的に
        # 広げられてしまい、縮小タブの幅がずれる原因になる)
        self.minsize(480, 640)
        self.resizable(True, True)

        self._apply_consistent_font()

        self._config = tts_core.load_config()

        # readonly Comboboxは、マウスホバー中にホイールスクロールすると選択値が
        # 変わってしまうのがtkinterの既定動作。画面を上下スクロールしただけで
        # ノートタイプやTTS対象フィールドの選択が意図せず変わってしまう事故を
        # 防ぐため、"TCombobox"のクラスバインドを上書きしてホイール操作を
        # 無効化する(2026-07-27追加)。クラスバインドなので、後から動的に
        # 作成されるCombobox(TTS対象フィールドの行など)にも自動的に効く。
        self.bind_class("TCombobox", "<MouseWheel>", lambda e: "break")

        # --- 見た目(テーマ) -------------------------------------------------
        self.theme_var = tk.StringVar(value=self._config.get("theme", "dark"))
        self._apply_theme(self.theme_var.get(), initial=True)

        self.apkg_path = tk.StringVar()
        self.output_path = tk.StringVar()
        self.notetype_var = tk.StringVar()
        # TTS対象フィールド(複数選択可、2026-07-27〜)。読み上げ元とタグ追加先は
        # 常に同じフィールド(そのフィールド自身に[sound:...]タグを追記する)なので、
        # 以前あったTarget(タグ追加先)の別選択は廃止した。
        self.tts_field_vars = []  # list[tk.StringVar]
        self._current_nt_fields = []  # 選択中ノートタイプのフィールド名一覧(コンボボックス用)
        self.api_key_var = tk.StringVar(value=self._config.get("api_key", ""))
        self.remember_key_var = tk.BooleanVar(value=self._config.get("remember_key", True))
        self.voice_var = tk.StringVar(
            value=self._config.get("voice", "en-US-Chirp3-HD-Iapetus")
        )
        self.lang_var = tk.StringVar(value=self._config.get("language_code", "en-US"))
        self.voices_cache = self._config.get("voices_cache", {})  # {言語コード: [音声名,...]}
        self.sentence_gap_var = tk.DoubleVar(value=self._config.get("sentence_gap", 0.5))
        self.per_sentence_var = tk.BooleanVar(value=self._config.get("per_sentence_tags", False))
        self.mp3_bitrate_var = tk.StringVar(value=str(self._config.get("mp3_bitrate", 64)))
        # 音量ゲイン(dB)。Google Cloud TTSのaudioConfig.volumeGainDbにそのまま
        # 渡す(-96.0〜+16.0が有効範囲だが、UIでは実用的な範囲に絞ってある)。
        # 「TTSの音声が小さい場合がある」への対応として2026-07-27に追加。
        self.volume_gain_db_var = tk.DoubleVar(value=self._config.get("volume_gain_db", 0.0))

        self.notetype_fields = {}  # {notetype名: [フィールド名, ...]}
        self.notetype_notes = {}  # {notetype名: [(note_id, [フィールド値,...]), ...]}
        self.notetype_total_counts = {}  # {notetype名: 全ノート数}
        self.notetype_styling = {}  # {notetype名: {"qfmt":…, "afmt":…, "css":…}} カードプレビュー用
        self._preview_source = None  # 右プレビュー欄の表示元({"kind": "note"|"shuujuku", ...})

        self.force_regen_var = tk.BooleanVar(value=self._config.get("force_regen", False))
        # 日本語(ひらがな/カタカナ/漢字)を含む文をTTS対象から除外するか
        # (2026-07-27追加)。HTML構造に依存しない汎用フィルタ
        # (tts_core.strip_japanese_sentences)なので、単語タブなど任意の
        # ノートタイプ・フィールドで有効化できる。
        self.exclude_japanese_var = tk.BooleanVar(
            value=self._config.get("exclude_japanese_sentences", False)
        )
        self.auto_open_anki_var = tk.BooleanVar(value=self._config.get("auto_open_anki", False))
        self.auto_backup_var = tk.BooleanVar(value=self._config.get("auto_backup", True))

        self.row_map_path = tk.StringVar()
        self._current_row_map = None  # スプレッドシートから直接読み込んだ場合の {guid: シートのID} (メモリ上)
        # DailyConversationは「まとめて出力」ストックを持たないため、
        # cards.dueの続き番号を進める件数だけを (apkg_path, 件数) で保持する
        # (2026-08-20追加。他タブの_pending_*_stock_itemsと同じ2段階設計)。
        self._pending_daily_due_advance = None
        # 単語/習熟用ストックから「まとめて出力」した際、その時点ではまだ
        # mark_exportedを呼ばず、④TTS生成・apkg出力が実際に成功した時点で
        # まとめて出力済みにする(2026-07-27。デッキの骨組みを作っただけの
        # 段階でストックから消してしまうと、②③④を完了しないままアプリを
        # 再起動した場合にストックから消えたように見え、「Ankiに実際に
        # 取り込めたのか」が分からなくなってしまうため)。
        # 値は`(その時点のapkg_path, items)`のタプル、または未実行ならNone
        # (2026-07-27にタプル化。「DailyConversationのTTS生成でストックの
        # 単語が意図せず出力済みになった」という報告を受け、run_generate側で
        # 自身のapkg_pathがこの記録と完全一致する場合だけmark_exportedを呼ぶ
        # 安全策を追加した。`_set_apkg_path`が別のapkgに切り替わるたびにこの
        # 変数をNoneに戻すため通常はこれで十分なはずだが、万一クリア漏れ・
        # タイミングのズレがあっても、apkg_pathの完全一致を追加の必須条件に
        # することで誤って別入力元のストックを出力済みにしないようにする)。
        self._pending_word_stock_items = None
        self._pending_shuujuku_stock_items = None
        self._pending_grammar_multi_stock_items = None
        # 入力元タブごとに「最後にノート一覧へ出力した内容」を記憶する
        # (2026-07-28追加)。以前はapkg_path/_current_row_map/_pending_*_items が
        # タブをまたいだ単一の状態だったため、あるタブでノート一覧に出力した後、
        # 別タブに切り替えても前のタブの内容がそのまま残ってしまい、「今どの
        # タブの内容を処理しているのか」混乱を招いていた(片桐からの指摘)。
        # キーはタブキー("daily"等)、値は_snapshot_tab_output_stateが作る
        # dict(未出力ならキー自体が存在しない)。_switch_source_tabが
        # 切替のたびにこれを参照して、そのタブの内容を復元(または未出力なら
        # ノート一覧を空表示)する。
        # tab_notes_state.load_all()でtab_notes_state.jsonから読み込むことで、
        # アプリを再起動しても「まとめてノート一覧に出力」済みの内容が消えない
        # ようにしている(2026-07-28追加。以前はメモリ上のみで再起動すると
        # 消えてしまっていた)。
        self._tab_output_state = tab_notes_state.load_all()
        # DailyConversationタブの「シート上の未出力行」一覧のキャッシュ
        self._daily_pending_rows_cache = []
        # ペイン縮小時に「表示に戻したときの幅」を覚えておく(configにも保存)
        self._mid_saved_width = int(self._config.get("notes_pane_width", 320))
        self._right_saved_width = int(self._config.get("preview_pane_width", 480))
        self.sheets_update_var = tk.BooleanVar(value=False)
        self.sheets_spreadsheet_id_var = tk.StringVar(
            value=self._config.get("sheets_spreadsheet_id", "")
        )
        self.sheets_sheet_name_var = tk.StringVar(
            value=self._config.get("sheets_sheet_name", "添削結果")
        )

        # --- 習熟用(ATSU方式)・AIに質問 関連(2026-07-24〜、Gemini APIを仮選定) ---
        self.gemini_api_key_var = tk.StringVar(value=self._config.get("gemini_api_key", ""))
        self.gemini_model_var = tk.StringVar(
            value=self._config.get("gemini_model", gemini_client.DEFAULT_TEXT_MODEL)
        )
        self.gemini_models_cache = self._config.get("gemini_models_cache", [])
        # 予備のモデル(2026-11-13)。選んだモデルが混雑・時間切れ・1日の上限のとき
        # gemini_client がこれへ1回だけ切り替える。空文字なら使わない。
        # 画面の欄は無く config.json の "gemini_fallback_model" で変える。
        self._gemini_fallback_model = str(self._config.get(
            "gemini_fallback_model", gemini_client.DEFAULT_FALLBACK_MODEL)).strip()
        gemini_client.FALLBACK_MODEL = self._gemini_fallback_model
        gemini_client.ON_MODEL_FALLBACK = lambda src, dst, reason: self.after(
            0, lambda: self.log(
                f"選んだモデル {src} が使えなかったため({reason})、予備のモデル {dst} で生成します"
                f"({'今日のうち' if reason == 'daily_quota' else '5分間'}は予備を使います)。"
            ),
        )
        self.ai_ask_generating_var = tk.BooleanVar(value=False)

        self._cancel_event = threading.Event()

        # 「単語」タブのカード定義(card_defs.json)が無ければ、build_word_v1.pyの
        # 内容を初期値として一度だけ登録する(2026-07-27の統合当初はPython
        # ハードコードだったため。以降は⚙設定の「カード定義」タブで編集できる)。
        # DailyConversation・習熟用も同様に登録するが、こちらは参照専用
        # (editable=False)。実際の出力は引き続きそれぞれのbuild_*.pyが行う
        # (「既存のタブに使用されるカードタイプを設定内で網羅してほしい」と
        # いう要望への対応。card_defs.pyのモジュールdocstring参照)。
        if WORD_AVAILABLE:
            try:
                card_defs.seed_default_word_def_if_missing()
            except Exception:  # noqa: BLE001
                pass
        if deck_builder.DECK_BUILDER_AVAILABLE:
            try:
                card_defs.seed_default_daily_def_if_missing()
            except Exception:  # noqa: BLE001
                pass
        if SHUUJUKU_AVAILABLE:
            try:
                card_defs.seed_default_shuujuku_def_if_missing()
            except Exception:  # noqa: BLE001
                pass

        self._build_widgets()
        self.refresh_shuujuku_stock_view()
        self.refresh_word_stock_view()
        self.refresh_ai_ask_stock_view()
        self.refresh_bulk_view()
        self.refresh_carddef_listbox()

        # 起動時に選択されているタブ(既定はdaily)について、tab_notes_state.json
        # から復元した「まとめてノート一覧に出力」済みの内容があればここで
        # ノート一覧に反映する(2026-07-28追加)。_switch_source_tabからの
        # 復元は「タブを切り替えた時」だけ発火するため、起動直後の初期タブは
        # 別途ここで明示的に復元する必要がある。
        self._restore_tab_output_state(self.source_tab_var.get())

        # ペインのchrome(サッシ等の占有幅)を、まだ何もトグルしていない
        # 安定した初期状態のうちに測定してキャッシュする。
        # update_idletasks()だけではPanedWindowの子ペインがまだ実際の幅を
        # 得ていないことがあるため、update()で完全にレイアウトを確定させる。
        self.update()
        self._measure_pane_chrome()

        # タイトルバーの配色をテーマに合わせる(ウィンドウが表示されてから)
        self.after(150, lambda: self._apply_titlebar_theme(self.theme_var.get()))

        # 前回縮小していたペインの状態を復元する(幅の調整はwindow_geometryに任せる)
        if not self._config.get("show_notes_pane", True):
            self._toggle_mid_pane(initial=True)
        if not self._config.get("show_preview_pane", True):
            self._toggle_right_pane(initial=True)

        # 前回終了時のウィンドウサイズ・位置を復元する
        # (モニター構成が変わった等で画面外の座標だった場合は位置を復元しない
        #  ―― サイズだけ復元し、位置はOSの既定に任せる)
        saved_geometry = self._config.get("window_geometry")
        if saved_geometry:
            try:
                m = re.match(r"(\d+)x(\d+)(?:\+(-?\d+)\+(-?\d+))?", saved_geometry)
                if m:
                    w, h, x, y = m.groups()
                    if x is not None and self._is_on_screen(int(x), int(y)):
                        self.geometry(saved_geometry)
                    else:
                        self.geometry(f"{w}x{h}")
            except tk.TclError:
                pass

        # 終了時に最新の状態(ペイン表示・ウィンドウサイズ等)を保存する
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        # 起動時、保存済みの音声一覧キャッシュがあれば即座にプルダウンへ反映する
        cached = self.voices_cache.get(self.lang_var.get())
        if cached:
            self.voice_combo["values"] = tts_core.voice_choices(cached)

        # APIキーが既にあれば、起動直後にバックグラウンドで音声一覧を自動取得
        # (エラーが出てもポップアップは出さず、ログにのみ記録する)
        if self.api_key_var.get():
            self.after(300, lambda: self.on_fetch_voices(silent=True))
        # Gemini APIキーが既にあれば、同様にモデル一覧を自動取得する。
        # config.jsonに保存されているモデル名が実在しない/廃止された場合でも、
        # ここで自動的に実在するモデルへ補正される(on_fetch_gemini_models内の
        # 「現在の値が一覧に無ければ先頭を選び直す」ロジックによる)。
        if self.gemini_api_key_var.get():
            self.after(300, lambda: self.on_fetch_gemini_models(silent=True))
        # スプレッドシート連携が設定済みなら、「シート上の未出力行」一覧も
        # 起動時に自動更新する(2026-07-28追加。以前は「更新」ボタンを押すまで
        # 空欄のままだった)。未設定時にrefresh_daily_pending_viewを直接呼ぶと
        # 警告ダイアログが出てしまうため、ここで設定済みかどうかを先に確認する。
        # 取得に失敗してもrefresh_daily_pending_view内でログに残すだけで
        # ポップアップは出ないため、起動時に呼んでも支障はない。
        if (
            self.sheets_spreadsheet_id_var.get().strip()
            and self.sheets_sheet_name_var.get().strip()
            and os.environ.get("SHEETS_WRITER_CREDENTIALS", "")
        ):
            self.after(300, self.refresh_daily_pending_view)

        # 設定は変更されるたびに即座に保存する
        self.api_key_var.trace_add("write", self._on_settings_changed)
        self.voice_var.trace_add("write", self._on_settings_changed)
        self.lang_var.trace_add("write", self._on_settings_changed)
        self.remember_key_var.trace_add("write", self._on_settings_changed)
        self.sentence_gap_var.trace_add("write", self._on_settings_changed)
        self.per_sentence_var.trace_add("write", self._on_settings_changed)
        self.per_sentence_var.trace_add("write", self._on_per_sentence_toggled)
        self.mp3_bitrate_var.trace_add("write", self._on_settings_changed)
        self.volume_gain_db_var.trace_add("write", self._on_settings_changed)
        self.force_regen_var.trace_add("write", self._on_settings_changed)
        self.auto_open_anki_var.trace_add("write", self._on_settings_changed)
        self.auto_backup_var.trace_add("write", self._on_settings_changed)
        self.sheets_spreadsheet_id_var.trace_add("write", self._on_settings_changed)
        self.sheets_sheet_name_var.trace_add("write", self._on_settings_changed)
        self.gemini_api_key_var.trace_add("write", self._on_settings_changed)
        self.gemini_model_var.trace_add("write", self._on_settings_changed)
        self._on_per_sentence_toggled()  # 起動時の状態を反映

    # --- フォント(PCによる表示ゆれ対策) -----------------------------------
    def _apply_consistent_font(self):
        """コード中の font=("", size, ...) は実際には family="Arial" に解決され、
        日本語部分はWindowsのフォントリンク機能でPCごとに異なるフォントへ
        置き換わる。そのためこの関数で実在するフォントを1つ選んで
        self.ui_font_family に固定し、名前付きフォント(TkDefaultFont等、
        font指定の無いttkウィジェット全般が使う)にも同じfamilyを適用する。
        サイズは既存レイアウトを崩さないよう変更しない。"""
        available = set(tkfont.families(self))
        self.ui_font_family = next(
            (f for f in UI_FONT_FAMILY_CANDIDATES if f in available),
            "",
        )
        if not self.ui_font_family:
            return
        for name in tkfont.names(self):
            try:
                tkfont.nametofont(name, self).configure(family=self.ui_font_family)
            except tk.TclError:
                pass

    # --- テーマ(ダークモード/ライトモード) --------------------------------
    def _apply_theme(self, mode: str, initial: bool = False):
        """sv_ttk があれば丸みのあるモダンなFluent風テーマを適用する。
        未インストールの場合は既定のttkテーマのまま動作する(機能に支障はない)。"""
        if SV_TTK_AVAILABLE:
            sv_ttk.set_theme(mode)
        else:
            style = ttk.Style(self)
            try:
                style.theme_use("clam")
            except tk.TclError:
                pass
            if not initial:
                messagebox.showinfo(
                    "sv-ttk未インストール",
                    "モダンなテーマを使うには `pip install sv-ttk` を実行してください。\n"
                    "現在は標準テーマで動作しています。",
                )

    def _apply_titlebar_theme(self, mode: str):
        """Windowsのタイトルバーをダーク/ライトに切り替える(Windows 10 1809以降)。
        tkinter標準ではタイトルバーが常に白のままなので、DWM APIを直接呼ぶ。
        失敗しても機能に影響はないため黙って無視する。"""
        if not sys.platform.startswith("win"):
            return
        try:
            import ctypes

            self.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(self.winfo_id())
            value = ctypes.c_int(1 if mode == "dark" else 0)
            # 20 = DWMWA_USE_IMMERSIVE_DARK_MODE (古いWindows 10ビルドでは19)
            for attr in (20, 19):
                if ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    hwnd, attr, ctypes.byref(value), ctypes.sizeof(value)
                ) == 0:
                    break
            # 即時反映のため、ウィンドウサイズを1pxだけ揺らして戻す
            w, h = self.winfo_width(), self.winfo_height()
            if w > 1 and h > 1:
                self.geometry(f"{w}x{h + 1}")
                self.update_idletasks()
                self.geometry(f"{w}x{h}")
        except Exception:  # noqa: BLE001
            pass

    def on_theme_setting_changed(self):
        """設定ダイアログ「全般」タブのテーマRadiobuttonから呼ばれる。
        Radiobuttonがcommand実行前に既にtheme_varを新しい値へセットしているため、
        ここでは現在のtheme_varの値をそのまま適用するだけでよい
        (以前の「ヘッダーのボタンで反転させる」on_toggle_themeから置き換え)。"""
        mode = self.theme_var.get()
        self._apply_theme(mode)
        self._apply_titlebar_theme(mode)
        self._style_text_widgets(mode)
        self._save_current_config()

    def _style_settings_labels(self, mode: str):
        """設定ダイアログのグループ見出し・補足説明のstyleをテーマに合わせる。
        見出しは太字+やや強い色、補足説明は1段小さく淡い色にして、
        「設定項目そのもの」と「説明文」が一目で区別できるようにする。"""
        style = ttk.Style(self)
        if mode == "dark":
            section_fg, hint_fg = "#8ab4f8", "#a0a4aa"
        else:
            section_fg, hint_fg = "#1e3a8a", "#5f6368"
        base = tkfont.nametofont("TkDefaultFont")
        family = base.cget("family")
        size = base.cget("size")
        # Tkのフォントサイズは負値=ピクセル指定なので、単純に-1すると
        # かえって大きくなってしまう。符号に応じて「1段小さく」する。
        smaller = size + 1 if size < 0 else max(size - 1, 7)
        style.configure(
            self.SETTINGS_SECTION_STYLE, foreground=section_fg, font=(family, size, "bold")
        )
        style.configure(self.SETTINGS_HINT_STYLE, foreground=hint_fg, font=(family, smaller))

    def _style_text_widgets(self, mode: str):
        """tk.Text/tk.Listbox はttkテーマ(sv-ttk)の適用対象外で、ダークモードでも
        白いまま残ってしまうため、配色を手動でテーマに合わせる。
        新しくtk.Text/tk.Listboxを足す場合はここに登録すること。

        設定ダイアログの見出し(_settings_section)と補足説明(_settings_hint)の
        色・フォントもここでテーマに合わせる(2026-08-20追加)。"""
        self._style_settings_labels(mode)
        if mode == "dark":
            bg, fg = "#1c1c1c", "#f0f0f0"
        else:
            bg, fg = "#ffffff", "#1a1a1a"
        for widget in (
            getattr(self, "log_text", None),
            getattr(self, "preview_text", None),
            getattr(self, "ai_ask_text", None),
            # DailyConversation・単語タブの入力欄(2026-10-26追加。この2つだけ
            # ダークモードでも白いまま残っていた)。
            getattr(self, "daily_input_text", None),
            getattr(self, "word_pairs_text", None),
            # ⚙設定「カード定義」タブの編集欄(2026-08-20追加。ここに載せる前は
            # ダークモードでもこの4つだけ白いままで、他と揃っていなかった)。
            getattr(self, "carddef_fields_text", None),
            getattr(self, "carddef_qfmt_text", None),
            getattr(self, "carddef_afmt_text", None),
            getattr(self, "carddef_css_text", None),
        ):
            if widget is not None:
                widget.configure(bg=bg, fg=fg, insertbackground=fg)
        for listbox in (
            getattr(self, "shuujuku_listbox", None),
            getattr(self, "daily_pending_listbox", None),
            getattr(self, "ai_ask_listbox", None),
            getattr(self, "word_listbox", None),
            getattr(self, "carddef_listbox", None),
        ):
            if listbox is not None:
                listbox.configure(bg=bg, fg=fg)  # Listboxにはinsertbackgroundが無い

    def _toggle_log(self):
        if self._log_visible:
            self.log_text.pack_forget()
            self.log_toggle_btn.configure(text="表示")
        else:
            self.log_text.pack(fill="x", pady=(2, 0))
            self.log_toggle_btn.configure(text="隠す")
        self._log_visible = not self._log_visible

    def _reflow_panes(self):
        """表示状態に合わせてペインを並べ直す。縮小した縦タブは左側(設定列の
        すぐ右)にまとめて格納する(ノート一覧タブ→プレビュータブの順)。"""
        for w in (self._mid_frame, self._right_frame, self._mid_tab, self._right_tab):
            try:
                self._main_pane.forget(w)
            except tk.TclError:
                pass
        if not self._mid_visible:
            self._main_pane.add(self._mid_tab, weight=0)
        if not self._right_visible:
            self._main_pane.add(self._right_tab, weight=0)
        if self._mid_visible:
            self._main_pane.add(self._mid_frame, weight=1)
        if self._right_visible:
            self._main_pane.add(self._right_frame, weight=2)

    def _tab_px(self, tab) -> int:
        """縦タブの幅(px)。固定幅(COLLAPSED_TAB_WIDTH)でpack_propagateを切って
        いるため、常に一定(両タブとも同じ幅になる)。"""
        return self.COLLAPSED_TAB_WIDTH

    def _snapshot_pane_widths(self):
        """表示中のペインの現在幅を保存幅に反映する(サッシをドラッグして
        調整した幅を、縮小/再表示をまたいで維持するため)。"""
        if self._mid_visible and self._mid_frame.winfo_width() > 1:
            self._mid_saved_width = self._mid_frame.winfo_width()
        if self._right_visible and self._right_frame.winfo_width() > 1:
            self._right_saved_width = self._right_frame.winfo_width()

    def _measure_pane_chrome(self):
        """設定ペイン+ノート一覧+プレビューの合計幅と、実際のウィンドウ幅との
        差(サッシの占有幅・枠など)を測定してキャッシュする。トグルのたびに
        直前の(まだ完全に確定していないことがある)描画状態から再計測すると
        誤差が積み重なるため、起動直後の安定した状態で1度だけ測定する。"""
        panes = self._main_pane.panes()
        pane_sum = sum(self.nametowidget(p).winfo_width() for p in panes)
        self._pane_chrome = max(self.winfo_width() - pane_sum, 0)

    def _pane_layout_refresh(self):
        """表示状態に合わせてペインを並べ直し、ウィンドウ幅と各ペインの幅を
        決定的に再計算する。差分(delta)の足し引きではなく毎回合計から求めるため、
        トグルを繰り返しても誤差が蓄積しない。chromeは起動時にキャッシュした
        値を使う(_measure_pane_chrome参照)。"""
        panes = self._main_pane.panes()
        settings_w = self.nametowidget(panes[0]).winfo_width()
        chrome = self._pane_chrome

        self._reflow_panes()

        # 望ましい各ペイン幅(左から順)。設定列は現状維持、縮小分は縦タブ幅のみ。
        widths = [settings_w]
        if not self._mid_visible:
            widths.append(self.COLLAPSED_TAB_WIDTH)
        if not self._right_visible:
            widths.append(self.COLLAPSED_TAB_WIDTH)
        if self._mid_visible:
            widths.append(self._mid_saved_width)
        if self._right_visible:
            widths.append(self._right_saved_width)

        new_width = chrome + sum(widths)
        self.geometry(f"{new_width}x{self.winfo_height()}")
        self.update()  # 実リサイズを反映させてからサッシ位置を確定する

        # サッシ位置を左から順に固定する(最後のペインが残り幅を受け取る)。
        # ttk.PanedWindowはサッシの占有幅を隣接ペインのどちらかに数px程度
        # 上乗せ/差し引きすることがあり、指定した位置と実際の描画幅が
        # 数px単位でずれることがある。そのため、一度設定して終わりにはせず、
        # 実測→誤差分だけサッシを再調整、を数回繰り返して収束させる。
        try:
            pos = [0] * len(widths)
            cum = 0
            for i, w in enumerate(widths):
                cum += w
                pos[i] = cum

            for _ in range(4):
                for i in range(len(widths) - 1):
                    self._main_pane.sashpos(i, pos[i])
                self.update()

                panes_now = self._main_pane.panes()
                settled = True
                cum = 0
                for i, target_w in enumerate(widths[:-1]):
                    actual_w = self.nametowidget(panes_now[i]).winfo_width()
                    if actual_w != target_w:
                        settled = False
                        pos[i] += target_w - actual_w  # 次の試行で境界位置を補正
                        for j in range(i + 1, len(pos) - 1):
                            pos[j] += target_w - actual_w  # 後続の境界も同じ分だけ押す
                if settled:
                    break
        except tk.TclError:
            pass

    def _toggle_mid_pane(self, initial: bool = False):
        """ノート一覧ペインの表示/縮小(縦タブ化)を切り替える。
        縮小時はウィンドウ幅も縮小分だけ狭め、再表示時は元に戻す。
        initial=True(起動時の状態復元)ではウィンドウ幅は変えない
        (幅は window_geometry の復元に任せる)。"""
        if initial:
            self._mid_visible = not self._mid_visible
            self._reflow_panes()
            return
        self.update()  # 未処理のリサイズを反映させてから現在幅を測る
        self._snapshot_pane_widths()
        self._mid_visible = not self._mid_visible
        self._pane_layout_refresh()
        self._save_current_config()

    def _toggle_right_pane(self, initial: bool = False):
        """プレビューペインの表示/縮小(縦タブ化)を切り替える(動作は_toggle_mid_paneと同様)。"""
        if initial:
            self._right_visible = not self._right_visible
            self._reflow_panes()
            return
        self.update()
        self._snapshot_pane_widths()
        self._right_visible = not self._right_visible
        self._pane_layout_refresh()
        self._save_current_config()

    def _on_per_sentence_toggled(self, *_args):
        # 文ごとに個別タグを付ける場合、「文と文の間隔」は結合しないため無関係になる
        self.gap_spin.configure(state="disabled" if self.per_sentence_var.get() else "normal")

    def _on_settings_changed(self, *_args):
        self._save_current_config()

    def _is_on_screen(self, x: int, y: int) -> bool:
        """保存されていたウィンドウ左上座標(x, y)が、現在の画面(仮想デスクトップ)
        の範囲内かどうかを判定する。モニター構成が変わった後に前回の座標を
        復元すると画面外に表示されてしまう(タスクバー等でしか存在を確認できない)
        事故を防ぐためのチェック。"""
        try:
            sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        except tk.TclError:
            return False
        margin = 100  # 少しでも画面内に頭が出ていればOKとする
        return -margin <= x < sw and -margin <= y < sh

    def _on_close(self):
        """終了時にウィンドウサイズ・ペイン状態を含めて設定を保存してから閉じる。"""
        self._stop_test_waveform_animation()
        if WINSOUND_AVAILABLE:
            try:
                winsound.PlaySound(None, winsound.SND_PURGE)
            except Exception:  # noqa: BLE001
                pass
        try:
            self._save_current_config()
        finally:
            self.destroy()

    # --- UI構築 ---------------------------------------------------------
    LEFT_PANE_WIDTH = 430  # 左の設定ペインの幅(px)
    COLLAPSED_TAB_WIDTH = 32  # 縮小時の縦タブの幅(px)。ノート一覧・プレビューで共通

    def _build_widgets(self):
        # --- ヘッダー(タイトル + 設定ボタン) ---
        # ダーク/ライト切替は2026-07-27に「⚙ 設定」ダイアログの「全般」タブへ
        # 移動した(他の「一度設定したらそのまま」の項目と同じ理由)。
        header = ttk.Frame(self)
        header.pack(fill="x", padx=14, pady=(12, 2))
        ttk.Label(
            header, text="ANKI出力ツール", font=(self.ui_font_family, 15, "bold")
        ).pack(side="left")
        ttk.Button(
            header,
            text="⚙ 設定",
            command=self._open_settings_dialog,
            style="Accent.TButton" if SV_TTK_AVAILABLE else "TButton",
        ).pack(side="right", padx=(0, 6))

        # --- 下段(進捗バー + ログ)。メインペインより先にpackしておくことで、
        #     ウィンドウを縮めたときに設定・一覧より先に見えなくなるのを防ぐ ---
        bottom = ttk.Frame(self)
        bottom.pack(side="bottom", fill="x", padx=12, pady=(2, 10))
        self.progress = ttk.Progressbar(bottom, mode="determinate")
        self.progress.pack(fill="x", pady=(0, 2))
        log_header = ttk.Frame(bottom)
        log_header.pack(fill="x")
        ttk.Label(log_header, text="ログ").pack(side="left")
        self._log_visible = True
        self.log_toggle_btn = ttk.Button(log_header, text="隠す", width=8, command=self._toggle_log)
        self.log_toggle_btn.pack(side="right")
        self.log_text = tk.Text(bottom, height=6, state="disabled", wrap="word", bd=0)
        self.log_text.pack(fill="x", pady=(2, 0))

        # --- メイン3ペイン(左:設定 / 中央:ノート一覧 / 右:プレビュー) ---
        main_pane = ttk.PanedWindow(self, orient="horizontal")
        main_pane.pack(fill="both", expand=True, padx=12, pady=2)

        # === 左ペイン: 設定列(縦スクロール) ===
        left_outer = ttk.Frame(main_pane)
        main_pane.add(left_outer, weight=0)

        # --- 入力元タブバー(固定。左ペインをスクロールしても常に見える) ---
        source_tabbar = ttk.Frame(left_outer)
        source_tabbar.pack(side="top", fill="x", padx=6, pady=(6, 0))
        self.source_tab_var = tk.StringVar(value="daily")
        self._source_tab_buttons = {}
        # 表示順は入力の流れが分かるように: DailyConversation/AIに質問(習熟用への
        # 供給元)→習熟用(それらを集約して出力)→単語→一括出力(全タブの未出力を
        # まとめる)→apkgインポート(独立した手動経路)
        self._source_tab_labels = {
            "daily": "DailyConversation",
            "ai_ask": "AIに質問",
            "shuujuku": "習熟用(音読)",
            "word": "単語",
            "bulk": "一括出力",
            "apkg_import": "apkgインポート",
        }
        for key, label in self._source_tab_labels.items():
            btn = ttk.Button(
                source_tabbar, text=label, command=lambda k=key: self._switch_source_tab(k)
            )
            btn.pack(side="left", fill="x", expand=True, padx=1)
            self._source_tab_buttons[key] = btn

        left_canvas_area = ttk.Frame(left_outer)
        left_canvas_area.pack(side="top", fill="both", expand=True)
        left_canvas = tk.Canvas(
            left_canvas_area, highlightthickness=0, bd=0, width=self.LEFT_PANE_WIDTH
        )
        left_scroll = ttk.Scrollbar(left_canvas_area, orient="vertical", command=left_canvas.yview)
        left_canvas.configure(yscrollcommand=left_scroll.set)
        left_canvas.pack(side="left", fill="both", expand=True)
        left_scroll.pack(side="right", fill="y")

        settings = ttk.Frame(left_canvas)
        settings_window = left_canvas.create_window((0, 0), window=settings, anchor="nw")

        def _on_settings_configure(event):
            left_canvas.configure(scrollregion=left_canvas.bbox("all"))

        def _on_left_canvas_configure(event):
            left_canvas.itemconfigure(settings_window, width=event.width)

        settings.bind("<Configure>", _on_settings_configure)
        left_canvas.bind("<Configure>", _on_left_canvas_configure)

        # マウスホイールは左ペインにポインタが乗っている間だけ設定列をスクロールする
        # (常時bind_allすると中央の一覧・右のプレビューのスクロールを奪ってしまうため)
        def _on_mousewheel(event):
            left_canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

        left_canvas.bind(
            "<Enter>", lambda e: left_canvas.bind_all("<MouseWheel>", _on_mousewheel)
        )
        left_canvas.bind("<Leave>", lambda e: left_canvas.unbind_all("<MouseWheel>"))

        pad = {"padx": 6, "pady": 5}
        hint_wrap = self.LEFT_PANE_WIDTH - 60

        # --- ① 入力元を選択(タブ切替) ---------------------------------
        # 入力源(DailyConversation/習熟用/AIに質問)を増やしても、ここに
        # タブを追加するだけで済むようにする。どのタブで生成しても、
        # 結果は下の「① 結果のapkg」欄に集約され、②以降は共通の処理になる。
        # タブ選択ボタン自体はleft_outer側の固定ヘッダー(source_tabbar)にあり、
        # ここは各タブの中身(3枚のFrame)を保持するだけの容器。
        frm_source = ttk.LabelFrame(settings, text="① 入力元を選択")
        frm_source.pack(fill="x", **pad)
        self.source_tabs_container = ttk.Frame(frm_source)
        self.source_tabs_container.pack(fill="x", padx=6, pady=6)

        # --- タブ: DailyConversation(スプレッドシート読み込み。実装済み) ---
        # スプレッドシートID・シート名は「一度設定したらそのまま」の項目なので
        # 2026-07-27に「⚙ 設定」ダイアログの「スプレッドシート」タブへ移動した
        # (このタブにはボタン・チェックボックスだけを残す)。
        tab_daily = ttk.Frame(self.source_tabs_container)
        tab_daily.grid_columnconfigure(0, weight=1)

        ttk.Label(
            tab_daily,
            text="スプレッドシートID・シート名は「⚙ 設定」の「スプレッドシート」タブで設定します。",
            wraplength=hint_wrap,
            justify="left",
        ).grid(row=0, column=0, sticky="w", padx=8, pady=(8, 4))

        # --- 英文の直接入力(2026-07-27追加) ---
        # これまでDailyConversationの元データは、Googleフォーム→Apps Script
        # (Gemini呼び出し)→「添削結果」シート書き込み、という別プロジェクトの
        # 工程を経る必要があった。片桐から実際のApps Scriptの内容(採点プロンプト・
        # 出力スキーマ)の提供を受け、同じ内容をgemini_client.correct_english_text()
        # に移植したため、ここで直接英文を入力してもフォームと同じ形で
        # 「添削結果」シートに追記できる。追記後は下の「まとめてノート一覧に
        # 出力」ボタンでそのまま拾えるため、②以降は共通。
        ttk.Separator(tab_daily, orient="horizontal").grid(
            row=1, column=0, sticky="ew", padx=8, pady=(4, 8)
        )
        ttk.Label(
            tab_daily,
            text="または、英文を直接入力してAIに添削させる(複数文・複数段落もまとめて可):",
            wraplength=hint_wrap,
            justify="left",
        ).grid(row=2, column=0, sticky="w", padx=8, pady=(0, 2))
        self.daily_input_text = tk.Text(tab_daily, height=5, wrap="word")
        self.daily_input_text.grid(row=3, column=0, sticky="ew", padx=8, pady=(0, 4))
        self.daily_correct_btn_label = "AIに添削させてシートに追加"
        self.daily_correct_btn = ttk.Button(
            tab_daily,
            text=self.daily_correct_btn_label,
            command=self.on_daily_correct_clicked,
        )
        self.daily_correct_btn.grid(row=4, column=0, sticky="ew", padx=8, pady=(0, 4))
        ttk.Label(
            tab_daily,
            text=(
                "AIによる添削・採点結果を「添削結果」シートに新規行として追加する"
                "(Googleフォーム経由と同じ形式)。追加後は自動的に下の"
                "「まとめてノート一覧に出力」まで実行される。"
            ),
            wraplength=hint_wrap,
            justify="left",
        ).grid(row=5, column=0, sticky="w", padx=8, pady=(0, 8))

        # --- シート上の未出力行の確認用一覧(2026-07-27追加) ---
        # 単語/習熟用ストックと違い、DailyConversationの「候補」はこのソフト内の
        # ローカルファイルではなく「添削結果」シート自体("Anki出力済み"列が
        # 空の行)が実体。単語/AIに質問と同じ「生成した内容をすぐ確認したい」
        # ニーズに対応するため、sheets_reader.fetch_pending_rows()の結果を
        # そのまま一覧表示する(ローカルへの複製は行わない。シート側が
        # 唯一の永続化先であり、Anki出力済み列がある限りソフトを再起動しても
        # 自然に保持される)。ネットワークアクセスが要るため起動時には自動
        # 実行せず、「更新」ボタンまたは直接入力の追加成功時にのみ取得する。
        ttk.Separator(tab_daily, orient="horizontal").grid(
            row=6, column=0, sticky="ew", padx=8, pady=(4, 8)
        )
        ttk.Label(tab_daily, text="シート上の未出力行:", font=(self.ui_font_family, 10, "bold")).grid(
            row=7, column=0, sticky="w", padx=8, pady=(0, 2)
        )
        self.daily_pending_count_label = ttk.Label(tab_daily, text="(未取得。「更新」を押してください)")
        self.daily_pending_count_label.grid(row=8, column=0, sticky="w", padx=8, pady=(0, 2))

        daily_pending_list_frame = ttk.Frame(tab_daily)
        daily_pending_list_frame.grid(row=9, column=0, sticky="ew", padx=8, pady=(0, 4))
        self.daily_pending_listbox = tk.Listbox(daily_pending_list_frame, height=6, exportselection=False)
        daily_pending_list_vsb = ttk.Scrollbar(
            daily_pending_list_frame, orient="vertical", command=self.daily_pending_listbox.yview
        )
        self.daily_pending_listbox.configure(yscrollcommand=daily_pending_list_vsb.set)
        self.daily_pending_listbox.pack(side="left", fill="both", expand=True)
        daily_pending_list_vsb.pack(side="right", fill="y")
        self.daily_pending_listbox.bind("<<ListboxSelect>>", self.on_daily_pending_item_selected)

        daily_pending_btns = ttk.Frame(tab_daily)
        daily_pending_btns.grid(row=10, column=0, sticky="w", padx=8, pady=(0, 4))
        ttk.Button(
            daily_pending_btns, text="更新", width=8, command=self.refresh_daily_pending_view
        ).pack(side="left")
        ttk.Button(
            daily_pending_btns,
            text="選択項目を削除",
            command=self.on_delete_selected_daily_pending_item_clicked,
        ).pack(side="left", padx=6)

        # 「まとめてノート一覧に出力」(2026-07-28: 他タブ(習熟用/単語/AIに質問)の
        # 出力ボタンと名称・見た目(Accent色)を統一。他タブと違い、このボタンは
        # ローカルストックではなく実際にスプレッドシートへ読みに行く
        # (on_fetch_from_sheet_clicked)が、「このタブの候補をノート一覧に
        # まとめて反映する」という役割は同じなので統一した)。
        ttk.Checkbutton(
            tab_daily,
            text="エクスポート後、対応する行を「Anki出力済み」にする",
            variable=self.sheets_update_var,
        ).grid(row=11, column=0, sticky="w", padx=8, pady=(4, 4))
        self.fetch_sheet_btn_label = "まとめてノート一覧に出力"
        self.fetch_sheet_btn = ttk.Button(
            tab_daily,
            text=self.fetch_sheet_btn_label,
            command=self.on_fetch_from_sheet_clicked,
            style="Accent.TButton" if SV_TTK_AVAILABLE else "TButton",
        )
        self.fetch_sheet_btn.grid(row=12, column=0, sticky="ew", padx=8, pady=(0, 8))

        # --- タブ: 習熟用(音読)(DailyConversation/AIに質問からのストックをまとめて出力) ---
        tab_shuujuku = ttk.Frame(self.source_tabs_container)
        tab_shuujuku.grid_columnconfigure(0, weight=1)

        self.shuujuku_count_label = ttk.Label(tab_shuujuku, text="")
        self.shuujuku_count_label.grid(row=0, column=0, sticky="w", padx=8, pady=(8, 2))

        shuujuku_list_frame = ttk.Frame(tab_shuujuku)
        shuujuku_list_frame.grid(row=1, column=0, sticky="ew", padx=8, pady=(0, 4))
        self.shuujuku_listbox = tk.Listbox(
            shuujuku_list_frame, height=6, exportselection=False, selectmode="extended"
        )
        shuujuku_list_vsb = ttk.Scrollbar(
            shuujuku_list_frame, orient="vertical", command=self.shuujuku_listbox.yview
        )
        self.shuujuku_listbox.configure(yscrollcommand=shuujuku_list_vsb.set)
        self.shuujuku_listbox.pack(side="left", fill="both", expand=True)
        shuujuku_list_vsb.pack(side="right", fill="y")
        self.shuujuku_listbox.bind("<<ListboxSelect>>", self.on_shuujuku_item_selected)

        shuujuku_btns = ttk.Frame(tab_shuujuku)
        shuujuku_btns.grid(row=2, column=0, sticky="ew", padx=8, pady=(0, 4))
        ttk.Button(shuujuku_btns, text="更新", width=8, command=self.refresh_shuujuku_stock_view).pack(
            side="left"
        )
        ttk.Button(
            shuujuku_btns,
            text="選択項目を削除",
            command=self.on_delete_selected_shuujuku_item_clicked,
        ).pack(side="left", padx=6)
        ttk.Button(
            shuujuku_btns,
            text="ストックをクリア",
            command=self.on_clear_shuujuku_stock_clicked,
        ).pack(side="left", padx=6)
        ttk.Button(
            tab_shuujuku,
            text="まとめてノート一覧に出力",
            command=self.on_export_shuujuku_stock_clicked,
            style="Accent.TButton" if SV_TTK_AVAILABLE else "TButton",
        ).grid(row=3, column=0, sticky="ew", padx=8, pady=(0, 4))
        ttk.Label(
            tab_shuujuku,
            text=(
                "DailyConversationタブでの読み込み時、AIに質問タブでの生成時に、"
                "それぞれ自動でここにストックされる(仮実装。Gemini API使用)。\n"
                "出力すると②のノートタイプ・フィールドに反映されるので、"
                "内容を確認してから③④に進んでください。"
            ),
            wraplength=hint_wrap,
            justify="left",
        ).grid(row=4, column=0, sticky="w", padx=8, pady=(0, 8))

        # --- タブ: AIに質問(Gemini APIでGrammar Multiカードを生成。仮実装) ---
        # 2026-07-27〜: 習熟用(音読・ATSU方式)とは目的が違う(こちらは知識を
        # 深めるための出題形式)ため、出力先をgrammar_multi_stock.json+
        # 「Grammar Multi (文法・複数出題形式)」notetypeに変更した
        # (以前は習熟用ストックに追加していたため内容が重複していた)。
        tab_ai_ask = ttk.Frame(self.source_tabs_container)
        ttk.Label(tab_ai_ask, text="質問・お題:").pack(anchor="w", padx=8, pady=(8, 2))
        self.ai_ask_text = tk.Text(tab_ai_ask, height=4, wrap="word")
        self.ai_ask_text.pack(fill="x", padx=8, pady=(0, 4))
        self.ai_ask_generate_btn = ttk.Button(
            tab_ai_ask, text="AIに生成させる(3問+意味・本質問題)", command=self.on_ai_ask_clicked
        )
        self.ai_ask_generate_btn.pack(anchor="w", padx=8, pady=(0, 4))
        ttk.Label(
            tab_ai_ask,
            text=(
                "1つの質問につき、出題形式の異なる独立したノートを3件"
                "(選択問題/誤り訂正問題/記述式・書き換え問題が基本)生成し、"
                "下のストックに追加する(習熟用(音読)タブとは別のノートタイプ"
                "「Grammar Multi (文法・複数出題形式)」。仮実装としてGemini API使用)。"
            ),
            wraplength=hint_wrap,
            justify="left",
        ).pack(fill="x", padx=8, pady=(0, 8))

        # --- 生成済み一覧(2026-07-27追加、2026-07-27にgrammar_multi_stock.json
        # 専用のストックへ変更) ---
        ttk.Label(tab_ai_ask, text="このタブで生成したカード:", font=(self.ui_font_family, 10, "bold")).pack(
            anchor="w", padx=8, pady=(4, 2)
        )
        self.ai_ask_count_label = ttk.Label(tab_ai_ask, text="")
        self.ai_ask_count_label.pack(anchor="w", padx=8, pady=(0, 2))

        ai_ask_list_frame = ttk.Frame(tab_ai_ask)
        ai_ask_list_frame.pack(fill="both", expand=True, padx=8, pady=(0, 4))
        self.ai_ask_listbox = tk.Listbox(
            ai_ask_list_frame, height=6, exportselection=False, selectmode="extended"
        )
        ai_ask_list_vsb = ttk.Scrollbar(
            ai_ask_list_frame, orient="vertical", command=self.ai_ask_listbox.yview
        )
        self.ai_ask_listbox.configure(yscrollcommand=ai_ask_list_vsb.set)
        self.ai_ask_listbox.pack(side="left", fill="both", expand=True)
        ai_ask_list_vsb.pack(side="right", fill="y")
        self.ai_ask_listbox.bind("<<ListboxSelect>>", self.on_ai_ask_item_selected)

        ai_ask_btns = ttk.Frame(tab_ai_ask)
        ai_ask_btns.pack(fill="x", padx=8, pady=(0, 8))
        ttk.Button(ai_ask_btns, text="更新", width=8, command=self.refresh_ai_ask_stock_view).pack(
            side="left"
        )
        ttk.Button(
            ai_ask_btns,
            text="選択項目を削除",
            command=self.on_delete_selected_ai_ask_item_clicked,
        ).pack(side="left", padx=6)
        ttk.Button(
            tab_ai_ask,
            text="まとめてノート一覧に出力",
            command=self.on_export_grammar_multi_stock_clicked,
            style="Accent.TButton" if SV_TTK_AVAILABLE else "TButton",
        ).pack(fill="x", padx=8, pady=(0, 8))

        # --- タブ: 単語(読書中に出会った未学習の英単語をAIでカード化。2026-07-27追加) ---
        # 「習熟用(音読)」とは完全に別物: 文法パターンの音読練習ではなく、単語単体の
        # 記憶定着が目的のため、ここで生成した候補は習熟用ストック(shuujuku_stock.json)
        # には一切流さない。専用のword_stock.json(word_stock.py)で管理する。
        tab_word = ttk.Frame(self.source_tabs_container)
        tab_word.grid_columnconfigure(0, weight=1)

        # 2026-07-27変更: 単語1件ずつの入力から、「単語 | 文脈」のペアを複数行
        # まとめて入力できる形に変更(読書中に複数の未知語をまとめて調べたい
        # ニーズへの対応)。文脈は完全な英文である必要はなく、句動詞などの
        # 単語の組み合わせも想定している(片桐の指示により、AIへの指示文でも
        # 「完全な文でなくてよい」ことを明記してある。gemini_client.py参照)。
        ttk.Label(
            tab_word,
            text="未学習の単語(1行に1件、「単語 | 文脈」の形式。文脈は省略可):",
            wraplength=hint_wrap,
            justify="left",
        ).grid(row=0, column=0, sticky="w", padx=8, pady=(8, 2))
        self.word_pairs_text = tk.Text(tab_word, height=5, wrap="none")
        self.word_pairs_text.grid(row=1, column=0, sticky="ew", padx=8, pady=(0, 4))
        ttk.Label(
            tab_word,
            text=(
                "例: give up | I'll never give up on my dream.\n"
                "文脈は完全な文でなくてもよい(句動詞や単語の組み合わせのみでも可)。"
            ),
            wraplength=hint_wrap,
            justify="left",
        ).grid(row=2, column=0, sticky="w", padx=8, pady=(0, 4))
        self.word_generate_btn = ttk.Button(
            tab_word, text="AIに生成させる(単語ストックへ追加)", command=self.on_word_generate_clicked
        )
        self.word_generate_btn.grid(row=3, column=0, sticky="ew", padx=8, pady=(0, 4))
        ttk.Label(
            tab_word,
            text=(
                "生成結果は「習熟用(音読)」とは別の単語専用ストックに追加される"
                "(習熟用ストックには一切流さない)。"
            ),
            wraplength=hint_wrap,
            justify="left",
        ).grid(row=4, column=0, sticky="w", padx=8, pady=(0, 8))

        self.word_count_label = ttk.Label(tab_word, text="")
        self.word_count_label.grid(row=6, column=0, sticky="w", padx=8, pady=(0, 2))

        word_list_frame = ttk.Frame(tab_word)
        word_list_frame.grid(row=7, column=0, sticky="ew", padx=8, pady=(0, 4))
        self.word_listbox = tk.Listbox(
            word_list_frame, height=6, exportselection=False, selectmode="extended"
        )
        word_list_vsb = ttk.Scrollbar(
            word_list_frame, orient="vertical", command=self.word_listbox.yview
        )
        self.word_listbox.configure(yscrollcommand=word_list_vsb.set)
        self.word_listbox.pack(side="left", fill="both", expand=True)
        word_list_vsb.pack(side="right", fill="y")
        self.word_listbox.bind("<<ListboxSelect>>", self.on_word_item_selected)

        word_btns = ttk.Frame(tab_word)
        word_btns.grid(row=8, column=0, sticky="ew", padx=8, pady=(0, 4))
        ttk.Button(word_btns, text="更新", width=8, command=self.refresh_word_stock_view).pack(
            side="left"
        )
        ttk.Button(
            word_btns,
            text="選択項目を削除",
            command=self.on_delete_selected_word_item_clicked,
        ).pack(side="left", padx=6)
        ttk.Button(
            word_btns,
            text="ストックをクリア",
            command=self.on_clear_word_stock_clicked,
        ).pack(side="left", padx=6)
        ttk.Button(
            tab_word,
            text="まとめてノート一覧に出力",
            command=self.on_export_word_stock_clicked,
            style="Accent.TButton" if SV_TTK_AVAILABLE else "TButton",
        ).grid(row=9, column=0, sticky="ew", padx=8, pady=(0, 4))
        ttk.Label(
            tab_word,
            text=(
                "出力すると②のノートタイプ・フィールドに反映されるので、"
                "内容を確認してから③④に進んでください(デッキ: "
                f"{self._word_deck_name_for_hint()})。カード内容(フィールド・"
                "テンプレート)は「⚙ 設定」の「カード定義」タブで編集できます。"
            ),
            wraplength=hint_wrap,
            justify="left",
        ).grid(row=10, column=0, sticky="w", padx=8, pady=(0, 8))

        # --- タブ: 一括出力(2026-08-20追加) ---------------------------------
        # 各タブに溜まっている未出力の候補(重複としてハイライトされているもの・
        # DailyConversationの除外行/「誤りなし」行は除く)を、1つのapkgに
        # まとめて出力する。個々のタブの「まとめてノート一覧に出力」を
        # 順番に押していく手間を省くためのもので、出力後の②③④の流れと
        # 出力済みマークの付き方は各タブから出力した場合とまったく同じ。
        tab_bulk = ttk.Frame(self.source_tabs_container)
        tab_bulk.grid_columnconfigure(0, weight=1)

        self.bulk_summary_label = ttk.Label(
            tab_bulk, text="", wraplength=hint_wrap, justify="left"
        )
        self.bulk_summary_label.grid(row=0, column=0, sticky="w", padx=8, pady=(8, 4))

        bulk_btns = ttk.Frame(tab_bulk)
        bulk_btns.grid(row=1, column=0, sticky="ew", padx=8, pady=(0, 4))
        ttk.Button(bulk_btns, text="更新", width=8, command=self.refresh_bulk_view).pack(
            side="left"
        )
        self.bulk_include_daily_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            bulk_btns,
            text="DailyConversation(シート)も含める",
            variable=self.bulk_include_daily_var,
        ).pack(side="left", padx=(8, 0))

        self.bulk_export_btn = ttk.Button(
            tab_bulk,
            text="未出力をまとめてノート一覧に出力",
            command=self.on_export_all_pending_clicked,
            style="Accent.TButton" if SV_TTK_AVAILABLE else "TButton",
        )
        self.bulk_export_btn.grid(row=2, column=0, sticky="ew", padx=8, pady=(0, 4))

        ttk.Label(
            tab_bulk,
            text=(
                "各タブのストックのうち、重複としてハイライトされていないものを"
                "すべて集めて1つのapkgにします(デッキはタブごとに分かれたまま"
                "なので、Anki側では今までどおり別々のデッキに入ります)。"
                "④の生成が完了するまで、候補は各タブのストックに残ります。"
            ),
            wraplength=hint_wrap,
            justify="left",
        ).grid(row=3, column=0, sticky="w", padx=8, pady=(0, 8))

        # --- タブ: apkgインポート(外部で生成された.apkgを手動で読み込む。
        #     DailyConversation/習熟用/AIに質問はapkgを参照しなくても用途を
        #     満たせるため、手動インポートはこの独立タブに分離してある) ---
        tab_apkg_import = ttk.Frame(self.source_tabs_container)
        tab_apkg_import.grid_columnconfigure(1, weight=1)

        ttk.Label(tab_apkg_import, text="apkgファイル:").grid(
            row=0, column=0, sticky="w", padx=8, pady=(8, 2)
        )
        ttk.Entry(tab_apkg_import, textvariable=self.apkg_path).grid(
            row=0, column=1, sticky="ew", pady=(8, 2)
        )
        ttk.Button(tab_apkg_import, text="参照...", width=7, command=self.on_browse_apkg).grid(
            row=0, column=2, padx=(4, 8), pady=(8, 2)
        )
        ttk.Label(tab_apkg_import, text="row_map.json:").grid(row=1, column=0, sticky="w", padx=8, pady=2)
        ttk.Entry(tab_apkg_import, textvariable=self.row_map_path).grid(row=1, column=1, sticky="ew", pady=2)
        ttk.Button(tab_apkg_import, text="参照...", width=7, command=self.on_browse_row_map).grid(
            row=1, column=2, padx=(4, 8), pady=2
        )

        if DND_AVAILABLE:
            tab_apkg_import.drop_target_register(DND_FILES)
            tab_apkg_import.dnd_bind("<<Drop>>", self.on_drop_apkg)
            drop_hint = "この枠に.apkgをドラッグ&ドロップできます。"
        else:
            drop_hint = "(tkinterdnd2未インストールのためドラッグ&ドロップは無効です)"
        ttk.Label(tab_apkg_import, text=drop_hint, wraplength=hint_wrap).grid(
            row=2, column=0, columnspan=3, sticky="w", padx=8, pady=(2, 2)
        )
        ttk.Checkbutton(
            tab_apkg_import,
            text="エクスポート後、対応する行を「Anki出力済み」にする",
            variable=self.sheets_update_var,
        ).grid(row=3, column=0, columnspan=3, sticky="w", padx=8, pady=(0, 4))
        ttk.Label(
            tab_apkg_import,
            text=(
                "外部(別チャット等)で生成した.apkgを直接読み込みたい場合に使う。"
                "row_map.jsonを指定すれば、Anki出力済みへの書き戻しも可能。"
            ),
            wraplength=hint_wrap,
            justify="left",
        ).grid(row=4, column=0, columnspan=3, sticky="w", padx=8, pady=(0, 8))

        # タブ本体をキー付きで保持し、固定ヘッダーのボタンから切り替える
        self._source_tab_frames = {
            "daily": tab_daily,
            "ai_ask": tab_ai_ask,
            "shuujuku": tab_shuujuku,
            "word": tab_word,
            "bulk": tab_bulk,
            "apkg_import": tab_apkg_import,
        }
        self._switch_source_tab("daily")
        # Gemini API設定・TTS設定は共通の「⚙ 設定」ダイアログ側にあるため
        # (_build_settings_dialog)、ここでは何もしない。

        # --- ② ノートタイプ・フィールド ---
        frm_fields = ttk.LabelFrame(settings, text="② ノートタイプ・フィールド")
        frm_fields.pack(fill="x", **pad)
        frm_fields.grid_columnconfigure(1, weight=1)

        ttk.Label(frm_fields, text="ノートタイプ:").grid(row=0, column=0, sticky="w", padx=8, pady=5)
        self.notetype_combo = ttk.Combobox(
            frm_fields, textvariable=self.notetype_var, state="readonly"
        )
        self.notetype_combo.grid(row=0, column=1, sticky="ew", padx=(0, 8), pady=5)
        self.notetype_combo.bind("<<ComboboxSelected>>", self.on_notetype_selected)

        ttk.Label(frm_fields, text="TTS対象フィールド:").grid(
            row=1, column=0, sticky="nw", padx=8, pady=(5, 0)
        )
        # 読み上げ元とタグ追加先は常に同じフィールド(そのフィールド自身に
        # [sound:...]タグを追記する)なので、Target(タグ追加先)の別選択は無い。
        # 複数フィールドをTTS対象にしたい場合のため「＋」「－」で行を増減できる。
        self.tts_fields_frame = ttk.Frame(frm_fields)
        self.tts_fields_frame.grid(
            row=1, column=1, sticky="ew", padx=(0, 8), pady=(5, 0)
        )
        self.tts_fields_frame.grid_columnconfigure(0, weight=1)

        ttk.Button(
            frm_fields, text="＋ フィールドを追加", command=self._add_tts_field_row
        ).grid(row=2, column=1, sticky="w", padx=(0, 8), pady=(4, 8))

        # 「1文=1フィールド」型ノートタイプ選択時に、英文フィールドだけが
        # 自動で選ばれていることを案内するラベル(2026-07-27追加、2026-08-20更新)。
        # on_notetype_selectedがノートタイプに応じて表示/非表示を切り替える。
        self.shuujuku_tts_hint_label = ttk.Label(
            frm_fields,
            text=(
                "※このノートタイプは英文フィールド(I1Ex1EN…)を既定のTTS対象にしています"
                "(和訳・パターン行は対象外)。必要なら上で追加・削除できます。"
            ),
            foreground="#c98a1f",
            wraplength=hint_wrap,
            justify="left",
        )
        self.shuujuku_tts_hint_label.grid(row=3, column=0, columnspan=2, sticky="w", padx=8, pady=(0, 6))
        self.shuujuku_tts_hint_label.grid_remove()

        # 「一括出力」タブでは、②の選択に関わらずapkg内の全ノートタイプが
        # 処理される(ノートタイプごとに既定のフィールドが選ばれる)。ここで
        # 明示しないと「②で選んだノートタイプだけ処理される」と誤解される
        # (2026-08-20追加)。
        self.bulk_tts_hint_label = ttk.Label(
            frm_fields,
            text=(
                "※「一括出力」タブのapkgは、ここでの選択に関わらず全ノートタイプが"
                "順番に処理されます(TTS対象フィールドはノートタイプごとに自動選択)。"
            ),
            foreground="#c98a1f",
            wraplength=hint_wrap,
            justify="left",
        )
        self.bulk_tts_hint_label.grid(row=4, column=0, columnspan=2, sticky="w", padx=8, pady=(0, 6))
        self.bulk_tts_hint_label.grid_remove()

        # TTS設定はヘッダーの「⚙ 設定」ダイアログに移設した(_build_settings_dialog)。

        # --- ③ 出力・オプション ---
        # 出力先(パス編集)は2026-07-27に「⚙ 設定」ダイアログの「出力先」タブへ
        # 移動した。ここでは現在の出力先を確認できるよう、読み取り専用の表示だけ残す。
        frm_out = ttk.LabelFrame(settings, text="③ 出力・オプション")
        frm_out.pack(fill="x", **pad)
        frm_out.grid_columnconfigure(0, weight=1)

        ttk.Label(frm_out, text="出力先(⚙ 設定で変更):").grid(
            row=0, column=0, sticky="w", padx=8, pady=(8, 0)
        )
        ttk.Label(
            frm_out, textvariable=self.output_path, foreground="#888888", wraplength=hint_wrap
        ).grid(row=1, column=0, sticky="w", padx=8, pady=(0, 6))

        ttk.Checkbutton(
            frm_out,
            text="既存の音声を上書きして再生成する",
            variable=self.force_regen_var,
        ).grid(row=2, column=0, sticky="w", padx=8, pady=2)
        ttk.Checkbutton(
            frm_out,
            text="生成前に元のapkgを自動バックアップする",
            variable=self.auto_backup_var,
        ).grid(row=3, column=0, sticky="w", padx=8, pady=2)
        ttk.Checkbutton(
            frm_out,
            text="生成完了後、出力apkgを自動でAnkiに渡す",
            variable=self.auto_open_anki_var,
        ).grid(row=4, column=0, sticky="w", padx=8, pady=2)
        ttk.Checkbutton(
            frm_out,
            text="日本語(ひらがな/カタカナ/漢字)を含む文をTTS対象から除外する",
            variable=self.exclude_japanese_var,
        ).grid(row=5, column=0, sticky="w", padx=8, pady=2)

        out_btns = ttk.Frame(frm_out)
        out_btns.grid(row=6, column=0, sticky="ew", padx=8, pady=(4, 8))
        ttk.Button(out_btns, text="ドライラン(件数確認)", command=self.on_dry_run_clicked).pack(
            side="left"
        )
        ttk.Button(
            out_btns, text="バックアップ管理...", command=self.on_manage_backups_clicked
        ).pack(side="left", padx=6)

        # --- ⑤ 実行 ---
        frm_run = ttk.Frame(settings)
        frm_run.pack(fill="x", padx=6, pady=(8, 12))
        run_btns = ttk.Frame(frm_run)
        run_btns.pack(fill="x")
        self.generate_btn = ttk.Button(
            run_btns,
            text="④ TTS音声を生成する",
            command=self.on_generate_clicked,
            style="Accent.TButton" if SV_TTK_AVAILABLE else "TButton",
        )
        self.generate_btn.pack(side="left", fill="x", expand=True)
        self.cancel_btn = ttk.Button(
            run_btns, text="キャンセル", command=self.on_cancel_clicked, state="disabled", width=10
        )
        self.cancel_btn.pack(side="left", padx=(6, 0))
        # 2026-07-28追加: 「まとめてノート一覧に出力」した内容はアプリを
        # 再起動しても保持されるが、④のTTS生成が完了すると出力済みとして
        # ノート一覧から消える(tab_notes_state.py / _clear_tab_output_state)。
        # この一方通行の関係が分かりにくいという指摘を受け、注釈を添えた。
        ttk.Label(
            frm_run,
            text="ノート一覧の内容をもとにTTS音声を生成し、完了するとノート一覧をクリアします。",
            foreground="#888888",
            wraplength=hint_wrap,
            justify="left",
        ).pack(fill="x", pady=(4, 0))

        # === 中央ペイン: ノート一覧 ===
        self._main_pane = main_pane
        mid = ttk.Frame(main_pane)
        main_pane.add(mid, weight=1)
        self._mid_frame = mid
        self._mid_visible = True

        mid_header = ttk.Frame(mid)
        mid_header.pack(fill="x", padx=(8, 0), pady=(4, 2))
        ttk.Label(mid_header, text="ノート一覧", font=(self.ui_font_family, 11, "bold")).pack(side="left")
        ttk.Button(mid_header, text="◀ 隠す", width=7, command=self._toggle_mid_pane).pack(
            side="right"
        )
        self.notes_count_label = ttk.Label(mid_header, text="")
        self.notes_count_label.pack(side="right", padx=(0, 8))

        tree_frame = ttk.Frame(mid)
        tree_frame.pack(fill="both", expand=True, padx=(8, 0))
        self.notes_tree = ttk.Treeview(tree_frame, show="headings")
        tree_vsb = ttk.Scrollbar(tree_frame, orient="vertical", command=self.notes_tree.yview)
        self.notes_tree.configure(yscrollcommand=tree_vsb.set)
        self.notes_tree.pack(side="left", fill="both", expand=True)
        tree_vsb.pack(side="right", fill="y")
        self.notes_tree.bind("<<TreeviewSelect>>", self.on_note_row_selected)

        mid_btns = ttk.Frame(mid)
        mid_btns.pack(fill="x", padx=(8, 0), pady=4)
        ttk.Button(mid_btns, text="🔊 試聴", command=self.on_preview_play_clicked).pack(side="left")

        # === 右ペイン: プレビュー(選択中ノートの全フィールド) ===
        right = ttk.Frame(main_pane)
        main_pane.add(right, weight=2)
        self._right_frame = right
        self._right_visible = True

        right_header = ttk.Frame(right)
        right_header.pack(fill="x", padx=(8, 0), pady=(4, 2))
        ttk.Label(right_header, text="プレビュー", font=(self.ui_font_family, 11, "bold")).pack(side="left")
        # 「🔍 カードをプレビュー」は、対象が常にこのプレビューペインの表示内容
        # (self._preview_source)であるため、中央のノート一覧側ではなくここに
        # 置く方が分かりやすい(2026-07-28、片桐の指摘により移動)。
        ttk.Button(
            right_header, text="🔍 カードをプレビュー", command=self.on_open_card_in_browser
        ).pack(side="left", padx=(10, 0))
        ttk.Button(right_header, text="◀ 隠す", width=7, command=self._toggle_right_pane).pack(
            side="right"
        )

        pv_frame = ttk.Frame(right)
        pv_frame.pack(fill="both", expand=True, padx=(8, 0))
        self.preview_text = tk.Text(
            pv_frame, wrap="word", state="disabled", bd=0, padx=12, pady=10
        )
        pv_vsb = ttk.Scrollbar(pv_frame, orient="vertical", command=self.preview_text.yview)
        self.preview_text.configure(yscrollcommand=pv_vsb.set)
        self.preview_text.pack(side="left", fill="both", expand=True)
        pv_vsb.pack(side="right", fill="y")

        self.preview_text.tag_configure("fieldname", font=(self.ui_font_family, 10, "bold"), spacing1=10, spacing3=3)
        self.preview_text.tag_configure("badge", foreground="#5c85cf", font=(self.ui_font_family, 9, "bold"))
        self.preview_text.tag_configure("empty", foreground="#888888")

        # --- 縮小時に表示する縦タブ(クリックで再展開) ---
        # ペインを「隠す」と、その位置に細い縦書きタブだけが残る(VSCodeのサイドバー風)。
        # フレーム幅を固定してpack_propagateを切ることで、ボタンの文字数に関係なく
        # 2つのタブが必ず同じ幅になるようにする。
        self._mid_tab = ttk.Frame(main_pane, width=self.COLLAPSED_TAB_WIDTH)
        self._mid_tab.pack_propagate(False)
        ttk.Button(
            self._mid_tab,
            text="ノ\nー\nト\n一\n覧\n▶",
            command=self._toggle_mid_pane,
        ).pack(fill="both", expand=True, pady=2)
        self._right_tab = ttk.Frame(main_pane, width=self.COLLAPSED_TAB_WIDTH)
        self._right_tab.pack_propagate(False)
        ttk.Button(
            self._right_tab,
            text="プ\nレ\nビ\nュ\nー\n▶",
            command=self._toggle_right_pane,
        ).pack(fill="both", expand=True, pady=2)

        self._build_settings_dialog()

        # tk.Text/tk.Listbox(ログ・プレビュー・各ストック一覧・カード定義の編集欄)は
        # ttkテーマの対象外なので、手動で配色を合わせる。設定ダイアログを組み立てた
        # **後**に呼ぶこと(2026-08-20修正。以前は先に呼んでいたため、設定ダイアログ側の
        # ウィジェットだけダークモードでも白いまま残っていた)。
        self._style_text_widgets(self.theme_var.get())

    # --- 設定ダイアログの部品(2026-08-20追加) ------------------------------
    # 設定項目が増えて「どこからどこまでが1つの設定か」が分かりにくくなった
    # ため、見出し+区切り線でグループを作り、補足説明は淡色・小さめ・字下げに
    # 落として設定項目そのものと区別する。色とフォントはテーマ切替に追従させたい
    # ので、ここではstyle名だけを決めておき、実際の値は_style_text_widgets()が
    # 設定する。
    SETTINGS_SECTION_STYLE = "SettingsSection.TLabel"
    SETTINGS_HINT_STYLE = "SettingsHint.TLabel"

    def _settings_section(self, parent, row: int, title: str, columnspan: int = 3) -> int:
        """設定タブ内にグループの見出しと区切り線を置き、次に使うrowを返す。"""
        ttk.Label(parent, text=title, style=self.SETTINGS_SECTION_STYLE).grid(
            row=row, column=0, columnspan=columnspan, sticky="w", padx=8,
            pady=(10 if row == 0 else 18, 0),
        )
        ttk.Separator(parent, orient="horizontal").grid(
            row=row + 1, column=0, columnspan=columnspan, sticky="ew", padx=8, pady=(2, 6)
        )
        return row + 2

    def _settings_hint(
        self, parent, row: int, text: str, columnspan: int = 3, wrap: int = 420, pady=(0, 4)
    ) -> int:
        """設定項目に付く補足説明を置き、次に使うrowを返す。直前の項目に
        ぶら下がって見えるよう字下げし、淡色・小さめにして項目本体と分ける。"""
        ttk.Label(
            parent,
            text=text,
            style=self.SETTINGS_HINT_STYLE,
            wraplength=max(wrap - 16, 100),
            justify="left",
        ).grid(row=row, column=0, columnspan=columnspan, sticky="w", padx=(24, 8), pady=pady)
        return row + 1

    def _build_settings_dialog(self):
        """TTS設定・Gemini API設定・スプレッドシート連携・出力先は、生成の
        たびに触るものではなく「一度設定したら基本そのまま」のものなので、
        メイン画面の常設パネルではなく独立した設定ダイアログにまとめている
        (メイン画面をワークフロー関連の項目だけに保つため)。起動時に1回だけ
        構築して隠しておき(withdraw)、「⚙ 設定」ボタンでdeiconifyするだけに
        することで、`self.voice_combo`等のウィジェット参照をアプリ起動中
        ずっと有効なままにしている(毎回作り直すと、ダイアログを閉じている間に
        on_fetch_voices等から参照できなくなってしまうため)。
        2026-07-27に、それまで縦積みだったLabelFrameをカテゴリ別の横タブ
        (ttk.Notebook)に再構成し、DailyConversationタブにあったスプレッドシート
        ID/シート名、③出力・オプションにあった出力先もここへ移動した
        (それぞれ元の場所は「⚙ 設定」を参照するよう案内文言に変更)。

        2026-08-20に、各タブの中を`_settings_section()`の見出し+区切り線で
        グループ分けし、補足説明を`_settings_hint()`(小さめ・淡色・字下げ)に
        統一した(「文字が多くてどの項目がどこまで続いているのか分かりづらい」
        という片桐の指摘への対応)。設定項目そのものと説明文が同じ見た目で
        並んでいたのが原因だったため、**説明文の中身は減らさず、見た目の
        優先度だけを下げて区切りを入れる**方針にしてある。
        行番号は各タブで`row`変数を進めながら振ること(項目を足すたびに
        以降の行番号を振り直す必要が無いようにするため)。"""
        hint_wrap = 420

        dlg = tk.Toplevel(self)
        self.settings_dialog = dlg
        dlg.title("設定")
        dlg.withdraw()
        dlg.protocol("WM_DELETE_WINDOW", dlg.withdraw)

        notebook = ttk.Notebook(dlg)
        notebook.pack(fill="both", expand=True, padx=8, pady=(8, 0))

        # --- 全般タブ(2026-07-27追加: テーマ切替をヘッダーから移動) ---
        tab_general = ttk.Frame(notebook)
        notebook.add(tab_general, text="全般")
        row = self._settings_section(tab_general, 0, "表示", columnspan=2)
        ttk.Label(tab_general, text="テーマ:").grid(row=row, column=0, sticky="w", padx=8, pady=5)
        theme_row = ttk.Frame(tab_general)
        theme_row.grid(row=row, column=1, sticky="w", pady=5)
        ttk.Radiobutton(
            theme_row,
            text="☀ ライト",
            variable=self.theme_var,
            value="light",
            command=self.on_theme_setting_changed,
        ).pack(side="left")
        ttk.Radiobutton(
            theme_row,
            text="🌙 ダーク",
            variable=self.theme_var,
            value="dark",
            command=self.on_theme_setting_changed,
        ).pack(side="left", padx=(10, 0))
        row += 1
        row = self._settings_hint(
            tab_general, row, "切り替えるとすぐ反映され、次回の起動にも引き継がれます。",
            columnspan=2, wrap=hint_wrap, pady=(0, 10),
        )

        # --- TTS設定タブ ---
        tab_tts = ttk.Frame(notebook)
        notebook.add(tab_tts, text="TTS")
        tab_tts.grid_columnconfigure(1, weight=1)

        row = self._settings_section(tab_tts, 0, "Google Cloud 認証")
        ttk.Label(tab_tts, text="APIキー:").grid(row=row, column=0, sticky="w", padx=8, pady=5)
        ttk.Entry(tab_tts, textvariable=self.api_key_var, show="*").grid(
            row=row, column=1, columnspan=2, sticky="ew", padx=(0, 8), pady=5
        )
        row += 1
        ttk.Checkbutton(
            tab_tts, text="このPCに保存する", variable=self.remember_key_var
        ).grid(row=row, column=1, columnspan=2, sticky="w", pady=(0, 4))
        row += 1

        row = self._settings_section(tab_tts, row, "読み上げる声")
        ttk.Label(tab_tts, text="言語コード:").grid(row=row, column=0, sticky="w", padx=8, pady=5)
        self.lang_combo = ttk.Combobox(
            tab_tts, textvariable=self.lang_var, values=tts_core.COMMON_LANGUAGE_CODES, width=12
        )
        self.lang_combo.grid(row=row, column=1, sticky="w", pady=5)
        self.lang_combo.bind("<<ComboboxSelected>>", lambda e: self.on_fetch_voices(silent=True))
        self.lang_combo.bind("<FocusOut>", lambda e: self.on_fetch_voices(silent=True))
        ttk.Button(
            tab_tts, text="音声一覧を取得", command=lambda: self.on_fetch_voices(silent=False)
        ).grid(row=row, column=2, sticky="e", padx=(4, 8), pady=5)
        row += 1

        ttk.Label(tab_tts, text="音声名 (voice):").grid(row=row, column=0, sticky="w", padx=8, pady=5)
        self.voice_combo = ttk.Combobox(
            tab_tts,
            textvariable=self.voice_var,
            values=[self.voice_var.get()],
            state="readonly",
        )
        self.voice_combo.grid(row=row, column=1, columnspan=2, sticky="ew", padx=(0, 8), pady=5)
        row += 1

        row = self._settings_section(tab_tts, row, "音声の作り方")
        ttk.Label(tab_tts, text="文と文の間隔(秒):").grid(
            row=row, column=0, sticky="w", padx=8, pady=5
        )
        self.gap_spin = ttk.Spinbox(
            tab_tts,
            from_=0.0,
            to=5.0,
            increment=0.1,
            textvariable=self.sentence_gap_var,
            width=8,
        )
        self.gap_spin.grid(row=row, column=1, sticky="w", pady=5)
        row += 1

        ttk.Checkbutton(
            tab_tts,
            text="文ごとに音声を分けて別タグを付ける(結合しない)",
            variable=self.per_sentence_var,
        ).grid(row=row, column=0, columnspan=3, sticky="w", padx=8, pady=(4, 4))
        row += 1

        ttk.Label(tab_tts, text="MP3圧縮ビットレート(kbps):").grid(
            row=row, column=0, sticky="w", padx=8, pady=5
        )
        self.bitrate_combo = ttk.Combobox(
            tab_tts,
            textvariable=self.mp3_bitrate_var,
            values=["32", "48", "64", "96", "128", "192"],
            state="readonly",
            width=8,
        )
        self.bitrate_combo.grid(row=row, column=1, sticky="w", pady=5)
        row += 1
        if not tts_core.LAMEENC_AVAILABLE:
            row = self._settings_hint(
                tab_tts, row,
                "lameenc未インストールのため圧縮できません。WAVのまま出力されます。",
                wrap=hint_wrap,
            )

        # --- 音量ゲイン+テスト再生(2026-07-27追加) ---
        # 「TTSの音声が小さい場合がある」への対応。音量はGoogle Cloud TTSの
        # audioConfig.volumeGainDbで指定する(-96.0〜+16.0dBが有効範囲だが、
        # UIでは実用的な範囲に絞ってある)。ローカルで音声データを後から
        # 増幅するのではなく合成時点のゲインなので、クリッピング(音割れ)の
        # 心配が少ない。この値はテスト再生だけでなく、実際のカード生成にも
        # そのまま使われる(run_generate参照)。
        ttk.Label(tab_tts, text="音量ゲイン(dB):").grid(
            row=row, column=0, sticky="w", padx=8, pady=5
        )
        gain_row = ttk.Frame(tab_tts)
        gain_row.grid(row=row, column=1, columnspan=2, sticky="ew", padx=(0, 8), pady=5)
        gain_row.grid_columnconfigure(0, weight=1)
        self.volume_gain_scale = ttk.Scale(
            gain_row, from_=-20.0, to=16.0, orient="horizontal", variable=self.volume_gain_db_var
        )
        self.volume_gain_scale.grid(row=0, column=0, sticky="ew")
        self.volume_gain_value_label = ttk.Label(
            gain_row, text=self._format_gain_db(self.volume_gain_db_var.get()), width=8
        )
        self.volume_gain_value_label.grid(row=0, column=1, padx=(6, 0))
        self.volume_gain_db_var.trace_add("write", self._on_volume_gain_display_changed)
        self.auto_gain_btn = ttk.Button(
            gain_row, text="自動調整", width=8, command=self.on_auto_gain_clicked
        )
        self.auto_gain_btn.grid(row=0, column=2, padx=(6, 0))
        row += 1
        row = self._settings_hint(
            tab_tts, row,
            "「自動調整」で、0dB(音割れ)を超えない範囲でできるだけ音量が"
            "大きくなるようゲインを自動計算します(Google Cloud APIキーが必要)。",
            wrap=hint_wrap,
        )

        row = self._settings_section(tab_tts, row, "テスト再生")
        row = self._settings_hint(
            tab_tts, row,
            "上の音声・言語コード・文と文の間隔・音量ゲインの設定を反映した"
            "短いサンプル文(2文)を確認できます。",
            wrap=hint_wrap,
        )

        self.test_waveform_canvas = tk.Canvas(
            tab_tts, width=380, height=50, highlightthickness=1, highlightbackground="#888888"
        )
        self.test_waveform_canvas.grid(
            row=row, column=0, columnspan=3, sticky="w", padx=8, pady=(0, 4)
        )
        row += 1

        test_play_row = ttk.Frame(tab_tts)
        test_play_row.grid(row=row, column=0, columnspan=3, sticky="ew", padx=8, pady=(0, 10))
        row += 1
        self.test_play_btn = ttk.Button(
            test_play_row, text="▶ テスト再生", command=self.on_test_play_clicked
        )
        self.test_play_btn.pack(side="left")
        self.test_play_status_label = ttk.Label(test_play_row, text="")
        self.test_play_status_label.pack(side="left", padx=(8, 0))
        if not WINSOUND_AVAILABLE:
            self.test_play_btn.configure(state="disabled")
            self.test_play_status_label.configure(text="(この環境では利用できません)")

        # --- Gemini APIタブ ---
        tab_gemini = ttk.Frame(notebook)
        notebook.add(tab_gemini, text="Gemini API")
        tab_gemini.grid_columnconfigure(1, weight=1)
        row = self._settings_section(tab_gemini, 0, "Gemini API")
        row = self._settings_hint(
            tab_gemini, row,
            "DailyConversationタブでの習熟用候補の自動生成、および「AIに質問」タブで使用します。",
            wrap=hint_wrap,
            pady=(0, 6),
        )
        ttk.Label(tab_gemini, text="APIキー:").grid(row=row, column=0, sticky="w", padx=8, pady=5)
        ttk.Entry(tab_gemini, textvariable=self.gemini_api_key_var, show="*").grid(
            row=row, column=1, columnspan=2, sticky="ew", padx=(0, 8), pady=5
        )
        row += 1
        ttk.Label(tab_gemini, text="モデル名:").grid(
            row=row, column=0, sticky="w", padx=8, pady=(5, 10)
        )
        self.gemini_model_combo = ttk.Combobox(
            tab_gemini,
            textvariable=self.gemini_model_var,
            values=self.gemini_models_cache or [self.gemini_model_var.get()],
        )
        self.gemini_model_combo.grid(row=row, column=1, sticky="ew", padx=(0, 4), pady=(5, 10))
        ttk.Button(
            tab_gemini, text="モデル一覧を取得", command=lambda: self.on_fetch_gemini_models(silent=False)
        ).grid(row=row, column=2, sticky="e", padx=(0, 8), pady=(5, 10))
        row += 1

        # --- スプレッドシートタブ(2026-07-27追加: DailyConversationタブから移動) ---
        tab_sheets = ttk.Frame(notebook)
        notebook.add(tab_sheets, text="スプレッドシート")
        tab_sheets.grid_columnconfigure(1, weight=1)
        row = self._settings_section(tab_sheets, 0, "「添削結果」シートの読み込み元", columnspan=2)
        row = self._settings_hint(
            tab_sheets, row,
            "DailyConversationタブの「まとめてノート一覧に出力」ボタンで使用します。",
            columnspan=2, wrap=hint_wrap, pady=(0, 6),
        )
        ttk.Label(tab_sheets, text="スプレッドシートID:").grid(
            row=row, column=0, sticky="w", padx=8, pady=5
        )
        ttk.Entry(tab_sheets, textvariable=self.sheets_spreadsheet_id_var).grid(
            row=row, column=1, sticky="ew", padx=(0, 8), pady=5
        )
        row += 1
        ttk.Label(tab_sheets, text="シート(タブ)名:").grid(
            row=row, column=0, sticky="w", padx=8, pady=(5, 10)
        )
        ttk.Entry(tab_sheets, textvariable=self.sheets_sheet_name_var, width=18).grid(
            row=row, column=1, sticky="w", padx=(0, 8), pady=(5, 10)
        )
        row += 1

        # --- 出力先タブ(2026-07-27追加: ③出力・オプションから移動) ---
        tab_output = ttk.Frame(notebook)
        notebook.add(tab_output, text="出力先")
        tab_output.grid_columnconfigure(1, weight=1)
        row = self._settings_section(tab_output, 0, "apkgの出力先")
        row = self._settings_hint(
            tab_output, row,
            "TTS音声追加後に書き出すapkgの保存先です。apkgを選択・生成すると"
            "既定のファイル名が自動入力されます(必要なら変更してください)。",
            wrap=hint_wrap, pady=(0, 6),
        )
        ttk.Label(tab_output, text="出力先:").grid(
            row=row, column=0, sticky="w", padx=8, pady=(5, 10)
        )
        ttk.Entry(tab_output, textvariable=self.output_path).grid(
            row=row, column=1, sticky="ew", pady=(5, 10)
        )
        ttk.Button(tab_output, text="参照...", width=7, command=self.on_browse_output).grid(
            row=row, column=2, padx=(4, 8), pady=(5, 10)
        )
        row += 1

        # --- 新規カードの位置タブ(2026-08-20新設) ---
        # AnkiのカードにはNew(新規)キューでの並び順を決める「位置」(cards.due)が
        # あり、このソフトは出力するapkgにその値を書き込んでいる。以前は出力の
        # たびに0から振り直していたため、別々のバッチで出力したカードがAnki側で
        # 同じ位置に居座り、「1つの質問から作った3問がまとまって出題されず、
        # 他のカードと混ざって出てくる」状態になっていた(片桐からの報告)。
        # due_counter.pyがカード種別ごとに続き番号を持つようにしたが、この値は
        # Ankiコレクション側の実際の位置とは同期しないため、ここで確認・修正
        # できるようにしてある。
        tab_due = ttk.Frame(notebook)
        notebook.add(tab_due, text="新規カードの位置")
        tab_due.grid_columnconfigure(1, weight=1)
        row = self._settings_section(tab_due, 0, "次に出力するカードの開始番号", columnspan=2)
        row = self._settings_hint(
            tab_due, row,
            "Ankiの新規カードの並び順(位置)として書き込む番号です。"
            "出力するたびにノート件数分だけ自動で進みます。",
            columnspan=2, wrap=hint_wrap, pady=(0, 6),
        )

        # 表示用のデッキ名。実体はそれぞれ card_defs.json /
        # grammar_multi_builder.DECK_NAME / build_grammar_dailyconv_v1_final.DECK_NAME
        # が持っており、ここはラベル文言としてのみ使う。
        import deck_names

        due_labels = {
            "word": f"単語 ({deck_names.DECK_NAMES['word']}):",
            "grammar_multi": f"AIに質問 ({deck_names.DECK_NAMES['grammar_multi']}):",
            "daily": f"DailyConversation ({deck_names.DECK_NAMES['daily']}):",
        }
        self.due_counter_vars = {}
        for key in due_counter.COUNTER_KEYS:
            ttk.Label(tab_due, text=due_labels.get(key, key)).grid(
                row=row, column=0, sticky="w", padx=8, pady=5
            )
            var = tk.StringVar()
            self.due_counter_vars[key] = var
            ttk.Entry(tab_due, textvariable=var, width=12).grid(
                row=row, column=1, sticky="w", padx=(0, 8), pady=5
            )
            row += 1
        ttk.Button(
            tab_due,
            text="保存",
            command=self.on_due_counter_save_clicked,
            style="Accent.TButton" if SV_TTK_AVAILABLE else "TButton",
        ).grid(row=row, column=0, columnspan=2, sticky="ew", padx=8, pady=(8, 4))
        row += 1

        row = self._settings_section(tab_due, row, "番号が重複したときは", columnspan=2)
        row = self._settings_hint(
            tab_due, row,
            "Anki側で既に使われている番号と重複すると、その番号のカード同士が"
            "交互に出題されてしまいます。デッキごとの現在の最大値は"
            "fix_anki_new_order.py --show で確認できます。",
            columnspan=2, wrap=hint_wrap,
        )
        row = self._settings_hint(
            tab_due, row,
            "習熟用は Num フィールドの続き番号をそのまま位置に使うため、"
            "ここには出てきません(習熟用タブ側で管理されています)。",
            columnspan=2, wrap=hint_wrap, pady=(0, 10),
        )
        self.refresh_due_counter_fields()

        # --- カード定義タブ(2026-07-27新設) ---
        # 「単語」タブなど、AIが都度カード内容を生成するタブが出力するノート
        # タイプ(フィールド名・カードテンプレート・CSS・デッキ)を、Pythonコードの
        # 編集無しにここから直接編集できるようにする(card_defs.json)。
        # 対象範囲はcard_defs.pyのdocstring参照(2026-07-27時点では「単語」のみ)。
        # 縦に長くなるため、他タブと違いスクロール可能なCanvasに載せてある。
        tab_carddefs_outer = ttk.Frame(notebook)
        notebook.add(tab_carddefs_outer, text="カード定義")

        carddefs_canvas = tk.Canvas(tab_carddefs_outer, highlightthickness=0, bd=0)
        carddefs_scroll = ttk.Scrollbar(
            tab_carddefs_outer, orient="vertical", command=carddefs_canvas.yview
        )
        carddefs_canvas.configure(yscrollcommand=carddefs_scroll.set)
        carddefs_canvas.pack(side="left", fill="both", expand=True)
        carddefs_scroll.pack(side="right", fill="y")

        tab_carddefs = ttk.Frame(carddefs_canvas)
        carddefs_window = carddefs_canvas.create_window((0, 0), window=tab_carddefs, anchor="nw")

        def _on_carddefs_configure(event):
            carddefs_canvas.configure(scrollregion=carddefs_canvas.bbox("all"))

        def _on_carddefs_canvas_configure(event):
            carddefs_canvas.itemconfigure(carddefs_window, width=event.width)

        tab_carddefs.bind("<Configure>", _on_carddefs_configure)
        carddefs_canvas.bind("<Configure>", _on_carddefs_canvas_configure)

        def _on_carddefs_mousewheel(event):
            carddefs_canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

        carddefs_canvas.bind(
            "<Enter>", lambda e: carddefs_canvas.bind_all("<MouseWheel>", _on_carddefs_mousewheel)
        )
        carddefs_canvas.bind("<Leave>", lambda e: carddefs_canvas.unbind_all("<MouseWheel>"))

        tab_carddefs.grid_columnconfigure(1, weight=1)
        cpad = {"padx": 8, "pady": 4}

        crow = self._settings_section(tab_carddefs, 0, "編集する定義を選ぶ", columnspan=2)
        carddef_list_frame = ttk.Frame(tab_carddefs)
        carddef_list_frame.grid(row=crow, column=0, columnspan=2, sticky="ew", padx=8, pady=(0, 4))
        crow += 1
        self.carddef_listbox = tk.Listbox(carddef_list_frame, height=4, exportselection=False)
        carddef_list_vsb = ttk.Scrollbar(
            carddef_list_frame, orient="vertical", command=self.carddef_listbox.yview
        )
        self.carddef_listbox.configure(yscrollcommand=carddef_list_vsb.set)
        self.carddef_listbox.pack(side="left", fill="both", expand=True)
        carddef_list_vsb.pack(side="right", fill="y")
        self.carddef_listbox.bind("<<ListboxSelect>>", self.on_carddef_selected)

        carddef_btns = ttk.Frame(tab_carddefs)
        carddef_btns.grid(row=crow, column=0, columnspan=2, sticky="ew", padx=8, pady=(0, 8))
        crow += 1
        ttk.Button(carddef_btns, text="新規作成", command=self.on_carddef_new_clicked).pack(
            side="left"
        )
        ttk.Button(carddef_btns, text="削除", command=self.on_carddef_delete_clicked).pack(
            side="left", padx=6
        )
        ttk.Button(
            carddef_btns, text="apkgから読み込む...", command=self.on_carddef_import_apkg_clicked
        ).pack(side="left")

        crow = self._settings_section(tab_carddefs, crow, "基本情報", columnspan=2)
        ttk.Label(tab_carddefs, text="キー(内部識別子):").grid(row=crow, column=0, sticky="w", **cpad)
        carddef_key_cell = ttk.Frame(tab_carddefs)
        carddef_key_cell.grid(row=crow, column=1, sticky="ew", **cpad)
        crow += 1
        carddef_key_cell.grid_columnconfigure(0, weight=1)
        self.carddef_key_var = tk.StringVar()
        ttk.Entry(carddef_key_cell, textvariable=self.carddef_key_var, state="readonly").grid(
            row=0, column=0, sticky="ew"
        )
        # このキーが実際にどのタブの出力に使われているかを明示する
        # (2026-07-27追加: 「このカードタイプがどのタブの機能に属するか分かりにくい」
        # との指摘への対応。self._source_tab_labelsのキーと一致すればそのタブ名を、
        # 一致しなければ「どのタブにも未接続」と表示する)
        self.carddef_tab_usage_label = ttk.Label(carddef_key_cell, text="", foreground="#888888")
        self.carddef_tab_usage_label.grid(row=1, column=0, sticky="w", pady=(2, 0))
        # editable=Falseの定義(DailyConversation/習熟用など)を選択したときの
        # 警告表示。「編集して保存しても実際の出力には反映されない」ことを
        # 明示しないと、片桐が編集したのに反映されず混乱する事故につながるため。
        self.carddef_readonly_warning = ttk.Label(
            carddef_key_cell, text="", foreground="#c94a3f", wraplength=hint_wrap - 40
        )
        self.carddef_readonly_warning.grid(row=2, column=0, sticky="w", pady=(2, 0))
        ttk.Label(tab_carddefs, text="表示名:").grid(row=crow, column=0, sticky="w", **cpad)
        self.carddef_label_var = tk.StringVar()
        ttk.Entry(tab_carddefs, textvariable=self.carddef_label_var).grid(
            row=crow, column=1, sticky="ew", **cpad
        )
        crow += 1
        ttk.Label(tab_carddefs, text="ノートタイプ名:").grid(row=crow, column=0, sticky="w", **cpad)
        self.carddef_notetype_var = tk.StringVar()
        ttk.Entry(tab_carddefs, textvariable=self.carddef_notetype_var).grid(
            row=crow, column=1, sticky="ew", **cpad
        )
        crow += 1
        ttk.Label(tab_carddefs, text="デッキ名:").grid(row=crow, column=0, sticky="w", **cpad)
        self.carddef_deckname_var = tk.StringVar()
        ttk.Entry(tab_carddefs, textvariable=self.carddef_deckname_var).grid(
            row=crow, column=1, sticky="ew", **cpad
        )
        crow += 1
        ttk.Label(tab_carddefs, text="重複防止キー(内部項目名):").grid(
            row=crow, column=0, sticky="w", **cpad
        )
        self.carddef_dedupkey_var = tk.StringVar()
        ttk.Entry(tab_carddefs, textvariable=self.carddef_dedupkey_var, width=16).grid(
            row=crow, column=1, sticky="w", **cpad
        )
        crow += 1

        crow = self._settings_section(tab_carddefs, crow, "フィールド", columnspan=2)
        crow = self._settings_hint(
            tab_carddefs, crow,
            "1行1フィールド、「Ankiフィールド名 = 内部項目名」の形式。"
            "内部項目名はAIが生成するデータのキー名と一致させること。",
            columnspan=2, wrap=hint_wrap, pady=(0, 2),
        )
        self.carddef_fields_text = tk.Text(tab_carddefs, height=6, wrap="none")
        self.carddef_fields_text.grid(
            row=crow, column=0, columnspan=2, sticky="ew", padx=8, pady=(0, 6)
        )
        crow += 1

        crow = self._settings_section(tab_carddefs, crow, "カードテンプレート", columnspan=2)
        ttk.Label(tab_carddefs, text="編集対象:").grid(
            row=crow, column=0, sticky="w", padx=8, pady=(2, 2)
        )
        template_sel_row = ttk.Frame(tab_carddefs)
        template_sel_row.grid(row=crow, column=1, sticky="ew", padx=8, pady=(2, 2))
        crow += 1
        self.carddef_template_combo = ttk.Combobox(template_sel_row, state="readonly", width=20)
        self.carddef_template_combo.pack(side="left")
        self.carddef_template_combo.bind("<<ComboboxSelected>>", self.on_carddef_template_selected)
        ttk.Button(
            template_sel_row, text="追加", width=5, command=self.on_carddef_template_add_clicked
        ).pack(side="left", padx=(4, 0))
        ttk.Button(
            template_sel_row, text="削除", width=5, command=self.on_carddef_template_remove_clicked
        ).pack(side="left", padx=(2, 0))

        ttk.Label(tab_carddefs, text="テンプレート名:").grid(
            row=crow, column=0, sticky="w", padx=8, pady=2
        )
        self.carddef_template_name_var = tk.StringVar()
        ttk.Entry(tab_carddefs, textvariable=self.carddef_template_name_var).grid(
            row=crow, column=1, sticky="ew", padx=8, pady=2
        )
        crow += 1

        ttk.Label(tab_carddefs, text="表面(Front):").grid(
            row=crow, column=0, columnspan=2, sticky="w", padx=8, pady=(6, 2)
        )
        crow += 1
        self.carddef_qfmt_text = tk.Text(tab_carddefs, height=5, wrap="none")
        self.carddef_qfmt_text.grid(
            row=crow, column=0, columnspan=2, sticky="ew", padx=8, pady=(0, 6)
        )
        crow += 1

        ttk.Label(tab_carddefs, text="裏面(Back):").grid(
            row=crow, column=0, columnspan=2, sticky="w", padx=8, pady=(0, 2)
        )
        crow += 1
        self.carddef_afmt_text = tk.Text(tab_carddefs, height=5, wrap="none")
        self.carddef_afmt_text.grid(
            row=crow, column=0, columnspan=2, sticky="ew", padx=8, pady=(0, 6)
        )
        crow += 1

        crow = self._settings_section(tab_carddefs, crow, "CSS", columnspan=2)
        self.carddef_css_text = tk.Text(tab_carddefs, height=6, wrap="none")
        self.carddef_css_text.grid(
            row=crow, column=0, columnspan=2, sticky="ew", padx=8, pady=(0, 6)
        )
        crow += 1

        self.carddef_save_btn = ttk.Button(
            tab_carddefs,
            text="保存",
            command=self.on_carddef_save_clicked,
            style="Accent.TButton" if SV_TTK_AVAILABLE else "TButton",
        )
        self.carddef_save_btn.grid(
            row=crow, column=0, columnspan=2, sticky="ew", padx=8, pady=(10, 10)
        )
        crow += 1

        self._carddef_templates = []
        self._carddef_current_template_idx = None
        self._carddef_model_id = None
        self._carddef_deck_id = None
        self._carddef_keys_in_list = []
        self._carddef_current_editable = True

        ttk.Button(dlg, text="閉じる", command=dlg.withdraw).pack(pady=(6, 10))

        # デフォルトサイズは、固定値の決め打ちではなく実際に組み立てた
        # ウィジェットの要求サイズから動的に計算する(2026-07-27。固定値
        # 480x620だと、横幅の広いTTSタブなどで文字が見切れることがあった
        # ため)。全タブぶんの内容を一度も表示せず要求サイズを計算できるのは、
        # 「カード定義」タブだけ専用のスクロール可能なCanvasに載せてあり、
        # そちらは要求サイズがビューポート分に収まるため(上記の「カード定義
        # エディタ」の項を参照)。画面サイズを超えないようクランプし、この
        # サイズを下限(minsize)にもすることで、後から手動でウィンドウを
        # 縮めても文字が見切れないようにする。
        dlg.update_idletasks()
        req_w = min(dlg.winfo_reqwidth() + 20, dlg.winfo_screenwidth() - 60)
        req_h = min(dlg.winfo_reqheight() + 10, dlg.winfo_screenheight() - 100)
        dlg.geometry(f"{req_w}x{req_h}")
        dlg.minsize(req_w, req_h)

    def _open_settings_dialog(self):
        # 出力のたびに進む値なので、開くたびに読み直す(このダイアログは
        # 起動時に1度だけ構築してwithdraw/deiconifyで使い回しているため、
        # 構築時の値のままだと古い番号が表示されてしまう)。
        self.refresh_due_counter_fields()
        self.settings_dialog.deiconify()
        self.settings_dialog.lift()
        self.settings_dialog.focus_set()

    # --- 新規カードの位置タブ(⚙設定、2026-08-20追加) -----------------------
    def refresh_due_counter_fields(self):
        """due_counter.jsonの現在値を入力欄へ反映する。"""
        if not hasattr(self, "due_counter_vars"):
            return
        for key, var in self.due_counter_vars.items():
            var.set(str(due_counter.get_next_due(key)))

    def on_due_counter_save_clicked(self):
        """入力欄の値をdue_counter.jsonへ保存する。

        1以上の整数でない値は保存せずに知らせる(0以下や空文字をそのまま
        書き込むと、次回の出力でAnki側の既存カードと位置が衝突するため)。"""
        invalid = []
        saved = []
        for key, var in self.due_counter_vars.items():
            raw = var.get().strip()
            if due_counter.set_next_due(key, raw):
                saved.append(f"{key}={due_counter.get_next_due(key)}")
            else:
                invalid.append(f"{key}: {raw!r}")
        if invalid:
            messagebox.showerror(
                "エラー",
                "1以上の整数を入力してください(この項目は保存していません):\n"
                + "\n".join(invalid),
            )
        if saved:
            self.log("新規カードの位置の開始番号を保存しました: " + " / ".join(saved))
        self.refresh_due_counter_fields()

    # --- カード定義タブ(⚙設定、2026-07-27追加) -----------------------------
    # 「単語」タブなどが出力するノートタイプの定義(card_defs.json)を、
    # コード編集無しにここから直接編集できるようにする。対象範囲は
    # card_defs.pyのdocstring参照(2026-07-27時点では「単語」のみ)。
    def refresh_carddef_listbox(self):
        self.carddef_listbox.delete(0, "end")
        self._carddef_keys_in_list = []
        for d in card_defs.list_defs():
            tab_label = self._source_tab_labels.get(d["key"])
            tab_suffix = f'  [{tab_label}タブ]' if tab_label else "  [未接続]"
            self.carddef_listbox.insert("end", f'{d["key"]}: {d.get("label", "")}{tab_suffix}')
            self._carddef_keys_in_list.append(d["key"])

    def on_carddef_selected(self, event=None):
        selection = self.carddef_listbox.curselection()
        if not selection:
            return
        key = self._carddef_keys_in_list[selection[0]]
        card_def = card_defs.get_def(key)
        if card_def:
            self._load_carddef_into_form(card_def)

    def _tab_usage_text_for_key(self, key: str) -> str:
        tab_label = self._source_tab_labels.get(key)
        return f"使用タブ: 「{tab_label}」タブ" if tab_label else "使用タブ: (どのタブにも未接続)"

    def _load_carddef_into_form(self, card_def: dict):
        self.carddef_key_var.set(card_def.get("key", ""))
        self.carddef_tab_usage_label.configure(text=self._tab_usage_text_for_key(card_def.get("key", "")))
        self._carddef_current_editable = card_def.get("editable", True)
        if self._carddef_current_editable:
            self.carddef_readonly_warning.configure(text="")
            self.carddef_save_btn.configure(state="normal")
        else:
            self.carddef_readonly_warning.configure(
                text=(
                    "⚠ このカードタイプは参照専用です。編集して保存しても、"
                    "このタブの実際の出力には反映されません。"
                )
            )
            self.carddef_save_btn.configure(state="disabled")
        self.carddef_label_var.set(card_def.get("label", ""))
        self.carddef_notetype_var.set(card_def.get("notetype_name", ""))
        self.carddef_deckname_var.set(card_def.get("deck_name", ""))
        self.carddef_dedupkey_var.set(card_def.get("dedup_key", ""))
        self._carddef_model_id = card_def.get("model_id")
        self._carddef_deck_id = card_def.get("deck_id")

        self.carddef_fields_text.delete("1.0", "end")
        lines = [f'{f["anki_name"]} = {f["item_key"]}' for f in card_def.get("fields", [])]
        self.carddef_fields_text.insert("1.0", "\n".join(lines))

        self._carddef_templates = [dict(t) for t in card_def.get("templates", [])]
        self._carddef_current_template_idx = None
        self._refresh_carddef_template_combo()
        if self._carddef_templates:
            self.carddef_template_combo.current(0)
            self._select_carddef_template(0)
        else:
            self.carddef_template_name_var.set("")
            self.carddef_qfmt_text.delete("1.0", "end")
            self.carddef_afmt_text.delete("1.0", "end")

        self.carddef_css_text.delete("1.0", "end")
        self.carddef_css_text.insert("1.0", card_def.get("css", ""))

    def _clear_carddef_form(self):
        self.carddef_key_var.set("")
        self.carddef_tab_usage_label.configure(text="")
        self.carddef_readonly_warning.configure(text="")
        self.carddef_save_btn.configure(state="normal")
        self._carddef_current_editable = True
        self.carddef_label_var.set("")
        self.carddef_notetype_var.set("")
        self.carddef_deckname_var.set("")
        self.carddef_dedupkey_var.set("")
        self._carddef_model_id = None
        self._carddef_deck_id = None
        self.carddef_fields_text.delete("1.0", "end")
        self._carddef_templates = []
        self._carddef_current_template_idx = None
        self.carddef_template_combo["values"] = []
        self.carddef_template_combo.set("")
        self.carddef_template_name_var.set("")
        self.carddef_qfmt_text.delete("1.0", "end")
        self.carddef_afmt_text.delete("1.0", "end")
        self.carddef_css_text.delete("1.0", "end")

    def _refresh_carddef_template_combo(self):
        names = [f'{i + 1}. {t.get("name", "")}' for i, t in enumerate(self._carddef_templates)]
        self.carddef_template_combo["values"] = names

    def _save_current_template_widgets_to_memory(self):
        idx = self._carddef_current_template_idx
        if idx is None or idx >= len(self._carddef_templates):
            return
        self._carddef_templates[idx] = {
            "name": self.carddef_template_name_var.get(),
            "qfmt": self.carddef_qfmt_text.get("1.0", "end-1c"),
            "afmt": self.carddef_afmt_text.get("1.0", "end-1c"),
        }

    def _select_carddef_template(self, idx: int):
        self._save_current_template_widgets_to_memory()
        self._carddef_current_template_idx = idx
        t = self._carddef_templates[idx]
        self.carddef_template_name_var.set(t.get("name", ""))
        self.carddef_qfmt_text.delete("1.0", "end")
        self.carddef_qfmt_text.insert("1.0", t.get("qfmt", ""))
        self.carddef_afmt_text.delete("1.0", "end")
        self.carddef_afmt_text.insert("1.0", t.get("afmt", ""))

    def on_carddef_template_selected(self, event=None):
        idx = self.carddef_template_combo.current()
        if idx < 0:
            return
        self._select_carddef_template(idx)

    def on_carddef_template_add_clicked(self):
        self._save_current_template_widgets_to_memory()
        self._carddef_templates.append(
            {"name": f"テンプレート{len(self._carddef_templates) + 1}", "qfmt": "", "afmt": ""}
        )
        self._refresh_carddef_template_combo()
        new_idx = len(self._carddef_templates) - 1
        self.carddef_template_combo.current(new_idx)
        self._select_carddef_template(new_idx)

    def on_carddef_template_remove_clicked(self):
        idx = self._carddef_current_template_idx
        if idx is None or not self._carddef_templates:
            return
        if len(self._carddef_templates) <= 1:
            messagebox.showwarning("エラー", "テンプレートは最低1つ必要です。")
            return
        del self._carddef_templates[idx]
        self._carddef_current_template_idx = None  # 削除直後は古いindexを保存させない
        self._refresh_carddef_template_combo()
        new_idx = min(idx, len(self._carddef_templates) - 1)
        self.carddef_template_combo.current(new_idx)
        self._select_carddef_template(new_idx)

    def _generate_new_ids(self):
        """genankiのmodel_id/deck_id用に、現在時刻(ミリ秒)を元にした一意な
        整数IDを2つ生成する(model_id, deck_id)。"""
        base = int(time.time() * 1000)
        return base, base + 1

    def on_carddef_new_clicked(self):
        key = simpledialog.askstring(
            "新規カード定義",
            "内部識別子(キー)を入力してください。\n"
            "既存のタブと連携させたい場合は、そのタブが使っているキー名と"
            "一致させてください(例: 単語タブなら word)。",
            parent=self.settings_dialog,
        )
        if not key:
            return
        key = key.strip()
        if not key:
            return
        if card_defs.get_def(key):
            messagebox.showwarning("エラー", f"キー「{key}」は既に存在します。")
            return
        model_id, deck_id = self._generate_new_ids()
        new_def = {
            "key": key,
            "label": key,
            "notetype_name": key,
            "model_id": model_id,
            "deck_id": deck_id,
            "deck_name": "",
            "dedup_key": "",
            "editable": True,
            "fields": [],
            "templates": [{"name": "カード 1", "qfmt": "", "afmt": ""}],
            "css": "",
        }
        self._load_carddef_into_form(new_def)
        messagebox.showinfo(
            "新規作成",
            "フォームに入力して「保存」を押すと、カード定義一覧に追加されます。",
        )

    def on_carddef_delete_clicked(self):
        key = self.carddef_key_var.get().strip()
        if not key:
            messagebox.showinfo("該当なし", "削除する定義を一覧から選択してください。")
            return
        if not messagebox.askyesno(
            "確認",
            f"カード定義「{key}」を削除します。よろしいですか？(この操作は取り消せません)",
        ):
            return
        card_defs.delete_def(key)
        self.refresh_carddef_listbox()
        self._clear_carddef_form()
        self.log(f"カード定義「{key}」を削除しました。")

    def _ask_pick_from_list(self, title: str, options: list):
        """optionsから1つ選ばせる簡易モーダルダイアログ。選ばれなければNone。"""
        win = tk.Toplevel(self.settings_dialog)
        win.title(title)
        win.geometry("360x280")
        win.transient(self.settings_dialog)
        win.grab_set()
        ttk.Label(win, text=title, wraplength=340, justify="left").pack(
            padx=10, pady=(10, 4), anchor="w"
        )
        listbox = tk.Listbox(win, exportselection=False)
        for opt in options:
            listbox.insert("end", opt)
        listbox.pack(fill="both", expand=True, padx=10, pady=(0, 8))
        listbox.selection_set(0)

        result = {"value": None}

        def on_ok():
            sel = listbox.curselection()
            if sel:
                result["value"] = options[sel[0]]
            win.destroy()

        btn_row = ttk.Frame(win)
        btn_row.pack(fill="x", padx=10, pady=(0, 10))
        ttk.Button(btn_row, text="OK", command=on_ok).pack(side="right")
        ttk.Button(btn_row, text="キャンセル", command=win.destroy).pack(side="right", padx=(0, 6))

        win.wait_window()
        return result["value"]

    def on_carddef_import_apkg_clicked(self):
        """apkgを読み込み、含まれるノートタイプ(実際にノートがあるもののみ)から
        フィールド名・カードテンプレート・CSS・デッキ名を自動抽出してフォームに
        反映する(片桐が今回「単語」ノートタイプを確認した際に手動で行った作業を
        GUIから直接できるようにしたもの)。"""
        path = filedialog.askopenfilename(
            title="apkgファイルを選択(カード定義の読み込み元)",
            filetypes=[("Anki Package", "*.apkg")],
        )
        if not path:
            return
        try:
            work_col_path = os.path.join(
                os.environ.get("TEMP", tempfile.gettempdir()), "_anki_tts_gui_carddef_inspect.anki2"
            )
            col = tts_core.load_collection(path, work_col_path)
            candidates = []
            for nt in col.models.all_names_and_ids():
                model = col.models.get(nt.id)
                note_ids = col.find_notes(f'note:"{nt.name}"')
                if not note_ids:
                    continue
                candidates.append((nt.name, model, note_ids))

            if not candidates:
                col.close()
                messagebox.showwarning(
                    "該当なし", "このapkgにはノートが含まれるノートタイプがありませんでした。"
                )
                return

            if len(candidates) == 1:
                chosen_name, chosen_model, chosen_note_ids = candidates[0]
            else:
                chosen_name = self._ask_pick_from_list(
                    "複数のノートタイプが見つかりました。読み込むものを選んでください。",
                    [name for name, _, _ in candidates],
                )
                if not chosen_name:
                    col.close()
                    return
                chosen_model, chosen_note_ids = next(
                    (m, nids) for name, m, nids in candidates if name == chosen_name
                )

            deck_name = ""
            n = col.get_note(chosen_note_ids[0])
            card_ids = n.card_ids()
            if card_ids:
                c = col.get_card(card_ids[0])
                deck_name = col.decks.get(c.did)["name"]
            col.close()

            key_default = re.sub(r"[^0-9A-Za-z]+", "_", chosen_name).strip("_").lower() or "new"
            key = simpledialog.askstring(
                "内部識別子(キー)",
                f"「{chosen_name}」を、このソフト内でどのキー名で扱いますか？\n"
                "既存のタブと連携させたい場合は、そのタブが使っているキー名と"
                "一致させてください(例: 単語タブなら word)。",
                initialvalue=key_default,
                parent=self.settings_dialog,
            )
            if not key:
                return
            key = key.strip()

            existing = card_defs.get_def(key)
            existing_item_keys = (
                {f["anki_name"]: f["item_key"] for f in existing["fields"]} if existing else {}
            )

            def _default_item_key(name):
                if name in existing_item_keys:
                    return existing_item_keys[name]
                return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()

            model_id, deck_id = self._generate_new_ids()
            new_def = {
                "key": key,
                "label": existing["label"] if existing else chosen_name,
                "notetype_name": chosen_name,
                "model_id": chosen_model["id"],
                "deck_id": existing["deck_id"] if existing else deck_id,
                "deck_name": deck_name or (existing["deck_name"] if existing else ""),
                "dedup_key": existing["dedup_key"] if existing else "",
                "editable": existing.get("editable", True) if existing else True,
                "fields": [
                    {"anki_name": f["name"], "item_key": _default_item_key(f["name"])}
                    for f in chosen_model["flds"]
                ],
                "templates": [
                    {"name": t["name"], "qfmt": t["qfmt"], "afmt": t["afmt"]}
                    for t in chosen_model["tmpls"]
                ],
                "css": chosen_model["css"],
            }
            self._load_carddef_into_form(new_def)
            self.log(f"apkgから「{chosen_name}」のノートタイプ定義を読み込みました(キー: {key})。")
            messagebox.showinfo(
                "読み込み完了",
                f"「{chosen_name}」を読み込みました。\n"
                "フィールド一覧の「= 内部項目名」の部分は、AIが生成するデータの"
                "キー名と一致させる必要があるため、必要に応じて編集してから"
                "「保存」を押してください。",
            )
        except Exception as e:  # noqa: BLE001
            self.log(f"apkgからのカード定義読み込みに失敗しました: {e}")
            messagebox.showerror("エラー", f"apkgからのカード定義読み込みに失敗しました:\n{e}")

    def on_carddef_save_clicked(self):
        key = self.carddef_key_var.get().strip()
        if not key:
            messagebox.showwarning(
                "入力不足",
                "キー(内部識別子)が設定されていません。「新規作成」または"
                "「apkgから読み込む」から始めてください。",
            )
            return
        if not self._carddef_current_editable:
            # Saveボタンは既に無効化してあるが、念のための二重チェック
            # (このカードタイプは参照専用で、編集しても出力には反映されない)。
            messagebox.showwarning(
                "参照専用", f"「{key}」は参照専用のカードタイプのため保存できません。"
            )
            return

        self._save_current_template_widgets_to_memory()

        fields = []
        for line in self.carddef_fields_text.get("1.0", "end").splitlines():
            line = line.strip()
            if not line:
                continue
            if "=" not in line:
                messagebox.showerror(
                    "入力エラー",
                    "フィールド一覧の書式が不正です"
                    "(「Ankiフィールド名 = 内部項目名」の形式で入力してください):\n"
                    f"{line}",
                )
                return
            anki_name, item_key = line.split("=", 1)
            fields.append({"anki_name": anki_name.strip(), "item_key": item_key.strip()})
        if not fields:
            messagebox.showerror("入力エラー", "フィールドを1つ以上入力してください。")
            return
        if not self._carddef_templates:
            messagebox.showerror("入力エラー", "テンプレートを1つ以上作成してください。")
            return

        new_def = {
            "key": key,
            "label": self.carddef_label_var.get().strip() or key,
            "notetype_name": self.carddef_notetype_var.get().strip(),
            "model_id": self._carddef_model_id or self._generate_new_ids()[0],
            "deck_id": self._carddef_deck_id or self._generate_new_ids()[1],
            "deck_name": self.carddef_deckname_var.get().strip(),
            "dedup_key": self.carddef_dedupkey_var.get().strip(),
            "editable": True,
            "fields": fields,
            "templates": self._carddef_templates,
            "css": self.carddef_css_text.get("1.0", "end-1c"),
        }
        card_defs.upsert_def(new_def)
        self.refresh_carddef_listbox()
        self.log(f"カード定義「{key}」を保存しました。")
        messagebox.showinfo("保存しました", f"カード定義「{key}」を保存しました。")

    # --- 音声に合わせたAPIキー(2026-10-05追加) ------------------------------
    # Gemini TTS の音声("gemini:<モデル>:<音声>"、tts_core.parse_gemini_voice)は
    # Cloud TTS ではなく Gemini API で合成するため、Gemini のAPIキーを使う。
    def _tts_api_key(self, voice: str = None) -> str:
        voice = self.voice_var.get().strip() if voice is None else voice
        if tts_core.parse_gemini_voice(voice):
            return self.gemini_api_key_var.get().strip()
        return self.api_key_var.get().strip()

    def _tts_key_missing_message(self, voice: str = None) -> str:
        """必要なキーが無ければ説明を返す(あれば空文字)。"""
        voice = self.voice_var.get().strip() if voice is None else voice
        if self._tts_api_key(voice):
            return ""
        if tts_core.parse_gemini_voice(voice):
            return "Gemini TTS の音声を使うには、⚙設定「Gemini API」タブでAPIキーを入力してください。"
        return "先にGoogle Cloud APIキーを入力してください。"

    def _voice_lang_mismatch(self, voice_name: str, lang: str) -> bool:
        """音声名が言語コードで始まっていないか(Gemini TTS の音声は言語を自動判定
        するので対象外)。"""
        if tts_core.parse_gemini_voice(voice_name):
            return False
        return not voice_name.lower().startswith(lang.lower() + "-")

    def on_auto_gain_clicked(self):
        """0dBFS(音割れ)を超えない範囲でできるだけ音量が大きくなるよう、
        音量ゲインを自動計算してself.volume_gain_db_varにセットする
        (`tts_core.find_safe_volume_gain_db`)。実際にGoogle Cloud TTSへの
        テスト合成を複数回行うため、API呼び出しが必要(数秒かかることがある)。"""
        voice = self.voice_var.get().strip()
        lang = self.lang_var.get().strip()
        if not voice:
            messagebox.showwarning("入力不足", "音声名(voice)を選択してください。")
            return
        missing = self._tts_key_missing_message(voice)
        if missing:
            messagebox.showwarning("入力不足", missing)
            return

        api_key = self._tts_api_key(voice)
        gap_seconds = self._sentence_gap_seconds()

        self.auto_gain_btn.configure(state="disabled")
        self.test_play_status_label.configure(text="音量を自動調整中...")

        def worker():
            try:
                gain_db = tts_core.find_safe_volume_gain_db(voice, lang, api_key, gap_seconds)
                self.log(f"音量ゲインを自動調整しました: {self._format_gain_db(gain_db)}")

                def apply():
                    self.volume_gain_db_var.set(gain_db)
                    self.auto_gain_btn.configure(state="normal")
                    self.test_play_status_label.configure(
                        text=f"自動調整完了: {self._format_gain_db(gain_db)}"
                    )

                self.after(0, apply)
            except Exception as e:  # noqa: BLE001
                self.log(f"音量の自動調整に失敗しました: {e}")

                def on_error():
                    self.auto_gain_btn.configure(state="normal")
                    self.test_play_status_label.configure(text=f"エラー: {e}")

                self.after(0, on_error)

        threading.Thread(target=worker, daemon=True).start()

    def _sentence_gap_seconds(self) -> float:
        """「文と文の間隔」の値。欄が空・数字でないときは既定の0.5秒(2026-10-26)。

        DoubleVar.get() は欄が空だと TclError を投げる。以前はそのまま呼んでいたため、
        欄を消しただけで設定が保存されず(終了時の保存が失敗する)、④も分かりにくい
        エラーで止まっていた。
        """
        try:
            return max(0.0, float(self.sentence_gap_var.get()))
        except (tk.TclError, ValueError):
            return 0.5

    # --- テスト再生(⚙設定「TTS」タブ、2026-07-27追加) ---------------------
    @staticmethod
    def _format_gain_db(value: float) -> str:
        return f"{value:+.1f} dB"

    def _on_volume_gain_display_changed(self, *_args):
        label = getattr(self, "volume_gain_value_label", None)
        if label is not None:
            label.configure(text=self._format_gain_db(self.volume_gain_db_var.get()))

    def on_test_play_clicked(self):
        """設定中の音声・言語・文間隔・音量ゲインで短い2文サンプルを合成し、
        再生しながら波形(振幅の推移を事前計算したもの)を経過時間に合わせて
        アニメーション表示する。再生自体は標準ライブラリのwinsoundを使う
        (アプリ内で再生開始時刻を把握できる必要があるため、他のプレビュー
        機能で使っているos.startfileでの外部プレイヤー起動には出来ない)。"""
        if not WINSOUND_AVAILABLE:
            return
        voice = self.voice_var.get().strip()
        lang = self.lang_var.get().strip()
        if not voice:
            messagebox.showwarning("入力不足", "音声名(voice)を選択してください。")
            return
        missing = self._tts_key_missing_message(voice)
        if missing:
            messagebox.showwarning("入力不足", missing)
            return

        api_key = self._tts_api_key(voice)
        gap_seconds = self._sentence_gap_seconds()
        volume_gain_db = self.volume_gain_db_var.get()

        self._stop_test_waveform_animation()
        try:
            winsound.PlaySound(None, winsound.SND_PURGE)
        except Exception:  # noqa: BLE001
            pass
        self._draw_test_waveform([], played_ratio=0.0, clipped=False)
        self.test_play_btn.configure(state="disabled")
        self.test_play_status_label.configure(text="生成中...")

        def worker():
            try:
                wav_bytes = tts_core.synthesize_test_sample_wav(
                    voice, lang, api_key, gap_seconds, volume_gain_db
                )
                tmp_path = os.path.join(tempfile.gettempdir(), "anki_tts_test_sample.wav")
                with open(tmp_path, "wb") as f:
                    f.write(wav_bytes)
                waveform = tts_core.compute_waveform_minmax(wav_bytes)
                clipped = tts_core.is_clipped(wav_bytes)
                duration = tts_core.wav_duration_seconds(wav_bytes)
                self.after(
                    0, lambda: self._start_test_playback(tmp_path, waveform, duration, clipped)
                )
            except Exception as e:  # noqa: BLE001
                self.log(f"テスト再生用の音声生成に失敗しました: {e}")
                self.after(0, lambda: self._finish_test_playback_ui(error=str(e)))

        threading.Thread(target=worker, daemon=True).start()

    def _start_test_playback(self, wav_path: str, waveform: list, duration: float, clipped: bool):
        self.test_play_status_label.configure(
            text="再生中... ⚠ 0dBを超えています(音割れの可能性)" if clipped else "再生中..."
        )
        try:
            winsound.PlaySound(wav_path, winsound.SND_FILENAME | winsound.SND_ASYNC)
        except Exception as e:  # noqa: BLE001
            self.log(f"テスト音声の再生に失敗しました: {e}")
            self._finish_test_playback_ui(error=str(e))
            return
        self._test_playback_start = time.monotonic()
        self._test_playback_waveform = waveform
        self._test_playback_duration = max(duration, 0.05)
        self._test_playback_clipped = clipped
        self._animate_test_waveform()

    def _animate_test_waveform(self):
        elapsed = time.monotonic() - self._test_playback_start
        ratio = min(1.0, elapsed / self._test_playback_duration)
        self._draw_test_waveform(
            self._test_playback_waveform, played_ratio=ratio, clipped=self._test_playback_clipped
        )
        if ratio >= 1.0:
            self._finish_test_playback_ui(clipped=self._test_playback_clipped)
            return
        self._test_waveform_after_id = self.after(40, self._animate_test_waveform)

    def _stop_test_waveform_animation(self):
        after_id = getattr(self, "_test_waveform_after_id", None)
        if after_id is not None:
            try:
                self.after_cancel(after_id)
            except Exception:  # noqa: BLE001
                pass
            self._test_waveform_after_id = None

    def _finish_test_playback_ui(self, error=None, clipped=False):
        self._stop_test_waveform_animation()
        self.test_play_btn.configure(state="normal")
        if error:
            self.test_play_status_label.configure(text=f"エラー: {error}")
        elif clipped:
            self.test_play_status_label.configure(text="再生完了 ⚠ 0dBを超えています(音割れの可能性)")
        else:
            self.test_play_status_label.configure(text="再生完了")

    def _draw_test_waveform(self, waveform: list, played_ratio: float, clipped: bool = False):
        """事前計算した波形データ(waveform、各バケットの[最小値,最大値]を
        -1.0〜+1.0で持つ)を、Canvasの中心線(0点)を挟んで上下に振れる形で
        描画する(2026-07-27、以前の棒グラフ表示から一般的な音声波形
        ビューアと同じ見た目に変更)。played_ratioより手前をアクセントカラー
        にすることで、再生位置が左から右へ動く波形として見える(リアルタイム
        の音声解析は行わない、事前計算データ+経過時間の組み合わせによる
        可視化)。clipped=Trueの場合は警告色で描画し、0dBを超えたことを
        視覚的にも示す。"""
        canvas = getattr(self, "test_waveform_canvas", None)
        if canvas is None:
            return
        canvas.delete("all")
        if not waveform:
            return
        w = int(canvas["width"])
        h = int(canvas["height"])
        center_y = h / 2
        n = len(waveform)
        bar_w = w / n
        played_bars = int(n * played_ratio)
        unplayed_color = "#666666" if self.theme_var.get() == "dark" else "#cccccc"
        played_color = "#d9534f" if clipped else "#5c85cf"

        canvas.create_line(0, center_y, w, center_y, fill=unplayed_color)

        for i, (mn, mx) in enumerate(waveform):
            x0 = i * bar_w + 1
            x1 = (i + 1) * bar_w - 1
            y0 = center_y - mx * (h / 2 - 2)
            y1 = center_y - mn * (h / 2 - 2)
            if y1 - y0 < 1:
                y0 -= 0.5
                y1 += 0.5
            color = played_color if i < played_bars else unplayed_color
            canvas.create_rectangle(x0, y0, x1, y1, fill=color, outline="")

    # --- イベントハンドラ -------------------------------------------------
    def log(self, message: str):
        self.log_text.configure(state="normal")
        self.log_text.insert("end", message + "\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def on_browse_apkg(self):
        path = filedialog.askopenfilename(
            title="apkgファイルを選択", filetypes=[("Anki Package", "*.apkg")]
        )
        if not path:
            return
        self._set_apkg_path(path)
        self._snapshot_tab_output_state("apkg_import")

    def on_drop_apkg(self, event):
        paths = self.tk.splitlist(event.data)
        if not paths:
            return
        path = paths[0]
        if not path.lower().endswith(".apkg"):
            messagebox.showwarning("ファイル形式エラー", ".apkg ファイルをドロップしてください。")
            return
        self._set_apkg_path(path)
        self._snapshot_tab_output_state("apkg_import")

    def _set_apkg_path(self, path: str):
        self._current_row_map = None  # 手動で別のapkgに切り替えたら、メモリ上のrow_mapは破棄する
        # 単語/習熟用ストックの「出力済みマーク待ち」も、別のapkgに切り替えたら
        # 破棄する(呼び出し元がストック出力の場合は、このメソッドの直後に
        # 自分で改めてセットし直す)。
        self._pending_word_stock_items = None
        self._pending_shuujuku_stock_items = None
        self._pending_grammar_multi_stock_items = None
        self.apkg_path.set(path)
        # 既定の出力先: 入力apkgが各タブの「まとめてノート一覧に出力」で
        # 生成した作業用デッキ(pending_decks/配下)の場合は、内部作業用
        # フォルダに最終成果物を書かないよう output/ 側に出す(2026-07-28修正)。
        # apkgインポートタブで手動選択した外部apkgの場合は、従来通り元の
        # ファイルの隣に出す(片桐が置き場所を把握しているため)。
        if tab_notes_state.is_pending_deck_path(path):
            default_out = tab_notes_state.output_path_for(
                os.path.splitext(os.path.basename(path))[0]
            )
        else:
            default_out = os.path.splitext(path)[0] + "_tts追加.apkg"
        self.output_path.set(default_out)

        default_row_map = os.path.splitext(path)[0] + ".row_map.json"
        if os.path.exists(default_row_map):
            self.row_map_path.set(default_row_map)
            self.log(f"row_map.jsonを自動検出しました: {default_row_map}")
        else:
            self.row_map_path.set("")

        self.load_fields(path)

    def on_browse_output(self):
        path = filedialog.asksaveasfilename(
            title="出力先を指定", defaultextension=".apkg", filetypes=[("Anki Package", "*.apkg")]
        )
        if path:
            self.output_path.set(path)

    def on_browse_row_map(self):
        path = filedialog.askopenfilename(
            title="row_map.jsonを選択", filetypes=[("JSON", "*.json")]
        )
        if path:
            self.row_map_path.set(path)
            self._snapshot_tab_output_state("apkg_import")

    def on_fetch_from_sheet_clicked(self):
        spreadsheet_id = self.sheets_spreadsheet_id_var.get().strip()
        sheet_name = self.sheets_sheet_name_var.get().strip()
        credentials_path = os.environ.get("SHEETS_WRITER_CREDENTIALS", "")

        if not spreadsheet_id or not sheet_name:
            messagebox.showwarning("入力不足", "スプレッドシートIDとシート(タブ)名を入力してください。")
            return
        if not credentials_path:
            messagebox.showwarning(
                "認証情報未設定",
                "環境変数 SHEETS_WRITER_CREDENTIALS が設定されていません。\n"
                "サービスアカウントのJSONキーのパスを設定してください。",
            )
            return

        self.fetch_sheet_btn.configure(state="disabled", text="読み込み中...")

        def worker():
            try:
                self.log("スプレッドシートから「Anki出力済み」が空の行を読み込み中...")
                rows = sheets_reader.fetch_pending_rows(spreadsheet_id, sheet_name, credentials_path)
                self.log(f"未出力の行: {len(rows)} 件")

                before_exclude = len(rows)
                rows = daily_pending_exclusions.filter_out_excluded(rows)
                if before_exclude != len(rows):
                    self.log(
                        f"(このソフト内で出力対象から除外設定した行が"
                        f"{before_exclude - len(rows)} 件あるため、対象から除外しました)"
                    )
                if not rows:
                    messagebox.showinfo(
                        "該当なし", "「Anki出力済み」列が空の行が見つかりませんでした。"
                    )
                    return

                # cards.due(新規カードの位置)は出力のたびに続き番号を採番する
                # (2026-08-20追加。due_counter.pyの項を参照)。
                daily_start_num = due_counter.get_next_due("daily")
                deck, row_map = deck_builder.build_deck_and_row_map(
                    rows, start_num=daily_start_num
                )
                excluded = len(rows) - len(row_map)
                if excluded:
                    self.log(
                        f"(カテゴリ「誤りなし」・ID重複などの理由で {excluded} 件は"
                        "デッキから除外されました)"
                    )

                temp_path = tab_notes_state.pending_deck_path("daily")
                deck_builder.write_deck_to_apkg(deck, temp_path)
                self.log(f"デッキを生成しました: {temp_path} ({len(row_map)} ノート)")

                self.log(
                    f"新規カードの位置は {daily_start_num} から採番しました"
                    f"(次回は {daily_start_num + len(row_map)} から。⚙設定の「新規カードの位置」タブで変更できます)。"
                )
                self._set_apkg_path(temp_path)
                self._current_row_map = row_map
                # ④のTTS生成・apkg出力が成功した時点で、この件数分だけ
                # 開始番号を進める(mark_exportedと同じ2段階設計)。
                self._pending_daily_due_advance = (temp_path, len(row_map))
                self.sheets_update_var.set(True)
                self._snapshot_tab_output_state("daily")
                self.log("生成したデッキを①以降に読み込みました。②③を確認して生成を実行してください(TTS設定は⚙から確認できます)。")

                self._generate_shuujuku_candidates_from_rows(rows, row_map)
            except Exception as e:  # noqa: BLE001
                self.log(
                    f"スプレッドシートからの読み込みに失敗しました"
                    f"(使用した認証情報パス: {credentials_path!r}): {e}"
                )
                messagebox.showerror("エラー", f"スプレッドシートからの読み込みに失敗しました:\n{e}")
            finally:
                self.fetch_sheet_btn.configure(state="normal", text=self.fetch_sheet_btn_label)

        self._start_worker(
            worker,
            lambda: self.fetch_sheet_btn.configure(state="normal", text=self.fetch_sheet_btn_label),
            "シートの読み込み",
        )

    def on_daily_correct_clicked(self):
        """英文を直接入力してAIに添削・採点させ、「添削結果」シートに新規行
        として追記する(Googleフォーム→Apps Script経由の行と同じ形式)。

        **2026-07-27変更**: 以前は追記後の②以降(シートから読み込んでデッキ
        生成)を自動連鎖させず、片桐が改めて「シートから未出力行を読み込んで
        デッキ生成」ボタンを押す設計だった(Sheets APIの反映タイミングとの
        競合を避けるため)。しかし「Googleフォームはもう使わずこちらを
        メインで使う」運用に切り替えたところ、AI添削のたびに毎回そのボタンを
        別途押す必要がある動線の分かりにくさ(確認導線が上下バラバラになる)
        が問題になったため、追記が成功したら自動的に
        on_fetch_from_sheet_clicked を呼ぶよう変更した。Sheets APIの
        values.append/batchUpdateは基本的に読み取り直後から反映される
        (結果整合ではない)ため、通常は問題なく直後のfetch_pending_rowsに
        反映される想定。"""
        text = self.daily_input_text.get("1.0", "end").strip()
        if not text:
            messagebox.showwarning("入力不足", "添削する英文を入力してください。")
            return
        api_key = self.gemini_api_key_var.get().strip()
        if not api_key:
            messagebox.showwarning("入力不足", "Gemini APIキーを入力してください(⚙設定)。")
            return
        model = self.gemini_model_var.get().strip()
        spreadsheet_id = self.sheets_spreadsheet_id_var.get().strip()
        sheet_name = self.sheets_sheet_name_var.get().strip()
        credentials_path = os.environ.get("SHEETS_WRITER_CREDENTIALS", "")

        if not spreadsheet_id or not sheet_name:
            messagebox.showwarning(
                "入力不足", "スプレッドシートIDとシート(タブ)名を⚙設定の「スプレッドシート」タブで入力してください。"
            )
            return
        if not credentials_path:
            messagebox.showwarning(
                "認証情報未設定",
                "環境変数 SHEETS_WRITER_CREDENTIALS が設定されていません。\n"
                "サービスアカウントのJSONキーのパスを設定してください。",
            )
            return

        self.daily_correct_btn.configure(state="disabled", text="添削中...")

        def worker():
            try:
                self.log(f"AIによる英文添削を実行中({len(text)}文字)...")
                corrections = gemini_client.correct_english_text(text, api_key, model)
                self.log(f"添削結果: {len(corrections)} 件")

                before_consolidate = len(corrections)
                corrections = gemini_client.consolidate_no_error_corrections(corrections)
                if len(corrections) != before_consolidate:
                    self.log(
                        f"(誤りなしの文が複数あったため、シートには1行に要約して追加します: "
                        f"{before_consolidate}件 → {len(corrections)}件)"
                    )

                new_ids = sheets_writer.append_correction_rows(
                    spreadsheet_id, sheet_name, corrections, credentials_path, log=self.log
                )
                self.log(
                    f"「添削結果」シートに {len(new_ids)} 行追加しました。"
                    "続けてシートから未出力行を読み込み、デッキを生成します..."
                )
                # 追加した内容をすぐ確認できるよう、下の一覧も更新する。
                self.after(0, self.refresh_daily_pending_view)

                def finish():
                    self.daily_input_text.delete("1.0", "end")
                    # 2026-07-27〜、ここで手動での「シートから読み込む」待ちに
                    # せず、そのまま②のデッキ生成まで自動で連鎖させる
                    # (on_fetch_from_sheet_clicked自体が未出力行を全件読み込む
                    # ので、今回追加した分もまとめて拾われる)。
                    self.on_fetch_from_sheet_clicked()

                self.after(0, finish)
            except (gemini_client.GeminiClientError, sheets_writer.SheetsWriterError) as e:
                self.log(f"AI添削・シート追加に失敗しました: {e}")
                self.after(
                    0,
                    lambda: messagebox.showerror("エラー", f"AI添削・シート追加に失敗しました:\n{e}"),
                )
            finally:
                self.after(
                    0,
                    lambda: self.daily_correct_btn.configure(
                        state="normal", text=self.daily_correct_btn_label
                    ),
                )

        self._start_worker(
            worker,
            lambda: self.daily_correct_btn.configure(state="normal", text=self.daily_correct_btn_label),
            "添削",
        )

    # 「誤りなし」行のハイライト色(2026-07-28追加)。この行はprocess_sheet_rows()
    # の仕様でデッキ生成から永久に除外される(誤りが無いので出題しようがない)ため、
    # 一覧を更新しても消えない。重複警告(DUPLICATE_HIGHLIGHT_BG、琥珀色)とは
    # 意味が異なる(問題ではなく仕様)ため、あえて別の色(青緑系)にしてある。
    NO_ERROR_HIGHLIGHT_BG = "#2f6f6f"
    NO_ERROR_HIGHLIGHT_FG = "#ffffff"

    def refresh_daily_pending_view(self):
        """「添削結果」シートの未出力行(sheets_reader.fetch_pending_rows)を
        一覧表示する(2026-07-27追加)。単語/AIに質問の「生成した内容をすぐ
        確認したい」ニーズと同じ理由だが、DailyConversationの場合は候補の
        実体がローカルのストックファイルではなく「添削結果」シート自体
        (Anki出力済み列が空の行)なので、ローカルへ複製せずシートから
        都度読み直す(片桐が再起動しても、シート側にAnki出力済み列がある限り
        自然に一覧へ復元される)。ネットワークアクセスが要るため、
        「更新」ボタンまたは直接入力の追加成功時にのみ呼ばれる
        (起動時に自動実行はしない)。取得した行のうち
        daily_pending_exclusions.jsonに除外登録済みのもの(重複行を
        「選択項目を削除」で間引いた結果)はここで除いてから表示する。"""
        spreadsheet_id = self.sheets_spreadsheet_id_var.get().strip()
        sheet_name = self.sheets_sheet_name_var.get().strip()
        credentials_path = os.environ.get("SHEETS_WRITER_CREDENTIALS", "")

        if not spreadsheet_id or not sheet_name:
            messagebox.showwarning(
                "入力不足", "スプレッドシートIDとシート(タブ)名を⚙設定の「スプレッドシート」タブで入力してください。"
            )
            return
        if not credentials_path:
            messagebox.showwarning(
                "認証情報未設定",
                "環境変数 SHEETS_WRITER_CREDENTIALS が設定されていません。\n"
                "サービスアカウントのJSONキーのパスを設定してください。",
            )
            return

        self.daily_pending_count_label.configure(text="取得中...")

        def worker():
            try:
                rows = sheets_reader.fetch_pending_rows(spreadsheet_id, sheet_name, credentials_path)
                rows = daily_pending_exclusions.filter_out_excluded(rows)
                self._daily_pending_rows_cache = rows

                def finish():
                    self.daily_pending_listbox.delete(0, "end")
                    for i, row in enumerate(rows):
                        original = (row.get("original") or "").strip().replace("\n", " ")
                        corrected = (row.get("corrected") or "").strip().replace("\n", " ")
                        is_no_error = row.get("category") == "誤りなし"
                        prefix = "⚠ [誤りなし] " if is_no_error else ""
                        self.daily_pending_listbox.insert(
                            "end", f"{prefix}{original[:30]} → {corrected[:30]}"
                        )
                        if is_no_error:
                            self.daily_pending_listbox.itemconfig(
                                i, {"bg": self.NO_ERROR_HIGHLIGHT_BG, "fg": self.NO_ERROR_HIGHLIGHT_FG}
                            )
                    self.daily_pending_count_label.configure(text=f"未出力: {len(rows)} 件")

                self.after(0, finish)
            except Exception as e:  # noqa: BLE001
                self.log(f"シート上の未出力行の取得に失敗しました: {e}")
                self.after(
                    0, lambda: self.daily_pending_count_label.configure(text="(取得に失敗しました)")
                )

        threading.Thread(target=worker, daemon=True).start()

    def on_daily_pending_item_selected(self, event=None):
        """一覧で選択した行の内容を、右のプレビューペインに表示する。"""
        selection = self.daily_pending_listbox.curselection()
        if not selection:
            return
        idx = selection[0]
        rows = getattr(self, "_daily_pending_rows_cache", [])
        if idx >= len(rows):
            return
        self._render_daily_row_preview(rows[idx])

    def on_delete_selected_daily_pending_item_clicked(self):
        """一覧で選択した行を、以後「未出力行」として扱わないようローカルに
        除外登録する(2026-07-27追加)。「添削結果」シート自体は
        sheets_reader.py(読み取り専用)/sheets_writer.py(「Anki出力済み」列
        書き込みと新規行追記のみが責務)のどちらからも直接削除できないため、
        除外したい行のIDをdaily_pending_exclusions.jsonにローカル保存し、
        以後このソフト内の一覧表示・②のデッキ生成の両方でその行を対象外に
        する(シート自体は一切変更しない)。主にGoogleフォーム経由・直接入力
        経由で同内容が重複してシートに追加された場合の間引き用途。"""
        selection = self.daily_pending_listbox.curselection()
        if not selection:
            messagebox.showinfo("未選択", "除外する行を一覧から選択してください。")
            return
        idx = selection[0]
        rows = getattr(self, "_daily_pending_rows_cache", [])
        if idx >= len(rows):
            return
        row = rows[idx]
        original = (row.get("original") or "").strip().replace("\n", " ")
        if not messagebox.askyesno(
            "確認",
            f"「{original[:40]}」をこのソフト内で出力対象から除外します。\n"
            "スプレッドシート自体は変更されません"
            "(このソフト内の一覧表示・デッキ生成の対象から外れるだけです)。\n"
            "よろしいですか？",
        ):
            return
        daily_pending_exclusions.add_excluded_id(row.get("id"))
        self.log(f"「シート上の未出力行」から除外しました(ローカルのみ、シートは未変更): {original[:40]}")
        del rows[idx]
        self._daily_pending_rows_cache = rows
        self.daily_pending_listbox.delete(idx)
        self.daily_pending_count_label.configure(text=f"未出力: {len(rows)} 件")

    def _render_daily_row_preview(self, row: dict):
        """sheets_reader.fetch_pending_rows()の1行分(dict)を右のプレビュー
        ペインに表示する。単語/習熟用の_render_*_fields_to_paneと同じ
        構成(フィールド名+値を並べるだけ)。"""
        pv = self.preview_text
        pv.configure(state="normal")
        pv.delete("1.0", "end")

        def field(name, text):
            pv.insert("end", name, "fieldname")
            pv.insert("end", "\n")
            if text:
                pv.insert("end", str(text) + "\n")
            else:
                pv.insert("end", "(空欄)\n", "empty")

        field("原文", row.get("original"))
        field("添削後", row.get("corrected"))
        field("解説", row.get("explanation"))
        field("カテゴリ", row.get("category"))

        similar_en = row.get("similar_en_list") or []
        similar_ja = row.get("similar_ja_list") or []
        similar_lines = []
        for i, en in enumerate(similar_en):
            ja = similar_ja[i] if i < len(similar_ja) else ""
            similar_lines.append(en + (f"\n  └ {ja}" if ja else ""))
        field("類似表現", "\n".join(similar_lines))

        scores = []
        if row.get("grammar_score") is not None:
            scores.append(f"文法 {row['grammar_score']}")
        if row.get("naturalness_score") is not None:
            scores.append(f"自然さ {row['naturalness_score']}")
        if row.get("comprehensibility_score") is not None:
            scores.append(f"伝わりやすさ {row['comprehensibility_score']}")
        field("スコア", " / ".join(scores))
        field("スコア解説", row.get("score_comment"))
        pv.configure(state="disabled")
        # 「🔍 カードをプレビュー」対応(2026-07-28追加): 単語/習熟用/Grammar Multi
        # ストックと同じく、この一覧の選択も右プレビュー経由でカードプレビュー
        # できるようにする(on_open_card_in_browserの"daily"分岐がbuild_deck()と
        # 同じフィールド組み立てロジックを再現してレンダリングする)。
        self._preview_source = {"kind": "daily", "row": row}

    def _generate_shuujuku_candidates_from_rows(self, rows: list, row_map: dict):
        """DailyConversationの読み込み(on_fetch_from_sheet_clicked)後に、
        実際にデッキへ採用された行(row_mapに含まれる行)ごとにGemini APIを
        自動で呼び、習熟用ストックへ候補を追加する(2026-07-24時点でユーザーが
        「自動・毎回」を選択したための仕様)。APIキー未設定なら黙ってスキップする。"""
        api_key = self.gemini_api_key_var.get().strip()
        if not api_key:
            self.log(
                "(Gemini APIキーが未設定のため、習熟用候補の自動生成はスキップしました)"
            )
            return

        model = self.gemini_model_var.get().strip()
        used_ids = set(row_map.values())
        target_rows = [r for r in rows if r.get("id") in used_ids]
        if not target_rows:
            # ここで無言でreturnすると、デッキ生成後にストックが増えない理由が
            # 全く分からなくなる(2026-07-27にユーザーから報告された挙動)。
            # process_sheet_rows()が「誤りなし」カテゴリ・ID重複の行をデッキから
            # 除外する仕様(build_grammar_dailyconv_v1_final.py参照)のため、
            # 取得した行が全てそれに該当すると習熟用候補も0件になる。
            self.log(
                "習熟用候補の生成対象は0件でした"
                "(取得した行はすべて「誤りなし」またはID重複などの理由で"
                "デッキから除外されたため、習熟用候補も生成されません)。"
            )
            return

        # 既に候補を作った行(ストックに未出力・出力済みのどちらかで残っている行)は
        # AIへ送り直さない(2026-10-26)。以前は読み込むたびに、シート上でまだ
        # 未出力のすべての行を送り直していた(Web版は追記した行だけを送っている)。
        known = shuujuku_stock.known_source_keys()
        fresh_rows = [r for r in target_rows if f"dailyconv:{r.get('id', '')}" not in known]
        if len(fresh_rows) < len(target_rows):
            self.log(
                f"習熟用候補: {len(target_rows) - len(fresh_rows)} 件は作成済みのため飛ばします。"
            )
        target_rows = fresh_rows
        if not target_rows:
            return

        # 2026-08-06、1行ずつN回呼ぶ方式からまとめて呼ぶ方式に変更した
        # (無料枠の上限はリクエスト数で数えられるため。gemini_client.pyの
        #  「まとめて生成(バッチ)」の項を参照)。
        self.log(f"習熟用候補をAIで生成中(対象 {len(target_rows)} 件、まとめて生成)...")
        items = []
        failed = 0
        try:
            generated = gemini_client.generate_shuujuku_items_from_rows(
                target_rows, api_key, model
            )
        except gemini_client.GeminiClientError as e:
            # バッチ全体が失敗した場合(APIキー不正・上限到達・応答が壊れている等)。
            # 個別の行に切り分けられないので、まとめて失敗として扱う。
            self.log(f"習熟用候補の生成に失敗しました: {e}")
            messagebox.showwarning(
                "習熟用候補の生成", f"習熟用候補の生成に失敗しました。\n\n{e}"
            )
            return

        batch_error = getattr(generated, "batch_error", "")
        if batch_error:
            self.log(f"途中で止まりました(それまでに生成できた分は追加します): {batch_error}")
        for i, (row, item) in enumerate(zip(target_rows, generated), start=1):
            if item is None:
                failed += 1
                self.log(
                    f"  行{i}/{len(target_rows)}(id={row.get('id')}): "
                    + ("生成できませんでした" if batch_error
                       else "AIの応答にこの行が含まれていませんでした")
                )
                continue
            items.append(item)

        added = shuujuku_stock.add_pending_items(items)
        self.log(f"習熟用ストックに {added} 件追加しました(生成成功 {len(items)}/{len(target_rows)} 件)。")
        self.refresh_shuujuku_stock_view()
        if added:
            # 2026-07-27〜、重複していても常にストックへ追加する仕様に変更した
            # ため(以前は黙ってスキップしており「生成成功なのに増えない」という
            # 分かりにくい状態を招いていた)、重複があれば一覧の⚠表示を見るよう
            # 案内する。
            dup_indices = shuujuku_stock.find_duplicate_pending_indices()
            dup_note = (
                f"\n(うち重複の可能性がある項目が{len(dup_indices)}件あります。"
                "一覧の⚠表示を確認し、不要なら「選択項目を削除」で間引いてください)"
                if dup_indices else ""
            )
            messagebox.showinfo(
                "習熟用ストックに追加",
                f"習熟用ストックに {added} 件追加しました。\n"
                f"「習熟用(音読)」タブで確認できます。{dup_note}",
            )
        elif failed == len(target_rows):
            # 全件Gemini呼び出し失敗はログだけだと見落としやすいため、ログを
            # 見ていなくても気付けるようポップアップでも知らせる。
            messagebox.showwarning(
                "習熟用候補の生成に失敗",
                f"対象 {len(target_rows)} 件すべてでAIによる習熟用候補の生成に"
                "失敗しました。\n詳細はログを確認してください。",
            )

    # --- 入力元タブの切り替え(固定ヘッダーのボタン) -----------------------
    def _switch_source_tab(self, key: str):
        previous_key = self.source_tab_var.get()
        self.source_tab_var.set(key)
        for k, frame in self._source_tab_frames.items():
            if k == key:
                frame.pack(fill="x")
            else:
                frame.pack_forget()
        for k, btn in self._source_tab_buttons.items():
            btn.configure(style="Accent.TButton" if (k == key and SV_TTK_AVAILABLE) else "TButton")
        if key == "bulk":
            # 他のタブでストックを増減した後に開かれることが多いので、
            # 表示のたびに数え直す(2026-08-20追加)。
            self.refresh_bulk_view()
        self._update_bulk_tts_hint()
        # タブごとに「最後に出力したノート一覧」を復元する(2026-07-28追加)。
        # __init__からの初回呼び出し(previous_key == keyになる)では②の
        # ウィジェットがまだ存在しないため呼ばない。
        if key != previous_key and hasattr(self, "notetype_combo"):
            self._restore_tab_output_state(key)

    def _snapshot_tab_output_state(self, tab_key: str):
        """現在ロード中のapkg・row_map・ストック出力済みマーク待ち情報を、
        tab_keyが最後に出力した内容としてスナップショットする
        (_restore_tab_output_stateの対)。各タブの「まとめてノート一覧に
        出力」ハンドラの最後、およびrun_generate成功後(状態がクリアされる
        ため)に呼ぶ。

        daily/shuujuku/word/ai_askの4タブ(tab_notes_state.PERSISTED_TAB_KEYS)
        については、tab_notes_state.jsonにもこのスナップショットを書き込み、
        アプリを再起動してもノート一覧の内容が失われないようにする
        (2026-07-28追加)。apkgインポートタブはこの永続化の対象外
        (外部の.apkgを都度手動で読み込む使い方のため)。"""
        entry = {
            "apkg_path": self.apkg_path.get(),
            "output_path": self.output_path.get(),
            "row_map_path": self.row_map_path.get(),
            "current_row_map": dict(self._current_row_map) if self._current_row_map else None,
            "pending_word_stock_items": self._pending_word_stock_items,
            "pending_shuujuku_stock_items": self._pending_shuujuku_stock_items,
            "pending_grammar_multi_stock_items": self._pending_grammar_multi_stock_items,
            "pending_daily_due_advance": self._pending_daily_due_advance,
        }
        self._tab_output_state[tab_key] = entry
        if tab_key in tab_notes_state.PERSISTED_TAB_KEYS:
            try:
                tab_notes_state.save_tab_state(tab_key, entry)
            except OSError as e:
                self.log(f"ノート一覧の保存に失敗しました(この操作自体は継続します): {e}")

    def _restore_tab_output_state(self, tab_key: str):
        """_switch_source_tabから呼ばれる。tab_keyについて過去に
        _snapshot_tab_output_stateが記録済みならその内容(apkg・row_map・
        ストックの出力済みマーク待ち状態)を復元し、まだ何も出力していない
        タブならノート一覧を空にする(前のタブの内容が残ったまま混乱する
        のを防ぐため、2026-07-28追加)。"""
        state = self._tab_output_state.get(tab_key)
        if state is None:
            self._clear_notes_pane_for_empty_tab()
            return
        # 記録されたapkgが実在しない場合は、未出力タブと同じ扱いにする
        # (2026-07-28修正)。このフォルダはGoogle Drive同期下にあり、
        # pending_decks/内のapkgが同期の都合で一時的に消えることがある。
        # 存在確認をしないままload_fields()を呼ぶと、起動直後に
        # 「読み込みエラー」ダイアログが出てしまっていた。
        apkg_path = state.get("apkg_path") or ""
        if not os.path.exists(apkg_path):
            self.log(
                f"「{self._source_tab_labels.get(tab_key, tab_key)}」タブの前回のノート一覧"
                f"({apkg_path}) が見つからないため、未出力の状態に戻しました。"
            )
            self._clear_tab_output_state(tab_key)
            return
        self.apkg_path.set(state["apkg_path"])
        self.output_path.set(state["output_path"])
        self.row_map_path.set(state["row_map_path"])
        self._current_row_map = (
            dict(state["current_row_map"]) if state["current_row_map"] else None
        )
        self._pending_word_stock_items = state["pending_word_stock_items"]
        self._pending_shuujuku_stock_items = state["pending_shuujuku_stock_items"]
        self._pending_grammar_multi_stock_items = state["pending_grammar_multi_stock_items"]
        # 2026-08-20に追加したキーなので、それ以前に保存された
        # tab_notes_state.jsonにはまだ入っていない(直接添字だとKeyErrorで
        # 起動できなくなるため.get()で読む)。
        self._pending_daily_due_advance = state.get("pending_daily_due_advance")
        self.load_fields(state["apkg_path"])

    def _clear_notes_pane_for_empty_tab(self):
        """このタブではまだノート一覧を出力していない場合の表示(2026-07-28追加)。
        _set_apkg_pathを経由しない(row_map.json自動検出等、apkg選択時特有の
        副作用を起こしたくないため、必要な状態リセットだけをここで行う)。"""
        self._current_row_map = None
        self._pending_word_stock_items = None
        self._pending_shuujuku_stock_items = None
        self._pending_grammar_multi_stock_items = None
        self.apkg_path.set("")
        self.output_path.set("")
        self.row_map_path.set("")
        self.notetype_fields = {}
        self.notetype_notes = {}
        self.notetype_total_counts = {}
        self.notetype_styling = {}
        self.notetype_combo["values"] = []
        self.notetype_var.set("")
        self.on_notetype_selected()

    def _clear_tab_output_state(self, tab_key: str):
        """④のTTS音声生成が完了したノート一覧を「出力済み」として消す
        (2026-07-28追加。「ノート一覧に入っているものをTTSで出力したら、
        その一覧から消える」という運用のため)。tab_keyの記憶(メモリ上の
        _tab_output_state、および対象タブならtab_notes_state.jsonと
        pending_decks/内のapkg)を削除する。

        画面上のノート一覧を実際に空にするのは、tab_keyが今まさに表示中の
        タブである場合だけにする(2026-07-28修正)。TTS生成中に片桐が別タブへ
        切り替えていた場合、そのタブの表示内容まで消してしまわないため。"""
        self._tab_output_state.pop(tab_key, None)
        if tab_key in tab_notes_state.PERSISTED_TAB_KEYS:
            try:
                tab_notes_state.clear_tab_state(tab_key)
            except OSError as e:
                self.log(f"ノート一覧の永続化データの削除に失敗しました: {e}")
        if tab_key == self.source_tab_var.get():
            self._clear_notes_pane_for_empty_tab()

    # --- 習熟用(音読)タブ -------------------------------------------------
    # 重複候補のハイライト色(2026-07-27追加)。ライト/ダーク両テーマで
    # 視認できるよう、あえてテーマに連動しない固定の警告色(琥珀色)にしている。
    DUPLICATE_HIGHLIGHT_BG = "#e0a030"
    DUPLICATE_HIGHLIGHT_FG = "#000000"

    def refresh_shuujuku_stock_view(self):
        pending = shuujuku_stock.get_pending()
        dup_indices = shuujuku_stock.find_duplicate_pending_indices()
        self.shuujuku_count_label.configure(text=f"現在のストック: {len(pending)} 件")
        self.shuujuku_listbox.delete(0, "end")
        for i, item in enumerate(pending):
            label = item.get("pattern") or "(pattern未設定)"
            source = item.get("source_label") or ""
            prefix = "⚠ [重複] " if i in dup_indices else ""
            self.shuujuku_listbox.insert("end", f"{prefix}{label}  {source}")
            if i in dup_indices:
                self.shuujuku_listbox.itemconfig(
                    i, {"bg": self.DUPLICATE_HIGHLIGHT_BG, "fg": self.DUPLICATE_HIGHLIGHT_FG}
                )

        # タブボタンにストック件数のバッジを表示する
        base_label = self._source_tab_labels["shuujuku"]
        badge_label = f"{base_label} ({len(pending)})" if pending else base_label
        self._source_tab_buttons["shuujuku"].configure(text=badge_label)

    # --- 「AIに質問」タブ(2026-07-27〜: Grammar Multi専用ストックに変更) ---
    # 以前はshuujuku_stock.json(習熟用/ATSU方式)へ追加し、source_key[0]=="chat"
    # で絞り込んで表示する「見た目だけのフィルタ」方式だったが、「習熟用タブに
    # 飛ぶ内容と同じでダブっている」との指摘を受け、grammar_multi_stock.json
    # という完全に独立したストックに変更した(以後、一覧はこのストックの
    # 全件をそのまま表示すればよく、部分集合の絞り込みは不要)。
    def refresh_ai_ask_stock_view(self):
        pending = grammar_multi_stock.get_pending()
        dup_indices = grammar_multi_stock.find_duplicate_pending_indices()

        self.ai_ask_count_label.configure(text=f"生成済み: {len(pending)} 件")
        self.ai_ask_listbox.delete(0, "end")
        for i, item in enumerate(pending):
            pattern = item.get("pattern") or "(形式未設定)"
            question = (item.get("question") or "").strip().replace("\n", " ")
            prefix = "⚠ [重複] " if i in dup_indices else ""
            self.ai_ask_listbox.insert("end", f"{prefix}[{pattern}] {question[:40]}")
            if i in dup_indices:
                self.ai_ask_listbox.itemconfig(
                    i, {"bg": self.DUPLICATE_HIGHLIGHT_BG, "fg": self.DUPLICATE_HIGHLIGHT_FG}
                )

        base_label = self._source_tab_labels["ai_ask"]
        badge_label = f"{base_label} ({len(pending)})" if pending else base_label
        self._source_tab_buttons["ai_ask"].configure(text=badge_label)

    def _clear_preview_pane(self):
        """右のプレビューペインを空にする(2026-07-28追加。ストック一覧で
        複数選択された場合、どれか1件だけを代表表示すると誤解を招くため、
        何も表示しない仕様にする際に使う)。"""
        pv = self.preview_text
        pv.configure(state="normal")
        pv.delete("1.0", "end")
        pv.configure(state="disabled")
        self._preview_source = None

    def on_ai_ask_item_selected(self, event=None):
        """一覧で選択した候補(Grammar Multiの1ノート分)の内容を、
        右のプレビューペインに表示する。複数選択時は何も表示しない
        (2026-07-28変更。一覧の複数選択に対応したため)。"""
        selection = self.ai_ask_listbox.curselection()
        if not selection:
            return
        if len(selection) > 1:
            self._clear_preview_pane()
            return
        idx = selection[0]
        pending = grammar_multi_stock.get_pending()
        if idx >= len(pending):
            return
        self._show_grammar_multi_item_preview(pending[idx])

    def on_delete_selected_ai_ask_item_clicked(self):
        """一覧で選択中の項目を削除する(出力済みにはせず、単純に
        grammar_multi_stockのpendingから取り除くだけ)。2026-07-28に複数選択
        (Listboxのselectmode="extended")に対応し、複数件まとめて削除できる
        ようにした。remove_pending_atはインデックス指定で削除するため、
        削除のたびに後続のインデックスがずれないよう、選択インデックスの
        大きい方から順に処理する。"""
        selection = self.ai_ask_listbox.curselection()
        if not selection:
            messagebox.showinfo("未選択", "削除する項目を一覧から選択してください。")
            return
        pending = grammar_multi_stock.get_pending()
        indices = [i for i in selection if i < len(pending)]
        if not indices:
            return
        if len(indices) == 1:
            item = pending[indices[0]]
            confirm_msg = (
                f"「[{item.get('pattern') or '(形式未設定)'}] "
                f"{(item.get('question') or '')[:30]}」をストックから削除します。よろしいですか？"
            )
        else:
            confirm_msg = f"選択した {len(indices)} 件をストックから削除します。よろしいですか？"
        if not messagebox.askyesno("確認", confirm_msg):
            return
        for idx in sorted(indices, reverse=True):
            grammar_multi_stock.remove_pending_at(idx)
        self.log(f"Grammar Multiストックから {len(indices)} 件を削除しました。")
        self.refresh_ai_ask_stock_view()

    def on_export_grammar_multi_stock_clicked(self):
        """「AIに質問」タブのストックをまとめてGrammar Multiデッキとして
        出力する(単語/習熟用タブの「まとめて出力」と同じ2段階の設計:
        ④のapkg出力が実際に成功するまでmark_exportedを呼ばない)。"""
        if not GRAMMAR_MULTI_AVAILABLE:
            messagebox.showerror(
                "エラー",
                "grammar_multi_builder.py / build_grammar_multi_v1_updated.py が"
                "見つからないか、genankiがインストールされていません。",
            )
            return
        pending = grammar_multi_stock.get_pending()
        if not pending:
            messagebox.showinfo("該当なし", "ストックは空です。")
            return
        if not messagebox.askyesno(
            "確認", f"ストック {len(pending)} 件をまとめてGrammar Multiデッキとして出力します。よろしいですか？"
        ):
            return
        try:
            # cards.due(新規カードの位置)は出力のたびに続き番号を採番する。
            # 以前は毎回0から振り直していたため、別バッチのカードとAnki側で
            # 位置が衝突し、1つの質問から作った3問がまとまって出題されない
            # 状態になっていた(2026-08-20。due_counter.pyの項を参照)。
            start_num = due_counter.get_next_due("grammar_multi")
            deck = grammar_multi_builder.build_deck(pending, start_num=start_num)
            temp_path = tab_notes_state.pending_deck_path("ai_ask")
            deck.write_to_file(temp_path)
            self.log(f"Grammar Multiデッキを生成しました: {temp_path} ({len(pending)} ノート)")
            self.log(
                f"新規カードの位置は {start_num} から採番しました"
                f"(次回は {start_num + len(pending)} から。⚙設定の「新規カードの位置」タブで変更できます)。"
            )
            self._set_apkg_path(temp_path)
            # ここではまだmark_exportedを呼ばない。④のTTS生成・apkg出力が
            # 実際に成功した時点(run_generate)でまとめて出力済みにする
            # (単語/習熟用タブと同じ理由・同じ設計)。
            self._pending_grammar_multi_stock_items = (temp_path, pending)
            self.sheets_update_var.set(False)  # Grammar Multiはスプレッドシート書き戻し対象外
            self._snapshot_tab_output_state("ai_ask")
            self.log("生成したデッキを①以降に読み込みました。②③を確認して生成を実行してください(TTS設定は⚙から確認できます)。"
                      "④の生成が完了するまで、この候補はストックに残ります。")
        except Exception as e:  # noqa: BLE001
            self.log(f"Grammar Multiデッキの生成に失敗しました: {e}")
            messagebox.showerror("エラー", f"Grammar Multiデッキの生成に失敗しました:\n{e}")

    def _show_grammar_multi_item_preview(self, item: dict):
        pv = self.preview_text
        pv.configure(state="normal")
        pv.delete("1.0", "end")
        self._render_grammar_multi_fields_to_pane(item)
        pv.configure(state="disabled")
        self._preview_source = {"kind": "grammar_multi", "item": item}

    def _render_grammar_multi_fields_to_pane(self, item: dict):
        """Pattern/Question/Choices/Answer/Example/ExampleJA/Why/WhyNotの
        各フィールドを右のプレビューペインに書き込む(単語タブの
        _render_word_fields_to_paneと同じ構成)。Choices/WhyNot/Exampleは
        gemini_client側で既にHTML化済みのため、タグを除いた素のテキストで
        簡易表示する。"""
        pv = self.preview_text
        tag_re = re.compile(r"<[^>]+>")

        def field(name, html_text):
            pv.insert("end", name, "fieldname")
            pv.insert("end", "\n")
            plain = tag_re.sub(" ", html_text or "").strip()
            if plain:
                pv.insert("end", plain + "\n")
            else:
                pv.insert("end", "(空欄)\n", "empty")

        field("Pattern", item.get("pattern"))
        field("Question", item.get("question"))
        field("Choices", item.get("choices"))
        field("Answer", item.get("answer"))
        field("Example", item.get("example"))
        field("ExampleJA", item.get("example_ja"))
        field("Why", item.get("why"))
        field("WhyNot", item.get("whynot"))

    def on_shuujuku_item_selected(self, event=None):
        """ストック一覧で選択した候補の内容を、右のプレビューペインに表示する。
        複数選択時は何も表示しない(2026-07-28変更)。"""
        selection = self.shuujuku_listbox.curselection()
        if not selection:
            return
        if len(selection) > 1:
            self._clear_preview_pane()
            return
        pending = shuujuku_stock.get_pending()
        idx = selection[0]
        if idx >= len(pending):
            return
        self._show_shuujuku_item_preview(pending[idx])

    def _show_shuujuku_item_preview(self, item: dict):
        pv = self.preview_text
        pv.configure(state="normal")
        pv.delete("1.0", "end")
        self._render_shuujuku_fields_to_pane(item)
        pv.configure(state="disabled")
        self._preview_source = {"kind": "shuujuku", "item": item}

    def _render_shuujuku_fields_to_pane(self, parsed: dict):
        """Pattern/Meaning/Examples/Explanation/Sourceの構造化データを右の
        プレビューペインに書き込む。ストック中のitem dict、
        tts_core.parse_shuujuku_content_html()の戻り値(旧v1ノートの解析結果)、
        どちらの形式でも可(キー名を揃えてある)。呼び出し側で
        configure(state="normal")/削除・configure(state="disabled")を行うこと。"""
        pv = self.preview_text

        def field(name, text):
            pv.insert("end", name, "fieldname")
            pv.insert("end", "\n")
            if text:
                pv.insert("end", str(text) + "\n")
            else:
                pv.insert("end", "(空欄)\n", "empty")

        field("Pattern", parsed.get("pattern"))
        field("Meaning", parsed.get("meaning"))

        pv.insert("end", "Examples", "fieldname")
        pv.insert("end", "\n")
        examples = parsed.get("examples") or []
        if examples:
            for ex in examples:
                en, jp = ex[0], ex[1]
                pv.insert("end", f"{en}\n  {jp}\n")
        else:
            pv.insert("end", "(空欄)\n", "empty")

        field("Explanation", parsed.get("expl"))
        field("Source", parsed.get("source_label"))

    def on_clear_shuujuku_stock_clicked(self):
        pending = shuujuku_stock.get_pending()
        if not pending:
            messagebox.showinfo("該当なし", "ストックは空です。")
            return
        if not messagebox.askyesno(
            "確認",
            f"ストック {len(pending)} 件をすべて破棄します(出力済みにはなりません)。\n"
            "よろしいですか？(この操作は取り消せません)",
        ):
            return
        count = shuujuku_stock.clear_pending()
        self.log(f"習熟用ストックを {count} 件破棄しました。")
        self.refresh_shuujuku_stock_view()

    def on_delete_selected_shuujuku_item_clicked(self):
        """ストック一覧で選択中の項目を削除する(2026-07-27追加、2026-07-28に
        複数選択対応)。重複していても常に追加する仕様に変更したため、
        不要な重複(⚠表示)を片桐が見て判断し手動で間引けるようにするための
        ボタン。出力済みにはせず、単純にpendingから取り除くだけ
        (shuujuku_stock.remove_pending_at)。複数選択時は、削除のたびに
        後続のインデックスがずれないよう、選択インデックスの大きい方から
        順に処理する。"""
        selection = self.shuujuku_listbox.curselection()
        if not selection:
            messagebox.showinfo("未選択", "削除する項目をストック一覧から選択してください。")
            return
        pending = shuujuku_stock.get_pending()
        indices = [i for i in selection if i < len(pending)]
        if not indices:
            return
        if len(indices) == 1:
            item = pending[indices[0]]
            label = item.get("pattern") or "(pattern未設定)"
            confirm_msg = f"「{label}」をストックから削除します。よろしいですか？"
        else:
            confirm_msg = f"選択した {len(indices)} 件をストックから削除します。よろしいですか？"
        if not messagebox.askyesno("確認", confirm_msg):
            return
        for idx in sorted(indices, reverse=True):
            shuujuku_stock.remove_pending_at(idx)
        self.log(f"習熟用ストックから {len(indices)} 件を削除しました。")
        self.refresh_shuujuku_stock_view()

    def on_export_shuujuku_stock_clicked(self):
        if not SHUUJUKU_AVAILABLE:
            messagebox.showerror(
                "エラー",
                "build_shuujuku_v1.py が見つからないか、genankiがインストールされていません。",
            )
            return
        pending = shuujuku_stock.get_pending()
        if not pending:
            messagebox.showinfo("該当なし", "ストックは空です。")
            return
        if not messagebox.askyesno(
            "確認", f"ストック {len(pending)} 件をまとめて習熟用デッキとして出力します。よろしいですか？"
        ):
            return
        try:
            # Numフィールド(ソートフィールド)は、出力するたびに001から採番し
            # 直すとAnki側の既存ノートと番号が重複してしまうため、続き番号を
            # 使う(2026-07-28追加。shuujuku_stock.get_next_num()の項を参照)。
            start_num = shuujuku_stock.get_next_num()
            deck = build_shuujuku_v1.build_deck(pending, start_num=start_num)
            temp_path = tab_notes_state.pending_deck_path("shuujuku")
            deck.write_to_file(temp_path)
            self.log(f"習熟用デッキを生成しました: {temp_path} ({len(pending)} ノート)")
            self._set_apkg_path(temp_path)
            # ここではまだmark_exportedを呼ばない。④のTTS生成・apkg出力が
            # 実際に成功した時点(run_generate)でまとめて出力済みにする。
            # apkg_pathも一緒に記録し、run_generate側で完全一致を確認する
            # (詳細は__init__のコメント参照)。
            self._pending_shuujuku_stock_items = (temp_path, pending)
            self.sheets_update_var.set(False)  # 習熟用はスプレッドシート書き戻し対象外
            self._snapshot_tab_output_state("shuujuku")
            self.log("生成したデッキを①以降に読み込みました。②③を確認して生成を実行してください(TTS設定は⚙から確認できます)。"
                      "④の生成が完了するまで、この候補はストックに残ります。")
        except Exception as e:  # noqa: BLE001
            self.log(f"習熟用デッキの生成に失敗しました: {e}")
            messagebox.showerror("エラー", f"習熟用デッキの生成に失敗しました:\n{e}")

    # --- 単語タブ(2026-07-27追加) ------------------------------------
    # 「習熟用(音読)」とは無関係の独立機能。ここで生成したitemは必ず
    # word_stock.py側だけで扱い、shuujuku_stock.pyには一切渡さないこと。
    def refresh_word_stock_view(self):
        pending = word_stock.get_pending()
        dup_indices = word_stock.find_duplicate_pending_indices()
        self.word_count_label.configure(text=f"現在のストック: {len(pending)} 件")
        self.word_listbox.delete(0, "end")
        for i, item in enumerate(pending):
            label = item.get("word") or "(単語未設定)"
            meaning = item.get("meaning") or ""
            prefix = "⚠ [重複] " if i in dup_indices else ""
            self.word_listbox.insert("end", f"{prefix}{label}  {meaning}")
            if i in dup_indices:
                self.word_listbox.itemconfig(
                    i, {"bg": self.DUPLICATE_HIGHLIGHT_BG, "fg": self.DUPLICATE_HIGHLIGHT_FG}
                )

        base_label = self._source_tab_labels["word"]
        badge_label = f"{base_label} ({len(pending)})" if pending else base_label
        self._source_tab_buttons["word"].configure(text=badge_label)

    def on_word_item_selected(self, event=None):
        """ストック一覧で選択した候補の内容を、右のプレビューペインに表示する。
        複数選択時は何も表示しない(2026-07-28変更)。"""
        selection = self.word_listbox.curselection()
        if not selection:
            return
        if len(selection) > 1:
            self._clear_preview_pane()
            return
        pending = word_stock.get_pending()
        idx = selection[0]
        if idx >= len(pending):
            return
        self._show_word_item_preview(pending[idx])

    def _show_word_item_preview(self, item: dict):
        pv = self.preview_text
        pv.configure(state="normal")
        pv.delete("1.0", "end")
        self._render_word_fields_to_pane(item)
        pv.configure(state="disabled")
        self._preview_source = {"kind": "word", "item": item}

    def _render_word_fields_to_pane(self, item: dict):
        """Word/Reading/POS/Meaning/Example/ExampleJA/ExampleBlank/Noteの
        各フィールドを右のプレビューペインに書き込む。「Vocab (単語 v1)」の
        実フィールドがそのまま独立した値として存在するため、習熟用のような
        HTMLからの逆抽出(parse_shuujuku_content_html相当)は不要。"""
        pv = self.preview_text

        def field(name, text):
            pv.insert("end", name, "fieldname")
            pv.insert("end", "\n")
            if text:
                pv.insert("end", str(text) + "\n")
            else:
                pv.insert("end", "(空欄)\n", "empty")

        field("Word", item.get("word"))
        field("Reading", item.get("reading"))
        field("POS", item.get("pos"))
        field("Meaning", item.get("meaning"))
        field("Example", item.get("example"))
        field("ExampleJA", item.get("example_ja"))
        field("ExampleBlank", item.get("example_blank"))
        field("Note", item.get("note"))

    def on_clear_word_stock_clicked(self):
        pending = word_stock.get_pending()
        if not pending:
            messagebox.showinfo("該当なし", "ストックは空です。")
            return
        if not messagebox.askyesno(
            "確認",
            f"ストック {len(pending)} 件をすべて破棄します(出力済みにはなりません)。\n"
            "よろしいですか？(この操作は取り消せません)",
        ):
            return
        count = word_stock.clear_pending()
        self.log(f"単語ストックを {count} 件破棄しました。")
        self.refresh_word_stock_view()

    def on_delete_selected_word_item_clicked(self):
        """ストック一覧で選択中の項目を削除する(2026-07-27追加、2026-07-28に
        複数選択対応)。重複していても常に追加する仕様に変更したため、
        不要な重複(⚠表示)を片桐が見て判断し手動で間引けるようにするための
        ボタン。出力済みにはせず、単純にpendingから取り除くだけ
        (word_stock.remove_pending_at)。複数選択時は、削除のたびに後続の
        インデックスがずれないよう、選択インデックスの大きい方から順に
        処理する。"""
        selection = self.word_listbox.curselection()
        if not selection:
            messagebox.showinfo("未選択", "削除する項目をストック一覧から選択してください。")
            return
        pending = word_stock.get_pending()
        indices = [i for i in selection if i < len(pending)]
        if not indices:
            return
        if len(indices) == 1:
            item = pending[indices[0]]
            label = item.get("word") or "(単語未設定)"
            confirm_msg = f"「{label}」をストックから削除します。よろしいですか？"
        else:
            confirm_msg = f"選択した {len(indices)} 件をストックから削除します。よろしいですか？"
        if not messagebox.askyesno("確認", confirm_msg):
            return
        for idx in sorted(indices, reverse=True):
            word_stock.remove_pending_at(idx)
        self.log(f"単語ストックから {len(indices)} 件を削除しました。")
        self.refresh_word_stock_view()

    def _word_deck_name_for_hint(self) -> str:
        card_def = card_defs.get_def("word")
        return card_def["deck_name"] if card_def else "不明"

    def on_export_word_stock_clicked(self):
        if not card_def_builder.GENANKI_AVAILABLE:
            messagebox.showerror("エラー", "genanki がインストールされていません。")
            return
        card_def = card_defs.get_def("word")
        if not card_def:
            messagebox.showerror(
                "エラー",
                "「単語」のカード定義が見つかりません。⚙設定の「カード定義」タブで作成してください。",
            )
            return
        pending = word_stock.get_pending()
        if not pending:
            messagebox.showinfo("該当なし", "ストックは空です。")
            return
        if not messagebox.askyesno(
            "確認", f"ストック {len(pending)} 件をまとめて単語カードとして出力します。よろしいですか？"
        ):
            return
        try:
            # cards.due(新規カードの位置)は出力のたびに続き番号を採番する
            # (以前はdue未指定でgenankiの既定値0が全ノートに入っていた。
            # 2026-08-20。due_counter.pyの項を参照)。
            start_num = due_counter.get_next_due("word")
            deck = card_def_builder.build_deck_from_def(card_def, pending, start_num=start_num)
            temp_path = tab_notes_state.pending_deck_path("word")
            deck.write_to_file(temp_path)
            self.log(f"単語デッキを生成しました: {temp_path} ({len(pending)} ノート)")
            self.log(
                f"新規カードの位置は {start_num} から採番しました"
                f"(次回は {start_num + len(pending)} から。⚙設定の「新規カードの位置」タブで変更できます)。"
            )
            self._set_apkg_path(temp_path)
            # ここではまだmark_exportedを呼ばない。④のTTS生成・apkg出力が
            # 実際に成功した時点(run_generate)でまとめて出力済みにする
            # (2026-07-27。骨組みのデッキを作った段階でストックから消すと、
            # ②③④を完了しないまま再起動した場合に「出力できたのか」が
            # 分からなくなってしまうため)。apkg_pathも一緒に記録し、
            # run_generate側で完全一致を確認する(詳細は__init__のコメント参照)。
            self._pending_word_stock_items = (temp_path, pending)
            self.sheets_update_var.set(False)  # 単語はスプレッドシート書き戻し対象外
            self._snapshot_tab_output_state("word")
            self.log("生成したデッキを①以降に読み込みました。②③を確認して生成を実行してください(TTS設定は⚙から確認できます)。"
                      "④の生成が完了するまで、この候補はストックに残ります。")
        except Exception as e:  # noqa: BLE001
            self.log(f"単語デッキの生成に失敗しました: {e}")
            messagebox.showerror("エラー", f"単語デッキの生成に失敗しました:\n{e}")

    # --- 一括出力タブ(2026-08-20追加) --------------------------------------
    # 各タブの「まとめてノート一覧に出力」を1回で済ませるためのタブ。
    # 集める対象は「まだ出力していない候補」から「重複としてハイライトされて
    # いるもの」を除いたもの。**重複クラスタは片方だけ残すのではなく、
    # 丸ごと対象外にする**(どちらを残すべきかはこのソフトには判断できず、
    # 勝手に選ぶと意図しない方が出力されるため。各タブの一覧で琥珀色に
    # ハイライトされているものと完全に同じ集合なので、片桐がそのタブで
    # 削除して整理してから一括出力すればよい)。件数は下の要約に出す。
    #
    # DailyConversationだけは候補の実体がローカルのストックではなく
    # スプレッドシートなので、読み込みに失敗した場合はそこだけ飛ばして
    # 残りを出力する(全部が道連れにならないように)。

    @staticmethod
    def _pending_excluding_duplicates(stock_module) -> tuple:
        """(出力対象のitemリスト, 重複として除外した件数) を返す。"""
        pending = stock_module.get_pending()
        dup_indices = stock_module.find_duplicate_pending_indices()
        items = [item for i, item in enumerate(pending) if i not in dup_indices]
        return items, len(pending) - len(items)

    def refresh_bulk_view(self):
        """「一括出力」タブの要約を作り直す。スプレッドシートは読みに行かない
        (ネットワークアクセスは「まとめて出力」を押したときだけにする)。"""
        if not hasattr(self, "bulk_summary_label"):
            return
        lines = []
        total = 0
        skipped = 0
        for label, module in (
            ("習熟用(音読)", shuujuku_stock),
            ("AIに質問", grammar_multi_stock),
            ("単語", word_stock),
        ):
            items, dup = self._pending_excluding_duplicates(module)
            total += len(items)
            skipped += dup
            suffix = f" (重複 {dup} 件は対象外)" if dup else ""
            lines.append(f"・{label}: {len(items)} 件{suffix}")
        if self.bulk_include_daily_var.get():
            lines.append("・DailyConversation: 出力時にシートを読み込みます")
        else:
            lines.append("・DailyConversation: 含めません")
        head = f"出力対象(ストック分): 合計 {total} 件"
        if skipped:
            head += f" / 重複として除外: {skipped} 件"
        self.bulk_summary_label.configure(text=head + "\n" + "\n".join(lines))

    def _collect_daily_deck_for_bulk(self):
        """DailyConversationの未出力行からデッキを作る。
        戻り値: (deck, row_map)。設定が足りない・読めない場合は (None, None)。"""
        spreadsheet_id = self.sheets_spreadsheet_id_var.get().strip()
        sheet_name = self.sheets_sheet_name_var.get().strip()
        credentials_path = os.environ.get("SHEETS_WRITER_CREDENTIALS", "")
        if not spreadsheet_id or not sheet_name or not credentials_path:
            self.log(
                "(DailyConversationは飛ばしました: スプレッドシートID・シート名・"
                "認証情報(SHEETS_WRITER_CREDENTIALS)のいずれかが未設定です)"
            )
            return None, None
        if not DAILY_BUILDER_AVAILABLE:
            self.log("(DailyConversationは飛ばしました: デッキ生成モジュールが読み込めません)")
            return None, None
        try:
            rows = sheets_reader.fetch_pending_rows(spreadsheet_id, sheet_name, credentials_path)
            rows = daily_pending_exclusions.filter_out_excluded(rows)
            if not rows:
                self.log("(DailyConversationの未出力行はありませんでした)")
                return None, None
            start_num = due_counter.get_next_due("daily")
            deck, row_map = deck_builder.build_deck_and_row_map(rows, start_num=start_num)
            excluded = len(rows) - len(row_map)
            if excluded:
                self.log(
                    f"(DailyConversation: カテゴリ「誤りなし」・ID重複などの理由で "
                    f"{excluded} 件はデッキから除外されました)"
                )
            if not row_map:
                return None, None
            self.log(f"DailyConversation: {len(row_map)} ノート(位置は {start_num} から)")
            return deck, row_map
        except Exception as e:  # noqa: BLE001
            # ここで失敗しても他のタブぶんは出力したいので、握って先へ進む。
            self.log(f"(DailyConversationは飛ばしました: シートの読み込みに失敗しました: {e})")
            return None, None

    def on_export_all_pending_clicked(self):
        if not card_def_builder.GENANKI_AVAILABLE:
            messagebox.showerror("エラー", "genanki がインストールされていません。")
            return

        word_items, _ = self._pending_excluding_duplicates(word_stock)
        grammar_items, _ = self._pending_excluding_duplicates(grammar_multi_stock)
        shuujuku_items, _ = self._pending_excluding_duplicates(shuujuku_stock)
        include_daily = self.bulk_include_daily_var.get()
        if not (word_items or grammar_items or shuujuku_items or include_daily):
            messagebox.showinfo("該当なし", "出力できる未出力の候補がありません。")
            return

        counts = []
        if shuujuku_items:
            counts.append(f"習熟用 {len(shuujuku_items)} 件")
        if grammar_items:
            counts.append(f"AIに質問 {len(grammar_items)} 件")
        if word_items:
            counts.append(f"単語 {len(word_items)} 件")
        if include_daily:
            counts.append("DailyConversation(シートから読み込み)")
        if not messagebox.askyesno(
            "確認", "以下をまとめて1つのapkgに出力します。よろしいですか？\n\n" + "\n".join(counts)
        ):
            return

        self.bulk_export_btn.configure(state="disabled", text="出力中...")

        def worker():
            try:
                decks = []
                # 習熟用のNum(ソートフィールド)、単語/AIに質問のcards.dueは
                # いずれも「出力するたびに続き番号」なので、各タブから単独で
                # 出力したときとまったく同じ採番方法を使う。
                if shuujuku_items:
                    if not SHUUJUKU_AVAILABLE:
                        raise RuntimeError("build_shuujuku_v1.py が読み込めません。")
                    start_num = shuujuku_stock.get_next_num()
                    decks.append(build_shuujuku_v1.build_deck(shuujuku_items, start_num=start_num))
                    self.log(f"習熟用: {len(shuujuku_items)} ノート(Numは {start_num} から)")
                if grammar_items:
                    if not GRAMMAR_MULTI_AVAILABLE:
                        raise RuntimeError("grammar_multi_builder.py が読み込めません。")
                    start_num = due_counter.get_next_due("grammar_multi")
                    decks.append(grammar_multi_builder.build_deck(grammar_items, start_num=start_num))
                    self.log(f"AIに質問: {len(grammar_items)} ノート(位置は {start_num} から)")
                if word_items:
                    card_def = card_defs.get_def("word")
                    if not card_def:
                        raise RuntimeError("「単語」のカード定義が見つかりません。")
                    start_num = due_counter.get_next_due("word")
                    decks.append(
                        card_def_builder.build_deck_from_def(
                            card_def, word_items, start_num=start_num
                        )
                    )
                    self.log(f"単語: {len(word_items)} ノート(位置は {start_num} から)")

                daily_deck, row_map = (None, None)
                if include_daily:
                    daily_deck, row_map = self._collect_daily_deck_for_bulk()
                    if daily_deck is not None:
                        decks.append(daily_deck)

                if not decks:
                    messagebox.showinfo("該当なし", "出力できる未出力の候補がありませんでした。")
                    return

                temp_path = tab_notes_state.pending_deck_path("bulk")
                card_def_builder.write_decks_to_apkg(decks, temp_path)
                self.log(f"一括デッキを生成しました: {temp_path} (デッキ {len(decks)} 個)")

                # _set_apkg_pathは「出力済みマーク待ち」をいったん全部消すので、
                # この順番でセットし直すこと(各タブの出力ハンドラと同じ作法)。
                self._set_apkg_path(temp_path)
                self._pending_shuujuku_stock_items = (
                    (temp_path, shuujuku_items) if shuujuku_items else None
                )
                self._pending_grammar_multi_stock_items = (
                    (temp_path, grammar_items) if grammar_items else None
                )
                self._pending_word_stock_items = (temp_path, word_items) if word_items else None
                self._current_row_map = row_map or None
                self._pending_daily_due_advance = (
                    (temp_path, len(row_map)) if row_map else None
                )
                self.sheets_update_var.set(bool(row_map))
                self._snapshot_tab_output_state("bulk")
                self.refresh_bulk_view()
                self.log(
                    "生成したデッキを①以降に読み込みました。②③を確認して生成を実行してください。"
                    "④の生成では、このapkgに入っている全ノートタイプが順番に処理されます"
                    "(TTS対象フィールドはノートタイプごとに自動で選ばれます)。"
                )
            except Exception as e:  # noqa: BLE001
                self.log(f"一括出力に失敗しました: {e}")
                messagebox.showerror("エラー", f"一括出力に失敗しました:\n{e}")
            finally:
                self.bulk_export_btn.configure(
                    state="normal", text="未出力をまとめてノート一覧に出力"
                )

        threading.Thread(target=worker, daemon=True).start()

    @staticmethod
    def _parse_word_pairs(text: str) -> list:
        """「単語 | 文脈」形式の複数行テキストを(word, context)のタプルの
        リストにパースする。文脈は省略可(区切り文字「|」が無ければ空文字)。
        文脈は完全な英文である必要はない(句動詞・単語の組み合わせも想定)。
        空行はスキップする。"""
        pairs = []
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            if "|" in line:
                word_part, context_part = line.split("|", 1)
            else:
                word_part, context_part = line, ""
            word = word_part.strip()
            context = context_part.strip()
            if word:
                pairs.append((word, context))
        return pairs

    def on_word_generate_clicked(self):
        pairs = self._parse_word_pairs(self.word_pairs_text.get("1.0", "end"))
        if not pairs:
            messagebox.showwarning(
                "入力不足", "単語を1件以上入力してください(1行に1件、「単語 | 文脈」の形式)。"
            )
            return
        api_key = self.gemini_api_key_var.get().strip()
        if not api_key:
            messagebox.showwarning("入力不足", "Gemini APIキーを入力してください(⚙設定)。")
            return
        model = self.gemini_model_var.get().strip()

        self.word_generate_btn.configure(state="disabled")

        def worker():
            items = []
            failed = 0
            # 2026-08-06、1件ずつN回呼ぶ方式からまとめて呼ぶ方式に変更した
            # (無料枠の上限はリクエスト数で数えられるため。gemini_client.pyの
            #  「まとめて生成(バッチ)」の項を参照)。
            self.log(f"単語カードをAIで生成中(対象 {len(pairs)} 件、まとめて生成)...")
            try:
                generated = gemini_client.generate_vocab_cards_from_words(
                    pairs, api_key, model
                )
            except gemini_client.GeminiClientError as e:
                # バッチ全体が失敗した場合(APIキー不正・上限到達・応答が壊れて
                # いる等)。個別の単語に切り分けられないので、まとめて失敗と
                # して扱う(入力欄は残すので、そのまま再実行できる)。
                # `e`はexceptブロックを抜けると削除されるため、afterで後から
                # 実行されるlambdaに渡すにはここで文字列に取り出しておくこと。
                detail = str(e)
                self.log(f"単語カードの生成に失敗しました: {detail}")

                def fail():
                    self.word_generate_btn.configure(state="normal")
                    messagebox.showwarning(
                        "単語カードの生成に失敗",
                        f"単語カードの生成に失敗しました。\n\n{detail}",
                    )

                self.after(0, fail)
                return

            batch_error = getattr(generated, "batch_error", "")
            if batch_error:
                self.log(f"途中で止まりました(それまでに生成できた分は追加します): {batch_error}")
            for i, ((word, _context), item) in enumerate(zip(pairs, generated), start=1):
                if item is None:
                    failed += 1
                    self.log(
                        f"  {i}/{len(pairs)}(単語={word}): "
                        + ("生成できませんでした" if batch_error
                           else "AIの応答にこの単語が含まれていませんでした")
                    )
                    continue
                items.append(item)

            added = word_stock.add_pending_items(items)
            self.log(f"単語ストックに {added} 件追加しました(生成成功 {len(items)}/{len(pairs)} 件)。")
            # 2026-07-27〜、重複していても常にストックへ追加する仕様に変更した
            # ため(以前は黙ってスキップしており「生成成功なのに増えない」という
            # 分かりにくい状態を招いていた)、重複があれば一覧の⚠表示を見るよう
            # ログで案内する。
            dup_indices = word_stock.find_duplicate_pending_indices() if added else set()
            if dup_indices:
                self.log(
                    f"(うち重複の可能性がある項目が{len(dup_indices)}件あります。"
                    "ストック一覧の⚠表示を確認し、不要なら「選択項目を削除」で"
                    "間引いてください)"
                )

            def finish():
                self.refresh_word_stock_view()
                # 全件成功した場合だけ入力欄をクリアする(一部失敗時は、どの行が
                # 失敗したか片桐が見て判断できるよう入力内容を残しておく)。
                if added == len(pairs):
                    self.word_pairs_text.delete("1.0", "end")
                self.word_generate_btn.configure(state="normal")
                if failed == len(pairs):
                    messagebox.showwarning(
                        "単語カードの生成に失敗",
                        f"対象 {len(pairs)} 件すべてでAIによる単語カード生成に"
                        "失敗しました。\n詳細はログを確認してください。",
                    )

            self.after(0, finish)

        self._start_worker(worker, lambda: self.word_generate_btn.configure(state="normal"),
                           "単語カードの生成")

    # --- AIに質問タブ -------------------------------------------------
    def on_ai_ask_clicked(self):
        question = self.ai_ask_text.get("1.0", "end").strip()
        if not question:
            messagebox.showwarning("入力不足", "質問・お題を入力してください。")
            return
        api_key = self.gemini_api_key_var.get().strip()
        if not api_key:
            messagebox.showwarning("入力不足", "Gemini APIキーを入力してください。")
            return
        model = self.gemini_model_var.get().strip()

        self.ai_ask_generate_btn.configure(state="disabled")

        def worker():
            try:
                self.log(f"AIに質問中: {question[:50]}...")
                items = gemini_client.generate_grammar_multi_items_from_question(question, api_key, model)
                grammar_multi_stock.add_pending_items(items)
                meaning_count = sum(1 for it in items if gemini_client.is_meaning_item(it))
                self.log(
                    f"Grammar Multiストックに {len(items)} 件追加しました"
                    f"(うち意味・本質問題 {meaning_count} 件)。"
                )
                self.refresh_ai_ask_stock_view()

                # 3問(Grammar Multi)とは別に、4問目として習熟用(音読)向けの
                # カードも生成し習熟用ストックへ追加する(2026-07-28再追加。
                # 一度「Grammar Multiと内容が重複する」との理由で分離したが、
                # 片桐から改めて「4問目として習熟用にも送ってほしい」との
                # 要望を受けた)。ここでの失敗はGrammar Multi側の成功結果には
                # 影響させず、ログのみに留める(_generate_shuujuku_candidates_
                # from_rowsと同じ考え方)。
                try:
                    shuujuku_item = gemini_client.generate_shuujuku_item_from_question(
                        question, api_key, model
                    )
                    shuujuku_stock.add_pending_items([shuujuku_item])
                    self.log("習熟用ストックに4問目を追加しました。")
                    self.refresh_shuujuku_stock_view()
                except gemini_client.GeminiClientError as e:
                    self.log(f"習熟用向けの4問目の生成に失敗しました(Grammar Multiの3問は生成済みです): {e}")
            except gemini_client.GeminiClientError as e:
                self.log(f"AIへの質問に失敗しました: {e}")
                messagebox.showerror("エラー", f"AIへの質問に失敗しました:\n{e}")
            finally:
                self.ai_ask_generate_btn.configure(state="normal")

        self._start_worker(worker, lambda: self.ai_ask_generate_btn.configure(state="normal"),
                           "AIに質問")

    def on_fetch_gemini_models(self, silent=False):
        """Gemini APIから、generateContentに対応しているモデルの一覧を取得し、
        モデル名コンボボックスに反映する(音声一覧取得のGemini版)。"""
        api_key = self.gemini_api_key_var.get().strip()
        if not api_key:
            if not silent:
                messagebox.showwarning("入力不足", "先にGemini APIキーを入力してください。")
            return

        def worker():
            try:
                names = gemini_client.list_gemini_models(api_key)
                self.gemini_models_cache = names
                self.gemini_model_combo["values"] = names
                if names and self.gemini_model_var.get() not in names:
                    # 一覧の先頭(アルファベット順)ではなく、最新のFlashを指す
                    # 別名を優先する(2026-10-26)。
                    preferred = gemini_client.DEFAULT_TEXT_MODEL
                    self.gemini_model_var.set(preferred if preferred in names else names[0])
                self._save_current_config()
                self.log(f"Geminiモデル一覧を {len(names)} 件取得しました。")
            except gemini_client.GeminiClientError as e:
                self.log(f"Geminiモデル一覧の取得に失敗しました: {e}")
                if not silent:
                    messagebox.showerror("エラー", f"Geminiモデル一覧の取得に失敗しました:\n{e}")

        threading.Thread(target=worker, daemon=True).start()

    MAX_LIST_ROWS = 500  # 一覧表示の上限件数(TTS生成自体には影響しない)

    def load_fields(self, apkg_path: str):
        """apkgを読み込み、ノートタイプ・フィールド一覧・全ノートの中身を取得する。"""
        try:
            self.log(f"読み込み中: {apkg_path}")
            work_col_path = os.path.join(
                os.environ.get("TEMP", tempfile.gettempdir()), "_anki_tts_gui_inspect.anki2"
            )
            col = tts_core.load_collection(apkg_path, work_col_path)

            # 走査中にエラーが起きてもコレクションを必ず閉じる(2026-07-28修正)。
            # 作業用の.anki2は固定ファイル名なので、閉じ忘れるとSQLiteのロックが
            # 残り、以降の読み込み・生成が失敗し続ける可能性があった。
            try:
                self.notetype_fields = {}
                self.notetype_notes = {}
                self.notetype_total_counts = {}
                self.notetype_styling = {}
                for nt in col.models.all_names_and_ids():
                    model = col.models.get(nt.id)
                    note_ids = col.find_notes(f'note:"{nt.name}"')
                    if not note_ids:
                        continue
                    self.notetype_fields[nt.name] = [f["name"] for f in model["flds"]]
                    self.notetype_total_counts[nt.name] = len(note_ids)
                    tmpls = model["tmpls"]
                    self.notetype_styling[nt.name] = {
                        "qfmt": tmpls[0]["qfmt"] if tmpls else "",
                        "afmt": tmpls[0]["afmt"] if tmpls else "",
                        "css": model["css"],
                    }
                    notes_data = []
                    for nid in note_ids[: self.MAX_LIST_ROWS]:
                        n = col.get_note(nid)
                        notes_data.append((nid, list(n.fields)))
                    self.notetype_notes[nt.name] = notes_data
            finally:
                col.close()

            names = list(self.notetype_fields.keys())
            self.notetype_combo["values"] = names
            if names:
                self.notetype_var.set(names[0])
            else:
                # ノートが1件も無いapkg(誤りなし・重複除外で0件になった場合等)を
                # 読み込んだ際、直前に選択されていた別のノートタイプ名が
                # notetype_var/notetype_comboに残ったままになるのを防ぐ
                # (2026-07-27。前回のapkgのノートタイプが選択されたまま
                # 見えてしまい、④の対象を誤認する原因になっていた)。
                self.notetype_var.set("")
            self.on_notetype_selected()
            self.log(f"ノートタイプを {len(names)} 件検出しました。")
            if not names:
                self.log("(このapkgにはノートが1件もありません)")
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("読み込みエラー", str(e))

    @staticmethod
    def _default_tts_fields(fields: list) -> list:
        """ノートタイプのフィールド一覧から、TTS対象の既定値を決める。

        「1文=1フィールド」型のノートタイプ(習熟用v2・ATSU表現120選)は、
        英文フィールド(I1Ex1EN…)を全部まとめて既定のTTS対象にする。
        和訳(〜JP)やプレースホルダー混じりのパターン行を含めないため
        (2026-08-20。それ以前の習熟用v1はContentフィールドを解析する専用
        ロジックで同じことをしていた)。

        そうでないノートタイプは「Answer」(正解文)と「Example」(類似表現/例文)
        を既定にする(Grammar DailyConversationノートタイプでの主な使い方に
        合わせたデフォルト。2026-07-27、Exampleも既定のTTS対象に追加)。
        どれも無ければ先頭フィールド。

        ②のフィールド選択UIは1ノートタイプぶんしか持てないので、
        「一括出力」タブのように複数ノートタイプを1度に処理する場合は、
        run_generate/ドライランがノートタイプごとにこの既定値を使う。"""
        en_sentence_fields = [f for f in fields if EN_SENTENCE_FIELD_RE.match(f)]
        if en_sentence_fields:
            return en_sentence_fields
        default_fields = [f for f in ("Answer", "Example") if f in fields]
        if not default_fields and fields:
            default_fields = [fields[0]]
        return default_fields

    def _tts_target_notetypes(self, col, tab_key: str) -> list:
        """④で処理するノートタイプ名のリストを返す。

        「一括出力」タブのapkgには複数のノートタイプが入っているため、
        ノートを持つノートタイプすべてを対象にする。それ以外のタブでは
        今までどおり②で選択されている1つだけ。"""
        if tab_key != "bulk":
            nt_name = self.notetype_var.get()
            if not nt_name:
                raise ValueError("ノートタイプが選択されていません(このapkgにノートが無い可能性があります)。")
            return [nt_name]
        names = [
            name
            for name in sorted(self.notetype_notes.keys())
            if self.notetype_total_counts.get(name)
        ]
        if not names:
            raise ValueError("このapkgに処理できるノートがありません。")
        return names

    def _tts_field_indices_for(self, nt_name: str, field_names: list, tab_key: str) -> list:
        """nt_nameについて、TTS対象フィールドの位置(インデックス)を返す。
        単独タブでは②の選択、一括出力タブではノートタイプごとの既定値を使う。"""
        if tab_key == "bulk":
            selected = self._default_tts_fields(field_names)
        else:
            selected = [v.get() for v in self.tts_field_vars]
        return [field_names.index(f) for f in selected if f in field_names]

    def on_notetype_selected(self, event=None):
        nt_name = self.notetype_var.get()
        fields = self.notetype_fields.get(nt_name, [])
        self._current_nt_fields = fields
        default_fields = self._default_tts_fields(fields)
        en_sentence_fields = [f for f in fields if EN_SENTENCE_FIELD_RE.match(f)]
        self.tts_field_vars = [tk.StringVar(value=f) for f in default_fields]
        self._rebuild_tts_field_rows()
        if en_sentence_fields:
            self.shuujuku_tts_hint_label.grid()
        else:
            self.shuujuku_tts_hint_label.grid_remove()
        self._update_bulk_tts_hint()
        self.populate_notes_tree(nt_name)

    def _update_bulk_tts_hint(self):
        """「一括出力」タブを開いているときだけ、②に注意書きを出す。"""
        label = getattr(self, "bulk_tts_hint_label", None)
        if label is None:
            return
        if self.source_tab_var.get() == "bulk":
            label.grid()
        else:
            label.grid_remove()

    def _rebuild_tts_field_rows(self):
        """self.tts_field_vars の内容に合わせて、TTS対象フィールドの行UIを
        作り直す(ノートタイプ切替時・＋/－ボタン押下時に呼ばれる)。"""
        for child in self.tts_fields_frame.winfo_children():
            child.destroy()
        for i, var in enumerate(self.tts_field_vars):
            combo = ttk.Combobox(
                self.tts_fields_frame, textvariable=var, state="readonly",
                values=self._current_nt_fields,
            )
            combo.grid(row=i, column=0, sticky="ew", pady=2)
            combo.bind("<<ComboboxSelected>>", self.update_preview)
            remove_btn = ttk.Button(
                self.tts_fields_frame, text="－", width=3,
                command=lambda idx=i: self._remove_tts_field_row(idx),
            )
            remove_btn.grid(row=i, column=1, padx=(4, 0), pady=2)
            if len(self.tts_field_vars) <= 1:
                remove_btn.configure(state="disabled")
        self.update_preview()

    def _add_tts_field_row(self):
        fields = self._current_nt_fields
        if not fields:
            return
        used = {v.get() for v in self.tts_field_vars}
        candidates = [f for f in fields if f not in used]
        new_value = candidates[0] if candidates else fields[0]
        self.tts_field_vars.append(tk.StringVar(value=new_value))
        self._rebuild_tts_field_rows()

    def _remove_tts_field_row(self, index):
        if len(self.tts_field_vars) <= 1:
            return
        del self.tts_field_vars[index]
        self._rebuild_tts_field_rows()

    def populate_notes_tree(self, nt_name: str):
        """ノート一覧をメール一覧風のコンパクトな2列(先頭2フィールドの要約)で表示する。
        フィールドの中身は右のプレビューペインで確認する。"""
        fields = self.notetype_fields.get(nt_name, [])
        notes_data = self.notetype_notes.get(nt_name, [])

        self.notes_tree.delete(*self.notes_tree.get_children())
        summary_fields = fields[:2]
        self.notes_tree["columns"] = ["num"] + summary_fields
        self.notes_tree.heading("num", text="#")
        self.notes_tree.column("num", width=42, anchor="e", stretch=False)
        for f in summary_fields:
            self.notes_tree.heading(f, text=f)
        if summary_fields:
            self.notes_tree.column(summary_fields[0], width=140, anchor="w", stretch=False)
            if len(summary_fields) > 1:
                self.notes_tree.column(summary_fields[1], width=240, anchor="w", stretch=True)

        for i, (nid, vals) in enumerate(notes_data, start=1):
            summary = [
                tts_core.strip_html_for_tts(v)[:80] for v in vals[: len(summary_fields)]
            ]
            self.notes_tree.insert("", "end", iid=str(nid), values=[i] + summary)

        total = self.notetype_total_counts.get(nt_name, len(notes_data))
        if total > len(notes_data):
            self.notes_count_label.configure(
                text=f"全 {total} 件中、先頭 {len(notes_data)} 件を表示"
            )
        else:
            self.notes_count_label.configure(text=f"全 {total} 件")

        children = self.notes_tree.get_children()
        if children:
            self.notes_tree.selection_set(children[0])
            self.notes_tree.focus(children[0])
        self.update_preview()

    def on_note_row_selected(self, event=None):
        self.update_preview()

    def _get_selected_note_fields(self):
        """選択中ノートの(フィールド名リスト, フィールド値リスト, note_id)を返す。
        未選択時は先頭ノートを使い、データが無ければ(None, None, None)。"""
        nt_name = self.notetype_var.get()
        fields = self.notetype_fields.get(nt_name, [])
        notes_data = self.notetype_notes.get(nt_name, [])
        if not fields or not notes_data:
            return None, None, None

        selected = self.notes_tree.selection()
        if selected:
            nid = int(selected[0])
            for n, flds in notes_data:
                if n == nid:
                    return fields, flds, n
        return fields, notes_data[0][1], notes_data[0][0]

    def update_preview(self, event=None):
        """右ペインに選択中ノートの全フィールドを表示する(Outlookの閲覧ウィンドウ風)。
        TTS対象フィールドに指定されているものにはバッジを付ける。"""
        nt_name = self.notetype_var.get()
        fields, values, nid = self._get_selected_note_fields()
        pv = self.preview_text
        pv.configure(state="normal")
        pv.delete("1.0", "end")
        if fields is None:
            pv.insert("end", "apkgを読み込むと、ここに選択中ノートの内容が表示されます。", "empty")
            self._preview_source = None
        else:
            selected_fields = {v.get() for v in self.tts_field_vars}
            for fname, fval in zip(fields, values):
                pv.insert("end", fname, "fieldname")
                if fname in selected_fields:
                    pv.insert("end", "  [TTS対象]", "badge")
                pv.insert("end", "\n")
                text = tts_core.html_to_display_text(fval)
                if text:
                    pv.insert("end", text + "\n")
                else:
                    pv.insert("end", "(空欄)\n", "empty")
            self._preview_source = {
                "kind": "note", "nt_name": nt_name, "fields": fields, "values": values, "nid": nid,
            }
        pv.configure(state="disabled")

    def on_open_card_in_browser(self):
        """右のプレビューペインに現在表示されている内容(ノート一覧選択中の
        ノート、または各ストック/一覧選択中の候補)を、実際のカードテンプレート
        +CSSでHTML化し、Anki風の小さいプレビューウィンドウ(Edge/Chromeの
        --appモード)で開く。プレビュー欄に何も表示されていなければ警告する。
        (2026-07-28: 習熟用/単語/Grammar Multiストックに加え、DailyConversation
        タブの「シート上の未出力行」一覧選択時にも対応した)"""
        source = getattr(self, "_preview_source", None)
        if not source:
            messagebox.showwarning(
                "未選択", "プレビュー欄に何も表示されていません。ノート一覧または各ストック一覧から選択してください。"
            )
            return
        try:
            if source["kind"] == "note":
                styling = self.notetype_styling.get(source["nt_name"])
                if not styling:
                    messagebox.showwarning("エラー", "ノートタイプの情報が見つかりません。")
                    return
                html_doc = tts_core.render_card_preview_html(
                    dict(zip(source["fields"], source["values"])),
                    styling["qfmt"],
                    styling["afmt"],
                    styling["css"],
                    night_mode=self.theme_var.get() == "dark",
                )
                tmp_name = f"anki_card_preview_{source['nid']}.html"
            elif source["kind"] == "shuujuku":
                if not SHUUJUKU_AVAILABLE:
                    messagebox.showerror(
                        "エラー",
                        "build_shuujuku_v1.py が見つからないか、genankiがインストールされていません。",
                    )
                    return
                item = source["item"]
                # 実際に出力されるときと同じ番号でレンダリングする(Num・
                # I1Badgeに入る値。まだ出力していないので確定はしないが、
                # 001固定よりは実物に近い)。
                values = build_shuujuku_v1.build_fields_dict(
                    shuujuku_stock.get_next_num(), item
                )
                fields_dict = {
                    name: values[key] for name, key in build_shuujuku_v1.FIELD_ITEM_KEYS
                }
                html_doc = tts_core.render_card_preview_html(
                    fields_dict,
                    build_shuujuku_v1.FRONT_TMPL,
                    build_shuujuku_v1.BACK_TMPL,
                    build_shuujuku_v1.BASE_CSS,
                    night_mode=self.theme_var.get() == "dark",
                )
                tmp_name = "shuujuku_card_preview.html"
            elif source["kind"] == "word":
                card_def = card_defs.get_def("word")
                if not card_def_builder.GENANKI_AVAILABLE or not card_def:
                    messagebox.showerror(
                        "エラー",
                        "「単語」のカード定義が見つからないか、genankiがインストールされていません。",
                    )
                    return
                item = source["item"]
                fields_dict = card_def_builder.fields_dict_from_item(card_def, item)
                template = card_def["templates"][0]
                html_doc = tts_core.render_card_preview_html(
                    fields_dict,
                    template["qfmt"],
                    template["afmt"],
                    card_def.get("css", ""),
                    night_mode=self.theme_var.get() == "dark",
                )
                tmp_name = "word_card_preview.html"
            elif source["kind"] == "grammar_multi":
                if not GRAMMAR_MULTI_AVAILABLE:
                    messagebox.showerror(
                        "エラー",
                        "build_grammar_multi_v1_updated.py が見つからないか、"
                        "genankiがインストールされていません。",
                    )
                    return
                item = source["item"]
                canon = grammar_multi_builder.canon
                template = canon.GRAMMAR_MODEL.templates[0]
                html_doc = tts_core.render_card_preview_html(
                    {
                        "Pattern": item.get("pattern", ""),
                        "Question": item.get("question", ""),
                        "Choices": item.get("choices", ""),
                        "Answer": item.get("answer", ""),
                        "Example": item.get("example", ""),
                        "ExampleJA": item.get("example_ja", ""),
                        "Why": item.get("why", ""),
                        "WhyNot": item.get("whynot", ""),
                        # プレビューするのは templates[0]「1. 判断問題」だけなので
                        # この2つは実際には使われないが、ノートタイプの
                        # フィールドを網羅しておく(将来プレビュー対象の
                        # テンプレートを変えたときに、未展開の {{...}} が
                        # そのまま表示されるのを防ぐため)。
                        "ExampleBlank": item.get("example_blank", ""),
                        "AnswerPlain": item.get("answer_plain", ""),
                    },
                    template["qfmt"],
                    template["afmt"],
                    canon.CSS,
                    night_mode=self.theme_var.get() == "dark",
                )
                tmp_name = "grammar_multi_card_preview.html"
            elif source["kind"] == "daily":
                if not DAILY_BUILDER_AVAILABLE:
                    messagebox.showerror(
                        "エラー",
                        "build_grammar_dailyconv_v1_final.py が見つからないか、"
                        "genankiがインストールされていません。",
                    )
                    return
                row = source["row"]
                canon = build_grammar_dailyconv_v1_final
                pattern = canon.CATEGORY_PATTERN_MAP.get(row.get("category"), "誤り訂正問題")
                question = (
                    "<b>指示:</b> 以下の英文には誤りがあります。誤りを見つけて訂正してください。<br><br>"
                    f"{row.get('original', '')}"
                )
                en_list = row.get("similar_en_list") or []
                ja_list = row.get("similar_ja_list") or []
                example = "<br>".join(
                    f'<span class="ex-num">Ex{idx}.</span> {en}' for idx, en in enumerate(en_list, start=1)
                )
                exampleja = "<br>".join(f"└ {ja}" for ja in ja_list)
                score_html = ""
                if all(
                    row.get(k) is not None
                    for k in ("grammar_score", "naturalness_score", "comprehensibility_score", "score_comment")
                ):
                    score_html = canon.build_score_html(
                        row["grammar_score"], row["naturalness_score"],
                        row["comprehensibility_score"], row["score_comment"],
                    )
                template = canon.GRAMMAR_DC_MODEL.templates[0]
                html_doc = tts_core.render_card_preview_html(
                    {
                        "Pattern": pattern,
                        "Question": question,
                        "Choices": "",
                        "Answer": row.get("corrected", ""),
                        "Example": example,
                        "ExampleJA": exampleja,
                        "Why": row.get("explanation", ""),
                        "WhyNot": "",
                        "Score": score_html,
                    },
                    template["qfmt"],
                    template["afmt"],
                    canon.CSS,
                    night_mode=self.theme_var.get() == "dark",
                )
                tmp_name = "daily_card_preview.html"
            else:
                return

            tmp_path = os.path.join(tempfile.gettempdir(), tmp_name)
            with open(tmp_path, "w", encoding="utf-8") as f:
                f.write(html_doc)
            tts_core.open_html_preview_window(tmp_path)
            self.log(f"カードプレビューを小窓で開きました: {tmp_path}")
        except Exception as e:  # noqa: BLE001
            self.log(f"カードプレビューの生成に失敗しました: {e}")
            messagebox.showerror("エラー", f"カードプレビューの生成に失敗しました:\n{e}")

    def _save_current_config(self):
        cfg = {
            "remember_key": self.remember_key_var.get(),
            "voice": self.voice_var.get(),
            "language_code": self.lang_var.get(),
            "voices_cache": self.voices_cache,
            "sentence_gap": self._sentence_gap_seconds(),
            "per_sentence_tags": self.per_sentence_var.get(),
            "mp3_bitrate": int(self.mp3_bitrate_var.get()),
            "volume_gain_db": self.volume_gain_db_var.get(),
            "force_regen": self.force_regen_var.get(),
            "exclude_japanese_sentences": self.exclude_japanese_var.get(),
            "auto_open_anki": self.auto_open_anki_var.get(),
            "auto_backup": self.auto_backup_var.get(),
            "theme": self.theme_var.get(),
            "sheets_spreadsheet_id": self.sheets_spreadsheet_id_var.get(),
            "sheets_sheet_name": self.sheets_sheet_name_var.get(),
            "gemini_api_key": self.gemini_api_key_var.get(),
            "gemini_model": self.gemini_model_var.get(),
            "gemini_models_cache": self.gemini_models_cache,
            "gemini_fallback_model": self._gemini_fallback_model,
            "show_notes_pane": getattr(self, "_mid_visible", True),
            "show_preview_pane": getattr(self, "_right_visible", True),
            "notes_pane_width": getattr(self, "_mid_saved_width", 320),
            "preview_pane_width": getattr(self, "_right_saved_width", 480),
        }
        try:
            cfg["window_geometry"] = self.geometry()
        except tk.TclError:
            pass
        if self.remember_key_var.get():
            cfg["api_key"] = self.api_key_var.get()
        try:
            tts_core.save_config(cfg)
        except Exception as e:  # noqa: BLE001
            self.log(f"設定の保存に失敗しました: {e}")

    def on_fetch_voices(self, silent: bool = False):
        if not self.api_key_var.get():
            if not silent:
                messagebox.showwarning("入力不足", "先にGoogle Cloud APIキーを入力してください。")
            return
        lang = self.lang_var.get().strip()
        if not lang:
            if not silent:
                messagebox.showwarning("入力不足", "言語コードを入力してください(例: en-US)。")
            return

        api_key = self.api_key_var.get()

        def worker():
            try:
                names = tts_core.list_google_voices(lang, api_key)
                if not names:
                    self.log(f"'{lang}' に該当する音声が見つかりませんでした。")
                    return
                # Gemini TTS の新しい音声(Gemini 3.8 など)も選べるよう後ろに足す
                # (2026-10-05。Gemini のAPIキーで合成する)。
                choices = tts_core.voice_choices(names)
                self.voice_combo["values"] = choices
                # 選んでいる音声が一覧に無いときだけ選び直す(Gemini の音声を
                # 選んでいる場合に、起動時の自動取得で Cloud の音声へ戻さないため、
                # Cloud の一覧ではなく Gemini を含めた一覧で判定する)。
                if self.voice_var.get() not in choices:
                    self.voice_var.set(names[0])
                self.voices_cache[lang] = names
                self._save_current_config()
                self.log(f"'{lang}' の音声を {len(names)} 件取得しました。")
            except Exception as e:  # noqa: BLE001
                self.log(f"音声一覧の取得に失敗しました: {e}")
                if not silent:
                    messagebox.showerror("エラー", f"音声一覧の取得に失敗しました:\n{e}")

        threading.Thread(target=worker, daemon=True).start()

    def on_manage_backups_clicked(self):
        backups = tts_core.list_backups()

        win = tk.Toplevel(self)
        win.title("バックアップ管理")
        win.resizable(True, True)

        ttk.Label(win, text=f"保存場所: {tts_core.BACKUP_DIR}").pack(
            anchor="w", padx=12, pady=(12, 6)
        )

        tree_frame = ttk.Frame(win)
        tree_frame.pack(fill="both", expand=True, padx=12, pady=6)
        tree = ttk.Treeview(
            tree_frame, columns=("name", "mtime", "size"), show="headings", height=12
        )
        tree.heading("name", text="ファイル名")
        tree.heading("mtime", text="更新日時")
        tree.heading("size", text="サイズ")
        tree.column("name", width=320, anchor="w")
        tree.column("mtime", width=140, anchor="w")
        tree.column("size", width=90, anchor="e")
        vsb = ttk.Scrollbar(tree_frame, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=vsb.set)
        tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="left", fill="y")

        def populate():
            tree.delete(*tree.get_children())
            for fpath, fname, mtime, size in tts_core.list_backups():
                mtime_str = datetime.datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M:%S")
                size_str = f"{size / 1024:.0f} KB"
                tree.insert("", "end", iid=fpath, values=(fname, mtime_str, size_str))

        populate()

        count_label = ttk.Label(win, text=f"バックアップ数: {len(backups)} 件")
        count_label.pack(anchor="w", padx=12)

        def refresh_count():
            n = len(tree.get_children())
            count_label.configure(text=f"バックアップ数: {n} 件")

        def on_restore():
            selected = tree.selection()
            if not selected:
                messagebox.showwarning("未選択", "復元したいバックアップを選択してください。", parent=win)
                return
            src_path = selected[0]
            default_name = os.path.basename(src_path).replace("_backup_", "_restored_")
            dest = filedialog.asksaveasfilename(
                parent=win,
                title="復元先を指定",
                initialfile=default_name,
                defaultextension=".apkg",
                filetypes=[("Anki Package", "*.apkg")],
            )
            if not dest:
                return
            try:
                shutil.copy2(src_path, dest)
                self.log(f"バックアップを復元しました: {dest}")
                messagebox.showinfo("復元完了", f"次の場所に復元しました:\n{dest}", parent=win)
            except Exception as e:  # noqa: BLE001
                messagebox.showerror("エラー", f"復元に失敗しました:\n{e}", parent=win)

        def on_delete_all():
            n = len(tree.get_children())
            if n == 0:
                messagebox.showinfo("バックアップなし", "削除するバックアップがありません。", parent=win)
                return
            if not messagebox.askyesno(
                "確認", f"バックアップ {n} 件をすべて削除します。よろしいですか？\n(この操作は取り消せません)",
                parent=win,
            ):
                return
            errors = []
            for fpath, _fname, _mtime, _size in tts_core.list_backups():
                try:
                    os.remove(fpath)
                except Exception as e:  # noqa: BLE001
                    errors.append(f"{os.path.basename(fpath)}: {e}")
            populate()
            refresh_count()
            self.log(f"バックアップを {n - len(errors)} 件削除しました。")
            if errors:
                messagebox.showwarning(
                    "一部失敗", "削除できなかったファイルがあります:\n" + "\n".join(errors), parent=win
                )

        btn_frame = ttk.Frame(win)
        btn_frame.pack(fill="x", padx=12, pady=12)
        ttk.Button(btn_frame, text="選択した項目を復元(名前を付けて保存)", command=on_restore).pack(
            side="left", padx=4
        )
        ttk.Button(btn_frame, text="すべて削除", command=on_delete_all).pack(side="left", padx=4)
        ttk.Button(btn_frame, text="閉じる", command=win.destroy).pack(side="right", padx=4)

        # ウィンドウのデフォルトサイズは固定値の決め打ちにせず、ウィジェットの
        # 要求サイズから動的に計算する(2026-07-28。固定値640x440だと下段の
        # ボタン行が見切れることがあった。⚙設定ダイアログと同じ方式、
        # _build_settings_dialogの項を参照)。画面サイズを超えないよう
        # クランプし、この値を下限(minsize)にもすることで、後から手動で
        # ウィンドウを縮めてもボタンが見切れないようにする。
        win.update_idletasks()
        req_w = min(win.winfo_reqwidth() + 20, win.winfo_screenwidth() - 60)
        req_h = min(win.winfo_reqheight() + 10, win.winfo_screenheight() - 100)
        win.geometry(f"{req_w}x{req_h}")
        win.minsize(req_w, req_h)

    def _get_source_transform_for(self, nt_name: str):
        """TTSに渡す前にフィールドの生テキストへかける変換関数を返す
        (不要ならNone)。

        ③の「日本語を含む文をTTS対象から除外する」チェック
        (`self.exclude_japanese_var`)がONの場合、
        `tts_core.strip_japanese_sentences`(HTML構造に依存しない文単位の
        汎用フィルタ、2026-07-27追加)を返す。任意のノートタイプ・
        フィールドに使える。

        2026-08-20まではここで習熟用(ATSU方式v1)専用の抽出関数を返していた。
        v1のContentフィールドは英語例文と日本語の意味・和訳・解説が1つの
        フィールドに混在していたためだが、v2で1文=1フィールドに分けた
        (英文フィールドだけをTTS対象に選べばよくなった)ので不要になった。

        2026-10-07からは、チェックがOFFでも Grammar Multi では日本語を含む文を
        外す(意味・本質問題の解答が日本語のため)。規則は
        tts_core.default_source_transform にまとめてあり、ローカルのTTSツールも
        同じものを使う。"""
        return tts_core.default_source_transform(nt_name, self.exclude_japanese_var.get())

    def on_dry_run_clicked(self):
        if not self.apkg_path.get():
            messagebox.showwarning("入力不足", "apkgファイルを選択してください。")
            return

        def worker():
            try:
                work_col_path = os.path.join(
                    os.environ.get("TEMP", tempfile.gettempdir()), "_anki_tts_gui_dryrun.anki2"
                )
                col = tts_core.load_collection(self.apkg_path.get(), work_col_path)
                tab_key = self.source_tab_var.get()
                # 解析中にエラーが起きてもコレクションを必ず閉じる
                # (2026-07-28修正。load_fieldsと同じ理由)。
                try:
                    # 一括出力タブのapkgは複数ノートタイプを含むので、
                    # ノートタイプごとに数えて合算する(2026-08-20)。
                    lines = []
                    to_process_count = skip_audio = skip_empty = total_chars = 0
                    for nt_name in self._tts_target_notetypes(col, tab_key):
                        nt = col.models.by_name(nt_name)
                        field_names = [f["name"] for f in nt["flds"]]
                        field_indices = self._tts_field_indices_for(nt_name, field_names, tab_key)
                        if not field_indices:
                            raise ValueError(
                                f"「{nt_name}」のTTS対象フィールドが選択されていません。"
                            )
                        tp, sa, se, chars = tts_core.analyze_targets(
                            col, nt_name, field_indices, self.force_regen_var.get(),
                            source_transform=self._get_source_transform_for(nt_name),
                        )
                        to_process_count += len(tp)
                        skip_audio += sa
                        skip_empty += se
                        total_chars += chars
                        lines.append(
                            f"・{nt_name}: 新規 {len(tp)} 件 "
                            f"(フィールド: {', '.join(field_names[i] for i in field_indices)})"
                        )
                finally:
                    col.close()

                msg = (
                    "対象ノートタイプ:\n" + "\n".join(lines) + "\n\n"
                    f"新規生成予定: {to_process_count} 件(フィールド単位。1ノートで複数"
                    "フィールドが対象の場合、その分だけ件数が増えます)\n"
                    f"スキップ(既に音声あり): {skip_audio} 件\n"
                    f"スキップ(空欄): {skip_empty} 件\n\n"
                    f"生成予定の合計文字数: {total_chars:,} 文字\n\n"
                    "※ Google Cloud Text-to-Speechの無料枠は音声の種類(Standard/"
                    "WaveNet/Neural2/Chirp3-HDなど)によって異なります。正確な枠は"
                    "Google Cloud Consoleの料金ページでご確認ください。"
                )
                self.log("--- ドライラン結果 ---\n" + msg)
                messagebox.showinfo("ドライラン結果", msg)
            except Exception as e:  # noqa: BLE001
                self.log(f"ドライランに失敗しました: {e}")
                messagebox.showerror("エラー", f"ドライランに失敗しました:\n{e}")

        threading.Thread(target=worker, daemon=True).start()

    def on_preview_play_clicked(self):
        missing = self._tts_key_missing_message()
        if missing:
            messagebox.showwarning("入力不足", missing)
            return
        voice_name = self.voice_var.get().strip()
        lang_check = self.lang_var.get().strip()
        if self._voice_lang_mismatch(voice_name, lang_check):
            messagebox.showwarning(
                "音声名が不正な可能性があります",
                f"音声名「{voice_name}」が言語コード「{lang_check}」から始まっていません。\n"
                "「音声一覧を取得」でリストから選び直してください。",
            )
            return

        nt_name = self.notetype_var.get()
        fields = self.notetype_fields.get(nt_name, [])
        notes_data = self.notetype_notes.get(nt_name, [])
        selected = self.notes_tree.selection()
        if not selected or not notes_data:
            messagebox.showwarning("未選択", "ノート一覧から試聴したい行を選択してください。")
            return

        nid = int(selected[0])
        current_fields = next((f for n, f in notes_data if n == nid), None)
        if not self.tts_field_vars:
            messagebox.showwarning("未選択", "TTS対象フィールドを選択してください。")
            return
        # 複数フィールドを選択している場合、試聴は先頭のフィールドのみ対象にする。
        src_name = self.tts_field_vars[0].get()
        if current_fields is None or src_name not in fields:
            return

        raw_field_text = tts_core.strip_sound_tags(current_fields[fields.index(src_name)])
        preview_text = tts_core.strip_html_for_tts(raw_field_text)
        if not preview_text:
            messagebox.showinfo("空欄", "選択したノートのSourceフィールドが空です。")
            return

        voice = self.voice_var.get()
        lang = self.lang_var.get()
        api_key = self._tts_api_key(voice)
        gap_seconds = self._sentence_gap_seconds()
        bitrate = int(self.mp3_bitrate_var.get())

        def worker():
            try:
                self.log(f"試聴用に音声を生成中: {preview_text[:40]}...")
                audio_bytes, ext = tts_core.synthesize_with_gaps(
                    raw_field_text, voice, lang, api_key, gap_seconds, bitrate,
                    self.volume_gain_db_var.get(),
                )
                tmp_path = os.path.join(tempfile.gettempdir(), f"anki_tts_preview_{nid}.{ext}")
                with open(tmp_path, "wb") as f:
                    f.write(audio_bytes)
                self.log(f"再生します: {tmp_path}")
                tts_core.open_with_default_player(tmp_path)
            except Exception as e:  # noqa: BLE001
                self.log(f"試聴に失敗しました: {e}")
                messagebox.showerror("エラー", f"試聴に失敗しました:\n{e}")

        threading.Thread(target=worker, daemon=True).start()

    def on_cancel_clicked(self):
        self._cancel_event.set()
        self.log("キャンセルを要求しました。現在の処理が終わり次第、途中結果を書き出して停止します。")

    def on_generate_clicked(self):
        if not self.apkg_path.get():
            messagebox.showwarning("入力不足", "apkgファイルを選択してください。")
            return
        missing = self._tts_key_missing_message()
        if missing:
            messagebox.showwarning("入力不足", missing)
            return
        if not self.output_path.get():
            messagebox.showwarning("入力不足", "出力先を指定してください。")
            return
        voice_name = self.voice_var.get().strip()
        lang = self.lang_var.get().strip()
        if self._voice_lang_mismatch(voice_name, lang):
            messagebox.showwarning(
                "音声名が不正な可能性があります",
                f"音声名「{voice_name}」が言語コード「{lang}」から始まっていません。\n"
                "「音声一覧を取得」でリストから選び直してください。\n"
                "(例: en-US-Chirp3-HD-Iapetus のように、言語コードを含む完全な名前である必要があります)",
            )
            return

        self._cancel_event.clear()
        self.generate_btn.configure(state="disabled")
        self.cancel_btn.configure(state="normal")
        # 生成中は入力元のタブを切り替えられないようにする(2026-10-26)。
        # run_generate は終わりに出力先・ストックの出力済みマーク・スプレッドシートの
        # 対応表などを読むが、生成中に別のタブを開くとそれらが別タブの状態に
        # 入れ替わり、出力先が空になって書き出しに失敗する(生成した音声が失われる)・
        # 別タブのファイルへ書き出す・出力済みマークが付かない、といった事故になっていた。
        self._set_source_tabs_enabled(False)
        thread = threading.Thread(target=self.run_generate, daemon=True)
        thread.start()

    def _start_worker(self, body, restore, what: str):
        """body() をバックグラウンドで実行する。想定外の例外でも画面を元に戻す
        (2026-10-26)。

        各処理の worker は Gemini/シート側の想定したエラーしか受け止めておらず、
        それ以外(ストックの保存に失敗・認証ファイルが見つからない等)が起きると
        例外がスレッドの中で消え、ボタンが押せないままになっていた(pythonw では
        ログも残らない)。restore はメインスレッドでボタンを戻す処理。
        """
        def run():
            try:
                body()
            except Exception as e:  # noqa: BLE001
                detail = f"{type(e).__name__}: {e}"

                def fail():
                    restore()
                    self.log(f"{what}に失敗しました: {detail}")
                    messagebox.showerror(f"{what}に失敗", f"{what}に失敗しました。\n\n{detail}")

                self.after(0, fail)

        threading.Thread(target=run, daemon=True).start()

    def _set_source_tabs_enabled(self, enabled: bool):
        for btn in self._source_tab_buttons.values():
            try:
                btn.configure(state="normal" if enabled else "disabled")
            except tk.TclError:
                pass

    def run_generate(self):
        # このrun_generate呼び出し全体で処理対象のapkgパスを固定する
        # (self.apkg_pathはtk.StringVarなので、生成中に他の操作で値が
        # 変わる可能性を排除するため、開始時点の値をローカル変数に固定する)。
        # 単語/習熟用ストックの出力済みマーク判定にも使う(下記参照)。
        generated_apkg_path = self.apkg_path.get()
        # 対象のタブキーも同様に開始時点で固定する(2026-07-28修正)。
        # TTS生成は数分かかることがあり、その間に片桐が別タブを開くと、
        # 完了時に self.source_tab_var.get() を読む方式では「今表示している
        # 無関係なタブ」のノート一覧をクリアしてしまい、実際に生成した
        # タブの状態は残り続けてしまっていた。
        generated_tab_key = self.source_tab_var.get()
        # 出力先と、ストックの出力済みマークの対象も開始時点で固定する(2026-10-26)。
        # 生成中にこのタブの「まとめて出力」「シートから読み込む」を押すと、これらが
        # 入れ替わり、別のファイルへ書き出したり、今回のapkgに入っていない項目に印を付けたりしていた。
        generated_output_path = self.output_path.get()
        snap_word = self._pending_word_stock_items
        snap_shuujuku = self._pending_shuujuku_stock_items
        snap_grammar_multi = self._pending_grammar_multi_stock_items
        snap_daily_due = self._pending_daily_due_advance
        # 途中でエラーが起きてもコレクションを必ず閉じるための参照
        # (2026-07-28修正)。正常に閉じた時点でNoneに戻し、下のfinallyでは
        # 「まだ開いたままなら閉じる」だけにする。作業用の.anki2は固定
        # ファイル名なので、閉じ忘れるとSQLiteのロックが残り、以降の
        # 読み込み・生成が失敗し続ける可能性があった。
        col = None
        try:
            if self.auto_backup_var.get():
                try:
                    backup_path = tts_core.make_backup_path(generated_apkg_path)
                    shutil.copy2(generated_apkg_path, backup_path)
                    self.log(f"バックアップを作成しました: {backup_path}")
                except Exception as e:  # noqa: BLE001
                    self.log(f"バックアップの作成に失敗しました(処理は続行します): {e}")

            work_col_path = os.path.join(
                os.environ.get("TEMP", tempfile.gettempdir()), "_anki_tts_gui_generate.anki2"
            )
            col = tts_core.load_collection(generated_apkg_path, work_col_path)

            force_regen = self.force_regen_var.get()

            # 習熟用ノートも2026-08-20のv2(1文=1フィールド化)以降は、他の
            # ノートタイプと同じ「選択したフィールドを読み上げてそのフィールドの
            # 末尾にタグを追記する」経路で処理する。v1のContentフィールド専用
            # ロジック(analyze_shuujuku_sentence_targets等)は撤去した。
            #
            # 「一括出力」タブのapkgは複数ノートタイプを含むため、ノートタイプ
            # ごとに (対象ペア, 変換関数) を作ってから順番に生成する
            # (2026-08-20追加)。単独タブの場合はこのリストが1件になるだけで、
            # 処理内容は今までと同じ。
            plans = []
            skipped_has_audio = skipped_empty = 0
            nt_names = self._tts_target_notetypes(col, generated_tab_key)
            for nt_name in nt_names:
                nt = col.models.by_name(nt_name)
                field_names = [f["name"] for f in nt["flds"]]
                field_indices = self._tts_field_indices_for(
                    nt_name, field_names, generated_tab_key
                )
                if not field_indices:
                    raise ValueError(f"「{nt_name}」のTTS対象フィールドが選択されていません。")
                source_transform = self._get_source_transform_for(nt_name)
                to_process, sa, se, _total_chars = tts_core.analyze_targets(
                    col, nt_name, field_indices, force_regen, source_transform=source_transform
                )
                plans.append((nt_name, to_process, source_transform))
                skipped_has_audio += sa
                skipped_empty += se
                if len(nt_names) > 1:
                    self.log(
                        f"  {nt_name}: 対象 {len(to_process)} 件 "
                        f"(フィールド: {', '.join(field_names[i] for i in field_indices)})"
                    )

            total_targets = sum(len(tp) for _n, tp, _s in plans)
            self.progress["maximum"] = max(total_targets, 1)
            self.progress["value"] = 0

            if (
                not self.per_sentence_var.get()
                and self._sentence_gap_seconds() > 0
                and not tts_core.LAMEENC_AVAILABLE
            ):
                self.log(
                    "注意: lameencが未インストールのため、結合音声はMP3ではなくWAVのまま出力されます。"
                    "圧縮したい場合は `pip install lameenc` を実行してください。"
                )

            processed_pairs = []
            processed_total = 0
            cancelled = False
            done_base = 0
            # 生成の途中で止まったときの例外(割り当ての上限など)。2026-10-26追加。
            # 以前は例外がそのまま下の except へ抜け、それまでに作った音声
            # (料金を払った分)を書き出さずに捨てていた。ローカルのTTSツールと
            # 同じく、作れた分は書き出してからエラーを伝える。
            generation_error = None
            for nt_name, to_process, source_transform in plans:
                if cancelled:
                    break
                if len(nt_names) > 1:
                    self.log(f"\n--- {nt_name} ---")

                # プログレスバーはapkg全体で1本にする(ノートタイプごとに
                # 0へ戻らないよう、それまでの件数を足した位置を表示する)。
                progress_seen = [0]

                def on_progress(done, total, base=done_base, seen=progress_seen):
                    seen[0] = done
                    self.progress["value"] = base + done
                    self.update_idletasks()

                try:
                    nt_result = tts_core.generate_tts_for_collection(
                        col,
                        nt_name,
                        to_process,
                        api_key=self._tts_api_key(),
                        voice=self.voice_var.get(),
                        lang=self.lang_var.get(),
                        gap_seconds=self._sentence_gap_seconds(),
                        bitrate=int(self.mp3_bitrate_var.get()),
                        per_sentence=self.per_sentence_var.get(),
                        force_regen=force_regen,
                        volume_gain_db=self.volume_gain_db_var.get(),
                        source_transform=source_transform,
                        log=self.log,
                        on_progress=on_progress,
                        should_cancel=self._cancel_event.is_set,
                    )
                except Exception as e:  # noqa: BLE001
                    # on_progress は1件終わるごとに呼ばれるので、そこまでが処理済み
                    processed_pairs.extend(to_process[: progress_seen[0]])
                    processed_total += progress_seen[0]
                    generation_error = e
                    cancelled = True  # 以降は「途中まで」として扱う(出力済みマークを付けない)
                    break
                processed_pairs.extend(to_process[: nt_result.processed])
                processed_total += nt_result.processed
                done_base += len(to_process)
                cancelled = nt_result.cancelled

            if generation_error is not None and processed_total == 0:
                raise generation_error
            result = tts_core.GenerateResult(processed=processed_total, cancelled=cancelled)

            matched_sheet_ids = []
            if self.sheets_update_var.get():
                # processed_pairs は (note_id, field_idx) のペアなので、1ノートが
                # 複数フィールドで処理されていても重複しないようnote_idだけを抽出する。
                processed_note_ids = list(dict.fromkeys(nid for nid, _ in processed_pairs))
                row_map = None
                if self._current_row_map:
                    row_map = self._current_row_map  # スプレッドシートから直接読み込んだ場合
                elif self.row_map_path.get():
                    try:
                        row_map = tts_core.load_row_map(self.row_map_path.get())
                    except Exception as e:  # noqa: BLE001
                        self.log(
                            f"row_map.jsonの読み込みに失敗しました(スプレッドシート更新はスキップします): {e}"
                        )

                if row_map:
                    matched_sheet_ids, unmatched_guids = tts_core.match_sheet_row_ids(
                        col, processed_note_ids, row_map
                    )
                    if unmatched_guids:
                        self.log(
                            f"対応が無いノートが{len(unmatched_guids)}件ありました"
                            "(スプレッドシート更新の対象からは除外します)。"
                        )

            # 出力先は開始時点で固定した generated_output_path を使う
            # (_clear_tab_output_stateがself.output_pathを空にする可能性もあるため、
            # 以降のログ・自動オープンにもこちらを使う)。
            tts_core.export_collection(col, generated_output_path)
            col.close()
            col = None  # 正常に閉じたので、下のfinallyでは何もしない

            # 単語/習熟用ストックから「まとめて出力」した直後の場合、apkgの
            # 出力がここまで成功して初めて出力済みにする(骨組みのデッキを
            # 作った段階では消さない。on_export_word_stock_clicked/
            # on_export_shuujuku_stock_clickedの項を参照)。
            # **安全策(2026-07-27)**: 記録されているapkg_pathが、今まさに
            # 処理していたapkg_path(generated_apkg_path)と完全一致する場合
            # だけmark_exportedを呼ぶ。DailyConversation等、別の入力元を
            # 処理した際に誤って無関係なストックを出力済みにしてしまう事故を
            # 防ぐための二重チェック(「DailyConversationのTTS生成でストックの
            # 単語が意図せず出力済みになった」という報告への対応)。
            if snap_word and generation_error is None:
                tracked_path, tracked_items = snap_word
                if tracked_path == generated_apkg_path:
                    word_stock.mark_exported(tracked_items)
                    # 新規カードの位置(cards.due)の続き番号も同じだけ進める
                    # (2026-08-20追加。due_counter.pyの項を参照)。
                    due_counter.advance_next_due("word", len(tracked_items))
                    self.log(f"単語ストックの {len(tracked_items)} 件を出力済みにしました。")
                    self.refresh_word_stock_view()
                else:
                    self.log(
                        "(単語ストックの出力済みマークは対象外です: "
                        "今回処理したapkgが、まとめて出力した時点のapkgと異なるため)"
                    )
                if self._pending_word_stock_items is snap_word:
                    self._pending_word_stock_items = None
            if snap_shuujuku and generation_error is None:
                tracked_path, tracked_items = snap_shuujuku
                if tracked_path == generated_apkg_path:
                    shuujuku_stock.mark_exported(tracked_items)
                    # Numフィールドの続き番号を今回の件数分だけ進める
                    # (2026-07-28追加。次回「まとめてノート一覧に出力」した
                    # 時に、今回Ankiへ実際に取り込んだ番号と重複しないため)。
                    shuujuku_stock.advance_next_num(len(tracked_items))
                    self.log(f"習熟用ストックの {len(tracked_items)} 件を出力済みにしました。")
                    self.refresh_shuujuku_stock_view()
                else:
                    self.log(
                        "(習熟用ストックの出力済みマークは対象外です: "
                        "今回処理したapkgが、まとめて出力した時点のapkgと異なるため)"
                    )
                if self._pending_shuujuku_stock_items is snap_shuujuku:
                    self._pending_shuujuku_stock_items = None
            if snap_grammar_multi and generation_error is None:
                tracked_path, tracked_items = snap_grammar_multi
                if tracked_path == generated_apkg_path:
                    grammar_multi_stock.mark_exported(tracked_items)
                    # 新規カードの位置(cards.due)の続き番号も同じだけ進める
                    # (2026-08-20追加。due_counter.pyの項を参照)。
                    due_counter.advance_next_due("grammar_multi", len(tracked_items))
                    self.log(f"Grammar Multiストックの {len(tracked_items)} 件を出力済みにしました。")
                    self.refresh_ai_ask_stock_view()
                else:
                    self.log(
                        "(Grammar Multiストックの出力済みマークは対象外です: "
                        "今回処理したapkgが、まとめて出力した時点のapkgと異なるため)"
                    )
                if self._pending_grammar_multi_stock_items is snap_grammar_multi:
                    self._pending_grammar_multi_stock_items = None
            if snap_daily_due and generation_error is None:
                # DailyConversationはストックを持たない(出力済みの記録は
                # スプレッドシート側)ので、位置の続き番号だけをここで進める。
                tracked_path, tracked_count = snap_daily_due
                if tracked_path == generated_apkg_path:
                    due_counter.advance_next_due("daily", tracked_count)
                    self.log(
                        f"DailyConversationの新規カードの位置を {tracked_count} 件分進めました"
                        f"(次回の開始番号: {due_counter.get_next_due('daily')})。"
                    )
                else:
                    self.log(
                        "(DailyConversationの位置の続き番号は対象外です: "
                        "今回処理したapkgが、デッキを生成した時点のapkgと異なるため)"
                    )
                if self._pending_daily_due_advance is snap_daily_due:
                    self._pending_daily_due_advance = None

            # ④のTTS音声生成が完了したノート一覧は「出力済み」として一覧から
            # 消す(2026-07-28追加。「ノート一覧に入っているものをTTSで出力
            # したら、その一覧から消える」という片桐の要望)。キャンセル時は
            # 処理が不完全なため消さず、次回の②③④再開に備えて現在の状態を
            # 記憶しておく(mark_exported対象の_pending_*_stock_itemsが上で
            # Noneに変わった分だけでも_tab_output_stateを最新化しておかないと、
            # 別タブへ切り替えてから戻った際に消費済みの古い状態が復元されて
            # しまうため)。
            if result.cancelled:
                self._snapshot_tab_output_state(generated_tab_key)
            else:
                self._clear_tab_output_state(generated_tab_key)
            # 一括出力タブの要約は各ストックの残り件数から作っているので、
            # 出力済みマークを付けた後に数え直す(2026-08-20追加)。
            self.refresh_bulk_view()

            if generation_error is not None:
                status = "エラーにより途中まで"
            else:
                status = "キャンセルにより途中まで" if result.cancelled else "完了"
            self.log(
                f"\n{status}: 新規生成 {result.processed} 件 / 既に音声あり(スキップ) "
                f"{skipped_has_audio} 件 / 空欄スキップ {skipped_empty} 件"
            )
            self.log(f"出力ファイル: {generated_output_path}")
            self._save_current_config()

            # エラーで止まった場合は、スプレッドシートにも出力済みの印を付けない
            # (音声が付いていない行があるため。直してから④をやり直す前提)
            if matched_sheet_ids and generation_error is None:
                self._update_sheets_export_status(matched_sheet_ids)

            if generation_error is not None:
                self.log(f"エラー: {generation_error}")
                messagebox.showerror(
                    "エラー(途中まで出力しました)",
                    f"{generation_error}\n\n"
                    f"{result.processed} 件の音声を作った時点までの内容で出力しました:\n"
                    f"{generated_output_path}\n\n"
                    "ストック・スプレッドシートの出力済みの印は付けていません。\n\n"
                    "このまま④をやり直すと、最初から全部作り直します(料金もかかります)。"
                    "続きから作る場合は、上の出力ファイルを「apkgインポート」タブで"
                    "読み込んで④を実行してください(音声が入ったフィールドは飛ばします)。",
                )
            elif result.cancelled:
                messagebox.showinfo(
                    "中断", f"キャンセルされました。{result.processed} 件を処理した時点までの内容で出力しました。"
                )
            else:
                if self.auto_open_anki_var.get():
                    try:
                        self.log("出力apkgをAnkiに渡します(取り込み画面を開きます)...")
                        tts_core.open_with_default_player(generated_output_path)
                    except Exception as e:  # noqa: BLE001
                        self.log(f"Ankiでの自動オープンに失敗しました: {e}")
                messagebox.showinfo("完了", "TTS音声の追加が完了しました。")
        except Exception as e:  # noqa: BLE001
            self.log(f"エラー: {e}")
            messagebox.showerror("エラー", str(e))
        finally:
            if col is not None:
                try:
                    col.close()
                except Exception as e:  # noqa: BLE001
                    self.log(f"コレクションのクローズに失敗しました: {e}")
            self.generate_btn.configure(state="normal")
            self.cancel_btn.configure(state="disabled")
            self._set_source_tabs_enabled(True)

    def _update_sheets_export_status(self, sheet_row_ids: list):
        """処理済みノートに対応するスプレッドシート行を「Anki出力済み」にマークする。
        実書き込み前に必ず確認ダイアログを挟む(取り消せない外部操作のため)。"""
        credentials_path = os.environ.get("SHEETS_WRITER_CREDENTIALS", "")
        if not credentials_path:
            self.log(
                "SHEETS_WRITER_CREDENTIALS が未設定のため、スプレッドシートの更新をスキップしました。"
            )
            return
        if not self.sheets_spreadsheet_id_var.get():
            self.log("スプレッドシートIDが未入力のため、スプレッドシートの更新をスキップしました。")
            return

        if not messagebox.askyesno(
            "スプレッドシート更新の確認",
            f"{len(sheet_row_ids)} 件のスプレッドシート行を「Anki出力済み」にマークします。\n"
            "よろしいですか?(この操作は取り消せません)",
        ):
            self.log("スプレッドシートの更新をキャンセルしました。")
            return

        try:
            result = sheets_writer.mark_rows_as_exported(
                spreadsheet_id=self.sheets_spreadsheet_id_var.get(),
                sheet_name=self.sheets_sheet_name_var.get(),
                row_ids=sheet_row_ids,
                credentials_path=credentials_path,
                dry_run=False,
                log=self.log,
            )
            self.log(
                f"スプレッドシート更新完了: 成功 {len(result.succeeded)} 件 / "
                f"見つからず {len(result.failed)} 件"
            )
        except sheets_writer.SheetsWriterError as e:
            self.log(f"スプレッドシートの更新に失敗しました: {e}")
            messagebox.showerror("エラー", f"スプレッドシートの更新に失敗しました:\n{e}")


def _show_startup_error(exc: BaseException) -> None:
    """起動できなかった理由を知らせる(2026-10-26)。

    ANKI出力ツール.bat は pythonw で起動するためコンソールが無く、起動時の例外
    (設定ファイルが同期中で読めない等)が起きると、何も表示されずに終わっていた。
    """
    message = (
        "ANKI出力ツールを起動できませんでした。\n\n"
        f"{type(exc).__name__}: {exc}\n\n"
        "Googleドライブの同期中にファイルが使用中だった場合は、少し待ってから"
        "もう一度起動してください。"
    )
    try:
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror("ANKI出力ツール", message, parent=root)
        root.destroy()
    except Exception:  # noqa: BLE001
        print(message, file=sys.stderr)


if __name__ == "__main__":
    try:
        app = AnkiTTSApp()
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        _show_startup_error(e)
        sys.exit(1)
    app.mainloop()
