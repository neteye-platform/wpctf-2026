import crypto from "node:crypto";
import express, { Express, Request, Response } from "express";
import { findUser, verifyLogin } from "./users";

const CODE_TTL_MS = 60_000;
const TOKEN_TTL_S = 3600;

export interface IdpConfig {
  clientId: string;
  clientSecret: string;
  redirectUris: string[];
  issuer: string;
}

const b64url = (b: Buffer): string => b.toString("base64url");

interface PublicJwk {
  kty: "RSA";
  n: string;
  e: string;
  kid: string;
  use: "sig";
  alg: "RS256";
}

interface SigningKey {
  kid: string;
  privateKey: crypto.KeyObject;
  jwk: PublicJwk;
}

function generateSigningKey(): SigningKey {
  const { privateKey, publicKey } = crypto.generateKeyPairSync("rsa", {
    modulusLength: 2048,
  });
  const kid = crypto.randomBytes(8).toString("hex");
  const { n, e } = publicKey.export({ format: "jwk" }) as { n: string; e: string };
  return {
    kid,
    privateKey,
    jwk: { kty: "RSA", n, e, kid, use: "sig", alg: "RS256" },
  };
}

interface IdTokenClaims {
  iss: string;
  sub: string;
  aud: string;
  name: string;
  email: string;
  role: string;
  iat: number;
  exp: number;
}

function signIdToken(key: SigningKey, claims: IdTokenClaims): string {
  const header = b64url(Buffer.from(JSON.stringify({ alg: "RS256", typ: "JWT", kid: key.kid })));
  const body = b64url(Buffer.from(JSON.stringify(claims)));
  const signingInput = `${header}.${body}`;
  const signature = b64url(crypto.sign("RSA-SHA256", Buffer.from(signingInput), key.privateKey));
  return `${signingInput}.${signature}`;
}

interface AuthRequest {
  client_id: string;
  redirect_uri: string;
  state: string;
  code_challenge: string;
}

interface CodeGrant {
  sub: string;
  redirectUri: string;
  codeChallenge: string;
  expires: number;
}

const escapeHtml = (s: string): string =>
  s.replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);

const str = (v: unknown): string => (typeof v === "string" ? v : "");

function safeEqual(a: string, b: string): boolean {
  const ha = crypto.createHash("sha256").update(a).digest();
  const hb = crypto.createHash("sha256").update(b).digest();
  return crypto.timingSafeEqual(ha, hb);
}

function page(title: string, body: string): string {
  return `<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>${escapeHtml(title)}</title>
<style>
body{font-family:system-ui,sans-serif;background:#f3f4f6;display:grid;place-items:center;min-height:100vh;margin:0}
main{background:#fff;padding:2rem;border-radius:8px;box-shadow:0 1px 6px #0002;width:min(22rem,90vw)}
h1{font-size:1.25rem;margin:0 0 1rem}label{display:block;margin:.75rem 0 .25rem;font-size:.9rem}
input{width:100%;padding:.5rem;box-sizing:border-box;border:1px solid #ccc;border-radius:4px}
button{margin-top:1.25rem;width:100%;padding:.6rem;border:0;border-radius:4px;background:#2563eb;color:#fff;font-size:1rem;cursor:pointer}
.err{color:#b91c1c;font-size:.9rem}
</style></head><body><main>${body}</main></body></html>`;
}

export function createApp(config: IdpConfig): Express {
  const app = express();
  app.disable("x-powered-by");
  app.use(express.urlencoded({ extended: false }));

  const codes = new Map<string, CodeGrant>();
  const tokens = new Map<string, { sub: string; expires: number }>();
  const signingKey = generateSigningKey();

  setInterval(() => {
    const now = Date.now();
    for (const [k, v] of codes) if (v.expires < now) codes.delete(k);
    for (const [k, v] of tokens) if (v.expires < now) tokens.delete(k);
  }, 30_000).unref();

  function parseAuthRequest(src: Record<string, unknown>): AuthRequest | string {
    const req = {
      client_id: str(src.client_id),
      redirect_uri: str(src.redirect_uri),
      state: str(src.state),
      code_challenge: str(src.code_challenge),
    };
    if (req.client_id !== config.clientId) return "unknown client_id";
    if (!config.redirectUris.includes(req.redirect_uri)) return "redirect_uri not registered";
    if (str(src.response_type) !== "code") return "unsupported response_type";
    if (str(src.code_challenge_method) !== "S256" || !req.code_challenge)
      return "PKCE (S256) is required";
    if (!req.state) return "state is required";
    return req;
  }

  function loginPage(res: Response, r: AuthRequest, error?: string): void {
    const hidden = Object.entries({
      ...r,
      response_type: "code",
      code_challenge_method: "S256",
    })
      .map(([k, v]) => `<input type="hidden" name="${k}" value="${escapeHtml(v)}">`)
      .join("");
    res.status(error ? 401 : 200).type("html").send(
      page(
        "Sign in",
        `<h1>Federal Organization — Sign in</h1>
<p>to continue to <b>doc-sign</b></p>
${error ? `<p class="err">${escapeHtml(error)}</p>` : ""}
<form method="post" action="authorize">${hidden}
<label for="u">Username</label><input id="u" name="username" autocomplete="username" required autofocus>
<label for="p">Password</label><input id="p" name="password" type="password" autocomplete="current-password" required>
<button type="submit">Sign in</button></form>`,
      ),
    );
  }

  app.get("/authorize", (req: Request, res: Response) => {
    const r = parseAuthRequest(req.query);
    if (typeof r === "string") {
      res.status(400).type("html").send(page("Error", `<h1>Bad request</h1><p>${escapeHtml(r)}</p>`));
      return;
    }
    loginPage(res, r);
  });

  app.post("/authorize", (req: Request, res: Response) => {
    const r = parseAuthRequest(req.body ?? {});
    if (typeof r === "string") {
      res.status(400).type("html").send(page("Error", `<h1>Bad request</h1><p>${escapeHtml(r)}</p>`));
      return;
    }
    const user = verifyLogin(str(req.body.username), str(req.body.password));
    if (!user) {
      loginPage(res, r, "Invalid username or password.");
      return;
    }
    const code = crypto.randomBytes(32).toString("base64url");
    codes.set(code, {
      sub: user.sub,
      redirectUri: r.redirect_uri,
      codeChallenge: r.code_challenge,
      expires: Date.now() + CODE_TTL_MS,
    });
    const query = new URLSearchParams({ code, state: r.state });
    res.redirect(303, `${r.redirect_uri}?${query}`);
  });

  function tokenError(res: Response, error: string, status = 400): void {
    res.status(status).set("Cache-Control", "no-store").json({ error });
  }

  app.post("/token", (req: Request, res: Response) => {
    let clientId = str(req.body?.client_id);
    let clientSecret = str(req.body?.client_secret);
    const basic = /^Basic (.+)$/i.exec(req.get("authorization") ?? "");
    if (basic) {
      const decoded = Buffer.from(basic[1], "base64").toString();
      const i = decoded.indexOf(":");
      if (i >= 0) {
        clientId = decodeURIComponent(decoded.slice(0, i));
        clientSecret = decodeURIComponent(decoded.slice(i + 1));
      }
    }
    if (clientId !== config.clientId || !safeEqual(clientSecret, config.clientSecret))
      return tokenError(res, "invalid_client", 401);
    if (str(req.body?.grant_type) !== "authorization_code")
      return tokenError(res, "unsupported_grant_type");

    const code = str(req.body?.code);
    const grant = codes.get(code);
    codes.delete(code);
    if (!grant || grant.expires < Date.now()) return tokenError(res, "invalid_grant");
    if (grant.redirectUri !== str(req.body?.redirect_uri)) return tokenError(res, "invalid_grant");

    const verifier = str(req.body?.code_verifier);
    const challenge = crypto.createHash("sha256").update(verifier).digest("base64url");
    if (!verifier || !safeEqual(challenge, grant.codeChallenge))
      return tokenError(res, "invalid_grant");

    const accessToken = crypto.randomBytes(32).toString("base64url");
    tokens.set(accessToken, { sub: grant.sub, expires: Date.now() + TOKEN_TTL_S * 1000 });

    const user = findUser(grant.sub);
    if (!user) return tokenError(res, "invalid_grant");
    const now = Math.floor(Date.now() / 1000);
    const idToken = signIdToken(signingKey, {
      iss: config.issuer,
      sub: user.sub,
      aud: config.clientId,
      name: user.name,
      email: user.email,
      role: user.role,
      iat: now,
      exp: now + TOKEN_TTL_S,
    });

    res.set("Cache-Control", "no-store").json({
      access_token: accessToken,
      id_token: idToken,
      token_type: "Bearer",
      expires_in: TOKEN_TTL_S,
    });
  });

  app.get("/userinfo", (req: Request, res: Response) => {
    const m = /^Bearer (.+)$/i.exec(req.get("authorization") ?? "");
    const t = m ? tokens.get(m[1]) : undefined;
    const user = t && t.expires > Date.now() ? findUser(t.sub) : undefined;
    if (!user) {
      res.status(401).set("WWW-Authenticate", 'Bearer error="invalid_token"').json({ error: "invalid_token" });
      return;
    }
    res.json({ sub: user.sub, name: user.name, email: user.email, role: user.role });
  });

  app.get("/jwks.json", (_req, res) => {
    res.set("Cache-Control", "no-store").json({ keys: [signingKey.jwk] });
  });

  app.get("/.well-known/openid-configuration", (_req, res) => {
    const iss = config.issuer;
    res.set("Cache-Control", "no-store").json({
      issuer: iss,
      authorization_endpoint: `${iss}/authorize`,
      token_endpoint: `${iss}/token`,
      userinfo_endpoint: `${iss}/userinfo`,
      jwks_uri: `${iss}/jwks.json`,
      response_types_supported: ["code"],
      subject_types_supported: ["public"],
      id_token_signing_alg_values_supported: ["RS256"],
      code_challenge_methods_supported: ["S256"],
      scopes_supported: ["openid", "profile", "email"],
      token_endpoint_auth_methods_supported: ["client_secret_basic", "client_secret_post"],
    });
  });

  app.get("/health", (_req, res) => res.json({ status: "ok" }));

  return app;
}

function main(): void {
  const port = Number(process.env.PORT ?? 9100);
  const app = createApp({
    clientId: process.env.OAUTH_CLIENT_ID ?? "doc-sign",
    clientSecret: process.env.OAUTH_CLIENT_SECRET ?? "doc-sign-dev-secret",
    redirectUris: ["/api/auth/callback"],
    issuer: process.env.IDP_ISSUER ?? "/idp",
  });
  app.listen(port, "127.0.0.1", () => console.log(`doc-sign idp listening on 127.0.0.1:${port}`));
}

if (require.main === module) main();
