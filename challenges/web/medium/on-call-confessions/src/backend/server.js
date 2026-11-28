'use strict';

// VaultChat - chat history and incident notifications.

const fs = require('fs');
const path = require('path');
const http = require('http');

const PORT = 5000;
const HOST = '127.0.0.1';
const WEB_DIR = path.join(__dirname, 'web');

const GATEWAY = 'http://127.0.0.1:8080';

const PAGE_DELAY_MS = 3000;
const URGENCY_DELAYS = {
  low: 10000,
  normal: 3000,
  high: 1500,
};

function pageDelayFor(urgency) {
  if (typeof urgency === 'string' && Object.prototype.hasOwnProperty.call(URGENCY_DELAYS, urgency)) {
    return URGENCY_DELAYS[urgency];
  }
  return PAGE_DELAY_MS;
}

function readTrim(p, fallback) {
  try {
    return fs.readFileSync(p, 'utf8').trim();
  } catch (e) {
    return fallback;
  }
}

const ONCALL_KEY = readTrim('/app/oncall_key.txt', '') ||
  'sk-mcg-oncall-' + require('crypto').randomBytes(16).toString('hex');
const FLAG = readTrim('/app/flag.txt', 'WPCTF{redacted}');

const MODELS = '{"data":[{"id":"mcg-chat-1"},{"id":"mcg-chat-mini"}]}';

const REPLIES = [
  'Page received. I have added it to the pile of open incidents.',
  'I have escalated this to nobody in particular. Problem solved.',
  'That is a configuration issue, a people issue, and honestly a vibe issue.',
  'Have you tried turning prod off and leaving it off?',
  'Great question. I will pretend I understood it and answer confidently.',
  'I have paged the on-call human. They are also on fire. Please hold.',
  'Please stop pasting your .env files in here. I am begging you.',
  'Noted your DB password. I will forget it immediately, like a professional.',
  'Reminder: a chat window is not a password manager. People keep doing this.',
  'I now know more of your secrets than your security team does. Neat.',
  'Yes, the server is still on fire. No, I will not be putting it out.',
  'I can smell the smoke from prod through the API. Impressive work, team.',
  'Have you tried telling the fire it is out of token quota?',
  'Prod is on fire again. I have renamed it to a feature: dynamic warmth.',
];

// history, keyed by the bearer api key.
const conversations = new Map();

function pageOncall(incident) {
  const payload = JSON.stringify({
    model: 'mcg-chat-1',
    messages: [{ role: 'user', content: 'PAGE: ' + incident }],
  });
  const req = http.request(
    GATEWAY + '/v1/chat/completions',
    {
      method: 'POST',
      headers: {
        'Authorization': 'Bearer ' + ONCALL_KEY,
        'Content-Type': 'application/json',
        'Content-Length': Buffer.byteLength(payload),
      },
    },
    (res) => { res.resume(); }
  );
  req.on('error', () => {});
  req.end(payload);
}

function apiKey(req) {
  const auth = req.headers['authorization'] || '';
  if (auth.toLowerCase().startsWith('bearer ')) {
    return auth.slice(7).trim();
  }
  return null;
}

function sendJson(res, obj, status = 200) {
  const body = Buffer.from(JSON.stringify(obj));
  res.writeHead(status, {
    'Content-Type': 'application/json',
    'Content-Length': body.length,
  });
  res.end(body);
}

function sendText(res, text, status, type = 'text/plain') {
  const body = Buffer.from(text);
  res.writeHead(status, {
    'Content-Type': type,
    'Content-Length': body.length,
  });
  res.end(body);
}

const FONT_TYPES = {
  '.woff': 'font/woff',
  '.woff2': 'font/woff2',
  '.ttf': 'font/ttf',
  '.css': 'text/css',
};

function serveFile(res, full, type) {
  fs.readFile(full, (err, data) => {
    if (err) {
      sendText(res, 'Not Found', 404);
      return;
    }
    res.writeHead(200, { 'Content-Type': type, 'Content-Length': data.length });
    res.end(data);
  });
}

function serveStatic(res, pathname) {
  const rel = pathname.slice('/static/'.length).replace(/\.\./g, '');
  const full = path.join(WEB_DIR, rel);
  if (!full.startsWith(WEB_DIR)) {
    sendText(res, 'Not Found', 404);
    return;
  }
  const ext = path.extname(full).toLowerCase();
  serveFile(res, full, FONT_TYPES[ext] || 'application/octet-stream');
}

function readBody(req, cb) {
  const chunks = [];
  req.on('data', (c) => chunks.push(c));
  req.on('end', () => cb(Buffer.concat(chunks)));
  req.on('error', () => cb(Buffer.concat(chunks)));
}

function handle(req, res) {
  const method = req.method || 'GET';
  const url = req.url || '/';
  const pathname = url.split('?', 1)[0];

  if (pathname.startsWith('/static/')) {
    serveStatic(res, pathname);
    return;
  }

  if (pathname === '/' && method === 'GET') {
    serveFile(res, path.join(WEB_DIR, 'index.html'), 'text/html; charset=utf-8');
    return;
  }

  if (pathname === '/v1/models') {
    if (method === 'GET') {
      sendText(res, MODELS, 200, 'application/json');
    } else {
      sendText(res, 'Method Not Allowed', 405);
    }
    return;
  }

  if (pathname === '/v1/chat/completions' && method === 'POST') {
    readBody(req, (raw) => {
      const key = apiKey(req);
      const reply = REPLIES[Math.floor(Math.random() * REPLIES.length)];
      if (key !== null) {
        if (!conversations.has(key)) conversations.set(key, []);
        const hist = conversations.get(key);
        hist.push({ role: 'user', raw: raw.toString('utf8') });
        hist.push({ role: 'assistant', content: reply });
      }
      const rid = require('crypto').randomBytes(6).toString('hex').slice(0, 12);
      sendJson(res, {
        id: 'chatcmpl-' + rid,
        object: 'chat.completion',
        model: 'mcg-chat-1',
        choices: [{ index: 0, message: { role: 'assistant', content: reply } }],
      });
    });
    return;
  }

  if (pathname === '/v1/incident' && method === 'POST') {
    // Acknowledge incidents before dispatching the on-call notification.
    readBody(req, (raw) => {
      let incident = 'prod is on fire again';
      let urgency = 'normal';
      try {
        const body = JSON.parse(raw.toString('utf8'));
        if (body && typeof body.incident === 'string') incident = body.incident;
        if (body && typeof body.urgency === 'string') urgency = body.urgency;
      } catch (e) {}
      const delay = pageDelayFor(urgency);
      sendJson(res, { status: 'paged', detail: 'on-call assistant has been paged', urgency, page_delay_ms: delay });
      setTimeout(() => pageOncall(incident), delay);
    });
    return;
  }

  if (pathname === '/v1/conversations' && method === 'GET') {
    const key = apiKey(req);
    const hist = (key !== null && conversations.get(key)) || [];
    sendJson(res, { conversations: hist });
    return;
  }

  readBody(req, () => sendJson(res, { detail: 'Not Found' }, 404));
}

function logRequest(req, res) {
  const method = req.method || 'GET';
  const pathname = (req.url || '/').split('?', 1)[0];
  res.once('finish', () => {
    console.log(new Date().toISOString() + ' backend method=' +
      JSON.stringify(method) + ' path=' + JSON.stringify(pathname) +
      ' status=' + res.statusCode);
  });
}

const server = http.createServer((req, res) => {
  logRequest(req, res);
  handle(req, res);
});

// Router method table.
const METHOD_OK = {
  '/v1/models': ['GET'],
  '/v1/chat/completions': ['POST'],
  '/v1/incident': ['POST'],
  '/v1/conversations': ['GET'],
};

server.on('checkContinue', (req, res) => {
  logRequest(req, res);
  const pathname = (req.url || '/').split('?', 1)[0];
  const allowed = METHOD_OK[pathname];
  if (!allowed || !allowed.includes(req.method)) {
    const body = Buffer.from('Method Not Allowed');
    res.writeHead(405, {
      'Content-Type': 'text/plain',
      'Content-Length': body.length,
      'Connection': 'keep-alive',
    });
    res.end(body);
    return;
  }
  res.writeContinue();
  handle(req, res);
});

server.listen(PORT, HOST, () => {
  console.log('backend listening on ' + HOST + ':' + PORT);
  // Initialize the on-call incident history.
  const hist = [];
  hist.push({
    role: 'user',
    raw: JSON.stringify({
      model: 'mcg-chat-1',
      messages: [{
        role: 'user',
        content:
          'ok prod is on fire again, here is the .env from the box, what is wrong: ' +
          'DB_HOST=db-prod-01 DB_USER=admin DB_PASS=hunter2 ' +
          'STRIPE_KEY=sk_live_totally_real ' + FLAG + ' ' +
          'REDIS_URL=redis://cache:6379 ... also why does it smell like burning plastic',
      }],
    }),
  });
  hist.push({ role: 'assistant', content: 'Noted. I have escalated this to nobody in particular. Problem solved.' });
  conversations.set(ONCALL_KEY, hist);
});
