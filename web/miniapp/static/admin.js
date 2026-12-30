/* Hedef Mini App — the admins' section: today, bookings, calendar, houses and apartments, requests, the channel's
   drafts, settings. */
'use strict';

(() => {
  const {
    S, T, P, D, h, fill, icon, img, api, upload, go, route, money, toast, busy, empty, statusChip, field, input, stepper,
    toggle, sheet, promptText, pickDates, store, haptic, openLink, confirm, alertBox, errorText, shrink, bigScreen,
    clock, closingGuard,
  } = H;

  const AMENITY_ICONS = {
    wifi: 'wifi', kitchen: 'utensils', washer: 'washing-machine', ac: 'snowflake', heating: 'flame', tv: 'tv',
    parking: 'square-parking', elevator: 'arrow-up-down', balcony: 'sun', dishwasher: 'sparkles', iron: 'shirt',
    hairdryer: 'wind', crib: 'baby', workspace: 'laptop', furnished: 'sofa',
  };
  const LANG_NAMES = { uz_latn: 'Oʻzbekcha', uz_cyrl: 'Ўзбекча', ru: 'Русский', en: 'English' };

  function head(title, sub, right) {
    return h('div', { class: 'adm-head' }, h('div', { class: 'grow' }, h('h1', {}, title), sub ? h('div', { class: 'sub' }, sub) : null), right || null);
  }

  function clientViewButton() {
    return h('button', { class: 'btn soft xs auto', type: 'button', onclick: () => go('/') }, icon('eye', 's'), T('a_client_view'));
  }

  // ------------------------------------------------------- doing things

  async function act(id, action, extra) {
    const body = Object.assign({ action }, extra || {});
    return api('admin/bookings/' + id, { body });
  }

  /* Ask what is needed for an action (a reason, «left early?»), do it and say so. Returns true if done. */
  async function runAction(b, action) {
    const extra = {};
    if (action === 'reject' || action === 'cancel') {
      const reason = await promptText({ title: T(action === 'reject' ? 'a_reject_q' : 'a_cancel_q'), label: T('a_reason'),
        placeholder: T('a_reason_ph'), okText: T(action === 'reject' ? 'a_reject' : 'a_cancel') });
      if (reason === null) return false;
      extra.reason = reason;
    } else if (action === 'left' && b.check_out > D.today()) {
      if (!(await confirm(T('a_left_early_q', { date: D.withDay(b.check_out) }), T('a_left')))) return false;
    } else if (action === 'confirm') {
      if (!(await confirm(T('a_confirm_q', { name: b.name, house: b.house }), T('a_confirm')))) return false;
    } else if (action === 'unblock') {
      if (!(await confirm(T('a_unblock_q'), T('a_unblock')))) return false;
    }
    try {
      await act(b.id, action, extra);
      toast(T('a_done_' + action));
      return true;
    } catch (err) { toast(errorText(err), true); return false; }
  }

  function stayRow(b, actions) {
    const btns = (actions || []).map(([action, label, cls]) => {
      const btn = h('button', { class: 'btn xs auto ' + (cls || ''), type: 'button' }, label);
      btn.onclick = async (e) => { e.stopPropagation(); busy(btn, true); const ok = await runAction(b, action); busy(btn, false); if (ok) H.render(); };
      return btn;
    });
    const dates = D.short(b.check_in) + ' — ' + D.short(b.check_out) + ' · ' + P(b.nights, 'pl_nights');
    return h('div', { class: 'sc', role: 'button', onclick: () => go('/admin/booking/' + b.id) },
      h('div', { class: 'grow' }, h('b', { class: 'ellipsis' }, b.block ? '🔒 ' + b.house : b.house),
        h('small', {}, b.block ? T('a_block') : [b.name + ' · ', h('span', { class: 'nowrap' }, b.phone)]), h('small', {}, dates + (b.block ? '' : ' · 👥 ' + b.guests))),
      btns.length ? h('div', { class: 'acts' }, btns) : icon('chevron-right'));
  }

  function section(title, items, render, opts = {}) {
    if (!items.length) return null;
    return [h('div', { class: 'section-title' }, h('b', {}, title + ' · ' + items.length), opts.link || null),
      h('div', { class: 'group' }, items.map(render))];
  }

  // ---------------------------------------------------------------- today

  route('/admin', async () => {
    const b = await api('admin/board');
    S.adminCounts = { pending: b.pending.length, requests: b.requests_new, channel: b.channel_new || 0 };
    const free = Math.max(b.houses.listed - b.houses.busy, 0);
    const parts = [];
    if (!b.open) {
      parts.push(h('div', { class: 'pad pt0' }, h('div', { class: 'note warn' }, icon('lock', 's'),
        h('div', { class: 'grow' }, T('a_closed_note'), ' ', h('a', { href: '#/admin/settings' }, T('a_settings'))))));
    }
    if (!b.houses.listed) {
      parts.push(h('div', { class: 'pad pt0' }, h('div', { class: 'note info' }, icon('house-plus', 's'),
        h('div', { class: 'grow' }, T('a_no_houses'), ' ', h('a', { href: '#/admin/property/new?kind=hostel' }, T('a_add_house'))))));
    }
    const confirmBtns = [['confirm', T('a_confirm_short')], ['reject', T('a_reject_short'), 'danger']];
    parts.push(section(T('a_pending'), b.pending, (x) => stayRow(x, confirmBtns)));
    parts.push(section(T('a_arrivals'), b.arrivals, (x) => stayRow(x, [['arrived', T('a_arrived_short')]])));
    parts.push(section(T('a_departures'), b.departures, (x) => stayRow(x, [['left', T('a_left_short')]])));
    parts.push(section(T('a_late_arrivals'), b.late_arrivals, (x) => stayRow(x, [['arrived', T('a_arrived_short')], ['cancel', '✕', 'danger']])));
    parts.push(section(T('a_late_departures'), b.late_departures, (x) => stayRow(x, [['left', T('a_left_short')]])));
    parts.push(section(T('a_staying'), b.staying, (x) => stayRow(x)));
    parts.push(section(T('a_upcoming'), b.upcoming.filter((x) => !x.block), (x) => stayRow(x)));
    if (b.requests_new) {
      parts.push(h('div', { class: 'pad' }, h('button', { class: 'card item', type: 'button', onclick: () => go('/admin/requests') },
        h('div', { class: 'ii gold' }, icon('building-2', 's')), h('div', { class: 'grow' }, h('b', {}, T('a_new_requests', { n: b.requests_new })), h('small', {}, T('a_new_requests_s'))), icon('chevron-right'))));
    }
    if (b.channel_new) {
      parts.push(h('div', { class: 'pad' }, h('button', { class: 'card item', type: 'button', onclick: () => go('/admin/channel') },
        h('div', { class: 'ii' }, icon('send', 's')), h('div', { class: 'grow' }, h('b', {}, T('a_ch_new', { n: b.channel_new })), h('small', {}, T('a_ch_new_s'))), icon('chevron-right'))));
    }
    const quiet = !b.pending.length && !b.arrivals.length && !b.departures.length && !b.late_arrivals.length && !b.late_departures.length;
    if (quiet) parts.push(empty('sun', T('a_quiet'), T('a_quiet_s')));
    const el = h('div', { class: 'page' }, head(T('atab_today'), D.full(b.today), clientViewButton()),
      h('div', { class: 'kpis' },
        h('div', { class: 'kpi brand' }, h('b', {}, b.arrivals.length), h('span', {}, T('a_k_in'))),
        h('div', { class: 'kpi' }, h('b', {}, b.departures.length), h('span', {}, T('a_k_out'))),
        h('div', { class: 'kpi ok' }, h('b', {}, b.staying.length + b.departures.length + b.late_departures.length), h('span', {}, T('a_k_stay'))),
        h('div', { class: 'kpi' + (b.pending.length ? ' warn' : '') }, h('b', {}, b.pending.length ? b.pending.length : free), h('span', {}, T(b.pending.length ? 'a_k_pending' : 'a_k_free')))),
      parts);
    return { el, tab: '/admin', root: true };
  });

  // ------------------------------------------------------------- bookings

  const TABS = ['pending', 'upcoming', 'current', 'past', 'cancelled'];
  route('/admin/bookings', async ({ query }) => {
    const tab = TABS.includes(query.tab) ? query.tab : store.get('a_tab', 'pending');
    store.set('a_tab', tab);
    const data = await api('admin/bookings?tab=' + tab);
    const list = h('div', { class: 'group' });
    const q = input({ type: 'search', placeholder: T('a_search_ph') });
    const paint = () => {
      const needle = q.value.trim().toLowerCase();
      const items = data.items.filter((b) => !needle || (b.code + ' ' + b.name + ' ' + b.phone + ' ' + b.house).toLowerCase().includes(needle));
      if (!items.length) { fill(list, h('div', { class: 'pad muted center' }, T('a_nothing'))); return; }
      fill(list, ...items.map((b) => h('button', { class: 'sc', type: 'button', onclick: () => go('/admin/booking/' + b.id) },
        h('div', { class: 'grow' }, h('b', { class: 'ellipsis' }, b.house), h('small', {}, b.code + ' · ' + b.name + ' · ', h('span', { class: 'nowrap' }, b.phone)),
          h('small', {}, D.short(b.check_in) + ' — ' + D.short(b.check_out) + ' · ' + P(b.nights, 'pl_nights') + ' · ' + money(b.total))),
        statusChip(b.display))));
    };
    q.oninput = paint;
    paint();
    const el = h('div', { class: 'page' },
      head(T('atab_bookings'), null, h('button', { class: 'btn xs auto', type: 'button', onclick: () => go('/admin/new') }, icon('plus', 's'), T('a_add'))),
      h('div', { class: 'chips px16' }, TABS.map((t) => h('button', { type: 'button', class: 'chip' + (t === tab ? ' on' : ''),
        onclick: () => go('/admin/bookings?tab=' + t, { replace: true }) }, T('a_tab_' + t)))),
      h('div', { class: 'pad' }, q), list);
    return { el, tab: '/admin/bookings', root: true };
  });

  async function houseBusy(houseId, except) {
    const data = await api('admin/houses/' + houseId + '/busy' + (except ? '?except=' + except : ''));
    return data.busy;
  }

  route('/admin/booking/:id', async ({ params }) => {
    const b = await api('admin/bookings/' + params.id);
    const kv = (k, v) => (v === null || v === undefined || v === '' ? null : [h('dt', {}, T(k)), h('dd', {}, v)]);
    const client = [];
    if (!b.block) {
      client.push(h('div', { class: 'row wrap mt12' },
        b.phone && b.phone !== '—' ? h('button', { class: 'btn soft sm auto', type: 'button', onclick: () => openLink('tel:' + b.phone.replace(/[^\d+]/g, '')) }, icon('phone', 's'), T('call')) : null,
        b.username ? h('button', { class: 'btn soft sm auto', type: 'button', onclick: () => openLink('https://t.me/' + b.username) }, icon('send', 's'), '@' + b.username) : null,
        b.phone && b.phone !== '—' ? h('button', { class: 'btn soft sm auto', type: 'button', onclick: () => openLink('https://wa.me/' + b.phone.replace(/\D/g, '')) }, icon('message-circle', 's'), 'WhatsApp') : null));
    }
    const actions = h('div', { class: 'btns' });
    const add = (action, label, cls, fn) => {
      if (!b.actions.includes(action)) return;
      const btn = h('button', { class: 'btn ' + (cls || ''), type: 'button' }, label);
      btn.onclick = async () => { busy(btn, true); const ok = await (fn ? fn() : runAction(b, action)); busy(btn, false); if (ok) H.render(); };
      actions.append(btn);
    };
    add('confirm', T('a_confirm'));
    add('arrived', T('a_arrived'));
    add('left', T('a_left'));
    add('reject', T('a_reject'), 'danger');
    add('dates', T('a_change_dates'), 'soft', async () => {
      const busyRanges = await houseBusy(b.house_id, b.id);
      const r = await pickDates({ checkIn: b.check_in, checkOut: b.check_out, busy: busyRanges, minNights: 1, from: b.arrived_at ? b.check_in : D.add(D.today(), -30), title: b.house });
      if (!(r && r.checkIn && r.checkOut)) return false;
      if (b.arrived_at && r.checkIn !== b.check_in) { toast(T('e_already_arrived'), true); return false; }
      const nights = D.diff(r.checkIn, r.checkOut);
      const total = b.block ? 0 : (b.price || 0) * nights;
      if (!(await confirm(T('a_dates_q', { from: D.withDay(r.checkIn), to: D.withDay(r.checkOut), n: P(nights, 'pl_nights'), total: money(total) }), T('save')))) return false;
      try { await act(b.id, 'dates', { check_in: r.checkIn, check_out: r.checkOut }); toast(T('a_done_dates')); return true; }
      catch (err) { toast(errorText(err), true); return false; }
    });
    if (!b.block) {
      actions.append(h('button', { class: 'btn line', type: 'button', onclick: () => editContact(b) }, icon('pencil', 's'), T('a_edit_details')));
    }
    add('note', T('a_note_btn'), 'line', async () => {
      const note = await promptText({ title: T('a_note'), label: T('a_note'), value: b.admin_note || '', placeholder: T('a_note_ph') });
      if (note === null) return false;
      try { await act(b.id, 'note', { note }); toast(T('saved')); return true; } catch (err) { toast(errorText(err), true); return false; }
    });
    add('cancel', T('a_cancel'), 'danger');
    add('unblock', T('a_unblock'), 'danger');

    const el = h('div', { class: 'page' },
      head(b.block ? T('a_block') : b.code, b.house, statusChip(b.block ? 'block' : b.display)),
      h('div', { class: 'pad grid12' },
        h('div', { class: 'card pad' }, h('dl', { class: 'kv' },
          kv('check_in', D.withDay(b.check_in) + ' · ' + T('from_time', { time: b.check_in_time })),
          kv('check_out', D.withDay(b.check_out) + ' · ' + T('until_time', { time: b.check_out_time })),
          kv('nights', P(b.nights, 'pl_nights')),
          b.block ? null : kv('guests', P(b.guests, 'pl_people')),
          b.block ? null : kv('total', money(b.total)),
          kv('a_source', T('a_src_' + b.source)),
          kv('a_created', D.stamp(b.created_at)),
          kv('a_arrived_at', b.arrived_at ? D.stamp(b.arrived_at) : null),
          kv('a_left_at', b.left_at ? D.stamp(b.left_at) : null),
          kv('a_reason', b.reason))),
        b.block ? null : h('div', { class: 'card pad' }, h('dl', { class: 'kv' },
          kv('your_name', b.name), kv('phone', b.phone), kv('a_tg_name', b.user_name), kv('comment', b.comment)), client),
        b.admin_note ? h('div', { class: 'note' }, icon('pencil', 's'), h('span', {}, b.admin_note)) : null,
        actions));
    return { el, tab: '/admin/bookings', parent: '/admin/bookings' };
  });

  function editContact(b) {
    const name = input({ value: b.name, maxlength: '60' });
    const phone = input({ value: b.phone, maxlength: '32', type: 'tel' });
    const total = input({ value: String(b.total), inputmode: 'decimal' });
    let guests = b.guests;
    const save = h('button', { class: 'btn', type: 'button' }, T('save'));
    const s = sheet({ title: T('a_edit_details'), body: h('div', { class: 'form' }, field(T('your_name'), name), field(T('phone'), phone),
      h('div', { class: 'stepper' }, h('div', { class: 'k' }, icon('users'), T('guests')), stepper(guests, 1, 20, (v) => { guests = v; }, (v) => P(v, 'pl_people'))),
      field(T('total'), total)), footer: save });
    save.onclick = async () => {
      busy(save, true);
      try {
        await act(b.id, 'contact', { name: name.value, phone: phone.value, guests, total: total.value });
        s.close(); toast(T('saved')); H.render();
      } catch (err) { busy(save, false); toast(errorText(err), true); }
    };
  }

  // --------------------------------------------------- a stay by phone / closed days

  route('/admin/new', async ({ query }) => {
    const houses = (await api('admin/properties?kind=hostel')).items;
    if (!houses.length) {
      return { el: h('div', { class: 'page' }, empty('house-plus', T('a_no_houses_t'), T('a_no_houses'),
        h('button', { class: 'btn auto', type: 'button', onclick: () => go('/admin/property/new?kind=hostel') }, T('a_add_house')))), tab: '/admin/bookings', parent: '/admin/bookings' };
    }
    const f = { house: parseInt(query.house, 10) || houses[0].id, block: query.block === '1', checkIn: D.valid(query.in) ? query.in : null, checkOut: null, guests: 2 };
    const name = input({ maxlength: '60', placeholder: T('name_ph') });
    const phone = input({ maxlength: '32', type: 'tel', placeholder: '+90 5xx xxx xx xx' });
    const total = input({ inputmode: 'decimal', placeholder: '0' });
    const note = h('textarea', { class: 'inp', rows: '2', maxlength: '500', placeholder: T('a_note_ph') });
    const select = h('select', { class: 'inp' }, houses.map((p) => h('option', { value: String(p.id) }, p.name + (p.district ? ' · ' + p.district : ''))));
    select.value = String(f.house);
    const body = h('div', { class: 'card pad form' });
    const save = h('button', { class: 'btn', type: 'button' });
    const house = () => houses.find((p) => p.id === f.house);
    const datesBtn = h('button', { class: 'inp row', type: 'button' });
    const paintDates = () => {
      fill(datesBtn, icon('calendar', 's'), h('span', { class: f.checkIn && f.checkOut ? '' : 'muted' },
        f.checkIn && f.checkOut ? D.short(f.checkIn) + ' — ' + D.short(f.checkOut) + ' · ' + P(D.diff(f.checkIn, f.checkOut), 'pl_nights') : T('choose_dates')));
      if (f.checkIn && f.checkOut && !f.block && !total.dataset.touched) total.value = String((house().price || 0) * D.diff(f.checkIn, f.checkOut));
    };
    total.oninput = () => { total.dataset.touched = '1'; };
    datesBtn.onclick = async () => {
      const r = await pickDates({ checkIn: f.checkIn, checkOut: f.checkOut, busy: await houseBusy(f.house), minNights: 1, from: D.add(D.today(), -30), title: house().name });
      if (r && r.checkIn && r.checkOut) { f.checkIn = r.checkIn; f.checkOut = r.checkOut; paintDates(); }
    };
    select.onchange = () => { f.house = parseInt(select.value, 10); f.checkOut = null; paintDates(); };
    const paint = () => {
      save.textContent = f.block ? T('a_close_dates') : T('a_save_booking');
      fill(body,
        h('div', { class: 'seg' }, h('button', { type: 'button', class: f.block ? '' : 'on', onclick: () => { f.block = false; paint(); } }, icon('user', 's'), T('a_type_booking')),
          h('button', { type: 'button', class: f.block ? 'on' : '', onclick: () => { f.block = true; paint(); } }, icon('lock', 's'), T('a_type_block'))),
        field(T('a_house'), select), field(T('dates_label'), datesBtn),
        f.block ? h('div', { class: 'note' }, icon('info', 's'), h('span', {}, T('a_block_hint'))) : [
          field(T('your_name'), name), field(T('phone'), phone),
          h('div', { class: 'stepper' }, h('div', { class: 'k' }, icon('users'), T('guests')), stepper(f.guests, 1, 20, (v) => { f.guests = v; }, (v) => P(v, 'pl_people'))),
          field(T('total'), total, T('a_total_hint'))],
        field(T('a_note'), note, T('optional')));
      paintDates();
    };
    paint();
    save.onclick = async () => {
      if (!(f.checkIn && f.checkOut)) { toast(T('choose_dates'), true); return; }
      if (!f.block && name.value.trim().length < 1) { name.classList.add('err'); return; }
      busy(save, true);
      try {
        const b = await api('admin/bookings', { body: { house_id: f.house, check_in: f.checkIn, check_out: f.checkOut, block: f.block,
          name: name.value, phone: phone.value, guests: f.guests, total: total.value, note: note.value } });
        toast(T(f.block ? 'a_done_block' : 'a_done_booking'));
        go('/admin/booking/' + b.id, { replace: true });
      } catch (err) { busy(save, false); toast(errorText(err), true); }
    };
    const el = h('div', { class: 'page bar' }, head(T('a_new_title'), T('a_new_sub')), h('div', { class: 'pad pt0' }, body),
      h('div', { class: 'bar-bottom' }, save));
    return { el, tab: null, parent: '/admin/bookings', guard: true };
  });

  // ------------------------------------------------------------- calendar

  // three weeks on a phone (the grid scrolls); on a wide screen as many days as fit, up to six weeks
  const calendarDays = () => Math.max(21, Math.min(42, Math.floor(((document.documentElement.clientWidth || window.innerWidth) - 34 - 112) / 44)));

  route('/admin/calendar', async ({ query }) => {
    const start = D.valid(query.start) ? query.start : D.add(D.today(), -1);
    const days = calendarDays();
    const data = await api('admin/calendar?start=' + start + '&days=' + days);
    const navTo = (s) => go('/admin/calendar?start=' + s, { replace: true });
    const grid = h('div', { class: 'tlg' });
    grid.style.gridTemplateColumns = '112px repeat(' + days + ', 44px)';
    const corner = h('div', { class: 'hd' }, T('a_houses_col'));
    corner.style.gridRow = '1'; corner.style.gridColumn = '1';
    grid.append(corner);
    const dayList = [];
    for (let i = 0; i < days; i++) {
      const d = D.add(start, i);
      dayList.push(d);
      const we = D.wd(d) >= 5;
      const cell = h('div', { class: 'dh' + (d === data.today ? ' today' : '') + (we ? ' we' : '') }, D.day(d), h('b', {}, D.parse(d).getUTCDate()));
      cell.style.gridRow = '1'; cell.style.gridColumn = String(i + 2);
      grid.append(cell);
    }
    data.houses.forEach((p, r) => {
      const row = r + 2;
      const hd = h('div', { class: 'hd', role: 'button', onclick: () => go('/admin/property/' + p.id) }, h('span', { class: 'ellipsis' }, p.name), h('small', {}, p.listed ? money(p.price) : T('a_hidden')));
      hd.style.gridRow = String(row); hd.style.gridColumn = '1';
      grid.append(hd);
      dayList.forEach((d, i) => {
        const cell = h('div', { class: 'cell' + (D.wd(d) >= 5 ? ' we' : ''), role: 'button', onclick: () => newAt(p, d) });
        cell.style.gridRow = String(row); cell.style.gridColumn = String(i + 2);
        grid.append(cell);
      });
    });
    const end = D.add(start, days);
    for (const b of data.stays) {
      const r = data.houses.findIndex((p) => p.id === b.house_id);
      if (r < 0) continue;
      const from = b.check_in < start ? start : b.check_in;
      const to = b.check_out > end ? end : b.check_out;
      const span = D.diff(from, to);
      if (span <= 0) continue;
      const cls = b.block ? 'block' : b.display === 'completed' ? 'completed' : b.display;
      const bar = h('button', { type: 'button', class: 'bar-stay ' + cls, onclick: () => go('/admin/booking/' + b.id) }, h('span', {}, b.block ? '🔒' : b.name));
      bar.style.gridRow = String(r + 2);
      bar.style.gridColumn = (D.diff(start, from) + 2) + ' / span ' + span;
      grid.append(bar);
    }
    const el = h('div', { class: 'page wide' },
      head(T('atab_calendar'), D.short(start) + ' — ' + D.short(D.add(start, days - 1)),
        h('div', { class: 'row' },
          h('button', { class: 'btn soft xs auto', type: 'button', onclick: () => navTo(D.add(start, -14)) }, icon('chevron-left', 's')),
          h('button', { class: 'btn soft xs auto', type: 'button', onclick: () => navTo(D.add(D.today(), -1)) }, T('today')),
          h('button', { class: 'btn soft xs auto', type: 'button', onclick: () => navTo(D.add(start, 14)) }, icon('chevron-right', 's')))),
      data.houses.length ? h('div', { class: 'card tl-card' }, h('div', { class: 'tl-wrap' }, grid))
        : empty('house-plus', T('a_no_houses_t'), T('a_no_houses'), h('button', { class: 'btn auto', type: 'button', onclick: () => go('/admin/property/new?kind=hostel') }, T('a_add_house'))),
      h('div', { class: 'legend px16' },
        h('span', {}, h('i', { class: 'lg pending' }), T('st_pending')), h('span', {}, h('i', { class: 'lg confirmed' }), T('st_confirmed')),
        h('span', {}, h('i', { class: 'lg staying' }), T('st_staying')), h('span', {}, h('i', { class: 'lg completed' }), T('st_completed')),
        h('span', {}, h('i', { class: 'lg closed' }), T('a_block'))),
      h('div', { class: 'pad muted small' }, T('a_calendar_hint')));
    return { el, tab: '/admin/calendar', root: true, onResize: () => { if (calendarDays() !== days) H.render(); } };
  });

  function newAt(p, day) {
    const s = sheet({ title: p.name + ' · ' + D.withDay(day), body: h('div', { class: 'btns' },
      h('button', { class: 'btn', type: 'button', onclick: () => { s.close(); go('/admin/new?house=' + p.id + '&in=' + day); } }, icon('user', 's'), T('a_type_booking')),
      h('button', { class: 'btn soft', type: 'button', onclick: () => { s.close(); go('/admin/new?house=' + p.id + '&in=' + day + '&block=1'); } }, icon('lock', 's'), T('a_type_block'))) });
  }

  // ------------------------------------------------------ houses and apartments

  route('/admin/houses', async ({ query }) => {
    const kinds = ['hostel', 'apartment'];
    const saved = store.get('a_kind', 'hostel');  // the «Houses» tab reopens the last choice; the switch's links name it
    const kind = kinds.includes(query.kind) ? query.kind : kinds.includes(saved) ? saved : 'hostel';
    store.set('a_kind', kind);
    const data = await api('admin/properties?kind=' + kind);
    const cards = data.items.map((p) => {
      const tags = [h('span', { class: 'tag ' + (p.listed ? 'brand' : '') }, p.listed ? T('a_listed') : T('a_hidden'))];
      if (p.kind === 'apartment' && p.is_rented) tags.push(h('span', { class: 'tag gold' }, T('a_rented')));
      if (p.source) tags.push(h('span', { class: 'tag' }, icon('send', 's'), T('a_ch_from')));
      return h('button', { class: 'card oc', type: 'button', onclick: () => go('/admin/property/' + p.id) },
        h('div', { class: 'th' }, p.photos[0] ? img(p.photos[0].t) : icon(kind === 'hostel' ? 'house' : 'building-2', 'l')),
        h('div', { class: 'grow' }, h('b', { class: 'ellipsis' }, p.name),
          h('small', {}, (p.district || '—') + ' · ' + (p.price ? money(p.price) + ' / ' + T(kind === 'hostel' ? 'night' : 'month') : T('a_no_price'))),
          h('div', { class: 'warns' }, tags, p.warnings.map((w) => h('span', { class: 'tag warn' }, T('a_w_' + w))))),
        icon('chevron-right'));
    });
    const el = h('div', { class: 'page list' },
      head(T('atab_houses'), null, h('button', { class: 'btn xs auto', type: 'button', onclick: () => go('/admin/property/new?kind=' + kind) }, icon('plus', 's'), T('a_add'))),
      h('div', { class: 'pad pt0' }, h('div', { class: 'seg' },
        h('button', { type: 'button', class: kind === 'hostel' ? 'on' : '', onclick: () => go('/admin/houses?kind=hostel', { replace: true }) }, icon('house', 's'), T('a_kind_hostel')),
        h('button', { type: 'button', class: kind === 'apartment' ? 'on' : '', onclick: () => go('/admin/houses?kind=apartment', { replace: true }) }, icon('building-2', 's'), T('a_kind_apartment')))),
      cards.length ? h('div', { class: 'cards' }, cards) : empty(kind === 'hostel' ? 'house-plus' : 'building-2', T('a_empty_' + kind), T('a_empty_' + kind + '_s'),
        h('button', { class: 'btn auto', type: 'button', onclick: () => go('/admin/property/new?kind=' + kind) }, icon('plus', 's'), T('a_add_' + kind))));
    return { el, tab: '/admin/houses', root: true };
  });

  function numberInput(value, opts = {}) {
    return input({ value: value ? String(value) : '', inputmode: opts.decimal ? 'decimal' : 'numeric', placeholder: opts.placeholder || '0' });
  }

  function checksGrid(all, chosen, label, iconOf) {
    const set = new Set(chosen);
    const box = h('div', { class: 'checks' });
    const paint = () => fill(box, ...all.map((v) => h('button', { type: 'button', class: 'check' + (set.has(v) ? ' on' : ''),
      onclick: () => { if (set.has(v)) set.delete(v); else set.add(v); haptic('select'); paint(); } },
    h('span', { class: 'box' }, set.has(v) ? icon('check', 's') : null), iconOf ? icon(iconOf(v), 's') : null, h('span', { class: 'grow' }, label(v)))));
    paint();
    return { el: box, values: () => all.filter((v) => set.has(v)) };
  }

  route('/admin/property/:id', async ({ params, query }) => {
    const isNew = params.id === 'new';
    const p = isNew
      ? { id: null, kind: query.kind === 'apartment' ? 'apartment' : 'hostel', name: '', district: '', address: '', description: {}, lat: null, lon: null,
        is_active: true, audience: ['student', 'family', 'other'], price: 0, min_nights: 3, max_guests: 4, bedrooms: 1, beds: 2, bathrooms: 1, area: 0,
        floor: '', layout: '', amenities: ['wifi', 'kitchen'], deposit: 0, min_months: 6, available_from: null, is_rented: false,
        check_in_time: '14:00', check_out_time: '12:00', photos: [], max_photos: 10, warnings: [] }
      : await api('admin/properties/' + params.id);
    const hostel = p.kind === 'hostel';
    const f = Object.assign({}, p);

    const name = input({ value: p.name, maxlength: '80', placeholder: T(hostel ? 'a_name_ph_house' : 'a_name_ph_apartment') });
    const districts = [...new Set([...S.boot.districts, p.district].filter(Boolean))];
    const district = h('select', { class: 'inp' }, h('option', { value: '' }, '—'), districts.map((d) => h('option', { value: d }, d)));
    district.value = p.district || '';
    const address = h('textarea', { class: 'inp', rows: '2', maxlength: '200', placeholder: T('a_address_ph') });
    address.value = p.address || '';
    const mapInput = input({ placeholder: T('a_map_ph') });
    const mapState = h('div', { class: 'hint' });
    const paintMap = () => fill(mapState, f.lat !== null && f.lat !== undefined
      ? h('span', {}, '📍 ' + Number(f.lat).toFixed(5) + ', ' + Number(f.lon).toFixed(5) + ' · ', h('a', { href: '#', onclick: (e) => { e.preventDefault(); openLink('https://www.google.com/maps/search/?api=1&query=' + f.lat + ',' + f.lon); } }, T('on_map')),
        ' · ', h('a', { href: '#', onclick: (e) => { e.preventDefault(); f.lat = null; f.lon = null; paintMap(); } }, T('a_remove')))
      : T('a_map_none'));
    paintMap();
    const mapBtn = h('button', { class: 'btn soft sm auto', type: 'button' }, T('a_map_find'));
    mapBtn.onclick = async () => {
      if (!mapInput.value.trim()) { mapInput.focus(); return; }
      busy(mapBtn, true);
      try { const r = await api('admin/map-link', { body: { text: mapInput.value } }); f.lat = r.lat; f.lon = r.lon; mapInput.value = ''; paintMap(); toast(T('a_map_ok')); }
      catch (err) { toast(errorText(err), true); }
      busy(mapBtn, false);
    };
    const price = numberInput(p.price, { decimal: true });
    const deposit = numberInput(p.deposit, { decimal: true });
    const area = numberInput(p.area);
    const floor = input({ value: p.floor || '', maxlength: '20', placeholder: '3/9' });
    const checkIn = input({ type: 'time', value: p.check_in_time });
    const checkOut = input({ type: 'time', value: p.check_out_time });
    const audience = checksGrid(S.boot.audiences, p.audience, (a) => T('aud_' + a));
    const amenities = checksGrid(S.boot.amenities, p.amenities, (a) => T('am_' + a), (a) => AMENITY_ICONS[a]);
    const desc = Object.assign({}, p.description);
    let descLang = S.boot.langs.find((l) => desc[l]) || (S.lang.startsWith('uz') ? S.lang : 'uz_latn');
    const descArea = h('textarea', { class: 'inp', rows: '6', maxlength: '3000', placeholder: T('a_desc_ph') });
    const descTabs = h('div', { class: 'lang-tabs' });
    const paintDesc = () => {
      descArea.value = desc[descLang] || '';
      fill(descTabs, ...S.boot.langs.map((l) => h('button', { type: 'button', class: 'chip' + (l === descLang ? ' on' : ''),
        onclick: () => { desc[descLang] = descArea.value; descLang = l; paintDesc(); } }, LANG_NAMES[l] + (desc[l] ? ' ✓' : ''))));
    };
    paintDesc();
    descArea.oninput = () => { desc[descLang] = descArea.value; };
    let layout = p.layout || '';
    let availableFrom = p.available_from;
    const availBtn = h('button', { class: 'inp row', type: 'button' });
    const paintAvail = () => fill(availBtn, icon('calendar', 's'), h('span', { class: availableFrom ? '' : 'muted' }, availableFrom ? D.full(availableFrom) : T('now_free')));
    paintAvail();
    availBtn.onclick = async () => {
      const r = await pickDates({ single: true, checkIn: availableFrom, title: T('available_from') });
      if (r && r.day) { availableFrom = r.day; paintAvail(); }
    };

    const photos = h('div', { class: 'photos' });
    let current = p;
    const paintPhotos = () => {
      const tiles = current.photos.map((ph, i) => h('div', { class: 'photo' }, img(ph.t), i === 0 ? h('span', { class: 'main' }, T('a_cover')) : null,
        h('div', { class: 'pa' },
          h('button', { type: 'button', 'aria-label': 'left', onclick: () => movePhoto(i, -1), disabled: i === 0 ? true : null }, icon('arrow-left')),
          h('button', { type: 'button', 'aria-label': 'delete', onclick: () => deletePhoto(i) }, icon('trash-2')),
          h('button', { type: 'button', 'aria-label': 'right', onclick: () => movePhoto(i, 1), disabled: i === current.photos.length - 1 ? true : null }, icon('arrow-right')))));
      if (current.photos.length < current.max_photos) {
        const file = h('input', { type: 'file', accept: current.video_ok ? 'image/*,video/*' : 'image/*', multiple: true, class: 'hidden' });
        file.onchange = () => {
          const files = Array.from(file.files || []);
          const isVideo = (x) => /^video\//.test(x.type);
          if (files.some(isVideo) && current.video_ok) addVideos(files.filter(isVideo));
          addPhotos(files.filter((x) => !isVideo(x)));
        };
        tiles.push(h('label', { class: 'photo add' }, file, h('div', {}, icon('image-plus', 'l'), T('a_add_photo'))));
      }
      fill(photos, ...tiles);
    };
    async function addPhotos(files) {
      if (!files.length) return;
      for (const file of files.slice(0, current.max_photos - current.photos.length)) {
        const tile = h('div', { class: 'photo' }, h('div', { class: 'up' }, '0%'));
        photos.insertBefore(tile, photos.lastChild);
        try {
          const blob = await shrink(file, 2048);
          current = await upload('admin/properties/' + current.id + '/photos', blob, (x) => { tile.firstChild.textContent = Math.round(x * 100) + '%'; });
        } catch (err) {
          tile.remove();
          if (err.code === 'start_bot') await alertBox(T('e_start_bot'));
          else toast(errorText(err), true);
          break;
        }
        paintPhotos();
      }
      paintPhotos();
    }
    async function movePhoto(i, step) {
      const order = current.photos.map((_, j) => j);
      const j = i + step;
      [order[i], order[j]] = [order[j], order[i]];
      try { current = await api('admin/properties/' + current.id + '/photos/order', { body: { order } }); paintPhotos(); haptic('select'); }
      catch (err) { toast(errorText(err), true); }
    }
    async function deletePhoto(i) {
      if (!(await confirm(T('a_photo_delete_q'), T('a_delete')))) return;
      try { current = await api('admin/properties/' + current.id + '/photos/delete', { body: { index: i } }); paintPhotos(); toast(T('a_photo_deleted')); }
      catch (err) { toast(errorText(err), true); }
    }
    paintPhotos();

    /* Videos: the phone sends the file, the server prepares it in the background (squeezes it for every
       phone, takes a cover) and the tiles show how far it got until the video is in the list. */
    const videos = h('div', { class: 'photos' });
    const videoLabel = h('div', { class: 'label vlabel' });
    const uploading = [];
    let pollTimer = 0;
    const busyJobs = () => (current.video_jobs || []).filter((j) => j.state !== 'failed').length;
    const videoRoom = () => current.max_videos - current.videos.length - busyJobs() - uploading.length;
    const takeVideos = (fresh) => { current.videos = fresh.videos; current.video_jobs = fresh.video_jobs; };
    const paintVideos = () => {
      const tiles = current.videos.map((v, i) => h('div', { class: 'photo vid' }, img(v.t), h('span', { class: 'dur' }, icon('play', 's'), clock(v.dur)),
        h('div', { class: 'pa' },
          h('button', { type: 'button', 'aria-label': 'left', onclick: () => moveVideo(i, -1), disabled: i === 0 ? true : null }, icon('arrow-left')),
          h('button', { type: 'button', 'aria-label': 'delete', onclick: () => deleteVideo(i) }, icon('trash-2')),
          h('button', { type: 'button', 'aria-label': 'right', onclick: () => moveVideo(i, 1), disabled: i === current.videos.length - 1 ? true : null }, icon('arrow-right')))));
      for (const job of current.video_jobs || []) {
        tiles.push(job.state === 'failed'
          ? h('div', { class: 'photo vjob bad' }, h('div', { class: 'up' }, icon('circle-alert'), h('small', {}, errorText({ code: job.error, data: { max: current.max_videos } }))),
            h('button', { class: 'x', type: 'button', 'aria-label': 'close', onclick: () => dismissVideo(job.id) }, icon('x')))
          : h('div', { class: 'photo vjob' }, h('div', { class: 'up' }, h('div', { class: 'spinner' }),
            h('small', {}, job.state === 'queued' ? T('a_video_wait') : T('a_video_squeeze', { n: Math.round(job.progress * 100) })))));
      }
      tiles.push(...uploading);
      if (videoRoom() > 0) {
        const file = h('input', { type: 'file', accept: 'video/*', multiple: true, class: 'hidden' });
        file.onchange = () => addVideos(Array.from(file.files || []));
        tiles.push(h('label', { class: 'photo add' }, file, h('div', {}, icon('video', 'l'), T('a_add_video'))));
      }
      fill(videos, ...tiles);
      videoLabel.textContent = T('a_videos') + ' · ' + current.videos.length + '/' + current.max_videos;
      clearTimeout(pollTimer);
      if (busyJobs()) pollTimer = setTimeout(pollVideos, 2000);
    };
    async function pollVideos() {
      if (!videos.isConnected) return; // the editor was left
      const had = current.videos.length;
      try {
        takeVideos(await api('admin/properties/' + current.id));
        if (current.videos.length > had) { toast(T('a_video_ready')); haptic('ok'); }
      } catch (err) { /* the next round tries again */ }
      if (videos.isConnected) paintVideos();
    }
    // How long a video is, read on the phone before uploading it (0 when the phone can't tell).
    function videoLength(file) {
      return new Promise((resolve) => {
        const url = URL.createObjectURL(file);
        const probe = document.createElement('video');
        let done = false;
        const finish = (seconds) => {
          if (done) return;
          done = true;
          URL.revokeObjectURL(url);
          resolve(seconds);
        };
        probe.preload = 'metadata';
        probe.muted = true;
        probe.onloadedmetadata = () => finish(Number.isFinite(probe.duration) ? probe.duration : 0);
        probe.onerror = () => finish(0);
        setTimeout(() => finish(0), 6000);
        probe.src = url;
      });
    }
    // The video goes up in parts: a part lost to a weak connection is sent again, and no request is
    // big or long enough for a proxy on the way to cut it.
    async function sendVideo(file, share) {
      const base = 'admin/properties/' + current.id + '/videos';
      const start = await api(base + '/start', { body: { size: file.size } });
      let offset = 0;
      let misses = 0;
      for (;;) {
        const end = Math.min(file.size, offset + start.chunk);
        const from = offset;
        let reply;
        try {
          reply = await upload(base + '/part?upload=' + encodeURIComponent(start.upload) + '&offset=' + from, file.slice(from, end),
            (x) => share((from + x * (end - from)) / file.size), 'chunk');
        } catch (err) {
          const again = err.code === 'network' || err.status >= 500 || (err.code === 'upload_offset' && Number.isInteger(err.data.received));
          if (!again || ++misses > 6) throw err;
          if (err.code === 'upload_offset') offset = err.data.received;
          else await new Promise((resolve) => setTimeout(resolve, 1500 * misses));
          continue;
        }
        if (reply && reply.done) return reply;
        if (!reply || !(reply.received > from)) { if (++misses > 6) throw new H.ApiError('server'); continue; }
        misses = 0;
        offset = reply.received;
      }
    }
    async function addVideos(files) {
      for (const file of files) {
        if (videoRoom() <= 0) { toast(T('e_too_many_videos', { max: current.max_videos }), true); break; }
        if (file.size > current.max_video_mb * 1024 * 1024) { toast(T('e_video_too_big', { max: current.max_video_mb }), true); continue; }
        const seconds = await videoLength(file);
        if (seconds > current.max_video_seconds + 1) { toast(T('e_video_too_long', { max: Math.round(current.max_video_seconds / 60) }), true); continue; }
        const share = h('small', {}, '0%');
        const tile = h('div', { class: 'photo vjob' }, h('div', { class: 'up' }, h('div', { class: 'spinner' }), share));
        uploading.push(tile);
        paintVideos();
        closingGuard(true);
        try {
          takeVideos(await sendVideo(file, (x) => { share.textContent = Math.min(100, Math.round(x * 100)) + '%'; }));
        } catch (err) {
          if (err.code === 'start_bot') await alertBox(T('e_start_bot'));
          else toast(errorText(err), true);
        } finally {
          uploading.splice(uploading.indexOf(tile), 1);
          if (!uploading.length) closingGuard(false);
          paintVideos();
        }
      }
    }
    async function moveVideo(i, step) {
      const order = current.videos.map((_, j) => j);
      const j = i + step;
      [order[i], order[j]] = [order[j], order[i]];
      try { takeVideos(await api('admin/properties/' + current.id + '/videos/order', { body: { order } })); paintVideos(); haptic('select'); }
      catch (err) { toast(errorText(err), true); }
    }
    async function deleteVideo(i) {
      if (!(await confirm(T('a_video_delete_q'), T('a_delete')))) return;
      try { takeVideos(await api('admin/properties/' + current.id + '/videos/delete', { body: { index: i } })); paintVideos(); toast(T('a_video_deleted')); }
      catch (err) { toast(errorText(err), true); }
    }
    async function dismissVideo(id) {
      try { takeVideos(await api('admin/properties/' + current.id + '/videos/dismiss', { body: { job: id } })); paintVideos(); }
      catch (err) { toast(errorText(err), true); }
    }
    if (!isNew) paintVideos();

    function collect() {
      desc[descLang] = descArea.value;
      const data = {
        kind: p.kind, name: name.value, district: district.value, address: address.value, lat: f.lat, lon: f.lon, is_active: f.is_active,
        audience: audience.values(), amenities: amenities.values(), price: price.value || 0, bedrooms: f.bedrooms, beds: f.beds,
        bathrooms: f.bathrooms, area: area.value || 0, floor: floor.value, description: desc,
      };
      if (hostel) Object.assign(data, { min_nights: f.min_nights, max_guests: f.max_guests, check_in_time: checkIn.value || '14:00', check_out_time: checkOut.value || '12:00' });
      else Object.assign(data, { deposit: deposit.value || 0, min_months: f.min_months, layout, available_from: availableFrom, is_rented: f.is_rented, max_guests: f.max_guests });
      return data;
    }

    const save = h('button', { class: 'btn', type: 'button' }, icon('check', 's'), T('save'));
    save.onclick = async () => {
      if (name.value.trim().length < 2) { name.classList.add('err'); name.focus(); toast(T('a_name_needed'), true); return; }
      busy(save, true);
      try {
        const saved = await api(isNew ? 'admin/properties' : 'admin/properties/' + p.id, { body: collect() });
        toast(T('saved'));
        if (isNew) { go('/admin/property/' + saved.id, { replace: true }); return; }
        current = saved; busy(save, false); paintWarnings(saved);
      } catch (err) { busy(save, false); toast(errorText(err), true); }
    };

    const warnBox = h('div', {});
    const paintWarnings = (x) => fill(warnBox, ...(x.warnings.length ? [h('div', { class: 'note warn' }, icon('triangle-alert', 's'),
      h('span', {}, T('a_warn_intro') + ' ' + x.warnings.map((w) => T('a_w_' + w)).join(' · ')))] : x.id && x.listed ? [h('div', { class: 'note ok' }, icon('circle-check', 's'), h('span', {}, T('a_listed_note')))] : []));
    paintWarnings(p);

    const del = isNew ? null : h('button', { class: 'btn danger', type: 'button' }, icon('trash-2', 's'), T(hostel ? 'a_delete_house' : 'a_delete_apartment'));
    if (del) {
      del.onclick = async () => {
        if (!(await confirm(T('a_delete_q', { name: p.name }), T('a_delete')))) return;
        try { await api('admin/properties/' + p.id + '/delete', { body: {} }); }
        catch (err) {
          if (err.code !== 'has_stays' || !(await confirm(T('a_delete_force_q'), T('a_delete')))) { if (err.code !== 'has_stays') toast(errorText(err), true); return; }
          try { await api('admin/properties/' + p.id + '/delete', { body: { force: true } }); } catch (e2) { toast(errorText(e2), true); return; }
        }
        toast(T('a_deleted')); go('/admin/houses', { replace: true });
      };
    }

    const sectionCard = (title, ...nodes) => h('div', { class: 'pad pt0' }, h('div', { class: 'label mt4' }, title), h('div', { class: 'card pad form' }, nodes));
    const el = h('div', { class: 'page bar' },
      head(isNew ? T(hostel ? 'a_new_house' : 'a_new_apartment') : p.name, T(hostel ? 'a_kind_hostel_s' : 'a_kind_apartment_s')),
      h('div', { class: 'pad pt0' }, warnBox),
      p.source ? h('div', { class: 'pad pt0' }, h('div', { class: 'note info' }, icon('send', 's'), h('span', { class: 'grow' }, T('a_ch_from_note'), ' ',
        h('a', { href: '#', onclick: (e) => { e.preventDefault(); openLink(p.source.url); } }, T('a_ch_open_post'))))) : null,
      isNew ? h('div', { class: 'pad pt0' }, h('div', { class: 'note info' }, icon('image-plus', 's'), h('span', {}, T('a_photos_after')))) : sectionCard(T('a_photos') + ' · ' + p.photos.length + '/' + p.max_photos, photos, h('div', { class: 'hint' }, T('a_photos_hint')),
        p.video_ok ? [videoLabel, videos, h('div', { class: 'hint' }, T('a_videos_hint', { n: p.max_videos, m: Math.round(p.max_video_seconds / 60) }))] : null),
      sectionCard(T('a_main'),
        field(T('a_name'), name), field(T('district'), district),
        field(T('address'), address, T('a_address_private')),
        field(T('a_location'), h('div', { class: 'inp-row' }, mapInput, mapBtn)), mapState,
        toggle(f.is_active, T('a_active'), T('a_active_s'), (v) => { f.is_active = v; })),
      hostel ? sectionCard(T('a_price_rules'),
        field(T('a_price_night'), price, S.boot.currency),
        h('div', { class: 'stepper' }, h('div', { class: 'k' }, icon('hourglass'), T('min_stay')), stepper(f.min_nights, 1, 30, (v) => { f.min_nights = v; }, (v) => P(v, 'pl_nights'))),
        h('div', { class: 'stepper' }, h('div', { class: 'k' }, icon('users'), T('a_max_guests')), stepper(f.max_guests || 1, 1, 20, (v) => { f.max_guests = v; }, (v) => P(v, 'pl_people'))),
        h('div', { class: 'cols2' }, field(T('check_in'), checkIn), field(T('check_out'), checkOut)))
        : sectionCard(T('a_price_rules'),
          h('div', { class: 'cols2' }, field(T('a_price_month'), price, S.boot.currency), field(T('deposit'), deposit, S.boot.currency)),
          h('div', { class: 'stepper' }, h('div', { class: 'k' }, icon('calendar-range'), T('min_term')), stepper(f.min_months, 1, 36, (v) => { f.min_months = v; }, (v) => P(v, 'pl_months'))),
          h('div', {}, h('div', { class: 'label' }, T('layout')), h('div', { class: 'chips wrapped' }, S.boot.layouts.map((l) => {
            const chip = h('button', { type: 'button', class: 'chip' + (l === layout ? ' on' : '') }, l);
            chip.onclick = () => { layout = layout === l ? '' : l; chip.parentNode.querySelectorAll('.chip').forEach((c) => c.classList.toggle('on', c.textContent === layout)); };
            return chip;
          }))),
          field(T('available_from'), availBtn),
          toggle(f.is_rented, T('a_rented_toggle'), T('a_rented_s'), (v) => { f.is_rented = v; })),
      sectionCard(T('a_rooms'),
        h('div', { class: 'stepper' }, h('div', { class: 'k' }, icon('door-open'), T('stat_bedrooms')), stepper(f.bedrooms || 0, 0, 20, (v) => { f.bedrooms = v; }, (v) => String(v))),
        h('div', { class: 'stepper' }, h('div', { class: 'k' }, icon('bed-double'), T('stat_beds')), stepper(f.beds || 0, 0, 40, (v) => { f.beds = v; }, (v) => String(v))),
        h('div', { class: 'stepper' }, h('div', { class: 'k' }, icon('bath'), T('stat_baths')), stepper(f.bathrooms || 0, 0, 10, (v) => { f.bathrooms = v; }, (v) => String(v))),
        h('div', { class: 'cols2' }, field(T('area'), area, 'm²'), field(T('floor'), floor))),
      sectionCard(T('who_for'), audience.el),
      sectionCard(T('amenities'), amenities.el),
      sectionCard(T('about'), descTabs, descArea, h('div', { class: 'hint' }, T('a_desc_hint'))),
      del ? h('div', { class: 'pad' }, del) : null,
      h('div', { class: 'bar-bottom' }, save));
    return { el, tab: null, parent: '/admin/houses', guard: true };
  });

  // --------------------------------------------------------- apartment requests

  const RSTATUS = ['new', 'confirmed', 'rejected', 'all'];
  route('/admin/requests', async ({ query }) => {
    const status = RSTATUS.includes(query.status) ? query.status : 'new';
    const data = await api('admin/requests?status=' + status);
    if (status === 'new') S.adminCounts.requests = data.items.length;
    const cards = data.items.map((r) => {
      const acts = h('div', { class: 'row wrap mt12' });
      if (r.phone) acts.append(h('button', { class: 'btn soft xs auto', type: 'button', onclick: () => openLink('tel:' + r.phone.replace(/[^\d+]/g, '')) }, icon('phone', 's'), T('call')));
      if (r.username) acts.append(h('button', { class: 'btn soft xs auto', type: 'button', onclick: () => openLink('https://t.me/' + r.username) }, icon('send', 's'), 'Telegram'));
      if (r.status === 'new') {
        const ok = h('button', { class: 'btn xs auto', type: 'button' }, T('a_confirm_short'));
        ok.onclick = async () => {
          const rented = await new Promise((resolve) => {
            if (H.tg && H.can('6.2')) {
              H.tg.showPopup({ message: T('a_req_confirm_q', { name: r.name || '', apartment: r.apartment }), buttons: [
                { id: 'yes', type: 'default', text: T('a_confirm') }, { id: 'rent', type: 'default', text: T('a_confirm_rent') }, { id: 'no', type: 'cancel' }] },
              (id) => resolve(id === 'yes' ? false : id === 'rent' ? true : null));
            } else confirm(T('a_req_confirm_q', { name: r.name || '', apartment: r.apartment }), T('a_confirm')).then((v) => resolve(v ? false : null));
          });
          if (rented === null) return;
          busy(ok, true);
          try { await api('admin/requests/' + r.id, { body: { action: 'confirm', mark_rented: rented } }); toast(T('a_done_confirm')); H.render(); }
          catch (err) { busy(ok, false); toast(errorText(err), true); }
        };
        const no = h('button', { class: 'btn danger xs auto', type: 'button' }, T('a_reject_short'));
        no.onclick = async () => {
          const reason = await promptText({ title: T('a_reject_q'), label: T('a_reason'), placeholder: T('a_reason_ph'), okText: T('a_reject') });
          if (reason === null) return;
          busy(no, true);
          try { await api('admin/requests/' + r.id, { body: { action: 'reject', reason } }); toast(T('a_done_reject')); H.render(); }
          catch (err) { busy(no, false); toast(errorText(err), true); }
        };
        acts.append(ok, no);
      }
      return h('div', { class: 'card pad' }, h('div', { class: 'row between' }, h('b', { class: 'ellipsis' }, r.apartment), statusChip(r.status)),
        h('dl', { class: 'kv mt8' },
          h('dt', {}, T('your_name')), h('dd', {}, r.name || r.user_name || '—'),
          h('dt', {}, T('phone')), h('dd', {}, r.phone || '—'),
          r.move_in ? [h('dt', {}, T('move_in')), h('dd', {}, D.withDay(r.move_in))] : null,
          r.months ? [h('dt', {}, T('term')), h('dd', {}, P(r.months, 'pl_months'))] : null,
          r.note ? [h('dt', {}, T('comment')), h('dd', {}, r.note)] : null,
          h('dt', {}, T('a_created')), h('dd', {}, r.code + ' · ' + D.stamp(r.created_at))), acts);
    });
    const el = h('div', { class: 'page' }, head(T('a_requests'), T('a_requests_s')),
      h('div', { class: 'chips px16' }, RSTATUS.map((s) => h('button', { type: 'button', class: 'chip' + (s === status ? ' on' : ''),
        onclick: () => go('/admin/requests?status=' + s, { replace: true }) }, T('a_rq_' + s)))),
      h('div', { class: 'pad grid12' }, cards.length ? cards : empty('building-2', T('a_nothing'), T('a_requests_empty'))));
    return { el, tab: '/admin/more', parent: '/admin/more' };
  });

  // ------------------------------------------------------------ the channel

  let channelTimer = null;
  route('/admin/channel', async () => {
    clearTimeout(channelTimer);
    const st = await api('admin/channel');
    S.adminCounts.channel = st.drafts.length;
    if (st.running) channelTimer = setTimeout(() => { if (location.hash.startsWith('#/admin/channel')) H.render(); }, 1500);

    const name = input({ value: st.name ? 't.me/' + st.name : '', placeholder: T('a_ch_name_ph'), autocapitalize: 'off', spellcheck: 'false' });
    const saveName = h('button', { class: 'btn soft sm auto', type: 'button' }, T('save'));
    saveName.onclick = async () => {
      busy(saveName, true);
      try { await api('admin/channel', { body: { name: name.value } }); toast(T('a_ch_saved')); H.render(); }
      catch (err) { busy(saveName, false); name.classList.add('err'); toast(errorText(err), true); }
    };
    const auto = toggle(st.auto, T('a_ch_auto'), T('a_ch_auto_s', { n: st.every }), async (on) => {
      try { await api('admin/channel', { body: { auto: on } }); } catch (err) { toast(errorText(err), true); H.render(); }
    });
    const check = h('button', { class: 'btn soft', type: 'button', disabled: !st.name || st.running ? true : null }, icon('refresh-cw', 's'), T('a_ch_check'));
    check.onclick = async () => {
      busy(check, true);
      try { await api('admin/channel/check', { body: {} }); H.render(); } catch (err) { busy(check, false); toast(errorText(err), true); }
    };

    let state;
    if (st.running) {
      state = h('div', { class: 'note info' }, h('div', { class: 'spinner' }),
        h('span', {}, st.stage === 'importing' && st.total ? T('a_ch_importing', { done: st.done, total: st.total }) : T('a_ch_reading')));
    } else if (!st.name) {
      state = h('div', { class: 'note warn' }, icon('triangle-alert', 's'), h('span', {}, T('a_ch_off')));
    } else if (st.last && !st.last.ok) {
      state = h('div', { class: 'note bad' }, icon('circle-alert', 's'), h('span', {}, T('a_ch_last', { when: D.stamp(st.last.at) }) + ' · ' + T('a_ch_err_' + st.last.error)));
    } else if (st.last) {
      const done = [st.last.new ? T('a_ch_last_new', { n: st.last.new }) : null, st.last.updated ? T('a_ch_last_upd', { n: st.last.updated }) : null].filter(Boolean);
      state = h('div', { class: 'note ok' }, icon('circle-check', 's'), h('span', {}, T('a_ch_last', { when: D.stamp(st.last.at) }) + ' · ' + (done.length ? done.join(', ') : T('a_ch_last_none'))));
    } else {
      state = h('div', { class: 'note' }, icon('clock', 's'), h('span', {}, T('a_ch_never')));
    }

    const priced = st.drafts.filter((p) => p.price > 0);
    const showAll = h('button', { class: 'btn xs auto', type: 'button' }, icon('eye', 's'), T('a_ch_show_all'));
    showAll.onclick = async () => {
      if (!(await confirm(T('a_ch_show_all_q', { n: priced.length }), T('a_ch_show')))) return;
      busy(showAll, true);
      try { const r = await api('admin/channel/show', { body: {} }); toast(T('a_ch_shown', { n: r.shown })); H.render(); }
      catch (err) { busy(showAll, false); toast(errorText(err), true); }
    };

    const card = (p) => {
      const hostel = p.kind === 'hostel';
      const show = h('button', { class: 'btn xs auto', type: 'button', disabled: p.price > 0 ? null : true }, icon('eye', 's'), T('a_ch_show'));
      show.onclick = async (e) => {
        e.stopPropagation(); busy(show, true);
        try { await api('admin/channel/show', { body: { ids: [p.id] } }); toast(T('a_ch_shown', { n: 1 })); H.render(); }
        catch (err) { busy(show, false); toast(errorText(err), true); }
      };
      const post = p.source ? h('button', { class: 'btn soft xs auto', type: 'button', onclick: (e) => { e.stopPropagation(); openLink(p.source.url); } }, icon('external-link', 's'), T('a_ch_post')) : null;
      const del = h('button', { class: 'btn danger xs auto', type: 'button', 'aria-label': T('a_delete') }, icon('trash-2', 's'));
      del.onclick = async (e) => {
        e.stopPropagation();
        if (!(await confirm(T('a_ch_delete_q', { name: p.name }), T('a_delete')))) return;
        try { await api('admin/properties/' + p.id + '/delete', { body: { force: true } }); toast(T('a_deleted')); H.render(); }
        catch (err) { toast(errorText(err), true); }
      };
      const when = p.source && p.source.date ? ' · ' + D.short(p.source.date.slice(0, 10)) : '';
      return h('div', { class: 'card oc top', role: 'button', tabindex: '0', onclick: () => go('/admin/property/' + p.id) },
        h('div', { class: 'th' }, p.photos[0] ? img(p.photos[0].t) : icon(hostel ? 'house' : 'building-2', 'l')),
        h('div', { class: 'grow' }, h('b', { class: 'ellipsis' }, p.name),
          h('small', {}, (p.district || '—') + ' · ' + (p.price ? money(p.price) + ' / ' + T(hostel ? 'night' : 'month') : T('a_no_price')) + when),
          h('div', { class: 'warns' }, h('span', { class: 'tag ' + (hostel ? 'brand' : 'gold') }, icon(hostel ? 'house' : 'building-2', 's'), T(hostel ? 'a_ch_kind_hostel' : 'a_ch_kind_apartment')),
            p.warnings.map((w) => h('span', { class: 'tag warn' }, T('a_w_' + w)))),
          h('div', { class: 'row wrap mt8' }, show, post, del)));
    };

    const el = h('div', { class: 'page list' },
      head(T('a_ch'), st.url ? 't.me/' + st.name : T('a_ch_s'), st.url ? h('button', { class: 'btn soft xs auto', type: 'button', onclick: () => openLink(st.url) }, icon('external-link', 's'), T('a_ch_open')) : null),
      h('div', { class: 'pad pt0 grid12' },
        h('div', { class: 'card pad form' }, field(T('a_ch_name'), h('div', { class: 'inp-row' }, name, saveName)), auto),
        state, st.name ? check : null),
      h('div', { class: 'section-title' }, h('b', {}, T('a_ch_drafts') + ' · ' + st.drafts.length), priced.length ? showAll : null),
      st.drafts.length ? h('div', { class: 'cards' }, st.drafts.map(card))
        : empty('circle-check', T('a_ch_none'), T('a_ch_none_s')),
      h('div', { class: 'pad muted small' }, T('a_ch_hint', { rate: st.rate })));
    return { el, tab: '/admin/more', parent: '/admin/more' };
  });

  // --------------------------------------------------------------- more

  // only where Telegram can open the app on the whole screen (Telegram Desktop, macOS)
  function screenSwitch() {
    if (!bigScreen.able()) return null;
    return h('div', { class: 'group spaced' }, h('div', { class: 'item' }, h('div', { class: 'ii' }, icon('maximize', 's')),
      h('div', { class: 'grow' }, toggle(bigScreen.on(), T('fullscreen'), T('fullscreen_s'), (on) => bigScreen.set(on)))));
  }

  route('/admin/more', async () => {
    const item = (ic, title, sub, onclick, badge) => h('button', { class: 'item', type: 'button', onclick },
      h('div', { class: 'ii' }, icon(ic, 's')), h('div', { class: 'grow' }, h('b', {}, title), sub ? h('small', {}, sub) : null),
      badge ? h('span', { class: 'st st-new' }, badge) : null, icon('chevron-right'));
    const el = h('div', { class: 'page' }, head(T('atab_more'), S.boot.brand),
      h('div', { class: 'group' },
        item('building-2', T('a_requests'), T('a_requests_s'), () => go('/admin/requests'), S.adminCounts.requests || null),
        item('send', T('a_ch'), T('a_ch_s'), () => go('/admin/channel'), S.adminCounts.channel || null),
        item('settings', T('a_settings'), T('a_settings_s'), () => go('/admin/settings')),
        item('eye', T('a_client_view'), T('a_client_view_s'), () => go('/')),
        item('languages', T('language'), LANG_NAMES[S.lang], () => go('/more'))),
      screenSwitch(),
      h('div', { class: 'pad muted small' }, T('a_more_hint')));
    return { el, tab: '/admin/more', root: true };
  });

  route('/admin/settings', async () => {
    const st = await api('admin/settings');
    const sw = toggle(st.open, T('a_open'), T('a_open_s'), async (on) => {
      const ok = await confirm(T(on ? 'a_open_q' : 'a_close_q'), T(on ? 'a_open_yes' : 'a_close_yes'));
      if (!ok) { H.render(); return; }
      try { await api('admin/settings', { body: { open: on } }); toast(T(on ? 'a_opened' : 'a_closed')); H.render(); }
      catch (err) { toast(errorText(err), true); H.render(); }
    });
    const el = h('div', { class: 'page' }, head(T('a_settings'), null),
      h('div', { class: 'pad pt0 grid12' },
        h('div', { class: 'card pad' }, sw),
        h('div', { class: 'note ' + (st.open ? 'ok' : 'warn') }, icon(st.open ? 'circle-check' : 'lock', 's'), h('span', {}, T(st.open ? 'a_open_now' : 'a_closed_now'))),
        h('div', { class: 'card pad' }, h('dl', { class: 'kv' },
          h('dt', {}, T('a_address_app')), h('dd', {}, (st.base_url || '—') + '/app/'),
          h('dt', {}, T('a_group')), h('dd', {}, st.group ? T('yes') : T('no')),
          h('dt', {}, T('a_admins')), h('dd', {}, String(st.admins)))),
        h('div', { class: 'hint' }, T('a_settings_hint'))));
    return { el, tab: '/admin/more', parent: '/admin/more' };
  });
})();
