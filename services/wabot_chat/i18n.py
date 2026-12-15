"""Idiomas de las páginas públicas: español, inglés, neerlandés y papiamento.

* ``idioma_actual()`` decide el idioma de la solicitud: ``?lang=`` → cookie ``wabot_idioma`` → idioma del
  navegador (si el negocio lo ofrece) → primer idioma del negocio → español.
* ``t('clave', **valores)`` devuelve el texto en ese idioma (o en español si falta la traducción).
* Los textos que escribe cada negocio (descripción, nombres de servicios...) se traducen con el mapa
  ``configuracion.traducciones = {"en": {"texto original": "translation"}, ...}`` mediante ``del_negocio()``.

Las traducciones al papiamento siguen la ortografía de Aruba; conviene que un hablante nativo las revise.
"""
from flask import g, has_request_context, request

IDIOMAS = {'es': 'Español', 'en': 'English', 'nl': 'Nederlands', 'pap': 'Papiamento'}
CORTOS = {'es': 'ES', 'en': 'EN', 'nl': 'NL', 'pap': 'PAP'}
COOKIE = 'wabot_idioma'
DEFECTO = 'es'

DIAS_CORTOS = {
    'es': ['Lun', 'Mar', 'Mié', 'Jue', 'Vie', 'Sáb', 'Dom'],
    'en': ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'],
    'nl': ['ma', 'di', 'wo', 'do', 'vr', 'za', 'zo'],
    'pap': ['Dial', 'Diam', 'Diar', 'Diah', 'Diab', 'Dias', 'Diad'],
}
DIAS_LARGOS = {
    'es': ['Lunes', 'Martes', 'Miércoles', 'Jueves', 'Viernes', 'Sábado', 'Domingo'],
    'en': ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'],
    'nl': ['maandag', 'dinsdag', 'woensdag', 'donderdag', 'vrijdag', 'zaterdag', 'zondag'],
    'pap': ['Dialuna', 'Diamars', 'Diarazon', 'Diaherdia', 'Diabierna', 'Diasabra', 'Diadomingo'],
}
MESES_CORTOS = {
    'es': ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic'],
    'en': ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'],
    'nl': ['jan', 'feb', 'mrt', 'apr', 'mei', 'jun', 'jul', 'aug', 'sep', 'okt', 'nov', 'dec'],
    'pap': ['jan', 'feb', 'mar', 'apr', 'mei', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec'],
}
MESES_LARGOS = {
    'es': ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto', 'septiembre', 'octubre', 'noviembre', 'diciembre'],
    'en': ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'],
    'nl': ['januari', 'februari', 'maart', 'april', 'mei', 'juni', 'juli', 'augustus', 'september', 'oktober', 'november', 'december'],
    'pap': ['januari', 'februari', 'maart', 'april', 'mei', 'juni', 'juli', 'augustus', 'september', 'october', 'november', 'december'],
}

# clave: (español, inglés, neerlandés, papiamento)
_T = {
    # ── perfil ──
    'reservar_cita': ('Reservar cita', 'Book now', 'Afspraak maken', 'Reserva bo cita'),
    'reservar_con': ('Reservar con {nombre}', 'Book with {nombre}', 'Boek bij {nombre}', 'Reserva cu {nombre}'),
    'whatsapp': ('WhatsApp', 'WhatsApp', 'WhatsApp', 'WhatsApp'),
    'como_llegar': ('Cómo llegar', 'Directions', 'Route', 'Con pa yega'),
    'preguntar': ('Preguntar', 'Ask', 'Vraag', 'Puntra'),
    'compartir': ('Compartir', 'Share', 'Delen', 'Comparti'),
    'mis_citas': ('Mis citas', 'My bookings', 'Mijn afspraken', 'Mi citanan'),
    'servicios': ('Servicios', 'Services', 'Diensten', 'Servicionan'),
    'equipo': ('Equipo', 'Team', 'Team', 'Team'),
    'trabajos': ('Trabajos', 'Work', 'Werk', 'Trabounan'),
    'info': ('Info', 'Info', 'Info', 'Info'),
    'horario': ('Horario', 'Opening hours', 'Openingstijden', 'Orario'),
    'opiniones': ('Lo que dicen', 'Reviews', 'Beoordelingen', 'Loke nan ta bisa'),
    'ver_perfil': ('Ver perfil', 'View profile', 'Bekijk profiel', 'Mira perfil'),
    'ver_todo': ('Ver todo', 'See all', 'Alles bekijken', 'Mira tur'),
    'abierto_cierra': ('Abierto · cierra a las {hora}', 'Open · closes at {hora}', 'Open · sluit om {hora}', 'Habri · ta cera {hora}'),
    'cerrado_abre': ('Cerrado · abre a las {hora}', 'Closed · opens at {hora}', 'Gesloten · opent om {hora}', 'Cera · ta habri {hora}'),
    'cerrado_hoy': ('Cerrado hoy', 'Closed today', 'Vandaag gesloten', 'Cera awe'),
    'cerrado_por_hoy': ('Cerrado por hoy', 'Closed for today', 'Gesloten voor vandaag', 'Cera pa awe'),
    'cerrado': ('Cerrado', 'Closed', 'Gesloten', 'Cera'),
    'hoy': ('Hoy', 'Today', 'Vandaag', 'Awe'),
    'manana': ('Mañana', 'Tomorrow', 'Morgen', 'Mañan'),
    'a_domicilio': ('Servicio a domicilio', 'Home service', 'Aan huis', 'Servicio na cas'),
    'a_domicilio_zona': ('Vamos hasta donde estés · {zona}', 'We come to you · {zona}', 'Wij komen naar je toe · {zona}', 'Nos ta bin unda bo ta · {zona}'),
    'pronto_servicios': ('Pronto publicaremos nuestros servicios.', 'Services coming soon.', 'Diensten volgen binnenkort.', 'Pronto nos ta publica nos servicionan.'),
    'reserva_con_wabot': ('Reserva con', 'Booked with', 'Geboekt met', 'Reserva cu'),
    'pagos': ('Pagos', 'Payment', 'Betalen', 'Pago'),
    'cancelaciones': ('Cancelaciones', 'Cancellations', 'Annuleren', 'Cancelacion'),
    'puntualidad': ('Puntualidad', 'Lateness', 'Te laat', 'Puntualidad'),
    'redes': ('Redes', 'Social', 'Social', 'Social'),
    'idioma': ('Idioma', 'Language', 'Taal', 'Idioma'),
    'servicios_n': ('{n} servicios', '{n} services', '{n} diensten', '{n} servicio'),
    'trabajos_n': ('{n} trabajos', '{n} pieces', '{n} werken', '{n} trabou'),
    'nuevo': ('Nuevo', 'New', 'Nieuw', 'Nobo'),
    'en_wabot': ('en Wabot', 'on Wabot', 'op Wabot', 'na Wabot'),
    'opiniones_n': ('{n} opiniones', '{n} reviews', '{n} reviews', '{n} opinion'),
    'tambien_en': ('También en {negocio}', 'Also at {negocio}', 'Ook bij {negocio}', 'Tambe na {negocio}'),
    'desde': ('Desde {precio}', 'From {precio}', 'Vanaf {precio}', 'Desde {precio}'),
    'a_convenir': ('A convenir', 'On request', 'Op aanvraag', 'Segun acuerdo'),
    'no_disponible': ('Por ahora este negocio no recibe reservas en línea.', 'This business is not taking online bookings right now.',
                      'Dit bedrijf neemt momenteel geen online afspraken aan.', 'E negoshi aki no ta tuma reserva online awor.'),
    'otros_negocios': ('Ver otros negocios', 'See other businesses', 'Andere bedrijven', 'Mira otro negoshi'),
    'profesional': ('Profesional', 'Professional', 'Professional', 'Profesional'),
    'barbero': ('Barbero', 'Barber', 'Kapper', 'Barbero'),

    # ── reserva ──
    'paso_de': ('Paso {i} de {n}', 'Step {i} of {n}', 'Stap {i} van {n}', 'Paso {i} di {n}'),
    'elige_servicio': ('Elige tu servicio', 'Choose a service', 'Kies een dienst', 'Scoge bo servicio'),
    'con_quien': ('¿Con quién?', 'With whom?', 'Bij wie?', 'Cu ken?'),
    'elige_dia_hora': ('Elige día y hora', 'Pick a day and time', 'Kies dag en tijd', 'Scoge dia y ora'),
    'confirma_reserva': ('Confirma tu reserva', 'Confirm your booking', 'Bevestig je afspraak', 'Confirma bo reserva'),
    'listo': ('¡Listo!', 'All set!', 'Klaar!', 'Kla!'),
    'reserva_confirmada': ('Reserva confirmada', 'Booking confirmed', 'Afspraak bevestigd', 'Reserva confirma'),
    'primer_disponible': ('Primer disponible', 'First available', 'Eerste beschikbare', 'Prome disponibel'),
    'primer_disponible_sub': ('Más horarios · te asignamos a quien esté libre', 'More times · we assign whoever is free',
                              'Meer tijden · wie vrij is, helpt je', 'Mas ora · nos ta duna bo esun cu ta liber'),
    'mas_rapido': ('Más rápido', 'Fastest', 'Snelst', 'Mas lihe'),
    'manana_franja': ('Mañana', 'Morning', 'Ochtend', 'Mainta'),
    'tarde_franja': ('Tarde', 'Afternoon', 'Middag', 'Merdia'),
    'noche_franja': ('Noche', 'Evening', 'Avond', 'Anochi'),
    'sin_horas_dia': ('No quedan horarios para este día.', 'No times left for this day.', 'Geen tijden meer op deze dag.', 'No tin mas ora pa e dia aki.'),
    'proximo': ('Próximo: {txt}', 'Next: {txt}', 'Volgende: {txt}', 'Siguiente: {txt}'),
    'sin_dias': ('No hay días disponibles por ahora. Escríbenos por WhatsApp.', 'No days available right now. Message us on WhatsApp.',
                 'Nu geen dagen beschikbaar. Stuur ons een WhatsApp.', 'No tin dia disponibel awor. Manda nos un WhatsApp.'),
    'sin_servicios': ('Este negocio aún no publica servicios.', 'No services published yet.', 'Nog geen diensten.', 'Ainda no tin servicio publica.'),
    'error_horarios': ('No pudimos cargar los horarios.', "We couldn't load the times.", 'Tijden konden niet worden geladen.', 'Nos no por a carga e oranan.'),
    'con_x': ('con {nombre}', 'with {nombre}', 'bij {nombre}', 'cu {nombre}'),
    'con_primer': ('con el primer {pro} disponible', 'with the first available {pro}', 'bij de eerste beschikbare {pro}', 'cu e prome {pro} disponibel'),
    'tu_nombre': ('Tu nombre', 'Your name', 'Je naam', 'Bo nomber'),
    'como_te_llamas': ('¿Cómo te llamas?', "What's your name?", 'Hoe heet je?', 'Con bo yama?'),
    'tel_whatsapp': ('WhatsApp', 'WhatsApp', 'WhatsApp', 'WhatsApp'),
    'tel_ayuda': ('Para recordarte la cita. No enviamos publicidad.', "To remind you. We don't send ads.",
                  'Om je te herinneren. Geen reclame.', 'Pa corda bo. Nos no ta manda reclame.'),
    'direccion': ('Dirección', 'Address', 'Adres', 'Adres'),
    'direccion_ph': ('¿A dónde vamos? Barrio, calle, casa, hotel…', 'Where do we go? Area, street, house, hotel…',
                     'Waar moeten we heen? Wijk, straat, huis, hotel…', 'Unda nos mester bin? Bario, caya, cas, hotel…'),
    'direccion_ayuda': ('El servicio es a domicilio: escribe dónde te atendemos.', 'Home service: tell us where to meet you.',
                        'Service aan huis: vertel ons waar we je helpen.', 'Servicio na cas: bisa nos unda nos ta atende bo.'),
    'confirmar_reserva': ('Confirmar reserva', 'Confirm booking', 'Afspraak bevestigen', 'Confirma reserva'),
    # ── datos personales (Ley 1581 de 2012) ──
    'aviso_datos': ('Al confirmar, {negocio} usará tu nombre y tu WhatsApp para agendar tu cita y recordártela.', 'By confirming, {negocio} will use your name and WhatsApp to book your appointment and remind you of it.', 'Door te bevestigen gebruikt {negocio} je naam en WhatsApp om je afspraak te plannen en je eraan te herinneren.', 'Door te bevestigen gebruikt {negocio} je naam en WhatsApp om je afspraak te plannen en je eraan te herinneren.'),
    'ver_aviso': ('Aviso de privacidad', 'Privacy notice', 'Privacyverklaring', 'Privacyverklaring'),
    'priv_titulo': ('Aviso de privacidad', 'Privacy notice', 'Privacyverklaring', 'Privacyverklaring'),
    'priv_responsable': ('{negocio} es el responsable de tus datos. Los usa para agendar, confirmar y recordarte tus citas, y para atenderte mejor la próxima vez.', '{negocio} is responsible for your data. It uses it to book, confirm and remind you of your appointments, and to serve you better next time.', '{negocio} is verantwoordelijk voor je gegevens. Het gebruikt ze om je afspraken te plannen, te bevestigen en je eraan te herinneren, en om je de volgende keer beter te helpen.', '{negocio} is verantwoordelijk voor je gegevens. Het gebruikt ze om je afspraken te plannen, te bevestigen en je eraan te herinneren, en om je de volgende keer beter te helpen.'),
    'priv_datos': ('Se guardan tu nombre, tu número de WhatsApp, tus citas y, si pides el servicio a domicilio, la dirección.', 'We store your name, your WhatsApp number, your appointments and, if you ask for a home visit, the address.', 'We bewaren je naam, je WhatsApp-nummer, je afspraken en, als je een afspraak aan huis vraagt, het adres.', 'We bewaren je naam, je WhatsApp-nummer, je afspraken en, als je een afspraak aan huis vraagt, het adres.'),
    'priv_encargado': ('La plataforma WABot, de Kyro Deployments (Colombia), guarda y procesa estos datos por encargo de {negocio}, solo para prestar el servicio. Usa proveedores en la nube que pueden estar fuera de tu país. Si le haces una pregunta al asistente, se procesa con un servicio de inteligencia artificial (OpenAI).', 'The WABot platform, by Kyro Deployments (Colombia), stores and processes this data on behalf of {negocio}, only to provide the service. It uses cloud providers that may be outside your country. If you ask the assistant a question, it is processed by an artificial intelligence service (OpenAI).', 'Het WABot-platform van Kyro Deployments (Colombia) bewaart en verwerkt deze gegevens in opdracht van {negocio}, alleen om de dienst te leveren. Het gebruikt cloudaanbieders die buiten je land kunnen zijn. Als je de assistent een vraag stelt, wordt die verwerkt door een dienst voor kunstmatige intelligentie (OpenAI).', 'Het WABot-platform van Kyro Deployments (Colombia) bewaart en verwerkt deze gegevens in opdracht van {negocio}, alleen om de dienst te leveren. Het gebruikt cloudaanbieders die buiten je land kunnen zijn. Als je de assistent een vraag stelt, wordt die verwerkt door een dienst voor kunstmatige intelligentie (OpenAI).'),
    'priv_no_vende': ('Nadie vende tus datos ni los usa para publicidad de otras empresas.', 'Nobody sells your data or uses it for other companies’ advertising.', 'Niemand verkoopt je gegevens of gebruikt ze voor reclame van andere bedrijven.', 'Niemand verkoopt je gegevens of gebruikt ze voor reclame van andere bedrijven.'),
    'priv_derechos': ('Puedes pedir en cualquier momento ver, corregir o borrar tus datos, o dejar de recibir mensajes: escríbele a {negocio} por WhatsApp o a kyrodeployments@gmail.com.', 'You can ask at any time to see, correct or delete your data, or to stop receiving messages: write to {negocio} on WhatsApp or to kyrodeployments@gmail.com.', 'Je kunt op elk moment vragen om je gegevens in te zien, te corrigeren of te verwijderen, of om geen berichten meer te ontvangen: stuur {negocio} een WhatsApp-bericht of mail naar kyrodeployments@gmail.com.', 'Je kunt op elk moment vragen om je gegevens in te zien, te corrigeren of te verwijderen, of om geen berichten meer te ontvangen: stuur {negocio} een WhatsApp-bericht of mail naar kyrodeployments@gmail.com.'),
    'priv_ley': ('Este aviso sigue la Ley 1581 de 2012 de Colombia sobre protección de datos personales.', 'This notice follows Colombian Law 1581 of 2012 on personal data protection.', 'Deze verklaring volgt de Colombiaanse wet 1581 van 2012 over de bescherming van persoonsgegevens.', 'Deze verklaring volgt de Colombiaanse wet 1581 van 2012 over de bescherming van persoonsgegevens.'),
    'reservando': ('Reservando…', 'Booking…', 'Bezig…', 'Ta reserva…'),
    'escribe_nombre': ('Escribe tu nombre.', 'Please enter your name.', 'Vul je naam in.', 'Skirbi bo nomber.'),
    'escribe_whatsapp': ('Escribe tu WhatsApp (ej. {ej}).', 'Enter your WhatsApp (e.g. {ej}).', 'Vul je WhatsApp in (bv. {ej}).', 'Skirbi bo WhatsApp (p.e. {ej}).'),
    'escribe_direccion': ('Escribe la dirección del servicio.', 'Please enter the address.', 'Vul het adres in.', 'Skirbi e adres.'),
    'sin_conexion': ('Sin conexión. Inténtalo de nuevo.', 'No connection. Please try again.', 'Geen verbinding. Probeer opnieuw.', 'No tin conexion. Purba atrobe.'),
    'no_pudimos_reservar': ('No pudimos reservar. Inténtalo de nuevo.', "We couldn't book. Please try again.", 'Boeken mislukt. Probeer opnieuw.', 'Nos no por a reserva. Purba atrobe.'),
    'te_esperamos': ('¡Te esperamos, {nombre}!', 'See you soon, {nombre}!', 'Tot snel, {nombre}!', 'Nos ta warda bo, {nombre}!'),
    'cita_reservada': ('Tu cita quedó reservada.', 'Your appointment is booked.', 'Je afspraak staat vast.', 'Bo cita ta reserva.'),
    'dia': ('Día', 'Day', 'Dag', 'Dia'),
    'hora': ('Hora', 'Time', 'Tijd', 'Ora'),
    'google_calendar': ('Google Calendar', 'Google Calendar', 'Google Agenda', 'Google Calendar'),
    'apple_outlook': ('Apple / Outlook', 'Apple / Outlook', 'Apple / Outlook', 'Apple / Outlook'),
    'recordarme': ('Recordarme', 'Remind me', 'Herinner mij', 'Corda mi'),
    'recordatorios_activos': ('Recordatorios activos', 'Reminders on', 'Herinneringen aan', 'Recordatorio activo'),
    'no_se_pudo_activar': ('No se pudo activar', "Couldn't turn on", 'Kon niet inschakelen', 'No por a activa'),
    'ver_mis_citas': ('Ver mis citas', 'My bookings', 'Mijn afspraken', 'Mira mi citanan'),
    'tu_proxima_cita': ('Tu próxima cita', 'Your next appointment', 'Je volgende afspraak', 'Bo siguiente cita'),
    'x_con_y': ('{servicio} con {pro}', '{servicio} with {pro}', '{servicio} bij {pro}', '{servicio} cu {pro}'),
    'ics_alarma': ('Tu cita es en 1 hora', 'Your appointment is in 1 hour', 'Je afspraak is over 1 uur', 'Bo cita ta den 1 ora'),
    'enlace_copiado': ('Enlace copiado', 'Link copied', 'Link gekopieerd', 'Link copia'),

    # ── mis citas ──
    'proximas': ('Próximas', 'Upcoming', 'Komend', 'Siguiente'),
    'historial': ('Historial', 'History', 'Geschiedenis', 'Historia'),
    'sin_proximas': ('No tienes citas próximas.', 'No upcoming appointments.', 'Geen komende afspraken.', 'Bo no tin cita pronto.'),
    'reservar_ahora': ('Reservar ahora', 'Book now', 'Nu boeken', 'Reserva awor'),
    'mis_citas_vacio': ('Aquí verás tus citas cuando reserves desde este teléfono.', "You'll see your bookings here once you book from this phone.",
                        'Hier zie je je afspraken zodra je via deze telefoon boekt.', 'Aki bo ta mira bo citanan ora bo reserva for di e telefon aki.'),
    'cancelar': ('Cancelar', 'Cancel', 'Annuleren', 'Cancela'),
    'seguro': ('¿Seguro?', 'Sure?', 'Zeker?', 'Bo ta sigur?'),
    'calificar': ('Calificar', 'Rate', 'Beoordeel', 'Duna punto'),
    'cita_cancelada': ('Cita cancelada', 'Appointment cancelled', 'Afspraak geannuleerd', 'Cita cancela'),
    'no_se_pudo_cancelar': ('No se pudo cancelar', "Couldn't cancel", 'Annuleren mislukt', 'No por a cancela'),
    'estado_confirmada': ('Confirmada', 'Confirmed', 'Bevestigd', 'Confirma'),
    'estado_cancelada': ('Cancelada', 'Cancelled', 'Geannuleerd', 'Cancela'),
    'estado_completada': ('Completada', 'Done', 'Voltooid', 'Completa'),
    'volver_a': ('Volver a {negocio}', 'Back to {negocio}', 'Terug naar {negocio}', 'Bolbe na {negocio}'),

    # ── asistente ──
    'asistente': ('Asistente', 'Assistant', 'Assistent', 'Asistente'),
    'en_que_ayudo': ('¿En qué te ayudo?', 'How can I help?', 'Waarmee kan ik helpen?', 'Con mi por yuda bo?'),
    'asistente_hola': ('Hola 👋 Pregúntame lo que quieras sobre {negocio}: precios, horario, ubicación o si hay espacio para hoy.',
                       'Hi 👋 Ask me anything about {negocio}: prices, hours, location or availability today.',
                       'Hoi 👋 Vraag me alles over {negocio}: prijzen, openingstijden, locatie of plek vandaag.',
                       'Bon dia 👋 Puntra mi loke bo kier tocante {negocio}: prijs, orario, unda nos ta of si tin luga awe.'),
    'sug_precio': ('¿Cuánto cuesta un corte?', 'How much is a haircut?', 'Wat kost knippen?', 'Cuanto un corte ta costa?'),
    'sug_hoy': ('¿Hay espacio hoy?', 'Any time today?', 'Is er vandaag plek?', 'Tin luga awe?'),
    'sug_horario': ('¿Qué horario tienen?', 'What are your hours?', 'Wat zijn de openingstijden?', 'Ki orario boso tin?'),
    'sug_donde': ('¿Dónde quedan?', 'Where are you?', 'Waar zijn jullie?', 'Unda boso ta?'),
    'escribe_pregunta': ('Escribe tu pregunta…', 'Type your question…', 'Typ je vraag…', 'Skirbi bo pregunta…'),
    'reservar_x': ('Reservar {servicio}', 'Book {servicio}', 'Boek {servicio}', 'Reserva {servicio}'),
    'escribir_whatsapp': ('Escribir por WhatsApp', 'Message on WhatsApp', 'Stuur een WhatsApp', 'Manda WhatsApp'),
    'no_entendi': ('No te entendí bien, ¿puedes reformular?', "Sorry, I didn't get that. Could you rephrase?",
                   'Sorry, dat begreep ik niet. Kun je het anders zeggen?', "Despensa, mi no a compronde. Bo por bis'e diferente?"),

    # ── errores de la API ──
    'err_demasiados': ('Demasiados intentos. Espera unos minutos.', 'Too many attempts. Please wait a few minutes.',
                       'Te veel pogingen. Wacht een paar minuten.', 'Hopi intento. Warda un ratico.'),
    'err_datos': ('Datos incompletos', 'Missing information', 'Gegevens onvolledig', 'Falta informacion'),
    'err_nombre': ('Escribe tu nombre', 'Please enter your name', 'Vul je naam in', 'Skirbi bo nomber'),
    'err_telefono': ('Número inválido: usa {digitos} dígitos (ej. {ejemplo}) o el número internacional con +',
                     'Invalid number: use {digitos} digits (e.g. {ejemplo}) or your international number with +',
                     'Ongeldig nummer: gebruik {digitos} cijfers (bv. {ejemplo}) of je internationale nummer met +',
                     'Number invalido: usa {digitos} cifra (p.e. {ejemplo}) of bo number internacional cu +'),
    'promo_hasta': ('Hasta el {fecha}', 'Until {fecha}', 'Tot {fecha}', 'Te {fecha}'),
    'promocion': ('Promoción', 'Promotion', 'Actie', 'Promoshon'),
    'donde_te_atendemos': ('¿Dónde te atendemos?', 'Where should we serve you?', 'Waar mogen we je helpen?', 'Unda nos ta atendebo?'),
    'en_el_local': ('En el local', 'At our place', 'In de salon', 'Na nos lokal'),
    'en_el_local_sub': ('Vienes tú', 'You come to us', 'Jij komt naar ons', 'Bo ta bin cerca nos'),
    'en_tu_casa': ('A domicilio', 'At your place', 'Aan huis', 'Na cas'),
    'en_tu_casa_sub': ('Vamos a donde estés', 'We come to you', 'Wij komen naar jou', 'Nos ta bin unda bo ta'),
    'tu_direccion': ('Tu dirección', 'Your address', 'Jouw adres', 'Bo adres'),
    'buscar_dir_ph': ('Escribe tu dirección o barrio…', 'Type your address or area…', 'Typ je adres of wijk…', 'Skirbi bo adres of bario…'),
    'detalle_dir': ('Apto, torre, piso, indicaciones (opcional)', 'Apt, building, floor, directions (optional)',
                    'Appartement, gebouw, verdieping (optioneel)', 'Apartamento, edifisio, indikashon (opshonal)'),
    'recargo_domicilio': ('Recargo a domicilio', 'Home-service fee', 'Toeslag aan huis', 'Kargo pa bin na cas'),
    'sin_recargo': ('Sin recargo', 'No extra fee', 'Geen toeslag', 'Sin kargo extra'),
    'distancia_km': ('{km} km · ~{min} min', '{km} km · ~{min} min', '{km} km · ~{min} min', '{km} km · ~{min} min'),
    'fuera_de_zona': ('Esa dirección queda fuera de la zona de servicio ({km} km)', 'That address is outside our service area ({km} km)',
                      'Dat adres valt buiten ons servicegebied ({km} km)', 'E adres ei ta pafó di nos zona ({km} km)'),
    'elige_de_lista': ('Elige tu dirección de la lista de sugerencias', 'Please choose your address from the suggestions',
                       'Kies je adres uit de suggesties', 'Scoge bo adres for di e lista'),
    'sin_sugerencias': ('No encontramos esa dirección. Prueba con calle y número o el barrio.',
                        "We couldn't find that address. Try street and number or the area.",
                        'Adres niet gevonden. Probeer straat en nummer of de wijk.',
                        'Nos no a haña e adres ei. Purba cu caya y number of e bario.'),
    'calculando': ('Calculando…', 'Calculating…', 'Berekenen…', 'Ta calcula…'),
    'continuar': ('Continuar', 'Continue', 'Doorgaan', 'Sigui'),
    'total': ('Total', 'Total', 'Totaal', 'Total'),
    'cambiar': ('Cambiar', 'Change', 'Wijzigen', 'Cambia'),
    'tarifas_domicilio': ('Recargo según distancia', 'Fee by distance', 'Toeslag per afstand', 'Kargo segun distancia'),
    'hasta_km': ('Hasta {km} km', 'Up to {km} km', 'Tot {km} km', 'Te {km} km'),
    'local_y_domicilio': ('En el local y a domicilio', 'At our place and at yours', 'In de salon en aan huis', 'Na nos lokal y na cas'),
    'err_direccion': ('Escribe la dirección del servicio', 'Please enter the address', 'Vul het adres in', 'Skirbi e adres'),
    'err_fecha': ('Fecha inválida', 'Invalid date', 'Ongeldige datum', 'Fecha invalido'),
    'err_fecha_rango': ('Elige una fecha dentro de los próximos días', 'Please pick a date in the coming days',
                        'Kies een datum in de komende dagen', 'Scoge un fecha den e siguiente dianan'),
    'err_ocupado': ('Ese horario se acaba de ocupar. Elige otro.', 'That time was just taken. Please pick another.',
                    'Die tijd is net bezet. Kies een andere.', 'E ora ei a wordo tuma. Scoge otro.'),
    'err_servicio': ('Elige un servicio', 'Please choose a service', 'Kies een dienst', 'Scoge un servicio'),
    'err_no_cita': ('No encontramos esa cita activa', "We couldn't find that booking", 'Afspraak niet gevonden', 'Nos no a haya e cita ei'),
    'err_muchas_preguntas': ('Hiciste muchas preguntas seguidas. Espera un momento, por favor.', 'Too many questions in a row. Please wait a moment.',
                             'Te veel vragen achter elkaar. Wacht even.', 'Hopi pregunta seguido. Warda un ratico, por fabor.'),

    # ── mensajes al cliente (push y WhatsApp), en el idioma en que reservó ──
    'push_manana_titulo': ('Mañana es tu cita', 'Your appointment is tomorrow', 'Morgen is je afspraak', 'Mañan ta bo cita'),
    'push_manana': ('{nombre}, te esperamos mañana a las {hora} con {pro} ({servicio}). Si no puedes, cancélala desde aquí.',
                    "{nombre}, see you tomorrow at {hora} with {pro} ({servicio}). Can't make it? Cancel here.",
                    '{nombre}, tot morgen om {hora} bij {pro} ({servicio}). Lukt het niet? Annuleer hier.',
                    '{nombre}, nos ta warda bo mañan {hora} cu {pro} ({servicio}). Si bo no por, cancel’e aki.'),
    'push_1h_titulo': ('Tu cita es en 1 hora', 'Your appointment is in 1 hour', 'Je afspraak is over 1 uur', 'Bo cita ta den 1 ora'),
    'push_1h': ('{nombre}, {pro} te espera a las {hora} para {servicio}. ¡Nos vemos!', '{nombre}, {pro} will see you at {hora} for {servicio}. See you soon!',
                '{nombre}, {pro} verwacht je om {hora} voor {servicio}. Tot zo!', '{nombre}, {pro} ta warda bo {hora} pa {servicio}. Te ora!'),
    'push_calificar_titulo': ('¿Cómo te fue?', 'How was it?', 'Hoe was het?', 'Con tabata?'),
    'push_calificar': ('Gracias por elegir {negocio}. Califica tu experiencia con {pro}.', 'Thanks for choosing {negocio}. Rate your experience with {pro}.',
                       'Bedankt voor je bezoek aan {negocio}. Beoordeel je ervaring met {pro}.', 'Danki pa scoge {negocio}. Duna punto na bo experiencia cu {pro}.'),
    'push_cancelada_titulo': ('Tu cita fue cancelada', 'Your appointment was cancelled', 'Je afspraak is geannuleerd', 'Bo cita a wordo cancela'),
    'push_cancelada': ('{negocio} canceló tu cita de las {hora}. Reserva otro horario cuando quieras.', '{negocio} cancelled your {hora} appointment. Book another time whenever you like.',
                       '{negocio} heeft je afspraak van {hora} geannuleerd. Boek gerust een ander tijdstip.', '{negocio} a cancela bo cita di {hora}. Reserva otro ora ora bo kier.'),
    'recordatorio_wa': ('Hola {nombre} 👋 Te recordamos tu cita en {negocio}: {fecha} a las {hora}{lugar} con {pro} ({servicio}). Si necesitas cancelar, puedes hacerlo aquí: {enlace} ¡Te esperamos!',
                        'Hi {nombre} 👋 Reminder of your appointment at {negocio}: {fecha} at {hora}{lugar} with {pro} ({servicio}). Need to cancel? You can do it here: {enlace} See you soon!',
                        'Hoi {nombre} 👋 Herinnering aan je afspraak bij {negocio}: {fecha} om {hora}{lugar} bij {pro} ({servicio}). Annuleren kan hier: {enlace} Tot dan!',
                        'Bon dia {nombre} 👋 Nos ta corda bo di bo cita na {negocio}: {fecha} {hora}{lugar} cu {pro} ({servicio}). Si bo mester cancela, bo por hasi’e aki: {enlace} Nos ta warda bo!'),
    'en_lugar': (' en {lugar}', ' at {lugar}', ' op {lugar}', ' na {lugar}'),

    # ── inicio ──
    'inicio_titulo': ('Tu próxima cita, <em>en cuatro toques.</em>', 'Your next appointment, <em>in four taps.</em>',
                      'Je volgende afspraak, <em>in vier tikken.</em>', 'Bo siguiente cita, <em>den cuater toke.</em>'),
    'inicio_sub': ('Elige el lugar, el servicio, quién te atiende y la hora. Sin llamadas, sin esperar respuesta.',
                   'Pick the place, the service, who you want and the time. No calls, no waiting.',
                   'Kies de zaak, de dienst, bij wie en het tijdstip. Niet bellen, niet wachten.',
                   'Scoge e luga, e servicio, ken ta atende bo y e ora. Sin yama, sin warda.'),
    'buscar_negocio': ('Busca una barbería, un salón…', 'Search a barber, a salon…', 'Zoek een kapper, een salon…', 'Busca un barberia, un salon…'),
    'soy_negocio': ('Soy un negocio', "I'm a business", 'Ik ben een bedrijf', 'Mi ta un negoshi'),
    'mi_panel': ('Mi panel', 'My panel', 'Mijn paneel', 'Mi panel'),
    'reserva_ahora': ('Reserva ahora', 'Book now', 'Nu boeken', 'Reserva awor'),
    'sin_resultados': ('No encontramos negocios con ese nombre.', 'No businesses found.', 'Geen bedrijven gevonden.', 'No a haya ningun negoshi.'),
}

_INDICE = {'es': 0, 'en': 1, 'nl': 2, 'pap': 3}

# Vocabulario del profesional por tipo de negocio e idioma: (singular, plural, título de la sección de equipo)
_VOCAB = {
    'barberia': {'es': ('barbero', 'barberos', 'Nuestros barberos'), 'en': ('barber', 'barbers', 'Our barbers'),
                 'nl': ('kapper', 'kappers', 'Onze kappers'), 'pap': ('barbero', 'barberonan', 'Nos barberonan')},
    'peluqueria': {'es': ('estilista', 'estilistas', 'Nuestros estilistas'), 'en': ('stylist', 'stylists', 'Our stylists'),
                   'nl': ('stylist', 'stylisten', 'Onze stylisten'), 'pap': ('estilista', 'estilistanan', 'Nos estilistanan')},
    'spa_unas': {'es': ('manicurista', 'manicuristas', 'Nuestro equipo'), 'en': ('nail artist', 'nail artists', 'Our team'),
                 'nl': ('nagelstyliste', 'nagelstylistes', 'Ons team'), 'pap': ('manicurista', 'manicuristanan', 'Nos team')},
    'tattoo': {'es': ('artista', 'artistas', 'Nuestros artistas'), 'en': ('artist', 'artists', 'Our artists'),
               'nl': ('artiest', 'artiesten', 'Onze artiesten'), 'pap': ('artista', 'artistanan', 'Nos artistanan')},
}
_VOCAB_DEFECTO = {'es': ('profesional', 'profesionales', 'Nuestro equipo'), 'en': ('professional', 'professionals', 'Our team'),
                  'nl': ('professional', 'professionals', 'Ons team'), 'pap': ('profesional', 'profesionalnan', 'Nos team')}

_TIPOS = {
    'barberia': ('Barbería', 'Barbershop', 'Barbershop', 'Barberia'),
    'peluqueria': ('Peluquería', 'Hair salon', 'Kapsalon', 'Peluqueria'),
    'spa_unas': ('Spa de uñas', 'Nail spa', 'Nagelstudio', 'Spa di nail'),
    'estetica': ('Estética', 'Beauty', 'Schoonheid', 'Estetica'),
    'consultorio': ('Consultorio', 'Clinic', 'Praktijk', 'Consultorio'),
    'gimnasio': ('Gimnasio', 'Gym', 'Sportschool', 'Gym'),
    'yoga': ('Yoga', 'Yoga', 'Yoga', 'Yoga'),
    'masajes': ('Masajes', 'Massage', 'Massage', 'Masahe'),
    'tattoo': ('Tattoo', 'Tattoo', 'Tattoo', 'Tattoo'),
    'alquiler_vehiculos': ('Alquiler de vehículos', 'Car rental', 'Autoverhuur', 'Hiramento di auto'),
    'renta_autos': ('Renta de autos', 'Car rental', 'Autoverhuur', 'Hiramento di auto'),
}


def normalizar(codigo):
    codigo = (codigo or '').strip().lower().replace('_', '-')
    if codigo in IDIOMAS:
        return codigo
    if codigo.startswith('pap'):
        return 'pap'
    base = codigo.split('-')[0]
    return base if base in IDIOMAS else None


def _del_navegador(permitidos):
    try:
        for codigo, _calidad in request.accept_languages:
            idioma = normalizar(codigo)
            if idioma and idioma in permitidos:
                return idioma
    except Exception:
        pass
    return None


def idioma_actual(permitidos=None):
    """Idioma de la solicitud. ``permitidos``: idiomas que ofrece el negocio (None = todos)."""
    if not has_request_context():
        return DEFECTO
    permitidos = list(permitidos or IDIOMAS)
    for candidato in (request.args.get('lang'), request.cookies.get(COOKIE)):
        idioma = normalizar(candidato)
        if idioma and idioma in permitidos:
            return idioma
    return _del_navegador(permitidos) or (permitidos[0] if permitidos else DEFECTO)


def fijar(idioma):
    """Fija el idioma de esta solicitud (lo usan t(), las fechas y las horas)."""
    if has_request_context():
        g.idioma = idioma if idioma in IDIOMAS else DEFECTO


def actual():
    """Idioma fijado para esta solicitud con fijar(); si no se fijó (paneles del equipo, tareas), español."""
    if has_request_context() and getattr(g, 'idioma', None):
        return g.idioma
    return DEFECTO


def t(clave, idioma=None, **valores):
    fila = _T.get(clave)
    if not fila:
        return clave
    texto = fila[_INDICE.get(idioma or actual(), 0)] or fila[0]
    return texto.format(**valores) if valores else texto


def textos(idioma=None):
    """Todos los textos en un idioma (para el JavaScript del navegador)."""
    i = _INDICE.get(idioma or actual(), 0)
    return {clave: (fila[i] or fila[0]) for clave, fila in _T.items()}


def vocabulario(tipo, idioma=None):
    fila = _VOCAB.get(tipo, _VOCAB_DEFECTO).get(idioma or actual()) or _VOCAB_DEFECTO['es']
    return {'pro': fila[0], 'pros': fila[1], 'equipo': fila[2]}


def tipo_legible(tipo, idioma=None):
    fila = _TIPOS.get(tipo)
    return fila[_INDICE.get(idioma or actual(), 0)] if fila else ''


def dias_cortos(idioma=None):
    return DIAS_CORTOS[idioma or actual()]


def dias_largos(idioma=None):
    return DIAS_LARGOS[idioma or actual()]


def meses_cortos(idioma=None):
    return MESES_CORTOS[idioma or actual()]


def meses_largos(idioma=None):
    return MESES_LARGOS[idioma or actual()]


def fecha_larga(d, idioma=None):
    """date -> 'Sábado 28 de noviembre' / 'Saturday, November 28' / 'zaterdag 28 november' / 'Diasabra 28 di november'."""
    idioma = idioma or actual()
    dia, mes = DIAS_LARGOS[idioma][d.weekday()], MESES_LARGOS[idioma][d.month - 1]
    if idioma == 'en':
        return f'{dia}, {mes} {d.day}'
    if idioma == 'nl':
        return f'{dia} {d.day} {mes}'
    if idioma == 'pap':
        return f'{dia} {d.day} di {mes}'
    return f'{dia} {d.day} de {mes}'


def hora(minutos, idioma=None):
    """Minutos desde medianoche -> hora legible en el idioma (neerlandés en 24 h)."""
    idioma = idioma or actual()
    h, m = divmod(int(minutos), 60)
    if idioma == 'nl':
        return f'{h:02d}:{m:02d}'
    h12 = h % 12 or 12
    if idioma == 'es':
        return f"{h12}:{m:02d} {'a. m.' if h < 12 else 'p. m.'}"
    return f"{h12}:{m:02d} {'AM' if h < 12 else 'PM'}"


def del_negocio(texto, traducciones, idioma=None):
    """Traduce un texto escrito por el negocio con su mapa de traducciones (si no hay, queda igual)."""
    idioma = idioma or actual()
    if not texto or idioma == 'es' or not isinstance(traducciones, dict):
        return texto
    mapa = traducciones.get(idioma) or {}
    return mapa.get(texto) or mapa.get(str(texto).strip()) or texto
