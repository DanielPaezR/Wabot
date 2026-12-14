"""Servicio a domicilio: distancias y tiempos en moto (Google Maps), recargo por distancia y caché de rutas.

Configuración del negocio (``negocios.configuracion``):

    "a_domicilio": true,            # atiende a domicilio
    "atiende_local": false,         # también atiende en su local (si ambos son true, el cliente elige)
    "zona": "Medellín",
    "domicilio": {
        "base": {"direccion": "...", "lat": 6.24, "lng": -75.58},   # de dónde sale (su casa)
        "tarifas": [{"hasta_km": 3, "recargo": 5000}, {"hasta_km": 6, "recargo": 8000}],
        "max_km": 12,               # más lejos no atiende (null = sin límite)
        "margen_min": 10            # minutos extra entre citas (parquear, montar, etc.)
    }

Con ``GOOGLE_MAPS_API_KEY`` se usan Places API (New) para autocompletar y ubicar direcciones, y Routes API
(computeRouteMatrix, ``TWO_WHEELER``) para distancia y tiempo en moto. Los resultados se guardan en la tabla
``rutas_cache`` (30 días) para no pagar dos veces la misma consulta. Sin clave, o si Google falla, se estima
con la distancia en línea recta (×1,35) y una velocidad promedio de moto en ciudad.
"""
import math
import os
import re
import threading
from datetime import datetime, timedelta

import requests

import database as db

TIMEOUT = 6
CACHE_DIAS = 30
FACTOR_VIAS = 1.35          # la distancia por calles es ~35 % mayor que en línea recta
VELOCIDAD_MOTO_KMH = 24     # promedio urbano (Medellín) para la estimación sin Google
MINUTOS_FIJOS = 3           # arrancar, parquear
MARGEN_DEFECTO = 10

_tabla_lista = False
_lock = threading.Lock()


# =============================================================================
# Configuración
# =============================================================================

def _numero(valor, defecto=None):
    try:
        return float(valor)
    except (TypeError, ValueError):
        return defecto


def config_domicilio(config):
    """Configuración normalizada: {'activo', 'local', 'base', 'tarifas', 'max_km', 'margen', 'zona'}."""
    config = config if isinstance(config, dict) else {}
    d = config.get('domicilio') if isinstance(config.get('domicilio'), dict) else {}
    activo = bool(config.get('a_domicilio'))
    local = config.get('atiende_local')
    local = (not activo) if local is None else bool(local)
    base = d.get('base') if isinstance(d.get('base'), dict) else {}
    lat, lng = _numero(base.get('lat')), _numero(base.get('lng'))
    tarifas = []
    for t in d.get('tarifas') or []:
        hasta, recargo = _numero((t or {}).get('hasta_km')), _numero((t or {}).get('recargo'), 0)
        if hasta and hasta > 0:
            tarifas.append({'hasta_km': hasta, 'recargo': max(recargo or 0, 0)})
    tarifas.sort(key=lambda t: t['hasta_km'])
    margen = int(_numero(d.get('margen_min'), MARGEN_DEFECTO) or 0)
    return {
        'activo': activo,
        'local': local or not activo,
        'base': {'direccion': (base.get('direccion') or '').strip(), 'lat': lat, 'lng': lng} if lat is not None and lng is not None else None,
        'tarifas': tarifas,
        'max_km': _numero(d.get('max_km')),
        'margen': max(0, min(margen, 120)),
        'zona': (config.get('zona') or '').strip(),
    }


def recargo_para(cfg, km):
    """Recargo según los rangos de distancia. None si queda fuera de la zona (más lejos que max_km o que el último rango)."""
    if km is None:
        return cfg['tarifas'][0]['recargo'] if cfg['tarifas'] else 0
    if cfg['max_km'] and km > cfg['max_km'] + 1e-9:
        return None
    for t in cfg['tarifas']:
        if km <= t['hasta_km'] + 1e-9:
            return t['recargo']
    if cfg['tarifas']:
        return None if not cfg['max_km'] else cfg['tarifas'][-1]['recargo']
    return 0


# =============================================================================
# Google Maps
# =============================================================================

def clave():
    return (os.getenv('GOOGLE_MAPS_API_KEY') or '').strip()


def hay_google():
    return bool(clave())


def _bias(base, radio_m=30000):
    if not base:
        return None
    return {'circle': {'center': {'latitude': base['lat'], 'longitude': base['lng']}, 'radius': float(radio_m)}}


def autocompletar(texto, base=None, sesion=None, region='co'):
    """Sugerencias de direcciones (Places API New). [] sin clave o si Google falla."""
    texto = (texto or '').strip()
    if len(texto) < 3 or not hay_google():
        return []
    cuerpo = {'input': texto[:200], 'languageCode': 'es', 'includedRegionCodes': [region]}
    if base:
        cuerpo['locationBias'] = _bias(base)
    if sesion:
        cuerpo['sessionToken'] = sesion
    try:
        r = requests.post('https://places.googleapis.com/v1/places:autocomplete', json=cuerpo, timeout=TIMEOUT,
                          headers={'X-Goog-Api-Key': clave()})
        r.raise_for_status()
        resultado = []
        for s in (r.json().get('suggestions') or [])[:6]:
            p = s.get('placePrediction') or {}
            if not p.get('placeId'):
                continue
            f = p.get('structuredFormat') or {}
            resultado.append({'place_id': p['placeId'], 'texto': (p.get('text') or {}).get('text', ''),
                              'principal': (f.get('mainText') or {}).get('text', ''),
                              'secundario': (f.get('secondaryText') or {}).get('text', '')})
        return resultado
    except Exception as e:
        print(f'⚠️ [domicilio] autocompletar falló: {type(e).__name__}: {e}')
        return []


def detalle_lugar(place_id, sesion=None):
    """{'direccion', 'lat', 'lng'} de un lugar sugerido, o None."""
    if not hay_google() or not re.fullmatch(r'[A-Za-z0-9_\-]{10,300}', place_id or ''):
        return None
    params = {'languageCode': 'es'}
    if sesion:
        params['sessionToken'] = sesion
    try:
        r = requests.get(f'https://places.googleapis.com/v1/places/{place_id}', params=params, timeout=TIMEOUT,
                         headers={'X-Goog-Api-Key': clave(), 'X-Goog-FieldMask': 'location,formattedAddress'})
        r.raise_for_status()
        d = r.json()
        loc = d.get('location') or {}
        if 'latitude' not in loc:
            return None
        return {'direccion': d.get('formattedAddress', ''), 'lat': loc['latitude'], 'lng': loc['longitude']}
    except Exception as e:
        print(f'⚠️ [domicilio] detalle de lugar falló: {type(e).__name__}: {e}')
        return None


def buscar_direccion(texto, base=None, region='co'):
    """Ubica una dirección escrita (Places Text Search). {'direccion', 'lat', 'lng'} o None."""
    texto = (texto or '').strip()
    if len(texto) < 4 or not hay_google():
        return None
    cuerpo = {'textQuery': texto[:200], 'languageCode': 'es', 'regionCode': region}
    if base:
        cuerpo['locationBias'] = _bias(base)
    try:
        r = requests.post('https://places.googleapis.com/v1/places:searchText', json=cuerpo, timeout=TIMEOUT,
                          headers={'X-Goog-Api-Key': clave(), 'X-Goog-FieldMask': 'places.location,places.formattedAddress'})
        r.raise_for_status()
        lugares = r.json().get('places') or []
        if not lugares:
            return None
        p = lugares[0]
        return {'direccion': p.get('formattedAddress', ''), 'lat': p['location']['latitude'], 'lng': p['location']['longitude']}
    except Exception as e:
        print(f'⚠️ [domicilio] búsqueda de dirección falló: {type(e).__name__}: {e}')
        return None


# =============================================================================
# Trayectos (con caché)
# =============================================================================

def _punto(p):
    return f"{float(p['lat']):.4f},{float(p['lng']):.4f}"


def _asegurar_tabla():
    global _tabla_lista
    if _tabla_lista:
        return
    with _lock:
        if _tabla_lista:
            return
        conn = db.get_db_connection()
        try:
            cur = conn.cursor()
            cur.execute('''CREATE TABLE IF NOT EXISTS rutas_cache (
                               origen TEXT NOT NULL, destino TEXT NOT NULL, segundos INTEGER NOT NULL, metros INTEGER NOT NULL,
                               creado TIMESTAMP DEFAULT now(), PRIMARY KEY (origen, destino))''')
            conn.commit()
            _tabla_lista = True
        except Exception as e:
            conn.rollback()
            print(f'⚠️ [domicilio] no se pudo crear rutas_cache: {e}')
        finally:
            conn.close()


def _haversine_km(a, b):
    r = 6371.0
    la1, la2 = math.radians(a['lat']), math.radians(b['lat'])
    dla, dlo = la2 - la1, math.radians(b['lng'] - a['lng'])
    h = math.sin(dla / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin(dlo / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def estimar(a, b):
    """Estimación sin Google: distancia por calles ≈ línea recta ×1,35; moto a 24 km/h + 3 min."""
    km = _haversine_km(a, b) * FACTOR_VIAS
    if km < 0.05:
        return {'segundos': 0, 'metros': 0, 'estimado': True}
    return {'segundos': int((km / VELOCIDAD_MOTO_KMH * 60 + MINUTOS_FIJOS) * 60), 'metros': int(km * 1000), 'estimado': True}


def _matriz_google(origenes, destinos):
    cuerpo = {
        'origins': [{'waypoint': {'location': {'latLng': {'latitude': o['lat'], 'longitude': o['lng']}}}} for o in origenes],
        'destinations': [{'waypoint': {'location': {'latLng': {'latitude': d['lat'], 'longitude': d['lng']}}}} for d in destinos],
        'travelMode': 'TWO_WHEELER',
        'routingPreference': 'TRAFFIC_AWARE',
        'languageCode': 'es',
    }
    r = requests.post('https://routes.googleapis.com/distanceMatrix/v2:computeRouteMatrix', json=cuerpo, timeout=TIMEOUT,
                      headers={'X-Goog-Api-Key': clave(),
                               'X-Goog-FieldMask': 'originIndex,destinationIndex,duration,distanceMeters,condition,status'})
    r.raise_for_status()
    datos = r.json()
    if isinstance(datos, dict):          # error o formato inesperado
        datos = datos.get('elements') or []
    resultado = {}
    for e in datos:
        if e.get('condition') != 'ROUTE_EXISTS':
            continue
        segundos = int(str(e.get('duration', '0s')).rstrip('s') or 0)
        resultado[(e.get('originIndex', 0), e.get('destinationIndex', 0))] = {
            'segundos': segundos, 'metros': int(e.get('distanceMeters') or 0), 'estimado': False}
    return resultado


def trayectos(origenes, destinos):
    """{(i, j): {'segundos', 'metros', 'estimado'}} de cada origen a cada destino (puntos {'lat', 'lng'})."""
    resultado, faltan = {}, []
    _asegurar_tabla()
    claves = {}
    for i, o in enumerate(origenes):
        for j, d in enumerate(destinos):
            ko, kd = _punto(o), _punto(d)
            if ko == kd:
                resultado[(i, j)] = {'segundos': 0, 'metros': 0, 'estimado': False}
            else:
                claves[(i, j)] = (ko, kd)
    if not claves:
        return resultado
    # 1) caché
    conn = db.get_db_connection()
    try:
        cur = conn.cursor()
        pares = list(set(claves.values()))
        cur.execute(f'''SELECT origen, destino, segundos, metros FROM rutas_cache
                        WHERE (origen, destino) IN (SELECT * FROM unnest(%s::text[], %s::text[]))
                          AND creado > now() - interval '{int(CACHE_DIAS)} days' ''',
                    ([p[0] for p in pares], [p[1] for p in pares]))
        en_cache = {}
        for f in cur.fetchall():
            fila = dict(f) if hasattr(f, 'keys') else {'origen': f[0], 'destino': f[1], 'segundos': f[2], 'metros': f[3]}
            en_cache[(fila['origen'], fila['destino'])] = {'segundos': fila['segundos'], 'metros': fila['metros'], 'estimado': False}
    except Exception as e:
        conn.rollback()
        print(f'⚠️ [domicilio] no se pudo leer rutas_cache: {e}')
        en_cache = {}
    finally:
        conn.close()
    for par, (ko, kd) in claves.items():
        if (ko, kd) in en_cache:
            resultado[par] = en_cache[(ko, kd)]
        else:
            faltan.append(par)
    if not faltan:
        return resultado
    # 2) Google (solo lo que falta) y se guarda en caché
    if hay_google():
        try:
            filas = sorted({i for i, _ in faltan})
            cols = sorted({j for _, j in faltan})
            google = _matriz_google([origenes[i] for i in filas], [destinos[j] for j in cols])
            nuevos = []
            for (a, b), valor in google.items():
                par = (filas[a], cols[b])
                if par in claves and par not in resultado:
                    resultado[par] = valor
                    nuevos.append((claves[par][0], claves[par][1], valor['segundos'], valor['metros']))
            if nuevos:
                conn = db.get_db_connection()
                try:
                    cur = conn.cursor()
                    for n in nuevos:
                        cur.execute('''INSERT INTO rutas_cache (origen, destino, segundos, metros, creado) VALUES (%s, %s, %s, %s, now())
                                       ON CONFLICT (origen, destino) DO UPDATE SET segundos = EXCLUDED.segundos,
                                       metros = EXCLUDED.metros, creado = now()''', n)
                    conn.commit()
                except Exception as e:
                    conn.rollback()
                    print(f'⚠️ [domicilio] no se pudo guardar en rutas_cache: {e}')
                finally:
                    conn.close()
        except Exception as e:
            print(f'⚠️ [domicilio] Routes API falló, se estima: {type(e).__name__}: {e}')
    # 3) estimación para lo que siga faltando
    for par in faltan:
        if par not in resultado:
            resultado[par] = estimar(origenes[par[0]], destinos[par[1]])
    return resultado


def cotizar(cfg, destino):
    """Distancia y recargo desde la casa base hasta el cliente.
    {'km', 'minutos', 'recargo' (None = fuera de zona), 'estimado'}."""
    if not cfg['base'] or not destino:
        recargo = cfg['tarifas'][0]['recargo'] if cfg['tarifas'] else 0
        return {'km': None, 'minutos': None, 'recargo': recargo, 'estimado': True}
    t = trayectos([cfg['base']], [destino])[(0, 0)]
    km = round(t['metros'] / 1000.0, 1)
    return {'km': km, 'minutos': int(round(t['segundos'] / 60.0)), 'recargo': recargo_para(cfg, km), 'estimado': t['estimado']}


# =============================================================================
# Horas libres teniendo en cuenta el desplazamiento
# =============================================================================

TRASLADO_SIN_UBICACION = 20   # minutos que se reservan entre citas cuando no se conoce la ubicación exacta


def filtrar_por_desplazamiento(libres, duracion, citas_dia, destino, margen_min):
    """De las horas libres ('HH:MM'), deja solo las que permiten llegar desde la cita anterior y llegar a tiempo a
    la siguiente (en moto, más el margen). ``citas_dia``: [{'inicio', 'fin' (minutos), 'lugar' ({'lat','lng'} o None)}].

    * Con ``destino`` (coordenadas del nuevo lugar): se usa el tiempo real en moto desde/hacia cada cita con ubicación.
    * Sin ``destino`` (no hay Google y la dirección es solo texto): se reservan TRASLADO_SIN_UBICACION minutos + margen
      entre la nueva cita y sus vecinas, para no dejar citas pegadas en lugares distintos."""
    import disponibilidad
    if not libres or not citas_dia:
        return libres
    if not destino:
        fijo = TRASLADO_SIN_UBICACION + margen_min
        resultado = []
        for hora in libres:
            ini = disponibilidad.a_minutos(hora)
            fin = ini + duracion
            ok = all(not (c['fin'] <= ini < c['fin'] + fijo) for c in citas_dia) and \
                all(not (c['inicio'] - max(fijo, (c.get('traslado') or 0) + margen_min) < fin <= c['inicio']) for c in citas_dia)
            if ok:
                resultado.append(hora)
        return resultado
    con_lugar = [c for c in citas_dia if c.get('lugar')]
    lugares = []
    for c in con_lugar:
        if _punto(c['lugar']) not in [_punto(x) for x in lugares]:
            lugares.append(c['lugar'])
    idx = {_punto(l): n for n, l in enumerate(lugares)}
    hacia = trayectos(lugares, [destino]) if lugares else {}     # de cada cita existente al nuevo lugar
    desde = trayectos([destino], lugares) if lugares else {}     # del nuevo lugar a cada cita existente

    def gap(minutos):
        return math.ceil(minutos) + margen_min if minutos > 0 else 0

    resultado = []
    for hora in libres:
        ini = disponibilidad.a_minutos(hora)
        fin = ini + duracion
        anterior = max((c for c in citas_dia if c['fin'] <= ini), key=lambda c: c['fin'], default=None)
        siguiente = min((c for c in citas_dia if c['inicio'] >= fin), key=lambda c: c['inicio'], default=None)
        ok = True
        if anterior:
            # cita sin ubicación conocida (dirección solo en texto): tiempo fijo
            viaje = (hacia[(idx[_punto(anterior['lugar'])], 0)]['segundos'] / 60.0 if anterior.get('lugar')
                     else TRASLADO_SIN_UBICACION)
            ok = ini >= anterior['fin'] + gap(viaje)
        if ok and siguiente:
            viaje = (desde[(0, idx[_punto(siguiente['lugar'])])]['segundos'] / 60.0 if siguiente.get('lugar')
                     else TRASLADO_SIN_UBICACION)
            if siguiente.get('traslado'):
                viaje = max(viaje, siguiente['traslado'])     # ella dijo que necesita más tiempo para llegar ahí
            ok = fin + gap(viaje) <= siguiente['inicio']
        if ok:
            resultado.append(hora)
    return resultado


# =============================================================================
# Ruta del día (agenda de la profesional)
# =============================================================================

def ruta_del_dia(citas, base, local, margen_min):
    """Trayectos encadenados de una profesional en un día: de su casa a la primera cita, de cada cita a la siguiente
    (sin volver a casa) y, al final, de la última a casa.

    ``citas``: en orden, cada una {'id', 'inicio', 'fin' (minutos), 'lugar' ({'lat','lng'} o None), 'traslado' (int o None),
    'es_local' (bool)}. ``base``: la casa ({'lat','lng'}) o None. ``local``: el punto del local o None.
    Devuelve ({id_cita: trayecto}, regreso) donde trayecto = {'desde', 'min', 'min_google', 'km', 'editado', 'estimado',
    'salir_min', 'holgura'} y regreso = {'min', 'km', 'estimado'} o None."""
    puntos = []
    for c in citas:
        if c.get('lugar'):
            puntos.append(c['lugar'])
    if base:
        puntos.append(base)
    unicos = []
    for pt in puntos:
        if _punto(pt) not in [_punto(u) for u in unicos]:
            unicos.append(pt)
    idx = {_punto(u): n for n, u in enumerate(unicos)}
    matriz = trayectos(unicos, unicos) if len(unicos) > 1 else {}

    def entre(a, b):
        if not a or not b:
            return None
        if _punto(a) == _punto(b):
            return {'segundos': 0, 'metros': 0, 'estimado': False}
        return matriz.get((idx[_punto(a)], idx[_punto(b)]))

    resultado = {}
    anterior = None
    for c in citas:
        if anterior is None:
            origen, desde = base, 'casa'
        else:
            origen, desde = anterior.get('lugar'), ('local' if anterior.get('es_local') else 'cita')
        viaje = entre(origen, c.get('lugar'))
        mismo_sitio = viaje is not None and viaje['segundos'] == 0
        if mismo_sitio and not c.get('traslado'):
            anterior = c
            continue
        sin_datos = (anterior is None and origen is None) or (c.get('es_local') and not c.get('lugar'))
        if viaje is None and sin_datos and not c.get('traslado'):
            anterior = c      # nada con qué calcular (p. ej. primera cita sin casa registrada)
            continue
        if viaje is not None:
            min_google = int(math.ceil(viaje['segundos'] / 60.0))
            km = round(viaje['metros'] / 1000.0, 1)
            estimado = bool(viaje.get('estimado'))
        else:
            min_google, km, estimado = TRASLADO_SIN_UBICACION, None, True
        usado = int(c['traslado']) if c.get('traslado') else min_google
        t = {'desde': desde, 'min': usado, 'min_google': min_google, 'km': km, 'editado': bool(c.get('traslado')),
             'estimado': estimado and not c.get('traslado'), 'salir_min': c['inicio'] - usado - margen_min, 'holgura': None}
        if anterior is not None:
            t['holgura'] = c['inicio'] - anterior['fin'] - usado - margen_min
        resultado[c['id']] = t
        anterior = c
    regreso = None
    if citas and base:
        ultimo = citas[-1]
        viaje = entre(ultimo.get('lugar'), base)
        if viaje and viaje['segundos'] > 0:
            regreso = {'min': int(math.ceil(viaje['segundos'] / 60.0)), 'km': round(viaje['metros'] / 1000.0, 1),
                       'estimado': bool(viaje.get('estimado')), 'desde_min': ultimo['fin']}
    return resultado, regreso
