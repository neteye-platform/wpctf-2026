const byId = (id) => document.getElementById(id);

function node(tag, text, className) {
  const element = document.createElement(tag);
  if (text !== undefined && text !== null) element.textContent = String(text);
  if (className) element.setAttribute('class', className);
  return element;
}

function valueOrDash(value) {
  return value === undefined || value === null || value === '' ? '—' : value;
}

function displayCurrency(value) {
  return value === 'XDR' ? '—' : valueOrDash(value);
}

async function requestJson(url, options) {
  const response = await fetch(url, options);
  if (!response.ok) {
    let message = 'The request could not be completed.';
    try {
      const body = await response.json();
      if (body && body.detail !== undefined) message = body.detail;
    } catch (_) {
      message = response.statusText || message;
    }
    throw new Error(String(message));
  }
  return response.json();
}

function setMessage(id, text, isError) {
  const target = byId(id);
  if (!target) return;
  target.textContent = String(text);
  target.classList.toggle('error-text', Boolean(isError));
}

function clearRows(body) {
  while (body.firstChild) body.removeChild(body.firstChild);
}

function emptyRow(body, colspan, message) {
  const row = node('tr');
  const cell = node('td', message, 'empty-cell');
  cell.setAttribute('colspan', String(colspan));
  row.appendChild(cell);
  body.appendChild(row);
}

function appendCell(row, value, className) {
  row.appendChild(node('td', valueOrDash(value), className));
}

async function loadHome() {
  const label = byId('home-status');
  const detail = byId('home-status-detail');
  const light = byId('home-status-light');
  try {
    const data = await requestJson('/v1/health');
    label.textContent = data.status === 'ok' ? 'Operational' : valueOrDash(data.status);
    detail.textContent = data.status === 'ok' ? 'Ledger services are available.' : 'Service information is available.';
    light.classList.add(data.status === 'ok' ? 'good' : 'down');
  } catch (error) {
    label.textContent = 'Status unavailable';
    detail.textContent = error.message;
    light.classList.add('down');
  }
}

async function loadAccounts() {
  const body = byId('accounts-body');
  const count = byId('accounts-count');
  try {
    const accounts = await requestJson('/v1/accounts');
    const detailed = await Promise.all(accounts.map(async (account) => {
      try {
        return await requestJson(`/v1/accounts/${encodeURIComponent(account.account_id)}`);
      } catch (_) {
        return account;
      }
    }));
    clearRows(body);
    const displayed = detailed.filter((account) => account.currency !== 'XDR');
    if (!displayed.length) {
      emptyRow(body, 4, 'No accounts are currently listed.');
      setMessage('accounts-message', 'The account register is currently empty.');
    } else {
      for (const account of displayed) {
        const row = node('tr');
        appendCell(row, account.account_id, 'mono account-id');
        appendCell(row, account.display_name || '—');
        appendCell(row, account.currency, 'mono');
        const linkCell = node('td');
        const link = node('a', 'View transactions', 'record-link');
        link.setAttribute('href', `/bank/transactions?account=${encodeURIComponent(account.account_id)}`);
        linkCell.appendChild(link);
        row.appendChild(linkCell);
        body.appendChild(row);
      }
      setMessage('accounts-message', 'Account register loaded.');
    }
    count.textContent = `${displayed.length} account${displayed.length === 1 ? '' : 's'}`;
  } catch (error) {
    clearRows(body);
    emptyRow(body, 4, 'The account register is unavailable.');
    count.textContent = '— accounts';
    setMessage('accounts-message', error.message, true);
  }
}

function renderTransactions(movements) {
  const body = byId('transactions-body');
  const count = byId('transactions-count');
  clearRows(body);
  if (!movements.length) {
    emptyRow(body, 7, 'No public movements match this view.');
    count.textContent = 'No matching records';
    return;
  }
  for (const movement of movements) {
    const row = node('tr');
    appendCell(row, movement.created_at, 'mono');
    appendCell(row, movement.debit_account, 'mono account-id');
    appendCell(row, movement.credit_account, 'mono account-id');
    appendCell(row, movement.amount, 'mono numeric');
    appendCell(row, displayCurrency(movement.currency), 'mono');
    appendCell(row, movement.memo);
    appendCell(row, movement.settlement_id, 'mono numeric');
    body.appendChild(row);
  }
  count.textContent = `${movements.length} record${movements.length === 1 ? '' : 's'}`;
}

async function loadTransactionAccounts() {
  const accountSelect = byId('transaction-account');
  const currencySelect = document.querySelector('#search-form select[name="currency"]');
  try {
    const accounts = await requestJson('/v1/accounts');
    const details = await Promise.all(accounts.map(async (account) => {
      try {
        return await requestJson(`/v1/accounts/${encodeURIComponent(account.account_id)}`);
      } catch (_) {
        return account;
      }
    }));
    const displayed = details.filter((account) => account.currency !== 'XDR');
    const currencies = new Set();
    const queryAccount = new URLSearchParams(window.location.search).get('account');
    for (const account of displayed) {
      const option = node('option', `${valueOrDash(account.display_name || account.account_id)} · ${valueOrDash(account.currency)}`);
      option.setAttribute('value', String(account.account_id));
      if (queryAccount && String(account.account_id) === queryAccount) option.setAttribute('selected', '');
      accountSelect.appendChild(option);
      if (account.currency && account.currency !== 'XDR') currencies.add(String(account.currency));
    }
    for (const currency of currencies) {
      const option = node('option', currency);
      option.setAttribute('value', currency);
      currencySelect.appendChild(option);
    }
    if (queryAccount) {
      if (accountSelect.value) await loadAccountTransactions(accountSelect.value);
    }
  } catch (error) {
    setMessage('transactions-message', `Account options could not be loaded: ${error.message}`, true);
  }
}

async function loadAccountTransactions(accountId) {
  setMessage('transactions-message', 'Loading account movements…');
  try {
    const movements = await requestJson(`/v1/accounts/${encodeURIComponent(accountId)}/transactions`);
    renderTransactions(movements);
    setMessage('transactions-message', `Public movements for ${accountId}.`);
  } catch (error) {
    renderTransactions([]);
    setMessage('transactions-message', error.message, true);
  }
}

async function searchTransactions(form) {
  const params = new URLSearchParams();
  const fields = new FormData(form);
  for (const name of ['account', 'q', 'currency']) {
    const value = String(fields.get(name) || '').trim();
    if (value) params.set(name, value);
  }
  const query = params.toString();
  setMessage('transactions-message', 'Searching public transaction records…');
  try {
    const movements = await requestJson(`/v1/transactions/search${query ? `?${query}` : ''}`);
    renderTransactions(movements);
    setMessage('transactions-message', 'Search results from the public transaction register.');
  } catch (error) {
    renderTransactions([]);
    setMessage('transactions-message', error.message, true);
  }
}

function initTransactions() {
  const form = byId('search-form');
  form.addEventListener('submit', (event) => {
    event.preventDefault();
    searchTransactions(form);
  });
  byId('transaction-account').addEventListener('change', (event) => {
    if (event.target.value) loadAccountTransactions(event.target.value);
  });
  loadTransactionAccounts();
}

async function loadSettlementHistory() {
  const body = byId('settlements-body');
  try {
    const settlements = await requestJson('/v1/settlements?limit=100');
    clearRows(body);
    if (!settlements.length) {
      emptyRow(body, 7, 'No settlement files have been received.');
      setMessage('settlements-message', 'The settlement register is empty.');
    } else {
      for (const settlement of settlements) {
        const row = node('tr');
        appendCell(row, settlement.settlement_id, 'mono account-id');
        appendCell(row, settlement.originator);
        appendCell(row, settlement.file_date, 'mono');
        appendCell(row, settlement.submitted_at, 'mono');
        appendCell(row, displayCurrency(settlement.currency), 'mono');
        appendCell(row, settlement.status);
        const receiptCell = node('td');
        const link = node('a', 'Open receipt', 'record-link');
        link.setAttribute('href', `/bank/receipt?id=${encodeURIComponent(settlement.settlement_id)}`);
        receiptCell.appendChild(link);
        row.appendChild(receiptCell);
        body.appendChild(row);
      }
      setMessage('settlements-message', 'Recent settlement files, newest first.');
    }
    byId('settlements-count').textContent = `${settlements.length} file${settlements.length === 1 ? '' : 's'}`;
  } catch (error) {
    clearRows(body);
    emptyRow(body, 7, 'The settlement register is unavailable.');
    byId('settlements-count').textContent = '— files';
    setMessage('settlements-message', error.message, true);
  }
}

function showResult(title, detail, linkData, isError) {
  const panel = byId('submit-result');
  while (panel.firstChild) panel.removeChild(panel.firstChild);
  panel.hidden = false;
  panel.classList.toggle('error', Boolean(isError));
  panel.appendChild(node('h3', title, 'result-title'));
  panel.appendChild(node('p', detail, 'result-detail'));
  if (linkData) {
    const link = node('a', 'View processing receipt', 'text-link');
    link.setAttribute('href', `/bank/receipt?id=${encodeURIComponent(linkData.settlement_id)}`);
    panel.appendChild(link);
  }
}

async function initSubmit() {
  const fileInput = byId('settlement-file');
  fileInput.addEventListener('change', () => {
    byId('file-name').textContent = fileInput.files.length ? fileInput.files[0].name : 'No file selected';
  });
  const sample = byId('settlement-sample');
  try {
    const response = await fetch('/v1/docs');
    if (!response.ok) throw new Error(response.statusText || 'The format notes could not be loaded.');
    const text = await response.text();
    const lines = text.split(/\r?\n/).map((line) => line.trim()).filter((line) => /^[HLT]\|/.test(line));
    sample.textContent = lines.length ? lines.slice(0, 3).join('\n') : 'Example lines are not available.';
  } catch (error) {
    sample.textContent = error.message;
  }
  byId('settlement-form').addEventListener('submit', async (event) => {
    event.preventDefault();
    if (!fileInput.files.length) {
      showResult('Select a file first', 'Choose a settlement file before sending it for processing.', null, true);
      return;
    }
    const button = event.currentTarget.querySelector('button[type="submit"]');
    button.disabled = true;
    button.setAttribute('aria-busy', 'true');
    showResult('Submitting file', 'Your settlement file is being sent for processing.', null, false);
    try {
      const payload = new FormData();
      payload.append('file', fileInput.files[0]);
      const result = await requestJson('/v1/settlements', { method: 'POST', body: payload });
      showResult('File received', `Settlement ${valueOrDash(result.settlement_id)} · ${valueOrDash(result.status)}`, result, false);
    } catch (error) {
      showResult('Submission could not be completed', error.message, null, true);
    } finally {
      button.disabled = false;
      button.removeAttribute('aria-busy');
    }
  });
}

async function loadReceipt() {
  const message = byId('receipt-message');
  const params = new URLSearchParams(window.location.search);
  const id = params.get('id');
  if (!id || !/^\d+$/.test(id)) {
    message.textContent = 'Enter a settlement identifier from the settlement register.';
    message.classList.add('error-text');
    return;
  }
  try {
    const receipt = await requestJson(`/v1/settlements/${encodeURIComponent(id)}`);
    byId('receipt-id').textContent = valueOrDash(receipt.settlement_id);
    byId('receipt-status').textContent = valueOrDash(receipt.status);
    byId('receipt-originator').textContent = valueOrDash(receipt.originator);
    byId('receipt-currency').textContent = displayCurrency(receipt.currency);
    byId('receipt-file-date').textContent = valueOrDash(receipt.file_date);
    byId('receipt-submitted').textContent = valueOrDash(receipt.submitted_at);
    const body = byId('receipt-lines');
    clearRows(body);
    if (!receipt.lines || !receipt.lines.length) {
      emptyRow(body, 3, 'No line results are recorded for this submission.');
    } else {
      for (const line of receipt.lines) {
        const row = node('tr');
        appendCell(row, line.line_no, 'mono numeric');
        appendCell(row, line.verdict);
        appendCell(row, line.detail);
        body.appendChild(row);
      }
    }
    byId('receipt-card').hidden = false;
    message.textContent = 'Processing receipt loaded.';
  } catch (error) {
    message.textContent = error.message;
    message.classList.add('error-text');
  }
}

async function loadDocs() {
  const content = byId('docs-content');
  const message = byId('docs-message');
  try {
    const response = await fetch('/v1/docs');
    if (!response.ok) throw new Error(response.statusText || 'The format notes could not be loaded.');
    content.textContent = await response.text();
    message.textContent = 'Published format notes';
  } catch (error) {
    content.textContent = error.message;
    message.textContent = 'Document unavailable';
    message.classList.add('error-text');
  }
}

async function loadStatus() {
  const state = byId('status-ledger-state');
  const light = byId('status-ledger-light');
  const updated = byId('status-updated');
  try {
    const data = await requestJson('/v1/health');
    const operational = data.status === 'ok';
    state.textContent = operational ? 'Operational' : valueOrDash(data.status);
    light.classList.add(operational ? 'operational' : 'down');
    updated.textContent = 'Availability checked just now.';
  } catch (error) {
    state.textContent = 'Status unavailable';
    light.classList.add('down');
    updated.textContent = error.message;
  }
}

const pageInitializers = {
  home: loadHome,
  accounts: loadAccounts,
  transactions: initTransactions,
  submit: initSubmit,
  settlements: loadSettlementHistory,
  receipt: loadReceipt,
  docs: loadDocs,
  status: loadStatus
};

const initializer = pageInitializers[document.body.getAttribute('data-page')];
if (initializer) initializer();
