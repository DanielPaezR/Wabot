"""Marketing: enlace y QR del negocio, promociones del dueño (descuento o precio especial) que se ven en el perfil y se
cobran en la reserva, y la agenda con el precio de promoción. PostgreSQL local; nunca toca producción."""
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
import agenda as AG

import marketing as MK
from datetime import timedelta

ok = True
def check(n, c, extra=''):
    global ok; ok &= bool(c); print(('OK   ' if c else 'FALLO'), n, extra)

def sql(q, p=(), uno=False, todos=False):
    c = db.get_db_connection(); k = c.cursor(); k.execute(q, p)
    r = k.fetchone() if uno else (k.fetchall() if todos else None)
    c.commit(); c.close(); return r

MK.asegurar_tabla()
NOMBRE = 'Barbería Prueba Marketing'
for t in ('citas', 'promociones', 'profesionales', 'servicios', 'configuracion_horarios', 'clientes'):
    sql(f"DELETE FROM {t} WHERE negocio_id IN (SELECT id FROM negocios WHERE nombre = %s)", (NOMBRE,))
sql("DELETE FROM negocios WHERE nombre = %s", (NOMBRE,))
for t in ('negocios', 'servicios', 'profesionales', 'configuracion_horarios', 'citas', 'clientes', 'promociones'):
    sql(f"SELECT setval(pg_get_serial_sequence('{t}','id'), (SELECT COALESCE(MAX(id),0)+1 FROM {t}), false)")
NEG = sql("""INSERT INTO negocios (nombre, telefono_whatsapp, tipo_negocio, activo, configuracion)
             VALUES (%s, '3007778899', 'barberia', TRUE, '{}') RETURNING id""", (NOMBRE,), uno=True)['id']
sql("""INSERT INTO configuracion_horarios (negocio_id, dia_semana, activo, hora_inicio, hora_fin)
       SELECT %s, d, TRUE, '08:00', '18:00' FROM generate_series(1, 7) d""", (NEG,))
CORTE = sql("INSERT INTO servicios (negocio_id, nombre, duracion, precio, activo) VALUES (%s, 'Corte clásico', 30, 30000, TRUE) RETURNING id", (NEG,), uno=True)['id']
BARBA = sql("INSERT INTO servicios (negocio_id, nombre, duracion, precio, activo) VALUES (%s, 'Barba', 30, 20000, TRUE) RETURNING id", (NEG,), uno=True)['id']
PRO = sql("INSERT INTO profesionales (negocio_id, nombre, activo) VALUES (%s, 'Andrés Barbero', TRUE) RETURNING id", (NEG,), uno=True)['id']
P.asegurar_slugs(forzar=True)
SLUG = P.slug_de(NEG)
# concurso antiguo de un profesional: no es una promoción de precio y no debe salir
sql("""INSERT INTO promociones (negocio_id, profesional_id, titulo, tipo_promocion, activo)
       VALUES (%s, %s, 'Concurso de fotos viejo', 'concurso_fotos', TRUE)""", (NEG, PRO))

# ── acceso ──
anon = A.app.test_client()
check('sin sesión no entra al marketing', anon.get('/negocio/marketing').status_code in (302, 403))

cli = A.app.test_client()
with cli.session_transaction() as s:
    s['usuario_id'] = 9; s['usuario_rol'] = 'propietario'; s['negocio_id'] = NEG; s['csrf_token'] = 'tok'; s['negocio_nombre'] = NOMBRE
H = {'X-CSRF-Token': 'tok'}
r = cli.get('/negocio/marketing')
html = r.get_data(as_text=True)
check('la página de marketing carga', r.status_code == 200 and 'Tu página de reservas' in html and 'Corte clásico' in html)
check('el menú del panel enlaza a Marketing', '/negocio/marketing' in cli.get('/negocio/editor').get_data(as_text=True))

# ── QR ──
r = cli.get(f'/negocio/marketing/qr.png?ruta=/{SLUG}')
check('QR del perfil', r.status_code == 200 and r.mimetype == 'image/png' and r.data[:8] == b'\x89PNG\r\n\x1a\n')
check('QR de un servicio', cli.get(f'/negocio/marketing/qr.png?ruta=/{SLUG}?servicio={CORTE}').status_code == 200)
check('QR de un profesional', cli.get(f'/negocio/marketing/qr.png?ruta=/{SLUG}/andres-barbero').status_code == 200)
check('QR no sirve para páginas ajenas', cli.get('/negocio/marketing/qr.png?ruta=https://malo.com').status_code == 400
      and cli.get('/negocio/marketing/qr.png?ruta=/otro-negocio').status_code == 400)

# ── QR con diseño (la subida a Cloudinary se simula) ──
import io as _io
from PIL import Image as _Img
def _png(lado):
    b = _io.BytesIO(); _Img.new('RGB', (lado, lado), 'white').save(b, 'PNG'); return b.getvalue()
subidas = []
MK._subir = lambda contenido, carpeta, nombre: (subidas.append((carpeta, nombre)) or f'https://res.cloudinary.com/demo/image/upload/v1/{carpeta}/{nombre}')
def subir_qr(datos, nombre='qr.png', cliente=cli, hdr=H):
    return cliente.post('/negocio/marketing/qr-diseno', data={'imagen': (_io.BytesIO(datos), nombre)}, headers=hdr, content_type='multipart/form-data')
check('sin QR con diseño al empezar', MK.qr_diseno_de(NEG) is None and 'Subir mi QR con diseño' in html)
check('QR con diseño pide CSRF', subir_qr(_png(600), hdr={}).status_code == 403)
check('QR con diseño rechaza lo que no es imagen', subir_qr(b'no soy una imagen', 'x.png').status_code == 400)
check('QR con diseño rechaza imágenes muy pequeñas', subir_qr(_png(120)).status_code == 400)
sql("UPDATE negocios SET configuracion = %s WHERE id = %s", ('{"zona_prueba": "x"}', NEG))
r = subir_qr(_png(800))
q = (r.get_json() or {}).get('qr_diseno') or {}
check('subir el QR con diseño', r.status_code == 200 and q.get('url', '').startswith('https://res.cloudinary.com/')
      and '/image/upload/fl_attachment/' in q.get('descarga', '') and subidas and subidas[-1][0] == f'wabot/negocio_{NEG}/marketing', r.get_json())
conf = sql("SELECT configuracion FROM negocios WHERE id=%s", (NEG,), uno=True)['configuracion']
conf = conf if isinstance(conf, dict) else __import__('json').loads(conf)
check('el QR con diseño se guarda sin borrar el resto de la configuración', conf.get('marketing', {}).get('qr_diseno') == q.get('url') and conf.get('zona_prueba') == 'x', conf.keys())
check('la página de marketing trae el QR con diseño', q.get('url', '') in cli.get('/negocio/marketing').get_data(as_text=True))
otro_qr = A.app.test_client()
with otro_qr.session_transaction() as s:
    s['usuario_id'] = 10; s['usuario_rol'] = 'propietario'; s['negocio_id'] = NEG + 100000; s['csrf_token'] = 'tok'
otro_qr.post('/negocio/marketing/qr-diseno/quitar', headers=H)
check('otro negocio no toca el QR con diseño', MK.qr_diseno_de(NEG) is not None)
r = cli.post('/negocio/marketing/qr-diseno/quitar', headers=H)
check('quitar el QR con diseño', r.status_code == 200 and MK.qr_diseno_de(NEG) is None)

# ── crear promociones ──
def guardar(**d):
    return cli.post('/negocio/marketing/promocion', json=d, headers=H)
check('sin token CSRF se rechaza', cli.post('/negocio/marketing/promocion', json={'titulo': 'x'}).status_code == 400)
r = guardar(titulo='ab', tipo='descuento', valor=20)
check('título corto se rechaza', r.status_code == 400 and r.get_json()['campo'] == 'titulo')
r = guardar(titulo='Lunes locos', tipo='descuento', valor=95, servicio_id=CORTE)
check('descuento > 90 % se rechaza', r.status_code == 400 and r.get_json()['campo'] == 'valor')
r = guardar(titulo='Barba barata', tipo='precio', valor='25000', servicio_id=BARBA)
check('precio especial mayor que el normal se rechaza', r.status_code == 400 and r.get_json()['campo'] == 'valor', r.get_json())
r = guardar(titulo='Fechas al revés', tipo='descuento', valor=10, desde='2030-02-01', hasta='2030-01-01')
check('fechas invertidas se rechazan', r.status_code == 400 and r.get_json()['campo'] == 'hasta')
r = guardar(titulo='Servicio ajeno', tipo='descuento', valor=10, servicio_id=999999)
check('servicio de otro negocio se rechaza', r.status_code == 400 and r.get_json()['campo'] == 'servicio_id')

hoy = MK.localizacion.ahora_en(NEG).date()
r = guardar(titulo='Martes de corte', descripcion='20 % en tu corte', tipo='descuento', valor=20, servicio_id=CORTE,
            hasta=(hoy + timedelta(days=30)).isoformat())
j = r.get_json()
check('promo de descuento creada', r.status_code == 200 and j['ok'] and any(p['titulo'] == 'Martes de corte' for p in j['promociones']), j)
check('el concurso viejo no aparece en la lista', all(p['tipo'] != 'concurso_fotos' for p in j['promociones']))
DESC = next(p['id'] for p in j['promociones'] if p['titulo'] == 'Martes de corte')
r = guardar(titulo='Barba express', tipo='precio', valor='15.000', servicio_id=BARBA, hasta=(hoy + timedelta(days=2)).isoformat())
check('promo de precio especial creada (con punto de miles)', r.status_code == 200, r.get_json())
PREC = next(p for p in r.get_json()['promociones'] if p['titulo'] == 'Barba express')
check('el precio especial queda en 15000', PREC['precio_especial'] == 15000 and PREC['del_negocio'], PREC)
r = guardar(titulo='Ven con un amigo', descripcion='Trae a un amigo y gana un regalo', tipo='descuento', valor=10)
check('promo general (sin servicio) creada', r.status_code == 200)
GEN = next(p['id'] for p in r.get_json()['promociones'] if p['titulo'] == 'Ven con un amigo')

# editar
r = guardar(id=DESC, titulo='Martes de corte', descripcion='20 % en tu corte', tipo='descuento', valor=25, servicio_id=CORTE,
            hasta=(hoy + timedelta(days=30)).isoformat())
check('editar cambia el porcentaje', next(p for p in r.get_json()['promociones'] if p['id'] == DESC)['pct'] == 25)
# otra sesión (otro negocio) no puede tocarla
otro = A.app.test_client()
with otro.session_transaction() as s:
    s['usuario_id'] = 10; s['usuario_rol'] = 'propietario'; s['negocio_id'] = NEG + 100000; s['csrf_token'] = 'tok'
otro.post(f'/negocio/marketing/promocion/{DESC}/estado', json={'accion': 'eliminar'}, headers=H)
check('otro negocio no puede borrar la promo', sql("SELECT 1 FROM promociones WHERE id=%s", (DESC,), uno=True) is not None)

# ── perfil público ──
html = anon.get('/' + SLUG).get_data(as_text=True)
check('el perfil muestra la promoción', 'Martes de corte' in html and 'Barba express' in html and 'Ven con un amigo' in html)
check('el perfil muestra el precio tachado y el nuevo', '<s>$30.000</s>' in html.replace(' ', '') or ('$30.000' in html and '$22.500' in html), '')
check('el concurso viejo no sale en el perfil', 'Concurso de fotos viejo' not in html)
datos = MK.promociones_publicas(NEG)
d1 = next(p for p in datos if p['id'] == DESC)
check('promo pública trae precio, antes y descuento', d1['precio_txt'].endswith('22.500') and d1['antes_txt'].endswith('30.000') and d1['pct'] == 25, d1)
d2 = next(p for p in datos if p['titulo'] == 'Barba express')
check('precio especial calcula el % de ahorro', d2['pct'] == 25 and d2['precio_txt'].endswith('15.000'), d2)

# ── reserva con la promoción ──
dias = anon.get(f'/api/reserva/{NEG}/dias').get_json()['dias']
FECHA = dias[1]['fecha']
def reservar(serv, hora, fecha=FECHA, tel='310 555 1001'):
    return anon.post(f'/api/reserva/{NEG}', json={'servicio_id': serv, 'profesional_id': PRO, 'fecha': fecha, 'hora': hora,
                                                   'nombre': 'cliente promo', 'telefono': tel})
r = reservar(CORTE, '09:00')
j = r.get_json()
check('reserva con promo funciona', r.status_code == 200 and j['ok'], j)
check('la respuesta trae el precio con promo y el de antes', j['cita']['precio_txt'].endswith('22.500') and j['cita'].get('antes_txt', '').endswith('30.000'), j['cita'])
cita = sql("SELECT * FROM citas WHERE id=%s", (j['cita']['id'],), uno=True)
check('la cita guarda promoción y precio', cita['promocion_id'] == DESC and float(cita['precio_promo']) == 22500, dict(cita))

r = reservar(BARBA, '10:00', tel='310 555 1002')
cita2 = sql("SELECT * FROM citas WHERE id=%s", (r.get_json()['cita']['id'],), uno=True)
check('precio especial se cobra en la reserva', float(cita2['precio_promo'] or 0) == 15000)

# después de la fecha final de la promo, la cita va a precio normal
tarde = next((d['fecha'] for d in dias if d['fecha'] > (hoy + timedelta(days=2)).isoformat()), None)
if tarde:
    r = reservar(BARBA, '11:00', fecha=tarde, tel='310 555 1003')
    cita3 = sql("SELECT * FROM citas WHERE id=%s", (r.get_json()['cita']['id'],), uno=True)
    check('cita después del vencimiento va sin promo', r.status_code == 200 and cita3['precio_promo'] is None and cita3['promocion_id'] is None)

# ── agenda ──
filas = AG._citas_rango(NEG, FECHA, FECHA, [PRO])
with A.app.test_request_context():
    items = {f['id']: AG._formatear(P.negocio_por_id(NEG), f) for f in filas}
item = items.get(cita['id']) or {}
check('la agenda muestra el precio de promoción', item.get('promo') and item['precio_txt'].endswith('22.500'), item)

# ── pausar / eliminar ──
r = cli.post(f'/negocio/marketing/promocion/{DESC}/estado', json={'accion': 'pausar'}, headers=H)
check('pausar desactiva', not next(p for p in r.get_json()['promociones'] if p['id'] == DESC)['activa'])
check('pausada no sale en el perfil', 'Martes de corte' not in anon.get('/' + SLUG).get_data(as_text=True))
r = reservar(CORTE, '14:00', tel='310 555 1004')
c4 = sql("SELECT * FROM citas WHERE id=%s", (r.get_json()['cita']['id'],), uno=True)
check('pausada no se cobra en la reserva', c4['precio_promo'] is None)
r = cli.post(f'/negocio/marketing/promocion/{DESC}/estado', json={'accion': 'activar'}, headers=H)
check('activar la vuelve a mostrar', next(p for p in r.get_json()['promociones'] if p['id'] == DESC)['vigente'])
r = cli.post(f'/negocio/marketing/promocion/{GEN}/estado', json={'accion': 'eliminar'}, headers=H)
check('eliminar la quita', all(p['id'] != GEN for p in r.get_json()['promociones']))

# limpieza
for t in ('citas', 'clientes', 'promociones', 'notificaciones_profesional'):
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
print('RESULTADO: ' + ('TODO OK' if ok else 'HAY FALLOS'), flush=True)
