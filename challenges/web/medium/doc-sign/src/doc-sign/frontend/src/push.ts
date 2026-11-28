import { UnauthorizedError } from "./api";

export const pushSupported = (): boolean =>
  "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;

async function check(res: Response, what: string): Promise<Response> {
  if (res.status === 401) throw new UnauthorizedError("session expired");
  if (!res.ok) {
    const body = (await res.json().catch(() => ({}))) as { error?: string };
    throw new Error(body.error ?? `${what}: ${res.status}`);
  }
  return res;
}

class ServiceWorkerUnavailableError extends Error {}

const registration = async (): Promise<ServiceWorkerRegistration> => {
  try {
    return await navigator.serviceWorker.register("/sw.js");
  } catch {
    throw new ServiceWorkerUnavailableError("notifications unavailable");
  }
};

export async function isSubscribed(): Promise<boolean> {
  try {
    const reg = await registration();
    return (await reg.pushManager.getSubscription()) !== null;
  } catch (e) {
    if (e instanceof ServiceWorkerUnavailableError) return false;
    throw e;
  }
}

export async function subscribe(): Promise<void> {
  let reg: ServiceWorkerRegistration;
  try {
    reg = await registration();
  } catch (e) {
    if (e instanceof ServiceWorkerUnavailableError) return;
    throw e;
  }

  if ((await Notification.requestPermission()) !== "granted")
    throw new Error("notification permission denied");

  const { publicKey } = (await (await check(await fetch("/public-key"), "public key")).json()) as {
    publicKey: string;
  };
  const sub =
    (await reg.pushManager.getSubscription()) ??
    (await reg.pushManager.subscribe({
      userVisibleOnly: true,
      applicationServerKey: publicKey,
    }));
  await check(
    await fetch("/subscriptions", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(sub.toJSON()),
    }),
    "subscribe failed",
  );
}

export async function unsubscribe(): Promise<void> {
  let reg: ServiceWorkerRegistration;
  try {
    reg = await registration();
  } catch (e) {
    if (e instanceof ServiceWorkerUnavailableError) return;
    throw e;
  }
  const sub = await reg.pushManager.getSubscription();
  if (!sub) return;
  const res = await fetch("/subscriptions", {
    method: "DELETE",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ endpoint: sub.endpoint }),
  });
  if (res.status !== 404) await check(res, "unsubscribe failed");
  await sub.unsubscribe();
}
