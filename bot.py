import base64
import io
import json
import os
import re
import textwrap
import time
from urllib.parse import urljoin, urlparse

import feedparser
import requests
from bs4 import BeautifulSoup
from PIL import Image, ImageDraw, ImageFont, ImageOps

BOT_TOKEN = os.environ.get("BOT_TOKEN", "").strip()
CHAT_ID = os.environ.get("CHAT_ID", "").strip()
IMGBB_KEY = os.environ.get("IMGBB_KEY", "").strip()
API_KEY_NOTICIAS = os.environ.get("NOTICIAS", "").strip()

HISTORIAL = "enviadas.json"
REGISTRO_IMAGENES = "imagenes_subidas.json"
FUENTE_PATH = "Anton-Regular.ttf"

# Limpieza de imágenes antiguas
MAX_EDAD_HORAS = 24
BORRADO_DIARIO_BASE = 50
MULTIPLICADOR_ACORDE = 2  # Permite subir el cupo si en el día entran muchas noticias

REVUELVO_URL = "https://revuelvo.cl"
REVUELVO_DATA_URL = f"{REVUELVO_URL}/data.js"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept-Language": "es-CL,es;q=0.9",
}

PALABRAS_LOGO_O_BASURA = (
    "logo", "favicon", "avatar", "icon", "sprite", "banner", "default", "placeholder", "revuelvo", "google"
)


def cargar_historial():
    if os.path.exists(HISTORIAL):
        try:
            with open(HISTORIAL, "r", encoding="utf-8") as f:
                return set(json.load(f))
        except Exception:
            return set()
    return set()


def guardar_historial(datos):
    with open(HISTORIAL, "w", encoding="utf-8") as f:
        json.dump(list(datos)[-500:], f, indent=2)


def cargar_registro_imagenes():
    if os.path.exists(REGISTRO_IMAGENES):
        try:
            with open(REGISTRO_IMAGENES, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    return data
        except Exception:
            pass
    return {"items": [], "borradas_24h": []}


def guardar_registro_imagenes(registro):
    registro["items"] = registro.get("items", [])[-1500:]
    ahora = time.time()
    registro["borradas_24h"] = [t for t in registro.get("borradas_24h", []) if ahora - t < 86400]
    with open(REGISTRO_IMAGENES, "w", encoding="utf-8") as f:
        json.dump(registro, f, indent=2)


def resolver_url_real(url):
    if not url or "news.google.com" not in url:
        return url
    try:
        path_parts = [p for p in urlparse(url).path.split("/") if p]
        token = ""
        for idx, part in enumerate(path_parts):
            if part in ("articles", "rss", "read") and idx + 1 < len(path_parts):
                token = path_parts[idx + 1]
                break
        if token:
            padded = token + "=" * ((4 - len(token) % 4) % 4)
            decoded_bytes = base64.urlsafe_b64decode(padded.encode("utf-8"))
            decoded_str = decoded_bytes.decode("latin1", errors="ignore")
            urls_encontradas = re.findall(r"https?://[^\s\"'<>\\x00-\\x1f]+", decoded_str)
            for u in urls_encontradas:
                limpia = u.rstrip(").,;\"'")
                if "google.com" not in limpia and "gstatic.com" not in limpia:
                    return limpia
    except Exception:
        pass
    try:
        resp = requests.get(url, headers=HEADERS, timeout=10, allow_redirects=True)
        if "news.google.com" not in resp.url:
            return resp.url
        soup = BeautifulSoup(resp.text, "html.parser")
        c_tag = soup.find("a", href=re.compile(r"^https?://(?!.*google\.com)"))
        if c_tag and c_tag.get("href"):
            return c_tag["href"]
    except Exception:
        pass
    return url


def limpiar_titulo(titulo):
    texto = re.sub(r"\s+", " ", titulo or "").strip()
    texto = re.split(
        r"\s+[\|\-–]\s+(?:Cooperativa|BioBioChile|T13|EMOL|La Tercera|24Horas|Meganoticias|CHV|ADN|CNN Chile|El Mostrador|Google News).*$",
        texto,
        flags=re.IGNORECASE,
    )[0]
    return texto.strip()


RUTAS_EXCLUIDAS = (
    "/deportes/", "/futbol/", "/tenis/", "/basquetbol/", "/motorsport/",
    "/espectaculos/", "/entretencion/", "/entretenimiento/", "/cultura/",
    "/cine/", "/musica/", "/series/", "/television/", "/tv/", "/farandula/",
    "/tendencias/", "/tecnologia/", "/gaming/", "/horoscopo/", "/cocina/",
    "/recetas/", "/viajes/", "/autos/", "/vida-actual/", "/magazine/",
)

PALABRAS_EXCLUIDAS = (
    # Fútbol y deportes
    "fútbol", "futbol", "gol ", "goles", "colo-colo", "colo colo", "u. de chile",
    "u de chile", "universidad de chile", "universidad católica", "anfp",
    "selección chilena", "la roja", "champions", "libertadores", "sudamericana",
    "premier league", "la liga", "serie a", "bundesliga", "copa chile",
    "campeonato nacional", "superclásico", "superclasico", "fichaje", "dt ",
    "entrenador", "arquero", "delantero", "mediocampista", "tenis", "tabilo",
    "jarry", "garin", "básquetbol", "basquetbol", "nba", "fórmula 1", "formula 1",
    "boxeo", "ufc", "atletismo", "natación", "maratón", "olímpic", "panamericanos",
    "mundial de", "rashford", "pochettino", "mourinho", "messi", "ronaldo",
    # Conciertos, música, cine, series y espectáculos
    "concierto", "conciertos", "recital", "lollapalooza", "movistar arena",
    "estadio nacional recibe", "gira musical", "álbum", "album", "nuevo disco",
    "canción", "cancion", "cantante", "banda sonora", "telonero", "entradas para",
    "preventa", "puntoticket", "ticketmaster", "película", "pelicula", "películas",
    "cine", "cartelera", "taquilla", "estreno", "netflix", "disney+", "hbo",
    "amazon prime", "paramount+", "serie de", "nueva temporada", "tráiler",
    "trailer", "actor", "actriz", "oscar", "grammy", "emmy", "farándula",
    "farandula", "reality", "gran hermano", "miss universo", "festival de viña",
    "gala de viña", "influencer", "tiktoker", "youtuber", "streamer",
    # Otros temas fuera de foco
    "horóscopo", "horoscopo", "signos del zodiaco", "receta de", "videojuego",
    "playstation", "xbox", "nintendo", "truco de whatsapp", "iphone",
)


def es_noticia_nacional_o_politica(titulo, url="", fuente=""):
    url_baja = (url or "").lower()
    if any(ruta in url_baja for ruta in RUTAS_EXCLUIDAS):
        return False

    texto = f" {titulo} ".lower()
    if any(p in texto for p in PALABRAS_EXCLUIDAS):
        return False

    return True


def detectar_categoria(titulo, fuente=""):
    texto = f"{titulo} {fuente}".lower()
    if any(p in texto for p in (
        "dólar", "dolar", "inflación", "inflacion", "ipc", "imacec", "economía", "economia",
        "banco central", "subsidio", "empleo", "desempleo", "sueldo", "pensión", "pension",
        "afp", "isapre", "fonasa", "bencina", "combustible", "tarifa", "impuesto", "colusión", "pyme"
    )):
        return "ECONOMÍA"
    if any(p in texto for p in (
        "gobierno", "presidente", "ministro", "ministra", "diputado", "senador", "congreso",
        "cámara", "senado", "proyecto de ley", "ley", "gabinete", "elección", "eleccion",
        "kast", "boric", "alcalde", "municip", "republicano", "udi", "rn", "pc", "ps",
        "frente amplio", "contraloría", "moneda", "la moneda", "reforma"
    )):
        return "POLÍTICA"
    if any(p in texto for p in (
        "sismo", "terremoto", "tsunami", "shoa", "senapred", "lluvia", "alerta", "incendio",
        "accidente", "choque", "camión", "camion", "ruta", "carabineros", "pdi", "detenido",
        "formalizado", "fiscalía", "homicidio", "robo", "encerrona", "portonazo"
    )):
        return "ACTUALIDAD"
    return "NACIONAL"


def descargar_imagen_valida(img_url, base_url=""):
    if not img_url:
        return None
    url_final = urljoin(base_url, img_url.strip())
    baja = url_final.lower()
    if any(p in baja for p in PALABRAS_LOGO_O_BASURA) or baja.endswith(".svg"):
        return None
    try:
        resp = requests.get(url_final, headers=HEADERS, timeout=12, allow_redirects=True)
        resp.raise_for_status()
        img = Image.open(io.BytesIO(resp.content))
        img.load()
        w, h = img.size
        if w < 450 or h < 260:
            return None
        return img.convert("RGB")
    except Exception:
        return None


def extraer_datos_articulo(url):
    texto_articulo = ""
    img_articulo = None
    try:
        resp = requests.get(url, headers=HEADERS, timeout=14, allow_redirects=True)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")

        for selector in [
            ("meta", {"property": "og:image"}),
            ("meta", {"name": "twitter:image"}),
            ("meta", {"property": "og:image:secure_url"}),
        ]:
            tag = soup.find(*selector)
            if tag and tag.get("content"):
                foto = descargar_imagen_valida(tag["content"], resp.url)
                if foto:
                    img_articulo = foto
                    break

        if not img_articulo:
            contenedores = soup.find_all(["article", "main"]) or [soup]
            for cont in contenedores:
                for img_tag in cont.find_all("img"):
                    candidata = (
                        img_tag.get("data-src")
                        or img_tag.get("data-lazy-src")
                        or img_tag.get("src")
                    )
                    foto = descargar_imagen_valida(candidata, resp.url)
                    if foto:
                        img_articulo = foto
                        break
                if img_articulo:
                    break

        parrafos = []
        for p in soup.find_all("p"):
            txt = re.sub(r"\s+", " ", p.get_text(" ", strip=True))
            if len(txt) >= 50 and not any(
                x in txt.lower()
                for x in ("cookies", "suscríbete", "compartir", "publicidad", "derechos reservados", "lee también", "revisa también")
            ):
                parrafos.append(txt)
        texto_articulo = "\n".join(parrafos[:8])[:2800]
    except Exception as e:
        print(f"Error leyendo artículo {url}: {type(e).__name__}")

    return img_articulo, texto_articulo


def cargar_fuente(tamano):
    if os.path.exists(FUENTE_PATH):
        try:
            return ImageFont.truetype(FUENTE_PATH, tamano)
        except Exception:
            pass
    return ImageFont.load_default()


def generar_post_imagen(foto_noticia, titulo, categoria="NACIONAL"):
    ANCHO, ALTO = 1080, 1350  # Formato 4:5 ideal para Instagram y Facebook
    ALTO_FOTO = 980
    ALTO_TEXTO_AREA = ALTO - ALTO_FOTO  # Bloque inferior oscuro (370 px)
    COLOR_FONDO = (17, 17, 17)  # #111111
    COLOR_AMARILLO = "#FFE600"
    COLOR_ROJO = "#C81E1E"

    canvas = Image.new("RGB", (ANCHO, ALTO), COLOR_FONDO)

    # 1. Foto principal con encuadre superior para proteger rostros
    foto_ajustada = ImageOps.fit(
        foto_noticia,
        (ANCHO, ALTO_FOTO),
        method=Image.Resampling.LANCZOS,
        centering=(0.5, 0.25),
    ).convert("RGBA")

    # 2. Degradado suave hacia #111111 en los últimos 280 px de la foto
    gradiente = Image.new("RGBA", (ANCHO, ALTO_FOTO), (0, 0, 0, 0))
    draw_g = ImageDraw.Draw(gradiente)
    ALTO_GRAD = 280
    inicio_y = ALTO_FOTO - ALTO_GRAD
    for i in range(ALTO_GRAD):
        alpha = int(255 * (i / ALTO_GRAD) ** 1.6)
        draw_g.line([(0, inicio_y + i), (ANCHO, inicio_y + i)], fill=(*COLOR_FONDO, alpha))

    foto_con_grad = Image.alpha_composite(foto_ajustada, gradiente).convert("RGB")
    canvas.paste(foto_con_grad, (0, 0))

    draw = ImageDraw.Draw(canvas)

    # 3. Pastillas superiores izquierda: REVUELVO (roja) + CATEGORÍA (amarilla)
    margin_x, margin_y = 44, 44

    font_logo = cargar_fuente(34)
    logo_txt = "REVUELVO"
    bbox_logo = draw.textbbox((0, 0), logo_txt, font=font_logo)
    w_logo = bbox_logo[2] - bbox_logo[0]
    h_logo = bbox_logo[3] - bbox_logo[1]
    pad_lx, pad_ly = 22, 10
    logo_w = w_logo + pad_lx * 2
    logo_h = h_logo + pad_ly * 2

    draw.rounded_rectangle(
        [margin_x, margin_y, margin_x + logo_w, margin_y + logo_h],
        radius=12,
        fill=COLOR_ROJO,
    )
    draw.text(
        (margin_x + pad_lx, margin_y + pad_ly - bbox_logo[1]),
        logo_txt,
        font=font_logo,
        fill="#FFFFFF",
    )

    font_cat = cargar_fuente(22)
    cat_txt = categoria.upper()
    bbox_cat = draw.textbbox((0, 0), cat_txt, font=font_cat)
    w_cat = bbox_cat[2] - bbox_cat[0]
    h_cat = bbox_cat[3] - bbox_cat[1]
    pad_cx, pad_cy = 18, 10
    cat_w = w_cat + pad_cx * 2
    cat_h = h_cat + pad_cy * 2
    cat_x = margin_x + logo_w + 14
    cat_y = margin_y + (logo_h - cat_h) // 2

    draw.rounded_rectangle(
        [cat_x, cat_y, cat_x + cat_w, cat_y + cat_h],
        radius=cat_h // 2,
        fill=COLOR_AMARILLO,
    )
    draw.text(
        (cat_x + pad_cx, cat_y + pad_cy - bbox_cat[1]),
        cat_txt,
        font=font_cat,
        fill="#111111",
    )

    # 4. Titular en amarillo condensado en el bloque oscuro inferior
    texto_mayus = limpiar_titulo(titulo).upper()
    padding_lat = 64
    max_ancho_texto = ANCHO - (padding_lat * 2)

    tamano_fuente = 82
    lineas = [texto_mayus]
    font_titulo = cargar_fuente(tamano_fuente)

    while tamano_fuente >= 44:
        font_titulo = cargar_fuente(tamano_fuente)
        ancho_prom = max(12.0, draw.textlength("M", font=font_titulo) * 0.56)
        chars_por_linea = max(12, int(max_ancho_texto / ancho_prom))
        lineas = textwrap.wrap(texto_mayus, width=chars_por_linea)

        altura_linea = int(tamano_fuente * 1.12)
        altura_total = len(lineas) * altura_linea
        if altura_total <= ALTO_TEXTO_AREA - 60 and len(lineas) <= 3:
            break
        tamano_fuente -= 4

    lineas = lineas[:3]
    altura_linea = int(tamano_fuente * 1.12)
    altura_total = len(lineas) * altura_linea
    y_actual = ALTO_FOTO + max(10, (ALTO_TEXTO_AREA - altura_total) // 2 - 12)

    for linea in lineas:
        w_linea = draw.textlength(linea, font=font_titulo)
        x_linea = max(padding_lat, (ANCHO - w_linea) / 2)
        draw.text((x_linea, y_actual), linea, font=font_titulo, fill=COLOR_AMARILLO)
        y_actual += altura_linea

    salida = io.BytesIO()
    canvas.save(salida, format="JPEG", quality=92, optimize=True)
    salida.seek(0)
    return salida


def subir_a_imgbb(imagen_bytes):
    if not IMGBB_KEY:
        print("IMGBB_KEY no configurada.")
        return "", ""
    if imagen_bytes.getbuffer().nbytes < 1000:
        print("Imagen generada vacía o demasiado pequeña.")
        return "", ""

    imagen_bytes.seek(0)
    imagen_b64 = base64.b64encode(imagen_bytes.read()).decode("utf-8")

    for intento in range(3):
        try:
            resp = requests.post(
                "https://api.imgbb.com/1/upload",
                data={"key": IMGBB_KEY, "image": imagen_b64},
                timeout=30,
            )
            if not resp.ok:
                try:
                    err_obj = resp.json().get("error")
                    if isinstance(err_obj, dict):
                        err_msg = err_obj.get("message", str(err_obj))
                    elif err_obj:
                        err_msg = str(err_obj)
                    else:
                        err_msg = resp.text[:150] or "sin detalle"
                except Exception:
                    err_msg = resp.text[:150] or "sin detalle"
                if IMGBB_KEY:
                    err_msg = err_msg.replace(IMGBB_KEY, "***")
                print(f"Error subiendo a ImgBB (intento {intento + 1}): HTTP {resp.status_code} - {err_msg}")
                time.sleep(2.5)
                continue

            payload = resp.json()
            if not payload.get("success"):
                err_obj = payload.get("error")
                error_msg = err_obj.get("message", str(err_obj)) if isinstance(err_obj, dict) else "sin detalle"
                raise ValueError(f"Respuesta ImgBB sin éxito: {error_msg}")

            data = payload.get("data", {})
            imagen_info = data.get("image") or {}
            url_img = imagen_info.get("url") or data.get("url") or data.get("display_url") or ""
            delete_url = data.get("delete_url") or ""
            if url_img.startswith("http"):
                return url_img, delete_url
        except Exception as e:
            err_txt = str(e)
            if IMGBB_KEY:
                err_txt = err_txt.replace(IMGBB_KEY, "***")
            print(f"Error subiendo a ImgBB (intento {intento + 1}): {type(e).__name__}: {err_txt}")
            time.sleep(2.5)
    return "", ""


def subir_a_litterbox(imagen_bytes):
    if imagen_bytes.getbuffer().nbytes < 1000:
        return ""
    for intento in range(2):
        try:
            imagen_bytes.seek(0)
            resp = requests.post(
                "https://litterbox.catbox.moe/resources/internals/api.php",
                data={"reqtype": "fileupload", "time": "24h"},
                files={"fileToUpload": ("post_revuelvo.jpg", imagen_bytes, "image/jpeg")},
                timeout=30,
            )
            resp.raise_for_status()
            url_img = resp.text.strip()
            if url_img.startswith("http"):
                print("Respaldo OK: imagen subida a Litterbox (expira en 24h).")
                return url_img
        except Exception as e:
            print(f"Error en respaldo Litterbox (intento {intento + 1}): {type(e).__name__}")
            time.sleep(2)
    return ""


def subir_imagen_con_respaldo(imagen_bytes):
    url_img, delete_url = subir_a_imgbb(imagen_bytes)
    if url_img:
        return url_img, delete_url, "imgbb"

    url_respaldo = subir_a_litterbox(imagen_bytes)
    if url_respaldo:
        return url_respaldo, "", "litterbox"

    return "", "", ""


def borrar_de_imgbb(delete_url):
    if not delete_url:
        return False
    try:
        resp = requests.get(delete_url, headers=HEADERS, timeout=15, allow_redirects=True)
        return resp.status_code < 400
    except Exception as e:
        print(f"No se pudo borrar imagen en ImgBB: {type(e).__name__}")
        return False


def limpiar_imagenes_antiguas(registro, noticias_recibidas_hoy=0):
    ahora = time.time()
    umbral_segundos = MAX_EDAD_HORAS * 3600
    borradas_24h = [t for t in registro.get("borradas_24h", []) if ahora - t < 86400]

    cupo_objetivo_diario = max(BORRADO_DIARIO_BASE, noticias_recibidas_hoy * MULTIPLICADOR_ACORDE)
    cupo_restante = max(0, cupo_objetivo_diario - len(borradas_24h))

    items = registro.get("items", [])
    restantes = []
    borradas_en_corrida = 0

    for item in items:
        ts = item.get("ts", 0)
        proveedor = item.get("provider", "imgbb")
        delete_url = item.get("delete_url", "")

        if proveedor == "litterbox" and (ahora - ts >= 24 * 3600):
            continue

        if (ahora - ts >= umbral_segundos) and cupo_restante > 0:
            if proveedor == "imgbb" and delete_url:
                if borrar_de_imgbb(delete_url):
                    borradas_24h.append(ahora)
                    borradas_en_corrida += 1
                    cupo_restante -= 1
                else:
                    restantes.append(item)
            else:
                borradas_24h.append(ahora)
                borradas_en_corrida += 1
                cupo_restante -= 1
        else:
            restantes.append(item)

    registro["items"] = restantes
    registro["borradas_24h"] = borradas_24h
    if borradas_en_corrida:
        print(f"Limpieza de imágenes: {borradas_en_corrida} eliminadas (cupo 24h: {len(borradas_24h)}/{cupo_objetivo_diario}).")
    return borradas_en_corrida > 0


def recortar_limpio(texto, max_chars):
    texto = (texto or "").strip()
    if len(texto) <= max_chars:
        return texto

    candidato = texto[:max_chars]
    # Intentar cortar en el último fin de oración completo
    for match in reversed(list(re.finditer(r'[.!?]["”\'\)]*(?:\s|$)', candidato))):
        idx = match.end()
        if idx >= max_chars * 0.45:
            return candidato[:idx].strip()

    # Si no hay fin de oración razonable, cortar en el último espacio
    corte_espacio = candidato.rfind(" ", 0, max_chars - 1)
    if corte_espacio > 0:
        return candidato[:corte_espacio].rstrip(" ,;:-") + "…"
    return candidato[: max_chars - 1].rstrip() + "…"


def construir_cuerpo_por_oraciones(oraciones, max_chars=580):
    seleccionadas = []
    largo_actual = 0
    for oracion in oraciones:
        oracion = oracion.strip()
        if not oracion:
            continue
        extra = len(oracion) + (2 if seleccionadas else 0)
        if largo_actual + extra <= max_chars:
            seleccionadas.append(oracion)
            largo_actual += extra
        else:
            break
    if seleccionadas:
        return "\n\n".join(seleccionadas)
    if oraciones:
        return recortar_limpio(oraciones[0], max_chars)
    return ""


def generar_contenido_editorial(titular_limpio, texto_articulo, fuente=""):
    contexto = texto_articulo.strip() or titular_limpio
    categoria_def = detectar_categoria(titular_limpio, fuente)

    if API_KEY_NOTICIAS:
        modelos_groq = ["openai/gpt-oss-120b", "openai/gpt-oss-20b"]
        for modelo in modelos_groq:
            for intento in range(2):
                try:
                    resp = requests.post(
                        "https://api.groq.com/openai/v1/chat/completions",
                        headers={
                            "Authorization": f"Bearer {API_KEY_NOTICIAS}",
                            "Content-Type": "application/json",
                        },
                        json={
                            "model": modelo,
                            "temperature": 0.65,
                            "max_completion_tokens": 1200,
                            "reasoning_effort": "low",
                            "include_reasoning": False,
                            "response_format": {"type": "json_object"},
                            "messages": [
                                {
                                    "role": "system",
                                    "content": (
                                        "Eres editor jefe de un medio noticioso chileno de alto alcance en Instagram y Facebook (Revuelvo). "
                                        "Debes responder ÚNICAMENTE un JSON válido con las claves: "
                                        "`es_nacional_o_politica` (boolean), `categoria` (string), `titular_imagen` (string), `copy_redes` (string).\n\n"
                                        "REGLA ESTRICTA DE FILTRO (`es_nacional_o_politica`):\n"
                                        "- Devuelve `true` SOLO si la noticia trata sobre actualidad nacional de Chile o política chilena "
                                        "(gobierno, congreso, leyes, economía/bolsillo en Chile, seguridad/policial en Chile, servicios públicos, "
                                        "transporte, salud, educación o emergencias en Chile).\n"
                                        "- Devuelve `false` si trata sobre deportes/fútbol/tenis, conciertos/recitales/música, películas/cine/series/TV, "
                                        "farándula, espectáculos, tecnología/videojuegos, horóscopo, o noticias internacionales sin impacto directo en Chile.\n\n"
                                        "CATEGORÍA (`categoria`):\n"
                                        "- Elige exactamente una de: \"POLÍTICA\", \"NACIONAL\", \"ECONOMÍA\", \"ACTUALIDAD\".\n\n"
                                        "TITULAR PARA LA IMAGEN (`titular_imagen`):\n"
                                        "- Se imprime en tipografía condensada gigante (Anton) sobre 2 a 3 líneas cortas en la foto.\n"
                                        "- Reescribe el titular para hacerlo directo y de alto impacto, sin mentir ni inventar datos.\n"
                                        "- ESTRICTO: entre 5 y 8 palabras (ideal 35 a 52 caracteres, máximo 58 caracteres) para que quede en 2 o 3 líneas grandes sin achicar la letra.\n"
                                        "- Usa verbos fuertes y foco en la gente o tensión (ej: \"GOLPE AL BOLSILLO POR ALZA DE LUZ\", "
                                        "\"TENSIÓN EN EL CONGRESO POR REFORMA\", \"ALERTA EN SANTIAGO POR CORTE DE AGUA\").\n"
                                        "- Sin emojis, sin comillas y sin punto final.\n\n"
                                        "TEXTO DE LA PUBLICACIÓN (`copy_redes`):\n"
                                        "- Parafrasea con palabras propias, tono ágil, cercano e informativo, con todos los datos concretos "
                                        "(cifras, montos, fechas, comunas, autoridades o consecuencias). Prohibido mencionar otros medios o poner enlaces.\n"
                                        "- Adapta el emoji inicial y el enfoque según la categoría:\n"
                                        "  * ECONOMÍA: inicia con 💰 o 📉 y enfócate en cuánto sube/baja, montos o a quién beneficia/afecta en el bolsillo.\n"
                                        "  * POLÍTICA: inicia con ⚖️ o 🏛️ y enfócate en el conflicto, votación, proyecto de ley o impacto institucional.\n"
                                        "  * ACTUALIDAD (seguridad/emergencias): inicia con 🚨 y enfócate en comuna/región, afectados, operativos o alertas.\n"
                                        "  * NACIONAL: inicia con 🇨🇱 o 📢 y enfócate en cómo impacta la vida diaria en Chile.\n"
                                        "- IMPORTANTE: El texto completo de `copy_redes` debe ser conciso (MÁXIMO 750 caracteres en total, incluyendo hashtags) "
                                        "y terminar siempre con oraciones completas.\n"
                                        "- Estructura obligatoria:\n"
                                        "  1) Línea inicial con el emoji de la categoría + gancho potente que detenga el scroll (1 oración).\n"
                                        "  2) 2 párrafos cortos y claros con el desarrollo y datos clave.\n"
                                        "  3) Pregunta directa que invite a opinar y debatir en los comentarios.\n"
                                        "  4) Exactamente 4 hashtags: `#Chile #NoticiasChile` + 2 hashtags dinámicos y específicos del tema, institución o lugar "
                                        "(ej: `#Bolsillo`, `#Congreso`, `#Valparaíso`, `#Mapocho`, `#Seguridad`)."
                                    ),
                                },
                                {
                                    "role": "user",
                                    "content": f"Titular original: {titular_limpio}\n\nTexto completo de la noticia:\n{contexto}",
                                },
                            ],
                        },
                        timeout=25,
                    )
                    if resp.status_code == 429 and intento == 0:
                        time.sleep(3)
                        continue
                    if resp.status_code == 404:
                        print(f"Modelo {modelo} no disponible en Groq (404), probando respaldo...")
                        break
                    if not resp.ok:
                        print(f"Error HTTP en API editorial ({modelo}): {resp.status_code} - {resp.text[:200]}")
                    resp.raise_for_status()
                    raw_json = resp.json()["choices"][0]["message"]["content"].strip()
                    data = json.loads(raw_json)

                    es_valida = bool(data.get("es_nacional_o_politica", True))
                    cat = str(data.get("categoria", categoria_def)).strip().upper()
                    if cat not in ("POLÍTICA", "NACIONAL", "ECONOMÍA", "ACTUALIDAD"):
                        cat = categoria_def

                    titular_img = re.sub(r"\s+", " ", str(data.get("titular_imagen", "")).strip()).strip("\"'.").strip()
                    if not titular_img or len(titular_img) < 12:
                        titular_img = titular_limpio

                    copy_txt = str(data.get("copy_redes", "")).strip()
                    if copy_txt:
                        return {
                            "es_nacional_o_politica": es_valida,
                            "categoria": cat,
                            "titular_imagen": recortar_limpio(titular_img, 70),
                            "copy_redes": recortar_limpio(copy_txt, 880),
                        }
                except Exception as e:
                    print(f"Error en API editorial ({modelo}, intento {intento + 1}): {type(e).__name__}: {e}")
                    break

    oraciones = [s.strip() for s in re.split(r"(?<=[.!?])\s+", contexto) if len(s.strip()) > 35]
    emojis_cat = {
        "ECONOMÍA": "💰",
        "POLÍTICA": "🏛️",
        "ACTUALIDAD": "🚨",
        "NACIONAL": "🇨🇱",
    }
    emoji_ini = emojis_cat.get(categoria_def, "🚨")
    cierre = "\n\n¿Qué opinas de esto? Te leemos en los comentarios 👇\n\n#Chile #NoticiasChile #Actualidad #Revuelvo"
    encabezado = f"{emoji_ini} {titular_limpio}\n\n"
    espacio_cuerpo = max(220, 860 - len(encabezado) - len(cierre))
    cuerpo = construir_cuerpo_por_oraciones(oraciones, max_chars=espacio_cuerpo) or titular_limpio
    return {
        "es_nacional_o_politica": True,
        "categoria": categoria_def,
        "titular_imagen": titular_limpio,
        "copy_redes": f"{encabezado}{cuerpo}{cierre}",
    }


def obtener_noticias_revuelvo():
    url = f"{REVUELVO_DATA_URL}?v={int(time.time())}"
    resp = requests.get(url, headers=HEADERS, timeout=20)
    resp.raise_for_status()
    texto = resp.text
    marker = "window.INITIAL_ARTICLES"
    idx_marker = texto.find(marker)
    if idx_marker == -1:
        raise ValueError("No se encontró INITIAL_ARTICLES en revuelvo.cl/data.js")
    idx_inicio = texto.find("[", idx_marker)
    idx_fin = texto.rfind("]")
    if idx_inicio == -1 or idx_fin == -1 or idx_fin <= idx_inicio:
        raise ValueError("Formato JSON inválido en revuelvo.cl/data.js")
    data = json.loads(texto[idx_inicio : idx_fin + 1])
    if not isinstance(data, list):
        raise ValueError("INITIAL_ARTICLES no es una lista")
    return data


def enviar_telegram_con_foto(imagen_bytes, copy_texto, url_publica, url_noticia=""):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendPhoto"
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
    sufijo_link = f"\n\n📰 Lee la noticia completa acá:\n{url_noticia}" if url_noticia else ""
    sufijo_url = f"{sufijo_link}\n\nIMG_URL: {url_publica}"
    max_copy = 1020 - len(sufijo_url)
    caption_final = f"{recortar_limpio(copy_texto, max_copy)}{sufijo_url}"

    data = {
        "chat_id": CHAT_ID,
        "caption": caption_final,
        "reply_markup": json.dumps(botones),
    }
    resp = requests.post(url, data=data, files=files, timeout=25)
    print(f"Telegram status: {resp.status_code}")
    resp.raise_for_status()


def procesar_noticia(articulo, registro_imagenes):
    art_id = str(articulo.get("id", "")).strip()
    titulo_raw = str(articulo.get("title", "")).strip()
    if not art_id or not titulo_raw:
        return "omitir"

    link_revuelvo = f"{REVUELVO_URL}/#{art_id}"
    source_url = resolver_url_real(str(articulo.get("sourceUrl", "")).strip())
    categoria_sitio = str(articulo.get("category", "")).strip()
    titulo_limpio = limpiar_titulo(titulo_raw)

    if not es_noticia_nacional_o_politica(titulo_limpio, source_url, categoria_sitio):
        print(f"Descartada por tema fuera de foco (pre-filtro): {titulo_limpio}")
        return "descartar_permanente"

    foto_sitio = descargar_imagen_valida(str(articulo.get("image", "")).strip(), REVUELVO_URL)

    contenido_lista = articulo.get("content") or []
    if isinstance(contenido_lista, list):
        texto_sitio = "\n".join(str(p).strip() for p in contenido_lista if str(p).strip())
    else:
        texto_sitio = str(contenido_lista).strip()
    if not texto_sitio:
        texto_sitio = str(articulo.get("summary", "")).strip()

    foto_articulo = None
    texto_articulo = ""
    if (not foto_sitio or not texto_sitio) and source_url:
        foto_articulo, texto_articulo = extraer_datos_articulo(source_url)

    foto_final = foto_sitio or foto_articulo
    texto_final = texto_sitio or texto_articulo

    if not foto_final:
        print(f"Descartada por falta de imagen real: {titulo_limpio}")
        return "omitir"

    editorial = generar_contenido_editorial(titulo_limpio, texto_final, categoria_sitio)
    if not editorial["es_nacional_o_politica"]:
        print(f"Descartada por filtro editorial IA (no nacional/política): {titulo_limpio}")
        return "descartar_permanente"

    imagen_post = generar_post_imagen(
        foto_final,
        editorial["titular_imagen"],
        editorial["categoria"],
    )
    url_publica, delete_url, proveedor = subir_imagen_con_respaldo(imagen_post)

    if not url_publica or not url_publica.startswith("http"):
        print(f"Descartada porque ningún host devolvió URL válida: {titulo_limpio}")
        imagen_post.close()
        return "omitir"

    try:
        enviar_telegram_con_foto(imagen_post, editorial["copy_redes"], url_publica, link_revuelvo)
        registro_imagenes.setdefault("items", []).append(
            {
                "url": url_publica,
                "delete_url": delete_url,
                "provider": proveedor,
                "ts": time.time(),
            }
        )
        return "enviada"
    finally:
        imagen_post.close()


def revisar():
    if not BOT_TOKEN or not CHAT_ID:
        raise RuntimeError("Faltan secrets obligatorios (BOT_TOKEN o CHAT_ID).")

    enviadas = cargar_historial()
    registro_imagenes = cargar_registro_imagenes()
    nuevas = False
    contador_recibidas = 0

    try:
        articulos = obtener_noticias_revuelvo()
        for articulo in reversed(articulos[:10]):
            art_id = str(articulo.get("id", "")).strip()
            if not art_id:
                continue
            link_revuelvo = f"{REVUELVO_URL}/#{art_id}"
            if link_revuelvo in enviadas:
                continue
            resultado = procesar_noticia(articulo, registro_imagenes)
            if resultado == "enviada":
                enviadas.add(link_revuelvo)
                nuevas = True
                contador_recibidas += 1
                time.sleep(3)
            elif resultado == "descartar_permanente":
                enviadas.add(link_revuelvo)
                nuevas = True
    except Exception as e:
        print(f"Error leyendo revuelvo.cl: {type(e).__name__}: {e}")

    limpieza_hecha = limpiar_imagenes_antiguas(registro_imagenes, contador_recibidas)

    if nuevas:
        guardar_historial(enviadas)
    if nuevas or limpieza_hecha:
        guardar_registro_imagenes(registro_imagenes)


if __name__ == "__main__":
    revisar()
