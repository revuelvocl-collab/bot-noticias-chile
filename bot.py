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
HISTORIAL = "enviadas.json"
FUENTE_PATH = "Anton-Regular.ttf"

# Incluye Google News Chile y medios directos para asegurar siempre noticias frescas
FEEDS = [
    ("Google News CL", "https://news.google.com/rss?hl=es-419&gl=CL&ceid=CL:es-419"),
    ("Cooperativa", "https://www.cooperativa.cl/noticias/site/tax/port/all/rss____1.xml"),
    ("BioBioChile", "https://www.biobiochile.cl/lista/categorias/nacional/rss"),
    ("T13", "https://www.t13.cl/rss/nacional"),
]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept-Language": "es-CL,es;q=0.9",
}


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
    titulo = re.sub(r"\s+", " ", titulo or "").strip()
    titulo = re.split(
        r"\s+[\|\-–]\s+(?:Cooperativa|BioBioChile|T13|EMOL|La Tercera|24Horas|Meganoticias|CHV).*$",
        titulo,
        flags=re.IGNORECASE,
    )[0]
    return titulo.strip()


def cargar_fuente(tamano):
    if os.path.exists(FUENTE_PATH):
        try:
            return ImageFont.truetype(FUENTE_PATH, tamano)
        except Exception as e:
            print(f"Aviso cargando {FUENTE_PATH}: {e}")
    return ImageFont.load_default()


def obtener_imagen_noticia(url):
    try:
        resp = requests.get(url, headers=HEADERS, timeout=12, allow_redirects=True)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        og = soup.find("meta", property="og:image") or soup.find("meta", attrs={"name": "twitter:image"})
        if og and og.get("content"):
            img_url = urljoin(resp.url, og["content"].strip())
            img_resp = requests.get(img_url, headers=HEADERS, timeout=12)
            img_resp.raise_for_status()
            img = Image.open(io.BytesIO(img_resp.content))
            img.load()
            return img.convert("RGB")
    except Exception as e:
        print(f"Sin imagen og:image para {url}: {e}")
    return Image.new("RGB", (1080, 960), (25, 25, 30))


def generar_post_imagen(url_noticia, titulo):
    ANCHO, ALTO = 1080, 1350
    ALTO_FOTO = 960
    ALTO_FRANJA = ALTO - ALTO_FOTO

    canvas = Image.new("RGB", (ANCHO, ALTO), "#FFE600")
    draw = ImageDraw.Draw(canvas)

    foto = obtener_imagen_noticia(url_noticia)
    foto_ajustada = ImageOps.fit(
        foto, (ANCHO, ALTO_FOTO), method=Image.Resampling.LANCZOS, centering=(0.5, 0.35)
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

    # Franja amarilla inferior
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


def armar_caption(fuente, titulo_limpio, link):
    base = (
        f"🚨 <b>ÚLTIMO MINUTO</b> | {titulo_limpio}\n"
        f"📰 {fuente} · <a href='{link}'>Nota</a>\n\n"
        f"📲 <b>Copy IG/FB:</b>\n"
        f"<code>🚨 {titulo_limpio[:220]}\n\n"
        f"¿Qué opinas? Te leemos 👇\n"
        f"#Chile #NoticiasChile #UltimoMinuto #Revuelvo</code>"
    )
    if len(base) > 1000:
        titulo_corto = titulo_limpio[:120] + "..."
        base = (
            f"🚨 <b>ÚLTIMO MINUTO</b> | {titulo_corto}\n"
            f"📰 {fuente} · <a href='{link}'>Nota</a>\n\n"
            f"📲 <b>Copy IG/FB:</b>\n"
            f"<code>🚨 {titulo_corto}\n\n"
            f"#Chile #NoticiasChile #Revuelvo</code>"
        )
    return base[:1020]


def enviar_telegram_con_foto(imagen_bytes, caption):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendPhoto"
    files = {"photo": ("post_revuelvo.jpg", imagen_bytes, "image/jpeg")}
    data = {"chat_id": CHAT_ID, "caption": caption, "parse_mode": "HTML"}
    resp = requests.post(url, data=data, files=files, timeout=25)
    print(f"Telegram status: {resp.status_code} | {resp.text[:200]}")
    resp.raise_for_status()


def revisar():
    enviadas = cargar_historial()
    nuevas = False

    for fuente, url_feed in FEEDS:
        try:
            feed = feedparser.parse(url_feed)
            print(f"{fuente}: {len(feed.entries)} entradas")
            for item in reversed(feed.entries[:2]):
                link = getattr(item, "link", "")
                titulo_raw = getattr(item, "title", "")
                if not link or not titulo_raw or link in enviadas:
                    continue

                titulo_limpio = limpiar_titulo(titulo_raw)
                imagen = generar_post_imagen(link, titulo_raw)
                caption = armar_caption(fuente, titulo_limpio, link)
                enviar_telegram_con_foto(imagen, caption)

                enviadas.add(link)
                nuevas = True
                time.sleep(2)
        except Exception as e:
            print(f"Error procesando {fuente}: {e}")

    if nuevas:
        guardar_historial(enviadas)


if __name__ == "__main__":
    # Envío de prueba garantizado para verificar la imagen en Telegram
    img_prueba = generar_post_imagen(
        "https://www.cooperativa.cl",
        "CHILE APRUEBA NUEVA MEDIDA DE APOYO EN MEDIO DE DEBATE NACIONAL",
    )
    enviar_telegram_con_foto(
        img_prueba,
        "🧪 <b>PRUEBA DE PLANTILLA REVUELVO</b>\n\n<code>🚨 Noticia de prueba lista para IG/FB\n\n#Chile #NoticiasChile #Revuelvo</code>",
    )
    revisar()
