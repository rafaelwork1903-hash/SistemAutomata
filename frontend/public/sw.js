/* SistemAutomata Service Worker — Web Push (VAPID) handler */

self.addEventListener("push", (event) => {
  if (!event.data) return;
  const payload = event.data.json();
  const title = payload.title || "SistemAutomata";
  const options = {
    body: payload.body || "",
    data: { url: payload.url || "/notifications" },
    tag: payload.tag || "sistemautomata-notification",
    renotify: true,
  };
  event.waitUntil(self.registration.showNotification(title, options));
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const targetUrl = event.notification.data?.url || "/dashboard";
  event.waitUntil(clients.openWindow(targetUrl));
});
