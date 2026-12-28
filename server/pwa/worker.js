/* No Cache Storage, IndexedDB, localStorage, offline queues or notifications.
   Only use the network for navigation; a failed connection returns this fixed,
   non-personal HTML. All other requests bypass the service worker. */
const OFFLINE = '<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>ВКадре - нет соединения</title></head><body><main><h1>Нет соединения с ВКадре</h1><p>Для безопасной работы с аккаунтом и съемками нужен доступ к серверу. Личные данные не сохраняются для автономного просмотра.</p><p>Подключись к сети или запусти локальный тестовый сервер и открой ВКадре заново.</p><p><a href="/">Попробовать снова</a></p></main></body></html>';
self.addEventListener("install",event=>event.waitUntil(self.skipWaiting()));
self.addEventListener("activate",event=>event.waitUntil(self.clients.claim()));
self.addEventListener("fetch",event=>{
  const request=event.request;
  if(request.method!=="GET" || request.mode!=="navigate" || request.destination!=="document")return;
  const url=new URL(request.url);
  if(url.origin!==self.location.origin || url.pathname.startsWith("/demo/") || url.pathname.startsWith("/pwa/") || url.pathname.startsWith("/portfolio/images/"))return;
  // Do not turn a 403/404 or any other valid server response into an offline page.
  event.respondWith(fetch(request,{cache:"no-store"}).catch(()=>new Response(OFFLINE,{
    status:503,
    headers:{"Content-Type":"text/html; charset=utf-8","Cache-Control":"no-store","X-Content-Type-Options":"nosniff","Content-Security-Policy":"default-src 'none'; form-action 'none'; base-uri 'none'; frame-ancestors 'none'"}
  })));
});
