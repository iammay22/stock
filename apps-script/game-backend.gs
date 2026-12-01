/**
 * 台股生存戰 後端（Google Apps Script）
 * 作者：may22
 *
 * 綁在「台股生存戰後台」試算表上，只做兩件事：
 * 1. doPost：收網頁送來的使用紀錄，一筆一列寫進 events 分頁
 * 2. doGet?action=board：回傳報酬率分布與最近 5 局，網頁拿來算「擊敗了幾 % 的操盤手」
 *
 * 部署：擴充功能 > Apps Script，貼上這份程式，按「部署 > 新增部署作業 > 網頁應用程式」，
 * 執行身分選「我」，存取權選「所有人」，複製網頁應用程式網址。
 * 之後改了程式要選「管理部署作業 > 編輯 > 新版本」，網址才不會變。
 */

var HEADERS = ['時間', 'session', '事件', '數值', '裝置', '來源', '訪客'];

function eventsSheet_() {
  var ss = SpreadsheetApp.getActiveSpreadsheet();
  var sh = ss.getSheetByName('events');
  if (!sh) {
    sh = ss.insertSheet('events');
    sh.getRange(1, 1, 1, HEADERS.length).setValues([HEADERS]);
    sh.setFrozenRows(1);
  }
  return sh;
}

function doPost(e) {
  try {
    var d = JSON.parse(e.postData.contents);
    eventsSheet_().appendRow([
      new Date(),
      String(d.session || '').slice(0, 40),
      String(d.event || '').slice(0, 40),
      String(d.value || '').slice(0, 80),
      String(d.device || '').slice(0, 20),
      String(d.source || '').slice(0, 40),
      String(d.vid || '').slice(0, 40)
    ]);
    if (d.event === 'game_end') CacheService.getScriptCache().remove('board');
  } catch (err) {}
  return ContentService.createTextOutput('ok');
}

function doGet(e) {
  var p = (e && e.parameter) || {};
  if (p.action === 'board') return json_(cached_('board', 60, board_));
  return ContentService.createTextOutput('alive');
}

function json_(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(ContentService.MimeType.JSON);
}

function cached_(key, ttl, fn) {
  var cache = CacheService.getScriptCache();
  var hit = cache.get(key);
  if (hit) return JSON.parse(hit);
  var out = fn();
  try { cache.put(key, JSON.stringify(out), ttl); } catch (err) {}
  return out;
}

/**
 * 只看 events 最後 5000 列裡的 game_end，數值格式是「劇本|模式|報酬率|稱號」。
 * 對外只回傳報酬率分布（四捨五入到整數 %）和最近 5 局，不回傳 session、訪客代號。
 */
function board_() {
  var sh = eventsSheet_(), last = sh.getLastRow();
  var out = { ok: true, n: 0, hist: [], recent: [] };
  if (last < 2) return out;
  var start = Math.max(2, last - 4999);
  var vals = sh.getRange(start, 1, last - start + 1, 4).getValues();
  var counts = {};
  for (var i = vals.length - 1; i >= 0; i--) {
    if (vals[i][2] !== 'game_end') continue;
    var p = String(vals[i][3]).split('|'), ret = Number(p[2]);
    if (p.length < 4 || isNaN(ret)) continue;
    var b = Math.round(ret);
    counts[b] = (counts[b] || 0) + 1;
    out.n++;
    if (out.recent.length < 5) {
      out.recent.push({ t: new Date(vals[i][0]).getTime(), id: p[0], mode: p[1], ret: ret, title: p.slice(3).join('|') });
    }
  }
  out.hist = Object.keys(counts).map(function (k) { return [Number(k), counts[k]]; });
  return out;
}

/** 測試：選 testBoard 按「執行」，在執行紀錄看局數和最近 5 局 */
function testBoard() { Logger.log(JSON.stringify(board_())); }

/** 測試：選 testPost 按「執行」，events 最後一列應該多一筆 test */
function testPost() {
  doPost({ postData: { contents: JSON.stringify({ event: 'test', value: 'hello', session: 'manual', device: 'desktop', vid: 'vtest' }) } });
}
