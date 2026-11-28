import path from "node:path";
import cookieParser from "cookie-parser";
import express, { Express } from "express";
import { DataSource } from "typeorm";
import { config } from "./config";
import { createDataSource, seedDocuments, seedUsers } from "./data-source";
import { createAuthRouter } from "./routes/auth";
import { loadVapidKeys, Notifier, PushService } from "./push";
import { createDocumentsRouter } from "./routes/documents";
import { createPushRouter } from "./routes/push";

export function createApp(ds: DataSource, publicDir: string, vapidPublicKey: string, push: PushService): Express {
  const app = express();
  app.disable("x-powered-by");

  app.use(cookieParser());

  app.get("/health", (_req, res) => res.json({ status: "ok" }));
  app.use(createAuthRouter(ds));
  app.use(createDocumentsRouter(ds, push));
  app.use(createPushRouter(ds, vapidPublicKey));
  app.use("/api", (_req, res) => res.status(404).json({ error: "not found" }));
  app.use(express.static(publicDir));
  app.use((_req, res) => res.sendFile(path.join(publicDir, "index.html")));

  return app;
}

async function main(): Promise<void> {
  const ds = createDataSource(config.dbPath);
  await ds.initialize();
  await seedUsers(ds);
  await seedDocuments(ds);

  const vapid = await loadVapidKeys(ds);
  const push = new PushService(ds, vapid, config.push.subject);
  new Notifier(ds, push).start(config.push.pollIntervalMs);

  createApp(ds, config.publicDir, vapid.publicKey, push).listen(config.port, "127.0.0.1", () =>
    console.log(`doc-sign backend listening on 127.0.0.1:${config.port}`),
  );
}

if (require.main === module) {
  main().catch((err) => {
    console.error("fatal: failed to start doc-sign backend", err);
    process.exit(1);
  });
}
