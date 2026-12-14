"""API para Kyro (/api/kyro/v1): token obligatorio, estado con el contrato común y alta de negocios por JSON.
PostgreSQL local; nunca toca producción."""
import os as _os
_AQUI = _os.path.dirname(_os.path.abspath(__file__))
_SERVICIO = _os.path.normpath(_os.path.join(_AQUI, '..', 'services', 'wabot_chat'))
from _comun import url_bd_pg as _url_bd_pg
import os, sys, importlib, types
os.environ['DATABASE_URL'] = _url_bd_pg()
os.environ['SECRET_KEY'] = 'test'
os.environ['VAPID_PRIVATE_KEY'] = 'x'; os.environ['VAPID_PUBLIC_KEY'] = 'y'
os.environ.pop('SENTRY_DSN', None)
for v in ('CLOUDINARY_CLOUD_NAME', 'CLOUDINARY_API_KEY', 'CLOUDINARY_API_SECRET', 'KYRO_API_TOKEN'):
    os.environ.pop(v, None)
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
import app as A

ok = True
def check(n, c, extra=''):
    global ok; ok &= bool(c); print(('OK   ' if c else 'FALLO'), n, extra)

def sql(q, p=(), uno=False):
    c = db.get_db_connection(); k = c.cursor(); k.execute(q, p)
    r = k.fetchone() if uno else None
    c.commit(); c.close(); return r

SLUG = 'prueba-kyro-api'
CORREO = 'dueno.kyroapi@prueba.test'

def limpiar():
    fila = sql("SELECT id FROM negocios WHERE slug = %s", (SLUG,), uno=True)
    if fila:
        nid = fila['id']
        sql("DELETE FROM profesional_servicios WHERE profesional_id IN (SELECT id FROM profesionales WHERE negocio_id = %s)", (nid,))
        for t in ('citas', 'configuracion_horarios', 'servicios', 'profesionales', 'fotos_negocio', 'visitas_perfil', 'usuarios'):
            sql(f"DELETE FROM {t} WHERE negocio_id = %s", (nid,))
        sql("DELETE FROM negocios WHERE id = %s", (nid,))
    sql("DELETE FROM usuarios WHERE email = %s", (CORREO,))

limpiar()
for t in ('negocios', 'servicios', 'profesionales', 'configuracion_horarios', 'usuarios'):
    sql(f"SELECT setval(pg_get_serial_sequence('{t}','id'), (SELECT COALESCE(MAX(id),0)+1 FROM {t}), false)")

cli = A.app.test_client()
TOKEN = 'k' * 40
H = {'Authorization': f'Bearer {TOKEN}'}

# sin token configurado: 503
r = cli.get('/api/kyro/v1/estado', headers=H)
check('sin KYRO_API_TOKEN responde 503', r.status_code == 503, r.status_code)
os.environ['KYRO_API_TOKEN'] = TOKEN
check('sin cabecera: 401', cli.get('/api/kyro/v1/estado').status_code == 401)
check('token equivocado: 401', cli.get('/api/kyro/v1/estado', headers={'Authorization': 'Bearer ' + 'x' * 40}).status_code == 401)

r = cli.get('/api/kyro/v1/estado?dias=7', headers=H)
j = r.get_json()
check('estado: 200 y contrato', r.status_code == 200 and j['contrato'] == 'kyro.estado/1' and j['producto'] == 'wabot', r.status_code)
check('estado: totales y kpi', j['totales']['negocios'] >= 1 and any(k['clave'] == 'citas' for k in j['kpi']))
check('estado: negocios con estado y uso', all(n['estado'] in ('activo', 'bajando', 'nuevo', 'inactivo', 'apagado') and n['uso'] for n in j['negocios']))
check('estado: periodo respetado', j['periodo_dias'] == 7 and len(j['serie']['dias']) == 7)

DATOS = {
    'negocio': {'nombre': 'Barbería Kyro API', 'enlace': SLUG, 'tipo_negocio': 'barberia', 'whatsapp': '+57 300 111 2233', 'pais': 'CO'},
    'horario': {'lunes': ['09:00', '18:00']},
    'servicios': [{'nombre': 'Corte', 'duracion': 30, 'precio': 25000}],
    'equipo': [{'nombre': 'Ana', 'es_el_dueno': True}],
    'dueno': {'nombre': 'Ana', 'email': CORREO},
}
r = cli.post('/api/kyro/v1/negocios?validar=1', json=DATOS, headers=H)
check('validar: no crea', r.status_code == 200 and r.get_json()['valido'] and not sql("SELECT 1 FROM negocios WHERE slug=%s", (SLUG,), uno=True))
r = cli.post('/api/kyro/v1/negocios', json={'negocio': {'nombre': 'x'}}, headers=H)
check('datos incompletos: 400 con mensaje', r.status_code == 400 and 'Falta' in r.get_json()['error'])
r = cli.post('/api/kyro/v1/negocios', json=dict(DATOS, fotos_url={'logo.jpg': 'https://evil.example.com/a.jpg'}), headers=H)
check('fotos de un host no permitido: 400', r.status_code == 400)
r = cli.post('/api/kyro/v1/negocios', json=DATOS, headers=H)
j = r.get_json()
check('crear: 201 con id, enlace y clave del dueño', r.status_code == 201 and j['id'] and j['enlace'].endswith('/' + SLUG) and j['claves'] and j['claves'][0]['email'] == CORREO, (r.status_code, j))
r = cli.post('/api/kyro/v1/negocios', json=DATOS, headers=H)
check('repetir: 200, actualiza sin claves nuevas', r.status_code == 200 and r.get_json()['claves'] == [])
j = cli.get('/api/kyro/v1/estado', headers=H).get_json()
nuevo = [n for n in j['negocios'] if n['id'] == r.get_json()['id']]
check('el negocio nuevo aparece en el estado como sin estrenar', nuevo and nuevo[0]['estado'] == 'nuevo')

limpiar()
print('RESULTADO: TODO OK' if ok else 'RESULTADO: HAY FALLOS')
sys.exit(0 if ok else 1)
