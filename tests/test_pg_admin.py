"""Panel del súper admin: acceso, rutas viejas retiradas, registro de visitas/origen/actividad y métricas de uso.
PostgreSQL local; nunca toca producción."""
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

import admin_metricas as AM
from datetime import timedelta

ok = True
def check(n, c, extra=''):
    global ok; ok &= bool(c); print(('OK   ' if c else 'FALLO'), n, extra)

def sql(q, p=(), uno=False, todos=False):
    c = db.get_db_connection(); k = c.cursor(); k.execute(q, p)
    r = k.fetchone() if uno else (k.fetchall() if todos else None)
    c.commit(); c.close(); return r

AM.asegurar()
NOMBRE = 'Negocio Prueba Admin'
for t in ('citas', 'profesionales', 'servicios', 'configuracion_horarios', 'clientes', 'visitas_perfil'):
    sql(f"DELETE FROM {t} WHERE negocio_id IN (SELECT id FROM negocios WHERE nombre LIKE %s)", (NOMBRE + '%',))
sql("DELETE FROM negocios WHERE nombre LIKE %s", (NOMBRE + '%',))
for t in ('negocios', 'servicios', 'profesionales', 'configuracion_horarios', 'citas', 'clientes'):
    sql(f"SELECT setval(pg_get_serial_sequence('{t}','id'), (SELECT COALESCE(MAX(id),0)+1 FROM {t}), false)")
NEG = sql("""INSERT INTO negocios (nombre, telefono_whatsapp, tipo_negocio, activo, configuracion)
             VALUES (%s, '3007770011', 'barberia', TRUE, '{}') RETURNING id""", (NOMBRE,), uno=True)['id']
VACIO = sql("""INSERT INTO negocios (nombre, telefono_whatsapp, tipo_negocio, activo, configuracion)
               VALUES (%s, '3007770012', 'spa', TRUE, '{}') RETURNING id""", (NOMBRE + ' Vacío',), uno=True)['id']
sql("""INSERT INTO configuracion_horarios (negocio_id, dia_semana, activo, hora_inicio, hora_fin)
       SELECT %s, d, TRUE, '08:00', '18:00' FROM generate_series(1, 7) d""", (NEG,))
SERV = sql("INSERT INTO servicios (negocio_id, nombre, duracion, precio, activo) VALUES (%s, 'Corte', 30, 20000, TRUE) RETURNING id", (NEG,), uno=True)['id']
PRO = sql("INSERT INTO profesionales (negocio_id, nombre, activo) VALUES (%s, 'Ana Admin', TRUE) RETURNING id", (NEG,), uno=True)['id']
P.asegurar_slugs(forzar=True)
SLUG = P.slug_de(NEG)

def sesion(rol, negocio=None, uid=1):
    c = A.app.test_client()
    with c.session_transaction() as s:
        s['usuario_id'] = uid; s['usuario_rol'] = rol; s['usuario_nombre'] = 'Prueba'; s['csrf_token'] = 'tok'
        if negocio:
            s['negocio_id'] = negocio; s['negocio_nombre'] = NOMBRE
        if rol == 'profesional':
            s['profesional_id'] = PRO
    return c

# ── acceso ──
anon = A.app.test_client()
admin = sesion('superadmin')
dueno = sesion('propietario', NEG, uid=77)
check('sin sesión /admin manda al login', anon.get('/admin').status_code == 302)
check('un dueño no entra a /admin', dueno.get('/admin').status_code == 302)
r = admin.get('/admin')
html = r.get_data(as_text=True)
check('el súper admin ve el nuevo inicio', r.status_code == 200 and '¿Cómo va Wabot?' in html and NOMBRE in html)
check('el panel trae la gráfica y la tabla de negocios', 'Citas reservadas por día' in html and 'data-filtro' in html)
check('ya no está el botón de la tabla de imágenes', 'crear-tabla-imagenes' not in html and 'ejecutar-sql' not in html)
for dias in (7, 90):
    check(f'periodo de {dias} días', admin.get(f'/admin?dias={dias}').status_code == 200)
check('un periodo raro no rompe', admin.get('/admin?dias=abc').status_code == 200)
for ruta in ('/admin/ver-tablas', '/admin/check-system', '/admin/panel'):
    check(f'{ruta} ya no existe', dueno.get(ruta).status_code == 404 and admin.get(ruta).status_code == 404)

# ── visitas al perfil ──
def visitas():
    f = sql("SELECT COALESCE(SUM(visitas),0) AS v FROM visitas_perfil WHERE negocio_id=%s", (NEG,), uno=True)
    return int(f['v'])
NAV = {'User-Agent': 'Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) Safari/604.1'}
anon.get('/' + SLUG, headers=NAV); anon.get('/' + SLUG, headers=NAV)
check('cada visita al perfil se cuenta', visitas() == 2, visitas())
anon.get('/' + SLUG, headers={'User-Agent': 'WhatsApp/2.23 A'})
anon.get('/' + SLUG, headers={'User-Agent': 'Googlebot/2.1'})
check('las vistas previas y robots no cuentan', visitas() == 2, visitas())
dueno.get('/' + SLUG, headers=NAV); admin.get('/' + SLUG, headers=NAV)
check('el propio negocio y el admin no cuentan', visitas() == 2, visitas())

# ── origen de las citas ──
dias = anon.get(f'/api/reserva/{NEG}/dias').get_json()['dias']
FECHA = dias[2]['fecha']
r = anon.post(f'/api/reserva/{NEG}', json={'servicio_id': SERV, 'profesional_id': PRO, 'fecha': FECHA, 'hora': '10:00',
                                           'nombre': 'Laura', 'telefono': '310 123 4567'})
check('reserva en línea', r.status_code == 200, r.get_json())
fila = sql("SELECT origen FROM citas WHERE negocio_id=%s AND hora='10:00'", (NEG,), uno=True)
check('la reserva en línea queda con origen web', fila and fila['origen'] == 'web', fila)
r = dueno.post('/api/agenda/citas', json={'profesional_id': PRO, 'servicio_id': SERV, 'fecha': FECHA, 'hora': '12:00', 'nombre': 'Pedro'},
               headers={'X-CSRF-Token': 'tok'})
check('cita desde la agenda', r.status_code == 200, r.get_json())
check('la cita de la agenda queda con origen agenda',
      sql("SELECT origen FROM citas WHERE id=%s", (r.get_json()['id'],), uno=True)['origen'] == 'agenda')

# ── actividad del equipo ──
UID = sql("""INSERT INTO usuarios (nombre, email, password_hash, rol, negocio_id, activo)
             VALUES ('Dueño Admin', 'dueno.admin.prueba@ejemplo.com', 'x', 'propietario', %s, TRUE)
             ON CONFLICT (email) DO UPDATE SET negocio_id = EXCLUDED.negocio_id, ultima_actividad = NULL RETURNING id""", (NEG,), uno=True)['id']
yo = sesion('propietario', NEG, uid=UID)
yo.get('/agenda')
check('usar la app anota la última actividad', sql("SELECT ultima_actividad FROM usuarios WHERE id=%s", (UID,), uno=True)['ultima_actividad'] is not None)
sql("UPDATE usuarios SET ultima_actividad = NULL WHERE id=%s", (UID,))
yo.get('/agenda')
check('no se escribe en cada clic (máx. cada 5 min)', sql("SELECT ultima_actividad FROM usuarios WHERE id=%s", (UID,), uno=True)['ultima_actividad'] is None)

# ── resumen ──
r = AM.resumen(30)
mio = next(x for x in r['negocios'] if x['id'] == NEG)
vacio = next(x for x in r['negocios'] if x['id'] == VACIO)
check('el negocio con uso aparece como «Lo usa»', mio['estado'] == 'activo', mio['estado'])
check('cuenta sus citas, visitas y % en línea', mio['citas'] == 2 and mio['visitas'] == 2 and mio['web_pct'] == 50, mio)
check('el negocio sin nada aparece sin estrenar y con lo que le falta',
      vacio['estado'] == 'nuevo' and set(vacio['faltan']) == {'servicios', 'equipo', 'horario'}, vacio)
check('alerta de configuración incompleta', any('incompleta' in a['txt'] for a in r['alertas']))
check('la gráfica tiene un valor por día y origen', len(r['grafica']['dias']) == 30 and all(len(s['valores']) == 30 for s in r['grafica']['series']),
      [k for k in r['grafica']['series'][0]])
check('los KPI suman las citas', r['kpi']['citas'] >= 2 and r['kpi']['total'] >= 2)
sql("UPDATE negocios SET activo = FALSE WHERE id=%s", (VACIO,))
check('un negocio desactivado sale como apagado', next(x for x in AM.resumen(7)['negocios'] if x['id'] == VACIO)['estado'] == 'apagado')

for t in ('citas', 'profesionales', 'servicios', 'configuracion_horarios', 'clientes', 'visitas_perfil'):
    sql(f"DELETE FROM {t} WHERE negocio_id IN (%s, %s)", (NEG, VACIO))
sql("DELETE FROM usuarios WHERE id=%s", (UID,))
sql("DELETE FROM negocios WHERE id IN (%s, %s)", (NEG, VACIO))
print('RESULTADO: ' + ('TODO OK' if ok else 'HAY FALLOS'), flush=True)
sys.exit(0 if ok else 1)
