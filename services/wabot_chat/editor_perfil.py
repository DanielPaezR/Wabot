"""Editor del perfil público para el dueño (Panel > Perfil público).

Un formulario por secciones (identidad, contacto y ubicación, redes, idiomas y traducciones, políticas y
asistente, fotos) y, al lado, la vista previa del perfil REAL (/<enlace>) en el idioma que se elija. Guardar
combina con la configuración existente: nunca borra claves que no edita.
"""
import json
import re
import secrets

from flask import Blueprint, abort, jsonify, render_template, request, session
from psycopg2.extras import RealDictCursor

import database as db
import domicilio
import i18n
import localizacion
import publico

bp = Blueprint('editor_perfil', __name__)

REDES = ('instagram', 'tiktok', 'facebook', 'sitio_web')
POLITICAS = ('pagos', 'cancelacion', 'retrasos')


def _negocio_del_panel():
    if session.get('usuario_rol') not in ('propietario', 'superadmin') or not session.get('negocio_id'):
        abort(403)
    return int(session['negocio_id'])


def _asegurar_columnas(cur):
    for columna in REDES:
        cur.execute(f'ALTER TABLE negocios ADD COLUMN IF NOT EXISTS {columna} TEXT')


def _config(texto):
    try:
        valor = json.loads(texto or '{}')
        return valor if isinstance(valor, dict) else {}
    except (TypeError, ValueError):
        return {}


def datos_editor(negocio_id):
    """Todo lo que necesita la pantalla del editor."""
    publico.asegurar_slugs()
    conn = db.get_db_connection()
    try:
        cur = conn.cursor(cursor_factory=RealDictCursor)
        _asegurar_columnas(cur)
        conn.commit()
        cur.execute('SELECT * FROM negocios WHERE id = %s', (negocio_id,))
        n = cur.fetchone()
        cur.execute('SELECT id, url FROM fotos_negocio WHERE negocio_id = %s ORDER BY orden, id', (negocio_id,))
        galeria = [{'id': f['id'], 'url': publico.url_publica(f['url'])} for f in cur.fetchall()]
        cur.execute('SELECT id, nombre, descripcion FROM servicios WHERE negocio_id = %s AND activo ORDER BY id', (negocio_id,))
        servicios = cur.fetchall()
        cur.execute("SELECT id, nombre, especialidad FROM profesionales WHERE negocio_id = %s AND activo ORDER BY nombre", (negocio_id,))
        pros = cur.fetchall()
    finally:
        conn.close()
    if not n:
        abort(404)
    config = _config(n.get('configuracion'))
    dom = domicilio.config_domicilio(config)
    pais = localizacion.configuracion_pais(negocio_id)
    acento, _ = publico.acento_de(config)
    politicas = config.get('politicas') if isinstance(config.get('politicas'), dict) else {}
    # Políticas antiguas del panel (politica_cancelacion) como valor inicial
    if not politicas.get('cancelacion') and config.get('politica_cancelacion'):
        politicas['cancelacion'] = config['politica_cancelacion']
    # Textos que escribe el negocio fuera de este formulario (servicios y especialidades): también se traducen
    externos = []
    for s in servicios:
        externos.append({'texto': (s['nombre'] or '').strip(), 'donde': 'Servicio'})
        if (s.get('descripcion') or '').strip():
            externos.append({'texto': s['descripcion'].strip(), 'donde': f"Descripción de {s['nombre']}"})
    for p in pros:
        esp = (p.get('especialidad') or '').strip()
        if esp and esp.lower() not in ('general', 'sin especialidad', 'especialista'):
            externos.append({'texto': esp, 'donde': f"Especialidad de {p['nombre']}"})
    try:
        import marketing
        for pr in marketing.promociones_de(negocio_id, solo_vigentes=True):
            externos.append({'texto': pr['titulo'].strip(), 'donde': 'Promoción'})
            if pr['descripcion'].strip():
                externos.append({'texto': pr['descripcion'].strip(), 'donde': f"Descripción de {pr['titulo']}"})
    except Exception as e:
        print(f'⚠️ No se pudieron leer las promociones para traducir: {e}')
    vistos, unicos = set(), []
    for e in externos:
        if e['texto'] and e['texto'] not in vistos:
            vistos.add(e['texto'])
            unicos.append(e)
    whatsapp = re.sub(r'\D', '', str(n.get('telefono_whatsapp') or ''))
    return {
        'id': negocio_id,
        'nombre': n.get('nombre') or '',
        'slug': n.get('slug') or '',
        'tipo_negocio': n.get('tipo_negocio') or 'barberia',
        'tipo_texto': config.get('tipo_texto') or '',
        'descripcion': (n.get('descripcion') or config.get('descripcion') or '').strip(),
        'color_acento': acento,
        'whatsapp': ('+' + whatsapp) if whatsapp else '',
        'a_domicilio': dom['activo'],
        'modalidad': 'ambos' if dom['activo'] and dom['local'] else ('domicilio' if dom['activo'] else 'local'),
        'dom': {'base': dom['base'] or {'direccion': '', 'lat': None, 'lng': None},
                'tarifas': dom['tarifas'] or [{'hasta_km': 3, 'recargo': 0}],
                'max_km': dom['max_km'], 'margen': dom['margen']},
        'google': domicilio.hay_google(),
        'moneda': publico._moneda_negocio(negocio_id),
        'zona': config.get('zona') or '',
        'direccion': n.get('direccion') or '',
        'redes': {k: (n.get(k) or '') for k in REDES},
        'idiomas': publico.idiomas_de(config),
        'traducciones': config.get('traducciones') if isinstance(config.get('traducciones'), dict) else {},
        'politicas': {k: politicas.get(k) or '' for k in POLITICAS},
        'saludo_asistente': config.get('saludo_asistente') or '',
        'logo': publico.url_publica(n.get('foto_perfil')),
        'portada': publico.url_publica(n.get('foto_portada')),
        'galeria': galeria,
        'textos_externos': unicos,
        'pais': pais['nombre'],
        'tel_ejemplo': pais['ejemplo'],
        'tipo_legible': i18n.tipo_legible(n.get('tipo_negocio') or 'barberia', 'es'),
    }


def pagina():
    negocio_id = _negocio_del_panel()
    datos = datos_editor(negocio_id)
    return render_template('negocio/perfil_editor.html', datos=datos, IDIOMAS=i18n.IDIOMAS,
                           enlace=request.host_url.rstrip('/') + '/' + datos['slug'])


def _texto(valor, maximo):
    return re.sub(r'[ \t]+', ' ', str(valor or '')).strip()[:maximo]


@bp.route('/negocio/perfil/guardar', methods=['POST'])
def guardar():
    negocio_id = _negocio_del_panel()
    token = request.headers.get('X-CSRF-Token', '')
    if not token or not secrets.compare_digest(session.get('csrf_token', ''), token):
        return jsonify({'ok': False, 'error': 'Error de seguridad. Recarga la página.'}), 400
    d = request.get_json(silent=True) or {}

    nombre = _texto(d.get('nombre'), 80)
    if len(nombre) < 2:
        return jsonify({'ok': False, 'campo': 'nombre', 'error': 'Escribe el nombre del negocio.'}), 400
    whatsapp = re.sub(r'\D', '', str(d.get('whatsapp') or ''))
    if not 7 <= len(whatsapp) <= 15:
        return jsonify({'ok': False, 'campo': 'whatsapp', 'error': 'Escribe el WhatsApp con código de país (ej. +297 641 2566).'}), 400
    color = str(d.get('color_acento') or '').strip().lower()
    if color and not re.fullmatch(r'#[0-9a-f]{6}', color):
        return jsonify({'ok': False, 'campo': 'color_acento', 'error': 'Color inválido.'}), 400
    idiomas = [i for i in (i18n.normalizar(x) for x in (d.get('idiomas') or [])) if i]
    idiomas = list(dict.fromkeys(idiomas)) or ['es']
    modalidad = d.get('modalidad') if d.get('modalidad') in ('local', 'domicilio', 'ambos') else (
        'domicilio' if d.get('a_domicilio') else 'local')
    a_domicilio = modalidad in ('domicilio', 'ambos')
    zona = _texto(d.get('zona'), 80)
    direccion = _texto(d.get('direccion'), 200)
    if a_domicilio and not zona:
        return jsonify({'ok': False, 'campo': 'zona', 'error': 'Escribe la zona donde atiendes (ej. Aruba, Medellín).'}), 400
    if modalidad == 'ambos' and not direccion:
        return jsonify({'ok': False, 'campo': 'direccion', 'error': 'Escribe la dirección del local.'}), 400
    dom_nuevo = None
    if a_domicilio:
        dom_in = d.get('domicilio') if isinstance(d.get('domicilio'), dict) else {}
        tarifas = []
        for t in dom_in.get('tarifas') or []:
            hasta, recargo = domicilio._numero((t or {}).get('hasta_km')), domicilio._numero((t or {}).get('recargo'), 0)
            if hasta is None and not recargo:
                continue
            if not hasta or hasta <= 0 or hasta > 200 or recargo is None or recargo < 0:
                return jsonify({'ok': False, 'campo': 'tarifas', 'error': 'Revisa los rangos de recargo: kilómetros mayores que 0 y valores positivos.'}), 400
            tarifas.append({'hasta_km': round(hasta, 1), 'recargo': round(recargo, 2)})
        tarifas.sort(key=lambda t: t['hasta_km'])
        if len({t['hasta_km'] for t in tarifas}) != len(tarifas):
            return jsonify({'ok': False, 'campo': 'tarifas', 'error': 'Hay dos rangos con los mismos kilómetros.'}), 400
        max_km = domicilio._numero(dom_in.get('max_km'))
        margen = domicilio._numero(dom_in.get('margen_min'), domicilio.MARGEN_DEFECTO)
        base_in = dom_in.get('base') if isinstance(dom_in.get('base'), dict) else {}
        base_dir = _texto(base_in.get('direccion'), 200)
        base_lat, base_lng = domicilio._numero(base_in.get('lat')), domicilio._numero(base_in.get('lng'))
        if base_dir and (base_lat is None or base_lng is None) and domicilio.hay_google():
            ubicada = domicilio.buscar_direccion(base_dir, region=_region(negocio_id))
            if not ubicada:
                return jsonify({'ok': False, 'campo': 'base_direccion', 'error': 'No encontramos la dirección de salida en el mapa. Revísala o agrega la ciudad.'}), 400
            base_lat, base_lng = ubicada['lat'], ubicada['lng']
        dom_nuevo = {
            'base': {'direccion': base_dir, 'lat': base_lat, 'lng': base_lng} if base_dir and base_lat is not None else {},
            'tarifas': tarifas,
            'max_km': round(max_km, 1) if max_km and max_km > 0 else None,
            'margen_min': int(max(0, min(margen or 0, 120))),
        }
    redes = {}
    for k in REDES:
        valor = _texto(d.get(k), 200)
        if k in ('instagram', 'tiktok') and valor and not valor.startswith('http'):
            valor = valor.lstrip('@')
        redes[k] = valor or None
    politicas = {k: _texto((d.get('politicas') or {}).get(k), 300) for k in POLITICAS}

    # Traducciones: {original: {idioma: traducción}} -> {idioma: {original: traducción}}, solo de los idiomas activos
    traducciones = {}
    for original, por_idioma in (d.get('traducciones') or {}).items():
        original = str(original).strip()[:600]
        if not original or not isinstance(por_idioma, dict):
            continue
        for idioma, texto in por_idioma.items():
            idioma = i18n.normalizar(idioma)
            texto = _texto(texto, 600)
            if idioma and idioma != 'es' and idioma in idiomas and texto:
                traducciones.setdefault(idioma, {})[original] = texto

    conn = db.get_db_connection()
    try:
        cur = conn.cursor(cursor_factory=RealDictCursor)
        _asegurar_columnas(cur)
        cur.execute("SELECT nombre FROM negocios WHERE regexp_replace(COALESCE(telefono_whatsapp, ''), '\\D', '', 'g') = %s AND id <> %s", (whatsapp, negocio_id))
        otro = cur.fetchone()
        if otro:
            conn.rollback()
            return jsonify({'ok': False, 'campo': 'whatsapp', 'error': f'Ese WhatsApp ya lo usa otro negocio ("{otro["nombre"]}").'}), 400
        cur.execute('SELECT configuracion FROM negocios WHERE id = %s FOR UPDATE', (negocio_id,))
        fila = cur.fetchone()
        config = _config(fila['configuracion'] if fila else '{}')
        config.update({
            'tipo_texto': _texto(d.get('tipo_texto'), 60), 'idiomas': idiomas, 'a_domicilio': a_domicilio, 'zona': zona,
            'atiende_local': modalidad in ('local', 'ambos'),
            'politicas': {k: v for k, v in politicas.items() if v}, 'saludo_asistente': _texto(d.get('saludo_asistente'), 400),
            'traducciones': traducciones,
        })
        if dom_nuevo is not None:
            config['domicilio'] = dom_nuevo
        if politicas.get('cancelacion'):
            config['politica_cancelacion'] = politicas['cancelacion']      # el panel antiguo y el chat la leen así
        if color and color != publico.ACENTO_DEFECTO:
            config['color_acento'] = color
        else:
            config.pop('color_acento', None)
        descripcion = _texto(d.get('descripcion'), 600)
        config['descripcion'] = descripcion
        cur.execute(f'''UPDATE negocios SET nombre = %s, descripcion = %s, telefono_whatsapp = %s, direccion = %s,
                        configuracion = %s, {', '.join(f'{k} = %s' for k in REDES)} WHERE id = %s''',
                    (nombre, descripcion, whatsapp, direccion, json.dumps(config, ensure_ascii=False))
                    + tuple(redes[k] for k in REDES) + (negocio_id,))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    session['negocio_nombre'] = nombre
    if modalidad != 'domicilio' and direccion and domicilio.hay_google():
        _ubicar_local(negocio_id, direccion)
    return jsonify({'ok': True, 'base': (dom_nuevo or {}).get('base') or None})


def _region(negocio_id):
    return (localizacion.configuracion_pais(negocio_id).get('codigo') or 'CO').lower()


def _ubicar_local(negocio_id, direccion):
    """Coordenadas del local (para calcular trayectos entre el local y los domicilios). Solo si la dirección cambió."""
    conn = db.get_db_connection()
    try:
        cur = conn.cursor(cursor_factory=RealDictCursor)
        cur.execute('SELECT configuracion FROM negocios WHERE id = %s', (negocio_id,))
        config = _config((cur.fetchone() or {}).get('configuracion'))
        if config.get('direccion_ubicada') == direccion:
            return
        lugar = domicilio.buscar_direccion(direccion, region=_region(negocio_id))
        if not lugar:
            return
        config['direccion_ubicada'] = direccion
        cur.execute('UPDATE negocios SET latitud = %s, longitud = %s, configuracion = %s WHERE id = %s',
                    (lugar['lat'], lugar['lng'], json.dumps(config, ensure_ascii=False), negocio_id))
        conn.commit()
    except Exception as e:
        conn.rollback()
        print(f'⚠️ No se pudo ubicar el local {negocio_id}: {e}')
    finally:
        conn.close()


@bp.route('/negocio/perfil/ubicar', methods=['POST'])
def ubicar():
    """Busca en Google Maps la dirección de salida que escribe el dueño, para confirmarla antes de guardar."""
    negocio_id = _negocio_del_panel()
    token = request.headers.get('X-CSRF-Token', '')
    if not token or not secrets.compare_digest(session.get('csrf_token', ''), token):
        return jsonify({'ok': False, 'error': 'Error de seguridad. Recarga la página.'}), 400
    if not domicilio.hay_google():
        return jsonify({'ok': False, 'error': 'Google Maps no está configurado todavía.'}), 400
    texto = _texto((request.get_json(silent=True) or {}).get('texto'), 200)
    lugar = domicilio.buscar_direccion(texto, region=_region(negocio_id))
    if not lugar:
        return jsonify({'ok': False, 'error': 'No encontramos esa dirección. Agrega el barrio y la ciudad.'}), 404
    return jsonify({'ok': True, **lugar})
