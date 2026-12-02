/* Service worker minimal : rend SIGF installable. Aucun cache, aucune donnée stockée hors ligne. */
self.addEventListener("install", function () { self.skipWaiting(); });
self.addEventListener("activate", function (e) { e.waitUntil(self.clients.claim()); });
self.addEventListener("fetch", function () { /* le navigateur gère la requête normalement */ });
