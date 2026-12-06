self.addEventListener('install', (event) => {
  self.skipWaiting();
});

self.addEventListener('fetch', (event) => {
  // Laat alle verzoeken standaard via het netwerk lopen
});
