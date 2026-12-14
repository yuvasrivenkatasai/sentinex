// "Use my current location" on register / add-device forms
document.querySelectorAll('[data-geo], #geo').forEach(btn => {
  btn.addEventListener('click', () => {
    const scope = btn.closest('form');
    const lat = scope.querySelector('[name=latitude]'), lng = scope.querySelector('[name=longitude]');
    const msg = scope.querySelector('#geomsg, .geomsg');
    if (!navigator.geolocation) { if (msg) msg.textContent = 'Geolocation not supported by this browser.'; return; }
    if (msg) msg.textContent = ' Locating…';
    navigator.geolocation.getCurrentPosition(p => {
      lat.value = p.coords.latitude.toFixed(6); lng.value = p.coords.longitude.toFixed(6);
      if (msg) msg.textContent = ' Location filled in.';
    }, e => { if (msg) msg.textContent = ' Could not get location (' + e.message + '). Enter it manually.'; });
  });
});
// image lightbox for history snapshots
document.querySelectorAll('img[data-zoom]').forEach(img => img.addEventListener('click', () => {
  const lb = document.getElementById('lightbox'); if (!lb) return;
  lb.querySelector('img').src = img.src; lb.classList.add('on');
}));
const lbEl = document.getElementById('lightbox');
if (lbEl) lbEl.addEventListener('click', () => lbEl.classList.remove('on'));
