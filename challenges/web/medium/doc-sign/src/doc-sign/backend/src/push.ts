import webpush from "web-push";
import { DataSource } from "typeorm";
import { Document } from "./entities/document";
import { PushSubscription } from "./entities/push-subscription";
import { Setting } from "./entities/setting";

export interface VapidKeys {
  publicKey: string;
  privateKey: string;
}

const VAPID_SETTING = "vapid_keys";

export async function loadVapidKeys(ds: DataSource): Promise<VapidKeys> {
  const repo = ds.getRepository(Setting);
  const stored = await repo.findOneBy({ key: VAPID_SETTING });
  if (stored) return JSON.parse(stored.value) as VapidKeys;

  const keys = webpush.generateVAPIDKeys();
  await repo.save({ key: VAPID_SETTING, value: JSON.stringify(keys) });
  return keys;
}

export interface PushFailure {
  endpoint: string;
  statusCode: number | null;
  message: string;
  body: string | null;
}

export class PushService {
  constructor(
    private readonly ds: DataSource,
    private readonly vapid: VapidKeys,
    private readonly subject: string,
  ) {}

  async sendToUser(
    userSub: string,
    payload: object,
  ): Promise<{ sent: number; failures: PushFailure[] }> {
    const subs = this.ds.getRepository(PushSubscription);
    const message = JSON.stringify(payload);
    let sent = 0;
    const failures: PushFailure[] = [];

    for (const sub of await subs.findBy({ userSub })) {
      try {
        await webpush.sendNotification(
          { endpoint: sub.endpoint, keys: { p256dh: sub.p256dh, auth: sub.auth } },
          message,
          { vapidDetails: { subject: this.subject, ...this.vapid }, TTL: 3600, timeout: 10_000 },
        );
        sent++;
      } catch (err) {
        const e = err as { statusCode?: number; body?: string; message?: string };
        if (e.statusCode === 404 || e.statusCode === 410) await subs.delete({ id: sub.id });
        failures.push({
          endpoint: sub.endpoint,
          statusCode: e.statusCode ?? null,
          message: e.message ?? String(err),
          body: typeof e.body === "string" ? e.body.slice(0, 1024) : null,
        });
      }
    }
    return { sent, failures };
  }
}

export class Notifier {
  private running = false;

  constructor(
    private readonly ds: DataSource,
    private readonly push: PushService,
  ) {}

  start(intervalMs: number): void {
    const tick = () => {
      if (this.running) return;
      this.running = true;
      this.flush()
        .catch((err) => console.error("notifier: flush failed", err))
        .finally(() => (this.running = false));
    };
    setInterval(tick, intervalMs).unref();
  }

  async flush(): Promise<void> {
    const docs = this.ds.getRepository(Document);
    const pending = await docs.find({ where: { signed: true, notified: false }, take: 50 });
    for (const doc of pending) {
      const { failures } = await this.push.sendToUser(doc.uploadedBy, {
        title: "Document signed",
        body: `${doc.filename} has been signed.`,
        documentId: doc.id,
      });
      for (const f of failures) console.error(`notifier: push failed (${f.statusCode ?? "-"}): ${f.message}`);
      await docs.update({ id: doc.id }, { notified: true });
    }
  }
}
