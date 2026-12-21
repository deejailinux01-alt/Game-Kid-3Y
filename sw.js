/* สวนสนุกเด็กน้อย / Kids Fun Garden — Service Worker: เล่นออฟไลน์ได้หลังเปิดครั้งแรก */
const CACHE = 'kids-edu-v5';
const ASSETS = [
  './',
  './index.html',
  './manifest.json',
  './icons/icon-192.png',
  './icons/icon-512.png',
  './icons/icon-maskable-512.png'
];

self.addEventListener('install', (e) => {
  e.waitUntil(
    caches.open(CACHE).then((c) => c.addAll(ASSETS)).then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', (e) => {
  e.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', (e) => {
  if (e.request.method !== 'GET') return;
  let url;
  try { url = new URL(e.request.url); } catch (err) { return; }
  // คำขอเสียงพูดต้องวิ่งไปเซิร์ฟเวอร์ในเครื่องทุกครั้ง ไม่ cache
  if (url.pathname === '/say' || url.pathname === '/tts' || url.pathname === '/tts-status') return;
  if (url.origin !== self.location.origin) return;

  // หน้าเว็บ (HTML): ใช้ network-first เพื่อให้ได้โค้ด/เกมเวอร์ชันล่าสุดทันที แล้ว fallback เป็น cache เมื่อออฟไลน์
  const isPage = e.request.mode === 'navigate' || url.pathname === '/' || url.pathname.endsWith('/index.html');
  if (isPage) {
    e.respondWith(
      fetch(e.request)
        .then((res) => {
          if (res && res.status === 200) {
            const copy = res.clone();
            caches.open(CACHE).then((c) => c.put('./index.html', copy)).catch(() => {});
          }
          return res;
        })
        .catch(() => caches.match('./index.html').then((r) => r || caches.match('./')))
    );
    return;
  }

  // ไฟล์อื่น ๆ: cache-first + อัปเดตเบื้องหลัง
  e.respondWith(
    caches.match(e.request, { ignoreSearch: true }).then((cached) => {
      const network = fetch(e.request)
        .then((res) => {
          if (res && res.status === 200) {
            const copy = res.clone();
            caches.open(CACHE).then((c) => c.put(e.request, copy)).catch(() => {});
          }
          return res;
        })
        .catch(() => cached);
      return cached || network;
    })
  );
});
