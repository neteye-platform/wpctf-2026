const dgram = require('dgram');
const fs = require('fs');
const net = require('net');
const os = require('os');
const path = require('path');
const { execFile } = require('child_process');
const { promisify } = require('util');

const express = require('express');

const execFileAsync = promisify(execFile);
const PORT = Number(process.env.PORT || 3000);
const FLAG = fs.readFileSync(process.env.FLAG_PATH || '/flag.txt', 'utf8').trim();
const INTERNAL_SUFFIX = Buffer.from('wpctf');
const upstreamDns = process.env.UPSTREAM_DNS || '1.1.1.1';

let flagAllowed = false;

function parseQuestion(message) {
  if (message.length < 17 || message.readUInt16BE(4) !== 1) {
    throw new Error('unsupported DNS query');
  }

  const labels = [];
  let offset = 12;
  while (offset < message.length) {
    const length = message[offset++];
    if (length === 0) break;
    if ((length & 0xc0) !== 0 || offset + length > message.length) {
      throw new Error('invalid DNS name');
    }
    labels.push(message.subarray(offset, offset + length));
    offset += length;
  }

  if (offset + 4 > message.length) throw new Error('truncated DNS question');
  return {
    labels,
    end: offset + 4,
    type: message.readUInt16BE(offset),
  };
}

function isExploitName(labels) {
  const hasControlByte = labels.some((label) =>
    label.some((byte) => byte === 0x0a || byte === 0x0d),
  );
  const suffix = labels.at(-1);
  return hasControlByte && suffix && suffix.equals(INTERNAL_SUFFIX);
}

function localDnsReply(query, question) {
  const header = Buffer.from(query.subarray(0, 12));
  header.writeUInt16BE(0x8180, 2);
  header.writeUInt16BE(1, 4);
  header.writeUInt16BE(question.type === 1 ? 1 : 0, 6);
  header.writeUInt16BE(0, 8);
  header.writeUInt16BE(0, 10);

  const parts = [header, query.subarray(12, question.end)];
  if (question.type === 1) {
    parts.push(Buffer.from([
      0xc0, 0x0c,
      0x00, 0x01,
      0x00, 0x01,
      0x00, 0x00, 0x00, 0x00,
      0x00, 0x04,
      127, 0, 0, 1,
    ]));
  }
  return Buffer.concat(parts);
}

function forwardDns(query, client, server) {
  const family = net.isIP(upstreamDns) === 6 ? 'udp6' : 'udp4';
  const socket = dgram.createSocket(family);
  const timer = setTimeout(() => socket.close(), 2000);

  socket.once('message', (response) => {
    clearTimeout(timer);
    server.send(response, client.port, client.address);
    socket.close();
  });
  socket.once('error', () => {
    clearTimeout(timer);
    socket.close();
  });
  socket.send(query, 53, upstreamDns);
}

function startDns(onListening) {
  const server = dgram.createSocket('udp4');
  server.on('message', (message, client) => {
    try {
      const question = parseQuestion(message);
      if (isExploitName(question.labels)) {
        server.send(localDnsReply(message, question), client.port, client.address);
      } else {
        forwardDns(message, client, server);
      }
    } catch (_) {
      // Malformed packets are ignored, like a normal resolver timeout.
    }
  });
  server.once('error', (error) => {
    console.error(`DNS server error: ${error.message}`);
    process.exit(1);
  });
  server.bind(53, '127.0.0.1', onListening);
}

const app = express();
app.disable('x-powered-by');
app.use(express.json({ limit: '4kb' }));

app.get('/', (_req, res) => {
  res.type('text').send('Send a GitHub repository to POST /import.');
});

app.get('/flag', (_req, res) => {
  if (!flagAllowed) return res.status(403).type('text').send('Forbidden');
  return res.type('text').send(FLAG);
});

app.post('/flag', (req, res) => {
  const remoteAddress = req.socket.remoteAddress;
  if (remoteAddress !== '127.0.0.1' && remoteAddress !== '::1') {
    return res.status(403).type('text').send('Forbidden');
  }
  if (req.get('x-flag-toggle') !== 'true') {
    return res.status(403).type('text').send('Forbidden');
  }

  flagAllowed = true;
  return res.type('text').send('Flag enabled');
});

app.post('/import', async (req, res) => {
  let repositoryUrl;
  try {
    repositoryUrl = new URL(req.body?.url);
  } catch (_) {
    return res.status(400).type('text').send('Invalid URL');
  }

  if (repositoryUrl.protocol !== 'https:' || repositoryUrl.hostname !== 'github.com') {
    return res.status(400).type('text').send('Only HTTPS GitHub repositories are allowed');
  }

  const workDir = fs.mkdtempSync(path.join(os.tmpdir(), 'repo-'));
  const archivePath = path.join(os.tmpdir(), `archive-${path.basename(workDir)}.tar`);
  const gnupgHome = fs.mkdtempSync(path.join(os.tmpdir(), 'gnupg-'));

  try {
    fs.chmodSync(gnupgHome, 0o700);
    await execFileAsync(
      'git',
      ['clone', '--depth', '1', '--quiet', repositoryUrl.toString(), workDir],
      { timeout: 20000 },
    );
    await execFileAsync(
      'git',
      ['-C', workDir, 'archive', '--format=tar', '--output', archivePath, 'HEAD'],
      {
        env: { ...process.env, GNUPGHOME: gnupgHome },
        timeout: 20000,
      },
    );
    return res.type('text').send('Repository cloned and archived successfully');
  } catch (_) {
    return res.status(500).type('text').send('Error importing repository');
  } finally {
    try {
      await execFileAsync(
        'gpgconf',
        ['--homedir', gnupgHome, '--kill', 'dirmngr'],
        { timeout: 2000 },
      );
    } catch (_) {
      // No daemon is also a valid cleanup state.
    }
    fs.rmSync(workDir, { recursive: true, force: true });
    fs.rmSync(gnupgHome, { recursive: true, force: true });
    fs.rmSync(archivePath, { force: true });
  }
});

startDns(() => {
  app.listen(PORT, '0.0.0.0', () => {
    console.log(`HTTP server listening on port ${PORT}`);
  });
});
