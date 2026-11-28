// Art Gallery web UI. Plain JavaScript, no build step, no dependencies.
//
// The page is served with a strict Content-Security-Policy, so everything lives in
// files: no inline scripts, styles or event handler attributes.
//
// Rules this file follows:
//   * Text that comes from the API (usernames, profile strings, error messages) is only
//     ever put on the page with textContent, never innerHTML.
//   * The generated SVG is only shown with <img src="blob:...">, never inline.

(function () {
  'use strict';

  // ---------------------------------------------------------------- constants

  const MAX_PNG_BYTES = 8 * 1024 * 1024;
  const MAX_STRINGS = 8;
  const MAX_STRING_BYTES = 127;
  const MAX_USERNAME_LENGTH = 31;
  const MAX_PASSWORD_BYTES = 63;
  const USERNAME_PATTERN = /^[A-Za-z0-9_.-]{1,31}$/;
  const POLL_INTERVAL_MS = 5000;
  const DEFAULT_RETRY_SECONDS = 5;
  const PNG_SIGNATURE = [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a];

  const encoder = new TextEncoder();
  const byteLength = (text) => encoder.encode(text).length;

  // ---------------------------------------------------------------- page state

  const state = {
    username: null,
    strings: [],

    // Active users polling.
    pollTimer: null,
    ageTimer: null,
    pollAbort: null,
    pollRunning: false,
    sessions: [],
    serverClockOffset: 0, // server time minus browser time, in seconds

    // Generating.
    generating: false,
    generateAbort: null,
    elapsedTimer: null,
    retryTimer: null,
    resultUrl: null,
  };

  const $ = (id) => document.getElementById(id);

  const el = {
    main: $('main'),
    viewLoading: $('view-loading'),
    viewGuest: $('view-guest'),
    viewUser: $('view-user'),
    guestStatus: $('guest-status'),
    userbar: $('userbar'),
    userbarName: $('userbar-name'),
    logoutButton: $('logout-button'),

    loginForm: $('login-form'),
    loginUsername: $('login-username'),
    loginPassword: $('login-password'),
    loginStatus: $('login-status'),
    registerForm: $('register-form'),
    registerUsername: $('register-username'),
    registerPassword: $('register-password'),
    registerStatus: $('register-status'),

    profileCounter: $('profile-counter'),
    profileList: $('profile-list'),
    profileEmpty: $('profile-empty'),
    profileForm: $('profile-form'),
    profileValue: $('profile-value'),
    profileBytes: $('profile-bytes'),
    profileAdd: $('profile-add'),
    profileStatus: $('profile-status'),

    genForm: $('generate-form'),
    genFile: $('gen-file'),
    genFileInfo: $('gen-file-info'),
    genTriangles: $('gen-triangles'),
    genTries: $('gen-tries'),
    genSeed: $('gen-seed'),
    genSubmit: $('gen-submit'),
    genCancel: $('gen-cancel'),
    genProgress: $('gen-progress'),
    genElapsed: $('gen-elapsed'),
    genStatus: $('gen-status'),

    resultPanel: $('result-panel'),
    resultTitle: $('result-title'),
    resultInfo: $('result-info'),
    resultImg: $('result-img'),
    resultDownload: $('result-download'),

    usersSummary: $('users-summary'),
    usersList: $('users-list'),
    usersStatus: $('users-status'),
  };

  // ---------------------------------------------------------------- small helpers

  // Writes a message into a status element. Empty text hides it.
  function setStatus(target, message, isError) {
    target.textContent = message || '';
    target.classList.toggle('is-error', Boolean(message) && Boolean(isError));
  }

  function formatBytes(bytes) {
    if (bytes < 1024) return bytes + ' B';
    if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + ' KiB';
    return (bytes / (1024 * 1024)).toFixed(1) + ' MiB';
  }

  // Disables the buttons of a form while a request is running.
  async function whileBusy(form, work) {
    const buttons = Array.from(form.querySelectorAll('button'));
    buttons.forEach((button) => { button.disabled = true; });
    try {
      return await work();
    } finally {
      buttons.forEach((button) => { button.disabled = false; });
    }
  }

  // ---------------------------------------------------------------- API client

  class ApiError extends Error {
    constructor(status, message, retryAfter) {
      super(message);
      this.status = status;
      this.retryAfter = retryAfter;
    }
  }

  // Sends a request and returns the Response. Throws ApiError for network problems and
  // for every non-2xx answer, with the "error" text from the JSON body when there is one.
  async function api(method, path, options) {
    const opts = options || {};
    const headers = {};
    const init = { method, credentials: 'same-origin', headers, signal: opts.signal };

    if (opts.form) {
      headers['Content-Type'] = 'application/x-www-form-urlencoded';
      init.body = new URLSearchParams(opts.form).toString();
    } else if (opts.body) {
      headers['Content-Type'] = opts.contentType;
      init.body = opts.body;
    }

    let response;
    try {
      response = await fetch(path, init);
    } catch (err) {
      if (err && err.name === 'AbortError') throw err;
      throw new ApiError(0, 'Could not reach the server. Check your connection and try again.');
    }

    if (!response.ok) {
      let message = 'The request failed (HTTP ' + response.status + ').';
      try {
        const data = JSON.parse(await response.text());
        if (data && typeof data.error === 'string' && data.error) message = data.error;
      } catch (ignored) {
        // Not JSON, keep the generic message.
      }
      const retry = parseInt(response.headers.get('Retry-After') || '', 10);
      throw new ApiError(response.status, message, Number.isFinite(retry) && retry > 0 ? retry : 0);
    }
    return response;
  }

  async function apiJson(method, path, options) {
    const response = await api(method, path, options);
    return response.json();
  }

  function isAbort(err) {
    return Boolean(err) && err.name === 'AbortError';
  }

  // ---------------------------------------------------------------- views

  function showOnly(view) {
    el.viewLoading.hidden = view !== 'loading';
    el.viewGuest.hidden = view !== 'guest';
    el.viewUser.hidden = view !== 'user';
    el.userbar.hidden = view !== 'user';
  }

  function showGuest(notice, isError) {
    stopPolling();
    clearUserData();
    state.username = null;
    showOnly('guest');
    setStatus(el.guestStatus, notice, isError);
    el.guestStatus.hidden = !notice;
    resetSidebar();
  }

  async function showUser(username, strings) {
    state.username = username;
    el.userbarName.textContent = username;
    setStatus(el.guestStatus, '');
    el.guestStatus.hidden = true;
    showOnly('user');

    state.strings = Array.isArray(strings) ? strings.filter((s) => typeof s === 'string') : [];
    renderStrings();
    updateByteHint();
    startPolling();

    if (!Array.isArray(strings)) {
      try {
        const list = await apiJson('GET', '/api/profile/metadata');
        if (state.username !== username) return;
        state.strings = Array.isArray(list) ? list.filter((s) => typeof s === 'string') : [];
        renderStrings();
      } catch (err) {
        if (!handleAuthLoss(err)) setStatus(el.profileStatus, err.message, true);
      }
    }
  }

  // Everything that belongs to the logged-in user, so nothing leaks into the next login.
  function clearUserData() {
    cancelGeneration();
    clearRetryTimer();
    revokeResult();
    el.resultPanel.hidden = true;
    el.genForm.reset();
    el.genFileInfo.textContent = 'No file selected.';
    setStatus(el.genStatus, '');
    setStatus(el.profileStatus, '');
    el.profileValue.value = '';
    el.loginPassword.value = '';
    el.registerPassword.value = '';
    state.strings = [];
    renderStrings();
  }

  // If the error is a 401, go back to the login view and return true.
  function handleAuthLoss(err) {
    if (err && err.status === 401 && state.username !== null) {
      showGuest('Your session has ended. Log in again to continue.', true);
      el.loginUsername.focus();
      return true;
    }
    return false;
  }

  // ---------------------------------------------------------------- account

  function validateCredentials(username, password, strictUsername) {
    if (!username) return 'Enter a username.';
    if (strictUsername && !USERNAME_PATTERN.test(username)) {
      return 'The username must be 1 to ' + MAX_USERNAME_LENGTH + ' characters: letters, digits, _ . and -';
    }
    if (username.length > MAX_USERNAME_LENGTH) return 'The username is too long (31 characters at most).';
    if (!password) return 'Enter a password.';
    if (byteLength(password) > MAX_PASSWORD_BYTES) return 'The password is too long (63 bytes at most).';
    return '';
  }

  async function login(username, password) {
    const data = await apiJson('POST', '/api/login', { form: { username, password } });
    await showUser(typeof data.username === 'string' ? data.username : username, null);
    el.main.focus({ preventScroll: true });
  }

  el.loginForm.addEventListener('submit', async (event) => {
    event.preventDefault();
    const username = el.loginUsername.value.trim();
    const password = el.loginPassword.value;
    const problem = validateCredentials(username, password, false);
    if (problem) {
      setStatus(el.loginStatus, problem, true);
      return;
    }
    setStatus(el.loginStatus, 'Logging in...');
    await whileBusy(el.loginForm, async () => {
      try {
        await login(username, password);
        setStatus(el.loginStatus, '');
      } catch (err) {
        setStatus(el.loginStatus, err.message, true);
      }
    });
  });

  el.registerForm.addEventListener('submit', async (event) => {
    event.preventDefault();
    const username = el.registerUsername.value.trim();
    const password = el.registerPassword.value;
    const problem = validateCredentials(username, password, true);
    if (problem) {
      setStatus(el.registerStatus, problem, true);
      return;
    }
    setStatus(el.registerStatus, 'Creating account...');
    await whileBusy(el.registerForm, async () => {
      try {
        const created = await api('POST', '/api/register', { form: { username, password } });
        await created.text();
      } catch (err) {
        setStatus(el.registerStatus, err.message, true);
        return;
      }
      // The account exists. Log in right away so the user does not have to type it again.
      try {
        await login(username, password);
        setStatus(el.registerStatus, '');
        el.registerForm.reset();
      } catch (err) {
        el.loginUsername.value = username;
        setStatus(el.registerStatus, 'Account created. You can log in now.');
      }
    });
  });

  el.logoutButton.addEventListener('click', async () => {
    el.logoutButton.disabled = true;
    try {
      const done = await api('POST', '/api/logout');
      await done.text();
      showGuest('You are logged out.', false);
    } catch (err) {
      // A 401 means the session was already gone, which is the same result.
      if (err.status === 401) {
        showGuest('You are logged out.', false);
      } else {
        setStatus(el.profileStatus, err.message, true);
      }
    } finally {
      el.logoutButton.disabled = false;
    }
  });

  // ---------------------------------------------------------------- profile strings

  function renderStrings() {
    const count = state.strings.length;
    const full = count >= MAX_STRINGS;

    el.profileList.replaceChildren();
    state.strings.forEach((text, index) => {
      const item = document.createElement('li');

      const label = document.createElement('span');
      label.className = 'string-text';
      label.textContent = text;

      const remove = document.createElement('button');
      remove.type = 'button';
      remove.className = 'danger';
      remove.textContent = 'Remove';
      remove.setAttribute('aria-label', 'Remove string ' + (index + 1) + ': ' + text);
      remove.addEventListener('click', () => removeString(index));

      item.append(label, remove);
      el.profileList.append(item);
    });

    el.profileList.hidden = count === 0;
    el.profileEmpty.hidden = count !== 0;
    el.profileCounter.textContent = count + ' of ' + MAX_STRINGS + ' strings used' +
      (full ? ' (limit reached, remove one to add another)' : '');
    el.profileCounter.classList.toggle('is-full', full);
    el.profileValue.disabled = full;
    updateByteHint();
  }

  function updateByteHint() {
    const value = el.profileValue.value;
    const bytes = byteLength(value);
    const over = bytes > MAX_STRING_BYTES;
    el.profileBytes.textContent = bytes + ' of ' + MAX_STRING_BYTES + ' bytes' +
      (over ? ' (too long)' : '');
    el.profileBytes.classList.toggle('is-over', over);
    el.profileValue.setAttribute('aria-invalid', over ? 'true' : 'false');
    const full = state.strings.length >= MAX_STRINGS;
    el.profileAdd.disabled = full || over || value.trim() === '';
  }

  el.profileValue.addEventListener('input', () => {
    setStatus(el.profileStatus, '');
    updateByteHint();
  });

  el.profileForm.addEventListener('submit', async (event) => {
    event.preventDefault();
    const value = el.profileValue.value;
    if (state.strings.length >= MAX_STRINGS) {
      setStatus(el.profileStatus, 'You already have ' + MAX_STRINGS + ' strings. Remove one first.', true);
      return;
    }
    if (value.trim() === '') {
      setStatus(el.profileStatus, 'Type a string first.', true);
      return;
    }
    if (byteLength(value) > MAX_STRING_BYTES) {
      setStatus(el.profileStatus, 'That string is longer than ' + MAX_STRING_BYTES + ' bytes.', true);
      return;
    }

    el.profileAdd.disabled = true;
    try {
      const list = await apiJson('POST', '/api/profile/metadata', { form: { value } });
      state.strings = Array.isArray(list) ? list.filter((s) => typeof s === 'string') : state.strings;
      el.profileValue.value = '';
      renderStrings();
      setStatus(el.profileStatus, 'String added.');
      if (!el.profileValue.disabled) {
        el.profileValue.focus();
      } else {
        const last = el.profileList.querySelector('li:last-child button');
        if (last) last.focus();
      }
    } catch (err) {
      if (!handleAuthLoss(err)) {
        setStatus(el.profileStatus, err.message, true);
        updateByteHint();
      }
    }
  });

  async function removeString(index) {
    const buttons = el.profileList.querySelectorAll('button');
    buttons.forEach((button) => { button.disabled = true; });
    try {
      const list = await apiJson('DELETE', '/api/profile/metadata?index=' + encodeURIComponent(index));
      state.strings = Array.isArray(list) ? list.filter((s) => typeof s === 'string') : state.strings;
      renderStrings();
      setStatus(el.profileStatus, 'String removed.');
      // Keep keyboard focus somewhere useful, because the clicked button is gone.
      const remaining = el.profileList.querySelectorAll('button');
      const next = remaining[Math.min(index, remaining.length - 1)];
      if (next) next.focus();
      else if (!el.profileValue.disabled) el.profileValue.focus();
    } catch (err) {
      if (!handleAuthLoss(err)) {
        setStatus(el.profileStatus, err.message, true);
        renderStrings();
      }
    }
  }

  // ---------------------------------------------------------------- generate

  function selectedFile() {
    return el.genFile.files && el.genFile.files.length ? el.genFile.files[0] : null;
  }

  el.genFile.addEventListener('change', () => {
    const file = selectedFile();
    setStatus(el.genStatus, '');
    if (!file) {
      el.genFileInfo.textContent = 'No file selected.';
      return;
    }
    el.genFileInfo.textContent = file.name + ' (' + formatBytes(file.size) + ')';
    if (file.size > MAX_PNG_BYTES) {
      setStatus(el.genStatus, 'This file is ' + formatBytes(file.size) + '. The limit is 8 MiB.', true);
    }
  });

  // Checks the first 8 bytes, so an obviously wrong file fails before it is uploaded.
  async function hasPngSignature(file) {
    const head = new Uint8Array(await file.slice(0, PNG_SIGNATURE.length).arrayBuffer());
    return head.length === PNG_SIGNATURE.length && PNG_SIGNATURE.every((byte, i) => head[i] === byte);
  }

  // Reads an integer field. Returns { value } or { error }.
  function readInteger(input, label, min, max, optional) {
    const text = input.value.trim();
    if (text === '') {
      return optional ? { value: null } : { error: label + ' is required.' };
    }
    if (!/^\d+$/.test(text)) return { error: label + ' must be a whole number.' };
    const value = Number(text);
    if (value < min || value > max) {
      return { error: label + ' must be between ' + min + ' and ' + max + '.' };
    }
    return { value };
  }

  function setGenerating(running) {
    state.generating = running;
    el.genSubmit.disabled = running;
    el.genCancel.hidden = !running;
    el.genProgress.hidden = !running;
    el.genForm.setAttribute('aria-busy', running ? 'true' : 'false');
    [el.genFile, el.genTriangles, el.genTries, el.genSeed].forEach((input) => { input.disabled = running; });

    clearInterval(state.elapsedTimer);
    state.elapsedTimer = null;
    if (running) {
      const started = Date.now();
      el.genElapsed.textContent = '0';
      state.elapsedTimer = setInterval(() => {
        el.genElapsed.textContent = String(Math.floor((Date.now() - started) / 1000));
      }, 1000);
    }
  }

  function cancelGeneration() {
    if (state.generateAbort) state.generateAbort.abort();
  }

  el.genCancel.addEventListener('click', cancelGeneration);

  function clearRetryTimer() {
    clearInterval(state.retryTimer);
    state.retryTimer = null;
    el.genSubmit.textContent = 'Generate SVG';
  }

  // Keeps the Generate button disabled for a few seconds after a "busy" answer.
  function startRetryCountdown(seconds) {
    clearRetryTimer();
    let left = seconds;
    el.genSubmit.disabled = true;
    el.genSubmit.textContent = 'Try again in ' + left + 's';
    state.retryTimer = setInterval(() => {
      left -= 1;
      if (left <= 0) {
        clearRetryTimer();
        if (!state.generating) el.genSubmit.disabled = false;
      } else {
        el.genSubmit.textContent = 'Try again in ' + left + 's';
      }
    }, 1000);
  }

  function revokeResult() {
    if (state.resultUrl) {
      URL.revokeObjectURL(state.resultUrl);
      state.resultUrl = null;
    }
    el.resultImg.removeAttribute('src');
    el.resultDownload.removeAttribute('href');
  }

  function showResult(blob, summary) {
    const url = URL.createObjectURL(blob);
    revokeResult();
    state.resultUrl = url;
    el.resultImg.src = url;
    el.resultDownload.href = url;
    el.resultInfo.textContent = summary + ' - ' + formatBytes(blob.size);
    el.resultPanel.hidden = false;
    el.resultTitle.setAttribute('tabindex', '-1');
    el.resultTitle.focus({ preventScroll: true });
    el.resultPanel.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }

  el.resultImg.addEventListener('error', () => {
    if (state.resultUrl) {
      setStatus(el.genStatus, 'The browser could not display the preview. You can still download the file.', true);
    }
  });

  function describeGenerateError(err) {
    switch (err.status) {
      case 503:
      case 429: {
        const seconds = err.retryAfter || DEFAULT_RETRY_SECONDS;
        let text = 'The server is busy with other images right now. Wait about ' + seconds + ' seconds and try again.';
        if (!/busy/i.test(err.message) && err.status === 503) text += ' (Server says: ' + err.message + ')';
        return { text, retry: seconds };
      }
      case 413:
        return { text: 'The file is too large: ' + err.message + '. The limit is 8 MiB, and the image can have at most 16 megapixels.' };
      case 400:
        return { text: 'The server could not use this request: ' + err.message };
      default:
        return { text: err.message };
    }
  }

  el.genForm.addEventListener('submit', async (event) => {
    event.preventDefault();
    if (state.generating) return;
    setStatus(el.genStatus, '');

    const file = selectedFile();
    if (!file) {
      setStatus(el.genStatus, 'Choose a PNG file first.', true);
      el.genFile.focus();
      return;
    }
    if (file.size === 0) {
      setStatus(el.genStatus, 'That file is empty.', true);
      return;
    }
    if (file.size > MAX_PNG_BYTES) {
      setStatus(el.genStatus, 'This file is ' + formatBytes(file.size) + '. The limit is 8 MiB.', true);
      return;
    }
    if (file.type && file.type !== 'image/png') {
      setStatus(el.genStatus, 'This is not a PNG file. Only PNG is supported.', true);
      return;
    }
    if (!(await hasPngSignature(file))) {
      setStatus(el.genStatus, 'This file does not look like a PNG image.', true);
      return;
    }

    const triangles = readInteger(el.genTriangles, 'Triangles', 1, 2000, false);
    const tries = readInteger(el.genTries, 'Tries', 1, 500, false);
    const seed = readInteger(el.genSeed, 'Seed', 0, 4294967295, true);
    const bad = [triangles, tries, seed].find((r) => r.error);
    if (bad) {
      setStatus(el.genStatus, bad.error, true);
      return;
    }

    const query = new URLSearchParams({ triangles: String(triangles.value), tries: String(tries.value) });
    if (seed.value !== null) query.set('seed', String(seed.value));

    clearRetryTimer();
    const controller = new AbortController();
    state.generateAbort = controller;
    setGenerating(true);
    setStatus(el.genStatus, 'Generating. This can take up to about 15 seconds.');

    try {
      const response = await api('POST', '/api/generate?' + query.toString(), {
        body: file,
        contentType: 'image/png',
        signal: controller.signal,
      });
      const type = (response.headers.get('Content-Type') || '').toLowerCase();
      if (!type.startsWith('image/svg+xml')) {
        throw new ApiError(0, 'The server sent something that is not an SVG image.');
      }
      // Re-wrap the data so the blob always has the SVG type, which <img> needs.
      const blob = new Blob([await response.blob()], { type: 'image/svg+xml' });
      setGenerating(false);
      const parts = [triangles.value + ' triangles', tries.value + ' tries'];
      if (seed.value !== null) parts.push('seed ' + seed.value);
      showResult(blob, parts.join(', '));
      setStatus(el.genStatus, 'Done. The result is shown below.');
    } catch (err) {
      setGenerating(false);
      if (isAbort(err)) {
        // A logout also aborts the request; don't leave a message for the next login.
        if (state.username !== null) setStatus(el.genStatus, 'Cancelled.');
      } else if (!handleAuthLoss(err)) {
        const info = describeGenerateError(err);
        setStatus(el.genStatus, info.text, true);
        if (info.retry) startRetryCountdown(info.retry);
      }
    } finally {
      if (state.generateAbort === controller) state.generateAbort = null;
    }
  });

  // ---------------------------------------------------------------- active users

  function resetSidebar() {
    state.sessions = [];
    el.usersList.replaceChildren();
    el.usersList.hidden = true;
    el.usersSummary.hidden = false;
    el.usersSummary.textContent = 'Log in to see who is online.';
    setStatus(el.usersStatus, '');
  }

  // Seconds since the server last saw this session. The server clock can differ from the
  // browser clock, so the offset measured from the Date response header is applied, and
  // the result is never negative.
  function ageInSeconds(lastSeen) {
    const serverNow = Date.now() / 1000 + state.serverClockOffset;
    return Math.max(0, Math.floor(serverNow - lastSeen));
  }

  function formatAge(seconds) {
    if (seconds < 1) return 'last seen just now';
    if (seconds < 60) return 'last seen ' + seconds + 's ago';
    const minutes = Math.floor(seconds / 60);
    return 'last seen ' + minutes + 'm ' + String(seconds % 60).padStart(2, '0') + 's ago';
  }

  function renderSessions() {
    el.usersList.replaceChildren();

    // One row per user, using the most recent activity.
    const latest = new Map();
    state.sessions.forEach((session) => {
      const seen = latest.get(session.username);
      if (seen === undefined || session.last_seen > seen) latest.set(session.username, session.last_seen);
    });
    const users = Array.from(latest, ([name, lastSeen]) => ({ name, lastSeen }));
    users.sort((a, b) => b.lastSeen - a.lastSeen || a.name.localeCompare(b.name));

    users.forEach((user) => {
      const item = document.createElement('li');

      const name = document.createElement('span');
      name.className = 'user-name';
      name.textContent = user.name;
      if (user.name === state.username) {
        const you = document.createElement('span');
        you.className = 'user-you';
        you.textContent = ' (you)';
        name.append(you);
      }

      const seen = document.createElement('span');
      seen.className = 'user-seen';
      seen.dataset.lastSeen = String(user.lastSeen);
      seen.textContent = formatAge(ageInSeconds(user.lastSeen));

      item.append(name, seen);
      el.usersList.append(item);
    });

    el.usersList.hidden = users.length === 0;
    el.usersSummary.hidden = false;
    el.usersSummary.textContent = users.length === 1 ? '1 user online' : users.length + ' users online';
  }

  // Updates the "last seen" texts between two polls.
  function tickAges() {
    el.usersList.querySelectorAll('.user-seen').forEach((node) => {
      node.textContent = formatAge(ageInSeconds(Number(node.dataset.lastSeen)));
    });
  }

  async function fetchSessions(signal) {
    const response = await api('GET', '/api/sessions', { signal });
    const header = response.headers.get('Date');
    const serverTime = header ? Date.parse(header) / 1000 : NaN;
    if (Number.isFinite(serverTime)) state.serverClockOffset = serverTime - Date.now() / 1000;

    const data = await response.json();
    if (signal && signal.aborted) return;
    state.sessions = (Array.isArray(data) ? data : []).filter((s) => (
      s && typeof s.username === 'string' && typeof s.last_seen === 'number'
    ));
    renderSessions();
    setStatus(el.usersStatus, '');
  }

  async function pollOnce() {
    if (state.username === null || document.hidden || state.pollRunning) return;
    state.pollRunning = true;
    const controller = new AbortController();
    state.pollAbort = controller;
    try {
      await fetchSessions(controller.signal);
    } catch (err) {
      if (!isAbort(err) && !handleAuthLoss(err)) {
        setStatus(el.usersStatus, 'Could not refresh the list. Trying again soon.', true);
      }
    }
    // stopPolling() clears pollAbort, so if it changed this poll was stopped or replaced.
    if (state.pollAbort !== controller) return;
    state.pollAbort = null;
    state.pollRunning = false;
    if (state.username !== null && !document.hidden) {
      state.pollTimer = setTimeout(pollOnce, POLL_INTERVAL_MS);
    }
  }

  function startPolling() {
    stopPolling();
    if (state.username === null || document.hidden) return;
    state.ageTimer = setInterval(tickAges, 1000);
    pollOnce();
  }

  function stopPolling() {
    clearTimeout(state.pollTimer);
    clearInterval(state.ageTimer);
    state.pollTimer = null;
    state.ageTimer = null;
    if (state.pollAbort) state.pollAbort.abort();
    state.pollAbort = null;
    state.pollRunning = false;
  }

  // No polling while the tab is in the background. Refresh right away when it comes back.
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) stopPolling();
    else startPolling();
  });

  // ---------------------------------------------------------------- start

  async function boot() {
    try {
      const me = await apiJson('GET', '/api/me');
      if (me && typeof me.username === 'string') {
        await showUser(me.username, me.metadata);
        return;
      }
      showGuest('', false);
    } catch (err) {
      if (err.status === 401) showGuest('', false);
      else showGuest(err.message, true);
    }
  }

  renderStrings();
  boot();
})();
