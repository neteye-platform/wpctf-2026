import { readFileSync } from "node:fs";
import http from "node:http";
import https from "node:https";
import path from "node:path";
import express, { Express } from "express";
import { DataSource } from "typeorm";
import { createDataSource } from "./data-source";
import { EmployeeDirectory } from "./directory";
import { createEmployeesRouter } from "./routes/employees";

/** Wires up the Express app from an already-initialized DataSource + static
 * assets dir. Kept separate from `main()` so tests can inject an in-memory
 * DataSource without touching the filesystem or environment. */
export function createApp(directory: EmployeeDirectory, publicDir: string): Express {
  const app = express();

  app.get("/health", (_req, res) => res.status(200).json({ status: "ok" }));
  app.use(createEmployeesRouter(directory));
  app.use(express.static(publicDir));
  // SPA fallback for the Vue router. Deliberately a path-less `use()`
  // rather than `app.get("*", ...)`: Express 5's path-to-regexp no longer
  // accepts a bare "*" wildcard, and an unanchored middleware is the most
  // version-portable way to express "anything not matched above".
  app.use((_req, res) => res.sendFile(path.join(publicDir, "index.html")));

  return app;
}

export interface TlsFiles {
  cert: string;
  key: string;
}

/** HTTPS server when certificate files are given, plain HTTP otherwise
 * (local dev and the self-contained tests). */
export function createHttpServer(app: Express, tls?: TlsFiles): http.Server {
  return tls
    ? https.createServer({ cert: readFileSync(tls.cert), key: readFileSync(tls.key) }, app)
    : http.createServer(app);
}

async function main(): Promise<void> {
  const port = Number(process.env.PORT ?? 9000);
  const dbPath =
    process.env.DB_PATH ?? path.join(__dirname, "..", "data", "directory.db");
  const publicDir =
    process.env.PUBLIC_DIR ?? path.join(__dirname, "..", "public");

  const dataSource: DataSource = createDataSource(dbPath);
  await dataSource.initialize();

  const directory = new EmployeeDirectory(dataSource);
  const app = createApp(directory, publicDir);

  const { TLS_CERT, TLS_KEY } = process.env;
  const tls = TLS_CERT && TLS_KEY ? { cert: TLS_CERT, key: TLS_KEY } : undefined;
  const server = createHttpServer(app, tls);
  const scheme = tls ? "https" : "http";
  server.listen(port, () => {
    console.log(`employee-directory listening on ${scheme}://:${port} (db: ${dbPath})`);
  });
}

if (require.main === module) {
  main().catch((err) => {
    console.error("fatal: failed to start employee-directory", err);
    process.exit(1);
  });
}
