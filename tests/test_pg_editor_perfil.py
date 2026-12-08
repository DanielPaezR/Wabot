"""Editor del perfil público del dueño (/negocio/editor + /negocio/perfil/guardar) y el administrador al editar un
negocio: guardar combina la configuración (no borra idiomas, traducciones, color ni modo a domicilio), CSRF,
validaciones, WhatsApp único y traducciones solo de los idiomas activos. PostgreSQL local; nunca toca producción."""
import os as _os
_AQUI = _os.path.dirname(_os.path.abspath(__file__))
_SERVICIOS = _os.path.normpath(_os.path.join(_AQUI, '..', 'services'))
_SERVICIO = _os.path.join(_SERVICIOS, 'wabot_chat')
from _comun import url_bd_pg as _url_bd_pg
import os, sys, importlib, types, json
os.environ['DATABASE_URL'] = _url_bd_pg()
os.environ['SECRET_KEY'] = 'test'
os.environ['VAPID_PRIVATE_KEY'] = 'x'; os.environ['VAPID_PUBLIC_KEY'] = 'y'
os.environ.pop('SENTRY_DSN', None)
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

SLUG = 'prueba-editor'
for slug in (SLUG, 'prueba-editor-otro'):
    fila = sql("SELECT id FROM negocios WHERE slug = %s", (slug,), uno=True)
    if fila:
        for t in ('servicios', 'profesionales', 'configuracion_horarios', 'fotos_negocio'):
            sql(f"DELETE FROM {t} WHERE negocio_id = %s", (fila['id'],))
        sql("DELETE FROM negocios WHERE id = %s", (fila['id'],))
sql("SELECT setval(pg_get_serial_sequence('negocios','id'), (SELECT COALESCE(MAX(id),0)+1 FROM negocios), false)")
sql("SELECT setval(pg_get_serial_sequence('servicios','id'), (SELECT COALESCE(MAX(id),0)+1 FROM servicios), false)")
config = {'idiomas': ['es', 'en'], 'a_domicilio': True, 'zona': 'Aruba', 'color_acento': '#38bdf8',
          'traducciones': {'en': {'Corte': 'Haircut', 'Vamos a tu casa.': 'We come to you.'}}, 'horario_atencion': 'clave antigua'}
NEG = sql("""INSERT INTO negocios (nombre, telefono_whatsapp, tipo_negocio, activo, slug, descripcion, configuracion, pais, zona_horaria)
             VALUES ('Editor Prueba', '2975550001', 'barberia', TRUE, %s, 'Vamos a tu casa.', %s, 'AW', 'America/Aruba') RETURNING id""",
          (SLUG, json.dumps(config)), uno=True)['id']
OTRO = sql("""INSERT INTO negocios (nombre, telefono_whatsapp, tipo_negocio, activo, slug) VALUES ('Otro', 'whatsapp:+2975550002', 'barberia', TRUE, 'prueba-editor-otro')
              RETURNING id""", uno=True)['id']
sql("INSERT INTO servicios (negocio_id, nombre, duracion, precio, activo) VALUES (%s, 'Corte', 45, 40, TRUE)", (NEG,))

dueno = A.app.test_client()
with dueno.session_transaction() as s:
    s['usuario_id'] = 7; s['usuario_rol'] = 'propietario'; s['negocio_id'] = NEG; s['csrf_token'] = 'tok'; s['negocio_nombre'] = 'Editor Prueba'

r = dueno.get('/negocio/editor')
html = r.get_data(as_text=True)
check('el editor carga', r.status_code == 200 and 'Perfil público' in html and f'src="/{SLUG}?lang=es"' in html)
check('trae los datos actuales', 'Vamos a tu casa.' in html and '"a_domicilio": true' in html and 'Corte' in html)
check('anon no entra', A.app.test_client().get('/negocio/editor').status_code in (302, 403))

BASE = {'nombre': 'Editor Prueba', 'tipo_texto': 'Barbería a domicilio', 'descripcion': 'Vamos a tu casa.', 'color_acento': '#38bdf8',
        'whatsapp': '+297 555 0001', 'a_domicilio': True, 'zona': 'Aruba', 'direccion': '', 'instagram': '@mi_insta', 'tiktok': '',
        'facebook': '', 'sitio_web': 'www.ejemplo.com', 'politicas': {'pagos': 'Efectivo.', 'cancelacion': '2 horas antes.', 'retrasos': ''},
        'saludo_asistente': 'Hola', 'idiomas': ['es', 'en'],
        'traducciones': {'Vamos a tu casa.': {'en': 'We come to you!', 'nl': 'Wij komen'}, 'Corte': {'en': 'Haircut'}}}

def guardar(cambios=None, token='tok'):
    d = json.loads(json.dumps(BASE))
    d.update(cambios or {})
    return dueno.post('/negocio/perfil/guardar', json=d, headers={'X-CSRF-Token': token})

check('sin token CSRF no guarda', guardar(token='malo').status_code == 400)
check('nombre vacío se rechaza', guardar({'nombre': ' '}).get_json()['campo'] == 'nombre')
check('WhatsApp inválido se rechaza', guardar({'whatsapp': '12'}).get_json()['campo'] == 'whatsapp')
check('a domicilio exige la zona', guardar({'zona': ''}).get_json()['campo'] == 'zona')
r = guardar({'whatsapp': '+297 555 0002'})
check('WhatsApp de otro negocio se rechaza', r.status_code == 400 and 'otro negocio' in r.get_json()['error'])
check('color inválido se rechaza', guardar({'color_acento': 'rojo'}).status_code == 400)

r = guardar()
check('guardar funciona', r.status_code == 200 and r.get_json()['ok'], r.get_json())
fila = sql("SELECT * FROM negocios WHERE id = %s", (NEG,), uno=True)
cfg = json.loads(fila['configuracion'])
check('conserva claves que el editor no toca', cfg.get('horario_atencion') == 'clave antigua')
check('guarda idiomas, domicilio, color y subtítulo', cfg['idiomas'] == ['es', 'en'] and cfg['a_domicilio'] is True
      and cfg['color_acento'] == '#38bdf8' and cfg['tipo_texto'] == 'Barbería a domicilio')
check('traducciones solo de idiomas activos', cfg['traducciones'] == {'en': {'Vamos a tu casa.': 'We come to you!', 'Corte': 'Haircut'}}, cfg['traducciones'])
check('políticas y política de cancelación antigua', cfg['politicas'] == {'pagos': 'Efectivo.', 'cancelacion': '2 horas antes.'}
      and cfg['politica_cancelacion'] == '2 horas antes.')
check('redes normalizadas', fila['instagram'] == 'mi_insta' and fila['sitio_web'] == 'www.ejemplo.com' and fila['tiktok'] is None)
check('WhatsApp en dígitos', fila['telefono_whatsapp'] == '2975550001')
html_en = A.app.test_client().get(f'/{SLUG}?lang=en').get_data(as_text=True)
check('el perfil en inglés usa la traducción nueva', 'We come to you!' in html_en and 'Haircut' in html_en)

r = guardar({'a_domicilio': False, 'zona': '', 'direccion': 'Calle 1 # 2-3', 'color_acento': '#d4a857', 'idiomas': ['es']})
cfg = json.loads(sql("SELECT configuracion FROM negocios WHERE id = %s", (NEG,), uno=True)['configuracion'])
check('quitar domicilio y volver al color por defecto', r.status_code == 200 and cfg['a_domicilio'] is False and 'color_acento' not in cfg)
check('solo español: sin traducciones', cfg['idiomas'] == ['es'] and cfg['traducciones'] == {})
html = A.app.test_client().get(f'/{SLUG}').get_data(as_text=True)
check('el perfil muestra el local y "Cómo llegar"', 'Calle 1 # 2-3' in html and 'google.com/maps/search' in html)

# ── el administrador al editar ya no borra la configuración ──
guardar()   # deja de nuevo idiomas, traducciones y color
adm = A.app.test_client()
with adm.session_transaction() as s:
    s['usuario_id'] = 1; s['usuario_rol'] = 'superadmin'; s['negocio_id'] = 1; s['csrf_token'] = 'tok'
r = adm.post(f'/admin/negocios/{NEG}/editar', data={
    'csrf_token': 'tok', 'nombre': 'Editor Prueba', 'telefono_whatsapp': '2975550001', 'tipo_negocio': 'barberia', 'emoji': '💈',
    'activo': 'on', 'pais': 'AW', 'zona_horaria': 'America/Aruba', 'direccion': '', 'saludo_personalizado': 'Hola admin',
    'horario_atencion': '', 'telefono_contacto': '', 'politica_cancelacion': 'x'})
cfg = json.loads(sql("SELECT configuracion FROM negocios WHERE id = %s", (NEG,), uno=True)['configuracion'])
check('admin: guarda lo suyo', cfg.get('saludo_personalizado') == 'Hola admin', r.status_code)
check('admin: conserva idiomas, traducciones, color y domicilio', cfg.get('idiomas') == ['es', 'en'] and cfg.get('color_acento') == '#38bdf8'
      and cfg.get('a_domicilio') is True and cfg.get('traducciones', {}).get('en', {}).get('Corte') == 'Haircut', cfg)

# ── el token CSRF existe desde que hay sesión (evita la carrera con peticiones en paralelo) ──
nuevo = A.app.test_client()
with nuevo.session_transaction() as s:
    s['usuario_id'] = 7; s['usuario_rol'] = 'propietario'; s['negocio_id'] = NEG
nuevo.get('/health')
with nuevo.session_transaction() as s:
    check('el token CSRF se crea en la primera petición con sesión', bool(s.get('csrf_token')))

for t in ('servicios',):
    sql(f"DELETE FROM {t} WHERE negocio_id = %s", (NEG,))
sql("DELETE FROM negocios WHERE id IN (%s, %s)", (NEG, OTRO))
print('' + 'RESULTADO: ' + ('TODO OK' if ok else 'HAY FALLOS'), flush=True)   # una sola escritura: el hilo del programador no la parte
sys.exit(0 if ok else 1)
