import crypto from "node:crypto";
import express, { CookieOptions, Request, RequestHandler, Response, Router } from "express";
import { jwtVerify, SignJWT } from "jose";
import * as oauth from "oauth4webapi";
import { DataSource } from "typeorm";
import { config } from "../config";
import { Session } from "../entities/session";
import { User } from "../entities/user";
import { can, Permission } from "../roles";

export const SESSION_COOKIE = "sid";
const TX_COOKIE = "oauth_tx";
const TX_TTL_MS = 10 * 60 * 1000;
const LOGIN_COOKIE = "login_ok";
const LOGIN_TICKET_TTL = "10m";
const LOGIN_TICKET_TTL_MS = 10 * 60 * 1000;
const loginTicketKey = crypto.randomBytes(32);

const as: oauth.AuthorizationServer = {
  issuer: config.oauth.issuer,
  token_endpoint: config.oauth.tokenUrl,
};
const client: oauth.Client = { client_id: config.oauth.clientId };
const clientAuth = oauth.ClientSecretPost(config.oauth.clientSecret);

const cookieOpts = (maxAge?: number): CookieOptions => ({
  path: "/",
  httpOnly: true,
  sameSite: "lax",
  secure: config.secureCookies,
  maxAge,
});

function issueLoginTicket(): Promise<string> {
  return new SignJWT().setProtectedHeader({ alg: "HS256" }).setExpirationTime(LOGIN_TICKET_TTL).sign(loginTicketKey);
}

async function loginTicketValid(ticket: unknown): Promise<boolean> {
  if (typeof ticket !== "string") return false;
  try {
    await jwtVerify(ticket, loginTicketKey, { algorithms: ["HS256"] });
    return true;
  } catch {
    return false;
  }
}

export async function currentUser(ds: DataSource, req: Request): Promise<User | null> {
  const sid: unknown = req.cookies[SESSION_COOKIE];
  if (typeof sid !== "string" || !sid) return null;
  const session = await ds.getRepository(Session).findOneBy({ id: sid });
  if (!session) return null;
  if (session.expiresAt < Date.now()) {
    await ds.getRepository(Session).delete({ id: sid });
    return null;
  }
  return ds.getRepository(User).findOneBy({ sub: session.userSub });
}

export function requirePermission(ds: DataSource, permission: Permission): RequestHandler {
  return async (req, res, next) => {
    const user = await currentUser(ds, req);
    if (!user) return void res.status(401).json({ error: "not authenticated" });
    if (!can(user.role, permission)) return void res.status(403).json({ error: "forbidden" });
    res.locals.user = user;
    next();
  };
}

export function createAuthRouter(ds: DataSource): Router {
  const router = Router();
  const json = express.json({ limit: "10kb" });

  router.get("/api/auth/login", async (_req: Request, res: Response) => {
    const state = oauth.generateRandomState();
    const verifier = oauth.generateRandomCodeVerifier();
    res.cookie(TX_COOKIE, { state, verifier }, cookieOpts(TX_TTL_MS));

    const query = new URLSearchParams({
      response_type: "code",
      client_id: config.oauth.clientId,
      redirect_uri: config.oauth.redirectUri,
      state,
      code_challenge: await oauth.calculatePKCECodeChallenge(verifier),
      code_challenge_method: "S256",
    });
    res.redirect(302, `${config.oauth.authorizeUrl}?${query}`);
  });

  router.get("/api/auth/callback", async (req: Request, res: Response) => {
    const tx = req.cookies[TX_COOKIE] as { state?: unknown; verifier?: unknown } | undefined;
    res.clearCookie(TX_COOKIE, cookieOpts());

    let params: URLSearchParams;
    try {
      if (typeof tx?.state !== "string" || typeof tx.verifier !== "string") throw new Error("no login in progress");
      params = oauth.validateAuthResponse(as, client, new URL(req.originalUrl, "http://localhost"), tx.state);
      if (!params.get("code")) throw new Error("no code");
    } catch {
      return res.status(400).send("Invalid or expired login attempt. <a href=\"/\">Try again</a>");
    }

    try {
      const tokenRes = await oauth.authorizationCodeGrantRequest(
        as,
        client,
        clientAuth,
        params,
        config.oauth.redirectUri,
        tx.verifier,
        { [oauth.allowInsecureRequests]: true },
      );
      const { id_token } = await oauth.processAuthorizationCodeResponse(as, client, tokenRes);
      if (!id_token) throw new Error("no id_token in token response");

      res.cookie(LOGIN_COOKIE, await issueLoginTicket(), cookieOpts(LOGIN_TICKET_TTL_MS));
      return res.redirect(302, `/#id_token=${encodeURIComponent(id_token)}`);
    } catch (err) {
      console.error("oauth callback failed", err);
      return res.status(502).send("Login failed. <a href=\"/\">Try again</a>");
    }
  });

  router.post("/api/session", json, async (req: Request, res: Response) => {
    if (!(await loginTicketValid(req.cookies[LOGIN_COOKIE])))
      return void res.status(401).json({ error: "login required" });

    const email = (req.body as { email?: unknown } | undefined)?.email;
    if (typeof email !== "string" || !email) {
      return void res.status(400).json({ error: "email is required" });
    }

    const user = await ds.getRepository(User).findOneBy({ email });
    if (!user) return void res.status(404).json({ error: "unknown account" });

    const sid = crypto.randomBytes(32).toString("base64url");
    await ds.getRepository(Session).save({
      id: sid,
      userSub: user.sub,
      expiresAt: Date.now() + config.sessionTtlMs,
    });
    res.cookie(SESSION_COOKIE, sid, cookieOpts(config.sessionTtlMs));
    res.clearCookie(LOGIN_COOKIE, cookieOpts());
    return res.json({ user });
  });

  router.post("/api/auth/logout", async (req: Request, res: Response) => {
    const sid: unknown = req.cookies[SESSION_COOKIE];
    if (typeof sid === "string" && sid) await ds.getRepository(Session).delete({ id: sid });
    res.clearCookie(SESSION_COOKIE, cookieOpts());
    res.status(204).end();
  });

  router.get("/api/me", async (req: Request, res: Response) => {
    const user = await currentUser(ds, req);
    if (!user) return res.status(401).json({ error: "not authenticated" });
    return res.json({ user });
  });

  return router;
}
