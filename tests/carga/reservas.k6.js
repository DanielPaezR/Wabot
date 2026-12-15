// Prueba de carga del enlace de reservas (k6: https://k6.io).
//
// Simula clientes que abren el perfil del negocio, miran los días y las horas libres
// y, unos pocos, reservan. Cada cliente virtual usa su propia IP (X-Forwarded-For),
// como pasa en Railway, para no chocar con el límite de reservas por IP.
//
// Uso (contra una copia local, nunca contra producción):
//   k6 run tests/carga/reservas.k6.js
//   k6 run -e BASE=http://localhost:5055 -e SLUG=modelo -e NEGOCIO=2 -e PICO=100 tests/carga/reservas.k6.js
//
// Las citas de prueba quedan con el nombre "Prueba Carga ..." para borrarlas después:
//   DELETE FROM citas WHERE cliente_nombre LIKE 'Prueba Carga%';
import http from 'k6/http';
import { check, sleep, fail } from 'k6';
import { Trend, Rate, Counter } from 'k6/metrics';

const BASE = __ENV.BASE || 'http://localhost:5055';
const SLUG = __ENV.SLUG || 'modelo';
const NEGOCIO = __ENV.NEGOCIO || '2';
const PICO = Number(__ENV.PICO || 100);

if (!/^https?:\/\/(localhost|127\.0\.0\.1)(:\d+)?$/.test(BASE) && __ENV.PERMITIR_REMOTO !== '1') {
  fail(`BASE=${BASE} no es local. Esta prueba no se corre contra producción (usa PERMITIR_REMOTO=1 solo con una copia aparte).`);
}

const tPerfil = new Trend('t_perfil', true);
const tDias = new Trend('t_dias', true);
const tHoras = new Trend('t_horas', true);
const tReserva = new Trend('t_reserva', true);
const errores = new Rate('errores');
const reservas = new Counter('reservas_ok');
const ocupadas = new Counter('reservas_ocupadas');

export const options = {
  scenarios: {
    clientes: {
      executor: 'ramping-vus',
      startVUs: 0,
      stages: [
        { duration: '30s', target: Math.round(PICO / 10) },
        { duration: '1m', target: Math.round(PICO / 2) },
        { duration: '1m', target: PICO },
        { duration: '1m', target: PICO },
        { duration: '20s', target: 0 },
      ],
      gracefulRampDown: '10s',
    },
  },
  thresholds: {
    errores: ['rate<0.01'],
    t_perfil: ['p(95)<1500'],
    t_horas: ['p(95)<1500'],
    t_reserva: ['p(95)<2000'],
  },
};

const ip = () => `10.${__VU % 250}.${Math.floor(__ITER / 250) % 250}.${(__ITER % 250) + 1}`;
const pausa = (a, b) => sleep(a + Math.random() * (b - a));

export function setup() {
  const r = http.get(`${BASE}/${SLUG}`);
  if (r.status !== 200) fail(`El perfil /${SLUG} respondió ${r.status}`);
  // Los ids de servicio vienen en el JSON que la página le pasa al formulario de reserva
  const bloque = (r.body.match(/"servicios":\s*\[([\s\S]*?)\],\s*"profesionales"/) || [])[1] || '';
  const servicios = [...bloque.matchAll(/\{"id":\s*(\d+)/g)].map((m) => Number(m[1]));
  const dias = JSON.parse(http.get(`${BASE}/api/reserva/${NEGOCIO}/dias`).body).dias.filter((d) => d.abierto).map((d) => d.fecha);
  if (!servicios.length || !dias.length) fail('No encontré servicios o días abiertos para el negocio');
  return { servicios, dias };
}

export default function ({ servicios, dias }) {
  const h = { headers: { 'X-Forwarded-For': ip() } };

  const perfil = http.get(`${BASE}/${SLUG}`, { ...h, tags: { paso: 'perfil' } });
  tPerfil.add(perfil.timings.duration);
  errores.add(!check(perfil, { 'perfil 200': (r) => r.status === 200 }));
  pausa(1, 3);

  const d = http.get(`${BASE}/api/reserva/${NEGOCIO}/dias`, { ...h, tags: { paso: 'dias' } });
  tDias.add(d.timings.duration);
  errores.add(!check(d, { 'dias 200': (r) => r.status === 200 }));
  pausa(1, 2);

  // Como un cliente real: mira dos o tres días antes de decidirse
  const servicio = servicios[Math.floor(Math.random() * servicios.length)];
  let libres = [];
  let fecha = '';
  for (let i = 0; i < 2 + Math.floor(Math.random() * 2); i++) {
    fecha = dias[Math.floor(Math.random() * dias.length)];
    const r = http.get(`${BASE}/api/reserva/${NEGOCIO}/horarios?servicio_id=${servicio}&fecha=${fecha}`, { ...h, tags: { paso: 'horas' } });
    tHoras.add(r.timings.duration);
    errores.add(!check(r, { 'horas 200': (x) => x.status === 200 }));
    libres = r.status === 200 ? JSON.parse(r.body).horarios : [];
    pausa(1, 3);
  }

  // Uno de cada diez reserva
  if (libres.length && Math.random() < 0.1) {
    const hora = libres[Math.floor(Math.random() * libres.length)].hora;
    const r = http.post(
      `${BASE}/api/reserva/${NEGOCIO}`,
      JSON.stringify({
        nombre: `Prueba Carga ${__VU}-${__ITER}`,
        telefono: `310${String(1000000 + ((__VU * 7919 + __ITER) % 8999999)).slice(0, 7)}`,
        servicio_id: servicio,
        fecha,
        hora,
      }),
      { headers: { ...h.headers, 'Content-Type': 'application/json' }, tags: { paso: 'reserva' } },
    );
    tReserva.add(r.timings.duration);
    // 409 = otro cliente tomó esa hora un segundo antes: es correcto, no es error
    if (r.status === 409) ocupadas.add(1);
    else if (r.status === 200) reservas.add(1);
    errores.add(!check(r, { 'reserva 200 o 409': (x) => x.status === 200 || x.status === 409 }));
  }
  pausa(2, 5);
}
