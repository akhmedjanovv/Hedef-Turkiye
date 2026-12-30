/* Hedef Mini App — shared pieces: Telegram, the API, texts, dates, UI parts and the router. */
'use strict';

const H = (() => {
  const tg = (window.Telegram && window.Telegram.WebApp) || null;
  const version = document.body.dataset.v || '';
  const S = {
    boot: null, texts: {}, lang: 'uz_latn', admin: false, adminCounts: { pending: 0, requests: 0, channel: 0 },
  };

  // ------------------------------------------------------------ Telegram

  const can = (v) => !!(tg && tg.isVersionAtLeast && tg.isVersionAtLeast(v));

  function haptic(kind) {
    try {
      const hf = tg && tg.HapticFeedback;
      if (!hf || !can('6.1')) return;
      if (kind === 'ok') hf.notificationOccurred('success');
      else if (kind === 'error' || kind === 'warning') hf.notificationOccurred(kind);
      else if (kind === 'select') hf.selectionChanged();
      else hf.impactOccurred(kind || 'light');
    } catch (e) { /* older apps */ }
  }

  function theme() {
    const dark = tg ? tg.colorScheme === 'dark' : matchMedia('(prefers-color-scheme: dark)').matches;
    document.documentElement.dataset.theme = dark ? 'dark' : 'light';
  }

  function headerColor(hex) {
    if (!tg) return;
    try {
      if (hex && can('6.9')) tg.setHeaderColor(hex);
      else if (can('6.1')) tg.setHeaderColor('secondary_bg_color');
      if (can('6.1')) tg.setBackgroundColor('secondary_bg_color');
    } catch (e) { /* ignore */ }
  }

  /* Telegram Desktop opens Mini Apps in a phone-sized window, so on a computer the app asks for the whole
     screen (Bot API 8.0+). «More» → «Full screen» turns it off and on; the choice stays on that computer. */
  const DESKTOPS = ['tdesktop', 'macos', 'unigram'];
  const bigScreen = {
    able: () => !!(tg && can('8.0') && typeof tg.requestFullscreen === 'function' && DESKTOPS.includes(tg.platform)),
    on: () => !!(tg && tg.isFullscreen),
    wanted() { try { return localStorage.getItem('h:fullscreen') !== '0'; } catch (e) { return true; } },
    set(on) {
      try { localStorage.setItem('h:fullscreen', on ? '1' : '0'); } catch (e) { /* storage off */ }
      try { if (on) tg.requestFullscreen(); else tg.exitFullscreen(); } catch (e) { /* older apps */ }
    },
  };
  // In full screen Telegram's close and menu buttons float over the top of the page: «html.fs» keeps clear of them.
  function syncScreen() { document.documentElement.classList.toggle('fs', bigScreen.on()); }

  function openLink(url) {
    if (!url) return;
    if (/^https:\/\/t\.me\//.test(url) && tg && can('6.1')) { tg.openTelegramLink(url); return; }
    if (/^tel:/.test(url)) { location.href = url; return; }
    if (tg && tg.openLink) tg.openLink(url); else window.open(url, '_blank', 'noopener');
  }

  function confirm(message, okText) {
    return new Promise((resolve) => {
      if (tg && can('6.2')) {
        tg.showPopup({ message, buttons: [
          { id: 'no', type: 'cancel' }, { id: 'yes', type: 'default', text: okText || T('yes') },
        ] }, (id) => resolve(id === 'yes'));
        return;
      }
      const close = (v) => { box.remove(); back.remove(); resolve(v); };
      const back = h('div', { class: 'backdrop', onclick: () => close(false) });
      const box = h('div', { class: 'dialog' }, h('p', {}, message), h('div', { class: 'btns two' },
        h('button', { class: 'btn line', onclick: () => close(false) }, T('no')),
        h('button', { class: 'btn', onclick: () => close(true) }, okText || T('yes'))));
      document.body.append(back, box);
    });
  }

  function alertBox(message) {
    return new Promise((resolve) => {
      if (tg && can('6.2')) { tg.showAlert(message, () => resolve()); return; }
      toast(message, true); resolve();
    });
  }

  function requestContact() {
    return new Promise((resolve) => {
      if (!tg || !can('6.9') || !tg.requestContact) { resolve(null); return; }
      tg.requestContact((ok, result) => {
        const contact = ok && result && result.responseUnsafe && result.responseUnsafe.contact;
        resolve(contact ? contact.phone_number : null);
      });
    });
  }

  function requestWrite() {
    return new Promise((resolve) => {
      if (!tg || !can('6.9') || !tg.requestWriteAccess) { resolve(false); return; }
      tg.requestWriteAccess((ok) => resolve(!!ok));
    });
  }

  function closingGuard(on) {
    try { if (tg && can('6.2')) (on ? tg.enableClosingConfirmation : tg.disableClosingConfirmation).call(tg); } catch (e) { /* */ }
  }

  // ----------------------------------------------------------------- API

  class ApiError extends Error {
    constructor(code, data, status) { super(code); this.code = code; this.data = data || {}; this.status = status || 0; }
  }

  async function api(path, opts = {}) {
    const headers = { 'X-Init-Data': (tg && tg.initData) || '' };
    let body;
    if (opts.body !== undefined) { headers['Content-Type'] = 'application/json'; body = JSON.stringify(opts.body); }
    let res;
    try {
      res = await fetch('/app/api/' + path, { method: opts.method || (body ? 'POST' : 'GET'), headers, body, cache: 'no-store' });
    } catch (e) { throw new ApiError('network'); }
    let data = null;
    try { data = await res.json(); } catch (e) { /* not JSON */ }
    if (!res.ok) throw new ApiError((data && data.error) || 'server', data, res.status);
    return data;
  }

  function upload(path, file, onProgress, field) {
    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open('POST', '/app/api/' + path);
      xhr.setRequestHeader('X-Init-Data', (tg && tg.initData) || '');
      xhr.upload.onprogress = (e) => { if (e.lengthComputable && onProgress) onProgress(e.loaded / e.total); };
      xhr.onload = () => {
        let data = null;
        try { data = JSON.parse(xhr.responseText); } catch (e) { /* */ }
        if (xhr.status >= 200 && xhr.status < 300) resolve(data);
        else reject(new ApiError((data && data.error) || 'server', data, xhr.status));
      };
      xhr.onerror = () => reject(new ApiError('network'));
      const form = new FormData();
      if (field === 'chunk') form.append('chunk', file, 'part.bin'); // a part of a video (admin.js sendVideo)
      else form.append('photo', file, 'photo.jpg');
      xhr.send(form);
    });
  }

  function errorText(err) {
    const code = (err && err.code) || 'server';
    const data = (err && err.data) || {};
    const key = 'e_' + code;
    if (S.texts[key]) return T(key, data);
    if (code === 'bad_field' && data.field) return T('e_bad_field_named', { field: T('f_' + data.field.split('.')[0]) });
    return T('e_server');
  }

  // --------------------------------------------------------------- texts

  function T(key, params) {
    let s = S.texts[key];
    if (s === undefined) return key;
    if (params) s = s.replace(/\{(\w+)\}/g, (m, k) => (params[k] !== undefined ? params[k] : m));
    return s;
  }

  function P(n, key) {
    const forms = T(key).split('|');
    let i = 0;
    if (S.lang === 'ru') {
      const a = n % 10, b = n % 100;
      i = a === 1 && b !== 11 ? 0 : a >= 2 && a <= 4 && (b < 12 || b > 14) ? 1 : 2;
    } else if (S.lang === 'en') i = n === 1 ? 0 : 1;
    return n + ' ' + forms[Math.min(i, forms.length - 1)];
  }

  function money(amount) {
    if (amount === null || amount === undefined || amount === '') return '—';
    const cur = (S.boot && S.boot.currency) || '$';
    const v = Math.round(Number(amount) * 100) / 100;
    const n = (Number.isInteger(v) ? String(v) : v.toFixed(2)).replace(/\B(?=(\d{3})+(?!\d))/g, ' ');
    return cur.length === 1 ? cur + n : n + ' ' + cur;
  }

  // --------------------------------------------------------------- dates

  const D = {
    parse(s) { const [y, m, d] = String(s).slice(0, 10).split('-').map(Number); return new Date(Date.UTC(y, m - 1, d)); },
    iso(dt) { return dt.toISOString().slice(0, 10); },
    add(s, n) { const dt = D.parse(s); dt.setUTCDate(dt.getUTCDate() + n); return D.iso(dt); },
    diff(a, b) { return Math.round((D.parse(b) - D.parse(a)) / 864e5); },
    wd(s) { return (D.parse(s).getUTCDay() + 6) % 7; },
    today() { return (S.boot && S.boot.today) || D.iso(new Date()); },
    valid(s) { return /^\d{4}-\d{2}-\d{2}$/.test(s || '') && !isNaN(D.parse(s)); },
    short(s) {
      const dt = D.parse(s);
      return dt.getUTCDate() + ' ' + T('months_short').split(',')[dt.getUTCMonth()];
    },
    full(s) {
      const dt = D.parse(s);
      return dt.getUTCDate() + ' ' + T('months_gen').split(',')[dt.getUTCMonth()] + ' ' + dt.getUTCFullYear();
    },
    day(s) { return T('weekdays_short').split(',')[D.wd(s)]; },
    withDay(s) { return D.short(s) + ', ' + D.day(s); },
    monthTitle(y, m) { return T('months').split(',')[m] + ' ' + y; },
    stamp(utc) {
      if (!utc) return '';
      const dt = new Date(utc.replace(' ', 'T') + 'Z');
      const local = new Date(dt.getTime() + 3 * 3600e3); // Istanbul time
      const iso = local.toISOString();
      return D.short(iso.slice(0, 10)) + ' ' + iso.slice(11, 16);
    },
  };

  // ------------------------------------------------------------ elements

  function h(tag, props, ...children) {
    const el = document.createElement(tag);
    if (props) {
      for (const [k, v] of Object.entries(props)) {
        if (v === null || v === undefined || v === false) continue;
        if (k === 'class') el.className = v;
        else if (k === 'html') el.innerHTML = v; // only our own texts and icons
        else if (k.startsWith('on') && typeof v === 'function') el.addEventListener(k.slice(2), v);
        else if (k === 'value') el.value = v;
        else el.setAttribute(k, v === true ? '' : v);
      }
    }
    append(el, children);
    return el;
  }

  function append(el, children) {
    for (const c of children.flat(Infinity)) {
      if (c === null || c === undefined || c === false || c === '') continue;
      el.append(c instanceof Node ? c : document.createTextNode(String(c)));
    }
    return el;
  }

  // Like el.replaceChildren(), but lists are flattened and null / false / '' are left out.
  function fill(el, ...children) {
    el.replaceChildren();
    return append(el, children);
  }

  const SVGNS = 'http://www.w3.org/2000/svg';
  function icon(name, cls) {
    const svg = document.createElementNS(SVGNS, 'svg');
    svg.setAttribute('class', 'ic' + (cls ? ' ' + cls : ''));
    svg.setAttribute('aria-hidden', 'true');
    const use = document.createElementNS(SVGNS, 'use');
    use.setAttribute('href', '/app/static/icons.svg?v=' + version + '#' + name);
    svg.append(use);
    return svg;
  }

  function img(src, alt) {
    const el = h('img', { src, alt: alt || '', loading: 'lazy', decoding: 'async' });
    el.addEventListener('error', () => { el.classList.add('hidden'); });
    return el;
  }

  function markImg() {
    const el = h('img', { src: '/app/static/mark.svg?v=' + version, alt: '', class: 'mark' });
    return el;
  }

  let toastTimer = null;
  function toast(message, bad) {
    document.querySelectorAll('.toast').forEach((t) => t.remove());
    const el = h('div', { class: 'toast' + (bad ? ' bad' : '') }, icon(bad ? 'circle-alert' : 'circle-check'), h('span', {}, message));
    document.body.append(el);
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.remove(), 2600);
    haptic(bad ? 'error' : 'ok');
  }

  function busy(button, on) {
    if (!button) return;
    if (on) {
      button.dataset.label = button.dataset.label || button.innerHTML;
      button.disabled = true;
      fill(button, h('div', { class: 'spinner' }));
    } else {
      button.disabled = false;
      if (button.dataset.label !== undefined) { button.innerHTML = button.dataset.label; delete button.dataset.label; }
    }
  }

  function empty(iconName, title, text, action) {
    return h('div', { class: 'empty' }, h('div', { class: 'ei' }, icon(iconName, 'xl')), h('h3', {}, title),
      text ? h('p', {}, text) : null, action || null);
  }

  function statusChip(status) {
    return h('span', { class: 'st st-' + status }, T('st_' + status));
  }

  function field(label, input, extra) {
    return h('label', { class: 'fld' }, h('span', {}, label, extra ? h('em', {}, extra) : null), input);
  }

  function input(props) { return h('input', Object.assign({ class: 'inp' }, props)); }

  function stepper(value, min, max, onChange, fmt) {
    const label = h('b', {}, fmt(value));
    const minus = h('button', { type: 'button', 'aria-label': '-' }, icon('minus', 's'));
    const plus = h('button', { type: 'button', 'aria-label': '+' }, icon('plus', 's'));
    const sync = () => { minus.disabled = value <= min; plus.disabled = value >= max; label.textContent = fmt(value); };
    minus.onclick = () => { if (value > min) { value -= 1; sync(); haptic('select'); onChange(value); } };
    plus.onclick = () => { if (value < max) { value += 1; sync(); haptic('select'); onChange(value); } };
    sync();
    return h('div', { class: 'stp' }, minus, label, plus);
  }

  function toggle(on, title, sub, onChange) {
    const el = h('button', { type: 'button', class: 'switch' + (on ? ' on' : '') },
      h('div', {}, h('b', {}, title), sub ? h('small', {}, sub) : null), h('span', { class: 'tog' }));
    el.onclick = () => { on = !on; el.classList.toggle('on', on); haptic('select'); onChange(on); };
    return el;
  }

  // ------------------------------------------------------------- sheets

  const layer = () => document.getElementById('layer');
  function sheet({ title, body, footer, onClose }) {
    const back = h('div', { class: 'backdrop' });
    const closeBtn = h('button', { type: 'button', 'aria-label': 'close' }, icon('x', 's'));
    const sb = h('div', { class: 'sb' }, body);
    const box = h('div', { class: 'sheet', role: 'dialog' }, h('div', { class: 'grab' }),
      h('div', { class: 'sh' }, h('b', {}, title || ''), closeBtn), sb, footer ? h('div', { class: 'sf' }, footer) : null);
    let closed = false;
    const ctl = {
      el: box, body: sb,
      close(result) {
        if (closed) return; closed = true;
        back.remove(); box.remove();
        if (onClose) onClose(result);
        sheets.splice(sheets.indexOf(ctl), 1);
        syncBack();
      },
    };
    back.onclick = () => ctl.close();
    closeBtn.onclick = () => ctl.close();
    layer().append(back, box);
    sheets.push(ctl);
    syncBack();
    return ctl;
  }
  const sheets = [];

  function promptText({ title, label, placeholder, okText, required, value, multiline }) {
    return new Promise((resolve) => {
      const area = multiline !== false
        ? h('textarea', { class: 'inp', rows: '3', maxlength: '300', placeholder: placeholder || '' })
        : input({ maxlength: '300', placeholder: placeholder || '' });
      area.value = value || '';
      const ok = h('button', { class: 'btn', type: 'button' }, okText || T('save'));
      let result = null;
      const s = sheet({ title, body: h('div', { class: 'form' }, field(label || '', area)), footer: ok,
        onClose: () => resolve(result) });
      ok.onclick = () => {
        const v = area.value.trim();
        if (required && !v) { area.classList.add('err'); area.focus(); return; }
        result = v; s.close();
      };
      setTimeout(() => area.focus(), 250);
    });
  }

  // ------------------------------------------------------------ calendar

  /* A bottom sheet with months to pick dates.
     range: check-in → check-out; busy: [[from, to), …] nights that are taken;
     minNights / maxNights; single: pick one day. Resolves {checkIn, checkOut} / {day} / null. */
  function pickDates(opts) {
    return new Promise((resolve) => {
      const today = D.today();
      const first = opts.from || today;
      const last = opts.until || D.add(today, (S.boot && S.boot.limits.horizon) || 365);
      const busy = (opts.busy || []).map(([a, b]) => [String(a), String(b)]);
      const minN = opts.minNights || 1;
      const maxN = opts.maxNights || (S.boot && S.boot.limits.max_nights) || 90;
      let ci = opts.checkIn || null, co = opts.checkOut || null;
      const isBusy = (d) => busy.some(([a, b]) => d >= a && d < b);
      const firstBusyAfter = (d) => {
        let best = null;
        for (const [a] of busy) if (a >= d && (!best || a < best)) best = a;
        return best;
      };
      const canIn = (d) => d >= first && d <= last && !isBusy(d);
      const outLimit = () => {
        let lim = D.add(ci, maxN);
        const nb = firstBusyAfter(ci);
        if (nb && nb < lim) lim = nb;
        return lim;
      };

      const inBox = h('button', { class: 'rb', type: 'button' });
      const outBox = h('button', { class: 'rb', type: 'button' });
      const nights = h('div', { class: 'rn' });
      const ok = h('button', { class: 'btn', type: 'button' });
      const months = h('div', {});
      const hint = h('div', { class: 'hint' });
      const head = opts.single ? null : h('div', { class: 'range' }, inBox, nights, outBox);

      function boxes() {
        if (opts.single) return;
        fill(inBox, h('span', {}, T('check_in')), ci ? h('b', {}, D.withDay(ci)) : h('b', { class: 'none' }, T('choose')));
        fill(outBox, h('span', {}, T('check_out')), co ? h('b', {}, D.withDay(co)) : h('b', { class: 'none' }, T('choose')));
        inBox.classList.toggle('on', !ci || (ci && co));
        outBox.classList.toggle('on', !!ci && !co);
        fill(nights, icon('arrow-right', 's'), ci && co ? P(D.diff(ci, co), 'pl_nights') : '');
        hint.textContent = minN > 1 ? T('min_nights_hint', { n: P(minN, 'pl_nights') }) : '';
      }

      function footer() {
        if (opts.single) {
          ok.disabled = !ci; ok.textContent = ci ? T('choose_day', { day: D.withDay(ci) }) : T('choose_day_empty');
          return;
        }
        ok.disabled = !(ci && co);
        ok.textContent = ci && co ? T('choose_n', { n: P(D.diff(ci, co), 'pl_nights') })
          : ci ? T('pick_out') : T('pick_in');
      }

      function dayClass(d) {
        const cls = ['cd'];
        if (d === today) cls.push('today');
        if (opts.single) {
          if (d < first || d > last) cls.push('off');
          if (d === ci) cls.push('rs', 're');
          return cls;
        }
        const pickingOut = ci && !co;
        if (pickingOut) {
          const lim = outLimit();
          if (d <= ci || d > lim) { if (d !== ci && !canIn(d)) cls.push(isBusy(d) ? 'busy' : 'off'); }
          else if (D.diff(ci, d) < minN) cls.push('short');
        } else if (!canIn(d)) cls.push(isBusy(d) && d >= first ? 'busy' : 'off');
        if (ci && d === ci) cls.push('rs');
        if (co && d === co) cls.push('re');
        if (ci && co && d > ci && d < co) cls.push('mid');
        return cls;
      }

      function paint() {
        months.querySelectorAll('[data-d]').forEach((el) => { el.className = dayClass(el.dataset.d).join(' '); });
        boxes(); footer();
      }

      function tap(d) {
        if (opts.single) {
          if (d < first || d > last) return;
          ci = d; haptic('select'); paint(); return;
        }
        if (ci && !co) {
          const lim = outLimit();
          if (d > ci && d <= lim) {
            if (D.diff(ci, d) < minN) { toast(T('min_nights_hint', { n: P(minN, 'pl_nights') }), true); return; }
            co = d; haptic('select'); paint(); return;
          }
        }
        if (!canIn(d)) {
          if (isBusy(d)) toast(T('day_taken'), true);
          return;
        }
        ci = d; co = null; haptic('select'); paint();
      }

      // months from the first selectable one through the horizon
      const start = D.parse(first);
      const end = D.parse(last);
      let y = start.getUTCFullYear(), m = start.getUTCMonth();
      while (y < end.getUTCFullYear() || (y === end.getUTCFullYear() && m <= end.getUTCMonth())) {
        const grid = h('div', { class: 'mgrid' });
        const firstDay = D.iso(new Date(Date.UTC(y, m, 1)));
        for (let i = 0; i < D.wd(firstDay); i++) grid.append(h('div', {}));
        const len = new Date(Date.UTC(y, m + 1, 0)).getUTCDate();
        for (let d = 1; d <= len; d++) {
          const iso = D.iso(new Date(Date.UTC(y, m, d)));
          const cell = h('div', { 'data-d': iso }, h('span', {}, d));
          cell.onclick = () => tap(iso);
          grid.append(cell);
        }
        months.append(h('div', { class: 'month' }, h('h4', {}, D.monthTitle(y, m)), grid));
        m += 1; if (m > 11) { m = 0; y += 1; }
      }

      const wd = h('div', { class: 'wd' }, T('weekdays_short').split(',').map((w) => h('span', {}, w)));
      const legend = busy.length ? h('div', { class: 'legend' },
        h('span', {}, h('i', { class: 'lg-busy' }), T('legend_busy'))) : null;
      let result = null;
      // the chosen days, the hint and the weekdays stay on top while the months scroll
      const top = h('div', { class: 'cal-top' }, head, hint, legend, wd);
      const s = sheet({
        title: opts.title || T('dates_title'),
        body: h('div', {}, top, months),
        footer: ok,
        onClose: () => resolve(result),
      });
      inBox.onclick = () => { ci = null; co = null; paint(); };
      outBox.onclick = () => { if (ci) { co = null; paint(); } };
      ok.onclick = () => {
        result = opts.single ? { day: ci } : { checkIn: ci, checkOut: co };
        s.close(result);
      };
      paint();
      // scroll to the selected month
      const target = ci ? months.querySelector(`[data-d="${ci}"]`) : null;
      if (target) {
        setTimeout(() => {
          const month = target.closest('.month');
          s.body.scrollTop += month.getBoundingClientRect().top - s.body.getBoundingClientRect().top - top.offsetHeight;
        }, 30);
      }
    });
  }

  // -------------------------------------------------------------- photos

  // 75 → «1:15» (whole seconds, as the phone's player counts them)
  function clock(seconds) {
    const s = Math.max(0, Math.floor(seconds || 0));
    return Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0');
  }

  /* Photos, then videos. A video shows its cover with a play button; a tap puts the player in its place
     (on the page, with the phone's own controls), and it pauses when the gallery is swiped on. */
  function gallery(photos, videos) {
    photos = photos || [];
    videos = videos || [];
    const total = photos.length + videos.length;
    if (!total) return h('div', { class: 'gal' }, h('div', { class: 'ph' }, icon('image', 'xl')));
    const box = h('div', { class: 'gal' });
    let shown = 0;
    const playerShown = () => box.classList.toggle('playing', !!slides[shown].querySelector('video'));
    const videoSlide = (v) => {
      const slide = h('div', { class: 'vs' });
      const start = () => {
        const player = h('video', { src: v.v, poster: v.p, controls: true, playsinline: true, 'webkit-playsinline': true, preload: 'auto' });
        fill(slide, player);
        playerShown();
        const playing = player.play();
        if (playing && playing.catch) playing.catch(() => { /* the phone wants another tap */ });
      };
      fill(slide, img(v.p), h('button', { class: 'play', type: 'button', 'aria-label': 'play', onclick: start }, icon('play', 'l')),
        v.dur ? h('span', { class: 'dur' }, clock(v.dur)) : null);
      return slide;
    };
    const slides = [...photos.map((p, i) => img(p.f, String(i + 1))), ...videos.map(videoSlide)];
    const kind = (i) => (i < photos.length ? 'image' : 'play');
    const track = h('div', { class: 'track' }, slides);
    const dots = h('div', { class: 'dots' }, total > 1 ? slides.slice(0, 10).map((_, i) => h('i', { class: i ? '' : 'on' })) : null);
    const count = h('div', { class: 'count' }, icon(kind(0), 's'), '1/' + total);
    track.addEventListener('scroll', () => {
      const i = Math.min(total - 1, Math.max(0, Math.round(track.scrollLeft / track.clientWidth)));
      if (i === shown) return;
      shown = i;
      dots.querySelectorAll('i').forEach((d, j) => d.classList.toggle('on', j === Math.min(i, 9)));
      fill(count, icon(kind(i), 's'), (i + 1) + '/' + total);
      track.querySelectorAll('video').forEach((player) => { if (player.parentNode !== slides[i]) player.pause(); });
      playerShown();
    }, { passive: true });
    return append(box, [track, dots, count]);
  }

  /* Shrink a photo on the phone before uploading (faster, and Telegram keeps up to 2560 px anyway). */
  function shrink(file, maxSide) {
    return new Promise((resolve) => {
      const url = URL.createObjectURL(file);
      const image = new Image();
      image.onload = () => {
        const scale = Math.min(1, maxSide / Math.max(image.naturalWidth, image.naturalHeight));
        const canvas = document.createElement('canvas');
        canvas.width = Math.round(image.naturalWidth * scale);
        canvas.height = Math.round(image.naturalHeight * scale);
        canvas.getContext('2d').drawImage(image, 0, 0, canvas.width, canvas.height);
        URL.revokeObjectURL(url);
        canvas.toBlob((blob) => resolve(blob || file), 'image/jpeg', 0.86);
      };
      image.onerror = () => { URL.revokeObjectURL(url); resolve(file); };
      image.src = url;
    });
  }

  // -------------------------------------------------------------- router

  const routes = [];
  const stack = [];
  let renderToken = 0;
  let current = null;

  function route(pattern, handler) {
    const keys = [];
    const rx = new RegExp('^' + pattern.replace(/:(\w+)/g, (_, k) => { keys.push(k); return '([^/]+)'; }) + '$');
    routes.push({ rx, keys, handler });
  }

  function parseHash() {
    const raw = (location.hash || '#/').slice(1) || '/';
    const cut = raw.indexOf('?');
    let path = cut < 0 ? raw : raw.slice(0, cut);
    try { path = decodeURIComponent(path); } catch (e) { /* keep it as it is */ }
    const query = Object.fromEntries(new URLSearchParams(cut < 0 ? '' : raw.slice(cut + 1)));
    return { path: path || '/', query, raw };
  }

  let replacing = false;
  function go(path, opts = {}) {
    const target = '#' + path;
    if (location.hash === target) { render(); return; }
    if (opts.replace) { replacing = true; location.replace(target); return; }
    location.hash = path;
  }

  function back() {
    if (sheets.length) { sheets[sheets.length - 1].close(); return; }
    if (stack.length > 1) { history.back(); return; }
    go(current && current.parent ? current.parent : (S.adminMode ? '/admin' : '/'), { replace: true });
  }

  function syncBack() {
    if (!tg || !tg.BackButton || !can('6.1')) return;
    const show = sheets.length > 0 || (current && !current.root);
    if (show) tg.BackButton.show(); else tg.BackButton.hide();
  }

  function onHash() {
    const raw = location.hash || '#/';
    if (replacing) { replacing = false; stack[Math.max(stack.length - 1, 0)] = raw; }
    else if (stack.length > 1 && stack[stack.length - 2] === raw) stack.pop();
    else if (stack[stack.length - 1] !== raw) stack.push(raw);
    while (sheets.length) sheets[sheets.length - 1].close();
    render();
  }

  async function render() {
    const token = ++renderToken;
    const { path, query } = parseHash();
    let match = null, params = {};
    for (const r of routes) {
      const m = path.match(r.rx);
      if (m) { match = r; r.keys.forEach((k, i) => { params[k] = m[i + 1]; }); break; }
    }
    if (!match) { go(path.startsWith('/admin') && S.boot.user.is_admin ? '/admin' : '/', { replace: true }); return; }
    const app = document.getElementById('app');
    const slow = setTimeout(() => { if (token === renderToken) fill(app, loadingPage()); }, 120);
    let view;
    try {
      view = await match.handler({ params, query, path });
    } catch (err) {
      view = { el: errorPage(err), root: true, tab: null };
    }
    clearTimeout(slow);
    if (token !== renderToken || !view) return;
    current = view;
    S.adminMode = path.startsWith('/admin');
    const page = view.el;
    const nodes = [page];
    if (view.tab !== null && view.tab !== undefined) nodes.push(tabs(view.tab));
    fill(app, ...nodes);
    window.scrollTo(0, 0);
    headerColor(view.header || null);
    closingGuard(!!view.guard);
    syncBack();
    if (view.after) view.after();
  }

  function loadingPage() {
    return h('div', { class: 'page' }, h('div', { class: 'pad' },
      h('div', { class: 'skel sk-title' }), [1, 2, 3].map(() => h('div', { class: 'skel sk-card' }))));
  }

  function errorPage(err) {
    const retry = h('button', { class: 'btn auto', onclick: () => render() }, icon('refresh-cw', 's'), T('retry'));
    if (err && err.code === 'auth') {
      return h('div', { class: 'page bare' }, empty('lock', T('e_auth_title'), T('e_auth'),
        tg ? h('button', { class: 'btn auto', onclick: () => tg.close() }, T('close_app')) : null));
    }
    if (err && err.code === 'not_found') {
      return h('div', { class: 'page' }, empty('circle-help', T('e_not_found_title'), T('e_not_found'),
        h('button', { class: 'btn auto', onclick: () => go(S.adminMode ? '/admin' : '/') }, T('to_home'))));
    }
    return h('div', { class: 'page' }, empty('circle-alert', T('e_title'), errorText(err), retry));
  }

  // ---------------------------------------------------------------- tabs

  const CLIENT_TABS = [
    ['/', 'house', 'tab_houses'], ['/apartments', 'building-2', 'tab_apartments'], ['/transfer', 'car', 'tab_transfer'],
    ['/orders', 'receipt', 'tab_orders'], ['/more', 'menu', 'tab_more'],
  ];
  const ADMIN_TABS = [
    ['/admin', 'layout-dashboard', 'atab_today'], ['/admin/bookings', 'calendar-check', 'atab_bookings'],
    ['/admin/calendar', 'calendar-range', 'atab_calendar'], ['/admin/houses', 'house', 'atab_houses'],
    ['/admin/more', 'menu', 'atab_more'],
  ];

  function tabs(active) {
    const list = active.startsWith('/admin') ? ADMIN_TABS : CLIENT_TABS;
    return h('nav', { class: 'tabs' }, list.map(([path, ic, key]) => {
      let dot = null;
      if (path === '/admin/bookings' && S.adminCounts.pending) dot = h('span', { class: 'dot' }, S.adminCounts.pending);
      const more = (S.adminCounts.requests || 0) + (S.adminCounts.channel || 0);
      if (path === '/admin/more' && more) dot = h('span', { class: 'dot' }, more);
      return h('button', { class: 'tab' + (path === active ? ' on' : ''), type: 'button',
        onclick: () => { haptic('select'); if (path === active) { window.scrollTo({ top: 0, behavior: 'smooth' }); return; } stack.length = 0; go(path); } },
      icon(ic), h('span', {}, T(key)), dot);
    }));
  }

  // ---------------------------------------------------------------- start

  async function start() {
    theme();
    if (tg) {
      try {
        tg.ready();
        tg.expand();
        if (can('7.7') && tg.disableVerticalSwipes) tg.disableVerticalSwipes();
        tg.onEvent('themeChanged', theme);
        if (tg.BackButton) tg.BackButton.onClick(back);
        if (can('8.0')) {
          const changed = () => { syncScreen(); if (current && /\/more$/.test(parseHash().path)) render(); };
          tg.onEvent('fullscreenChanged', changed);
          tg.onEvent('fullscreenFailed', changed);
          syncScreen();
          if (bigScreen.able() && bigScreen.wanted() && !tg.isFullscreen) tg.requestFullscreen();
        }
      } catch (e) { /* older apps */ }
    }
    window.addEventListener('hashchange', onHash);
    // a screen that lays itself out by the window's width (the calendar) redraws when the window grows or shrinks
    let resizing = 0;
    window.addEventListener('resize', () => {
      clearTimeout(resizing);
      resizing = setTimeout(() => { if (current && current.onResize) current.onResize(); }, 250);
    });
    try {
      const boot = await api('boot');
      S.boot = boot; S.texts = boot.texts; S.lang = boot.user.lang;
      document.documentElement.lang = S.lang.slice(0, 2);
    } catch (err) {
      S.texts = FALLBACK;
      const app = document.getElementById('app');
      const inside = !!(tg && tg.initData);
      fill(app, h('div', { class: 'page bare' }, empty(inside ? 'circle-alert' : 'send',
        inside ? FALLBACK.e_title : FALLBACK.e_auth_title, inside ? FALLBACK.e_server : FALLBACK.e_auth,
        inside ? h('button', { class: 'btn auto', onclick: () => location.reload() }, FALLBACK.retry) : null)));
      return;
    }
    if (!S.boot.open && !S.boot.user.is_admin) {
      document.getElementById('app').replaceChildren(closedPage());
      return;
    }
    history.replaceState(null, '', location.pathname + location.search + '#' + firstScreen());
    stack.push(location.hash);
    await render();
  }

  /* The screen to open first. Bot buttons put it in «?r=/order/b/12» (Telegram writes its own data after «#»);
     t.me/<bot>?startapp=order_b_12 links bring it as start_param. */
  function firstScreen() {
    const hash = location.hash || '';
    if (hash.startsWith('#/') && !/tgWebApp/.test(hash)) return hash.slice(1); // a reload: stay where we were
    const wanted = new URLSearchParams(location.search).get('r');
    if (wanted && wanted.startsWith('/')) return wanted;
    const startParam = tg && tg.initDataUnsafe && tg.initDataUnsafe.start_param;
    const m = /^(order|house|apartment)_([bst]_)?(\d+)$/.exec(startParam || '');
    if (m && m[1] === 'order' && m[2]) return '/order/' + m[2][0] + '/' + m[3];
    if (m && m[1] !== 'order') return '/' + m[1] + '/' + m[3];
    if (startParam === 'admin' && S.boot.user.is_admin) return '/admin';
    return '/';
  }

  function closedPage() {
    return h('div', { class: 'page bare' },
      h('div', { class: 'hero' }, h('div', { class: 'top' }, markImg(), h('div', { class: 'brand' }, S.boot.brand))),
      empty('hourglass', T('closed_title'), T('closed_text'),
        tg ? h('button', { class: 'btn auto', onclick: () => tg.close() }, T('back_to_bot')) : null));
  }

  async function setLang(lang) {
    const data = await api('lang', { body: { lang } });
    S.texts = data.texts; S.lang = data.lang; S.boot.user.lang = data.lang; S.boot.info = data.info;
    document.documentElement.lang = S.lang.slice(0, 2);
  }

  // Shown if the server can't be reached at all (no texts yet).
  const FALLBACK = {
    e_title: 'Xatolik / Ошибка', e_server: "Serverga ulanib bo'lmadi. Keyinroq urinib ko'ring. / Не удалось подключиться к серверу.",
    e_auth_title: 'Telegram', e_auth: "Ilovani Telegram ichidagi bot orqali oching. / Откройте приложение через бота в Telegram.",
    retry: 'Qayta urinish / Повторить',
  };

  // Saved between screens of one visit: what the client searched for.
  const store = {
    get(key, def) { try { const v = sessionStorage.getItem('h:' + key); return v === null ? def : JSON.parse(v); } catch (e) { return def; } },
    set(key, v) { try { sessionStorage.setItem('h:' + key, JSON.stringify(v)); } catch (e) { /* */ } },
  };

  return {
    tg, S, version, can, bigScreen, haptic, openLink, confirm, alertBox, requestContact, requestWrite, closingGuard, api, upload,
    ApiError, errorText, T, P, money, D, h, append, fill, icon, img, markImg, toast, busy, empty, statusChip, field, input, stepper,
    toggle, sheet, promptText, pickDates, gallery, clock, shrink, route, go, back, render, start, setLang, store, parseHash,
  };
})();
