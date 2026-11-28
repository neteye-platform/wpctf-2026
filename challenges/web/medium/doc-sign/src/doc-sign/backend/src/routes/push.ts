import express, { Router } from "express";
import { DataSource } from "typeorm";
import { PushSubscription } from "../entities/push-subscription";
import { User } from "../entities/user";
import { requirePermission } from "./auth";

const MAX_SUBSCRIPTIONS_PER_USER = 10;

function isKey(v: unknown, bytes: number): v is string {
  return (
    typeof v === "string" &&
    /^[A-Za-z0-9_-]+$/.test(v) &&
    Buffer.from(v, "base64url").length === bytes
  );
}

function isEndpoint(v: unknown): v is string {
  if (typeof v !== "string" || v.length > 2048) return false;
  try {
    const u = new URL(v);
    return u.protocol === "https:";
  } catch {
    return false;
  }
}

export function createPushRouter(ds: DataSource, vapidPublicKey: string): Router {
  const router = Router();
  const repo = ds.getRepository(PushSubscription);
  const guard = requirePermission(ds, "subscribe");
  const json = express.json({ limit: "10kb" });

  router.get("/public-key", guard, (_req, res) => {
    res.json({ publicKey: vapidPublicKey });
  });

  router.post("/subscriptions", guard, json, async (req, res) => {
    const { endpoint, keys } = (req.body ?? {}) as {
      endpoint?: unknown;
      keys?: { p256dh?: unknown; auth?: unknown };
    };
    if (!isEndpoint(endpoint)) return void res.status(400).json({ error: "invalid endpoint" });
    if (!isKey(keys?.p256dh, 65) || !isKey(keys?.auth, 16))
      return void res.status(400).json({ error: "invalid keys" });

    const user = res.locals.user as User;
    const existing = await repo.findOneBy({ endpoint });
    if (!existing && (await repo.countBy({ userSub: user.sub })) >= MAX_SUBSCRIPTIONS_PER_USER)
      return void res.status(429).json({ error: "too many subscriptions" });

    await repo.save({
      ...existing,
      userSub: user.sub,
      endpoint,
      p256dh: keys.p256dh,
      auth: keys.auth,
      createdAt: existing?.createdAt ?? new Date().toISOString(),
    });
    res.status(existing ? 200 : 201).json({ ok: true });
  });

  router.delete("/subscriptions", guard, json, async (req, res) => {
    const endpoint = (req.body as { endpoint?: unknown } | undefined)?.endpoint;
    if (typeof endpoint !== "string") return void res.status(400).json({ error: "endpoint is required" });

    const user = res.locals.user as User;
    const result = await repo.delete({ endpoint, userSub: user.sub });
    if (result.affected === 0) return void res.status(404).json({ error: "subscription not found" });
    res.status(204).end();
  });

  return router;
}
