"""Métricas de uso para el panel del súper admin.

Además de lo que ya guarda la app (citas, clientes, conversaciones, errores), se registra:
* ``citas.origen``: de dónde salió la cita ('web' = reserva en línea, 'agenda' = la creó el equipo; vacío = chat u otras).
* ``visitas_perfil``: visitas diarias al perfil público de cada negocio (sin robots ni el propio equipo).
* ``usuarios.ultima_actividad``: la última vez que alguien del equipo usó la app (como mucho una escritura cada 5 min).
"""
import re
import time
from datetime import date, timedelta

from flask import request, session
from psycopg2.extras import RealDictCursor

import database as db

_lista = False
_ROBOTS = re.compile(r'bot|crawl|spider|slurp|facebookexternalhit|whatsapp|preview|curl|python-requests|headless|lighthouse', re.I)
CADA_SEG_ACTIVIDAD = 300


def asegurar():
    global _lista
    if _lista or not db.is_postgresql():
        return
    conn = db.get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute('ALTER TABLE citas ADD COLUMN IF NOT EXISTS origen TEXT')
        cur.execute('ALTER TABLE usuarios ADD COLUMN IF NOT EXISTS ultima_actividad TIMESTAMP')
        cur.execute('''CREATE TABLE IF NOT EXISTS visitas_perfil (
                           negocio_id INTEGER NOT NULL, fecha DATE NOT NULL, visitas INTEGER NOT NULL DEFAULT 0,
                           PRIMARY KEY (negocio_id, fecha))''')
        conn.commit()
        _lista = True
    except Exception as e:
        conn.rollback()
        print(f'⚠️ [métricas] no se pudieron preparar las tablas: {e}')
    finally:
        conn.close()


def _ejecutar(sql, params):
    asegurar()
    conn = db.get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute(sql, params)
        conn.commit()
    except Exception as e:
        conn.rollback()
        print(f'⚠️ [métricas] {e}')
    finally:
        conn.close()


# =============================================================================
# Registro
# =============================================================================

def registrar_visita(negocio_id, hoy=None):
    """Una visita al perfil público. No cuenta robots ni a la gente del propio negocio."""
    if _ROBOTS.search(request.headers.get('User-Agent', '') or '') or request.method != 'GET':
        return
    if session.get('negocio_id') == negocio_id or session.get('usuario_rol') == 'superadmin':
        return
    _ejecutar('''INSERT INTO visitas_perfil (negocio_id, fecha, visitas) VALUES (%s, %s, 1)
                 ON CONFLICT (negocio_id, fecha) DO UPDATE SET visitas = visitas_perfil.visitas + 1''',
              (negocio_id, hoy or date.today()))


def marcar_origen(cita_id, origen):
    if cita_id:
        _ejecutar('UPDATE citas SET origen = %s WHERE id = %s', (origen, cita_id))


def registrar_actividad():
    """Llamado en cada solicitud: anota que el usuario está usando la app (máx. una vez cada 5 minutos)."""
    uid = session.get('usuario_id')
    if not uid or request.endpoint in (None, 'static'):
        return
    ahora = int(time.time())
    if ahora - int(session.get('_actividad') or 0) < CADA_SEG_ACTIVIDAD:
        return
    session['_actividad'] = ahora
    _ejecutar('UPDATE usuarios SET ultima_actividad = now() WHERE id = %s', (uid,))


# =============================================================================
# Lectura
# =============================================================================

ORIGENES = [('web', 'Reserva en línea'), ('agenda', 'Agenda del equipo'), ('otro', 'Chat y otros')]


def _var(actual, anterior):
    if not anterior:
        return None
    return round((actual - anterior) * 100.0 / anterior)


def resumen(dias=30, hoy=None):
    """Todo lo que muestra el panel: totales del periodo, citas por día y el estado de uso de cada negocio."""
    asegurar()
    hoy = hoy or date.today()
    desde = hoy - timedelta(days=dias - 1)
    antes = desde - timedelta(days=dias)
    conn = db.get_db_connection()
    try:
        cur = conn.cursor(cursor_factory=RealDictCursor)

        def uno(sql, params=()):
            cur.execute(sql, params)
            fila = cur.fetchone()
            return list(fila.values())[0] if fila else None

        def todos(sql, params=()):
            cur.execute(sql, params)
            return cur.fetchall()

        # ── por negocio ──
        negocios = todos('''
            SELECT n.id, n.nombre, n.slug, n.tipo_negocio, n.activo, n.fecha_creacion,
                   (SELECT count(*) FROM profesionales p WHERE p.negocio_id = n.id AND COALESCE(p.activo, TRUE)) AS pros,
                   (SELECT count(*) FROM servicios s WHERE s.negocio_id = n.id AND COALESCE(s.activo, TRUE)) AS servicios,
                   (SELECT count(*) FROM configuracion_horarios h WHERE h.negocio_id = n.id AND h.activo) AS dias_abiertos,
                   (SELECT max(c.created_at) FROM citas c WHERE c.negocio_id = n.id AND c.estado <> 'bloqueado') AS ultima_cita,
                   (SELECT max(GREATEST(COALESCE(u.ultima_actividad, u.ultimo_login), COALESCE(u.ultimo_login, u.ultima_actividad)))
                      FROM usuarios u WHERE u.negocio_id = n.id) AS ultimo_acceso,
                   (SELECT count(*) FROM citas c WHERE c.negocio_id = n.id AND c.estado <> 'bloqueado'
                      AND c.created_at::date BETWEEN %(desde)s AND %(hoy)s) AS citas,
                   (SELECT count(*) FROM citas c WHERE c.negocio_id = n.id AND c.estado <> 'bloqueado' AND c.origen = 'web'
                      AND c.created_at::date BETWEEN %(desde)s AND %(hoy)s) AS citas_web,
                   (SELECT count(*) FROM citas c WHERE c.negocio_id = n.id AND c.estado = 'completado'
                      AND c.fecha BETWEEN %(desde_txt)s AND %(hoy_txt)s) AS atendidas,
                   (SELECT count(*) FROM citas c WHERE c.negocio_id = n.id AND c.estado IN ('confirmado', 'confirmada', 'pendiente')
                      AND c.fecha >= %(hoy_txt)s) AS proximas,
                   (SELECT COALESCE(sum(v.visitas), 0) FROM visitas_perfil v WHERE v.negocio_id = n.id
                      AND v.fecha BETWEEN %(desde)s AND %(hoy)s) AS visitas,
                   (SELECT count(*) FROM conversaciones_whatsapp w WHERE w.negocio_id = n.id
                      AND w.created_at::date BETWEEN %(desde)s AND %(hoy)s) AS mensajes
            FROM negocios n
            ORDER BY n.nombre''', {'desde': desde, 'hoy': hoy, 'desde_txt': desde.isoformat(), 'hoy_txt': hoy.isoformat()})

        # ── citas por día y origen ──
        por_dia = todos('''SELECT created_at::date AS dia, COALESCE(NULLIF(origen, ''), 'otro') AS origen, count(*) AS n
                           FROM citas WHERE estado <> 'bloqueado' AND created_at::date BETWEEN %s AND %s
                           GROUP BY 1, 2''', (desde, hoy))

        # ── totales del periodo y del anterior ──
        def periodo(a, b):
            return {
                'citas': uno("SELECT count(*) FROM citas WHERE estado <> 'bloqueado' AND created_at::date BETWEEN %s AND %s", (a, b)),
                'web': uno("SELECT count(*) FROM citas WHERE estado <> 'bloqueado' AND origen = 'web' AND created_at::date BETWEEN %s AND %s", (a, b)),
                'atendidas': uno("SELECT count(*) FROM citas WHERE estado = 'completado' AND fecha BETWEEN %s AND %s", (a.isoformat(), b.isoformat())),
                'canceladas': uno("SELECT count(*) FROM citas WHERE estado IN ('cancelado', 'cancelada') AND fecha BETWEEN %s AND %s", (a.isoformat(), b.isoformat())),
                'clientes': uno("""SELECT count(DISTINCT negocio_id::text || cliente_telefono) FROM citas
                                   WHERE estado <> 'bloqueado' AND COALESCE(cliente_telefono, '') <> ''
                                     AND created_at::date BETWEEN %s AND %s""", (a, b)),
                'visitas': uno('SELECT COALESCE(sum(visitas), 0) FROM visitas_perfil WHERE fecha BETWEEN %s AND %s', (a, b)),
                'mensajes': uno('SELECT count(*) FROM conversaciones_whatsapp WHERE created_at::date BETWEEN %s AND %s', (a, b)),
                'equipo': uno('''SELECT count(*) FROM usuarios WHERE rol <> 'superadmin'
                                 AND COALESCE(ultima_actividad, ultimo_login)::date BETWEEN %s AND %s''', (a, b)),
            }
        actual, previo = periodo(desde, hoy), periodo(antes, desde - timedelta(days=1))
        errores_24h = uno("SELECT count(*) FROM errores_app WHERE ultima > now() - interval '24 hours'") if _existe(cur, 'errores_app') else 0
        push = uno('SELECT count(*) FROM suscripciones_push_usuarios WHERE activa') if _existe(cur, 'suscripciones_push_usuarios') else 0
    finally:
        conn.close()

    # ── estado de uso de cada negocio ──
    lista = []
    for n in negocios:
        ultima = max([x for x in (n['ultima_cita'], n['ultimo_acceso']) if x], default=None)
        dias_sin = (hoy - ultima.date()).days if ultima else None
        faltan = [t for t, falta in (('servicios', not n['servicios']), ('equipo', not n['pros']), ('horario', not n['dias_abiertos'])) if falta]
        if not n['activo']:
            estado = ('apagado', 'Desactivado')
        elif ultima is None:
            estado = ('nuevo', 'Sin estrenar')
        elif dias_sin <= 7:
            estado = ('activo', 'Lo usa')
        elif dias_sin <= 30:
            estado = ('bajando', 'Poco uso')
        else:
            estado = ('inactivo', 'Lo dejó')
        lista.append({
            'id': n['id'], 'nombre': n['nombre'], 'slug': n['slug'], 'tipo': n['tipo_negocio'] or '', 'activo': n['activo'],
            'estado': estado[0], 'estado_txt': estado[1], 'dias_sin': dias_sin,
            'ultima_txt': _hace(dias_sin), 'citas': n['citas'], 'web_pct': round(n['citas_web'] * 100 / n['citas']) if n['citas'] else None,
            'atendidas': n['atendidas'], 'proximas': n['proximas'], 'visitas': n['visitas'], 'mensajes': n['mensajes'],
            'pros': n['pros'], 'servicios': n['servicios'], 'faltan': faltan,
            'conversion': round(n['citas_web'] * 100 / n['visitas']) if n['visitas'] else None,
        })
    orden = {'activo': 0, 'bajando': 1, 'nuevo': 2, 'inactivo': 3, 'apagado': 4}
    lista.sort(key=lambda x: (orden[x['estado']], -x['citas'], x['nombre'].lower()))

    serie = {o: [0] * dias for o, _ in ORIGENES}
    for f in por_dia:
        i = (f['dia'] - desde).days
        o = f['origen'] if f['origen'] in serie else 'otro'
        if 0 <= i < dias:
            serie[o][i] += f['n']
    dias_lista = [desde + timedelta(days=i) for i in range(dias)]

    activos = [x for x in lista if x['activo']]
    alertas = []
    dejaron = [x for x in activos if x['estado'] in ('bajando', 'inactivo')]
    if dejaron:
        alertas.append({'nivel': 'aviso', 'txt': f"{len(dejaron)} negocio{'s' if len(dejaron) != 1 else ''} sin actividad en más de 7 días",
                        'detalle': ', '.join(x['nombre'] for x in dejaron[:6]) + ('…' if len(dejaron) > 6 else ''), 'filtro': 'bajando'})
    incompletos = [x for x in activos if x['faltan']]
    if incompletos:
        alertas.append({'nivel': 'aviso', 'txt': f"{len(incompletos)} negocio{'s' if len(incompletos) != 1 else ''} con la configuración incompleta",
                        'detalle': ', '.join(f"{x['nombre']} (sin {', '.join(x['faltan'])})" for x in incompletos[:4]) + ('…' if len(incompletos) > 4 else ''),
                        'filtro': 'incompletos'})
    nuevos = [x for x in activos if x['estado'] == 'nuevo']
    if nuevos:
        alertas.append({'nivel': 'info', 'txt': f"{len(nuevos)} negocio{'s' if len(nuevos) != 1 else ''} aún sin estrenar",
                        'detalle': ', '.join(x['nombre'] for x in nuevos[:6]), 'filtro': 'nuevo'})
    if errores_24h:
        alertas.append({'nivel': 'mal', 'txt': f'{errores_24h} error{"es" if errores_24h != 1 else ""} distintos en las últimas 24 horas',
                        'detalle': 'Revisa «Estado» para ver cuáles.', 'enlace': 'errores'})

    return {
        'dias': dias, 'desde': desde, 'hoy': hoy,
        'kpi': {
            'usando': len([x for x in activos if x['estado'] == 'activo']), 'activos': len(activos), 'total': len(lista),
            'citas': actual['citas'], 'citas_var': _var(actual['citas'], previo['citas']),
            'web_pct': round(actual['web'] * 100 / actual['citas']) if actual['citas'] else None,
            'atendidas': actual['atendidas'], 'atendidas_var': _var(actual['atendidas'], previo['atendidas']),
            'canceladas': actual['canceladas'],
            'clientes': actual['clientes'], 'clientes_var': _var(actual['clientes'], previo['clientes']),
            'visitas': actual['visitas'], 'visitas_var': _var(actual['visitas'], previo['visitas']),
            'conversion': round(actual['web'] * 100 / actual['visitas']) if actual['visitas'] else None,
            'mensajes': actual['mensajes'], 'equipo': actual['equipo'], 'push': push,
        },
        'grafica': {'dias': [d.isoformat() for d in dias_lista],
                    'series': [{'clave': o, 'nombre': nombre, 'valores': serie[o]} for o, nombre in ORIGENES]},
        'negocios': lista, 'alertas': alertas,
    }


def _existe(cur, tabla):
    cur.execute("SELECT to_regclass(%s) IS NOT NULL AS e", (tabla,))
    return list(cur.fetchone().values())[0]


def _hace(dias):
    if dias is None:
        return 'Nunca'
    if dias == 0:
        return 'Hoy'
    if dias == 1:
        return 'Ayer'
    if dias < 30:
        return f'Hace {dias} días'
    if dias < 365:
        return f"Hace {dias // 30} mes{'es' if dias // 30 != 1 else ''}"
    return 'Hace más de un año'
