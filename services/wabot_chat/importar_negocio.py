"""Importar un negocio completo desde el panel del administrador (/admin/negocios/importar).

El administrador sube un .zip con ``datos.json`` y una carpeta ``fotos/`` (el mismo formato que la plantilla
descargable). Primero ve un resumen; al confirmar se crea (o actualiza) en una sola transacción:
negocio con enlace corto, país, zona horaria, idiomas, traducciones, modo a domicilio, políticas y asistente;
horario; servicios; equipo; usuario del dueño y de cada barbero (contraseña inicial que se muestra UNA vez);
y las fotos se suben a Cloudinary.

Es idempotente: importar de nuevo el mismo enlace actualiza el negocio sin duplicar servicios, barberos ni fotos
y sin cambiar contraseñas.
"""
import hashlib
import io
import json
import os
import re
import secrets
import string
import tempfile
import zipfile

from flask import Blueprint, flash, redirect, render_template, request, send_file, session, url_for
from psycopg2.extras import RealDictCursor
from werkzeug.security import generate_password_hash

import database as db
import i18n
import localizacion
import publico

bp = Blueprint('importar', __name__)

DIAS = ['lunes', 'martes', 'miercoles', 'jueves', 'viernes', 'sabado', 'domingo']
EXT_FOTOS = ('.jpg', '.jpeg', '.png', '.webp')
MAX_ZIP = 40 * 1024 * 1024           # tamaño máximo del .zip subido
MAX_ARCHIVO = 12 * 1024 * 1024       # tamaño máximo de cada archivo descomprimido
MAX_TOTAL = 80 * 1024 * 1024         # suma descomprimida (evita "bombas zip")
TIPOS = ('barberia', 'peluqueria', 'spa_unas', 'estetica', 'consultorio', 'gimnasio', 'yoga', 'masajes', 'tattoo', 'otros')


class ErrorImportacion(Exception):
    pass


# =============================================================================
# Leer y validar el paquete
# =============================================================================

def leer_zip(contenido):
    """bytes del .zip -> (datos, {nombre_foto: bytes}). Nunca escribe en disco ni usa las rutas del zip."""
    try:
        z = zipfile.ZipFile(io.BytesIO(contenido))
    except zipfile.BadZipFile:
        raise ErrorImportacion('El archivo no es un .zip válido.')
    total = 0
    datos_json, fotos = None, {}
    for info in z.infolist():
        if info.is_dir():
            continue
        nombre = info.filename.replace('\\', '/').split('/')[-1]
        if nombre.startswith('.') or '__MACOSX' in info.filename:
            continue
        if info.file_size > MAX_ARCHIVO:
            raise ErrorImportacion(f'"{nombre}" es demasiado grande (máximo {MAX_ARCHIVO // 1024 // 1024} MB por archivo).')
        total += info.file_size
        if total > MAX_TOTAL:
            raise ErrorImportacion('El paquete es demasiado grande.')
        if nombre.lower() == 'datos.json':
            datos_json = z.read(info)
        elif nombre.lower().endswith(EXT_FOTOS):
            fotos[nombre] = z.read(info)
    if datos_json is None:
        raise ErrorImportacion('El .zip no tiene el archivo datos.json.')
    try:
        datos = json.loads(datos_json.decode('utf-8-sig'))
    except (ValueError, UnicodeDecodeError) as e:
        raise ErrorImportacion(f'datos.json no se pudo leer: {e}')
    return validar(datos, fotos), fotos


def _hora(valor, campo):
    m = re.fullmatch(r'\s*(\d{1,2}):(\d{2})\s*', str(valor or ''))
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        raise ErrorImportacion(f'Hora inválida en {campo}: "{valor}" (usa HH:MM, por ejemplo 17:00).')
    return f'{int(m.group(1)):02d}:{m.group(2)}'


def validar(d, fotos):
    """Revisa y normaliza los datos. Lanza ErrorImportacion con un mensaje claro si falta algo."""
    if not isinstance(d, dict) or not isinstance(d.get('negocio'), dict):
        raise ErrorImportacion('datos.json debe tener una sección "negocio".')
    n = d['negocio']
    for campo in ('nombre', 'enlace', 'whatsapp'):
        if not str(n.get(campo) or '').strip():
            raise ErrorImportacion(f'Falta "negocio.{campo}".')
    n['enlace'] = publico.slugify(n['enlace'])
    if not publico.slug_valido(n['enlace']):
        raise ErrorImportacion(f'El enlace "{n["enlace"]}" no es válido o está reservado.')
    n['tipo_negocio'] = n.get('tipo_negocio') if n.get('tipo_negocio') in TIPOS else 'barberia'
    n['pais'] = str(n.get('pais') or 'CO').upper()
    ok, mensaje, pais, zona = localizacion.validar(n['pais'], n.get('zona_horaria'))
    if not ok:
        raise ErrorImportacion(mensaje)
    n['pais'], n['zona_horaria'] = pais, zona
    n['idiomas'] = [i for i in (i18n.normalizar(x) for x in (n.get('idiomas') or ['es'])) if i] or ['es']
    color = str(n.get('color_acento') or '')
    n['color_acento'] = color if re.fullmatch(r'#[0-9a-fA-F]{6}', color) else None

    horario = d.get('horario') or {}
    if not isinstance(horario, dict):
        raise ErrorImportacion('"horario" debe tener un día por clave (lunes, martes, ...).')
    limpio = {}
    for dia in DIAS:
        valor = horario.get(dia)
        if not valor:
            limpio[dia] = None
            continue
        if not isinstance(valor, list) or len(valor) not in (2, 4):
            raise ErrorImportacion(f'Horario de {dia}: usa ["17:00", "20:00"] o ["09:00", "18:00", "13:00", "14:00"] con almuerzo.')
        limpio[dia] = [_hora(v, f'horario.{dia}') for v in valor]
        if limpio[dia][0] >= limpio[dia][1]:
            raise ErrorImportacion(f'Horario de {dia}: la hora de cierre debe ser después de la de apertura.')
    d['horario'] = limpio

    servicios = d.get('servicios') or []
    if not servicios:
        raise ErrorImportacion('Agrega al menos un servicio.')
    for s in servicios:
        if not str(s.get('nombre') or '').strip():
            raise ErrorImportacion('Hay un servicio sin nombre.')
        try:
            s['duracion'] = int(s['duracion'])
            s['precio'] = float(s.get('precio') or 0)
            s['precio_maximo'] = float(s['precio_maximo']) if s.get('precio_maximo') not in (None, '') else None
        except (KeyError, TypeError, ValueError):
            raise ErrorImportacion(f'Servicio "{s.get("nombre")}": revisa la duración (minutos) y el precio.')
        if not 5 <= s['duracion'] <= 600:
            raise ErrorImportacion(f'Servicio "{s["nombre"]}": la duración debe estar entre 5 y 600 minutos.')
        s['tipo_precio'] = s.get('tipo_precio') if s.get('tipo_precio') in ('fijo', 'rango', 'desde') else (
            'rango' if s['precio_maximo'] else 'fijo')

    equipo = d.get('equipo') or []
    if not equipo:
        raise ErrorImportacion('Agrega al menos una persona en "equipo".')
    dueno = d.get('dueno') or {}
    if not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', str(dueno.get('email') or '')):
        raise ErrorImportacion('Falta el correo del dueño ("dueno.email").')
    correos = [str(dueno['email']).lower()]
    for p in equipo:
        if not str(p.get('nombre') or '').strip():
            raise ErrorImportacion('Hay alguien del equipo sin nombre.')
        if p.get('email') and not p.get('es_el_dueno'):
            if str(p['email']).lower() in correos:
                raise ErrorImportacion(f'El correo {p["email"]} está repetido: cada barbero necesita uno distinto.')
            correos.append(str(p['email']).lower())

    faltan = [f for f in _fotos_pedidas(d) if f not in fotos]
    d['_fotos_faltantes'] = faltan
    return d


def _fotos_pedidas(d):
    f = d.get('fotos') or {}
    pedidas = [f.get('logo'), f.get('portada')] + list(f.get('galeria') or [])
    for p in d.get('equipo') or []:
        pedidas += [p.get('foto')] + list(p.get('trabajos') or [])
    return [x for x in pedidas if x]


# =============================================================================
# Crear / actualizar
# =============================================================================

def _clave_inicial():
    alfabeto = string.ascii_letters + string.digits
    return 'Wb-' + ''.join(secrets.choice(alfabeto) for _ in range(10))


def _digitos(texto):
    return re.sub(r'\D', '', str(texto or ''))


def subir_cloudinary(contenido, carpeta, nombre):
    """Sube una imagen a Cloudinary. Devuelve la URL o None si Cloudinary no está configurado."""
    if not (os.getenv('CLOUDINARY_CLOUD_NAME') and os.getenv('CLOUDINARY_API_KEY') and os.getenv('CLOUDINARY_API_SECRET')):
        return None
    import cloudinary.uploader
    r = cloudinary.uploader.upload(io.BytesIO(contenido), folder=carpeta, public_id=os.path.splitext(nombre)[0],
                                   overwrite=True, resource_type='image')
    return r.get('secure_url')


def importar(d, fotos, subir=None):
    """Crea o actualiza el negocio. Devuelve {'negocio_id', 'slug', 'creado', 'claves': [(rol, email, clave)], 'avisos': [...]}."""
    subir = subir or subir_cloudinary
    n = d['negocio']
    slug = n['enlace']
    publico.asegurar_slugs()
    claves, avisos = [], []
    conn = db.get_db_connection()
    try:
        cur = conn.cursor(cursor_factory=RealDictCursor)

        # ── negocio ──
        cur.execute('SELECT id, configuracion FROM negocios WHERE lower(slug) = %s', (slug,))
        fila = cur.fetchone()
        config = {}
        if fila:
            try:
                config = json.loads(fila['configuracion'] or '{}')
            except ValueError:
                config = {}
        config.update({
            'idiomas': n['idiomas'], 'a_domicilio': bool(n.get('a_domicilio')), 'zona': n.get('zona') or '',
            'tipo_texto': n.get('tipo_texto') or '', 'saludo_asistente': n.get('saludo_asistente') or '',
            'politicas': n.get('politicas') or {}, 'traducciones': d.get('traducciones') or {},
            'descripcion': n.get('descripcion') or '',
        })
        if n.get('color_acento'):
            config['color_acento'] = n['color_acento']
        if 'atiende_local' in n:
            config['atiende_local'] = bool(n['atiende_local'])
        if isinstance(n.get('domicilio'), dict):           # casa de salida, recargos por distancia, margen
            config['domicilio'] = n['domicilio']
        valores = (n['nombre'].strip(), _digitos(n['whatsapp']), n['tipo_negocio'], n.get('emoji') or '💈',
                   json.dumps(config, ensure_ascii=False), n.get('direccion') or '', n.get('descripcion') or '',
                   (n.get('instagram') or '').lstrip('@') or None, (n.get('tiktok') or '').lstrip('@') or None,
                   n['pais'], n['zona_horaria'], n.get('indicaciones_asistente') or '')
        creado = not fila
        # telefono_whatsapp es único en la tabla: avisar claro si otro negocio ya usa ese número
        cur.execute("SELECT nombre FROM negocios WHERE regexp_replace(COALESCE(telefono_whatsapp, ''), '\\D', '', 'g') = %s AND id <> %s",
                    (valores[1], fila['id'] if fila else -1))
        otro = cur.fetchone()
        if otro:
            raise ErrorImportacion(f'El WhatsApp {n["whatsapp"]} ya lo usa el negocio "{otro["nombre"]}". Cada negocio necesita su propio número.')
        if fila:
            negocio_id = fila['id']
            cur.execute('''UPDATE negocios SET nombre=%s, telefono_whatsapp=%s, tipo_negocio=%s, emoji=%s, configuracion=%s,
                           direccion=%s, descripcion=%s, instagram=%s, tiktok=%s, pais=%s, zona_horaria=%s, prompt_ia=%s, activo=TRUE
                           WHERE id=%s''', valores + (negocio_id,))
        else:
            cur.execute('''INSERT INTO negocios (nombre, telefono_whatsapp, tipo_negocio, emoji, configuracion, direccion, descripcion,
                           instagram, tiktok, pais, zona_horaria, prompt_ia, activo, slug)
                           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,TRUE,%s) RETURNING id''', valores + (slug,))
            negocio_id = cur.fetchone()['id']

        # ── horario ──
        cur.execute('DELETE FROM configuracion_horarios WHERE negocio_id = %s', (negocio_id,))
        for i, dia in enumerate(DIAS, 1):
            h = d['horario'].get(dia)
            cur.execute('''INSERT INTO configuracion_horarios (negocio_id, dia_semana, activo, hora_inicio, hora_fin, almuerzo_inicio, almuerzo_fin)
                           VALUES (%s, %s, %s, %s, %s, %s, %s)''',
                        (negocio_id, i, bool(h), h[0] if h else '09:00', h[1] if h else '18:00',
                         h[2] if h and len(h) == 4 else None, h[3] if h and len(h) == 4 else None))

        # ── servicios ──
        moneda = str(d.get('moneda') or 'COP').upper()[:5]
        ids_servicio = {}
        for s in d['servicios']:
            cur.execute('SELECT id FROM servicios WHERE negocio_id = %s AND lower(nombre) = lower(%s)', (negocio_id, s['nombre'].strip()))
            existe = cur.fetchone()
            datos_s = (s['nombre'].strip(), s['duracion'], s['precio'], s.get('descripcion') or '', s['tipo_precio'],
                       s['precio_maximo'], moneda)
            if existe:
                cur.execute('''UPDATE servicios SET nombre=%s, duracion=%s, precio=%s, descripcion=%s, tipo_precio=%s, precio_maximo=%s,
                               moneda=%s, activo=TRUE WHERE id=%s''', datos_s + (existe['id'],))
                ids_servicio[s['nombre'].strip()] = existe['id']
            else:
                cur.execute('''INSERT INTO servicios (nombre, duracion, precio, descripcion, tipo_precio, precio_maximo, moneda, negocio_id, activo)
                               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,TRUE) RETURNING id''', datos_s + (negocio_id,))
                ids_servicio[s['nombre'].strip()] = cur.fetchone()['id']

        # ── dueño ──
        dueno = d['dueno']
        email = str(dueno['email']).strip().lower()
        cur.execute('SELECT id, negocio_id FROM usuarios WHERE lower(email) = %s', (email,))
        u = cur.fetchone()
        if u and u['negocio_id'] != negocio_id:
            raise ErrorImportacion(f'El correo {email} ya es usuario de otro negocio. Usa otro correo para el dueño.')
        if u:
            dueno_id = u['id']
        else:
            clave = _clave_inicial()
            cur.execute('''INSERT INTO usuarios (negocio_id, nombre, email, password_hash, rol, activo)
                           VALUES (%s,%s,%s,%s,'propietario',TRUE) RETURNING id''',
                        (negocio_id, (dueno.get('nombre') or n['nombre']).strip(), email, generate_password_hash(clave)))
            dueno_id = cur.fetchone()['id']
            claves.append(('Dueño', email, clave))

        # ── equipo ──
        carpeta = f'negocios/{negocio_id}'

        def foto(nombre, carpeta_destino):
            if not nombre:
                return None
            if nombre not in fotos:
                return None
            try:
                url = subir(fotos[nombre], carpeta_destino, nombre)
            except Exception as e:
                avisos.append(f'No se pudo subir {nombre}: {e}')
                return None
            if url is None and 'sin_nube' not in avisos:
                avisos.append('sin_nube')
            return url

        for p in d['equipo']:
            nombre_p = p['nombre'].strip()
            cur.execute('SELECT id FROM profesionales WHERE negocio_id = %s AND lower(nombre) = lower(%s)', (negocio_id, nombre_p))
            existe = cur.fetchone()
            usuario_id = dueno_id if p.get('es_el_dueno') else None
            if not usuario_id and p.get('email'):
                email_p = str(p['email']).strip().lower()
                cur.execute('SELECT id, negocio_id FROM usuarios WHERE lower(email) = %s', (email_p,))
                u = cur.fetchone()
                if u and u['negocio_id'] != negocio_id:
                    raise ErrorImportacion(f'El correo {email_p} ya es usuario de otro negocio. Usa otro correo para {nombre_p}.')
                if u:
                    usuario_id = u['id']
                else:
                    clave = _clave_inicial()
                    cur.execute('''INSERT INTO usuarios (negocio_id, nombre, email, password_hash, rol, activo)
                                   VALUES (%s,%s,%s,%s,'profesional',TRUE) RETURNING id''',
                                (negocio_id, nombre_p, email_p, generate_password_hash(clave)))
                    usuario_id = cur.fetchone()['id']
                    claves.append((f'Barbero · {nombre_p}', email_p, clave))
            if existe:
                pro_id = existe['id']
                cur.execute('UPDATE profesionales SET especialidad=%s, telefono=%s, usuario_id=COALESCE(%s, usuario_id), activo=TRUE WHERE id=%s',
                            (p.get('especialidad') or '', _digitos(p.get('telefono')), usuario_id, pro_id))
            else:
                cur.execute('''INSERT INTO profesionales (negocio_id, nombre, especialidad, telefono, usuario_id, activo)
                               VALUES (%s,%s,%s,%s,%s,TRUE) RETURNING id''',
                            (negocio_id, nombre_p, p.get('especialidad') or '', _digitos(p.get('telefono')), usuario_id))
                pro_id = cur.fetchone()['id']
            if p.get('servicios'):
                cur.execute('DELETE FROM profesional_servicios WHERE profesional_id = %s', (pro_id,))
                for nombre_s in p['servicios']:
                    if nombre_s in ids_servicio:
                        cur.execute('INSERT INTO profesional_servicios (profesional_id, servicio_id) VALUES (%s, %s)', (pro_id, ids_servicio[nombre_s]))
            url = foto(p.get('foto'), f'profesionales/{pro_id}')
            if url:
                cur.execute('UPDATE profesionales SET foto_url = %s WHERE id = %s', (url, pro_id))
            for archivo in p.get('trabajos') or []:
                url = foto(archivo, f'{carpeta}/trabajos')
                if url:
                    cur.execute('SELECT 1 FROM fotos_trabajo_profesional WHERE profesional_id = %s AND url = %s', (pro_id, url))
                    if not cur.fetchone():
                        cur.execute('INSERT INTO fotos_trabajo_profesional (profesional_id, url, descripcion) VALUES (%s, %s, %s)', (pro_id, url, ''))

        # ── fotos del negocio ──
        f = d.get('fotos') or {}
        for campo, columna in (('logo', 'foto_perfil'), ('portada', 'foto_portada')):
            url = foto(f.get(campo), carpeta)
            if url:
                cur.execute(f'UPDATE negocios SET {columna} = %s WHERE id = %s', (url, negocio_id))
        for i, archivo in enumerate(f.get('galeria') or [], 1):
            url = foto(archivo, f'{carpeta}/galeria')
            if url:
                cur.execute('SELECT 1 FROM fotos_negocio WHERE negocio_id = %s AND url = %s', (negocio_id, url))
                if not cur.fetchone():
                    cur.execute('INSERT INTO fotos_negocio (negocio_id, url, orden) VALUES (%s, %s, %s)', (negocio_id, url, i))

        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()
    localizacion.invalidar(negocio_id)
    if 'sin_nube' in avisos:
        avisos.remove('sin_nube')
        avisos.append('Cloudinary no está configurado: las fotos no se subieron. Súbelas desde el panel del negocio (Perfil público).')
    return {'negocio_id': negocio_id, 'slug': slug, 'creado': creado, 'claves': claves, 'avisos': avisos}


# =============================================================================
# Pantallas del administrador
# =============================================================================

def _es_superadmin():
    return session.get('usuario_rol') == 'superadmin'


def _csrf_ok():
    token = request.form.get('csrf_token', '')
    return bool(token) and secrets.compare_digest(session.get('csrf_token', ''), token)


def _ruta_temporal(token):
    return os.path.join(tempfile.gettempdir(), f'wabot_importar_{token}.zip')


def _resumen(d):
    n = d['negocio']
    return {
        'nombre': n['nombre'], 'slug': n['enlace'], 'tipo': n.get('tipo_texto') or n['tipo_negocio'],
        'pais': n['pais'], 'zona_horaria': n['zona_horaria'], 'whatsapp': n['whatsapp'],
        'a_domicilio': bool(n.get('a_domicilio')), 'zona': n.get('zona') or '', 'direccion': n.get('direccion') or '',
        'idiomas': [i18n.IDIOMAS.get(i, i) for i in n['idiomas']],
        'horario': [(dia.capitalize().replace('Miercoles', 'Miércoles').replace('Sabado', 'Sábado'),
                     (f'{h[0]} – {h[1]}' + (f' (almuerzo {h[2]}–{h[3]})' if len(h) == 4 else '')) if h else 'Cerrado')
                    for dia, h in d['horario'].items()],
        'moneda': d.get('moneda') or 'COP',
        'servicios': d['servicios'], 'equipo': d['equipo'], 'dueno': d['dueno'],
        'traducciones': sorted((d.get('traducciones') or {}).keys()),
        'fotos_faltantes': d.get('_fotos_faltantes') or [],
        'nube': bool(os.getenv('CLOUDINARY_CLOUD_NAME')),
    }


@bp.route('/admin/negocios/importar', methods=['GET', 'POST'])
def pantalla():
    if not _es_superadmin():
        return redirect(url_for('login'))
    if request.method == 'GET':
        return render_template('admin/importar_negocio.html', paso='subir')
    if not _csrf_ok():
        flash('Error de seguridad. Intenta de nuevo.', 'error')
        return redirect(url_for('importar.pantalla'))

    accion = request.form.get('accion')
    if accion == 'revisar':
        archivo = request.files.get('paquete')
        if not archivo or not archivo.filename:
            flash('Elige el archivo .zip del negocio.', 'error')
            return redirect(url_for('importar.pantalla'))
        contenido = archivo.read(MAX_ZIP + 1)
        if len(contenido) > MAX_ZIP:
            flash(f'El .zip pesa más de {MAX_ZIP // 1024 // 1024} MB.', 'error')
            return redirect(url_for('importar.pantalla'))
        try:
            datos, fotos = leer_zip(contenido)
        except ErrorImportacion as e:
            flash(str(e), 'error')
            return redirect(url_for('importar.pantalla'))
        token = secrets.token_hex(16)
        with open(_ruta_temporal(token), 'wb') as f:
            f.write(contenido)
        session['importar_token'] = token
        session['importar_huella'] = hashlib.sha256(contenido).hexdigest()
        existe = publico.negocio_por_slug(datos['negocio']['enlace'])
        return render_template('admin/importar_negocio.html', paso='revisar', r=_resumen(datos), fotos=len(fotos),
                               existe=existe, token=token)

    if accion == 'confirmar':
        token = request.form.get('token', '')
        if not re.fullmatch(r'[0-9a-f]{32}', token) or token != session.get('importar_token'):
            flash('La importación expiró. Sube el archivo de nuevo.', 'error')
            return redirect(url_for('importar.pantalla'))
        ruta = _ruta_temporal(token)
        try:
            with open(ruta, 'rb') as f:
                contenido = f.read()
        except OSError:
            flash('La importación expiró. Sube el archivo de nuevo.', 'error')
            return redirect(url_for('importar.pantalla'))
        try:
            if hashlib.sha256(contenido).hexdigest() != session.get('importar_huella'):
                raise ErrorImportacion('El archivo cambió. Súbelo de nuevo.')
            datos, fotos = leer_zip(contenido)
            resultado = importar(datos, fotos)
        except ErrorImportacion as e:
            flash(str(e), 'error')
            return redirect(url_for('importar.pantalla'))
        finally:
            try:
                os.remove(ruta)
            except OSError:
                pass
            session.pop('importar_token', None)
            session.pop('importar_huella', None)
        enlace = request.host_url.rstrip('/') + '/' + resultado['slug']
        return render_template('admin/importar_negocio.html', paso='listo', res=resultado, enlace=enlace,
                               nombre=datos['negocio']['nombre'])

    return redirect(url_for('importar.pantalla'))


@bp.route('/admin/negocios/importar/plantilla.zip')
def plantilla():
    """Plantilla para el próximo cliente: datos.json de ejemplo + instrucciones + carpeta de fotos."""
    if not _es_superadmin():
        return redirect(url_for('login'))
    ejemplo = {
        'negocio': {
            'nombre': 'Barbería Ejemplo', 'enlace': 'ejemplo', 'tipo_negocio': 'barberia', 'tipo_texto': 'Barbería',
            'descripcion': 'Cortes clásicos y modernos. Reserva en segundos.', 'whatsapp': '+57 300 123 4567',
            'pais': 'CO', 'zona_horaria': 'America/Bogota', 'zona': 'Medellín', 'direccion': 'Calle 10 # 20-30, Medellín',
            'a_domicilio': False, 'atiende_local': True,
            'domicilio': {'base': {'direccion': 'Dirección de salida (casa), solo si va a domicilio'},
                          'tarifas': [{'hasta_km': 3, 'recargo': 5000}, {'hasta_km': 6, 'recargo': 8000}],
                          'max_km': 12, 'margen_min': 10},
            'color_acento': '#d4a857', 'idiomas': ['es'], 'instagram': '', 'tiktok': '',
            'saludo_asistente': '', 'politicas': {'pagos': 'Efectivo y transferencia.', 'cancelacion': '', 'retrasos': ''},
            'indicaciones_asistente': 'Tono cercano y amable.',
        },
        'horario': {'lunes': ['09:00', '19:00', '13:00', '14:00'], 'martes': ['09:00', '19:00'], 'miercoles': ['09:00', '19:00'],
                    'jueves': ['09:00', '19:00'], 'viernes': ['09:00', '19:00'], 'sabado': ['09:00', '18:00'], 'domingo': None},
        'moneda': 'COP',
        'servicios': [
            {'nombre': 'Corte clásico', 'duracion': 45, 'precio': 25000, 'tipo_precio': 'fijo', 'descripcion': 'Corte con tijera y máquina.'},
            {'nombre': 'Corte + barba', 'duracion': 60, 'precio': 35000, 'precio_maximo': 40000, 'tipo_precio': 'rango', 'descripcion': ''},
        ],
        'equipo': [
            {'nombre': 'Nombre del dueño', 'especialidad': 'Degradados', 'telefono': '', 'email': 'dueno@correo.com',
             'es_el_dueno': True, 'foto': 'dueno.jpg', 'trabajos': ['trabajo_1.jpg']},
            {'nombre': 'Otro barbero', 'especialidad': '', 'email': 'barbero@correo.com', 'servicios': ['Corte clásico']},
        ],
        'dueno': {'nombre': 'Nombre del dueño', 'email': 'dueno@correo.com'},
        'fotos': {'logo': 'logo.jpg', 'portada': 'portada.jpg', 'galeria': []},
        'traducciones': {'en': {'Corte clásico': 'Classic cut'}},
    }
    leeme = (
        'Plantilla para importar un negocio en Wabot\n'
        '==========================================\n\n'
        '1. Edita datos.json con los datos del negocio (un editor de texto cualquiera sirve).\n'
        '   - enlace: lo que va después de la dirección de Wabot (ej. "ejemplo" -> .../ejemplo).\n'
        '   - pais: CO (Colombia), AW (Aruba) u OTRO. idiomas: es, en, nl, pap.\n'
        '   - horario: ["apertura", "cierre"] o con almuerzo ["09:00", "19:00", "13:00", "14:00"]; null = cerrado.\n'
        '   - tipo_precio: fijo, rango (usa precio_maximo) o desde.\n'
        '   - a_domicilio: true si el negocio va a la casa del cliente (se pide la dirección al reservar).\n'
        '   - traducciones: textos del negocio en otros idiomas (opcional).\n'
        '2. Pon las fotos en la carpeta fotos/ con los mismos nombres que usa datos.json.\n'
        '3. Comprime la carpeta en un .zip y súbelo en Admin > Negocios > Importar negocio.\n\n'
        'No escribas contraseñas: Wabot las genera y te las muestra una sola vez al importar.\n'
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('negocio/datos.json', json.dumps(ejemplo, ensure_ascii=False, indent=2))
        z.writestr('negocio/LEEME.txt', leeme)
        z.writestr('negocio/fotos/PON_AQUI_LAS_FOTOS.txt', 'logo.jpg, portada.jpg, fotos de trabajos...\n')
    buffer.seek(0)
    return send_file(buffer, mimetype='application/zip', as_attachment=True, download_name='plantilla-negocio-wabot.zip')
