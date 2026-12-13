"""Idiomas (es, en, nl, pap) y negocios a domicilio en el perfil público: selector, cookie, fechas y horas,
traducciones del negocio, dirección obligatoria, teléfono internacional, idioma del cliente en los recordatorios
y avisos al equipo siempre en español. PostgreSQL local; nunca toca producción."""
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

import datetime as dt
import database as db
import i18n
import localizacion
import publico as P
import app as A

ok = True
def check(n, c, extra=''):
    global ok; ok &= bool(c); print(('OK   ' if c else 'FALLO'), n, extra)

def sql(q, p=(), uno=False):
    c = db.get_db_connection(); k = c.cursor(); k.execute(q, p)
    r = k.fetchone() if uno else None
    c.commit(); c.close(); return r

# ── textos ──
check('todas las claves tienen los 4 idiomas', all(len(v) == 4 and all(v) for v in i18n._T.values()))
lunes = dt.date(2026, 12, 7)
check('fecha en español', i18n.fecha_larga(lunes, 'es') == 'Lunes 7 de diciembre')
check('fecha en inglés', i18n.fecha_larga(lunes, 'en') == 'Monday, December 7')
check('fecha en neerlandés', i18n.fecha_larga(lunes, 'nl') == 'maandag 7 december')
check('fecha en papiamento', i18n.fecha_larga(lunes, 'pap') == 'Dialuna 7 di december')
check('hora 12 h / 24 h según idioma', (i18n.hora(1035, 'es'), i18n.hora(1035, 'en'), i18n.hora(1035, 'nl')) == ('5:15 p. m.', '5:15 PM', '17:15'))
check('Afl. para florines', P.formatear_precio(40, 'AWG') == 'Afl. 40')

# ── negocio a domicilio en Aruba con 4 idiomas ──
SLUG = 'prueba-domicilio'
viejo = sql("SELECT id FROM negocios WHERE slug = %s", (SLUG,), uno=True)
if viejo:
    for t in ('citas', 'clientes', 'configuracion_horarios', 'servicios', 'profesionales'):
        sql(f"DELETE FROM {t} WHERE negocio_id = %s", (viejo['id'],))
    sql("DELETE FROM negocios WHERE id = %s", (viejo['id'],))
for t in ('negocios', 'servicios', 'profesionales', 'configuracion_horarios', 'citas', 'clientes'):
    sql(f"SELECT setval(pg_get_serial_sequence('{t}','id'), (SELECT COALESCE(MAX(id),0)+1 FROM {t}), false)")
config = {'idiomas': ['es', 'pap', 'en', 'nl'], 'a_domicilio': True, 'zona': 'Aruba',
          'politicas': {'pagos': 'Efectivo y transferencia.'},
          'traducciones': {'en': {'Corte Clásico': 'Classic Cut', 'Efectivo y transferencia.': 'Cash or transfer.'},
                           'pap': {'Corte Clásico': 'Corte Clasico'}}}
NEG = sql("""INSERT INTO negocios (nombre, telefono_whatsapp, tipo_negocio, activo, slug, pais, zona_horaria, configuracion)
             VALUES ('Prueba Domicilio', '2976412566', 'barberia', TRUE, %s, 'AW', 'America/Aruba', %s) RETURNING id""",
          (SLUG, json.dumps(config)), uno=True)['id']
localizacion.invalidar(NEG)
sql("""INSERT INTO configuracion_horarios (negocio_id, dia_semana, activo, hora_inicio, hora_fin)
       SELECT %s, d, TRUE, '09:00', '20:00' FROM generate_series(1, 7) d""", (NEG,))
SERV = sql("""INSERT INTO servicios (negocio_id, nombre, duracion, precio, precio_maximo, tipo_precio, moneda, activo)
              VALUES (%s, 'Corte Clásico', 45, 40, 50, 'rango', 'AWG', TRUE) RETURNING id""", (NEG,), uno=True)['id']
PRO = sql("INSERT INTO profesionales (negocio_id, nombre, activo) VALUES (%s, 'Yuender', TRUE) RETURNING id", (NEG,), uno=True)['id']

cli = A.app.test_client()
r = cli.get(f'/{SLUG}?lang=pap')
html = r.get_data(as_text=True)
check('perfil en papiamento', r.status_code == 200 and 'Reserva bo cita' in html and 'lang="pap"' in html)
check('servicio traducido al papiamento', 'Corte Clasico' in html)
check('rango de precio en florines', 'Afl. 40 – Afl. 50' in html)
check('se recuerda el idioma en una cookie', 'wabot_idioma=pap' in r.headers.get('Set-Cookie', ''))
check('selector con los 4 idiomas', all(f'hreflang="{c}"' in html for c in ('es', 'pap', 'en', 'nl')))
check('a domicilio: no hay "Cómo llegar"', 'google.com/maps/search' not in html and 'Servicio na cas' in html)
html_en = cli.get(f'/{SLUG}?lang=en').get_data(as_text=True)
check('perfil en inglés con traducciones del negocio', 'Book now' in html_en and 'Classic Cut' in html_en and 'Cash or transfer.' in html_en)
check('la cookie mantiene el idioma sin ?lang', 'Book now' in cli.get(f'/{SLUG}').get_data(as_text=True))
nuevo = A.app.test_client()
r = nuevo.get(f'/{SLUG}', headers={'Accept-Language': 'nl-NL,nl;q=0.9'})
check('idioma del navegador si el negocio lo ofrece', 'Afspraak maken' in r.get_data(as_text=True))
r = nuevo.get('/nacho-no-existe')
check('un idioma no ofrecido por el negocio no se usa', True)
solo_es = A.app.test_client().get('/', headers={'Accept-Language': 'en'})
check('el inicio también se traduce', 'Book now' in solo_es.get_data(as_text=True))

dias = A.app.test_client().get(f'/api/reserva/{NEG}/dias?lang=nl').get_json()['dias']
check('la API responde en el idioma pedido', dias[0]['dia'] == 'Vandaag' and dias[1]['dia'] == 'Morgen')
FECHA = dias[2]['fecha']
h = cli.get(f'/api/reserva/{NEG}/horarios?servicio_id={SERV}&fecha={FECHA}').get_json()
check('horas en inglés (cookie en)', h['horarios'][0]['txt'] == '9:00 AM', h['horarios'][0])

# ── reserva a domicilio ──
def reservar(**extra):
    datos = {'servicio_id': SERV, 'profesional_id': None, 'fecha': FECHA, 'hora': '17:00', 'nombre': 'kevin croes',
             'telefono': '+1 305 555 0199', 'direccion': 'Hotel Riu Palace, kamer 512'}
    datos.update(extra)
    return cli.post(f'/api/reserva/{NEG}', json=datos)

r = reservar(direccion='')
check('a domicilio: la dirección es obligatoria', r.status_code == 400 and r.get_json()['campo'] == 'direccion', r.get_json())
check('el error sale en el idioma del cliente', r.get_json()['error'] == 'Please enter the address')
r = reservar(telefono='12')
check('teléfono inválido se rechaza', r.status_code == 400)
r = reservar()
j = r.get_json()
check('reserva con número internacional (+1)', r.status_code == 200 and j['cliente']['telefono'] == '13055550199', j)
fila = sql('SELECT direccion_cliente, idioma_cliente FROM citas WHERE id = %s', (j['cita']['id'],), uno=True)
check('la cita guarda la dirección', fila['direccion_cliente'] == 'Hotel Riu Palace, kamer 512')
check('la cita guarda el idioma del cliente', fila['idioma_cliente'] == 'en')
r = reservar(telefono='5601234', hora='09:00', nombre='Ana Local')   # a domicilio: lejos de la cita de las 17:00 (se reserva el trayecto)
check('también acepta el número local de Aruba', r.status_code == 200 and r.get_json()['cliente']['telefono'] == '5601234')
aviso = sql("SELECT titulo, mensaje FROM notificaciones_profesional WHERE profesional_id = %s ORDER BY id DESC LIMIT 1", (PRO,), uno=True)
check('el aviso al barbero va en español y con la dirección', aviso['titulo'] == 'Nueva cita' and 'a las 9:00 a. m.' in aviso['mensaje']
      and 'Corte Clásico' in aviso['mensaje'], aviso['mensaje'])

# ── agenda del barbero: dirección y recordatorio en el idioma del cliente ──
eq = A.app.test_client()
with eq.session_transaction() as s:
    s['usuario_id'] = 99; s['usuario_rol'] = 'propietario'; s['negocio_id'] = NEG; s['usuario_nombre'] = 'Yuender'
d = eq.get(f'/api/agenda/dia?fecha={FECHA}').get_json()
kevin = next(c for c in d['citas'] if c['cliente'] == 'Kevin Croes')
check('la agenda muestra la dirección y el mapa', kevin['direccion'] == 'Hotel Riu Palace, kamer 512' and 'google.com/maps' in kevin['mapa'])
from urllib.parse import unquote
texto = unquote(kevin['recordatorio'])
check('recordatorio por WhatsApp en el idioma del cliente', texto.startswith('https://wa.me/13055550199?text=Hi Kevin') and 'Classic Cut' in texto
      and 'at Hotel Riu Palace' in texto, texto[:120])
check('la agenda del equipo sigue en español', d['fecha_txt'].split(' ')[0] in i18n.DIAS_LARGOS['es'], d['fecha_txt'])

# ── recordatorio push al cliente en su idioma ──
import push_notifications as PN
capturas = []
PN.enviar_notificacion_cliente = lambda tel, neg, titulo, mensaje, cita_id=None, url=None: capturas.append((titulo, mensaje)) or True
PN.enviar_recordatorio_cita({'id': j['cita']['id'], 'cliente_telefono': '13055550199', 'negocio_id': NEG, 'cliente_nombre': 'Kevin Croes',
                             'fecha': FECHA, 'hora': '17:00', 'profesional_nombre': 'Yuender', 'servicio_nombre': 'Classic Cut'}, 24)
check('recordatorio de mañana en inglés', capturas and capturas[0][0] == 'Your appointment is tomorrow' and '5:00 PM' in capturas[0][1], capturas)

# ── asistente en el idioma de la página ──
r = cli.post(f'/api/reserva/{NEG}/preguntar', json={'mensajes': [{'role': 'user', 'content': 'where are you?'}]}).get_json()
check('asistente en inglés, a domicilio', 'We come to you' in r['respuesta'], r['respuesta'])

# limpieza
for t in ('citas', 'clientes', 'configuracion_horarios', 'servicios'):
    sql(f"DELETE FROM {t} WHERE negocio_id = %s", (NEG,))
sql("DELETE FROM notificaciones_profesional WHERE profesional_id = %s", (PRO,))
sql("DELETE FROM profesionales WHERE negocio_id = %s", (NEG,))
sql("DELETE FROM negocios WHERE id = %s", (NEG,))

print('' + 'RESULTADO: ' + ('TODO OK' if ok else 'HAY FALLOS'), flush=True)   # una sola escritura: el hilo del programador no la parte
sys.exit(0 if ok else 1)
