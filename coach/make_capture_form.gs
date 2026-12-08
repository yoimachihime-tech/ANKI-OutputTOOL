/**
 * 取り込みのフォーム「英語の取り込み」を作る(Google Apps Script。あなたの Google アカウントで 1 回だけ動かす)。
 *
 * 使い方:
 *   1. https://script.google.com/ →「新しいプロジェクト」→ 中身を全部この文に置き換える
 *   2. 下の SPREADSHEET_ID に「添削結果」の表の id を入れる(Claude が入れた写しを渡す)
 *   3. 上の関数の選びで makeCaptureForm を選んで「実行」→ 許可の画面で自分のアカウントを選んで許可する
 *   4. 下の「実行ログ」に出た 2 行(入力済みのリンク・回答のタブの名前)を Claude に渡す
 *
 * 作る物:質問 4 つ(種類・本文・文脈・メモ・出どころ)。名前は coach/capture.py が列を探す名前と同じ。
 * 回答の送り先は「添削結果」の表(新しいタブができる)。メールは集めない。
 * もう一度動かすと、フォームがもう 1 つできる(要らない方はドライブで消してよい)。
 */
var SPREADSHEET_ID = '';  // ← 「添削結果」の表の id

function makeCaptureForm() {
  if (!SPREADSHEET_ID) throw new Error('SPREADSHEET_ID を入れてください');
  var form = FormApp.create('英語の取り込み');
  form.setDescription('覚えたい語・表現・英文・文法の疑問・Tips を 1 件ずつ送る。毎晩 23 時に PC がカードにして、翌朝 03 の「00 あなたが追加」に出る。');
  form.setCollectEmail(false);
  form.setLimitOneResponsePerUser(false);
  form.setShowLinkToRespondAgain(true);
  form.setConfirmationMessage('送りました。左上の「◀ Anki」で学習に戻れます。');
  form.addMultipleChoiceItem().setTitle('種類')
      .setChoiceValues(['単語', '表現', '英文', '文法の質問', 'Tips']).setRequired(true);
  var text = form.addParagraphTextItem().setTitle('本文').setRequired(true);
  var ctx = form.addParagraphTextItem().setTitle('文脈・メモ');
  var src = form.addTextItem().setTitle('出どころ');
  form.setDestination(FormApp.DestinationType.SPREADSHEET, SPREADSHEET_ID);

  var prefill = form.createResponse()
      .withItemResponse(text.createResponse('HONBUN'))
      .withItemResponse(ctx.createResponse('BUNMYAKU'))
      .withItemResponse(src.createResponse('DEDOKORO'))
      .toPrefilledUrl();

  SpreadsheetApp.flush();
  var tab = '';
  var sheets = SpreadsheetApp.openById(SPREADSHEET_ID).getSheets();
  for (var i = 0; i < sheets.length; i++) {
    var url = sheets[i].getFormUrl();
    if (url && url.indexOf(form.getId()) >= 0) tab = sheets[i].getName();
  }
  Logger.log('入力済みのリンク: ' + prefill);
  Logger.log('回答のタブ: ' + tab);
}
