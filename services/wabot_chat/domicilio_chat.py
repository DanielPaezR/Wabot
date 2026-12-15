"""Servicio a domicilio en el chat (WhatsApp y chat web).

Si el negocio atiende a domicilio, el bot pregunta dónde quiere el servicio el cliente (solo si el negocio también
tiene local), le pide la dirección, la ubica con Google (si hay clave) para cobrar el recargo por distancia y ofrece
solo las horas a las que se alcanza a llegar desde la cita anterior. Al confirmar, la cita queda con su dirección,
como las que llegan desde la página de reservas.
"""
import re
import unicodedata

import database as db
import domicilio
import localizacion
import publico

MIN_DIRECCION = 6


def negocio(negocio_id):
    try:
        return publico.negocio_por_id(negocio_id)
    except Exception as e:
        print(f'⚠️ [domicilio-chat] no se pudo leer el negocio {negocio_id}: {type(e).__name__}: {e}')
        return None


def va_a_domicilio(neg):
    return bool(neg and neg.get('a_domicilio'))


def modalidad_fija(neg):
    """'domicilio' o 'local' si el negocio solo hace una cosa; None si hace ambas (hay que preguntar)."""
    if not va_a_domicilio(neg):
        return 'local'
    return None if neg.get('modalidad') == 'ambos' else neg.get('modalidad')


def _plano(texto):
    texto = unicodedata.normalize('NFKD', str(texto or '').lower())
    return ''.join(c for c in texto if not unicodedata.combining(c)).strip()


def elegir(texto):
    """Respuesta del cliente a «¿en el local o a domicilio?» → 'local', 'domicilio' o None."""
    t = _plano(texto)
    if t in ('1', '1.') or re.search(r'\b(local|tienda|negocio|sede|establecimiento|alla|voy yo)\b', t):
        return 'local'
    if t in ('2', '2.') or re.search(r'\b(domicilio|casa|apartamento|apto|oficina|vengan|venga|vienen|hotel)\b', t):
        return 'domicilio'
    return None


def precio(neg_id, valor):
    return publico.formatear_precio(valor, publico.moneda_negocio(neg_id))


def pregunta_lugar(neg):
    direccion = (neg.get('direccion') or '').strip()
    zona = (neg.get('zona') or (neg.get('dom') or {}).get('zona') or '').strip()
    return ('📍 *¿Dónde quieres tu servicio?*\n\n'
            f"1. 🏠 En el local{(' — ' + direccion) if direccion else ''}\n"
            f"2. 🛵 A domicilio{(' — vamos hasta donde estés (' + zona + ')') if zona else ' — vamos hasta donde estés'}\n\n"
            'Responde *1* o *2*.')


def opciones_lugar():
    return [{'value': '1', 'text': '🏠 En el local'}, {'value': '2', 'text': '🛵 A domicilio'}]


def pregunta_direccion(neg, aviso=''):
    zona = (neg.get('zona') or (neg.get('dom') or {}).get('zona') or '').strip()
    partes = [aviso] if aviso else []
    partes.append('🛵 *¿A qué dirección vamos?*')
    partes.append('Escríbela completa, con barrio y, si aplica, unidad, torre y apartamento.\n'
                  'Ejemplo: _Calle 10 # 43-12, El Poblado, apto 301_')
    if zona:
        partes.append(f'Hacemos domicilios en {zona}.')
    if neg.get('modalidad') == 'ambos':
        partes.append('Si prefieres ir al local, responde *1*.')
    return '\n\n'.join(partes)


def _limpiar(texto):
    return re.sub(r'\s+', ' ', str(texto or '')).strip()[:200]


def resolver_direccion(neg, texto):
    """Ubica la dirección y cotiza el recargo.

    Devuelve ``(datos, error)``: ``datos`` = {'modalidad': 'domicilio', 'direccion', 'lat', 'lng', 'recargo',
    'distancia_km', 'ubicada'}; ``error`` = texto para el cliente si la dirección no sirve (muy corta o fuera de zona)."""
    direccion = _limpiar(texto)
    if len(direccion) < MIN_DIRECCION or not re.search(r'[a-zA-ZáéíóúñÁÉÍÓÚÑ]', direccion):
        return None, '❌ Esa dirección está incompleta.'
    dom = neg.get('dom') or {}
    lugar = None
    if dom.get('activo') and domicilio.hay_google():
        region = (localizacion.configuracion_pais(neg['id']).get('codigo') or 'CO').lower()
        lugar = domicilio.buscar_direccion(direccion, dom.get('base'), region)
    if lugar:
        cot = domicilio.cotizar(dom, lugar)
        if cot['recargo'] is None:
            km = f" ({str(cot['km']).replace('.', ',')} km)" if cot.get('km') is not None else ''
            return None, f'😕 Esa dirección{km} queda fuera de la zona donde hacemos domicilios.'
        recargo, km = cot['recargo'] or 0, cot['km']
    else:
        recargo = (domicilio.recargo_para(dom, None) or 0) if dom else 0
        km = None
    return {'modalidad': 'domicilio', 'direccion': direccion,
            'lat': lugar['lat'] if lugar else None, 'lng': lugar['lng'] if lugar else None,
            'recargo': recargo, 'distancia_km': km, 'ubicada': (lugar or {}).get('direccion', '')}, None


def confirmacion_direccion(neg, datos):
    lineas = [f"📍 Perfecto, vamos a: *{datos['direccion']}*"]
    if datos.get('ubicada') and _plano(datos['ubicada'])[:12] != _plano(datos['direccion'])[:12]:
        lineas.append(f"(En el mapa: {datos['ubicada']})")
    if datos.get('recargo'):
        lineas.append(f"🛵 Recargo por domicilio: {precio(neg['id'], datos['recargo'])}")
    return '\n'.join(lineas)


def filtrar_horas(neg, profesional_id, fecha, duracion, libres, datos):
    """Quita las horas (en 'HH:MM') a las que no se alcanza a llegar desde/hacia las otras citas del día."""
    if not va_a_domicilio(neg) or not libres:
        return libres
    datos = datos or {}
    modalidad = datos.get('modalidad') or modalidad_fija(neg) or 'local'
    if modalidad == 'domicilio':
        destino = {'lat': datos['lat'], 'lng': datos['lng']} if datos.get('lat') is not None else None
    else:
        destino = neg.get('punto_local')
    try:
        return domicilio.filtrar_por_desplazamiento(libres, int(duracion or 30), publico._citas_con_lugar(neg, profesional_id, fecha),
                                                    destino, neg['dom']['margen'])
    except Exception as e:
        print(f'⚠️ [domicilio-chat] no se pudo filtrar por desplazamiento: {type(e).__name__}: {e}')
        return libres


def lineas_resumen(neg, datos):
    """Líneas para el resumen y la confirmación de la cita."""
    if not va_a_domicilio(neg) or not datos:
        return ''
    if datos.get('modalidad') == 'domicilio':
        txt = f"\n🛵 *A domicilio:* {datos['direccion']}"
        if datos.get('recargo'):
            txt += f"\n💵 *Recargo por domicilio:* {precio(neg['id'], datos['recargo'])}"
        return txt
    if neg.get('modalidad') == 'ambos':
        return f"\n🏠 *En el local*{(': ' + neg['direccion']) if neg.get('direccion') else ''}"
    return ''


def insertar_antes_del_cierre(texto, extra):
    """Mete ``extra`` antes del último párrafo («Selecciona una opción», «¡Te esperamos!»…)."""
    if not extra:
        return texto
    i = texto.rfind('\n\n')
    return texto[:i] + extra + texto[i:] if i > 0 else texto + extra


def guardar_en_cita(cita_id, neg, datos):
    if not cita_id or not va_a_domicilio(neg):
        return
    datos = datos or {}
    modalidad = datos.get('modalidad') or modalidad_fija(neg) or 'local'
    conn = db.get_db_connection()
    try:
        cur = conn.cursor()
        if modalidad == 'domicilio' and datos.get('direccion'):
            cur.execute('''UPDATE citas SET direccion_cliente = %s, modalidad = 'domicilio', lat_cliente = %s, lng_cliente = %s,
                           recargo_domicilio = %s, distancia_km = %s WHERE id = %s''',
                        (datos['direccion'], datos.get('lat'), datos.get('lng'), datos.get('recargo') or None,
                         datos.get('distancia_km'), cita_id))
        else:
            cur.execute("UPDATE citas SET modalidad = 'local' WHERE id = %s", (cita_id,))
        conn.commit()
    except Exception as e:
        conn.rollback()
        print(f'⚠️ [domicilio-chat] no se pudo guardar el lugar de la cita {cita_id}: {type(e).__name__}: {e}')
    finally:
        conn.close()
