import base64
import calendar
import datetime
import hashlib
import io
import json
import os
import re
import time
import unicodedata
from urllib.parse import urljoin, urlparse

import feedparser
import requests
from bs4 import BeautifulSoup
from PIL import Image, ImageDraw, ImageEnhance, ImageFont, ImageOps, ImageStat

BOT_TOKEN = os.environ.get("BOT_TOKEN", "").strip()
CHAT_ID = os.environ.get("CHAT_ID", "").strip()
IMGBB_KEY = os.environ.get("IMGBB_KEY", "").strip()
API_KEY_NOTICIAS = os.environ.get("NOTICIAS", "").strip()
GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "").strip()
GITHUB_REPOSITORY = os.environ.get("GITHUB_REPOSITORY", "").strip()

HISTORIAL = "enviadas.json"
FUENTE_PATH = "Anton-Regular.ttf"

# Almacenamiento de imágenes públicas (rama huérfana dedicada en GitHub)
MEDIA_BRANCH = "media"
MEDIA_RETENCION_HORAS = 72
MEDIA_MAX_ARCHIVOS = 140

# Parámetros de publicación y frescura
MAX_POSTS_POR_CORRIDA = 4
MAX_ENTRADAS_POR_FEED = 10
MAX_EDAD_NOTICIA_HORAS = 18
PUNTAJE_MINIMO_PUBLICACION = 20

# Feeds directos de medios chilenos (con foco en Nacional y Política)
# Cada tupla: (nombre_medio, url_feed, modo_seccion, prioridad_fuente)
# modo_seccion:
#   "estricto_nacional": feed ya es de sección Nacional/País (igual pasa por filtros)
#   "estricto_politica": feed ya es de sección Política (igual pasa por filtros)
#   "mixto": feed general; exige coincidencia de ruta/tema Nacional o Política
FEEDS = [
    ("BioBioChile", "https://www.biobiochile.cl/lista/categorias/nacional/rss", "estricto_nacional", 10),
    ("Cooperativa", "https://www.cooperativa.cl/noticias/stat/rss/rss_pais.xml", "estricto_nacional", 10),
    ("La Tercera", "https://www.latercera.com/arc/outboundfeeds/rss/?outputType=xml", "mixto", 9),
    ("T13 Política", "https://www.t13.cl/rss/politica", "estricto_politica", 9),
    ("T13 Nacional", "https://www.t13.cl/rss/nacional", "estricto_nacional", 9),
    ("24Horas Política", "https://www.24horas.cl/rss/politica.xml", "estricto_politica", 8),
    ("24Horas Nacional", "https://www.24horas.cl/rss/nacional.xml", "estricto_nacional", 8),
    ("El Mostrador País", "https://www.elmostrador.cl/noticias/pais/feed/", "estricto_nacional", 8),
    ("El Mostrador", "https://www.elmostrador.cl/destacado/feed/", "mixto", 7),
    ("CNN Chile", "https://www.cnnchile.com/feed/", "mixto", 8),
    ("ADN Radio", "https://www.adnradio.cl/feed/", "mixto", 7),
]

# Feeds auxiliares SOLO para medir tendencias reales en Chile (no se scrapean sus URLs)
TRENDING_SIGNAL_FEEDS = [
    ("Google News Top CL", "https://news.google.com/rss?hl=es-419&gl=CL&ceid=CL:es-419", 40),
    (
        "Google News Política CL",
        "https://news.google.com/rss/search?q=(Chile+OR+gobierno+OR+congreso+OR+ministro+OR+senado)+when:4h&hl=es-419&gl=CL&ceid=CL:es-419",
        30,
    ),
    ("Google Trends CL", "https://trends.google.com/trending/rss?geo=CL", 35),
]

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "es-CL,es;q=0.9",
}

PALABRAS_LOGO_O_BASURA = (
    "logo", "favicon", "avatar", "icon", "sprite", "banner", "default",
    "placeholder", "revuelvo", "google", "brand", "watermark", "blank",
    "pixel", "spacer", "share-default", "og-default", "no-image",
)

# ============================================================================
# FILTROS ESTRICTOS: SOLO NACIONAL (CHILE) Y POLÍTICA
# ============================================================================

RUTAS_EXCLUIDAS = (
    # Deportes
    "/deportes/", "/el-deportivo/", "/futbol/", "/tenis/", "/basquetbol/",
    "/motores/", "/f1/", "/automovilismo/", "/ciclismo/", "/olimpicos/",
    # Cine, películas, TV, espectáculos, música, cultura, lifestyle
    "/culto/", "/espectaculos/", "/entretencion/", "/cine/", "/peliculas/",
    "/series/", "/television/", "/tv/", "/musica/", "/farandula/", "/paula/",
    "/magazine/", "/tendencias/", "/tiempo-libre/", "/vida-actual/",
    "/mouse/", "/gamer/", "/videojuegos/", "/tecnologia/", "/radar-ia/",
    "/panoramas/", "/cultura/", "/braga/", "/glamorama/", "/practico/",
    "/horoscopo/", "/recetas/", "/gastronomia/", "/viajes/", "/autos/",
    "/mtonline/", "/sustentabilidad/", "/lt-board/", "/corporativo/",
    "/branded/", "/contenido-patrocinado/", "/sociales/", "/salud-y-bienestar/",
    # Internacional puro
    "/mundo/", "/internacional/", "/global/", "/ee-uu/", "/europa/",
    "/medio-oriente/", "/latinoamerica/", "/asia/", "/africa/",
    # Opinión, columnas, cartas, servicios menores, multimedia suelta
    "/opinion/", "/cartas-al-director/", "/editorial/", "/columnas/",
    "/blogs/", "/servicios/", "/videos/", "/podcast/", "/galerias/",
)

DOMINIOS_EXCLUIDOS = (
    "dsports", "espn.", "redgol.", "alairelibre.", "encancha.",
    "bolavip.", "tntsports.", "as.com", "marca.com", "ole.com.ar",
    "tycsports.", "lacuarta.com/espectaculos", "glamorama.", "fmdos.",
    "rockandpop.", "los40.", "concierto.cl", "futuro.cl", "pudahuel.cl",
)

RUTAS_PERMITIDAS_POLITICA = (
    "/politica/", "/gobierno/", "/congreso/", "/elecciones/", "/presidenciales/",
)

RUTAS_PERMITIDAS_NACIONAL = (
    "/nacional/", "/pais/", "/regiones/", "/justicia/", "/seguridad/",
    "/region-metropolitana/", "/region-de-", "/chile/",
)

PATRONES_DEPORTES = re.compile(
    r"\b("
    r"futbol|futbolista|futbolistas|gol|goles|goleada|goleador|doblete|hat-trick|"
    r"liga de primera|campeonato nacional|primera division|segunda division|ascenso|descenso|"
    r"copa chile|copa libertadores|copa sudamericana|champions league|europa league|"
    r"premier league|la liga|serie a|bundesliga|ligue 1|sudamericano sub-?20|sub-?20|sub-?17|"
    r"mundial de futbol|clasificatorias|eliminatorias|seleccion chilena|la roja|"
    r"anfp|conmebol|fifa|uefa|colo-?colo|universidad de chile|la u|universidad catolica|la uc|"
    r"audax italiano|palestino|coquimbo unido|huachipato|cobresal|everton|nublense|"
    r"union espanola|union la calera|cobreloa|wanderers|o'higgins|deportes iquique|"
    r"deportes la serena|deportes concepcion|curico unido|magallanes|san marcos de arica|"
    r"superclasico|clasico universitario|fichaje|fichajes|refuerzo|refuerzos|"
    r"director tecnico|dt|entrenador|delantero|arquero|portero|volante|zaguero|defensa central|"
    r"penal|penales|tarjeta roja|expulsion|var|arbitro|arbitraje|estadio|cancha|"
    r"partido|torneo|campeonato|bolilleros|fixture|amistoso|pretemporada|puntero|liderato|"
    r"tenis|tenista|atp|wta|challenger|grand slam|roland garros|wimbledon|us open|australian open|"
    r"copa davis|tabilo|jarry|garin|barrios vera|djokovic|alcaraz|sinner|nadal|federer|"
    r"basquetbol|baloncesto|nba|nfl|mlb|nhl|formula 1|f1|motogp|rally|dakar|"
    r"boxeo|ufc|mma|ciclismo|natacion|atletismo|maraton|triatlon|rugby|voleibol|hockey|golf|"
    r"juegos olimpicos|panamericanos|parapanamericanos|paralimpicos|deporte|deportes|deportivo|deportista|"
    r"crystal palace|liverpool|arsenal|tottenham|chelsea|manchester united|manchester city|"
    r"barcelona|real madrid|atletico de madrid|sevilla|betis|elche|osasuna|real sociedad|"
    r"boca juniors|river plate|rosario central|racing|independiente|newell's|newells|inter miami|"
    r"messi|cristiano ronaldo|mbappe|haaland|yamal|alexis sanchez|arturo vidal|claudio bravo|"
    r"dario osorio|gabriel suazo|lucas cepeda|vicente pizarro|carlos palacios|marcelo salas|"
    r"zamorano|pellegrini|berizzo|coudet|gareca|"
    r"maripan|brereton|mourinho|pochettino|rashford|gedeon diaz"
    r")\b",
    re.IGNORECASE,
)

PATRONES_CINE_ENTRETENCION = re.compile(
    r"\b("
    r"pelicula|peliculas|cine|cines|cineasta|taquilla|cartelera|estreno|estrenos|"
    r"trailer|premios oscar|oscar|globos de oro|globo de oro|emmy|grammy|bafta|"
    r"festival de cannes|sundance|venecia|netflix|disney\+|hbo|max|amazon prime|prime video|"
    r"apple tv|paramount\+|crunchyroll|streaming|serie|series|miniserie|temporada|capitulo|episodio|"
    r"telenovela|teleserie|reality|gran hermano|tierra brava|mundos opuestos|palacio de la risa|"
    r"matinal|farandula|espectaculo|espectaculos|celebridad|celebridades|famoso|famosos|"
    r"actor|actriz|actores|reparto|elenco|director de cine|guionista|documental|"
    r"avengers|vengadores|marvel|dc comics|star wars|hollywood|pixar|disney|warner|universal pictures|"
    r"anime|manga|cosplay|videojuego|videojuegos|gamer|playstation|ps5|xbox|nintendo|steam|"
    r"concierto|conciertos|recital|recitales|festival de vina|lollapalooza|rock fest|"
    r"banda de rock|cantante|solista|album|disco|cancion|videoclip|gira musical|spotify|"
    r"sinfonica|orquesta|pianista|violinista|opera|ballet|teatro|obra de teatro|"
    r"feria del libro|furia del libro|novela literaria|poeta|poesia|exposicion de arte|"
    r"horoscopo|signo zodiacal|astrologia|tarot|receta|recetas|gastronomia|restaurante|"
    r"influencer|tiktoker|youtuber|viral de tiktok|reto viral|memes|panorama|panoramas|"
    r"hablemos de amor|amor de verano|amores de verano|vida en pareja|consejos de pareja|"
    r"relaciones de pareja|infidelidad|revolucion sexual|sexualidad|autoayuda|psicoanalista|"
    r"habitos alimenticios|bajar de peso|menor peso|sueno mas reparador|dormir mejor|"
    r"harry potter|cultura pop|moda|belleza|maquillaje|skincare|decoracion del hogar"
    r")\b",
    re.IGNORECASE,
)

PATRONES_RELLENO_Y_SERVICIO = re.compile(
    r"("
    r"donde y a que hora ver|a que hora juega|en vivo:|minuto a minuto|"
    r"asi funciona la red de metro|como funcionara el metro|pronostico del tiempo|"
    r"pronostico para las fiestas|el tiempo hoy|tiempo en santiago|resultados del kino|resultados del loto|"
    r"polla chilena|efemerides|santoral|carta al director|cartas al director|"
    r"columna de opinion|horoscopo de hoy|feriados de \d{4}|cambio de hora|"
    r"un ano buscando trabajo"
    r")",
    re.IGNORECASE,
)

PATRONES_POLITICA = re.compile(
    r"\b("
    r"presidente|presidenta|presidencia|presidencial|la moneda|gobierno|ejecutivo|"
    r"ministro|ministra|ministerio|subsecretario|subsecretaria|gabinete|voceria|vocero|vocera|"
    r"congreso|senado|senador|senadora|camara de diputados|camara baja|diputado|diputada|"
    r"parlamentario|parlamentaria|parlamentarios|comision de|proyecto de ley|reforma|"
    r"ley de 40 horas|40 horas|ley corta|ley naim|acusacion constitucional|interpelacion|"
    r"comision investigadora|veto presidencial|decreto|constitucion|constitucional|"
    r"servel|eleccion|elecciones|plebiscito|primaria|primarias|pacto electoral|oficialismo|oposicion|"
    r"partido politico|chile vamos|udi|rn|renovacion nacional|evopoli|republicano|republicanos|"
    r"partido republicano|partido nacional libertario|pnl|frente amplio|partido socialista|ps|"
    r"ppd|partido comunista|pc|democracia cristiana|dc|pdg|partido de la gente|amarillos|democratas|"
    r"kast|boric|schalper|toha|matthei|parisi|kaiser|jara|rincon|mirosevic|paulina nunez|"
    r"longueira|vallejo|marcel|grau|montes|cordero|quiroz|poduje|rabat|macaya|chahuan|"
    r"encuesta cadem|cadem|encuesta criteria|criteria|encuesta cep|aprobacion|desaprobacion|"
    r"contraloria|tribunal constitucional|cancilleria|relaciones exteriores|"
    r"alcalde|alcaldesa|gobernador|gobernadora|municipalidad|municipio|concejo municipal|"
    r"delegado presidencial|delegada presidencial|seremi|indulto|corrupcion|caso convenios|caso audio|sqm"
    r")\b",
    re.IGNORECASE,
)

PATRONES_NACIONAL_CHILE = re.compile(
    r"\b("
    r"chile|chileno|chilena|chilenos|chilenas|santiago|region metropolitana|valparaiso|"
    r"vina del mar|concepcion|biobio|araucania|temuco|antofagasta|atacama|copiapo|coquimbo|"
    r"la serena|o'higgins|rancagua|maule|talca|nuble|chillan|los rios|valdivia|los lagos|"
    r"puerto montt|aysen|coyhaique|magallanes|punta arenas|arica|tarapaca|iquique|"
    r"las condes|lo barnechea|providencia|nunoa|maipu|puente alto|la florida|la cisterna|"
    r"talagante|canete|playa ancha|pucon|angol|colchane|lampa|san bernardo|estacion central|"
    r"carabineros|pdi|policia de investigaciones|fiscalia|ministerio publico|fiscal nacional|"
    r"corte suprema|corte de apelaciones|poder judicial|tribunal|formalizacion|formaliza|"
    r"prision preventiva|imputado|imputados|condena|condenan|detenido|detienen|operativo|"
    r"narcotrafico|crimen organizado|tren de aragua|homicidio|femicidio|parricidio|sicariato|"
    r"encerrona|portonazo|ataque incendiario|atentado|gendarmeria|armada de chile|ejercito|fach|"
    r"senapred|shoa|alerta roja|alerta amarilla|alerta sanitaria|emergencia|sistema frontal|"
    r"incendio forestal|incendio|sismo|temblor|terremoto|tsunami|corte de luz|corte de agua|"
    r"derrame|contaminante|contaminacion|los bronces|rio mapocho|rio san francisco|anglo american|"
    r"sma|superintendencia|sernageomin|minsal|mineduc|mop|ministerio de transportes|"
    r"metro de santiago|efe|transantiago|red movilidad|aeropuerto de santiago|"
    r"sernac|sii|tesoreria|banco central|ipc|imacec|inflacion|desempleo|empleo|crisis laboral|"
    r"sueldo minimo|salario|remuneraciones|subsidio|bono|afp|pension|pensiones|isapre|fonasa|"
    r"licencias medicas|codelco|enap|enel|cge|aguas andinas|paro nacional|movilizacion|huelga|"
    r"sindicato|anef|cut|colegio de profesores|colegio medico|indh|migracion|reforma migratoria|"
    r"frontera|paso los libertadores|cepal|pais|nacional"
    r")\b",
    re.IGNORECASE,
)

PATRONES_INTERNACIONAL_PURO = re.compile(
    r"\b("
    r"ucrania|rusia|kremlin|zelenski|putin|gaza|hamas|israel|netanyahu|iran|libano|siria|"
    r"yemen|corea del norte|taiwan|california|texas|nueva york|washington|casa blanca|pentagono|"
    r"donald trump|trump|joe biden|biden|milei|bullrich|argentina|buenos aires|corralito|"
    r"mexico|tapachula|sheinbaum|haiti|carrefour|venezuela|maduro|colombia|petro|peru|bolivia|"
    r"brasil|lula|ecuador|espana|madrid|cataluna|vox|francia|macron|alemania|reino unido|"
    r"londres|italia|china|beijing|pekin|japon|tokio|india|europa|union europea|otan|onu"
    r")\b",
    re.IGNORECASE,
)

PATRONES_ALTO_IMPACTO = re.compile(
    r"\b("
    r"reforma|proyecto de ley|ley|la moneda|presidente|ministro|ministra|renuncia|destituye|"
    r"acusacion constitucional|congreso|senado|corte suprema|fiscalia|formaliza|prision preventiva|"
    r"alerta roja|alerta sanitaria|paralizacion|paralizar|emergencia|derrame|contaminacion|"
    r"paro|huelga|desempleo|sueldo|subsidio|bono|pensiones|inflacion|encuesta|criteria|cadem|"
    r"ataque incendiario|femicidio|homicidio|crimen organizado|caso audio|corrupcion|fraude"
    r")\b",
    re.IGNORECASE,
)

STOPWORDS_ES = {
    "el", "la", "los", "las", "un", "una", "unos", "unas", "de", "del", "al", "en",
    "por", "para", "con", "sin", "sobre", "tras", "ante", "bajo", "entre", "desde",
    "hasta", "hacia", "contra", "segun", "que", "como", "cuando", "donde", "quien",
    "cual", "este", "esta", "estos", "estas", "ese", "esa", "eso", "sus", "su", "nos",
    "mas", "menos", "muy", "pero", "sino", "porque", "aunque", "tambien", "solo",
    "ser", "fue", "son", "sera", "sido", "esta", "estan", "tiene", "tienen", "hace",
    "dice", "dijo", "pide", "piden", "tras", "nuevo", "nueva", "nuevos", "hoy", "ayer",
    "ano", "anos", "dia", "dias", "mes", "meses", "mil", "millones", "dos", "tres",
    "chile", "pais", "nacional", "noticia", "noticias", "ultimas", "video", "vivo",
}


# ============================================================================
# UTILIDADES DE TEXTO E HISTORIAL ORDENADO
# ============================================================================


def normalizar_texto(texto):
    """Convierte a minúsculas sin tildes y con espacios colapsados."""
    if not texto:
        return ""
    nfkd = unicodedata.normalize("NFKD", texto)
    sin_tildes = "".join(c for c in nfkd if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", sin_tildes).strip().lower()


def extraer_tokens_clave(texto):
    """Extrae tokens significativos (>=3 letras o cifras >=2 dígitos) para agrupar noticias."""
    norm = normalizar_texto(texto)
    palabras = re.findall(r"[a-z]{3,}|\d{2,}", norm)
    return {p for p in palabras if p not in STOPWORDS_ES}


def tokens_desde_url(url):
    """Extrae palabras clave del slug de una URL para detectar duplicados entre medios."""
    try:
        path = urlparse(url).path
        partes = [p for p in path.split("/") if p and not re.fullmatch(r"\d+", p)]
        if not partes:
            return set()
        # El slug suele ser el segmento más largo
        slug = max(partes, key=len)
        slug = re.sub(r"\.(html?|shtml|php)$", "", slug)
        return extraer_tokens_clave(slug.replace("-", " ").replace("_", " "))
    except Exception:
        return set()


def similitud_jaccard(tokens_a, tokens_b):
    if not tokens_a or not tokens_b:
        return 0.0
    inter = len(tokens_a & tokens_b)
    if inter == 0:
        return 0.0
    union = len(tokens_a | tokens_b)
    return inter / union


def son_misma_noticia(tokens_a, tokens_b):
    if not tokens_a or not tokens_b:
        return False
    inter = len(tokens_a & tokens_b)
    if inter >= 4:
        return True
    jac = similitud_jaccard(tokens_a, tokens_b)
    if inter >= 3 and jac >= 0.30:
        return True
    min_len = min(len(tokens_a), len(tokens_b))
    if min_len >= 4 and (inter / min_len) >= 0.55:
        return True
    return False


def limpiar_titulo(titulo):
    texto = re.sub(r"\s+", " ", titulo or "").strip()
    # Quitar etiquetas prefijo como [VIDEO], (EN VIVO), etc.
    texto = re.sub(r"^[\[\(]\s*(?:video|audio|en vivo|fotos?|galeria|urgente)\s*[\]\)]\s*[:\-–]?\s*", "", texto, flags=re.IGNORECASE)
    # Quitar sufijos conocidos de medios
    texto = re.split(
        r"\s+[\|\-–—]\s+(?:"
        r"Cooperativa(?:\.cl)?|BioBioChile|BioBio|T13|Teletrece|EMOL|La Tercera|"
        r"24Horas(?:\.cl)?|TVN|Meganoticias|CHV Noticias|Chilevisi[oó]n|"
        r"ADN(?:\s+Radio)?|CNN Chile|El Mostrador|Google News|Diario Financiero|"
        r"El Mercurio|La Cuarta|Publimetro|The Clinic|Ex-Ante|Interferencia|"
        r"Radio Universidad de Chile|El Dinamo|El Dínamo|El Desconcierto|El Ciudadano|"
        r"El Observatodo|El MagallaNews|El Ping[uü]ino|DSports|NOST[ÁA]LGICA.*"
        r").*$",
        texto,
        flags=re.IGNORECASE,
    )[0]
    # Quitar sufijo genérico corto tipo " - NombreMedio" al final (típico de Google News)
    match_generico = re.match(r"^(.{30,}?)\s+[\|\-–—]\s+([A-ZÁÉÍÓÚÑ][\wÁÉÍÓÚÑáéíóúñ.\s]{1,28})$", texto)
    if match_generico:
        sufijo = match_generico.group(2).strip()
        if len(sufijo.split()) <= 3 and not re.search(r"\d{2,}", sufijo):
            texto = match_generico.group(1).strip()
    return texto.strip(" -–—|")


def cargar_historial():
    """Carga enviadas.json preservando el orden cronológico de inserción."""
    if os.path.exists(HISTORIAL):
        try:
            with open(HISTORIAL, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, list):
                    vistos = set()
                    ordenados = []
                    for item in data:
                        if isinstance(item, str) and item and item not in vistos:
                            vistos.add(item)
                            ordenados.append(item)
                    return ordenados, vistos
        except Exception:
            pass
    return [], set()


def guardar_historial(lista_ordenada):
    """Guarda las últimas 500 URLs en orden estable para evitar conflictos de git y reenvíos."""
    recorte = lista_ordenada[-500:]
    with open(HISTORIAL, "w", encoding="utf-8") as f:
        json.dump(recorte, f, indent=2, ensure_ascii=False)
        f.write("\n")


# ============================================================================
# FILTRO ESTRICTO DE TEMÁTICA (SOLO NACIONAL Y POLÍTICA)
# ============================================================================


def clasificar_y_filtrar_noticia(titulo, url, resumen="", categorias_rss=None, modo_seccion="mixto"):
    """
    Evalúa si una noticia corresponde estrictamente a POLÍTICA o NACIONAL (Chile).
    Descarta deportes, películas/series/espectáculos, internacional puro y relleno.

    Retorna: (aceptada: bool, categoria: str, motivo: str)
    """
    titulo_limpio = limpiar_titulo(titulo)
    url_baja = (url or "").lower()
    path_bajo = urlparse(url_baja).path
    cats_texto = " ".join(categorias_rss or [])

    # 1. Exclusión inmediata por dominio o ruta de sección
    if any(dom in url_baja for dom in DOMINIOS_EXCLUIDOS):
        return False, "", "dominio_excluido"
    if any(ruta in path_bajo for ruta in RUTAS_EXCLUIDAS):
        return False, "", "seccion_excluida"

    titulo_norm = normalizar_texto(titulo_limpio)
    cats_norm = normalizar_texto(cats_texto)
    resumen_norm = normalizar_texto(resumen[:400])
    texto_cabecera = f"{titulo_norm} {cats_norm}"
    texto_completo = f"{titulo_norm} {cats_norm} {resumen_norm}"

    # 2. Exclusión estricta por temática prohibida (deportes, cine/TV/espectáculos, relleno)
    if PATRONES_DEPORTES.search(texto_cabecera):
        return False, "", "deportes"
    if PATRONES_CINE_ENTRETENCION.search(texto_cabecera):
        return False, "", "cine_o_entretencion"
    if PATRONES_RELLENO_Y_SERVICIO.search(texto_cabecera):
        return False, "", "relleno_o_servicio"

    # También revisar el resumen si tiene alta densidad deportiva o de cine/espectáculos
    if len(PATRONES_DEPORTES.findall(resumen_norm)) >= 2:
        return False, "", "deportes_en_resumen"
    if len(PATRONES_CINE_ENTRETENCION.findall(resumen_norm)) >= 2:
        return False, "", "cine_en_resumen"

    # 3. Verificar si es internacional puro sin vínculo con Chile
    es_ruta_politica = any(r in path_bajo for r in RUTAS_PERMITIDAS_POLITICA)
    es_ruta_nacional = any(r in path_bajo for r in RUTAS_PERMITIDAS_NACIONAL)
    tiene_politica = bool(PATRONES_POLITICA.search(texto_completo))
    tiene_nacional = bool(PATRONES_NACIONAL_CHILE.search(texto_completo))

    if PATRONES_INTERNACIONAL_PURO.search(titulo_norm):
        # Solo aceptar si menciona explícitamente a Chile o política chilena en el titular
        menciona_chile_titular = bool(
            re.search(
                r"\b(chile|chileno|chilena|chilenos|la moneda|cancilleria|santiago|boric|kast|congreso chileno)\b",
                titulo_norm,
            )
        )
        if not menciona_chile_titular:
            return False, "", "internacional_sin_chile"

    # 4. Confirmación positiva (Whitelist): debe ser claramente POLÍTICA o NACIONAL
    if es_ruta_politica or modo_seccion == "estricto_politica":
        return True, "POLÍTICA", "ok_politica_seccion"

    if tiene_politica and (es_ruta_nacional or modo_seccion == "estricto_nacional" or tiene_nacional):
        return True, "POLÍTICA", "ok_politica_contenido"

    if tiene_politica and not PATRONES_INTERNACIONAL_PURO.search(texto_completo):
        return True, "POLÍTICA", "ok_politica"

    if es_ruta_nacional or modo_seccion == "estricto_nacional":
        return True, "NACIONAL", "ok_nacional_seccion"

    if tiene_nacional:
        return True, "NACIONAL", "ok_nacional_contenido"

    return False, "", "fuera_de_foco"


# ============================================================================
# LECTURA DE FEEDS Y MOTOR DE TENDENCIAS
# ============================================================================


def descargar_feed(url_feed, timeout=15):
    """Descarga un feed RSS con User-Agent de navegador y timeout explícito."""
    resp = requests.get(url_feed, headers=HEADERS, timeout=timeout, allow_redirects=True)
    resp.raise_for_status()
    return feedparser.parse(resp.content)


def obtener_timestamp_entrada(item):
    """Obtiene el epoch UTC aproximado de publicación de una entrada RSS."""
    for campo in ("published_parsed", "updated_parsed"):
        ts_struct = getattr(item, campo, None)
        if ts_struct:
            try:
                return float(calendar.timegm(ts_struct))
            except Exception:
                pass
    return None


def extraer_categorias_rss(item):
    tags = getattr(item, "tags", None) or []
    salida = []
    for t in tags:
        term = t.get("term") if isinstance(t, dict) else getattr(t, "term", "")
        if term:
            salida.append(str(term))
    return salida


def recolectar_senales_tendencia():
    """
    Consulta Google News Chile y Google Trends Chile SOLO como señal de tendencia.
    Si alguno falla, no afecta la ejecución del bot.
    """
    senales = []
    for nombre, url_feed, peso in TRENDING_SIGNAL_FEEDS:
        try:
            feed = descargar_feed(url_feed, timeout=12)
            for item in feed.entries[:25]:
                titulo = limpiar_titulo(getattr(item, "title", ""))
                if not titulo:
                    continue
                titulo_norm = normalizar_texto(titulo)
                # Ignorar tendencias de deportes o espectáculos para no inflarlas
                if PATRONES_DEPORTES.search(titulo_norm) or PATRONES_CINE_ENTRETENCION.search(titulo_norm):
                    continue
                tokens = extraer_tokens_clave(titulo)
                if tokens:
                    senales.append({"fuente": nombre, "tokens": tokens, "peso": peso, "titulo": titulo})
        except Exception as e:
            print(f"Aviso señal tendencia ({nombre}): {type(e).__name__}")
    print(f"Señales de tendencia recolectadas: {len(senales)}")
    return senales


def puntuar_y_seleccionar_tendencias(candidatas, senales_tendencia, ahora=None):
    """
    Agrupa noticias equivalentes entre distintos medios chilenos y las ordena
    por nivel de tendencia (consenso multi-medio + Google News/Trends + impacto + frescura).
    """
    ahora = ahora or time.time()
    clusters = []

    for cand in candidatas:
        tokens_cand = cand["tokens"]
        agregado = False
        for cluster in clusters:
            if any(son_misma_noticia(tokens_cand, miembro["tokens"]) for miembro in cluster["miembros"]):
                cluster["miembros"].append(cand)
                cluster["tokens_union"] |= tokens_cand
                cluster["medios"].add(cand["medio_base"])
                agregado = True
                break
        if not agregado:
            clusters.append(
                {
                    "miembros": [cand],
                    "tokens_union": set(tokens_cand),
                    "medios": {cand["medio_base"]},
                }
            )

    for cluster in clusters:
        miembros = cluster["miembros"]
        medios_distintos = len(cluster["medios"])

        # 1. Consenso entre medios chilenos (señal más fuerte de tendencia real)
        puntaje = (medios_distintos - 1) * 45

        # 2. Coincidencia con Google News Top Chile / Google Trends Chile
        bonus_tendencia = 0
        for senal in senales_tendencia:
            inter = len(cluster["tokens_union"] & senal["tokens"])
            if inter >= 2 or (len(senal["tokens"]) == 1 and inter == 1):
                bonus_tendencia = max(bonus_tendencia, senal["peso"])
        puntaje += bonus_tendencia

        # 3. Impacto editorial (Política + palabras clave de alto impacto)
        categorias = [m["categoria"] for m in miembros]
        categoria_final = "POLÍTICA" if "POLÍTICA" in categorias else "NACIONAL"
        if categoria_final == "POLÍTICA":
            puntaje += 15
        if any(PATRONES_ALTO_IMPACTO.search(normalizar_texto(m["titulo"])) for m in miembros):
            puntaje += 15

        # 4. Frescura de la noticia
        timestamps = [m["ts"] for m in miembros if m["ts"] is not None]
        if timestamps:
            edad_horas = max(0.0, (ahora - max(timestamps)) / 3600.0)
            if edad_horas <= 2.0:
                puntaje += 25
            elif edad_horas <= 6.0:
                puntaje += 15
            elif edad_horas <= 12.0:
                puntaje += 5
        else:
            puntaje += 10

        # 5. Posición destacada en el feed del medio
        mejor_pos = min(m["pos"] for m in miembros)
        if mejor_pos == 0:
            puntaje += 12
        elif mejor_pos <= 2:
            puntaje += 8

        # Ordenar miembros del cluster por prioridad de fuente (mejor calidad de foto/texto)
        miembros.sort(key=lambda m: (m["prioridad"], -m["pos"]), reverse=True)
        cluster["puntaje"] = puntaje
        cluster["categoria"] = categoria_final

    clusters.sort(key=lambda c: c["puntaje"], reverse=True)
    return clusters


# ============================================================================
# DESCARGA Y VALIDACIÓN DE IMÁGENES FUENTE
# ============================================================================


def es_imagen_con_contenido(img):
    """Descarta imágenes casi completamente planas/vacías (errores de carga o placeholders)."""
    try:
        mini = img.convert("RGB").resize((64, 64))
        stat = ImageStat.Stat(mini)
        desviacion_prom = sum(stat.stddev) / 3.0
        return desviacion_prom >= 12.0
    except Exception:
        return False


def descargar_imagen_valida(img_url, base_url=""):
    if not img_url:
        return None
    url_final = urljoin(base_url, img_url.strip())
    if not url_final.startswith(("http://", "https://")):
        return None
    baja = url_final.lower()
    if any(p in baja for p in PALABRAS_LOGO_O_BASURA) or baja.endswith((".svg", ".gif", ".ico")):
        return None
    try:
        resp = requests.get(url_final, headers=HEADERS, timeout=12, allow_redirects=True)
        resp.raise_for_status()
        ctype = (resp.headers.get("Content-Type") or "").lower()
        if ctype and not ("image/" in ctype or "octet-stream" in ctype):
            return None
        if "svg" in ctype or "gif" in ctype:
            return None
        if len(resp.content) < 8000 or len(resp.content) > 20_000_000:
            return None

        img = Image.open(io.BytesIO(resp.content))
        img.load()
        img = ImageOps.exif_transpose(img)
        w, h = img.size
        if w < 520 or h < 300:
            return None
        ratio = w / float(h)
        if ratio < 0.55 or ratio > 2.6:
            return None

        # Convertir transparencia limpiamente sobre fondo oscuro #111111
        if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
            fondo = Image.new("RGB", img.size, (17, 17, 17))
            rgba = img.convert("RGBA")
            fondo.paste(rgba, mask=rgba.split()[3])
            img_rgb = fondo
        else:
            img_rgb = img.convert("RGB")

        if not es_imagen_con_contenido(img_rgb):
            return None
        return img_rgb
    except Exception:
        return None


def extraer_urls_jsonld(soup):
    """Extrae URLs de imagen principal desde bloques JSON-LD NewsArticle."""
    urls = []
    for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
        raw = script.string or script.get_text() or ""
        if not raw.strip():
            continue
        try:
            data = json.loads(raw)
        except Exception:
            continue
        objetos = data if isinstance(data, list) else [data]
        for obj in objetos:
            if not isinstance(obj, dict):
                continue
            graph = obj.get("@graph")
            if isinstance(graph, list):
                objetos.extend(g for g in graph if isinstance(g, dict))
            img_field = obj.get("image")
            if isinstance(img_field, str):
                urls.append(img_field)
            elif isinstance(img_field, dict) and isinstance(img_field.get("url"), str):
                urls.append(img_field["url"])
            elif isinstance(img_field, list):
                for entry in img_field:
                    if isinstance(entry, str):
                        urls.append(entry)
                    elif isinstance(entry, dict) and isinstance(entry.get("url"), str):
                        urls.append(entry["url"])
    return urls


def extraer_datos_articulo(url):
    texto_articulo = ""
    img_articulo = None
    try:
        resp = requests.get(url, headers=HEADERS, timeout=14, allow_redirects=True)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")

        candidatas_img = []
        for selector in [
            ("meta", {"property": "og:image:secure_url"}),
            ("meta", {"property": "og:image"}),
            ("meta", {"name": "twitter:image"}),
            ("meta", {"name": "twitter:image:src"}),
        ]:
            tag = soup.find(*selector)
            if tag and tag.get("content"):
                candidatas_img.append(tag["content"])

        candidatas_img.extend(extraer_urls_jsonld(soup))

        vistos = set()
        for u_img in candidatas_img:
            if not u_img or u_img in vistos:
                continue
            vistos.add(u_img)
            foto = descargar_imagen_valida(u_img, resp.url)
            if foto:
                img_articulo = foto
                break

        if not img_articulo:
            contenedores = soup.find_all(["article", "main"]) or [soup]
            mejor_foto = None
            mejor_area = 0
            intentos = 0
            for cont in contenedores:
                for img_tag in cont.find_all("img"):
                    if intentos >= 8:
                        break
                    candidata = (
                        img_tag.get("data-src")
                        or img_tag.get("data-lazy-src")
                        or img_tag.get("src")
                    )
                    if not candidata or candidata in vistos:
                        continue
                    vistos.add(candidata)
                    intentos += 1
                    foto = descargar_imagen_valida(candidata, resp.url)
                    if foto:
                        area = foto.size[0] * foto.size[1]
                        if area > mejor_area:
                            mejor_area = area
                            mejor_foto = foto
                        if area >= 900 * 500:
                            break
                if mejor_area >= 900 * 500:
                    break
            img_articulo = mejor_foto

        contenedores_texto = soup.find_all(["article", "main"])
        nodos_p = []
        for cont in contenedores_texto:
            nodos_p.extend(cont.find_all("p"))
        if len(nodos_p) < 3:
            nodos_p = soup.find_all("p")

        parrafos = []
        vistos_p = set()
        frases_basura = (
            "cookies", "suscríbete", "suscribete", "hazte socio", "compartir",
            "publicidad", "derechos reservados", "lee también", "lee tambien",
            "revisa también", "revisa tambien", "te podría interesar",
            "te podria interesar", "inicia sesión", "inicia sesion",
            "escucha la nota", "sigue nuestro canal", "whatsapp",
            "newsletter", "recibe alertas", "comenta esta noticia",
            "imagen referencial", "foto:", "crédito:", "credito:",
            "agencia uno", "aton chile", "todos los derechos",
        )
        total_chars = 0
        for p in nodos_p:
            txt = re.sub(r"\s+", " ", p.get_text(" ", strip=True)).strip()
            # Quitar datelines típicos (ej. "SANTIAGO.- ", "VALPARAÍSO.- ")
            txt = re.sub(r"^[A-ZÁÉÍÓÚÑ\s]{3,24}\.\s*[-–—]\s*", "", txt)
            baja_p = txt.lower()
            if len(txt) < 45 or baja_p in vistos_p:
                continue
            if any(x in baja_p for x in frases_basura):
                continue
            if txt.startswith(("Por ", "POR ", "Redacción ", "Agencia ")):
                continue
            vistos_p.add(baja_p)
            if total_chars + len(txt) > 2800 and parrafos:
                break
            parrafos.append(txt)
            total_chars += len(txt) + 1
            if len(parrafos) >= 8:
                break
        texto_articulo = "\n".join(parrafos)
    except Exception as e:
        print(f"Error leyendo artículo {url}: {type(e).__name__}")

    return img_articulo, texto_articulo


# ============================================================================
# GENERACIÓN EDITORIAL DE IMÁGENES (1080x1350 JPEG BASELINE 100% COMPATIBLE IG/FB)
# ============================================================================


def cargar_fuente(tamano):
    if os.path.exists(FUENTE_PATH):
        try:
            return ImageFont.truetype(FUENTE_PATH, tamano)
        except Exception:
            pass
    return ImageFont.load_default()


def envolver_texto_por_pixeles(draw, texto, font, max_ancho):
    """
    Divide el texto en líneas midiendo el ancho REAL en píxeles (nunca desborda el borde).
    """
    palabras = texto.split()
    if not palabras:
        return [""]

    lineas = []
    actual = ""
    for palabra in palabras:
        # Si una sola palabra supera max_ancho, cortarla de forma segura
        if draw.textlength(palabra, font=font) > max_ancho:
            if actual:
                lineas.append(actual)
                actual = ""
            parte = ""
            for ch in palabra:
                if draw.textlength(parte + ch, font=font) <= max_ancho:
                    parte += ch
                else:
                    if parte:
                        lineas.append(parte)
                    parte = ch
            actual = parte
            continue

        prueba = f"{actual} {palabra}".strip()
        if draw.textlength(prueba, font=font) <= max_ancho:
            actual = prueba
        else:
            if actual:
                lineas.append(actual)
            actual = palabra

    if actual:
        lineas.append(actual)

    # Balancear la última línea si quedó una sola palabra corta huérfana
    if len(lineas) >= 2 and len(lineas[-1].split()) == 1 and len(lineas[-2].split()) >= 3:
        prev_palabras = lineas[-2].split()
        candidata_ultima = f"{prev_palabras[-1]} {lineas[-1]}"
        candidata_prev = " ".join(prev_palabras[:-1])
        if draw.textlength(candidata_ultima, font=font) <= max_ancho:
            lineas[-2] = candidata_prev
            lineas[-1] = candidata_ultima

    return lineas


def validar_jpeg_bytes(raw_bytes, ancho_esperado=1080, alto_esperado=1350):
    """
    Verifica estrictamente que los bytes generados cumplen los requisitos de Instagram/Facebook:
    - Tamaño entre 15 KB y 7.5 MB (límite IG: 8 MB)
    - Cabecera SOI (FFD8FF) y cierre EOI (FFD9)
    - Re-apertura válida en Pillow, modo RGB, dimensiones exactas 1080x1350 (4:5)
    """
    if not raw_bytes:
        return False, "vacio"
    nbytes = len(raw_bytes)
    if nbytes < 15_000 or nbytes > 7_500_000:
        return False, f"tamano_fuera_de_rango:{nbytes}"
    if not (raw_bytes.startswith(b"\xff\xd8\xff") and raw_bytes.endswith(b"\xff\xd9")):
        return False, "magic_bytes_invalidos"
    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            if img.format != "JPEG":
                return False, f"formato_invalido:{img.format}"
            if img.mode != "RGB":
                return False, f"modo_invalido:{img.mode}"
            if img.size != (ancho_esperado, alto_esperado):
                return False, f"dimensiones_invalidas:{img.size}"
            img.verify()
        return True, "ok"
    except Exception as e:
        return False, f"error_pillow:{type(e).__name__}"


def generar_post_imagen(foto_noticia, titulo, categoria="NACIONAL"):
    ANCHO, ALTO = 1080, 1350  # Formato 4:5 oficial Instagram / Facebook
    ALTO_FOTO = 930
    COLOR_FONDO = (17, 17, 17)  # #111111
    COLOR_AMARILLO = "#FFE600"
    COLOR_ROJO = "#D91E1E"

    canvas = Image.new("RGB", (ANCHO, ALTO), COLOR_FONDO)

    # 1. Foto principal con encuadre superior (protege rostros) + leve mejora de nitidez/contraste
    foto_base = ImageOps.fit(
        foto_noticia.convert("RGB"),
        (ANCHO, ALTO_FOTO),
        method=Image.Resampling.LANCZOS,
        centering=(0.5, 0.22),
    )
    foto_base = ImageEnhance.Contrast(foto_base).enhance(1.04)
    foto_base = ImageEnhance.Sharpness(foto_base).enhance(1.08)
    foto_rgba = foto_base.convert("RGBA")

    # 2. Degradado superior sutil (asegura legibilidad de pastillas sobre cielos claros)
    #    + degradado inferior suave hacia #111111
    overlay = Image.new("RGBA", (ANCHO, ALTO_FOTO), (0, 0, 0, 0))
    draw_ov = ImageDraw.Draw(overlay)

    ALTO_SCRIM_TOP = 150
    for i in range(ALTO_SCRIM_TOP):
        progreso = 1.0 - (i / float(ALTO_SCRIM_TOP))
        alpha = int(140 * (progreso ** 1.5))
        draw_ov.line([(0, i), (ANCHO, i)], fill=(0, 0, 0, alpha))

    ALTO_GRAD_INF = 320
    inicio_y = ALTO_FOTO - ALTO_GRAD_INF
    for i in range(ALTO_GRAD_INF):
        progreso = i / float(ALTO_GRAD_INF - 1)
        alpha = int(255 * (progreso ** 1.75))
        draw_ov.line([(0, inicio_y + i), (ANCHO, inicio_y + i)], fill=(*COLOR_FONDO, alpha))

    foto_comp = Image.alpha_composite(foto_rgba, overlay).convert("RGB")
    canvas.paste(foto_comp, (0, 0))

    # 3. Pastillas superiores izquierda con sombra sutil: REVUELVO (roja) + CATEGORÍA (amarilla)
    margin_x, margin_y = 44, 42
    capas_badge = Image.new("RGBA", (ANCHO, 180), (0, 0, 0, 0))
    draw_b = ImageDraw.Draw(capas_badge)

    font_logo = cargar_fuente(34)
    logo_txt = "REVUELVO"
    bbox_logo = draw_b.textbbox((0, 0), logo_txt, font=font_logo)
    w_logo = bbox_logo[2] - bbox_logo[0]
    h_logo = bbox_logo[3] - bbox_logo[1]
    pad_lx, pad_ly = 24, 12
    logo_w = w_logo + pad_lx * 2
    logo_h = h_logo + pad_ly * 2

    # Sombra y pastilla REVUELVO
    draw_b.rounded_rectangle(
        [margin_x + 3, margin_y + 4, margin_x + logo_w + 3, margin_y + logo_h + 4],
        radius=12,
        fill=(0, 0, 0, 120),
    )
    draw_b.rounded_rectangle(
        [margin_x, margin_y, margin_x + logo_w, margin_y + logo_h],
        radius=12,
        fill=COLOR_ROJO,
    )
    draw_b.text(
        (margin_x + pad_lx - bbox_logo[0], margin_y + pad_ly - bbox_logo[1]),
        logo_txt,
        font=font_logo,
        fill="#FFFFFF",
    )

    font_cat = cargar_fuente(23)
    cat_txt = categoria.upper()
    bbox_cat = draw_b.textbbox((0, 0), cat_txt, font=font_cat)
    w_cat = bbox_cat[2] - bbox_cat[0]
    h_cat = bbox_cat[3] - bbox_cat[1]
    pad_cx, pad_cy = 20, 10
    cat_w = w_cat + pad_cx * 2
    cat_h = h_cat + pad_cy * 2
    cat_x = margin_x + logo_w + 14
    cat_y = margin_y + (logo_h - cat_h) // 2

    draw_b.rounded_rectangle(
        [cat_x + 3, cat_y + 4, cat_x + cat_w + 3, cat_y + cat_h + 4],
        radius=cat_h // 2,
        fill=(0, 0, 0, 110),
    )
    draw_b.rounded_rectangle(
        [cat_x, cat_y, cat_x + cat_w, cat_y + cat_h],
        radius=cat_h // 2,
        fill=COLOR_AMARILLO,
    )
    draw_b.text(
        (cat_x + pad_cx - bbox_cat[0], cat_y + pad_cy - bbox_cat[1]),
        cat_txt,
        font=font_cat,
        fill="#111111",
    )

    canvas.paste(
        Image.alpha_composite(canvas.crop((0, 0, ANCHO, 180)).convert("RGBA"), capas_badge).convert("RGB"),
        (0, 0),
    )

    draw = ImageDraw.Draw(canvas)

    # 4. Barra de acento editorial amarilla sobre el titular
    barra_w, barra_h = 88, 6
    barra_x = (ANCHO - barra_w) // 2
    barra_y = ALTO_FOTO + 10
    draw.rounded_rectangle(
        [barra_x, barra_y, barra_x + barra_w, barra_y + barra_h],
        radius=3,
        fill=COLOR_AMARILLO,
    )

    # 5. Titular en amarillo condensado medido por píxeles exactos (cero desbordes y sin cortes bruscos)
    texto_mayus = limpiar_titulo(titulo).upper()
    padding_lat = 60
    max_ancho_texto = ANCHO - (padding_lat * 2)
    zona_top = barra_y + barra_h + 24
    zona_bottom = ALTO - 36
    alto_disponible = zona_bottom - zona_top

    tamano_elegido = 42
    font_titulo = cargar_fuente(tamano_elegido)
    lineas_elegidas = [texto_mayus]
    interlineado = 1.22

    for tam in range(74, 40, -2):
        f = cargar_fuente(tam)
        cand_lineas = envolver_texto_por_pixeles(draw, texto_mayus, f, max_ancho_texto)
        max_lineas_permitidas = 3 if tam >= 58 else 4
        if len(cand_lineas) > max_lineas_permitidas:
            continue
        paso = int(tam * interlineado)
        # Medir altura visual real de la última línea
        bbox_sample = draw.textbbox((0, 0), "ÁÉÍÓÚÑQY", font=f)
        alto_glyph = bbox_sample[3] - bbox_sample[1]
        alto_bloque = (len(cand_lineas) - 1) * paso + alto_glyph
        if alto_bloque <= alto_disponible:
            tamano_elegido = tam
            font_titulo = f
            lineas_elegidas = cand_lineas
            break
    else:
        # Caso extremo (>180 caracteres): ajustar en 4 líneas a 42px con elipsis limpia en límite de palabra
        font_titulo = cargar_fuente(42)
        tamano_elegido = 42
        cand_lineas = envolver_texto_por_pixeles(draw, texto_mayus, font_titulo, max_ancho_texto)
        if len(cand_lineas) > 4:
            cuarta = cand_lineas[3].rstrip(" ,;:-")
            while cuarta and draw.textlength(cuarta + "...", font=font_titulo) > max_ancho_texto:
                partes = cuarta.rsplit(" ", 1)
                cuarta = partes[0] if len(partes) > 1 else cuarta[:-1]
            cand_lineas = cand_lineas[:3] + [cuarta + "..."]
        lineas_elegidas = cand_lineas

    paso_y = int(tamano_elegido * interlineado)
    bboxes = [draw.textbbox((0, 0), ln, font=font_titulo) for ln in lineas_elegidas]
    primer_top = bboxes[0][1]
    ultimo_bottom = (len(lineas_elegidas) - 1) * paso_y + bboxes[-1][3]
    altura_visual = ultimo_bottom - primer_top
    y_base = zona_top + max(0, (alto_disponible - altura_visual) // 2) - primer_top

    for idx, linea in enumerate(lineas_elegidas):
        bx = bboxes[idx]
        w_linea = bx[2] - bx[0]
        x_linea = (ANCHO - w_linea) / 2.0 - bx[0]
        y_linea = y_base + idx * paso_y
        # Sombra sutil para máxima nitidez
        draw.text((x_linea, y_linea + 3), linea, font=font_titulo, fill="#000000")
        draw.text((x_linea, y_linea), linea, font=font_titulo, fill=COLOR_AMARILLO)

    # 6. Exportar JPEG baseline sRGB sin subsampling cromático (texto amarillo súper nítido)
    for calidad in (90, 86, 80):
        salida = io.BytesIO()
        canvas.save(
            salida,
            format="JPEG",
            quality=calidad,
            optimize=True,
            progressive=False,
            subsampling=0,
        )
        raw = salida.getvalue()
        ok, motivo = validar_jpeg_bytes(raw, ANCHO, ALTO)
        if ok:
            salida.seek(0)
            return salida
        print(f"Aviso calidad JPEG {calidad}: {motivo}")

    raise ValueError("No se pudo generar un JPEG válido compatible con Instagram/Facebook.")


# ============================================================================
# ALOJAMIENTO CONFIABLE DE IMÁGENES PARA MAKE.COM / INSTAGRAM / FACEBOOK
# ============================================================================


def verificar_url_publica_imagen(url, intentos=4):
    """
    Confirma que la URL pública responde HTTP 200 directo (sin redirects ni HTML),
    con Content-Type image/jpeg y cabecera binaria JPEG válida antes de enviarla a Make.com.
    """
    if not url or not url.startswith("https://") or any(c.isspace() for c in url):
        return False

    esperas = (1.0, 1.5, 2.5, 4.0)
    for idx in range(intentos):
        try:
            resp = requests.get(
                url,
                headers={"User-Agent": "Mozilla/5.0 (compatible; RevuelvoVerifier/1.0)"},
                timeout=15,
                allow_redirects=False,
            )
            if resp.status_code == 200:
                ctype = (resp.headers.get("Content-Type") or "").lower()
                raw = resp.content
                if (
                    ("image/jpeg" in ctype or "image/jpg" in ctype)
                    and 15_000 <= len(raw) <= 7_500_000
                    and raw.startswith(b"\xff\xd8\xff")
                ):
                    return True
                print(
                    f"Verificación URL fallida ({url}): ctype={ctype!r}, bytes={len(raw)}"
                )
            else:
                print(
                    f"Verificación URL intento {idx + 1} ({url}): HTTP {resp.status_code}"
                )
        except Exception as e:
            print(f"Verificación URL intento {idx + 1} error: {type(e).__name__}")

        if idx < intentos - 1:
            time.sleep(esperas[min(idx, len(esperas) - 1)])
    return False


def _github_headers():
    return {
        "Authorization": f"Bearer {GITHUB_TOKEN}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


def asegurar_rama_media_github():
    """Asegura que exista la rama huérfana 'media' para alojar imágenes temporales."""
    if not GITHUB_TOKEN or not GITHUB_REPOSITORY:
        return False

    base_api = f"https://api.github.com/repos/{GITHUB_REPOSITORY}"
    headers = _github_headers()

    try:
        r_ref = requests.get(f"{base_api}/git/ref/heads/{MEDIA_BRANCH}", headers=headers, timeout=15)
        if r_ref.status_code == 200:
            return True
        if r_ref.status_code != 404:
            print(f"Error consultando rama {MEDIA_BRANCH}: HTTP {r_ref.status_code}")
            return False

        # Crear rama huérfana limpia con README.md
        r_blob = requests.post(
            f"{base_api}/git/blobs",
            headers=headers,
            json={
                "content": "Almacenamiento temporal de imágenes JPEG para Revuelvo (retención automática 72h).\n",
                "encoding": "utf-8",
            },
            timeout=15,
        )
        r_blob.raise_for_status()
        blob_sha = r_blob.json()["sha"]

        r_tree = requests.post(
            f"{base_api}/git/trees",
            headers=headers,
            json={
                "tree": [
                    {"path": "README.md", "mode": "100644", "type": "blob", "sha": blob_sha}
                ]
            },
            timeout=15,
        )
        r_tree.raise_for_status()
        tree_sha = r_tree.json()["sha"]

        r_commit = requests.post(
            f"{base_api}/git/commits",
            headers=headers,
            json={
                "message": "Inicializar rama media para imágenes",
                "tree": tree_sha,
                "parents": [],
            },
            timeout=15,
        )
        r_commit.raise_for_status()
        commit_sha = r_commit.json()["sha"]

        r_create = requests.post(
            f"{base_api}/git/refs",
            headers=headers,
            json={"ref": f"refs/heads/{MEDIA_BRANCH}", "sha": commit_sha},
            timeout=15,
        )
        if r_create.status_code in (200, 201, 422):
            print(f"Rama huérfana '{MEDIA_BRANCH}' inicializada correctamente.")
            return True
        print(f"Error creando rama {MEDIA_BRANCH}: HTTP {r_create.status_code}")
    except Exception as e:
        print(f"Error inicializando rama {MEDIA_BRANCH}: {type(e).__name__}")
    return False


def subir_a_github_media(imagen_bytes):
    """
    Sube el JPEG a la rama huérfana 'media' del repositorio público y retorna su URL
    directa raw.githubusercontent.com (HTTP 200, Content-Type: image/jpeg, sin redirects).
    """
    if not GITHUB_TOKEN or not GITHUB_REPOSITORY:
        return ""

    raw = imagen_bytes.getvalue()
    ok, motivo = validar_jpeg_bytes(raw)
    if not ok:
        print(f"JPEG rechazado antes de subir a GitHub: {motivo}")
        return ""

    if not asegurar_rama_media_github():
        return ""

    ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d_%H%M%S")
    digest = hashlib.sha1(raw).hexdigest()[:10]
    rel_path = f"posts/{ts}_{digest}.jpg"
    api_url = f"https://api.github.com/repos/{GITHUB_REPOSITORY}/contents/{rel_path}"
    raw_url = f"https://raw.githubusercontent.com/{GITHUB_REPOSITORY}/{MEDIA_BRANCH}/{rel_path}"
    contenido_b64 = base64.b64encode(raw).decode("ascii")

    for intento in range(3):
        try:
            resp = requests.put(
                api_url,
                headers=_github_headers(),
                json={
                    "message": f"Subir imagen {ts}_{digest}.jpg",
                    "content": contenido_b64,
                    "branch": MEDIA_BRANCH,
                },
                timeout=30,
            )
            if resp.status_code in (200, 201):
                if verificar_url_publica_imagen(raw_url):
                    return raw_url
                print(f"URL GitHub Raw no pasó verificación en intento {intento + 1}.")
            elif resp.status_code == 422 and verificar_url_publica_imagen(raw_url, intentos=2):
                return raw_url
            else:
                print(f"Error subiendo imagen a GitHub (intento {intento + 1}): HTTP {resp.status_code}")
        except Exception as e:
            print(f"Error subiendo imagen a GitHub (intento {intento + 1}): {type(e).__name__}")
        time.sleep(2.0)

    return ""


def limpiar_media_github():
    """
    Mantiene la rama huérfana 'media' liviana conservando solo imágenes de las últimas 72h
    mediante un commit huérfano limpio (sin acumulación de historial).
    """
    if not GITHUB_TOKEN or not GITHUB_REPOSITORY:
        return

    base_api = f"https://api.github.com/repos/{GITHUB_REPOSITORY}"
    headers = _github_headers()

    try:
        r_ref = requests.get(f"{base_api}/git/ref/heads/{MEDIA_BRANCH}", headers=headers, timeout=15)
        if r_ref.status_code != 200:
            return
        commit_sha = r_ref.json()["object"]["sha"]

        r_tree = requests.get(
            f"{base_api}/git/trees/{commit_sha}?recursive=1",
            headers=headers,
            timeout=20,
        )
        if r_tree.status_code != 200:
            return

        elementos = r_tree.json().get("tree", [])
        ahora = datetime.datetime.now(datetime.timezone.utc)
        readme_item = None
        posts_activos = []
        expirados = 0

        for item in elementos:
            if item.get("type") != "blob":
                continue
            path = item.get("path", "")
            if path == "README.md":
                readme_item = item
                continue
            match = re.match(r"^posts/(\d{8}_\d{6})_[0-9a-f]+\.jpg$", path)
            if not match:
                expirados += 1
                continue
            try:
                fecha = datetime.datetime.strptime(match.group(1), "%Y%m%d_%H%M%S").replace(
                    tzinfo=datetime.timezone.utc
                )
                edad_horas = (ahora - fecha).total_seconds() / 3600.0
                if edad_horas <= MEDIA_RETENCION_HORAS:
                    posts_activos.append((fecha, item))
                else:
                    expirados += 1
            except Exception:
                expirados += 1

        posts_activos.sort(key=lambda x: x[0], reverse=True)
        if len(posts_activos) > MEDIA_MAX_ARCHIVOS:
            expirados += len(posts_activos) - MEDIA_MAX_ARCHIVOS
            posts_activos = posts_activos[:MEDIA_MAX_ARCHIVOS]

        if expirados == 0:
            return

        nuevo_tree = []
        if readme_item:
            nuevo_tree.append(
                {
                    "path": "README.md",
                    "mode": "100644",
                    "type": "blob",
                    "sha": readme_item["sha"],
                }
            )
        for _, item in posts_activos:
            nuevo_tree.append(
                {
                    "path": item["path"],
                    "mode": "100644",
                    "type": "blob",
                    "sha": item["sha"],
                }
            )

        r_new_tree = requests.post(
            f"{base_api}/git/trees",
            headers=headers,
            json={"tree": nuevo_tree},
            timeout=20,
        )
        r_new_tree.raise_for_status()
        new_tree_sha = r_new_tree.json()["sha"]

        r_new_commit = requests.post(
            f"{base_api}/git/commits",
            headers=headers,
            json={
                "message": f"Limpieza automática media ({expirados} expiradas, {len(posts_activos)} activas)",
                "tree": new_tree_sha,
                "parents": [],
            },
            timeout=20,
        )
        r_new_commit.raise_for_status()
        new_commit_sha = r_new_commit.json()["sha"]

        r_patch = requests.patch(
            f"{base_api}/git/refs/heads/{MEDIA_BRANCH}",
            headers=headers,
            json={"sha": new_commit_sha, "force": True},
            timeout=20,
        )
        r_patch.raise_for_status()
        print(
            f"Limpieza rama '{MEDIA_BRANCH}': {expirados} imágenes expiradas eliminadas, "
            f"{len(posts_activos)} activas conservadas."
        )
    except Exception as e:
        print(f"Aviso en limpieza de rama '{MEDIA_BRANCH}': {type(e).__name__}")


def subir_a_imgbb(imagen_bytes):
    """Respaldo secundario endurecido con expiración automática y verificación real."""
    if not IMGBB_KEY:
        return ""
    raw = imagen_bytes.getvalue()
    ok, motivo = validar_jpeg_bytes(raw)
    if not ok:
        print(f"JPEG rechazado antes de subir a ImgBB: {motivo}")
        return ""

    ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d_%H%M%S")
    digest = hashlib.sha1(raw).hexdigest()[:8]
    imagen_b64 = base64.b64encode(raw).decode("ascii")

    for intento in range(2):
        try:
            resp = requests.post(
                "https://api.imgbb.com/1/upload",
                data={
                    "key": IMGBB_KEY,
                    "image": imagen_b64,
                    "name": f"revuelvo_{ts}_{digest}",
                    "expiration": str(MEDIA_RETENCION_HORAS * 3600),
                },
                timeout=30,
            )
            if not resp.ok:
                print(f"Error subiendo a ImgBB (intento {intento + 1}): HTTP {resp.status_code}")
                time.sleep(2.5)
                continue

            payload = resp.json()
            if not payload.get("success"):
                time.sleep(2.5)
                continue

            data = payload.get("data", {})
            imagen_info = data.get("image") or {}
            url_img = (
                imagen_info.get("url")
                or data.get("url")
                or data.get("display_url")
                or ""
            ).strip()
            if url_img.startswith("https://") and verificar_url_publica_imagen(url_img, intentos=3):
                return url_img
        except Exception as e:
            print(f"Error subiendo a ImgBB (intento {intento + 1}): {type(e).__name__}")
            time.sleep(2.5)
    return ""


def subir_imagen_confiable(imagen_bytes):
    """
    Sube la imagen al host más confiable para Meta/Instagram/Make.com:
    1) GitHub Raw (rama 'media') - directo, sin bloqueos de Meta, HTTP 200 image/jpeg
    2) ImgBB endurecido (solo si GitHub no está disponible) - verificado en vivo
    """
    url_gh = subir_a_github_media(imagen_bytes)
    if url_gh:
        return url_gh, "github_raw"

    url_imgbb = subir_a_imgbb(imagen_bytes)
    if url_imgbb:
        return url_imgbb, "imgbb"

    return "", ""


# ============================================================================
# REDACCIÓN EDITORIAL Y ENVÍO A TELEGRAM (SIN CORTES DE TEXTO + COMPATIBLE MAKE)
# ============================================================================

TELEGRAM_CAPTION_MAX_U16 = 1015  # Telegram permite 1024 unidades UTF-16; dejamos 9 de margen

ABREVIATURAS_ES = (
    "sr", "sra", "srta", "dr", "dra", "prof", "gral", "pdte", "pdta",
    "dip", "sen", "art", "arts", "inc", "num", "nro", "pag", "pags",
    "etc", "ej", "aprox", "hrs", "min", "seg", "km", "ltda", "cia",
    "av", "avda", "depto", "ed", "vol", "cap", "tel", "ext",
)


def longitud_telegram(texto):
    """Mide longitud exacta en unidades UTF-16 (como exige la API de Telegram)."""
    if not texto:
        return 0
    return len(texto.encode("utf-16-le")) // 2


def calcular_presupuesto_caption(url_publica):
    """Calcula el máximo exacto de unidades UTF-16 disponibles para el copy antes de IMG_URL."""
    sufijo = f"\n\nIMG_URL: {(url_publica or '').strip()}"
    return max(300, TELEGRAM_CAPTION_MAX_U16 - longitud_telegram(sufijo))


def dividir_oraciones_espanol(texto):
    """
    Divide un texto en oraciones completas respetando abreviaturas comunes en español
    (Sr., Dr., EE.UU., DD.HH., S.A., Art., iniciales, etc.).
    """
    limpio = re.sub(r"\s+", " ", (texto or "")).strip()
    if not limpio:
        return []

    marcador = "\x00"
    protegido = limpio

    # Proteger siglas con puntos (EE.UU., DD.HH., S.A., J.A.)
    protegido = re.sub(
        r"\b(?:[A-ZÁÉÍÓÚÑ]{1,2}\.){2,}",
        lambda m: m.group(0).replace(".", marcador),
        protegido,
    )
    # Proteger abreviaturas comunes (Sr., Dra., Art., etc.)
    patron_abrev = r"\b(?:" + "|".join(ABREVIATURAS_ES) + r")\."
    protegido = re.sub(
        patron_abrev,
        lambda m: m.group(0).replace(".", marcador),
        protegido,
        flags=re.IGNORECASE,
    )
    # Proteger iniciales seguidas de apellido (ej. "J. Kast")
    protegido = re.sub(
        r"\b([A-ZÁÉÍÓÚÑ])\.(?=\s+[A-ZÁÉÍÓÚÑ])",
        lambda m: m.group(1) + marcador,
        protegido,
    )

    partes = re.split(r'(?<=[.!?])\s+(?=[A-ZÁÉÍÓÚÑ¿¡"“\'(\d])', protegido)
    oraciones = []
    for p in partes:
        restaurada = p.replace(marcador, ".").strip()
        if restaurada:
            oraciones.append(restaurada)
    return oraciones


def limpiar_ruido_redaccion(texto):
    """Limpia markdown crudo, menciones accidentales a IMG_URL y espacios sobrantes."""
    if not texto:
        return ""
    limpio = texto.replace("IMG_URL:", "").replace("\r\n", "\n").replace("\r", "\n")
    # Quitar negritas/cursivas markdown que Instagram/Facebook muestran como asteriscos literales
    limpio = re.sub(r"\*\*(.+?)\*\*", r"\1", limpio)
    limpio = re.sub(r"__(.+?)__", r"\1", limpio)
    limpio = re.sub(r"^#{1,3}\s+", "", limpio, flags=re.MULTILINE)
    # Quitar URLs accidentales en el cuerpo
    limpio = re.sub(r"https?://\S+", "", limpio)
    # Normalizar líneas vacías (máximo 1 línea en blanco entre párrafos)
    lineas = [re.sub(r"[ \t]+", " ", ln).strip() for ln in limpio.split("\n")]
    limpio = "\n".join(lineas)
    limpio = re.sub(r"\n{3,}", "\n\n", limpio).strip()
    return limpio


def asegurar_puntuacion_final(texto):
    t = (texto or "").strip()
    if not t:
        return ""
    if t[-1] in ".!?…\"'”»":
        return t
    return t + "."


def recortar_oracion_limpia(oracion, max_u16):
    """
    Solo para casos extremos donde una sola oración supera el presupuesto completo:
    recorta en la última pausa lógica (punto y coma, coma, raya) o límite de palabra.
    Nunca corta una palabra a la mitad.
    """
    t = (oracion or "").strip()
    if longitud_telegram(t) <= max_u16:
        return asegurar_puntuacion_final(t)

    # Buscar el prefijo que cabe dejando espacio para "..."
    palabras = t.split()
    acumulado = []
    for pal in palabras:
        prueba = " ".join(acumulado + [pal]) + "..."
        if longitud_telegram(prueba) <= max_u16:
            acumulado.append(pal)
        else:
            break

    candidato = " ".join(acumulado).rstrip(" ,;:-–—(")
    if not candidato:
        return ""

    # Si hay una pausa natural (coma/punto y coma/raya) en el último 30% del recorte, cortar ahí
    for sep in ("; ", " — ", " - ", ", "):
        pos = candidato.rfind(sep)
        if pos >= int(len(candidato) * 0.65):
            candidato = candidato[:pos].rstrip(" ,;:-–—")
            break

    return candidato + "..."


def empaquetar_oraciones_en_parrafos(oraciones, max_u16, max_parrafos=2):
    """
    Selecciona únicamente oraciones completas que quepan dentro de max_u16
    y las distribuye en 1 o 2 párrafos limpios y equilibrados.
    """
    elegidas = []
    for oracion in oraciones:
        o = asegurar_puntuacion_final(oracion)
        if not o:
            continue
        prueba_lista = elegidas + [o]
        bloque_prueba = _formatear_parrafos(prueba_lista, max_parrafos=max_parrafos)
        if longitud_telegram(bloque_prueba) <= max_u16:
            elegidas.append(o)
            if len(elegidas) >= 4:
                break
        elif not elegidas:
            # La primera oración sola excede todo el presupuesto: recorte limpio por cláusula/palabra
            recortada = recortar_oracion_limpia(o, max_u16)
            if recortada:
                elegidas.append(recortada)
            break
        else:
            break

    return _formatear_parrafos(elegidas, max_parrafos=max_parrafos)


def _formatear_parrafos(oraciones, max_parrafos=2):
    if not oraciones:
        return ""
    if max_parrafos <= 1 or len(oraciones) == 1:
        return " ".join(oraciones)
    if len(oraciones) == 2:
        return f"{oraciones[0]}\n\n{oraciones[1]}"
    if len(oraciones) == 3:
        return f"{oraciones[0]}\n\n{oraciones[1]} {oraciones[2]}"
    mitad = len(oraciones) // 2
    return f"{' '.join(oraciones[:mitad])}\n\n{' '.join(oraciones[mitad:])}"


def ajustar_copy_a_limite(texto, max_u16):
    """
    Ajusta cualquier copy (de IA o editorial) para que quepa estrictamente en max_u16
    SIN cortar jamás a mitad de palabra ni perder el gancho, la pregunta o los hashtags.
    """
    limpio = limpiar_ruido_redaccion(texto)
    if not limpio:
        return ""

    parrafos = [p.strip() for p in re.split(r"\n\s*\n", limpio) if p.strip()]
    if not parrafos:
        return ""

    # Identificar bloques estructurales (hashtags al final, pregunta antes de hashtags, gancho al inicio)
    hashtags = ""
    if parrafos and re.match(r"^(?:#[\wÁÉÍÓÚÑáéíóúñ]+\s*)+$", parrafos[-1]):
        hashtags = parrafos.pop()

    pregunta = ""
    if parrafos and ("?" in parrafos[-1] or "👇" in parrafos[-1]) and len(parrafos) >= 2:
        pregunta = parrafos.pop()

    gancho = parrafos.pop(0) if parrafos else ""
    cuerpo_parrafos = parrafos

    # Limpiar posible oración truncada al final del último párrafo del cuerpo (ej. corte por max_tokens)
    oraciones_cuerpo = []
    for p in cuerpo_parrafos:
        oraciones_cuerpo.extend(dividir_oraciones_espanol(p))
    if oraciones_cuerpo and oraciones_cuerpo[-1][-1] not in ".!?…\"'”»":
        if len(oraciones_cuerpo) > 1:
            oraciones_cuerpo.pop()
        else:
            oraciones_cuerpo[0] = asegurar_puntuacion_final(oraciones_cuerpo[0])

    # Si ya cabe íntegro (y sin oraciones rotas), reconstruir preservando párrafos originales
    reconstruido_cuerpo = "\n\n".join(cuerpo_parrafos)
    if oraciones_cuerpo and cuerpo_parrafos and cuerpo_parrafos[-1][-1] not in ".!?…\"'”»":
        reconstruido_cuerpo = _formatear_parrafos(oraciones_cuerpo, max_parrafos=2)

    partes_iniciales = [x for x in (gancho, reconstruido_cuerpo, pregunta, hashtags) if x]
    candidato_completo = "\n\n".join(partes_iniciales)
    if longitud_telegram(candidato_completo) <= max_u16:
        return candidato_completo

    # Preservar gancho + pregunta + hashtags y reempaquetar el cuerpo SOLO con oraciones completas
    fijos = [x for x in (gancho, pregunta, hashtags) if x]
    u16_fijos = longitud_telegram("\n\n".join(fijos))
    # Espacio extra para el separador "\n\n" que agrega el cuerpo
    presupuesto_cuerpo = max_u16 - u16_fijos - (2 if fijos else 0)

    if presupuesto_cuerpo >= 90 and oraciones_cuerpo:
        cuerpo_ajustado = empaquetar_oraciones_en_parrafos(oraciones_cuerpo, presupuesto_cuerpo, max_parrafos=2)
        partes = [x for x in (gancho, cuerpo_ajustado, pregunta, hashtags) if x]
        resultado = "\n\n".join(partes)
        if longitud_telegram(resultado) <= max_u16:
            return resultado

    # Si aún falta espacio, acortar la pregunta a una versión breve antes de sacrificar contenido
    if pregunta:
        pregunta_corta = "¿Qué opinas? Te leemos 👇"
        fijos_c = [x for x in (gancho, pregunta_corta, hashtags) if x]
        presupuesto_c = max_u16 - longitud_telegram("\n\n".join(fijos_c)) - 2
        if presupuesto_c >= 80 and oraciones_cuerpo:
            cuerpo_ajustado = empaquetar_oraciones_en_parrafos(oraciones_cuerpo, presupuesto_c, max_parrafos=2)
            partes = [x for x in (gancho, cuerpo_ajustado, pregunta_corta, hashtags) if x]
            resultado = "\n\n".join(partes)
            if longitud_telegram(resultado) <= max_u16:
                return resultado

    # Último resguardo: gancho + cuerpo ajustado + hashtags (siempre dentro del límite)
    fijos_min = [x for x in (gancho, hashtags) if x]
    presupuesto_min = max_u16 - longitud_telegram("\n\n".join(fijos_min)) - (2 if fijos_min else 0)
    if presupuesto_min >= 60 and oraciones_cuerpo:
        cuerpo_ajustado = empaquetar_oraciones_en_parrafos(oraciones_cuerpo, presupuesto_min, max_parrafos=1)
        partes = [x for x in (gancho, cuerpo_ajustado, hashtags) if x]
        resultado = "\n\n".join(partes)
        if longitud_telegram(resultado) <= max_u16:
            return resultado

    return recortar_oracion_limpia("\n\n".join(fijos_min), max_u16)


def _elegir_estilo_editorial(titular_limpio, contexto, categoria):
    """Elige emoji inicial, pregunta de debate y hashtags acordes al tema real."""
    norm = normalizar_texto(f"{titular_limpio} {contexto[:350]}")

    if any(p in norm for p in ("alerta roja", "alerta sanitaria", "emergencia", "incendio", "sismo", "terremoto", "derrame", "corte de luz", "corte de agua", "ataque incendiario")):
        emoji = "🚨"
        pregunta = "¿Cómo ves el manejo de esta emergencia? Te leemos 👇"
        tag_extra = "#EmergenciaChile"
    elif any(p in norm for p in ("fiscalia", "prision preventiva", "formaliza", "corte suprema", "tribunal", "carabineros", "pdi", "detenido", "imputado", "condena", "caso audio", "corrupcion")):
        emoji = "⚖️"
        pregunta = "¿Qué te parece esta decisión judicial? Deja tu opinión 👇"
        tag_extra = "#JusticiaChile"
    elif any(p in norm for p in ("congreso", "senado", "diputado", "reforma", "proyecto de ley", "ley de 40 horas", "acusacion constitucional")):
        emoji = "🏛️"
        pregunta = "¿Estás a favor o en contra de esta medida? Comenta 👇"
        tag_extra = "#CongresoChile"
    elif any(p in norm for p in ("empleo", "desempleo", "sueldo", "pension", "subsidio", "bono", "inflacion", "ipc", "isapre", "fonasa")):
        emoji = "🇨🇱"
        pregunta = "¿Cómo crees que impacta esto a las familias en Chile? Te leemos 👇"
        tag_extra = "#EconomiaChile"
    elif categoria == "POLÍTICA":
        emoji = "🏛️"
        pregunta = "¿Qué opinas sobre esta postura? Te leemos en los comentarios 👇"
        tag_extra = "#PoliticaChile"
    else:
        emoji = "🇨🇱"
        pregunta = "¿Qué opinas de esta noticia? Te leemos en los comentarios 👇"
        tag_extra = "#ActualidadChile"

    hashtags = f"#Chile #NoticiasChile {tag_extra} #Revuelvo"
    return emoji, pregunta, hashtags


def construir_copy_editorial(titular_limpio, contexto, categoria="NACIONAL", max_chars=870):
    """
    Redacta un post periodístico limpio, fluido y 100% completo sin necesidad de API externa:
    - Evita repetir el titular en el primer párrafo
    - Selecciona solo oraciones completas que calcen exactamente en el límite de Telegram
    - Mantiene siempre gancho, desarrollo en 2 párrafos, pregunta de debate y hashtags
    """
    emoji, pregunta, hashtags = _elegir_estilo_editorial(titular_limpio, contexto, categoria)
    gancho = f"{emoji} {asegurar_puntuacion_final(titular_limpio)}"

    tokens_titular = extraer_tokens_clave(titular_limpio)
    oraciones_crudas = dividir_oraciones_espanol(contexto)

    oraciones_validas = []
    for oracion in oraciones_crudas:
        o = limpiar_ruido_redaccion(oracion)
        if len(o) < 35:
            continue
        # Evitar repetir casi literalmente el titular en el primer párrafo
        tokens_o = extraer_tokens_clave(o)
        if tokens_titular and tokens_o:
            solapamiento = len(tokens_titular & tokens_o) / max(1, len(tokens_o))
            if solapamiento >= 0.78 and len(o) <= len(titular_limpio) + 30:
                continue
        oraciones_validas.append(o)

    fijos_u16 = longitud_telegram(f"{gancho}\n\n{pregunta}\n\n{hashtags}")
    presupuesto_cuerpo = max(120, max_chars - fijos_u16 - 2)

    if oraciones_validas:
        cuerpo = empaquetar_oraciones_en_parrafos(oraciones_validas, presupuesto_cuerpo, max_parrafos=2)
    else:
        cuerpo = ""

    partes = [x for x in (gancho, cuerpo, pregunta, hashtags) if x]
    return ajustar_copy_a_limite("\n\n".join(partes), max_chars)


def parafrasear_para_redes(titular_limpio, texto_articulo, categoria="NACIONAL", max_chars=870, resumen_rss=""):
    contexto = (texto_articulo or "").strip() or (resumen_rss or "").strip() or titular_limpio
    objetivo_ia = max(480, max_chars - 50)

    if API_KEY_NOTICIAS:
        try:
            resp = requests.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {API_KEY_NOTICIAS}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": "llama-3.3-70b-versatile",
                    "temperature": 0.55,
                    "max_tokens": 340,
                    "messages": [
                        {
                            "role": "system",
                            "content": (
                                "Eres editor jefe de redes sociales para un medio noticioso chileno en Instagram y Facebook (Revuelvo). "
                                "Redacta el texto completo de la publicación parafraseando la noticia con palabras propias, tono periodístico ágil, "
                                "claro, cercano e informativo. Incluye los datos clave más relevantes (cifras, fechas, comunas, autoridades o consecuencias). "
                                "Prohibido mencionar otros medios, poner enlaces o usar formato markdown (no uses **asteriscos** ni # encabezados).\n\n"
                                f"LÍMITE ESTRICTO DE LONGITUD: El texto completo (incluyendo título, párrafos, pregunta y hashtags) "
                                f"DEBE medir entre 480 y {objetivo_ia} caracteres y NUNCA superar {max_chars} caracteres. "
                                "Todas las oraciones deben cerrar con punto final completo.\n\n"
                                "Estructura obligatoria (separada por una línea en blanco):\n"
                                "1) Línea inicial con 1 emoji acorde al tema + gancho informativo potente (1 oración breve).\n"
                                "2) Cuerpo de 2 párrafos cortos y concretos (2 a 3 líneas cada uno) con el desarrollo de la noticia.\n"
                                "3) 1 pregunta breve y directa para generar debate en comentarios.\n"
                                "4) 4 hashtags relevantes de Chile (#Chile #NoticiasChile ... #Revuelvo)."
                            ),
                        },
                        {
                            "role": "user",
                            "content": f"Categoría: {categoria}\nTitular: {titular_limpio}\n\nTexto completo de la noticia:\n{contexto}",
                        },
                    ],
                },
                timeout=25,
            )
            resp.raise_for_status()
            contenido = resp.json()["choices"][0]["message"]["content"].strip()
            if contenido:
                ajustado = ajustar_copy_a_limite(contenido, max_chars)
                if ajustado:
                    return ajustado
        except Exception as e:
            print(f"Error en API parafraseo: {type(e).__name__}")

    return construir_copy_editorial(titular_limpio, contexto, categoria=categoria, max_chars=max_chars)


def enviar_telegram_con_foto(imagen_bytes, copy_texto, url_publica):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendPhoto"
    url_limpia = url_publica.strip()
    max_copy = calcular_presupuesto_caption(url_limpia)
    copy_final = ajustar_copy_a_limite(copy_texto, max_copy)

    imagen_bytes.seek(0)
    files = {"photo": ("post_revuelvo.jpg", imagen_bytes, "image/jpeg")}
    botones = {
        "inline_keyboard": [
            [
                {"text": "✅ Publicar en IG y FB", "callback_data": "publicar"},
                {"text": "❌ Descartar", "callback_data": "descartar"},
            ]
        ]
    }
    sufijo_url = f"\n\nIMG_URL: {url_limpia}"
    caption_final = f"{copy_final}{sufijo_url}"

    data = {
        "chat_id": CHAT_ID,
        "caption": caption_final,
        "reply_markup": json.dumps(botones),
    }
    resp = requests.post(url, data=data, files=files, timeout=25)
    print(f"Telegram status: {resp.status_code} (caption_u16={longitud_telegram(caption_final)})")
    resp.raise_for_status()


# ============================================================================
# PROCESAMIENTO Y ORQUESTACIÓN PRINCIPAL
# ============================================================================


def procesar_candidata(cand, categoria):
    link = cand["link"]
    titulo_limpio = cand["titulo"]
    item = cand["item"]

    foto_rss = None
    for enc in getattr(item, "enclosures", []) + getattr(item, "media_content", []):
        href = enc.get("href") or enc.get("url")
        foto_rss = descargar_imagen_valida(href, link)
        if foto_rss:
            break

    foto_articulo, texto_articulo = extraer_datos_articulo(link)

    # Preferir la imagen de mayor resolución entre RSS y artículo
    if foto_rss and foto_articulo:
        area_rss = foto_rss.size[0] * foto_rss.size[1]
        area_art = foto_articulo.size[0] * foto_articulo.size[1]
        foto_final = foto_articulo if area_art >= area_rss else foto_rss
    else:
        foto_final = foto_articulo or foto_rss

    if not foto_final:
        print(f"Descartada por falta de imagen válida: {titulo_limpio}")
        return False

    # Segunda validación usando el cuerpo real del artículo (atrapa notas engañosas)
    if texto_articulo:
        norm_cuerpo = normalizar_texto(texto_articulo[:600])
        if len(PATRONES_DEPORTES.findall(norm_cuerpo)) >= 3:
            print(f"Descartada por contenido deportivo en cuerpo: {titulo_limpio}")
            return False
        if len(PATRONES_CINE_ENTRETENCION.findall(norm_cuerpo)) >= 3:
            print(f"Descartada por contenido de cine/espectáculos en cuerpo: {titulo_limpio}")
            return False

    resumen_rss = re.sub(r"<[^>]+>", " ", getattr(item, "summary", "") or "")
    resumen_rss = re.sub(r"\s+", " ", resumen_rss).strip()

    imagen_post = generar_post_imagen(foto_final, titulo_limpio, categoria)
    try:
        url_publica, proveedor = subir_imagen_confiable(imagen_post)
        if not url_publica:
            print(f"Descartada porque ningún host devolvió URL JPEG verificada: {titulo_limpio}")
            return False

        presupuesto_copy = calcular_presupuesto_caption(url_publica)
        copy_parafraseado = parafrasear_para_redes(
            titulo_limpio,
            texto_articulo,
            categoria=categoria,
            max_chars=presupuesto_copy,
            resumen_rss=resumen_rss,
        )
        enviar_telegram_con_foto(imagen_post, copy_parafraseado, url_publica)
        print(f"Enviada [{categoria}] ({proveedor}): {titulo_limpio}")
        return True
    finally:
        imagen_post.close()


def revisar():
    if not BOT_TOKEN or not CHAT_ID:
        raise RuntimeError("Faltan secrets obligatorios (BOT_TOKEN o CHAT_ID).")

    enviadas_lista, enviadas_set = cargar_historial()
    tokens_recientes = [tokens_desde_url(u) for u in enviadas_lista[-120:]]
    ahora = time.time()

    senales_tendencia = recolectar_senales_tendencia()

    candidatas = []
    descartes = {}

    for fuente, url_feed, modo_seccion, prioridad in FEEDS:
        medio_base = fuente.split()[0]
        try:
            feed = descargar_feed(url_feed, timeout=15)
            entradas = feed.entries[:MAX_ENTRADAS_POR_FEED]
            if not entradas:
                print(f"Feed vacío ({fuente})")
                continue

            for pos, item in enumerate(entradas):
                link = (getattr(item, "link", "") or "").strip()
                titulo_raw = (getattr(item, "title", "") or "").strip()
                if not link or not titulo_raw or link in enviadas_set:
                    continue

                ts = obtener_timestamp_entrada(item)
                if ts is not None and (ahora - ts) > (MAX_EDAD_NOTICIA_HORAS * 3600):
                    continue

                resumen = re.sub(r"<[^>]+>", " ", getattr(item, "summary", "") or "")
                cats_rss = extraer_categorias_rss(item)
                aceptada, categoria, motivo = clasificar_y_filtrar_noticia(
                    titulo_raw,
                    link,
                    resumen=resumen,
                    categorias_rss=cats_rss,
                    modo_seccion=modo_seccion,
                )
                if not aceptada:
                    descartes[motivo] = descartes.get(motivo, 0) + 1
                    continue

                titulo_limpio = limpiar_titulo(titulo_raw)
                tokens = extraer_tokens_clave(titulo_limpio) | tokens_desde_url(link)
                if any(son_misma_noticia(tokens, prev) for prev in tokens_recientes):
                    descartes["duplicada_por_tema"] = descartes.get("duplicada_por_tema", 0) + 1
                    continue

                candidatas.append(
                    {
                        "fuente": fuente,
                        "medio_base": medio_base,
                        "link": link,
                        "titulo": titulo_limpio,
                        "item": item,
                        "categoria": categoria,
                        "tokens": tokens,
                        "ts": ts,
                        "pos": pos,
                        "prioridad": prioridad,
                    }
                )
        except Exception as e:
            print(f"Error en feed {fuente}: {type(e).__name__}")

    print(f"Candidatas Nacional/Política válidas: {len(candidatas)} | Descartes: {descartes}")

    clusters = puntuar_y_seleccionar_tendencias(candidatas, senales_tendencia, ahora=ahora)
    enviadas_en_corrida = 0
    nuevas = False

    for cluster in clusters:
        if enviadas_en_corrida >= MAX_POSTS_POR_CORRIDA:
            break
        if cluster["puntaje"] < PUNTAJE_MINIMO_PUBLICACION:
            continue

        categoria = cluster["categoria"]
        publicada = False
        for cand in cluster["miembros"]:
            if cand["link"] in enviadas_set:
                continue
            print(
                f"Evaluando tendencia (score={cluster['puntaje']}, medios={len(cluster['medios'])}, "
                f"cat={categoria}): {cand['titulo']}"
            )
            if procesar_candidata(cand, categoria):
                # Registrar todas las URLs del cluster para no repetir la misma noticia después
                for miembro in cluster["miembros"]:
                    if miembro["link"] not in enviadas_set:
                        enviadas_set.add(miembro["link"])
                        enviadas_lista.append(miembro["link"])
                tokens_recientes.append(cluster["tokens_union"])
                enviadas_en_corrida += 1
                nuevas = True
                publicada = True
                time.sleep(3)
                break

        if not publicada:
            print(f"Cluster sin imagen válida en sus {len(cluster['miembros'])} fuente(s).")

    if nuevas:
        guardar_historial(enviadas_lista)

    limpiar_media_github()
    print(f"Corrida finalizada. Noticias enviadas: {enviadas_en_corrida}")


if __name__ == "__main__":
    revisar()
