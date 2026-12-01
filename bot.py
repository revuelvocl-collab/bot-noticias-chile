import io
import json
import os
import re
import textwrap
import time
from urllib.parse import urljoin

import feedparser
import requests
from bs4 import BeautifulSoup
from PIL import Image, ImageDraw, ImageFont, ImageOps

BOT_TOKEN = "9150677587:AAH12J9aSPMR6HmZN2P2wBzT67TxXwoBz28"
CHAT_ID = "8038193924"
API_KEY_NOTICIAS = os.environ.get("NOTICIAS", "").strip()

HISTORIAL = "enviadas.json"
FUENTE_PATH = "Anton-Regular.ttf"

FEEDS = [
FEEDS = [
    # Google News en tiempo real (última hora en Chile)
    ("Google News 1h", "https://news.google.com/rss/search?q=Chile+when:1h&hl=es-419&gl=CL&ceid=CL:es-419"),
    ("Google News CL", "https://news.google.com/rss?hl=es-419&gl=CL&ceid=CL:es-419"),

    # Medios nacionales principales
    ("Cooperativa", "https://www.cooperativa.cl/noticias/site/tax/port/all/rss____1.xml"),
    ("BioBioChile", "https://www.biobiochile.cl/lista/categorias/nacional/rss"),
    ("T13", "https://www.t13.cl/rss/nacional"),
    ("24Horas TVN", "https://www.24horas.cl/rss/nacional.xml"),
    ("ADN Radio", "https://www.adnradio.cl/feed/"),
    ("La Tercera", "https://www.latercera.com/arc/outboundfeeds/rss/?outputType=xml"),
    ("El Mostrador", "https://www.elmostrador.cl/destacado/feed/"),
    ("CNN Chile", "https://www.cnnchile.com/feed/"),
    ("Meganoticias", "https://news.google.com/rss/search?q=site:meganoticias.cl+when:2h&hl=es-419&gl=CL&ceid=CL:es-419"),
    ("CHV Noticias", "https://news.google.com/rss/search?q=site:chvnoticias.cl+when:2h&hl=es-419&gl=CL&ceid=CL:es-419"),
    ("EMOL", "https://news.google.com/rss/search?q=site:emol.com+when:2h&hl=es-419&gl=CL&ceid=CL:es-419"),
]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept-Language": "es-CL,es;q=0.9",
}

PALABRAS_LOGO_O_BASURA = (
    "logo", "favicon", "avatar", "icon", "sprite", "banner", "default", "placeholder", "revuelvo"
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


def limpiar_titulo(titulo):
    texto = re.sub(r"\s+", " ", titulo or "").strip()
    texto = re.split(
        r"\s+[\|\-–]\s+(?:Cooperativa|BioBioChile|T13|EMOL|La Tercera|24Horas|Meganoticias|CHV|Google News).*$",
        texto,
        flags=re.IGNORECASE,
    )[0]
    return texto.strip()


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
        if w < 400 or h < 250:
            return None
        return img.convert("RGB")
    except Exception:
        return None


def extraer_datos_articulo(url):
    """Extrae texto del artículo y la mejor imagen vinculada al titular."""
    texto_articulo = ""
    img_articulo = None

    try:
        resp = requests.get(url, headers=HEADERS, timeout=12, allow_redirects=True)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")

        parrafos = []
        for p in soup.find_all("p"):
            txt = re.sub(r"\s+", " ", p.get_text(" ", strip=True))
            if len(txt) >= 55 and not any(
                x in txt.lower() for x in ("cookies", "suscríbete", "compartir", "publicidad", "derechos reservados")
            ):
                parrafos.append(txt)
        texto_articulo = " ".join(parrafos[:5])[:1600]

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

        if not img_articulo:
            og = soup.find("meta", property="og:image") or soup.find("meta", attrs={"name": "twitter:image"})
            if og and og.get("content"):
                img_articulo = descargar_imagen_valida(og["content"], resp.url)

    except Exception as e:
        print(f"Error leyendo artículo {url}: {e}")

    return img_articulo, texto_articulo


def buscar_imagen_por_titular(titular):
    """Busca una foto relacionada al titular si la nota no entrega una imagen válida."""
    palabras_clave = " ".join(limpiar_titulo(titular).split()[:7])
    try:
        resp = requests.get(
            "https://duckduckgo.com/",
            params={"q": f"{palabras_clave} chile", "iax": "images", "ia": "images"},
            headers=HEADERS,
            timeout=10,
        )
        vqd_match = re.search(r"vqd=['\"]([^'\"]+)['\"]", resp.text)
        if vqd_match:
            img_api = requests.get(
                "https://duckduckgo.com/i.js",
                params={"l": "es-es", "o": "json", "q": f"{palabras_clave} chile", "vqd": vqd_match.group(1)},
                headers=HEADERS,
                timeout=10,
            )
            for item in img_api.json().get("results", [])[:8]:
                foto = descargar_imagen_valida(item.get("image"))
                if foto:
                    return foto
    except Exception as e:
        print(f"Búsqueda de imagen alternativa sin éxito: {e}")

    return Image.new("RGB", (1080, 960), (30, 32, 38))


def cargar_fuente(tamano):
    if os.path.exists(FUENTE_PATH):
        try:
            return ImageFont.truetype(FUENTE_PATH, tamano)
        except Exception as e:
            print(f"Aviso fuente {FUENTE_PATH}: {e}")
    return ImageFont.load_default()


def generar_post_imagen(foto_noticia, titulo):
    ANCHO, ALTO = 1080, 1350
    ALTO_FOTO = 960
    ALTO_FRANJA = ALTO - ALTO_FOTO

    canvas = Image.new("RGB", (ANCHO, ALTO), "#FFE600")
    draw = ImageDraw.Draw(canvas)

    foto_ajustada = ImageOps.fit(
        foto_noticia, (ANCHO, ALTO_FOTO), method=Image.Resampling.LANCZOS, centering=(0.5, 0.32)
    )
    canvas.paste(foto_ajustada, (0, 0))

    # Badge REVUELVO arriba al centro
    font_logo = cargar_fuente(34)
    logo_txt = "REVUELVO"
    bbox_logo = draw.textbbox((0, 0), logo_txt, font=font_logo)
    w_logo = bbox_logo[2] - bbox_logo[0]
    h_logo = bbox_logo[3] - bbox_logo[1]

    pad_x, pad_y = 26, 10
    box_w = w_logo + pad_x * 2
    box_h = h_logo + pad_y * 2
    box_x = (ANCHO - box_w) // 2
    box_y = 28

    draw.rounded_rectangle(
        [box_x, box_y, box_x + box_w, box_y + box_h],
        radius=10,
        fill="#C81E1E",
        outline="#FFFFFF",
        width=2,
    )
    draw.text((box_x + pad_x, box_y + pad_y - 4), logo_txt, font=font_logo, fill="#FFFFFF")

    # Franja amarilla inferior con titular en negro
    draw.rectangle([0, ALTO_FOTO, ANCHO, ALTO], fill="#FFE600")

    texto_mayus = limpiar_titulo(titulo).upper()
    tamano_fuente = 68
    lineas = [texto_mayus]
    font_titulo = cargar_fuente(tamano_fuente)

    while tamano_fuente >= 36:
        font_titulo = cargar_fuente(tamano_fuente)
        ancho_prom = max(12.0, draw.textlength("M", font=font_titulo) * 0.58)
        chars_por_linea = max(16, int(980 / ancho_prom))
        lineas = textwrap.wrap(texto_mayus, width=chars_por_linea)

        altura_linea = tamano_fuente + 8
        altura_total = len(lineas) * altura_linea
        if altura_total <= ALTO_FRANJA - 45 and len(lineas) <= 4:
            break
        tamano_fuente -= 4

    altura_linea = tamano_fuente + 8
    altura_total = len(lineas) * altura_linea
    y_actual = ALTO_FOTO + max(10, (ALTO_FRANJA - altura_total) // 2 - 4)

    for linea in lineas[:4]:
        w_linea = draw.textlength(linea, font=font_titulo)
        x_linea = max(20, (ANCHO - w_linea) / 2)
        draw.text((x_linea, y_actual), linea, font=font_titulo, fill="#0D0D0D")
        y_actual += altura_linea

    salida = io.BytesIO()
    canvas.save(salida, format="JPEG", quality=92)
    salida.seek(0)
    return salida


def parafrasear_para_redes(titular_limpio, texto_articulo):
    """Parafrasea la noticia completa para entregar la información lista en IG/FB."""
    contexto = texto_articulo.strip() or titular_limpio

    if API_KEY_NOTICIAS:
        try:
            resp = requests.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {API_KEY_NOTICIAS}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": "llama-3.1-8b-instant",
                    "temperature": 0.6,
                    "messages": [
                        {
                            "role": "system",
                            "content": (
                                "Eres redactor de noticias en español de Chile para Instagram y Facebook (cuenta Revuelvo). "
                                "Tu tarea es parafrasear y resumir la noticia entregada con palabras propias, sin copiar frases literales largas "
                                "ni incluir enlaces ni nombres de otros medios. Escribe 1 párrafo informativo y claro de 3 a 4 líneas, "
                                "seguido de una pregunta breve para comentar y 4 hashtags relevantes de Chile."
                            ),
                        },
                        {
                            "role": "user",
                            "content": f"Titular de referencia: {titular_limpio}\n\nContenido de la noticia:\n{contexto}",
                        },
                    ],
                },
                timeout=20,
            )
            resp.raise_for_status()
            contenido = resp.json()["choices"][0]["message"]["content"].strip()
            if contenido:
                return contenido[:850]
        except Exception as e:
            print(f"Fallback parafraseo local por error en API: {e}")

    oraciones = [s.strip() for s in re.split(r"(?<=[.!?])\s+", contexto) if len(s.strip()) > 30]
    resumen_base = " ".join(oraciones[:2]) if oraciones else titular_limpio
    reemplazos = {
        "informó que": "dio a conocer que",
        "aseguró que": "sostuvo que",
        "señaló que": "indicó que",
        "anunció que": "confirmó que",
        "el gobierno": "las autoridades",
        "en chile": "en el país",
    }
    parafraseo = resumen_base
    for orig, nuevo in reemplazos.items():
        parafraseo = re.sub(rf"\b{re.escape(orig)}\b", nuevo, parafraseo, flags=re.IGNORECASE)

    return (
        f"En el marco de lo ocurrido en el país, {parafraseo[:420].rstrip(' .')}."
        f"\n\n¿Qué te parece este tema? Comenta tu postura 👇"
        f"\n\n#Chile #NoticiasChile #Actualidad #Revuelvo"
    )


def enviar_telegram_con_foto(imagen_bytes, caption):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendPhoto"
    files = {"photo": ("post_revuelvo.jpg", imagen_bytes, "image/jpeg")}
    data = {"chat_id": CHAT_ID, "caption": caption[:1020], "parse_mode": "HTML"}
    resp = requests.post(url, data=data, files=files, timeout=25)
    print(f"Telegram status: {resp.status_code}")
    resp.raise_for_status()


def procesar_noticia(item):
    link = getattr(item, "link", "")
    titulo_raw = getattr(item, "title", "")
    if not link or not titulo_raw:
        return False

    titulo_limpio = limpiar_titulo(titulo_raw)

    foto_rss = None
    for enc in getattr(item, "enclosures", []) + getattr(item, "media_content", []):
        href = enc.get("href") or enc.get("url")
        foto_rss = descargar_imagen_valida(href)
        if foto_rss:
            break

    foto_articulo, texto_articulo = extraer_datos_articulo(link)
    foto_final = foto_rss or foto_articulo or buscar_imagen_por_titular(titulo_limpio)

    imagen_post = generar_post_imagen(foto_final, titulo_limpio)

    copy_parafraseado = parafrasear_para_redes(titulo_limpio, texto_articulo)
    caption = (
        f"📲 <b>COPY LISTO PARA IG / FB:</b>\n\n"
        f"<code>{copy_parafraseado}</code>"
    )

    enviar_telegram_con_foto(imagen_post, caption)
    return True


def revisar():
    enviadas = cargar_historial()
    nuevas = False

    for fuente, url_feed in FEEDS:
        try:
            feed = feedparser.parse(url_feed)
            for item in reversed(feed.entries[:2]):
                link = getattr(item, "link", "")
                if not link or link in enviadas:
                    continue
                if procesar_noticia(item):
                    enviadas.add(link)
                    nuevas = True
                    time.sleep(2)
        except Exception as e:
            print(f"Error en feed {fuente}: {e}")

    if nuevas:
        guardar_historial(enviadas)


if __name__ == "__main__":
    revisar()
