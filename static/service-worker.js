
const CACHE_NAME = "it-dost-v2";

const STATIC_FILES = [
    "/",
    "/static/css/style.css",
    "/static/js/script.js",
    "/static/offline.html",
    "/static/images/icon-192.png",
    "/static/images/icon-512.png"
];

// Install Service Worker
self.addEventListener("install", event => {
    event.waitUntil(
        caches.open(CACHE_NAME)
            .then(cache => cache.addAll(STATIC_FILES))
            .then(() => self.skipWaiting())
    );
});

// Activate Service Worker
self.addEventListener("activate", event => {
    event.waitUntil(
        caches.keys().then(cacheNames => {
            return Promise.all(
                cacheNames
                    .filter(name => name !== CACHE_NAME)
                    .map(name => caches.delete(name))
            );
        }).then(() => self.clients.claim())
    );
});

// Handle Requests
self.addEventListener("fetch", event => {
    const request = event.request;
    const url = new URL(request.url);

    // Only handle same-origin GET requests
    if (
        request.method !== "GET" ||
        url.origin !== self.location.origin
    ) {
        return;
    }

    // Static files: Cache First
    if (url.pathname.startsWith("/static/")) {
        event.respondWith(
            caches.match(request).then(cachedResponse => {
                if (cachedResponse) {
                    return cachedResponse;
                }

                return fetch(request).then(response => {
                    if (response.ok) {
                        const copy = response.clone();

                        caches.open(CACHE_NAME).then(cache => {
                            cache.put(request, copy);
                        });
                    }

                    return response;
                });
            })
        );

        return;
    }

    // Pages: Network First
    if (request.mode === "navigate") {
        event.respondWith(
            fetch(request).then(response => {
                if (response.ok) {
                    const copy = response.clone();

                    caches.open(CACHE_NAME).then(cache => {
                        cache.put(request, copy);
                    });
                }

                return response;
            }).catch(async () => {
                const cachedPage = await caches.match(request);

                if (cachedPage) {
                    return cachedPage;
                }

                return caches.match("/static/offline.html");
            })
        );
    }
});
