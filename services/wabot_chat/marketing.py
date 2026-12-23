"""Marketing del negocio (Panel > Marketing): enlace y QR de reservas, cartel para imprimir, promociones y flyers.

Las promociones viven en la tabla ``promociones`` (la misma que usaba el panel antiguo del profesional, así las que ya
existen siguen apareciendo). Las que crea el dueño desde aquí son de todo el negocio (``profesional_id`` NULL) y de dos
tipos que se aplican solas al reservar el servicio:

* ``descuento``: porcentaje sobre el precio del servicio (``descuento_porcentaje``).
* ``precio``: precio especial fijo (``precio_especial``).

``servicios_aplica`` guarda el id del servicio ('' o NULL = promoción general, solo informativa). Las fechas son
inclusivas y se miden en la zona horaria del negocio; la cita debe ser a más tardar el último día de la promoción.
"""
import io
import json
import re
import secrets
from datetime import date, datetime

from flask import Blueprint, abort, jsonify, render_template, request, send_file, session
from psycopg2.extras import RealDictCursor

import database as db
import i18n
import localizacion
import publico

bp = Blueprint('marketing', __name__)

TIPOS = ('descuento', 'precio')
_tabla_lista = False


# =============================================================================
# Tabla
# =============================================================================

def asegurar_tabla():
    global _tabla_lista
    if _tabla_lista:
        return
    conn = db.get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute('''CREATE TABLE IF NOT EXISTS promociones (
                           id SERIAL PRIMARY KEY, profesional_id INTEGER, titulo VARCHAR(200) NOT NULL, descripcion TEXT,
                           premio VARCHAR(200), imagen_url VARCHAR(500), fecha_inicio DATE, fecha_fin DATE,
                           activo BOOLEAN DEFAULT TRUE, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                           negocio_id INTEGER NOT NULL REFERENCES negocios(id) ON DELETE CASCADE,
                           tipo_promocion VARCHAR(50) DEFAULT 'concurso_fotos', descuento_porcentaje INTEGER,
                           descuento_monto NUMERIC(10, 2), servicios_aplica TEXT, hora_inicio TIME, hora_fin TIME)''')
        # promociones de todo el negocio (sin profesional) y precio especial
        cur.execute('ALTER TABLE promociones ALTER COLUMN profesional_id DROP NOT NULL')
        cur.execute('ALTER TABLE promociones ADD COLUMN IF NOT EXISTS precio_especial NUMERIC(12, 2)')
        # la cita recuerda con qué promoción se reservó y a qué precio
        cur.execute('ALTER TABLE citas ADD COLUMN IF NOT EXISTS promocion_id INTEGER')
        cur.execute('ALTER TABLE citas ADD COLUMN IF NOT EXISTS precio_promo NUMERIC(12, 2)')
        conn.commit()
        _tabla_lista = True
    except Exception as e:
        conn.rollback()
        print(f'⚠️ [marketing] no se pudo preparar la tabla de promociones: {e}')
    finally:
        conn.close()


# =============================================================================
# Promociones
# =============================================================================

def _fecha(valor):
    if not valor:
        return None
    if isinstance(valor, date):
        return valor
    try:
        return datetime.strptime(str(valor)[:10], '%Y-%m-%d').date()
    except ValueError:
        return None


def _servicio_id(fila):
    valor = str(fila.get('servicios_aplica') or '').strip()
    return int(valor) if valor.isdigit() else None


def promociones_de(negocio_id, solo_vigentes=False):
    """Promociones del negocio (las del dueño y las antiguas de los profesionales, sin concursos)."""
    asegurar_tabla()
    conn = db.get_db_connection()
    try:
        cur = conn.cursor(cursor_factory=RealDictCursor)
        cur.execute('''SELECT id, profesional_id, titulo, descripcion, imagen_url, fecha_inicio, fecha_fin, activo,
                              tipo_promocion, descuento_porcentaje, precio_especial, servicios_aplica
                       FROM promociones
                       WHERE negocio_id = %s AND COALESCE(tipo_promocion, '') <> 'concurso_fotos'
                       ORDER BY activo DESC, id DESC''', (negocio_id,))
        filas = cur.fetchall()
    except Exception as e:
        conn.rollback()
        print(f'⚠️ [marketing] no se pudieron leer las promociones: {e}')
        filas = []
    finally:
        conn.close()
    hoy = localizacion.ahora_en(negocio_id).date()
    resultado = []
    for f in filas:
        desde, hasta = _fecha(f['fecha_inicio']), _fecha(f['fecha_fin'])
        vigente = bool(f['activo']) and (not desde or desde <= hoy) and (not hasta or hasta >= hoy)
        if solo_vigentes and not vigente:
            continue
        resultado.append({
            'id': f['id'], 'titulo': f['titulo'] or '', 'descripcion': f['descripcion'] or '', 'foto': publico.url_publica(f['imagen_url']),
            'desde': desde.isoformat() if desde else '', 'hasta': hasta.isoformat() if hasta else '',
            'activa': bool(f['activo']), 'vigente': vigente, 'tipo': f['tipo_promocion'] or '',
            'pct': int(f['descuento_porcentaje'] or 0), 'precio_especial': float(f['precio_especial']) if f['precio_especial'] is not None else None,
            'servicio_id': _servicio_id(f), 'del_negocio': f['profesional_id'] is None,
        })
    return resultado


def precio_con_promo(promo, servicio):
    """Precio del servicio con la promoción, o None si no aplica (no hay precio base o no es de descuento)."""
    base = float(servicio.get('precio') or 0)
    if promo['tipo'] == 'precio' and promo['precio_especial'] is not None:
        return promo['precio_especial'] if not base or promo['precio_especial'] < base else None
    if promo['tipo'] in ('descuento', 'descuento_dia') and promo['pct'] and base > 0:
        return round(base * (100 - promo['pct']) / 100.0, 2)
    return None


def mejor_promo(promos, servicio, fecha=None):
    """La promoción vigente más barata para ese servicio (y que siga vigente el día de la cita)."""
    mejor = None
    for p in promos:
        if not p['vigente'] or p['servicio_id'] != servicio['id']:
            continue
        if fecha and p['hasta'] and str(fecha)[:10] > p['hasta']:
            continue
        precio = precio_con_promo(p, servicio)
        if precio is None:
            continue
        if mejor is None or precio < mejor[1]:
            mejor = (p, precio)
    return mejor


def aplicar_a_servicios(negocio_id, servicios, promos=None):
    """Marca en cada servicio su precio de promoción (para el perfil y la reserva)."""
    promos = promociones_de(negocio_id, solo_vigentes=True) if promos is None else promos
    if not promos:
        return servicios
    moneda = publico._moneda_negocio(negocio_id)
    for s in servicios:
        m = mejor_promo(promos, s)
        if m:
            p, precio = m
            s['antes_txt'] = s['precio_txt']
            s['precio_txt'] = publico.formatear_precio(precio, moneda)
            s['promo'] = {'id': p['id'], 'titulo': publico._tr(negocio_id, p['titulo']),
                          'pct': p['pct'] or (round((1 - precio / s['precio']) * 100) if s.get('precio') else 0)}
    return servicios


def promociones_publicas(negocio_id, servicios=None):
    """Promociones vigentes para el perfil público, con textos traducidos y precios listos para mostrar."""
    promos = promociones_de(negocio_id, solo_vigentes=True)
    por_id = {s['id']: s for s in (servicios if servicios is not None else publico.servicios_de(negocio_id))}
    moneda = publico._moneda_negocio(negocio_id)
    resultado = []
    for p in promos[:6]:
        s = por_id.get(p['servicio_id'])
        precio = precio_con_promo(p, s) if s else (p['precio_especial'] if p['tipo'] == 'precio' else None)
        item = {'id': p['id'], 'titulo': publico._tr(negocio_id, p['titulo']), 'descripcion': publico._tr(negocio_id, p['descripcion']),
                'foto': p['foto'], 'pct': p['pct'] if p['tipo'] != 'precio' else 0, 'servicio_id': s['id'] if s else None,
                'servicio': s['nombre'] if s else '', 'precio_txt': publico.formatear_precio(precio, moneda) if precio else '',
                'antes_txt': (s.get('antes_txt') or s['precio_txt']) if s and precio and s.get('precio') else '',
                'hasta_txt': publico.fecha_corta(p['hasta']) if p['hasta'] else ''}
        if s and precio and s.get('precio') and not item['pct']:
            item['pct'] = max(0, round((1 - precio / s['precio']) * 100))
        # compatibilidad con la plantilla antigua
        item['descuento_porcentaje'] = item['pct']
        resultado.append(item)
    return resultado


# =============================================================================
# Panel del dueño
# =============================================================================

def _negocio_del_panel():
    if session.get('usuario_rol') not in ('propietario', 'superadmin') or not session.get('negocio_id'):
        abort(403)
    return int(session['negocio_id'])


def _csrf_ok():
    token = request.headers.get('X-CSRF-Token', '')
    return bool(token) and secrets.compare_digest(session.get('csrf_token', ''), token)


def _texto(valor, maximo):
    return re.sub(r'[ \t]+', ' ', str(valor or '')).strip()[:maximo]


def datos_pagina(negocio_id):
    negocio = publico.negocio_por_id(negocio_id, publico=True)
    if not negocio:
        abort(404)
    servicios = publico.servicios_de(negocio_id)
    pros = publico.profesionales_de(negocio_id)
    fotos, trabajos = publico.galeria_de(negocio_id)
    moneda = publico._moneda_negocio(negocio_id)
    base = request.host_url.rstrip('/')
    return {
        'id': negocio_id, 'nombre': negocio['nombre'], 'slug': negocio['slug'], 'enlace': f"{base}/{negocio['slug']}",
        'acento': negocio['acento'], 'logo': negocio['logo'], 'portada': negocio['portada'] or (fotos[0]['url'] if fotos else None),
        'fotos': [f['url'] for f in (fotos + trabajos)][:12],
        'moneda': moneda, 'simbolo': publico.simbolo_moneda(moneda),
        'a_domicilio': negocio['a_domicilio'], 'zona': negocio['zona'], 'direccion': negocio['direccion'],
        'instagram': negocio['redes'].get('instagram', ''), 'tipo': negocio['tipo_legible'],
        'servicios': [{'id': s['id'], 'nombre': s['nombre'], 'precio': s['precio'], 'precio_txt': s['precio_txt'],
                       'duracion_txt': s['duracion_txt'], 'foto': s.get('foto')} for s in servicios],
        'profesionales': [{'id': p['id'], 'nombre': p['nombre'], 'slug': p.get('slug'), 'foto': p.get('foto')} for p in pros],
        'promociones': promociones_de(negocio_id),
        'qr_diseno': qr_diseno_de(negocio_id),
    }


@bp.route('/negocio/marketing')
def pagina():
    negocio_id = _negocio_del_panel()
    if not session.get('csrf_token'):
        session['csrf_token'] = secrets.token_hex(16)
    return render_template('negocio/marketing.html', datos=datos_pagina(negocio_id))


@bp.route('/negocio/marketing/qr.png')
def qr():
    """QR de una página del propio negocio (perfil, un servicio o un profesional)."""
    negocio_id = _negocio_del_panel()
    import qrcode
    slug = publico.slug_de(negocio_id) or ''
    ruta = str(request.args.get('ruta') or '/' + slug)
    # solo páginas de este negocio: /<slug>, /<slug>?servicio=N, /<slug>/<profesional>
    if not re.fullmatch(rf'/{re.escape(slug)}(/[a-z0-9-]{{1,80}})?(\?servicio=\d{{1,9}})?', ruta, re.I):
        abort(400)
    qr_ = qrcode.QRCode(border=2, box_size=16, error_correction=qrcode.constants.ERROR_CORRECT_M)
    qr_.add_data(request.host_url.rstrip('/') + ruta)
    qr_.make(fit=True)
    buffer = io.BytesIO()
    qr_.make_image(fill_color='black', back_color='white').save(buffer, format='PNG')
    buffer.seek(0)
    return send_file(buffer, mimetype='image/png', max_age=3600)


# =============================================================================
# QR con diseño: la imagen que le hicieron al negocio (con su marca), guardada para descargarla cuando quiera
# =============================================================================

QR_MAX_BYTES = 8 * 1024 * 1024
_FORMATOS_QR = {'JPEG': 'jpg', 'PNG': 'png', 'WEBP': 'webp'}


def _config_negocio(cur, negocio_id, bloquear=False):
    cur.execute('SELECT configuracion FROM negocios WHERE id = %s' + (' FOR UPDATE' if bloquear else ''), (negocio_id,))
    fila = cur.fetchone()
    valor = (fila or {}).get('configuracion') if isinstance(fila, dict) else (fila[0] if fila else None)
    if isinstance(valor, dict):
        return dict(valor)
    try:
        return json.loads(valor or '{}') or {}
    except (TypeError, ValueError):
        return {}


def qr_diseno_de(negocio_id):
    """{'url', 'descarga'} del QR con diseño del negocio, o None."""
    conn = db.get_db_connection()
    try:
        cur = conn.cursor(cursor_factory=RealDictCursor)
        url = ((_config_negocio(cur, negocio_id).get('marketing') or {}).get('qr_diseno') or '').strip()
    finally:
        conn.close()
    if not url.startswith('https://'):
        return None
    # Cloudinary entrega el archivo como descarga si se le pide en la URL
    descarga = url.replace('/image/upload/', '/image/upload/fl_attachment/', 1) if '/image/upload/' in url else url
    return {'url': url, 'descarga': descarga}


def _subir(contenido, carpeta, nombre):
    import importar_negocio
    return importar_negocio.subir_cloudinary(contenido, carpeta, nombre)


def _guardar_qr_diseno(negocio_id, url):
    conn = db.get_db_connection()
    try:
        cur = conn.cursor(cursor_factory=RealDictCursor)
        config = _config_negocio(cur, negocio_id, bloquear=True)
        mk = dict(config.get('marketing') or {})
        if url:
            mk['qr_diseno'] = url
        else:
            mk.pop('qr_diseno', None)
        config['marketing'] = mk
        cur.execute('UPDATE negocios SET configuracion = %s WHERE id = %s', (json.dumps(config, ensure_ascii=False), negocio_id))
        conn.commit()
    finally:
        conn.close()


@bp.route('/negocio/marketing/qr-diseno', methods=['POST'])
def subir_qr_diseno():
    negocio_id = _negocio_del_panel()
    if not _csrf_ok():
        return jsonify({'ok': False, 'error': 'Recarga la página e inténtalo de nuevo.'}), 403
    archivo = request.files.get('imagen')
    contenido = archivo.read(QR_MAX_BYTES + 1) if archivo else b''
    if not contenido:
        return jsonify({'ok': False, 'error': 'Elige la imagen de tu QR.'}), 400
    if len(contenido) > QR_MAX_BYTES:
        return jsonify({'ok': False, 'error': 'La imagen pesa más de 8 MB.'}), 400
    try:
        from PIL import Image
        img = Image.open(io.BytesIO(contenido))
        formato, ancho, alto = img.format, img.width, img.height
        img.verify()
    except Exception:
        return jsonify({'ok': False, 'error': 'Ese archivo no es una imagen válida (usa JPG, PNG o WebP).'}), 400
    if formato not in _FORMATOS_QR:
        return jsonify({'ok': False, 'error': 'Usa una imagen JPG, PNG o WebP.'}), 400
    if min(ancho, alto) < 300:
        return jsonify({'ok': False, 'error': 'La imagen es muy pequeña: el QR no se podría escanear impreso.'}), 400
    try:
        url = _subir(contenido, f'wabot/negocio_{negocio_id}/marketing',
                     f'qr-diseno-{datetime.now().strftime("%Y%m%d%H%M%S")}.{_FORMATOS_QR[formato]}')
    except Exception as e:
        print(f'⚠️ [marketing] no se pudo subir el QR con diseño: {e}')
        url = None
    if not url:
        return jsonify({'ok': False, 'error': 'No se pudo guardar la imagen. Inténtalo de nuevo en un momento.'}), 502
    _guardar_qr_diseno(negocio_id, url)
    return jsonify({'ok': True, 'qr_diseno': qr_diseno_de(negocio_id)})


@bp.route('/negocio/marketing/qr-diseno/quitar', methods=['POST'])
def quitar_qr_diseno():
    negocio_id = _negocio_del_panel()
    if not _csrf_ok():
        return jsonify({'ok': False, 'error': 'Recarga la página e inténtalo de nuevo.'}), 403
    _guardar_qr_diseno(negocio_id, None)
    return jsonify({'ok': True, 'qr_diseno': None})


def _validar_promo(negocio_id, d):
    titulo = _texto(d.get('titulo'), 120)
    if len(titulo) < 3:
        return None, ('titulo', 'Escribe un título para la promoción.')
    tipo = d.get('tipo') if d.get('tipo') in TIPOS else 'descuento'
    servicio_id = d.get('servicio_id')
    servicio_id = int(servicio_id) if str(servicio_id or '').isdigit() else None
    servicios = {s['id']: s for s in publico.servicios_de(negocio_id)}
    if servicio_id and servicio_id not in servicios:
        return None, ('servicio_id', 'Ese servicio no existe.')
    pct, precio = None, None
    if tipo == 'descuento':
        try:
            pct = int(float(d.get('valor') or 0))
        except (TypeError, ValueError):
            pct = 0
        if not 1 <= pct <= 90:
            return None, ('valor', 'El descuento debe estar entre 1 % y 90 %.')
    else:
        try:
            precio = round(float(str(d.get('valor') or '').replace('.', '').replace(',', '.')) if publico._moneda_negocio(negocio_id) == 'COP'
                           else float(str(d.get('valor') or '').replace(',', '.')), 2)
        except (TypeError, ValueError):
            precio = None
        if precio is None or precio <= 0:
            return None, ('valor', 'Escribe el precio especial.')
        if servicio_id and servicios[servicio_id]['precio'] and precio >= servicios[servicio_id]['precio']:
            return None, ('valor', f"El precio especial debe ser menor que el normal ({servicios[servicio_id]['precio_txt']}).")
    desde, hasta = _fecha(d.get('desde')), _fecha(d.get('hasta'))
    if (d.get('desde') and not desde) or (d.get('hasta') and not hasta):
        return None, ('hasta', 'Fecha inválida.')
    if desde and hasta and hasta < desde:
        return None, ('hasta', 'La fecha final es anterior a la inicial.')
    return {'titulo': titulo, 'descripcion': _texto(d.get('descripcion'), 300), 'tipo': tipo, 'pct': pct, 'precio': precio,
            'servicio': str(servicio_id) if servicio_id else None, 'desde': desde, 'hasta': hasta,
            'activa': bool(d.get('activa', True)), 'foto': _texto(d.get('foto'), 500) or None}, None


@bp.route('/negocio/marketing/promocion', methods=['POST'])
def guardar_promocion():
    negocio_id = _negocio_del_panel()
    if not _csrf_ok():
        return jsonify({'ok': False, 'error': 'Error de seguridad. Recarga la página.'}), 400
    asegurar_tabla()
    d = request.get_json(silent=True) or {}
    v, error = _validar_promo(negocio_id, d)
    if error:
        return jsonify({'ok': False, 'campo': error[0], 'error': error[1]}), 400
    conn = db.get_db_connection()
    try:
        cur = conn.cursor()
        valores = (v['titulo'], v['descripcion'], v['tipo'], v['pct'], v['precio'], v['servicio'], v['desde'], v['hasta'], v['activa'], v['foto'])
        if d.get('id'):
            cur.execute('''UPDATE promociones SET titulo = %s, descripcion = %s, tipo_promocion = %s, descuento_porcentaje = %s,
                               precio_especial = %s, servicios_aplica = %s, fecha_inicio = %s, fecha_fin = %s, activo = %s,
                               imagen_url = COALESCE(%s, imagen_url)
                           WHERE id = %s AND negocio_id = %s RETURNING id''', valores + (int(d['id']), negocio_id))
        else:
            cur.execute('''INSERT INTO promociones (titulo, descripcion, tipo_promocion, descuento_porcentaje, precio_especial,
                               servicios_aplica, fecha_inicio, fecha_fin, activo, imagen_url, negocio_id, profesional_id)
                           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NULL) RETURNING id''', valores + (negocio_id,))
        fila = cur.fetchone()
        if not fila:
            conn.rollback()
            return jsonify({'ok': False, 'error': 'Promoción no encontrada.'}), 404
        conn.commit()
    finally:
        conn.close()
    return jsonify({'ok': True, 'promociones': promociones_de(negocio_id)})


@bp.route('/negocio/marketing/promocion/<int:promo_id>/estado', methods=['POST'])
def estado_promocion(promo_id):
    negocio_id = _negocio_del_panel()
    if not _csrf_ok():
        return jsonify({'ok': False, 'error': 'Error de seguridad. Recarga la página.'}), 400
    accion = (request.get_json(silent=True) or {}).get('accion')
    conn = db.get_db_connection()
    try:
        cur = conn.cursor()
        if accion == 'eliminar':
            cur.execute('DELETE FROM promociones WHERE id = %s AND negocio_id = %s', (promo_id, negocio_id))
        else:
            cur.execute('UPDATE promociones SET activo = %s WHERE id = %s AND negocio_id = %s',
                        (accion == 'activar', promo_id, negocio_id))
        conn.commit()
    finally:
        conn.close()
    return jsonify({'ok': True, 'promociones': promociones_de(negocio_id)})
