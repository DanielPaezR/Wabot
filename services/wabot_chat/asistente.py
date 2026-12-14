"""Asistente de preguntas del perfil público.

Ya no es el camino para reservar (eso lo hace el formulario en cuatro toques): responde dudas
(precios, horario, ubicación, quién hace qué, si hay espacio el sábado...) y, cuando la conversación
termina en "quiero ese turno", devuelve una propuesta de reserva que el navegador usa para abrir el
formulario ya lleno. Con OPENAI_API_KEY usa el modelo; sin ella responde con reglas simples.
"""
import json
import os
import re
import unicodedata
from datetime import datetime, timedelta

import localizacion
import publico

MODELO = os.getenv('OPENAI_CHAT_MODEL', 'gpt-4o-mini')
_NOMBRES_IDIOMA = {'es': 'español', 'en': 'inglés', 'nl': 'neerlandés', 'pap': 'papiamento'}

_cliente = None


def _cliente_openai():
    global _cliente
    if _cliente is None and os.getenv('OPENAI_API_KEY'):
        try:
            import openai
            _cliente = openai.OpenAI(api_key=os.getenv('OPENAI_API_KEY'), timeout=25)
        except Exception as e:
            print(f'⚠️ [asistente] OpenAI no disponible: {e}')
            _cliente = False
    return _cliente or None


def _plano(texto):
    texto = unicodedata.normalize('NFKD', str(texto or '')).encode('ascii', 'ignore').decode('ascii')
    return texto.lower()


def _prompt_personalizado(negocio_id):
    try:
        conn = publico._conn()
        cur = conn.cursor()
        cur.execute('SELECT prompt_ia FROM negocios WHERE id = %s', (negocio_id,))
        fila = cur.fetchone()
        conn.close()
        valor = (fila['prompt_ia'] if isinstance(fila, dict) else fila[0]) if fila else ''
        return (valor or '').strip()[:3000]
    except Exception:
        return ''


def _contexto(negocio):
    servicios = publico.servicios_de(negocio['id'])
    pros = publico.profesionales_de(negocio['id'])
    semana, estado = publico.horario_semana(negocio['id'])
    return servicios, pros, semana, estado


# =============================================================================
# Respuestas sin IA
# =============================================================================

# Frases de las respuestas por reglas: (español, inglés, neerlandés, papiamento)
_F = {
    'servicios': ('Estos son nuestros servicios:', 'Here are our services:', 'Dit zijn onze diensten:', 'Aki ta nos servicionan:'),
    'estamos_en': ('Estamos en {dir}. Toca «Cómo llegar» para abrir el mapa.', "We're at {dir}. Tap “Directions” to open the map.",
                   'We zitten op {dir}. Tik op “Route” voor de kaart.', 'Nos ta na {dir}. Toca “Con pa yega” pa habri e mapa.'),
    'domicilio': ('Vamos hasta donde estés ({zona}): al reservar escribes la dirección.', 'We come to you ({zona}): just add your address when booking.',
                  'Wij komen naar je toe ({zona}): vul bij het boeken je adres in.', 'Nos ta bin unda bo ta ({zona}): ora bo reserva, skirbi bo adres.'),
    'ubicacion_wa': ('Escríbenos por WhatsApp y te enviamos la ubicación.', 'Message us on WhatsApp and we will send the location.',
                     'Stuur ons een WhatsApp, dan sturen we de locatie.', 'Manda nos un WhatsApp y nos ta manda bo e ubicacion.'),
    'es_del_equipo': ('{nombre} es parte de nuestro equipo{esp}. ¿Quieres reservar?', '{nombre} is part of our team{esp}. Want to book?',
                      '{nombre} hoort bij ons team{esp}. Wil je boeken?', '{nombre} ta parti di nos team{esp}. Bo kier reserva?'),
    'equipo': ('{titulo}: {nombres}. Puedes elegir al reservar o tomar el primero libre.', '{titulo}: {nombres}. Pick one when booking or take the first available.',
               '{titulo}: {nombres}. Kies er een bij het boeken of neem de eerste vrije.', '{titulo}: {nombres}. Scoge ora bo reserva of tuma e prome cu ta liber.'),
    'pago_defecto': ('El pago se hace al terminar el servicio. Si tienes dudas, escríbenos por WhatsApp.', 'You pay after the service. Questions? Message us on WhatsApp.',
                     'Je betaalt na de behandeling. Vragen? Stuur ons een WhatsApp.', 'Bo ta paga despues di e servicio. Pregunta? Manda nos un WhatsApp.'),
    'cancelar': ('Puedes cancelar desde «Mis citas» en este perfil y reservar otro horario en segundos.', 'You can cancel from “My bookings” and rebook in seconds.',
                 'Je kunt annuleren via “Mijn afspraken” en in seconden opnieuw boeken.', 'Bo por cancela na “Mi citanan” y reserva otro ora den segundo.'),
    'reservar': ('Reservar toma menos de un minuto: servicio, {pro}, día y hora. Te abro el formulario.', 'Booking takes less than a minute: service, {pro}, day and time. Opening it for you.',
                 'Boeken duurt minder dan een minuut: dienst, {pro}, dag en tijd. Ik open het voor je.', 'Reserva ta tuma menos cu un minuut: servicio, {pro}, dia y ora. Mi ta habri e formulario.'),
    'hola': ('¡Hola! Soy el asistente de {negocio}. Pregúntame por precios, horario o disponibilidad.', "Hi! I'm {negocio}'s assistant. Ask me about prices, hours or availability.",
             'Hoi! Ik ben de assistent van {negocio}. Vraag me naar prijzen, tijden of beschikbaarheid.', 'Bon dia! Mi ta e asistente di {negocio}. Puntra mi tocante prijs, orario of disponibilidad.'),
    'no_se': ('No estoy seguro de eso. Escríbenos por WhatsApp y te respondemos personalmente.', "I'm not sure about that. Message us on WhatsApp and we'll answer personally.",
              'Dat weet ik niet zeker. Stuur ons een WhatsApp, dan antwoorden we persoonlijk.', 'Mi no ta sigur di esei. Manda nos un WhatsApp y nos ta contesta bo personalmente.'),
}
_IDX = {'es': 0, 'en': 1, 'nl': 2, 'pap': 3}


def _f(clave, idioma, **valores):
    fila = _F[clave]
    return fila[_IDX.get(idioma, 0)].format(**valores)


def _respuesta_reglas(negocio, pregunta):
    servicios, pros, semana, estado = _contexto(negocio)
    idioma = negocio.get('idioma') or 'es'
    q = _plano(pregunta)
    vocab = negocio['vocab']
    politicas = negocio.get('politicas') or {}

    servicio = next((s for s in servicios if _plano(s['nombre']) in q), None)
    if servicio:
        texto = f"{servicio['nombre']}: {servicio['precio_txt']} · {servicio['duracion_txt']}."
        if servicio['descripcion']:
            texto += f" {servicio['descripcion']}"
        return {'respuesta': texto, 'reserva': {'servicio_id': servicio['id']}}

    if re.search(r'precio|cuest|cuanto|vale|tarifa|servicio|lista|carta|menu|price|cost|how much|prijs|kost|wat kost|prijs|cuanto ta|ki prijs|costa', q):
        lineas = [f"• {s['nombre']} — {s['precio_txt']} ({s['duracion_txt']})" for s in servicios[:12]]
        return {'respuesta': _f('servicios', idioma) + '\n' + '\n'.join(lineas)}

    if re.search(r'horario|hora|abre|abren|cierra|cierran|atienden|domingo|sabado|festivo|\bdia\b|hours|open|close|when|openingstijd|open|wanneer|orario|ki ora|ora', q):
        lineas = [f"• {d['dia']}: {d['texto']}" for d in semana]
        return {'respuesta': f"{estado['texto']}.\n" + '\n'.join(lineas)}

    if re.search(r'donde|direccion|ubica|llegar|queda|mapa|parqueadero|domicilio|where|address|location|come to|waar|adres|aan huis|unda|adres|cas', q):
        if negocio.get('modalidad') == 'ambos' and negocio['direccion']:
            return {'respuesta': _f('estamos_en', idioma, dir=negocio['direccion']) + ' ' + _f('domicilio', idioma, zona=negocio.get('zona') or ''),
                    'reserva': {}}
        if negocio.get('a_domicilio'):
            return {'respuesta': _f('domicilio', idioma, zona=negocio.get('zona') or ''), 'reserva': {}}
        if negocio['direccion']:
            return {'respuesta': _f('estamos_en', idioma, dir=negocio['direccion'])}
        return {'respuesta': _f('ubicacion_wa', idioma), 'whatsapp': True}

    pro = next((p for p in pros if _plano(p['primer_nombre']) in q.split()), None)
    if pro:
        esp = f" ({pro['especialidad']})" if pro['especialidad'] else ''
        return {'respuesta': _f('es_del_equipo', idioma, nombre=pro['nombre'], esp=esp), 'reserva': {'profesional_id': pro['id']}}

    if re.search(r'barber|quien|equipo|profesional|estilista|personal|who|team|kapper|wie|ken|team', q):
        nombres = ', '.join(p['nombre'] for p in pros) or '—'
        return {'respuesta': _f('equipo', idioma, titulo=vocab['equipo'], nombres=nombres)}

    if re.search(r'pago|pagar|tarjeta|nequi|daviplata|efectivo|transferencia|pay|card|cash|transfer|betal|pin|contant|paga|placa', q):
        return {'respuesta': politicas.get('pagos') or _f('pago_defecto', idioma)}

    if re.search(r'tarde|retras|late|delay|te laat|laat|lat', q) and politicas.get('retrasos'):
        return {'respuesta': politicas['retrasos']}

    if re.search(r'cancel|cambiar|mover|reprogram|reschedul|change|annuleer|verzet|cambia', q):
        texto = _f('cancelar', idioma)
        if politicas.get('cancelacion'):
            texto = politicas['cancelacion'] + ' ' + texto
        return {'respuesta': texto}

    if re.search(r'reserv|cita|turno|agend|espacio|disponib|cupo|hoy|manana|book|appointment|available|today|tomorrow|afspraak|boek|vandaag|morgen|plek|awe|manan|luga', q):
        return {'respuesta': _f('reservar', idioma, pro=vocab['pro']), 'reserva': {}}

    if re.search(r'^(hola|buenas|buenos|hey|que mas|saludos|hi|hello|good|hoi|hallo|goedemorgen|bon dia|bon tardi|bon nochi|kon ta)', q):
        return {'respuesta': negocio.get('saludo') or _f('hola', idioma, negocio=negocio['nombre'])}

    return {'respuesta': _f('no_se', idioma), 'whatsapp': True}


# =============================================================================
# Respuestas con IA
# =============================================================================

_HERRAMIENTAS = [
    {'type': 'function', 'function': {
        'name': 'consultar_horarios',
        'description': 'Horarios libres reales para un servicio en una fecha. Úsala antes de afirmar que hay o no hay espacio.',
        'parameters': {'type': 'object', 'properties': {
            'fecha': {'type': 'string', 'description': 'YYYY-MM-DD'},
            'servicio_id': {'type': 'integer'},
            'profesional_id': {'type': 'integer', 'description': 'Opcional'},
        }, 'required': ['fecha', 'servicio_id']}}},
    {'type': 'function', 'function': {
        'name': 'proponer_reserva',
        'description': ('Cuando el cliente quiere reservar, propón la reserva: el sistema le mostrará un botón que abre el '
                        'formulario ya lleno. Nunca digas que la cita quedó agendada: el cliente la confirma en el formulario.'),
        'parameters': {'type': 'object', 'properties': {
            'servicio_id': {'type': 'integer'},
            'profesional_id': {'type': 'integer'},
            'fecha': {'type': 'string', 'description': 'YYYY-MM-DD'},
            'hora': {'type': 'string', 'description': 'HH:MM (24 h), tomada de consultar_horarios'},
        }}}},
]


def _sistema(negocio, servicios, pros, semana, estado):
    ahora = localizacion.ahora_en(negocio['id'])
    hoy = ahora.date()
    proximos = ', '.join(f"{publico.DIAS_LARGOS[(hoy + timedelta(days=i)).weekday()]} {(hoy + timedelta(days=i)).isoformat()}"
                         for i in range(7))
    lineas_serv = '\n'.join(f"- id {s['id']}: {s['nombre']} · {s['precio_txt']} · {s['duracion_txt']}"
                            + (f" · {s['descripcion']}" if s['descripcion'] else '') for s in servicios)
    lineas_pros = '\n'.join(f"- id {p['id']}: {p['nombre']}" + (f" ({p['especialidad']})" if p['especialidad'] else '')
                            + ('' if not p['servicios'] else f" · solo servicios {p['servicios']}") for p in pros)
    lineas_horario = '\n'.join(f"- {d['dia']}: {d['texto']}" for d in semana)
    extra = _prompt_personalizado(negocio['id'])
    return f"""Eres el asistente del perfil web de {negocio['nombre']} ({negocio['tipo_legible'] or 'negocio'}).
Respondes dudas de clientes con calidez y MUY breve (1 a 3 frases, sin markdown, sin listas largas).
Responde SIEMPRE en el idioma en que te escribe el cliente (español, inglés, neerlandés o papiamento); si no se nota, usa {_NOMBRES_IDIOMA.get(negocio.get('idioma'), 'español')}.
Hoy es {publico.DIAS_LARGOS[hoy.weekday()]} {hoy.isoformat()}, son las {ahora:%H:%M}. Próximos días: {proximos}.
Estado ahora: {estado['texto']}.
Dirección: {(('local en ' + (negocio['direccion'] or 'dirección no registrada') + ' y también ') if negocio.get('modalidad') == 'ambos' else '') + 'servicio A DOMICILIO en ' + (negocio.get('zona') or '') + ' (el cliente escribe su dirección al reservar)' if negocio.get('a_domicilio') else (negocio['direccion'] or 'no registrada')}.
Políticas: {'; '.join(f'{k}: {v}' for k, v in (negocio.get('politicas') or {}).items()) or 'no registradas'}.

Servicios:
{lineas_serv or '- (sin servicios)'}

{negocio['vocab']['pros'].capitalize()}:
{lineas_pros or '- (sin equipo registrado)'}

Horario:
{lineas_horario}

Reglas:
- Usa SOLO estos datos; si no sabes algo, dilo y sugiere escribir por WhatsApp.
- Para disponibilidad llama a consultar_horarios; ofrece como máximo 3 horas concretas en formato 12 h.
- Si el cliente quiere reservar, llama a proponer_reserva con lo que se sepa y dile que toque el botón para confirmar.
- Nunca inventes precios, horarios ni nombres; nunca digas que la cita ya quedó agendada.
{('Indicaciones del negocio:' + chr(10) + extra) if extra else ''}"""


def _ejecutar(negocio, servicios, pros, nombre, argumentos, propuesta):
    if nombre == 'consultar_horarios':
        servicio = next((s for s in servicios if s['id'] == argumentos.get('servicio_id')), None)
        fecha = str(argumentos.get('fecha') or '')[:10]
        try:
            datetime.strptime(fecha, '%Y-%m-%d')
        except ValueError:
            return {'error': 'fecha inválida'}
        if not servicio:
            return {'error': 'servicio no existe'}
        libres = publico.horarios_para(negocio['id'], servicio, pros, fecha, argumentos.get('profesional_id'))
        nombres = {p['id']: p['nombre'] for p in pros}
        return {'fecha': fecha, 'horarios': [{'hora': h, 'con': [nombres[i] for i in ids]} for h, ids in list(libres.items())[:24]]}
    if nombre == 'proponer_reserva':
        for clave in ('servicio_id', 'profesional_id', 'fecha', 'hora'):
            if argumentos.get(clave):
                propuesta[clave] = argumentos[clave]
        return {'ok': True}
    return {'error': 'herramienta desconocida'}


def _respuesta_ia(cliente, negocio, mensajes):
    servicios, pros, semana, estado = _contexto(negocio)
    conversacion = [{'role': 'system', 'content': _sistema(negocio, servicios, pros, semana, estado)}]
    for m in mensajes:
        rol = 'assistant' if m.get('role') == 'assistant' else 'user'
        conversacion.append({'role': rol, 'content': str(m.get('content') or '')[:600]})
    propuesta = None
    for _ in range(4):
        respuesta = cliente.chat.completions.create(model=MODELO, messages=conversacion, tools=_HERRAMIENTAS,
                                                   temperature=0.3, max_tokens=300)
        mensaje = respuesta.choices[0].message
        if not mensaje.tool_calls:
            texto = (mensaje.content or '').strip()
            resultado = {'respuesta': texto or 'Cuéntame un poco más, ¿qué te gustaría saber?'}
            if propuesta is not None:
                resultado['reserva'] = propuesta
            return resultado
        conversacion.append({'role': 'assistant', 'content': mensaje.content or '', 'tool_calls': [
            {'id': t.id, 'type': 'function', 'function': {'name': t.function.name, 'arguments': t.function.arguments}}
            for t in mensaje.tool_calls]})
        for llamada in mensaje.tool_calls:
            try:
                argumentos = json.loads(llamada.function.arguments or '{}')
            except ValueError:
                argumentos = {}
            if llamada.function.name == 'proponer_reserva' and propuesta is None:
                propuesta = {}
            salida = _ejecutar(negocio, servicios, pros, llamada.function.name, argumentos,
                               propuesta if propuesta is not None else {})
            conversacion.append({'role': 'tool', 'tool_call_id': llamada.id, 'content': json.dumps(salida, ensure_ascii=False)})
    return {'respuesta': 'Listo. Toca el botón para revisar y confirmar tu reserva.', 'reserva': propuesta or {}}


def responder(negocio, mensajes):
    pregunta = ''
    for m in reversed(mensajes):
        if m.get('role') != 'assistant':
            pregunta = str(m.get('content') or '').strip()[:600]
            break
    if not pregunta:
        return {'respuesta': negocio.get('saludo') or _f('hola', negocio.get('idioma') or 'es', negocio=negocio['nombre'])}
    cliente = _cliente_openai()
    if cliente:
        try:
            return _respuesta_ia(cliente, negocio, mensajes)
        except Exception as e:
            print(f'⚠️ [asistente] Falló la IA, respondo con reglas: {type(e).__name__}: {e}')
    return _respuesta_reglas(negocio, pregunta)
