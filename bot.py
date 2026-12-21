import base64
import io
import json
import os
import re
import textwrap
import time
from urllib.parse import urljoin, urlparse

import feedparser
import numpy as np
import requests
from bs4 import BeautifulSoup
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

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

FEEDS = [
    ("Cooperativa", "https://www.cooperativa.cl/noticias/site/tax/port/all/rss____1.xml"),
    ("BioBioChile", "https://www.biobiochile.cl/lista/categorias/nacional/rss"),
    ("T13", "https://www.t13.cl/rss/nacional"),
    ("24Horas TVN", "https://www.24horas.cl/rss/nacional.xml"),
    ("ADN Radio", "https://www.adnradio.cl/feed/"),
    ("La Tercera", "https://www.latercera.com/arc/outboundfeeds/rss/?outputType=xml"),
    ("CNN Chile", "https://www.cnnchile.com/feed/"),
    ("El Mostrador", "https://www.elmostrador.cl/destacado/feed/"),
    ("Google News 1h", "https://news.google.com/rss/search?q=Chile+when:1h&hl=es-419&gl=CL&ceid=CL:es-419"),
    ("EMOL", "https://news.google.com/rss/search?q=site:emol.com+when:2h&hl=es-419&gl=CL&ceid=CL:es-419"),
    ("Meganoticias", "https://news.google.com/rss/search?q=site:meganoticias.cl+when:2h&hl=es-419&gl=CL&ceid=CL:es-419"),
    ("CHV Noticias", "https://news.google.com/rss/search?q=site:chvnoticias.cl+when:2h&hl=es-419&gl=CL&ceid=CL:es-419"),
]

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


def detectar_categoria(titulo, fuente=""):
    texto = f"{titulo} {fuente}".lower()
    if any(p in texto for p in (
        "gol", "fútbol", "futbol", "tenis", "tabilo", "colo-colo", "u de chile",
        "uc", "básquetbol", "basquetbol", "roja", "anfp", "champions", "premier",
        "partido", "mundial", "deporte", "atleta", "torneo", "copa", "rashford", "pochettino", "mourinho"
    )):
        return "DEPORTES"
    if any(p in texto for p in (
        "dólar", "dolar", "inflación", "inflacion", "ipc", "imacec", "economía", "economia",
        "banco", "subsidio", "empleo", "desempleo", "sueldo", "pensión", "pension", "multa", "colusión", "pyme"
    )):
        return "ECONOMÍA"
    if any(p in texto for p in (
        "gobierno", "presidente", "ministro", "diputado", "senador", "congreso",
        "ley", "gabinete", "elección", "eleccion", "kast", "boric", "alcalde", "municip", "republicano"
    )):
        return "POLÍTICA"
    if any(p in texto for p in (
        "sismo", "terremoto", "tsunami", "shoa", "lluvia", "alerta", "incendio",
        "accidente", "choque", "camión", "camion", "ruta", "carabineros", "pdi", "detenido"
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


def _ruido_volutas_humo(alto, ancho, rng):
    """Genera textura orgánica multi-escala para volutas sutiles de humo."""
    acumulado = np.zeros((alto, ancho), dtype=np.float32)
    octavas = [(6, 0.50), (12, 0.28), (24, 0.14), (48, 0.08)]
    for celdas, peso in octavas:
        grilla = rng.random((celdas, max(2, int(celdas * ancho / alto))), dtype=np.float32)
        capa = Image.fromarray((grilla * 255.0).astype(np.uint8), mode="L").resize(
            (ancho, alto), resample=Image.Resampling.BICUBIC
        )
        acumulado += (np.asarray(capa, dtype=np.float32) / 255.0) * peso
    acumulado = np.clip((acumulado - 0.36) / 0.48, 0.0, 1.0)
    return acumulado ** 1.45


def aplicar_edicion_cinematografica(foto_rgb):
    """
    Aplica edición fotográfica cinematográfica de alto impacto preservando
    sujetos, poses, ropa, fondo, textos y composición originales.
    """
    base_rgb = foto_rgb.convert("RGB")
    ancho, alto = base_rgb.size
    rng = np.random.default_rng()

    # Coordenadas normalizadas
    yy, xx = np.mgrid[0:alto, 0:ancho].astype(np.float32)
    nx = xx / max(1, ancho - 1)
    ny = yy / max(1, alto - 1)

    # 1. Separación de profundidad: desenfoque y oscurecimiento sutil del fondo periférico
    fondo_blur = base_rgb.filter(ImageFilter.GaussianBlur(radius=4.5))
    arr_orig = np.asarray(base_rgb, dtype=np.float32) / 255.0
    arr_blur = np.asarray(fondo_blur, dtype=np.float32) / 255.0

    dist_foco = np.sqrt(((nx - 0.50) / 0.42) ** 2 + ((ny - 0.40) / 0.38) ** 2)
    mascara_fondo = np.clip((dist_foco - 0.48) / 0.72, 0.0, 1.0) ** 1.5
    mascara_fondo_3d = mascara_fondo[..., None]

    arr = arr_orig * (1.0 - mascara_fondo_3d * 0.68) + arr_blur * (mascara_fondo_3d * 0.68)
    arr *= (1.0 - mascara_fondo_3d * 0.28)

    # 2. Microcontraste y nitidez fotorrealista cruda (antes de grano y partículas)
    img_prof = Image.fromarray(np.clip(arr * 255.0, 0, 255).astype(np.uint8), mode="RGB")
    img_nitida = img_prof.filter(ImageFilter.UnsharpMask(radius=1.5, percent=130, threshold=2))
    img_local = img_nitida.filter(ImageFilter.UnsharpMask(radius=14, percent=32, threshold=4))
    arr = np.asarray(img_local, dtype=np.float32) / 255.0

    # 3. Dodge & Burn + luz principal direccional dramática (claroscuro)
    blur_db = np.asarray(img_local.filter(ImageFilter.GaussianBlur(radius=42)), dtype=np.float32) / 255.0
    detalle_db = arr - blur_db
    arr = np.clip(arr + detalle_db * 0.38, 0.0, 1.0)

    # Luz principal direccional desde arriba-izquierda hacia abajo-derecha
    dist_key = np.sqrt(((nx - 0.30) / 0.65) ** 2 + ((ny - 0.22) / 0.65) ** 2)
    luz_direccional = np.clip(1.14 - 0.34 * (dist_key ** 1.25), 0.74, 1.14)[..., None]
    arr = np.clip(arr * luz_direccional, 0.0, 1.0)

    # Curva S cinematográfica para profundizar sombras hacia negros/carbón intensos
    lum = 0.2126 * arr[..., 0] + 0.7152 * arr[..., 1] + 0.0722 * arr[..., 2]
    lum_curva = np.where(
        lum < 0.5,
        0.5 * ((lum * 2.0) ** 1.28),
        1.0 - 0.5 * (((1.0 - lum) * 2.0) ** 1.14),
    )
    escala_lum = np.where(lum > 1e-4, lum_curva / np.maximum(lum, 1e-4), 1.0)
    arr = np.clip(arr * np.clip(escala_lum, 0.65, 1.35)[..., None], 0.0, 1.0)

    # 4. Gradación de color cinematográfica: luces cálidas cobrizas/naranjas + sombras frías azul grisáceo
    lum = 0.2126 * arr[..., 0] + 0.7152 * arr[..., 1] + 0.0722 * arr[..., 2]
    peso_sombras = np.clip((0.52 - lum) / 0.52, 0.0, 1.0) ** 1.35
    peso_luces = np.clip((lum - 0.42) / 0.58, 0.0, 1.0) ** 1.25

    # Desaturación sutil en sombras profundas hacia carbón/azul grisáceo oscuro
    lum_3d = lum[..., None]
    arr = arr * (1.0 - peso_sombras[..., None] * 0.35) + lum_3d * (peso_sombras[..., None] * 0.35)

    # Split-toning
    arr[..., 0] += peso_luces * 0.085 - peso_sombras * 0.032
    arr[..., 1] += peso_luces * 0.032 - peso_sombras * 0.008
    arr[..., 2] += -peso_luces * 0.055 + peso_sombras * 0.036
    arr = np.clip(arr, 0.0, 1.0)

    # 5. Rim light cálido (naranja, ámbar y dorado intenso) envolviendo bordes y contornos
    gris_u8 = np.clip(lum * 255.0, 0, 255).astype(np.uint8)
    bordes_img = Image.fromarray(gris_u8, mode="L").filter(ImageFilter.FIND_EDGES)
    bordes = np.asarray(bordes_img, dtype=np.float32) / 255.0
    bordes = np.clip((bordes - 0.14) / 0.65, 0.0, 1.0) ** 1.3
    # Enfatiza contornos en zona de sujetos (superior y media)
    peso_zona_rim = np.clip(1.15 - (ny ** 1.4) * 0.55, 0.35, 1.0)
    rim_fino = np.asarray(
        Image.fromarray((bordes * peso_zona_rim * 255.0).astype(np.uint8), mode="L").filter(
            ImageFilter.GaussianBlur(radius=2.2)
        ),
        dtype=np.float32,
    ) / 255.0
    rim_halo = np.asarray(
        Image.fromarray((bordes * peso_zona_rim * 255.0).astype(np.uint8), mode="L").filter(
            ImageFilter.GaussianBlur(radius=10.0)
        ),
        dtype=np.float32,
    ) / 255.0

    rim_total = np.clip(rim_fino * 0.62 + rim_halo * 0.42, 0.0, 1.0)[..., None]
    color_rim = np.array([1.0, 0.62, 0.18], dtype=np.float32)  # Ámbar / dorado / naranja
    # Mezcla Screen para no quemar ni empastar
    rim_capa = rim_total * color_rim * 0.58
    arr = 1.0 - (1.0 - arr) * (1.0 - np.clip(rim_capa, 0.0, 0.85))

    # 6. Viñeta oscura en bordes superiores y laterales
    v_lat = np.clip((np.abs(nx - 0.5) * 2.0 - 0.45) / 0.55, 0.0, 1.0) ** 1.7
    v_sup = np.clip((0.36 - ny) / 0.36, 0.0, 1.0) ** 1.6
    vineta = np.clip(1.0 - (v_lat * 0.38 + v_sup * 0.34), 0.42, 1.0)[..., None]
    arr *= vineta

    # 7. Sutiles volutas de humo gris semitransparente en parte baja y media
    humo_tex = _ruido_volutas_humo(alto, ancho, rng)
    mascara_altura_humo = np.clip((ny - 0.34) / 0.50, 0.0, 1.0) * np.clip((1.05 - ny) / 0.25, 0.25, 1.0)
    alpha_humo = np.clip(humo_tex * mascara_altura_humo * 0.24, 0.0, 0.24)[..., None]
    color_humo = np.array([0.66, 0.68, 0.71], dtype=np.float32)
    arr = arr * (1.0 - alpha_humo) + color_humo * alpha_humo

    # 8. Chispas y brasas naranjas brillantes con ligero desenfoque de movimiento y bokeh
    capa_chispas = Image.new("RGBA", (ancho, alto), (0, 0, 0, 0))
    draw_c = ImageDraw.Draw(capa_chispas)

    # Bokeh suaves fuera de foco
    for _ in range(18):
        cx = int(rng.integers(20, ancho - 20))
        cy = int(rng.integers(int(alto * 0.28), alto - 15))
        radio = int(rng.integers(6, 17))
        alpha_b = int(rng.integers(38, 88))
        draw_c.ellipse(
            [cx - radio, cy - radio, cx + radio, cy + radio],
            fill=(255, int(rng.integers(105, 165)), 25, alpha_b),
        )
    capa_bokeh = capa_chispas.filter(ImageFilter.GaussianBlur(radius=6.5))

    # Chispas finas con ligero trazo de movimiento ascendente
    capa_trazos = Image.new("RGBA", (ancho, alto), (0, 0, 0, 0))
    draw_t = ImageDraw.Draw(capa_trazos)
    for _ in range(34):
        cx = float(rng.integers(15, ancho - 15))
        cy = float(rng.integers(int(alto * 0.22), alto - 10))
        largo = float(rng.uniform(4.0, 14.0))
        ang = float(rng.uniform(-1.95, -1.15))  # Trayectoria diagonal ascendente
        dx = np.cos(ang) * largo
        dy = np.sin(ang) * largo
        grosor = int(rng.integers(1, 3))
        alpha_s = int(rng.integers(140, 235))
        draw_t.line([(cx, cy), (cx + dx, cy + dy)], fill=(255, 140, 30, alpha_s), width=grosor)
        draw_t.ellipse([cx - 1.5, cy - 1.5, cx + 1.5, cy + 1.5], fill=(255, 225, 145, alpha_s))
    capa_trazos_blur = capa_trazos.filter(ImageFilter.GaussianBlur(radius=1.1))

    # 9. Grano fino sutil fotorrealista (en tonos medios para mantener negros limpios)
    peso_grano = (1.0 - np.abs(lum - 0.45) * 1.3).clip(0.25, 1.0)[..., None]
    grano = rng.normal(0.0, 0.018, size=(alto, ancho, 1)).astype(np.float32) * peso_grano
    arr = np.clip(arr + grano, 0.0, 1.0)

    resultado = Image.fromarray((arr * 255.0).astype(np.uint8), mode="RGB").convert("RGBA")
    resultado = Image.alpha_composite(resultado, capa_bokeh)
    resultado = Image.alpha_composite(resultado, capa_trazos_blur)
    return resultado.convert("RGB")


def generar_post_imagen(foto_noticia, titulo, categoria="NACIONAL"):
    ANCHO, ALTO = 1080, 1350  # Formato 4:5 ideal para Instagram y Facebook
    ALTO_FOTO = 980
    ALTO_TEXTO_AREA = ALTO - ALTO_FOTO  # Bloque inferior oscuro (370 px)
    COLOR_FONDO = (17, 17, 17)  # #111111
    COLOR_AMARILLO = "#FFE600"
    COLOR_ROJO = "#C81E1E"

    canvas = Image.new("RGB", (ANCHO, ALTO), COLOR_FONDO)

    # 1. Foto principal con encuadre superior para proteger rostros + edición cinematográfica
    foto_ajustada = ImageOps.fit(
        foto_noticia,
        (ANCHO, ALTO_FOTO),
        method=Image.Resampling.LANCZOS,
        centering=(0.5, 0.25),
    )
    foto_ajustada = aplicar_edicion_cinematografica(foto_ajustada).convert("RGBA")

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


def parafrasear_para_redes(titular_limpio, texto_articulo):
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
                    "model": "llama-3.3-70b-versatile",
                    "temperature": 0.65,
                    "messages": [
                        {
                            "role": "system",
                            "content": (
                                "Eres editor jefe de redes sociales para un medio noticioso chileno en Instagram y Facebook (Revuelvo). "
                                "Redacta el texto completo de la publicación parafraseando la noticia con palabras propias, tono periodístico ágil, "
                                "cercano e informativo. Incluye todos los datos clave que aparezcan en el texto (cifras, precios, fechas, comunas, "
                                "autoridades o consecuencias). Prohibido mencionar otros medios o poner enlaces.\n\n"
                                "Estructura obligatoria:\n"
                                "1) Línea inicial con emoji + gancho informativo potente (1 oración).\n"
                                "2) Cuerpo de 2 párrafos cortos con el desarrollo y los datos concretos de la noticia.\n"
                                "3) Pregunta directa para generar debate en los comentarios.\n"
                                "4) 4 hashtags relevantes de Chile (#Chile #NoticiasChile ...)."
                            ),
                        },
                        {
                            "role": "user",
                            "content": f"Titular: {titular_limpio}\n\nTexto completo de la noticia:\n{contexto}",
                        },
                    ],
                },
                timeout=25,
            )
            resp.raise_for_status()
            contenido = resp.json()["choices"][0]["message"]["content"].strip()
            if contenido:
                return contenido[:850]
        except Exception as e:
            print(f"Error en API parafraseo: {type(e).__name__}")

    oraciones = [s.strip() for s in re.split(r"(?<=[.!?])\s+", contexto) if len(s.strip()) > 35]
    cuerpo = "\n\n".join(oraciones[:3]) if oraciones else titular_limpio
    return (
        f"🚨 {titular_limpio}\n\n"
        f"{cuerpo[:550]}\n\n"
        f"¿Qué opinas de esta noticia? Te leemos en los comentarios 👇\n\n"
        f"#Chile #NoticiasChile #Actualidad #Revuelvo"
    )


def enviar_telegram_con_foto(imagen_bytes, copy_texto, url_publica):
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
    sufijo_url = f"\n\nIMG_URL: {url_publica}"
    max_copy = 1020 - len(sufijo_url)
    caption_final = f"{copy_texto[:max_copy]}{sufijo_url}"

    data = {
        "chat_id": CHAT_ID,
        "caption": caption_final,
        "reply_markup": json.dumps(botones),
    }
    resp = requests.post(url, data=data, files=files, timeout=25)
    print(f"Telegram status: {resp.status_code}")
    resp.raise_for_status()


def procesar_noticia(item, registro_imagenes, fuente=""):
    link_raw = getattr(item, "link", "")
    titulo_raw = getattr(item, "title", "")
    if not link_raw or not titulo_raw:
        return False

    link_real = resolver_url_real(link_raw)
    titulo_limpio = limpiar_titulo(titulo_raw)

    foto_rss = None
    for enc in getattr(item, "enclosures", []) + getattr(item, "media_content", []):
        href = enc.get("href") or enc.get("url")
        foto_rss = descargar_imagen_valida(href)
        if foto_rss:
            break

    foto_articulo, texto_articulo = extraer_datos_articulo(link_real)
    foto_final = foto_rss or foto_articulo

    if not foto_final:
        print(f"Descartada por falta de imagen real: {titulo_limpio}")
        return False

    categoria = detectar_categoria(titulo_limpio, fuente)
    imagen_post = generar_post_imagen(foto_final, titulo_limpio, categoria)
    url_publica, delete_url, proveedor = subir_imagen_con_respaldo(imagen_post)

    if not url_publica or not url_publica.startswith("http"):
        print(f"Descartada porque ningún host devolvió URL válida: {titulo_limpio}")
        imagen_post.close()
        return False

    try:
        copy_parafraseado = parafrasear_para_redes(titulo_limpio, texto_articulo)
        enviar_telegram_con_foto(imagen_post, copy_parafraseado, url_publica)
        registro_imagenes.setdefault("items", []).append(
            {
                "url": url_publica,
                "delete_url": delete_url,
                "provider": proveedor,
                "ts": time.time(),
            }
        )
        return True
    finally:
        imagen_post.close()


def revisar():
    if not BOT_TOKEN or not CHAT_ID:
        raise RuntimeError("Faltan secrets obligatorios (BOT_TOKEN o CHAT_ID).")

    enviadas = cargar_historial()
    registro_imagenes = cargar_registro_imagenes()
    nuevas = False
    contador_recibidas = 0

    for fuente, url_feed in FEEDS:
        try:
            feed = feedparser.parse(url_feed)
            for item in reversed(feed.entries[:2]):
                link = getattr(item, "link", "")
                if not link or link in enviadas:
                    continue
                if procesar_noticia(item, registro_imagenes, fuente):
                    enviadas.add(link)
                    nuevas = True
                    contador_recibidas += 1
                    time.sleep(3)
        except Exception as e:
            print(f"Error en feed {fuente}: {type(e).__name__}")

    limpieza_hecha = limpiar_imagenes_antiguas(registro_imagenes, contador_recibidas)

    if nuevas:
        guardar_historial(enviadas)
    if nuevas or limpieza_hecha:
        guardar_registro_imagenes(registro_imagenes)


if __name__ == "__main__":
    revisar()
