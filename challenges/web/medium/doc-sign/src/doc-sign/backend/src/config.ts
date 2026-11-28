import path from "node:path";

export const config = {
  port: Number(process.env.PORT ?? 9200),
  secureCookies: process.env.COOKIE_SECURE === "1",
  dbPath: process.env.DB_PATH ?? path.join(__dirname, "..", "data", "app.db"),
  publicDir: process.env.PUBLIC_DIR ?? path.join(__dirname, "..", "public"),
  oauth: {
    clientId: process.env.OAUTH_CLIENT_ID ?? "doc-sign",
    clientSecret: process.env.OAUTH_CLIENT_SECRET ?? "doc-sign-dev-secret",
    authorizeUrl: "/idp/authorize",
    issuer: process.env.IDP_ISSUER ?? "/idp",
    tokenUrl: `${process.env.IDP_INTERNAL_URL ?? "http://127.0.0.1:9100"}/token`,
    userinfoUrl: `${process.env.IDP_INTERNAL_URL ?? "http://127.0.0.1:9100"}/userinfo`,
    redirectUri: "/api/auth/callback",
  },
  push: {
    subject: process.env.VAPID_SUBJECT ?? "mailto:admin@acme.example",
    pollIntervalMs: Number(process.env.NOTIFY_INTERVAL_MS ?? 5000),
  },
  sessionTtlMs: 8 * 3600 * 1000,
};
