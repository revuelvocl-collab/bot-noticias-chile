import json
import os
import time
import feedparser
import requests

BOT_TOKEN = "9150677587:AAH12J9aSPMR6HmZN2P2wBzT67TxXwoBz28"
CHAT_ID = "8038193924"
HISTORIAL = "enviadas.json"

FEEDS = [
    ("Google News CL", "https://news.google.com/rss?hl=es-419&gl=CL&ceid=CL:es-419"),
    ("Cooperativa", "https://www.cooperativa.cl/noticias/site/tax/port/all/rss____1.xml"),
]

def cargar_historial():
    if os.path.exists(HISTORIAL):
        with open(HISTORIAL, "r", encoding="utf-8") as f:
            return set(json.load(f))
    return set()

def guardar_historial(datos):
    with open(HISTORIAL, "w", encoding="utf-8") as f:
        json.dump(list(datos)[-500:], f, indent=2)

def enviar(texto):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    requests.post(url, json={"chat_id": CHAT_ID, "text": texto, "parse_mode": "HTML"}, timeout=10)

def revisar():
    enviadas = cargar_historial()
    nuevas = False
    for fuente, url in FEEDS:
        feed = feedparser.parse(url)
        for item in reversed(feed.entries[:5]):
            if item.link not in enviadas:
                msg = f"🚨 <b>{fuente}</b>\n\n{item.title}\n\n🔗 <a href='{item.link}'>Ver noticia</a>"
                enviar(msg)
                enviadas.add(item.link)
                nuevas = True
                time.sleep(1.5)
    if nuevas:
        guardar_historial(enviadas)

if __name__ == "__main__":
    revisar()
