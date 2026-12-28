{% load static %}self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));
self.addEventListener("push", (e) => {
  let d = {};
  try { d = e.data.json(); } catch {}
  e.waitUntil(self.registration.showNotification(d.title || "{{ APP_NAME|escapejs }}", {
    body: d.body || "", icon: "{% static 'img/icon-192.png' %}", badge: "{% static 'img/icon-192.png' %}",
    data: { url: d.url || "/home/" }, vibrate: [80, 60, 80],
  }));
});
self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  const url = new URL(e.notification.data.url, self.location.origin);
  if (url.origin !== self.location.origin) return;
  e.waitUntil(self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((all) => {
    for (const c of all) if (new URL(c.url).pathname === url.pathname) return c.focus();
    return self.clients.openWindow(url.href);
  }));
});
