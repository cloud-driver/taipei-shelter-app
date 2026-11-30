'use strict';
// 地震避難卡：登入後產生一次，存在這支手機的 localStorage；之後沒有網路、登入過期也能打開。
// 伺服器不保存位置；標題與家人集合點只存在手機上，不會送出。
const STORE_KEY = 'anxing.card.v1';
const TOKEN_KEY = 'anxing.card.token';
const TAIPEI = [25.05, 121.54];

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

const DEFAULT_LANGUAGE = 'zh-Hant';
const LANGUAGE_KEY = 'anxing.card.lang';
const PLACE_KINDS = ['home', 'work', 'school', 'other'];
const NOTICE_IDS = ['walking_estimate', 'site_coordinates', 'planned_capacity'];
const ZH = CARD_MESSAGES[DEFAULT_LANGUAGE];
const TRANSLATION_DRAFT_ZH = '翻譯草稿，尚未經母語者校對';
const messages = new Map();
let language = DEFAULT_LANGUAGE;
let imageUrl = null;

function initialLanguage() {
  try {
    const saved = localStorage.getItem(LANGUAGE_KEY);
    if (Object.hasOwn(CARD_MESSAGES, saved)) return saved;
  } catch {
    // 停用儲存時仍可依瀏覽器偏好選擇語言。
  }
  for (const preference of navigator.languages || []) {
    const tag = preference.toLowerCase().split('-')[0];
    if (tag === 'zh') return DEFAULT_LANGUAGE;
    if (tag === 'in') return 'id';
    if (Object.hasOwn(CARD_MESSAGES, tag)) return tag;
  }
  return DEFAULT_LANGUAGE;
}

function t(key, values = {}, fallback = '') {
  if (!Object.hasOwn(ZH, key)) return fallback;
  const template = CARD_MESSAGES[language][key] ?? ZH[key];
  return template.replace(/\{(\w+)\}/g, (match, name) => values[name] ?? match);
}

function htmlLanguage() {
  return language === 'zh-Hant-easy' ? DEFAULT_LANGUAGE : language;
}

function draftLines() {
  if (language === DEFAULT_LANGUAGE) return [];
  if (language === 'zh-Hant-easy') return [[DEFAULT_LANGUAGE, t('draft')]];
  return [
    [language, t('draft')],
    [DEFAULT_LANGUAGE, TRANSLATION_DRAFT_ZH],
  ];
}

function renderDraft(node) {
  node.replaceChildren();
  for (const [lang, text] of draftLines()) {
    const line = el('span', '', text);
    line.lang = lang;
    node.append(line);
  }
  node.hidden = !node.childElementCount;
}

function setMessage(id, key, values) {
  setMessageRenderer(id, key ? () => t(key, values) : null);
}

function setMessageRenderer(id, render) {
  if (render) messages.set(id, render);
  else messages.delete(id);
  $(id).textContent = render?.() ?? '';
}

function applyLanguage() {
  document.documentElement.lang = htmlLanguage();
  document.title = t('page_title');
  $('card-language').value = language;
  document.querySelectorAll('[data-i18n]').forEach((node) => {
    node.textContent = t(node.dataset.i18n);
  });
  for (const attr of ['alt', 'aria-label', 'placeholder']) {
    const key = `data-i18n-${attr}`;
    document.querySelectorAll(`[${key}]`).forEach((node) => {
      node.setAttribute(attr, t(node.getAttribute(key)));
    });
  }
  for (const [id, render] of messages) $(id).textContent = render();
  renderPicked();
  translateMapControls();
  updateDraft();
  const saved = loadSaved();
  if (saved && !$('card').hidden) renderCard(saved);
}

function updateDraft() {
  renderDraft($('maker-draft'));
  $('maker-draft').hidden ||= !$('card').hidden;
}

function cardPlace(saved) {
  if (PLACE_KINDS.includes(saved.kind)) {
    return saved.label
      ? t('card_place', { label: saved.label, kind: t(saved.kind) })
      : t(saved.kind);
  }
  // 舊卡片的類別在標題內。自填部分保持原樣。
  for (const kind of PLACE_KINDS) {
    if (saved.title === ZH[kind]) return t(kind);
    const suffix = `（${ZH[kind]}）`;
    if (saved.title.endsWith(suffix)) {
      return t('card_place', { label: saved.title.slice(0, -suffix.length), kind: t(kind) });
    }
  }
  return saved.title;
}

function walkingTime(d) {
  return t('walking_time', { minutes: d.minutes, slow: d.minutes_slow });
}

function destinationDetail(d) {
  return [
    t('distance', { metres: d.distance_m.toLocaleString(htmlLanguage()) }),
    d.address,
    t(d.entrance_verified ? 'entrance_verified' : 'entrance_unverified'),
  ]
    .filter(Boolean)
    .join(' · ');
}

function destinationList(items, emptyKey) {
  if (!items.length) return el('p', 'lead', t(emptyKey));
  const ol = el('ol');
  for (const d of items) {
    const li = el('li');
    li.append(
      el('div', 'name', d.name),
      el('div', 'time', walkingTime(d)),
      el('div', 'detail', destinationDetail(d)),
    );
    ol.append(li);
  }
  return ol;
}

function guidanceText(card, key) {
  return card.guidance[key] ? t(key) : '';
}

function contactText(c) {
  const key = c.id ?? (c.number === '119' ? 'fire_ambulance' : c.number === '110' ? 'police' : '');
  return `${t(key, {}, c.label)} ${c.number}`;
}

function cardNotes(card) {
  const notices = card.notices.map((text, i) => {
    const key = card.notice_ids?.[i] ?? NOTICE_IDS.find((id) => ZH[id] === text);
    return NOTICE_IDS.includes(key) ? t(key) : text;
  });
  return [
    ...notices,
    t('card_metadata', {
      date: dateText(card.generated_at),
      version: card.catalog_version,
      graph: dateText(card.osm_timestamp),
    }),
    card.attribution === ZH.card_attribution ? t('card_attribution') : card.attribution,
  ];
}

function renderCard(saved) {
  const { card } = saved;
  const root = $('card');
  root.replaceChildren(el('h1', '', t('card_title')), el('p', 'place', cardPlace(saved)));
  const draft = el('p', 'draft-notice');
  renderDraft(draft);

  root.append(
    draft,
    el('h2', '', t('shaking_heading')),
    el('p', 'lead', guidanceText(card, 'during_shaking')),
    el('p', '', guidanceText(card, 'after_shaking')),
    el('h2', '', t('refuge_heading')),
    el('p', 'detail', guidanceText(card, 'refuge')),
    destinationList(card.refuge, 'no_refuge'),
    el('h2', '', t('shelter_heading')),
    el('p', 'detail', guidanceText(card, 'shelter')),
    destinationList(card.shelter, 'no_shelter'),
  );
  if (saved.meeting) {
    root.append(el('h2', '', t('meeting_heading')), el('p', 'meeting', saved.meeting));
  }

  root.append(el('h2', '', t('phones')));
  const phones = el('div', 'phones');
  card.contacts.forEach((c) => {
    const a = el('a', '', contactText(c));
    a.href = `tel:${c.number}`;
    phones.append(a);
  });
  const notes = el('div', 'notes');
  cardNotes(card).forEach((n) => notes.append(el('p', '', n)));
  root.append(phones, notes);
}

function showCard(saved) {
  renderCard(saved);
  $('card').hidden = false;
  $('card-actions').hidden = false;
  $('maker').hidden = true;
  updateDraft();
  resetLookup();
}

// ------------------------------------------------------------------ 輸出圖片

function wrap(ctx, text, width) {
  const words = !htmlLanguage().startsWith('zh');
  const units = words ? text.split(/\s+/u).filter(Boolean) : Array.from(text);
  const lines = [];
  let line = '';
  for (const unit of units) {
    const candidate = line && words ? `${line} ${unit}` : line + unit;
    if (ctx.measureText(candidate).width <= width) {
      line = candidate;
      continue;
    }
    if (line) lines.push(line);
    line = '';
    if (ctx.measureText(unit).width <= width) {
      line = unit;
      continue;
    }
    // 過長的專名或沒有空格的中文地址，仍須能在圖內換行。
    for (const char of unit) {
      if (line && ctx.measureText(line + char).width > width) {
        lines.push(line);
        line = '';
      }
      line += char;
    }
  }
  if (line) lines.push(line);
  return lines;
}

function cardBlocks(saved) {
  const { card } = saved;
  const blocks = [
    ['title', t('card_title')],
    ['place', cardPlace(saved)],
    ...draftLines().map(([, text]) => ['note', text]),
    ['head', t('shaking_heading')],
    ['lead', guidanceText(card, 'during_shaking')],
    ['body', guidanceText(card, 'after_shaking')],
  ];
  for (const group of ['refuge', 'shelter']) {
    blocks.push(['head', t(`${group}_heading`)], ['small', guidanceText(card, group)]);
    if (!card[group].length) blocks.push(['body', t(`no_${group}`)]);
    card[group].forEach((d, i) => {
      blocks.push(
        ['name', `${i + 1}. ${d.name}`],
        ['lead', walkingTime(d)],
        ['small', destinationDetail(d)],
      );
    });
  }
  if (saved.meeting) blocks.push(['head', t('meeting_heading')], ['name', saved.meeting]);
  blocks.push(['head', t('phones')]);
  for (const contact of card.contacts) blocks.push(['phone', contactText(contact)]);
  cardNotes(card).forEach((n) => blocks.push(['note', n]));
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
  const fonts = '-apple-system, BlinkMacSystemFont, system-ui, sans-serif';
  const ctx = canvas.getContext('2d');
  const laid = [];
  let y = pad;
  for (const [kind, text] of cardBlocks(saved)) {
    const [font, height, gap] = STYLES[kind];
    ctx.font = `${font} ${fonts}`;
    y += gap;
    if (kind === 'head') y += 6;
    wrap(ctx, text, width - pad * 2).forEach((line, index) => {
      laid.push({ kind, line, y: y + height * 0.78, font, rule: kind === 'head' && index === 0 });
      y += height;
    });
  }
  canvas.width = width;
  canvas.height = y + pad;
  ctx.fillStyle = '#fff';
  ctx.fillRect(0, 0, width, canvas.height);
  ctx.strokeStyle = '#111';
  ctx.lineWidth = 6;
  ctx.strokeRect(18, 18, width - 36, canvas.height - 36);
  for (const item of laid) {
    if (item.rule) {
      ctx.lineWidth = 3;
      ctx.beginPath();
      ctx.moveTo(pad, item.y - 58);
      ctx.lineTo(width - pad, item.y - 58);
      ctx.stroke();
    }
    ctx.font = `${item.font} ${fonts}`;
    ctx.fillStyle = item.kind === 'note' || item.kind === 'small' ? '#444' : '#111';
    ctx.fillText(item.line, pad, item.y);
  }
  return canvas;
}

function hideImage() {
  if (imageUrl) URL.revokeObjectURL(imageUrl);
  imageUrl = null;
  $('image-preview').removeAttribute('src');
  $('image-preview').hidden = true;
  $('image-hint').hidden = true;
}

function saveImage() {
  const saved = loadSaved();
  if (!saved) return;
  const imageLanguage = language;
  drawCard(saved).toBlob((blob) => {
    if (!blob || imageLanguage !== language || $('card-actions').hidden) return;
    hideImage();
    imageUrl = URL.createObjectURL(blob);
    const preview = $('image-preview');
    preview.src = imageUrl;
    preview.hidden = false;
    $('image-hint').hidden = false;
    const a = document.createElement('a');
    a.href = imageUrl;
    a.download = `anxing-card-${dateText(saved.card.generated_at)}.png`;
    document.body.append(a);
    a.click();
    a.remove();
  }, 'image/png');
}

// ------------------------------------------------------------------ 製作卡片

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
    const error = new Error(data.detail?.message);
    error.status = response.status;
    error.code = data.detail?.error;
    throw error;
  }
  return data;
}

function showRequestError(id, error, request) {
  const codeKey = {
    OUTSIDE_TAIPEI: 'outside_taipei',
    NO_WALKING_GRAPH_NEARBY: 'no_walking_graph',
  };
  const statusKey = {
    401: request === 'login' ? 'login_invalid' : 'auth_required',
    429: 'rate_limited',
    503: 'unavailable',
  };
  if (Object.hasOwn(codeKey, error.code)) {
    setMessage(id, codeKey[error.code]);
  } else if (Object.hasOwn(statusKey, error.status)) {
    setMessage(id, statusKey[error.status]);
  } else if (error.status) {
    setMessageRenderer(id, () => error.message || t('connection_error', { status: error.status }));
  } else {
    const key = !navigator.onLine
      ? request === 'lookup'
        ? 'lookup_offline'
        : 'offline'
      : request === 'lookup'
        ? 'lookup_failed'
        : 'request_failed';
    setMessage(id, key);
  }
}

function showMaker() {
  $('maker').hidden = false;
  const loggedIn = Boolean(sessionStorage.getItem(TOKEN_KEY));
  $('login-form').hidden = loggedIn;
  $('place-picker').hidden = !loggedIn;
  if (loggedIn) updateOnline();
  else resetLookup();
  updateDraft();
}

function renderPicked() {
  $('picked').textContent = picked
    ? t('picked', {
        source: t(picked.source),
        coordinates: `${picked.lat.toFixed(5)}, ${picked.lon.toFixed(5)}`,
      })
    : t('unpicked');
  $('confirm-picked').textContent = picked?.needsConfirmation ? t('confirm_picked') : '';
}

function translateMapControls() {
  const zoom = map?.zoomControl.getContainer();
  for (const direction of ['in', 'out']) {
    const control = zoom?.querySelector(`.leaflet-control-zoom-${direction}`);
    if (!control) continue;
    const label = t(`zoom_${direction}`);
    control.title = label;
    control.setAttribute('aria-label', label);
  }
  marker?.getElement()?.setAttribute('alt', t('picked_marker'));
}

function setPicked(lat, lon, source, needsConfirmation = false) {
  picked = { lat, lon, source, needsConfirmation };
  renderPicked();
  if (map) {
    if (!marker) marker = L.marker([lat, lon]).addTo(map);
    marker.setLatLng([lat, lon]);
    map.setView([lat, lon], Math.max(map.getZoom(), 16));
    translateMapControls();
  }
}

function initMap() {
  if (map || typeof L === 'undefined' || !navigator.onLine) return;
  map = L.map('map').setView(TAIPEI, 12);
  L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
    maxZoom: 19,
    attribution: '&copy; OpenStreetMap contributors',
  }).addTo(map);
  map.on('click', (e) => setPicked(e.latlng.lat, e.latlng.lng, 'map_source'));
  translateMapControls();
}

function clearLookupResults() {
  lookupRequest?.abort();
  lookupRequest = null;
  $('lookup-submit').disabled = false;
  $('place-results').replaceChildren();
  setMessage('lookup-status', navigator.onLine ? null : 'lookup_offline');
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
      setPicked(
        item.lat,
        item.lon,
        item.kind === 'address' ? 'address_source' : 'landmark_source',
        true,
      );
    });
    li.append(button);
    results.append(li);
  }
  setMessage('lookup-status', data.items.length ? 'lookup_matches' : 'lookup_no_matches', {
    count: data.items.length,
  });
  const { address, osm } = data.attribution;
  const attribution = $('lookup-attribution');
  const addressLink = el('a', '', `${address.title}（${address.agency}，${address.license}）`);
  addressLink.href = address.page;
  const osmLink = el('a', '', `${osm.title}（${osm.license}）`);
  osmLink.href = osm.page;
  const prefix = el('span', '', t('data_sources'));
  prefix.dataset.i18n = 'data_sources';
  attribution.append(prefix, addressLink, '・', osmLink);
  attribution.hidden = false;
}

async function lookupPlace(event) {
  event.preventDefault();
  clearLookupResults();
  if (!navigator.onLine) return;
  const query = $('place-query').value.trim();
  if (!query) {
    setMessage('lookup-status', 'lookup_empty_query');
    return;
  }
  const request = new AbortController();
  lookupRequest = request;
  $('lookup-submit').disabled = true;
  setMessage('lookup-status', 'lookup_loading');
  try {
    const data = await api('/api/card/places', { query }, request.signal);
    if (!request.signal.aborted) showLookupResults(data);
  } catch (error) {
    if (request.signal.aborted) return;
    if (error.status === 401) {
      sessionStorage.removeItem(TOKEN_KEY);
      showMaker();
      showRequestError('login-error', error, 'lookup');
      $('username').focus();
    } else {
      showRequestError('lookup-status', error, 'lookup');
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
  setMessage('login-error', null);
  try {
    const result = await api('/api/auth/login', {
      username: $('username').value,
      password: $('password').value,
    });
    sessionStorage.setItem(TOKEN_KEY, result.token);
    $('password').value = '';
    showMaker();
  } catch (error) {
    showRequestError('login-error', error, 'login');
  }
}

async function make(event) {
  event.preventDefault();
  setMessage('place-error', null);
  if (!picked) {
    setMessage('place-error', 'pick_first');
    return;
  }
  $('make').disabled = true;
  try {
    const { lat, lon } = picked;
    const card = await api('/api/card', { lat, lon });
    const kind = $('place-kind').value;
    const label = $('place-label').value.trim();
    const saved = {
      title: label ? `${label}（${ZH[kind]}）` : ZH[kind],
      kind,
      label,
      meeting: $('meeting').value.trim(),
      card,
    };
    localStorage.setItem(STORE_KEY, JSON.stringify(saved));
    hideImage();
    showCard(saved);
    window.scrollTo(0, 0);
  } catch (error) {
    if (error.status === 401) {
      sessionStorage.removeItem(TOKEN_KEY);
      showMaker();
      showRequestError('login-error', error, 'card');
    } else {
      showRequestError('place-error', error, 'card');
    }
  } finally {
    $('make').disabled = false;
  }
}

function locate() {
  if (!navigator.geolocation) {
    setMessage('place-error', 'gps_unsupported');
    return;
  }
  navigator.geolocation.getCurrentPosition(
    (p) => setPicked(p.coords.latitude, p.coords.longitude, 'gps_source'),
    () => setMessage('place-error', 'gps_unavailable'),
    { enableHighAccuracy: true, timeout: 15000 },
  );
}

function updateOnline() {
  $('offline-flag').hidden = navigator.onLine || !loadSaved();
  if ($('maker').hidden || $('place-picker').hidden) return;
  if (navigator.onLine) {
    if ($('lookup-status').textContent === t('lookup_offline')) setMessage('lookup-status', null);
    initMap();
  } else {
    clearLookupResults();
  }
}

document.addEventListener('DOMContentLoaded', () => {
  language = initialLanguage();
  applyLanguage();
  $('card-language').addEventListener('change', (event) => {
    const choice = event.target.value;
    if (!Object.hasOwn(CARD_MESSAGES, choice)) return;
    language = choice;
    try {
      localStorage.setItem(LANGUAGE_KEY, choice);
    } catch {
      // 儲存被停用時，仍可切換這一頁的語言。
    }
    hideImage();
    applyLanguage();
  });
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
    if (!window.confirm(t('delete_confirm'))) return;
    localStorage.removeItem(STORE_KEY);
    $('card').hidden = true;
    $('card-actions').hidden = true;
    hideImage();
    showMaker();
    updateOnline();
  });
  window.addEventListener('online', updateOnline);
  window.addEventListener('offline', updateOnline);

  const saved = loadSaved();
  if (saved) showCard(saved);
  else showMaker();
  updateOnline();

  if ('serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js').catch(() => {});
});
