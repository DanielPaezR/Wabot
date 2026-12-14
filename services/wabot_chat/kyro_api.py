"""API para la plataforma Kyro (contrato ``kyro.estado/1``): Kyro consulta el estado de WABot y crea negocios.

Todas las rutas exigen ``Authorization: Bearer <KYRO_API_TOKEN>``. Si la variable no está configurada, la API
responde 503 y no expone nada.

* ``GET  /api/kyro/v1/estado?dias=30``: totales, indicadores, uso de cada negocio y alertas, en el formato común
  que Kyro sabe mostrar para cualquier producto.
* ``POST /api/kyro/v1/negocios``: crea (o actualiza, por el enlace) un negocio con el mismo JSON que ``datos.json``
  del importador. Las fotos llegan como URLs en ``fotos_url`` ({nombre_archivo: url}) y solo se aceptan de los
  hosts de ``KYRO_FOTOS_HOSTS``. Con ``?validar=1`` solo revisa los datos y devuelve el resumen, sin crear nada.
"""
import hmac
import os
from datetime import date, datetime, time as dtime, timedelta
from urllib.parse import urlparse

from flask import Blueprint, jsonify, request

import admin_metricas
import database as db
import importar_negocio as imp

bp = Blueprint('kyro_api', __name__, url_prefix='/api/kyro/v1')

CONTRATO = 'kyro.estado/1'
HOSTS_FOTOS = ('res.cloudinary.com', 'kyro-production.up.railway.app')
MAX_FOTO = 8 * 1024 * 1024
MAX_FOTOS = 40


def _autorizado():
    esperado = os.getenv('KYRO_API_TOKEN', '')
    if len(esperado) < 24:
        return False, (jsonify(error='API de Kyro no configurada'), 503)
    dado = request.headers.get('Authorization', '')
    dado = dado[7:] if dado.startswith('Bearer ') else ''
    if not hmac.compare_digest(dado.encode(), esperado.encode()):
        return False, (jsonify(error='No autorizado'), 401)
    return True, None


def _base():
    return (os.getenv('PUBLIC_BASE_URL') or request.url_root).rstrip('/')


def _iso(valor):
    if valor is None:
        return None
    if isinstance(valor, datetime):
        return valor.isoformat()
    if isinstance(valor, date):
        return datetime.combine(valor, dtime()).isoformat()
    return str(valor)


@bp.get('/estado')
def estado():
    ok, error = _autorizado()
    if not ok:
        return error
    try:
        dias = max(1, min(int(request.args.get('dias', 30)), 365))
    except ValueError:
        dias = 30
    r = admin_metricas.resumen(dias)
    k = r['kpi']
    hoy = r['hoy']

    creados = {}
    conn = db.get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute('SELECT id, fecha_creacion FROM negocios')
        for fila in cur.fetchall():
            fila = fila if isinstance(fila, (list, tuple)) else list(fila.values())
            creados[fila[0]] = fila[1]
    finally:
        conn.close()

    def kpi(clave, etiqueta, valor, variacion=None, unidad=None):
        return {'clave': clave, 'etiqueta': etiqueta, 'valor': valor, 'variacion': variacion, 'unidad': unidad}

    negocios = []
    for n in r['negocios']:
        ultima = hoy - timedelta(days=n['dias_sin']) if n['dias_sin'] is not None else None
        negocios.append({
            'id': str(n['id']), 'nombre': n['nombre'], 'tipo': n['tipo'],
            'enlace': f"{_base()}/{n['slug']}" if n['slug'] else None,
            'estado': n['estado'], 'estado_txt': n['estado_txt'],
            'ultima_actividad': _iso(ultima), 'creado': _iso(creados.get(n['id'])),
            'faltan': n['faltan'],
            'uso': [
                kpi('citas', 'Citas', n['citas']),
                kpi('web_pct', 'Reservadas en línea', n['web_pct'], unidad='%'),
                kpi('atendidas', 'Atendidas', n['atendidas']),
                kpi('proximas', 'Próximas', n['proximas']),
                kpi('visitas', 'Visitas al perfil', n['visitas']),
                kpi('equipo', 'Profesionales', n['pros']),
            ],
        })

    return jsonify({
        'contrato': CONTRATO, 'producto': 'wabot', 'nombre': 'WABot',
        'generado': datetime.now().isoformat(timespec='seconds'), 'periodo_dias': dias,
        'totales': {'negocios': k['total'], 'activos': k['activos'], 'usando': k['usando']},
        'kpi': [
            kpi('citas', 'Citas', k['citas'], k['citas_var']),
            kpi('web_pct', 'Reservadas en línea', k['web_pct'], unidad='%'),
            kpi('atendidas', 'Atendidas', k['atendidas'], k['atendidas_var']),
            kpi('canceladas', 'Canceladas', k['canceladas']),
            kpi('clientes', 'Clientes distintos', k['clientes'], k['clientes_var']),
            kpi('visitas', 'Visitas a perfiles', k['visitas'], k['visitas_var']),
            kpi('conversion', 'Visitas que reservan', k['conversion'], unidad='%'),
            kpi('equipo', 'Personas del equipo activas', k['equipo']),
        ],
        'serie': r['grafica'],
        'negocios': negocios,
        'alertas': [{'nivel': a['nivel'], 'texto': a['txt'], 'detalle': a.get('detalle')} for a in r['alertas']],
    })


def _bajar_fotos(urls):
    """{nombre: url} -> {nombre: bytes}. Solo https y hosts permitidos; nombres sin rutas."""
    import requests
    permitidos = [h.strip().lower() for h in (os.getenv('KYRO_FOTOS_HOSTS') or ','.join(HOSTS_FOTOS)).split(',') if h.strip()]
    if not isinstance(urls, dict):
        raise imp.ErrorImportacion('"fotos_url" debe ser un objeto {archivo: url}.')
    if len(urls) > MAX_FOTOS:
        raise imp.ErrorImportacion(f'Máximo {MAX_FOTOS} fotos.')
    fotos = {}
    for nombre, url in urls.items():
        nombre = str(nombre).replace('\\', '/').split('/')[-1]
        if not nombre.lower().endswith(imp.EXT_FOTOS):
            raise imp.ErrorImportacion(f'Foto "{nombre}": usa jpg, png o webp.')
        u = urlparse(str(url))
        if u.scheme != 'https' or (u.hostname or '').lower() not in permitidos:
            raise imp.ErrorImportacion(f'Foto "{nombre}": el enlace no es de un origen permitido.')
        resp = requests.get(str(url), timeout=15, stream=True, allow_redirects=False)
        if resp.status_code != 200:
            raise imp.ErrorImportacion(f'Foto "{nombre}": no se pudo descargar ({resp.status_code}).')
        datos = resp.raw.read(MAX_FOTO + 1, decode_content=True)
        if len(datos) > MAX_FOTO:
            raise imp.ErrorImportacion(f'Foto "{nombre}": pesa más de 8 MB.')
        fotos[nombre] = datos
    return fotos


@bp.post('/negocios')
def crear_negocio():
    ok, error = _autorizado()
    if not ok:
        return error
    d = request.get_json(silent=True)
    if not isinstance(d, dict):
        return jsonify(error='Envía el negocio como JSON.'), 400
    try:
        fotos = _bajar_fotos(d.pop('fotos_url', None) or {})
        d = imp.validar(d, fotos)
        if request.args.get('validar') == '1':
            return jsonify(valido=True, resumen=imp._resumen(d), faltan_fotos=d.get('_fotos_faltantes', []))
        r = imp.importar(d, fotos)
    except imp.ErrorImportacion as e:
        return jsonify(error=str(e)), 400
    return jsonify({
        'id': str(r['negocio_id']), 'enlace': f"{_base()}/{r['slug']}", 'slug': r['slug'], 'creado': r['creado'],
        'claves': [{'rol': rol, 'email': email, 'clave': clave} for rol, email, clave in r['claves']],
        'avisos': r['avisos'],
    }), 201 if r['creado'] else 200
