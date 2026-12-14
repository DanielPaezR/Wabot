"""Servicio a domicilio: casa de salida, recargo por distancia, tiempos en moto (Google simulado), horas que respetan
el trayecto entre citas, modalidad local/domicilio/ambos, editor y agenda. PostgreSQL local; nunca toca producción."""
import os as _os
_AQUI = _os.path.dirname(_os.path.abspath(__file__))
_SERVICIOS = _os.path.normpath(_os.path.join(_AQUI, '..', 'services'))
_SERVICIO = _os.path.join(_SERVICIOS, 'wabot_chat')
from _comun import url_bd_pg as _url_bd_pg
import os, sys, importlib, types
os.environ['DATABASE_URL'] = _url_bd_pg()
os.environ['SECRET_KEY'] = 'test'
os.environ['VAPID_PRIVATE_KEY'] = 'x'; os.environ['VAPID_PUBLIC_KEY'] = 'y'
os.environ.pop('SENTRY_DSN', None)
os.environ.pop('OPENAI_API_KEY', None)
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

import database as db
import publico as P
import app as A

import math, json
os.environ['GOOGLE_MAPS_API_KEY'] = 'clave-falsa'
import domicilio as D
import agenda as AG
import editor_perfil as ED

ok = True
def check(n, c, extra=''):
    global ok; ok &= bool(c); print(('OK   ' if c else 'FALLO'), n, extra)

def sql(q, p=(), uno=False, todos=False):
    c = db.get_db_connection(); k = c.cursor(); k.execute(q, p)
    r = k.fetchone() if uno else (k.fetchall() if todos else None)
    c.commit(); c.close(); return r

# ── Google simulado: lugares conocidos y rutas en moto a 20 km/h por calles (línea recta ×1,3) ──
CASA = {'lat': 6.2000, 'lng': -75.5700}
LUGARES = {
    'cerca': {'id': 'lugar_cerca_000001', 'txt': 'Calle Cerca 1, Medellín', 'lat': 6.2000, 'lng': -75.5560},     # ~1,5 km
    'medio': {'id': 'lugar_medio_000002', 'txt': 'Carrera Media 2, Medellín', 'lat': 6.2300, 'lng': -75.5700},   # ~3,3 km
    'lejos': {'id': 'lugar_lejos_000003', 'txt': 'Vereda Lejana, Antioquia', 'lat': 6.3200, 'lng': -75.5700},    # ~13 km
    'casa':  {'id': 'lugar_casa_0000004', 'txt': 'Mi Casa 123, Medellín', 'lat': CASA['lat'], 'lng': CASA['lng']},
}
LLAMADAS = {'matriz': 0, 'auto': 0, 'detalle': 0, 'texto': 0}

def km_entre(a, b):
    return D._haversine_km(a, b) * 1.3

class Resp:
    def __init__(self, datos): self.datos = datos; self.status_code = 200
    def json(self): return self.datos
    def raise_for_status(self): pass

def falso_post(url, json=None, timeout=None, headers=None):
    assert headers.get('X-Goog-Api-Key') == 'clave-falsa'
    if 'computeRouteMatrix' in url:
        LLAMADAS['matriz'] += 1
        assert json['travelMode'] == 'TWO_WHEELER'
        pts = lambda l: [{'lat': w['waypoint']['location']['latLng']['latitude'], 'lng': w['waypoint']['location']['latLng']['longitude']} for w in l]
        o, d = pts(json['origins']), pts(json['destinations'])
        out = []
        for i, a in enumerate(o):
            for j, b in enumerate(d):
                km = km_entre(a, b)
                out.append({'originIndex': i, 'destinationIndex': j, 'condition': 'ROUTE_EXISTS',
                            'distanceMeters': int(km * 1000), 'duration': f'{int(km / 20 * 3600)}s'})
        return Resp(out)
    if 'places:autocomplete' in url:
        LLAMADAS['auto'] += 1
        q = json['input'].lower()
        return Resp({'suggestions': [{'placePrediction': {'placeId': v['id'], 'text': {'text': v['txt']},
                     'structuredFormat': {'mainText': {'text': v['txt'].split(',')[0]}, 'secondaryText': {'text': 'Medellín'}}}}
                     for k, v in LUGARES.items() if k in q or q in v['txt'].lower()]})
    if 'places:searchText' in url:
        LLAMADAS['texto'] += 1
        q = json['textQuery'].lower()
        hits = [v for k, v in LUGARES.items() if k in q or q in v['txt'].lower()]
        return Resp({'places': [{'formattedAddress': v['txt'], 'location': {'latitude': v['lat'], 'longitude': v['lng']}} for v in hits[:1]]})
    raise AssertionError(url)

def falso_get(url, params=None, timeout=None, headers=None):
    LLAMADAS['detalle'] += 1
    pid = url.rsplit('/', 1)[-1]
    v = next(v for v in LUGARES.values() if v['id'] == pid)
    return Resp({'formattedAddress': v['txt'], 'location': {'latitude': v['lat'], 'longitude': v['lng']}})

D.requests.post = falso_post
D.requests.get = falso_get

# ── unidades ──
cfg = D.config_domicilio({'a_domicilio': True, 'domicilio': {'base': CASA, 'tarifas': [{'hasta_km': 6, 'recargo': 8000}, {'hasta_km': 3, 'recargo': 5000}], 'max_km': 12}})
check('rangos ordenados por km', [t['hasta_km'] for t in cfg['tarifas']] == [3, 6])
check('recargo por rango', D.recargo_para(cfg, 1.2) == 5000 and D.recargo_para(cfg, 3) == 5000 and D.recargo_para(cfg, 4.5) == 8000)
check('entre el último rango y el máximo se cobra el último', D.recargo_para(cfg, 9) == 8000)
check('más allá del máximo queda fuera de zona', D.recargo_para(cfg, 12.5) is None)
check('sin máximo, más allá del último rango queda fuera', D.recargo_para(D.config_domicilio({'a_domicilio': True, 'domicilio': {'tarifas': [{'hasta_km': 3, 'recargo': 1}]}}), 4) is None)
check('solo domicilio no atiende en local', not cfg['local'])
check('margen por defecto 10 min', cfg['margen'] == 10)
e = D.estimar(CASA, LUGARES['medio'])
check('estimación sin Google es razonable', 3000 < e['metros'] < 6000 and e['estimado'], e)

# ── datos: spa de uñas que solo va a domicilio ──
NOMBRE = 'Spa Uñas Prueba Domicilio'
for t in ('citas', 'profesionales', 'servicios', 'configuracion_horarios', 'clientes'):
    sql(f"DELETE FROM {t} WHERE negocio_id IN (SELECT id FROM negocios WHERE nombre = %s)", (NOMBRE,))
sql("DELETE FROM negocios WHERE nombre = %s", (NOMBRE,))
for t in ('negocios', 'servicios', 'profesionales', 'configuracion_horarios', 'citas', 'clientes'):
    sql(f"SELECT setval(pg_get_serial_sequence('{t}','id'), (SELECT COALESCE(MAX(id),0)+1 FROM {t}), false)")
NEG = sql("""INSERT INTO negocios (nombre, telefono_whatsapp, tipo_negocio, activo, configuracion)
             VALUES (%s, '3004445566', 'spa', TRUE, '{}') RETURNING id""", (NOMBRE,), uno=True)['id']
sql("""INSERT INTO configuracion_horarios (negocio_id, dia_semana, activo, hora_inicio, hora_fin)
       SELECT %s, d, TRUE, '08:00', '18:00' FROM generate_series(1, 7) d""", (NEG,))
SERV = sql("INSERT INTO servicios (negocio_id, nombre, duracion, precio, activo) VALUES (%s, 'Manicure', 60, 30000, TRUE) RETURNING id", (NEG,), uno=True)['id']
PRO = sql("INSERT INTO profesionales (negocio_id, nombre, activo) VALUES (%s, 'Sofía Uñas', TRUE) RETURNING id", (NEG,), uno=True)['id']
P.asegurar_slugs(forzar=True)

# ── editor: la dueña configura domicilio con su casa y rangos ──
cli = A.app.test_client()
with cli.session_transaction() as s:
    s['usuario_id'] = 9; s['usuario_rol'] = 'propietario'; s['negocio_id'] = NEG; s['csrf_token'] = 'tok'; s['negocio_nombre'] = NOMBRE
H = {'X-CSRF-Token': 'tok'}
base_editor = {'nombre': NOMBRE, 'whatsapp': '+57 300 444 5566', 'idiomas': ['es'], 'modalidad': 'domicilio', 'zona': 'Medellín',
               'domicilio': {'base': {'direccion': 'Mi Casa 123'}, 'tarifas': [{'hasta_km': 3, 'recargo': 5000}, {'hasta_km': 6, 'recargo': 8000}],
                             'max_km': 12, 'margen_min': 10}}
r = cli.post('/negocio/perfil/ubicar', json={'texto': 'mi casa 123'}, headers=H)
check('«Ubicar» encuentra la casa en el mapa', r.status_code == 200 and r.get_json()['lat'] == CASA['lat'], r.get_json())
r = cli.post('/negocio/perfil/guardar', json={**base_editor, 'zona': ''}, headers=H)
check('a domicilio exige la zona', r.status_code == 400 and r.get_json()['campo'] == 'zona')
r = cli.post('/negocio/perfil/guardar', json={**base_editor, 'domicilio': {**base_editor['domicilio'], 'tarifas': [{'hasta_km': -1, 'recargo': 5}]}}, headers=H)
check('rango inválido se rechaza', r.status_code == 400 and r.get_json()['campo'] == 'tarifas')
r = cli.post('/negocio/perfil/guardar', json={**base_editor, 'modalidad': 'ambos', 'direccion': ''}, headers=H)
check('«ambos» exige la dirección del local', r.status_code == 400 and r.get_json()['campo'] == 'direccion')
r = cli.post('/negocio/perfil/guardar', json=base_editor, headers=H)
j = r.get_json()
check('el editor guarda el domicilio', r.status_code == 200 and j['ok'], j)
check('la casa se ubica al guardar (sin pulsar «Ubicar»)', j.get('base') and j['base']['lat'] == CASA['lat'], j)
conf = json.loads(sql("SELECT configuracion FROM negocios WHERE id=%s", (NEG,), uno=True)['configuracion'])
check('configuración guardada', conf['a_domicilio'] and conf['atiende_local'] is False and conf['domicilio']['tarifas'][0] == {'hasta_km': 3.0, 'recargo': 5000.0}
      and conf['domicilio']['margen_min'] == 10 and conf['domicilio']['max_km'] == 12.0, conf.get('domicilio'))
pagina = cli.get('/negocio/editor')
check('el editor muestra la sección de domicilio', pagina.status_code == 200 and '¿De dónde sales?' in pagina.get_data(as_text=True))

N = P.negocio_por_id(NEG, publico=True)
check('negocio solo a domicilio', N['modalidad'] == 'domicilio' and N['a_domicilio'] and not N['atiende_local'])
html = cli.get('/' + P.slug_de(NEG)).get_data(as_text=True)
check('la casa de la dueña no aparece en el perfil público', 'Mi Casa 123' not in html)
check('el perfil trae modalidad y rangos para la reserva', '"modalidad": "domicilio"' in html or '"modalidad":"domicilio"' in html)

# ── cotizar ──
pub = A.app.test_client()
sug = pub.get(f'/api/reserva/{NEG}/lugares?q=medio&s=abc').get_json()
check('autocompletar devuelve sugerencias', sug['ok'] and sug['sugerencias'][0]['place_id'] == LUGARES['medio']['id'], sug)
c1 = pub.post(f'/api/reserva/{NEG}/cotizar', json={'place_id': LUGARES['cerca']['id']}).get_json()
check('cerca: rango 1 (≤3 km)', c1['ok'] and c1['recargo'] == 5000 and c1['km'] < 3 and not c1['estimado'], c1)
c2 = pub.post(f'/api/reserva/{NEG}/cotizar', json={'place_id': LUGARES['medio']['id']}).get_json()
check('medio: rango 2 (3–6 km)', c2['ok'] and c2['recargo'] == 8000 and 3 < c2['km'] <= 6, c2)
check('el recargo viene con formato de moneda', '8.000' in c2['recargo_txt'], c2['recargo_txt'])
c3 = pub.post(f'/api/reserva/{NEG}/cotizar', json={'place_id': LUGARES['lejos']['id']})
check('lejos: fuera de zona', c3.status_code == 400 and c3.get_json().get('fuera'), c3.get_json())
c4 = pub.post(f'/api/reserva/{NEG}/cotizar', json={'texto': 'carrera media'}).get_json()
check('cotizar también con texto escrito', c4['ok'] and c4['recargo'] == 8000)
antes = LLAMADAS['matriz']
pub.post(f'/api/reserva/{NEG}/cotizar', json={'place_id': LUGARES['medio']['id']})
check('la segunda vez sale de la caché (no paga Google)', LLAMADAS['matriz'] == antes)
check('rutas_cache guarda trayectos', sql("SELECT count(*) AS n FROM rutas_cache", uno=True)['n'] >= 2)

# ── horas con desplazamiento ──
dias = pub.get(f'/api/reserva/{NEG}/dias').get_json()['dias']
FECHA = dias[2]['fecha']
def horas(lugar_tok=None):
    q = f'/api/reserva/{NEG}/horarios?servicio_id={SERV}&fecha={FECHA}&modalidad=domicilio' + (f'&lugar={lugar_tok}' if lugar_tok else '')
    return [h['hora'] for h in pub.get(q).get_json()['horarios']]
h0 = horas(c1['lugar'])
check('día vacío: todas las horas', '08:00' in h0 and '10:00' in h0 and '11:00' in h0 and '17:00' in h0)

def reservar(**extra):
    d = {'servicio_id': SERV, 'profesional_id': PRO, 'fecha': FECHA, 'hora': '10:00', 'nombre': 'clara cerca', 'telefono': '310 555 0001',
         'modalidad': 'domicilio', 'lugar': c1['lugar'], 'detalle': 'Apto 301'}
    d.update(extra)
    return pub.post(f'/api/reserva/{NEG}', json=d)

r = reservar(lugar='token-falso')
check('lugar manipulado se rechaza (pide elegir de la lista)', r.status_code == 400 and r.get_json()['campo'] == 'direccion', r.get_json())
r = reservar(lugar=None, direccion='una dirección cualquiera')
check('con Google activo no se acepta dirección sin ubicar', r.status_code == 400)
r = reservar()
j = r.get_json()
check('reserva a domicilio funciona', r.status_code == 200 and j['ok'], j)
check('la respuesta trae recargo y total', j['cita']['recargo_txt'] and '5.000' in j['cita']['recargo_txt'] and '35.000' in j['cita']['total_txt'], j['cita'])
check('la dirección incluye el detalle', j['cita']['direccion'] == 'Calle Cerca 1, Medellín · Apto 301', j['cita']['direccion'])
cita = sql("SELECT * FROM citas WHERE id=%s", (j['cita']['id'],), uno=True)
check('la cita guarda modalidad, coordenadas, recargo y distancia', cita['modalidad'] == 'domicilio' and abs(cita['lat_cliente'] - 6.2) < 1e-6
      and float(cita['recargo_domicilio']) == 5000 and float(cita['distancia_km']) < 3, dict(cita))

# trayecto cerca → medio: ~4,3 km a 20 km/h ≈ 13 min + 10 de margen ≈ 23 min
viaje = math.ceil(km_entre(LUGARES['cerca'], LUGARES['medio']) / 20 * 60) + 10
h1 = horas(c2['lugar'])
def m(h): a, b = h.split(':'); return int(a) * 60 + int(b)
check('justo al terminar (11:00) no alcanza a llegar', '11:00' not in h1 and '11:15' not in h1, h1[:12])
primera_despues = min(x for x in h1 if m(x) >= 11 * 60)
check('la siguiente hora ofrecida respeta trayecto + margen', m(primera_despues) >= 11 * 60 + viaje and m(primera_despues) < 11 * 60 + viaje + 15, (primera_despues, viaje))
check('antes de la cita tampoco queda pegado (9:00 no, porque terminaría 10:00 sin tiempo de viaje)', '09:00' not in h1 and '08:00' in h1, h1[:6])
mismo = horas(c1['lugar'])
check('en el mismo lugar no hay trayecto: 11:00 sí está', '11:00' in mismo)
r = reservar(hora='11:00', lugar=c2['lugar'], telefono='3105550002', nombre='Mario Medio')
check('reservar una hora sin tiempo de viaje se rechaza (409)', r.status_code == 409)
r = reservar(hora=primera_despues, lugar=c2['lugar'], telefono='3105550002', nombre='Mario Medio')
check('reservar la hora corrida funciona', r.status_code == 200 and r.get_json()['cita']['recargo_txt'], r.get_json())

# ── agenda muestra el recargo y el mapa con coordenadas ──
filas = AG._citas_rango(NEG, FECHA, FECHA, [PRO])
with A.app.test_request_context('/agenda'):
    items = [AG._formatear(P.negocio_por_id(NEG), f) for f in filas]
check('la agenda muestra recargo, total y distancia', items[0].get('recargo_txt') and items[0].get('total_txt') and items[0].get('distancia_km') is not None, items[0])
check('el mapa de la agenda usa coordenadas y ruta en moto', 'travelmode=two-wheeler' in items[0]['mapa'] and '6.2' in items[0]['mapa'], items[0]['mapa'])

# ── ruta del día en la agenda: de la casa a la 1.ª cita, de cita en cita (sin volver a casa) y regreso ──
dia = cli.get(f'/api/agenda/dia?fecha={FECHA}').get_json()
cs = [c for c in dia['citas'] if c['estado'] == 'confirmado']
check('la agenda trae la ruta del día', dia['ok'] and PRO in [int(k) for k in dia['rutas']], dia.get('rutas'))
t0, t1 = cs[0].get('trayecto'), cs[1].get('trayecto')
ida = math.ceil(km_entre(CASA, LUGARES['cerca']) / 20 * 60)
check('primera cita: trayecto desde la casa', t0 and t0['desde'] == 'casa' and abs(t0['min'] - ida) <= 1 and t0['salir_txt'], t0)
check('segunda cita: trayecto desde la cita anterior (no desde la casa)', t1 and t1['desde'] == 'cita' and abs(t1['min'] - (viaje - 10)) <= 1, (t1, viaje))
check('la segunda cita alcanza (holgura ≥ 0)', t1['holgura'] is not None and t1['holgura'] >= 0, t1)
reg = dia['rutas'][str(PRO)].get('regreso') if str(PRO) in dia['rutas'] else dia['rutas'][PRO].get('regreso')
check('al final, volver a casa desde la última cita', reg and abs(reg['min'] - km_entre(LUGARES['medio'], CASA) / 20 * 60) <= 1 and reg['mapa'], reg)
check('la cita trae coordenadas para Waze/Uber', cs[1].get('lat') == LUGARES['medio']['lat'])
# ajustar a mano el tiempo para llegar
r = cli.post(f"/api/agenda/citas/{cs[1]['id']}/traslado", json={'minutos': 500}, headers=H)
check('minutos fuera de rango se rechazan', r.status_code == 400)
r = cli.post(f"/api/agenda/citas/{cs[1]['id']}/traslado", json={'minutos': 60}, headers=H)
check('ajustar el tiempo para llegar', r.status_code == 200 and r.get_json()['minutos'] == 60)
t1b = [c for c in cli.get(f'/api/agenda/dia?fecha={FECHA}').get_json()['citas'] if c['id'] == cs[1]['id']][0]['trayecto']
check('la agenda usa el tiempo ajustado y avisa que no alcanza', t1b['min'] == 60 and t1b['editado'] and t1b['holgura'] < 0, t1b)
# el tiempo ajustado también se respeta al ofrecer horas: 90 min para llegar a la cita de las 10:00
check('antes del ajuste, las 8:00 en el mismo lugar están libres', '08:00' in horas(c1['lugar']))
cli.post(f"/api/agenda/citas/{cs[0]['id']}/traslado", json={'minutos': 90}, headers=H)
check('con 90 min para llegar a las 10:00, ya no se ofrece 8:00–9:00', '08:00' not in horas(c1['lugar']), horas(c1['lugar'])[:4])
cli.post(f"/api/agenda/citas/{cs[0]['id']}/traslado", json={'minutos': None}, headers=H)
cli.post(f"/api/agenda/citas/{cs[1]['id']}/traslado", json={'minutos': ''}, headers=H)
check('vaciar el ajuste vuelve al tiempo de Google', '08:00' in horas(c1['lugar'])
      and sql("SELECT traslado_min FROM citas WHERE id=%s", (cs[1]['id'],), uno=True)['traslado_min'] is None)

# ── «ambos»: el cliente puede elegir el local (sin recargo) ──
sql("UPDATE negocios SET direccion = 'Local Centro', latitud = %s, longitud = %s WHERE id = %s", (CASA['lat'], CASA['lng'], NEG))
conf['atiende_local'] = True
sql("UPDATE negocios SET configuracion = %s WHERE id = %s", (json.dumps(conf), NEG))
N = P.negocio_por_id(NEG, publico=True)
check('modalidad ambos', N['modalidad'] == 'ambos')
html = pub.get('/' + P.slug_de(NEG)).get_data(as_text=True)
check('el perfil dice «En el local y a domicilio»', 'En el local y a domicilio' in html)
r = reservar(modalidad='local', lugar=None, hora='15:00', telefono='3105550003', nombre='Lina Local')
j = r.get_json()
check('reserva en el local sin recargo ni dirección', r.status_code == 200 and not j['cita']['recargo_txt'] and not j['cita']['direccion'], j)
check('la cita en el local queda marcada', sql("SELECT modalidad FROM citas WHERE id=%s", (j['cita']['id'],), uno=True)['modalidad'] == 'local')

# ── sin Google: tiempo fijo entre citas y primer rango ──
del os.environ['GOOGLE_MAPS_API_KEY']
check('sin clave no hay Google', not D.hay_google())
check('sin clave el autocompletar no consulta', D.autocompletar('medio') == [])
h2 = [h['hora'] for h in pub.get(f'/api/reserva/{NEG}/horarios?servicio_id={SERV}&fecha={FECHA}&modalidad=domicilio').get_json()['horarios']]
# Lina termina 16:00 en el local: sin ubicación del destino se reservan 20 + 10 min
check('sin ubicación se reserva un tiempo fijo después de cada cita', '16:00' not in h2 and '16:15' not in h2 and '16:30' in h2, [x for x in h2 if x >= '15:00'])
r = reservar(lugar=None, direccion='Barrio Laureles casa 4', hora='16:30', telefono='3105550004', nombre='Tomás Texto')
j = r.get_json()
check('sin Google se acepta la dirección escrita con el primer rango', r.status_code == 200 and '5.000' in j['cita']['recargo_txt'], j)
os.environ['GOOGLE_MAPS_API_KEY'] = 'clave-falsa'

# ── los tres modos se pueden activar y desactivar: ambos / solo tienda / solo domicilio ──
import disponibilidad as DISP
def horas_equipo(modalidad):
    r = cli.get(f'/api/agenda/horarios?profesional_id={PRO}&servicio_id={SERV}&fecha={FECHA}&modalidad={modalidad}').get_json()
    return [h['hora'] for h in r['horarios']]
crudas = DISP.horarios_libres(NEG, PRO, FECHA, duracion=60)
def nueva(**d):
    base_d = {'profesional_id': PRO, 'servicio_id': SERV, 'fecha': FECHA, 'nombre': 'Cliente Agenda'}
    base_d.update(d)
    return cli.post('/api/agenda/citas', json=base_d, headers=H)
def poner_modo(dom, local):
    conf['a_domicilio'], conf['atiende_local'] = dom, local
    sql("UPDATE negocios SET configuracion = %s WHERE id = %s", (json.dumps(conf), NEG))

# ambos
pagina = cli.get('/agenda').get_data(as_text=True)
check('la agenda sabe que el negocio atiende en ambos sitios', '"modalidad": "ambos"' in pagina or '"modalidad":"ambos"' in pagina)
hd = horas_equipo('domicilio')
check('ambos: al agendar a domicilio desde la agenda se deja el trayecto', set(hd) <= set(crudas) and len(hd) < len(crudas), (hd, crudas))
r = nueva(hora=hd[0], modalidad='domicilio')
check('ambos: a domicilio sin dirección se rechaza', r.status_code == 400 and r.get_json()['campo'] == 'direccion')
r = nueva(hora=hd[0], modalidad='local', direccion='esto se ignora')
cl = sql("SELECT modalidad, direccion_cliente FROM citas WHERE id=%s", (r.get_json().get('id'),), uno=True)
check('ambos: cita en el local queda marcada «local» y sin dirección', r.status_code == 200 and cl['modalidad'] == 'local' and not cl['direccion_cliente'], cl)

# solo tienda
poner_modo(False, True)
N = P.negocio_por_id(NEG, publico=True)
check('solo tienda: modalidad local, sin domicilio', N['modalidad'] == 'local' and not N['a_domicilio'])
crudas = DISP.horarios_libres(NEG, PRO, FECHA, duracion=60)
check('solo tienda: la agenda no descuenta trayectos', horas_equipo('domicilio') == crudas)
pub_h = [h['hora'] for h in pub.get(f'/api/reserva/{NEG}/horarios?servicio_id={SERV}&fecha={FECHA}').get_json()['horarios']]
check('solo tienda: la reserva en línea tampoco', pub_h == crudas, (pub_h, crudas))
html = pub.get('/' + P.slug_de(NEG)).get_data(as_text=True)
import re as _re
check('solo tienda: el perfil no habla de domicilio ni pide dirección', '<strong>En el local y a domicilio</strong>' not in html and '<strong>A domicilio</strong>' not in html
      and _re.search(r'"a_domicilio":\s*false', html) and _re.search(r'"modalidad":\s*"local"', html))
r = nueva(hora=crudas[-1], direccion='Calle 1', modalidad='domicilio')
cl = sql("SELECT modalidad, direccion_cliente FROM citas WHERE id=%s", (r.get_json().get('id'),), uno=True)
check('solo tienda: una cita de la agenda nunca queda a domicilio', r.status_code == 200 and cl['modalidad'] != 'domicilio' and not cl['direccion_cliente'], cl)
check('solo tienda: la agenda no calcula rutas', cli.get(f'/api/agenda/dia?fecha={FECHA}').get_json()['rutas'] == {})
sql("DELETE FROM citas WHERE id=%s", (r.get_json()['id'],))

# solo domicilio
poner_modo(True, False)
N = P.negocio_por_id(NEG, publico=True)
check('solo domicilio', N['modalidad'] == 'domicilio')
hd = horas_equipo('local')      # aunque pidan «local», en solo domicilio cuenta como domicilio
r = nueva(hora=hd[-1], modalidad='local')
check('solo domicilio: la agenda exige la dirección', r.status_code == 400 and r.get_json()['campo'] == 'direccion')
r = nueva(hora=hd[-1], direccion='Calle Cerca 1')
cl = sql("SELECT modalidad, direccion_cliente FROM citas WHERE id=%s", (r.get_json().get('id'),), uno=True)
check('solo domicilio: la cita queda a domicilio con su dirección', r.status_code == 200 and cl['modalidad'] == 'domicilio' and cl['direccion_cliente'] == 'Calle Cerca 1', cl)

# ── traducciones de la reserva ──
import i18n
faltan = [k for k in ('donde_te_atendemos', 'en_tu_casa', 'recargo_domicilio', 'fuera_de_zona', 'elige_de_lista', 'continuar', 'total')
          for idioma in ('es', 'en', 'nl', 'pap') if i18n.t(k, idioma) == k]
check('textos nuevos en los 4 idiomas', not faltan, faltan)

# limpieza: no dejar el negocio de prueba (otras pruebas borran negocios y chocarían con las llaves foráneas)
for t in ('citas', 'clientes', 'notificaciones_profesional'):
    try:
        sql(f"DELETE FROM {t} WHERE " + ('profesional_id = %s' if t == 'notificaciones_profesional' else 'negocio_id = %s'), (PRO if t == 'notificaciones_profesional' else NEG,))
    except Exception as e:
        print('limpieza', t, e)
sql("DELETE FROM profesional_servicios WHERE profesional_id = %s", (PRO,))
for t in ('profesionales', 'servicios', 'configuracion_horarios'):
    sql(f"DELETE FROM {t} WHERE negocio_id = %s", (NEG,))
try:
    sql("DELETE FROM negocios WHERE id = %s", (NEG,))
except Exception as e:
    print('limpieza negocio', e)
print('' + 'RESULTADO: ' + ('TODO OK' if ok else 'HAY FALLOS'), flush=True)
