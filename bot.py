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

# Usamos feeds directos de medios chilenos para extraer su foto principal (og:image) sin bloqueos de redirección
FEEDS = [
    ("Cooperativa", "https://www.cooperativa.cl/noticias/site/tax/port/all/rss____1.xml"),
    ("BioBioChile", "https://www.biobiochile.cl/lista/categorias/nacional/rss"),
    ("T13", "https://www.t13.cl/rss/nacional"),
]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
}


def cargar_historial():
    if os.path.exists(HISTORIAL):
        with open(HISTORIAL, "r", encoding="utf-8") as f:
            return set(json.load(f))
    return set()


def guardar_historial(datos):
    with open(HISTORIAL, "w", encoding="utf-8") as f:
        json.dump(list(datos)[-500:], f, indent=2)


def limpiar_titulo(titulo):
    # Quita el nombre del medio al final (ej: " - Cooperativa.cl") y pasa a mayúsculas
    titulo = re.split(r"\s+[\|\-–]\s+(?:Cooperativa|BioBioChile|T13|EMOL|La Tercera).*$", titulo, flags=re.IGNORECASE)[0]
    return titulo.strip().upper()


def obtener_imagen_noticia(url):
    try:
        resp = requests.get(url, headers=HEADERS, timeout=12)
        soup = BeautifulSoup(resp.text, "html.parser")
        og = soup.find("meta", property="og:image") or soup.find("meta", attrs={"name": "twitter:image"})
        if og and og.get("content"):
            img_url = urljoin(url, og["content"])
            img_resp = requests.get(img_url, headers=HEADERS, timeout=12)
            return Image.open(io.BytesIO(img_resp.content)).convert("RGB")
    except Exception as e:
        print(f"No se pudo extraer imagen de {url}: {e}")
    # Fondo oscuro de respaldo si la nota no trae foto
    return Image.new("RGB", (1080, 960), (25, 25, 30))


def generar_post_imagen(url_noticia, titulo):
    ANCHO, ALTO = 1080, 1350  # Formato 4:5 ideal para Instagram y Facebook
    ALTO_FOTO = 960
    ALTO_FRANJA = ALTO - ALTO_FOTO

    canvas = Image.new("RGB", (ANCHO, ALTO), "#FFE600")
    draw = ImageDraw.Draw(canvas)

    # 1. Foto superior ajustada al espacio sin deformarse
    foto = obtener_imagen_noticia(url_noticia)
    foto_ajustada = ImageOps.fit(foto, (ANCHO, ALTO_FOTO), method=Image.Resampling.LANCZOS, centering=(0.5, 0.35))
    canvas.paste(foto_ajustada, (0, 0))

    # 2. Pastilla roja "REVUELVO" arriba al centro
    try:
        font_logo = ImageFont.truetype(FUENTE_PATH, 34)
    except Exception:
        font_logo = ImageFont.load_default()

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

    # 3. Franja amarilla inferior
    draw.rectangle([0, ALTO_FOTO, ANCHO, ALTO], fill="#FFE600")

    # 4. Titular en negro condensado ajustado automáticamente a 3-4 líneas
    texto = limpiar_titulo(titulo)
    tamano_fuente = 68
    lineas = []

    while tamano_fuente >= 42:
        try:
            font_titulo = ImageFont.truetype(FUENTE_PATH, tamano_fuente)
        except Exception:
            font_titulo = ImageFont.load_default()
            break

        # Calcula caracteres por línea según el ancho disponible (980px)
        ancho_promedio = draw.textlength("M", font=font_titulo) * 0.58
        chars_por_linea = max(18, int(980 / ancho_promedio))
        lineas = textwrap.wrap(texto, width=chars_por_linea)

        altura_linea = tamano_fuente + 8
        altura_total = len(lineas) * altura_linea
        if altura_total <= ALTO_FRANJA - 45 and len(lineas) <= 4:
            break
        tamano_fuente -= 4

    altura_linea = tamano_fuente + 8
    altura_total = len(lineas) * altura_linea
    y_actual = ALTO_FOTO + (ALTO_FRANJA - altura_total) // 2 - 4

    for linea in lineas:
        w_linea = draw.textlength(linea, font=font_titulo)
        x_linea = (ANCHO - w_linea) // 2
        draw.text((x_linea, y_actual), linea, font=font_titulo, fill="#0D0D0D")
        y_actual += altura_linea

    salida = io.BytesIO()
    canvas.save(salida, format="JPEG", quality=92)
    salida.seek(0)
    return salida


def enviar_telegram_con_foto(imagen_bytes, caption):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendPhoto"
    files = {"photo": ("post_revuelvo.jpg", imagen_bytes, "image/jpeg")}
    data = {"chat_id": CHAT_ID, "caption": caption, "parse_mode": "HTML"}
    requests.post(url, data=data, files=files, timeout=20)


def revisar():
    enviadas = cargar_historial()
    nuevas = False

    for fuente, url_feed in FEEDS:
        feed = feedparser.parse(url_feed)
        for item in reversed(feed.entries[:3]):
            if item.link not in enviadas:
                titulo_limpio = limpiar_titulo(item.title)
                imagen = generar_post_imagen(item.link, item.title)

                # Caption listo para copiar y pegar en Meta Business Suite
                caption = (
                    f"🚨 <b>ÚLTIMO MINUTO</b> | {titulo_limpio.capitalize()}.\n\n"
                    f"📰 Fuente: {fuente}\n"
                    f"🔗 <a href='{item.link}'>Leer nota completa</a>\n\n"
                    f"📲 <b>Copy para IG/FB:</b>\n"
                    f"<code>🚨 {item.title}\n\n"
                    f"¿Qué opinas de esta noticia? Te leemos en los comentarios 👇\n\n"
                    f"#Chile #NoticiasChile #UltimoMinuto #Actualidad #Revuelvo</code>"
                )

                enviar_telegram_con_foto(imagen, caption)
                enviadas.add(item.link)
                nuevas = True
                time.sleep(2)

    if nuevas:
        guardar_historial(enviadas)


if __name__ == "__main__":
    revisar()
