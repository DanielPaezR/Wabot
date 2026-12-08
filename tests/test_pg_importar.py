"""Importar negocio desde un .zip (Admin > Negocios > Importar negocio): permisos, validaciones, resumen, creación
completa (negocio, horario, servicios, equipo, usuarios, fotos), reimportar sin duplicar y plantilla.
PostgreSQL local; nunca toca producción."""
import os as _os
_AQUI = _os.path.dirname(_os.path.abspath(__file__))
_SERVICIOS = _os.path.normpath(_os.path.join(_AQUI, '..', 'services'))
_SERVICIO = _os.path.join(_SERVICIOS, 'wabot_chat')
from _comun import url_bd_pg as _url_bd_pg
import os, sys, importlib, types, json, io, zipfile, re
os.environ['DATABASE_URL'] = _url_bd_pg()
os.environ['SECRET_KEY'] = 'test'
os.environ['VAPID_PRIVATE_KEY'] = 'x'; os.environ['VAPID_PUBLIC_KEY'] = 'y'
os.environ.pop('SENTRY_DSN', None)
for v in ('CLOUDINARY_CLOUD_NAME', 'CLOUDINARY_API_KEY', 'CLOUDINARY_API_SECRET'):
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
import importar_negocio as IMP
import app as A
from werkzeug.security import check_password_hash

ok = True
def check(n, c, extra=''):
    global ok; ok &= bool(c); print(('OK   ' if c else 'FALLO'), n, extra)

def sql(q, p=(), uno=False, todos=False):
    c = db.get_db_connection(); k = c.cursor(); k.execute(q, p)
    r = k.fetchone() if uno else (k.fetchall() if todos else None)
    c.commit(); c.close(); return r

SLUG = 'prueba-importar'
CORREO = 'dueno.importar@prueba.test'
CORREO_B = 'barbero.importar@prueba.test'

def limpiar():
    fila = sql("SELECT id FROM negocios WHERE slug = %s", (SLUG,), uno=True)
    if fila:
        nid = fila['id']
        sql("DELETE FROM fotos_trabajo_profesional WHERE profesional_id IN (SELECT id FROM profesionales WHERE negocio_id = %s)", (nid,))
        sql("DELETE FROM profesional_servicios WHERE profesional_id IN (SELECT id FROM profesionales WHERE negocio_id = %s)", (nid,))
        for t in ('citas', 'clientes', 'configuracion_horarios', 'servicios', 'profesionales', 'fotos_negocio', 'usuarios'):
            sql(f"DELETE FROM {t} WHERE negocio_id = %s", (nid,))
        sql("DELETE FROM negocios WHERE id = %s", (nid,))
    sql("DELETE FROM usuarios WHERE email IN (%s, %s)", (CORREO, CORREO_B))

limpiar()
for t in ('negocios', 'servicios', 'profesionales', 'configuracion_horarios', 'usuarios', 'fotos_negocio', 'fotos_trabajo_profesional', 'profesional_servicios'):
    sql(f"SELECT setval(pg_get_serial_sequence('{t}','id'), (SELECT COALESCE(MAX(id),0)+1 FROM {t}), false)")

DATOS = {
    'negocio': {'nombre': 'Barbería Importada', 'enlace': SLUG, 'tipo_negocio': 'barberia', 'whatsapp': '+297 641 2566',
                'pais': 'AW', 'zona_horaria': 'America/Aruba', 'zona': 'Aruba', 'a_domicilio': True, 'color_acento': '#38bdf8',
                'idiomas': ['es', 'pap', 'en'], 'instagram': '@mi_insta', 'descripcion': 'Vamos a tu casa.',
                'politicas': {'pagos': 'Efectivo.'}, 'indicaciones_asistente': 'Tono divertido.'},
    'horario': {'lunes': ['17:00', '20:00'], 'martes': ['09:00', '19:00', '13:00', '14:00'], 'domingo': None},
    'moneda': 'AWG',
    'servicios': [{'nombre': 'Corte', 'duracion': 45, 'precio': 40, 'precio_maximo': 50, 'descripcion': 'Corte limpio.'},
                  {'nombre': 'Tinte', 'duracion': 50, 'precio': 60, 'tipo_precio': 'desde'}],
    'equipo': [{'nombre': 'Yuender', 'es_el_dueno': True, 'especialidad': 'Fades', 'foto': 'yo.jpg', 'trabajos': ['t1.jpg', 't2.jpg']},
               {'nombre': 'Pedro', 'email': CORREO_B, 'servicios': ['Corte']}],
    'dueno': {'nombre': 'Yuender', 'email': CORREO},
    'fotos': {'logo': 'logo.jpg', 'portada': 'portada.jpg', 'galeria': ['local.jpg']},
    'traducciones': {'en': {'Corte': 'Haircut'}},
}

def empaquetar(datos, fotos=('logo.jpg', 'portada.jpg', 'yo.jpg', 't1.jpg', 't2.jpg'), carpeta='negocio/'):
    b = io.BytesIO()
    with zipfile.ZipFile(b, 'w') as z:
        z.writestr(carpeta + 'datos.json', json.dumps(datos, ensure_ascii=False))
        for f in fotos:
            z.writestr(carpeta + 'fotos/' + f, b'\xff\xd8\xff' + f.encode())
        z.writestr('__MACOSX/._datos.json', b'basura')
    return b.getvalue()

# ── lectura y validación ──
datos, fotos = IMP.leer_zip(empaquetar(DATOS))
check('lee datos.json dentro de una carpeta', datos['negocio']['enlace'] == SLUG)
check('lee las fotos e ignora basura de macOS', sorted(fotos) == ['logo.jpg', 'portada.jpg', 't1.jpg', 't2.jpg', 'yo.jpg'])
check('reporta fotos que faltan', datos['_fotos_faltantes'] == ['local.jpg'])
check('rango deducido por precio_maximo', datos['servicios'][0]['tipo_precio'] == 'rango')

def error_de(modificar):
    d = json.loads(json.dumps(DATOS))
    modificar(d)
    try:
        IMP.leer_zip(empaquetar(d))
        return None
    except IMP.ErrorImportacion as e:
        return str(e)

try:
    IMP.leer_zip(b'esto no es un zip')
    check('rechaza un archivo que no es zip', False)
except IMP.ErrorImportacion as e:
    check('rechaza un archivo que no es zip', 'zip' in str(e))
check('pide el nombre', 'negocio.nombre' in (error_de(lambda d: d['negocio'].pop('nombre')) or ''))
check('rechaza enlace reservado', 'reservado' in (error_de(lambda d: d['negocio'].update(enlace='admin')) or ''))
check('rechaza hora mala', 'Hora inválida' in (error_de(lambda d: d['horario'].update(lunes=['25:00', '20:00'])) or ''))
check('rechaza cierre antes de apertura', 'cierre' in (error_de(lambda d: d['horario'].update(lunes=['20:00', '17:00'])) or ''))
check('pide servicios', 'servicio' in (error_de(lambda d: d.update(servicios=[])) or ''))
check('rechaza duración rara', 'duración' in (error_de(lambda d: d['servicios'][0].update(duracion=0)) or ''))
check('pide correo del dueño', 'correo del dueño' in (error_de(lambda d: d['dueno'].update(email='x')) or ''))
check('rechaza correos repetidos', 'repetido' in (error_de(lambda d: d['equipo'][1].update(email=CORREO)) or ''))
check('rechaza país desconocido', error_de(lambda d: d['negocio'].update(pais='XX')) is not None)

# ── pantallas: permisos ──
anon = A.app.test_client()
check('sin sesión no se puede importar', anon.get('/admin/negocios/importar').status_code == 302)
duenio = A.app.test_client()
with duenio.session_transaction() as s:
    s['usuario_id'] = 5; s['usuario_rol'] = 'propietario'; s['negocio_id'] = 1
check('un dueño no puede importar', duenio.get('/admin/negocios/importar').status_code == 302)

adm = A.app.test_client()
with adm.session_transaction() as s:
    s['usuario_id'] = 1; s['usuario_rol'] = 'superadmin'; s['negocio_id'] = 1; s['csrf_token'] = 'tok'
r = adm.get('/admin/negocios/importar')
check('la pantalla carga para el administrador', r.status_code == 200 and b'Importar negocio' in r.data)
r = adm.get('/admin/negocios/importar/plantilla.zip')
z = zipfile.ZipFile(io.BytesIO(r.data))
plantilla = json.loads(z.read('negocio/datos.json'))
check('plantilla descargable con datos.json válido', r.status_code == 200 and IMP.validar(plantilla, {})['negocio']['enlace'] == 'ejemplo')

def subir(contenido, csrf='tok'):
    return adm.post('/admin/negocios/importar', data={'csrf_token': csrf, 'accion': 'revisar',
                                                      'paquete': (io.BytesIO(contenido), 'negocio.zip')},
                    content_type='multipart/form-data')

r = subir(empaquetar(DATOS), csrf='malo')
check('sin CSRF no se procesa', r.status_code == 302)
r = subir(b'basura')
check('un zip roto vuelve con un mensaje', r.status_code == 302)
r = subir(empaquetar(DATOS))
html = r.get_data(as_text=True)
check('muestra el resumen antes de crear', r.status_code == 200 and 'Barbería Importada' in html and 'Crear negocio' in html
      and 'A domicilio' in html and 'local.jpg' in html)
check('todavía no se creó nada', sql("SELECT 1 FROM negocios WHERE slug = %s", (SLUG,), uno=True) is None)
token = re.search(r'name="token" value="([0-9a-f]{32})"', html).group(1)
r = adm.post('/admin/negocios/importar', data={'csrf_token': 'tok', 'accion': 'confirmar', 'token': '0' * 32})
check('un token ajeno no confirma', r.status_code == 302 and sql("SELECT 1 FROM negocios WHERE slug = %s", (SLUG,), uno=True) is None)

# subir fotos: simulado (no hay Cloudinary en las pruebas)
subidas = []
original = IMP.subir_cloudinary
IMP.subir_cloudinary = lambda contenido, carpeta, nombre: subidas.append(nombre) or f'https://img.test/{carpeta}/{nombre}'
r = adm.post('/admin/negocios/importar', data={'csrf_token': 'tok', 'accion': 'confirmar', 'token': token})
html = r.get_data(as_text=True)
claves = dict(re.findall(r'<td>([^<]+@prueba\.test)</td><td><span class="clave">([^<]+)</span>', html))
check('confirmar crea el negocio', r.status_code == 200 and 'Negocio creado' in html, html[:200] if r.status_code != 200 else '')
neg = sql("SELECT * FROM negocios WHERE slug = %s", (SLUG,), uno=True)
NID = neg['id']
cfg = json.loads(neg['configuracion'])
check('negocio con país, zona y redes', neg['pais'] == 'AW' and neg['zona_horaria'] == 'America/Aruba' and neg['instagram'] == 'mi_insta'
      and neg['telefono_whatsapp'] == '2976412566' and neg['prompt_ia'] == 'Tono divertido.')
check('configuración: idiomas, domicilio, traducciones, color', cfg['idiomas'] == ['es', 'pap', 'en'] and cfg['a_domicilio'] is True
      and cfg['traducciones']['en']['Corte'] == 'Haircut' and cfg['color_acento'] == '#38bdf8')
horas = {f['dia_semana']: f for f in sql("SELECT * FROM configuracion_horarios WHERE negocio_id = %s", (NID,), todos=True)}
check('horario de 7 días con almuerzo y día cerrado', len(horas) == 7 and horas[1]['activo'] and str(horas[2]['almuerzo_inicio'])[:5] == '13:00'
      and not horas[7]['activo'] and not horas[3]['activo'])
servs = {s['nombre']: s for s in sql("SELECT * FROM servicios WHERE negocio_id = %s", (NID,), todos=True)}
check('servicios con rango y moneda', float(servs['Corte']['precio_maximo']) == 50 and servs['Corte']['moneda'] == 'AWG'
      and servs['Tinte']['tipo_precio'] == 'desde')
pros = {p['nombre']: p for p in sql("SELECT * FROM profesionales WHERE negocio_id = %s", (NID,), todos=True)}
dueno = sql("SELECT * FROM usuarios WHERE email = %s", (CORREO,), uno=True)
barbero = sql("SELECT * FROM usuarios WHERE email = %s", (CORREO_B,), uno=True)
check('el dueño queda como propietario y vinculado a su perfil de barbero', dueno['rol'] == 'propietario' and pros['Yuender']['usuario_id'] == dueno['id'])
check('el otro barbero tiene su usuario', barbero['rol'] == 'profesional' and pros['Pedro']['usuario_id'] == barbero['id'])
check('las contraseñas se muestran una vez y funcionan', check_password_hash(dueno['password_hash'], claves.get(CORREO, ''))
      and check_password_hash(barbero['password_hash'], claves.get(CORREO_B, '')), list(claves))
ps = sql("SELECT servicio_id FROM profesional_servicios WHERE profesional_id = %s", (pros['Pedro']['id'],), todos=True)
check('servicios de cada barbero', [x['servicio_id'] for x in ps] == [servs['Corte']['id']])
check('fotos subidas y guardadas', neg['foto_perfil'].endswith('logo.jpg') and neg['foto_portada'].endswith('portada.jpg')
      and pros['Yuender']['foto_url'].endswith('yo.jpg')
      and sql("SELECT COUNT(*) AS n FROM fotos_trabajo_profesional WHERE profesional_id = %s", (pros['Yuender']['id'],), uno=True)['n'] == 2)
check('el perfil público ya funciona', A.app.test_client().get(f'/{SLUG}?lang=en').status_code == 200)

# ── reimportar: actualiza sin duplicar ni cambiar contraseñas ──
d2 = json.loads(json.dumps(DATOS))
d2['servicios'][0]['precio'] = 45
d2['negocio']['descripcion'] = 'Nueva descripción.'
r = subir(empaquetar(d2))
html = r.get_data(as_text=True)
check('el resumen avisa que se actualizará', 'se va a <strong>actualizar</strong>' in html)
token = re.search(r'name="token" value="([0-9a-f]{32})"', html).group(1)
hash_antes = dueno['password_hash']
r = adm.post('/admin/negocios/importar', data={'csrf_token': 'tok', 'accion': 'confirmar', 'token': token})
check('reimportar responde "actualizado"', 'Negocio actualizado' in r.get_data(as_text=True))
check('no duplica servicios, barberos ni fotos', sql("SELECT COUNT(*) AS n FROM servicios WHERE negocio_id = %s", (NID,), uno=True)['n'] == 2
      and sql("SELECT COUNT(*) AS n FROM profesionales WHERE negocio_id = %s", (NID,), uno=True)['n'] == 2
      and sql("SELECT COUNT(*) AS n FROM fotos_trabajo_profesional WHERE profesional_id = %s", (pros['Yuender']['id'],), uno=True)['n'] == 2)
check('aplica los cambios', float(sql("SELECT precio FROM servicios WHERE negocio_id = %s AND nombre = 'Corte'", (NID,), uno=True)['precio']) == 45
      and sql("SELECT descripcion FROM negocios WHERE id = %s", (NID,), uno=True)['descripcion'] == 'Nueva descripción.')
check('no cambia la contraseña', sql("SELECT password_hash FROM usuarios WHERE email = %s", (CORREO,), uno=True)['password_hash'] == hash_antes)
r = adm.post('/admin/negocios/importar', data={'csrf_token': 'tok', 'accion': 'confirmar', 'token': token})
check('el mismo token no se puede usar dos veces', r.status_code == 302)

# ── un correo de otro negocio no se puede robar ──
otro = json.loads(json.dumps(DATOS))
otro['negocio']['enlace'] = 'prueba-importar-otro'
try:
    IMP.importar(IMP.validar(json.loads(json.dumps(otro)), {}), {})
    check('rechaza un WhatsApp que ya usa otro negocio', False)
except IMP.ErrorImportacion as e:
    check('rechaza un WhatsApp que ya usa otro negocio', 'ya lo usa el negocio' in str(e), str(e))
otro['negocio']['whatsapp'] = '+297 599 0000'
otro['dueno']['email'] = 'otro.dueno@prueba.test'
otro['equipo'] = [{'nombre': 'Intruso', 'email': CORREO_B}]
try:
    IMP.importar(IMP.validar(otro, {}), {})
    check('no reutiliza el correo de un barbero de otro negocio', False)
except IMP.ErrorImportacion as e:
    check('no reutiliza el correo de un barbero de otro negocio', 'otro negocio' in str(e))
check('...y no deja nada a medias', sql("SELECT 1 FROM negocios WHERE slug = 'prueba-importar-otro'", uno=True) is None)

# ── sin Cloudinary: importa igual y avisa ──
IMP.subir_cloudinary = original
res = IMP.importar(IMP.validar(json.loads(json.dumps(DATOS)), fotos), fotos)
check('sin Cloudinary importa igual y avisa', any('Cloudinary' in a for a in res['avisos']))

limpiar()
print('' + 'RESULTADO: ' + ('TODO OK' if ok else 'HAY FALLOS'), flush=True)   # una sola escritura: el hilo del programador no la parte
sys.exit(0 if ok else 1)
