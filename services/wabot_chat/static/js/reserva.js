/* Wabot · reserva directa en el perfil público.
   Servicio → profesional → día y hora → datos (nombre, WhatsApp y, si es a domicilio, dirección).
   Todos los textos vienen traducidos del servidor en WABOT.t (español, inglés, neerlandés o papiamento). */
(function () {
  'use strict';
  const W = window.WABOT || {};
  const N = W.negocio || {};
  const SERVICIOS = W.servicios || [];
  const PROS = W.profesionales || [];
  const TX = W.t || {};
  const API = '/api/reserva/' + N.id;
  const CLAVE_TOKEN = 'wabot_token_' + N.id;
  const CLAVE_CLIENTE = 'wabot_cliente';

  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
  const esc = (t) => String(t == null ? '' : t).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const ic = (n, c = '') => `<svg class="ic ${c}" aria-hidden="true"><use href="#i-${n}"/></svg>`;
  const leer = (k) => { try { return JSON.parse(localStorage.getItem(k)); } catch (e) { return null; } };
  const guardar = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) { /* modo privado */ } };
  const token = () => leer(CLAVE_TOKEN);
  const avatar = (p, cls = '') => `<span class="avatar ${cls}">${p && p.foto ? `<img src="${esc(p.foto)}" alt="">` : esc((p && p.iniciales) || '?')}</span>`;
  const mayus = (t) => (t ? t.charAt(0).toUpperCase() + t.slice(1) : t);
  /** Texto traducido: T('clave', {valor: ...}) */
  const T = (clave, valores) => {
    let texto = TX[clave] || clave;
    if (valores) Object.keys(valores).forEach((k) => { texto = texto.split('{' + k + '}').join(valores[k]); });
    return texto;
  };

  async function api(ruta, opciones = {}) {
    const cabeceras = { 'Content-Type': 'application/json' };
    const t = token();
    if (t) cabeceras['X-Cliente-Token'] = t;
    const r = await fetch(API + ruta, { credentials: 'same-origin', ...opciones, headers: cabeceras });
    let datos = {};
    try { datos = await r.json(); } catch (e) { /* sin cuerpo */ }
    datos._status = r.status;
    return datos;
  }

  function aviso(texto) {
    let el = $('#aviso');
    if (!el) { el = document.createElement('div'); el.id = 'aviso'; el.className = 'aviso'; document.body.appendChild(el); }
    el.textContent = texto;
    el.classList.add('visible');
    clearTimeout(aviso._t);
    aviso._t = setTimeout(() => el.classList.remove('visible'), 2600);
  }

  // ───────────────────────── hojas (reserva / asistente) ─────────────────────────
  let hojaAbierta = null;
  function abrirHoja(el) {
    if (!el || hojaAbierta === el) return;
    if (hojaAbierta) cerrarHoja(true);
    hojaAbierta = el;
    el.classList.remove('oculto');
    requestAnimationFrame(() => el.classList.add('abierta'));
    document.documentElement.classList.add('sin-scroll');
    history.pushState({ hoja: el.id }, '');
  }
  function cerrarHoja(silencioso) {
    const el = hojaAbierta;
    if (!el) return;
    hojaAbierta = null;
    el.classList.remove('abierta');
    document.documentElement.classList.remove('sin-scroll');
    setTimeout(() => el.classList.add('oculto'), 260);
    if (!silencioso && history.state && history.state.hoja) history.back();
  }
  window.addEventListener('popstate', () => { if (hojaAbierta) cerrarHoja(true); });
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape') cerrarHoja(); });
  $$('.hoja [data-cerrar]').forEach((b) => b.addEventListener('click', () => cerrarHoja()));

  // ───────────────────────── reserva ─────────────────────────
  const hoja = $('#hoja-reserva');
  const cuerpo = $('#reserva-cuerpo');
  const pie = $('#reserva-pie');
  const E = { paso: 'servicio', servicio: null, pro: undefined, fecha: null, hora: null, dias: null, horarios: {}, enviando: false, cita: null, horaDeseada: null };

  const prosPara = (s) => PROS.filter((p) => !p.servicios.length || p.servicios.includes(s.id));
  const proPorId = (id) => PROS.find((p) => p.id === id);
  const pasos = () => {
    const l = ['servicio'];
    if (PROS.length > 1 && (!E.servicio || prosPara(E.servicio).length > 1)) l.push('profesional');
    l.push('horario', 'datos');
    return l;
  };
  const TITULOS = { servicio: 'elige_servicio', profesional: 'con_quien', horario: 'elige_dia_hora', datos: 'confirma_reserva', listo: 'listo' };

  function abrirReserva(pre = {}) {
    if (!hoja) return;
    E.servicio = null; E.pro = undefined; E.fecha = null; E.hora = null; E.cita = null; E.horaDeseada = null;
    if (pre.servicio_id) E.servicio = SERVICIOS.find((s) => s.id === Number(pre.servicio_id)) || null;
    if (pre.profesional_id) E.pro = Number(pre.profesional_id);
    if (pre.fecha) E.fecha = pre.fecha;
    if (pre.hora) E.horaDeseada = pre.hora;
    if (E.servicio && E.pro !== undefined && E.pro !== null) {
      const p = proPorId(E.pro);
      if (!p || !(p.servicios.length === 0 || p.servicios.includes(E.servicio.id))) E.pro = undefined;
    }
    if (E.servicio && prosPara(E.servicio).length === 1) E.pro = prosPara(E.servicio)[0].id;
    if (!E.servicio && SERVICIOS.length === 1) { E.servicio = SERVICIOS[0]; if (prosPara(E.servicio).length === 1) E.pro = prosPara(E.servicio)[0].id; }
    let paso = 'servicio';
    if (E.servicio) paso = E.pro === undefined ? 'profesional' : 'horario';
    abrirHoja(hoja);
    ir(paso);
  }

  function ir(paso) {
    E.paso = paso;
    const l = pasos();
    const i = l.indexOf(paso);
    $('#reserva-titulo').textContent = T(TITULOS[paso]);
    $('#reserva-paso').textContent = paso === 'listo' ? T('reserva_confirmada') : T('paso_de', { i: i + 1, n: l.length });
    $('#reserva-progreso').style.width = paso === 'listo' ? '100%' : `${((i + 1) / l.length) * 100}%`;
    $('#reserva-atras').style.visibility = i > 0 && paso !== 'listo' ? 'visible' : 'hidden';
    hoja.dataset.paso = paso;
    pintarChips();
    pie.classList.add('oculto');
    pie.innerHTML = '';
    cuerpo.scrollTop = 0;
    ({ servicio: pasoServicio, profesional: pasoProfesional, horario: pasoHorario, datos: pasoDatos, listo: pasoListo })[paso]();
  }

  if (hoja) $('#reserva-atras').addEventListener('click', () => {
    const l = pasos();
    const i = l.indexOf(E.paso);
    if (i > 0) ir(l[i - 1]);
  });

  function pintarChips() {
    const chips = [];
    if (E.paso !== 'servicio' && E.paso !== 'listo' && E.servicio) chips.push(`<button type="button" data-ir="servicio">${ic('scissors')}${esc(E.servicio.nombre)}</button>`);
    if (['horario', 'datos'].includes(E.paso) && E.pro !== undefined) {
      const p = E.pro ? proPorId(E.pro) : null;
      chips.push(`<button type="button" data-ir="profesional">${ic('user')}${p ? esc(p.primer_nombre) : esc(T('primer_disponible'))}</button>`);
    }
    if (E.paso === 'datos' && E.fecha && E.hora) chips.push(`<button type="button" data-ir="horario">${ic('clock')}${esc(E.horaTxt)}</button>`);
    const c = $('#reserva-chips');
    c.innerHTML = chips.join('');
    c.classList.toggle('oculto', !chips.length);
    $$('[data-ir]', c).forEach((b) => b.addEventListener('click', () => {
      if (b.dataset.ir === 'profesional' && pasos().indexOf('profesional') < 0) return;
      ir(b.dataset.ir);
    }));
  }

  function pasoServicio() {
    if (!SERVICIOS.length) { cuerpo.innerHTML = `<p class="vacio">${esc(T('sin_servicios'))}</p>`; return; }
    cuerpo.innerHTML = `<ul class="opciones">${SERVICIOS.map((s) => `
      <li><button type="button" class="opcion ${E.servicio && E.servicio.id === s.id ? 'elegida' : ''}" data-id="${s.id}">
        <span class="opcion-texto"><strong>${esc(s.nombre)}</strong><span>${ic('clock')}${esc(s.duracion_txt)}${s.descripcion ? ' · ' + esc(s.descripcion) : ''}</span></span>
        <span class="opcion-precio">${esc(s.precio_txt)}</span>
      </button></li>`).join('')}</ul>`;
    $$('.opcion', cuerpo).forEach((b) => b.addEventListener('click', () => {
      const s = SERVICIOS.find((x) => x.id === Number(b.dataset.id));
      if (!E.servicio || E.servicio.id !== s.id) { E.horarios = {}; E.hora = null; }
      E.servicio = s;
      const pros = prosPara(s);
      if (pros.length === 1) E.pro = pros[0].id;
      else if (E.pro && !pros.some((p) => p.id === E.pro)) E.pro = undefined;
      ir(pasos().includes('profesional') && E.pro === undefined ? 'profesional' : 'horario');
    }));
  }

  function pasoProfesional() {
    const pros = prosPara(E.servicio);
    cuerpo.innerHTML = `<ul class="opciones">
      <li><button type="button" class="opcion opcion-pro ${E.pro === null ? 'elegida' : ''}" data-id="">
        <span class="avatar avatar-cualquiera">${ic('sparkle')}</span>
        <span class="opcion-texto"><strong>${esc(T('primer_disponible'))}</strong><span>${esc(T('primer_disponible_sub'))}</span></span>
        <span class="insignia">${esc(T('mas_rapido'))}</span>
      </button></li>
      ${pros.map((p) => `<li><button type="button" class="opcion opcion-pro ${E.pro === p.id ? 'elegida' : ''}" data-id="${p.id}">
        ${avatar(p)}
        <span class="opcion-texto"><strong>${esc(p.nombre)}</strong><span>${p.calificacion ? ic('star', 'llena') + p.calificacion.toFixed(1) + ' · ' : ''}${esc(p.especialidad || mayus(N.pro))}</span></span>
        ${ic('chevron', 'tenue')}
      </button></li>`).join('')}</ul>`;
    $$('.opcion', cuerpo).forEach((b) => b.addEventListener('click', () => {
      const nuevo = b.dataset.id ? Number(b.dataset.id) : null;
      if (nuevo !== E.pro) { E.horarios = {}; E.hora = null; }
      E.pro = nuevo;
      ir('horario');
    }));
  }

  async function cargarDias() {
    if (E.dias) return E.dias;
    const r = await api('/dias');
    E.dias = r.dias || [];
    return E.dias;
  }

  async function pasoHorario() {
    cuerpo.innerHTML = `<div class="tira-dias" id="tira-dias">${'<span class="dia esqueleto"></span>'.repeat(7)}</div><div id="horas"></div>`;
    const dias = await cargarDias();
    if (E.paso !== 'horario') return;
    E.fechaAuto = false;
    if (!E.fecha || !dias.some((d) => d.fecha === E.fecha && d.abierto)) {
      const primero = dias.find((d) => d.abierto);
      E.fecha = primero ? primero.fecha : null;
      E.fechaAuto = true;   // elegida por nosotros: si está llena, saltamos al siguiente día con espacio
    }
    const tira = $('#tira-dias');
    let mesActual = '';
    tira.innerHTML = dias.map((d) => {
      const mes = d.mes !== mesActual ? (mesActual = d.mes, `<span class="tira-mes">${esc(d.mes)}</span>`) : '';
      return `${mes}<button type="button" class="dia ${d.fecha === E.fecha ? 'elegido' : ''}" data-fecha="${d.fecha}" ${d.abierto ? '' : 'disabled'}>
        <span>${esc(d.dia)}</span><strong>${d.num}</strong></button>`;
    }).join('');
    $$('.dia', tira).forEach((b) => b.addEventListener('click', () => {
      $$('.dia', tira).forEach((x) => x.classList.toggle('elegido', x === b));
      E.fecha = b.dataset.fecha; E.hora = null; E.fechaAuto = false;
      cargarHoras();
    }));
    const elegido = $('.dia.elegido', tira);
    if (elegido) elegido.scrollIntoView({ block: 'nearest', inline: 'center' });
    if (!E.fecha) { $('#horas').innerHTML = `<p class="vacio">${esc(T('sin_dias'))}</p>`; return; }
    cargarHoras();
  }

  async function cargarHoras() {
    const caja = $('#horas');
    const clave = `${E.servicio.id}|${E.pro || ''}|${E.fecha}`;
    caja.innerHTML = `<div class="horas-grupo"><div class="rejilla-horas">${'<span class="hora esqueleto"></span>'.repeat(8)}</div></div>`;
    let r = E.horarios[clave];
    if (!r) {
      r = await api(`/horarios?servicio_id=${E.servicio.id}&fecha=${E.fecha}${E.pro ? '&profesional_id=' + E.pro : ''}`);
      if (r.ok) E.horarios[clave] = r;
    }
    if (clave !== `${E.servicio.id}|${E.pro || ''}|${E.fecha}` || E.paso !== 'horario') return;
    if (!r.ok) { caja.innerHTML = `<p class="vacio">${esc(r.error || T('error_horarios'))}</p>`; return; }
    if (!r.horarios.length && E.fechaAuto && r.siguiente) {
      E.fechaAuto = false;
      E.fecha = r.siguiente.fecha;
      $$('#tira-dias .dia').forEach((x) => x.classList.toggle('elegido', x.dataset.fecha === E.fecha));
      const el = $('#tira-dias .dia.elegido');
      if (el) el.scrollIntoView({ block: 'nearest', inline: 'center' });
      return cargarHoras();
    }
    E.fechaAuto = false;
    if (!r.horarios.length) {
      caja.innerHTML = `<div class="sin-horas">${ic('calendar')}<p>${esc(T('sin_horas_dia'))}</p>
        ${r.siguiente ? `<button type="button" class="boton boton-suave" id="ir-siguiente">${esc(T('proximo', { txt: r.siguiente.txt }))}</button>` : ''}</div>`;
      const s = $('#ir-siguiente');
      if (s) s.addEventListener('click', () => { E.fecha = r.siguiente.fecha; E.horaDeseada = r.siguiente.hora; pasoHorario(); });
      return;
    }
    const grupos = [[T('manana_franja'), (m) => m < 720], [T('tarde_franja'), (m) => m >= 720 && m < 1080], [T('noche_franja'), (m) => m >= 1080]];
    const min = (h) => { const [a, b] = h.split(':').map(Number); return a * 60 + b; };
    caja.innerHTML = `<p class="fecha-elegida">${esc(mayus(r.fecha_txt))}</p>` + grupos.map(([nombre, f]) => {
      const lista = r.horarios.filter((h) => f(min(h.hora)));
      if (!lista.length) return '';
      return `<div class="horas-grupo"><h3>${esc(nombre)}</h3><div class="rejilla-horas">${lista.map((h) =>
        `<button type="button" class="hora ${h.hora === E.hora ? 'elegida' : ''}" data-hora="${h.hora}" data-txt="${esc(h.txt)}">${esc(h.txt.replace(' ', ' '))}</button>`).join('')}</div></div>`;
    }).join('');
    $$('.hora', caja).forEach((b) => b.addEventListener('click', () => elegirHora(b.dataset.hora, b.dataset.txt)));
    if (E.horaDeseada) {
      const b = $(`.hora[data-hora="${E.horaDeseada}"]`, caja);
      E.horaDeseada = null;
      if (b) { b.classList.add('elegida'); b.scrollIntoView({ block: 'center' }); }
    }
  }

  function elegirHora(hora, txt) {
    E.hora = hora;
    const d = (E.dias || []).find((x) => x.fecha === E.fecha);
    E.horaTxt = `${d ? ([T('hoy'), T('manana')].includes(d.dia) ? d.dia : d.dia + ' ' + d.num) : E.fecha} · ${txt}`;
    ir('datos');
  }

  function pasoDatos() {
    const c = leer(CLAVE_CLIENTE) || {};
    const p = E.pro ? proPorId(E.pro) : null;
    const lugar = N.a_domicilio ? `${T('a_domicilio')}${N.zona ? ' · ' + N.zona : ''}` : (N.direccion || '');
    cuerpo.innerHTML = `
      <div class="resumen">
        <div class="resumen-fila">${p ? avatar(p, 'avatar-sm') : `<span class="avatar avatar-sm avatar-cualquiera">${ic('sparkle')}</span>`}
          <div><strong>${esc(E.servicio.nombre)}</strong><span>${p ? esc(T('con_x', { nombre: p.nombre })) : esc(T('con_primer', { pro: N.pro }))}</span></div>
          <span class="resumen-precio">${esc(E.servicio.precio_txt)}</span></div>
        <div class="resumen-fila resumen-cuando">${ic('calendar')}<div><strong>${esc(E.horaTxt)}</strong><span>${esc(E.servicio.duracion_txt)}${lugar ? ' · ' + esc(lugar) : ''}</span></div></div>
      </div>
      <form id="form-datos" class="formulario" novalidate>
        <label class="campo"><span>${esc(T('tu_nombre'))}</span>
          <input name="nombre" autocomplete="name" required maxlength="60" placeholder="${esc(T('como_te_llamas'))}" value="${esc(c.nombre || '')}"></label>
        <label class="campo"><span>${esc(T('tel_whatsapp'))}</span>
          <input name="telefono" type="tel" inputmode="tel" autocomplete="tel" required maxlength="20" placeholder="${esc(N.tel_ejemplo)}" value="${esc(c.telefono || '')}">
          <small>${esc(T('tel_ayuda'))}</small></label>
        ${N.a_domicilio ? `<label class="campo"><span>${esc(T('direccion'))}</span>
          <textarea name="direccion" rows="2" required maxlength="200" autocomplete="street-address" placeholder="${esc(T('direccion_ph'))}">${esc(c.direccion || '')}</textarea>
          <small>${esc(T('direccion_ayuda'))}</small></label>` : ''}
        <p class="error-form oculto" id="error-form"></p>
      </form>`;
    pie.classList.remove('oculto');
    pie.innerHTML = `<button class="boton boton-primario boton-grande ancho" type="submit" form="form-datos" id="confirmar">${esc(T('confirmar_reserva'))}</button>`;
    const form = $('#form-datos');
    const primero = !c.nombre ? form.nombre : (!c.telefono ? form.telefono : (N.a_domicilio && !c.direccion ? form.direccion : null));
    if (primero && window.matchMedia('(min-width: 720px)').matches) primero.focus();
    form.addEventListener('submit', (e) => { e.preventDefault(); confirmar(form); });
  }

  async function confirmar(form) {
    if (E.enviando) return;
    const nombre = form.nombre.value.trim();
    const telefono = form.telefono.value.trim();
    const direccion = form.direccion ? form.direccion.value.trim() : '';
    const err = $('#error-form');
    const mostrar = (t, campo) => { err.textContent = t; err.classList.remove('oculto'); if (campo && form[campo]) form[campo].focus(); };
    if (nombre.length < 2) return mostrar(T('escribe_nombre'), 'nombre');
    if (telefono.replace(/\D/g, '').length < 7) return mostrar(T('escribe_whatsapp', { ej: N.tel_ejemplo }), 'telefono');
    if (N.a_domicilio && direccion.length < 4) return mostrar(T('escribe_direccion'), 'direccion');
    E.enviando = true;
    const boton = $('#confirmar');
    boton.disabled = true; boton.innerHTML = `<span class="girando"></span>${esc(T('reservando'))}`;
    const r = await api('', { method: 'POST', body: JSON.stringify({ servicio_id: E.servicio.id, profesional_id: E.pro || null, fecha: E.fecha, hora: E.hora, nombre, telefono, direccion }) })
      .catch(() => ({ ok: false, error: T('sin_conexion') }));
    E.enviando = false;
    if (!r.ok) {
      boton.disabled = false; boton.textContent = T('confirmar_reserva');
      if (r.ocupado) {
        E.horarios = {}; E.hora = null;
        aviso(r.error);
        return ir('horario');
      }
      return mostrar(r.error || T('no_pudimos_reservar'), r.campo);
    }
    guardar(CLAVE_CLIENTE, { nombre: r.cliente.nombre, telefono: r.cliente.telefono, direccion: direccion || (leer(CLAVE_CLIENTE) || {}).direccion || '' });
    guardar(CLAVE_TOKEN, r.token);
    E.cita = r.cita;
    E.horarios = {};
    ir('listo');
    if (navigator.vibrate) navigator.vibrate(30);
    mostrarProxima();
  }

  function ics(c) {
    const f = (d) => d.toISOString().replace(/[-:]/g, '').replace(/\.\d{3}/, '');
    const [y, m, d] = c.fecha.split('-').map(Number);
    const [h, mi] = c.hora.split(':').map(Number);
    const ini = new Date(y, m - 1, d, h, mi);
    const fin = new Date(ini.getTime() + (c.duracion || 30) * 60000);
    const lugar = c.direccion || N.direccion || N.nombre;
    const txt = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//Wabot//ES', 'BEGIN:VEVENT', `UID:wabot-${c.id}@wabot`,
      `DTSTAMP:${f(new Date())}`, `DTSTART:${f(ini)}`, `DTEND:${f(fin)}`, `SUMMARY:${c.servicio} · ${N.nombre}`,
      `DESCRIPTION:${c.profesional}`, `LOCATION:${lugar}`,
      'BEGIN:VALARM', 'TRIGGER:-PT1H', 'ACTION:DISPLAY', `DESCRIPTION:${T('ics_alarma')}`, 'END:VALARM', 'END:VEVENT', 'END:VCALENDAR'].join('\r\n');
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([txt], { type: 'text/calendar' }));
    a.download = `cita-${c.id}.ics`;
    a.click();
  }

  function pasoListo() {
    const c = E.cita;
    const p = { foto: c.profesional_foto, iniciales: c.profesional_iniciales };
    const nombre = ((leer(CLAVE_CLIENTE) || {}).nombre || '').split(' ')[0];
    const lugar = c.direccion || (N.a_domicilio ? '' : N.direccion);
    cuerpo.innerHTML = `
      <div class="exito">
        <div class="exito-check"><svg viewBox="0 0 52 52"><circle cx="26" cy="26" r="24"/><path d="m15 27 7 7 15-16"/></svg></div>
        <h3>${esc(T('te_esperamos', { nombre }))}</h3>
        <p>${esc(T('cita_reservada'))}</p>
      </div>
      <div class="boleto">
        <div class="boleto-fila">${avatar(p, 'avatar-sm')}<div><strong>${esc(c.servicio)}</strong><span>${esc(T('con_x', { nombre: c.profesional }))}</span></div><span class="resumen-precio">${esc(c.precio_txt)}</span></div>
        <div class="boleto-corte"></div>
        <div class="boleto-datos">
          <div><span>${esc(T('dia'))}</span><strong>${esc(mayus(c.fecha_txt))}</strong></div>
          <div><span>${esc(T('hora'))}</span><strong>${esc(c.hora_txt)}</strong></div>
        </div>
        ${lugar ? `<p class="boleto-dir">${ic(c.direccion ? 'home' : 'pin')}${esc(lugar)}</p>` : ''}
      </div>
      <div class="acciones-exito">
        <a class="boton boton-suave" href="${esc(c.google)}" target="_blank" rel="noopener">${ic('calendar')}${esc(T('google_calendar'))}</a>
        <button class="boton boton-suave" type="button" id="b-ics">${ic('download')}${esc(T('apple_outlook'))}</button>
        <button class="boton boton-suave oculto" type="button" id="b-push">${ic('bell')}${esc(T('recordarme'))}</button>
      </div>`;
    pie.classList.remove('oculto');
    pie.innerHTML = `<a class="boton boton-secundario ancho" href="/${esc(N.slug)}/mis-citas">${esc(T('ver_mis_citas'))}</a><button class="boton boton-primario ancho" type="button" data-cerrar-listo>${esc(T('listo'))}</button>`;
    $('[data-cerrar-listo]', pie).addEventListener('click', () => cerrarHoja());
    $('#b-ics').addEventListener('click', () => ics(c));
    prepararPush($('#b-push'));
  }

  // ───────────────────────── notificaciones push (recordatorios) ─────────────────────────
  function b64(base64) {
    const relleno = '='.repeat((4 - (base64.length % 4)) % 4);
    const crudo = atob((base64 + relleno).replace(/-/g, '+').replace(/_/g, '/'));
    return Uint8Array.from([...crudo].map((ch) => ch.charCodeAt(0)));
  }
  async function prepararPush(boton) {
    if (!boton || !('serviceWorker' in navigator) || !('PushManager' in window) || !window.Notification) return;
    if (Notification.permission === 'denied') return;
    boton.classList.remove('oculto');
    if (Notification.permission === 'granted') boton.innerHTML = ic('check') + esc(T('recordatorios_activos'));
    boton.addEventListener('click', async () => {
      try {
        boton.disabled = true;
        const permiso = await Notification.requestPermission();
        if (permiso !== 'granted') { boton.classList.add('oculto'); return; }
        const clave = await fetch('/api/push/public-key').then((r) => r.json());
        const publica = clave.publicKey || clave.public_key || clave.key;
        if (!publica) throw new Error('sin clave');
        const reg = await navigator.serviceWorker.register('/service-worker.js');
        await navigator.serviceWorker.ready;
        let sus = await reg.pushManager.getSubscription();
        if (!sus) sus = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: b64(publica) });
        const r = await api('/push', { method: 'POST', body: JSON.stringify({ subscription: sus.toJSON() }) });
        boton.innerHTML = r.ok ? ic('check') + esc(T('recordatorios_activos')) : esc(T('no_se_pudo_activar'));
      } catch (e) {
        boton.innerHTML = esc(T('no_se_pudo_activar'));
      }
    });
  }

  // ───────────────────────── tu próxima cita (en el perfil) ─────────────────────────
  async function mostrarProxima() {
    const caja = $('#cita-proxima');
    const enlace = $('#enlace-mis-citas');
    if (!token()) return;
    if (enlace) enlace.classList.remove('oculto');
    if (!caja) return;
    const r = await api('/mis-citas');
    if (!r.ok || !r.proximas || !r.proximas.length) { caja.classList.add('oculto'); return; }
    const c = r.proximas[0];
    caja.innerHTML = `${avatar({ foto: c.foto, iniciales: c.iniciales })}
      <div><span class="sobretitulo">${esc(T('tu_proxima_cita'))}</span><strong>${esc(mayus(c.fecha_txt))} · ${esc(c.hora_txt)}</strong><span>${esc(T('x_con_y', { servicio: c.servicio, pro: c.profesional }))}</span></div>
      <a class="icono-boton" href="/${esc(N.slug)}/mis-citas" aria-label="${esc(T('ver_mis_citas'))}">${ic('chevron')}</a>`;
    caja.classList.remove('oculto');
  }

  // ───────────────────────── mis citas (página) ─────────────────────────
  async function paginaMisCitas() {
    const caja = $('#mis-citas');
    if (!caja) return;
    const r = token() ? await api('/mis-citas') : { ok: false };
    if (!r.ok) {
      caja.innerHTML = `<div class="sin-horas">${ic('calendar')}<p>${esc(T('mis_citas_vacio'))}</p>
        <a class="boton boton-primario" href="/${esc(N.slug)}?reservar=1">${esc(T('reservar_cita'))}</a></div>`;
      return;
    }
    const ESTADOS = { confirmada: 'estado_confirmada', cancelada: 'estado_cancelada', completada: 'estado_completada' };
    const tarjeta = (c) => `<article class="cita ${c.estado}" data-id="${c.id}">
      ${avatar({ foto: c.foto, iniciales: c.iniciales })}
      <div class="cita-texto"><strong>${esc(mayus(c.fecha_txt))}</strong><span>${esc(c.hora_txt)} · ${esc(c.servicio)}</span><span class="tenue">${esc(T('con_x', { nombre: c.profesional }))} · ${esc(c.precio_txt)}</span></div>
      ${c.puede_cancelar ? `<button type="button" class="boton boton-peligro boton-chico" data-cancelar="${c.id}">${esc(T('cancelar'))}</button>`
        : (c.estado === 'completada' ? `<a class="boton boton-suave boton-chico" href="/calificar/${c.id}">${ic('star')}${esc(T('calificar'))}</a>`
        : `<span class="etiqueta ${c.estado}">${esc(ESTADOS[c.estado] ? T(ESTADOS[c.estado]) : mayus(c.estado))}</span>`)}
    </article>`;
    caja.innerHTML = `
      <h2 class="titulo-lista">${esc(T('proximas'))}</h2>
      ${r.proximas.length ? r.proximas.map(tarjeta).join('') : `<div class="sin-horas"><p>${esc(T('sin_proximas'))}</p><a class="boton boton-primario" href="/${esc(N.slug)}?reservar=1">${esc(T('reservar_ahora'))}</a></div>`}
      ${r.anteriores.length ? `<h2 class="titulo-lista">${esc(T('historial'))}</h2>${r.anteriores.map(tarjeta).join('')}` : ''}`;
    $$('[data-cancelar]', caja).forEach((b) => b.addEventListener('click', async () => {
      if (b.dataset.confirmar !== '1') { b.dataset.confirmar = '1'; b.textContent = T('seguro'); setTimeout(() => { b.dataset.confirmar = ''; b.textContent = T('cancelar'); }, 3500); return; }
      b.disabled = true;
      const x = await api(`/citas/${b.dataset.cancelar}/cancelar`, { method: 'POST', body: '{}' });
      if (x.ok) { aviso(T('cita_cancelada')); paginaMisCitas(); } else { aviso(x.error || T('no_se_pudo_cancelar')); b.disabled = false; }
    }));
  }

  // ───────────────────────── asistente ─────────────────────────
  const hojaChat = $('#hoja-asistente');
  const historial = [];
  function burbuja(texto, quien, extra) {
    const el = document.createElement('div');
    el.className = 'burbuja ' + quien;
    el.textContent = texto;
    if (extra) el.appendChild(extra);
    $('#chat-mensajes').appendChild(el);
    el.scrollIntoView({ block: 'end', behavior: 'smooth' });
    return el;
  }
  async function preguntar(texto) {
    texto = texto.trim();
    if (!texto) return;
    $('#chat-sugerencias').classList.add('oculto');
    burbuja(texto, 'yo');
    historial.push({ role: 'user', content: texto });
    const escribiendo = burbuja('', 'bot escribiendo');
    escribiendo.innerHTML = '<i></i><i></i><i></i>';
    const r = await api('/preguntar', { method: 'POST', body: JSON.stringify({ mensajes: historial.slice(-10) }) })
      .catch(() => ({ respuesta: T('sin_conexion') }));
    escribiendo.remove();
    const respuesta = r.respuesta || T('no_entendi');
    historial.push({ role: 'assistant', content: respuesta });
    let extra = null;
    if (r.reserva) {
      extra = document.createElement('button');
      extra.type = 'button';
      extra.className = 'boton boton-primario boton-chico';
      const s = r.reserva.servicio_id && SERVICIOS.find((x) => x.id === Number(r.reserva.servicio_id));
      extra.innerHTML = ic('calendar') + esc(s ? T('reservar_x', { servicio: s.nombre }) : T('reservar_ahora'));
      extra.addEventListener('click', () => { cerrarHoja(true); history.replaceState(null, ''); abrirReserva(r.reserva); });
    } else if (r.whatsapp && N.whatsapp) {
      extra = document.createElement('a');
      extra.className = 'boton boton-suave boton-chico';
      extra.href = `https://wa.me/${N.whatsapp}?text=${encodeURIComponent(texto)}`;
      extra.target = '_blank';
      extra.innerHTML = ic('whatsapp') + esc(T('escribir_whatsapp'));
    }
    burbuja(respuesta, 'bot', extra);
  }
  if (hojaChat) {
    $('#chat-form').addEventListener('submit', (e) => { e.preventDefault(); const i = $('#chat-texto'); preguntar(i.value); i.value = ''; });
    $$('#chat-sugerencias button').forEach((b) => b.addEventListener('click', () => preguntar(b.textContent)));
  }

  // ───────────────────────── pestañas del perfil (página corta) ─────────────────────────
  const pestanas = $$('.pestanas [data-tab]');
  function mostrarPestana(nombre, mover) {
    pestanas.forEach((b) => b.setAttribute('aria-selected', String(b.dataset.tab === nombre)));
    $$('[data-panel]').forEach((p) => p.classList.toggle('oculto', p.dataset.panel !== nombre));
    try { sessionStorage.setItem('wabot_pestana_' + N.id, nombre); } catch (e) { /* */ }
    if (mover) {
      const nav = $('.pestanas');
      if (nav && nav.getBoundingClientRect().top < 0) nav.scrollIntoView({ block: 'start', behavior: 'smooth' });
    }
  }
  pestanas.forEach((b) => b.addEventListener('click', () => mostrarPestana(b.dataset.tab, true)));
  if (pestanas.length) {
    let inicial = null;
    try { inicial = sessionStorage.getItem('wabot_pestana_' + N.id); } catch (e) { /* */ }
    if (inicial && pestanas.some((b) => b.dataset.tab === inicial)) mostrarPestana(inicial, false);
  }
  // Detalle del servicio: aparece al pasar el mouse (CSS) o tocando ⓘ en el celular
  $$('[data-detalle]').forEach((b) => b.addEventListener('click', () => b.closest('.servicio').classList.toggle('abierto')));
  // Descripción del negocio: dos líneas; un toque la despliega
  const desc = $('#descripcion');
  if (desc && desc.scrollHeight > desc.clientHeight + 4) {
    desc.classList.add('con-mas');
    desc.addEventListener('click', () => desc.classList.toggle('recortada'));
  } else if (desc) desc.classList.remove('recortada');
  // Cerrar desplegables (idioma, horario) al tocar fuera
  document.addEventListener('click', (e) => {
    $$('details[open]').forEach((d) => { if (!d.contains(e.target)) d.removeAttribute('open'); });
  });

  // ───────────────────────── enlaces de la página ─────────────────────────
  $$('[data-reservar]').forEach((b) => b.addEventListener('click', () => {
    abrirReserva({ servicio_id: b.dataset.servicio, profesional_id: b.dataset.profesional || (W.preseleccion && W.preseleccion.profesional) });
  }));
  $$('[data-asistente]').forEach((b) => b.addEventListener('click', () => {
    abrirHoja(hojaChat);
    if (window.matchMedia('(min-width: 720px)').matches) setTimeout(() => $('#chat-texto').focus(), 250);
  }));
  $$('[data-compartir]').forEach((b) => b.addEventListener('click', async () => {
    const url = location.origin + location.pathname;
    try {
      if (navigator.share) await navigator.share({ title: document.title, url });
      else { await navigator.clipboard.writeText(url); aviso(T('enlace_copiado')); }
    } catch (e) { /* cancelado */ }
  }));

  const visor = $('#visor');
  if (visor) {
    $$('[data-foto]').forEach((b) => b.addEventListener('click', () => {
      $('img', visor).src = b.dataset.foto;
      $('p', visor).textContent = b.dataset.texto || '';
      visor.classList.remove('oculto');
    }));
    visor.addEventListener('click', () => visor.classList.add('oculto'));
  }

  // Barra inferior: aparece al pasar el botón principal
  const barra = $('.barra-reserva');
  const principal = $('.acciones-principales [data-reservar], .pro-acciones [data-reservar]');
  if (barra && principal && 'IntersectionObserver' in window) {
    new IntersectionObserver(([e]) => barra.classList.toggle('visible', !e.isIntersecting && e.boundingClientRect.top < 0)).observe(principal);
  } else if (barra) barra.classList.add('visible');

  mostrarProxima();
  paginaMisCitas();
  const q = new URLSearchParams(location.search);
  const pre = W.preseleccion || {};
  if (q.has('reservar') || pre.servicio) abrirReserva({ servicio_id: pre.servicio, profesional_id: pre.profesional });
})();
