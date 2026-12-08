// lib/coach.js
// ---------------------------------------------------------------------------
// 「予定と判断」の画面(2026-12-08追加)の、通信も DOM も持たない部品。
//
// 受け渡しの場所はスプレッドシートの隠しタブ `_Coach`(A 列 = キー、B 列 = JSON)。
// 読み書きは lib/sheets.js の readCoachState / updateCoachRow が行う。
// 欄の持ち主は 1 つ(coach/DESIGN.md の「Web ツールを「予定と判断」の画面に」):
//   PC が書く  : today / decisions / roadmap / kinds / published_at / report / status
//   Web が書く : answers / calendar
// (report = 週の報告・status = 看板が作れたか。2026-12-09 の総点検で画面に出すようにした)
// Web は自分の 2 つの行だけを、書く直前に読み直して合わせてから書く
// (別の端末が先に書いた答え・日付を消さないため)。合わせ方がここにある。
// ---------------------------------------------------------------------------

/** PC が書く行のキー。Web からは決して書かない。 */
export const COACH_PC_KEYS = ['today', 'decisions', 'roadmap', 'kinds', 'published_at', 'report', 'status', 'week'];
/** Web が書く行のキー。 */
export const COACH_WEB_KEYS = ['answers', 'calendar'];

/** published_at がこれより古いと「PC が止まっているかもしれません」を出す。 */
export const STALE_HOURS = 36;

/**
 * Web が書く時に落とす古さ(2026-12-08 の見直しの 9 番。値はここだけに置く)。
 * answers は答えた時刻(at)がこれより古い物、calendar は今日からこれより前の日付。
 * 刈り込まないと 1 セル(45,000 文字)に向かって増え続け、いつか書けなくなる。
 */
export const ANSWER_KEEP_DAYS = 90;
export const CALENDAR_KEEP_DAYS = 30;

/** Anki の 1 日の切れ目(朝 4 時)。PC の朝の回(4:30)もこれに合わせている。 */
const DAY_START_HOUR = 4;

/** B 列の中身(JSON の文字列)を読む。読めなければ null。 */
export function parseCoachValue(raw) {
  if (raw === undefined || raw === null || raw === '') return null;
  try {
    return JSON.parse(raw);
  } catch {
    return null;
  }
}

/** answers の行の中身を、必ず配列にして返す。 */
export function parseAnswers(raw) {
  const v = parseCoachValue(raw);
  return Array.isArray(v) ? v.filter((a) => a && typeof a === 'object' && a.id) : [];
}

/** calendar の行の中身を、必ず {日付: 種類} にして返す。 */
export function parseCalendar(raw) {
  const v = parseCoachValue(raw);
  if (!v || typeof v !== 'object' || Array.isArray(v)) return {};
  const out = {};
  for (const [k, kind] of Object.entries(v)) {
    if (/^\d{4}-\d{2}-\d{2}$/.test(k) && typeof kind === 'string') out[k] = kind;
  }
  return out;
}

/**
 * readCoachState が返したキー → 文字列を、画面で使う形にする。
 * 形が崩れている所は空として扱う(画面を止めない)。
 */
export function parseCoachState(values) {
  const get = (k) => parseCoachValue(values?.[k]);
  const today = get('today');
  const arr = (v) => (Array.isArray(v) ? v : []);
  const published = get('published_at');
  const obj = (v) => (v && typeof v === 'object' && !Array.isArray(v) ? v : null);
  const report = obj(get('report'));
  const status = obj(get('status'));
  return {
    report: report && typeof report.heading === 'string' ? report : null,
    status: status && typeof status.ok === 'boolean' ? status : null,
    today: today && typeof today === 'object' && !Array.isArray(today) ? today : null,
    decisions: arr(get('decisions')).filter((d) => d && typeof d === 'object' && d.id),
    roadmap: arr(get('roadmap')).filter((r) => r && typeof r === 'object'),
    kinds: arr(get('kinds')).filter((k) => k && typeof k === 'object' && k.name),
    publishedAt: typeof published === 'string' ? published : null,
    answers: parseAnswers(values?.answers),
    calendar: parseCalendar(values?.calendar),
    week: parseWeek(get('week')),
  };
}

const WEEK_NAMES = ['日', '月', '火', '水', '木', '金', '土']; // Date#getDay の順

/**
 * PC の表(coach/plan_rules.json)の「曜日の分」「日付の分」(任意のキー week。2026-12-09 の総点検の N7)。
 * PC がまだ書いていなければ null = カレンダーには Web で押した日だけが出る(今まで通り)。
 * 日付の分は plan_rules.json そのもの(Web で押した calendar を重ねる前)を受け取る前提。
 */
export function parseWeek(v) {
  if (!v || typeof v !== 'object' || Array.isArray(v)) return null;
  const byDow = v['曜日の分'];
  if (!byDow || typeof byDow !== 'object' || Array.isArray(byDow)) return null;
  const d = v['日付の分'];
  const byDate = d && typeof d === 'object' && !Array.isArray(d) ? d : {};
  return { byDow, byDate };
}

/** その日の目安の分(board.py の planned_min と同じ順 = 日付の分 → 曜日の分)。分からなければ null。 */
export function plannedMinutes(week, key) {
  if (!week) return null;
  const num = (x) => (x === '' || x === null || x === undefined || !Number.isFinite(Number(x)) ? null : Number(x));
  if (Object.prototype.hasOwnProperty.call(week.byDate, key)) return num(week.byDate[key]);
  return num(week.byDow[WEEK_NAMES[parseKey(key).getDay()]]);
}

/**
 * PC が何か書いているか。today・published_at が無くても、判断や status(「看板はまだ一度も作っていません」)
 * があれば画面を出す(入れた日の夜・看板が作れていない間に、判断が隠れないように。2026-12-09 の総点検)。
 */
export function hasPcData(state) {
  return Boolean(state && (state.publishedAt || state.today || state.status || state.report
    || (state.decisions && state.decisions.length > 0)));
}

/**
 * 答えを PC の台本が使う判断か(量の自動 knob・戻しますか undo・物語などの pc)。
 * PC 側 coach/publish.py の is_pc_answer と同じ見分け方。
 */
export function isPcDecision(decision) {
  return Boolean(decision && (decision.knob || decision.undo || decision.pc
    || String(decision.id || '').startsWith('undo-')));
}

function timeOf(s) {
  const t = Date.parse(s || '');
  return Number.isNaN(t) ? 0 : t;
}

/**
 * 答えを 1 つ足す(同じ id があれば、時刻の新しい方を残す)。
 * ほかの id の答えには触らない(別の端末が先に書いた答えを消さないため)。
 */
export function applyAnswer(answers, answer) {
  const out = [];
  let placed = false;
  for (const a of answers || []) {
    if (a && a.id === answer.id) {
      if (!placed) out.push(timeOf(answer.at) >= timeOf(a.at) ? answer : a);
      placed = true;
    } else {
      out.push(a);
    }
  }
  if (!placed) out.push(answer);
  return out;
}

/**
 * いま押した答えを入れる(同じ id があれば、時刻に関係なく押した方で置き換える)。
 *
 * 書く直前にシートを読み直して、その上にこの 1 件を足すので、ここで入れる物が
 * いつも「後から押した物」。時刻で比べると、時計の遅い端末で「変える」を押した時に
 * 古い方とされて変わらない(2026-12-08 の見直しの 10 番)。
 * ほかの id の答えには触らない(別の端末が先に書いた答えを消さないため)。
 */
export function setAnswer(answers, answer) {
  const out = [];
  let placed = false;
  for (const a of answers || []) {
    if (a && a.id === answer.id) {
      if (!placed) out.push(answer);
      placed = true;
    } else {
      out.push(a);
    }
  }
  if (!placed) out.push(answer);
  return out;
}

/** 答えた時刻が days 日より古い答えを落とす(時刻の読めない物は残す)。 */
export function pruneAnswers(answers, now = new Date(), days = ANSWER_KEEP_DAYS) {
  const limit = now.getTime() - days * 24 * 3600 * 1000;
  return (answers || []).filter((a) => {
    const t = Date.parse(a?.at || '');
    return Number.isNaN(t) || t >= limit;
  });
}

/** 今日から days 日より前の日付を落とす(todayKey は 'YYYY-MM-DD')。 */
export function pruneCalendar(calendar, todayKey, days = CALENDAR_KEEP_DAYS) {
  const t = parseKey(todayKey);
  const cutoff = dateKey(new Date(t.getFullYear(), t.getMonth(), t.getDate() - days));
  const out = {};
  for (const [k, v] of Object.entries(calendar || {})) {
    if (k >= cutoff) out[k] = v;
  }
  return out;
}

/**
 * 同じキーの行が 2 つ以上ある時に、中身を 1 つに合わせる(2026-12-08 の見直しの 2 番。
 * 最初の答えを 2 台が同時に押すと、どちらも「行が無い」と見て末尾に足すため)。
 *   answers  : id ごとに時刻の新しい方(どちらも後から押した物とは言えないので時刻で)
 *   calendar : 日付の和集合。同じ日が食い違えば上の行
 *   ほかのキー: 上の行(PC の行は PC が 1 つにする)
 * どれかの行が読めなければ、上の読めない行をそのまま返す(書く側が止まるように)。
 * @param {string} key
 * @param {string[]} raws 上の行から順の B 列
 * @returns {string}
 */
export function mergeCoachRaws(key, raws) {
  const list = (raws || []).map((r) => String(r ?? ''));
  if (list.length <= 1 || !COACH_WEB_KEYS.includes(key)) return list[0] ?? '';
  const filled = list.filter((r) => r !== '');
  if (filled.length <= 1) return filled[0] ?? '';
  const parsed = filled.map((r) => parseCoachValue(r));
  if (key === 'answers') {
    const bad = parsed.findIndex((v) => !Array.isArray(v));
    if (bad >= 0) return filled[bad];
    let merged = [];
    parsed.forEach((v) => v.filter((a) => a && typeof a === 'object' && a.id)
      .forEach((a) => { merged = applyAnswer(merged, a); }));
    return JSON.stringify(merged);
  }
  const bad = parsed.findIndex((v) => !v || typeof v !== 'object' || Array.isArray(v));
  if (bad >= 0) return filled[bad];
  const merged = {};
  for (let i = parsed.length - 1; i >= 0; i -= 1) Object.assign(merged, parsed[i]);
  return JSON.stringify(merged);
}

/** その日の種類を変える。kindName が null なら、その日のキーを消す(元に戻す)。 */
export function applyCalendarChange(calendar, date, kindName) {
  const out = { ...(calendar || {}) };
  if (kindName) out[date] = kindName;
  else delete out[date];
  return out;
}

function pad(n) {
  return String(n).padStart(2, '0');
}

/** Date(端末の時刻)→ 'YYYY-MM-DD'。 */
export function dateKey(d) {
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

/**
 * 「今日」の日付。Anki の 1 日は朝 4 時に切り替わるので、4 時より前はまだ前の日
 * (夜中の 2 時に開いても、次の朝の回で作られる日を変えられるようにするため)。
 */
export function coachToday(now = new Date()) {
  return dateKey(new Date(now.getTime() - DAY_START_HOUR * 3600 * 1000));
}

function parseKey(key) {
  const [y, m, d] = key.split('-').map(Number);
  return new Date(y, m - 1, d);
}

/** 'YYYY-MM-DD' → 'M/D'。 */
export function shortDate(key) {
  const [, m, d] = key.split('-').map(Number);
  return `${m}/${d}`;
}

/**
 * カレンダーに並べる日(今週の月曜から、今日から 3 週 = 21 日目を含む週の日曜まで)。
 * @returns {{date: string, inRange: boolean, isToday: boolean, past: boolean}[]}
 */
export function calendarDays(todayKey, weeks = 3) {
  const today = parseKey(todayKey);
  const mondayOffset = (today.getDay() + 6) % 7; // 月 = 0
  const start = new Date(today.getFullYear(), today.getMonth(), today.getDate() - mondayOffset);
  const last = new Date(today.getFullYear(), today.getMonth(), today.getDate() + weeks * 7 - 1);
  const lastOffset = (7 - ((last.getDay() + 6) % 7) - 1);
  const end = new Date(last.getFullYear(), last.getMonth(), last.getDate() + lastOffset);
  const out = [];
  for (let d = new Date(start); d <= end; d = new Date(d.getFullYear(), d.getMonth(), d.getDate() + 1)) {
    const key = dateKey(d);
    out.push({
      date: key,
      isToday: key === todayKey,
      past: d < today,
      inRange: d >= today && d <= last,
    });
  }
  return out;
}

/** 時刻の文字列 → 'M/D HH:MM'(読めなければそのまま)。 */
export function formatAt(iso) {
  const t = Date.parse(iso || '');
  if (Number.isNaN(t)) return String(iso || '');
  const d = new Date(t);
  return `${d.getMonth() + 1}/${d.getDate()} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

/** published_at が古いか(36 時間を超えた)。読めない時刻も古い扱い。 */
export function isStale(publishedAt, now = new Date(), hours = STALE_HOURS) {
  const t = Date.parse(publishedAt || '');
  if (Number.isNaN(t)) return true;
  return now.getTime() - t > hours * 3600 * 1000;
}

/** 種類のボタンの文字(例:「休 休み(0分)」「前 前倒し(目安のまま)」)。 */
export function kindLabel(kind) {
  const minutes = kind.minutes === null || kind.minutes === undefined
    ? '目安のまま' : `${kind.minutes}分`;
  return `${kind.mark ? `${kind.mark} ` : ''}${kind.name}(${minutes})`;
}
