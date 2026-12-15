"""Bot de chat/WhatsApp con servicio a domicilio: pregunta dónde, pide la dirección, recargo, horas con trayecto e IA.
PostgreSQL local y Google simulado; nunca toca producción."""
import os as _os
_AQUI = _os.path.dirname(_os.path.abspath(__file__))
_SERVICIOS = _os.path.normpath(_os.path.join(_AQUI, '..', 'services'))
_SERVICIO = _os.path.join(_SERVICIOS, 'wabot_chat')
from _comun import url_bd_pg as _url_bd_pg
import os, sys, io, contextlib, datetime as dt, importlib, types
os.environ['DATABASE_URL'] = _url_bd_pg()
os.environ['SECRET_KEY'] = 'test'
sys.path.insert(0, _SERVICIO)
for nombre in ['flask_login', 'cloudinary', 'cloudinary.uploader', 'openai']:
    try:
        importlib.import_module(nombre)
    except ImportError:
        m = types.ModuleType(nombre)
        if nombre == 'flask_login':
            class _LM:
                def __init__(self, *a, **k): pass
                def __getattr__(self, n): return lambda *a, **k: (lambda f: f)
            m.LoginManager = _LM
            for n in ['login_user', 'logout_user', 'login_required', 'current_user']:
                setattr(m, n, (lambda f=None, *a, **k: f))
        if nombre == 'cloudinary':
            m.config = lambda **k: None
        sys.modules[nombre] = m
if 'cloudinary.uploader' in sys.modules and not hasattr(sys.modules['cloudinary'], 'uploader'):
    sys.modules['cloudinary'].uploader = sys.modules['cloudinary.uploader']
os.environ['GOOGLE_MAPS_API_KEY'] = 'clave-falsa'

import json
import database as db
import web_chat_handler as H
import domicilio as D
import disponibilidad as DISP
import publico as P
from flask import Flask

ok = True
def check(n, c, extra=''):
    global ok; ok &= bool(c); print(('OK   ' if c else 'FALLO'), n, extra)

def sql(q, p=(), uno=False, todos=False):
    c = db.get_db_connection(); k = c.cursor(); k.execute(q, p)
    r = k.fetchone() if uno else (k.fetchall() if todos else None)
    c.commit(); c.close(); return r

# ── Google simulado (moto a 20 km/h; distancia en línea recta × 1,3) ──
CASA = {'lat': 6.2000, 'lng': -75.5700}
LUGARES = {
    'cerca': {'txt': 'Calle Cerca 1, Medellín', 'lat': 6.2000, 'lng': -75.5560},    # ~2 km
    'medio': {'txt': 'Carrera Media 2, Medellín', 'lat': 6.2300, 'lng': -75.5700},  # ~4,3 km
    'lejos': {'txt': 'Vereda Lejana, Antioquia', 'lat': 6.3200, 'lng': -75.5700},   # ~17 km
}
class Resp:
    def __init__(self, datos): self.datos = datos; self.status_code = 200
    def json(self): return self.datos
    def raise_for_status(self): pass
def falso_post(url, json=None, timeout=None, headers=None):
    if 'computeRouteMatrix' in url:
        pts = lambda l: [{'lat': w['waypoint']['location']['latLng']['latitude'], 'lng': w['waypoint']['location']['latLng']['longitude']} for w in l]
        out = []
        for i, a in enumerate(pts(json['origins'])):
            for j, b in enumerate(pts(json['destinations'])):
                km = D._haversine_km(a, b) * 1.3
                out.append({'originIndex': i, 'destinationIndex': j, 'condition': 'ROUTE_EXISTS',
                            'distanceMeters': int(km * 1000), 'duration': f'{int(km / 20 * 3600)}s'})
        return Resp(out)
    if 'places:searchText' in url:
        q = json['textQuery'].lower()
        hits = [v for k, v in LUGARES.items() if k in q]
        return Resp({'places': [{'formattedAddress': v['txt'], 'location': {'latitude': v['lat'], 'longitude': v['lng']}} for v in hits[:1]]})
    raise AssertionError(url)
D.requests.post = falso_post

# ── datos ──
NOMBRE = 'Uñas Prueba Chat Domicilio'
for t in ('citas', 'profesionales', 'servicios', 'configuracion_horarios', 'clientes', 'plantillas_mensajes'):
    sql(f"DELETE FROM {t} WHERE negocio_id IN (SELECT id FROM negocios WHERE nombre = %s)", (NOMBRE,))
sql("DELETE FROM negocios WHERE nombre = %s", (NOMBRE,))
for t in ('negocios', 'servicios', 'profesionales', 'configuracion_horarios', 'citas', 'clientes', 'plantillas_mensajes'):
    sql(f"SELECT setval(pg_get_serial_sequence('{t}','id'), (SELECT COALESCE(MAX(id),0)+1 FROM {t}), false)")
NEG = sql("""INSERT INTO negocios (nombre, telefono_whatsapp, tipo_negocio, activo, configuracion, direccion, latitud, longitud)
             VALUES (%s, '3004440011', 'spa_unas', TRUE, '{}', 'Calle del Local 9', 6.2100, -75.5650) RETURNING id""", (NOMBRE,), uno=True)['id']
sql("""INSERT INTO configuracion_horarios (negocio_id, dia_semana, activo, hora_inicio, hora_fin)
       SELECT %s, d, TRUE, '08:00', '18:00' FROM generate_series(0, 7) d""", (NEG,))
SERV = sql("INSERT INTO servicios (negocio_id, nombre, duracion, precio, activo) VALUES (%s, 'Manicure', 60, 30000, TRUE) RETURNING id", (NEG,), uno=True)['id']
PRO = sql("INSERT INTO profesionales (negocio_id, nombre, especialidad, activo) VALUES (%s, 'Sofía Uñas', 'Uñas', TRUE) RETURNING id", (NEG,), uno=True)['id']
db.crear_plantillas_personalizadas_para_negocios()
sql("DELETE FROM conversaciones_chat WHERE clave LIKE %s", (f'chat:%\\_{NEG}',))

def configurar(domicilio_on, local_on):
    conf = {'a_domicilio': domicilio_on, 'atiende_local': local_on, 'zona': 'Medellín',
            'domicilio': {'base': {'direccion': 'Mi casa', **CASA}, 'tarifas': [{'hasta_km': 3, 'recargo': 5000}, {'hasta_km': 6, 'recargo': 8000}],
                          'max_km': 12, 'margen_min': 10}}
    sql("UPDATE negocios SET configuracion = %s WHERE id = %s", (json.dumps(conf), NEG))

app = Flask('dom'); app.secret_key = 'x'
class Ses(dict):
    permanent = False
def decir(texto, sid, ses):
    buf = io.StringIO()
    with app.test_request_context('/'), contextlib.redirect_stdout(buf):
        return H.procesar_mensaje_chat(user_message=texto, session_id=sid, negocio_id=NEG, session=ses)
def hasta_servicio(sid, ses, tel):
    r = decir('hola', sid, ses)
    r = decir(tel, sid, ses)
    if r['step'] == 'solicitando_nombre':
        r = decir('Laura Cliente', sid, ses)
    pasos = [r['step']]
    r = decir('1', sid, ses); pasos.append(r['step'])
    if r['step'] == 'seleccionando_profesional':
        r = decir('1', sid, ses); pasos.append(r['step'])
    assert r['step'] == 'seleccionando_servicio', (pasos, r['message'][:200])
    return decir('1', sid, ses)
def cita(cid):
    return sql("SELECT * FROM citas WHERE id = %s", (cid,), uno=True)
def ultima_cita():
    return sql("SELECT * FROM citas WHERE negocio_id = %s ORDER BY id DESC LIMIT 1", (NEG,), uno=True)
def conv(sid):
    return H.conversaciones_activas.get(f'{sid}_{NEG}', {})

# ══ 1. solo a domicilio, por el menú ══
configurar(True, False)
s1 = Ses()
r = hasta_servicio('d1', s1, '3001112233')
check('solo domicilio: tras el servicio pide la dirección', r['step'] == 'pidiendo_direccion' and 'A qué dirección' in r['message'], r['message'][:80])
check('no pregunta local o domicilio (solo hace domicilios)', 'En el local' not in r['message'])
r = decir('abc', 'd1', s1)
check('dirección incompleta se vuelve a pedir', r['step'] == 'pidiendo_direccion' and 'incompleta' in r['message'])
r = decir('Vereda Lejana km 5 lejos', 'd1', s1)
check('dirección fuera de zona se rechaza', r['step'] == 'pidiendo_direccion' and 'fuera de la zona' in r['message'], r['message'][:90])
r = decir('Calle Cerca 1 # 2-3, Apto 301', 'd1', s1)
check('dirección válida: sigue a las fechas', r['step'] == 'seleccionando_fecha', r['step'])
check('confirma la dirección tal como la escribió y el recargo', 'Calle Cerca 1 # 2-3, Apto 301' in r['message'] and '5.000' in r['message'], r['message'][:160])
check('la dirección no pasó por la IA ni perdió mayúsculas', conv('d1')['lugar']['direccion'] == 'Calle Cerca 1 # 2-3, Apto 301' and conv('d1')['lugar']['recargo'] == 5000)
FECHA1 = conv('d1')['fechas_disponibles'][1]['fecha']
r = decir('2', 'd1', s1)
check('muestra horas', r['step'] == 'agendando_hora', r['step'])
r = decir('1', 'd1', s1)
check('el resumen dice que es a domicilio, la dirección y el recargo',
      r['step'] == 'confirmando_cita' and 'A domicilio' in r['message'] and 'Apto 301' in r['message'] and 'Recargo' in r['message'], r['message'])
r = decir('1', 'd1', s1)
c1 = ultima_cita()
check('cita creada a domicilio', c1 and c1['modalidad'] == 'domicilio' and c1['direccion_cliente'] == 'Calle Cerca 1 # 2-3, Apto 301', dict(c1) if c1 else None)
check('con ubicación, distancia y recargo', c1['lat_cliente'] is not None and float(c1['recargo_domicilio']) == 5000 and float(c1['distancia_km']) > 1)
check('la confirmación muestra la dirección', 'Apto 301' in r['message'], r['message'][-200:])

# ── las horas del siguiente cliente respetan el trayecto ──
s2 = Ses()
r = hasta_servicio('d2', s2, '3001112244')
r = decir('Barrio medio calle 5 #4-4', 'd2', s2)
check('segunda dirección (más lejos): recargo del segundo rango', '8.000' in r['message'], r['message'][:160])
idx = next(i for i, f in enumerate(conv('d2')['fechas_disponibles']) if f['fecha'] == FECHA1)
r = decir(str(idx + 1), 'd2', s2)
horas = [H.normalizar_hora_usuario(h) for h in conv('d2')['todos_horarios']]
ini = DISP.a_minutos(str(c1['hora'])[:5])
pegada = f'{(ini + 60) // 60:02d}:{(ini + 60) % 60:02d}'
libres_sin_trayecto = DISP.horarios_libres(NEG, PRO, FECHA1, duracion=60)
check('sin trayecto la hora pegada a la cita estaría libre', pegada in libres_sin_trayecto, pegada)
check('con trayecto ya no se ofrece la hora pegada a la cita anterior', pegada not in horas, horas[:12])
check('pero sí horas más tarde', any(DISP.a_minutos(h) >= ini + 60 + 20 for h in horas), horas[:12])

# ══ 2. local y domicilio ══
configurar(True, True)
s3 = Ses()
r = hasta_servicio('a1', s3, '3001112255')
check('ambos: pregunta dónde', r['step'] == 'eligiendo_lugar' and 'En el local' in r['message'] and 'Calle del Local 9' in r['message'], r['message'][:120])
check('con botones local / domicilio', [o['value'] for o in r.get('options') or []] == ['1', '2'], r.get('options'))
r = decir('que vengan a mi casa', 'a1', s3)
check('«a mi casa» se entiende como domicilio', r['step'] == 'pidiendo_direccion', r['step'])
check('en «ambos» se puede volver al local', 'responde 1' in r['message'].replace('*', '').lower(), r['message'][-60:])
r = decir('1', 'a1', s3)
check('responder 1 cambia al local y sigue a las fechas', r['step'] == 'seleccionando_fecha' and conv('a1')['lugar'] == {'modalidad': 'local'}, r['step'])
decir('3', 'a1', s3); r = decir('1', 'a1', s3)
check('el resumen dice que es en el local', 'En el local' in r['message'], r['message'])
decir('1', 'a1', s3)
c3 = ultima_cita()
check('cita en el local queda marcada como local y sin dirección', c3['modalidad'] == 'local' and not c3['direccion_cliente'], dict(c3))
s4 = Ses()
r = hasta_servicio('a2', s4, '3001112266')
r = decir('xyz', 'a2', s4)
check('respuesta que no es local ni domicilio se vuelve a preguntar', r['step'] == 'eligiendo_lugar' and 'responde 1' in r['message'].replace('*', '').lower())
r = decir('2', 'a2', s4)
check('2 = domicilio: pide la dirección', r['step'] == 'pidiendo_direccion')
r = decir('Hola', 'a2', s4)
check('«hola» mientras se pide la dirección reinicia (no se toma como dirección)', r['step'] != 'pidiendo_direccion' and 'lugar' not in conv('a2'), r['step'])

# ══ 3. solo tienda: nada cambia ══
configurar(False, True)
s5 = Ses()
r = hasta_servicio('t1', s5, '3001112277')
check('solo tienda: va directo a las fechas, sin preguntar dirección', r['step'] == 'seleccionando_fecha' and 'dirección' not in r['message'].lower(), r['step'])
decir('3', 't1', s5); r = decir('1', 't1', s5)
check('resumen sin datos de domicilio', 'domicilio' not in r['message'].lower() and 'En el local' not in r['message'])
decir('1', 't1', s5)
check('cita normal sin modalidad', ultima_cita()['modalidad'] in (None, 'local') and not ultima_cita()['direccion_cliente'])

# ══ 4. IA ══
configurar(True, False)
FECHA_IA = conv('d1').get('x') or (dt.date.today() + dt.timedelta(days=3)).isoformat()
def ia(funcion, args, tel):
    with app.test_request_context('/'), contextlib.redirect_stdout(io.StringIO()):
        return funcion(args, NEG, tel, 'Marta Ia')
TEL = '3001112288'
H.conversaciones_activas[f'{TEL}_{NEG}'] = {'estado': 'ia_libre', 'telefono_cliente': TEL, 'cliente_nombre': 'Marta Ia',
                                             'timestamp': dt.datetime.now(H.tz_reloj)}
base_args = {'profesional_nombre': 'Sofía Uñas', 'servicio_nombre': 'Manicure', 'fecha': FECHA_IA, 'hora': '10:00'}
r = ia(H.ia_confirmar_agendamiento, dict(base_args), TEL)
check('IA sin dirección: el bot la pide', 'A qué dirección' in r and conv(TEL)['estado'] == 'pidiendo_direccion', r[:80])
import estado_conversacion
estado_conversacion.guardar(f'chat:{TEL}_{NEG}', conv(TEL))    # como lo guarda procesar_mensaje_chat al terminar el turno
s6 = Ses()
r = decir('Calle Cerca 10 # 20-30 casa 2', TEL, s6)
check('con la dirección vuelve al resumen para confirmar', r['step'] == 'confirmando_cita' and 'A domicilio' in r['message'] and 'casa 2' in r['message'], r['message'][:200])
r = decir('1', TEL, s6)
c6 = ultima_cita()
check('IA: cita creada con la dirección', c6['direccion_cliente'] == 'Calle Cerca 10 # 20-30 casa 2' and c6['modalidad'] == 'domicilio'
      and str(c6['fecha'])[:10] == FECHA_IA, dict(c6))
antes = sql("SELECT count(*) AS n FROM citas WHERE negocio_id=%s", (NEG,), uno=True)['n']
r = ia(H.ia_agendar_cita, {**base_args, 'hora': '15:00', 'cliente_telefono': '3001112299'}, '3001112299')
check('IA agendar_cita sin dirección no agenda y la pide', 'dirección' in r and sql("SELECT count(*) AS n FROM citas WHERE negocio_id=%s", (NEG,), uno=True)['n'] == antes, r[:80])
r = ia(H.ia_agendar_cita, {**base_args, 'hora': '15:00', 'cliente_telefono': '3001112299', 'direccion': 'Vereda lejos 1'}, '3001112299')
check('IA: dirección fuera de zona no agenda', 'fuera de la zona' in r, r[:80])
r = ia(H.ia_agendar_cita, {**base_args, 'hora': '15:00', 'cliente_telefono': '3001112299', 'modalidad': 'domicilio', 'direccion': 'Calle cerca 7, torre 2'}, '3001112299')
c7 = ultima_cita()
check('IA agendar_cita con dirección: agenda a domicilio', c7['direccion_cliente'] == 'Calle cerca 7, torre 2' and 'torre 2' in r and float(c7['recargo_domicilio']) == 5000, r[-200:])
check('sin trayecto las 11:00 (justo al terminar la cita de las 10) estarían libres', '11:00' in DISP.horarios_libres(NEG, PRO, FECHA_IA, duracion=60))
r = ia(H.ia_confirmar_agendamiento, {**base_args, 'hora': '11:00', 'direccion': 'Barrio medio 99'}, '3001112200')
check('IA: a una hora sin tiempo de llegar avisa y ofrece otras', 'no alcanza a llegar' in r and 'Horas posibles' in r, r[:160])
configurar(True, True)
r = ia(H.ia_agendar_cita, {**base_args, 'hora': '16:30', 'cliente_telefono': '3001112201'}, '3001112201')
check('IA en «ambos» sin modalidad: pregunta local o domicilio (sin «responde 1»)', 'local' in r and 'domicilio' in r and 'responde' not in r.lower(), r[:120])
r = ia(H.ia_agendar_cita, {**base_args, 'hora': '16:30', 'cliente_telefono': '3001112201', 'modalidad': 'local'}, '3001112201')
check('IA en «ambos» con modalidad local: agenda en el local', ultima_cita()['modalidad'] == 'local' and not ultima_cita()['direccion_cliente'], r[-120:])

# ── limpieza ──
for t in ('citas', 'profesionales', 'servicios', 'configuracion_horarios', 'clientes', 'plantillas_mensajes'):
    sql(f"DELETE FROM {t} WHERE negocio_id = %s", (NEG,))
sql("DELETE FROM negocios WHERE id = %s", (NEG,))
print('RESULTADO: ' + ('TODO OK' if ok else 'HAY FALLOS'), flush=True)
sys.exit(0 if ok else 1)
