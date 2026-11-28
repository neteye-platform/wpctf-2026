//R# QuackRates desk client (ADR-0003).
//R#
//R# Steady-state browser workload, same origin as Keycloak and the rate API:
//R#   1. keep a DPoP-bound access token fresh by exchanging the Keycloak
//R#      OFFLINE token (localStorage "offline_token") at the token endpoint,
//R#      proving possession of the browser-held EC P-256 key
//R#      (localStorage "key") with a freshly signed proof per call;
//R#   2. poll the rate API every N = 30s with `Authorization: DPoP <at>` plus
//R#      a fresh proof carrying `ath`, retrying once when the resource server
//R#      challenges for ITS nonce (the auth server issues none);
//R#   3. poll /feed every few seconds and render the annotations.
//R#
//R# Refresh schedule: the access token lives 70s and N = 30s, so the token
//R# obtained at t=0 still serves the t=30 and t=60 ticks and the third rate
//R# call (~t=90) performs the exchange — 2N < lifetime < 3N.
//R#
//R# NOTE on the feed widget: the desk has always treated the internal rate
//R# feed as trusted markup and inserts it with innerHTML, exactly as the
//R# back office hands it over.
//R#
"use strict";

const CLIENT_ID = "quackrates";
const TOKEN_ENDPOINT = new URL("/realms/ctf/protocol/openid-connect/token", location.origin).href;
const RATES_URL = new URL("/rates", location.origin).href;
const FEED_URL = new URL("/feed", location.origin).href;

//R# N (ADR-0003 reference schedule)
const RATE_INTERVAL_MS = 30000;
const FEED_INTERVAL_MS = 4000;
//R# renew slightly before the real expiry
const REFRESH_SKEW_S = 5;
//R# realm accessTokenLifespan
const FALLBACK_AT_LIFETIME_S = 70;

const enc = new TextEncoder();

//R# ---------------------------------------------------------------------------
//R# base64url / hashing helpers (unpadded, URL-safe — JWS flavor)
//R# ---------------------------------------------------------------------------
function b64u(bytes) {
  const view = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
  let bin = "";
  for (let i = 0; i < view.length; i += 1) bin += String.fromCharCode(view[i]);
  return btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function b64uText(text) {
  return b64u(enc.encode(text));
}

async function sha256b64u(text) {
  const digest = await crypto.subtle.digest("SHA-256", enc.encode(text));
//R# ath = base64url( SHA-256(ascii(access_token)) )
  return b64u(digest);
}

const IDB_NAME = "quackrates-dpop";
const IDB_STORE = "keys";
const KEY_ID = "desk";

function idbOpen() {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(IDB_NAME, 1);
    req.onupgradeneeded = () => req.result.createObjectStore(IDB_STORE);
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

async function idbGet(id) {
  const db = await idbOpen();
  return new Promise((resolve, reject) => {
    const req = db.transaction(IDB_STORE, "readonly").objectStore(IDB_STORE).get(id);
    req.onsuccess = () => resolve(req.result || null);
    req.onerror = () => reject(req.error);
  });
}

async function idbPut(id, value) {
  const db = await idbOpen();
  return new Promise((resolve, reject) => {
    const tx = db.transaction(IDB_STORE, "readwrite");
    tx.objectStore(IDB_STORE).put(value, id);
    tx.oncomplete = () => resolve();
    tx.onerror = () => reject(tx.error);
  });
}

const desk = {
  privateKey: null,
  publicJwk: null,
  offlineToken: null,
  accessToken: null,
  tokenExpiresAt: 0,
};

async function loadKey() {
  const saved = await idbGet(KEY_ID);
  if (saved && saved.privateKey) return saved;
  const rawKey = localStorage.getItem("key");
  if (!rawKey) throw new Error("desk key not provisioned");
  const stored = JSON.parse(rawKey);
  const publicJwk = { kty: stored.kty, crv: stored.crv, x: stored.x, y: stored.y };
  const material = { privateJwk: { kty: stored.kty, crv: stored.crv, x: stored.x, y: stored.y, d: stored.d } };
  const privateKey = await crypto.subtle.importKey(
    "jwk", material.privateJwk, { name: "ECDSA", namedCurve: "P-256" }, true, ["sign"]);
  const record = { privateKey, publicJwk };
  await idbPut(KEY_ID, record);
  localStorage.removeItem("key");
  return record;
}

//R# ---------------------------------------------------------------------------
//R# DPoP proof minting (RFC 9449 §4.2)
//R# ---------------------------------------------------------------------------
async function signProof(htm, htu, opts = {}) {
  const accessToken = opts.accessToken || null;
  const nonce = opts.nonce || null;
  const header = { typ: "dpop+jwt", alg: "ES256", jwk: desk.publicJwk };
  const claims = {
    jti: crypto.randomUUID(),
    htm: htm,
    htu: htu,
    iat: Math.floor(Date.now() / 1000),
  };
  if (accessToken) claims.ath = await sha256b64u(accessToken);
  if (nonce) claims.nonce = nonce;
  const signingInput =
    b64uText(JSON.stringify(header)) + "." + b64uText(JSON.stringify(claims));
  const signature = await crypto.subtle.sign(
    { name: "ECDSA", hash: "SHA-256" }, desk.privateKey, enc.encode(signingInput));
//R# WebCrypto ECDSA output is raw r||s — already the JWS ES256 signature.
  return signingInput + "." + b64u(new Uint8Array(signature));
}

//R# A server nonce challenge arrives as a DPoP-Nonce response header (exposed
//R# via CORS) and/or a use_dpop_nonce error. Returns the nonce or null.
function nonceChallenge(resp) {
  const direct = resp.headers.get("DPoP-Nonce");
  if (direct) return direct.trim();
  const www = resp.headers.get("WWW-Authenticate") || "";
  const match = www.match(/DPoP-Nonce="([^"]+)"/i);
  return match ? match[1] : null;
}

//R# ---------------------------------------------------------------------------
//R# token loop — offline token -> DPoP-bound access token
//R# ---------------------------------------------------------------------------
async function postTokenRequest(proof) {
  return fetch(TOKEN_ENDPOINT, {
    method: "POST",
    headers: {
      "Content-Type": "application/x-www-form-urlencoded",
      "DPoP": proof,
    },
    body: new URLSearchParams({
      grant_type: "refresh_token",
      client_id: CLIENT_ID,
      refresh_token: desk.offlineToken,
    }).toString(),
  });
}

async function refreshAccessToken() {
//R# Keycloak 26.8 issues NO DPoP nonce at the token endpoint: the first
//R# proof is minted WITHOUT a nonce (and without ath — auth-server calls
//R# carry no access token binding).
  let resp = await postTokenRequest(await signProof("POST", TOKEN_ENDPOINT));
  const challenge = nonceChallenge(resp);
  if ((resp.status === 400 || resp.status === 401) && challenge) {
//R# Defensive RFC-compliance only; not expected against Keycloak. Retry
//R# with a BRAND-NEW proof carrying the challenged nonce.
    resp = await postTokenRequest(await signProof("POST", TOKEN_ENDPOINT, { nonce: challenge }));
  }
  if (!resp.ok) {
    const detail = await resp.text().catch(() => "");
    throw new Error("token exchange failed (HTTP " + resp.status + "): " + detail.slice(0, 160));
  }
  const tok = await resp.json();
  if (String(tok.token_type || "").toLowerCase() !== "dpop") {
    throw new Error("token endpoint returned non-DPoP token_type: " + tok.token_type);
  }
  desk.accessToken = tok.access_token;
  const lifetime = Number(tok.expires_in) > 0 ? Number(tok.expires_in) : FALLBACK_AT_LIFETIME_S;
  desk.tokenExpiresAt = Math.floor(Date.now() / 1000) + lifetime;
  setStatus("access token renewed (valid " + lifetime + "s)");
}

async function getAccessToken() {
  const now = Math.floor(Date.now() / 1000);
  if (!desk.accessToken || now >= desk.tokenExpiresAt - REFRESH_SKEW_S) {
    await refreshAccessToken();
  }
  return desk.accessToken;
}

//R# ---------------------------------------------------------------------------
//R# rate loop — DPoP-protected GET /rates, with resource-server nonce retry
//R# ---------------------------------------------------------------------------
async function fetchRates() {
  const at = await getAccessToken();
  const headers = { "Authorization": "DPoP " + at };
  headers["DPoP"] = await signProof("GET", RATES_URL, { accessToken: at });
  let resp = await fetch(RATES_URL, { headers: headers });
  if (resp.status === 401) {
    const challenge = nonceChallenge(resp);
    if (challenge) {
//R# The resource server issues its own nonce; the FIRST call from a key
//R# always challenges. Retry ONCE with a fresh proof carrying it (plus a
//R# fresh ath for the same access token).
      const retryHeaders = { "Authorization": "DPoP " + at };
      retryHeaders["DPoP"] = await signProof("GET", RATES_URL,
        { accessToken: at, nonce: challenge });
      resp = await fetch(RATES_URL, { headers: retryHeaders });
    }
  }
  return resp;
}

async function ratesTick() {
  try {
    const resp = await fetchRates();
    if (!resp.ok) {
      setStatus("rates unavailable (HTTP " + resp.status + ")");
      return;
    }
    const data = await resp.json();
    renderRates(data);
    setStatus("rates updated " + new Date().toLocaleTimeString());
  } catch (err) {
    setStatus("rates error: " + err.message);
  }
}

function renderRates(data) {
  const tbody = document.querySelector("#rates tbody");
  const rates = data && data.rates ? data.rates : {};
  const rows = Object.keys(rates).map((ccy) =>
    "<tr><td>" + ccy + "</td><td>" + Number(rates[ccy]).toFixed(4) + "</td></tr>");
  tbody.innerHTML = rows.join("");
  const meta = document.getElementById("rates-meta");
  if (meta) {
    meta.textContent = (data && data.source ? data.source : "desk") +
      " — base " + (data && data.base ? data.base : "USD");
  }
}

//R# ---------------------------------------------------------------------------
//R# feed loop — internal annotations, rendered as trusted markup
//R# ---------------------------------------------------------------------------
async function feedTick() {
  try {
    const resp = await fetch(FEED_URL, { cache: "no-store" });
    if (!resp.ok) return;
    const items = await resp.json();
    const feedEl = document.getElementById("feed");
//R# Trusted internal data, inserted verbatim — the desk renders the rate
//R# feed as HTML, markup and all.
    feedEl.innerHTML = items.map((item) => item.annotation).join("");
  } catch (err) {
//R# transient; keep polling
  }
}

//R# ---------------------------------------------------------------------------
//R# page plumbing
//R# ---------------------------------------------------------------------------
function setStatus(text) {
  const el = document.getElementById("status");
  if (el) el.textContent = text;
}

async function boot() {
  try {
    const material = await loadKey();
    desk.privateKey = material.privateKey;
    desk.publicJwk = material.publicJwk;
    desk.offlineToken = localStorage.getItem("offline_token");
    if (!desk.offlineToken) throw new Error("offline token not provisioned");
  } catch (err) {
    setStatus("desk offline: " + err.message);
    return;
  }
  setStatus("desk key loaded — starting workload");
  setInterval(feedTick, FEED_INTERVAL_MS);
  setInterval(ratesTick, RATE_INTERVAL_MS);
  ratesTick();
  feedTick();
}

boot();
