// Palora service worker: shows companion messages as push notifications, even when the app is closed.
self.addEventListener("push", (event) => {
  let data = {};
  try { data = event.data ? event.data.json() : {}; } catch { data = { title: "Palora", body: event.data && event.data.text() }; }
  event.waitUntil(self.registration.showNotification(data.title || "Palora", {
    body: data.body || "", icon: "/favicon.ico", badge: "/favicon.ico", data: { url: data.url || "/dashboard" },
  }));
});
self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const url = event.notification.data && event.notification.data.url;
  event.waitUntil(clients.matchAll({ type: "window", includeUncontrolled: true }).then((list) => {
    for (const c of list) if ("focus" in c) { c.navigate(url); return c.focus(); }
    return clients.openWindow(url);
  }));
});
