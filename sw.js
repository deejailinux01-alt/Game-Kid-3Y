/* สวนสนุกเด็กน้อย / Kids Fun Garden — Service Worker: เล่นออฟไลน์ได้หลังเปิดครั้งแรก */
const CACHE = 'kids-edu-v7';
const ASSETS = [
  './',
  './index.html',
  './manifest.json',
  './icons/icon-192.png',
  './icons/icon-512.png',
  './icons/icon-maskable-512.png',
  /* เสียงเครื่องดนตรีจริง (โหลดไว้ล่วงหน้าเพื่อเล่นออฟไลน์) */
  './sounds/accordion_C4.mp3',
  './sounds/accordion_C5.mp3',
  './sounds/accordion_E4.mp3',
  './sounds/accordion_G4.mp3',
  './sounds/banjo_B4.mp3',
  './sounds/banjo_D5.mp3',
  './sounds/banjo_G4.mp3',
  './sounds/banjo_G5.mp3',
  './sounds/bell_C4.mp3',
  './sounds/bell_E4.mp3',
  './sounds/ching.mp3',
  './sounds/drum_C3.mp3',
  './sounds/drum_C4.mp3',
  './sounds/flute_C5.mp3',
  './sounds/flute_C6.mp3',
  './sounds/flute_E5.mp3',
  './sounds/flute_G5.mp3',
  './sounds/gong_C2.mp3',
  './sounds/gong_C3.mp3',
  './sounds/guitar_C4.mp3',
  './sounds/guitar_C5.mp3',
  './sounds/guitar_E4.mp3',
  './sounds/guitar_G4.mp3',
  './sounds/harp_C4.mp3',
  './sounds/harp_C5.mp3',
  './sounds/harp_E4.mp3',
  './sounds/harp_E5.mp3',
  './sounds/harp_G4.mp3',
  './sounds/horn_C4.mp3',
  './sounds/horn_E4.mp3',
  './sounds/horn_G4.mp3',
  './sounds/khim_C5.mp3',
  './sounds/khim_C6.mp3',
  './sounds/khim_E5.mp3',
  './sounds/khim_G5.mp3',
  './sounds/maracas.mp3',
  './sounds/piano_C4.mp3',
  './sounds/piano_C5.mp3',
  './sounds/piano_E4.mp3',
  './sounds/piano_G4.mp3',
  './sounds/ranat_A5.mp3',
  './sounds/ranat_C5.mp3',
  './sounds/ranat_C6.mp3',
  './sounds/ranat_D5.mp3',
  './sounds/ranat_E5.mp3',
  './sounds/ranat_G5.mp3',
  './sounds/saw_A4.mp3',
  './sounds/saw_C5.mp3',
  './sounds/saxophone_C4.mp3',
  './sounds/saxophone_C5.mp3',
  './sounds/saxophone_E4.mp3',
  './sounds/saxophone_G4.mp3',
  './sounds/trombone_D3.mp3',
  './sounds/trombone_E3.mp3',
  './sounds/trombone_F3.mp3',
  './sounds/trumpet_C4.mp3',
  './sounds/trumpet_C5.mp3',
  './sounds/trumpet_E4.mp3',
  './sounds/trumpet_G4.mp3',
  './sounds/violin_A4.mp3',
  './sounds/violin_C5.mp3',
  './sounds/windchime_C6.mp3',
  './sounds/windchime_C7.mp3',
  './sounds/windchime_D6.mp3',
  './sounds/windchime_E6.mp3',
  './sounds/windchime_G6.mp3'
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
