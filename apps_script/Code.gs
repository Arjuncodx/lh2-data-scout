/**
 * The only door between our app and the Google Sheet.
 *
 * Every request must be signed with SHEET_SCRIPT_SECRET. This is a standalone project,
 * so people who can edit the Sheet cannot open this code or its settings.
 *
 * Script properties: SPREADSHEET_ID, SHEET_SCRIPT_SECRET
 */
const APP_URL = 'https://lh2-data-scout.vercel.app';
const SHEET_NAME = 'Companies';
const HEADERS = [
  'Company', 'Website', 'Status', 'Verdict', 'LH2 priority', 'Confidence', 'Why', 'Evidence',
  'Follow-up question', 'Environment fit', 'Last checked', 'Dossier link', 'Row ID',
];
const NEW_HEADER = 'LH2 priority'; // A Sheet from before 30 December 2026 gets it from setup().
const AGENT_COLUMNS = HEADERS.slice(2, -1);
const COLUMN_WIDTHS = {
  'Company': 150, 'Website': 160, 'Status': 130, 'Verdict': 120, 'Confidence': 85, 'Why': 380,
  'Evidence': 460, 'Follow-up question': 300, 'Environment fit': 260, 'Last checked': 120,
  'Dossier link': 230, 'LH2 priority': 230,
};
const VERDICT_COLORS = {
  'PURSUE': '#c9f2c7', 'EXPLORE': '#ffeeb0', 'PASS': '#ffd3dc', 'INSUFFICIENT EVIDENCE': '#e6e8e7',
};
const HISTORY_NAME = 'Run_History';
const HISTORY_HEADERS = [
  'Run', 'Started by', 'Started', 'Finished', 'Rows in Sheet', 'Queued', 'Done', 'Failed', 'Problem',
];
const MAX_AGE_SECONDS = 300;
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

function doPost(event) {
  let request;
  try {
    request = verify_(event.postData.contents);
  } catch (error) {
    return reply_({ ok: false, error: 'unauthorized' });
  }
  const lock = LockService.getScriptLock();
  try {
    lock.waitLock(30000);
    const table = openTable_();
    if (request.action === 'read') return reply_({ ok: true, rows: readRows_(table) });
    if (request.action === 'write') return reply_({ ok: true, ...writeRows_(table, request.updates) });
    if (request.action === 'history') {
      writeHistory_(request.runs);
      return reply_({ ok: true });
    }
    return reply_({ ok: false, error: 'unknown action' });
  } catch (error) {
    return reply_({ ok: false, error: String(error.message) });
  } finally {
    lock.releaseLock();
  }
}

/** Run this once by hand: Google asks for permission, the header row and the trigger appear. */
function setup() {
  addNewColumn_();
  const { sheet, column } = openTable_();
  makeReadable_(sheet, column);
  const history = openHistory_();
  history.setColumnWidths(1, HISTORY_HEADERS.length, 100).setColumnWidths(2, 3, 190);
  history.setColumnWidth(HISTORY_HEADERS.length, 260);
  history.getRange(1, 1, 1, HISTORY_HEADERS.length).setBackground('#1d2b28').setFontColor('#ffffff');
  ScriptApp.getProjectTriggers().forEach((trigger) => ScriptApp.deleteTrigger(trigger));
  ScriptApp.newTrigger('onSheetEdit').forSpreadsheet(property_('SPREADSHEET_ID')).onEdit().create();
  ScriptApp.newTrigger('onClock').timeBased().everyMinutes(30).create();
  console.log('Ready: ' + sheet.getName());
}

/** Puts the column beside the verdict, and leaves everything else in its place. */
function addNewColumn_() {
  const lock = LockService.getScriptLock();
  lock.waitLock(30000);
  try {
    const { sheet, column } = openTable_();
    if (column[NEW_HEADER] >= 0) return;
    const before = column[HEADERS[HEADERS.indexOf(NEW_HEADER) - 1]] + 1;
    const place = before + 1;
    sheet.insertColumnAfter(before);
    sheet.getRange(1, place, sheet.getMaxRows(), 1).setNumberFormat('@');
    sheet.getRange(1, place).setValue(NEW_HEADER);
    SpreadsheetApp.flush();
  } finally {
    lock.releaseLock();
  }
}

/** Wide columns for sentences, top-aligned rows, and one colour per verdict. */
function makeReadable_(sheet, column) {
  const rows = sheet.getMaxRows() - 1;
  sheet.getRange(1, 1, 1, sheet.getLastColumn()).setBackground('#1d2b28').setFontColor('#ffffff');
  sheet.getRange(2, 1, rows, sheet.getLastColumn())
    .setVerticalAlignment('top').setWrapStrategy(SpreadsheetApp.WrapStrategy.WRAP);
  Object.entries(COLUMN_WIDTHS).forEach(([header, width]) => {
    sheet.setColumnWidth(column[header] + 1, width);
  });
  sheet.setFrozenColumns(1);
  sheet.hideColumns(column['Row ID'] + 1);
  const verdicts = sheet.getRange(2, column['Verdict'] + 1, rows, 1).setFontWeight('bold');
  sheet.setConditionalFormatRules(Object.entries(VERDICT_COLORS).map(([verdict, color]) => (
    SpreadsheetApp.newConditionalFormatRule()
      .whenTextEqualTo(verdict).setBackground(color).setRanges([verdicts]).build()
  )));
}

/**
 * Google runs this after every edit by a person. Only the last edit in a row of quick edits
 * starts a sync, so somebody who is still typing never sends half a company.
 */
function onSheetEdit(event) {
  const { sheet, column } = openTable_();
  if (event.range.getSheet().getName() !== sheet.getName() || event.range.getLastRow() < 2) return;
  const inputs = [column['Company'] + 1, column['Website'] + 1];
  if (!inputs.some((c) => c >= event.range.getColumn() && c <= event.range.getLastColumn())) return;

  const properties = PropertiesService.getScriptProperties();
  const thisEdit = Utilities.getUuid();
  properties.setProperty('LAST_EDIT', thisEdit);
  const row = sheet.getRange(event.range.getLastRow(), 1, 1, sheet.getLastColumn()).getDisplayValues()[0];
  const onlyName = row[column['Company']].trim() && !row[column['Website']].trim();
  Utilities.sleep((onlyName ? 20 : 3) * 1000);
  if (properties.getProperty('LAST_EDIT') !== thisEdit) return;

  callApp_('sync');
}

/** A second clock, because GitHub may start its schedule late or skip it. */
function onClock() {
  callApp_('clock');
}

function callApp_(action) {
  const answer = UrlFetchApp.fetch(APP_URL + '/api/sheet-edit', {
    method: 'post',
    contentType: 'application/json',
    payload: JSON.stringify(sign_(JSON.stringify({ action }))),
    muteHttpExceptions: true,
  });
  console.log('Sync answered ' + answer.getResponseCode());
}

function verify_(body) {
  const { timestamp, payload, signature } = JSON.parse(body);
  const age = Math.abs(Date.now() / 1000 - Number(timestamp));
  if (!(age <= MAX_AGE_SECONDS)) throw new Error(); // Also refuses a missing timestamp.
  const expected = makeSignature_(timestamp + '.' + payload);
  if (typeof signature !== 'string' || signature.length !== expected.length) throw new Error();
  let difference = 0;
  for (let i = 0; i < expected.length; i++) {
    difference |= expected.charCodeAt(i) ^ signature.charCodeAt(i);
  }
  if (difference !== 0) throw new Error();
  return JSON.parse(payload);
}

function sign_(payload) {
  const timestamp = Math.floor(Date.now() / 1000);
  return { timestamp, payload, signature: makeSignature_(timestamp + '.' + payload) };
}

function makeSignature_(text) {
  return Utilities.computeHmacSha256Signature(
    text, property_('SHEET_SCRIPT_SECRET'), Utilities.Charset.UTF_8,
  ).map((byte) => ((byte + 256) % 256).toString(16).padStart(2, '0')).join('');
}

function property_(name) {
  const value = PropertiesService.getScriptProperties().getProperty(name);
  if (!value) throw new Error('missing script property: ' + name);
  return value;
}

function openTable_() {
  const book = SpreadsheetApp.openById(property_('SPREADSHEET_ID'));
  let sheet = book.getSheetByName(SHEET_NAME);
  if (!sheet) {
    const first = book.getSheets()[0];
    sheet = first.getLastRow() === 0 ? first.setName(SHEET_NAME) : book.insertSheet(SHEET_NAME, 0);
  }
  if (sheet.getLastRow() === 0) {
    // Plain text stops Sheets from turning our text into dates, numbers or formulas.
    sheet.getRange(1, 1, sheet.getMaxRows(), HEADERS.length).setNumberFormat('@');
    sheet.getRange(1, 1, 1, HEADERS.length).setValues([HEADERS]).setFontWeight('bold');
    sheet.setFrozenRows(1);
  }
  // Columns are found by name, so moving one does not break anything.
  const names = sheet.getRange(1, 1, 1, sheet.getLastColumn()).getDisplayValues()[0];
  const column = {};
  HEADERS.forEach((header) => {
    column[header] = names.indexOf(header);
    if (column[header] < 0 && header !== NEW_HEADER) throw new Error('missing column: ' + header);
  });
  return { sheet, column };
}

function values_({ sheet }) {
  const last = sheet.getLastRow();
  return last < 2 ? [] : sheet.getRange(2, 1, last - 1, sheet.getLastColumn()).getDisplayValues();
}

/** Gives new and copied rows their own ID, then returns every row that has a company. */
function readRows_(table) {
  const { sheet, column } = table;
  const seen = new Set();
  let changed = false;
  values_(table).forEach((row, index) => {
    if (!row[column['Company']].trim()) return;
    const id = row[column['Row ID']];
    if (UUID.test(id) && !seen.has(id)) {
      seen.add(id);
      return;
    }
    sheet.getRange(index + 2, column['Row ID'] + 1).setValue(Utilities.getUuid());
    changed = true;
  });
  if (changed) SpreadsheetApp.flush();
  // Read again, so the answer is right even if someone sorted the Sheet in between.
  const returned = new Set();
  return values_(table)
    .map((row) => Object.fromEntries(HEADERS.map((header) => [header, row[column[header]]])))
    .filter((row) => {
      const id = row['Row ID'];
      if (!row['Company'].trim() || !UUID.test(id) || returned.has(id)) return false;
      returned.add(id);
      return true;
    });
}

/** Finds each row by its ID, never by its position, and confirms it did not move. */
function writeRows_(table, updates) {
  const { sheet, column } = table;
  const ids = () => values_(table).map((row) => row[column['Row ID']]);
  const before = ids();
  const placed = [];
  const missing = [];
  updates.forEach(({ id, values }) => {
    const index = before.indexOf(id);
    if (index < 0) {
      missing.push(id);
      return;
    }
    AGENT_COLUMNS.filter((header) => header in values && column[header] >= 0).forEach((header) => {
      sheet.getRange(index + 2, column[header] + 1).setValue(asText_(values[header]));
    });
    placed.push({ id, index });
  });
  SpreadsheetApp.flush();
  const after = ids();
  return {
    written: placed.filter(({ id, index }) => after[index] === id).map(({ id }) => id),
    moved: placed.filter(({ id, index }) => after[index] !== id).map(({ id }) => id),
    missing,
  };
}

/** One line per run. A run that is still working gets its line updated later. */
function openHistory_() {
  const book = SpreadsheetApp.openById(property_('SPREADSHEET_ID'));
  let sheet = book.getSheetByName(HISTORY_NAME);
  if (!sheet) {
    sheet = book.insertSheet(HISTORY_NAME, book.getSheets().length);
    sheet.getRange(1, 1, sheet.getMaxRows(), HISTORY_HEADERS.length).setNumberFormat('@');
    sheet.getRange(1, 1, 1, HISTORY_HEADERS.length)
      .setValues([HISTORY_HEADERS]).setFontWeight('bold');
    sheet.setFrozenRows(1);
  }
  return sheet;
}

function writeHistory_(runs) {
  const sheet = openHistory_();
  const known = sheet.getRange(1, 1, sheet.getLastRow(), 1).getDisplayValues().map((r) => r[0]);
  runs.forEach((run) => {
    let index = known.indexOf(run[0]);
    if (index < 0) index = known.push(run[0]) - 1;
    sheet.getRange(index + 1, 1, 1, HISTORY_HEADERS.length).setValues([run.map(asText_)]);
  });
}

/** Text from a website must never run as a formula in the Sheet. */
function asText_(value) {
  const text = String(value);
  return /^[=+\-@']/.test(text) ? "'" + text : text;
}

function reply_(body) {
  return ContentService.createTextOutput(JSON.stringify(body)).setMimeType(
    ContentService.MimeType.JSON,
  );
}
