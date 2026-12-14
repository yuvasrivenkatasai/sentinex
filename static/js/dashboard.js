(() => {
  const tabs = document.querySelectorAll('#tabs button');
  let current = tabs.length ? tabs[0].dataset.dev : null;
  let data = {devices: [], recent: []}, map, markers = {};

  const $ = id => document.getElementById(id);
  const ep = $('endpoint');
  if (ep) ep.textContent = `http://${location.hostname}:${location.port || 80}/api/frame/${current || '<DEVICE_NO>'}`;

  // ---- map ----
  if ($('map')) {
    map = L.map('map', {zoomControl: true}).setView([20.59, 78.96], 5);
    L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {maxZoom: 19, attribution: '© OpenStreetMap'}).addTo(map);
  }
  const icon = online => L.divIcon({className: '', iconSize: [26, 26], iconAnchor: [13, 13],
    html: `<div style="width:26px;height:26px;border-radius:50%;background:${online ? '#2ee59d' : '#ff5d5d'};border:3px solid #06120e;box-shadow:0 0 0 6px ${online ? 'rgba(46,229,157,.3)' : 'rgba(255,93,93,.3)'}"></div>`});

  function render() {
    const devs = data.devices;
    const cur = devs.find(d => d.device_no === current) || devs[0];
    // stats
    const on = devs.filter(d => d.online).length;
    $('s-online').textContent = `${on}/${devs.length}`;
    $('s-fps').textContent = devs.reduce((a, d) => a + d.fps, 0).toFixed(1);
    $('s-dogs').textContent = devs.reduce((a, d) => a + d.dogs, 0);
    $('s-monkeys').textContent = devs.reduce((a, d) => a + d.monkeys, 0);
    // device states
    devs.forEach(d => {
      document.querySelectorAll(`[data-state="${d.device_no}"]`).forEach(p => {
        p.className = 'pill ' + (d.online ? 'on' : 'off'); p.innerHTML = `<i></i>${d.online ? 'ONLINE' : 'OFFLINE'}`;
      });
    });
    if (cur) {
      const st = $('p-state'); st.className = 'pill ' + (cur.online ? 'on' : 'off'); st.innerHTML = `<i></i>${cur.online ? 'LIVE' : 'OFFLINE'}`;
      $('p-fps').textContent = cur.fps + ' FPS';
      const bar = $('alertbar'), top = cur.live[0];
      if (top) { bar.className = 'alertbar ' + top.species; $('alerttext').textContent = `${top.species.toUpperCase()} DETECTED · ${Math.round(top.conf * 100)}% · BUZZER ACTIVE`; }
      else bar.className = 'alertbar';
      $('coords').textContent = `${cur.label} · ${cur.lat.toFixed(5)}, ${cur.lng.toFixed(5)}`;
    }
    // map markers
    if (map) devs.forEach(d => {
      if (!markers[d.device_no]) {
        markers[d.device_no] = L.marker([d.lat, d.lng], {icon: icon(d.online)}).addTo(map);
        if (d.device_no === current) map.setView([d.lat, d.lng], 16);
      }
      markers[d.device_no].setIcon(icon(d.online))
        .bindPopup(`<b>${d.label}</b><br>${d.device_no}<br>${d.online ? 'Online' : 'Offline'}<br>${d.lat.toFixed(5)}, ${d.lng.toFixed(5)}`);
    });
    // recent
    const box = $('recent');
    box.innerHTML = data.recent.length ? data.recent.map(r => `
      <div class="item"><img src="/static/snapshots/${r.image}" alt="">
        <div style="flex:1"><div class="sp ${r.species}">${r.species === 'dog' ? '🐕' : '🐒'} ${r.species.toUpperCase()} · ${Math.round(r.confidence * 100)}%</div>
        <div class="muted mono" style="font-size:.76rem">${r.device_no} · ${r.created_at}</div></div></div>`).join('')
      : '<div class="empty">No detections yet.</div>';
  }

  async function poll() {
    try { data = await (await fetch('/api/status')).json(); render(); } catch (e) { /* server restarting */ }
  }
  poll(); setInterval(poll, 1500);

  tabs.forEach(t => t.addEventListener('click', () => {
    tabs.forEach(x => x.classList.remove('on')); t.classList.add('on');
    current = t.dataset.dev;
    $('feed').src = `/video_feed/${current}`;
    if (ep) ep.textContent = `http://${location.hostname}:${location.port || 80}/api/frame/${current}`;
    const d = data.devices.find(x => x.device_no === current);
    if (d && map) map.setView([d.lat, d.lng], 16);
    render();
  }));

  const tb = $('testbuzz');
  if (tb) tb.addEventListener('click', async () => {
    if (!current) return;
    await fetch(`/api/devices/${current}/test-buzzer`, {method: 'POST', headers: {'X-CSRF': window.CSRF}});
    tb.textContent = '🔔 Sent…'; setTimeout(() => tb.textContent = '🔔 Test buzzer', 2500);
  });
})();
