import { api } from "./api";

const b64ToUint8 = (b64: string) => {
  const s = atob((b64 + "=".repeat((4 - (b64.length % 4)) % 4)).replace(/-/g, "+").replace(/_/g, "/"));
  return Uint8Array.from(s, (c) => c.charCodeAt(0));
};

export const pushSupported = () => "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;

/** Subscribe this browser to Web Push. Throws a user-readable error on failure. */
export async function enablePush() {
  if (!pushSupported()) throw new Error("This browser doesn't support push notifications");
  const { key } = await api.pushKey();
  if (!key) throw new Error("Push notifications aren't configured on the server yet");
  if ((await Notification.requestPermission()) !== "granted") throw new Error("Notifications are blocked in your browser settings");
  const reg = await navigator.serviceWorker.register("/sw.js");
  await navigator.serviceWorker.ready;
  // Some modes (e.g. private/incognito windows) never answer the subscribe call, so don't wait forever.
  const timeout = new Promise<never>((_, rej) => setTimeout(() => rej(new Error("Push isn't available in this browser window (private windows don't support it)")), 15000));
  const sub = (await reg.pushManager.getSubscription()) ??
    (await Promise.race([reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: b64ToUint8(key) }), timeout]));
  await api.pushSubscribe(sub.toJSON());
}

export async function disablePush() {
  if (!pushSupported()) return;
  const reg = await navigator.serviceWorker.getRegistration("/sw.js");
  const sub = await reg?.pushManager.getSubscription();
  if (sub) { await api.pushUnsubscribe(sub.toJSON()).catch(() => {}); await sub.unsubscribe(); }
}
