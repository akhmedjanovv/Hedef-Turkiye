/* Hedef Mini App — client screens: houses, apartments, transfer, orders, more. */
'use strict';

(() => {
  const {
    S, T, P, D, h, fill, icon, img, api, go, route, money, toast, busy, empty, statusChip, field, input, stepper, sheet,
    pickDates, gallery, store, haptic, openLink, confirm, requestContact, requestWrite, errorText, toggle, bigScreen,
  } = H;

  const AMENITY_ICONS = {
    wifi: 'wifi', kitchen: 'utensils', washer: 'washing-machine', ac: 'snowflake', heating: 'flame', tv: 'tv',
    parking: 'square-parking', elevator: 'arrow-up-down', balcony: 'sun', dishwasher: 'sparkles', iron: 'shirt',
    hairdryer: 'wind', crib: 'baby', workspace: 'laptop', furnished: 'sofa',
  };
  const AUDIENCE_ICONS = { student: 'graduation-cap', family: 'users', other: 'user' };

  // ------------------------------------------------------------ the search

  function search() {
    const s = Object.assign({ district: '', audience: '', checkIn: null, checkOut: null, guests: 2, pmin: 0, pmax: 0, rooms: 0 }, store.get('search', {}));
    if (s.checkIn && (!D.valid(s.checkIn) || s.checkIn < D.today())) { s.checkIn = null; s.checkOut = null; }
    return s;
  }
  const saveSearch = (s) => store.set('search', s);

  function stayQuery(s) {
    const q = new URLSearchParams();
    if (s.checkIn && s.checkOut) { q.set('in', s.checkIn); q.set('out', s.checkOut); }
    if (s.guests) q.set('g', s.guests);
    if (s.district) q.set('district', s.district);
    if (s.audience) q.set('audience', s.audience);
    return q.toString();
  }

  function fromQuery(query) {
    const s = search();
    if (D.valid(query.in) && D.valid(query.out) && query.in < query.out) { s.checkIn = query.in; s.checkOut = query.out; }
    if (query.g) s.guests = Math.max(1, Math.min(20, parseInt(query.g, 10) || 2));
    if (query.district !== undefined) s.district = query.district;
    if (query.audience !== undefined) s.audience = query.audience;
    return s;
  }

  function datesButton(s, onPick, opts = {}) {
    const box = h('button', { class: 'dates', type: 'button' });
    const paint = () => {
      const n = s.checkIn && s.checkOut ? D.diff(s.checkIn, s.checkOut) : 0;
      fill(box,
        h('div', {}, h('div', { class: 'k' }, icon('log-in', 's'), T('check_in')),
          s.checkIn ? [h('div', { class: 'v' }, D.short(s.checkIn)), h('div', { class: 'w' }, D.day(s.checkIn))]
            : h('div', { class: 'v none' }, T('choose'))),
        h('div', { class: 'nn' }, icon('calendar', 's'), n ? P(n, 'pl_nights') : T('dates_word')),
        h('div', {}, h('div', { class: 'k' }, T('check_out'), icon('log-out', 's')),
          s.checkOut ? [h('div', { class: 'v' }, D.short(s.checkOut)), h('div', { class: 'w' }, D.day(s.checkOut))]
            : h('div', { class: 'v none' }, T('choose'))));
    };
    box.onclick = async () => {
      const r = await pickDates({ checkIn: s.checkIn, checkOut: s.checkOut, minNights: opts.minNights || S.boot.limits.min_nights,
        busy: opts.busy, title: opts.title });
      if (r && r.checkIn && r.checkOut) { s.checkIn = r.checkIn; s.checkOut = r.checkOut; paint(); onPick && onPick(); }
    };
    paint();
    box.repaint = paint;
    return box;
  }

  // ------------------------------------------------------------------ home

  function hero() {
    const user = S.boot.user;
    const first = (user.name || '').split(' ')[0];
    const lang = h('button', { class: 'pill', type: 'button', onclick: () => langSheet() }, icon('globe', 's'), T('lang_short'));
    const admin = user.is_admin ? h('button', { class: 'pill gold', type: 'button', onclick: () => go('/admin') },
      icon('layout-dashboard', 's'), T('admin_short')) : null;
    return h('div', { class: 'hero' },
      h('div', { class: 'top' }, H.markImg(), h('div', { class: 'brand grow' }, S.boot.brand,
        h('small', {}, T('brand_sub'))), admin, lang),
      h('h2', {}, first ? T('hello_name', { name: first }) : T('hello')),
      h('p', {}, T('hero_sub')));
  }

  function chipRow(values, selected, label, onChange, opts = {}) {
    const row = h('div', { class: 'chips' + (opts.wrap ? ' wrapped' : '') });
    const paint = () => fill(row, ...values.map(([value, text, ic]) => h('button', {
      type: 'button', class: 'chip' + (value === selected ? ' on' : ''),
      onclick: () => { selected = value === selected && opts.toggle ? '' : value; haptic('select'); paint(); onChange(selected); },
    }, ic ? icon(ic) : null, text)));
    paint();
    return h('div', {}, label ? h('div', { class: 'label' }, label, opts.note ? h('span', {}, opts.note) : null) : null, row);
  }

  function searchCard(s) {
    const districts = [['', T('all_districts')], ...S.boot.districts.map((d) => [d, d])];
    const audiences = S.boot.audiences.map((a) => [a, T('aud_' + a), AUDIENCE_ICONS[a]]);
    const go2 = h('button', { class: 'btn', type: 'button' }, icon('search', 's'), T('find_houses'));
    const dates = datesButton(s, () => saveSearch(s));
    go2.onclick = async () => {
      if (!(s.checkIn && s.checkOut)) {
        const r = await pickDates({ minNights: S.boot.limits.min_nights });
        if (!(r && r.checkIn && r.checkOut)) return;
        s.checkIn = r.checkIn; s.checkOut = r.checkOut; dates.repaint();
      }
      saveSearch(s);
      go('/houses?' + stayQuery(s));
    };
    return h('div', { class: 'card search' },
      h('div', { class: 'seg' },
        h('button', { class: 'on', type: 'button' }, icon('house', 's'), T('seg_houses')),
        h('button', { type: 'button', onclick: () => go('/apartments') }, icon('building-2', 's'), T('seg_apartments'))),
      chipRow(districts, s.district, T('district'), (v) => { s.district = v; saveSearch(s); }),
      chipRow(audiences, s.audience, T('who_for'), (v) => { s.audience = v; saveSearch(s); }, { toggle: true, note: T('optional') }),
      h('div', {}, h('div', { class: 'label' }, T('dates_label')), dates),
      h('div', { class: 'stepper' }, h('div', { class: 'k' }, icon('users'), T('guests')),
        stepper(s.guests, 1, S.boot.limits.max_guests, (v) => { s.guests = v; saveSearch(s); }, (v) => P(v, 'pl_people'))),
      go2,
      h('div', { class: 'note' }, icon('key-round', 's'), h('span', {}, T('whole_note', { n: P(S.boot.limits.min_nights, 'pl_nights') }))));
  }

  function steps() {
    return h('div', { class: 'group' }, [['calendar-days', 'how_1'], ['send', 'how_2'], ['badge-check', 'how_3']].map(([ic, key], i) =>
      h('div', { class: 'item' }, h('div', { class: 'ii' + (i === 2 ? ' gold' : '') }, icon(ic, 's')),
        h('div', { class: 'grow' }, h('b', {}, T(key + '_t')), h('small', {}, T(key + '_s'))))));
  }

  route('/', async () => {
    const s = search();
    const el = h('div', { class: 'page list home' }, hero(), searchCard(s),
      h('div', { class: 'quick' },
        h('button', { class: 'q', type: 'button', onclick: () => go('/transfer') }, h('div', { class: 'qi' }, icon('plane-landing')),
          h('div', {}, h('b', {}, T('q_transfer')), h('span', {}, T('q_transfer_s')))),
        h('button', { class: 'q', type: 'button', onclick: () => go('/houses') }, h('div', { class: 'qi gold' }, icon('house')),
          h('div', {}, h('b', {}, T('q_all_houses')), h('span', {}, T('q_all_houses_s'))))),
      h('div', { class: 'section-title' }, h('b', {}, T('how_title'))), steps());
    return { el, tab: '/', root: true, header: '#11493C' };
  });

  // --------------------------------------------------------------- results

  function placeCard(p, opts = {}) {
    const cover = p.photos && p.photos[0];
    const facts = [];
    if (p.kind === 'hostel') {
      if (p.max_guests) facts.push(h('span', {}, icon('users'), T('up_to_guests', { n: p.max_guests })));
      if (p.bedrooms) facts.push(h('span', {}, icon('bed-double'), P(p.bedrooms, 'pl_bedrooms')));
      if (p.bathrooms) facts.push(h('span', {}, icon('bath'), P(p.bathrooms, 'pl_bathrooms')));
    } else {
      if (p.layout) facts.push(h('span', {}, icon('layers'), p.layout));
      if (p.area) facts.push(h('span', {}, icon('ruler'), p.area + ' m²'));
      if (p.floor) facts.push(h('span', {}, icon('building'), p.floor === '0' ? T('floor_ground') : T('floor_n', { n: p.floor })));
    }
    const priceLeft = p.kind === 'hostel'
      ? h('div', { class: 'pper' }, h('b', {}, money(p.price)), ' / ' + T('night'), h('div', { class: 'muted' }, T('min_n', { n: P(p.min_nights, 'pl_nights') })))
      : h('div', { class: 'pper' }, h('b', {}, money(p.price)), ' / ' + T('month'), p.deposit ? h('div', { class: 'muted' }, T('deposit_n', { n: money(p.deposit) })) : null);
    const right = p.total
      ? h('div', { class: 'ptot' }, h('b', {}, money(p.total)), h('span', {}, T('for_n', { n: P(p.nights, 'pl_nights') })))
      : p.kind === 'apartment' && p.available_from ? h('div', { class: 'ptot' }, h('span', {}, T('available_from')), h('b', { class: 'nowrap' }, D.short(p.available_from))) : null;
    return h('button', { class: 'card pc', type: 'button', onclick: opts.onclick },
      h('div', { class: 'pimg' }, cover ? img(cover.t) : h('div', { class: 'ph' }, icon(p.kind === 'hostel' ? 'house' : 'building-2', 'xl')),
        opts.badge ? h('div', { class: 'badge' }, icon('circle-check', 's'), opts.badge) : null,
        p.photo_count > 1 || p.video_count ? h('div', { class: 'count' }, p.photo_count > 1 ? [icon('image', 's'), p.photo_count] : null,
          p.video_count ? [icon('play', 's' + (p.photo_count > 1 ? ' gap' : '')), p.video_count] : null) : null),
      h('div', { class: 'pb' }, h('div', { class: 'pn' }, p.name),
        p.district ? h('div', { class: 'pl' }, icon('map-pin'), p.district) : null,
        facts.length ? h('div', { class: 'facts' }, facts) : null,
        h('div', { class: 'pr' }, priceLeft, right)));
  }

  // ------------------------------------------------- filter: price and rooms
  // The houses found for the dates are filtered on the phone: the list is short, and the sheet can say at
  // once how many houses fit. The filter is kept with the search, so it stays when the dates change.
  function readFilter(query, s) {
    const from = ['pmin', 'pmax', 'rooms'].some((k) => query[k] !== undefined) ? query : s;
    const n = (v) => { const x = parseInt(v, 10); return Number.isFinite(x) && x > 0 ? Math.min(x, 1000000) : 0; };
    const f = { pmin: n(from.pmin), pmax: n(from.pmax), rooms: Math.min(4, n(from.rooms)) };
    if (f.pmin && f.pmax && f.pmin > f.pmax) { f.pmin = 0; f.pmax = 0; }
    return f;
  }
  function filterQuery(f) {
    const q = new URLSearchParams();
    if (f.pmin) q.set('pmin', f.pmin);
    if (f.pmax) q.set('pmax', f.pmax);
    if (f.rooms) q.set('rooms', f.rooms);
    return q.toString();
  }
  const fits = (p, f) => (!f.pmin || p.price >= f.pmin) && (!f.pmax || p.price <= f.pmax) && (!f.rooms || (p.bedrooms || 0) >= f.rooms);
  const priceText = (f) => (f.pmin && f.pmax ? money(f.pmin) + ' – ' + money(f.pmax) : f.pmin ? T('flt_from', { n: money(f.pmin) }) : T('flt_upto', { n: money(f.pmax) }));

  function filterSheet(items, f, onApply) {
    const prices = items.map((p) => p.price);
    const lo = Math.floor(Math.min(...prices) / 5) * 5;
    const hi = Math.max(lo + 5, Math.ceil(Math.max(...prices) / 5) * 5);
    const clamp = (x) => Math.min(hi, Math.max(lo, x));
    const draft = { pmin: clamp(f.pmin || lo), pmax: clamp(f.pmax || hi), rooms: f.rooms };
    if (draft.pmin >= draft.pmax) { draft.pmin = lo; draft.pmax = hi; } // what was chosen before is out of today's range
    const result = () => ({ pmin: draft.pmin > lo ? draft.pmin : 0, pmax: draft.pmax < hi ? draft.pmax : 0, rooms: draft.rooms });
    const value = h('b', { class: 'fval' });
    const BUCKETS = 18;
    const counts = new Array(BUCKETS).fill(0);
    for (const x of prices) counts[Math.min(BUCKETS - 1, Math.floor(((x - lo) / (hi - lo)) * BUCKETS))] += 1;
    const top = Math.max(...counts);
    const bars = counts.map((c) => { const bar = h('i'); bar.style.height = (c ? 18 + (82 * c) / top : 6) + '%'; return bar; });
    const band = h('div', { class: 'band' });
    const from = h('input', { type: 'range', min: lo, max: hi, step: 5, 'aria-label': T('flt_price') });
    const to = h('input', { type: 'range', min: lo, max: hi, step: 5, 'aria-label': T('flt_price') });
    from.value = draft.pmin; to.value = draft.pmax;
    from.oninput = () => { if (+from.value > draft.pmax - 5) from.value = draft.pmax - 5; draft.pmin = +from.value; paint(); };
    to.oninput = () => { if (+to.value < draft.pmin + 5) to.value = draft.pmin + 5; draft.pmax = +to.value; paint(); };
    const seg = h('div', { class: 'seg rooms' });
    const show = h('button', { class: 'btn', type: 'button', onclick: () => { ctl.close(); onApply(result()); } });
    const clear = h('button', { class: 'btn line', type: 'button', onclick: () => {
      draft.pmin = lo; draft.pmax = hi; draft.rooms = 0; from.value = lo; to.value = hi; paint(); haptic('select');
    } }, T('flt_clear'));
    function paint() {
      value.textContent = money(draft.pmin) + ' — ' + money(draft.pmax);
      const share = (x) => (x - lo) / (hi - lo);
      band.style.left = 'calc(14px + (100% - 28px) * ' + share(draft.pmin) + ')';
      band.style.right = 'calc(14px + (100% - 28px) * ' + (1 - share(draft.pmax)) + ')';
      bars.forEach((bar, i) => {
        const start = lo + ((hi - lo) * i) / BUCKETS;
        bar.classList.toggle('on', start + (hi - lo) / BUCKETS > draft.pmin && start <= draft.pmax);
      });
      fill(seg, ...[0, 1, 2, 3, 4].map((n) => h('button', { type: 'button', class: draft.rooms === n ? 'on' : '',
        onclick: () => { draft.rooms = n; paint(); haptic('select'); } }, n ? n + '+' : T('flt_any'))));
      const n = items.filter((p) => fits(p, result())).length;
      show.textContent = n ? T('flt_show', { n }) : T('flt_show_none');
      show.disabled = !n;
    }
    const ctl = sheet({
      title: T('flt_title'),
      body: [
        h('div', { class: 'fsec' }, h('div', { class: 'flabel' }, h('b', {}, T('flt_price_night')), h('span', {}, T('flt_price_hint'))), value,
          h('div', { class: 'hist' }, bars),
          h('div', { class: 'range2' }, h('div', { class: 'track' }), band, from, to),
          h('div', { class: 'fends' }, h('span', {}, money(lo)), h('span', {}, money(hi)))),
        h('div', { class: 'fsec' }, h('div', { class: 'flabel' }, h('b', {}, T('flt_rooms_label'))), seg),
      ],
      footer: h('div', { class: 'fbtns' }, clear, show),
    });
    paint();
  }

  route('/houses', async ({ query }) => {
    const s = fromQuery(query);
    const f = readFilter(query, s);
    Object.assign(s, f);
    const dated = !!(s.checkIn && s.checkOut);
    saveSearch(s);
    const data = await api('houses?' + stayQuery(s));
    const summary = dated ? D.short(s.checkIn) + ' — ' + D.short(s.checkOut) + ' · ' + P(D.diff(s.checkIn, s.checkOut), 'pl_nights') : T('any_dates');
    const sub = [P(s.guests, 'pl_people'), s.district || T('all_districts'), s.audience ? T('aud_' + s.audience) : null].filter(Boolean).join(' · ');
    const edit = h('button', { class: 'btn soft xs auto', type: 'button', onclick: () => go('/') }, icon('sliders-horizontal', 's'), T('change'));
    const items = data.items.filter((p) => fits(p, f));
    const filtered = !!(f.pmin || f.pmax || f.rooms);
    const apply = (next) => {
      Object.assign(s, { pmin: next.pmin || 0, pmax: next.pmax || 0, rooms: next.rooms || 0 });
      saveSearch(s);
      go('/houses?' + [stayQuery(s), filterQuery(s)].filter(Boolean).join('&'), { replace: true });
    };
    const openFilter = () => filterSheet(data.items, f, apply);
    const drop = (part) => h('span', { class: 'clr', role: 'button', 'aria-label': 'clear', onclick: (e) => {
      e.stopPropagation(); apply(Object.assign({}, f, part));
    } }, icon('x'));
    const chips = data.items.length > 1 || (filtered && data.items.length) ? h('div', { class: 'chips px16 fchips' },
      h('button', { class: 'chip ico' + (filtered ? ' on' : ''), type: 'button', 'aria-label': T('flt_title'), onclick: openFilter }, icon('sliders-horizontal'),
        filtered ? h('span', { class: 'cnt' }, (f.pmin || f.pmax ? 1 : 0) + (f.rooms ? 1 : 0)) : null),
      h('button', { class: 'chip' + (f.pmin || f.pmax ? ' on' : ''), type: 'button', onclick: openFilter }, icon('banknote'),
        f.pmin || f.pmax ? [priceText(f), drop({ pmin: 0, pmax: 0 })] : [T('flt_price'), icon('chevron-down', 'dd')]),
      h('button', { class: 'chip' + (f.rooms ? ' on' : ''), type: 'button', onclick: openFilter }, icon('bed-double'),
        f.rooms ? [T('flt_rooms_n', { n: f.rooms }), drop({ rooms: 0 })] : [T('flt_rooms'), icon('chevron-down', 'dd')])) : null;
    const list = h('div', { class: 'cards' }, items.map((p) => placeCard(p, {
      badge: dated ? T('free') : null,
      onclick: () => go('/house/' + p.id + '?' + stayQuery(s)),
    })));
    let body;
    if (items.length) {
      body = [h('div', { class: 'found' }, h('span', {}, dated ? T('found_free', { n: items.length }) : T('found_all', { n: items.length })),
        h('span', { class: 'muted' }, T('sorted_price'))), list];
    } else if (data.items.length) {
      body = [empty('sliders-horizontal', T('flt_none_title'), T('flt_none_text')),
        h('div', { class: 'pad' }, h('div', { class: 'btns' }, h('button', { class: 'btn soft', type: 'button', onclick: openFilter }, icon('sliders-horizontal', 's'), T('flt_change')),
          h('button', { class: 'btn line', type: 'button', onclick: () => apply({}) }, T('flt_reset'))))];
    } else {
      const actions = h('div', { class: 'btns' });
      for (const l of data.longer || []) {
        actions.append(h('button', { class: 'btn soft', type: 'button', onclick: () => {
          s.checkOut = D.add(s.checkIn, l.min_nights); saveSearch(s); go('/houses?' + stayQuery(s), { replace: true });
        } }, T('longer_try', { name: l.name, n: P(l.min_nights, 'pl_nights') })));
      }
      actions.append(h('button', { class: 'btn' + ((data.longer || []).length ? ' line' : ''), type: 'button', onclick: async () => {
        const r = await pickDates({ checkIn: s.checkIn, checkOut: s.checkOut, minNights: S.boot.limits.min_nights });
        if (r && r.checkIn && r.checkOut) { s.checkIn = r.checkIn; s.checkOut = r.checkOut; saveSearch(s); go('/houses?' + stayQuery(s), { replace: true }); }
      } }, icon('calendar', 's'), T('other_dates')));
      if (s.district || s.audience) {
        actions.append(h('button', { class: 'btn line', type: 'button', onclick: () => {
          s.district = ''; s.audience = ''; saveSearch(s); go('/houses?' + stayQuery(s), { replace: true });
        } }, T('everywhere')));
      }
      body = [empty('house', dated ? T('none_free_title') : T('no_houses_title'), dated ? T('none_free_text') : T('no_houses_text')),
        h('div', { class: 'pad' }, actions)];
    }
    const el = h('div', { class: 'page list' },
      h('div', { class: 'fbar' }, h('div', { class: 'grow' }, h('b', {}, summary), h('span', { class: 'ellipsis' }, sub)), edit),
      chips, body);
    return { el, tab: '/', parent: '/' };
  });

  // ----------------------------------------------------------- house page

  function overlapsBusy(busy, a, b) { return busy.some(([x, y]) => a < String(y) && b > String(x)); }

  route('/house/:id', async ({ params, query }) => {
    const p = await api('houses/' + params.id);
    const s = fromQuery(query);
    if (s.guests > (p.max_guests || 20)) s.guests = p.max_guests || s.guests;
    const sumBox = h('div', { class: 'sum' });
    const bookBtn = h('button', { class: 'btn auto', type: 'button' });
    const status = h('div', {});
    const datesBox = datesButton(s, () => { saveSearch(s); paint(); }, { busy: p.busy, minNights: p.min_nights, title: p.name });

    function paint() {
      const n = s.checkIn && s.checkOut ? D.diff(s.checkIn, s.checkOut) : 0;
      let ok = n > 0;
      fill(status);
      if (n) {
        if (overlapsBusy(p.busy, s.checkIn, s.checkOut)) { ok = false; status.append(h('div', { class: 'note bad' }, icon('calendar-x', 's'), T('dates_busy'))); }
        else if (n < p.min_nights) { ok = false; status.append(h('div', { class: 'note warn' }, icon('hourglass', 's'), T('min_nights_hint', { n: P(p.min_nights, 'pl_nights') }))); }
        else status.append(h('div', { class: 'note ok' }, icon('circle-check', 's'), T('dates_free')));
      }
      fill(sumBox, ok ? h('b', {}, money(p.price * n)) : h('b', {}, money(p.price), h('span', { class: 'muted' }, ' / ' + T('night'))),
        h('span', {}, ok ? T('for_n', { n: P(n, 'pl_nights') }) + ' · ' + P(s.guests, 'pl_people') : T('min_n', { n: P(p.min_nights, 'pl_nights') })));
      bookBtn.textContent = ok ? T('book') : T('choose_dates');
      bookBtn.onclick = ok ? () => go('/book/' + p.id + '?' + stayQuery(s)) : () => datesBox.click();
    }
    paint();

    const stats = [];
    stats.push(h('div', { class: 'stat' }, icon('users'), h('b', {}, p.max_guests || '—'), h('span', {}, T('stat_guests'))));
    stats.push(h('div', { class: 'stat' }, icon('door-open'), h('b', {}, p.bedrooms || '—'), h('span', {}, T('stat_bedrooms'))));
    stats.push(h('div', { class: 'stat' }, icon('bed-double'), h('b', {}, p.beds || '—'), h('span', {}, T('stat_beds'))));
    stats.push(h('div', { class: 'stat' }, icon(p.area ? 'ruler' : 'bath'), h('b', {}, p.area ? p.area + ' m²' : (p.bathrooms || '—')), h('span', {}, T(p.area ? 'stat_area' : 'stat_baths'))));

    const el = h('div', { class: 'page bar' }, gallery(p.photos, p.videos),
      h('div', { class: 'sheet-top' }, h('h1', {}, p.name),
        p.district ? h('div', { class: 'pl' }, icon('map-pin'), p.district, ' · ', T('exact_after')) : null,
        h('div', { class: 'tags', style: null }, h('span', { class: 'tag brand' }, icon('key-round', 's'), T('whole_house')),
          p.audience.length < 3 ? p.audience.map((a) => h('span', { class: 'tag gold' }, icon(AUDIENCE_ICONS[a], 's'), T('aud_' + a))) : null),
        h('div', { class: 'stats' }, stats)),
      h('div', { class: 'block' }, h('h3', {}, T('your_dates')), datesBox, h('div', { class: 'mt8' }, status),
        h('div', { class: 'stepper mt12' }, h('div', { class: 'k' }, icon('users'), T('guests')),
          stepper(s.guests, 1, p.max_guests || S.boot.limits.max_guests, (v) => { s.guests = v; saveSearch(s); paint(); }, (v) => P(v, 'pl_people')))),
      h('div', { class: 'block' }, h('h3', {}, T('rules')),
        h('dl', { class: 'kv' },
          h('dt', {}, T('check_in')), h('dd', {}, T('from_time', { time: p.check_in_time })),
          h('dt', {}, T('check_out')), h('dd', {}, T('until_time', { time: p.check_out_time })),
          h('dt', {}, T('min_stay')), h('dd', {}, P(p.min_nights, 'pl_nights')),
          h('dt', {}, T('price_night')), h('dd', {}, money(p.price)))),
      p.description ? h('div', { class: 'block' }, h('h3', {}, T('about')), h('p', { class: 'about' }, p.description)) : null,
      p.amenities.length ? h('div', { class: 'block' }, h('h3', {}, T('amenities')),
        h('div', { class: 'amen' }, p.amenities.map((a) => h('span', {}, icon(AMENITY_ICONS[a] || 'check'), T('am_' + a))))) : null,
      h('div', { class: 'bar-bottom' }, sumBox, bookBtn));
    return { el, tab: null, parent: '/houses?' + stayQuery(s) };
  });

  // ------------------------------------------------------------- the form

  function contactFields(saved) {
    const name = input({ value: saved.name || '', maxlength: '60', autocomplete: 'name', placeholder: T('name_ph') });
    const phone = input({ value: saved.phone || '', maxlength: '32', type: 'tel', autocomplete: 'tel', placeholder: '+90 5xx xxx xx xx' });
    const share = H.can('6.9') ? h('button', { class: 'btn soft sm auto', type: 'button', onclick: async () => {
      const number = await requestContact();
      if (number) { phone.value = number.startsWith('+') ? number : '+' + number; phone.classList.remove('err'); toast(T('phone_got')); }
    } }, icon('phone', 's'), T('my_number')) : null;
    return {
      name, phone,
      nodes: [field(T('your_name'), name), field(T('phone'), h('div', { class: 'inp-row' }, phone, share))],
      check() {
        let ok = true;
        if (name.value.trim().length < 2) { name.classList.add('err'); ok = false; } else name.classList.remove('err');
        if (!/^\+?[\d\s()-]{7,20}$/.test(phone.value.trim())) { phone.classList.add('err'); ok = false; } else phone.classList.remove('err');
        if (!ok) toast(T('fill_contacts'), true);
        return ok;
      },
    };
  }

  function savedContact() { return { name: S.boot.user.contact_name || S.boot.user.name, phone: S.boot.user.phone || '' }; }

  async function ensureWrite() {
    if (S.boot.user.can_message) return;
    const ok = await requestWrite();
    if (ok) S.boot.user.can_message = true;
  }

  async function submitWith(button, fn) {
    busy(button, true);
    try { await fn(); } catch (err) { busy(button, false); toast(errorText(err), true); return false; }
    return true;
  }

  route('/book/:id', async ({ params, query }) => {
    const p = await api('houses/' + params.id);
    const s = fromQuery(query);
    if (!(s.checkIn && s.checkOut)) { go('/house/' + p.id, { replace: true }); return null; }
    const n = D.diff(s.checkIn, s.checkOut);
    const totalB = h('b', {}, money(p.price * n));
    const contact = contactFields(savedContact());
    const comment = h('textarea', { class: 'inp', rows: '3', maxlength: String(S.boot.limits.comment), placeholder: T('comment_ph') });
    const send = h('button', { class: 'btn', type: 'button' }, icon('send', 's'), T('send_request'));
    const guestsLabel = h('dd', {}, P(s.guests, 'pl_people'));
    send.onclick = async () => {
      if (!contact.check()) return;
      await ensureWrite();
      await submitWith(send, async () => {
        const b = await api('bookings', { body: {
          house_id: p.id, check_in: s.checkIn, check_out: s.checkOut, guests: s.guests,
          name: contact.name.value, phone: contact.phone.value, comment: comment.value,
        } });
        S.boot.user.contact_name = contact.name.value; S.boot.user.phone = b.phone;
        haptic('ok');
        go('/order/b/' + b.id + '?new=1', { replace: true });
      });
    };
    const el = h('div', { class: 'page bar' },
      h('div', { class: 'title-bar' }, h('div', {}, h('h1', {}, T('booking_title')), h('div', { class: 'sub' }, T('booking_sub')))),
      h('div', { class: 'pad' }, h('div', { class: 'card pad' },
        h('div', { class: 'summary' }, h('div', { class: 'th' }, p.photos[0] ? img(p.photos[0].t) : icon('house', 'l')),
          h('div', { class: 'grow' }, h('b', {}, p.name), h('div', { class: 'pl' }, icon('map-pin'), p.district || '—'),
            h('span', { class: 'tag brand mt6' }, icon('key-round', 's'), T('whole_house')))),
        h('div', { class: 'divider' }),
        h('dl', { class: 'kv' },
          h('dt', {}, T('check_in')), h('dd', {}, D.withDay(s.checkIn) + ' · ' + T('from_time', { time: p.check_in_time })),
          h('dt', {}, T('check_out')), h('dd', {}, D.withDay(s.checkOut) + ' · ' + T('until_time', { time: p.check_out_time })),
          h('dt', {}, T('nights')), h('dd', {}, P(n, 'pl_nights') + ' × ' + money(p.price)),
          h('dt', {}, T('guests')), guestsLabel),
        h('div', { class: 'divider' }),
        h('div', { class: 'row between' }, h('b', {}, T('total')), totalB))),
      h('div', { class: 'pad pt0' }, h('div', { class: 'card pad form' }, contact.nodes,
        field(T('comment'), comment, T('optional')))),
      h('div', { class: 'pad pt0' }, h('div', { class: 'note info' }, icon('info', 's'), h('span', {}, T('booking_rules')))),
      h('div', { class: 'bar-bottom' }, send));
    return { el, tab: null, parent: '/house/' + p.id + '?' + stayQuery(s), guard: true };
  });

  // ------------------------------------------------------------- orders

  const STATUS_ICON = { pending: 'hourglass', new: 'hourglass', confirmed: 'badge-check', staying: 'house', completed: 'circle-check', rejected: 'circle-x', cancelled: 'ban' };

  function writeAdmin() {
    const c = S.boot.contacts;
    if (c.telegram_url) openLink(c.telegram_url + '?text=' + encodeURIComponent(T('write_draft')));
    else if (S.boot.bot_username) openLink('https://t.me/' + S.boot.bot_username);
  }

  function timeline(o) {
    const st = o.display;
    const steps = [];
    const failed = o.status === 'rejected' || o.status === 'cancelled';
    steps.push(['done', T('tl_sent'), D.stamp(o.created_at)]);
    if (failed) {
      steps.push(['fail', T('st_' + o.status), o.reason || '']);
      return steps;
    }
    const confirmed = ['confirmed', 'staying', 'completed'].includes(st);
    steps.push([confirmed ? 'done' : 'now', confirmed ? T('tl_confirmed') : T('tl_waiting'), confirmed ? '' : T('tl_waiting_s')]);
    if (o.kind === 'b') {
      steps.push([o.arrived_at ? 'done' : '', T('tl_check_in'), o.arrived_at ? D.stamp(o.arrived_at) : D.withDay(o.check_in) + ' · ' + T('from_time', { time: o.check_in_time })]);
      steps.push([o.left_at || st === 'completed' ? 'done' : '', T('tl_check_out'), o.left_at ? D.stamp(o.left_at) : D.withDay(o.check_out) + ' · ' + T('until_time', { time: o.check_out_time })]);
    }
    return steps;
  }

  function timelineNode(o) {
    return h('div', { class: 'timeline' }, timeline(o).map(([cls, title, sub]) => h('div', { class: 'tl ' + cls },
      h('i', {}, icon(cls === 'fail' ? 'x' : cls === 'done' ? 'check' : cls === 'now' ? 'hourglass' : 'clock', 's')),
      h('div', {}, h('b', {}, title), sub ? h('span', {}, sub) : null))));
  }

  function statusHead(o, isNew) {
    const st = o.display;
    const key = isNew && (st === 'pending' || st === 'new') ? 'sh_new' : 'sh_' + st;
    return h('div', { class: 'card status-head' }, h('div', { class: 'si ' + st }, icon(STATUS_ICON[st] || 'info', 'l')),
      h('div', { class: 'grow' }, h('h2', {}, T(key + (o.kind === 's' ? '_s' : o.kind === 't' ? '_t' : ''))), h('p', {}, o.code + ' · ' + T('st_' + st))));
  }

  async function cancelFlow(o, button) {
    const ok = await confirm(T(o.kind === 'b' ? 'cancel_q_b' : o.kind === 's' ? 'cancel_q_s' : 'cancel_q_t'), T('cancel_yes'));
    if (!ok) return;
    await submitWith(button, async () => {
      await api('orders/' + o.kind + '/' + o.id + '/cancel', { body: {} });
      toast(T('cancelled_ok'));
      H.render();
    });
  }

  route('/order/:kind/:id', async ({ params, query }) => {
    const o = await api('orders/' + params.kind + '/' + params.id);
    const isNew = query.new === '1';
    const blocks = [];
    if (isNew) haptic('ok');
    if (o.kind === 'b') {
      blocks.push(h('div', { class: 'card pad' }, h('div', { class: 'summary' },
        h('div', { class: 'th' }, o.cover ? img(o.cover) : icon('house', 'l')),
        h('div', { class: 'grow' }, h('b', {}, o.house), h('div', { class: 'pl' }, icon('map-pin'), o.district || '—'))),
      h('div', { class: 'divider' }), timelineNode(o)));
      blocks.push(h('div', { class: 'card pad' }, h('dl', { class: 'kv' },
        h('dt', {}, T('check_in')), h('dd', {}, D.withDay(o.check_in)),
        h('dt', {}, T('check_out')), h('dd', {}, D.withDay(o.check_out)),
        h('dt', {}, T('nights')), h('dd', {}, P(o.nights, 'pl_nights')),
        h('dt', {}, T('guests')), h('dd', {}, P(o.guests, 'pl_people')),
        h('dt', {}, T('total')), h('dd', {}, money(o.total)),
        h('dt', {}, T('your_name')), h('dd', {}, o.name),
        h('dt', {}, T('phone')), h('dd', {}, o.phone),
        o.comment ? [h('dt', {}, T('comment')), h('dd', {}, o.comment)] : null)));
      if (o.address || o.route) {
        blocks.push(h('div', { class: 'card pad' }, h('b', {}, T('address')), o.address ? h('p', { class: 'about mt6' }, o.address) : null,
          h('div', { class: 'btns two mt12' },
            o.map ? h('button', { class: 'btn soft sm', type: 'button', onclick: () => openLink(o.map) }, icon('map', 's'), T('on_map')) : null,
            o.route ? h('button', { class: 'btn sm', type: 'button', onclick: () => openLink(o.route) }, icon('navigation', 's'), T('route')) : null)));
      } else if (o.status === 'pending') {
        blocks.push(h('div', { class: 'note info' }, icon('info', 's'), h('span', {}, T('address_after'))));
      }
    } else if (o.kind === 's') {
      blocks.push(h('div', { class: 'card pad' }, h('div', { class: 'summary' },
        h('div', { class: 'th' }, o.cover ? img(o.cover) : icon('building-2', 'l')),
        h('div', { class: 'grow' }, h('b', {}, o.apartment), h('div', { class: 'pl' }, icon('map-pin'), o.district || '—'),
          o.price ? h('div', { class: 'muted' }, money(o.price) + ' / ' + T('month')) : null)),
      h('div', { class: 'divider' }), timelineNode(o)));
      blocks.push(h('div', { class: 'card pad' }, h('dl', { class: 'kv' },
        o.move_in ? [h('dt', {}, T('move_in')), h('dd', {}, D.withDay(o.move_in))] : null,
        o.months ? [h('dt', {}, T('term')), h('dd', {}, P(o.months, 'pl_months'))] : null,
        h('dt', {}, T('your_name')), h('dd', {}, o.name || '—'),
        h('dt', {}, T('phone')), h('dd', {}, o.phone || '—'),
        o.note ? [h('dt', {}, T('comment')), h('dd', {}, o.note)] : null)));
      if (o.status === 'new') blocks.push(h('div', { class: 'note info' }, icon('phone-call', 's'), h('span', {}, T('request_next'))));
    } else {
      blocks.push(h('div', { class: 'card pad' }, timelineNode(o)));
      blocks.push(h('div', { class: 'card pad' }, h('dl', { class: 'kv' },
        h('dt', {}, T('direction')), h('dd', {}, T('dir_' + o.direction) + (o.airport ? ' · ' + o.airport : '')),
        h('dt', {}, T('date')), h('dd', {}, D.withDay(o.ride_date) + ' · ' + o.ride_time),
        o.flight ? [h('dt', {}, T('flight')), h('dd', {}, o.flight)] : null,
        h('dt', {}, T('vehicle')), h('dd', {}, T('veh_' + o.vehicle)),
        h('dt', {}, T('passengers')), h('dd', {}, P(o.passengers, 'pl_people')),
        h('dt', {}, T('address')), h('dd', {}, o.address),
        h('dt', {}, T('price')), h('dd', {}, o.price !== null ? money(o.price) : T('price_agree')),
        h('dt', {}, T('phone')), h('dd', {}, o.phone))));
    }
    const actions = h('div', { class: 'btns' });
    if ((o.status === 'rejected' || o.status === 'cancelled') && o.kind === 'b') {
      actions.append(h('button', { class: 'btn', type: 'button', onclick: () => go('/houses?' + stayQuery(Object.assign(search(), { checkIn: o.check_in >= D.today() ? o.check_in : null, checkOut: o.check_in >= D.today() ? o.check_out : null, guests: o.guests }))) }, icon('search', 's'), T('other_houses')));
    }
    if (o.kind === 's' && o.status === 'rejected') actions.append(h('button', { class: 'btn', type: 'button', onclick: () => go('/apartments') }, T('other_apartments')));
    actions.append(h('button', { class: 'btn soft', type: 'button', onclick: writeAdmin }, icon('message-circle', 's'), T('write_admin')));
    if (o.can_cancel) {
      const c = h('button', { class: 'btn danger', type: 'button' }, T(o.kind === 's' ? 'cancel_request' : 'cancel_booking'));
      c.onclick = () => cancelFlow(o, c);
      actions.append(c);
    }
    if (isNew) actions.append(h('button', { class: 'btn line', type: 'button', onclick: () => go('/orders') }, T('my_orders')));
    const el = h('div', { class: 'page' }, h('div', { class: 'pad grid12' }, statusHead(o, isNew), blocks, actions));
    return { el, tab: '/orders', parent: '/orders' };
  });

  function orderCard(o) {
    let title, sub, cover = o.cover, ic = 'house';
    if (o.kind === 'b') { title = o.house; sub = D.short(o.check_in) + ' — ' + D.short(o.check_out) + ' · ' + P(o.nights, 'pl_nights'); }
    else if (o.kind === 's') { title = o.apartment; sub = (o.move_in ? T('move_in') + ': ' + D.short(o.move_in) : T('apartment_request')); ic = 'building-2'; }
    else { title = T('dir_' + o.direction) + (o.airport ? ' · ' + o.airport : ''); sub = D.withDay(o.ride_date) + ' · ' + o.ride_time; ic = 'car'; cover = null; }
    return h('button', { class: 'card oc', type: 'button', onclick: () => go('/order/' + o.kind + '/' + o.id) },
      h('div', { class: 'th' }, cover ? img(cover) : icon(ic, 'l')),
      h('div', { class: 'grow' }, h('b', { class: 'ellipsis' }, title), h('small', {}, o.code + ' · ' + sub), statusChip(o.display)),
      icon('chevron-right'));
  }

  const ACTIVE = ['pending', 'new', 'confirmed', 'staying'];
  route('/orders', async ({ query }) => {
    const data = await api('orders');
    const tabs = ['stays', 'requests', 'transfers'];
    const saved = store.get('orders_tab', 'stays');
    let tab = tabs.includes(query.t) ? query.t : tabs.includes(saved) ? saved : 'stays';
    const lists = { stays: data.stays, requests: data.requests, transfers: data.transfers };
    const box = h('div', { class: 'cards' });
    const seg = h('div', { class: 'seg sm' });
    const paint = () => {
      fill(seg, ...[['stays', 'house', 'o_stays'], ['requests', 'building-2', 'o_requests'], ['transfers', 'car', 'o_transfers']].map(([k, ic, key]) =>
        h('button', { class: k === tab ? 'on' : '', type: 'button', onclick: () => { tab = k; store.set('orders_tab', k); haptic('select'); paint(); } },
          T(key) + (lists[k].length ? ' · ' + lists[k].length : ''))));
      const items = lists[tab].slice().sort((a, b) => (ACTIVE.includes(b.display) - ACTIVE.includes(a.display)) || (b.id - a.id));
      if (!items.length) {
        const cta = tab === 'stays' ? ['find_houses', '/'] : tab === 'requests' ? ['see_apartments', '/apartments'] : ['order_transfer', '/transfer'];
        fill(box, empty(tab === 'stays' ? 'house' : tab === 'requests' ? 'building-2' : 'car', T('no_orders'), T('no_orders_' + tab),
          h('button', { class: 'btn auto', type: 'button', onclick: () => go(cta[1]) }, T(cta[0]))));
        return;
      }
      fill(box, ...items.map(orderCard));
    };
    paint();
    const el = h('div', { class: 'page list' }, h('div', { class: 'title-bar' }, h('h1', {}, T('my_orders'))),
      h('div', { class: 'pad pt0' }, seg), box);
    return { el, tab: '/orders', root: true };
  });

  // ---------------------------------------------------------- apartments

  route('/apartments', async ({ query }) => {
    const district = query.district || '';
    const layout = query.layout || '';
    const q = new URLSearchParams();
    if (district) q.set('district', district);
    if (layout) q.set('layout', layout);
    const data = await api('apartments?' + q.toString());
    const nav = (d, l) => { const n = new URLSearchParams(); if (d) n.set('district', d); if (l) n.set('layout', l); go('/apartments?' + n.toString(), { replace: true }); };
    const el = h('div', { class: 'page list' },
      h('div', { class: 'title-bar' }, h('div', {}, h('h1', {}, T('apartments_title')), h('div', { class: 'sub' }, T('apartments_sub')))),
      h('div', { class: 'pad pt0 grid12' },
        chipRow([['', T('all_districts')], ...S.boot.districts.map((d) => [d, d])], district, null, (v) => nav(v, layout)),
        chipRow([['', T('any_layout')], ...S.boot.layouts.map((l) => [l, l])], layout, null, (v) => nav(district, v))),
      data.items.length ? h('div', { class: 'cards' }, data.items.map((p) => placeCard(p, { onclick: () => go('/apartment/' + p.id) })))
        : [empty('building-2', T('no_apartments'), T('no_apartments_text'),
          h('button', { class: 'btn auto', type: 'button', onclick: writeAdmin }, icon('message-circle', 's'), T('write_admin')))]);
    return { el, tab: '/apartments', root: true };
  });

  route('/apartment/:id', async ({ params }) => {
    const p = await api('apartments/' + params.id);
    const ask = h('button', { class: 'btn auto', type: 'button' }, p.requested ? T('requested') : T('send_request'));
    if (p.requested) ask.onclick = () => go('/orders?t=requests'); else ask.onclick = () => go('/request/' + p.id);
    const kv = [];
    const add = (k, v) => { if (v !== null && v !== undefined && v !== '' && v !== 0) kv.push(h('dt', {}, T(k)), h('dd', {}, v)); };
    add('price_month', money(p.price));
    add('deposit', p.deposit ? money(p.deposit) : null);
    add('min_term', P(p.min_months, 'pl_months'));
    add('layout', p.layout);
    add('area', p.area ? p.area + ' m²' : null);
    add('floor', p.floor === '0' ? T('floor_ground') : p.floor);  // Turkish «giriş katı»
    add('bedrooms', p.bedrooms);
    add('bathrooms', p.bathrooms);
    add('available_from', p.available_from ? D.full(p.available_from) : T('now_free'));
    const el = h('div', { class: 'page bar' }, gallery(p.photos, p.videos),
      h('div', { class: 'sheet-top' }, h('h1', {}, p.name), p.district ? h('div', { class: 'pl' }, icon('map-pin'), p.district) : null,
        h('div', { class: 'tags mt8' }, h('span', { class: 'tag brand' }, icon('calendar-range', 's'), T('long_term')),
          p.audience.length < 3 ? p.audience.map((a) => h('span', { class: 'tag gold' }, icon(AUDIENCE_ICONS[a], 's'), T('aud_' + a))) : null)),
      h('div', { class: 'block' }, h('h3', {}, T('terms')), h('dl', { class: 'kv' }, kv)),
      p.description ? h('div', { class: 'block' }, h('h3', {}, T('about')), h('p', { class: 'about' }, p.description)) : null,
      p.amenities.length ? h('div', { class: 'block' }, h('h3', {}, T('amenities')),
        h('div', { class: 'amen' }, p.amenities.map((a) => h('span', {}, icon(AMENITY_ICONS[a] || 'check'), T('am_' + a))))) : null,
      h('div', { class: 'block' }, h('div', { class: 'note info' }, icon('phone-call', 's'), h('span', {}, T('apartment_how')))),
      h('div', { class: 'bar-bottom' }, h('div', { class: 'sum' }, h('b', {}, money(p.price)), h('span', {}, T('per_month'))), ask));
    return { el, tab: null, parent: '/apartments' };
  });

  route('/request/:id', async ({ params }) => {
    const p = await api('apartments/' + params.id);
    const contact = contactFields(savedContact());
    let moveIn = null;
    let months = Math.max(p.min_months, S.boot.lease_months[0]);
    const moveBtn = h('button', { class: 'inp row', type: 'button' });
    const paintMove = () => fill(moveBtn, icon('calendar', 's'), h('span', { class: moveIn ? '' : 'muted' }, moveIn ? D.full(moveIn) : T('move_in_any')));
    paintMove();
    moveBtn.onclick = async () => {
      const r = await pickDates({ single: true, checkIn: moveIn, from: p.available_from && p.available_from > D.today() ? p.available_from : D.today(), title: T('move_in') });
      if (r && r.day) { moveIn = r.day; paintMove(); }
    };
    const choices = [...new Set([p.min_months, ...S.boot.lease_months].filter((m) => m >= p.min_months))].sort((a, b) => a - b);
    const monthsRow = chipRow(choices.map((m) => [m, P(m, 'pl_months')]), months, null, (v) => { months = v; }, { wrap: true });
    const note = h('textarea', { class: 'inp', rows: '3', maxlength: String(S.boot.limits.comment), placeholder: T('request_note_ph') });
    const send = h('button', { class: 'btn', type: 'button' }, icon('send', 's'), T('send_request'));
    send.onclick = async () => {
      if (!contact.check()) return;
      await ensureWrite();
      await submitWith(send, async () => {
        const r = await api('requests', { body: { apartment_id: p.id, name: contact.name.value, phone: contact.phone.value, move_in: moveIn, months, note: note.value } });
        S.boot.user.contact_name = contact.name.value; S.boot.user.phone = r.phone;
        go('/order/s/' + r.id + '?new=1', { replace: true });
      });
    };
    const el = h('div', { class: 'page bar' },
      h('div', { class: 'title-bar' }, h('div', {}, h('h1', {}, T('request_title')), h('div', { class: 'sub' }, T('request_sub')))),
      h('div', { class: 'pad pt0' }, h('div', { class: 'card pad' }, h('div', { class: 'summary' },
        h('div', { class: 'th' }, p.photos[0] ? img(p.photos[0].t) : icon('building-2', 'l')),
        h('div', { class: 'grow' }, h('b', {}, p.name), h('div', { class: 'pl' }, icon('map-pin'), p.district || '—'),
          h('div', { class: 'muted' }, money(p.price) + ' / ' + T('month')))))),
      h('div', { class: 'pad pt0' }, h('div', { class: 'card pad form' }, contact.nodes,
        field(T('move_in'), moveBtn, T('optional')), h('div', {}, h('div', { class: 'label' }, T('term')), monthsRow),
        field(T('comment'), note, T('optional')))),
      h('div', { class: 'pad pt0' }, h('div', { class: 'note info' }, icon('info', 's'), h('span', {}, T('request_rules')))),
      h('div', { class: 'bar-bottom' }, send));
    return { el, tab: null, parent: '/apartment/' + p.id, guard: true };
  });

  // ------------------------------------------------------------ transfer

  route('/transfer', async () => {
    const tr = S.boot.transfer;
    const f = Object.assign({ direction: 'arrival', airport: 'IST', vehicle: 'sedan', passengers: 1, date: null, time: '' }, store.get('transfer', {}));
    if (f.date && f.date < D.today()) f.date = null;
    const save = () => store.set('transfer', { direction: f.direction, airport: f.airport, vehicle: f.vehicle, passengers: f.passengers });
    const body = h('div', { class: 'card pad form' });
    const contact = contactFields(savedContact());
    const flight = input({ maxlength: '20', placeholder: 'TK 1234', autocapitalize: 'characters' });
    const address = h('textarea', { class: 'inp', rows: '2', maxlength: '300' });
    const comment = h('textarea', { class: 'inp', rows: '2', maxlength: String(S.boot.limits.comment), placeholder: T('transfer_note_ph') });
    const time = input({ type: 'time', value: f.time || '' });
    const dateBtn = h('button', { class: 'inp row', type: 'button' });
    const paintDate = () => fill(dateBtn, icon('calendar', 's'), h('span', { class: f.date ? '' : 'muted' }, f.date ? D.full(f.date) : T('choose_date')));
    dateBtn.onclick = async () => { const r = await pickDates({ single: true, checkIn: f.date, title: T('date') }); if (r && r.day) { f.date = r.day; paintDate(); } };
    paintDate();
    const send = h('button', { class: 'btn', type: 'button' }, icon('send', 's'), T('order_transfer'));

    function paint() {
      const city = f.direction === 'city';
      const vehicles = Object.entries(tr.vehicles).map(([name, seats]) => {
        const price = !city ? tr.prices[name + ':' + f.airport] : null;
        const off = f.passengers > seats;
        return h('button', { type: 'button', class: 'check' + (f.vehicle === name ? ' on' : ''), disabled: off ? true : null,
          onclick: () => { f.vehicle = name; save(); haptic('select'); paint(); } },
        h('span', { class: 'box' }, f.vehicle === name ? icon('check', 's') : null),
        h('div', { class: 'grow' }, h('b', {}, T('veh_' + name)), h('small', { class: 'muted' }, T('seats_n', { n: seats }) + ' · ' + (price ? money(price) : T('price_agree')))));
      });
      if (f.passengers > tr.vehicles[f.vehicle]) {
        const fit = Object.entries(tr.vehicles).find(([, seats]) => seats >= f.passengers);
        if (fit) f.vehicle = fit[0];
      }
      fill(body,
        h('div', { class: 'seg' }, ['arrival', 'departure', 'city'].map((d) => h('button', { type: 'button', class: f.direction === d ? 'on' : '',
          onclick: () => { f.direction = d; save(); haptic('select'); paint(); } }, icon(d === 'arrival' ? 'plane-landing' : d === 'departure' ? 'plane-takeoff' : 'navigation', 's'), T('dirs_' + d)))),
        city ? null : chipRow(Object.entries(tr.airports).map(([code, name]) => [code, name]), f.airport, T('airport'), (v) => { f.airport = v; save(); paint(); }, { wrap: true }),
        field(T('date'), dateBtn),
        city ? field(T('time'), time) : h('div', { class: 'cols2' }, field(T('time'), time), field(T('flight'), flight, T('optional'))),
        h('div', { class: 'stepper' }, h('div', { class: 'k' }, icon('users'), T('passengers')),
          stepper(f.passengers, 1, Math.max(...Object.values(tr.vehicles)), (v) => { f.passengers = v; save(); paint(); }, (v) => P(v, 'pl_people'))),
        h('div', {}, h('div', { class: 'label' }, T('vehicle')), h('div', { class: 'grid8' }, vehicles)),
        field(T(city ? 'route_label' : f.direction === 'arrival' ? 'address_to' : 'address_from'), address),
        contact.nodes,
        field(T('comment'), comment, T('optional')));
      address.placeholder = T(city ? 'route_ph' : 'address_ph');
    }
    paint();

    send.onclick = async () => {
      if (!f.date) { toast(T('choose_date'), true); return; }
      if (!/^\d{1,2}:\d{2}$/.test(time.value)) { time.classList.add('err'); toast(T('choose_time'), true); return; }
      if (address.value.trim().length < 3) { address.classList.add('err'); toast(T('fill_address'), true); return; }
      if (!contact.check()) return;
      await ensureWrite();
      await submitWith(send, async () => {
        const t = await api('transfers', { body: {
          direction: f.direction, airport: f.direction === 'city' ? null : f.airport, vehicle: f.vehicle, ride_date: f.date,
          ride_time: time.value, flight: flight.value, passengers: f.passengers, address: address.value,
          name: contact.name.value, phone: contact.phone.value, comment: comment.value,
        } });
        S.boot.user.contact_name = contact.name.value; S.boot.user.phone = t.phone;
        go('/order/t/' + t.id + '?new=1', { replace: true });
      });
    };
    const el = h('div', { class: 'page bar tabbed' },
      h('div', { class: 'title-bar' }, h('div', {}, h('h1', {}, T('transfer_title')), h('div', { class: 'sub' }, T('transfer_sub')))),
      h('div', { class: 'pad pt0' }, body),
      h('div', { class: 'bar-bottom bar-above-tabs' }, send));
    return { el, tab: '/transfer', root: true, guard: false };
  });

  // ---------------------------------------------------------------- more

  function langSheet() {
    const names = { uz_latn: 'Oʻzbekcha', uz_cyrl: 'Ўзбекча', ru: 'Русский', en: 'English' };
    const s = sheet({ title: T('language'), body: h('div', { class: 'group flat' }, S.boot.langs.map((l) =>
      h('button', { class: 'item plain', type: 'button', onclick: async () => {
        s.close();
        if (l === S.lang) return;
        try { await H.setLang(l); H.render(); } catch (err) { toast(errorText(err), true); }
      } }, h('div', { class: 'grow' }, h('b', {}, names[l] || l)), l === S.lang ? icon('check') : null))) });
  }

  route('/more', async () => {
    const c = S.boot.contacts;
    const items = [];
    const add = (ic, title, sub, onclick, gold) => items.push(h('button', { class: 'item', type: 'button', onclick },
      h('div', { class: 'ii' + (gold ? ' gold' : '') }, icon(ic, 's')), h('div', { class: 'grow' }, h('b', {}, title), sub ? h('small', {}, sub) : null), icon('chevron-right')));
    if (c.phone) add('phone', T('call'), c.phone, () => openLink('tel:' + c.phone.replace(/[^\d+]/g, '')));
    if (c.telegram_url) add('send', 'Telegram', '@' + c.telegram, () => openLink(c.telegram_url));
    if (c.whatsapp_url) add('message-circle', 'WhatsApp', c.whatsapp, () => openLink(c.whatsapp_url));
    if (c.instagram_url) add('instagram', 'Instagram', '@' + c.instagram, () => openLink(c.instagram_url));
    if (c.address) add('map-pin', T('office'), c.address, c.office_map ? () => openLink(c.office_map) : null);
    if (c.hours) items.push(h('div', { class: 'item' }, h('div', { class: 'ii' }, icon('clock', 's')), h('div', { class: 'grow' }, h('b', {}, T('hours')), h('small', {}, c.hours))));
    const info = (S.boot.info || []).map((topic) => h('button', { class: 'item', type: 'button', onclick: () => go('/info/' + topic.key) },
      h('div', { class: 'grow' }, h('b', {}, topic.title)), icon('chevron-right')));
    const names = { uz_latn: 'Oʻzbekcha', uz_cyrl: 'Ўзбекча', ru: 'Русский', en: 'English' };
    const el = h('div', { class: 'page' },
      h('div', { class: 'title-bar' }, h('div', {}, h('h1', {}, T('more_title')), h('div', { class: 'sub' }, S.boot.brand))),
      S.boot.user.is_admin ? h('div', { class: 'group mb12' }, h('button', { class: 'item', type: 'button', onclick: () => go('/admin') },
        h('div', { class: 'ii gold' }, icon('layout-dashboard', 's')), h('div', { class: 'grow' }, h('b', {}, T('admin_section')), h('small', {}, T('admin_section_s'))), icon('chevron-right'))) : null,
      h('div', { class: 'group' }, h('button', { class: 'item', type: 'button', onclick: langSheet },
        h('div', { class: 'ii' }, icon('languages', 's')), h('div', { class: 'grow' }, h('b', {}, T('language')), h('small', {}, names[S.lang])), icon('chevron-right'))),
      bigScreen.able() ? h('div', { class: 'group spaced' }, h('div', { class: 'item' }, h('div', { class: 'ii' }, icon('maximize', 's')),
        h('div', { class: 'grow' }, toggle(bigScreen.on(), T('fullscreen'), T('fullscreen_s'), (on) => bigScreen.set(on))))) : null,
      h('div', { class: 'section-title' }, h('b', {}, T('contacts'))),
      items.length ? h('div', { class: 'group' }, items) : h('div', { class: 'pad pt0 muted' }, T('no_contacts')),
      info.length ? [h('div', { class: 'section-title' }, h('b', {}, T('useful'))), h('div', { class: 'group' }, info)] : null,
      h('div', { class: 'pad center muted small' }, S.boot.brand + ' · Hedef Global Group'));
    return { el, tab: '/more', root: true };
  });

  route('/info/:key', async ({ params }) => {
    const topic = (S.boot.info || []).find((t) => t.key === params.key);
    if (!topic) throw new H.ApiError('not_found');
    const el = h('div', { class: 'page' }, h('div', { class: 'pad' }, h('div', { class: 'card pad html-text', html: topic.html.replace(/\n/g, '<br>') })));
    return { el, tab: '/more', parent: '/more' };
  });
})();
