// tools/test_coach_ui.mjs
// ---------------------------------------------------------------------------
// 「予定と判断」の画面(2026-12-08追加)を jsdom 上で動かして確かめる。
// 決めは coach/DESIGN.md の「Web ツールを「予定と判断」の画面に」と
// 「予定と判断の画面:見直しと置いた記録」(残りの一覧の番号を節の見出しに書く)。
//
// 節(見出しの [番号] は下の section() が振る):
//   開いた直後(ログインしていない)      … 予定の画面だけ・タブ 5 つは隠れる・「ツール ↗」
//   設定の取り寄せ(一覧の 4・5 番)      … 失敗の後の「読み直す」で取り直す・同時に呼んでも
//                                          同じ結果を待つ・ID が無い誤りでトークンを捨てない
//   PC がまだ書いていない                 … 案内の文(一覧の 11 番 = 夜 23:00 も書く)
//   PC が書いた中身を出す                 … 401 の取り直し・タグを文字のまま出す
//   判断に答える / カレンダー             … Web の行だけを書く・別の端末の分を消さない
//   PC の行へ書くリクエスト 0 件
//   answers の行が 2 つある(一覧の 2 番) … 読む時に合わせ、書く時に 1 行へまとめる
//   時計の遅い端末(一覧の 10 番)         … 「変える」は後から押した方が勝つ
//   古い物を落とす(一覧の 9 番)          … answers 90 日・calendar 30 日
//   PC が止まっているかも / ログアウト
//   ログインから戻る(一覧の 6 番)        … ?tools=1 が残り、ツールの画面に戻る
//   新しい端末を開いた時(一覧の 4 番)    … 2 か所の取り寄せが同じ結果を受け取る
//
// 【実物のシート・Google・Worker には触らない】fetch を偽物に差し替える。
//
//   cd tools && node test_coach_ui.mjs
// ---------------------------------------------------------------------------

import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { JSDOM } from 'jsdom';

const HERE = dirname(fileURLToPath(import.meta.url));
const DOCS = join(dirname(HERE), 'docs');

// ---------------------------------------------------------------------------
// 確かめの道具
// ---------------------------------------------------------------------------
let failures = 0;
let passes = 0;
let sectionNo = 0;
const ok = (m) => { console.log(`  ✅ ${m}`); passes += 1; };
const fail = (m) => { console.error(`  ❌ ${m}`); failures += 1; };
/** cond が真なら OK。名前(m)は「何がどうなっているか」を 1 行で書く。 */
const check = (cond, m, detail = '') => (cond ? ok(m) : fail(detail ? `${m}(${detail})` : m));
/** 節の見出し(番号は順に振る)。 */
const section = (title) => { sectionNo += 1; console.log(`\n[${sectionNo}] ${title}`); };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
async function waitFor(cond, ms = 3000) {
  const end = Date.now() + ms;
  while (Date.now() < end) {
    if (cond()) return true;
    await sleep(20);
  }
  return cond();
}

const WORKER = 'https://anki-tool-oauth.anki-tool-oauth-worker.workers.dev';
const SHEET_ID = 'sheet-coach-test';
const DAY_MS = 24 * 3600 * 1000;

// --- 日付(画面と同じく、朝 4 時より前は前の日) ---
function keyOf(d) {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}
const base = new Date(Date.now() - 4 * 3600 * 1000);
const dayPlus = (n) => keyOf(new Date(base.getFullYear(), base.getMonth(), base.getDate() + n));
const TODAY = dayPlus(0);
const D2 = dayPlus(2);
const D5 = dayPlus(5);
const md = (key) => { const [, m, d] = key.split('-').map(Number); return `${m}/${d}`; };
/** 今から hours 時間前の時刻(固定の日付にすると、日がたつと古い物として落ちるため)。 */
const hoursAgo = (hours) => new Date(Date.now() - hours * 3600 * 1000).toISOString();

// ---------------------------------------------------------------------------
// 偽のスプレッドシート(_Coach と _AppSync)と偽の Worker
// ---------------------------------------------------------------------------
let coachExists = false;
let coachRows = []; // [[キー, JSON の文字列], ...]
const writes = []; // {method, range, keys:[...]}(節ごとに空にする)
const allWrites = []; // 全体の記録(空にしない)
let addSheetTitles = [];
let failNextCoachRead401 = false;
let refreshCalls = 0;
// Worker の /appconfig
let appConfigCalls = 0;
let failNextAppConfig = false;
let appConfigDelayMs = 0;
let tokenCalls = 0;

function freshPcRows({ publishedAt = new Date().toISOString() } = {}) {
  return [
    ['today', JSON.stringify({
      board: '00 12/9水 昨日80分○ 今週1/1日',
      title: '12/9(水) ふつうの日',
      lines: ['朝 01 聞く 10分', '<b>太字ではない</b> & <img src=x onerror="window.__xss=1">'],
      foot: ['昨日 80 分 ○ 今週 1/1 日', '<i>foot</i>'],
      at: publishedAt,
    })],
    ['decisions', JSON.stringify([
      { id: 'd1', asked_at: publishedAt, question: '朝の 01 を 10 分にしますか', detail: '<b>理由</b>:聞く時間が足りない', choices: ['はい', 'いいえ'], allow_note: true },
      { id: 'd2', asked_at: publishedAt, question: '04 の上限を下げますか', detail: '', choices: ['下げる', 'そのまま'], allow_note: false },
    ])],
    ['roadmap', JSON.stringify([
      { when: '12/12(土)朝', what: '看板と予定カード', you: '看板を見る' },
      { when: '12/25(金)', what: '全体の完了の点検', you: 'なし' },
    ])],
    ['kinds', JSON.stringify([
      { name: '休み', minutes: 0, mark: '休' },
      { name: '短い日', minutes: 30, mark: '短' },
      { name: '前倒し', minutes: null, mark: '前' },
    ])],
    ['published_at', JSON.stringify(publishedAt)],
    // 別の端末が先に答えた分(d2)
    ['answers', JSON.stringify([{ id: 'd2', choice: '下げる', note: '', at: hoursAgo(3) }])],
  ];
}

const PC_KEYS = ['today', 'decisions', 'roadmap', 'kinds', 'published_at'];

/** そのキーの最初の行の B 列。 */
function coachRaw(key) {
  const row = coachRows.find((r) => r[0] === key);
  return row ? row[1] : undefined;
}
/** そのキーの行の番号(1 始まり)をすべて。 */
function rowsOf(key) {
  return coachRows.map((r, i) => (r[0] === key ? i + 1 : 0)).filter(Boolean);
}
function setCoachRaw(key, value) {
  coachRows[coachRows.findIndex((r) => r[0] === key)] = [key, value];
}

function handleSheets(url, init) {
  const decoded = decodeURIComponent(String(url));
  const method = init.method || 'GET';
  if (method === 'GET' && decoded.includes('?fields=sheets.properties.title')) {
    return { sheets: [{ properties: { title: '添削結果' } }, { properties: { title: '_AppSync' } },
      ...(coachExists ? [{ properties: { title: '_Coach' } }] : [])] };
  }
  if (method === 'POST' && /:batchUpdate$/.test(decoded) && !decoded.includes('values:batchUpdate')) {
    const body = JSON.parse(init.body);
    for (const r of body.requests) {
      const props = r.addSheet?.properties;
      addSheetTitles.push({ title: props?.title, hidden: props?.hidden });
      if (props?.title === '_Coach') coachExists = true;
    }
    writes.push({ method, range: 'addSheet', keys: [] });
    return {};
  }
  if (decoded.includes('_AppSync!')) {
    if (method === 'GET') return { values: [] };
    throw new Error(`この試験で _AppSync へ書くことは無いはず: ${method} ${decoded}`);
  }
  if (decoded.includes('/values/_Coach!')) {
    const range = decoded.slice(decoded.indexOf('/values/') + 8).split('?')[0];
    if (method === 'GET') {
      if (!coachExists) throw new Error('無いタブを読もうとした');
      return { values: coachRows.map((r) => [...r]) };
    }
    const body = JSON.parse(init.body);
    const keys = body.values.map((v) => v[0]);
    const record = { method, range, keys, pcRowHit: false };
    if (method === 'PUT') {
      const m = /^_Coach!A(\d+):B(\d+)$/.exec(range);
      if (!m || m[1] !== m[2]) throw new Error(`想定外の PUT の範囲: ${range}`);
      const row = Number(m[1]);
      // 書く先の行が、書く前の時点で PC の行だったか
      record.pcRowHit = PC_KEYS.includes(coachRows[row - 1]?.[0]);
      writes.push(record);
      allWrites.push(record);
      coachRows[row - 1] = body.values[0];
      return {};
    }
    if (method === 'POST' && range.endsWith(':append')) {
      writes.push(record);
      allWrites.push(record);
      coachRows.push(...body.values);
      return { updates: { updatedRows: body.values.length } };
    }
  }
  throw new Error(`想定外の Sheets 呼び出し: ${method} ${decoded}`);
}

const jsonRes = (data, status = 200) => {
  const text = JSON.stringify(data);
  return { ok: status < 400, status, text: async () => text, json: async () => data };
};

async function fakeFetch(url, init = {}) {
  const u = String(url);
  if (u.startsWith('./') || u.startsWith('http://localhost')) {
    const rel = u.replace('http://localhost:8000/', '').replace(/^\.\//, '').split('?')[0];
    const body = readFileSync(join(DOCS, rel), 'utf8');
    return { ok: true, status: 200, text: async () => body };
  }
  if (u.startsWith(WORKER)) {
    if (u.endsWith('/refresh')) {
      refreshCalls += 1;
      return jsonRes({ access_token: `ya29.coach-${refreshCalls}`, expires_in: 3600 });
    }
    if (u.endsWith('/token')) {
      tokenCalls += 1;
      return jsonRes({ access_token: 'ya29.coach-return', expires_in: 3600, refresh_token: 'refresh-return' });
    }
    if (u.endsWith('/appconfig')) {
      appConfigCalls += 1;
      if (appConfigDelayMs) await sleep(appConfigDelayMs);
      if (failNextAppConfig) {
        failNextAppConfig = false;
        return jsonRes({ error: 'internal', error_description: '偽の Worker の一時的な失敗' }, 500);
      }
      return jsonRes({ spreadsheet_id: SHEET_ID, sheet_name: null, gemini_api_key: null, tts_api_key: null });
    }
    throw new Error(`想定外の Worker 呼び出し: ${u}`);
  }
  if (u.includes('sheets.googleapis.com')) {
    const decoded = decodeURIComponent(u);
    if (failNextCoachRead401 && (init.method || 'GET') === 'GET' && decoded.includes('/values/_Coach!')) {
      failNextCoachRead401 = false;
      const t = '{"error":{"code":401,"message":"Request had invalid authentication credentials.","status":"UNAUTHENTICATED"}}';
      return { ok: false, status: 401, text: async () => t };
    }
    try {
      const data = handleSheets(u, init);
      return { ok: true, status: 200, json: async () => data, text: async () => JSON.stringify(data) };
    } catch (e) {
      fail(e.message);
      const t = JSON.stringify({ error: { message: e.message } });
      return { ok: false, status: 400, text: async () => t };
    }
  }
  if (u.includes('generativelanguage.googleapis.com')) {
    return { ok: true, status: 200, json: async () => ({ models: [] }) };
  }
  throw new Error(`想定外の fetch: ${u}`);
}

// ---------------------------------------------------------------------------
// ページの用意(最後の節でもう 1 つ開くので、関数にしてある)
// ---------------------------------------------------------------------------
console.log('予定と判断の画面の試験(jsdom / シート・Worker は偽物)');

const html = readFileSync(join(DOCS, 'index.html'), 'utf8');

function openPage(url) {
  const page = new JSDOM(html, { url, runScripts: 'outside-only', pretendToBeVisual: true });
  const w = page.window;
  globalThis.window = w;
  globalThis.document = w.document;
  globalThis.localStorage = w.localStorage;
  globalThis.sessionStorage = w.sessionStorage;
  globalThis.HTMLElement = w.HTMLElement;
  globalThis.confirm = () => true;
  globalThis.alert = () => {};
  w.confirm = globalThis.confirm;
  w.alert = globalThis.alert;
  Object.defineProperty(w, 'crypto', { value: globalThis.crypto, configurable: true });
  w.HTMLDialogElement = w.HTMLElement;
  const dlg = w.document.getElementById('preview-dialog');
  dlg.showModal = () => {};
  dlg.close = () => {};
  globalThis.fetch = fakeFetch;
  w.fetch = fakeFetch;
  return w;
}

let window = openPage('http://localhost:8000/');
localStorage.clear();
// 最後に開いたタブの記録が残っていても、予定の画面ではタブを出さない。
localStorage.setItem('anki_tool_last_tab', 'daily');

const $ = (id) => window.document.getElementById(id);
const isShown = (el) => {
  for (let n = el; n && n.nodeType === 1; n = n.parentElement) if (n.hidden) return false;
  return true;
};
const decisionEl = (id) => window.document.querySelector(`.coach-decision[data-decision-id="${id}"]`);
const pressChoice = (id, label) => [...decisionEl(id).querySelectorAll('button[data-coach-choice]')]
  .find((b) => b.textContent === label).click();

/** 「読み直す」を押し、判断の一覧が描き直されるまで待つ(前の描画のまま進まないよう、先に空にする)。 */
async function reloadCoach() {
  $('coach-decisions').replaceChildren();
  $('coach-reload').click();
  await waitFor(() => Boolean(decisionEl('d1')) && Boolean(decisionEl('d2')));
}

/** coach-status に出た文を全部ためる(途中で上書きされた誤りも拾うため)。 */
const coachStatusTexts = [];
function watchCoachStatus() {
  new window.MutationObserver((records) => {
    for (const r of records) for (const n of r.addedNodes) coachStatusTexts.push(n.textContent);
  }).observe($('coach-status'), { childList: true, subtree: true, characterData: true });
}

// ---------------------------------------------------------------------------
section('開いた直後(ログインしていない)— 予定の画面だけが出る');
await import(new URL('../docs/app.js', import.meta.url));
await sleep(300);
watchCoachStatus();

check(isShown($('coach-view')), '予定の画面が出ている');
check(!isShown($('tools-view')), 'ツールの部分(タブ 5 つの入れ物)が隠れている');
const panels = ['word', 'ai_ask', 'shuujuku', 'daily', 'bulk'].map((k) => $(`tab-${k}`));
check(panels.every((p) => p && !isShown(p)), '今のタブ 5 つ(単語・AIに質問・習熟用・DailyConversation・一括出力)がどれも見えない');
check([...window.document.querySelectorAll('.tab-btn')].every((b) => !isShown(b)), 'タブのボタンも見えない');
const openTools = $('header-open-tools');
check(openTools && isShown(openTools), 'ヘッダーに「ツール ↗」がある');
check(openTools?.getAttribute('target') === '_blank', '「ツール ↗」は target=_blank', openTools?.getAttribute('target'));
check(openTools?.getAttribute('href') === '?tools=1', '「ツール ↗」は ?tools=1 を指す', openTools?.getAttribute('href'));
check((openTools?.getAttribute('rel') || '').includes('noopener'), '「ツール ↗」は rel=noopener');
check(!isShown($('header-open-plan')), '予定の画面では「予定 ↗」は隠れている');
check(['header-signin', 'header-sync-now', 'settings-toggle'].every((id) => $(id) && isShown($(id))), 'ヘッダーのログイン・同期・設定はそのまま');
check(isShown($('coach-signin-card')) && $('coach-signin-card').textContent.includes('ログインすると予定と判断が出ます'),
  'ログインしていない時は「ログインすると予定と判断が出ます」');
check(Boolean($('coach-signin')) && isShown($('coach-signin')), 'ログインのボタンがある');
check(!isShown($('coach-body')), 'ログインしていない時は中身を出さない');
check(localStorage.getItem('anki_tool_last_tab') === 'daily', '予定の画面は最後に開いたタブの記録を変えない');
check(appConfigCalls === 0, 'ログインしていない時は設定を取りに行かない', String(appConfigCalls));

// ---------------------------------------------------------------------------
section('設定の取り寄せ(一覧の 4・5 番)— 失敗の後も読み直しで取り直す・同時の呼び出しは同じ結果を待つ');
localStorage.setItem('anki_tool_google_refresh_token', 'refresh-fake');
// (a) 1 回目は Worker が失敗する → スプレッドシートIDがまだ無い
failNextAppConfig = true;
$('coach-reload').click();
await waitFor(() => $('coach-status').textContent.includes('スプレッドシートID'));
check($('coach-status').textContent.includes('スプレッドシートIDがまだありません'),
  '設定の取り寄せに失敗すると「スプレッドシートIDがまだありません」と出る', $('coach-status').textContent);
check(appConfigCalls === 1, '1 回目の読み直しで設定を 1 回取りに行った', String(appConfigCalls));
const refreshAfterFail = refreshCalls;
check(refreshAfterFail === 1, 'ログインのトークンは 1 回だけ取った', String(refreshAfterFail));

// (b) 読み直しを 2 回続けて押す(Worker は遅い)→ 取り直して、2 つとも同じ結果を待つ
appConfigDelayMs = 150;
coachStatusTexts.length = 0;
$('coach-reload').click();
$('coach-reload').click();
await waitFor(() => isShown($('coach-empty')));
await sleep(100);
appConfigDelayMs = 0;
check(appConfigCalls === 2, '失敗の後の「読み直す」で設定を取り直した・2 回押しても取りに行くのは 1 回', `計 ${appConfigCalls} 回`);
check(!coachStatusTexts.some((t) => t.includes('スプレッドシートID')),
  '同時に押した後の方も、取り寄せの途中を待って「IDがまだありません」を出さない', JSON.stringify(coachStatusTexts));
check(refreshCalls === refreshAfterFail, 'ID が無い誤りはログインの誤りとしない(トークンを捨てず、取り直していない)',
  `取り直し ${refreshCalls - refreshAfterFail} 回`);
check(localStorage.getItem('anki_tool_sheets_spreadsheet_id') === SHEET_ID, 'スプレッドシートIDを Worker から受け取った');

// ---------------------------------------------------------------------------
section('ログイン済み・PC がまだ書いていない(_Coach が無い)— 案内の文(一覧の 11 番)');
$('coach-reload').click();
await waitFor(() => isShown($('coach-empty')));
check(isShown($('coach-empty')) && $('coach-empty').textContent.includes('PC がまだ書いていません(毎朝 4:30・12:00 と夜 23:00)'),
  '「PC がまだ書いていません(毎朝 4:30・12:00 と夜 23:00)」と出る', $('coach-empty').textContent.trim());
check(!isShown($('coach-signin-card')), 'ログイン済みならログインの案内は消える');
check(!coachExists && writes.length === 0, '読むだけではタブを作らない・何も書かない', JSON.stringify(writes));
check(appConfigCalls === 2, '取り寄せに成功した後は、読み直しても設定を取りに行かない', String(appConfigCalls));

// ---------------------------------------------------------------------------
section('PC が書いた中身を出す — 401 を 1 回受けても取り直して読む・タグは文字のまま');
coachExists = true;
coachRows = freshPcRows();
failNextCoachRead401 = true;
const refreshBefore = refreshCalls;
$('coach-reload').click();
await waitFor(() => isShown($('coach-body')));
check(isShown($('coach-body')) && !isShown($('coach-empty')), '中身が出る');
check(refreshCalls === refreshBefore + 1, '401 を受けたらトークンを 1 回取り直して読み直した', `${refreshCalls - refreshBefore} 回`);

const todayBox = $('coach-today');
check(todayBox.textContent.includes('00 12/9水 昨日80分○ 今週1/1日'), '① 今日:看板が出る');
check(todayBox.textContent.includes('12/9(水) ふつうの日'), '① 今日:題が出る');
const lis = [...todayBox.querySelectorAll('li')].map((li) => li.textContent);
check(lis.length === 2 && lis[1].includes('<b>太字ではない</b>'), '① 今日:lines の <b> は文字のまま出る', JSON.stringify(lis));
check(!todayBox.querySelector('b') && !todayBox.querySelector('img') && !todayBox.querySelector('i'),
  '① 今日:lines・foot の中のタグは HTML として差し込まれない');
check(todayBox.textContent.includes('<i>foot</i>'), '① 今日:foot も文字のまま出る');
check(window.__xss === undefined, '差し込まれた onerror は動いていない');

const decisionEls = [...window.document.querySelectorAll('.coach-decision')];
check(decisionEls.length === 2, '② 判断:2 件出る', String(decisionEls.length));
const d1 = decisionEl('d1');
const d2 = decisionEl('d2');
const d1Buttons = [...(d1?.querySelectorAll('button[data-coach-choice]') || [])].map((b) => b.textContent);
check(JSON.stringify(d1Buttons) === JSON.stringify(['はい', 'いいえ']), '② 判断:choices からボタンができる', JSON.stringify(d1Buttons));
check(Boolean(d1?.querySelector('input[data-coach-note]')), '② 判断:allow_note なら一言の欄がある');
check(!d2?.querySelector('input[data-coach-note]'), '② 判断:allow_note でなければ一言の欄は無い');
check(!d1?.querySelector('b') && d1?.textContent.includes('<b>理由</b>'), '② 判断:detail も文字のまま出る');
check(d2?.textContent.includes('答え済み:下げる') && Boolean(d2?.querySelector('button[data-coach-change]')),
  '② 判断:answers に同じ id があれば「答え済み:○○(時刻)・変える」');

const roadmapRows = [...$('coach-roadmap').querySelectorAll('tbody tr')].map((tr) => [...tr.children].map((td) => td.textContent));
check(roadmapRows.length === 2 && roadmapRows[0].join('|') === '12/12(土)朝|看板と予定カード|看板を見る', '④ 完了までの予定:表が出る', JSON.stringify(roadmapRows));
check($('coach-published').textContent.includes('PC が最後に書いた時刻') && !$('coach-published').textContent.includes('止まっている'),
  '⑤ 新しい published_at なら「止まっている」は出ない');

// ---------------------------------------------------------------------------
section('判断に答える — answers の行だけを書き、別の端末の答えを消さない');
// 画面を読んだ後に、別の端末が d9 の答えを足した(画面の手元の中身には無い)。
const others = JSON.parse(coachRaw('answers'));
others.push({ id: 'd9', choice: '別端末', note: '', at: hoursAgo(2) });
setCoachRaw('answers', JSON.stringify(others));
const pcBefore = JSON.stringify(coachRows.filter((r) => PC_KEYS.includes(r[0])));
writes.length = 0;
d1.querySelector('input[data-coach-note]').value = '朝は眠い';
pressChoice('d1', 'はい');
await waitFor(() => decisionEl('d1')?.textContent.includes('答え済み'));
const answers = JSON.parse(coachRaw('answers'));
const a1 = answers.find((a) => a.id === 'd1');
check(a1 && a1.choice === 'はい' && a1.note === '朝は眠い' && !Number.isNaN(Date.parse(a1.at)),
  '押すと answers に {id, choice, note, at} が書かれる', JSON.stringify(a1));
check(answers.some((a) => a.id === 'd2' && a.choice === '下げる') && answers.some((a) => a.id === 'd9'),
  '別の端末が先に足した答え(d2・d9)は消えない', JSON.stringify(answers.map((a) => a.id)));
check(writes.length === 1 && writes[0].method === 'PUT' && writes[0].keys.join() === 'answers',
  '書いたのは answers の行の 1 回だけ', JSON.stringify(writes));
const answersRow = rowsOf('answers')[0];
check(writes[0]?.range === `_Coach!A${answersRow}:B${answersRow}`, 'その行だけを update した(範囲は 1 行)', writes[0]?.range);
check(JSON.stringify(coachRows.filter((r) => PC_KEYS.includes(r[0]))) === pcBefore, 'PC の行(today など)の中身は変わっていない');
check(decisionEl('d1').textContent.includes('答え済み:はい'), '答えた後は「答え済み:はい」が出る');

// 変える → 選び直す
writes.length = 0;
decisionEl('d1').querySelector('button[data-coach-change]').click();
await sleep(20);
check(Boolean(decisionEl('d1').querySelector('button[data-coach-choice]')), '「変える」を押すと選択肢のボタンが戻る');
pressChoice('d1', 'いいえ');
await waitFor(() => decisionEl('d1')?.textContent.includes('答え済み:いいえ'));
const answers2 = JSON.parse(coachRaw('answers'));
check(answers2.filter((a) => a.id === 'd1').length === 1 && answers2.find((a) => a.id === 'd1').choice === 'いいえ',
  '選び直すと同じ id は 1 つのまま、後から押した方が残る', JSON.stringify(answers2));
check(writes.every((w) => w.keys.join() === 'answers'), '選び直しも answers の行だけ', JSON.stringify(writes));

// ---------------------------------------------------------------------------
section('カレンダー — calendar の行だけを書き、別の端末が押した日を消さない');
const kindButtons = [...$('coach-kinds').querySelectorAll('button[data-coach-kind]')].map((b) => b.textContent);
check(kindButtons.length === 4 && kindButtons[0].includes('休み') && kindButtons[2].includes('目安のまま') && kindButtons[3] === '元に戻す',
  'kinds から種類のボタンができる(+「元に戻す」)', JSON.stringify(kindButtons));
const dayButtons = [...$('coach-calendar').querySelectorAll('button[data-coach-date]')];
check(dayButtons.some((b) => b.dataset.coachDate === dayPlus(20) && !b.disabled), '今日から 3 週(21 日目)まで押せる');
check(dayButtons.find((b) => b.dataset.coachDate === dayPlus(21))?.disabled !== false, '22 日目からは押せない');

const dayBtn = (date) => $('coach-calendar').querySelector(`button[data-coach-date="${date}"]`);
const kindBtn = (name) => $('coach-kinds').querySelector(`button[data-coach-kind="${name}"]`);

writes.length = 0;
dayBtn(D2).click();
await sleep(50);
check(writes.length === 0 && $('coach-calendar-status').textContent.includes('種類'), '種類を選ばずに日を押しても書かない');

kindBtn('休み').click();
dayBtn(TODAY).click();
await sleep(50);
check(writes.length === 0 && $('coach-calendar-status').textContent.includes('今日は変えられません'), '今日を押しても書かない(今日は変えられない)');

// 休みを押す(calendar の行がまだ無い → 末尾に足す)
const pcBefore2 = JSON.stringify(coachRows.filter((r) => PC_KEYS.includes(r[0])));
dayBtn(D2).click();
await waitFor(() => $('coach-calendar-status').textContent.includes('にしました'));
check($('coach-calendar-status').textContent.includes(`${md(D2)} を休みにしました。予定カードに効くのは次の朝から`),
  '押した直後に「○/○ を休みにしました。予定カードに効くのは次の朝から」', $('coach-calendar-status').textContent);
check(JSON.parse(coachRaw('calendar') || '{}')[D2] === '休み', 'calendar に {日付: 休み} が書かれる', coachRaw('calendar'));
check(writes.length === 1 && writes[0].method === 'POST' && writes[0].range.endsWith(':append') && writes[0].keys.join() === 'calendar',
  'calendar の行が無ければ末尾に足す(書いたのはその 1 行だけ)', JSON.stringify(writes));
check(dayBtn(D2).classList.contains('marked') && dayBtn(D2).textContent.includes('休'), '押した日に印が付く');

// 別の端末が D5 を短い日にした後で、こちらが D2 を元に戻す → D5 は残る
const cal = JSON.parse(coachRaw('calendar'));
cal[D5] = '短い日';
setCoachRaw('calendar', JSON.stringify(cal));
writes.length = 0;
kindBtn('__undo__').click();
dayBtn(D2).click();
await waitFor(() => $('coach-calendar-status').textContent.includes('元に戻しました'));
const cal2 = JSON.parse(coachRaw('calendar'));
check(!(D2 in cal2), '「元に戻す」でその日のキーが消える', JSON.stringify(cal2));
check(cal2[D5] === '短い日', '別の端末が先に押した日は消えない', JSON.stringify(cal2));
const calRow = rowsOf('calendar')[0];
check(writes.length === 1 && writes[0].method === 'PUT' && writes[0].range === `_Coach!A${calRow}:B${calRow}` && writes[0].keys.join() === 'calendar',
  '2 回目からは calendar の行だけを update', JSON.stringify(writes));
check(JSON.stringify(coachRows.filter((r) => PC_KEYS.includes(r[0]))) === pcBefore2, 'PC の行の中身は変わっていない');

// ---------------------------------------------------------------------------
section('PC の行へ書くリクエストが 0 件');
const allKeys = coachRows.map((r) => r[0]);
check(PC_KEYS.every((k) => allKeys.filter((x) => x === k).length === 1), 'PC の行は 1 つずつのまま(増えていない)', JSON.stringify(allKeys));
check(allWrites.length >= 4, '書き込みは記録できている', String(allWrites.length));
check(pcWriteCount() === 0, 'PC の行(today・decisions・roadmap・kinds・published_at)へ書いたリクエスト 0 件', String(pcWriteCount()));

// ---------------------------------------------------------------------------
section('answers の行が 2 つある(一覧の 2 番)— 読む時は合わせ、書く時は上の行へまとめて下の行を空にする');
// 2 台が同時に最初の答えを押すと、どちらも末尾に足して行が 2 つできる。
coachRows = freshPcRows(); // 上の answers 行: d2 = 下げる(3 時間前)
coachRows.push(['answers', JSON.stringify([
  { id: 'd2', choice: 'そのまま', note: '', at: hoursAgo(1) }, // 同じ id の新しい答え
  { id: 'd9', choice: '別端末', note: '', at: hoursAgo(2) },
])]);
const [dupTop, dupBottom] = rowsOf('answers');
await reloadCoach();
check(decisionEl('d2')?.textContent.includes('答え済み:そのまま'),
  '同じ id が 2 つの行にあれば、時刻の新しい方(下の行の「そのまま」)を出す', decisionEl('d2')?.textContent);
writes.length = 0;
pressChoice('d1', 'はい');
await waitFor(() => decisionEl('d1')?.textContent.includes('答え済み:はい'));
const merged = JSON.parse(coachRows[dupTop - 1][1]);
check(['d1', 'd2', 'd9'].every((id) => merged.some((a) => a.id === id)) && merged.find((a) => a.id === 'd2').choice === 'そのまま',
  '上の行に 2 つの行を合わせた物と、いま押した答えが入る', JSON.stringify(merged));
check(coachRows[dupBottom - 1].join('') === '', '下の answers の行は空になる', JSON.stringify(coachRows[dupBottom - 1]));
check(rowsOf('answers').length === 1, 'answers の行は 1 つになる', JSON.stringify(rowsOf('answers')));
check(writes.length === 2 && writes[0].range === `_Coach!A${dupTop}:B${dupTop}` && writes[1].range === `_Coach!A${dupBottom}:B${dupBottom}`,
  '書くのは上の行(先)と下の行(後)の 2 回だけ', JSON.stringify(writes));
check(pcWriteCount() === 0, '行をまとめても PC の行へは書かない', String(pcWriteCount()));

// ---------------------------------------------------------------------------
section('時計の遅い端末(一覧の 10 番)— 「変える」は時刻ではなく後から押した方が勝つ');
coachRows = freshPcRows();
// 別の端末(時計が進んでいる)が先に答えた = 時刻はこの端末の今より後
setCoachRaw('answers', JSON.stringify([{ id: 'd1', choice: 'いいえ', note: '', at: '2099-01-01T00:00:00.000Z' }]));
await reloadCoach();
check(decisionEl('d1')?.textContent.includes('答え済み:いいえ'), '押し直す前は、シートの答え「いいえ」が出ている');
decisionEl('d1').querySelector('button[data-coach-change]').click();
await sleep(20);
pressChoice('d1', 'はい');
await waitFor(() => decisionEl('d1')?.textContent.includes('答え済み:はい'));
const clockAnswers = JSON.parse(coachRaw('answers'));
check(clockAnswers.filter((a) => a.id === 'd1').length === 1 && clockAnswers.find((a) => a.id === 'd1').choice === 'はい',
  'シートの答えの時刻がこの端末より後でも、押し直した「はい」が書かれる', JSON.stringify(clockAnswers));
check(decisionEl('d1').textContent.includes('答え済み:はい'), '画面も「答え済み:はい」になる');

// ---------------------------------------------------------------------------
section('古い物を落とす(一覧の 9 番)— 書く時に answers は 90 日・calendar は 30 日より古い物を落とす');
coachRows = freshPcRows();
setCoachRaw('answers', JSON.stringify([
  { id: 'old', choice: 'x', note: '', at: new Date(Date.now() - 100 * DAY_MS).toISOString() },
  { id: 'keep', choice: 'y', note: '', at: new Date(Date.now() - 80 * DAY_MS).toISOString() },
  { id: 'noat', choice: 'z', note: '' },
]));
coachRows.push(['calendar', JSON.stringify({ [dayPlus(-40)]: '休み', [dayPlus(-30)]: '休み', [dayPlus(-20)]: '短い日' })]);
await reloadCoach();
pressChoice('d1', 'はい');
await waitFor(() => decisionEl('d1')?.textContent.includes('答え済み:はい'));
const prunedIds = JSON.parse(coachRaw('answers')).map((a) => a.id);
check(!prunedIds.includes('old'), '答えてから 90 日より古い答え(100 日前)は書く時に落ちる', JSON.stringify(prunedIds));
check(prunedIds.includes('keep') && prunedIds.includes('noat') && prunedIds.includes('d1'),
  '90 日以内の答え・時刻の読めない答え・いま押した答えは残る', JSON.stringify(prunedIds));
kindBtn('休み').click();
dayBtn(D2).click();
await waitFor(() => $('coach-calendar-status').textContent.includes('にしました'));
const prunedCal = JSON.parse(coachRaw('calendar'));
check(!(dayPlus(-40) in prunedCal), '今日から 30 日より前の日付(40 日前)は書く時に落ちる', JSON.stringify(prunedCal));
check(prunedCal[dayPlus(-30)] === '休み' && prunedCal[dayPlus(-20)] === '短い日' && prunedCal[D2] === '休み',
  'ちょうど 30 日前・20 日前・いま押した日は残る', JSON.stringify(prunedCal));

// ---------------------------------------------------------------------------
section('PC が止まっているかもしれない — published_at が 36 時間より前');
coachRows = freshPcRows({ publishedAt: new Date(Date.now() - 40 * 3600 * 1000).toISOString() });
$('coach-reload').click();
await waitFor(() => $('coach-published').textContent.includes('止まっている'));
check($('coach-published').textContent.includes('PC が止まっているかもしれません'), '古い published_at なら「PC が止まっているかもしれません」');

// ---------------------------------------------------------------------------
section('ログアウト — 案内に戻る');
$('header-signout').click();
await sleep(30);
check(isShown($('coach-signin-card')) && !isShown($('coach-body')), 'ログアウトで「ログインすると予定と判断が出ます」に戻る');

// ---------------------------------------------------------------------------
section('ログインから戻る(一覧の 6 番)— ツールの画面から入ったなら ?tools=1 が残る');
// ツールの画面(?tools=1)でログインを押した後、Google の同意画面から ?code=… で戻った所。
// 戻り先の URL は ?tools=1 を落とした形(redirectUri)なので、待避した印から付け直す。
window = openPage('http://localhost:8000/?code=code-x&state=state-x&scope=openid');
sessionStorage.setItem('anki_tool_oauth_pkce', JSON.stringify({
  codeVerifier: 'verifier-x', state: 'state-x', redirectUri: 'http://localhost:8000/', workerUrl: WORKER,
}));
sessionStorage.setItem('anki_tool_auth_redirect_state', JSON.stringify({ tab: 'word', tools: true, dailyInput: '' }));
await import(new URL('../docs/app.js?return-from-login', import.meta.url));
await waitFor(() => tokenCalls > 0 && isShown($('tools-view')));
await sleep(100);
const search = new URLSearchParams(window.location.search);
check(tokenCalls === 1, '戻った時に認可コードをトークンに替えた', String(tokenCalls));
check(search.get('tools') === '1', 'URL に ?tools=1 が残る(付け直される)', window.location.search);
check(!search.has('code') && !search.has('state'), 'URL から code・state は消える', window.location.search);
check(isShown($('tools-view')) && !isShown($('coach-view')), 'ツールの画面に戻り、予定の画面は隠れる');
check(window.document.querySelector('.tab-btn.active')?.dataset.tab === 'word', '開いていたタブ(単語)に戻る',
  window.document.querySelector('.tab-btn.active')?.dataset.tab);

// ---------------------------------------------------------------------------
section('新しい端末を開いた時(一覧の 4 番)— 予定の画面と起動時の自動読み込みが同時に取り寄せても、両方が同じ結果を受け取る');
// ログイン済み・スプレッドシートIDはまだ無い。開くと loadCoachView が先に取り寄せを始め、
// autoPullOnStartup はその途中に来る。後の方も取り込んだ項目を受け取り「設定を自動で読み込みました」と出す。
window = openPage('http://localhost:8000/');
localStorage.setItem('anki_tool_google_refresh_token', 'refresh-fake');
const headerSyncTexts = [];
new window.MutationObserver((records) => {
  for (const r of records) for (const n of r.addedNodes) headerSyncTexts.push(n.textContent);
}).observe($('header-sync-status'), { childList: true, subtree: true, characterData: true });
const appConfigBefore = appConfigCalls;
appConfigDelayMs = 150;
await import(new URL('../docs/app.js?new-device', import.meta.url));
await waitFor(() => headerSyncTexts.some((t) => t.includes('設定を自動で読み込みました')) && isShown($('coach-body')), 3000);
appConfigDelayMs = 0;
check(appConfigCalls === appConfigBefore + 1, '2 か所から呼ばれても、設定を取りに行くのは 1 回', `${appConfigCalls - appConfigBefore} 回`);
check(headerSyncTexts.some((t) => t.includes('設定を自動で読み込みました(スプレッドシートID)')),
  '途中から待った自動読み込みも、取り込んだ項目を受け取って「設定を自動で読み込みました(スプレッドシートID)」と出す',
  JSON.stringify(headerSyncTexts));
check(isShown($('coach-body')), '予定の画面もスプレッドシートIDを受け取って中身を出す');

// 全体の書き込みの記録(writes は途中で空にするので、別に貯めた allWrites で数える)
function pcWriteCount() {
  return allWrites.filter((w) => w.keys.some((k) => PC_KEYS.includes(k)) || w.pcRowHit).length;
}

console.log(`\n${failures === 0 ? '✅ すべて通過' : `❌ ${failures} 件失敗`}(${passes} 件 OK)`);
process.exit(failures === 0 ? 0 : 1);
