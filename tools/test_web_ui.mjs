// tools/test_web_ui.mjs
// ---------------------------------------------------------------------------
// docs/index.html + app.js を jsdom 上で実際に動かし、画面操作の一通り
//   [単語タブ]       単語入力 → AI生成 → ストック表示 → プレビュー → .apkg 出力 → 削除
//   [AIに質問タブ]   質問入力 → AI生成(3問+習熟用4問目) → ストック表示 → プレビュー →
//                     .apkg 出力 → 削除
//   [習熟用(音読)タブ] AIに質問の4問目として自動追加されたことの確認 → プレビュー →
//                     .apkg 出力(出力後にストックが空になり、続き番号が進むこと) → 削除
//   [DailyConversationタブ] Googleログイン → 英文入力 → AI添削 → シートへ追記 →
//                     未出力行の一覧 → プレビュー → .apkg 出力 → シートの
//                     「Anki出力済み」マーク → 一覧から除外
// が動くことを確認する。
//
// 【Gemini API / Sheets API / Googleログインは呼ばない】
// fetch をモックして固定の応答を返し、Google Identity Services も
// window.google の偽実装に差し替えるため、APIキーも割り当ても実データも
// 一切消費しない。逆に言うと「実際のGeminiが期待どおりのJSONを返すか」
// 「実際のシートのヘッダーが想定どおりか」はこのテストの対象外で、
// そこは実機での確認が必要。
//
// 【使い方】
//   cd tools && npm install && node test_web_ui.mjs

import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createRequire } from 'node:module';
import { JSDOM } from 'jsdom';

const require = createRequire(import.meta.url);
const HERE = dirname(fileURLToPath(import.meta.url));
const DOCS = join(dirname(HERE), 'docs');

let failures = 0;
const ok = (m) => console.log(`  ✅ ${m}`);
const fail = (m) => { console.error(`  ❌ ${m}`); failures += 1; };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// AI が返す想定の応答(実際の Gemini の出力形式に合わせている)
const FAKE_WORD_CARD = {
  reading: '/<b>ˈsleɪ</b>tɪd/',
  pos: 'adj. (Past Participle)',
  meaning: '予定されている',
  example: 'The update is <b>slated</b> for release.<br>Ex1. It is <b>slated</b>.',
  example_ja: 'その更新は公開が予定されている。<br>予定されている。',
  example_blank: 'The update is ------- for release.',
  note: '【語源】slate に由来する。',
};

const FAKE_GRAMMAR_MULTI_NOTES = [
  {
    pattern: '選択問題',
    question: "空所に入る最も適切な語を選択肢から選びなさい。'She showed great ___.'",
    choices: [{ opt: 'A', text: 'patient' }, { opt: 'B', text: 'patience' }, { opt: 'C', text: 'patiently' }],
    answer: 'patience',
    correct_opt: 'B',
    // 2026-08-21: プロンプトが指示するとおり学習対象語を <b> で囲んだ形。
    // このノートだけ ExampleBlank が埋まり、「4. 例文穴埋め」が生える。
    examples: [['She has a lot of <b>patience</b>.', '彼女は忍耐力がある。']],
    why: '空所には名詞が入ります。',
    whynot: [{ opt: 'A', reason: 'patient は形容詞。' }, { opt: 'C', reason: 'patiently は副詞。' }],
  },
  {
    pattern: '誤り訂正問題',
    question: "次の英文を訂正してください。'I go to school yesterday.'",
    choices: [], answer: 'I went to school yesterday.', correct_opt: '',
    examples: [], why: '過去の出来事なので過去形にします。', whynot: [],
  },
  {
    pattern: '記述式・書き換え問題',
    question: '次の2文を1文にまとめてください。',
    choices: [], answer: 'It was raining, but we went out anyway.', correct_opt: '',
    examples: [], why: '逆接のbutで結びます。', whynot: [],
  },
];

// 「AIに質問」の応答に意味・本質問題が入った形(2026-10-07追加)。
// 1件目は採用され、2件目は接尾辞が対象なので捨てられる。
const FAKE_MEANING_ITEMS = [
  {
    target: 'otherwise',
    question: '「unless otherwise instructed(別段の指示がない限り)」における otherwise の本質的な意味として、最も適切なものを1つ選びなさい。',
    choices: [
      { opt: 'A', text: 'そうではない状況では(さもないと)' },
      { opt: 'B', text: 'その指示された内容とは別の方法・方向で' },
      { opt: 'C', text: 'これまでのすべての手順に従って忠実に' },
    ],
    correct_opt: 'B',
    core_image: 'other(別の)+ wise(方向・様態)が原義。',
    whynot: [{ opt: 'A', reason: '「さもないと」は別の用法。' }, { opt: 'C', reason: '指示に従う意味ではない。' }],
    example_en: 'You must wear a helmet unless <b>otherwise</b> instructed.',
    example_ja: '別段の指示がない限り、ヘルメットを着用しなければならない。',
  },
  {
    target: '-ce',
    question: '「difference(違い)」の語尾 -ce の本質的な働きとして、最も適切なものを1つ選びなさい。',
    choices: [{ opt: 'A', text: '状態' }, { opt: 'B', text: '動作' }, { opt: 'C', text: '人' }],
    correct_opt: 'A',
    core_image: '...',
    whynot: [],
    example_en: 'It makes a <b>difference</b>.',
    example_ja: '違いを生む。',
  },
];
/** 「AIに質問」に送ったリクエスト本文(JSONに限定して頼んでいるかを確かめる)。 */
let lastGrammarMultiBody = null;

// AIに質問タブの「4問目」(習熟用/音読)としてGeminiが返す想定の応答。
const FAKE_SHUUJUKU_ITEM = {
  pattern: "She doesn't 動詞",
  meaning: '三人称単数の否定文',
  examples: [["She doesn't like coffee.", '彼女はコーヒーが好きではない。']],
  expl: "三人称単数の否定は doesn't を使う。",
};

// DailyConversationタブの「③ .apkgをダウンロード」で、カード化された行
// ごとに自動生成される習熟用(音読)候補としてGeminiが返す想定の応答。
const FAKE_SHUUJUKU_FROM_ROW = {
  pattern: 'She 動詞(三単現)',
  meaning: '三人称単数現在形の動詞にはsを付ける',
  examples: [['She works every day.', '彼女は毎日働く。']],
  expl: '主語が三人称単数のときは動詞にsを付ける。',
};

// 習熟用タブの入力欄(2026-08-06追加)で、正しい英文から生成される想定の応答。
// 入力文そのものは app.js 側が examples の先頭に置くので、Geminiからは
// その日本語訳(sentence_ja)と「別の例文2つ」だけを受け取る。
const FAKE_SHUUJUKU_FROM_SENTENCE = {
  pattern: 'have been 動詞ing since 時点',
  sentence_ja: '私は2020年からここで働いています。',
  meaning: '過去のある時点から現在まで続いている動作',
  examples: [
    ["She has been studying French since April.", '彼女は4月からフランス語を勉強しています。'],
    ['They have been waiting since noon.', '彼らは正午から待っています。'],
  ],
  expl: 'since の後には「時点」、for の後には「期間」が来る。',
};

// 単語・句動詞など「完全な文ではないもの」を入力したときの応答(2026-08-06追加)。
// 文と違い sentence_ja は無く、examples は3つ(入力そのものは文ではないので
// 例文に流用できないため、すべて生成された文になる)。
const FAKE_SHUUJUKU_FROM_PHRASE = {
  pattern: '主語 give up 動名詞',
  meaning: '(習慣・行為)をやめる、断念する',
  examples: [
    ['He gave up smoking after his doctor warned him.', '彼は医師に注意されてタバコをやめた。'],
    ['The team never gave up defending their title.', 'そのチームは王座の防衛を決して諦めなかった。'],
    ['I gave up trying to fix the printer myself.', '自分でプリンターを直そうとするのはやめた。'],
  ],
  expl: 'give up の後ろに動詞を続けるときは to 不定詞ではなく動名詞になる。',
};

// 習熟用タブの入力欄に「正しい文1つ + 誤りのある文1つ」を入れたときの
// 添削応答(正しい方だけがカードになることを確認するため)。
// 誤りのある文はテストから差し替えられるようにしてある——DailyConversationへの
// 二重転記を防ぐ仕組みは「一度転記した文は二度と転記しない」ので、別の判定
// (入力欄への部分一致)を確かめるには未転記の文が要るため。
let fakeErrorSentence = "She don't like coffee.";
const fakeMixedCorrections = () => [
  {
    original: "I've been working here since 2020.",
    corrected: "I've been working here since 2020.",
    explanation: '誤りはありません。',
    category: '誤りなし',
    similar_expressions: [],
    grammar_score: 100,
    naturalness_score: 95,
    comprehensibility_score: 100,
    score_comment: '問題ありません。',
  },
  {
    original: fakeErrorSentence,
    corrected: "She doesn't like coffee.",
    explanation: '三人称単数の否定は doesn\'t を使います。',
    category: '文法',
    similar_expressions: [],
    grammar_score: 50,
    naturalness_score: 60,
    comprehensibility_score: 90,
    score_comment: '時制と人称に注意。',
  },
];

// DailyConversationタブの添削で Gemini が返す想定の応答(構造化出力なので
// 生のJSON配列がそのまま text に入る。```json フェンスは付かない)。
const FAKE_CORRECTIONS = [{
  original: 'I go to the park yesterday.',
  corrected: 'I went to the park yesterday.',
  explanation: '過去の出来事なので過去形にします。',
  category: '文法',
  similar_expressions: [{ expression: 'I visited the park yesterday.', note: 'visit は少し硬い。' }],
  grammar_score: 60,
  naturalness_score: 70,
  comprehensibility_score: 90,
  score_comment: '時制の誤りが1点。',
}];

// ---------------------------------------------------------------------------
// 「添削結果」スプレッドシートの偽実装(メモリ上の2次元配列)。
// Sheets API のうち、このアプリが使う4つの操作だけを再現する:
//   GET  values/<sheet>          … 全行取得(fetchPendingRows)
//   GET  values/<sheet>!1:1      … ヘッダー行(appendCorrectionRows/markRowsAsExported)
//   GET  values/<sheet>!A2:A     … ID列(markRowsAsExported)
//   POST values/<sheet>:append   … 新規行の追記
//   POST values:batchUpdate      … 「Anki出力済み」列への書き込み
// ---------------------------------------------------------------------------
const SHEET_HEADERS = [
  'ID', '日時', '原文', '添削後', '解説', 'カテゴリ',
  '類似表現(英文)', '類似表現(解説)',
  '文法スコア', '自然さスコア', '伝わりやすさスコア', 'スコア解説', 'Anki出力済み',
];
const EXPORTED_COL = SHEET_HEADERS.indexOf('Anki出力済み'); // = 12 (列M)

let sheetRows = [];
function resetFakeSheet() {
  sheetRows = [
    // 未出力・誤りあり → カード化の対象
    ['id-a', '2026-07-28 09:00:00', 'She don\'t like coffee.', 'She doesn\'t like coffee.',
      '三人称単数の否定は doesn\'t。', '語彙', 'She dislikes coffee.', 'dislike は硬め。',
      '55', '65', '85', '主語と動詞の一致。', ''],
    // 未出力だがカテゴリが「誤りなし」→ 一覧には出るが .apkg には含まれない
    ['id-b', '2026-07-28 09:01:00', 'This is fine.', 'This is fine.',
      '誤りはありません。', '誤りなし', '', '', '100', '100', '100', '問題なし。', ''],
    // 既に出力済み → 一覧に出てこない
    ['id-c', '2026-07-20 09:00:00', 'Already done.', 'Already done.',
      '', '文法', '', '', '', '', '', '', '2026-07-20 10:00:00'],
  ];
}
resetFakeSheet();

/** `添削結果!M2` のようなA1表記を {col, row}(0始まり列 / 1始まり行)にする。 */
function parseA1(range) {
  const m = /!([A-Z]+)(\d+)$/.exec(range);
  const col = [...m[1]].reduce((acc, ch) => acc * 26 + (ch.charCodeAt(0) - 64), 0) - 1;
  return { col, row: Number(m[2]) };
}

// 複数端末間の同期で使う隠しタブ(_AppSync)の偽実装(2026-10-26追加)。
// 以前はUIテストが同期を一度も通しておらず、app.js で同期の関数を import し
// 忘れても気づけなかった(同期を押すたびに ReferenceError になる状態だった)。
let syncSheetExists = false;
let syncValues = [];
let syncWrites = 0;

function handleSheetsRequest(url, init) {
  const decoded = decodeURIComponent(String(url));
  const method = init.method || 'GET';
  if (method === 'PUT' && decoded.includes('_AppSync!')) {
    syncValues = JSON.parse(init.body).values;
    syncWrites += 1;
    return {};
  }
  if (method === 'GET' && decoded.includes('?fields=sheets.properties.title')) {
    return {
      sheets: [{ properties: { title: '添削結果' } },
        ...(syncSheetExists ? [{ properties: { title: '_AppSync' } }] : [])],
    };
  }
  if (method === 'GET' && decoded.includes('_AppSync!')) return { values: syncValues };
  if (method === 'POST' && /:batchUpdate$/.test(decoded) && !decoded.includes('values:batchUpdate')) {
    syncSheetExists = true; // addSheet
    return {};
  }
  if ((init.method || 'GET') === 'POST') {
    const body = JSON.parse(init.body);
    if (decoded.includes(':append')) {
      sheetRows.push(...body.values);
      return { updates: { updatedRows: body.values.length } };
    }
    if (decoded.includes('values:batchUpdate')) {
      for (const d of body.data) {
        const { col, row } = parseA1(d.range);
        sheetRows[row - 2][col] = d.values[0][0]; // 1行目はヘッダー
      }
      return { totalUpdatedCells: body.data.length };
    }
    throw new Error(`想定外のSheets POST: ${decoded}`);
  }
  if (decoded.includes('!1:1')) return { values: [SHEET_HEADERS] };
  if (/!A2:A$/.test(decoded)) return { values: sheetRows.map((r) => [r[0]]) };
  return { values: [SHEET_HEADERS, ...sheetRows] };
}

console.log('Web版UIの通し動作テスト(jsdom / Gemini APIはモック)\n');

// --- ページを読み込む ---
const html = readFileSync(join(DOCS, 'index.html'), 'utf8');
const dom = new JSDOM(html, {
  // ?tools=1 で開く(2026-12-08)。ふだん開いた時は「予定と判断」の画面だけが出て、
  // このファイルが確かめるタブ(単語〜一括出力)は ?tools=1 の時だけ出るため。
  // 予定の画面そのものは test_coach_ui.mjs が確かめる。
  url: 'http://localhost:8000/?tools=1',
  runScripts: 'outside-only',
  pretendToBeVisual: true,
});
const { window } = dom;

// ブラウザ相当のグローバルを用意する(app.js は module として自前で読み込む)
globalThis.window = window;
globalThis.document = window.document;
globalThis.localStorage = window.localStorage;
globalThis.HTMLElement = window.HTMLElement;
globalThis.confirm = () => true;
globalThis.alert = () => {};
window.confirm = globalThis.confirm;
window.alert = globalThis.alert;
// jsdom の window.crypto は getter のみで代入できないため、
// guid.js が使う crypto.subtle を Node のものに差し替える
Object.defineProperty(window, 'crypto', { value: globalThis.crypto, configurable: true });

// index.html が CDN から読む sql.js / JSZip は Node 側の実体を割り当てる。
// apkg.js は locateFile に CDN の URL を渡すが、Node ではそれをローカルパスと
// して開こうとして失敗するため、テスト時は locateFile を無視して
// node_modules 同梱の wasm を使わせる(ブラウザ実行時はCDNで正しく動く)。
const realInitSqlJs = require('sql.js');
window.initSqlJs = () => realInitSqlJs();
window.JSZip = require('jszip');
globalThis.initSqlJs = window.initSqlJs;
globalThis.JSZip = window.JSZip;

// Google Identity Services (accounts.google.com/gsi/client) は jsdom では
// 読み込めないため、window.google を偽実装で先に用意しておく。
// sheets.js の loadGisScript() は window.google?.accounts?.oauth2 が既にあれば
// スクリプトを注入せず即座に解決するので、これだけで本番と同じ経路を通る。
let tokenRequests = 0;
let lastTokenPrompt = null;
window.google = {
  accounts: {
    oauth2: {
      initTokenClient: (config) => {
        const client = {
          ...config,
          requestAccessToken({ prompt } = {}) {
            tokenRequests += 1;
            lastTokenPrompt = prompt;
            client.callback({ access_token: 'ya29.fake-access-token', expires_in: 3600 });
          },
        };
        return client;
      },
    },
  },
};
globalThis.google = window.google;

// <dialog> は jsdom が未実装なので最小限の代替を入れる
window.HTMLDialogElement = window.HTMLElement;
const dlg = window.document.getElementById('preview-dialog');
let dialogOpened = false;
dlg.showModal = () => { dialogOpened = true; };
dlg.close = () => { dialogOpened = false; };

// --- fetch のモック(共有アセットはローカルから、Gemini は固定応答) ---
// 質問文に「選択問題」を含む場合はGrammar Multiの3問応答、それ以外は単語
// カードの応答を返す(呼び出し元のプロンプトを見て判別するのではなく、
// 単語タブ/AIに質問タブでそれぞれ別のテスト区間から呼ぶため、フラグで
// 切り替える方が単純で確実)。
/**
 * バッチ生成(2026-08-06)の応答をでっち上げる。
 *
 * 単語カード・習熟用(DailyConversation由来)は「N件をまとめて1回で投げ、
 * index 付きのJSON配列で受け取る」形になったため、モックも要求された件数に
 * 合わせた配列を返す必要がある。件数はプロンプト内の `[1] ` `[2] ` … という
 * 通し番号から数える(app.js側が組み立てる書式に依存するので、書式を変えたら
 * ここも追従すること)。
 */
function fakeBatchArray(requestBody, template) {
  const prompt = typeof requestBody === 'string' ? requestBody : '';
  const count = Math.max(1, (prompt.match(/\\n\[\d+\]/g) || []).length);
  return Array.from({ length: count }, (_, i) => ({ index: i + 1, ...template }));
}

/** 直近の「単語・句動詞からのカード生成」リクエスト本文(例文数の検証に使う)。 */
let lastPhrasePrompt = '';
/** 直近の添削リクエスト本文(全部大文字の自動修正の検証に使う)。 */
let lastCorrectionPrompt = '';

let geminiMode = 'word';
let geminiCalls = 0;
/** Gemini TTS へのリクエスト(URL と本文)。音声エンジンのテストで中身を確かめる。 */
const geminiTtsRequests = [];
/** true の間、Gemini TTS は1日の上限(429)を返す([37]) */
let geminiTtsDailyQuota = false;
/** この名前のモデルへの文章生成は 503(混雑)を返す([38]、2026-11-13) */
let geminiOverloadedModel = '';
/** 文章生成で実際に呼ばれたモデル名(順番) */
const geminiTextModelsUsed = [];

/** Gemini TTS が返す想定の WAV(24kHz・モノラル・16bit、0.1秒の正弦波・振幅0.5)。 */
const FAKE_WAV_BASE64 = (() => {
  const rate = 24000;
  const n = 2400;
  const buf = Buffer.alloc(44 + n * 2);
  buf.write('RIFF', 0); buf.writeUInt32LE(36 + n * 2, 4); buf.write('WAVE', 8);
  buf.write('fmt ', 12); buf.writeUInt32LE(16, 16); buf.writeUInt16LE(1, 20); buf.writeUInt16LE(1, 22);
  buf.writeUInt32LE(rate, 24); buf.writeUInt32LE(rate * 2, 28); buf.writeUInt16LE(2, 32); buf.writeUInt16LE(16, 34);
  buf.write('data', 36); buf.writeUInt32LE(n * 2, 40);
  for (let i = 0; i < n; i += 1) buf.writeInt16LE(Math.round(Math.sin(i / 10) * 16384), 44 + i * 2);
  return buf.toString('base64');
})();
// 添削(correctEnglishText)呼び出しだけを数える別カウンタ(2026-07-29追加)。
// onDailyCorrect()が添削の後に続けて習熟用(音読)候補生成も呼ぶようになり、
// geminiCallsの値だけでは「添削が正確に1回だけ呼ばれたか」を、両呼び出しが
// 同一tick内で連続して起こりうる(pollingでの中間状態観測がレースする)ため
// 判定できなくなった。添削のリクエストボディだけが`system_instruction`
// (構造化出力/JSON Mode)を含む(docs/lib/gemini.jsのcorrectEnglishText参照)
// ことを目印に区別する。
let correctionCalls = 0;
let sheetsCalls = 0;
globalThis.fetch = async (url, init = {}) => {
  const u = String(url);
  if (u.startsWith('./') || u.startsWith('http://localhost')) {
    const rel = u.replace('http://localhost:8000/', '').replace(/^\.\//, '');
    const body = readFileSync(join(DOCS, rel), 'utf8');
    return { ok: true, status: 200, text: async () => body };
  }
  if (u.includes('generativelanguage.googleapis.com')) {
    // Gemini TTS(音声合成、2026-10-05追加)。テキスト生成とは別に数え、
    // 他のセクションの geminiCalls の期待値に影響させない。
    if (typeof init.body === 'string' && init.body.includes('"responseModalities":["AUDIO"]')) {
      geminiTtsRequests.push({ url: u, body: JSON.parse(init.body) });
      if (geminiTtsDailyQuota) {
        // 無料枠の1日の上限(実際の応答と同じ形)
        const detail = JSON.stringify({ error: { code: 429, status: 'RESOURCE_EXHAUSTED',
          message: 'You exceeded your current quota, please check your plan and billing details.',
          details: [{ '@type': 'type.googleapis.com/google.rpc.QuotaFailure', violations: [{
            quotaId: 'GenerateRequestsPerDayPerProjectPerModel-FreeTier',
            quotaDimensions: { model: 'gemini-3.8-flash-tts', location: 'global' }, quotaValue: '10' }] }] } });
        return { ok: false, status: 429, text: async () => detail };
      }
      return {
        ok: true,
        status: 200,
        json: async () => ({
          candidates: [{ content: { parts: [{ inlineData: { mimeType: 'audio/wav', data: FAKE_WAV_BASE64 } }] } }],
        }),
      };
    }
    const calledModel = decodeURIComponent((u.match(/models\/([^:]+):/) || [])[1] || '');
    geminiTextModelsUsed.push(calledModel);
    if (geminiOverloadedModel && calledModel === geminiOverloadedModel) {
      return { ok: false, status: 503, text: async () => '{"error":{"code":503,"message":"This model is currently experiencing high demand.","status":"UNAVAILABLE"}}' };
    }
    geminiCalls += 1;
    const isCorrectionRequest = typeof init.body === 'string' && init.body.includes('system_instruction');
    if (isCorrectionRequest) {
      correctionCalls += 1;
      lastCorrectionPrompt = init.body;
    }
    // grammar_multi モードでは、onAiAskGenerate()が「3問生成」の後に続けて
    // 「習熟用4問目」も生成するため、1回目と2回目で別の応答を返す必要がある
    // (呼び出し順は実装上always 3問→4問目の順で固定)。
    let text;
    if (geminiMode === 'grammar_multi') {
      text = geminiCalls === 1 ? JSON.stringify(FAKE_GRAMMAR_MULTI_NOTES) : JSON.stringify(FAKE_SHUUJUKU_ITEM);
    } else if (geminiMode === 'grammar_multi_meaning') {
      // 2026-10-07からの応答の形({problems, meaning})。上の 'grammar_multi' は
      // 以前の形(3問の配列だけ)のままにしてあり、そちらも読めることを兼ねて確かめる。
      if (geminiCalls === 1) {
        lastGrammarMultiBody = JSON.parse(init.body);
        text = JSON.stringify({ problems: FAKE_GRAMMAR_MULTI_NOTES, meaning: FAKE_MEANING_ITEMS });
      } else {
        text = JSON.stringify(FAKE_SHUUJUKU_ITEM);
      }
    } else if (geminiMode === 'correction') {
      // onDailyCorrect()は添削の後、続けて追記した行(「誤りなし」を除く)
      // をまとめて習熟用(音読)候補としても生成する。添削リクエストにだけ
      // system_instructionが付くので、それで判別する(呼び出し順のカウントに
      // 依存しない。連続する2呼び出しが同一tick内で起こりレースするため)。
      text = isCorrectionRequest
        ? JSON.stringify(FAKE_CORRECTIONS)
        : JSON.stringify(fakeBatchArray(init.body, FAKE_SHUUJUKU_FROM_ROW));
    } else if (geminiMode === 'shuujuku_sentence') {
      // 習熟用タブの入力欄(2026-08-06)。まず添削(構造化出力)で正誤を判定し、
      // 「誤りなし」の文だけカード生成を呼ぶ、という2段構えを再現する。
      // 単語・句動詞(完全な文でないもの)は添削を通さず別のプロンプトへ回るので、
      // どちらのカード生成かはプロンプト本文で見分ける。
      if (isCorrectionRequest) {
        text = JSON.stringify(fakeMixedCorrections());
      } else {
        const isPhrase = typeof init.body === 'string' && init.body.includes('完全な文ではないもの');
        // 例文の本数はプロンプトで指示する契約なので、送られた本文を控えておき
        // 「何個作れと指示したか」をテスト側で検証できるようにする(モックが
        // 返す配列の長さを見ても、それはモック自身の値でしかない)。
        if (isPhrase) lastPhrasePrompt = init.body;
        // 単語・句動詞は入力が何件でも「まとめて1枚」なので、配列ではなく
        // オブジェクトを1つ返す(2026-08-06に1件=1枚から変更)。
        text = isPhrase
          ? JSON.stringify(FAKE_SHUUJUKU_FROM_PHRASE)
          : JSON.stringify(fakeBatchArray(init.body, FAKE_SHUUJUKU_FROM_SENTENCE));
      }
    } else {
      text = JSON.stringify(fakeBatchArray(init.body, FAKE_WORD_CARD));
    }
    return {
      ok: true,
      status: 200,
      json: async () => ({ candidates: [{ content: { parts: [{ text }] } }] }),
    };
  }
  if (u.includes('sheets.googleapis.com')) {
    sheetsCalls += 1;
    return { ok: true, status: 200, json: async () => handleSheetsRequest(u, init) };
  }
  throw new Error(`想定外のfetch: ${u}`);
};
window.fetch = globalThis.fetch;

// ダウンロードを捕まえる(実ファイルは書き出さず、Blob だけ受け取る)
let downloaded = null;
globalThis.URL.createObjectURL = (blob) => { downloaded = blob; return 'blob:test'; };
globalThis.URL.revokeObjectURL = () => {};
window.URL.createObjectURL = globalThis.URL.createObjectURL;
window.URL.revokeObjectURL = globalThis.URL.revokeObjectURL;
window.HTMLAnchorElement.prototype.click = () => {};

localStorage.clear();

// --- app.js を読み込む(内部で共有アセットの取得が走る) ---
console.log('[1] ページ初期化');
await import(new URL('../docs/app.js', import.meta.url));
await sleep(300);

const $ = (id) => window.document.getElementById(id);

if ($('word-stock-empty').hidden === false) ok('起動直後は「カードがありません」を表示');
else fail('起動直後の空表示がおかしい');

// init() は bindEvents() を先頭で呼ぶ。以前は bindEvents() 内の
// `$('id').addEventListener(...)` が1つでも失敗すると init() の残り全部が
// 実行されず(2026-08-06、index.html と app.js の版が食い違って発生)、
// 「⋮メニューが開かない」「ログイン設定が空だと言われる」という
// 一見無関係な症状が同時に出た。init() が最後まで進んだことの目印として、
// bindEvents() より後で入るWorker URLの既定値を確認する。
if ($('oauth-worker-url').value.startsWith('https://')) {
  ok('init()がbindEvents()の先で止まらず、ログイン維持用WorkerのURLの既定値が入る');
} else {
  fail(`init()が途中で止まっている可能性がある(oauth-worker-url: ${JSON.stringify($('oauth-worker-url').value)})`);
}

{
  // 日本語の文の途中で改行すると、ブラウザはそこを空白として表示する
  // (2026-11-13、公開した画面で「このモデルに␣切り替えて」と見えて気づいた。
  //  その時点で index.html 全体に81か所あった)。コメントの中は表示されないので除く。
  const html = readFileSync(join(DOCS, 'index.html'), 'utf8').replace(/<!--[\s\S]*?-->/g, '');
  const cjk = '[\\u3000-\\u30ff\\u4e00-\\u9fff\\uff00-\\uffef]';
  const breaks = html.match(new RegExp(`${cjk}\\r?\\n[ \\t]+${cjk}`, 'g')) || [];
  if (breaks.length === 0) ok('index.html の日本語の文の途中に改行が無い(余計な空白が出ない)');
  else fail(`index.html の日本語の文の途中に改行が ${breaks.length} か所ある(例: ${JSON.stringify(breaks[0])})`);
}

if ($('settings').hidden === true && $('main-content').hidden === false) {
  ok('起動直後は設定が隠れ、通常画面(タブ)が表示されている');
} else {
  fail('起動直後の設定/通常画面の表示状態がおかしい');
}

// ?tools=1 の時は今までのタブが出て、予定の画面は隠れる(2026-12-08)。
// ヘッダーには逆向きの「予定 ↗」(別のタブで ? 無しへ)が出る。
{
  const toolsShown = $('tools-view') && !$('tools-view').hidden;
  const coachHidden = $('coach-view') && $('coach-view').hidden;
  if (toolsShown && coachHidden) ok('?tools=1 では今のタブが出て、予定の画面は隠れている');
  else fail(`?tools=1 の表示がおかしい(tools-view: ${$('tools-view')?.hidden}, coach-view: ${$('coach-view')?.hidden})`);
  const plan = $('header-open-plan');
  if (plan && !plan.hidden && plan.getAttribute('target') === '_blank' && plan.getAttribute('href') === './'
    && !$('header-open-tools').hidden === false) {
    ok('?tools=1 ではヘッダーに「予定 ↗」(target=_blank で ? 無し)が出て、「ツール ↗」は隠れる');
  } else {
    fail('?tools=1 のヘッダーの「予定 ↗」/「ツール ↗」がおかしい');
  }
  const activeTab = window.document.querySelector('.tab-btn.active')?.dataset.tab;
  if (activeTab === 'word') ok('?tools=1 で開いた直後は今までどおり「単語」タブ');
  else fail(`?tools=1 で開いた直後のタブがおかしい: ${activeTab}`);
}

// PC上のローカルTTSツールの起動ボタン(2026-08-19追加)。⚙設定の中だけに置いた
// ところ「ボタンが無い」と報告されたため、ヘッダーにも出した。PCでは見えて
// いること・リンク先がカスタムURLスキームであることを固定しておく
// (href が http://127.0.0.1 に戻ると、ツールが起動していないときに
//  「開けません」となるだけで起動できなくなる)。
{
  const launch = $('header-launch-tts');
  if (launch && launch.hidden === false
      && launch.getAttribute('href') === 'ankitts://start') {
    ok('PCではヘッダーにTTSツールの起動ボタンが出ており、ankitts: で起動する');
  } else {
    fail(`ヘッダーのTTSツール起動ボタンがおかしい(hidden=${launch && launch.hidden}, `
         + `href=${launch && launch.getAttribute('href')})`);
  }
}

// いま動いているapp.jsの版を画面に出す(2026-08-06追加)。GitHub PagesはHTMLを
// 約10分キャッシュするため、index.htmlが古いと古い`?v=`のapp.jsが読まれ、
// 「直したはずの挙動が直っていない」という食い違いが起きる(実際に発生した)。
// 版が画面にあれば真っ先に切り分けられる。
if ($('app-version').textContent.trim()) {
  ok('いま動いているapp.jsの版を⚙設定に表示する(キャッシュの切り分け用)');
} else {
  fail('版の表示が空のまま');
}

// モデル欄(2026-08-06に <input list>+<datalist> から <select> へ変更)。
// datalist は入力欄の文字に一致する候補しか出さないため、一度モデル名が
// 入っていると他のモデルへ切り替えられなかった(片桐からの指摘)。
{
  const sel = $('model');
  if (sel.tagName === 'SELECT') {
    ok('モデル欄は<select>(入力文字で候補が絞り込まれない)');
  } else {
    fail(`モデル欄が<select>でない: ${sel.tagName}`);
  }
  // 一覧を取得していない状態でも、保存済み/既定のモデルは選択できていること
  // (<select>は options に無い値を代入しても空になるため、ここが空だと
  //  APIに空のモデル名を送ってしまう)。
  // 既定は gemini-flash-latest(2026-10-05に gemini-2.0-flash から変更。
  // 2.0 は提供が終わっており、新しい端末で最初の生成が必ず失敗していた)。
  if (sel.value === 'gemini-flash-latest') {
    ok('一覧未取得でも既定のモデル(gemini-flash-latest)が選択されている');
  } else {
    fail(`起動直後のモデル: ${JSON.stringify(sel.value)}`);
  }
  if ([...sel.options].some((o) => o.value === '__custom__')) {
    ok('一覧に無いモデル名を入れるための「直接入力…」がある');
  } else {
    fail('「直接入力…」の選択肢が無い');
  }
}

// --- 設定の開閉(2026-07-28追加: 開いている間は通常画面を隠す) ---
console.log('\n[1.5] 設定の開閉');
$('settings-toggle').click();
if ($('settings').hidden === false && $('main-content').hidden === true) {
  ok('設定を開くと、通常画面(タブバー+タブの中身)が隠れる');
} else {
  fail('設定を開いても通常画面が隠れない');
}
$('settings-toggle').click();
if ($('settings').hidden === true && $('main-content').hidden === false) {
  ok('設定を閉じると、通常画面が元通り表示される');
} else {
  fail('設定を閉じても通常画面が復帰しない');
}

// --- APIキーを入力 ---
console.log('\n[2] APIキーの保存');
$('api-key').value = 'DUMMY-KEY-FOR-TEST';
$('api-key').dispatchEvent(new window.Event('change'));
if (localStorage.getItem('anki_tool_gemini_api_key') === 'DUMMY-KEY-FOR-TEST') {
  ok('APIキーが localStorage に保存される');
} else {
  fail('APIキーが保存されない');
}

async function dumpApkgAndCheck(blob, { expectedNoteCount, expectedCardCount,
  firstFieldEquals, tmpName, expectedOrdCounts, mediaCount = 0 }) {
  const zip = await window.JSZip.loadAsync(Buffer.from(await blob.arrayBuffer()));
  const names = Object.keys(zip.files).sort();
  // 音声を埋め込んだときは、音声ファイルが 0, 1, 2 … の名前で入る(mediaCount 個)。
  const expectedNames = [...Array.from({ length: mediaCount }, (_, i) => String(i)),
    'collection.anki2', 'media'].sort();
  if (names.join(',') === expectedNames.join(',')) ok(`zip の中身: ${names.join(', ')}`);
  else fail(`zip の中身が想定外: ${names}`);

  const { DatabaseSync } = await import('node:sqlite');
  const { writeFileSync, unlinkSync } = await import('node:fs');
  const tmp = join(HERE, tmpName);
  writeFileSync(tmp, await zip.file('collection.anki2').async('nodebuffer'));
  try {
    const db = new DatabaseSync(tmp);
    const notes = db.prepare('SELECT guid, flds FROM notes ORDER BY id').all();
    const cards = db.prepare('SELECT COUNT(*) AS n FROM cards').get();
    if (notes.length === expectedNoteCount) ok(`apkg 内のノートが ${notes.length} 件`);
    else fail(`apkg 内のノート数: ${notes.length}(期待:${expectedNoteCount})`);
    if (cards.n === expectedCardCount) ok(`カードが ${cards.n} 枚`);
    else fail(`カード枚数: ${cards.n}(期待:${expectedCardCount})`);
    if (notes[0].flds.split('\x1f')[0] === firstFieldEquals) ok('フィールドが正しい順で格納されている');
    else fail(`フィールドの並びが想定外: ${notes[0].flds.split('\x1f')[0]}`);
    // どのテンプレート(ord)のカードが何枚できたかまで見る。テンプレートごとに
    // 生成条件が違うノートタイプ(Grammar Multiの「4. 例文穴埋め」は
    // ExampleBlankが空なら作られない)で、条件が効いていることを固定するため。
    if (expectedOrdCounts) {
      const rows = db.prepare('SELECT ord, COUNT(*) AS n FROM cards GROUP BY ord ORDER BY ord').all();
      const got = {};
      for (const r of rows) got[r.ord] = r.n;
      if (JSON.stringify(got) === JSON.stringify(expectedOrdCounts)) {
        ok(`テンプレートごとのカード枚数が想定どおり: ${JSON.stringify(got)}`);
      } else {
        fail(`テンプレートごとのカード枚数が想定外: ${JSON.stringify(got)}`
          + `(期待:${JSON.stringify(expectedOrdCounts)})`);
      }
    }
    db.close();
  } finally {
    try { unlinkSync(tmp); } catch { /* 残っても検証結果に影響しない */ }
  }
}

// ===========================================================================
// 単語タブ
// ===========================================================================
console.log('\n[3] 単語タブ: 単語入力 → AI生成');
geminiMode = 'word';
geminiCalls = 0;
$('word-input').value = 'slated | The update is slated for release.\ngive up';
$('word-generate').click();

// 生成中のローディング表示(スピナー)を確認する。fetchはモックのため即座に
// 解決してしまうので、click()が同期的に実行する最初のawait直前
// (showLoading呼び出し)の時点、つまりclick()直後に確認する必要がある
// (sleepを挟むと、モックの高速な応答で生成そのものが終わってしまう)。
if ($('word-generate-status').classList.contains('loading')) {
  ok('生成中はローディング表示(スピナー)になる');
} else {
  fail('生成中にローディング表示が出ていない');
}

for (let i = 0; i < 100 && geminiCalls < 1; i += 1) await sleep(50);
await sleep(200);

// 2026-08-06、1件ずつN回呼ぶ方式からまとめて1回で呼ぶ方式に変更した
// (無料枠の上限がリクエスト数で数えられるため)。ここが2に戻っていたら、
// 上限に当たりやすい元の方式へ退行している。
if (geminiCalls === 1) ok('2行の入力でも Gemini の呼び出しは 1 回だけ(まとめて生成)');
else fail(`Gemini 呼び出し回数: ${geminiCalls}(期待:1)`);

if (!$('word-generate-status').classList.contains('loading')) {
  ok('生成完了後はローディング表示が消える');
} else {
  fail('生成完了後もローディング表示が残っている');
}

const wordItems = JSON.parse(localStorage.getItem('anki_tool_word_stock') || '[]');
if (wordItems.length === 2) ok('ストックに 2 件保存された');
else fail(`ストック件数: ${wordItems.length}(期待:2)`);

if (wordItems[0]?.word === 'slated' && wordItems[1]?.word === 'give up') {
  ok('「単語 | 文脈」のパースが正しい(give up の空白も保持)');
} else {
  fail(`パース結果: ${JSON.stringify(wordItems.map((i) => i.word))}`);
}
if (wordItems[0]?.meaning === FAKE_WORD_CARD.meaning) ok('AI応答の各フィールドが取り込まれている');
else fail('AI応答の取り込みに失敗');

if ($('word-input').value === '') ok('全件成功したので入力欄がクリアされた');
else fail('入力欄がクリアされていない');

if ($('word-stock-list').children.length === 2) ok('一覧に 2 件描画された');
else fail(`一覧の行数: ${$('word-stock-list').children.length}`);

if (wordItems.every((it) => /^\d{4}-\d{2}-\d{2}T/.test(it.generated_at || ''))) {
  ok('各項目に生成日時(generated_at)が記録された');
} else {
  fail(`generated_atが記録されていない項目がある: ${JSON.stringify(wordItems.map((i) => i.generated_at))}`);
}
if (/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$/.test($('word-stock-list').querySelector('.meta')?.textContent || '')) {
  ok('一覧に生成日時が「YYYY-MM-DD HH:MM」形式で表示される');
} else {
  fail(`一覧の生成日時表示が想定と違う: ${$('word-stock-list').querySelector('.meta')?.textContent}`);
}

console.log('\n[4] 単語タブ: カードプレビュー');
$('word-stock-list').querySelector('button').click();
await sleep(100);
if (dialogOpened) {
  const srcdoc = $('preview-frame').srcdoc || '';
  if (srcdoc.includes('slated') && srcdoc.includes('.card')) {
    ok('実テンプレート + CSS でレンダリングされた');
  } else {
    fail('プレビュー内容が想定と異なる');
  }
} else {
  fail('プレビューダイアログが開かない');
}
dlg.close();

console.log('\n[5] 単語タブ: .apkg の書き出し(出力済みタグ・フィルターの検証)');
downloaded = null;
$('word-export').click();
for (let i = 0; i < 200 && !downloaded; i += 1) await sleep(50);
if (!downloaded) {
  fail('.apkg が生成されなかった');
} else {
  await dumpApkgAndCheck(downloaded, {
    expectedNoteCount: 2,
    expectedCardCount: 4, // 2ノート × テンプレート2種
    firstFieldEquals: 'slated',
    tmpName: '.uitest_word.anki2',
  });
}

const wordAfterExport1 = JSON.parse(localStorage.getItem('anki_tool_word_stock') || '[]');
if (wordAfterExport1.length === 2 && wordAfterExport1.every((it) => it.exported_at)) {
  ok('出力に成功した2件とも exported_at が付与され、ストックには残る(削除されない)');
} else {
  fail(`出力後のストック: ${JSON.stringify(wordAfterExport1)}`);
}

if ($('word-filter-hide-exported').checked) {
  ok('「出力済みを隠す」フィルターは既定でON');
} else {
  fail('「出力済みを隠す」フィルターの既定値が想定と違う(ON のはず)');
}
if ($('word-stock-list').children.length === 0 && $('word-stock-empty').hidden === false
  && $('word-stock-empty').textContent.includes('すべて出力済み')) {
  ok('出力済みフィルターONのため、一覧が空表示になり理由も案内される');
} else {
  fail(`出力直後の一覧表示: 行数=${$('word-stock-list').children.length} / `
    + `空表示hidden=${$('word-stock-empty').hidden}`);
}

$('word-filter-hide-exported').checked = false;
$('word-filter-hide-exported').dispatchEvent(new window.Event('change'));
if ($('word-stock-list').children.length === 2
  && [...$('word-stock-list').querySelectorAll('.done-tag')].every((t) => t.textContent.includes('出力済み'))) {
  ok('フィルターを外すと出力済みの2件が「✓ 出力済み」タグ付きで表示される');
} else {
  fail(`フィルター解除後の表示: 行数=${$('word-stock-list').children.length}`);
}
if (localStorage.getItem('anki_tool_filter_word-filter-hide-exported') === '0') {
  ok('フィルターのON/OFFがlocalStorageに永続化される');
} else {
  fail('フィルター状態がlocalStorageに保存されていない');
}
$('word-filter-hide-exported').checked = true;
$('word-filter-hide-exported').dispatchEvent(new window.Event('change'));

console.log('\n[6] 単語タブ: 新規単語を追加して再出力(既出力分と混ざらないことを確認)');
geminiMode = 'word';
geminiCalls = 0;
$('word-input').value = 'resilient | She remained resilient.';
$('word-generate').click();
for (let i = 0; i < 100 && geminiCalls < 1; i += 1) await sleep(50);
await sleep(200);

if ($('word-stock-list').children.length === 1) {
  ok('フィルターON中、新規追加した未出力の1件だけが一覧に表示される(既出力の2件は隠れたまま)');
} else {
  fail(`新規追加後の表示行数: ${$('word-stock-list').children.length}(期待:1)`);
}

downloaded = null;
$('word-export').click();
for (let i = 0; i < 200 && !downloaded; i += 1) await sleep(50);
if (!downloaded) {
  fail('2回目の.apkgが生成されなかった');
} else {
  await dumpApkgAndCheck(downloaded, {
    expectedNoteCount: 1, // 既出力の2件を含まず、新規の1件だけが対象になるはず
    expectedCardCount: 2,
    firstFieldEquals: 'resilient',
    tmpName: '.uitest_word2.anki2',
  });
}
const wordAfterExport2 = JSON.parse(localStorage.getItem('anki_tool_word_stock') || '[]');
if (wordAfterExport2.length === 3 && wordAfterExport2.every((it) => it.exported_at)) {
  ok('2回目の出力でも削除されず、3件とも出力済みになった');
} else {
  fail(`2回目出力後のストック: ${JSON.stringify(wordAfterExport2.map((i) => [i.word, !!i.exported_at]))}`);
}

console.log('\n[6.5] 単語タブ: 出力済み履歴のリセット');
$('word-reset-exported').click();
const wordAfterReset = JSON.parse(localStorage.getItem('anki_tool_word_stock') || '[]');
if (wordAfterReset.every((it) => !it.exported_at)) {
  ok('「出力済み履歴をリセット」で exported_at がすべて消える(カードは削除されない)');
} else {
  fail(`リセット後のストック: ${JSON.stringify(wordAfterReset.map((i) => [i.word, !!i.exported_at]))}`);
}
if ($('word-stock-list').children.length === 3) {
  ok('リセット後、フィルターONのままでも3件とも(未出力扱いになり)表示される');
} else {
  fail(`リセット後の表示行数: ${$('word-stock-list').children.length}(期待:3)`);
}

console.log('\n[6.75] 単語タブ: 選択削除');
$('word-stock-list').querySelector('input[type="checkbox"]').checked = true;
$('word-delete-selected').click();
await sleep(100);
const wordAfter = JSON.parse(localStorage.getItem('anki_tool_word_stock') || '[]');
if (wordAfter.length === 2 && wordAfter[0].word === 'give up') ok('選択した1件だけが削除された');
else fail(`削除後のストック: ${JSON.stringify(wordAfter.map((i) => i.word))}`);

console.log('\n[6.9] 単語タブ: 出力済みを削除(複数端末間の同期の容量節約、2026-07-30追加)');
// 残り2件を再出力して出力済みにしておく(前提づくり)。
downloaded = null;
$('word-export').click();
for (let i = 0; i < 200 && !downloaded; i += 1) await sleep(50);
const wordBeforeDeleteExported = JSON.parse(localStorage.getItem('anki_tool_word_stock') || '[]');
if (wordBeforeDeleteExported.length === 2 && wordBeforeDeleteExported.every((it) => it.exported_at)) {
  ok('削除テストの前提として、残り2件を再出力し出力済みにした');
} else {
  fail(`前提が崩れている: ${JSON.stringify(wordBeforeDeleteExported)}`);
}
const wordDeletedIds = wordBeforeDeleteExported.map((it) => it.id);

$('word-delete-exported').click();
const wordAfterDeleteExported = JSON.parse(localStorage.getItem('anki_tool_word_stock') || '[]');
if (wordAfterDeleteExported.length === 0) {
  ok('「出力済みを削除」で出力済みカードがストックから完全に削除される(exported_atを消すだけの'
    + '「出力済み履歴をリセット」とは異なりカード自体が消える)');
} else {
  fail(`削除後のストック: ${JSON.stringify(wordAfterDeleteExported)}`);
}

const wordTombstonesAfterDelete = JSON.parse(localStorage.getItem('anki_tool_word_tombstones') || '[]');
if (wordDeletedIds.every((id) => wordTombstonesAfterDelete.includes(id))) {
  ok('削除した項目のidが打ち消し記録(tombstone)に残り、複数端末間の同期で他端末にも伝播できる');
} else {
  fail(`打ち消し記録: ${JSON.stringify(wordTombstonesAfterDelete)}(期待: ${JSON.stringify(wordDeletedIds)}を含む)`);
}

if ($('word-stock-list').children.length === 0 && $('word-stock-empty').hidden === false) {
  ok('削除後、一覧が「まだカードがありません」表示に戻る');
} else {
  fail('削除後の一覧表示がおかしい');
}

// ===========================================================================
// AIに質問タブ(Grammar Multi)
// ===========================================================================
console.log('\n[7] タブ切り替え: AIに質問');
document.querySelector('[data-tab="ai_ask"]').click();
if ($('tab-ai_ask').hidden === false && $('tab-word').hidden === true) {
  ok('AIに質問タブに切り替わった');
} else {
  fail('タブ切り替えが機能していない');
}

console.log('\n[8] AIに質問タブ: 質問入力 → AI生成(3問)');
geminiMode = 'grammar_multi';
geminiCalls = 0;
$('ai-ask-input').value = 'patience と patient の使い分けを教えて';
$('ai-ask-generate').click();

// click()直後(同期的に実行されるshowLoading呼び出しの直後)に確認する
// (単語タブと同じ理由。sleepを挟むとモックの高速応答で生成が終わってしまう)。
if ($('ai-ask-generate-status').classList.contains('loading')) {
  ok('生成中はローディング表示(スピナー)になる');
} else {
  fail('生成中にローディング表示が出ていない');
}

for (let i = 0; i < 100 && geminiCalls < 2; i += 1) await sleep(50);
await sleep(200);

if (geminiCalls === 2) ok('1つの質問に対して Gemini を 2 回呼んだ(3問まとめて1回 + 習熟用4問目1回)');
else fail(`Gemini 呼び出し回数: ${geminiCalls}(期待:2)`);

const aiAskItems = JSON.parse(localStorage.getItem('anki_tool_ai_ask_stock') || '[]');
if (aiAskItems.length === 3) ok('ストックに 3 件(選択問題/誤り訂正問題/記述式)保存された');
else fail(`ストック件数: ${aiAskItems.length}(期待:3)`);

if (aiAskItems.every((it, i) => it.note_index === i && it.topic_key)) {
  ok('topic_key・note_index が正しく付与されている(guid計算・重複検出に使う)');
} else {
  fail(`topic_key/note_index: ${JSON.stringify(aiAskItems.map((i) => [i.topic_key, i.note_index]))}`);
}
if (aiAskItems[0]?.answer === '(B) patience') {
  ok('選択問題のAnswerに正解記号 "(B) " が付与されている');
} else {
  fail(`選択問題のanswer: ${JSON.stringify(aiAskItems[0]?.answer)}`);
}
if (aiAskItems[0]?.question.includes('<br><br>')) {
  ok('日本語指示文と英文の間に<br><br>が挿入されている');
} else {
  fail(`questionの整形結果: ${JSON.stringify(aiAskItems[0]?.question)}`);
}

const shuujukuAfterGenerate = JSON.parse(localStorage.getItem('anki_tool_shuujuku_stock') || '[]');
if (shuujukuAfterGenerate.length === 1 && shuujukuAfterGenerate[0].pattern === FAKE_SHUUJUKU_ITEM.pattern) {
  ok('AIに質問の4問目として習熟用(音読)ストックに1件追加された');
} else {
  fail(`習熟用ストック: ${JSON.stringify(shuujukuAfterGenerate)}`);
}
if (shuujukuAfterGenerate[0]?.source_kind === 'chat' && shuujukuAfterGenerate[0]?.source_topic) {
  ok('習熟用アイテムに source_kind/source_topic (guid計算用)が付与されている');
} else {
  fail(`習熟用アイテムのsource_kind/source_topic: ${JSON.stringify(shuujukuAfterGenerate[0])}`);
}

if ($('ai-ask-input').value === '') ok('生成成功後、質問欄がクリアされた');
else fail('質問欄がクリアされていない');

if ($('ai-ask-stock-list').children.length === 3) ok('一覧に 3 件描画された');
else fail(`一覧の行数: ${$('ai-ask-stock-list').children.length}`);

if (aiAskItems.every((it) => it.generated_at === aiAskItems[0].generated_at)
  && /^\d{4}-\d{2}-\d{2}T/.test(aiAskItems[0]?.generated_at || '')) {
  ok('3問とも同じ生成日時(generated_at、1回のAI呼び出しで生成)が記録された');
} else {
  fail(`generated_atが想定と違う: ${JSON.stringify(aiAskItems.map((i) => i.generated_at))}`);
}
if (/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$/.test($('ai-ask-stock-list').querySelector('.meta')?.textContent || '')) {
  ok('一覧に生成日時が表示される');
} else {
  fail('一覧に生成日時が表示されない');
}

console.log('\n[9] AIに質問タブ: カードプレビュー');
$('ai-ask-stock-list').querySelector('button').click();
await sleep(100);
if (dialogOpened) {
  const srcdoc = $('preview-frame').srcdoc || '';
  if (srcdoc.includes('patience') && srcdoc.includes('.card')) {
    ok('実テンプレート + CSS でレンダリングされた');
  } else {
    fail('プレビュー内容が想定と異なる');
  }
} else {
  fail('プレビューダイアログが開かない');
}
dlg.close();

console.log('\n[10] AIに質問タブ: .apkg の書き出し(出力済みタグ・フィルターの検証)');
downloaded = null;
$('ai-ask-export').click();
for (let i = 0; i < 200 && !downloaded; i += 1) await sleep(50);
if (!downloaded) {
  fail('.apkg が生成されなかった');
} else {
  await dumpApkgAndCheck(downloaded, {
    expectedNoteCount: 3,
    // 2026-08-21: ノートタイプ定義を実態(4テンプレート)に合わせた。
    // 2026-08-29: テンプレートごとに生成条件が付いたので枚数が変わった。
    //   ord0「1. 判断問題」  : 3件とも生える
    //   ord1「2. セルフチェック」: req = all[Choices]。**選択肢を持つノートだけ**
    //        (囲む前は選択肢なしノートにも生え、Choicesが空だとord0と表・裏が
    //         完全に同一のカードが2枚できていた)。モックでは1件目だけ → 1枚
    //   ord2「4. 例文穴埋め」: req = all[ExampleBlank]。examples に <b> があるのは
    //        1件目だけ → 1枚
    // 2026-10-07に「3. 誤答理由の想起」を廃止した(表がord0と同じで重複していた)。
    // テンプレートごと削除したので「4. 例文穴埋め」のordが 3 → 2 になった。
    // ord3 のカードが現れたら、廃止したテンプレートが戻っている。
    // 合計 3+1+1 = 5 枚。
    expectedCardCount: 5,
    expectedOrdCounts: { 0: 3, 1: 1, 2: 1 },
    firstFieldEquals: '選択問題',
    tmpName: '.uitest_ai_ask.anki2',
  });
}

const aiAskAfterExport = JSON.parse(localStorage.getItem('anki_tool_ai_ask_stock') || '[]');
if (aiAskAfterExport.length === 3 && aiAskAfterExport.every((it) => it.exported_at)) {
  ok('出力に成功した3件とも exported_at が付与され、ストックには残る(削除されない)');
} else {
  fail(`出力後のストック: ${JSON.stringify(aiAskAfterExport.map((i) => [i.pattern, !!i.exported_at]))}`);
}
if ($('ai-ask-filter-hide-exported').checked
  && $('ai-ask-stock-list').children.length === 0
  && $('ai-ask-stock-empty').textContent.includes('すべて出力済み')) {
  ok('「出力済みを隠す」が既定ONのため、出力直後は一覧が空表示になる');
} else {
  fail(`出力直後の表示: checked=${$('ai-ask-filter-hide-exported').checked} / `
    + `行数=${$('ai-ask-stock-list').children.length}`);
}

// 2回目に出力するとき、既出力の3件が対象に混ざらないことを単語タブと同じ
// ロジックで確認済みのため、ここでは出力済み履歴のリセットのみ検証する。
$('ai-ask-reset-exported').click();
const aiAskAfterReset = JSON.parse(localStorage.getItem('anki_tool_ai_ask_stock') || '[]');
if (aiAskAfterReset.every((it) => !it.exported_at) && $('ai-ask-stock-list').children.length === 3) {
  ok('「出力済み履歴をリセット」で exported_at が消え、フィルターONのままでも3件とも再表示される');
} else {
  fail(`リセット後: ${JSON.stringify(aiAskAfterReset.map((i) => [i.pattern, !!i.exported_at]))}`);
}

console.log('\n[11] AIに質問タブ: 選択削除');
$('ai-ask-stock-list').querySelector('input[type="checkbox"]').checked = true;
$('ai-ask-delete-selected').click();
await sleep(100);
const aiAskAfter = JSON.parse(localStorage.getItem('anki_tool_ai_ask_stock') || '[]');
if (aiAskAfter.length === 2 && aiAskAfter[0].pattern === '誤り訂正問題') {
  ok('選択した1件だけが削除された');
} else {
  fail(`削除後のストック: ${JSON.stringify(aiAskAfter.map((i) => i.pattern))}`);
}

// ===========================================================================
// 習熟用(音読)タブ
// このタブには直接の入力欄が無く、[8]でのAIに質問の4問目としてのみ増える。
// ===========================================================================
console.log('\n[12] タブ切り替え: 習熟用(音読)');
document.querySelector('[data-tab="shuujuku"]').click();
if ($('tab-shuujuku').hidden === false && $('tab-ai_ask').hidden === true) {
  ok('習熟用(音読)タブに切り替わった');
} else {
  fail('タブ切り替えが機能していない');
}

if ($('shuujuku-stock-list').children.length === 1) ok('一覧に(4問目由来の)1件が描画された');
else fail(`一覧の行数: ${$('shuujuku-stock-list').children.length}`);

if (/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$/.test($('shuujuku-stock-list').querySelector('.meta')?.textContent || '')) {
  ok('一覧に生成日時が表示される');
} else {
  fail('一覧に生成日時が表示されない');
}

console.log('\n[13] 習熟用(音読)タブ: カードプレビュー');
$('shuujuku-stock-list').querySelector('button').click();
await sleep(100);
if (dialogOpened) {
  const srcdoc = $('preview-frame').srcdoc || '';
  // プレビューはDeckTitle/Num/I1Badge等が未確定のitemを、出力予定の次番号で
  // 仮レンダリングしたもの(showShuujukuPreview)。esc()はhtml.escape(s, quote=False)
  // 相当なのでアポストロフィはエスケープされない("doesn't"のまま)。
  if (srcdoc.includes("doesn't")) {
    // 2026-12-09〜: 習熟用は紺の形 B+C(表 = 型と日本語・裏 = 英文と音声の 2 週の試し。coach/DESIGN.md)
    if (srcdoc.includes('mk r02') && srcdoc.includes('class="pat"')) {
      ok('カードテンプレート相当のHTML(mk r02・pat)でレンダリングされた');
    } else {
      fail('プレビューHTMLにmk r02/patが含まれない');
    }
    // 2026-12-09: 裏面が頭(札・型)を自分でもう一度書くため、表面の下に並べると 2 回出ていた
    const nHd = (srcdoc.match(/class="hd"/g) || []).length;
    const nPat = (srcdoc.match(/class="pat"/g) || []).length;
    const backPart = srcdoc.split('<hr class="preview-sep">')[1] || '';
    if (nHd === 1 && nPat === 1 && backPart.includes('mk r02') && backPart.includes('class="sayrow"')) {
      ok('頭と型は 1 回だけ・裏の英文は紺の枠(mk r02)の中に出る');
    } else {
      fail(`習熟用のプレビューで頭 ${nHd} 回・型 ${nPat} 回・裏に枠 ${backPart.includes('mk r02')}・英文 ${backPart.includes('class="sayrow"')}`);
    }
  } else {
    fail('プレビュー内容が想定と異なる');
  }
} else {
  fail('プレビューダイアログが開かない');
}
dlg.close();

console.log('\n[14] 習熟用(音読)タブ: .apkg の書き出し(出力後にストックが空になる)');
downloaded = null;
$('shuujuku-export').click();
for (let i = 0; i < 200 && !downloaded; i += 1) await sleep(50);
if (!downloaded) {
  fail('.apkg が生成されなかった');
} else {
  await dumpApkgAndCheck(downloaded, {
    expectedNoteCount: 1,
    expectedCardCount: 1,
    firstFieldEquals: '習熟用', // DeckTitleフィールド(v2から先頭はNumではない)
    tmpName: '.uitest_shuujuku.anki2',
  });
}

const shuujukuAfterExport = JSON.parse(localStorage.getItem('anki_tool_shuujuku_stock') || '[]');
if (shuujukuAfterExport.length === 0) ok('出力成功後、習熟用ストックが空になった(mark_exported相当)');
else fail(`出力後の習熟用ストック件数: ${shuujukuAfterExport.length}(期待:0)`);

if (localStorage.getItem('anki_tool_shuujuku_next_num') === '2') {
  ok('続き番号カウンタが1件分進んだ(次回は002から)');
} else {
  fail(`続き番号カウンタ: ${localStorage.getItem('anki_tool_shuujuku_next_num')}(期待:"2")`);
}

if ($('shuujuku-stock-empty').hidden === false) ok('出力後、一覧が「カードがありません」表示に戻った');
else fail('出力後の一覧表示がおかしい');

// ===========================================================================
// DailyConversationタブ(「添削結果」スプレッドシート連携)
// 他のタブと違い、候補の実体はローカルのストックではなくシートそのもの。
// ===========================================================================
console.log('\n[15] タブ切り替え: DailyConversation');
document.querySelector('[data-tab="daily"]').click();
if ($('tab-daily').hidden === false && $('tab-shuujuku').hidden === true) {
  ok('DailyConversationタブに切り替わった');
} else {
  fail('タブ切り替えが機能していない');
}

console.log('\n[16] DailyConversation: スプレッドシート設定とGoogleログイン(ヘッダーのボタン)');
for (const [id, key, value] of [
  ['google-client-id', 'anki_tool_google_client_id', 'dummy.apps.googleusercontent.com'],
  ['sheets-spreadsheet-id', 'anki_tool_sheets_spreadsheet_id', 'DUMMY_SHEET_ID'],
  ['sheets-sheet-name', 'anki_tool_sheets_sheet_name', '添削結果'],
]) {
  $(id).value = value;
  $(id).dispatchEvent(new window.Event('change'));
  if (localStorage.getItem(key) !== value) fail(`${id} が localStorage に保存されない`);
}
ok('クライアントID・スプレッドシートID・シート名が localStorage に保存される');

// ログイン維持用WorkerのURL(2026-08-05追加)。**最終的に空のまま**であることが、
// 以下のテストが従来の GIS token client 方式(フォールバック)を通る前提に
// なっている。設定した場合の挙動(認可コードフロー)はページ遷移を伴い jsdom で
// 再現できないため、tools/test_sheets.mjs の[6]で検証している。
$('oauth-worker-url').value = 'https://worker.example.test';
$('oauth-worker-url').dispatchEvent(new window.Event('change'));
if (localStorage.getItem('anki_tool_oauth_worker_url') === 'https://worker.example.test') {
  ok('ログイン維持用WorkerのURLが localStorage に保存される');
} else {
  fail('oauth-worker-url が localStorage に保存されない');
}
$('oauth-worker-url').value = '';
$('oauth-worker-url').dispatchEvent(new window.Event('change'));

// ログインの窓口はDailyConversationタブの中ではなくヘッダー(header-signin/
// header-signout)に一本化してある(2026-07-30、⚙設定の「複数端末間の同期」
// でもログインが必要になったため)。
tokenRequests = 0;
$('header-signin').click();
await sleep(100);
if (tokenRequests === 1 && lastTokenPrompt === '') {
  ok('ヘッダーのログインボタンで token client を prompt:"" (同意済みなら無操作)で呼ぶ');
} else {
  fail(`token 要求の回数/prompt: ${tokenRequests} / ${JSON.stringify(lastTokenPrompt)}`);
}
if ($('header-auth-status').textContent.includes('ログイン済み')
  && $('header-signin').hidden === true
  && $('header-signout').hidden === false
  && $('header-signout').disabled === false) {
  ok('ログイン後は状態表示が切り替わり、ログインボタンが隠れてログアウトボタンだけが表示される');
} else {
  fail(`ログイン後の表示: ${$('header-auth-status').textContent} / signin.hidden=${$('header-signin').hidden} / signout.hidden=${$('header-signout').hidden}`);
}

// ログアウト → 再ログインできること(トークンはメモリ上にしか無いので、
// ログアウト後は改めて token client を呼び直すはず)
$('header-signout').click();
if ($('header-auth-status').textContent.includes('未ログイン')
  && $('header-signin').hidden === false
  && $('header-signout').hidden === true
  && $('header-signout').disabled === true) {
  ok('ログアウトすると未ログイン表示に戻り、ログインボタンだけが再び表示される');
} else {
  fail(`ログアウト後の表示: ${$('header-auth-status').textContent} / signin.hidden=${$('header-signin').hidden} / signout.hidden=${$('header-signout').hidden}`);
}
tokenRequests = 0;
$('header-signin').click();
await sleep(100);
if (tokenRequests === 1 && $('header-auth-status').textContent.includes('ログイン済み')) {
  ok('ログアウト後も再ログインできる');
} else {
  fail(`再ログインできていない(token要求: ${tokenRequests})`);
}

console.log('\n[17] DailyConversation: 英文入力 → AI添削 → シートへ追記');
geminiMode = 'correction';
geminiCalls = 0;
correctionCalls = 0;
$('daily-input').value = 'I go to the park yesterday.';
$('daily-correct').click();
// onDailyCorrect()は添削の後、続けて追記した行(今回は1件)ごとに習熟用
// (音読)候補も生成する(2026-07-29追加)ため、合計2回のGemini呼び出しを待つ。
for (let i = 0; i < 200 && geminiCalls < 2; i += 1) await sleep(50);
await sleep(300);

if (correctionCalls === 1) ok('Gemini の添削呼び出しは1回だけ(複数文はGemini側が分割するため)');
else fail(`添削のGemini呼び出し回数: ${correctionCalls}(期待:1)`);

if (sheetRows.length === 4) {
  const added = sheetRows[3];
  if (added[SHEET_HEADERS.indexOf('添削後')] === 'I went to the park yesterday.'
    && added[SHEET_HEADERS.indexOf('カテゴリ')] === '文法'
    && added[EXPORTED_COL] === '') {
    ok('添削結果がシートへ1行追記された(Anki出力済みは空)');
  } else {
    fail(`追記された行が想定と違う: ${JSON.stringify(added)}`);
  }
} else {
  fail(`シートの行数: ${sheetRows.length}(期待:4)`);
}

if ($('daily-input').value === '') ok('追記成功後、入力欄がクリアされた');
else fail('入力欄がクリアされていない');


// 追記に成功したらそのまま②の読み込みまで連鎖する(デスクトップ版と同じ)
if ($('daily-pending-list').children.length === 3) {
  ok('追記後に未出力行の一覧が自動更新された(未出力3件 / 出力済み1件は除外)');
} else {
  fail(`一覧の行数: ${$('daily-pending-list').children.length}(期待:3)`);
}
const dailyMetaTexts = [...$('daily-pending-list').querySelectorAll('.meta')].map((el) => el.textContent);
if (dailyMetaTexts.length === 3 && dailyMetaTexts.every((t) => /^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$/.test(t))) {
  ok('一覧の各行にシートの「日時」列由来の生成日時が表示される');
} else {
  fail(`日時の表示が想定と違う: ${JSON.stringify(dailyMetaTexts)}`);
}

if ($('daily-pending-list').textContent.includes('誤りなし(出力対象外)')) {
  ok('カテゴリ「誤りなし」の行に出力対象外である旨のバッジが付く');
} else {
  fail('「誤りなし」の行にバッジが付いていない');
}

// デスクトップ版の_generate_shuujuku_candidates_from_rowsと同じく、①の
// 添削→シート追記の成功直後(③の.apkgダウンロードを待たず)に習熟用(音読)
// 候補が自動生成されることを確認する(2026-07-29追加)。「誤りなし」は
// 対象外なので、今回追記した1行(カテゴリ「文法」)についてのみ生成される。
const newRowId = sheetRows[3][0];
const shuujukuFromDaily = JSON.parse(localStorage.getItem('anki_tool_shuujuku_stock') || '[]');
if (shuujukuFromDaily.length === 1 && shuujukuFromDaily[0].pattern === FAKE_SHUUJUKU_FROM_ROW.pattern) {
  ok('添削→シート追記の成功直後に習熟用(音読)ストックへ1件追加された(「誤りなし」は対象外)');
} else {
  fail(`習熟用ストック: ${JSON.stringify(shuujukuFromDaily)}`);
}
if (shuujukuFromDaily[0]?.source_kind === 'dailyconv' && shuujukuFromDaily[0]?.source_topic === newRowId) {
  ok('習熟用アイテムのsource_kind/source_topicが今回追記した行のID由来で正しく付与されている');
} else {
  fail(`習熟用アイテムのsource_kind/source_topic: ${JSON.stringify([shuujukuFromDaily[0]?.source_kind, shuujukuFromDaily[0]?.source_topic])}(期待: ['dailyconv', ${JSON.stringify(newRowId)}])`);
}

console.log('\n[18] DailyConversation: カードプレビュー');
$('daily-pending-list').querySelector('button').click();
await sleep(100);
if (dialogOpened) {
  const srcdoc = $('preview-frame').srcdoc || '';
  if (srcdoc.includes("She doesn't like coffee.") && srcdoc.includes('誤り訂正問題(語彙)')) {
    ok('シートの行が実テンプレート(Pattern/Question/Answer)でレンダリングされた');
  } else {
    fail('プレビュー内容が想定と異なる');
  }
} else {
  fail('プレビューダイアログが開かない');
}
dlg.close();

console.log('\n[19] DailyConversation: .apkg の書き出し → シートの「Anki出力済み」マーク');
downloaded = null;
$('daily-export').click();
for (let i = 0; i < 200 && !downloaded; i += 1) await sleep(50);
if (!downloaded) {
  fail('.apkg が生成されなかった');
} else {
  await dumpApkgAndCheck(downloaded, {
    expectedNoteCount: 2,   // 未出力3件のうち「誤りなし」の1件は除外される
    expectedCardCount: 2,   // 2ノート × テンプレート1種
    firstFieldEquals: '誤り訂正問題(語彙)', // Patternフィールド(カテゴリ「語彙」由来)
    tmpName: '.uitest_daily.anki2',
  });
}
await sleep(300);

const markedIds = sheetRows.filter((r) => r[EXPORTED_COL]).map((r) => r[0]);
if (markedIds.includes('id-a') && !markedIds.includes('id-b') && markedIds.length === 3) {
  ok('出力対象の行だけがシートの「Anki出力済み」列にマークされた(誤りなしはマークしない)');
} else {
  fail(`マークされた行: ${JSON.stringify(markedIds)}`);
}

if ($('daily-pending-list').children.length === 1) {
  ok('マーク後に一覧が再読み込みされ、残りは「誤りなし」の1件だけになった');
} else {
  fail(`マーク後の一覧の行数: ${$('daily-pending-list').children.length}(期待:1)`);
}

console.log('\n[20] DailyConversation: 一覧から除外(シートは変更しない)');
const sheetRowsBeforeExclude = JSON.stringify(sheetRows);
$('daily-pending-list').querySelector('input[type="checkbox"]').checked = true;
$('daily-exclude-selected').click();
await sleep(100);

if ($('daily-pending-list').children.length === 0 && $('daily-pending-empty').hidden === false) {
  ok('選択した行が一覧から消えた');
} else {
  fail(`除外後の一覧の行数: ${$('daily-pending-list').children.length}(期待:0)`);
}
if (JSON.stringify(sheetRows) === sheetRowsBeforeExclude) {
  ok('除外してもスプレッドシート自体は一切変更されない');
} else {
  fail('除外でシートの内容が変わってしまっている');
}
if (JSON.parse(localStorage.getItem('anki_tool_daily_excluded_ids') || '[]').includes('id-b')) {
  ok('除外した行IDが localStorage に記録された(再訪しても非表示のまま)');
} else {
  fail('除外リストが保存されていない');
}

// 再読み込みしても除外は効いたままのはず
await (async () => {
  $('daily-refresh').click();
  for (let i = 0; i < 100 && $('daily-pending-list').children.length !== 0; i += 1) await sleep(50);
})();
if ($('daily-pending-list').children.length === 0) {
  ok('シートから読み込み直しても、除外した行は表示されない');
} else {
  fail('読み込み直すと除外が効かなくなっている');
}

// ===========================================================================
// DailyConversation: 重複行の警告表示とフィルター(2026-07-29追加)
// ===========================================================================
console.log('\n[21] DailyConversation: 重複行の警告表示とフィルター');

// 一覧をクリーンな状態に戻す(前段までの除外登録を解除)。
$('daily-clear-exclusions').click();

// 同じ原文の行を2件、シートに直接追加する(フォーム経由・直接入力経由での
// 二重投稿を模した状況)。既存の未出力行は id-b(誤りなし)のみのはず。
sheetRows.push(
  ['id-dup-1', '2026-07-29 08:00:00', 'Duplicate original text.', 'Duplicate original text (fixed).',
    '', '文法', '', '', '', '', '', '', ''],
  ['id-dup-2', '2026-07-29 08:05:00', 'Duplicate original text.', 'Duplicate original text, fixed differently.',
    '', '語彙', '', '', '', '', '', '', ''],
);
$('daily-refresh').click();
for (let i = 0; i < 100 && $('daily-pending-list').children.length < 3; i += 1) await sleep(50);

const tagsOf = (li) => [...li.querySelectorAll('.dup-tag')].map((t) => t.textContent.trim());
const lis = [...$('daily-pending-list').children];
if (lis.length === 3) ok('未出力3件(誤りなし1件+原文重複2件)が一覧に表示された');
else fail(`一覧の行数: ${lis.length}(期待:3)`);

if (tagsOf(lis[0]).some((t) => t.includes('誤りなし')) && !tagsOf(lis[0]).some((t) => t.includes('重複'))
  && tagsOf(lis[1]).some((t) => t.includes('重複')) && !tagsOf(lis[1]).some((t) => t.includes('誤りなし'))
  && tagsOf(lis[2]).some((t) => t.includes('重複')) && !tagsOf(lis[2]).some((t) => t.includes('誤りなし'))) {
  ok('原文が重複する行にだけ「⚠ 重複の可能性」バッジが付く(誤りなし行とは別バッジ)');
} else {
  fail(`バッジの付与が想定と違う: ${JSON.stringify(lis.map(tagsOf))}`);
}

console.log('\n[22] DailyConversation: フィルターチェックボックス');
$('daily-filter-hide-no-error').checked = true;
$('daily-filter-hide-no-error').dispatchEvent(new window.Event('change'));
if ($('daily-pending-list').children.length === 2
  && $('daily-pending-count').textContent === '(2 / 3 件表示)') {
  ok('「誤りなしを隠す」チェックで該当行が隠れ、件数が「表示/全体」形式になる');
} else {
  fail(`フィルター後の行数/件数表示: ${$('daily-pending-list').children.length} / `
    + `${$('daily-pending-count').textContent}`);
}

$('daily-filter-hide-no-error').checked = false;
$('daily-filter-hide-no-error').dispatchEvent(new window.Event('change'));
$('daily-filter-only-duplicates').checked = true;
$('daily-filter-only-duplicates').dispatchEvent(new window.Event('change'));
if ($('daily-pending-list').children.length === 2) {
  ok('「重複の可能性がある行のみ表示」チェックで重複2件だけになる');
} else {
  fail(`重複のみ表示時の行数: ${$('daily-pending-list').children.length}(期待:2)`);
}

$('daily-filter-only-duplicates').checked = false;
$('daily-filter-only-duplicates').dispatchEvent(new window.Event('change'));
if ($('daily-pending-list').children.length === 3
  && $('daily-pending-count').textContent === '(3 件)') {
  ok('両方のチェックを外すと全件表示に戻る');
} else {
  fail(`フィルター解除後の行数/件数表示: ${$('daily-pending-list').children.length} / `
    + `${$('daily-pending-count').textContent}`);
}

// 選択したうちの重複1件だけを除外しても、もう1件の重複判定には影響しない
// ことを確認する(重複判定はdailyPendingRows全体に対して行われるため、
// 除外操作の直後に再計算されるのが正しい)。
$('daily-filter-only-duplicates').checked = true;
$('daily-filter-only-duplicates').dispatchEvent(new window.Event('change'));
$('daily-pending-list').querySelector('input[type="checkbox"]').checked = true;
$('daily-exclude-selected').click();
await sleep(100);
$('daily-filter-only-duplicates').checked = false;
$('daily-filter-only-duplicates').dispatchEvent(new window.Event('change'));
const remainingTags = [...$('daily-pending-list').children].flatMap(tagsOf);
if ($('daily-pending-list').children.length === 2
  && !remainingTags.some((t) => t.includes('重複'))) {
  ok('重複ペアの片方を除外すると、残った方はもう重複扱いされなくなる');
} else {
  fail(`片方除外後のタグ: ${JSON.stringify(remainingTags)}`);
}

console.log('\n[23] DailyConversation: 出力済みのローカル記録・フィルター・リセット');

// 「Anki出力済みにする」チェックをOFFにして出力する(シート書き込みを
// 意図的に行わない、ローカル記録が独立して働くことを確認するケース)。
$('daily-mark-exported').checked = false;
downloaded = null;
$('daily-export').click();
for (let i = 0; i < 200 && !downloaded; i += 1) await sleep(50);
if (!downloaded) fail('.apkgが生成されなかった');
else ok('「Anki出力済みにする」OFFでも.apkgは生成される');
await sleep(200);

const dupRow2 = sheetRows.find((r) => r[0] === 'id-dup-2');
if (dupRow2 && !dupRow2[EXPORTED_COL]) {
  ok('チェックをOFFにしたため、シートの「Anki出力済み」列は書き換わらない');
} else {
  fail(`id-dup-2のシート上の状態: ${JSON.stringify(dupRow2)}`);
}
if (JSON.parse(localStorage.getItem('anki_tool_daily_exported_ids') || '[]').includes('id-dup-2')) {
  ok('シートへのマークとは独立に、ローカルへ出力済みとして記録される');
} else {
  fail('ローカルの出力済み記録が保存されていない');
}

if ($('daily-filter-hide-exported').checked
  && $('daily-pending-list').children.length === 1
  && $('daily-pending-count').textContent === '(1 / 2 件表示)') {
  ok('「出力済み(このブラウザで記録)を隠す」が既定ONのため、出力済みの行が一覧から隠れる');
} else {
  fail(`出力後の一覧: checked=${$('daily-filter-hide-exported').checked} / `
    + `行数=${$('daily-pending-list').children.length} / count=${$('daily-pending-count').textContent}`);
}

// 出力済みの行は次回の出力対象から外れる(2026-08-06に単語/AIに質問タブと
// 挙動を揃えた)。以前は表示フィルターに関わらず読み込んだ行を毎回すべて
// 出力しており、一覧から消えた行のTTSを毎回作り直していた。
// ここでは「読み込んだ2件のうち1件が出力済み」の状態なので、もう一度
// 押しても出力されるのは残り1件だけ……のはずだが、残る1件はID重複
// (id-dup-1/id-dup-2)側なのでprocessSheetRowsに弾かれ、結果として
// 「出力対象が無い」になる。どちらの経路でも「出力済みの行を作り直さない」
// ことは同じなので、.apkgが生成されないことで確認する。
downloaded = null;
$('daily-export').click();
await sleep(300);
if (!downloaded && $('daily-export-status').textContent.includes('出力対象の行がありません')) {
  ok('出力済みの行は次回の出力対象から外れる(同じ.apkgを作り直さない)');
} else {
  fail(`再出力の結果: downloaded=${Boolean(downloaded)} / `
    + `status=${$('daily-export-status').textContent}`);
}

$('daily-reset-exported').click();
if (JSON.parse(localStorage.getItem('anki_tool_daily_exported_ids') || '[]').length === 0
  && $('daily-pending-list').children.length === 2) {
  ok('「出力済みの印を外す」でローカル記録が消え、一覧に2件とも再表示される');
} else {
  fail(`リセット後: 記録=${localStorage.getItem('anki_tool_daily_exported_ids')} / `
    + `行数=${$('daily-pending-list').children.length}`);
}

// 印を外した後は、同じ行をもう一度出力できる(逃げ道が実際に機能すること)。
downloaded = null;
$('daily-mark-exported').checked = false;
$('daily-export').click();
for (let i = 0; i < 200 && !downloaded; i += 1) await sleep(50);
if (downloaded) ok('印を外せば、同じ行をもう一度出力できる');
else fail('印を外した後も再出力できない');
await sleep(200);
$('daily-reset-exported').click();
$('daily-mark-exported').checked = true;

// ---------------------------------------------------------------------------
// [24] バックアップの書き出し / 読み込み(2026-08-05追加)
//
// Web版はapkgの自動バックアップを持たないため、ストックの項目が「Ankiに
// 取り込む前の内容」を再現できる唯一のコピーになる。ここで固定したいのは、
// **削除済み(打ち消し記録にあるid)の項目も復元できること**。元のidのまま
// マージすると打ち消し記録に弾かれ、「バックアップから戻したのに復活しない」
// という一番困る挙動になるため、新しいidを振り直す実装にしてある。
// ---------------------------------------------------------------------------
console.log('\n[24] バックアップの書き出し / 読み込み');

// app.js は起動時にしか localStorage を読まないため、状態はUI経由で作る。
// 「AIに質問」タブで1件生成してから書き出す(このテスト内で確実に作れる経路)。
document.querySelector('[data-tab="ai_ask"]').click();
$('ai-ask-clear-stock').click();
await sleep(20);
geminiMode = 'grammar_multi';
// grammar_multi のモックは「1回目=3問、2回目以降=習熟用4問目」を
// geminiCalls で判別するため、必ず0に戻してから生成すること
// (通しで走ると前のセクションのぶんが累積していて、いきなり4問目の応答が
//  返り `parsed.map is not a function` になる)。
geminiCalls = 0;
$('ai-ask-input').value = 'バックアップ検証用の質問';
$('ai-ask-generate').click();
await sleep(400);
const beforeBackup = JSON.parse(localStorage.getItem('anki_tool_ai_ask_stock') || '[]');
if (beforeBackup.length > 0) ok(`書き出し用に ${beforeBackup.length} 件のカードを用意`);
else fail(`バックアップ検証用のカードを用意できなかった: ${$('ai-ask-generate-status').textContent}`);

downloaded = null;
$('backup-export').click();
await sleep(50);
const backupJson = downloaded ? JSON.parse(await downloaded.text()) : null;
if (backupJson?.format === 'anki-tool-backup' && backupJson.version === 1
  && Array.isArray(backupJson.stocks.ai_ask_stock_items)
  && backupJson.stocks.ai_ask_stock_items.length === beforeBackup.length) {
  ok('バックアップJSONに3ストックの内容と形式・版番号が含まれる');
} else {
  fail(`書き出したJSONが想定と違う: ${JSON.stringify(backupJson)?.slice(0, 200)}`);
}
if (typeof backupJson?.shuujuku_next_num === 'number') {
  ok('習熟用の続き番号も一緒に書き出す(復元後のNum衝突を避けるため)');
} else {
  fail(`続き番号が書き出されていない: ${backupJson?.shuujuku_next_num}`);
}

// --- 全部削除してから復元する(打ち消し記録が残った状態での復元) ---
const restoredIds = backupJson.stocks.ai_ask_stock_items.map((it) => it.id);
$('ai-ask-clear-stock').click();
await sleep(20);
const tombstones = JSON.parse(localStorage.getItem('anki_tool_ai_ask_tombstones') || '[]');
if (JSON.parse(localStorage.getItem('anki_tool_ai_ask_stock') || '[]').length === 0
  && restoredIds.every((id) => tombstones.includes(id))) {
  ok('削除するとストックが空になり、打ち消し記録にidが残る');
} else {
  fail(`削除後の状態がおかしい: 記録=${JSON.stringify(tombstones)}`);
}

// ファイル選択をエミュレートする(jsdom の File は text() を持つ)
const backupFile = new window.File(
  [JSON.stringify(backupJson)], 'backup.json', { type: 'application/json' },
);
Object.defineProperty($('backup-file'), 'files', { value: [backupFile], configurable: true });
$('backup-file').dispatchEvent(new window.Event('change'));
await sleep(100);

const afterRestore = JSON.parse(localStorage.getItem('anki_tool_ai_ask_stock') || '[]');
if (afterRestore.length === beforeBackup.length) {
  ok('削除済みの内容もバックアップから復元できる');
} else {
  fail(`復元後の件数が想定と違う: ${afterRestore.length} / 期待 ${beforeBackup.length}`);
}
if (afterRestore.every((it) => !tombstones.includes(it.id))) {
  ok('復元した項目には新しいidが振られる(打ち消し記録に弾かれない)');
} else {
  fail('復元した項目が打ち消し記録のidのままになっている');
}
if (afterRestore.every((it, i) => it.question === beforeBackup[i].question)) {
  ok('カードの中身(質問文)はそのまま復元される');
} else {
  fail('復元後の内容が元と違う');
}

// --- 形式が違うファイルは弾く ---
const badFile = new window.File(['{"hello":1}'], 'other.json', { type: 'application/json' });
Object.defineProperty($('backup-file'), 'files', { value: [badFile], configurable: true });
$('backup-file').dispatchEvent(new window.Event('change'));
await sleep(50);
if (/バックアップファイルではないようです/.test($('backup-status').textContent)) {
  ok('このツールのバックアップでないファイルは読み込まずに知らせる');
} else {
  fail(`形式チェックが効いていない: ${$('backup-status').textContent}`);
}

// ---------------------------------------------------------------------------
// [25] 起動時の自動読み込み(2026-08-05追加)
//
// チェックボックスの状態が localStorage に永続化され、既定でONであることだけを
// ここで固定する(実際のpullは autoPullOnStartup がログイン済み・設定済みの
// ときにだけ走るもので、その中身は test_sync.mjs 側のマージ検証が担保する)。
// ---------------------------------------------------------------------------
console.log('\n[25] 起動時の自動読み込みの設定');

if ($('sync-auto-pull').checked === true) {
  ok('「起動時に自動で読み込む」は既定でONになっている');
} else {
  fail('既定値がONになっていない');
}
$('sync-auto-pull').checked = false;
$('sync-auto-pull').dispatchEvent(new window.Event('change'));
if (localStorage.getItem('anki_tool_filter_sync-auto-pull') === '0') {
  ok('OFFにした状態はlocalStorageへ永続化される(次回の起動でも維持される)');
} else {
  fail(`永続化されていない: ${localStorage.getItem('anki_tool_filter_sync-auto-pull')}`);
}

// ---------------------------------------------------------------------------
// [26] 通知バナーと⚙設定の「ログ」(2026-08-06追加)
//
// 状態表示は、ヘッダーのボタンに被らないようページ上端のバナー
// (#notice-banner)に出す。自動で消えた文言を見返すための仕組みは、
// 以前の「🗒 ログ」ボタン(直前の1件を再表示するだけ)をやめ、⚙設定の
// 「ログ」に履歴として積む方式にした。
// ---------------------------------------------------------------------------
console.log('\n[26] 通知バナーと⚙設定のログ');

if ($('header-auth-status').closest('#notice-banner')
  && $('header-sync-status').closest('#notice-banner')) {
  ok('ログイン・同期の状態表示はページ上端の通知バナーの中にある');
} else {
  fail('状態表示が #notice-banner の中に無い(ヘッダーのボタンに被る配置に戻っている)');
}

// ヘッダーに残るのは実際にタップするボタンだけ(枠が折り返さずに収まるよう
// ボタン数を減らしたのが、ログを設定内へ移した理由の一つ)。
if (!$('header-status-reveal') && !$('header-log')) {
  ok('ヘッダーから「🗒 ログ」ボタンが無くなっている');
} else {
  fail('ヘッダーに「🗒 ログ」ボタンが残っている');
}

// 直前のセクションまでで多数の状態表示(ログイン/ログアウト等)を出しているが、
// ログに積まれるのは data-log を持つ通知バナーの文言だけ。
const logItems = [...$('app-log').children].map((li) => li.textContent);
if (logItems.length > 0 && logItems.some((t) => t.includes('ログイン'))) {
  ok('通知バナーに出た文言が⚙設定のログに残る');
} else {
  fail(`ログが積まれていない: ${JSON.stringify(logItems)}`);
}
if (logItems.every((t) => !t.includes('中...'))) {
  ok('処理中の経過表示(「〜中...」)はログに残さない');
} else {
  fail(`経過表示までログに残っている: ${JSON.stringify(logItems)}`);
}
if ($('app-log-empty').hidden === true) {
  ok('ログが1件以上あるときは「まだログはありません」を隠す');
} else {
  fail('ログがあるのに空表示が出たままになっている');
}

// ⚙設定はヘッダーに直接置いてある(2026-08-06、⋮メニューを廃止)。
// ワンクッション無しに1タップで開けることを固定する。
if ($('settings-toggle').closest('.header-actions') && !$('header-menu-toggle')) {
  ok('⚙設定ボタンは⋮メニューに隠れずヘッダーに直接ある');
} else {
  fail('⚙設定ボタンがヘッダーに直接置かれていない');
}

$('app-log-clear').click();
if ($('app-log').children.length === 0 && $('app-log-empty').hidden === false) {
  ok('「ログを消去」で履歴が空になり、空表示が戻る');
} else {
  fail(`消去できていない: ${$('app-log').children.length} 件`);
}

// ---------------------------------------------------------------------------
// [27] .apkg出力の同時実行を防ぐ(2026-08-06追加)
//
// 片桐から「AIに質問でapkgを出力しながら習熟用タブでも同時に出力すると、
// AIに質問の方がちゃんと出力されないのに『出力済み』になる」と報告された。
// ブラウザは短時間に複数のダウンロードが起きると2つ目以降を破棄することが
// あり、`a.click()`は破棄されても例外を投げないため、アプリ側からは成功と
// 区別が付かない。**そもそも同時に走らせない**のが唯一の確実な対処。
// ---------------------------------------------------------------------------
console.log('\n[27] .apkg出力の同時実行を防ぐ');

document.querySelector('[data-tab="ai_ask"]').click();
$('ai-ask-clear-stock').click();
await sleep(20);
geminiMode = 'grammar_multi';
geminiCalls = 0; // モックの「1回目=3問、2回目以降=習熟用4問目」判別のため必須
$('ai-ask-input').value = '同時出力の検証用の質問';
$('ai-ask-generate').click();
await sleep(400);

const shuujukuBefore = JSON.parse(localStorage.getItem('anki_tool_shuujuku_stock') || '[]');
if (JSON.parse(localStorage.getItem('anki_tool_ai_ask_stock') || '[]').length > 0
  && shuujukuBefore.length > 0) {
  ok('検証用に「AIに質問」と「習熟用」の両方へカードを用意');
} else {
  fail('検証用のカードを用意できなかった');
}

// AIに質問の出力を始めた直後(await の途中)に、習熟用の出力も試みる。
downloaded = null;
$('ai-ask-export').click();

// 出力中は全タブの出力ボタンが「押せない見た目」になる。ただし disabled 属性は
// 使わない——ブラウザは無効なコントロールへのクリックをイベントとして配送
// しないため、押しても本当に何も起きず、理由を伝える機会が無くなるから
// (2026-08-06、片桐の指示で「その場合のみメッセージを出す」ようにした)。
const ariaDisabled = (id) => $(id).getAttribute('aria-disabled') === 'true';
if (ariaDisabled('shuujuku-export') && ariaDisabled('word-export') && ariaDisabled('daily-export')) {
  ok('出力中は他タブの出力ボタンも押せない見た目になる(aria-disabled)');
} else {
  fail('出力中に他タブの出力ボタンが押せない状態になっていない');
}
if (!$('shuujuku-export').disabled) {
  ok('disabled属性は使わない(押されたことを検知して理由を出すため)');
} else {
  fail('disabled属性が付いており、押しても理由を出せない');
}

$('shuujuku-export').click();
if ($('shuujuku-export-status').textContent.includes('出力が進行中です')) {
  ok('押した場合だけ、同時に出力できない理由をその場に表示する');
} else {
  fail(`理由が表示されなかった: ${$('shuujuku-export-status').textContent}`);
}
if (JSON.parse(localStorage.getItem('anki_tool_shuujuku_stock') || '[]').length
  === shuujukuBefore.length) {
  ok('拒否された側のストックは消えない(習熟用は出力成功時に空になる設計のため)');
} else {
  fail('拒否されたのに習熟用ストックが消えている');
}

for (let i = 0; i < 200 && !downloaded; i += 1) await sleep(50);
if (downloaded) ok('先に始めた「AIに質問」の出力は最後まで完了する');
else fail('先に始めた出力が完了しなかった');
await sleep(50);
if (!ariaDisabled('ai-ask-export') && !ariaDisabled('shuujuku-export')
  && !ariaDisabled('word-export') && !ariaDisabled('daily-export')) {
  ok('出力が終わると全タブの出力ボタンが再び押せるようになる');
} else {
  fail('出力後にボタンが押せないまま残っている');
}

// 直列にやり直せば、拒否された側もそのまま出力できる。
downloaded = null;
$('shuujuku-export').click();
for (let i = 0; i < 200 && !downloaded; i += 1) await sleep(50);
if (downloaded && JSON.parse(localStorage.getItem('anki_tool_shuujuku_stock') || '[]').length === 0) {
  ok('終わってから実行すれば、拒否された側も問題なく出力できる');
} else {
  fail(`やり直しの出力に失敗: downloaded=${Boolean(downloaded)}`);
}

// ---------------------------------------------------------------------------
// [28] 習熟用タブの入力欄(2026-08-06追加、Web版のみ)
//
// 入力した英文のうち**文法的に正しいものだけ**をカードにする。判定は
// DailyConversationと同じ correctEnglishText()(Googleフォーム経路の
// Apps Script と同じ system_instruction)を使い回しており、ここに独自の
// 判定を作らないこと自体が設計上の要点(採点基準を1箇所に保つため)。
// ---------------------------------------------------------------------------
console.log('\n[28] 習熟用タブ: 入力した英文からカードを作る');

document.querySelector('[data-tab="shuujuku"]').click();
$('shuujuku-clear-stock').click();
await sleep(20);
geminiMode = 'shuujuku_sentence';
correctionCalls = 0;

$('shuujuku-input').value = "I've been working here since 2020.\nShe don't like coffee.";
$('shuujuku-generate').click();
for (let i = 0; i < 200; i += 1) {
  await sleep(50);
  if ($('shuujuku-generate-status').textContent.includes('生成しました')) break;
}

const fromSentence = JSON.parse(localStorage.getItem('anki_tool_shuujuku_stock') || '[]');
if (fromSentence.length === 1) {
  ok('正しい文だけがカードになる(誤りのある文は作らない)');
} else {
  fail(`生成されたカード数: ${fromSentence.length}(期待:1) / ${$('shuujuku-generate-status').textContent}`);
}
if (correctionCalls === 1) {
  ok('正誤判定は複数文まとめて1回のAI呼び出しで済ませる');
} else {
  fail(`添削の呼び出し回数: ${correctionCalls}(期待:1)`);
}

const sentenceItem = fromSentence[0] || {};
if (sentenceItem.examples?.length === 3
  && sentenceItem.examples[0][0] === "I've been working here since 2020."
  && sentenceItem.examples[0][1] === FAKE_SHUUJUKU_FROM_SENTENCE.sentence_ja) {
  ok('入力した英文が1つ目の例文として、日本語訳付きでそのまま残る');
} else {
  fail(`examples: ${JSON.stringify(sentenceItem.examples)}`);
}
if (sentenceItem.examples?.[1][0] === FAKE_SHUUJUKU_FROM_SENTENCE.examples[0][0]
  && sentenceItem.examples?.[2][0] === FAKE_SHUUJUKU_FROM_SENTENCE.examples[1][0]) {
  ok('同じ文法パターンの別の例文が2つ続く(合計3例文)');
} else {
  fail(`生成された例文が期待と違う: ${JSON.stringify(sentenceItem.examples)}`);
}
if (sentenceItem.source_kind === 'sentence'
  && sentenceItem.source_topic === "i've been working here since 2020."
  && sentenceItem.source_label === '由来: 入力した英文') {
  ok('由来(source_kind/source_topic)が入力文として記録される(guid・重複検出に使う)');
} else {
  fail(`由来: ${JSON.stringify([sentenceItem.source_kind, sentenceItem.source_topic])}`);
}

const genStatus = $('shuujuku-generate-status').textContent;
if (genStatus.includes('誤り') && genStatus.includes("She don't like coffee.")
  && genStatus.includes('DailyConversation')) {
  ok('カードにしなかった文は、理由とDailyConversationタブへの案内を添えて伝える');
} else {
  fail(`誤りの通知が不十分: ${genStatus}`);
}

// 誤りのあった文はDailyConversationタブの入力欄へ転記される(2026-08-06追加)。
// 打ち直し・コピペの手間を省くため。タブの自動切り替えはしない。
if ($('daily-input').value.includes("She don't like coffee.")
  && !$('daily-input').value.includes("I've been working here since 2020.")) {
  ok('誤りのあった文だけがDailyConversationタブの入力欄へ転記される');
} else {
  fail(`転記の内容が期待と違う: ${JSON.stringify($('daily-input').value)}`);
}
if (document.querySelector('.tab-btn.active').dataset.tab === 'shuujuku') {
  ok('転記してもタブは切り替わらない(結果を読んでいる最中に画面が飛ばない)');
} else {
  fail('転記でタブが切り替わってしまった');
}

const regenerate = async () => {
  $('shuujuku-generate').click();
  for (let i = 0; i < 200; i += 1) {
    await sleep(50);
    if ($('shuujuku-generate-status').textContent.includes('カードにしませんでした')) break;
  }
};

// 打ちかけの文を消さずに追記する。同じ文は重複させない。
$('daily-input').value = '打ちかけの文';
await regenerate();
if ($('daily-input').value === '打ちかけの文') {
  ok('一度転記した文は、入力欄に残っていなくても二度と転記しない');
} else {
  fail(`再転記された: ${JSON.stringify($('daily-input').value)}`);
}

// 添削に成功すると onDailyCorrect が入力欄を空にする。そこで習熟用タブの
// 入力欄に残った誤り文からもう一度生成しても、**同じ文を再び転記しない**こと
// (再転記するとシートに重複行ができ、無駄なGemini呼び出しにもなる)。
$('daily-input').value = '';
await regenerate();
if ($('daily-input').value === '') {
  ok('添削後に入力欄が空になっても、転記済みの文は復活しない(シートの重複行を防ぐ)');
} else {
  fail(`空にした後に再転記された: ${JSON.stringify($('daily-input').value)}`);
}

// 「複数文を1行にまとめて入力」(このタブが認めている使い方)された中に
// 同じ文が含まれている場合も、行単位ではなく本文への部分一致で検出する。
fakeErrorSentence = 'He go to school every day.';
$('daily-input').value = 'I like tea. He go to school every day.';
await regenerate();
if ($('daily-input').value === 'I like tea. He go to school every day.') {
  ok('1行にまとめられた文の中に同じ文があれば追記しない(行単位ではなく部分一致)');
} else {
  fail(`1行にまとめられた文を検出できなかった: ${JSON.stringify($('daily-input').value)}`);
}

fakeErrorSentence = "She don't like coffee.";
$('daily-input').value = '';
if ($('shuujuku-input').value !== '') {
  ok('誤りがあった場合は入力欄を消さない(どの文が弾かれたか見比べられるように)');
} else {
  fail('誤りがあったのに入力欄が消えている');
}

// 添削の待ち時間(数十秒)の間に習熟用タブが誤り文を転記した場合、その分まで
// 消してしまわないこと(2026-08-06修正。以前は成功時に無条件で入力欄を空に
// していたため、転記されたばかりの文が「転記しました」と表示されたまま
// 消えていた)。
// **割り込みは click() の直後に同期的に行うこと**: fetchモックの応答は
// マイクロタスクで解決するため、await sleep(0)(マクロタスク)を挟むと
// その時点で添削が完了してしまい、「クリア後に追記」する形になって検証に
// ならない(最初これで誤った失敗を出した)。
document.querySelector('[data-tab="daily"]').click();
geminiMode = 'correction';
geminiCalls = 0;
$('daily-input').value = 'I go to the park yesterday.';
$('daily-correct').click();
$('daily-input').value = `${$('daily-input').value}\n待ち時間中に転記された文。`;
for (let i = 0; i < 200 && geminiCalls < 2; i += 1) await sleep(50);
await sleep(300);
if ($('daily-input').value === '待ち時間中に転記された文。') {
  ok('添削中に追記された文は消さず、シートへ送った分だけを取り除く');
} else {
  fail(`待ち時間中の追記が保持されていない: ${JSON.stringify($('daily-input').value)}`);
}
$('daily-input').value = '';

// ---------------------------------------------------------------------------
// [29] 習熟用タブ: 単語・句動詞など「完全な文ではないもの」(2026-08-06追加)
//
// 単語・句動詞をそのまま添削(correctEnglishText)にかけると、文ではないので
// 必ず「誤り」と判定され、カードにならずDailyConversationタブへ転記されて
// しまう。**添削を通さない別経路へ振り分けられること**がこの機能の要点。
// ---------------------------------------------------------------------------
console.log('\n[29] 習熟用タブ: 単語・句動詞からカードを作る');

document.querySelector('[data-tab="shuujuku"]').click();
$('shuujuku-clear-stock').click();
await sleep(20);
geminiMode = 'shuujuku_sentence';
geminiCalls = 0;
correctionCalls = 0;

$('shuujuku-input').value = 'give up';
$('shuujuku-generate').click();
for (let i = 0; i < 200; i += 1) {
  await sleep(50);
  if ($('shuujuku-generate-status').textContent.includes('生成しました')) break;
}

const fromPhrase = JSON.parse(localStorage.getItem('anki_tool_shuujuku_stock') || '[]');
if (fromPhrase.length === 1) {
  ok('単語・句動詞でもカードになる(添削で弾かれない)');
} else {
  fail(`生成されたカード数: ${fromPhrase.length}(期待:1) / ${$('shuujuku-generate-status').textContent}`);
}
if (correctionCalls === 0) {
  ok('文ではないので、正誤の添削は呼ばない(必ず「誤り」になってしまうため)');
} else {
  fail(`添削の呼び出し回数: ${correctionCalls}(期待:0)`);
}
if (geminiCalls === 1) {
  ok('AI呼び出しはカード生成の1回だけ');
} else {
  fail(`Gemini呼び出し回数: ${geminiCalls}(期待:1)`);
}

const phraseItem = fromPhrase[0] || {};
if (phraseItem.examples?.length === 3) {
  ok('その表現を使った例文が3つ作られる');
} else {
  fail(`examples: ${JSON.stringify(phraseItem.examples)}`);
}
// 入力そのものは文ではないので、英文の経路と違い1つ目の例文に流用しない。
if (phraseItem.examples?.[0][0] !== 'give up') {
  ok('入力した表現そのものは例文に流用しない(文ではないため)');
} else {
  fail('入力表現がそのまま例文になっている');
}
if (phraseItem.pattern === FAKE_SHUUJUKU_FROM_PHRASE.pattern) {
  ok('その表現が使われる文法構成(pattern)が入る');
} else {
  fail(`pattern: ${JSON.stringify(phraseItem.pattern)}`);
}
// 1件だけのときは例文3つ(語句の数+2、ただし最低3)。
if (lastPhrasePrompt.includes('ちょうど3個')) {
  ok('1件だけなら例文3つ');
} else {
  fail('1件のときの例文数の指示が想定と違う');
}
if (phraseItem.source_kind === 'phrase'
  && phraseItem.source_topic === 'give up'
  && phraseItem.source_label === '由来: 入力した単語・表現') {
  ok('由来がphraseとして記録される(guid・重複検出に使う)');
} else {
  fail(`由来: ${JSON.stringify([phraseItem.source_kind, phraseItem.source_topic])}`);
}

const phraseStatus = $('shuujuku-generate-status').textContent;
if (phraseStatus.includes('単語・表現') && phraseStatus.includes('give up')) {
  ok('どちらとして扱ったかを結果に出す(取り違えに気づけるように)');
} else {
  fail(`結果メッセージ: ${phraseStatus}`);
}
if (!phraseStatus.includes('誤り')) {
  ok('DailyConversationタブへの転記もしない');
} else {
  fail(`誤り扱いされている: ${phraseStatus}`);
}

// 文末に「.」があれば、短くても英文として添削される(取り違えたときの逃げ道)。
$('shuujuku-clear-stock').click();
await sleep(20);
correctionCalls = 0;
$('shuujuku-input').value = 'She likes coffee.';
$('shuujuku-generate').click();
for (let i = 0; i < 200 && correctionCalls < 1; i += 1) await sleep(50);
await sleep(200);
if (correctionCalls === 1) {
  ok('文末に「.」を付ければ、5語以内でも英文として添削される');
} else {
  fail(`添削の呼び出し回数: ${correctionCalls}(期待:1)`);
}

// 英文と単語を混ぜて入力したときに、両方が1回ずつにまとまること。
$('shuujuku-clear-stock').click();
$('shuujuku-input').value = '';
await sleep(20);
geminiCalls = 0;
correctionCalls = 0;
$('shuujuku-input').value = "I've been working here since 2020.\ngive up\nlook forward to";
$('shuujuku-generate').click();
for (let i = 0; i < 200; i += 1) {
  await sleep(50);
  if ($('shuujuku-generate-status').textContent.includes('生成しました')) break;
}
await sleep(200);
// 添削1回 + 英文のカード生成1回 + 表現のカード生成1回 = 3回
// (表現が2件でも1回にまとまることの確認を兼ねる)
if (geminiCalls === 3) {
  ok('英文と表現が混ざっていても、AI呼び出しは合計3回にまとまる');
} else {
  fail(`Gemini呼び出し回数: ${geminiCalls}(期待:3)`);
}
const mixed = JSON.parse(localStorage.getItem('anki_tool_shuujuku_stock') || '[]');
// 英文は1文=1枚のまま。単語・表現は2件でもまとめて1枚(2026-08-06に変更)。
if (mixed.filter((i) => i.source_kind === 'phrase').length === 1
  && mixed.filter((i) => i.source_kind === 'sentence').length === 1) {
  ok('英文は1文=1枚、単語・表現は何件でもまとめて1枚になる');
} else {
  fail(`内訳: ${JSON.stringify(mixed.map((i) => i.source_kind))}`);
}
// 入力した語句の数に応じて、1枚のカードに載る例文の数を増やす
// (2026-08-06、片桐の想定)。**入力が何件でもカードは1枚**で、例文の数だけが
// 1件→3 / 2件以上→4 と増える。上限はカードの例文欄の数(I1Ex1〜I1Ex4)。
// 2026-10-26までは上限10にしていたが、5つ目以降はカードに載らず黙って
// 捨てられていた(音声の料金だけはかかっていた)ため4へ戻した。
// 例文の本数はプロンプトで指示する契約なので、送ったプロンプトを検証する
// (モックの返す値の長さを見てもモック自身の値でしかない)。
const phraseExampleCases = [
  { input: ['give up', 'look forward to'], total: 4 },
  { input: ['give up', 'look forward to', 'put off'], total: 4 },
  { input: ['a', 'b', 'c', 'd', 'e', 'f'], total: 4 },
  // 1文に2つまでが自然に作れる目安なので、9件以上で一部が例文に出ない可能性を警告する。
  { input: ['a', 'b', 'c', 'd', 'e', 'f', 'g', 'h', 'i'], total: 4, mayOmit: true },
];
for (const c of phraseExampleCases) {
  $('shuujuku-clear-stock').click();
  $('shuujuku-input').value = '';
  await sleep(20);
  lastPhrasePrompt = '';
  $('shuujuku-input').value = c.input.join('\n');
  $('shuujuku-generate').click();
  for (let i = 0; i < 200 && !lastPhrasePrompt; i += 1) await sleep(50);
  await sleep(200);

  if (lastPhrasePrompt.includes(`ちょうど${c.total}個`)) {
    ok(`${c.input.length}件の入力 → 例文${c.total}つを指示する`);
  } else {
    fail(`${c.input.length}件のときの例文数の指示が想定と違う`);
  }
  // 入力した表現をすべて1回の呼び出しでAIに渡していること。
  if (c.input.every((p, i) => lastPhrasePrompt.includes(`[${i + 1}] ${p}`))) {
    ok(`  入力${c.input.length}件すべてを1回の呼び出しでAIに渡している`);
  } else {
    fail('  入力した表現がプロンプトに含まれていない');
  }
  // 何件入れてもカードは1枚にまとまること(2026-08-06、片桐の想定)。
  const madeCards = JSON.parse(localStorage.getItem('anki_tool_shuujuku_stock') || '[]');
  if (madeCards.length === 1) {
    ok(`  ${c.input.length}件入れてもカードは1枚にまとまる`);
  } else {
    fail(`  カード枚数: ${madeCards.length}(期待:1)`);
  }
  const omitNote = $('shuujuku-generate-status').textContent.includes('一部の表現が例文に出てこない');
  if (omitNote === Boolean(c.mayOmit)) {
    ok(`  上限超えの警告の有無が正しい(${c.mayOmit ? '出す' : '出さない'})`);
  } else {
    fail('  上限超えの警告の有無が逆');
  }
}

// 区切りは改行のみ(2026-08-06、片桐の選択)。カンマ等で1行に並べてしまった
// 場合、以前は語数が6を超えて「英文」と判定され、添削で「誤り」になって
// DailyConversationへ転記され**カードが1枚もできない**という一番分かりにくい
// 失敗になっていた。少なくとも1枚は作ったうえで案内する。
$('shuujuku-clear-stock').click();
$('shuujuku-input').value = '';
await sleep(20);
geminiCalls = 0;
correctionCalls = 0;
$('shuujuku-input').value = 'give up, look forward to, put off';
$('shuujuku-generate').click();
for (let i = 0; i < 200; i += 1) {
  await sleep(50);
  if ($('shuujuku-generate-status').textContent.includes('生成しました')) break;
}
await sleep(200);

const crowdedStock = JSON.parse(localStorage.getItem('anki_tool_shuujuku_stock') || '[]');
const crowdedStatus = $('shuujuku-generate-status').textContent;
if (crowdedStock.length === 1 && crowdedStock[0].source_kind === 'phrase') {
  ok('カンマで1行に並べても、表現として扱われカードは作られる(添削で消えない)');
} else {
  fail(`カード: ${JSON.stringify(crowdedStock.map((i) => i.source_kind))} / ${crowdedStatus}`);
}
if (correctionCalls === 0) {
  ok('カンマ区切りの行を英文として添削に回さない(「誤り」でDailyConversationへ飛ばさない)');
} else {
  fail(`添削の呼び出し回数: ${correctionCalls}(期待:0)`);
}
if (crowdedStatus.includes('1行に複数') && crowdedStatus.includes('改行のみ')) {
  ok('1行に複数件が並んでいることを警告し、改行で分けるよう案内する');
} else {
  fail(`警告が出ていない: ${crowdedStatus}`);
}

// すべて大文字の入力は、カード生成の前に通常の表記へ直す(2026-08-06、片桐の
// 要望)。直さないと添削が大文字を理由に「誤り」と判定し、カードにならずに
// DailyConversationタブへ転記されてしまう。添削のカテゴリは
// 「文法/語彙/自然さ/誤りなし」の4つだけで大文字用の分類が無く、
// system_instructionはApps Scriptと揃える決まりなので、**送る前に直す**しかない。
$('shuujuku-clear-stock').click();
$('shuujuku-input').value = '';
await sleep(20);
geminiCalls = 0;
correctionCalls = 0;
lastPhrasePrompt = '';
lastCorrectionPrompt = '';
$('shuujuku-input').value = 'GIVE UP\nI HAVE BEEN WORKING HERE SINCE 2020.';
$('shuujuku-generate').click();
for (let i = 0; i < 200; i += 1) {
  await sleep(50);
  if ($('shuujuku-generate-status').textContent.includes('生成しました')) break;
}
await sleep(200);

if (lastPhrasePrompt.includes('[1] give up') && !lastPhrasePrompt.includes('GIVE UP')) {
  ok('全部大文字の単語は小文字に直してからカードを作る');
} else {
  fail('単語の大文字が直っていない');
}
// 文は素直に小文字化すると "i have been..." になって別の誤りを作ってしまう。
// 文頭と一人称の I は大文字に戻すこと。
if (lastCorrectionPrompt.includes("I have been working here since 2020.")) {
  ok('全部大文字の英文は、文頭と一人称のIを大文字に戻した表記で添削へ送る');
} else {
  fail(`添削へ送った本文が想定と違う: ${lastCorrectionPrompt.slice(0, 200)}`);
}
const recasedStatus = $('shuujuku-generate-status').textContent;
if (recasedStatus.includes('すべて大文字') && recasedStatus.includes('GIVE UP → give up')) {
  ok('どう直したかを結果に出す(固有名詞は復元できないため確認できるように)');
} else {
  fail(`自動修正の通知が無い: ${recasedStatus}`);
}
const recasedStock = JSON.parse(localStorage.getItem('anki_tool_shuujuku_stock') || '[]');
if (recasedStock.some((i) => i.source_kind === 'phrase' && i.source_topic === 'give up')) {
  ok('カード側にも直した表記が使われる(guidが大文字版と分かれない)');
} else {
  fail(`カード: ${JSON.stringify(recasedStock.map((i) => [i.source_kind, i.source_topic]))}`);
}

// 大文字小文字が混ざっている入力には触らないこと(勝手に書き換えない)。
$('shuujuku-clear-stock').click();
$('shuujuku-input').value = '';
await sleep(20);
lastPhrasePrompt = '';
$('shuujuku-input').value = 'Give UP';
$('shuujuku-generate').click();
for (let i = 0; i < 200 && !lastPhrasePrompt; i += 1) await sleep(50);
await sleep(150);
if (lastPhrasePrompt.includes('[1] Give UP')) {
  ok('小文字が混ざっている入力はそのまま扱う(勝手に書き換えない)');
} else {
  fail('大文字小文字が混ざった入力を書き換えてしまっている');
}
if (!$('shuujuku-generate-status').textContent.includes('すべて大文字')) {
  ok('直していないときは自動修正の通知を出さない');
} else {
  fail('直していないのに通知が出ている');
}

// ===========================================================================
// 一括出力タブ(2026-08-20追加)
// ===========================================================================
console.log('\n[19] 一括出力: buildApkg({groups}) が複数種別を1つの.apkgにまとめる');
{
  // UIを通さず buildApkg を直接呼んで、複数デッキ・複数ノートタイプが
  // 1つの.apkgに入ることを確かめる(一括出力タブの中核)。
  const { buildApkg: buildApkgDirect } = await import('../docs/lib/apkg.js');
  const defs = JSON.parse(readFileSync(join(DOCS, 'shared/card_defs.json'), 'utf8')).defs;
  const schema = JSON.parse(readFileSync(join(DOCS, 'shared/anki_schema.json'), 'utf8'));
  const blob = await buildApkgDirect({
    ankiSchema: schema,
    groups: [
      {
        cardDef: defs.word,
        startDue: 500,
        items: [{
          word: 'bulktest', reading: '', pos: 'adj.', meaning: 'テスト',
          example: 'A bulktest word.', example_ja: 'テスト。', example_blank: '', note: '',
        }],
      },
      {
        cardDef: defs.shuujuku,
        items: [{
          deck_title: '習熟用', num: '007', badge: '007',
          pattern_en: 'It is <mark>形容詞</mark> to do', pattern_jp: '〜するのは形容詞だ',
          ex1_en: 'It is fun to study.', ex1_jp: '勉強は楽しい。',
          ex2_en: '', ex2_jp: '', ex3_en: '', ex3_jp: '', ex4_en: '', ex4_jp: '',
          tip: '', source: '', all_audio: '',
          source_kind: 'chat', source_topic: 'bulk-test',
        }],
      },
    ],
  });
  const zip = await window.JSZip.loadAsync(Buffer.from(await blob.arrayBuffer()));
  const { DatabaseSync } = await import('node:sqlite');
  const { writeFileSync, unlinkSync } = await import('node:fs');
  const tmp = join(HERE, '.uitest_bulk_direct.anki2');
  writeFileSync(tmp, await zip.file('collection.anki2').async('nodebuffer'));
  try {
    const db = new DatabaseSync(tmp);
    const col = db.prepare('SELECT decks, models FROM col').get();
    const deckNames = Object.values(JSON.parse(col.decks)).map((d) => d.name).sort();
    const modelNames = Object.values(JSON.parse(col.models)).map((m) => m.name).sort();
    const notes = db.prepare('SELECT mid FROM notes').all();
    const cards = db.prepare('SELECT COUNT(*) AS n FROM cards').get();
    if (deckNames.includes('03 すきま・自分の弱点::単語') && deckNames.includes('02 昼・声に出す::習熟用')) {
      ok(`デッキが種別ごとに分かれて入っている: ${deckNames.join(' / ')}`);
    } else {
      fail(`デッキが想定外: ${deckNames.join(' / ')}`);
    }
    if (modelNames.includes('Vocab (単語 v1)') && modelNames.includes('ATSU方式 (音読用・TTS対応)')) {
      ok('ノートタイプが2種類とも入っている');
    } else {
      fail(`ノートタイプが想定外: ${modelNames.join(' / ')}`);
    }
    if (notes.length === 2) ok('ノートが2件(種別ごとに1件ずつ)');
    else fail(`ノート数: ${notes.length}(期待:2)`);
    // 単語は2テンプレート、習熟用は1テンプレートなので 2+1=3 枚
    if (cards.n === 3) ok('カードが3枚(単語2枚 + 習熟用1枚)');
    else fail(`カード枚数: ${cards.n}(期待:3)`);
    if (new Set(notes.map((n) => n.mid)).size === 2) ok('ノートが別々のノートタイプに割り当たっている');
    else fail('ノートのmidが1種類しかない');
    db.close();
  } finally {
    try { unlinkSync(tmp); } catch { /* 残っても検証結果に影響しない */ }
  }
}

console.log('\n[20] 一括出力タブ: 内訳の表示と書き出し');
document.querySelector('[data-tab="bulk"]').click();
if ($('tab-bulk').hidden === false) ok('一括出力タブに切り替わった');
else fail('一括出力タブに切り替わらない');

// DailyConversation は前のセクションで読み込んだ行が残っているため、
// この検証では対象から外して習熟用の1件だけに絞る。
$('bulk-include-daily').checked = false;
$('bulk-refresh').click();
{
  const rows = Array.from($('bulk-summary').children).map((li) => li.textContent);
  // 単語/AIに質問/習熟用/DailyConversation + 合計 の5行
  if (rows.length === 5) ok('内訳が5行(4種別 + 合計)で描画された');
  else fail(`内訳の行数: ${rows.length}(期待:5)`);
  if (rows[2].includes('習熟用') && rows[2].includes('1 件')) {
    ok('習熟用の未出力が1件と数えられている');
  } else {
    fail(`習熟用の行: ${rows[2]}`);
  }
  if (rows[3].includes('含めない設定です')) ok('DailyConversationを外した理由が表示される');
  else fail(`DailyConversationの行: ${rows[3]}`);
  if (rows[4].includes('合計') && rows[4].includes('1 件')) ok('合計が1件');
  else fail(`合計の行: ${rows[4]}`);
}

downloaded = null;
$('bulk-export').click();
for (let i = 0; i < 200 && !downloaded; i += 1) await sleep(50);
if (!downloaded) {
  fail('.apkg が生成されなかった');
} else {
  await dumpApkgAndCheck(downloaded, {
    expectedNoteCount: 1,
    expectedCardCount: 1,
    firstFieldEquals: '習熟用',
    tmpName: '.uitest_bulk.anki2',
  });
  const afterStock = JSON.parse(localStorage.getItem('anki_tool_shuujuku_stock') || '[]');
  if (afterStock.length === 0) ok('出力成功後、習熟用ストックが空になった');
  else fail(`出力後の習熟用ストック件数: ${afterStock.length}(期待:0)`);
  const summaryAfter = Array.from($('bulk-summary').children).map((li) => li.textContent);
  if (summaryAfter[4].includes('0 件')) ok('出力後に内訳が数え直されている');
  else fail(`出力後の合計: ${summaryAfter[4]}`);
}

$('shuujuku-clear-stock').click();
$('shuujuku-input').value = '';
await sleep(20);

// ===========================================================================
// TTS音声の設定(2026-10-05追加: 音声エンジン・Gemini TTS の新しい音声)
// ===========================================================================
console.log('\n[30] TTS音声の設定(エンジン・音声の選択肢)');
{
  const engine = $('tts-engine');
  if ([...engine.options].map((o) => o.value).join(',') === 'cloud,gemini' && engine.value === 'cloud') {
    ok('音声エンジンは Cloud / Gemini の2択で、既定は従来どおり Cloud');
  } else {
    fail(`音声エンジンの選択肢が想定外: ${[...engine.options].map((o) => o.value)} / ${engine.value}`);
  }
  const models = [...$('tts-gemini-model').options].map((o) => o.value);
  if (models.includes('gemini-3.8-flash-tts') && models.includes('gemini-3.8-flash-lite-tts')
      && $('tts-gemini-model').value === 'gemini-3.8-flash-tts') {
    ok('Gemini TTS のモデルに Gemini 3.8 Flash TTS / Flash-Lite TTS があり、既定は 3.8 Flash TTS');
  } else {
    fail(`Gemini TTS のモデルの選択肢が想定外: ${models} / ${$('tts-gemini-model').value}`);
  }
  const gv = [...$('tts-gemini-voice').options].filter((o) => o.value !== '__custom__');
  if (gv.length === 30 && $('tts-gemini-voice').value === 'Iapetus') {
    ok('Gemini TTS の音声はプリセット30種類から選べる(既定 Iapetus)');
  } else {
    fail(`Gemini TTS の音声の選択肢: ${gv.length} 件 / 既定 ${$('tts-gemini-voice').value}`);
  }
  const cv = [...$('tts-voice').options].filter((o) => o.value.includes('-Chirp3-HD-'));
  if ($('tts-voice').tagName === 'SELECT' && cv.length === 30
      && $('tts-voice').value === 'en-US-Chirp3-HD-Iapetus') {
    ok('Cloud の音声も入力欄ではなく一覧(Chirp 3: HD の30種類)から選べる');
  } else {
    fail(`Cloud の音声の選択肢: ${$('tts-voice').tagName} / ${cv.length} 件 / ${$('tts-voice').value}`);
  }

  // 言語を変えると、音声も同じ名前の別の言語のものに切り替わる
  // (音声名と言語が食い違うと Cloud TTS が400を返すため)。
  $('tts-lang').value = 'en-GB';
  $('tts-lang').dispatchEvent(new window.Event('change'));
  if ($('tts-voice').value === 'en-GB-Chirp3-HD-Iapetus'
      && localStorage.getItem('anki_tool_tts_voice') === 'en-GB-Chirp3-HD-Iapetus') {
    ok('言語をイギリス英語にすると、音声も en-GB の同じ名前に切り替わる');
  } else {
    fail(`言語変更後の音声: ${$('tts-voice').value}`);
  }
  $('tts-lang').value = 'en-US';
  $('tts-lang').dispatchEvent(new window.Event('change'));

  // キーが無いまま Cloud を選んでいると、各タブの③に「音声無しで出力する」と出る。
  $('tts-api-key').value = '';
  $('tts-api-key').dispatchEvent(new window.Event('change'));
  const line = window.document.querySelector('#tab-word [data-tts-summary]');
  if (line && line.textContent.includes('音声無しで出力') && line.classList.contains('warn')) {
    ok('音声が付かない状態のとき、③にその理由が出る(黙って音声無しにしない)');
  } else {
    fail(`③の音声の状態表示: ${line && line.textContent}`);
  }

  // Gemini TTS に切り替えると、Gemini 用の欄だけが表示される。
  engine.value = 'gemini';
  engine.dispatchEvent(new window.Event('change'));
  if ($('tts-gemini-box').hidden === false && $('tts-cloud-box').hidden === true
      && localStorage.getItem('anki_tool_tts_engine') === 'gemini') {
    ok('Gemini TTS を選ぶと Gemini 用の設定欄に切り替わり、選択が保存される');
  } else {
    fail('エンジン切り替え時の表示/保存が想定外');
  }
  if (line.textContent.includes('Gemini 3.8 Flash TTS / Iapetus')) {
    ok(`③に使う音声が表示される: ${line.textContent}`);
  } else {
    fail(`③の音声の状態表示: ${line.textContent}`);
  }

  // 読み方の指示は Gemini 3.8 以降だけ(古いモデルに送ると400になりうる)。
  $('tts-gemini-model').value = 'gemini-2.5-pro-preview-tts';
  $('tts-gemini-model').dispatchEvent(new window.Event('change'));
  const disabledForOld = $('tts-gemini-style').disabled;
  $('tts-gemini-model').value = 'gemini-3.8-flash-tts';
  $('tts-gemini-model').dispatchEvent(new window.Event('change'));
  if (disabledForOld && !$('tts-gemini-style').disabled) {
    ok('読み方の指示の欄は Gemini 3.8 以降のときだけ使える');
  } else {
    fail('読み方の指示の欄の有効/無効が想定外');
  }
}

console.log('\n[31] Gemini TTS で音声を付けて .apkg を出力する');
{
  geminiMode = 'word';
  geminiCalls = 0;
  geminiTtsRequests.length = 0;
  $('tts-gemini-voice').value = 'Kore';
  $('tts-gemini-voice').dispatchEvent(new window.Event('change'));
  $('tts-gemini-style').value = 'slow and clear';
  $('tts-gemini-style').dispatchEvent(new window.Event('change'));
  // MP3 への圧縮(lamejs)は使わない設定にして、WAV のまま入る経路を確かめる。
  globalThis.lamejs = null;

  $('word-input').value = 'resilient | She remained resilient.';
  $('word-generate').click();
  for (let i = 0; i < 100 && geminiCalls < 1; i += 1) await sleep(50);
  await sleep(200);

  downloaded = null;
  $('word-export').click();
  for (let i = 0; i < 200 && !downloaded; i += 1) await sleep(50);
  if (!downloaded) {
    fail('Gemini TTS 付きの .apkg が生成されなかった');
  } else {
    const req = geminiTtsRequests[0];
    if (geminiTtsRequests.length === 1 && req.url.includes('/models/gemini-3.8-flash-tts:generateContent')) {
      ok('例文1フィールドにつき Gemini TTS(gemini-3.8-flash-tts)を1回呼ぶ');
    } else {
      fail(`Gemini TTS の呼び出し: ${geminiTtsRequests.length} 回 / ${req && req.url}`);
    }
    const part = req?.body?.contents?.[0]?.parts?.[0] || {};
    const voice = req?.body?.generationConfig?.speechConfig?.voiceConfig?.prebuiltVoiceConfig?.voiceName;
    if (voice === 'Kore' && part.speechMetadata?.style === 'slow and clear' && !part.text.includes('[sound:')) {
      ok('選んだ音声(Kore)と読み方の指示が送られ、本文には音声タグを含めない');
    } else {
      fail(`Gemini TTS のリクエスト本文が想定外: ${JSON.stringify(req && req.body).slice(0, 300)}`);
    }
    const zip = await window.JSZip.loadAsync(Buffer.from(await downloaded.arrayBuffer()));
    const mediaMap = JSON.parse(await zip.file('media').async('string'));
    const names = Object.values(mediaMap);
    if (names.length === 1 && names[0].endsWith('.wav')) {
      ok(`MP3にできないときは WAV のまま埋め込む: ${names[0]}`);
    } else {
      fail(`埋め込まれた音声: ${JSON.stringify(mediaMap)}`);
    }
    const wav = await zip.file('0').async('nodebuffer');
    if (wav.subarray(0, 4).toString() === 'RIFF') ok('埋め込まれた音声は正しいWAV(RIFFヘッダー付き)');
    else fail('埋め込まれた音声がWAVになっていない');
  }

  // lamejs があれば MP3 に圧縮して入れる(容量が約1/6になる)。
  globalThis.lamejs = {
    Mp3Encoder: class {
      encodeBuffer() { return new Int8Array([1, 2, 3]); }
      flush() { return new Int8Array([4]); }
    },
  };
  $('word-reset-exported').click();
  await sleep(20);
  geminiTtsRequests.length = 0;
  downloaded = null;
  $('word-export').click();
  for (let i = 0; i < 200 && !downloaded; i += 1) await sleep(50);
  if (downloaded) {
    const zip = await window.JSZip.loadAsync(Buffer.from(await downloaded.arrayBuffer()));
    const names = Object.values(JSON.parse(await zip.file('media').async('string')));
    if (names.length >= 1 && names.every((n) => n.endsWith('.mp3'))) {
      ok('lamejs が使えるときは MP3 に圧縮して埋め込む');
    } else {
      fail(`MP3 になっていない: ${names}`);
    }
  } else {
    fail('2回目の出力ができなかった');
  }
  delete globalThis.lamejs;

  // 後片付け: 既定(Cloud・音声付けない状態)に戻す
  $('tts-engine').value = 'cloud';
  $('tts-engine').dispatchEvent(new window.Event('change'));
  $('word-clear-stock').click();
  await sleep(20);
}

console.log('\n[32] 使い勝手(すべて選択・タブの件数・下書き保存・設定への案内)');
{
  geminiMode = 'word';
  geminiCalls = 0;
  $('word-input').value = 'slated | It is slated.\ngive up';
  $('word-generate').click();
  for (let i = 0; i < 100 && geminiCalls < 1; i += 1) await sleep(50);
  await sleep(200);

  const badge = window.document.querySelector('[data-count-for="word"]');
  if (badge && badge.hidden === false && badge.textContent === '2') {
    ok('タブに「まだ出力していない件数」(2)が出る');
  } else {
    fail(`タブの件数表示: hidden=${badge && badge.hidden} text=${badge && badge.textContent}`);
  }

  const selectAll = window.document.querySelector('input[data-select-all="word-stock-list"]');
  selectAll.checked = true;
  selectAll.dispatchEvent(new window.Event('change', { bubbles: true }));
  const boxes = [...$('word-stock-list').querySelectorAll('input[type="checkbox"]')];
  if (boxes.length === 2 && boxes.every((b) => b.checked)) ok('「すべて選択」で一覧の行がまとめて選ばれる');
  else fail(`すべて選択の結果: ${boxes.map((b) => b.checked)}`);
  $('word-delete-selected').click();
  await sleep(20);
  if (JSON.parse(localStorage.getItem('anki_tool_word_stock') || '[]').length === 0
      && badge.hidden === true && selectAll.checked === false) {
    ok('まとめて削除でき、件数バッジと「すべて選択」も元に戻る');
  } else {
    fail('すべて選択→削除の後の状態が想定外');
  }

  // 入力途中の文章は保存され、生成に成功して欄が空になったら保存も消える。
  $('ai-ask-input').value = 'draft question';
  $('ai-ask-input').dispatchEvent(new window.Event('input'));
  await sleep(500);
  if (localStorage.getItem('anki_tool_draft_ai-ask-input') === 'draft question') {
    ok('入力途中の文章がこの端末に保存される(再読み込みしても消えない)');
  } else {
    fail('入力途中の文章が保存されていない');
  }
  $('ai-ask-input').value = '';
  $('ai-ask-input').dispatchEvent(new window.Event('input'));
  await sleep(500);

  // Ctrl+Enter で生成ボタンを押せる
  geminiCalls = 0;
  $('word-input').value = 'resilient';
  $('word-input').dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Enter', ctrlKey: true, bubbles: true }));
  for (let i = 0; i < 100 && geminiCalls < 1; i += 1) await sleep(50);
  await sleep(200);
  if (geminiCalls === 1 && localStorage.getItem('anki_tool_draft_word-input') === null) {
    ok('Ctrl+Enter で生成でき、成功して欄が空になると下書きも消える');
  } else {
    fail(`Ctrl+Enter の結果: geminiCalls=${geminiCalls} draft=${localStorage.getItem('anki_tool_draft_word-input')}`);
  }
  $('word-clear-stock').click();
  await sleep(20);

  // APIキーが無く、まだログインしていない端末では、ログインへ案内する
  // (キーはログイン時にWorkerから配られるため。2026-10-26、以前は手入力へ
  // 誘導していて⚙設定の「ふつうは何も入力する必要はありません」と食い違っていた)。
  const savedKey = $('api-key').value;
  const savedWorkerUrl = $('oauth-worker-url').value;
  // 前のセクションでログインした状態が残っていれば、ログイン前の端末を再現する。
  // Worker方式(既定)の端末を想定するので、Worker URL も入れておく。
  if (!$('header-signout').hidden) $('header-signout').click();
  $('oauth-worker-url').value = 'https://worker.example.test';
  $('api-key').value = '';
  $('word-input').value = 'test';
  $('word-generate').click();
  await sleep(50);
  if ($('settings').hidden === true
      && $('word-generate-status').textContent.includes('Googleにログイン')) {
    ok('キーが無くログイン前なら、ログインすれば自動で設定されることを案内する');
  } else {
    fail(`ログイン前のキー未設定の案内が想定外: ${$('word-generate-status').textContent}`);
  }

  // Worker を使わない設定(従来方式)では、設定がきちんと開いてキー欄に案内される
  // (以前は設定が通常画面の上に重なって出るだけで、ボタンの表示も変わらなかった)。
  $('oauth-worker-url').value = '';
  $('word-generate').click();
  await sleep(20);
  if ($('settings').hidden === false && $('main-content').hidden === true
      && $('settings-toggle').textContent.includes('閉じる')
      && window.document.activeElement === $('api-key')
      && $('app-notice').hidden === false) {
    ok('APIキーが無いときは設定を開いてキー欄にフォーカスし、上部に理由を出す');
  } else {
    fail(`APIキー未設定時の案内が想定外(settings.hidden=${$('settings').hidden}, `
      + `main.hidden=${$('main-content').hidden}, focus=${window.document.activeElement?.id})`);
  }
  window.document.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Escape' }));
  if ($('settings').hidden === true && $('main-content').hidden === false) ok('Esc で設定を閉じられる');
  else fail('Esc で設定が閉じない');
  $('oauth-worker-url').value = savedWorkerUrl;
  $('api-key').value = savedKey;
  $('word-input').value = '';

  // 設定の目次は、実在するグループだけを指している
  const targets = [...$('settings-nav').querySelectorAll('button[data-target]')].map((b) => b.dataset.target);
  if (targets.length >= 6 && targets.every((id) => $(id) && $(id).classList.contains('settings-group'))) {
    ok(`設定の目次(${targets.length}項目)がすべて実在するグループを指している`);
  } else {
    fail(`設定の目次の移動先がおかしい: ${targets.filter((id) => !$(id))}`);
  }
  if ($('sync-auto-pull').closest('label').classList.contains('checkbox')) {
    ok('「起動時に自動で読み込む」のチェックボックスが他と同じ見た目(label.checkbox)');
  } else {
    fail('「起動時に自動で読み込む」のラベルのクラスが想定外');
  }
}

console.log('\n[33] プレビューで、ノートから作られるすべてのカードを切り替えて見られる');
{
  geminiMode = 'grammar_multi';
  geminiCalls = 0;
  $('ai-ask-input').value = 'patience と patient の違い';
  $('ai-ask-generate').click();
  for (let i = 0; i < 100 && geminiCalls < 2; i += 1) await sleep(50);
  await sleep(200);
  // 1問目(選択肢あり・穴あき例文あり)は3種類すべてのカードが作られる
  // (2026-10-07に「3. 誤答理由の想起」を廃止して4種類→3種類)
  const first = $('ai-ask-stock-list').querySelector('li button');
  first.click();
  const tabs = [...$('preview-templates').querySelectorAll('button')];
  if (dialogOpened && $('preview-templates').hidden === false && tabs.length === 3) {
    ok(`カードの種類ごとのボタンが出る: ${tabs.map((b) => b.textContent).join(' / ')}`);
  } else {
    fail(`プレビューのカード切り替え: hidden=${$('preview-templates').hidden} 件数=${tabs.length}`);
  }
  const before = $('preview-frame').srcdoc;
  tabs[2].click();
  if ($('preview-frame').srcdoc !== before && tabs[2].classList.contains('active')) {
    ok('ボタンでプレビューするカードが切り替わる');
  } else {
    fail('プレビューのカードが切り替わらない');
  }
  $('preview-close').click();
  // 2問目(選択肢なし)は「選択肢を見ずに答える」等が作られないので、そのボタンも出ない
  $('ai-ask-stock-list').querySelectorAll('li button')[1].click();
  const tabs2 = [...$('preview-templates').querySelectorAll('button')];
  if (tabs2.length < 3) ok(`作られないカードはボタンに出さない(${tabs2.length} 種類)`);
  else fail(`選択肢の無い問題でも3種類のボタンが出ている: ${tabs2.length}`);
  $('preview-close').click();
  $('ai-ask-clear-stock').click();
  $('shuujuku-clear-stock').click();
  await sleep(20);
}

console.log('\n[34] 「🔊 TTS」(ankitts:)を押しても起動しないとき、登録の方法を案内する');
// 2026-10-05: 「一番上のTTSボタンを押しても何も起こらない」と報告された。
// 原因はそのPCに ankitts: が登録されていなかったことで、ブラウザは登録の無い
// スキームを何も言わずに無視する。押した後にページからフォーカスが外れなければ
// (= 確認ダイアログも新しいタブも出なければ)案内を出すことを固定する。
{
  globalThis.localToolLaunchWaitMs = 80;
  const prevented = [];
  // jsdom に ankitts: への遷移をさせない(app.js のハンドラの後に走る)
  const stopNavigation = (e) => {
    if (e.target.closest && e.target.closest('a[href^="ankitts:"]')) {
      prevented.push(e.defaultPrevented);
      e.preventDefault();
    }
  };
  document.addEventListener('click', stopNavigation);
  const notice = $('app-notice');
  // a.click() はダウンロードを捕まえるため先頭で空にしてあるので、
  // クリックイベントを直接送る
  const clickLink = (el) => el.dispatchEvent(
    new window.MouseEvent('click', { bubbles: true, cancelable: true }));
  const launch = $('header-launch-tts');

  clickLink(launch);
  if (/起動しています/.test(notice.textContent) && !notice.hidden) {
    ok('押した直後に「起動しています」と出る(数秒何も起きないように見えないように)');
  } else {
    fail(`押した直後の表示: ${notice.textContent}`);
  }
  await sleep(200);
  if (notice.textContent.includes('TTSボタンを使えるようにする.bat')
      && notice.classList.contains('error')) {
    ok('フォーカスが外れないまま時間が過ぎると、登録用のバッチを案内する(自動で消えない)');
  } else {
    fail(`未登録のときの案内が出ない: ${notice.textContent}`);
  }

  // 登録済み: ブラウザの確認ダイアログやツールの新しいタブでフォーカスが外れる
  clickLink(launch);
  window.dispatchEvent(new window.Event('blur'));
  await sleep(200);
  if (!notice.textContent.includes('.bat')) {
    ok('起動してページからフォーカスが外れたら、案内は出さない');
  } else {
    fail('起動できているのに未登録の案内が出た');
  }

  // 起動を待っている間の押し直しは止める(2つ目が同じポートを取り合うため)
  prevented.length = 0;
  clickLink(launch);
  clickLink(launch);
  window.dispatchEvent(new window.Event('blur'));
  if (prevented[0] === false && prevented[1] === true) {
    ok('起動を待っている間に押し直しても、2つ目は起動しない');
  } else {
    fail(`押し直しの扱いがおかしい: ${JSON.stringify(prevented)}`);
  }
  // ⚙設定の中の起動リンクにも同じ処理が付いている
  const settingsLink = [...document.querySelectorAll('#set-pc a[href^="ankitts:"]')][0];
  clickLink(settingsLink);
  if (/起動しています/.test(notice.textContent)) ok('⚙設定の中の起動リンクにも同じ案内が付いている');
  else fail('⚙設定の中の起動リンクに案内が付いていない');
  window.dispatchEvent(new window.Event('blur'));

  document.removeEventListener('click', stopNavigation);
  delete globalThis.localToolLaunchWaitMs;
}

// ===========================================================================
// 意味・本質問題(2026-10-07追加)
// ===========================================================================
console.log('\n[35] AIに質問: 意味・本質問題の生成と .apkg への出力');
{
  $('ai-ask-clear-stock').click();
  $('shuujuku-clear-stock').click();
  await sleep(20);

  geminiMode = 'grammar_multi_meaning';
  geminiCalls = 0;
  geminiTtsRequests.length = 0;
  $('ai-ask-input').value = 'unless otherwise instructed の otherwise はどういう意味?';
  $('ai-ask-generate').click();
  for (let i = 0; i < 100 && geminiCalls < 2; i += 1) await sleep(50);
  await sleep(200);

  const schema = lastGrammarMultiBody?.generationConfig?.responseSchema;
  if (lastGrammarMultiBody?.generationConfig?.responseMimeType === 'application/json'
      && schema?.properties?.problems && schema?.properties?.meaning) {
    ok('問題の生成は共有スキーマで応答の構造を指定する(長い応答でJSONが壊れないように)');
  } else {
    fail(`generationConfig: ${JSON.stringify(lastGrammarMultiBody?.generationConfig)}`);
  }
  const stock = JSON.parse(localStorage.getItem('anki_tool_ai_ask_stock') || '[]');
  const meaning = stock.filter((it) => it.pattern === '意味・本質問題');
  if (stock.length === 4 && meaning.length === 1) {
    ok('3問に意味・本質問題1問が加わる(接尾辞を対象にした1問は捨てられる)');
  } else {
    fail(`ストック: ${JSON.stringify(stock.map((it) => it.pattern))}`);
  }
  if ($('ai-ask-generate-status').textContent.includes('うち意味・本質問題 1 件')) {
    ok('完了メッセージに意味・本質問題の件数が出る');
  } else {
    fail(`完了メッセージ: ${$('ai-ask-generate-status').textContent}`);
  }

  // Gemini TTS(テスト用の偽の音声)で音声を付けて出力する。
  $('tts-engine').value = 'gemini';
  $('tts-engine').dispatchEvent(new window.Event('change'));
  globalThis.lamejs = null;
  downloaded = null;
  $('ai-ask-export').click();
  for (let i = 0; i < 200 && !downloaded; i += 1) await sleep(50);
  if (!downloaded) {
    fail('意味・本質問題を含む .apkg が生成されなかった');
  } else {
    // ord0「1. 判断問題」: 4件とも / ord1「2. セルフチェック」: 選択肢のある
    // 選択問題と意味・本質問題 / ord2「4. 例文穴埋め」: <b> のある例文を持つ
    // 選択問題と意味・本質問題。
    await dumpApkgAndCheck(downloaded, {
      expectedNoteCount: 4,
      expectedCardCount: 8,
      expectedOrdCounts: { 0: 4, 1: 2, 2: 2 },
      firstFieldEquals: '選択問題',
      tmpName: '.uitest_meaning.anki2',
      // 音声: 選択問題の解答と例文 / 誤り訂正・記述式の解答 / 意味・本質問題の
      // 例文だけ(解答は日本語なので付けない) = 5
      mediaCount: 5,
    });

    const ttsTexts = geminiTtsRequests.map((r) => r.body?.contents?.[0]?.parts?.[0]?.text || '');
    if (ttsTexts.length > 0 && ttsTexts.every((t) => !/[\u3040-\u30ff\u4e00-\u9fff]/.test(t))) {
      ok(`音声にする文章に日本語が1つも含まれない(${ttsTexts.length} 件)`);
    } else {
      fail(`日本語を読み上げようとしている: ${JSON.stringify(ttsTexts)}`);
    }
    if (ttsTexts.some((t) => t.includes('unless otherwise instructed'))) {
      ok('意味・本質問題の例文(英文)には音声を付ける');
    } else {
      fail(`意味・本質問題の例文に音声が付いていない: ${JSON.stringify(ttsTexts)}`);
    }

    const zip = await window.JSZip.loadAsync(Buffer.from(await downloaded.arrayBuffer()));
    const { DatabaseSync } = await import('node:sqlite');
    const { writeFileSync, unlinkSync } = await import('node:fs');
    const tmp = join(HERE, '.uitest_meaning_fields.anki2');
    writeFileSync(tmp, await zip.file('collection.anki2').async('nodebuffer'));
    try {
      const db = new DatabaseSync(tmp);
      const rows = db.prepare('SELECT flds FROM notes ORDER BY id').all().map((r) => r.flds.split('\x1f'));
      db.close();
      const m = rows.find((f) => f[0] === '意味・本質問題');
      // フィールドの並び: Pattern, Question, Choices, Answer, Example, ...
      if (m && !m[3].includes('[sound:') && m[4].includes('[sound:')) {
        ok('意味・本質問題の解答(日本語)には音声タグが無く、例文には付いている');
      } else {
        fail(`意味・本質問題のフィールド: Answer=${m && m[3]} / Example=${m && m[4]}`);
      }
    } finally {
      try { unlinkSync(tmp); } catch { /* 残っても検証結果に影響しない */ }
    }
  }

  // 後片付け
  delete globalThis.lamejs;
  $('tts-engine').value = 'cloud';
  $('tts-engine').dispatchEvent(new window.Event('change'));
  $('ai-ask-clear-stock').click();
  $('shuujuku-clear-stock').click();
  await sleep(20);
}

console.log('\n[36] 複数端末間の同期(ヘッダーの「🔄 同期」、2026-10-26追加)');
{
  const waitSyncStatus = async () => {
    for (let i = 0; i < 100; i += 1) {
      const el = $('header-sync-status');
      if (!el.classList.contains('loading') && el.textContent && !el.textContent.endsWith('...')) return el.textContent;
      await sleep(50);
    }
    return $('header-sync-status').textContent;
  };
  const rowOf = (key) => syncValues.find((r) => r[0] === key);
  const parseRow = (key) => JSON.parse((rowOf(key) || [key]).slice(1).join('') || '[]');

  syncSheetExists = false;
  syncValues = [];
  syncWrites = 0;
  $('header-sync-now').click();
  let text = await waitSyncStatus();
  if (text.includes('同期しました') && syncSheetExists && syncWrites === 1 && rowOf('word_stock_items')) {
    ok('同期で隠しタブを作り、3ストックを書き込む');
  } else {
    fail(`同期の結果が想定外: ${text.slice(0, 120)} / sheet=${syncSheetExists} writes=${syncWrites}`);
  }

  // 他の端末が足したカードを取り込める(最初の同期で書けていなければ、以降は確かめられない)
  if (!rowOf('word_stock_items')) syncValues = [['word_stock_items', '[]']];
  const remoteWords = parseRow('word_stock_items');
  const now = new Date().toISOString();
  remoteWords.push({
    id: 'remote-word-1', word: 'serendipity', meaning: '思いがけない幸運', generated_at: now, updated_at: now,
  });
  rowOf('word_stock_items').splice(1, Infinity, JSON.stringify(remoteWords));
  $('header-sync-now').click();
  text = await waitSyncStatus();
  if (text.includes('同期しました') && $('word-stock-list').textContent.includes('serendipity')) {
    ok('他の端末が足したカードを取り込む');
  } else {
    fail(`リモートのカードが取り込まれない: ${text.slice(0, 120)}`);
  }

  // シート上のデータが壊れていたら、書き戻さない(他端末のカードを消さないため)
  const writesBefore = syncWrites;
  rowOf('word_stock_items').splice(1, Infinity, '[{"id":"remote-word-1"');
  $('header-sync-now').click();
  text = await waitSyncStatus();
  if (text.includes('読み取れなかった') && syncWrites === writesBefore) {
    ok('壊れたリモートを読んだときは書き戻しを中止する');
  } else {
    fail(`壊れたリモートでも書き戻した可能性: ${text.slice(0, 120)} / writes ${writesBefore}→${syncWrites}`);
  }
  $('word-clear-stock').click();
  await sleep(20);
}

console.log('\n[37] Gemini TTS が1日の上限に当たっても、カードは音声なしで出力できる(2026-10-26)');
{
  // 片桐の報告: 「Geminiの使用制限が掛かったようなので別のモデルを選択しても
  // .apkg の生成に失敗する」。音声のモデル(TTS音声 → モデル)は文章用のモデルとは
  // 別の設定・別の上限なので、文章用を切り替えても直らず、出力全体が止まっていた。
  $('tts-engine').value = 'gemini';
  $('tts-engine').dispatchEvent(new window.Event('change'));
  // [31] と別の音声にする(同じ文・同じ設定の音声はページ内で使い回すため、
  // そのままだと合成を呼ばずに済んでしまい、上限の経路を通らない)
  $('tts-gemini-voice').value = 'Puck';
  $('tts-gemini-voice').dispatchEvent(new window.Event('change'));
  geminiMode = 'word';
  geminiCalls = 0;
  $('word-input').value = 'resilient | She remained resilient.';
  $('word-generate').click();
  for (let i = 0; i < 100 && geminiCalls < 1; i += 1) await sleep(50);
  await sleep(200);

  geminiTtsDailyQuota = true;
  const asked = [];
  const realConfirm = globalThis.confirm;
  globalThis.confirm = (msg) => { asked.push(msg); return true; };
  window.confirm = globalThis.confirm;
  downloaded = null;
  $('word-export').click();
  for (let i = 0; i < 200 && !downloaded; i += 1) await sleep(50);
  await sleep(100);
  globalThis.confirm = realConfirm;
  window.confirm = realConfirm;
  geminiTtsDailyQuota = false;

  if (asked.length === 1 && asked[0].includes('音声なしで') && asked[0].includes('TTS音声')
      && asked[0].includes('Cloud TTS') && !asked[0].includes('"error"')) {
    ok('上限に当たったら、音声の設定(TTS音声)を案内したうえで、音声なしで出力するか1回だけ確かめる');
  } else {
    fail(`確認の内容・回数が想定外: ${asked.length} 回 / ${(asked[0] || '').slice(0, 200)}`);
  }
  if (downloaded) {
    const zip = await window.JSZip.loadAsync(Buffer.from(await downloaded.arrayBuffer()));
    const names = Object.values(JSON.parse(await zip.file('media').async('string')));
    if (names.length === 0) ok('音声の上限に当たっても .apkg は出力される(音声なし)');
    else fail(`音声なしのはずが音声が入っている: ${names}`);
  } else {
    fail('音声の上限で .apkg の出力ごと止まった');
  }
  const st = $('word-export-status').textContent;
  if (st.includes('音声なしで出力しました') && st.includes('出力済みの印を外す')) {
    ok('完了メッセージに、音声なしで出力したことと後から音声を付ける方法を出す');
  } else {
    fail(`完了メッセージが想定外: ${st.slice(0, 200)}`);
  }
  const line = window.document.querySelector('#tab-word [data-tts-summary]').textContent;
  if (line.includes('今日')) ok(`音声の欄に今日の使用回数を出す: ${line}`);
  else fail(`音声の欄に使用回数が出ていない: ${line}`);

  // 「キャンセル」を選べば従来どおり出力をやめ、カードは残す
  $('word-reset-exported').click();
  await sleep(20);
  geminiTtsDailyQuota = true;
  globalThis.confirm = () => false;
  window.confirm = globalThis.confirm;
  downloaded = null;
  $('word-export').click();
  for (let i = 0; i < 100 && !$('word-export-status').textContent.includes('上限'); i += 1) await sleep(50);
  globalThis.confirm = realConfirm;
  window.confirm = realConfirm;
  geminiTtsDailyQuota = false;
  if (!downloaded && $('word-export-status').textContent.includes('TTS音声')
      && JSON.parse(localStorage.getItem('anki_tool_word_stock')).some((it) => !it.exported_at)) {
    ok('キャンセルしたら出力せず、カードは未出力のまま残る(エラーは音声の設定を案内する)');
  } else {
    fail(`キャンセル時の挙動が想定外: downloaded=${Boolean(downloaded)} / ${$('word-export-status').textContent.slice(0, 150)}`);
  }

  $('tts-engine').value = 'cloud';
  $('tts-engine').dispatchEvent(new window.Event('change'));
  $('word-clear-stock').click();
  await sleep(20);
}

// ===========================================================================
// [38] 選んだモデルが混雑しているときの予備のモデル(2026-11-13)
// ===========================================================================
console.log('\n[38] 選んだモデルが混雑しているとき、予備のモデルで生成する');
{
  if ($('fallback-model').value === 'gemini-flash-lite-latest') {
    ok('予備のモデルの既定は gemini-flash-lite-latest');
  } else {
    fail(`予備のモデルの既定が想定外: ${JSON.stringify($('fallback-model').value)}`);
  }

  const chosen = $('model').value;
  geminiOverloadedModel = chosen;
  geminiTextModelsUsed.length = 0;
  geminiMode = 'word';
  geminiCalls = 0;
  const before = JSON.parse(localStorage.getItem('anki_tool_word_stock') || '[]').length;
  $('word-input').value = 'resilient | She is resilient.';
  $('word-generate').click();
  for (let i = 0; i < 200 && geminiCalls < 1; i += 1) await sleep(50);
  await sleep(300);
  geminiOverloadedModel = '';
  const after = JSON.parse(localStorage.getItem('anki_tool_word_stock') || '[]').length;
  const notice = $('app-notice').textContent;
  if (after === before + 1 && geminiTextModelsUsed.at(-1) === 'gemini-flash-lite-latest') {
    ok(`混雑した ${chosen} の代わりに予備で生成し、カードが追加された(呼んだ順 ${geminiTextModelsUsed.join(' → ')})`);
  } else {
    fail(`予備で生成されない: ${before}→${after}件 / ${geminiTextModelsUsed.join(',')} / ${$('word-generate-status').textContent.slice(0, 120)}`);
  }
  if (!$('app-notice').hidden && notice.includes('予備のモデル') && notice.includes(chosen)) {
    ok('予備へ切り替えたことを画面上端で知らせる');
  } else {
    fail(`切り替えの知らせが出ていない: ${JSON.stringify(notice)}`);
  }

  // 「使わない」にすると切り替えず、今までどおりエラーになる
  $('fallback-model').value = '';
  $('fallback-model').dispatchEvent(new window.Event('change'));
  geminiOverloadedModel = chosen;
  geminiTextModelsUsed.length = 0;
  $('word-input').value = 'tenacious | He is tenacious.';
  $('word-generate').click();
  for (let i = 0; i < 200 && !$('word-generate-status').classList.contains('error'); i += 1) await sleep(50);
  geminiOverloadedModel = '';
  if (geminiTextModelsUsed.every((m) => m === chosen) && $('word-generate-status').textContent.includes('混雑')) {
    ok('予備を「使わない」にすると切り替えず、混雑のエラーを出す');
  } else {
    fail(`「使わない」でも切り替えた: ${geminiTextModelsUsed.join(',')}`);
  }
  if (localStorage.getItem('anki_tool_gemini_fallback_model') === '') ok('「使わない」も保存される');
  else fail('予備のモデルの選択が保存されていない');
  $('fallback-model').value = 'gemini-flash-lite-latest';
  $('fallback-model').dispatchEvent(new window.Event('change'));
  $('word-clear-stock').click();
  await sleep(20);
}

console.log(failures
  ? `\n❌ ${failures} 件の問題があります。`
  : '\n✅ Web版UIの通し動作(単語・AIに質問・習熟用(音読)・DailyConversation・'
    + '一括出力の各タブ)はすべて正常です。');
process.exit(failures ? 1 : 0);
