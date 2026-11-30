'use strict';
// 地震避難卡：登入後產生一次，存在這支手機的 localStorage；之後沒有網路、登入過期也能打開。
// 伺服器不保存位置；標題與家人集合點只存在手機上，不會送出。
const STORE_KEY = 'anxing.card.v1';
const TOKEN_KEY = 'anxing.card.token';
const TAIPEI = [25.05, 121.54];
const LOOKUP_OFFLINE = '查詢地址需要網路';

const $ = (id) => document.getElementById(id);
let picked = null;
let map = null;
let marker = null;
let lookupRequest = null;

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function loadSaved() {
  try {
    const saved = JSON.parse(localStorage.getItem(STORE_KEY) || 'null');
    return saved && saved.card ? saved : null;
  } catch {
    return null;
  }
}

function dateText(iso) {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

function destinationItem(d) {
  const li = el('li');
  li.append(el('div', 'name', d.name));
  li.append(el('div', 'time', `步行約 ${d.minutes} 分鐘（走得慢約 ${d.minutes_slow} 分鐘）`));
  const parts = [`約 ${d.distance_m.toLocaleString('zh-TW')} 公尺`];
  if (d.address) parts.push(d.address);
  parts.push(d.entrance_verified ? '入口已查核' : '入口未查核');
  li.append(el('div', 'detail', parts.join('・')));
  return li;
}

function destinationList(items, emptyText) {
  if (!items.length) return el('p', 'lead', emptyText);
  const ol = el('ol');
  items.forEach((d) => ol.append(destinationItem(d)));
  return ol;
}

function renderCard(saved) {
  const { card } = saved;
  const root = $('card');
  root.replaceChildren();
  root.append(el('h1', '', '地震避難卡'));
  root.append(el('p', 'place', saved.title));

  root.append(el('h2', '', '搖晃時'));
  root.append(el('p', 'lead', card.guidance.during_shaking));
  root.append(el('p', '', card.guidance.after_shaking));

  root.append(el('h2', '', '需要離開建物：室外空曠處'));
  root.append(el('p', 'detail', card.guidance.refuge));
  root.append(destinationList(card.refuge, '步行範圍內沒有名冊上的室外避難場所。'));

  root.append(el('h2', '', '需要住宿：收容處所（開設後）'));
  root.append(el('p', 'detail', card.guidance.shelter));
  root.append(destinationList(card.shelter, '步行範圍內沒有名冊上的收容處所。'));

  if (saved.meeting) {
    root.append(el('h2', '', '家人集合點'));
    root.append(el('p', 'meeting', saved.meeting));
  }

  root.append(el('h2', '', '緊急電話'));
  const phones = el('div', 'phones');
  card.contacts.forEach((c) => {
    const a = el('a', '', `${c.label} ${c.number}`);
    a.href = `tel:${c.number}`;
    phones.append(a);
  });
  root.append(phones);

  const notes = el('div', 'notes');
  card.notices.forEach((n) => notes.append(el('p', '', n)));
  notes.append(
    el(
      'p',
      '',
      `製作日期 ${dateText(card.generated_at)}・名冊版本 ${card.catalog_version}・路網 ${dateText(card.osm_timestamp)}`,
    ),
  );
  notes.append(el('p', '', card.attribution));
  root.append(notes);

  root.hidden = false;
  $('card-actions').hidden = false;
  $('maker').hidden = true;
  resetLookup();
}

// ------------------------------------------------------------------ image export

function wrap(ctx, text, width) {
  const lines = [];
  let line = '';
  for (const ch of text) {
    if (ctx.measureText(line + ch).width > width && line) {
      lines.push(line);
      line = ch;
    } else {
      line += ch;
    }
  }
  if (line) lines.push(line);
  return lines;
}

function cardBlocks(saved) {
  const { card } = saved;
  const blocks = [
    ['title', '地震避難卡'],
    ['place', saved.title],
    ['head', '搖晃時'],
    ['lead', card.guidance.during_shaking],
    ['body', card.guidance.after_shaking],
    ['head', '需要離開建物：室外空曠處'],
  ];
  const destinations = (items, empty) => {
    if (!items.length) blocks.push(['body', empty]);
    items.forEach((d, i) => {
      blocks.push(['name', `${i + 1}. ${d.name}`]);
      blocks.push(['lead', `步行約 ${d.minutes} 分鐘（走得慢約 ${d.minutes_slow} 分鐘）`]);
      blocks.push([
        'small',
        [
          `約 ${d.distance_m.toLocaleString('zh-TW')} 公尺`,
          d.address,
          d.entrance_verified ? '入口已查核' : '入口未查核',
        ]
          .filter(Boolean)
          .join('・'),
      ]);
    });
  };
  destinations(card.refuge, '步行範圍內沒有名冊上的室外避難場所。');
  blocks.push(['head', '需要住宿：收容處所（開設後）']);
  blocks.push(['small', card.guidance.shelter]);
  destinations(card.shelter, '步行範圍內沒有名冊上的收容處所。');
  if (saved.meeting) blocks.push(['head', '家人集合點'], ['name', saved.meeting]);
  blocks.push(['head', '緊急電話']);
  blocks.push(['phone', card.contacts.map((c) => `${c.label} ${c.number}`).join('　')]);
  card.notices.forEach((n) => blocks.push(['note', n]));
  blocks.push([
    'note',
    `製作日期 ${dateText(card.generated_at)}・名冊版本 ${card.catalog_version}・路網 ${dateText(card.osm_timestamp)}`,
  ]);
  blocks.push(['note', card.attribution]);
  return blocks;
}

const STYLES = {
  title: ['800 64px', 84, 0],
  place: ['700 46px', 62, 6],
  head: ['800 46px', 62, 34],
  lead: ['700 40px', 56, 6],
  name: ['800 42px', 58, 14],
  body: ['400 38px', 54, 6],
  small: ['400 32px', 46, 2],
  phone: ['800 50px', 68, 6],
  note: ['400 26px', 38, 6],
};

function drawCard(saved) {
  const width = 1080;
  const pad = 64;
  const canvas = document.createElement('canvas');
  const fonts = '-apple-system, "PingFang TC", "Noto Sans TC", sans-serif';
  const ctx = canvas.getContext('2d');
  const laid = [];
  let y = pad;
  for (const [kind, text] of cardBlocks(saved)) {
    const [font, height, gap] = STYLES[kind];
    ctx.font = `${font} ${fonts}`;
    y += gap;
    if (kind === 'head') y += 6;
    for (const line of wrap(ctx, text, width - pad * 2)) {
      laid.push({ kind, line, y: y + height * 0.78, font, rule: kind === 'head' });
      y += height;
    }
  }
  canvas.width = width;
  canvas.height = y + pad;
  ctx.fillStyle = '#fff';
  ctx.fillRect(0, 0, width, canvas.height);
  ctx.strokeStyle = '#111';
  ctx.lineWidth = 6;
  ctx.strokeRect(18, 18, width - 36, canvas.height - 36);
  let lastRule = null;
  for (const item of laid) {
    if (item.rule && lastRule !== item) {
      ctx.lineWidth = 3;
      ctx.beginPath();
      ctx.moveTo(pad, item.y - 58);
      ctx.lineTo(width - pad, item.y - 58);
      ctx.stroke();
      lastRule = item;
    }
    ctx.font = `${item.font} ${fonts}`;
    ctx.fillStyle = item.kind === 'note' || item.kind === 'small' ? '#444' : '#111';
    ctx.fillText(item.line, pad, item.y);
  }
  return canvas;
}

function saveImage() {
  const saved = loadSaved();
  if (!saved) return;
  drawCard(saved).toBlob((blob) => {
    if (!blob) return;
    const url = URL.createObjectURL(blob);
    const preview = $('image-preview');
    preview.src = url;
    preview.hidden = false;
    $('image-hint').hidden = false;
    const a = document.createElement('a');
    a.href = url;
    a.download = `anxing-card-${dateText(saved.card.generated_at)}.png`;
    document.body.append(a);
    a.click();
    a.remove();
  }, 'image/png');
}

// ------------------------------------------------------------------ making a card

async function api(path, body, signal) {
  const token = sessionStorage.getItem(TOKEN_KEY);
  const response = await fetch(path, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: JSON.stringify(body),
    signal,
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const error = new Error(data.detail?.message || `連線錯誤（HTTP ${response.status}）`);
    error.status = response.status;
    throw error;
  }
  return data;
}

function showMaker() {
  $('maker').hidden = false;
  const loggedIn = Boolean(sessionStorage.getItem(TOKEN_KEY));
  $('login-form').hidden = loggedIn;
  $('place-picker').hidden = !loggedIn;
  if (loggedIn) updateOnline();
  else resetLookup();
}

function setPicked(lat, lon, how, needsConfirmation = false) {
  picked = { lat, lon };
  $('picked').textContent = `已選位置（${how}）：${lat.toFixed(5)}, ${lon.toFixed(5)}`;
  $('confirm-picked').textContent = needsConfirmation ? '請在地圖上確認位置，再產生避難卡' : '';
  if (map) {
    if (!marker) marker = L.marker([lat, lon]).addTo(map);
    marker.setLatLng([lat, lon]);
    map.setView([lat, lon], Math.max(map.getZoom(), 16));
  }
}

function initMap() {
  if (map || typeof L === 'undefined' || !navigator.onLine) return;
  map = L.map('map').setView(TAIPEI, 12);
  L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
    maxZoom: 19,
    attribution: '&copy; OpenStreetMap contributors',
  }).addTo(map);
  map.on('click', (e) => setPicked(e.latlng.lat, e.latlng.lng, '地圖'));
}

function clearLookupResults() {
  lookupRequest?.abort();
  lookupRequest = null;
  $('lookup-submit').disabled = false;
  $('place-results').replaceChildren();
  $('lookup-status').textContent = navigator.onLine ? '' : LOOKUP_OFFLINE;
  $('lookup-attribution').replaceChildren();
  $('lookup-attribution').hidden = true;
}

function resetLookup() {
  $('lookup-form').reset();
  clearLookupResults();
}

function showLookupResults(data) {
  const results = $('place-results');
  for (const item of data.items) {
    const li = el('li');
    const button = el('button', 'secondary');
    button.type = 'button';
    const sameArea = data.items.some(
      (other) =>
        other !== item &&
        other.label === item.label &&
        other.district === item.district &&
        other.village === item.village,
    );
    const area = item.village ? `${item.village}（${item.district}）` : item.district;
    const detail = sameArea ? `${area} · ${item.lat.toFixed(5)}, ${item.lon.toFixed(5)}` : area;
    button.append(el('span', '', item.label), el('span', 'hint', detail));
    button.addEventListener('click', () => {
      initMap();
      setPicked(item.lat, item.lon, item.kind === 'address' ? '地址查詢' : '地標查詢', true);
    });
    li.append(button);
    results.append(li);
  }
  $('lookup-status').textContent = data.hint || `找到 ${data.items.length} 個地點，請選擇。`;
  const { address, osm } = data.attribution;
  const attribution = $('lookup-attribution');
  const addressLink = el('a', '', `${address.title}（${address.agency}，${address.license}）`);
  addressLink.href = address.page;
  const osmLink = el('a', '', `${osm.title}（${osm.license}）`);
  osmLink.href = osm.page;
  attribution.append('資料來源：', addressLink, '・', osmLink);
  attribution.hidden = false;
}

async function lookupPlace(event) {
  event.preventDefault();
  clearLookupResults();
  const status = $('lookup-status');
  if (!navigator.onLine) {
    status.textContent = LOOKUP_OFFLINE;
    return;
  }
  const query = $('place-query').value.trim();
  if (!query) {
    status.textContent = '請輸入地址或地標。';
    return;
  }
  const request = new AbortController();
  lookupRequest = request;
  $('lookup-submit').disabled = true;
  status.textContent = '查詢中…';
  try {
    const data = await api('/api/card/places', { query }, request.signal);
    if (!request.signal.aborted) showLookupResults(data);
  } catch (error) {
    if (request.signal.aborted) return;
    if (error.status === 401) {
      sessionStorage.removeItem(TOKEN_KEY);
      showMaker();
      $('login-error').textContent = error.message;
      $('username').focus();
    } else if (!navigator.onLine) {
      status.textContent = LOOKUP_OFFLINE;
    } else {
      status.textContent = error.status ? error.message : '查詢連線失敗，請稍後再試。';
    }
  } finally {
    if (lookupRequest === request) {
      lookupRequest = null;
      $('lookup-submit').disabled = false;
    }
  }
}

async function login(event) {
  event.preventDefault();
  $('login-error').textContent = '';
  try {
    const result = await api('/api/auth/login', {
      username: $('username').value,
      password: $('password').value,
    });
    sessionStorage.setItem(TOKEN_KEY, result.token);
    $('password').value = '';
    showMaker();
  } catch (error) {
    $('login-error').textContent = error.message;
  }
}

async function make(event) {
  event.preventDefault();
  $('place-error').textContent = '';
  if (!picked) {
    $('place-error').textContent = '請先選位置。';
    return;
  }
  $('make').disabled = true;
  try {
    const card = await api('/api/card', picked);
    const kind = $('place-kind').value;
    const label = $('place-label').value.trim();
    const saved = {
      title: label ? `${label}（${kind}）` : kind,
      meeting: $('meeting').value.trim(),
      card,
    };
    localStorage.setItem(STORE_KEY, JSON.stringify(saved));
    renderCard(saved);
    window.scrollTo(0, 0);
  } catch (error) {
    if (error.status === 401) {
      sessionStorage.removeItem(TOKEN_KEY);
      showMaker();
      $('login-error').textContent = error.message;
    } else {
      $('place-error').textContent = error.message;
    }
  } finally {
    $('make').disabled = false;
  }
}

function locate() {
  if (!navigator.geolocation) {
    $('place-error').textContent = '這個瀏覽器不支援定位，請在地圖上點選。';
    return;
  }
  navigator.geolocation.getCurrentPosition(
    (p) => setPicked(p.coords.latitude, p.coords.longitude, '目前位置'),
    () => ($('place-error').textContent = '無法取得位置，請在地圖上點選。'),
    { enableHighAccuracy: true, timeout: 15000 },
  );
}

function updateOnline() {
  $('offline-flag').hidden = navigator.onLine || !loadSaved();
  if ($('maker').hidden || $('place-picker').hidden) return;
  const status = $('lookup-status');
  if (navigator.onLine) {
    if (status.textContent === LOOKUP_OFFLINE) status.textContent = '';
    initMap();
  } else {
    clearLookupResults();
  }
}

document.addEventListener('DOMContentLoaded', () => {
  $('login-form').addEventListener('submit', login);
  $('lookup-form').addEventListener('submit', lookupPlace);
  $('place-query').addEventListener('input', clearLookupResults);
  $('place-form').addEventListener('submit', make);
  $('locate').addEventListener('click', locate);
  $('print').addEventListener('click', () => window.print());
  $('save-image').addEventListener('click', saveImage);
  $('edit').addEventListener('click', () => {
    $('card-actions').hidden = true;
    showMaker();
  });
  $('delete').addEventListener('click', () => {
    if (!window.confirm('確定刪除這支手機上保存的避難卡？')) return;
    localStorage.removeItem(STORE_KEY);
    $('card').hidden = true;
    $('card-actions').hidden = true;
    $('image-preview').hidden = true;
    $('image-hint').hidden = true;
    showMaker();
  });
  window.addEventListener('online', updateOnline);
  window.addEventListener('offline', updateOnline);

  const saved = loadSaved();
  if (saved) renderCard(saved);
  else showMaker();
  updateOnline();

  if ('serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js').catch(() => {});
});
