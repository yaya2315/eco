#!/usr/bin/env python3
"""
Eco · servidor de la laptop
===========================

Recibe los "momentos" que guarda la app del teléfono, los transcribe con Whisper,
saca lo importante con IA y te lo deja:
  • en notas Markdown (compatibles con Obsidian), y
  • en un bot privado de Telegram que además te recuerda las cosas a tiempo.

También recibe grabaciones largas (modo reunión del teléfono y modo clase de la laptop),
notas de voz y fotos por Telegram, responde preguntas sobre todo lo guardado, trae tus tareas
de Classroom, las pone en Google Calendar, hace un respaldo diario y le pasa al teléfono la
versión nueva de la app.

Uso:
    python eco_servidor.py            → arranca Eco (con ventana)
    python eco_servidor.py --probar   → revisa configuración, IA, Telegram y Whisper
    python eco_app.pyw                → arranca Eco en segundo plano, con ícono junto al reloj
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import html
import io
import json
import logging
import math
import os
import queue
import re
import socket
import sqlite3
import sys
import threading
import time
import tomllib
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from contextlib import closing, contextmanager
from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from zoneinfo import ZoneInfo

BASE = Path(__file__).resolve().parent
TOKEN_DE_EJEMPLO = "cambia-esto-por-una-clave-larga"

# Descarga del modelo de Whisper: más paciencia con internet lento (el valor por defecto
# corta a los 10 s) y sin avisos que no importan en Windows.
os.environ.setdefault("HF_HUB_DOWNLOAD_TIMEOUT", "120")
os.environ.setdefault("HF_HUB_ETAG_TIMEOUT", "60")
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
os.environ.setdefault("HF_HUB_VERBOSITY", "error")
MAX_SUBIDA = 400 * 1024 * 1024  # 400 MB
EXT_AUDIO = (".wav", ".m4a", ".aac", ".mp4", ".ogg", ".oga", ".opus", ".mp3", ".webm")
EXT_IMAGEN = (".jpg", ".jpeg", ".png", ".webp")
MAX_TELEGRAM = 20 * 1024 * 1024  # lo más que Telegram deja bajar a un bot

log = logging.getLogger("eco")

# ════════════════════════════ Configuración ════════════════════════════

DEFAULTS: dict = {
    "usuario": {"nombre": "el usuario"},
    "servidor": {"puerto": 8765, "token": TOKEN_DE_EJEMPLO},
    "whisper": {
        "modelo": "small", "idioma": "es", "beam": 1, "hilos": 0,
        # Con la laptop enchufada usa el más preciso que aguanta tu Ryzen ("" = siempre el de arriba).
        # large-v3-turbo: casi tan preciso como el más grande de Whisper y bastante más rápido.
        "modelo_preciso": "large-v3-turbo", "beam_preciso": 3,
        # true = SIEMPRE el preciso: con batería, con cola larga y aunque haya que bajarlo primero. Más lento, pero
        # nunca se cambia solo a uno peor (si no se puede bajar, el audio espera y se reintenta).
        "siempre": False,
        # Nombres y palabras que Whisper debe esperar (además de tus clases y los nombres que ya anotó).
        "palabras": [],
        # Minutos sin usarlo para sacarlo de la memoria (0 = siempre listo). Útil con varios perfiles.
        "liberar_min": 0,
        # Pedazos que el modelo preciso transcribe a la vez (por lotes): en la CPU es bastante más rápido y el texto
        # sale igual de bueno. 0 o 1 = uno por uno, como antes. Más alto = un poco más rápido y más memoria.
        "lote": 4,
    },
    "ia": {
        "proveedor": "claude",
        "claude_modelo": "claude-haiku-5-5",
        "claude_api_key": "",
        "ollama_modelo": "qwen2.5:3b",
        # Si lo instalaste (ollama pull qwen3.5:4b), Eco lo usa en vez del de arriba: entiende mucho mejor.
        "ollama_mejor": "qwen3.5:4b",
        # true = SIEMPRE ollama_mejor, nunca el de reserva; si no está instalado, Eco lo baja solo (puede tardar).
        "ollama_siempre": False,
        "ollama_espera_s": 900,            # cuánto espera cada respuesta (un modelo grande en CPU puede necesitar más)
        "ollama_vision": "qwen2.5vl:3b",   # lee las fotos que mandas por Telegram
        "ollama_embed": "embeddinggemma",  # entiende el significado para "pregúntale a Eco" ("" = apagado)
        "ollama_url": "http://localhost:11434",
        # Gemini (Google, en internet): rápido y con capa gratis, pero con límite de pedidos por minuto y por día.
        "gemini_api_key": "",               # o la variable de entorno GEMINI_API_KEY
        "gemini_modelo": "gemini-3.5-flash-lite",
        "gemini_por_minuto": 10,            # Eco espacia los pedidos para no pasarse del límite por minuto
        "gemini_respaldo": True,            # sin cupo o sin internet: sigue con la IA de la laptop (Ollama)
        # true = las preguntas que le haces a una reunión o clase ya grabada las responde Gemini (en segundos,
        # leyendo la transcripción completa), aunque todo lo demás siga con Ollama.
        "gemini_preguntas": False,
    },
    "telegram": {"token": "", "chat_id": ""},
    "notas": {
        "carpeta": "notas",
        "zona_horaria": "America/El_Salvador",
        # Los tres avisos del día por Telegram.
        "hora_manana": "08:00",            # la mañana: hoy y la semana ("" = apagado)
        "hora_mediodia": "12:00",          # el mediodía: lo que te falta hoy y lo de mañana ("" = apagado)
        "hora_resumen": "20:00",           # la noche: cómo estuvo tu día
        "hora_recordatorio": "08:00",
        "aviso_antes_min": 60,
        "guardar_transcripcion": False,
        "guardar_audio": False,
    },
    "sesiones": {
        # Clases y reuniones largas: la transcripción completa sirve para preguntarle a Eco después.
        "guardar_transcripcion_clase": True,
        "guardar_transcripcion_reunion": True,
        "clase_auto_terminar_min": 20,   # si la clase lleva este tiempo en silencio, se termina sola
        # Crónica: la IA te cuenta la grabación completa, como una charla, en vez de solo puntos clave.
        "cronica_reunion": True,
        "cronica_clase": False,
        "puntos_clave": True,            # con crónica, además una lista de puntos clave al principio
        "tipo_laptop": "clase",          # qué se graba por defecto con el modo clase de la laptop: clase | reunion
        "silencio_marca_s": 20,          # una pausa de este tiempo o más se anota como "[silencio de …]"
        "marca_hora_s": 120,             # cada cuántos segundos se anota la hora en la transcripción
    },
    "notion": {
        # Apuntes de cuaderno en tu Notion al terminar una reunión (README, «Apuntes en Notion»).
        "token": "",                    # el secreto de tu integración: solo en config.toml, nunca en GitHub
        "destino": "",                  # la dirección (o ID) de la base de datos donde se crean las páginas
        "tipos": ["reunion"],           # qué se manda solo al terminar: "reunion", "clase"
        "incluir_cronica": False,       # añadir «lo que pasó» completo en un desplegable
        "incluir_transcripcion": False,  # añadir la transcripción literal en un desplegable
    },
    "chat": {
        # Preguntarle a una reunión o clase (panel y app): Eco busca en su transcripción y te responde directo.
        "activo": True,
        "fragmentos": 3,                # pedazos de la transcripción que lee por pregunta (2 a 10; más = más lento)
    },
    "procesador": {
        # Mientras usas la laptop (o graba el modo clase), Eco y su IA local trabajan en la mitad de los núcleos, con
        # prioridad inactiva y en modo de eficiencia: la otra mitad queda libre para ti. Sola, usan todo.
        # false = siempre todo (te puede trabar).
        "cuidar_uso": True,
        "libre_tras_min": 3,            # minutos sin tocar teclado ni mouse para que Eco vuelva a usar todo
    },
    "respaldo": {
        "activo": True,
        "carpeta": "",      # vacío = OneDrive\Eco respaldos
        "conservar": 14,    # cuántas copias guardar
    },
    "peligro": {
        # Si en un momento que guardaste suena a que estás en peligro, Eco te pregunta en el teléfono
        # si quieres avisar a tus contactos. Nunca les manda nada sin que tú lo confirmes.
        "activo": True,
        "horas_vigente": 2,       # después de esto, la pregunta ya no aparece en el teléfono
    },
    "salud": {
        "alertas": True,          # avisos por Telegram cuando algo deja de funcionar
        "telefono_horas": 3,      # avisar si el teléfono no se reporta en este tiempo (de día)
        "silencio": "22:00-06:30",  # en este horario las alertas esperan a la mañana
        "tecnicas": True,         # false = por Telegram solo llega lo del teléfono (no lo de modelos y Google)
    },
    "finanzas": {
        "activo": True,              # el apartado Finanzas (panel, app y Telegram)
        "moneda": "$",
        "ahorro_pct": 20,            # cuánto te sugiere apartar de cada ingreso (0 = no sugerir)
        "hora_recordatorio": "20:30",  # si hoy no anotaste nada, te pregunta a esta hora ("" = apagado)
        "resumen_semanal": True,     # los domingos, tu semana en dinero
        "hora_semanal": "18:00",
        "resumen_mensual": True,     # el día 1, cómo cerró el mes
    },
    "funciones": {
        "clases": True,      # grabar clases y reuniones de la laptop (Modo clase)
    },
    "google": {
        "activo": True,      # false = sin Classroom ni Calendar (no se ofrece conectar Google)
        "anuncios": True,    # leer los anuncios de Classroom y sacar fechas y tareas
        "classroom": True,   # traer las tareas de Classroom
        "calendar": True,    # poner las tareas con fecha en el calendario "Eco"
        "cada_min": 20,      # cada cuánto revisar Classroom
    },
    "github": {
        # Para que la laptop baje sola la app nueva del teléfono. El token también se puede
        # pegar desde el panel (queda en datos/, fuera de GitHub).
        "token": "",
        "repo": "yaya2315/eco",
        "artefacto": "Eco-apk",
    },
    "lugares": [],
}

CFG: dict = json.loads(json.dumps(DEFAULTS))
TZ = ZoneInfo("America/El_Salvador")
DATOS = BASE / "datos"
ENTRADA = DATOS / "entrada"
AUDIOS = DATOS / "audios"
DB_PATH = DATOS / "eco.db"
NOTAS = BASE / "notas"
RE_PARTE = re.compile(r"_p\d{3}$")


def grupo_de(nombre: str) -> str:
    """Lo que va junto en la fila: un momento solo, o todas las partes de una reunión o clase
    ("reu_20261208_101500_p003.m4a" -> "reu_20261208_101500")."""
    return RE_PARTE.sub("", Path(nombre).stem)


class ColaEco(queue.Queue):
    """La fila de lo que la laptop tiene que procesar. Va en orden de llegada, salvo lo que eliges con
    [adelantar]: eso pasa al frente (si es una reunión o clase, todas sus partes, también las que lleguen
    después). Lo último que eliges va antes que lo que elegiste antes. Lo que se está procesando no se corta."""

    PRIMERO_HORAS = 12   # cuánto tiempo siguen pasando al frente las partes que llegan de algo que elegiste

    def _init(self, maxsize):
        super()._init(maxsize)
        self.primeros: dict[str, float] = {}   # grupo -> hasta cuándo va primero (el último elegido queda al final)

    def _rango(self, x) -> int:
        orden = list(self.primeros)
        if isinstance(x, Path):
            g = grupo_de(x.name)
            if g in self.primeros:
                return len(orden) - 1 - orden.index(g)
        return len(orden)

    def _ordenar(self) -> None:
        vence = time.time()
        for g in [g for g, hasta in self.primeros.items() if hasta < vence]:
            del self.primeros[g]
        if self.primeros:
            self.queue = type(self.queue)(sorted(self.queue, key=self._rango))   # sorted es estable: lo demás no se mueve

    def _put(self, item):
        self.queue.append(item)
        if self.primeros and isinstance(item, Path) and grupo_de(item.name) in self.primeros:
            self._ordenar()

    def adelantar(self, grupo: str) -> int:
        """Pone ese grupo primero en la fila. Devuelve cuántos archivos suyos estaban esperando."""
        with self.mutex:
            self.primeros.pop(grupo, None)
            self.primeros[grupo] = time.time() + self.PRIMERO_HORAS * 3600
            self._ordenar()
            return sum(1 for x in self.queue if isinstance(x, Path) and grupo_de(x.name) == grupo)

    def lista(self) -> list:
        with self.mutex:
            return list(self.queue)

    def es_primero(self, grupo: str) -> bool:
        with self.mutex:
            return self.primeros.get(grupo, 0) >= time.time()


COLA: ColaEco = ColaEco()
CLASE = None  # grabadora del modo clase (se crea al arrancar)


_TABLA = re.compile(r"^\s*\[\s*([A-Za-z0-9_.\- ]+?)\s*\]\s*(#.*)?$")
_TABLA_LISTA = re.compile(r"^\s*\[\[")
_CLAVE_TOML = re.compile(r"^\s*([A-Za-z0-9_\-]+)\s*=")
CONFIG_ARREGLADA: list[str] = []  # avisos para el registro (cargar_config corre antes que los logs)


def arreglar_toml(texto: str) -> str:
    """Arregla el error más común al editar config.toml a mano: pegar una sección que ya existía
    ([usuario] dos veces) o repetir un valor. Junta la sección repetida con la primera y, si un valor
    aparece dos veces, vale el de más abajo (el de arriba queda como comentario). No borra nada más."""
    bloques: list[list] = [[None, []]]  # [nombre de la tabla, líneas]; el primero es lo de antes de cualquier tabla
    listas = 0
    for linea in texto.splitlines():
        if _TABLA_LISTA.match(linea):  # [[lugares]] se puede repetir: nunca se junta
            listas += 1
            bloques.append([f"[[{listas}]]", [linea]])
            continue
        m = _TABLA.match(linea)
        if m:
            bloques.append([m.group(1).strip(), [linea]])
        else:
            bloques[-1][1].append(linea)
    vistos: dict[str, list] = {}
    salida: list[list] = []
    for nombre, lineas in bloques:
        if nombre and not nombre.startswith("[[") and nombre in vistos:
            primero = vistos[nombre][1]
            while primero and not primero[-1].strip():  # sin dejar huecos en medio
                primero.pop()
            primero += [f"# (Eco juntó aquí el [{nombre}] que estaba repetido más abajo)"] + lineas[1:]
            continue
        bloque = [nombre, list(lineas)]
        salida.append(bloque)
        if nombre:
            vistos[nombre] = bloque
    for bloque in salida:
        lineas = bloque[1]
        ultima: dict[str, int] = {}
        for i, linea in enumerate(lineas):
            m = _CLAVE_TOML.match(linea)
            if m:
                ultima[m.group(1)] = i
        bloque[1] = [
            f"# {linea}   (repetido: vale el de más abajo)"
            if (m := _CLAVE_TOML.match(linea)) and ultima[m.group(1)] != i else linea
            for i, linea in enumerate(lineas)
        ]
    return "\n".join(linea for b in salida for linea in b[1]).rstrip("\n") + "\n"


def _leer_toml(ruta: Path) -> dict:
    """Lee un config.toml. Si tiene el error típico de edición a mano, lo arregla (y guarda el original)."""
    if not ruta.exists():
        return {}
    texto = ruta.read_bytes().decode("utf-8-sig")  # el Bloc de notas a veces agrega una marca invisible
    try:
        return tomllib.loads(texto)
    except tomllib.TOMLDecodeError as ex:
        arreglado = arreglar_toml(texto)
        try:
            leido = tomllib.loads(arreglado)
        except tomllib.TOMLDecodeError:
            raise ConfigIncompleta(
                f"Hay un error en config.toml:\n{ex}\n\nÁbrelo con el Bloc de notas ({ruta}), "
                "corrige esa línea y vuelve a abrir Eco.") from ex
        # Copia del original en datos\ (no se sube a GitHub) y el archivo queda arreglado.
        copia = ruta.parent / "datos" / f"{ruta.name}.antes"
        try:
            copia.parent.mkdir(parents=True, exist_ok=True)
            copia.write_text(texto, encoding="utf-8")
            ruta.write_text(arreglado, encoding="utf-8")
            CONFIG_ARREGLADA.append(f"{ruta} tenía un error ({ex}); lo arreglé solo. El original quedó en {copia}")
        except OSError:
            CONFIG_ARREGLADA.append(f"{ruta} tiene un error ({ex}); lo corregí en memoria")
        return leido


# Lo que un perfil (p. ej. el del abuelo) toma del Eco principal si no lo cambia en su config.toml:
# la misma IA y el mismo Whisper, ya instalados en esta laptop.
HEREDADO = ("ia", "whisper")


def cargar_config(ruta: Path, principal: Path | None = None) -> dict:
    cfg = json.loads(json.dumps(DEFAULTS))
    base: dict = {}
    if principal is not None:
        base = _leer_toml(principal)
        for clave in HEREDADO:
            if isinstance(base.get(clave), dict):
                cfg[clave].update(base[clave])
        cfg["whisper"]["palabras"] = []  # los nombres que esperaba la otra persona no sirven aquí
        zona = (base.get("notas") or {}).get("zona_horaria")
        if zona:
            cfg["notas"]["zona_horaria"] = zona
    for clave, valor in _leer_toml(ruta).items():
        if isinstance(valor, dict) and isinstance(cfg.get(clave), dict):
            cfg[clave].update(valor)
        else:
            cfg[clave] = valor
    if principal is not None:
        propio = str(cfg["telegram"].get("token") or "").strip()
        if propio and propio == str((base.get("telegram") or {}).get("token") or "").strip():
            # Dos Eco no pueden escuchar el mismo bot: se pelearían los mensajes.
            cfg["telegram"]["token"] = ""
            CONFIG_ARREGLADA.append("Este perfil tenía el mismo bot de Telegram que el Eco principal; "
                                    "lo apagué aquí. Crea otro bot con @BotFather y pon su token en su config.toml")
    return cfg


# ── Perfiles: otro Eco en la misma laptop (otra persona, otro puerto, sus propios datos) ──
PERFIL = ""     # "" = el Eco principal
RAIZ = BASE     # carpeta del perfil: config.toml, datos\ y notas\


def elegir_perfil(argv: list[str] | None = None) -> None:
    """--perfil abuelo  →  usa servidor/perfiles/abuelo (lo crea nuevo_perfil.bat)."""
    global PERFIL, RAIZ
    args = list(sys.argv[1:] if argv is None else argv)
    nombre = ""
    for i, a in enumerate(args):
        if a.startswith("--perfil="):
            nombre = a.split("=", 1)[1]
        elif a == "--perfil" and i + 1 < len(args):
            nombre = args[i + 1]
    nombre = (nombre or os.environ.get("ECO_PERFIL") or "").strip().lower()
    if nombre and not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,29}", nombre):
        raise ConfigIncompleta(f"El perfil «{nombre}» no es válido: usa letras sin tildes, números o guiones.")
    PERFIL = nombre
    RAIZ = BASE / "perfiles" / nombre if nombre else BASE
    if nombre and not (RAIZ / "config.toml").exists():
        raise ConfigIncompleta(f"No existe el perfil «{nombre}». Créalo con nuevo_perfil.bat.")


def config_actual() -> dict:
    return cargar_config(RAIZ / "config.toml", BASE / "config.toml" if PERFIL else None)


def configurar(cfg: dict, base_datos: Path | None = None) -> None:
    """Aplica la configuración a las variables globales y prepara carpetas y base de datos."""
    global CFG, TZ, DATOS, ENTRADA, AUDIOS, DB_PATH, NOTAS
    CFG = cfg
    TZ = ZoneInfo(cfg["notas"]["zona_horaria"])
    DATOS = (base_datos or BASE) / "datos"
    ENTRADA = DATOS / "entrada"
    AUDIOS = DATOS / "audios"
    DB_PATH = DATOS / "eco.db"
    carpeta = Path(cfg["notas"]["carpeta"]).expanduser()
    NOTAS = carpeta if carpeta.is_absolute() else (base_datos or BASE) / carpeta
    for d in (DATOS, ENTRADA, NOTAS):
        d.mkdir(parents=True, exist_ok=True)
    init_db()
    # El bot y el chat que se conectaron desde el panel (sin tocar config.toml).
    guardado = _telegram_guardado()
    for clave in ("token", "chat_id"):
        if not str(cfg["telegram"].get(clave) or "").strip() and guardado.get(clave):
            cfg["telegram"][clave] = str(guardado[clave])


def _telegram_guardado() -> dict:
    try:
        d = json.loads((DATOS / "telegram.json").read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _guardar_telegram(**cambios) -> None:
    d = _telegram_guardado()
    d.update(cambios)
    (DATOS / "telegram.json").write_text(json.dumps(d), encoding="utf-8")


def _hhmm(texto: str, defecto: tuple[int, int]) -> tuple[int, int]:
    m = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*", str(texto or ""))
    if not m:
        return defecto
    h, mi = int(m.group(1)), int(m.group(2))
    return (h, mi) if 0 <= h < 24 and 0 <= mi < 60 else defecto


# ════════════════════════════ Fechas en español ════════════════════════════

DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio",
         "agosto", "septiembre", "octubre", "noviembre", "diciembre"]


def ahora() -> datetime:
    return datetime.now(TZ)


def fecha_larga(d: date) -> str:
    return f"{DIAS[d.weekday()]} {d.day} de {MESES[d.month - 1]} de {d.year}"


def fecha_corta(d: date) -> str:
    hoy = ahora().date()
    if d == hoy:
        return "hoy"
    if d == hoy + timedelta(days=1):
        return "mañana"
    return f"{DIAS[d.weekday()][:3]} {d.day} {MESES[d.month - 1][:3]}"


def duracion(seg: float | None) -> str:
    s = int(seg or 0)
    return f"{s // 60}:{s % 60:02d}"


# ════════════════════════════ Base de datos ════════════════════════════

ESQUEMA = """
CREATE TABLE IF NOT EXISTS capturas (
    id            INTEGER PRIMARY KEY,
    archivo       TEXT UNIQUE,
    origen        TEXT NOT NULL DEFAULT 'audio',
    inicio        TEXT NOT NULL,
    duracion      REAL,
    lat           REAL,
    lon           REAL,
    lugar         TEXT,
    titulo        TEXT,
    resumen       TEXT,
    transcripcion TEXT,
    importancia   INTEGER,
    ia_ok         INTEGER NOT NULL DEFAULT 1,
    procesado     TEXT
);
CREATE TABLE IF NOT EXISTS items (
    id            INTEGER PRIMARY KEY,
    captura_id    INTEGER REFERENCES capturas(id),
    tipo          TEXT NOT NULL,           -- tarea | dato | idea
    texto         TEXT NOT NULL,
    fecha         TEXT,
    hora          TEXT,
    recordar_ts   INTEGER,
    recordado     INTEGER NOT NULL DEFAULT 0,
    hecho         INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS items_pendientes ON items(tipo, hecho, recordado, recordar_ts);
CREATE TABLE IF NOT EXISTS estado (clave TEXT PRIMARY KEY, valor TEXT);
CREATE TABLE IF NOT EXISTS alertas_peligro (  -- "¿estás bien?": solo se pregunta, nunca se avisa solo
    id            INTEGER PRIMARY KEY,
    captura_id    INTEGER,
    archivo       TEXT,
    creado        TEXT NOT NULL,
    momento       TEXT,
    nivel         INTEGER,
    que_paso      TEXT,
    frase         TEXT,
    lat           REAL,
    lon           REAL,
    estado        TEXT NOT NULL DEFAULT 'pendiente',   -- pendiente | enviada | descartada | vencida
    respondido    TEXT,
    enviados      INTEGER
);
CREATE TABLE IF NOT EXISTS salida (id INTEGER PRIMARY KEY, texto TEXT NOT NULL, creado TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sesiones (
    id            INTEGER PRIMARY KEY,
    clave         TEXT UNIQUE NOT NULL,
    tipo          TEXT NOT NULL,           -- clase | reunion
    nombre        TEXT,
    inicio        TEXT NOT NULL,
    fin           TEXT,
    partes_total  INTEGER,                 -- se sabe cuando llega la última parte
    estado        TEXT NOT NULL DEFAULT 'grabando',   -- grabando | procesando | lista
    captura_id    INTEGER,
    lat           REAL,
    lon           REAL,
    actualizado   TEXT
);
CREATE TABLE IF NOT EXISTS sesion_partes (
    sesion_id     INTEGER NOT NULL,
    n             INTEGER NOT NULL,
    inicio_ms     INTEGER,
    duracion      REAL,
    texto         TEXT,
    PRIMARY KEY (sesion_id, n)
);
CREATE TABLE IF NOT EXISTS google_eventos (
    item_id       INTEGER PRIMARY KEY,     -- tarea de Eco
    evento        TEXT NOT NULL,           -- su evento en el calendario "Eco"
    firma         TEXT
);
CREATE TABLE IF NOT EXISTS classroom_anuncios (
    id            TEXT PRIMARY KEY,        -- id del anuncio en Classroom
    curso         TEXT,
    texto         TEXT,
    creado        TEXT,
    enlace        TEXT,
    estado        TEXT NOT NULL DEFAULT 'nuevo',   -- nuevo | ignorado | sin_nada | guardado
    captura_id    INTEGER
);
CREATE TABLE IF NOT EXISTS vectores (     -- "significado" de cada pedazo, para preguntar
    captura_id    INTEGER NOT NULL,
    n             INTEGER NOT NULL,
    texto         TEXT NOT NULL,
    vector        BLOB NOT NULL,
    modelo        TEXT,
    PRIMARY KEY (captura_id, n)
);
CREATE TABLE IF NOT EXISTS chat_mensajes (  -- lo que le preguntaste a una reunión o clase, y sus respuestas
    id            INTEGER PRIMARY KEY,
    captura_id    INTEGER NOT NULL,
    rol           TEXT NOT NULL,           -- 'yo' (tu pregunta) | 'eco' (la respuesta)
    texto         TEXT NOT NULL DEFAULT '',
    estado        TEXT NOT NULL DEFAULT 'listo',   -- 'pensando' | 'listo' | 'error'
    citas         TEXT,                    -- JSON [{"hora": "21:31", "texto": "…"}]: de dónde salió la respuesta
    creado        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS chat_por_captura ON chat_mensajes(captura_id, id);
CREATE TABLE IF NOT EXISTS fin_cuentas (  -- finanzas: Personal, Empresa… (solo separan lo que anotas)
    id            INTEGER PRIMARY KEY,
    nombre        TEXT NOT NULL,
    tipo          TEXT NOT NULL DEFAULT 'personal',   -- personal | empresa
    archivada     INTEGER NOT NULL DEFAULT 0,
    creado        TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS fin_movimientos (
    id            INTEGER PRIMARY KEY,
    cuenta_id     INTEGER NOT NULL,
    tipo          TEXT NOT NULL,           -- gasto | ingreso | ahorro (lo que apartas para una meta)
    monto         INTEGER NOT NULL,        -- en centavos
    categoria     TEXT NOT NULL,
    nota          TEXT,
    fecha         TEXT NOT NULL,           -- el día del gasto (AAAA-MM-DD)
    creado        TEXT NOT NULL,
    origen        TEXT,                    -- panel | app | telegram | voz | fijo
    uid           TEXT UNIQUE,             -- para que el teléfono no duplique al reintentar
    meta_id       INTEGER,
    captura_id    INTEGER
);
CREATE INDEX IF NOT EXISTS fin_mov_fecha ON fin_movimientos(cuenta_id, fecha);
CREATE TABLE IF NOT EXISTS fin_presupuestos (  -- tope por mes de una categoría
    cuenta_id     INTEGER NOT NULL,
    categoria     TEXT NOT NULL,
    monto         INTEGER NOT NULL,
    PRIMARY KEY (cuenta_id, categoria)
);
CREATE TABLE IF NOT EXISTS fin_metas (     -- metas de ahorro
    id            INTEGER PRIMARY KEY,
    cuenta_id     INTEGER NOT NULL,
    nombre        TEXT NOT NULL,
    objetivo      INTEGER NOT NULL,
    fecha         TEXT,                    -- para cuándo la quieres (opcional)
    creado        TEXT NOT NULL,
    avisada       INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS fin_fijos (     -- pagos que se repiten cada mes (Eco avisa y los anota)
    id            INTEGER PRIMARY KEY,
    cuenta_id     INTEGER NOT NULL,
    tipo          TEXT NOT NULL DEFAULT 'gasto',
    monto         INTEGER NOT NULL,
    categoria     TEXT NOT NULL,
    nota          TEXT NOT NULL,
    dia           INTEGER NOT NULL,        -- día del mes
    registrado    TEXT,                    -- AAAA-MM del último mes anotado
    avisado_antes TEXT,
    avisado_dia   TEXT
);
"""

# Columnas que se agregaron después: se añaden solas a una base de datos vieja.
MIGRACIONES = {
    "capturas": [("adjunto", "TEXT"),                       # foto guardada en notas/fotos
                 ("cronica", "TEXT")],                      # reunión/clase contada como una charla
    "items": [("origen", "TEXT"), ("externo", "TEXT"),      # 'classroom' + id de Classroom
              ("enlace", "TEXT"), ("detalle", "TEXT")],     # link para abrirla + nombre de la clase
    "chat_mensajes": [("motor", "TEXT"),                    # quién respondió: 'gemini' | 'ollama'
                      ("pedido", "TEXT")],                  # a quién se lo pediste (si no pudo, respondió el otro)
}

# Índice de búsqueda para "pregúntale a Eco" (va aparte: si SQLite no trae FTS5, Eco sigue funcionando).
ESQUEMA_INDICE = """
CREATE VIRTUAL TABLE IF NOT EXISTS indice USING fts5(
    texto, captura_id UNINDEXED, campo UNINDEXED, tokenize = 'unicode61 remove_diacritics 2'
);
"""
HAY_INDICE = False


def db() -> sqlite3.Connection:
    con = sqlite3.connect(DB_PATH, timeout=15)
    con.row_factory = sqlite3.Row
    return con


def init_db() -> None:
    global HAY_INDICE
    with closing(db()) as con, con:
        con.executescript(ESQUEMA)
        for tabla, columnas in MIGRACIONES.items():
            existentes = {f["name"] for f in con.execute(f"PRAGMA table_info({tabla})")}
            for nombre, tipo in columnas:
                if nombre not in existentes:
                    con.execute(f"ALTER TABLE {tabla} ADD COLUMN {nombre} {tipo}")
        con.execute("CREATE UNIQUE INDEX IF NOT EXISTS items_externo ON items(externo) WHERE externo IS NOT NULL")
    try:
        with closing(db()) as con, con:
            con.executescript(ESQUEMA_INDICE)
        HAY_INDICE = True
    except sqlite3.OperationalError as ex:
        HAY_INDICE = False
        log.warning("Sin índice de búsqueda (%s); las preguntas usarán una búsqueda simple.", ex)


def estado_get(clave: str) -> str | None:
    with closing(db()) as con:
        fila = con.execute("SELECT valor FROM estado WHERE clave=?", (clave,)).fetchone()
        return fila["valor"] if fila else None


def estado_set(clave: str, valor) -> None:
    with closing(db()) as con, con:
        con.execute("INSERT INTO estado(clave, valor) VALUES(?, ?) "
                    "ON CONFLICT(clave) DO UPDATE SET valor=excluded.valor", (clave, str(valor)))


def ya_procesado(archivo: str) -> bool:
    with closing(db()) as con:
        return con.execute("SELECT 1 FROM capturas WHERE archivo=?", (archivo,)).fetchone() is not None


# ════════════════════════════ Lugares ════════════════════════════

def _distancia_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6_371_000
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def lugar_de(lat: float | None, lon: float | None) -> str | None:
    if lat is None or lon is None:
        return None
    mejor, mejor_d = None, float("inf")
    for l in CFG.get("lugares") or []:
        try:
            d = _distancia_m(lat, lon, float(l["lat"]), float(l["lon"]))
        except (KeyError, TypeError, ValueError):
            continue
        if d <= float(l.get("radio_m", 150)) and d < mejor_d:
            mejor, mejor_d = str(l.get("nombre", "")).strip() or None, d
    return mejor


def ubicacion_de(meta: dict) -> tuple[float | None, float | None]:
    """Devuelve lat/lon solo si la ubicación es de la misma hora que el momento."""
    try:
        lat, lon = float(meta["lat"]), float(meta["lon"])
    except (KeyError, TypeError, ValueError):
        return None, None
    loc_ms, ini_ms = meta.get("loc_ms"), meta.get("inicio_ms")
    if loc_ms and ini_ms:
        fin_ms = float(ini_ms) + float(meta.get("duracion_s") or 0) * 1000
        if abs(fin_ms - float(loc_ms)) > 30 * 60 * 1000:
            return None, None  # ubicación vieja: mejor no inventar dónde estabas
    return lat, lon


# ════════════════════════════ Whisper ════════════════════════════

_modelos: dict = {}            # modelos de Whisper ya cargados (nombre → modelo)
_whisper_lock = threading.Lock()
_whisper_uso = {"t": 0.0}      # cuándo se usó por última vez (para sacarlo de la memoria)
_modelo_listo: dict[str, bool] = {}
_bajando: set[str] = set()


def con_corriente() -> bool | None:
    """¿La laptop está enchufada? None si no se puede saber (no es Windows)."""
    if os.name != "nt":
        return None
    import ctypes

    class _Estado(ctypes.Structure):
        _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte),
                    ("BatteryLifePercent", ctypes.c_ubyte), ("SystemStatusFlag", ctypes.c_ubyte),
                    ("BatteryLifeTime", ctypes.c_ulong), ("BatteryFullLifeTime", ctypes.c_ulong)]

    e = _Estado()
    if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(e)):
        return None
    return {0: False, 1: True}.get(e.ACLineStatus)


def _modelo_descargado(nombre: str) -> bool:
    if _modelo_listo.get(nombre):
        return True
    try:
        from faster_whisper.utils import download_model
        download_model(nombre, local_files_only=True)
        _modelo_listo[nombre] = True
    except Exception:
        return False
    return True


def _bajar_en_segundo_plano(nombre: str) -> None:
    if nombre in _bajando:
        return
    _bajando.add(nombre)

    def bajar():
        from faster_whisper.utils import download_model
        for intento in range(1, 6):
            try:
                log.info("Bajando el Whisper '%s' para cuando la laptop esté enchufada (intento %d)…", nombre, intento)
                download_model(nombre)
                _modelo_listo[nombre] = True
                log.info("Whisper '%s' listo", nombre)
                return
            except Exception as ex:
                log.warning("No pude bajar Whisper '%s' (%s)", nombre, ex)
                time.sleep(120 * intento)
        _bajando.discard(nombre)

    threading.Thread(target=bajar, name="bajar-whisper", daemon=True).start()


def elegir_modelo() -> tuple[str, int, str]:
    """(modelo, beam, por qué). Enchufada = el preciso; con batería o con mucha cola = el rápido."""
    w = CFG["whisper"]
    rapido = (str(w["modelo"]), int(w.get("beam") or 1))
    # "modelo_corriente" es el nombre de antes (config.toml viejos): solo cuenta si no hay "modelo_preciso".
    mejor = str(w.get("modelo_preciso") if "modelo_preciso" in w else w.get("modelo_corriente") or "").strip()
    if not mejor or mejor == rapido[0]:
        return (*rapido, "")
    if w.get("siempre"):  # sin excepciones: ni batería, ni cola, ni "todavía no está bajado" (se baja al cargarlo)
        return mejor, int(w.get("beam_preciso") or w.get("beam_corriente") or rapido[1]), "siempre el preciso"
    enchufada = con_corriente()
    if not enchufada:
        return (*rapido, "con batería" if enchufada is False else "")
    if COLA.qsize() >= 4:
        return (*rapido, "hay mucho en cola")
    if not _modelo_descargado(mejor):
        _bajar_en_segundo_plano(mejor)
        return (*rapido, f"bajando {mejor}")
    return mejor, int(w.get("beam_preciso") or w.get("beam_corriente") or rapido[1]), "con corriente"


def leer_audio(ruta: Path):
    """Lee el .wav del teléfono directo a memoria (16 kHz, mono), como lo pide Whisper.

    Así no dependemos de PyAV: faster-whisper 1.2.1 le pasa una opción que PyAV 15+ ya no acepta
    ("metadata_errors"). Si el archivo no es un WAV normal, se lo dejamos a Whisper tal cual.
    """
    import wave
    import numpy as np
    try:
        with wave.open(str(ruta), "rb") as w:
            canales, ancho, tasa = w.getnchannels(), w.getsampwidth(), w.getframerate()
            crudo = w.readframes(w.getnframes())
    except (wave.Error, EOFError):
        return _decodificar(ruta)
    if ancho != 2:
        return _decodificar(ruta)
    audio = np.frombuffer(crudo, dtype="<i2").astype(np.float32) / 32768.0
    if canales > 1:
        audio = audio[: len(audio) // canales * canales].reshape(-1, canales).mean(axis=1)
    if tasa != 16000 and len(audio):
        n = int(round(len(audio) * 16000 / tasa))
        audio = np.interp(np.linspace(0, len(audio) - 1, n), np.arange(len(audio)), audio).astype(np.float32)
    return audio


def _decodificar(ruta: Path):
    """M4A/AAC y otros formatos → 16 kHz mono, usando PyAV directamente (sin la opción que falla)."""
    import av
    import numpy as np
    pedazos = []
    with av.open(str(ruta)) as contenedor:
        flujo = next(s for s in contenedor.streams if s.type == "audio")
        remuestreo = av.AudioResampler(format="s16", layout="mono", rate=16000)
        for cuadro in contenedor.decode(flujo):
            for c in remuestreo.resample(cuadro):
                pedazos.append(c.to_ndarray().reshape(-1))
        for c in remuestreo.resample(None):
            pedazos.append(c.to_ndarray().reshape(-1))
    if not pedazos:
        return np.zeros(0, dtype=np.float32)
    return np.concatenate(pedazos).astype(np.float32) / 32768.0


# Frases que Whisper "escucha" en silencio o ruido (vienen de los subtítulos con que lo entrenaron).
ALUCINACIONES = (
    "subtitulos realizados por la comunidad de amara", "subtitulos por la comunidad de amara",
    "gracias por ver el video", "gracias por ver", "suscribete al canal", "no olvides suscribirte",
    "subtitulado por", "amara.org", "musica de fondo", "gracias por su atencion",
)


def _segmento_valido(s) -> bool:
    texto = re.sub(r"[^a-z0-9. ]", "", _sin_acentos(s.text)).strip()
    if not texto:
        return False
    if getattr(s, "no_speech_prob", 0) > 0.6 and getattr(s, "avg_logprob", 0) < -1.0:
        return False  # Whisper mismo duda que ahí haya voz
    if len(texto) < 60 and any(a in texto for a in ALUCINACIONES):
        return False
    return True


def _hilos(nombre: str) -> int:
    """El preciso usa todos los hilos y el rápido la mitad, para gastar menos batería. Medido en tu Ryzen con 1 min de
    audio: 8 hilos ≈ 95-110 s y 4 hilos ≈ 150 s, así que el preciso se queda con 8. Mientras usas la laptop no se
    cambian los hilos: cuidar_procesador_hilo los aprieta en la mitad de los núcleos (≈ 200 s, pero no te traba)."""
    pedido = int(CFG["whisper"].get("hilos") or 0)
    if pedido > 0:
        return pedido
    total = os.cpu_count() or 4
    return total if nombre != str(CFG["whisper"]["modelo"]) else max(2, total // 2)


_vocab_cache = {"cuando": 0.0, "texto": ""}
_NOMBRE_PROPIO = re.compile(r"(?<![.!?¿¡]\s)(?<!^)\b([A-ZÁÉÍÓÚÑ][a-záéíóúñ]{2,})\b")
_NO_SON_NOMBRES = {"El", "La", "Los", "Las", "Un", "Una", "Eco", "Hoy", "Mañana", "Lunes", "Martes", "Miércoles",
                   "Jueves", "Viernes", "Sábado", "Domingo", "Para", "Con", "Del", "Que", "Pagarle", "Cobrarle"}


def vocabulario() -> str:
    """Palabras que Whisper debe esperar: tu nombre, tus clases y los nombres de personas que Eco ya
    anotó (así escribe "Steven" y no "estiven"). Se arma cada 10 minutos."""
    if time.time() - _vocab_cache["cuando"] < 600:
        return _vocab_cache["texto"]
    palabras: list[str] = ["Eco"]  # para que escriba "Eco, recuérdame…" y no "hecho" o "ego"
    nombre = str(CFG["usuario"].get("nombre") or "").strip()
    if nombre and nombre != "el usuario":
        palabras.append(nombre)
    palabras += [str(p).strip() for p in CFG["whisper"].get("palabras") or [] if str(p).strip()]
    for _id, curso in _cursos_cache[:30]:
        corto = re.split(r"[:(\-–]", curso)[0].strip()
        if 3 <= len(corto) <= 30:
            palabras.append(corto)
    try:
        desde = (ahora() - timedelta(days=90)).isoformat()
        with closing(db()) as con:
            textos = [f["texto"] for f in con.execute(
                "SELECT i.texto FROM items i JOIN capturas c ON c.id=i.captura_id WHERE c.inicio >= ? "
                "ORDER BY i.id DESC LIMIT 400", (desde,))]
        cuenta: dict[str, int] = {}
        for t in textos:
            for n in _NOMBRE_PROPIO.findall(t):
                if n not in _NO_SON_NOMBRES:
                    cuenta[n] = cuenta.get(n, 0) + 1
        palabras += [n for n, _ in sorted(cuenta.items(), key=lambda x: -x[1])[:20]]
    except sqlite3.Error:
        pass
    vistos, final = set(), []
    for p in palabras:
        k = p.lower()
        if k not in vistos:
            vistos.add(k)
            final.append(p)
    _vocab_cache.update(cuando=time.time(), texto=", ".join(final[:40]))
    return _vocab_cache["texto"]


MARCA_TOQUE = "[TOQUE]"
# Marcas que se dejan en las grabaciones largas: "[20:41]" (hora real) y "[silencio de 45 s]".
MARCA_MULTIMEDIA = "[sonaba un video o música]"
RE_MARCAS = re.compile(r"\[(?:\d{1,2}:\d{2}|silencio de [^\]]+|sonaba un video o música)\]")


def _dur_corta(seg: float) -> str:
    seg = int(round(seg))
    if seg < 90:
        return f"{seg} s"
    m, s = divmod(seg, 60)
    return f"{m} min" + (f" {s} s" if s >= 10 and m < 5 else "")


def sin_marcas_largas(texto: str) -> str:
    """La transcripción sin las marcas de hora y silencio (para contar palabras y extraer tareas)."""
    return re.sub(r"\s+", " ", RE_MARCAS.sub(" ", texto or "")).strip()


def tramos_multimedia(meta: dict) -> list[tuple[float, float]]:
    """Tramos (en ms de reloj) en que el teléfono notó que sonaba otra app (YouTube, TikTok, música, un
    juego) por el altavoz. Lo que el micrófono oyó ahí no era tuyo. Se les da 1,5 s de margen por lado
    porque Android avisa un poco tarde. Si en la app apagaste la opción, no hay nada que quitar."""
    if meta.get("filtrar_multimedia") is False:
        return []
    salida: list[tuple[float, float]] = []
    for par in meta.get("multimedia_ms") or []:
        try:
            a, b = float(par[0]), float(par[1])
        except (TypeError, ValueError, IndexError):
            continue
        if b > a:
            salida.append((a - 1500.0, b + 1500.0))
    return salida


def _en_multimedia(ini_s: float, fin_s: float, base_ms: float, tramos: list[tuple[float, float]]) -> bool:
    """¿Este pedazo de la transcripción cae (sobre todo) dentro de un tramo con video o música?"""
    a, b = base_ms + ini_s * 1000.0, base_ms + fin_s * 1000.0
    largo = max(b - a, 1.0)
    dentro = sum(max(0.0, min(b, y) - max(a, x)) for x, y in tramos)
    return dentro / largo >= 0.5


# Muletillas sueltas ("eh", "em", "mmm") y una palabra repetida pegada ("para para", "esa esa"): Whisper por lotes
# las escribe tal cual se oyen. Se quitan para que la transcripción se lea bien; el sentido no cambia.
_RE_MULETILLA = re.compile(r"(?<![\wáéíóúñ])(?:eh+|ehm+|em+|mm+|hmm+)(?![\wáéíóúñ])[,.]?\s*", re.I)
_RE_REPETIDA = re.compile(r"\b(\w{2,})(?:,?\s+\1\b)+", re.I)


def _sin_muletillas(texto: str) -> str:
    t = _RE_MULETILLA.sub("", texto or "")
    t = _RE_REPETIDA.sub(r"\1", t)
    return re.sub(r"\s{2,}", " ", t).strip()


_lotes: dict = {}   # modelo → su versión "por lotes" (BatchedInferencePipeline)
_sin_lotes: set[str] = set()   # modelos con los que los lotes fallaron: van uno por uno


def _transcribir_con(modelo, nombre: str, audio, beam: int, w: dict):
    """Transcribe por lotes (varios pedazos a la vez: en la CPU es mucho más rápido) o uno por uno."""
    comunes = dict(language=w.get("idioma") or None, beam_size=beam, vad_filter=True,
                   condition_on_previous_text=False, hotwords=vocabulario() or None)
    lote = int(w.get("lote") or 0)
    if lote > 1 and nombre not in _sin_lotes and nombre != str(w.get("modelo")):
        try:
            if nombre not in _lotes:
                from faster_whisper import BatchedInferencePipeline
                _lotes[nombre] = BatchedInferencePipeline(model=modelo)
            return _lotes[nombre].transcribe(audio, batch_size=lote, **comunes)
        except Exception as ex:
            _sin_lotes.add(nombre)
            log.warning("Whisper por lotes no funcionó (%s); sigo uno por uno", ex)
    return modelo.transcribe(audio, **comunes)


def transcribir(ruta: Path, toque_s: float | None = None, inicio_ms: int | None = None,
                base_ms: float | None = None, multimedia: list[tuple[float, float]] | None = None,
                stats: dict | None = None) -> str:
    """Texto del audio. Con toque_s (segundo en que tocaste Guardar), deja la marca [TOQUE] ahí:
    a la IA le sirve para saber qué es lo tuyo y qué era ruido de antes.
    Con inicio_ms (grabaciones largas: momento en que empieza esta parte) deja además la hora cada
    cierto tiempo y los silencios largos, para que la crónica pueda decir "hubo un silencio".
    Con base_ms (cuándo empieza este audio) y multimedia (tramos de tramos_multimedia) se descarta lo
    que se dijo mientras sonaba un video o música del teléfono; stats["quitados"] dice cuántos pedazos."""
    w = CFG["whisper"]
    nombre, beam, motivo = elegir_modelo()
    with _whisper_lock, turno_whisper():
        _whisper_uso["t"] = time.time()
        modelo = _modelos.get(nombre)
        if modelo is None:
            from faster_whisper import WhisperModel  # import lento: solo cuando hace falta
            log.info("Cargando Whisper '%s'%s…", nombre, f" ({motivo})" if motivo else "")
            modelo = WhisperModel(nombre, device="cpu", compute_type="int8", cpu_threads=_hilos(nombre))
            _modelos[nombre] = modelo
        ESTADO["whisper_usado"] = nombre
        audio = leer_audio(ruta)
        if not isinstance(audio, str) and len(audio) < 1600:  # menos de 0.1 s: nada que escuchar
            return ""
        _ceder_a_la_ia()
        segmentos, _info = _transcribir_con(modelo, nombre, audio, beam, w)
        partes: list[str] = []
        marcado = toque_s is None or toque_s <= 3
        con_marcas = inicio_ms is not None
        umbral = float(CFG["sesiones"].get("silencio_marca_s") or 0)
        cada = float(CFG["sesiones"].get("marca_hora_s") or 0)
        ultimo_fin, ultima_hora = 0.0, None
        quitados, en_video = 0, False
        for seg in segmentos:
            _ceder_a_la_ia()   # si la IA está respondiendo algo, el siguiente pedazo espera
            if not _segmento_valido(seg):
                continue
            if multimedia and base_ms is not None and _en_multimedia(seg.start, seg.end, base_ms, multimedia):
                quitados += 1
                if con_marcas:
                    if not en_video:
                        partes.append(MARCA_MULTIMEDIA)  # una sola marca por tramo seguido
                    ultimo_fin = seg.end  # no fue silencio: sonaba un video
                en_video = True
                continue
            en_video = False
            if con_marcas:
                if umbral and seg.start - ultimo_fin >= umbral:
                    partes.append(f"[silencio de {_dur_corta(seg.start - ultimo_fin)}]")
                if cada and (ultima_hora is None or seg.start - ultima_hora >= cada):
                    partes.append(f"[{datetime.fromtimestamp(inicio_ms / 1000 + seg.start, TZ):%H:%M}]")
                    ultima_hora = seg.start
                ultimo_fin = seg.end
            if not marcado and seg.end > toque_s:  # el primer pedazo que llega hasta el toque o después
                partes.append(MARCA_TOQUE)
                marcado = True
            texto_seg = _sin_muletillas(seg.text)
            if texto_seg:
                partes.append(texto_seg)
        if not marcado and partes:
            partes.append(MARCA_TOQUE)  # tocaste al final: todo lo dicho fue antes
        if con_marcas and umbral:  # lo que queda callado hasta el final de esta parte
            total = float(getattr(_info, "duration", 0) or 0)
            if total - ultimo_fin >= umbral:
                partes.append(f"[silencio de {_dur_corta(total - ultimo_fin)}]")
        _whisper_uso["t"] = time.time()
        if stats is not None:
            stats["quitados"] = quitados
        return " ".join(partes).strip()


@contextmanager
def turno_whisper():
    """Si en la laptop corre más de un Eco (tu perfil y el de tu abuelo), transcriben por turnos:
    dos a la vez usarían el procesador a medias y tardarían el doble cada uno."""
    try:
        (BASE / "datos").mkdir(parents=True, exist_ok=True)
        f = open(BASE / "datos" / "whisper.turno", "a+b")
    except OSError:
        yield
        return
    tomado, avisado = False, False
    try:
        while not tomado:
            try:
                if os.name == "nt":
                    import msvcrt
                    f.seek(0)
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                tomado = True
            except OSError:
                if not avisado:
                    log.info("Espero turno: otro Eco de esta laptop está transcribiendo")
                    avisado = True
                time.sleep(1)
        yield
    finally:
        if tomado:
            try:
                if os.name == "nt":
                    import msvcrt
                    f.seek(0)
                    msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(f.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
        f.close()


def liberar_whisper_hilo() -> None:
    """Con [whisper] liberar_min, el modelo sale de la memoria si nadie lo usa en ese tiempo
    (se vuelve a cargar solo con el siguiente audio, en unos segundos)."""
    while True:
        time.sleep(60)
        minutos = float(CFG["whisper"].get("liberar_min") or 0)
        if minutos <= 0 or not _modelos or time.time() - _whisper_uso["t"] < minutos * 60:
            continue
        with _whisper_lock:
            if _modelos and time.time() - _whisper_uso["t"] >= minutos * 60:
                _modelos.clear()
                _lotes.clear()
                import gc
                gc.collect()
                log.info("Saqué Whisper de la memoria (sin usarlo en %g min)", minutos)


def sin_marcas(texto: str) -> str:
    return re.sub(r"\s*\[TOQUE\]\s*", " ", texto or "").strip()


# ── Órdenes de voz: "Eco, recuérdame…", "Eco, anota…", "Eco, haz…" ──
# El teléfono las detecta con un modelo chiquito; aquí Whisper (mucho más preciso) confirma que de
# verdad dijiste "Eco" y saca exactamente lo que pediste.
_VERBOS_ORDEN = (
    r"recuerdame|recordame|acuerdame|acordame|acordate|acuerdate|recuerda|anota(me)?|anote|apunta(me)?|"
    r"guarda(me)?|guarde|haz(me)?|hace(me)?|haga|pon(me)?|pone(me)?|avisa(me)?|agenda(me)?|escribe(me)?|"
    r"escribi|toma nota|tome nota|no me dejes olvidar|no dejes que (se me olvide|olvide)|que no se me olvide|"
    r"dile|manda(me)?|busca(me)?"
)
# "hecho", "ego" y "echo" son lo que Whisper a veces escribe cuando dices "Eco": solo valen
# si después viene una orden ("hecho, recuérdame…"), para no confundirlas con su uso normal.
_ORDEN_FUERTE = re.compile(r"\b(eco|ecco|eko|echo|ego|hecho|heco)\b[\s,.:;!¡¿?-]*(" + _VERBOS_ORDEN + r")\b")
_ORDEN_SUAVE = re.compile(r"\b(eco|ecco|eko)\b[\s,.:;!¡¿?-]*")


def _plano(texto: str) -> tuple[str, list[int]]:
    """Texto sin tildes ni mayúsculas, y para cada letra su posición en el original."""
    plano, mapa = [], []
    for i, c in enumerate(texto):
        for d in unicodedata.normalize("NFKD", c.lower()):
            if not unicodedata.combining(d):
                plano.append(d)
                mapa.append(i)
    return "".join(plano), mapa


def buscar_orden(marcado: str) -> str | None:
    """Lo que le pediste a Eco, con tus palabras. Busca "Eco + orden" lo más cerca de donde el
    teléfono te escuchó ([TOQUE]); devuelve el texto desde la orden hasta el final, o None si en el
    audio no aparece "Eco" (el teléfono se activó por error)."""
    plano, mapa = _plano(marcado or "")
    marca = plano.find(MARCA_TOQUE.lower())
    marca = len(plano) if marca < 0 else marca
    candidatos = list(_ORDEN_FUERTE.finditer(plano)) or list(_ORDEN_SUAVE.finditer(plano))
    if not candidatos:
        return None
    m = min(candidatos, key=lambda x: abs(x.start() - marca))
    inicio = m.start(2) if m.lastindex and m.lastindex >= 2 and m.group(2) else m.end()
    orden = sin_marcas(marcado[mapa[inicio]:] if inicio < len(mapa) else "")
    orden = orden.strip(" ,.;:-")
    palabras = orden.split()
    if len(palabras) > 60:  # siguió hablando de otra cosa: lo de la orden va al principio
        orden = " ".join(palabras[:60]) + "…"
    return (orden[:1].upper() + orden[1:]) if orden else None


def _orden_como_tarea(orden: str) -> str:
    t = re.sub(r"^(recu[eé]rdame|record[aá]me|acu[eé]rdame|acord[aá]me|acord[aá]te|acu[eé]rdate|recuerda|"
               r"an[oó]ta(me)?|ap[uú]nta(me)?|gu[aá]rda(me)?|toma nota|tome nota|que no se me olvide|"
               r"no me dejes olvidar)\b[\s,:]*(de |que )?", "", orden.strip(), flags=re.I)
    t = t.strip(" ,.;:") or orden.strip()
    return (t[:1].upper() + t[1:])[:300]


def estado_whisper() -> str:
    nombre, _beam, motivo = elegir_modelo()
    return nombre + (f" · {motivo}" if motivo else "")


# ════════════════════════════ IA: qué es importante ════════════════════════════

FORMA_JSON = """{
  "titulo": "máximo 8 palabras",
  "resumen": "1 o 2 oraciones",
  "tareas": [{"texto": "verbo en infinitivo + qué", "fecha": "AAAA-MM-DD o null", "hora": "HH:MM o null"}],
  "datos": ["dato concreto que podría olvidar"],
  "ideas": ["idea o plan que expresó"],
  "importancia": 3
}"""


def _prompt_sistema() -> str:
    nombre = CFG["usuario"]["nombre"]
    return f"""Eres Eco, el asistente de memoria personal de {nombre}.
Recibes un fragmento que {nombre} decidió guardar porque algo le pareció importante. Si viene de audio,
es una transcripción automática: puede tener errores y no indica quién habla.

Extrae SOLO lo que le sirve a {nombre}:
- tareas: lo que {nombre} tiene que hacer o prometió hacer. Resuelve "mañana", "el viernes", "en dos semanas"
  usando la fecha del fragmento. Si solo hay hora, usa ese mismo día (o el siguiente si la hora ya pasó).
- datos: información concreta que podría olvidar (fechas de entrega o examen, montos, direcciones,
  instrucciones, nombres de cosas).
- ideas: ideas o planes que {nombre} expresó.

Reglas:
- Todo lo que {nombre} tenga que hacer (comprar, mandar, llevar, estudiar, pagar, llamar…) es una TAREA,
  aunque lo diga como "acordarme de…". Cada cosa va en UNA sola lista: no la repitas en datos ni en ideas.
- Las deudas y préstamos de {nombre} SON TAREAS, con el monto y el nombre: "le debo 10 dólares a Steven"
  → "Pagarle $10 a Steven"; "Ana me debe 5" → "Cobrarle $5 a Ana"; "le presté mi cargador a Luis"
  → "Pedirle a Luis que devuelva el cargador".
- Si dice una fecha, ponla siempre en la tarea (va a su calendario). Si solo dice el mes o el año
  ("en diciembre", "en 2030"), deja fecha vacía y escríbelo en el texto: "Comprar una PS5 (en 2030)".
- Horas en formato 24 h. Si no dicen "de la mañana" o "de la madrugada", "a las 1" hasta "a las 6"
  son de la tarde: "a las 3" = 15:00. "a las 8" sin más = 08:00.
- titulo: concreto, de qué trata ("Entrega del proyecto de física"). Nunca genérico como "Tareas" o "Recuerdos".
- No inventes nada. Si no hay nada útil, deja las listas vacías y dilo en el resumen.
- De otras personas anota solo lo necesario para la tarea o el dato ("Mandarle el archivo a Carlos").
  No anotes detalles íntimos, de salud o de la vida privada de terceros (lo que {nombre} debe o le
  deben sí se anota, como tarea).
- Nunca anotes contraseñas, códigos de verificación ni números de tarjeta.
- Si se oye algo que reproduce un aparato (un video de redes, anuncios, música, locutores de TV o radio,
  personajes de una serie o película), no es de {nombre}: no lo conviertas en tareas, datos ni ideas.
  Si todo el fragmento es así, deja las listas vacías y titúlalo «Audio de un video o música».
- No mezcles: si se oyen varias conversaciones o temas, cada tarea y cada dato sale de UNO solo.
- La transcripción automática se equivoca a veces. Corrige un error solo si el contexto lo deja claro
  (una marca, una materia, un nombre que ya aparece bien escrito); si no, no adivines.
- Español claro y corto. Tareas en infinitivo ("Enviar el informe al profe").
- importancia: 1 (trivial) a 5 (no se puede olvidar).

Ejemplo (fragmento del viernes 9 de octubre de 2026):
"El lunes a las 2 es la reunión de robótica, acordate de llevar el cargador. El aula nueva es la 12.
 La contraseña del wifi del lab es Robot2026. Y se me ocurrió hacer un brazo con servos para el robot."
Respuesta:
{{"titulo": "Reunión de robótica del lunes", "resumen": "Reunión de robótica el lunes por la tarde en el aula 12; hay que llevar el cargador.",
 "tareas": [{{"texto": "Ir a la reunión de robótica", "fecha": "2026-10-12", "hora": "14:00"}},
            {{"texto": "Llevar el cargador a la reunión", "fecha": "2026-10-12", "hora": "14:00"}}],
 "datos": ["La reunión de robótica es en el aula 12"],
 "ideas": ["Hacer un brazo con servos para el robot"], "importancia": 4}}
(La contraseña no se anota.)

Responde únicamente con un objeto JSON válido con esta forma:
{FORMA_JSON}"""


def _prompt_usuario(texto: str, cuando: datetime, lugar: str | None, origen: str,
                    contexto: str | None = None) -> str:
    nombre = CFG["usuario"]["nombre"]
    tipo = {
        "texto": "Nota escrita por él mismo",
        "voz": "Nota de voz que grabó él mismo para acordarse (transcripción automática)",
        "foto": "Lo que se lee en la foto",
        "anuncio": "Anuncio del profesor",
    }.get(origen, "Transcripción del audio")
    partes = [
        f"Fecha y hora del fragmento: {fecha_larga(cuando.date())}, {cuando:%H:%M} ({CFG['notas']['zona_horaria']}).",
        f"Hoy es {fecha_larga(ahora().date())}.",
    ]
    if origen == "clase":
        partes.append(
            f"Esto es parte de una CLASE VIRTUAL que recibió {nombre} (hablan el profesor y los compañeros, "
            f"{nombre} casi no habla). Tareas = lo que dejaron de tarea, lo que hay que entregar, estudiar o "
            "preparar, con su fecha si la dicen. Datos = temas de examen, fechas, instrucciones, criterios de "
            "calificación y conceptos clave explicados. No pongas como tarea lo que hizo el profesor en clase.")
    elif origen == "reunion":
        partes.append(
            f"Esto es parte de una conversación o reunión larga en la que participó {nombre}. "
            f"Anota los acuerdos, los compromisos de {nombre} y los datos que le sirvan.")
    elif origen == "foto":
        partes.append(
            f"{nombre} le tomó una FOTO a algo para no olvidarlo: una pizarra, un cuaderno, una hoja de "
            "tareas, un horario o una captura de pantalla. Abajo está lo que se lee en ella. Tareas = lo que hay "
            "que entregar, estudiar, llevar o hacer, con su fecha si aparece (resuelve 'viernes', '23/10', etc.). "
            "Datos = fechas de examen, temas, aulas, instrucciones y criterios. Si la foto no tiene nada útil, "
            "dilo en el resumen.")
    elif origen == "voz":
        partes.append(f"{nombre} se lo dictó a sí mismo: casi todo lo que dice es algo que quiere recordar o hacer.")
    elif origen == "anuncio":
        partes.append(
            f"Es un ANUNCIO que un profesor publicó en Google Classroom para toda la clase de {nombre}. "
            f"Tareas = lo que {nombre} tiene que entregar, estudiar, llevar o hacer, con su fecha (resuelve 'el "
            "viernes', 'mañana', '23/10' con la fecha del anuncio). Datos = fechas de exámenes, cambios de horario o "
            "aula, temas e instrucciones. Ignora saludos y frases de cortesía. El título debe decir de qué trata "
            "(por ejemplo 'Examen de química el jueves').")
    if MARCA_TOQUE in texto:
        partes.append(
            f"El teléfono de {nombre} siempre guarda lo último que escuchó; {nombre} tocó «Guardar» donde dice "
            f"{MARCA_TOQUE}. Lo importante casi siempre está justo antes o justo después de {MARCA_TOQUE} (lo que "
            f"{nombre} dijo o escuchó en ese momento). Lo de mucho antes puede ser ruido de fondo, la tele u otra "
            "conversación: úsalo solo si tiene que ver con lo de ese momento.")
    if contexto:
        partes.append(contexto)
    if lugar:
        partes.append(f"Lugar: {lugar}.")
    partes.append(f'{tipo}:\n"""\n{texto}\n"""')
    return "\n".join(partes)


def contexto_orden(orden: str) -> str:
    nombre = CFG["usuario"]["nombre"]
    return (
        f"ORDEN DIRECTA: donde dice [ORDEN], {nombre} le habló a Eco y le pidió: «{orden}». Eso es lo principal "
        f"de este momento: anótalo exactamente como lo pidió. «Recuérdame…», «haz…», «avísame…», «pon…» = una "
        "TAREA (con la fecha y la hora que diga; si dice «mañana» o «a las 5», resuélvelas). «Anota…» o «guarda…» "
        "= una TAREA si es algo por hacer, o un DATO si es información. El título es sobre lo que pidió. Lo de "
        f"antes de [ORDEN] es lo que el teléfono ya estaba escuchando: úsalo para completar la orden (por ejemplo, "
        "«recuérdame eso» = lo que se acababa de decir) y anota además lo importante que haya ahí.")


def _json_de(texto: str) -> dict:
    m = re.search(r"\{.*\}", texto or "", re.S)
    if not m:
        raise ValueError("la IA no devolvió JSON")
    return json.loads(m.group(0))


def _fecha_valida(valor) -> str | None:
    try:
        return date.fromisoformat(str(valor).strip()[:10]).isoformat()
    except (TypeError, ValueError):
        return None


def _hora_valida(valor) -> str | None:
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", str(valor or "").strip())
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        return None
    return f"{int(m.group(1)):02d}:{m.group(2)}"


def normalizar(d: dict) -> dict:
    def lista(x) -> list[str]:
        if not isinstance(x, list):
            return []
        return [str(s).strip()[:300] for s in x if str(s).strip()][:12]

    tareas = []
    for t in d.get("tareas") or []:
        if isinstance(t, str):
            t = {"texto": t}
        if not isinstance(t, dict):
            continue
        texto = str(t.get("texto") or "").strip()
        if texto:
            tareas.append({"texto": texto[:300], "fecha": _fecha_valida(t.get("fecha")),
                           "hora": _hora_valida(t.get("hora"))})
    try:
        importancia = max(1, min(5, int(d.get("importancia") or 3)))
    except (TypeError, ValueError):
        importancia = 3
    return {
        "titulo": (str(d.get("titulo") or "").strip() or "Momento guardado")[:80],
        "resumen": str(d.get("resumen") or "").strip()[:700],
        "tareas": tareas[:12],
        "datos": lista(d.get("datos")),
        "ideas": lista(d.get("ideas")),
        "importancia": importancia,
    }


def _llamar_claude(sistema: str, usuario: str, json_mode: bool = True, max_tokens: int | None = None) -> str:
    try:
        import anthropic
    except ImportError as e:
        raise RuntimeError("falta instalar la librería anthropic (pip install anthropic)") from e
    ia = CFG["ia"]
    cliente = anthropic.Anthropic(api_key=ia.get("claude_api_key") or None)
    msg = cliente.messages.create(
        model=ia["claude_modelo"], max_tokens=max_tokens or 2000, temperature=0.2,
        system=sistema, messages=[{"role": "user", "content": usuario}],
    )
    return "".join(getattr(b, "text", "") for b in msg.content)


# ── Gemini (Google, en internet) ──
# Responde en segundos, pero la capa gratis tiene límite de pedidos por minuto y por día. Eco espacia los
# pedidos, y si se acaba el cupo o no hay internet sigue con la IA de la laptop (Ollama): no se pierde nada.
_gemini = {"ultimo": 0.0, "pausa_hasta": 0.0}
_gemini_lock = threading.Lock()


def _gemini_clave() -> str:
    return str(CFG["ia"].get("gemini_api_key") or os.environ.get("GEMINI_API_KEY") or "").strip()


def _pedir_gemini(sistema: str, usuario: str, json_mode: bool, max_tokens: int | None) -> str:
    ia = CFG["ia"]
    clave = _gemini_clave()
    if not clave:
        raise RuntimeError("falta gemini_api_key en config.toml (README, «Elige la IA»)")
    modelo = str(ia.get("gemini_modelo") or "gemini-3.5-flash-lite").strip()
    config = {"temperature": 0.2, "maxOutputTokens": max_tokens or 2000}
    if json_mode:
        config["responseMimeType"] = "application/json"
    pedido = {"systemInstruction": {"parts": [{"text": sistema}]},
              "contents": [{"role": "user", "parts": [{"text": usuario}]}],
              "generationConfig": config}
    with _gemini_lock:  # no más de gemini_por_minuto pedidos por minuto
        espera = _gemini["ultimo"] + 60 / max(1, int(ia.get("gemini_por_minuto") or 10)) - time.time()
        if espera > 0:
            time.sleep(espera)
        _gemini["ultimo"] = time.time()
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{urllib.parse.quote(modelo)}:generateContent"
    req = urllib.request.Request(url, data=json.dumps(pedido).encode(),
                                 headers={"Content-Type": "application/json", "x-goog-api-key": clave})
    with urllib.request.urlopen(req, timeout=120) as r:
        d = json.load(r)
    partes = ((d.get("candidates") or [{}])[0].get("content") or {}).get("parts") or []
    texto = "".join(p.get("text", "") for p in partes if not p.get("thought"))
    if not texto.strip():
        raise RuntimeError("Gemini respondió vacío")
    return texto


def _llamar_gemini(sistema: str, usuario: str, json_mode: bool = True, max_tokens: int | None = None,
                   respaldo: bool | None = None) -> str:
    if respaldo is None:
        respaldo = CFG["ia"].get("gemini_respaldo", True)
    try:
        if time.time() < _gemini["pausa_hasta"]:
            raise RuntimeError("se acabó el cupo gratis de Gemini por ahora")
        for intento in range(2):
            try:
                return _pedir_gemini(sistema, usuario, json_mode, max_tokens)
            except urllib.error.HTTPError as ex:
                detalle = ex.read().decode("utf-8", "replace")
                if ex.code != 429:
                    m = re.search(r'"message":\s*"([^"]+)', detalle)
                    raise RuntimeError(f"Gemini respondió {ex.code}: {m.group(1) if m else detalle[:200]}") from None
                m = re.search(r'"retryDelay":\s*"(\d+)', detalle)
                espera = int(m.group(1)) if m else 60
                if intento or "PerDay" in detalle or espera > 90:
                    # El cupo del día se renueva a medianoche de California; probamos otra vez en una hora.
                    _gemini["pausa_hasta"] = time.time() + 3600
                    raise RuntimeError("se acabó el cupo gratis de Gemini por ahora") from None
                time.sleep(espera + 1)   # límite por minuto: espera lo que pide Google y otra vez
        raise RuntimeError("Gemini no respondió")
    except Exception as ex:
        if not respaldo:
            raise
        log.warning("Gemini: %s. Sigo con la IA de la laptop.", ex)
        return _llamar_ollama(sistema, usuario, json_mode, max_tokens)


def _gemini_para_preguntas() -> bool:
    """¿Las preguntas a una reunión las responde Gemini? (con proveedor gemini, o con gemini_preguntas)."""
    ia = CFG["ia"]
    quiere = str(ia.get("proveedor")).lower() == "gemini" or bool(ia.get("gemini_preguntas"))
    return quiere and bool(_gemini_clave()) and time.time() >= _gemini["pausa_hasta"]


_modelos_ollama = {"cuando": 0.0, "lista": None}


def modelos_ollama(forzar: bool = False) -> list[str] | None:
    """Lo que tienes instalado en Ollama (se revisa como mucho cada 2 minutos)."""
    if forzar or time.time() - _modelos_ollama["cuando"] > 120:
        _modelos_ollama.update(cuando=time.time(), lista=_ollama_modelos())
    return _modelos_ollama["lista"]


def modelo_chat() -> str:
    """El modelo que entiende tus momentos: el mejor si ya lo instalaste; si no, el de siempre."""
    ia = CFG["ia"]
    mejor = str(ia.get("ollama_mejor") or "").strip()
    if mejor and ia.get("ollama_siempre"):
        return mejor  # sin reserva: si falta, _llamar_ollama lo baja
    if mejor:
        instalados = modelos_ollama()
        if instalados and _tiene(instalados, mejor):
            return mejor
    return str(ia["ollama_modelo"])


# Modelos que "piensan" antes de responder: en tu CPU eso tarda minutos y no hace falta para anotar.
_PIENSAN = ("qwen3", "deepseek-r1", "gpt-oss", "gemma4", "magistral", "phi4-reasoning")


_ollama_asegurado: set[str] = set()


def _asegurar_ollama(modelo: str) -> None:
    """Con ollama_siempre: si el modelo no está instalado, se baja ahora (una sola vez, puede tardar mucho)."""
    if modelo in _ollama_asegurado:
        return
    instalados = modelos_ollama(forzar=True)
    if instalados is not None and any(m == modelo or m == f"{modelo}:latest" for m in instalados):
        _ollama_asegurado.add(modelo)
        return
    log.info("Bajando el modelo %s con Ollama (puede tardar bastante; no lo cierres)…", modelo)
    req = urllib.request.Request(CFG["ia"]["ollama_url"].rstrip("/") + "/api/pull",
                                 data=json.dumps({"model": modelo, "stream": False}).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=4 * 3600) as r:
        r.read()
    _modelos_ollama["cuando"] = 0.0
    _ollama_asegurado.add(modelo)
    log.info("Modelo %s listo", modelo)


def _llamar_ollama(sistema: str, usuario: str, json_mode: bool = True, max_tokens: int | None = None) -> str:
    ia = CFG["ia"]
    modelo = modelo_chat()
    if ia.get("ollama_siempre"):
        _asegurar_ollama(modelo)
    pedido = {
        "model": modelo, "stream": False, "keep_alive": "15m",
        # num_ctx: Ollama trae 2048-4096 de fábrica y recorta en silencio lo que no cabe.
        "options": {"temperature": 0.2, "num_ctx": int(ia.get("ollama_contexto") or 8192)},
        "messages": [{"role": "system", "content": sistema}, {"role": "user", "content": usuario}],
    }
    if json_mode:
        pedido["format"] = "json"
    if max_tokens:
        pedido["options"]["num_predict"] = max_tokens
    if modelo.lower().startswith(_PIENSAN):
        pedido["think"] = False
    url = ia["ollama_url"].rstrip("/") + "/api/chat"

    def pedir(datos: dict) -> str:
        req = urllib.request.Request(url, data=json.dumps(datos).encode(), headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=int(ia.get("ollama_espera_s") or 900)) as r:
            return json.load(r)["message"]["content"]

    try:
        respuesta = pedir(pedido)
    except urllib.error.HTTPError as ex:
        if ex.code != 400 or "think" not in pedido:
            raise
        pedido.pop("think")  # un Ollama viejo que no conoce "think"
        respuesta = pedir(pedido)
    # Por si el modelo igual escribió su razonamiento en la respuesta.
    return re.sub(r"<think>.*?</think>", "", respuesta or "", flags=re.S).strip()


# La IA local y Whisper compiten por lo mismo (los 4 núcleos y la memoria, que en esta laptop es de un solo canal):
# juntos, cada uno va a menos de la mitad. Por eso, mientras la IA responde algo, Whisper hace una pausa entre un
# pedazo y otro, y sigue apenas la IA termina. Lo que esperas tú (una pregunta, el chat) sale mucho antes.
_ia_ocupada = {"n": 0}
_ia_cond = threading.Condition()
IA_PAUSA_MAX_S = 600   # una pausa nunca dura más que esto (si la IA se colgara, Whisper sigue igual)


@contextmanager
def _ia_en_curso():
    with _ia_cond:
        _ia_ocupada["n"] += 1
    try:
        yield
    finally:
        with _ia_cond:
            _ia_ocupada["n"] -= 1
            _ia_cond.notify_all()


def _ceder_a_la_ia() -> None:
    """Whisper llama a esto entre pedazos: si la IA local está respondiendo, espera a que termine."""
    if str(CFG["ia"].get("proveedor", "claude")).lower() != "ollama":
        return   # con Claude la IA corre en internet: no le quita nada a la laptop
    with _ia_cond:
        _ia_cond.wait_for(lambda: _ia_ocupada["n"] == 0, timeout=IA_PAUSA_MAX_S)


def llamar_ia(sistema: str, usuario: str, json_mode: bool = True, max_tokens: int | None = None) -> str:
    proveedor = str(CFG["ia"].get("proveedor", "claude")).lower()
    llamar = {"ollama": _llamar_ollama, "gemini": _llamar_gemini}.get(proveedor, _llamar_claude)
    with _ia_en_curso():
        return llamar(sistema, usuario, json_mode, max_tokens)


def extraer(texto: str, cuando: datetime, lugar: str | None, origen: str = "audio",
            contexto: str | None = None) -> dict:
    respuesta = llamar_ia(_prompt_sistema(), _prompt_usuario(texto, cuando, lugar, origen, contexto))
    return pulir(normalizar(_json_de(respuesta)), texto)


# Red de seguridad para modelos chicos (como los de Ollama), que a veces se equivocan
# en lo mismo: horas de madrugada, tareas metidas en "datos" y cosas repetidas.

VERBOS_DE_TAREA = (
    "comprar", "mandar", "enviar", "entregar", "llevar", "traer", "pagar", "llamar", "estudiar",
    "terminar", "imprimir", "revisar", "subir", "preguntar", "avisar", "recoger", "ir ", "escribir",
    "responder", "contestar", "preparar", "practicar", "buscar", "sacar", "agendar", "reservar",
    "devolver", "cobrar", "confirmar", "hacer la", "hacer el", "hacer las", "hacer los",
)
_RECORDAR = re.compile(r"^(recordar|acordarme|acordarse|acuerdate|no olvidar|no olvides|no te olvides)"
                       r"\s+(de\s+|que\s+)?")


def _sin_acentos(t: str) -> str:
    t = unicodedata.normalize("NFKD", t.lower())
    return "".join(c for c in t if not unicodedata.combining(c))


def _clave(t: str) -> str:
    t = _RECORDAR.sub("", _sin_acentos(t).strip())
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", "", t)).strip()


def _quitar_recordar(t: str) -> str:
    m = _RECORDAR.match(_sin_acentos(t).strip())
    t = t.strip()[m.end():] if m else t.strip()
    return t[:1].upper() + t[1:]


# Deudas, préstamos y compras son algo por hacer aunque el modelo los ponga en "datos"
# ("Deudas con Steven (10 dólares)" tiene que quedar pendiente hasta que lo pagues).
_PARECE_TAREA = re.compile(
    r"\b(le debo|debo|me debe|me deben|deuda|deudas|prestamo|le preste|prestarle|devolverle|pagarle|cobrarle)\b"
    r"|^(la |el |una |un )?(compra|pago|devolucion|entrega) de\b")


def parece_tarea(texto: str) -> bool:
    t = _sin_acentos(texto).strip()
    return _clave(texto).startswith(VERBOS_DE_TAREA) or bool(_RECORDAR.match(t)) or bool(_PARECE_TAREA.search(t))


def pulir(info: dict, texto: str) -> dict:
    base = _sin_acentos(texto)
    madrugada = re.search(r"madrugada|(de|en|por) la manana|\ba\.?\s?m\b", base)
    for t in info["tareas"]:
        if t["hora"] and not madrugada:
            h, m = map(int, t["hora"].split(":"))
            if 1 <= h <= 6:  # "a las 3" casi nunca es de madrugada
                t["hora"] = f"{h + 12:02d}:{m:02d}"

    datos = []
    for d in info["datos"]:
        if parece_tarea(d):
            info["tareas"].append({"texto": _quitar_recordar(d), "fecha": None, "hora": None})
        else:
            datos.append(d)
    info["datos"] = datos
    ideas = []
    for i in info["ideas"]:
        if _RECORDAR.match(_sin_acentos(i)) or _PARECE_TAREA.search(_sin_acentos(i)):
            info["tareas"].append({"texto": _quitar_recordar(i), "fecha": None, "hora": None})
        else:
            ideas.append(i)
    info["ideas"] = ideas

    vistos: set[str] = set()
    for lista in ("tareas", "datos", "ideas"):
        filtrada = []
        for x in info[lista]:
            k = _clave(x["texto"] if lista == "tareas" else x)
            if k and k not in vistos:
                vistos.add(k)
                filtrada.append(x)
        info[lista] = filtrada
    return info


# ════════════════════════════ Guardar ════════════════════════════

def calcular_recordatorio(fecha: str | None, hora: str | None, referencia: datetime) -> tuple[str | None, str | None, int | None]:
    """Devuelve (fecha, hora, timestamp_del_aviso). Sin fecha no hay aviso, solo queda pendiente."""
    if hora and not fecha:
        h, m = map(int, hora.split(":"))
        dia = referencia.date()
        if (h, m) <= (referencia.hour, referencia.minute):
            dia += timedelta(days=1)
        fecha = dia.isoformat()
    if not fecha:
        return None, None, None
    d = date.fromisoformat(fecha)
    if hora:
        h, m = map(int, hora.split(":"))
        evento = datetime(d.year, d.month, d.day, h, m, tzinfo=TZ)
        aviso = evento - timedelta(minutes=int(CFG["notas"].get("aviso_antes_min", 60)))
        limite = evento
    else:
        h, m = _hhmm(CFG["notas"].get("hora_recordatorio"), (8, 0))
        aviso = datetime(d.year, d.month, d.day, h, m, tzinfo=TZ)
        limite = datetime(d.year, d.month, d.day, 23, 59, tzinfo=TZ)
    actual = ahora()
    if limite <= actual:
        return fecha, hora, None  # ya pasó: queda anotado, sin aviso
    if aviso <= actual:
        aviso = actual + timedelta(minutes=1)
    return fecha, hora, int(aviso.timestamp())


def guardar_captura(*, archivo: str | None, origen: str, inicio: datetime, dur: float | None,
                    lat: float | None, lon: float | None, lugar: str | None, info: dict,
                    transcripcion: str | None, ia_ok: bool, adjunto: str | None = None,
                    cronica: str | None = None) -> int:
    with closing(db()) as con, con:
        cur = con.execute(
            "INSERT INTO capturas(archivo, origen, inicio, duracion, lat, lon, lugar, titulo, resumen, "
            "transcripcion, importancia, ia_ok, procesado, adjunto, cronica) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (archivo, origen, inicio.isoformat(timespec="seconds"), dur, lat, lon, lugar, info["titulo"],
             info["resumen"], transcripcion, info["importancia"], int(ia_ok), ahora().isoformat(timespec="seconds"),
             adjunto, cronica),
        )
        cid = cur.lastrowid
        for t in info["tareas"]:
            fecha, hora, ts = calcular_recordatorio(t["fecha"], t["hora"], inicio)
            con.execute("INSERT INTO items(captura_id, tipo, texto, fecha, hora, recordar_ts) VALUES(?,?,?,?,?,?)",
                        (cid, "tarea", t["texto"], fecha, hora, ts))
        for tipo in ("datos", "ideas"):
            for texto in info[tipo]:
                con.execute("INSERT INTO items(captura_id, tipo, texto) VALUES(?,?,?)",
                            (cid, "dato" if tipo == "datos" else "idea", texto))
    indexar(cid)
    return cid


def items_de(con: sqlite3.Connection, cid: int) -> list[sqlite3.Row]:
    return con.execute("SELECT * FROM items WHERE captura_id=? ORDER BY id", (cid,)).fetchall()


# ════════════════════════════ Notas Markdown (Obsidian) ════════════════════════════

def _cuando_tarea(it) -> str:
    if not it["fecha"]:
        return ""
    s = fecha_corta(date.fromisoformat(it["fecha"]))
    return f"{s}, {it['hora']}" if it["hora"] else s


def render_dia(d: date) -> Path:
    with closing(db()) as con:
        capturas = con.execute("SELECT * FROM capturas WHERE substr(inicio,1,10)=? ORDER BY inicio",
                               (d.isoformat(),)).fetchall()
        lineas = [
            "---", f"fecha: {d.isoformat()}", "tipo: eco-diario", "---", "",
            f"# {fecha_larga(d).capitalize()}", "",
            "> Generado por Eco. Este archivo se reescribe solo: tus propias notas ponlas en otro archivo.", "",
        ]
        if not capturas:
            lineas.append("_Hoy no guardaste momentos._")
        for c in capturas:
            ini = datetime.fromisoformat(c["inicio"])
            meta = [f"{ini:%H:%M}"]
            if c["lugar"]:
                meta.append(f"📍 {c['lugar']}")
            elif c["lat"] is not None:
                meta.append(f"[📍 mapa](https://maps.google.com/?q={c['lat']:.5f},{c['lon']:.5f})")
            if c["duracion"]:
                meta.append(duracion(c["duracion"]))
            if c["origen"] in ETIQUETA_ORIGEN:
                meta.append(ETIQUETA_ORIGEN[c["origen"]].lower())
            meta.append("●" * (c["importancia"] or 3) + "○" * (5 - (c["importancia"] or 3)))
            lineas += [f"## {c['titulo']}", " · ".join(meta), ""]
            if c["adjunto"]:
                lineas += [f"![[{c['adjunto']}|420]]", ""]
            if c["resumen"]:
                lineas += [c["resumen"], ""]
            its = items_de(con, c["id"])
            tareas = [i for i in its if i["tipo"] == "tarea"]
            if tareas:
                lineas.append("**Por hacer**")
                for t in tareas:
                    cuando = _cuando_tarea(t)
                    lineas.append(f"- [{'x' if t['hecho'] else ' '}] {t['texto']}"
                                  + (f" — 📅 {cuando}" if cuando else "") + f" `#{t['id']}`")
                lineas.append("")
            for tipo, titulo in (("dato", "**Para no olvidar**"), ("idea", "**Ideas**")):
                grupo = [i for i in its if i["tipo"] == tipo]
                if grupo:
                    lineas.append(titulo)
                    lineas += [f"- {i['texto']}" for i in grupo]
                    lineas.append("")
            if (c["transcripcion"] or c["cronica"]) and c["origen"] in TIPOS_SESION:
                enlace = archivo_transcripcion(c).relative_to(NOTAS).as_posix().removesuffix(".md")
                lineas += [f"📖 {'Crónica y transcripción' if c['cronica'] else 'Transcripción'} completa: [[{enlace}]]", ""]
            elif c["transcripcion"]:
                resumen = "Lo que se lee en la foto" if c["origen"] == "foto" else "Transcripción"
                lineas += [f"<details><summary>{resumen}</summary>", "", c["transcripcion"], "", "</details>", ""]
    ruta = NOTAS / f"{d.isoformat()}.md"
    ruta.write_text("\n".join(lineas).rstrip() + "\n", encoding="utf-8")
    return ruta


def pendientes(limite: int = 30) -> list[sqlite3.Row]:
    with closing(db()) as con:
        return con.execute(
            "SELECT * FROM items WHERE tipo='tarea' AND hecho=0 "
            "ORDER BY fecha IS NULL, fecha, hora IS NULL, hora, id LIMIT ?", (limite,)).fetchall()


def render_pendientes() -> Path:
    filas = pendientes(200)
    lineas = ["# Pendientes", "", "> Generado por Eco. Marca como hecho con /hecho N en Telegram.", ""]
    if not filas:
        lineas.append("_Nada pendiente. 🎉_")
    for t in filas:
        cuando = _cuando_tarea(t)
        enlace = f" · [Classroom]({t['enlace']})" if t["enlace"] else ""
        lineas.append(f"- [ ] {t['texto']}" + (f" — 📅 {cuando}" if cuando else "") + enlace + f" `#{t['id']}`")
    ruta = NOTAS / "Pendientes.md"
    ruta.write_text("\n".join(lineas) + "\n", encoding="utf-8")
    return ruta


def actualizar_notas(d: date | None) -> None:
    """Reescribe la nota del día (si se indica) y la de pendientes. Se llama después de cualquier
    cambio en momentos o tareas, así que también avisa a Google Calendar que hay algo nuevo."""
    try:
        if d is not None:
            render_dia(d)
        render_pendientes()
    except OSError as e:
        log.warning("No pude escribir las notas: %s", e)
    avisar_google()


# ════════════════════════════ Telegram ════════════════════════════

def tg(metodo: str, **params) -> dict | None:
    token = CFG["telegram"].get("token")
    if not token:
        return None
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/{metodo}", data=json.dumps(params).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=params.get("timeout", 10) + 15) as r:
        return json.load(r)


def enviar(texto: str, chat_id: str | None = None) -> bool:
    destino = chat_id or str(CFG["telegram"].get("chat_id") or "")
    if not destino or not CFG["telegram"].get("token"):
        return False
    if len(texto) > 4000:
        texto = texto[:3990] + "…"
    try:
        tg("sendMessage", chat_id=destino, text=texto, parse_mode="HTML", disable_web_page_preview=True)
        return True
    except Exception as e:  # sin internet, token mal puesto, etc.
        log.warning("Telegram no respondió: %s", e)
        return False


def enviar_o_guardar(texto: str) -> None:
    """Si no hay internet, el mensaje queda en cola y se manda en cuanto vuelva."""
    if not CFG["telegram"].get("token") or not CFG["telegram"].get("chat_id"):
        return
    if not enviar(texto):
        with closing(db()) as con, con:
            con.execute("INSERT INTO salida(texto, creado) VALUES(?, ?)",
                        (texto, ahora().isoformat(timespec="seconds")))


def mensajes_cronica(cronica: str, limite: int = 3800) -> list[str]:
    """La crónica en mensajes de Telegram (4096 caracteres como máximo cada uno): los títulos en negrita
    y cada mensaje corta entre párrafos, nunca a la mitad de una frase si se puede evitar."""
    piezas: list[str] = []
    for bloque in re.split(r"\n\s*\n", cronica or ""):
        bloque = bloque.strip()
        if not bloque:
            continue
        if bloque.startswith("###"):
            titulo, _, bloque = bloque.removeprefix("###").strip().partition("\n")
            piezas.append(f"<b>{e(titulo.strip())}</b>")
            bloque = bloque.strip()
            if not bloque:
                continue
        if len(e(bloque)) <= limite:
            piezas.append(e(bloque))
            continue
        actual = ""  # un párrafo larguísimo: se parte por frases
        for frase in re.split(r"(?<=[.!?…])\s+", bloque):
            frase = e(frase)
            while len(frase) > limite:  # una "frase" sin puntos: corte duro
                if actual:
                    piezas.append(actual)
                    actual = ""
                piezas.append(frase[:limite])
                frase = frase[limite:]
            if actual and len(actual) + 1 + len(frase) > limite:
                piezas.append(actual)
                actual = ""
            actual = f"{actual} {frase}".strip()
        if actual:
            piezas.append(actual)
    mensajes: list[str] = []
    actual = "📖 <b>Lo que pasó</b>"
    for pieza in piezas:
        if len(actual) + 2 + len(pieza) > limite:
            mensajes.append(actual)
            actual = pieza
        else:
            actual = f"{actual}\n\n{pieza}"
    if actual:
        mensajes.append(actual)
    return mensajes


def vaciar_salida() -> None:
    with closing(db()) as con:
        filas = con.execute("SELECT * FROM salida ORDER BY id").fetchall()
    for f in filas:
        if not enviar(f["texto"]):
            return  # sigue sin internet: lo intentamos en la próxima vuelta
        with closing(db()) as con, con:
            con.execute("DELETE FROM salida WHERE id=?", (f["id"],))


def e(texto) -> str:
    return html.escape(str(texto or ""))


def mensaje_captura(cid: int) -> str:
    with closing(db()) as con:
        c = con.execute("SELECT * FROM capturas WHERE id=?", (cid,)).fetchone()
        its = items_de(con, cid)
    ini = datetime.fromisoformat(c["inicio"])
    meta = [f"{ini:%H:%M}"]
    if c["origen"] in ("voz", "foto", "anuncio"):
        meta.append(ETIQUETA_ORIGEN[c["origen"]].lower())
    if c["lugar"]:
        meta.append(c["lugar"])
    if c["duracion"]:
        meta.append(duracion(c["duracion"]))
    partes = [f"📌 <b>{e(c['titulo'])}</b>", f"<i>{e(' · '.join(meta))}</i>"]
    if c["resumen"]:
        partes += ["", e(c["resumen"])]
    tareas = [i for i in its if i["tipo"] == "tarea"]
    if tareas:
        partes += ["", "✅ <b>Por hacer</b>"]
        for t in tareas:
            cuando = _cuando_tarea(t)
            partes.append(f"• {e(t['texto'])}" + (f" — {e(cuando)}" if cuando else "") + f"  <code>#{t['id']}</code>")
    for tipo, titulo in (("dato", "🧠 <b>Para no olvidar</b>"), ("idea", "✨ <b>Ideas</b>")):
        grupo = [i for i in its if i["tipo"] == tipo]
        if grupo:
            partes += ["", titulo] + [f"• {e(i['texto'])}" for i in grupo]
    if c["cronica"]:
        partes += ["", "📖 Aquí abajo te cuento todo lo que pasó (también está en tus notas, el panel y la app)."]
    if not c["ia_ok"]:
        partes += ["", "⚠️ No pude analizarlo con IA; guardé la transcripción en tus notas."]
    return "\n".join(partes)


def resumen_del_dia(d: date) -> str | None:
    with closing(db()) as con:
        capturas = con.execute("SELECT * FROM capturas WHERE substr(inicio,1,10)=? ORDER BY inicio",
                               (d.isoformat(),)).fetchall()
        ids = [c["id"] for c in capturas]
        marcas = ",".join("?" * len(ids)) or "NULL"
        datos = con.execute(f"SELECT * FROM items WHERE tipo='dato' AND captura_id IN ({marcas})", ids).fetchall()
        ideas = con.execute(f"SELECT * FROM items WHERE tipo='idea' AND captura_id IN ({marcas})", ids).fetchall()
    tareas = pendientes(15)
    if not capturas and not tareas:
        return None
    n = len(capturas)
    partes = [f"🌙 <b>Tu día · {e(fecha_larga(d))}</b>",
              f"<i>{n} momento{'s' if n != 1 else ''} guardado{'s' if n != 1 else ''}</i>"]
    if capturas:
        partes += ["", "<b>Lo que pasó</b>"]
        for c in capturas:
            ini = datetime.fromisoformat(c["inicio"])
            lugar = f" ({e(c['lugar'])})" if c["lugar"] else ""
            partes.append(f"• {ini:%H:%M} · <b>{e(c['titulo'])}</b>{lugar}")
    if tareas:
        partes += ["", "✅ <b>Por hacer</b>"]
        for t in tareas:
            cuando = _cuando_tarea(t)
            partes.append(f"• {e(t['texto'])}" + (f" — {e(cuando)}" if cuando else "") + f"  <code>#{t['id']}</code>")
    if datos:
        partes += ["", "🧠 <b>Para no olvidar</b>"] + [f"• {e(i['texto'])}" for i in datos]
    if ideas:
        partes += ["", "✨ <b>Ideas</b>"] + [f"• {e(i['texto'])}" for i in ideas]
    if tareas:
        partes += ["", "Cuando termines algo: <code>/hecho 12</code>"]
    return "\n".join(partes)


def ayuda() -> str:
    estudiante = bool(CFG["funciones"].get("clases", True))
    pregunta = "¿Qué dejó de tarea el profe de física?" if estudiante else "¿Qué me dijo el doctor la última vez?"
    anota = "examen de física el martes" if estudiante else "cita con el doctor el martes a las 9"
    foto = "de la pizarra o de la hoja de tareas" if estudiante else "de una receta o de un papel con fechas"
    return (
        "🫧 <b>Eco</b> — tu memoria de bolsillo\n\n"
        "/hoy — resumen de hoy\n"
        "/semana — lo que viene en los próximos 7 días\n"
        "/pendientes — lo que tienes por hacer\n"
        "/hecho 12 — marcar la tarea #12 como hecha\n"
        "/buscar palabra — buscar en todo lo guardado\n"
        + ("/notion — mandar a Notion los apuntes de la última clase o reunión\n" if notion_activo() else "")
        + ("/finanzas — tu dinero este mes (también: /finanzas semana)\n"
           "/gasto 3.50 almuerzo · /ingreso 150 logo — anotar dinero\n"
           "/deshacer — borrar lo último que anoté\n" if fin_activo() else "") + "\n"
        "Pregúntame lo que quieras con signo de pregunta, por ejemplo:\n"
        f"<i>{pregunta}</i>\n\n"
        f"Si me escribes cualquier otra cosa (\"{anota}\"), la anoto.\n"
        + ("💸 Si me escribes <i>gasté 3.50 en almuerzo</i> o <i>me pagaron 150</i>, va a tus finanzas.\n"
           if fin_activo() else "") +
        "🎙️ Mándame una <b>nota de voz</b> y la anoto igual que un momento.\n"
        f"📷 Mándame una <b>foto</b> {foto} y saco las fechas y tareas."
    )


def codigo_telegram() -> str:
    """Clave del enlace «Conectar Telegram» (sale del token de Eco, así que nadie más la adivina)."""
    return hmac.new(str(CFG["servidor"]["token"]).encode(), b"telegram", hashlib.sha256).hexdigest()[:16]


_bot_nombre = {"valor": None, "cuando": 0.0}


def bot_usuario() -> str | None:
    """@usuario del bot, para el enlace t.me (se pregunta a Telegram una vez)."""
    if _bot_nombre["valor"] or not CFG["telegram"].get("token") or time.time() - _bot_nombre["cuando"] < 300:
        return _bot_nombre["valor"]
    _bot_nombre["cuando"] = time.time()
    try:
        _bot_nombre["valor"] = ((tg("getMe") or {}).get("result") or {}).get("username")
    except Exception:
        pass
    return _bot_nombre["valor"]


def enlace_telegram() -> str | None:
    """t.me/tu_bot?start=CLAVE: al tocar Iniciar, ese chat queda como el dueño del bot."""
    usuario = bot_usuario()
    return f"https://t.me/{usuario}?start={codigo_telegram()}" if usuario else None


def manejar_mensaje(chat: str, texto: str) -> None:
    dueño = str(CFG["telegram"].get("chat_id") or "")
    if not dueño:
        if texto.split() == ["/start", codigo_telegram()]:
            # Llegó con el enlace del panel o de la página de instalación: este chat es el dueño.
            _guardar_telegram(chat_id=chat)
            CFG["telegram"]["chat_id"] = chat
            log.info("Telegram conectado con el enlace del panel")
            nombre = str(CFG["usuario"].get("nombre") or "").strip()
            saludo = f"Hola, {e(nombre)} 👋" if nombre and nombre != DEFAULTS["usuario"]["nombre"] else "Hola 👋"
            enviar(f"✅ <b>{saludo} Eco ya está conectado.</b>\nAquí te llegan tus recordatorios y lo que "
                   "guardes con el teléfono.\n\n" + ayuda(), chat)
        elif texto.startswith("/start"):
            enviar(f"Hola 👋 Tu chat_id es <code>{e(chat)}</code>.\n"
                   "Pégalo en <b>config.toml</b> → [telegram] chat_id y reinicia Eco, o abre el enlace "
                   "«Conectar Telegram» del panel de Eco.", chat)
        return
    if chat != dueño:
        if texto.startswith("/start"):
            enviar("Este bot es privado.", chat)
        return

    comando, _, resto = texto.partition(" ")
    comando = comando.split("@")[0].lower()
    resto = resto.strip()

    if comando in ("/start", "/ayuda", "/help"):
        enviar(ayuda())
    elif comando == "/hoy":
        enviar(resumen_del_dia(ahora().date()) or "Hoy todavía no guardaste momentos.")
    elif comando in ("/semana", "/manana", "/agenda"):
        enviar(agenda(ahora().date(), manana=False) or "No tienes nada con fecha para los próximos 7 días. 🎉")
    elif comando == "/pendientes":
        filas = pendientes(30)
        if not filas:
            enviar("Nada pendiente. 🎉")
        else:
            lineas = ["📋 <b>Pendientes</b>"]
            for t in filas:
                cuando = _cuando_tarea(t)
                lineas.append(f"• <code>#{t['id']}</code> {e(t['texto'])}" + (f" — {e(cuando)}" if cuando else ""))
            enviar("\n".join(lineas))
    elif comando == "/hecho":
        ids = [int(x) for x in re.findall(r"\d+", resto)]
        if not ids:
            enviar("Dime cuál: <code>/hecho 12</code>")
            return
        hechas = []
        with closing(db()) as con, con:
            for i in ids:
                fila = con.execute("SELECT i.texto, c.inicio FROM items i LEFT JOIN capturas c ON c.id=i.captura_id "
                                   "WHERE i.id=? AND i.tipo='tarea'", (i,)).fetchone()
                if fila:
                    con.execute("UPDATE items SET hecho=1 WHERE id=?", (i,))
                    hechas.append(fila)
        for f in hechas:
            actualizar_notas(datetime.fromisoformat(f["inicio"]).date() if f["inicio"] else None)
        enviar("✓ Hecho: " + "; ".join(e(f["texto"]) for f in hechas) if hechas else "No encontré esa tarea.")
    elif comando == "/buscar":
        if not resto:
            enviar("¿Qué busco? <code>/buscar examen</code>")
            return
        q = f"%{resto}%"
        with closing(db()) as con:
            filas = con.execute(
                "SELECT DISTINCT c.id, c.inicio, c.titulo, c.resumen FROM capturas c "
                "LEFT JOIN items i ON i.captura_id=c.id "
                "WHERE c.titulo LIKE ? OR c.resumen LIKE ? OR c.transcripcion LIKE ? OR i.texto LIKE ? "
                "ORDER BY c.inicio DESC LIMIT 8", (q, q, q, q)).fetchall()
        if not filas:
            enviar(f"No encontré nada con «{e(resto)}».")
            return
        lineas = [f"🔎 <b>{e(resto)}</b>"]
        for f in filas:
            ini = datetime.fromisoformat(f["inicio"])
            lineas.append(f"• <b>{e(f['titulo'])}</b> — {e(fecha_corta(ini.date()))} {ini:%H:%M}\n  {e(f['resumen'])}")
        enviar("\n".join(lineas))
    elif comando == "/notion":
        enviar(notion_telegram(resto))
    elif (de_dinero := fin_telegram(comando, resto)) is not None:
        enviar(de_dinero)
    elif comando == "/pregunta" or (not comando.startswith("/") and es_pregunta(texto)):
        pregunta = resto if comando == "/pregunta" else texto
        if not pregunta:
            enviar("¿Qué quieres saber? <code>/pregunta qué dejaron de tarea</code>")
            return
        numeros = fin_responder(pregunta)  # «¿cuánto gasté esta semana?» sale de tus finanzas, no de las notas
        if numeros:
            enviar(numeros)
            return
        try:
            tg("sendChatAction", chat_id=dueño, action="typing")
        except Exception:
            pass
        try:
            r = responder_pregunta(pregunta)
        except Exception as ex:
            log.warning("No pude responder la pregunta (%s)", ex)
            enviar("No pude pensar la respuesta ahora (¿está encendido Ollama?). Inténtalo en un rato.")
            return
        partes = [f"💬 {e(r['respuesta'])}"]
        if r["fuentes"]:
            partes.append("\n<i>Lo saqué de: " + "; ".join(f"{e(f['titulo'])} ({e(f['cuando'])})"
                                                        for f in r["fuentes"][:3]) + "</i>")
        enviar("\n".join(partes))
    elif comando.startswith("/"):
        enviar("No conozco ese comando.\n\n" + ayuda())
    else:
        anotado = fin_desde_texto(texto, "telegram")  # «gasté 3.50 en almuerzo» va a Finanzas, no a Pendientes
        if anotado:
            enviar(anotado)
            return
        cid = procesar_texto(texto)
        enviar("📝 Anotado.\n\n" + mensaje_captura(cid))


_bot_hilo: dict = {"hilo": None}


def encender_bot() -> None:
    """Enciende el bot si todavía no está escuchando (al arrancar, o cuando pegas su token en el panel)."""
    h = _bot_hilo["hilo"]
    if h is not None and h.is_alive():
        return
    _bot_hilo["hilo"] = threading.Thread(target=bot, name="bot", daemon=True)
    _bot_hilo["hilo"].start()


def guardar_bot_token(token: str) -> str:
    """El token que te da @BotFather, pegado en el panel. Se prueba con Telegram antes de guardarlo."""
    token = token.strip()
    if not re.fullmatch(r"\d{5,}:[A-Za-z0-9_-]{30,}", token):
        raise ValueError("Eso no parece el token de un bot. Se ve así: 1234567890:AAH… (lo da @BotFather).")
    if PERFIL:
        principal = str((_leer_toml(BASE / "config.toml").get("telegram") or {}).get("token") or "").strip()
        try:
            principal = principal or str(json.loads((BASE / "datos" / "telegram.json").read_text(encoding="utf-8")).get("token") or "")
        except (OSError, ValueError, AttributeError):
            pass
        if token == principal:
            raise ValueError("Ese es el bot de tu Eco. Crea otro con @BotFather (/newbot) para esta persona.")
    try:
        req = urllib.request.Request(f"https://api.telegram.org/bot{token}/getMe")
        with urllib.request.urlopen(req, timeout=15) as r:
            usuario = (json.load(r).get("result") or {}).get("username") or ""
    except urllib.error.HTTPError as ex:
        if ex.code in (401, 404):
            raise ValueError("Telegram dice que ese token no sirve. Cópialo otra vez de @BotFather.") from None
        raise ValueError(f"Telegram respondió con error {ex.code}. Prueba en un rato.") from None
    except (OSError, ValueError):
        raise ValueError("No pude hablar con Telegram. Revisa el internet de la laptop.") from None
    anterior = str(CFG["telegram"].get("token") or "")
    cambios: dict = {"token": token}
    if anterior and anterior != token:
        cambios["chat_id"] = ""          # bot nuevo: hay que volver a conectar el chat
        CFG["telegram"]["chat_id"] = ""
        estado_set("tg_offset", 0)
    _guardar_telegram(**cambios)
    CFG["telegram"]["token"] = token
    _bot_nombre.update(valor=usuario or None, cuando=time.time())
    log.info("Bot de Telegram guardado desde el panel (@%s)", usuario)
    encender_bot()
    return usuario


def bot() -> None:
    subir_hilo(2)   # el bot te contesta rápido aunque Whisper esté trabajando
    if not CFG["telegram"].get("token"):
        log.info("Telegram desactivado (falta el token: pégalo en el panel o en config.toml)")
        return
    offset = int(estado_get("tg_offset") or 0)
    token_actual = CFG["telegram"].get("token")
    log.info("Bot de Telegram escuchando")
    while True:
        if CFG["telegram"].get("token") != token_actual:  # cambiaste el bot desde el panel
            token_actual = CFG["telegram"].get("token")
            offset = int(estado_get("tg_offset") or 0)
        try:
            r = tg("getUpdates", offset=offset, timeout=30, allowed_updates=["message"]) or {}
            for u in r.get("result", []):
                offset = u["update_id"] + 1
                estado_set("tg_offset", offset)
                m = u.get("message") or {}
                chat = str(m.get("chat", {}).get("id", ""))
                texto = (m.get("text") or "").strip()
                try:
                    if texto:
                        manejar_mensaje(chat, texto)
                    elif any(k in m for k in ("voice", "audio", "video_note", "photo", "document")):
                        manejar_adjunto(chat, m)
                except Exception:
                    log.exception("Error atendiendo un mensaje de Telegram")
        except Exception as ex:
            log.warning("Telegram sin conexión (%s); reintento en 15 s", ex)
            time.sleep(15)


def manejar_adjunto(chat: str, m: dict) -> None:
    """Notas de voz y fotos que le mandas al bot: se bajan a datos/entrada y siguen el mismo
    camino que los momentos del teléfono (el trabajador las procesa una por una)."""
    dueño = str(CFG["telegram"].get("chat_id") or "")
    if not dueño or chat != dueño:
        return
    doc = m.get("document") or {}
    tipo_doc = str(doc.get("mime_type") or "")
    if m.get("voice") or m.get("audio") or m.get("video_note") or tipo_doc.startswith(("audio/", "video/")):
        archivo, clase = (m.get("voice") or m.get("audio") or m.get("video_note") or doc), "voz"
    elif m.get("photo") or tipo_doc.startswith("image/"):
        archivo = max(m["photo"], key=lambda p: p.get("width", 0) * p.get("height", 0)) if m.get("photo") else doc
        clase = "foto"
    else:
        enviar("Por ahora entiendo texto, notas de voz y fotos. 🙂")
        return
    if int(archivo.get("file_size") or 0) > MAX_TELEGRAM:
        enviar("Ese archivo pasa de 20 MB, lo más que Telegram me deja bajar. Mándalo más corto o más liviano.")
        return
    meta = {"inicio_ms": int(m.get("date") or time.time()) * 1000, "origen": clase, "app": "telegram"}
    if archivo.get("duration"):
        meta["duracion_s"] = float(archivo["duration"])
    pie = (m.get("caption") or "").strip()
    if pie:
        meta["texto"] = pie[:1000]
    try:
        ruta = descargar_de_telegram(archivo["file_id"], f"tg_{m.get('message_id', int(time.time()))}_{clase}", meta)
    except Exception as ex:
        log.warning("No pude bajar el archivo de Telegram (%s)", ex)
        enviar("No pude bajar eso de Telegram. Mándamelo otra vez en un rato.")
        return
    if ruta is None:
        enviar("Ese tipo de archivo no lo entiendo todavía. Mándalo como nota de voz o como foto.")
        return
    COLA.put(ruta)
    ESTADO["ultimo_audio"] = ahora().isoformat(timespec="seconds")
    log.info("Llegó %s por Telegram", ruta.name)
    if clase == "voz":
        enviar("🎧 Recibido. Te escucho y te lo anoto en un momento.")
    else:
        lenta = str(CFG["ia"].get("proveedor")).lower() == "ollama"
        enviar("📷 Recibida. Leo la foto y te digo qué encontré" + (" (con Ollama tarda un par de minutos)." if lenta else "."))


def descargar_de_telegram(file_id: str, base: str, meta: dict) -> Path | None:
    r = tg("getFile", file_id=file_id) or {}
    ruta_tg = (r.get("result") or {}).get("file_path")
    if not ruta_tg:
        raise RuntimeError("Telegram no dio la ruta del archivo")
    ext = Path(ruta_tg).suffix.lower()
    ext = ".ogg" if ext == ".oga" else ext
    if ext not in EXT_AUDIO + EXT_IMAGEN:
        return None
    nombre = re.sub(r"[^A-Za-z0-9_-]", "_", base)[:60]
    destino = ENTRADA / (nombre + ext)
    if ya_procesado(destino.name) or destino.exists():
        return destino
    url = f"https://api.telegram.org/file/bot{CFG['telegram']['token']}/{ruta_tg}"
    parcial = destino.with_suffix(".part")
    try:
        with urllib.request.urlopen(url, timeout=120) as resp, open(parcial, "wb") as f:
            restante = MAX_TELEGRAM + 1
            while True:
                bloque = resp.read(1 << 16)
                if not bloque:
                    break
                restante -= len(bloque)
                if restante < 0:
                    raise RuntimeError("archivo demasiado grande")
                f.write(bloque)
    except Exception:
        _limpiar(parcial)
        raise
    destino.with_suffix(".json").write_text(json.dumps(meta), encoding="utf-8")
    parcial.replace(destino)
    return destino


# ════════════════════════════ Procesamiento ════════════════════════════

def procesar(ruta: Path) -> int | None:
    archivo = ruta.name
    meta_ruta = ruta.with_suffix(".json")
    meta = {}
    if meta_ruta.exists():
        try:
            meta = json.loads(meta_ruta.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            meta = {}
    if isinstance(meta.get("sesion"), dict):
        return procesar_parte(ruta, meta)
    if ya_procesado(archivo):
        _limpiar(ruta, meta_ruta)
        return None
    if ruta.suffix.lower() in EXT_IMAGEN:
        return procesar_foto(ruta, meta)

    inicio = (datetime.fromtimestamp(float(meta["inicio_ms"]) / 1000, TZ)
              if meta.get("inicio_ms") else ahora())
    dur = meta.get("duracion_s")
    lat, lon = ubicacion_de(meta)
    lugar = lugar_de(lat, lon)
    origen = "voz" if meta.get("origen") == "voz" else "audio"

    t0 = time.time()
    try:
        toque = float(meta["toque_s"]) if meta.get("toque_s") is not None else None
    except (TypeError, ValueError):
        toque = None
    tramos = tramos_multimedia(meta)
    base_ms = float(meta["inicio_ms"]) if meta.get("inicio_ms") else None
    quitado: dict = {}
    marcado = transcribir(ruta, toque, base_ms=base_ms, multimedia=tramos, stats=quitado)  # con [TOQUE] donde tocaste
    texto = sin_marcas(marcado)
    if quitado.get("quitados") and not texto.strip() and not meta.get("orden") and origen != "voz":
        # Todo lo que se oyó era un video o música del propio teléfono: no es una nota tuya.
        log.info("Solo sonaba un video o música en %s: no lo guardo", archivo)
        _limpiar(ruta, meta_ruta)
        return None
    log.info("Transcrito %s (%s de audio) en %.0f s", archivo, duracion(dur), time.time() - t0)
    # ¿Lo guardaste diciendo "Eco, …"? Entonces lo principal es lo que le pediste.
    orden = buscar_orden(marcado) if meta.get("orden") else None
    if origen == "voz" and meta.get("texto"):
        texto = f"{meta['texto']}\n{texto}".strip()  # lo que escribiste junto a la nota de voz
        marcado = f"{meta['texto']}\n{marcado}".strip()

    # ¿Suena a peligro? Va antes que todo lo demás para que la pregunta te llegue rápido.
    alerta_id = revisar_peligro(marcado, inicio, origen, lugar, lat, lon, archivo)
    if meta.get("orden") and not orden and not alerta_id:
        # El teléfono creyó oír "Eco" pero Whisper no lo encontró: no lo pediste, así que no se guarda.
        log.info("Activación por voz sin «Eco» en el audio (%s): no lo guardo", archivo)
        _limpiar(ruta, meta_ruta)
        return None

    # Tus notas de voz son tuyas: su texto se guarda siempre. Lo que escucha el teléfono, solo si lo pides.
    guardar_texto = origen == "voz" or bool(CFG["notas"].get("guardar_transcripcion"))
    minimo = 1 if origen == "voz" or orden else 4  # "comprar pan" es una nota de voz válida
    if len(texto.split()) < minimo:
        info = normalizar({"titulo": "Sin voz clara", "resumen": "No se entendió lo suficiente en este momento."})
        cid = guardar_captura(archivo=archivo, origen=origen, inicio=inicio, dur=dur, lat=lat, lon=lon,
                              lugar=lugar, info=info, transcripcion=texto or None, ia_ok=True)
    else:
        try:
            if orden:
                info = extraer(marcado.replace(MARCA_TOQUE, "[ORDEN]"), inicio, lugar, origen, contexto_orden(orden))
            else:
                info = extraer(marcado, inicio, lugar, origen)
            ia_ok = True
        except Exception as ex:
            log.warning("La IA falló (%s); guardo la transcripción para no perder nada", ex)
            info = normalizar({"titulo": "Momento guardado", "resumen": texto[:200] + ("…" if len(texto) > 200 else "")})
            ia_ok = False
        if orden and not (info["tareas"] or info["datos"] or info["ideas"]):
            # Lo que pediste nunca se pierde, aunque la IA no lo haya entendido.
            info["tareas"].append({"texto": _orden_como_tarea(orden), "fecha": None, "hora": None})
            if info["titulo"] in ("Momento guardado", "Sin voz clara"):
                info["titulo"] = _orden_como_tarea(orden)[:80]
        cid = guardar_captura(archivo=archivo, origen=origen, inicio=inicio, dur=dur, lat=lat, lon=lon,
                              lugar=lugar, info=info, transcripcion=texto if (guardar_texto or not ia_ok) else None,
                              ia_ok=ia_ok)

    if alerta_id:
        with closing(db()) as con, con:
            con.execute("UPDATE alertas_peligro SET captura_id=? WHERE id=?", (cid, alerta_id))
    actualizar_notas(inicio.date())
    # «Eco, anota que gasté 5 dólares en almuerzo» (o lo mismo en una nota de voz) también va a Finanzas.
    try:
        dinero_anotado = fin_desde_texto(orden or texto, "voz", cid) if (orden or origen == "voz") else None
    except Exception:
        log.exception("No pude anotar el movimiento de dinero")
        dinero_anotado = None
    cola_dinero = f"\n\n{dinero_anotado}" if dinero_anotado else ""
    if orden:
        log.info("Orden de voz: %s", orden[:120])
        enviar_o_guardar(f"🎙️ <b>Me pediste:</b> «{e(orden)}»\n\n" + mensaje_captura(cid) + cola_dinero)
    else:
        enviar_o_guardar(mensaje_captura(cid) + cola_dinero)

    if CFG["notas"].get("guardar_audio"):
        AUDIOS.mkdir(parents=True, exist_ok=True)
        ruta.replace(AUDIOS / archivo)
        if meta_ruta.exists():
            meta_ruta.unlink()
    else:
        _limpiar(ruta, meta_ruta)
    return cid


def procesar_texto(texto: str) -> int:
    cuando = ahora()
    alerta_id = revisar_peligro(texto, cuando, "texto", None, None, None, None)
    try:
        info = extraer(texto, cuando, None, "texto")
        ia_ok = True
    except Exception as ex:
        log.warning("La IA falló con la nota escrita (%s)", ex)
        info = normalizar({"titulo": "Nota rápida", "tareas": [{"texto": texto}]})
        ia_ok = True  # la nota quedó guardada tal cual, no hay nada perdido
    if not (info["tareas"] or info["datos"] or info["ideas"]):
        info["datos"] = [texto[:300]]
    cid = guardar_captura(archivo=None, origen="texto", inicio=cuando, dur=None, lat=None, lon=None,
                          lugar=None, info=info, transcripcion=None, ia_ok=ia_ok)
    if alerta_id:
        with closing(db()) as con, con:
            con.execute("UPDATE alertas_peligro SET captura_id=? WHERE id=?", (cid, alerta_id))
    actualizar_notas(cuando.date())
    return cid


# ════════════════════════════ ¿Estás en peligro? ════════════════════════════
# Eco NUNCA avisa a nadie por su cuenta. Si un momento que guardaste suena a peligro, te pregunta en
# el teléfono, y solo tú decides —manteniendo presionado el botón— si tus contactos reciben el mensaje.
# Primero un filtro de palabras (rápido, sin IA); solo si algo coincide, la IA lo revisa con calma.

_SENALES_PELIGRO = re.compile(r"\b(" + "|".join([
    r"ayuda(me|nme)?", r"ayudenme", r"auxilio", r"socorro", r"emergencia", r"peligro", r"tengo miedo",
    r"llam\w* (a la policia|al 911|a una ambulancia)", r"911", r"ambulancia", r"policia",
    r"asalt\w*", r"me robaron", r"robo", r"robar\w*", r"dame (el|tu|todo|la)\b", r"entrega(me|lo|la)",
    r"pistola", r"arma", r"cuchillo", r"navaja", r"corvo", r"machete", r"disparo\w*", r"balaz\w*", r"balacera",
    r"me (pegaron|golpearon|apunalaron|dispararon|atropellaron|asaltaron)", r"golpe\w*", r"pelea\w*",
    r"secuestr\w*", r"extorsi\w*", r"la renta", r"amenaz\w*", r"(te|lo|la|me|nos) (voy|vamos|van) a matar",
    r"mat(arte|arlo|arla|arme)", r"(me|nos) (estan|esta|vienen|viene) siguiendo", r"me sigue", r"dejame",
    r"sueltame", r"no me toques", r"accidente", r"choque", r"chocamos", r"atropell\w*", r"me cai",
    r"sangr\w*", r"desmay\w*", r"inconsciente", r"no (puedo|puede) respirar", r"no respira",
    r"me duele (mucho )?el pecho", r"convulsi\w*", r"infarto", r"incendio", r"fuego", r"se esta quemando",
    r"terremoto",
]) + r")\b")


def senales_de_peligro(texto: str) -> list[str]:
    return sorted({m.group(0) for m in _SENALES_PELIGRO.finditer(_sin_acentos(sin_marcas(texto)))})


def _prompt_peligro() -> str:
    nombre = CFG["usuario"]["nombre"]
    return f"""Eres el detector de peligro de Eco, el asistente de memoria de {nombre}.
Recibes la transcripción automática de un momento que {nombre} guardó con su teléfono: puede tener errores
y no dice quién habla.

Decide si {nombre}, o alguien que está con él, parece estar EN PELIGRO EN ESE MOMENTO: un asalto o robo,
una amenaza o extorsión, que lo estén siguiendo, una pelea o agresión, un accidente, una emergencia de
salud, un incendio o un desastre, o alguien pidiendo ayuda de verdad.

NO es peligro: películas, series, videojuegos, canciones, noticias, chistes, clases o tareas sobre esos
temas, contar algo que ya pasó y terminó bien, o frases como "ayúdame con la tarea".
Si dudas pero alguien pide ayuda de verdad, hay amenazas o se oye una agresión, márcalo como posible
(nivel 2): {nombre} siempre confirma antes de que se avise a alguien.

Responde únicamente con un objeto JSON válido:
{{"peligro": true o false, "nivel": 1, 2 o 3 (1 = casi seguro que no, 2 = posible, 3 = claro),
 "que_paso": "una oración corta, por ejemplo 'Parece que intentaron asaltar a {nombre}'",
 "frase": "la frase del audio que lo indica, máximo 15 palabras"}}"""


def revisar_peligro(texto: str, cuando: datetime, origen: str, lugar: str | None,
                    lat: float | None, lon: float | None, archivo: str | None) -> int | None:
    """Devuelve el id de la alerta si hay que preguntarte "¿estás bien?". Nunca avisa a nadie."""
    p = CFG["peligro"]
    if not p.get("activo", True) or origen not in ("audio", "voz", "texto"):
        return None
    if ahora() - cuando > timedelta(hours=float(p.get("horas_vigente") or 2)):
        return None  # lo viejo (la laptop estaba apagada) ya no tiene sentido preguntarlo
    senales = senales_de_peligro(texto)
    if not senales:
        return None
    try:
        nombre = CFG["usuario"]["nombre"]
        partes = [f"Fecha y hora: {fecha_larga(cuando.date())}, {cuando:%H:%M}."]
        if lugar:
            partes.append(f"Lugar: {lugar}.")
        if MARCA_TOQUE in texto:
            partes.append(f"{nombre} tocó «Guardar» donde dice {MARCA_TOQUE}.")
        partes.append(f'Transcripción:\n"""\n{texto[-6000:]}\n"""')
        r = _json_de(llamar_ia(_prompt_peligro(), "\n".join(partes)))
        peligro = r.get("peligro") is True or str(r.get("peligro")).lower() == "true"
        nivel = max(1, min(3, int(r.get("nivel") or 1)))
        que_paso = str(r.get("que_paso") or "").strip()[:200]
        frase = str(r.get("frase") or "").strip()[:160]
    except Exception as ex:
        # Sin IA no hay segunda opinión: con señales claras de pedir ayuda, igual se pregunta.
        log.warning("No pude revisar el posible peligro con la IA (%s)", ex)
        fuertes = {"auxilio", "socorro", "ayudenme", "me asaltaron", "me robaron", "no puedo respirar"}
        if not fuertes.intersection(senales):
            return None
        peligro, nivel, que_paso, frase = True, 2, "Se escuchó a alguien pedir ayuda.", ", ".join(senales)[:160]
    log.info("Revisé un posible peligro (%s): %s, nivel %d", ", ".join(senales)[:80],
             "sí" if peligro else "no", nivel)
    if not peligro or nivel < 2:
        return None
    with closing(db()) as con, con:
        aid = con.execute(
            "INSERT INTO alertas_peligro(archivo, creado, momento, nivel, que_paso, frase, lat, lon) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (archivo, ahora().isoformat(timespec="seconds"), cuando.isoformat(timespec="seconds"), nivel,
             que_paso or "Algo de lo que se escuchó suena a peligro.", frase, lat, lon)).lastrowid
    e = html.escape
    enviar_o_guardar(
        f"⚠️ <b>¿Estás bien?</b>\n{e(que_paso or 'Algo de lo que guardaste suena a peligro.')}"
        + (f"\n<i>«{e(frase)}»</i>" if frase else "")
        + "\n\nSi necesitas ayuda, abre el aviso de Eco en tu teléfono para avisar a tus contactos. "
          "<b>Nada se manda sin que lo confirmes.</b>\nEmergencias: <b>911</b>.")
    return aid


def _alerta_json(a) -> dict:
    momento = datetime.fromisoformat(a["momento"]) if a["momento"] else None
    return {"id": a["id"], "nivel": a["nivel"], "que_paso": a["que_paso"], "frase": a["frase"],
            "hora": f"{momento:%H:%M}" if momento else None, "creado": a["creado"], "estado": a["estado"],
            "lat": a["lat"], "lon": a["lon"], "nombre": CFG["usuario"]["nombre"]}


def alerta_pendiente() -> dict | None:
    """La pregunta "¿estás bien?" que el teléfono todavía no te mostró o no respondiste."""
    limite = (ahora() - timedelta(hours=float(CFG["peligro"].get("horas_vigente") or 2))).isoformat(timespec="seconds")
    with closing(db()) as con, con:
        con.execute("UPDATE alertas_peligro SET estado='vencida' WHERE estado='pendiente' AND creado < ?", (limite,))
        a = con.execute("SELECT * FROM alertas_peligro WHERE estado='pendiente' ORDER BY id DESC LIMIT 1").fetchone()
    return _alerta_json(a) if a else None


def responder_alerta(aid: int, estado: str, enviados: int | None = None) -> bool:
    """El teléfono cuenta qué decidiste: "enviada" (y a cuántos) o "descartada" (estás bien)."""
    if estado not in ("enviada", "descartada"):
        return False
    with closing(db()) as con, con:
        fila = con.execute("SELECT * FROM alertas_peligro WHERE id=?", (aid,)).fetchone()
        if not fila:
            return False
        if fila["estado"] == "enviada" and estado == "descartada":
            return True  # ya avisaste: cerrar la pantalla después no lo deshace
        con.execute("UPDATE alertas_peligro SET estado=?, respondido=?, enviados=? WHERE id=?",
                    (estado, ahora().isoformat(timespec="seconds"), enviados, aid))
    if estado == "enviada":
        n = int(enviados or 0)
        enviar_o_guardar(f"🆘 Avisaste a {n} contacto{'s' if n != 1 else ''} con tu ubicación. "
                         "Si puedes, llama al <b>911</b>.")
    elif fila["estado"] == "pendiente":
        enviar_o_guardar("👍 Marcaste que estás bien. No se avisó a nadie.")
    return True


# ── Fotos (pizarra, cuaderno, hoja de tareas) ──

PEDIDO_FOTO = (
    "Transcribe TODO el texto que se lee en esta imagen, tal cual y en orden, respetando fechas, horas, "
    "números, nombres de materias y nombres de personas. Si es una pizarra, un cuaderno, una hoja de tareas, "
    "un horario, un calendario o una captura de pantalla, copia su contenido completo. No resumas ni inventes. "
    "Al final agrega una línea que empiece con 'Descripción:' y diga en una oración qué es la imagen."
)


def _imagen_para_ia(ruta: Path) -> tuple[bytes, str]:
    """La foto en JPEG de máximo 1600 px: suficiente para leer letra de pizarra y mucho más rápida."""
    try:
        from PIL import Image, ImageOps
        with Image.open(ruta) as im:
            im = ImageOps.exif_transpose(im).convert("RGB")
            im.thumbnail((1600, 1600))
            salida = io.BytesIO()
            im.save(salida, "JPEG", quality=88)
            return salida.getvalue(), "image/jpeg"
    except Exception:
        tipo = {".png": "image/png", ".webp": "image/webp"}.get(ruta.suffix.lower(), "image/jpeg")
        return ruta.read_bytes(), tipo


def leer_imagen(ruta: Path) -> str:
    datos, tipo = _imagen_para_ia(ruta)
    b64 = base64.b64encode(datos).decode()
    ia = CFG["ia"]
    if str(ia.get("proveedor", "claude")).lower() in ("ollama", "gemini"):  # con Gemini, las fotos se leen en la laptop
        pedido = {
            "model": ia.get("ollama_vision") or "qwen2.5vl:3b", "stream": False,
            "options": {"temperature": 0.1, "num_ctx": int(ia.get("ollama_contexto") or 8192)},
            "messages": [{"role": "user", "content": PEDIDO_FOTO, "images": [b64]}],
        }
        req = urllib.request.Request(ia["ollama_url"].rstrip("/") + "/api/chat", data=json.dumps(pedido).encode(),
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=1200) as r:
                return json.load(r)["message"]["content"].strip()
        except urllib.error.HTTPError as ex:
            detalle = ex.read().decode("utf-8", "replace")
            if ex.code == 404 or "not found" in detalle:
                raise ModeloFaltante(pedido["model"]) from ex
            raise
    import anthropic
    cliente = anthropic.Anthropic(api_key=ia.get("claude_api_key") or None)
    msg = cliente.messages.create(
        model=ia["claude_modelo"], max_tokens=2000, temperature=0,
        messages=[{"role": "user", "content": [
            {"type": "image", "source": {"type": "base64", "media_type": tipo, "data": b64}},
            {"type": "text", "text": PEDIDO_FOTO}]}],
    )
    return "".join(getattr(b, "text", "") for b in msg.content).strip()


class ModeloFaltante(RuntimeError):
    pass


def procesar_foto(ruta: Path, meta: dict) -> int:
    meta_ruta = ruta.with_suffix(".json")
    inicio = (datetime.fromtimestamp(float(meta["inicio_ms"]) / 1000, TZ)
              if meta.get("inicio_ms") else ahora())
    pie = str(meta.get("texto") or "").strip()
    t0 = time.time()
    try:
        leido = leer_imagen(ruta)
    except ModeloFaltante as ex:
        if _intentos.get(ruta.name, 0) == 0:
            enviar_o_guardar(f"📷 Para leer fotos falta el modelo de visión en tu laptop. Abre PowerShell y escribe:\n"
                             f"<code>ollama pull {e(ex.args[0])}</code>\nLa foto queda guardada y la leo apenas esté.")
        raise
    log.info("Foto %s leída en %.0f s", ruta.name, time.time() - t0)

    contenido = leido + (f"\n\nLo que {CFG['usuario']['nombre']} escribió junto a la foto: {pie}" if pie else "")
    try:
        info = extraer(contenido, inicio, None, "foto")
        ia_ok = True
    except Exception as ex:
        log.warning("La IA falló con la foto (%s); guardo lo que se leyó", ex)
        info = normalizar({"titulo": "Foto guardada", "resumen": leido[:200]})
        ia_ok = False

    carpeta = NOTAS / "fotos"
    carpeta.mkdir(parents=True, exist_ok=True)
    destino = carpeta / f"{inicio:%Y-%m-%d %H%M%S}{ruta.suffix.lower()}"
    n = 1
    while destino.exists():
        n += 1
        destino = carpeta / f"{inicio:%Y-%m-%d %H%M%S}-{n}{ruta.suffix.lower()}"
    ruta.replace(destino)
    cid = guardar_captura(archivo=ruta.name, origen="foto", inicio=inicio, dur=None, lat=None, lon=None, lugar=None,
                          info=info, transcripcion=contenido or None, ia_ok=ia_ok,
                          adjunto=destino.relative_to(NOTAS).as_posix())
    _limpiar(meta_ruta)
    actualizar_notas(inicio.date())
    enviar_o_guardar(mensaje_captura(cid))
    return cid


# ════════════════════════════ Sesiones largas (clase y reunión) ════════════════════════════
# El teléfono (modo reunión) y la laptop (modo clase) mandan la grabación en partes de ~10 min.
# Cada parte se transcribe apenas llega; cuando llega la última, se analiza todo junto.

TIPOS_SESION = {"clase": "Clase", "reunion": "Reunión"}
ETIQUETA_ORIGEN = {"texto": "Nota escrita", "voz": "Nota de voz", "foto": "Foto",
                   "anuncio": "Anuncio de Classroom", **TIPOS_SESION}
PALABRAS_POR_BLOQUE = 1100  # lo que la IA analiza de una vez (~8 min de habla)


def _clave_segura(clave: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "_", str(clave or ""))[:60] or f"s{int(time.time())}"


def tipo_laptop() -> str:
    """Lo que graba el modo de la laptop: lo último que elegiste (panel), o `tipo_laptop` de config.toml."""
    for t in (estado_get("clase_tipo"), CFG["sesiones"].get("tipo_laptop")):
        if t in TIPOS_SESION:
            return t
    return "clase"


def procesar_parte(ruta: Path, meta: dict) -> int | None:
    s = meta["sesion"]
    clave = _clave_segura(s.get("clave"))
    tipo = s.get("tipo") if s.get("tipo") in TIPOS_SESION else "reunion"
    n = max(1, int(s.get("parte") or 1))
    final = bool(s.get("final"))
    nombre = (str(s.get("nombre") or "").strip() or None)
    inicio_ms = int(meta.get("inicio_ms") or time.time() * 1000)
    dur = float(meta.get("duracion_s") or 0)
    lat, lon = ubicacion_de(meta)
    inicio_iso = datetime.fromtimestamp(inicio_ms / 1000, TZ).isoformat(timespec="seconds")

    with closing(db()) as con, con:
        fila = con.execute("SELECT * FROM sesiones WHERE clave=?", (clave,)).fetchone()
        if fila is None:
            con.execute("INSERT INTO sesiones(clave, tipo, nombre, inicio, lat, lon, actualizado) "
                        "VALUES(?,?,?,?,?,?,?)", (clave, tipo, nombre, inicio_iso, lat, lon, ahora().isoformat()))
            fila = con.execute("SELECT * FROM sesiones WHERE clave=?", (clave,)).fetchone()
        elif inicio_iso < fila["inicio"]:
            con.execute("UPDATE sesiones SET inicio=? WHERE id=?", (inicio_iso, fila["id"]))
        sid = fila["id"]
        if fila["estado"] == "lista":  # ya se cerró (parte repetida que llegó tarde)
            _limpiar(ruta, ruta.with_suffix(".json"))
            return fila["captura_id"]
        if nombre and not fila["nombre"]:
            con.execute("UPDATE sesiones SET nombre=? WHERE id=?", (nombre, sid))
        if lat is not None and fila["lat"] is None:
            con.execute("UPDATE sesiones SET lat=?, lon=? WHERE id=?", (lat, lon, sid))
        con.execute("INSERT OR IGNORE INTO sesion_partes(sesion_id, n, inicio_ms, duracion) VALUES(?,?,?,?)",
                    (sid, n, inicio_ms, dur))
        if final:
            fin = datetime.fromtimestamp(inicio_ms / 1000 + dur, TZ).isoformat(timespec="seconds")
            con.execute("UPDATE sesiones SET partes_total=?, fin=? WHERE id=?", (n, fin, sid))
        ya = con.execute("SELECT texto FROM sesion_partes WHERE sesion_id=? AND n=?", (sid, n)).fetchone()

    if ya["texto"] is None:
        t0 = time.time()
        texto = transcribir(ruta, inicio_ms=inicio_ms, base_ms=inicio_ms, multimedia=tramos_multimedia(meta))
        log.info("%s %s · parte %d transcrita (%s de audio) en %.0f s",
                 TIPOS_SESION[tipo], clave, n, duracion(dur), time.time() - t0)
        with closing(db()) as con, con:
            con.execute("UPDATE sesion_partes SET texto=?, duracion=? WHERE sesion_id=? AND n=?",
                        (texto, dur, sid, n))
            con.execute("UPDATE sesiones SET actualizado=? WHERE id=?", (ahora().isoformat(), sid))

    _archivar_audio(ruta)
    return cerrar_sesion_si_esta_completa(sid)


def _archivar_audio(ruta: Path) -> None:
    meta_ruta = ruta.with_suffix(".json")
    if CFG["notas"].get("guardar_audio"):
        AUDIOS.mkdir(parents=True, exist_ok=True)
        ruta.replace(AUDIOS / ruta.name)
        _limpiar(meta_ruta)
    else:
        _limpiar(ruta, meta_ruta)


def cerrar_sesion_si_esta_completa(sid: int, forzar: bool = False) -> int | None:
    with closing(db()) as con:
        ses = con.execute("SELECT * FROM sesiones WHERE id=?", (sid,)).fetchone()
        listas = con.execute("SELECT count(*) FROM sesion_partes WHERE sesion_id=? AND texto IS NOT NULL",
                             (sid,)).fetchone()[0]
    if ses["estado"] == "lista":
        return ses["captura_id"]
    if not forzar and (not ses["partes_total"] or listas < ses["partes_total"]):
        return None  # todavía faltan partes por llegar o por transcribir
    return cerrar_sesion(sid)


def _bloques(texto: str, palabras: int = PALABRAS_POR_BLOQUE) -> list[str]:
    p = texto.split()
    return [" ".join(p[i:i + palabras]) for i in range(0, len(p), palabras)]


def extraer_largo(texto: str, inicio: datetime, lugar: str | None, tipo: str, nombre: str | None) -> dict:
    """Analiza una transcripción larga por bloques y une el resultado."""
    bloques = _bloques(texto)
    infos = []
    for i, b in enumerate(bloques, 1):
        contexto = f"Este es el bloque {i} de {len(bloques)} de la transcripción." if len(bloques) > 1 else None
        if nombre:
            contexto = f"Nombre de la {TIPOS_SESION[tipo].lower()}: {nombre}. " + (contexto or "")
        infos.append(extraer(b, inicio, lugar, tipo, contexto))
        log.info("%s · bloque %d de %d analizado", TIPOS_SESION[tipo], i, len(bloques))

    unido = {
        "titulo": infos[0]["titulo"], "resumen": infos[0]["resumen"],
        "tareas": [t for i in infos for t in i["tareas"]][:30],
        "datos": [d for i in infos for d in i["datos"]][:30],
        "ideas": [d for i in infos for d in i["ideas"]][:20],
        "importancia": max(i["importancia"] for i in infos),
    }
    if len(infos) > 1:
        resumenes = "\n".join(f"- {i['titulo']}: {i['resumen']}" for i in infos)
        try:
            r = _json_de(llamar_ia(
                "Escribe en español el título y el resumen de una grabación larga a partir de los resúmenes "
                "de sus partes. Responde solo JSON: {\"titulo\": \"máximo 8 palabras\", \"resumen\": "
                "\"3 a 5 oraciones con lo más importante\"}",
                f"Tipo: {TIPOS_SESION[tipo]}" + (f" ({nombre})" if nombre else "") + f"\nPartes:\n{resumenes}"))
            unido["titulo"] = str(r.get("titulo") or unido["titulo"]).strip()[:80]
            unido["resumen"] = str(r.get("resumen") or unido["resumen"]).strip()[:1200]
        except Exception as ex:
            log.warning("No pude escribir el resumen general (%s); uso el de la primera parte", ex)
    return pulir(unido, texto)


# ════════════════════════════ Crónica (la grabación contada como una charla) ════════════════════════════

PALABRAS_POR_BLOQUE_CRONICA = 1200  # lo que se narra de una vez (~9 min de habla)


def _bloques_marcados(texto: str, palabras: int) -> list[str]:
    """Como _bloques, pero sin partir por la mitad una marca como "[silencio de 2 min]"."""
    piezas = re.findall(r"\[[^\]]+\]|\S+", texto)
    return [" ".join(piezas[i:i + palabras]) for i in range(0, len(piezas), palabras)]


def _prompt_cronica(tipo: str) -> str:
    nombre = CFG["usuario"]["nombre"]
    cosa = "clase" if tipo == "clase" else "reunión o conversación"
    return f"""Eres Eco, el asistente de memoria de {nombre}. {nombre} te dejó escuchar una {cosa} y ahora quiere que
se la cuentes tú, platicándosela, como si hubieras estado ahí y se lo contaras después a alguien que no
alcanzó a oírla. No quiere puntos sueltos ni una lista: quiere entender qué pasó, sin haberla escuchado.

Recibes la transcripción automática de una parte de la grabación. Trae marcas: "[20:41]" es la hora real
en que se dijo lo que sigue, y "[silencio de 45 s]" es una pausa en la que nadie habló. "[sonaba un video o
música]" es un tramo en que sonó un video, música o un juego del teléfono de {nombre}: Eco lo dejó fuera a
propósito. Si la ves, menciónala una sola vez y breve ("Aquí sonó un video en tu teléfono y Eco no lo anotó.")
sin inventar qué decía.

CÓMO ESCRIBIR
- Cuéntalo en prosa, en párrafos, de tú a tú con {nombre}, con un tono natural y cálido ("Al principio…",
  "Después alguien preguntó si…", "Ahí se empezó a hablar de…"). Nada de viñetas, tablas ni resúmenes
  telegráficos.
- Sigue el orden en que pasó todo. Cada vez que cambie el tema, empieza con una línea de título corta con
  "### " y, entre paréntesis, la hora aproximada: "### Plan para el proyecto (20:41)". Debajo, explica TODO lo
  que se habló de ese tema: qué se planteó, los argumentos, los ejemplos, las cifras, las fechas, los nombres,
  las dudas, los desacuerdos y en qué quedaron. Si alguien explicó un concepto, explícalo completo con tus
  palabras, de modo que se entienda sin haber oído la grabación.
- No resumas por encima ni dejes temas fuera: mientras haya contenido, el texto debe ser casi tan completo
  como lo dicho. Si en un tramo casi no se dijo nada, basta una frase.
- Los silencios cuéntalos donde ocurrieron y con naturalidad: "Hubo un momento de silencio de casi un
  minuto." o "Durante unos ocho minutos no se escuchó a nadie hablar." Si la pausa fue en medio de un tema,
  dilo ahí. Una pausa corta de un par de segundos no merece mención.
- Los compromisos, fechas y acuerdos van dentro de la narración, con naturalidad: "Quedaron en que el viernes
  cada quien trae su parte."

HONESTIDAD
- La transcripción no distingue voces. No inventes quién dijo qué: usa "alguien", "una persona", "la otra
  persona" y, solo si se deduce claramente, "el profesor", o el nombre si lo dicen ("gracias, Carlos"). Si se
  nota que habla {nombre}, di que fuiste tú o que fue {nombre}.
- La transcripción automática se equivoca. Corrige una palabra solo si el contexto lo deja claro. Si un
  tramo no se entiende o no tiene sentido, dilo: "Aquí la grabación no se entiende bien; parece que hablaban
  de…" en vez de inventar. Nunca inventes datos, cifras, nombres ni conversaciones que no estén.
- Nunca escribas contraseñas, códigos de verificación ni números de tarjeta: di que los dictaron, sin ponerlos.

FORMATO
- Español. Solo los títulos "### " y los párrafos. Sin introducción general, sin conclusión final y sin
  explicar lo que haces (el resumen general se pone aparte).
- Si te doy "Lo que ya se contó antes", continúa desde ahí sin saludar, sin repetir y sin volver a abrir
  lo que ya está contado. Si el tema continúa, sigue el párrafo sin un título nuevo."""


def _limpiar_cronica(t: str) -> str:
    t = re.sub(r"<think>.*?</think>", "", t or "", flags=re.S)
    t = re.sub(r"^```[a-z]*\s*|\s*```$", "", t.strip())
    return t.strip()


def narrar_largo(texto: str, inicio: datetime, tipo: str, nombre: str | None) -> str:
    """La IA cuenta la grabación completa, bloque por bloque, con el hilo de lo anterior."""
    bloques = _bloques_marcados(texto, PALABRAS_POR_BLOQUE_CRONICA)
    sistema = _prompt_cronica(tipo)
    partes, previo, fallos = [], "", 0
    for i, b in enumerate(bloques, 1):
        lineas = [f"Empezó: {fecha_larga(inicio.date())}, {inicio:%H:%M} ({CFG['notas']['zona_horaria']})."]
        if nombre:
            lineas.append(f"Nombre de la {TIPOS_SESION[tipo].lower()}: {nombre}.")
        lineas.append(f"Esta es la parte {i} de {len(bloques)}.")
        if previo:
            lineas += ["", "Lo que ya se contó antes (solo para que sigas el hilo, no lo repitas):", previo]
        lineas += ["", "Transcripción de esta parte:", b]
        try:
            t = _limpiar_cronica(llamar_ia(sistema, "\n".join(lineas), json_mode=False, max_tokens=4000))
        except Exception as ex:
            log.warning("No pude narrar la parte %d de %d (%s)", i, len(bloques), ex)
            t = ""
        if t:
            partes.append(t)
            previo = t[-900:]
        else:
            fallos += 1
            partes.append("### (Parte sin narrar)\n\nNo pude contar esta parte con la IA; lo que se dijo está en la "
                          "transcripción literal.")
        log.info("%s · crónica: parte %d de %d", TIPOS_SESION[tipo], i, len(bloques))
    return "" if fallos == len(bloques) else "\n\n".join(partes)


def _lista_puntos(r: dict) -> list[str]:
    salida = []
    for x in r.get("puntos") or []:
        t = re.sub(r"^[\s•\-–*\d.)]+", "", str(x or "")).strip()
        if len(t) >= 8 and t.lower() not in (p.lower() for p in salida):
            salida.append(t[:240])
    return salida


def puntos_clave_largo(texto: str, tipo: str, nombre: str | None, maximo: int = 8) -> list[str]:
    """Los puntos clave de una grabación larga: por bloques de la transcripción y, si son varios, una pasada
    final que junta lo importante sin repetir. Si la IA falla devuelve [] (la crónica se entrega igual)."""
    usuario = CFG["usuario"]["nombre"]
    cosa = "clase" if tipo == "clase" else "reunión o conversación"
    sistema = (
        f"Eres Eco, el asistente de memoria de {usuario}. Lees la transcripción automática de una {cosa} y sacas "
        "sus PUNTOS CLAVE: lo que de verdad importa recordar (decisiones, acuerdos, compromisos con fecha o responsable, "
        "cifras, nombres, plazos, dudas que quedaron abiertas y conclusiones). Cada punto es una frase completa y concreta "
        "de máximo 25 palabras, en español. No repitas puntos, no escribas relleno ni frases como \"se habló de\". "
        "La transcripción no distingue voces: no inventes quién dijo qué. No inventes nada que no esté. Nunca escribas "
        "contraseñas ni números de tarjeta. Responde solo JSON: {\"puntos\": [\"...\", \"...\"]}")
    contexto = f"Nombre de la {TIPOS_SESION[tipo].lower()}: {nombre}.\n" if nombre else ""
    bloques = _bloques(texto)
    por_bloque = maximo if len(bloques) == 1 else 4
    todos: list[str] = []
    for i, b in enumerate(bloques, 1):
        try:
            r = _json_de(llamar_ia(
                sistema, f"{contexto}Bloque {i} de {len(bloques)}. Da entre 2 y {por_bloque} puntos clave.\n\n{b}"))
            todos += [t for t in _lista_puntos(r) if t.lower() not in (p.lower() for p in todos)]
        except Exception as ex:
            log.warning("No pude sacar los puntos clave del bloque %d de %d (%s)", i, len(bloques), ex)
        log.info("%s · puntos clave: bloque %d de %d", TIPOS_SESION[tipo], i, len(bloques))
    if len(bloques) == 1 or len(todos) <= maximo:
        return todos[:maximo]
    try:  # una sola pasada para dejar lo más importante de toda la grabación, en el orden en que pasó
        lista = "\n".join(f"- {t}" for t in todos[:60])
        r = _json_de(llamar_ia(
            sistema, f"{contexto}Estos son los puntos clave de cada parte, en orden. Junta los de toda la grabación en "
                     f"un máximo de {maximo}, sin repetir, conservando el orden y los datos concretos:\n{lista}"))
        junto = _lista_puntos(r)
        return junto[:maximo] if junto else todos[:maximo]
    except Exception as ex:
        log.warning("No pude juntar los puntos clave (%s); dejo los primeros", ex)
        return todos[:maximo]


def texto_puntos_clave(puntos: list[str]) -> str:
    """Los puntos como párrafos sueltos: así se ven bien en el panel, en Telegram y en la app."""
    return "### Puntos clave\n\n" + "\n\n".join(f"• {p}" for p in puntos)


def cerrar_sesion(sid: int) -> int:
    with closing(db()) as con, con:
        ses = con.execute("SELECT * FROM sesiones WHERE id=?", (sid,)).fetchone()
        partes = con.execute("SELECT * FROM sesion_partes WHERE sesion_id=? ORDER BY n", (sid,)).fetchall()
        con.execute("UPDATE sesiones SET estado='procesando', actualizado=? WHERE id=?", (ahora().isoformat(), sid))
    tipo, nombre = ses["tipo"], ses["nombre"]
    etiqueta = TIPOS_SESION[tipo]
    inicio = datetime.fromisoformat(ses["inicio"])
    dur = sum(p["duracion"] or 0 for p in partes)
    texto = "\n\n".join(p["texto"] for p in partes if p["texto"])
    lugar = lugar_de(ses["lat"], ses["lon"])
    faltan = [str(p["n"]) for p in partes if p["texto"] is None]
    log.info("Analizando %s %s (%s, %d partes)…", etiqueta.lower(), ses["clave"], duracion(dur), len(partes))

    ia_ok = True
    cronica = None
    puntos: list[str] = []
    quiere_cronica = bool(CFG["sesiones"].get(f"cronica_{tipo}", tipo == "reunion"))
    limpio = sin_marcas_largas(texto)  # sin "[20:41]" ni "[silencio de …]": así lo analiza la IA de siempre
    if len(limpio.split()) < 20:
        info = normalizar({"titulo": f"{etiqueta} sin voz clara",
                           "resumen": "Casi no se escuchó voz en esta grabación."})
    else:
        try:
            with despierta():
                info = extraer_largo(limpio, inicio, lugar, tipo, nombre)
                if quiere_cronica and len(limpio.split()) >= 60:
                    cronica = narrar_largo(texto, inicio, tipo, nombre) or None
                    if CFG["sesiones"].get("puntos_clave", True):
                        puntos = puntos_clave_largo(limpio, tipo, nombre)
        except Exception as ex:
            log.warning("La IA falló con la %s (%s); guardo la transcripción completa", etiqueta.lower(), ex)
            info = normalizar({"titulo": f"{etiqueta} sin analizar",
                               "resumen": "No pude analizarla con IA; la transcripción completa está en tus notas."})
            ia_ok = False
    info["resumen"] = info["resumen"][:1200]
    if ia_ok and quiere_cronica and cronica is None and len(limpio.split()) >= 60:
        info["resumen"] += " (No pude escribir la crónica con la IA; la transcripción literal está en tus notas.)"
    if puntos:  # van primero: lo más importante a la vista, y la crónica contada debajo
        cronica = texto_puntos_clave(puntos) + (f"\n\n{cronica}" if cronica else "")
    if nombre and not info["titulo"].lower().startswith(nombre.lower()):
        info["titulo"] = f"{nombre}: {info['titulo']}"[:90]
    if faltan:
        info["resumen"] += f" (No llegaron todas las partes: faltó la {', '.join(faltan)}.)"

    clave_cfg = "guardar_transcripcion_clase" if tipo == "clase" else "guardar_transcripcion_reunion"
    guardar = bool(CFG["sesiones"].get(clave_cfg, True)) or not ia_ok
    cid = guardar_captura(archivo=f"sesion:{ses['clave']}", origen=tipo, inicio=inicio, dur=dur,
                          lat=ses["lat"], lon=ses["lon"], lugar=lugar, info=info,
                          transcripcion=texto if guardar else None, ia_ok=ia_ok, cronica=cronica)
    with closing(db()) as con, con:
        con.execute("UPDATE sesiones SET estado='lista', captura_id=?, actualizado=? WHERE id=?",
                    (cid, ahora().isoformat(), sid))
        if not guardar:  # sin transcripción guardada, los pedazos tampoco se quedan
            con.execute("UPDATE sesion_partes SET texto='' WHERE sesion_id=?", (sid,))
    if guardar or cronica:
        escribir_transcripcion(cid)
    actualizar_notas(inicio.date())
    enviar_o_guardar(mensaje_captura(cid))
    if cronica and CFG["telegram"].get("token") and CFG["telegram"].get("chat_id"):
        for parte in mensajes_cronica(cronica):  # la crónica completa, en uno o varios mensajes
            enviar_o_guardar(parte)
            time.sleep(1.1)  # Telegram limita a ~1 mensaje por segundo en el mismo chat
    log.info("%s lista: %s%s%s", etiqueta, info["titulo"], " (con crónica)" if cronica else "",
             f" y {len(puntos)} puntos clave" if puntos else "")
    if notion_activo() and tipo in notion_tipos():  # los apuntes tardan: se arman aparte para no frenar la cola
        threading.Thread(target=_notion_en_segundo_plano, args=(cid,), daemon=True).start()
    return cid


def archivo_transcripcion(c) -> Path:
    ini = datetime.fromisoformat(c["inicio"])
    titulo = re.sub(r'[\\/:*?"<>|]', "", c["titulo"] or "")[:60].strip()
    return NOTAS / "transcripciones" / f"{ini:%Y-%m-%d %H%M} {titulo}.md"


def escribir_transcripcion(cid: int) -> None:
    with closing(db()) as con:
        c = con.execute("SELECT * FROM capturas WHERE id=?", (cid,)).fetchone()
    if not c or not (c["transcripcion"] or c["cronica"]):
        return
    ruta = archivo_transcripcion(c)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ini = datetime.fromisoformat(c["inicio"])
    cabeza = (f"# {c['titulo']}\n\n{fecha_larga(ini.date()).capitalize()}, {ini:%H:%M} · "
              f"{duracion(c['duracion'])}\n\n> {c['resumen']}\n\n---\n\n")
    if c["cronica"]:
        cuerpo = cabeza + f"## Lo que pasó\n\n{c['cronica']}\n"
        if c["transcripcion"]:
            cuerpo += ("\n---\n\n## Transcripción literal\n\n"
                       "*Con la hora y los silencios anotados entre corchetes.*\n\n"
                       f"{c['transcripcion']}\n")
    else:
        cuerpo = cabeza + f"{c['transcripcion']}\n"
    ruta.write_text(cuerpo, encoding="utf-8")


# ════════════════════════════ Notion (apuntes de cuaderno) ════════════════════════════
# Al terminar una reunión, Eco arma una página de apuntes —resumen, puntos clave, apuntes por tema y lo que
# hay que hacer— y la crea en tu Notion. El token vive solo en config.toml (nunca en el repo).

NOTION_API = "https://api.notion.com/v1"
NOTION_VERSION = "2022-06-28"
NOTION_BLOQUES_POR_LLAMADA = 100   # el máximo que acepta Notion al crear o añadir bloques
NOTION_TEXTO_MAX = 1900            # Notion corta cada texto en 2000 caracteres


class NotionError(Exception):
    def __init__(self, mensaje: str, codigo: int = 0):
        super().__init__(mensaje)
        self.codigo = codigo


def notion_activo() -> bool:
    n = CFG.get("notion") or {}
    return bool(str(n.get("token") or "").strip() and str(n.get("destino") or "").strip())


def notion_tipos() -> list[str]:
    tipos = (CFG.get("notion") or {}).get("tipos")
    return [t for t in (tipos if isinstance(tipos, list) else ["reunion"]) if t in TIPOS_SESION]


def _notion_id(valor) -> str | None:
    """El ID de una base de datos o página de Notion, desde su dirección web o el ID suelto."""
    t = str(valor or "").strip().split("?")[0].split("#")[0].rstrip("/")
    m = re.search(r"([0-9a-fA-F]{8}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{12})$", t)
    return m.group(1).replace("-", "").lower() if m else None


def _notion(metodo: str, ruta: str, cuerpo: dict | None = None) -> dict:
    token = str((CFG.get("notion") or {}).get("token") or "").strip()
    datos = json.dumps(cuerpo).encode("utf-8") if cuerpo is not None else None
    for intento in range(4):
        pedido = urllib.request.Request(
            NOTION_API + ruta, data=datos, method=metodo,
            headers={"Authorization": f"Bearer {token}", "Notion-Version": NOTION_VERSION,
                     "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(pedido, timeout=30) as r:
                return json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as ex:
            try:
                detalle = str(json.loads(ex.read() or b"{}").get("message") or "")[:200]
            except Exception:
                detalle = ""
            if ex.code == 429 and intento < 3:  # Notion pide ir más despacio
                time.sleep(min(10.0, float(ex.headers.get("Retry-After") or 1)))
                continue
            if ex.code >= 500 and intento < 2:
                time.sleep(2)
                continue
            razon = {
                401: "El token de Notion no es válido: revisa [notion] token en config.toml.",
                403: "La integración no tiene permiso para crear páginas ahí.",
                404: "Notion no encuentra ese destino: abre la base de datos, toca ··· → Conexiones y añade tu integración.",
            }.get(ex.code) or f"Notion respondió con error {ex.code}" + (f": {detalle}" if detalle else ".")
            raise NotionError(razon, ex.code) from None
        except (urllib.error.URLError, TimeoutError, OSError):
            if intento < 2:
                time.sleep(2)
                continue
            raise NotionError("No pude conectarme con Notion (¿hay internet?).") from None
    raise NotionError("Notion no respondió.")


def _notion_destino() -> tuple[dict, str]:
    """Dónde se crean las páginas: (parent, nombre de la propiedad título). Acepta una base de datos o una página."""
    ident = _notion_id(CFG["notion"].get("destino"))
    if not ident:
        raise NotionError("No entiendo el destino de Notion: pega la dirección de la base de datos en [notion] destino.")
    try:
        bd = _notion("GET", f"/databases/{ident}")
        titulo = next((k for k, v in (bd.get("properties") or {}).items() if v.get("type") == "title"), "Name")
        return {"database_id": ident}, titulo
    except NotionError as ex:
        if ex.codigo not in (400, 404):
            raise
        try:
            _notion("GET", f"/pages/{ident}")   # no era una base de datos: ¿será una página?
            return {"page_id": ident}, "title"
        except NotionError:
            raise ex from None


def _rt(texto: str) -> list[dict]:
    return [{"type": "text", "text": {"content": str(texto or "")[:NOTION_TEXTO_MAX]}}]


def _bloque(tipo: str, texto: str = "", **extra) -> dict:
    return {"object": "block", "type": tipo, tipo: {"rich_text": _rt(texto), **extra}}


def _parrafos_largos(texto: str, tope: int = 95) -> list[dict]:
    """Un texto largo como párrafos de Notion (cada uno con su límite), cortando donde se pueda entre frases."""
    salida: list[dict] = []
    for bloque in re.split(r"\n\s*\n", texto or ""):
        bloque = bloque.strip()
        while bloque and len(salida) < tope:
            if len(bloque) <= NOTION_TEXTO_MAX:
                trozo, bloque = bloque, ""
            else:
                corte = max(bloque.rfind(". ", 0, NOTION_TEXTO_MAX), bloque.rfind(" ", 0, NOTION_TEXTO_MAX))
                corte = NOTION_TEXTO_MAX if corte < NOTION_TEXTO_MAX // 2 else corte + 1
                trozo, bloque = bloque[:corte], bloque[corte:].strip()
            salida.append(_bloque("paragraph", trozo))
    return salida


def _puntos_de_cronica(cronica: str | None) -> list[str]:
    """Los puntos clave que Eco puso al principio de la crónica (si los hay)."""
    if not cronica or not cronica.startswith("### Puntos clave"):
        return []
    primero = re.split(r"\n\s*\n###", cronica, maxsplit=1)[0]
    partes = re.split(r"\n\s*\n", primero)[1:]
    return [p.strip().removeprefix("•").strip() for p in partes if p.strip().startswith("•")]


def apuntes_cuaderno(texto: str, tipo: str, nombre: str | None, maximo_temas: int = 14) -> list[dict]:
    """Apuntes como de cuaderno: temas con frases cortas. [{"titulo": ..., "notas": [...]}]. [] si la IA falla."""
    usuario = CFG["usuario"]["nombre"]
    cosa = "clase" if tipo == "clase" else "reunión o conversación"
    sistema = (
        f"Eres Eco y tomas apuntes de cuaderno para {usuario} mientras escucha una {cosa}. Escribe como lo haría una "
        "persona ordenada a mano: por tema, con frases cortas y casi telegráficas (máximo 18 palabras), que se entiendan "
        "sin haber oído la grabación. Anota lo concreto: definiciones, pasos, cifras, fechas, nombres, acuerdos y quién "
        "queda a cargo si se dice. Sin relleno ni repeticiones. No inventes nada, ni quién dijo qué (la transcripción no "
        "separa voces). Nunca escribas contraseñas ni números de tarjeta. Responde solo JSON: "
        "{\"temas\": [{\"titulo\": \"2 a 6 palabras\", \"notas\": [\"...\", \"...\"]}]}. "
        "Entre 1 y 3 temas por bloque, con 2 a 5 notas cada uno.")
    contexto = f"Nombre de la {TIPOS_SESION[tipo].lower()}: {nombre}.\n" if nombre else ""
    bloques = _bloques(texto)
    temas: list[dict] = []
    for i, b in enumerate(bloques, 1):
        try:
            r = _json_de(llamar_ia(sistema, f"{contexto}Bloque {i} de {len(bloques)} de la transcripción.\n\n{b}"))
        except Exception as ex:
            log.warning("No pude tomar apuntes del bloque %d de %d (%s)", i, len(bloques), ex)
            continue
        for t in r.get("temas") or []:
            if not isinstance(t, dict):
                continue
            titulo = re.sub(r"\s+", " ", str(t.get("titulo") or "")).strip()[:80]
            notas = [re.sub(r"^[\s•\-–*\d.)]+", "", str(n or "")).strip()[:220] for n in (t.get("notas") or [])]
            notas = [n for n in notas if len(n) >= 6][:5]
            if not titulo or not notas:
                continue
            if temas and temas[-1]["titulo"].lower() == titulo.lower():   # el mismo tema que sigue en el bloque siguiente
                temas[-1]["notas"] += [n for n in notas if n not in temas[-1]["notas"]]
            else:
                temas.append({"titulo": titulo, "notas": notas})
        log.info("%s · apuntes: bloque %d de %d", TIPOS_SESION[tipo], i, len(bloques))
    return temas[:maximo_temas]


def notion_contenido(cid: int) -> tuple[str, list[dict]]:
    """El título y los bloques de la página de apuntes de una grabación."""
    with closing(db()) as con:
        c = con.execute("SELECT * FROM capturas WHERE id=?", (cid,)).fetchone()
        its = items_de(con, cid)
    if not c:
        raise NotionError("No encuentro esa grabación.")
    cfg = CFG.get("notion") or {}
    tipo = c["origen"] if c["origen"] in TIPOS_SESION else "reunion"
    ini = datetime.fromisoformat(c["inicio"])
    titulo = f"{ini.day} {MESES[ini.month - 1][:3]} · {c['titulo'] or TIPOS_SESION[tipo]}"
    texto = sin_marcas_largas(c["transcripcion"] or "")
    hay_voz = len(texto.split()) >= 60

    cabeza = [f"{fecha_larga(ini.date()).capitalize()}, {ini:%H:%M}"]
    if c["duracion"]:
        minutos = max(1, round(c["duracion"] / 60))
        cabeza.append(f"{minutos // 60} h {minutos % 60} min" if minutos >= 60 else f"{minutos} min")
    cabeza.append(TIPOS_SESION[tipo])
    if c["lugar"]:
        cabeza.append(f"📍 {c['lugar']}")
    bloques = [_bloque("callout", " · ".join(cabeza), icon={"type": "emoji", "emoji": "📅"})]
    if c["resumen"]:
        bloques += [_bloque("heading_2", "Resumen"), _bloque("paragraph", c["resumen"])]

    puntos = _puntos_de_cronica(c["cronica"])
    if not puntos and hay_voz:
        try:
            puntos = puntos_clave_largo(texto, tipo, None)
        except Exception as ex:
            log.warning("No pude sacar los puntos clave para Notion (%s)", ex)
    if puntos:
        bloques += [_bloque("heading_2", "Puntos clave")] + [_bloque("bulleted_list_item", p) for p in puntos]

    if hay_voz:
        apuntes = apuntes_cuaderno(texto, tipo, None)
        if apuntes:
            bloques.append(_bloque("heading_2", "Apuntes"))
            for t in apuntes:
                bloques.append(_bloque("heading_3", t["titulo"]))
                bloques += [_bloque("bulleted_list_item", n) for n in t["notas"]]

    tareas = [i for i in its if i["tipo"] == "tarea"]
    if tareas:
        bloques.append(_bloque("heading_2", "Para hacer"))
        for t in tareas:
            cuando = _cuando_tarea(t)
            bloques.append(_bloque("to_do", t["texto"] + (f" — {cuando}" if cuando else ""), checked=bool(t["hecho"])))
    for tipo_item, encabezado in (("dato", "Datos para recordar"), ("idea", "Ideas")):
        lista = [i for i in its if i["tipo"] == tipo_item]
        if lista:
            bloques += [_bloque("heading_2", encabezado)] + [_bloque("bulleted_list_item", i["texto"]) for i in lista]

    if cfg.get("incluir_cronica") and c["cronica"]:
        hijos: list[dict] = []
        for b in re.split(r"\n\s*\n", c["cronica"]):
            b = b.strip()
            if b.startswith("###"):
                encabezado, _, resto = b.removeprefix("###").strip().partition("\n")
                hijos.append(_bloque("heading_3", encabezado))
                b = resto.strip()
            hijos += _parrafos_largos(b, 95 - len(hijos)) if b else []
        bloques.append(_bloque("toggle", "Lo que pasó, contado paso a paso", children=hijos[:95]))
    if cfg.get("incluir_transcripcion") and c["transcripcion"]:
        bloques.append(_bloque("toggle", "Transcripción literal", children=_parrafos_largos(c["transcripcion"])))
    return titulo, bloques


def notion_enviar(cid: int, forzar: bool = False) -> str:
    """Crea la página de apuntes en Notion y devuelve su dirección. Si ya se envió, devuelve la de siempre."""
    if not notion_activo():
        raise NotionError("Notion no está conectado: falta [notion] token y destino en config.toml.")
    previo = estado_get(f"notion:{cid}")
    if previo and not forzar:
        return previo
    titulo, bloques = notion_contenido(cid)
    parent, propiedad = _notion_destino()
    pagina = _notion("POST", "/pages", {
        "parent": parent, "icon": {"type": "emoji", "emoji": "📓"},
        "properties": {propiedad: {"title": _rt(titulo[:200])}},
        "children": bloques[:NOTION_BLOQUES_POR_LLAMADA]})
    url = str(pagina.get("url") or "")
    estado_set(f"notion:{cid}", url or "enviado")   # desde aquí la página ya existe: no se vuelve a crear sola
    resto = bloques[NOTION_BLOQUES_POR_LLAMADA:]
    try:
        for i in range(0, len(resto), NOTION_BLOQUES_POR_LLAMADA):
            _notion("PATCH", f"/blocks/{pagina['id']}/children", {"children": resto[i:i + NOTION_BLOQUES_POR_LLAMADA]})
    except NotionError as ex:
        raise NotionError(f"La página se creó, pero faltó parte del contenido ({ex}). Ábrela aquí: {url}") from None
    log.info("Apuntes enviados a Notion: %s", titulo)
    return url


def _notion_en_segundo_plano(cid: int, forzar: bool = False) -> None:
    """Manda los apuntes a Notion sin detener a Eco (la IA y la red tardan) y te cuenta cómo salió por Telegram."""
    with _de_fondo():
        _notion_enviar_y_avisar(cid, forzar)


_fondo = {"n": 0}


@contextmanager
def _de_fondo():
    """Algo que Eco hace aparte de la cola (apuntes de Notion, una respuesta del chat): /api/estado lo cuenta."""
    _fondo["n"] += 1
    try:
        yield
    finally:
        _fondo["n"] -= 1


def _notion_enviar_y_avisar(cid: int, forzar: bool) -> None:
    try:
        with closing(db()) as con:
            c = con.execute("SELECT titulo FROM capturas WHERE id=?", (cid,)).fetchone()
        nombre = e(c["titulo"]) if c else "tu grabación"
        url = notion_enviar(cid, forzar)
        enviar_o_guardar(f"📓 Tus apuntes de «{nombre}» ya están en Notion:\n{e(url)}" if url.startswith("http")
                         else f"📓 Tus apuntes de «{nombre}» ya están en Notion.")
    except NotionError as ex:
        log.warning("No pude enviar a Notion: %s", ex)
        enviar_o_guardar(f"📓 No pude mandar los apuntes a Notion: {e(str(ex))}\nCuando lo arregles, escribe /notion para reintentar.")
    except Exception:
        log.exception("Error inesperado enviando a Notion")
        enviar_o_guardar("📓 No pude mandar los apuntes a Notion (revisa el registro de Eco). Escribe /notion para reintentar.")


def notion_telegram(resto: str) -> str:
    """/notion: manda a Notion la última clase o reunión (o dice dónde quedó). «/notion otra» crea una copia nueva."""
    if not notion_activo():
        return ("📓 Notion no está conectado. En config.toml, sección [notion], pon tu token y la dirección de la "
                "base de datos (README, «Apuntes en Notion»), y reinicia Eco.")
    with closing(db()) as con:
        c = con.execute("SELECT id, titulo FROM capturas WHERE origen IN ('reunion','clase') ORDER BY inicio DESC LIMIT 1").fetchone()
    if not c:
        return "Todavía no hay ninguna clase o reunión grabada."
    previo = estado_get(f"notion:{c['id']}")
    otra = resto.strip().lower() in ("otra", "otra vez", "de nuevo", "copia")
    if previo and not otra:
        return (f"📓 «{e(c['titulo'])}» ya está en Notion:\n{e(previo)}\n\n"
                "Si quieres una copia nueva, escribe <code>/notion otra</code>.")
    threading.Thread(target=_notion_en_segundo_plano, args=(c["id"], otra), daemon=True).start()
    return f"📓 Armando tus apuntes de «{e(c['titulo'])}»… te aviso cuando estén en Notion (puede tardar unos minutos)."


def revisar_sesiones_abandonadas() -> None:
    """Si una sesión dejó de recibir partes hace 2 h (el teléfono se apagó, Eco se cerró), se cierra
    con lo que llegó para que no quede colgada."""
    limite = (ahora() - timedelta(hours=2)).isoformat()
    with closing(db()) as con:
        viejas = con.execute("SELECT id, clave FROM sesiones WHERE estado != 'lista' AND actualizado < ?",
                             (limite,)).fetchall()
    for v in viejas:
        if CLASE is not None and CLASE.clave_activa() == v["clave"]:
            continue
        with closing(db()) as con, con:  # para no volver a encolarla en cada vuelta del reloj
            con.execute("UPDATE sesiones SET actualizado=? WHERE id=?", (ahora().isoformat(), v["id"]))
        COLA.put(("cerrar_sesion", v["id"]))


def retomar_analisis_cortados() -> list[int]:
    """Al encender: una reunión que quedó «procesando» es un análisis que se cortó (Eco se cerró o se reinició a
    medias), porque nadie más la está analizando. Se retoma ya, en vez de esperar las 2 horas de las abandonadas.
    La transcripción ya está guardada: solo se rehace el análisis."""
    with closing(db()) as con:
        cortadas = [f["id"] for f in con.execute("SELECT id FROM sesiones WHERE estado='procesando' ORDER BY id")]
    for sid in cortadas:
        log.info("Retomo el análisis que se cortó (sesión %d)", sid)
        COLA.put(("cerrar_sesion", sid))
    return cortadas


def sesiones_en_curso() -> list[dict]:
    with closing(db()) as con:
        filas = con.execute(
            "SELECT s.*, (SELECT count(*) FROM sesion_partes p WHERE p.sesion_id=s.id) AS recibidas, "
            "(SELECT coalesce(sum(duracion),0) FROM sesion_partes p WHERE p.sesion_id=s.id) AS segundos "
            "FROM sesiones s WHERE s.estado != 'lista' ORDER BY s.inicio").fetchall()
    return [{"tipo": f["tipo"], "etiqueta": TIPOS_SESION.get(f["tipo"], "Sesión"), "nombre": f["nombre"],
             "estado": f["estado"], "partes": f["recibidas"], "segundos": f["segundos"], "inicio": f["inicio"],
             "terminada": f["partes_total"] is not None} for f in filas]


def _limpiar(*rutas: Path) -> None:
    for r in rutas:
        try:
            r.unlink(missing_ok=True)
        except OSError:
            pass


class despierta:
    """Mientras Eco procesa un audio, Windows no se suspende (no evita que la apagues tú)."""
    _kernel = getattr(getattr(__import__("ctypes"), "windll", None), "kernel32", None)

    def __enter__(self):
        if self._kernel:
            self._kernel.SetThreadExecutionState(0x80000000 | 0x00000001)  # CONTINUOUS | SYSTEM_REQUIRED
        return self

    def __exit__(self, *exc):
        if self._kernel:
            self._kernel.SetThreadExecutionState(0x80000000)
        return False


ESPERA_REINTENTO_S = 60
MAX_REINTENTOS = 6
_intentos: dict[str, int] = {}


def trabajador() -> None:
    while True:
        ruta = COLA.get()
        if isinstance(ruta, tuple):  # orden interna: ("cerrar_sesion", id)
            try:
                ESTADO["procesando"] = "sesión"
                cerrar_sesion_si_esta_completa(ruta[1], forzar=True)
            except Exception:
                log.exception("No pude cerrar la sesión %s", ruta[1])
            finally:
                ESTADO["procesando"] = None
                COLA.task_done()
            continue
        try:
            if ruta.exists():
                ESTADO["procesando"] = ruta.name
                with despierta():
                    procesar(ruta)
            _intentos.pop(ruta.name, None)
        except Exception as ex:
            # Lo más común es que se haya ido el internet (descarga de Whisper, IA en la nube).
            # El audio sigue en datos/entrada; se reintenta solo, cada vez esperando más.
            n = _intentos.get(ruta.name, 0) + 1
            _intentos[ruta.name] = n
            if n <= MAX_REINTENTOS:
                espera = ESPERA_REINTENTO_S * n
                log.warning("No pude procesar %s (%s). Reintento en %d s.", ruta.name, ex, espera)
                t = threading.Timer(espera, COLA.put, args=(ruta,))
                t.daemon = True
                t.start()
            else:
                log.exception("No pude procesar %s tras varios intentos; queda en datos/entrada "
                              "y se reintenta la próxima vez que enciendas Eco", ruta.name)
        finally:
            ESTADO["procesando"] = None
            COLA.task_done()


# ════════════════════════════ La fila (qué va primero) ════════════════════════════

MESES_CORTOS = ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic")
RE_HORA_NOMBRE = re.compile(r"(\d{8})_(\d{6})")


def _meta_de(ruta: Path) -> dict:
    try:
        meta = json.loads(ruta.with_suffix(".json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return meta if isinstance(meta, dict) else {}


def _cuando_de(ruta: Path, meta: dict) -> datetime | None:
    """Cuándo se grabó: lo que dice el teléfono, o la hora del nombre del archivo, o cuándo llegó."""
    try:
        if meta.get("inicio_ms"):
            return datetime.fromtimestamp(float(meta["inicio_ms"]) / 1000, TZ)
    except (TypeError, ValueError, OSError):
        pass
    m = RE_HORA_NOMBRE.search(ruta.name)
    if m:
        try:
            return datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S").replace(tzinfo=TZ)
        except ValueError:
            pass
    try:
        return datetime.fromtimestamp(ruta.stat().st_mtime, TZ)
    except OSError:
        return None


def _fila_tipo(ruta: Path, meta: dict) -> tuple[str, str]:
    """(tipo, cómo se llama): "reunion", "clase", "foto", "telegram" o "momento"."""
    sesion = meta.get("sesion") if isinstance(meta.get("sesion"), dict) else {}
    n = ruta.name.lower()
    if sesion.get("tipo") == "clase" or n.startswith("clase_"):
        return "clase", "Clase"
    if sesion or n.startswith("reu_"):
        return "reunion", "Reunión"
    if ruta.suffix.lower() in EXT_IMAGEN:
        return "foto", "Foto"
    if n.startswith("tg_"):
        return "telegram", "Nota de Telegram"
    return "momento", "Momento"


def _fila_item(rutas: list[Path], hoy: date) -> dict:
    primera = rutas[0]
    meta = _meta_de(primera)
    tipo, nombre = _fila_tipo(primera, meta)
    cuando = _cuando_de(primera, meta)
    segundos = 0.0
    for r in rutas:
        try:
            segundos += float((meta if r is primera else _meta_de(r)).get("duracion_s") or 0)
        except (TypeError, ValueError):
            pass
    dia = ""
    if cuando:
        d = cuando.date()
        dia = "" if d == hoy else "ayer" if d == hoy - timedelta(days=1) else f"{d.day} {MESES_CORTOS[d.month - 1]}"
    texto = nombre + (f" de las {cuando:%H:%M}" if cuando else "") + (f", {dia}" if dia else "")
    detalle = []
    if len(rutas) > 1:
        detalle.append(f"{len(rutas)} partes")
    if segundos >= 60:
        detalle.append(_dur_humana(segundos))
    elif segundos > 0:
        detalle.append(f"{round(segundos)} s")
    grupo = grupo_de(primera.name)
    return {"grupo": grupo, "tipo": tipo, "texto": texto, "detalle": " · ".join(detalle), "partes": len(rutas),
            "primero": COLA.es_primero(grupo)}


def api_fila() -> dict:
    """Lo que la laptop está procesando y lo que espera, en el orden en que va a ir (para elegir qué va primero)."""
    hoy = ahora().date()
    grupos: dict[str, list[Path]] = {}
    analisis = 0
    for x in COLA.lista():
        if isinstance(x, Path):
            grupos.setdefault(grupo_de(x.name), [])
            if x not in grupos[grupo_de(x.name)]:   # el mismo archivo dos veces (un reintento) cuenta una
                grupos[grupo_de(x.name)].append(x)
        else:
            analisis += 1   # cerrar una reunión o clase: el análisis final, sin archivo propio
    actual = ESTADO.get("procesando")
    procesando = None
    if actual == "sesión":
        procesando = {"texto": "Analizando una reunión o clase", "detalle": ""}
    elif actual:
        ruta = ENTRADA / actual
        procesando = _fila_item([ruta], hoy) if ruta.exists() else {"texto": actual, "detalle": ""}
        espera = len(grupos.get(grupo_de(actual), []))   # las otras partes de esa misma reunión, que esperan
        if espera:
            extra = "falta 1 parte" if espera == 1 else f"faltan {espera} partes"
            procesando["detalle"] = " · ".join(x for x in (procesando["detalle"], extra) if x)
    fila = [_fila_item(rutas, hoy) for rutas in grupos.values() if rutas]
    return {"ok": True, "procesando": procesando, "fila": fila, "analisis": analisis}


def api_fila_primero(grupo: str) -> dict:
    """Pone primero en la fila un momento, o una reunión o clase completa. Queda anotado en sus archivos, así que
    sigue primero aunque Eco se reinicie."""
    grupo = str(grupo or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}", grupo):   # un nombre de archivo sin extensión, nada más
        raise ValueError("grupo inválido")
    for x in COLA.lista():
        if isinstance(x, Path) and grupo_de(x.name) == grupo and x.exists():
            meta = _meta_de(x)
            if not meta.get("primero"):
                try:
                    x.with_suffix(".json").write_text(json.dumps({**meta, "primero": True}), encoding="utf-8")
                except OSError:
                    pass
    movidos = COLA.adelantar(grupo)
    log.info("Pusiste primero en la fila: %s (%d archivos)", grupo, movidos)
    return {**api_fila(), "movidos": movidos}


def descargar_modelo() -> None:
    """Baja el modelo de Whisper con calma, reintentando si el internet se corta."""
    modelo = CFG["whisper"]["modelo"]
    try:
        from faster_whisper.utils import download_model
    except ImportError:
        print("✕ Whisper no está instalado: ejecuta instalar.bat")
        return
    for intento in range(1, 31):
        try:
            print(f"\nDescargando Whisper '{modelo}' (intento {intento})… si se corta, sigue desde donde quedó.")
            ruta = download_model(modelo)
            print(f"\n✓ Modelo listo en {ruta}\n  Ya puedes encender Eco con iniciar.bat")
            return
        except KeyboardInterrupt:
            print("\nDescarga cancelada.")
            return
        except Exception as ex:
            print(f"  Se cortó ({ex.__class__.__name__}). Reintento en 15 s…")
            time.sleep(15)
    print("\n✕ No se pudo completar la descarga. Revisa tu internet y vuelve a intentarlo.")


def reloj() -> None:
    """Cada 30 s: manda recordatorios vencidos y, a sus horas, los tres avisos del día."""
    subir_hilo(2)   # los recordatorios llegan a tiempo aunque Whisper esté trabajando
    try:
        ajustar_avisos_sin_hora()
    except Exception:
        log.exception("No pude ajustar la hora de los avisos")
    while True:
        try:
            vaciar_salida()
            revisar_manana()
            revisar_mediodia()
            revisar_recordatorios()
            revisar_resumen()
            revisar_finanzas()
            revisar_sesiones_abandonadas()
            revisar_respaldo()
            revisar_salud()
        except Exception:
            log.exception("Error en el reloj")
        time.sleep(30)


def revisar_recordatorios() -> None:
    with closing(db()) as con:
        vencidos = con.execute(
            "SELECT * FROM items WHERE tipo='tarea' AND hecho=0 AND recordado=0 "
            "AND recordar_ts IS NOT NULL AND recordar_ts <= ? ORDER BY recordar_ts", (int(time.time()),)).fetchall()
    for it in vencidos:
        cuando = _cuando_tarea(it)
        ok = enviar(f"⏰ <b>Recordatorio</b>\n{e(it['texto'])}" + (f"\n<i>{e(cuando)}</i>" if cuando else "")
                    + f"\n\n<code>/hecho {it['id']}</code> cuando lo termines")
        if ok or not CFG["telegram"].get("chat_id"):
            with closing(db()) as con, con:
                con.execute("UPDATE items SET recordado=1 WHERE id=?", (it["id"],))


def revisar_resumen() -> None:
    actual = ahora()
    h, m = _hhmm(CFG["notas"].get("hora_resumen"), (20, 0))
    hoy = actual.date().isoformat()
    if (actual.hour, actual.minute) < (h, m) or estado_get("ultimo_resumen") == hoy:
        return
    texto = resumen_del_dia(actual.date()) or (
        f"🌙 <b>Tu día · {e(fecha_larga(actual.date()))}</b>\n\n"
        "Hoy no guardaste momentos y no tienes nada pendiente. 🎉")
    if enviar(texto) or not CFG["telegram"].get("chat_id"):
        estado_set("ultimo_resumen", hoy)


# ── Avisos de la mañana y del mediodía ──

_EXAMEN = re.compile(r"\b(examen(es)?|prueba|parcial|quiz|evaluacion|exposicion|presentacion|laboratorio|"
                     r"entrega|proyecto|test)\b")


def _linea_agenda(t, con_dia: bool) -> str:
    partes = []
    if con_dia and t["fecha"]:
        partes.append(fecha_corta(date.fromisoformat(t["fecha"])))
    if t["hora"]:
        partes.append(t["hora"])
    cuando = f"<i>{e(' · '.join(partes))}</i>  " if partes else ""
    enlace = f'  <a href="{e(t["enlace"])}">abrir</a>' if t["enlace"] else ""
    return f"• {cuando}{e(t['texto'])}{enlace}"


def agenda(d: date, manana: bool = True) -> str | None:
    """Lo que viene: vencidas, hoy, exámenes y entregas, y el resto de la semana."""
    hoy, fin = d.isoformat(), (d + timedelta(days=7)).isoformat()
    with closing(db()) as con:
        base = "SELECT * FROM items WHERE tipo='tarea' AND hecho=0 AND "
        orden = " ORDER BY fecha, hora IS NULL, hora, id"
        vencidas = con.execute(base + "fecha < ? AND fecha >= ?" + orden,
                               (hoy, (d - timedelta(days=21)).isoformat())).fetchall()
        de_hoy = con.execute(base + "fecha = ?" + orden, (hoy,)).fetchall()
        semana = con.execute(base + "fecha > ? AND fecha <= ?" + orden, (hoy, fin)).fetchall()
        sin_fecha = con.execute(base + "fecha IS NULL").fetchall()
    if not (vencidas or de_hoy or semana):
        return None
    importantes = [t for t in semana if _EXAMEN.search(_sin_acentos(t["texto"]))]
    ya = {t["id"] for t in importantes}
    resto = [t for t in semana if t["id"] not in ya]
    titulo = f"☀️ <b>Buenos días · {e(fecha_larga(d))}</b>" if manana else f"🗓️ <b>Lo que viene · {e(fecha_larga(d))}</b>"
    partes = [titulo]
    if de_hoy:
        partes += ["", "📌 <b>Para hoy</b>"] + [_linea_agenda(t, False) for t in de_hoy]
    if importantes:
        partes += ["", "📝 <b>Exámenes y entregas esta semana</b>"] + [_linea_agenda(t, True) for t in importantes]
    if resto:
        partes += ["", "🗓️ <b>El resto de la semana</b>"] + [_linea_agenda(t, True) for t in resto[:15]]
    if vencidas:
        partes += ["", "⚠️ <b>Se te pasaron</b>"] + [_linea_agenda(t, True) for t in vencidas[:8]]
        partes.append("<i>Si ya las hiciste: /hecho y el número (los ves en /pendientes).</i>")
    if sin_fecha:
        partes += ["", f"<i>Y {plural(len(sin_fecha), 'pendiente', 'pendientes')} sin fecha → /pendientes</i>"]
    return "\n".join(partes)


def plural(n: int, uno: str, varios: str) -> str:
    return f"{n} {uno if n == 1 else varios}"


def _linea_sin_fecha() -> list[str]:
    with closing(db()) as con:
        n = con.execute("SELECT count(*) FROM items WHERE tipo='tarea' AND hecho=0 AND fecha IS NULL").fetchone()[0]
    return ["", f"<i>Y {plural(n, 'pendiente', 'pendientes')} sin fecha → /pendientes</i>"] if n else []


def aviso_manana(d: date) -> str:
    return agenda(d, manana=True) or "\n".join(
        [f"☀️ <b>Buenos días · {e(fecha_larga(d))}</b>", "",
         "No tienes nada con fecha para hoy ni para esta semana. 🎉"] + _linea_sin_fecha())


def aviso_mediodia(d: date) -> str:
    """A mitad del día: lo que te falta hoy, lo de mañana y lo que se te pasó."""
    hoy, manana = d.isoformat(), (d + timedelta(days=1)).isoformat()
    with closing(db()) as con:
        base = "SELECT * FROM items WHERE tipo='tarea' AND hecho=0 AND "
        orden = " ORDER BY fecha, hora IS NULL, hora, id"
        de_hoy = con.execute(base + "fecha = ?" + orden, (hoy,)).fetchall()
        de_manana = con.execute(base + "fecha = ?" + orden, (manana,)).fetchall()
        vencidas = con.execute(base + "fecha < ? AND fecha >= ?" + orden,
                               (hoy, (d - timedelta(days=21)).isoformat())).fetchall()
    partes = [f"🕛 <b>Mediodía · {e(fecha_larga(d))}</b>", ""]
    if de_hoy:
        partes += ["📌 <b>Te falta hoy</b>"] + [_linea_agenda(t, False) for t in de_hoy]
    else:
        partes.append("No te queda nada con fecha para hoy. 🎉")
    if de_manana:
        partes += ["", "🗓️ <b>Mañana</b>"] + [_linea_agenda(t, False) for t in de_manana]
    if vencidas:
        partes += ["", "⚠️ <b>Se te pasaron</b>"] + [_linea_agenda(t, True) for t in vencidas[:8]]
    return "\n".join(partes + _linea_sin_fecha())


def _aviso_del_dia(clave: str, defecto: tuple[int, int], hasta: tuple[int, int], marca: str, armar) -> None:
    """Manda un aviso una vez al día. Si la laptop dormía a esa hora, llega al despertar (hasta la hora «hasta»)."""
    hora = str(CFG["notas"].get(clave) or "").strip()
    if not hora or hora.lower() in ("no", "off", "apagado"):
        return
    actual = ahora()
    hoy = actual.date().isoformat()
    if not _hhmm(hora, defecto) <= (actual.hour, actual.minute) < hasta or estado_get(marca) == hoy:
        return
    if enviar(armar(actual.date())) or not CFG["telegram"].get("chat_id"):
        estado_set(marca, hoy)
        # Las tareas de hoy sin hora ya salieron en el aviso: no hace falta otro mensaje por cada una.
        with closing(db()) as con, con:
            con.execute("UPDATE items SET recordado=1 WHERE tipo='tarea' AND hecho=0 AND fecha=? AND hora IS NULL",
                        (hoy,))


def revisar_manana() -> None:
    _aviso_del_dia("hora_manana", (8, 0), (12, 0), "ultimo_manana", aviso_manana)


def revisar_mediodia() -> None:
    noche = _hhmm(CFG["notas"].get("hora_resumen"), (20, 0))
    _aviso_del_dia("hora_mediodia", (12, 0), noche, "ultimo_mediodia", aviso_mediodia)


def ajustar_avisos_sin_hora() -> None:
    """Si cambiaste hora_recordatorio, las tareas con fecha y sin hora ya guardadas avisan a la hora nueva."""
    h, m = _hhmm(CFG["notas"].get("hora_recordatorio"), (8, 0))
    actual = ahora()
    with closing(db()) as con, con:
        for it in con.execute("SELECT id, fecha, recordar_ts FROM items WHERE tipo='tarea' AND hecho=0 AND recordado=0 "
                              "AND hora IS NULL AND recordar_ts IS NOT NULL AND fecha >= ?",
                              (actual.date().isoformat(),)).fetchall():
            d = date.fromisoformat(it["fecha"])
            aviso = datetime(d.year, d.month, d.day, h, m, tzinfo=TZ)
            if aviso > actual and int(aviso.timestamp()) != it["recordar_ts"]:
                con.execute("UPDATE items SET recordar_ts=? WHERE id=?", (int(aviso.timestamp()), it["id"]))


# ════════════════════════════ Pregúntale a Eco ════════════════════════════

PALABRAS_VACIAS = set("""a al algo alguien alguna algunas alguno algunos ante antes aqui asi aun cada como con contra
cual cuales cualquier cuando cuanto de del desde donde dos el ella ellas ello ellos en entre era eran es esa esas ese eso
esos esta estaba estan estar este esto estos fue fueron ha habia han has hasta hay la las le les lo los mas me mi mis
mucho muy nada ni no nos o otra otro para pero poco por porque pues que quien quienes se sea ser si sido sin sobre son
su sus tal tambien te tengo tiene tienen todo todos tu tus un una uno unos y ya yo dijo dijeron decir dime sabes
recuerdas acuerdas acuerdo hacer hago hice eco favor oye cosa cosas sobre algo dije dijiste""".split())

CAMPOS_INDICE = ("ficha", "transcripcion")


def indexar(cid: int) -> None:
    _vec_cola.put(cid)  # el "significado" se calcula aparte, sin frenar lo demás
    if not HAY_INDICE:
        return
    with closing(db()) as con, con:
        c = con.execute("SELECT * FROM capturas WHERE id=?", (cid,)).fetchone()
        if not c:
            return
        its = items_de(con, cid)
        con.execute("DELETE FROM indice WHERE captura_id=?", (cid,))
        ficha = "\n".join(x for x in [c["titulo"], c["resumen"], c["lugar"]] + [i["texto"] for i in its] if x)
        con.execute("INSERT INTO indice(texto, captura_id, campo) VALUES(?,?,?)", (ficha, cid, "ficha"))
        if c["transcripcion"]:
            for trozo in _bloques(c["transcripcion"], 160):
                con.execute("INSERT INTO indice(texto, captura_id, campo) VALUES(?,?,?)", (trozo, cid, "transcripcion"))


def reindexar_si_hace_falta() -> None:
    if not HAY_INDICE:
        return
    try:
        with closing(db()) as con:
            hay = con.execute("SELECT count(*) FROM indice").fetchone()[0]
            ids = [r[0] for r in con.execute("SELECT id FROM capturas").fetchall()]
        if not hay and ids:
            for cid in ids:
                indexar(cid)
            log.info("Índice de búsqueda listo (%d momentos)", len(ids))
    except Exception:
        log.exception("No pude armar el índice de búsqueda")


def _palabras_clave(pregunta: str) -> list[str]:
    palabras = re.findall(r"[a-z0-9]+", _sin_acentos(pregunta))
    return list(dict.fromkeys(w for w in palabras if len(w) > 2 and w not in PALABRAS_VACIAS))[:12]


def buscar_para_pregunta(pregunta: str, limite: int = 6) -> list[tuple[sqlite3.Row, str]]:
    """Junta dos búsquedas: por palabras (índice) y por significado (vectores). Lo que sale
    arriba en las dos gana (fusión por posición), con máximo 2 pedazos del mismo momento."""
    claves = _palabras_clave(pregunta)
    por_palabras: list[tuple[int, str]] = []
    with closing(db()) as con:
        if claves and HAY_INDICE:
            consulta = " OR ".join(f'"{w}"*' for w in claves)
            filas = con.execute("SELECT captura_id, texto FROM indice WHERE indice MATCH ? "
                                "ORDER BY bm25(indice) LIMIT 24", (consulta,)).fetchall()
            por_palabras = [(int(f["captura_id"]), f["texto"]) for f in filas]
        elif claves:
            condicion = " OR ".join(["titulo LIKE ? OR resumen LIKE ? OR transcripcion LIKE ?"] * len(claves))
            valores = [f"%{w}%" for w in claves for _ in range(3)]
            filas = con.execute(f"SELECT id AS captura_id, coalesce(resumen,'') AS texto FROM capturas "
                                f"WHERE {condicion} ORDER BY inicio DESC LIMIT 24", valores).fetchall()
            por_palabras = [(int(f["captura_id"]), f["texto"]) for f in filas]
    try:
        por_significado = [(cid, texto) for cid, texto, _ in buscar_semantico(pregunta, k=16)]
    except Exception as ex:  # sin Ollama o sin el modelo: queda la búsqueda por palabras
        log.debug("Búsqueda por significado no disponible (%s)", ex)
        por_significado = []

    puntaje: dict[tuple[int, str], float] = {}
    for lista in (por_palabras, por_significado):
        for puesto, (cid, texto) in enumerate(lista):
            clave = (cid, texto[:120])
            puntaje[clave] = puntaje.get(clave, 0.0) + 1.0 / (60 + puesto)
    textos = {(cid, t[:120]): t for lista in (por_palabras, por_significado) for cid, t in lista}

    elegidos: list[tuple[sqlite3.Row, str]] = []
    por_captura: dict[int, int] = {}
    with closing(db()) as con:
        for clave in sorted(puntaje, key=lambda k: -puntaje[k]):
            cid = clave[0]
            if por_captura.get(cid, 0) >= 2:
                continue
            c = con.execute("SELECT * FROM capturas WHERE id=?", (cid,)).fetchone()
            if not c:
                continue
            por_captura[cid] = por_captura.get(cid, 0) + 1
            elegidos.append((c, textos[clave]))
            if len(elegidos) >= limite:
                break
    return elegidos


# ── Búsqueda por significado (embeddings locales con Ollama) ──
# Cada momento se parte en pedazos; cada pedazo se vuelve una lista de números que representa
# su significado. Preguntar "¿qué dijo de energía?" encuentra también "trabajo y potencia".

_vec_cola: "queue.Queue[int]" = queue.Queue()
_vec_version = [0]
_vec_cache: dict = {"version": -1, "ids": [], "textos": [], "m": None, "modelo": None}
SEMANTICA: dict = {"error": None, "vectores": None}


def _modelo_embed() -> str:
    return str(CFG["ia"].get("ollama_embed") or "").strip()


def embeber(textos: list[str], consulta: bool = False) -> list[list[float]]:
    modelo = _modelo_embed()
    if not modelo:
        raise RuntimeError("búsqueda por significado apagada")
    if "gemma" in modelo:
        prefijo = "task: search result | query: " if consulta else "title: none | text: "
    elif "nomic" in modelo:
        prefijo = "search_query: " if consulta else "search_document: "
    else:
        prefijo = ""
    pedido = {"model": modelo, "input": [prefijo + t for t in textos], "keep_alive": "10m"}
    req = urllib.request.Request(CFG["ia"]["ollama_url"].rstrip("/") + "/api/embed", data=json.dumps(pedido).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            return json.load(r)["embeddings"]
    except urllib.error.HTTPError as ex:
        detalle = ex.read().decode("utf-8", "replace")
        if ex.code == 404 or "not found" in detalle:
            raise ModeloFaltante(modelo) from ex
        raise


def _pedazos(c, its) -> list[str]:
    ficha = "\n".join(x for x in [c["titulo"], c["resumen"], c["lugar"]] + [i["texto"] for i in its] if x)
    pedazos = [ficha[:2500]]
    if c["transcripcion"]:
        pedazos += _bloques(c["transcripcion"], 120)[:300]
    return [p for p in pedazos if p.strip()]


def vectorizar(cid: int) -> int:
    import numpy as np
    with closing(db()) as con:
        c = con.execute("SELECT * FROM capturas WHERE id=?", (cid,)).fetchone()
        its = items_de(con, cid) if c else []
    if not c:
        with closing(db()) as con, con:
            con.execute("DELETE FROM vectores WHERE captura_id=?", (cid,))
        _vec_version[0] += 1
        return 0
    pedazos = _pedazos(c, its)
    vectores: list[list[float]] = []
    for i in range(0, len(pedazos), 16):
        vectores += embeber(pedazos[i:i + 16])
    filas = []
    for n, (texto, v) in enumerate(zip(pedazos, vectores)):
        a = np.asarray(v, dtype=np.float32)
        a /= (np.linalg.norm(a) or 1.0)
        filas.append((cid, n, texto, a.tobytes(), _modelo_embed()))
    with closing(db()) as con, con:
        con.execute("DELETE FROM vectores WHERE captura_id=?", (cid,))
        con.executemany("INSERT INTO vectores(captura_id, n, texto, vector, modelo) VALUES(?,?,?,?,?)", filas)
    _vec_version[0] += 1
    return len(filas)


def _faltan_vectores() -> list[int]:
    with closing(db()) as con:
        return [r[0] for r in con.execute(
            "SELECT id FROM capturas WHERE id NOT IN (SELECT DISTINCT captura_id FROM vectores WHERE modelo=?) "
            "ORDER BY inicio DESC", (_modelo_embed(),)).fetchall()]


def vectores_hilo() -> None:
    time.sleep(30)
    for cid in _faltan_vectores():  # lo que se guardó antes de tener esto
        _vec_cola.put(cid)
    while True:
        try:
            cid = _vec_cola.get(timeout=3600)
        except queue.Empty:
            for cid in _faltan_vectores()[:200]:
                _vec_cola.put(cid)
            continue
        if not _modelo_embed():
            continue
        try:
            vectorizar(cid)
            SEMANTICA["error"] = None
        except ModeloFaltante as ex:
            SEMANTICA["error"] = f"falta el modelo {ex.args[0]}"
            _vaciar(_vec_cola)  # se reintenta en una hora, no uno por uno
        except Exception as ex:
            if SEMANTICA["error"] is None:
                log.info("Todavía no puedo calcular el significado de los momentos (%s)", ex)
            SEMANTICA["error"] = "Ollama no responde"
            _vaciar(_vec_cola)


def _vaciar(cola: queue.Queue) -> None:
    try:
        while True:
            cola.get_nowait()
    except queue.Empty:
        pass


def _matriz_vectores():
    import numpy as np
    modelo = _modelo_embed()
    if _vec_cache["version"] != _vec_version[0] or _vec_cache["modelo"] != modelo:
        with closing(db()) as con:
            filas = con.execute("SELECT captura_id, texto, vector FROM vectores WHERE modelo=?", (modelo,)).fetchall()
        vecs = [np.frombuffer(f["vector"], dtype=np.float32) for f in filas]
        dim = max((len(v) for v in vecs), default=0)
        buenos = [(f, v) for f, v in zip(filas, vecs) if len(v) == dim and dim]
        _vec_cache.update(version=_vec_version[0], modelo=modelo,
                          ids=[int(f["captura_id"]) for f, _ in buenos], textos=[f["texto"] for f, _ in buenos],
                          m=np.vstack([v for _, v in buenos]) if buenos else None)
    return _vec_cache


def buscar_semantico(pregunta: str, k: int = 12, minimo: float = 0.3) -> list[tuple[int, str, float]]:
    import numpy as np
    cache = _matriz_vectores()
    if cache["m"] is None:
        return []
    q = np.asarray(embeber([pregunta], consulta=True)[0], dtype=np.float32)
    q /= (np.linalg.norm(q) or 1.0)
    if q.shape[0] != cache["m"].shape[1]:
        return []
    puntajes = cache["m"] @ q
    orden = np.argsort(-puntajes)[:k]
    return [(cache["ids"][i], cache["textos"][i], float(puntajes[i])) for i in orden if puntajes[i] >= minimo]


def estado_semantica() -> dict:
    with closing(db()) as con:
        total = con.execute("SELECT count(*) FROM capturas").fetchone()[0]
        con_vec = con.execute("SELECT count(DISTINCT captura_id) FROM vectores WHERE modelo=?",
                              (_modelo_embed(),)).fetchone()[0]
    return {"modelo": _modelo_embed() or None, "listos": con_vec, "total": total, "error": SEMANTICA["error"]}


def responder_pregunta(pregunta: str) -> dict:
    nombre = CFG["usuario"]["nombre"]
    hallados = buscar_para_pregunta(pregunta)
    notas = []
    for i, (c, texto) in enumerate(hallados, 1):
        ini = datetime.fromisoformat(c["inicio"])
        tipo = TIPOS_SESION.get(c["origen"], "Momento")
        notas.append(f"[{i}] {tipo} del {fecha_larga(ini.date())}, {ini:%H:%M} — «{c['titulo']}»\n{texto[:1400]}")
    tareas = pendientes(15)
    lista_tareas = "\n".join(f"- {t['texto']}" + (f" ({_cuando_tarea(t)})" if t["fecha"] else "") for t in tareas)
    sistema = f"""Eres Eco, la memoria personal de {nombre}. Respondes sus preguntas sobre lo que Eco guardó:
momentos del día, clases, reuniones y tareas.
Reglas:
- Usa SOLO la información de las notas y tareas que te doy. Si la respuesta no está ahí, dilo claro
  ("No encontré eso en lo que guardé") y sugiere qué palabra buscar.
- Responde en español, directo y corto: máximo 6 oraciones o una lista corta.
- Cuando uses una nota, di de cuándo es (por ejemplo: "en la clase del jueves 15 a las 9:00").
- No inventes fechas, nombres ni datos. Las transcripciones automáticas pueden tener errores."""
    actual = ahora()
    usuario = (f"Hoy es {fecha_larga(actual.date())}, {actual:%H:%M}.\n\nPregunta de {nombre}: {pregunta}\n\n"
               f"Notas encontradas:\n" + ("\n\n".join(notas) if notas else "(ninguna)") +
               f"\n\nTareas pendientes ahora:\n{lista_tareas or '(ninguna)'}")
    respuesta = llamar_ia(sistema, usuario, json_mode=False).strip()
    vistos, fuentes = set(), []
    for c, _ in hallados:
        if c["id"] in vistos:
            continue
        vistos.add(c["id"])
        ini = datetime.fromisoformat(c["inicio"])
        fuentes.append({"id": c["id"], "fecha": ini.date().isoformat(), "hora": f"{ini:%H:%M}",
                        "titulo": c["titulo"], "cuando": f"{fecha_corta(ini.date())} {ini:%H:%M}"})
    return {"respuesta": respuesta, "fuentes": fuentes[:5]}


def es_pregunta(texto: str) -> bool:
    t = texto.strip()
    return t.endswith("?") or t.startswith("¿")


# ════════════════════════════ Chat con una reunión o clase ════════════════════════════
# Eliges una reunión o clase y le preguntas lo que sea, tal como te lo preguntaron a ti. Eco busca en TODA la
# transcripción los pedazos donde se habló de eso (por significado y por palabras), los junta con el resumen, los
# puntos clave y la crónica, y te responde directo, listo para decirlo. La conversación queda guardada en la laptop:
# la ves igual en el panel y en la app del teléfono.

CHAT_TIPOS = ("reunion", "clase")
CHAT_PALABRAS_TROZO = 120   # los mismos pedazos que "pregúntale a Eco": así se reusan sus vectores ya calculados
# Con Ollama en la CPU, cada palabra que la IA lee cuesta tiempo (medido en la laptop: unas 5 por segundo mientras
# Whisper transcribe). Por eso a la IA local se le pasa lo justo: notas cortas + los pedazos que hablan de la pregunta.
CHAT_ENTERA_MAX = 2500      # una transcripción así de corta va completa; una larga, solo los pedazos que importan
CHAT_ENTERA_GEMINI = 200_000  # con Gemini va completa hasta este tamaño (unas 4-5 horas de reunión)
CHAT_HISTORIAL = 2          # mensajes anteriores que recuerda (para "¿y eso cuándo?")
_chat_activos: set[int] = set()   # respuestas en camino; un "pensando" que no está aquí quedó de antes de reiniciar
_chat_lock = threading.Lock()     # una pregunta a la vez: en CPU, dos juntas tardan más que una tras otra
_RE_MARCA_HORA = re.compile(r"^\[(\d{1,2}:\d{2})\]$")
_PALABRAS_VACIAS = set(
    "que con por para una uno unos unas los las del como pero mas este esta estos estas ese esa eso esos esas "
    "aqui alli donde cuando cual cuales quien quienes cuanto cuanta cuantos cuantas sobre entre hasta desde muy "
    "tambien todo toda todos todas nada algo alguien ser estar hay fue era son eran sea han hemos habia tiene "
    "tienen tenia hace hizo dijo dice dijeron decir sus nos les lea leer dime digame explicame cuentame sabes "
    "puedes podria quiero queria pregunta respuesta reunion clase grabacion eco hablo hablaron hablamos tema".split())


class ChatOcupado(Exception):
    """Ya hay una respuesta en camino para esa misma grabación."""


def chat_activo() -> bool:
    return bool((CFG.get("chat") or {}).get("activo", True))


def _dur_humana(seg: float | None) -> str:
    minutos = max(1, round((seg or 0) / 60))
    return f"{minutos // 60} h {minutos % 60} min".replace(" 0 min", "") if minutos >= 60 else f"{minutos} min"


def _trozos_con_hora(transcripcion: str) -> list[tuple[str | None, str]]:
    """La transcripción en pedazos de 120 palabras (iguales a los de "pregúntale a Eco"), cada uno con la hora en
    que empieza según las marcas «[21:31]»."""
    palabras = (transcripcion or "").split()
    trozos: list[tuple[str | None, str]] = []
    hora = None
    for i in range(0, len(palabras), CHAT_PALABRAS_TROZO):
        grupo = palabras[i:i + CHAT_PALABRAS_TROZO]
        inicio = hora
        for p in grupo:
            m = _RE_MARCA_HORA.match(p)
            if m:
                inicio = inicio or m.group(1)
                hora = m.group(1)
        trozos.append((inicio, " ".join(grupo)))
    return trozos


def _raices(texto: str) -> set[str]:
    """Las palabras que importan, sin acentos y recortadas (así «campamentos» encuentra «campamento»)."""
    return {w[:6] for w in re.findall(r"[a-z0-9]+", _sin_acentos(texto)) if len(w) > 2 and w not in _PALABRAS_VACIAS}


def _puntaje_palabras(consulta: str, textos: list[str]) -> list[float]:
    """Qué tanto se parece cada pedazo a la pregunta por las palabras que comparten (las raras pesan más)."""
    buscadas = _raices(consulta)
    if not buscadas or not textos:
        return [0.0] * len(textos)
    conjuntos = [_raices(t) for t in textos]
    n = len(textos)
    # Las palabras raras pesan más; una que no aparece en ningún pedazo cuenta como común (no dice nada).
    pesos = {w: math.log(1 + n / (1 + (sum(1 for c in conjuntos if w in c) or n))) for w in buscadas}
    total = sum(pesos.values()) or 1.0
    return [sum(p for w, p in pesos.items() if w in c) / total for c in conjuntos]


def _puntaje_significado(cid: int, consulta: str, textos: list[str]) -> list[float] | None:
    """Qué tanto habla cada pedazo de lo mismo que la pregunta, aunque use otras palabras. Reusa los vectores que
    Eco ya calculó para "pregúntale a Eco"; si faltan, los calcula ahora. None = sin modelo de significado."""
    if not _modelo_embed() or not textos:
        return None
    import numpy as np

    def guardados() -> dict:
        with closing(db()) as con:
            filas = con.execute("SELECT texto, vector FROM vectores WHERE captura_id=? AND modelo=?",
                                (cid, _modelo_embed())).fetchall()
        return {f["texto"]: np.frombuffer(f["vector"], dtype=np.float32) for f in filas}

    try:
        hay = guardados()
        if sum(1 for t in textos if t in hay) < min(len(textos), 300) * 0.9:
            vectorizar(cid)   # se guardó antes de tener el modelo, o se editó
            hay = guardados()
        q = np.asarray(embeber([consulta], consulta=True)[0], dtype=np.float32)
        q /= (np.linalg.norm(q) or 1.0)
        return [float(hay[t] @ q) if t in hay and hay[t].shape == q.shape else 0.0 for t in textos]
    except Exception as ex:
        log.info("Chat: sin búsqueda por significado (%s); busco por palabras", ex)
        return None


def _elegir_trozos(cid: int, consulta: str, trozos: list[tuple[str | None, str]], cuantos: int) -> list[int]:
    textos = [t for _, t in trozos]
    palabras = _puntaje_palabras(consulta, textos)
    significado = _puntaje_significado(cid, consulta, textos)
    if significado is None:
        puntaje = palabras
        minimo = 0.15
    else:
        puntaje = [s + 0.35 * p for s, p in zip(significado, palabras)]
        minimo = 0.25
    orden = [i for i in sorted(range(len(textos)), key=lambda i: -puntaje[i]) if puntaje[i] >= minimo]
    elegidos = set(orden[:cuantos])
    if orden and orden[0] + 1 < len(textos):
        elegidos.add(orden[0] + 1)   # muchas respuestas se terminan de decir en el pedazo siguiente
    return sorted(elegidos)


def _ia_ligera() -> bool:
    """True con Ollama (en la laptop): hay que darle poco que leer. Con Claude (en internet) cabe todo."""
    return str(CFG["ia"].get("proveedor", "claude")).lower() == "ollama"


def _recortar(texto: str, maximo: int) -> str:
    texto = (texto or "").strip()
    return texto if len(texto) <= maximo else texto[:maximo].rsplit(" ", 1)[0] + "…"


def _secciones_cronica(cronica: str | None) -> tuple[str, list[tuple[str, str]]]:
    """La crónica partida: (los puntos clave, [(título del tema, lo que se contó)])."""
    puntos, temas = "", []
    for bloque in re.split(r"\n(?=###\s)", "\n" + (cronica or "")):
        bloque = bloque.strip()
        if not bloque:
            continue
        titulo, _, cuerpo = bloque.removeprefix("###").strip().partition("\n")
        if titulo.lower().startswith("puntos clave"):
            puntos = cuerpo.strip()
        elif cuerpo.strip():
            temas.append((titulo.strip(), cuerpo.strip()))
        elif not bloque.startswith("###"):
            temas.append(("", bloque))
    return puntos, temas


def _chat_ficha(c, its, ligera: bool | None = None) -> str:
    """Lo que siempre lee: de qué fue, el resumen, los puntos clave y lo que quedó por hacer. Con la IA local va
    corto (la crónica completa se busca aparte, solo el tema que importa)."""
    if ligera is None:
        ligera = _ia_ligera()
    ini = datetime.fromisoformat(c["inicio"])
    tipo = TIPOS_SESION.get(c["origen"], "Reunión").lower()
    partes = [f"Título: {c['titulo']}",
              f"Fecha: {fecha_larga(ini.date())}; empezó a las {ini:%H:%M} y duró {_dur_humana(c['duracion'])}."]
    if c["lugar"]:
        partes.append(f"Lugar: {c['lugar']}")
    if c["resumen"]:
        partes.append(f"Resumen de la {tipo}: " + _recortar(c["resumen"], 700 if ligera else 3000))
    puntos, _ = _secciones_cronica(c["cronica"])
    if puntos:
        partes.append("Puntos clave:\n" + _recortar(puntos, 1500 if ligera else 6000))
    for etiqueta, clase in (("Tareas y acuerdos", "tarea"), ("Datos para no olvidar", "dato"), ("Ideas", "idea")):
        lista = [i for i in its if i["tipo"] == clase][: 8 if ligera else 25]
        if lista:
            renglones = "\n".join(
                "- " + _recortar(i["texto"], 160) + (f" ({_cuando_tarea(i)})" if clase == "tarea" and i["fecha"] else "")
                for i in lista)
            partes.append(f"{etiqueta}:\n{renglones}")
    if c["cronica"] and not ligera:
        partes.append("Crónica (lo que pasó, contado):\n" + _recortar(c["cronica"], 20000))
    return "\n\n".join(partes)


def _chat_sistema(c, ficha: str, entera: str | None, larga: bool = False, detallada: bool = False) -> str:
    """Las instrucciones y las notas de la grabación. Siempre iguales dentro de una misma conversación (así la IA
    puede reusar lo que ya leyó). larga=True: respuesta completa y ordenada (Ollama); detallada=True: a fondo, con
    todo lo que se dijo del tema (Gemini detallada); si no, corta (Gemini)."""
    nombre = CFG["usuario"]["nombre"]
    tipo = TIPOS_SESION.get(c["origen"], "Reunión").lower()
    if detallada:
        forma = (f"Contesta a fondo, con todo lo que se dijo del tema en la {tipo}: empieza con la respuesta directa en "
                 f"dos o tres frases; después explica en secciones cortas, cada una con un título en una línea que "
                 f"termina en «:», y debajo viñetas (cada una empieza con «- ») con los detalles, el porqué, los "
                 f"ejemplos, nombres, cifras, fechas y acuerdos que se mencionaron, en el orden en que se dijeron. "
                 f"Si hubo dudas, desacuerdos o cosas que quedaron sin resolver, dilo. Al final, si aplica, una "
                 f"sección «Pendiente:» con qué quedó por hacer, quién y para cuándo. Entre 300 y 700 palabras según "
                 f"cuánto se haya hablado del tema; si se habló poco, no rellenes.")
    elif larga:
        forma = (f"Contesta completo y bien ordenado: empieza con la respuesta directa en una o dos frases; después los "
                 f"detalles en viñetas cortas (cada una empieza con «- »), agrupadas por tema si hay varios; al final, si "
                 f"aplica, lo que quedó pendiente. Hasta unas 250 palabras.")
    else:
        forma = (f"Contesta corto, como si él tuviera que responder ya: la respuesta directa, en el mismo tono de la "
                 f"pregunta, lista para decirla o copiarla, y solo si ayuda una frase de detalle. Unas 60 palabras como "
                 f"máximo; listas de 3 a 5 puntos.")
    texto = f"""Eres Eco, el asistente de {nombre}. Él grabó esta {tipo} y te pregunta sobre ella, muchas veces tal
como alguien se lo preguntó a él. {forma}
Reglas: usa SOLO lo que dice esta {tipo} (notas y pedazos de transcripción); no inventes nombres, cifras ni fechas.
La transcripción es automática: entiende la idea aunque haya palabras mal oídas y escríbelas bien. No sabes quién
dijo cada cosa. Si de eso no se habló, dilo corto («En la {tipo} no se habló de eso») y menciona lo más cercano si lo
hay. Nunca escribas contraseñas ni números de
tarjeta. Español. Responde solo JSON: {{"respuesta": "...", "horas": ["21:31"]}}; en "horas", las marcas [hh:mm] de
donde sacaste la respuesta (vacía si salió de las notas o no se habló).

=== Notas de la {tipo} ===
{ficha}"""
    if entera:
        texto += f"\n\n=== Transcripción completa (las marcas [hh:mm] son la hora) ===\n{entera}"
    return texto


def _cita(transcripcion: str, hora: str) -> str | None:
    """Lo que se dijo desde la marca [hora]: para que veas de dónde salió la respuesta."""
    pos = (transcripcion or "").find(f"[{hora}]")
    if pos < 0:
        return None
    trozo = RE_MARCAS.sub(" ", transcripcion[pos:pos + 900])
    trozo = re.sub(r"\s+", " ", trozo).strip()
    return _recortar(trozo, 600) or None


def motores_chat() -> list[dict]:
    """Las IA que pueden responder preguntas a una reunión, para elegir en el panel y en la app."""
    local = {"claude": "Claude", "gemini": "Gemini"}.get(str(CFG["ia"].get("proveedor")).lower(), "Ollama")
    con_clave = bool(_gemini_clave())
    return [{"clave": "gemini", "nombre": "Gemini", "detalle": "Rápida y corta", "disponible": con_clave},
            {"clave": "gemini_detalle", "nombre": "Gemini", "detalle": "Detallada", "disponible": con_clave},
            {"clave": "ollama", "nombre": local, "detalle": "Larga y ordenada", "disponible": True}]


MOTORES_CHAT = ("gemini", "gemini_detalle", "ollama")


def motor_chat(pedido: str | None = None) -> str:
    """El motor que va a responder: el que elegiste si se puede; si no, Gemini cuando está encendido para preguntas.
    "gemini_detalle" es Gemini respondiendo a fondo (más largo; tarda un poco más)."""
    if pedido == "ollama" or (pedido in ("gemini", "gemini_detalle") and _gemini_clave()):
        return pedido
    return "gemini" if _gemini_para_preguntas() else "ollama"


def responder_en_reunion(cid: int, pregunta: str, antes_de: int | None = None,
                         motor: str | None = None) -> tuple[str, list[dict], str]:
    """La respuesta a una pregunta sobre una reunión o clase, de qué parte de la grabación salió y quién respondió
    ("gemini" u "ollama"). Gemini responde en segundos, leyendo todo: corto, o a fondo si pediste «Detallada»;
    Ollama tarda más y responde largo y ordenado. Si pediste Gemini y no puede (sin internet o sin cupo), responde Ollama."""
    pedido = motor_chat(motor)
    if pedido in ("gemini", "gemini_detalle") and time.time() >= _gemini["pausa_hasta"]:
        try:
            return (*_responder_en_reunion(cid, pregunta, antes_de, con_gemini=True,
                                           detallada=pedido == "gemini_detalle"), "gemini")
        except LookupError:
            raise
        except Exception as ex:
            log.warning("Gemini no pudo responder la pregunta (%s); la responde la IA de la laptop.", ex)
    return (*_responder_en_reunion(cid, pregunta, antes_de, con_gemini=False), "ollama")


def _responder_en_reunion(cid: int, pregunta: str, antes_de: int | None, con_gemini: bool,
                          detallada: bool = False) -> tuple[str, list[dict]]:
    with closing(db()) as con:
        c = con.execute("SELECT * FROM capturas WHERE id=?", (cid,)).fetchone()
        if not c:
            raise LookupError("esa grabación ya no existe")
        its = items_de(con, cid)
        previos = con.execute(
            "SELECT rol, texto FROM chat_mensajes WHERE captura_id=? AND estado='listo' AND id<? ORDER BY id DESC LIMIT ?",
            (cid, (antes_de or 1 << 62) - 1, CHAT_HISTORIAL)).fetchall()[::-1]
    nombre = CFG["usuario"]["nombre"]
    ligera = _ia_ligera() and not con_gemini
    transcripcion = c["transcripcion"] or ""
    ficha = _chat_ficha(c, its, ligera)
    tope = CHAT_ENTERA_GEMINI if con_gemini else CHAT_ENTERA_MAX if ligera else 60000
    entera = transcripcion if len(transcripcion) <= tope else None

    # Una pregunta corta ("¿y cuándo?") se busca junto con la anterior.
    consulta = pregunta
    if len(pregunta.split()) < 6 and previos:
        anterior = next((p["texto"] for p in reversed(previos) if p["rol"] == "yo"), "")
        consulta = f"{anterior} {pregunta}".strip()

    pedazos = ""
    usados = transcripcion if entera else ""
    if transcripcion and not entera:
        trozos = _trozos_con_hora(transcripcion)
        cuantos = max(2, min(10, int((CFG.get("chat") or {}).get("fragmentos") or 3)))
        elegidos = _elegir_trozos(cid, consulta, trozos, cuantos)
        renglones = []
        for n, i in enumerate(elegidos, 1):
            hora, texto = trozos[i]
            renglones.append(f"[{n}] " + (f"(hacia las {hora}) " if hora else "") + texto)
        pedazos = "\n\n".join(renglones)
        usados = pedazos

    # Con la IA local la crónica no va completa: solo el tema que más se parece a la pregunta.
    tema = ""
    if ligera:
        _, temas = _secciones_cronica(c["cronica"])
        if temas:
            puntajes = _puntaje_palabras(consulta, [f"{t} {x}" for t, x in temas])
            mejor = max(range(len(temas)), key=lambda k: puntajes[k])
            if puntajes[mejor] >= 0.2:
                titulo, cuerpo = temas[mejor]
                tema = (f"### {titulo}\n" if titulo else "") + _recortar(cuerpo, 900)

    usuario = ""
    if previos:
        usuario += "Conversación hasta ahora:\n" + "\n".join(
            f"{nombre if p['rol'] == 'yo' else 'Eco'}: {_recortar(p['texto'], 400)}" for p in previos) + "\n\n"
    if tema:
        usuario += f"Lo que cuenta la crónica de ese tema:\n{tema}\n\n"
    if not entera:
        if pedazos:
            usuario += ("Pedazos de la transcripción donde puede estar la respuesta (en orden; las marcas [hh:mm] "
                        f"son la hora):\n{pedazos}\n\n")
        elif transcripcion:
            usuario += "(En la transcripción no encontré pedazos que hablen de esto: responde con las notas o di que no se habló.)\n\n"
        else:
            usuario += "(Esta grabación no guardó la transcripción: responde solo con las notas.)\n\n"
    usuario += f"Pregunta de {nombre}: {pregunta}"

    if con_gemini:
        crudo = _llamar_gemini(_chat_sistema(c, ficha, entera, detallada=detallada), usuario, json_mode=True,
                               max_tokens=3000 if detallada else 500, respaldo=False)
    else:
        crudo = llamar_ia(_chat_sistema(c, ficha, entera, larga=True), usuario, json_mode=True, max_tokens=900)
    try:
        datos = _json_de(crudo)
        respuesta = str(datos.get("respuesta") or "").strip()
        horas = datos.get("horas") if isinstance(datos.get("horas"), list) else []
    except (ValueError, AttributeError):
        respuesta, horas = re.sub(r"^\s*\{|\}\s*$", "", crudo or "").strip(), []
    if not respuesta:
        raise ValueError("la IA respondió vacío")
    citas, vistas = [], set()
    for h in horas[:4]:
        h = _hora_valida(h)
        if not h or h in vistas or f"[{h}]" not in usados:   # solo horas que de verdad estaban en lo que leyó
            continue
        vistas.add(h)
        texto = _cita(transcripcion, h)
        if texto:
            citas.append({"hora": h, "texto": texto})
    return respuesta, citas


def _chat_sugerencias(c) -> list[str]:
    if c["origen"] == "clase":
        return ["¿Cuál fue el tema principal?", "¿Dejaron tarea o algo para la próxima?",
                "Explícame lo más importante como para un examen", "¿Qué fechas o datos se mencionaron?"]
    return ["¿Qué se acordó?", "¿Qué quedó pendiente y para cuándo?",
            "Resúmemelo en tres frases", "¿Qué fechas, lugares o cifras se dijeron?"]


def _chat_mensaje_json(f) -> dict:
    try:
        citas = json.loads(f["citas"]) if f["citas"] else []
    except ValueError:
        citas = []
    return {"id": f["id"], "rol": f["rol"], "texto": f["texto"], "estado": f["estado"], "citas": citas,
            "hora": datetime.fromisoformat(f["creado"]).strftime("%H:%M"),
            "motor": f["motor"], "pedido": f["pedido"]}


def _chat_soltar_viejos(cid: int) -> None:
    """Un "pensando" que ya nadie está respondiendo (Eco se reinició a medias) pasa a error, para poder volver a preguntar."""
    with closing(db()) as con, con:
        filas = con.execute("SELECT id FROM chat_mensajes WHERE captura_id=? AND estado='pensando'", (cid,)).fetchall()
        for f in filas:
            if f["id"] not in _chat_activos:
                con.execute("UPDATE chat_mensajes SET estado='error', texto=? WHERE id=?",
                            ("Eco se reinició mientras pensaba esta respuesta. Pregúntalo otra vez.", f["id"]))


def chat_conversacion(cid: int) -> dict | None:
    """La conversación con una reunión o clase. None = no existe (o no es reunión ni clase)."""
    _chat_soltar_viejos(cid)
    with closing(db()) as con:
        c = con.execute("SELECT * FROM capturas WHERE id=?", (cid,)).fetchone()
        if not c or c["origen"] not in CHAT_TIPOS:
            return None
        filas = con.execute("SELECT * FROM (SELECT * FROM chat_mensajes WHERE captura_id=? ORDER BY id DESC LIMIT 200) "
                            "ORDER BY id", (cid,)).fetchall()
    ini = datetime.fromisoformat(c["inicio"])
    mensajes = [_chat_mensaje_json(f) for f in filas]
    hay_algo = bool(c["transcripcion"] or c["cronica"] or c["resumen"])
    return {
        "ok": True,
        "reunion": {"id": c["id"], "tipo": c["origen"], "titulo": c["titulo"] or TIPOS_SESION[c["origen"]],
                    "fecha": fecha_larga(ini.date()), "fecha_iso": ini.date().isoformat(), "hora": f"{ini:%H:%M}",
                    "duracion": c["duracion"], "transcripcion": bool(c["transcripcion"])},
        "mensajes": mensajes,
        "pensando": any(m["estado"] == "pensando" for m in mensajes),
        "sugerencias": _chat_sugerencias(c) if hay_algo and not mensajes else [],
        "motores": motores_chat(),
        "motor": motor_chat(),          # el que viene elegido si no eliges otro
        # La laptop está transcribiendo o analizando otra grabación: la respuesta va a tardar más.
        "ocupada": bool(ESTADO.get("procesando")) or COLA.qsize() > 0,
    }


def chat_preguntar(cid: int, pregunta: str, motor: str | None = None) -> dict:
    """Guarda tu pregunta y deja a Eco respondiendo aparte (en CPU puede tardar un par de minutos)."""
    _chat_soltar_viejos(cid)
    ahora_iso = ahora().isoformat(timespec="seconds")
    with closing(db()) as con, con:
        c = con.execute("SELECT origen FROM capturas WHERE id=?", (cid,)).fetchone()
        if not c or c["origen"] not in CHAT_TIPOS:
            raise LookupError("no existe")
        if con.execute("SELECT 1 FROM chat_mensajes WHERE captura_id=? AND estado='pensando'", (cid,)).fetchone():
            raise ChatOcupado()
        con.execute("INSERT INTO chat_mensajes(captura_id, rol, texto, estado, creado) VALUES(?,?,?,?,?)",
                    (cid, "yo", pregunta, "listo", ahora_iso))
        motor = motor_chat(motor)
        mid = con.execute("INSERT INTO chat_mensajes(captura_id, rol, texto, estado, creado, pedido) VALUES(?,?,?,?,?,?)",
                          (cid, "eco", "", "pensando", ahora_iso, motor)).lastrowid
    _chat_activos.add(mid)
    threading.Thread(target=_chat_responder, args=(cid, mid, pregunta, motor), name="chat", daemon=True).start()
    return chat_conversacion(cid) or {"ok": False}


def _chat_responder(cid: int, mid: int, pregunta: str, motor: str | None = None) -> None:
    t0 = time.time()
    usado = None
    try:
        with _de_fondo(), _chat_lock:
            texto, citas, usado = responder_en_reunion(cid, pregunta, antes_de=mid, motor=motor)
        estado = "listo"
        log.info("Chat: %s respondió una pregunta sobre la grabación #%d en %.0f s", usado, cid, time.time() - t0)
    except Exception as ex:
        log.warning("Chat: no pude responder sobre la grabación #%d (%s)", cid, ex)
        texto, citas, estado = ("No pude responder ahora. Revisa que Ollama esté encendido en la laptop y vuelve a "
                                "preguntar."), [], "error"
    try:
        with closing(db()) as con, con:   # si borraste la conversación mientras tanto, no pasa nada
            con.execute("UPDATE chat_mensajes SET texto=?, estado=?, citas=?, motor=? WHERE id=? AND estado='pensando'",
                        (texto, estado, json.dumps(citas, ensure_ascii=False) if citas else None, usado, mid))
    finally:
        _chat_activos.discard(mid)


def chat_borrar(cid: int) -> bool:
    with closing(db()) as con, con:
        if not con.execute("SELECT 1 FROM capturas WHERE id=?", (cid,)).fetchone():
            return False
        con.execute("DELETE FROM chat_mensajes WHERE captura_id=?", (cid,))
    return True


# ════════════════════════════ Respaldo diario ════════════════════════════

def carpeta_respaldo() -> Path | None:
    elegida = str(CFG["respaldo"].get("carpeta") or "").strip()
    if elegida:
        return Path(elegida).expanduser()
    destino = None
    for variable in ("OneDriveConsumer", "OneDrive"):
        raiz = os.environ.get(variable)
        if raiz and Path(raiz).exists():
            destino = Path(raiz) / "Eco respaldos"
            break
    if destino is None and (Path.home() / "OneDrive").exists():
        destino = Path.home() / "OneDrive" / "Eco respaldos"
    # Cada perfil en su propia carpeta: así uno nunca borra las copias viejas del otro.
    return destino / PERFIL if destino is not None and PERFIL else destino


def hacer_respaldo() -> Path:
    import zipfile
    destino = carpeta_respaldo()
    if destino is None:
        raise RuntimeError("OneDrive no está configurado en esta laptop")
    destino.mkdir(parents=True, exist_ok=True)
    copia_db = DATOS / "respaldo_tmp.db"
    _limpiar(copia_db)
    with closing(db()) as origen, closing(sqlite3.connect(copia_db)) as copia:
        origen.backup(copia)  # copia consistente aunque Eco esté escribiendo
    nombre = f"eco_{ahora():%Y-%m-%d_%H%M}.zip"
    temporal = destino / (nombre + ".part")
    try:
        with zipfile.ZipFile(temporal, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(copia_db, "datos/eco.db")
            for f in NOTAS.rglob("*"):
                if f.is_file():
                    z.write(f, Path("notas") / f.relative_to(NOTAS))
        temporal.replace(destino / nombre)
    finally:
        _limpiar(copia_db, temporal)
    conservar = max(1, int(CFG["respaldo"].get("conservar") or 14))
    for viejo in sorted(destino.glob("eco_*.zip"))[:-conservar]:
        _limpiar(viejo)
    estado_set("ultimo_respaldo", ahora().isoformat(timespec="seconds"))
    estado_set("respaldo_error", "")
    log.info("Respaldo guardado en %s", destino / nombre)
    return destino / nombre


def revisar_respaldo() -> None:
    if not CFG["respaldo"].get("activo", True):
        return
    ultimo = estado_get("ultimo_respaldo")
    if ultimo and ahora() - datetime.fromisoformat(ultimo) < timedelta(hours=20):
        return
    intento = estado_get("respaldo_intento")
    if intento and ahora() - datetime.fromisoformat(intento) < timedelta(hours=1):
        return  # si falló, reintenta cada hora y no en cada vuelta del reloj
    estado_set("respaldo_intento", ahora().isoformat(timespec="seconds"))
    try:
        hacer_respaldo()
    except Exception as ex:
        estado_set("respaldo_error", str(ex))
        log.warning("No pude hacer el respaldo: %s", ex)


def estado_respaldo() -> dict:
    destino = carpeta_respaldo()
    return {"activo": bool(CFG["respaldo"].get("activo", True)), "ultimo": estado_get("ultimo_respaldo"),
            "carpeta": str(destino) if destino else None, "error": estado_get("respaldo_error") or None}


# ════════════════════════════ Google: Classroom y Calendar ════════════════════════════
# Eco se conecta con tu cuenta (la del colegio) usando una llave que creas una vez en Google Cloud.
# Permisos que pide, y nada más:
#   • ver tus clases y tus tareas de Classroom (solo leer),
#   • crear su propio calendario "Eco" y manejar SOLO los eventos de ese calendario.

GOOGLE_ALCANCES = " ".join((
    "openid", "email",
    "https://www.googleapis.com/auth/classroom.courses.readonly",
    "https://www.googleapis.com/auth/classroom.coursework.me.readonly",
    "https://www.googleapis.com/auth/classroom.announcements.readonly",
    "https://www.googleapis.com/auth/calendar.app.created",
))
GOOGLE_AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"
CLASSROOM = "https://classroom.googleapis.com/v1"
CALENDAR = "https://www.googleapis.com/calendar/v3"

_google_evento = threading.Event()
_google_lock = threading.Lock()
_google_pendientes: dict[str, tuple[str, float]] = {}  # state → (verificador PKCE, cuándo)
_google_forzar = {"classroom": False}


class GoogleError(Exception):
    def __init__(self, codigo: int, razon: str, mensaje: str):
        super().__init__(f"{codigo} {razon}: {mensaje}")
        self.codigo, self.razon, self.mensaje = codigo, razon or "", mensaje or ""


def avisar_google(classroom: bool = False) -> None:
    """Despierta la sincronización (se llama después de cada cambio en tareas)."""
    if classroom:
        _google_forzar["classroom"] = True
    _google_evento.set()


def _b64url(datos: bytes) -> str:
    return base64.urlsafe_b64encode(datos).rstrip(b"=").decode()


def google_activo() -> bool:
    return bool(CFG["google"].get("activo", True))


def google_cliente() -> dict | None:
    if not google_activo():
        return None
    for ruta in (DATOS / "google_cliente.json", BASE / "google_cliente.json"):
        if ruta.exists():
            try:
                d = json.loads(ruta.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return None
            c = d.get("installed") or d.get("web") or d
            if c.get("client_id") and c.get("client_secret"):
                return {"id": c["client_id"], "secreto": c["client_secret"]}
    return None


def guardar_google_cliente(texto: str) -> None:
    """El archivo .json que bajas de Google Cloud (Clientes → Descargar JSON)."""
    try:
        d = json.loads(texto)
    except ValueError:
        raise ValueError("Ese archivo no es el JSON de Google Cloud.") from None
    c = d.get("installed") or d.get("web") or {}
    if not str(c.get("client_id", "")).endswith(".apps.googleusercontent.com") or not c.get("client_secret"):
        raise ValueError("Ese JSON no es un cliente OAuth. En Google Cloud crea uno de tipo «App de escritorio».")
    if "web" in d and "installed" not in d:
        raise ValueError("Ese cliente es de tipo «Aplicación web». Crea uno de tipo «App de escritorio».")
    (DATOS / "google_cliente.json").write_text(json.dumps(d), encoding="utf-8")
    estado_set("google_error", "")


def _token_google_ruta() -> Path:
    return DATOS / "google_token.json"


def google_token_guardado() -> dict | None:
    try:
        return json.loads(_token_google_ruta().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _guardar_token_google(t: dict) -> None:
    ruta = _token_google_ruta()
    tmp = ruta.with_suffix(".tmp")
    tmp.write_text(json.dumps(t), encoding="utf-8")
    tmp.replace(ruta)


def google_redirect() -> str:
    # Google deja usar cualquier puerto de 127.0.0.1 con clientes de escritorio.
    return f"http://127.0.0.1:{int(CFG['servidor']['puerto'])}/"


def google_url_conectar() -> str:
    cliente = google_cliente()
    if not cliente:
        raise ValueError("Falta la llave de Google Cloud.")
    verificador = _b64url(os.urandom(48))
    estado = _b64url(os.urandom(24))
    limite = time.time() - 900
    for k in [k for k, (_, t) in _google_pendientes.items() if t < limite]:
        _google_pendientes.pop(k, None)
    _google_pendientes[estado] = (verificador, time.time())
    params = {
        "client_id": cliente["id"], "redirect_uri": google_redirect(), "response_type": "code",
        "scope": GOOGLE_ALCANCES, "state": estado, "access_type": "offline", "prompt": "consent",
        "code_challenge": _b64url(hashlib.sha256(verificador.encode()).digest()), "code_challenge_method": "S256",
    }
    return GOOGLE_AUTH + "?" + urllib.parse.urlencode(params)


def _post_formulario(url: str, campos: dict) -> dict:
    req = urllib.request.Request(url, data=urllib.parse.urlencode(campos).encode(),
                                 headers={"Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r)
    except urllib.error.HTTPError as ex:
        try:
            err = json.load(ex)
        except ValueError:
            err = {}
        raise GoogleError(ex.code, str(err.get("error", "")), str(err.get("error_description", ""))) from None


def _email_de(id_token: str | None) -> str | None:
    try:
        cuerpo = id_token.split(".")[1]
        return json.loads(base64.urlsafe_b64decode(cuerpo + "=" * (-len(cuerpo) % 4))).get("email")
    except Exception:
        return None


ERRORES_OAUTH = {
    "access_denied": "Cancelaste el permiso. Cuando quieras, vuelve a tocar «Conectar con Google».",
    "admin_policy_enforced": "Tu colegio no permite que esta cuenta use apps externas como Eco (lo decide el "
                             "administrador del colegio). Puedes conectar tu cuenta personal de Gmail para tener "
                             "Calendar, o pedirle al colegio que permita la app.",
    "org_internal": "Ese proyecto de Google Cloud solo acepta cuentas de su organización. En «Público» "
                    "(Audience) elige «Externo».",
}


def google_callback(params: dict) -> tuple[bool, str]:
    pendiente = _google_pendientes.pop(str(params.get("state") or ""), None)
    if not pendiente:
        return False, "Ese enlace ya venció. Vuelve a tocar «Conectar con Google» en el panel."
    if params.get("error"):
        return False, ERRORES_OAUTH.get(params["error"], f"Google no dio el permiso ({params['error']}).")
    cliente = google_cliente()
    if not cliente or not params.get("code"):
        return False, "Falta la llave de Google Cloud."
    try:
        r = _post_formulario(GOOGLE_TOKEN, {
            "code": params["code"], "client_id": cliente["id"], "client_secret": cliente["secreto"],
            "redirect_uri": google_redirect(), "grant_type": "authorization_code", "code_verifier": pendiente[0],
        })
    except GoogleError as ex:
        return False, f"Google no aceptó la conexión ({ex.razon or ex.codigo}). Inténtalo otra vez."
    except OSError:
        return False, "No hay internet ahora mismo. Inténtalo otra vez en un rato."
    if not r.get("refresh_token"):
        return False, "Google no dio un permiso permanente. Vuelve a intentarlo."
    email = _email_de(r.get("id_token"))
    _guardar_token_google({
        "refresh_token": r["refresh_token"], "access_token": r.get("access_token"),
        "expira": time.time() + int(r.get("expires_in") or 3600), "email": email,
        "alcances": r.get("scope", ""), "conectado": ahora().isoformat(timespec="seconds"),
    })
    for k in ("google_error", "classroom_error", "calendar_error", "anuncios_error"):
        estado_set(k, "")
    estado_set("google_primera", "1")
    log.info("Google conectado (%s)", email)
    avisar_google(classroom=True)
    return True, f"Listo: Eco quedó conectado con {email or 'tu cuenta de Google'}."


def google_desconectar() -> None:
    t = google_token_guardado()
    if t:
        try:
            _post_formulario("https://oauth2.googleapis.com/revoke", {"token": t["refresh_token"]})
        except Exception:
            pass  # si ya no servía, igual lo borramos
    _limpiar(_token_google_ruta())
    log.info("Google desconectado")


def google_access_token() -> str:
    with _google_lock:
        t = google_token_guardado()
        if not t:
            raise GoogleError(401, "sin_conexion", "Eco no está conectado con Google")
        if t.get("access_token") and float(t.get("expira") or 0) - 60 > time.time():
            return t["access_token"]
        cliente = google_cliente()
        if not cliente:
            raise GoogleError(401, "sin_cliente", "Falta la llave de Google Cloud")
        try:
            r = _post_formulario(GOOGLE_TOKEN, {"client_id": cliente["id"], "client_secret": cliente["secreto"],
                                                "refresh_token": t["refresh_token"], "grant_type": "refresh_token"})
        except GoogleError as ex:
            if ex.razon in ("invalid_grant", "unauthorized_client", "invalid_client"):
                _limpiar(_token_google_ruta())
                estado_set("google_error", "Google cerró la conexión (cambiaste la contraseña, quitaste el permiso o "
                                           "venció). Vuelve a tocar «Conectar con Google».")
            raise
        t["access_token"] = r["access_token"]
        t["expira"] = time.time() + int(r.get("expires_in") or 3600)
        _guardar_token_google(t)
        return t["access_token"]


def google_api(metodo: str, url: str, cuerpo: dict | None = None, params: dict | None = None) -> dict:
    if params:
        url += "?" + urllib.parse.urlencode(params, doseq=True)
    req = urllib.request.Request(url, method=metodo, data=json.dumps(cuerpo).encode() if cuerpo is not None else None,
                                 headers={"Authorization": f"Bearer {google_access_token()}",
                                          "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            crudo = r.read()
            return json.loads(crudo) if crudo else {}
    except urllib.error.HTTPError as ex:
        try:
            err = json.load(ex).get("error") or {}
        except (ValueError, AttributeError):
            err = {}
        if not isinstance(err, dict):
            err = {"message": str(err)}
        errores = err.get("errors") or [{}]
        razon = errores[0].get("reason") or err.get("status") or ""
        raise GoogleError(ex.code, str(razon), str(err.get("message") or ex.reason)) from None


def _paginas(url: str, clave: str, params: dict, max_paginas: int = 5):
    params = dict(params)
    for _ in range(max_paginas):
        r = google_api("GET", url, params=params)
        yield from r.get(clave) or []
        if not r.get("nextPageToken"):
            return
        params["pageToken"] = r["nextPageToken"]


def _error_google(ex: GoogleError, que: str) -> str:
    m, r = ex.mensaje.lower(), ex.razon.lower()
    if ex.codigo == 403 and ("has not been used" in m or "is disabled" in m or "accessnotconfigured" in r
                             or "service_disabled" in r):
        api = "Google Classroom API" if que == "classroom" else "Google Calendar API"
        return f"Falta activar «{api}» en tu proyecto de Google Cloud (README, sección 10, paso 2)."
    if que == "classroom" and ex.codigo == 403:
        return ("Tu colegio no deja que apps externas lean Classroom (lo decide el administrador). "
                "Lo demás de Eco sigue funcionando.")
    if ex.codigo == 401:
        return "Google pidió volver a iniciar sesión. Toca «Conectar con Google» otra vez."
    if ex.codigo == 403 and que == "calendar":
        return "Google no dio permiso para el calendario. Vuelve a conectar y deja marcada la casilla de Calendar."
    return f"Google respondió: {ex.mensaje[:160] or ex.codigo}"


# ── Classroom → tareas de Eco ──

def _vence_classroom(t: dict) -> tuple[str | None, str | None]:
    d = t.get("dueDate") or {}
    if not d.get("year"):
        return None, None
    hm = t.get("dueTime")
    if not hm:
        return date(d["year"], d["month"], d["day"]).isoformat(), None
    # Classroom guarda la hora en UTC.
    local = datetime(d["year"], d["month"], d["day"], int(hm.get("hours", 0)), int(hm.get("minutes", 0)),
                     tzinfo=timezone.utc).astimezone(TZ)
    if (local.hour, local.minute) == (23, 59):  # "para el día", sin hora
        return local.date().isoformat(), None
    return local.date().isoformat(), f"{local:%H:%M}"


def sincronizar_classroom() -> dict:
    cursos = list(_paginas(f"{CLASSROOM}/courses", "courses",
                           {"studentId": "me", "courseStates": "ACTIVE", "pageSize": 50}))
    hoy = ahora().date()
    viejo, muy_viejo = (hoy - timedelta(days=14)).isoformat(), (hoy - timedelta(days=21)).isoformat()
    nuevas: list[dict] = []
    cambiadas = 0
    for curso in cursos:
        clase = (curso.get("name") or "Clase").strip()
        try:
            trabajos = list(_paginas(f"{CLASSROOM}/courses/{curso['id']}/courseWork", "courseWork",
                                     {"courseWorkStates": "PUBLISHED", "orderBy": "updateTime desc", "pageSize": 50},
                                     max_paginas=2))
            entregas = list(_paginas(f"{CLASSROOM}/courses/{curso['id']}/courseWork/-/studentSubmissions",
                                     "studentSubmissions", {"userId": "me", "pageSize": 100}, max_paginas=3))
        except GoogleError as ex:
            if ex.codigo in (403, 404) and cursos:
                log.info("Classroom: no pude leer la clase %s (%s)", clase, ex.codigo)
                continue
            raise
        estados = {s.get("courseWorkId"): s.get("state") for s in entregas}
        for t in trabajos:
            fecha, hora = _vence_classroom(t)
            creado = str(t.get("creationTime") or "")[:10]
            if (fecha and fecha < viejo) or (not fecha and creado and creado < muy_viejo):
                continue  # cosas viejas: no llenamos tus pendientes con el pasado
            entregada = estados.get(t.get("id")) in ("TURNED_IN", "RETURNED")
            texto = f"{clase}: {(t.get('title') or 'Tarea').strip()}"[:300]
            externo = f"classroom:{t['id']}"
            with closing(db()) as con, con:
                previo = con.execute("SELECT * FROM items WHERE externo=?", (externo,)).fetchone()
                if previo is None:
                    if entregada:
                        continue
                    f, h, ts = calcular_recordatorio(fecha, hora, ahora())
                    con.execute("INSERT INTO items(captura_id, tipo, texto, fecha, hora, recordar_ts, origen, externo, "
                                "enlace, detalle) VALUES(NULL, 'tarea', ?, ?, ?, ?, 'classroom', ?, ?, ?)",
                                (texto, f, h, ts, externo, t.get("alternateLink"), clase))
                    nuevas.append({"texto": texto, "fecha": f, "hora": h, "enlace": t.get("alternateLink")})
                    continue
                cambio = False
                if (fecha, hora) != (previo["fecha"], previo["hora"]):  # el profe movió la fecha
                    f, h, ts = calcular_recordatorio(fecha, hora, ahora())
                    con.execute("UPDATE items SET fecha=?, hora=?, recordar_ts=?, recordado=0 WHERE id=?",
                                (f, h, ts, previo["id"]))
                    cambio = True
                if texto != previo["texto"]:
                    con.execute("UPDATE items SET texto=? WHERE id=?", (texto, previo["id"]))
                    cambio = True
                if entregada and not previo["hecho"]:
                    con.execute("UPDATE items SET hecho=1 WHERE id=?", (previo["id"],))
                    cambio = True
                cambiadas += cambio

    with closing(db()) as con:
        pendientes_cr = con.execute("SELECT count(*) FROM items WHERE origen='classroom' AND hecho=0").fetchone()[0]
    if estado_get("google_primera") == "1":
        estado_set("google_primera", "")
        enviar_o_guardar(f"📚 <b>Classroom conectado</b>\n{plural(len(cursos), 'clase', 'clases')} · "
                         f"{plural(pendientes_cr, 'tarea pendiente', 'tareas pendientes')}.\n"
                         "Te aviso cada vez que dejen algo nuevo.")
    elif nuevas:
        lineas = ["📚 <b>" + ("Nueva tarea" if len(nuevas) == 1 else "Nuevas tareas") + " en Classroom</b>"]
        for n in nuevas[:10]:
            cuando = _cuando_tarea(n)
            lineas.append(f"• {e(n['texto'])}" + (f" — <i>{e(cuando)}</i>" if cuando else "")
                          + (f'  <a href="{e(n["enlace"])}">abrir</a>' if n["enlace"] else ""))
        enviar_o_guardar("\n".join(lineas))
    if nuevas or cambiadas:
        actualizar_notas(None)
    estado_set("classroom_ultimo", ahora().isoformat(timespec="seconds"))
    estado_set("classroom_cursos", len(cursos))
    estado_set("classroom_error", "")
    _cursos_cache[:] = [(c["id"], (c.get("name") or "Clase").strip()) for c in cursos]
    log.info("Classroom: %d clases, %d tareas nuevas, %d cambios", len(cursos), len(nuevas), cambiadas)
    return {"cursos": len(cursos), "nuevas": len(nuevas), "cambios": cambiadas}


# ── Anuncios de Classroom → fechas y tareas ──
# Muchos profes avisan exámenes y cambios en un anuncio, no como tarea. Eco lee los anuncios
# de la última semana, descarta los que no traen nada (saludos, recordatorios sin fecha) y saca
# lo importante con la misma IA de los momentos.

_cursos_cache: list[tuple[str, str]] = []
POR_VUELTA_ANUNCIOS = 12
_UTIL = re.compile(
    r"examen|prueba|parcial|quiz|entrega|entreg|tarea|fecha|plazo|lunes|martes|miercoles|jueves|viernes|sabado|"
    r"domingo|manana|proxim|semana|recuerd|traer|llevar|evaluaci|exposici|laboratorio|proyecto|guia|aula|horario|"
    r"suspend|cancel|cambio|\b\d{1,2}\s*/\s*\d{1,2}\b|\b\d{1,2} de (enero|febrero|marzo|abril|mayo|junio|julio|"
    r"agosto|septiembre|octubre|noviembre|diciembre)|"
    # La clase de inglés anuncia en inglés
    r"\bexam|\btest\b|homework|assignment|\bdue\b|deadline|monday|tuesday|wednesday|thursday|friday|saturday|"
    r"sunday|tomorrow|next week|\bbring\b|presentation|project|essay|reminder")


def _parece_util(texto: str) -> bool:
    return bool(_UTIL.search(_sin_acentos(texto or "")))


def _rfc3339(texto: str) -> datetime:
    t = str(texto or "").replace("Z", "+00:00")
    t = re.sub(r"\.(\d{6})\d+", r".\1", t)  # Classroom manda hasta 9 decimales
    return datetime.fromisoformat(t).astimezone(TZ)


def _repetida_de_classroom(curso: str, texto: str) -> bool:
    """¿Esta tarea ya está como tarea de Classroom de la misma clase? (evita duplicados)."""
    nuevas = set(_clave(texto).split()) - PALABRAS_VACIAS
    if len(nuevas) < 2:
        return False
    with closing(db()) as con:
        filas = con.execute("SELECT texto FROM items WHERE origen='classroom' AND detalle=? AND hecho=0",
                            (curso,)).fetchall()
    for f in filas:
        previas = set(_clave(f["texto"]).split()) - PALABRAS_VACIAS
        if previas and len(nuevas & previas) / min(len(nuevas), len(previas)) >= 0.6:
            return True
    return False


def sincronizar_anuncios() -> dict:
    desde = ahora() - timedelta(days=7)
    for curso_id, curso in _cursos_cache:
        try:
            r = google_api("GET", f"{CLASSROOM}/courses/{curso_id}/announcements",
                           params={"announcementStates": "PUBLISHED", "orderBy": "updateTime desc", "pageSize": 15})
        except GoogleError as ex:
            if ex.codigo in (403, 404):
                continue
            raise
        with closing(db()) as con, con:
            for a in r.get("announcements") or []:
                try:
                    creado = _rfc3339(a.get("creationTime"))
                except ValueError:
                    continue
                if creado < desde:
                    continue
                con.execute("INSERT OR IGNORE INTO classroom_anuncios(id, curso, texto, creado, enlace) VALUES(?,?,?,?,?)",
                            (a["id"], curso, (a.get("text") or "").strip()[:6000], creado.isoformat(timespec="seconds"),
                             a.get("alternateLink")))
    with closing(db()) as con:
        nuevos = con.execute("SELECT * FROM classroom_anuncios WHERE estado='nuevo' ORDER BY creado").fetchall()
    primera = estado_get("anuncios_listos") != "1"
    guardados = []
    for a in nuevos[:POR_VUELTA_ANUNCIOS]:
        estado, cid = "ignorado", None
        if _parece_util(a["texto"]):
            creado = datetime.fromisoformat(a["creado"])
            info = extraer(a["texto"], creado, None, "anuncio", contexto=f"Clase: {a['curso']}.")
            info["tareas"] = [t for t in info["tareas"] if not _repetida_de_classroom(a["curso"], t["texto"])]
            if info["tareas"] or info["datos"]:
                if not _sin_acentos(info["titulo"]).startswith(_sin_acentos(a["curso"])):
                    info["titulo"] = f"{a['curso']}: {info['titulo']}"[:90]
                cid = guardar_captura(archivo=f"anuncio:{a['id']}", origen="anuncio", inicio=creado, dur=None,
                                      lat=None, lon=None, lugar=None, info=info, transcripcion=a["texto"], ia_ok=True)
                actualizar_notas(creado.date())
                guardados.append(cid)
                estado = "guardado"
                if not primera:
                    enviar_o_guardar("📣 " + mensaje_captura(cid)
                                     + (f'\n<a href="{e(a["enlace"])}">Ver el anuncio</a>' if a["enlace"] else ""))
            else:
                estado = "sin_nada"
        with closing(db()) as con, con:
            con.execute("UPDATE classroom_anuncios SET estado=?, captura_id=? WHERE id=?", (estado, cid, a["id"]))
    quedan = max(0, len(nuevos) - POR_VUELTA_ANUNCIOS)
    if primera and not quedan:
        estado_set("anuncios_listos", "1")
        with closing(db()) as con:
            total = con.execute("SELECT count(*) FROM classroom_anuncios WHERE estado='guardado'").fetchone()[0]
        if total:
            enviar_o_guardar(f"📣 <b>Revisé los anuncios de Classroom de la última semana</b>\n"
                             f"{plural(total, 'anuncio traía', 'anuncios traían')} fechas o tareas: ya están en tu panel "
                             "y en tus pendientes. Desde ahora te aviso de cada anuncio nuevo que importe.")
    estado_set("anuncios_ultimo", ahora().isoformat(timespec="seconds"))
    estado_set("anuncios_error", "")
    if nuevos:
        log.info("Anuncios de Classroom: %d revisados, %d con fechas o tareas, %d en espera",
                 min(len(nuevos), POR_VUELTA_ANUNCIOS), len(guardados), quedan)
    return {"revisados": min(len(nuevos), POR_VUELTA_ANUNCIOS), "guardados": len(guardados), "quedan": quedan}


# ── Tareas de Eco → calendario "Eco" ──

def _q(texto: str) -> str:
    return urllib.parse.quote(texto, safe="")


def calendario_eco() -> str:
    cal = estado_get("google_calendario")
    if cal:
        try:
            google_api("GET", f"{CALENDAR}/calendars/{_q(cal)}")
            return cal
        except GoogleError as ex:
            if ex.codigo not in (404, 410):
                raise
            log.info("El calendario «Eco» ya no existe; lo creo de nuevo")
            with closing(db()) as con, con:
                con.execute("DELETE FROM google_eventos")
    r = google_api("POST", f"{CALENDAR}/calendars", {
        "summary": "Eco", "description": "Tareas, entregas y exámenes que anotó Eco.",
        "timeZone": CFG["notas"]["zona_horaria"]})
    estado_set("google_calendario", r["id"])
    return r["id"]


def _evento_de(t) -> dict:
    zona = CFG["notas"]["zona_horaria"]
    cuerpo = {"summary": t["texto"], "description": "Anotado por Eco." + (f"\n{t['enlace']}" if t["enlace"] else "")}
    if t["hora"]:
        ini = datetime.fromisoformat(f"{t['fecha']}T{t['hora']}")
        fin = ini + timedelta(minutes=30)
        cuerpo["start"] = {"dateTime": ini.isoformat(timespec="seconds"), "timeZone": zona}
        cuerpo["end"] = {"dateTime": fin.isoformat(timespec="seconds"), "timeZone": zona}
        minutos = int(CFG["notas"].get("aviso_antes_min", 60))
        cuerpo["reminders"] = {"useDefault": False, "overrides": [{"method": "popup", "minutes": minutos}]}
    else:
        d = date.fromisoformat(t["fecha"])
        cuerpo["start"] = {"date": d.isoformat()}
        cuerpo["end"] = {"date": (d + timedelta(days=1)).isoformat()}
        cuerpo["transparency"] = "transparent"  # no te marca como ocupado todo el día
        cuerpo["reminders"] = {"useDefault": False, "overrides": []}
    return cuerpo


def sincronizar_calendar() -> int:
    cal = calendario_eco()
    base = f"{CALENDAR}/calendars/{_q(cal)}/events"
    desde = (ahora().date() - timedelta(days=1)).isoformat()
    with closing(db()) as con:
        # Las de Classroom ya aparecen en tu calendario por el propio Classroom: no las duplicamos.
        tareas = con.execute("SELECT * FROM items WHERE tipo='tarea' AND hecho=0 AND fecha IS NOT NULL "
                             "AND coalesce(origen, '') != 'classroom'").fetchall()
        mapa = {f["item_id"]: f for f in con.execute("SELECT * FROM google_eventos").fetchall()}
    vivas: set[int] = set()
    cambios = 0
    for t in tareas:
        previo = mapa.get(t["id"])
        if previo is None and t["fecha"] < desde:
            continue  # lo viejo que nunca estuvo en el calendario no se sube
        vivas.add(t["id"])
        firma = f"{t['texto']}|{t['fecha']}|{t['hora']}"
        if previo is not None and previo["firma"] == firma:
            continue
        cuerpo = _evento_de(t)
        evento = None
        if previo is not None:
            try:
                google_api("PATCH", f"{base}/{_q(previo['evento'])}", cuerpo)
                evento = previo["evento"]
            except GoogleError as ex:
                if ex.codigo not in (404, 410):  # lo borraste a mano en Calendar: se vuelve a crear
                    raise
        if evento is None:
            evento = google_api("POST", base, cuerpo)["id"]
        with closing(db()) as con, con:
            con.execute("INSERT INTO google_eventos(item_id, evento, firma) VALUES(?,?,?) ON CONFLICT(item_id) "
                        "DO UPDATE SET evento=excluded.evento, firma=excluded.firma", (t["id"], evento, firma))
        cambios += 1
    for item_id, f in mapa.items():
        if item_id in vivas:
            continue
        try:  # tarea hecha, borrada o sin fecha: su evento se va
            google_api("DELETE", f"{base}/{_q(f['evento'])}")
        except GoogleError as ex:
            if ex.codigo not in (404, 410):
                raise
        with closing(db()) as con, con:
            con.execute("DELETE FROM google_eventos WHERE item_id=?", (item_id,))
        cambios += 1
    estado_set("calendar_ultimo", ahora().isoformat(timespec="seconds"))
    estado_set("calendar_error", "")
    if cambios:
        log.info("Calendar: %d cambios en el calendario «Eco»", cambios)
    return cambios


def google_hilo() -> None:
    ultimo_classroom = 0.0
    time.sleep(15)
    _google_evento.set()  # primera revisión apenas enciende Eco
    while True:
        avisado = _google_evento.wait(timeout=600)
        _google_evento.clear()
        if avisado:
            time.sleep(3)  # junta varios cambios seguidos en una sola vuelta
            _google_evento.clear()
        t = google_token_guardado()
        if not t or not google_cliente():
            continue
        g, alcances = CFG["google"], str(t.get("alcances") or "")
        cada = max(5, int(g.get("cada_min") or 20)) * 60
        if g.get("classroom", True) and (_google_forzar["classroom"] or time.time() - ultimo_classroom > cada):
            _google_forzar["classroom"] = False
            ultimo_classroom = time.time()
            if "classroom" not in alcances:
                estado_set("classroom_error", "No diste permiso para Classroom. Vuelve a conectar y deja marcadas "
                                              "las casillas de Classroom.")
            else:
                try:
                    sincronizar_classroom()
                except GoogleError as ex:
                    estado_set("classroom_error", _error_google(ex, "classroom"))
                    log.warning("Classroom: %s", ex)
                except Exception as ex:  # sin internet: se reintenta en la próxima vuelta
                    ultimo_classroom = 0.0
                    log.warning("Classroom no respondió (%s)", ex)
                if g.get("anuncios", True) and _cursos_cache:
                    if "classroom.announcements" not in alcances:
                        estado_set("anuncios_error", "Para leer los anuncios, vuelve a conectar Google "
                                                     "(Desconectar → Conectar con Google).")
                    else:
                        try:
                            if sincronizar_anuncios()["quedan"]:
                                ultimo_classroom = time.time() - cada + 120  # sigue en 2 min con el resto
                                siguiente = threading.Timer(125, _google_evento.set)
                                siguiente.daemon = True
                                siguiente.start()
                        except GoogleError as ex:
                            estado_set("anuncios_error", _error_google(ex, "classroom"))
                            log.warning("Anuncios de Classroom: %s", ex)
                        except Exception as ex:  # IA apagada o sin internet: se reintenta en la próxima vuelta
                            log.warning("No pude revisar los anuncios (%s)", ex)
        if g.get("calendar", True):
            if "calendar" not in alcances:
                estado_set("calendar_error", "No diste permiso para Calendar. Vuelve a conectar y deja marcada "
                                             "la casilla del calendario.")
                continue
            try:
                sincronizar_calendar()
            except GoogleError as ex:
                estado_set("calendar_error", _error_google(ex, "calendar"))
                log.warning("Calendar: %s", ex)
            except Exception as ex:
                log.warning("Calendar no respondió (%s)", ex)


def estado_google() -> dict:
    t = google_token_guardado() or {}
    alcances = str(t.get("alcances") or "")
    with closing(db()) as con:
        tareas_cr = con.execute("SELECT count(*) FROM items WHERE origen='classroom' AND hecho=0").fetchone()[0]
        eventos = con.execute("SELECT count(*) FROM google_eventos").fetchone()[0]
        anuncios_ok = con.execute("SELECT count(*) FROM classroom_anuncios WHERE estado='guardado'").fetchone()[0]
    return {
        "cliente": google_cliente() is not None, "conectado": bool(t), "email": t.get("email"),
        "error": estado_get("google_error") or None,
        "classroom": {"activo": bool(CFG["google"].get("classroom", True)), "permiso": "classroom" in alcances,
                      "ultimo": estado_get("classroom_ultimo"), "cursos": int(estado_get("classroom_cursos") or 0),
                      "pendientes": tareas_cr, "error": estado_get("classroom_error") or None},
        "anuncios": {"activo": bool(CFG["google"].get("anuncios", True)),
                     "permiso": "classroom.announcements" in alcances, "ultimo": estado_get("anuncios_ultimo"),
                     "guardados": anuncios_ok, "error": estado_get("anuncios_error") or None},
        "calendar": {"activo": bool(CFG["google"].get("calendar", True)), "permiso": "calendar" in alcances,
                     "ultimo": estado_get("calendar_ultimo"), "eventos": eventos,
                     "error": estado_get("calendar_error") or None},
    }


# ════════════════════════════ Actualizar la app del teléfono ════════════════════════════
# GitHub compila la app cada vez que subes cambios. La laptop baja esa versión sola (con un permiso
# de solo lectura) y se la ofrece al teléfono, que la instala con un toque. Sin entrar a GitHub.

_app_evento = threading.Event()


def _carpeta_app() -> Path:
    # Siempre la del Eco principal: los perfiles le ofrecen al teléfono la misma app que él bajó.
    return BASE / "datos" / "app"


def _github_token() -> str:
    if PERFIL:
        return ""  # la baja el Eco principal
    t = str(CFG["github"].get("token") or "").strip()
    if t:
        return t
    try:
        return str(json.loads((DATOS / "github.json").read_text(encoding="utf-8")).get("token") or "")
    except (OSError, ValueError):
        return ""


def guardar_github_token(token: str) -> None:
    token = token.strip()
    if not re.fullmatch(r"(github_pat_|ghp_)[A-Za-z0-9_]{20,}", token):
        raise ValueError("Eso no parece un token de GitHub (empieza con github_pat_).")
    (DATOS / "github.json").write_text(json.dumps({"token": token}), encoding="utf-8")
    estado_set("app_error", "")
    _app_evento.set()


def _github(url: str, binario: bool = False):
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json",
                                               "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "Eco-laptop"})
    # "unredirected": el token NO viaja a la página de descarga a la que GitHub redirige.
    req.add_unredirected_header("Authorization", f"Bearer {_github_token()}")
    with urllib.request.urlopen(req, timeout=180) as r:
        return r.read() if binario else json.load(r)


def info_app() -> dict | None:
    try:
        d = json.loads((_carpeta_app() / "version.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return d if (_carpeta_app() / "eco.apk").exists() else None


def revisar_app() -> None:
    repo = str(CFG["github"].get("repo") or "").strip()
    if not _github_token() or not repo:
        return
    nombre = str(CFG["github"].get("artefacto") or "Eco-apk")
    lista = _github(f"https://api.github.com/repos/{repo}/actions/artifacts?name={_q(nombre)}&per_page=10")
    vivos = [a for a in lista.get("artifacts") or [] if not a.get("expired")]
    estado_set("app_revisado", ahora().isoformat(timespec="seconds"))
    estado_set("app_error", "")
    if not vivos:
        return
    ultimo = max(vivos, key=lambda a: a.get("created_at") or "")
    actual = info_app()
    if (actual and str(actual.get("artefacto")) == str(ultimo["id"])) or estado_get("app_sin_version") == str(ultimo["id"]):
        return
    import zipfile
    crudo = _github(ultimo["archive_download_url"], binario=True)
    with zipfile.ZipFile(io.BytesIO(crudo)) as z:
        nombres = z.namelist()
        apk = next((n for n in nombres if n.lower().endswith(".apk")), None)
        version = json.loads(z.read("version.json")) if "version.json" in nombres else {}
        datos_apk = z.read(apk) if apk else b""
    if not datos_apk or not version.get("versionCode"):
        estado_set("app_sin_version", str(ultimo["id"]))  # compilada antes de este cambio: se ignora
        log.info("La app más reciente en GitHub no trae número de versión; espero la próxima")
        return
    carpeta = _carpeta_app()
    carpeta.mkdir(parents=True, exist_ok=True)
    tmp = carpeta / "eco.apk.part"
    tmp.write_bytes(datos_apk)
    tmp.replace(carpeta / "eco.apk")
    info = {"versionCode": int(version["versionCode"]), "versionName": str(version.get("versionName") or ""),
            "commit": version.get("commit"), "tamano": len(datos_apk),
            "sha256": hashlib.sha256(datos_apk).hexdigest(), "artefacto": ultimo["id"],
            "creado": ultimo.get("created_at"), "bajado": ahora().isoformat(timespec="seconds")}
    (carpeta / "version.json").write_text(json.dumps(info), encoding="utf-8")
    log.info("App del teléfono lista para instalar: versión %s", info["versionName"])
    if actual and info["versionCode"] > int(actual.get("versionCode") or 0):
        enviar_o_guardar(f"📲 <b>Versión nueva de la app Eco</b> ({e(info['versionName'])})\n"
                         "Abre Eco en tu teléfono y toca <b>Actualizar</b>.")


# ── Modelo de voz del teléfono ("Eco, recuérdame…") ──
# Un modelo chiquito de reconocimiento (Vosk, español, unos 40 MB) que corre en el teléfono sin
# internet y solo sirve para oír "Eco + orden". La laptop lo baja una vez y se lo pasa al teléfono,
# así la app no pesa 40 MB más en cada actualización.
VOZ_MODELO = "vosk-model-small-es-0.42"
VOZ_URL = f"https://alphacephei.com/vosk/models/{VOZ_MODELO}.zip"
_voz_lock = threading.Lock()
_voz_estado = {"bajando": False, "error": None}


def _carpeta_voz() -> Path:
    return BASE / "datos" / "voz"  # una sola copia para todos los perfiles


def info_voz() -> dict | None:
    try:
        d = json.loads((_carpeta_voz() / "voz.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return d if (_carpeta_voz() / f"{d.get('modelo')}.zip").exists() else None


def bajar_modelo_voz() -> None:
    if not _voz_lock.acquire(blocking=False):
        return  # ya se está bajando
    _voz_estado.update(bajando=True, error=None)
    try:
        import zipfile
        carpeta = _carpeta_voz()
        carpeta.mkdir(parents=True, exist_ok=True)
        destino = carpeta / f"{VOZ_MODELO}.zip"
        parcial = carpeta / f"{VOZ_MODELO}.zip.part"
        log.info("Bajando el modelo de voz para el teléfono (%s)…", VOZ_MODELO)
        req = urllib.request.Request(VOZ_URL, headers={"User-Agent": "Eco-laptop"})
        h = hashlib.sha256()
        with urllib.request.urlopen(req, timeout=60) as r, open(parcial, "wb") as f:
            while bloque := r.read(1 << 16):
                f.write(bloque)
                h.update(bloque)
        with zipfile.ZipFile(parcial) as z:
            nombres = z.namelist()
            if not any(n.endswith("am/final.mdl") for n in nombres) or z.testzip() is not None:
                raise ValueError("el archivo del modelo llegó dañado")
        parcial.replace(destino)
        info = {"modelo": VOZ_MODELO, "tamano": destino.stat().st_size, "sha256": h.hexdigest(),
                "bajado": ahora().isoformat(timespec="seconds")}
        (carpeta / "voz.json").write_text(json.dumps(info), encoding="utf-8")
        log.info("Modelo de voz listo (%.0f MB)", info["tamano"] / 1048576)
    except Exception as ex:
        _voz_estado["error"] = f"No pude bajar el modelo de voz ({ex}). Reviso otra vez cuando el teléfono lo pida."
        log.warning("%s", _voz_estado["error"])
        _limpiar(_carpeta_voz() / f"{VOZ_MODELO}.zip.part")
    finally:
        _voz_estado["bajando"] = False
        _voz_lock.release()


def estado_voz(pedir: bool = False) -> dict:
    """Lo que ve el teléfono. Con pedir=True, si la laptop no lo tiene, empieza a bajarlo."""
    info = info_voz()
    if info is None and pedir and not _voz_estado["bajando"]:
        threading.Thread(target=bajar_modelo_voz, name="voz", daemon=True).start()
        _voz_estado["bajando"] = True
    if info:
        return {"ok": True, "listo": True, **{k: info[k] for k in ("modelo", "tamano", "sha256")}}
    return {"ok": True, "listo": False, "bajando": _voz_estado["bajando"], "error": _voz_estado["error"]}


def actualizaciones_hilo() -> None:
    time.sleep(20)
    _app_evento.set()
    while True:
        _app_evento.wait(timeout=10 * 60)  # cada 10 min: la versión nueva llega pronto
        _app_evento.clear()
        try:
            revisar_app()
        except urllib.error.HTTPError as ex:
            estado_set("app_error", {
                401: "El token de GitHub no sirve o ya venció. Crea otro (README, sección 11).",
                403: "El token de GitHub no tiene permiso para ver «Actions» de tu repositorio.",
                404: "GitHub no encuentra el repositorio con ese token: revisa que le diste acceso al repositorio eco.",
            }.get(ex.code, f"GitHub respondió con error {ex.code}."))
            log.warning("Actualización de la app: GitHub respondió %s", ex.code)
        except Exception as ex:  # sin internet: se intenta en la próxima vuelta
            log.warning("No pude revisar si hay app nueva (%s)", ex)


# ════════════════════════════ Salud: avisar cuando algo deja de funcionar ════════════════════════════
# Cada 5 minutos Eco revisa sus piezas. Si algo falla, te avisa UNA vez por Telegram (y otra vez
# si sigue igual 12 horas después), y te dice cuando se arregla. De noche espera a la mañana.

ALERTAS: dict[str, str] = {}      # clave → texto de lo que está fallando ahora
_salud = {"ultimo": 0.0}


def _en_silencio(actual: datetime) -> bool:
    m = re.fullmatch(r"\s*(\d{1,2}:\d{2})\s*-\s*(\d{1,2}:\d{2})\s*", str(CFG["salud"].get("silencio") or ""))
    if not m:
        return False
    ini, fin = _hhmm(m.group(1), (22, 0)), _hhmm(m.group(2), (6, 30))
    hm = (actual.hour, actual.minute)
    return (hm >= ini or hm < fin) if ini > fin else (ini <= hm < fin)


ALERTAS_PERSONALES = {"telefono"}


def alerta(clave: str, activa: bool, texto: str = "", resuelto: str | None = None, repetir_h: float = 12) -> None:
    previo = estado_get(f"alerta_{clave}") or ""
    if not activa:
        ALERTAS.pop(clave, None)
        if previo:
            estado_set(f"alerta_{clave}", "")
            if resuelto and CFG["salud"].get("alertas", True):
                enviar_o_guardar(resuelto)
        return
    ALERTAS[clave] = texto
    actual = ahora()
    if not CFG["salud"].get("alertas", True) or _en_silencio(actual):
        return
    if clave not in ALERTAS_PERSONALES and not CFG["salud"].get("tecnicas", True):
        return  # se ve en el panel; por Telegram no (a esa persona no le toca arreglar modelos)
    if previo and actual - datetime.fromisoformat(previo) < timedelta(hours=repetir_h):
        return
    if enviar(texto):
        estado_set(f"alerta_{clave}", actual.isoformat(timespec="seconds"))


def _ollama_modelos() -> list[str] | None:
    try:
        with urllib.request.urlopen(CFG["ia"]["ollama_url"].rstrip("/") + "/api/tags", timeout=5) as r:
            return [m.get("name", "") for m in json.load(r).get("models", [])]
    except Exception:
        return None


def _tiene(modelos: list[str], nombre: str) -> bool:
    nombre = nombre.strip()
    return any(m == nombre or m == f"{nombre}:latest" or m.split(":")[0] == nombre for m in modelos)


def revisar_salud(forzar: bool = False) -> None:
    if not forzar and time.time() - _salud["ultimo"] < 300:
        return
    _salud["ultimo"] = time.time()
    ia = CFG["ia"]
    usa_ollama = str(ia.get("proveedor")).lower() == "ollama"
    alerta("gemini", (str(ia.get("proveedor")).lower() == "gemini" or bool(ia.get("gemini_preguntas")))
           and not _gemini_clave(),
           "🔴 <b>Elegiste Gemini pero falta su clave</b>\nPonla en <code>gemini_api_key</code> de config.toml "
           "(README, «Elige la IA»). Mientras tanto Eco usa la IA de la laptop.",
           resuelto="✅ Gemini ya tiene su clave.")

    # Ollama y sus modelos
    if usa_ollama or _modelo_embed():
        modelos = modelos_ollama(forzar=True)
        alerta("ollama", usa_ollama and modelos is None,
               "🔴 <b>Ollama no responde</b>\nLos momentos siguen llegando, pero no se pueden analizar. "
               "Abre <b>Ollama</b> en la laptop (ícono de la llama junto al reloj) o reinicia la laptop.",
               resuelto="✅ Ollama volvió a responder. Lo que quedó pendiente se procesa solo.")
        if modelos is not None:
            usado = modelo_chat()
            falta = usado if usa_ollama and not _tiene(modelos, usado) else None
            alerta("modelo_ia", bool(falta),
                   f"🔴 <b>Falta el modelo de IA</b> {e(falta)}\nEn PowerShell: <code>ollama pull {e(falta)}</code>")
            mejor = str(ia.get("ollama_mejor") or "").strip()
            alerta("modelo_mejor", usa_ollama and bool(mejor) and not _tiene(modelos, mejor),
                   f"💡 <b>Eco puede entender mucho mejor</b> lo que guardas (menos errores, no mezcla temas). "
                   f"Instala un modelo más nuevo (unos 3 GB). En PowerShell:\n<code>ollama pull {e(mejor)}</code>",
                   resuelto=f"✅ Listo: Eco ya usa {e(mejor)} para entender tus momentos.", repetir_h=24 * 7)
            emb = _modelo_embed()
            alerta("modelo_embed", bool(emb) and not _tiene(modelos, emb),
                   f"💡 Para que «pregúntale a Eco» entienda el significado y no solo palabras exactas, instala "
                   f"un modelo chico (unos 600 MB). En PowerShell:\n<code>ollama pull {e(emb)}</code>",
                   resuelto="✅ Listo: las preguntas ya buscan por significado.", repetir_h=24 * 7)

    # Google
    g = estado_google()
    if g["cliente"]:
        alerta("google", bool(g["error"]) and not g["conectado"],
               f"🔴 <b>Google se desconectó</b>\n{e(g['error'])}\nEn Chrome: http://localhost:{CFG['servidor']['puerto']} → Conectar con Google.",
               resuelto="✅ Google volvió a conectarse.")
        problema = g["classroom"]["error"] or g["calendar"]["error"] if g["conectado"] else None
        alerta("google_parcial", bool(problema), f"⚠️ <b>Classroom o Calendar con problemas</b>\n{e(problema)}",
               repetir_h=24)

    # Teléfono: la app se reporta cada 10 minutos
    tel = estado_telefono()
    horas = float(CFG["salud"].get("telefono_horas") or 3)
    perdido = bool(tel and tel["estado"] != "apagado" and tel["hace_min"] is not None and tel["hace_min"] > horas * 60)
    alerta("telefono", perdido,
           f"📵 <b>Tu teléfono no se reporta</b> desde las {e(tel['hora'] if tel else '')}.\nRevisa que Eco siga "
           "encendido en el teléfono y que Tailscale esté activo. Si Android lo cerró, ábrelo y toca Encender.",
           resuelto="✅ El teléfono volvió a reportarse.")

    # Audios atascados
    viejos = [f for f in ENTRADA.iterdir() if f.suffix.lower() in EXT_AUDIO + EXT_IMAGEN
              and time.time() - f.stat().st_mtime > 2 * 3600] if ENTRADA.exists() else []
    alerta("cola", bool(viejos),
           f"⚠️ <b>Hay {len(viejos)} {'archivo' if len(viejos) == 1 else 'archivos'} sin procesar</b> desde hace más de "
           "2 horas. Revisa el registro en el panel (o reinicia Eco desde el ícono junto al reloj).",
           resuelto="✅ Ya se procesó todo lo que estaba en espera.")

    # Espacio en disco
    import shutil
    libre = shutil.disk_usage(DATOS).free / 1024 ** 3
    alerta("disco", libre < 2, f"⚠️ <b>Queda poco espacio en la laptop</b> ({libre:.1f} GB). "
                               "Si se llena, Eco no puede guardar audios ni notas.", repetir_h=24)

    # Respaldo
    if CFG["respaldo"].get("activo", True):
        ultimo = estado_get("ultimo_respaldo")
        viejo = not ultimo or ahora() - datetime.fromisoformat(ultimo) > timedelta(days=3)
        alerta("respaldo", viejo and bool(estado_get("respaldo_error")),
               f"⚠️ <b>El respaldo diario lleva días fallando</b>\n{e(estado_get('respaldo_error'))}",
               resuelto="✅ El respaldo volvió a funcionar.", repetir_h=48)


# ── El teléfono se reporta ("latido") ──

def registrar_latido(datos: dict) -> None:
    info = {
        "estado": str(datos.get("estado") or "?")[:20],
        "bateria": datos.get("bateria"), "cargando": bool(datos.get("cargando")),
        "version": str(datos.get("version") or "")[:20], "pendientes": datos.get("pendientes"),
        "visto": ahora().isoformat(timespec="seconds"),
    }
    estado_set("telefono", json.dumps(info))


def estado_telefono() -> dict | None:
    try:
        info = json.loads(estado_get("telefono") or "")
    except ValueError:
        return None
    visto = datetime.fromisoformat(info["visto"])
    info["hace_min"] = int((ahora() - visto).total_seconds() // 60)
    info["hora"] = f"{visto:%H:%M}" + ("" if visto.date() == ahora().date() else f" del {fecha_corta(visto.date())}")
    return info


def estado_app() -> dict:
    info = info_app() or {}
    return {"token": bool(_github_token()), "compartida": bool(PERFIL), "version": info.get("versionName"), "codigo": info.get("versionCode"),
            "creado": info.get("creado"), "revisado": estado_get("app_revisado"),
            "error": estado_get("app_error") or None}


# ════════════════════════════ Servidor HTTP ════════════════════════════

def _nombre_seguro(nombre: str) -> str:
    base = re.sub(r"[^A-Za-z0-9_.-]", "_", Path(nombre or "").name)[:80].strip("._")
    if not base:
        base = f"eco_{int(time.time())}"
    return base if Path(base).suffix.lower() in EXT_AUDIO else base + ".wav"


# Lo que el panel muestra sobre Eco mientras corre.
ESTADO: dict = {"inicio": None, "ultimo_audio": None, "procesando": None}
_ip_fija = {"valor": None, "cuando": 0.0}


def direccion_fija() -> str | None:
    if time.time() - _ip_fija["cuando"] > 300:
        _ip_fija["valor"], _ip_fija["cuando"] = ip_tailscale(), time.time()
    return _ip_fija["valor"]


def _tarea_json(t, titulo: str | None = None) -> dict:
    hoy = ahora().date().isoformat()
    return {
        "id": t["id"], "texto": t["texto"], "fecha": t["fecha"], "hora": t["hora"],
        "cuando": _cuando_tarea(t), "hecho": bool(t["hecho"]),
        "hoy": t["fecha"] == hoy, "vencida": bool(t["fecha"] and t["fecha"] < hoy and not t["hecho"]),
        "captura_id": t["captura_id"], "de": titulo,
        "origen": t["origen"], "enlace": t["enlace"], "clase": t["detalle"],
    }


def _captura_json(con: sqlite3.Connection, c) -> dict:
    its = items_de(con, c["id"])
    ini = datetime.fromisoformat(c["inicio"])
    return {
        "id": c["id"], "fecha": ini.date().isoformat(), "hora": f"{ini:%H:%M}",
        "duracion": c["duracion"], "lugar": c["lugar"], "lat": c["lat"], "lon": c["lon"],
        "titulo": c["titulo"], "resumen": c["resumen"], "importancia": c["importancia"] or 3,
        "origen": c["origen"], "ia_ok": bool(c["ia_ok"]), "transcripcion": c["transcripcion"],
        "cronica": c["cronica"],
        "foto": bool(c["adjunto"]),
        "tareas": [_tarea_json(i) for i in its if i["tipo"] == "tarea"],
        "datos": [i["texto"] for i in its if i["tipo"] == "dato"],
        "ideas": [i["texto"] for i in its if i["tipo"] == "idea"],
        # Para editar: todo junto, con su id
        "items": [{"id": i["id"], "tipo": i["tipo"], "texto": i["texto"], "fecha": i["fecha"],
                   "hora": i["hora"], "hecho": bool(i["hecho"])} for i in its],
    }


def api_reuniones(tipo: str = "reunion") -> dict:
    """Las reuniones (o clases, o "todas") recientes y las que la laptop todavía está procesando.
    La usan la app del teléfono y el apartado Reuniones del panel."""
    tipos = CHAT_TIPOS if tipo == "todas" else ((tipo,) if tipo in CHAT_TIPOS else ("reunion",))
    marcas = ",".join("?" * len(tipos))
    with closing(db()) as con:
        filas = con.execute(
            "SELECT c.id, c.origen, c.inicio, c.duracion, c.titulo, c.resumen, c.cronica, "
            "(c.transcripcion IS NOT NULL AND c.transcripcion != '') AS hay_texto, "
            "(SELECT count(*) FROM chat_mensajes m WHERE m.captura_id=c.id AND m.rol='yo') AS preguntas "
            f"FROM capturas c WHERE c.origen IN ({marcas}) ORDER BY c.inicio DESC LIMIT 60", tipos).fetchall()
        en_curso = con.execute(
            f"SELECT clave, tipo, nombre, inicio, estado FROM sesiones WHERE tipo IN ({marcas}) AND estado != 'lista' "
            "ORDER BY inicio DESC", tipos).fetchall()
    reuniones = []
    for c in filas:
        ini = datetime.fromisoformat(c["inicio"])
        reuniones.append({
            "id": c["id"], "tipo": c["origen"], "fecha": fecha_larga(ini.date()), "fecha_iso": ini.date().isoformat(),
            "hora": f"{ini:%H:%M}", "duracion": c["duracion"],
            "titulo": c["titulo"] or TIPOS_SESION[c["origen"]], "resumen": (c["resumen"] or "")[:240],
            "cronica": bool(c["cronica"]), "transcripcion": bool(c["hay_texto"]), "preguntas": c["preguntas"],
        })
    procesando = []
    for s in en_curso:
        ini = datetime.fromisoformat(s["inicio"])
        procesando.append({"clave": s["clave"], "tipo": s["tipo"], "nombre": s["nombre"], "hora": f"{ini:%H:%M}",
                           "estado": s["estado"]})
    return {"ok": True, "reuniones": reuniones, "procesando": procesando, "chat": chat_activo()}


def api_reunion(cid: int | None = None, clave: str | None = None) -> dict | None:
    """Una reunión completa (con su crónica) para la app del teléfono. Con `clave` (la de la grabación)
    dice en qué va: grabando, procesando o lista. None = no existe."""
    with closing(db()) as con:
        if cid is None:
            ses = con.execute("SELECT * FROM sesiones WHERE clave=?", (_clave_segura(clave),)).fetchone() if clave else None
            if ses is None:
                return None
            if ses["captura_id"] is None:
                return {"ok": True, "estado": "borrada" if ses["estado"] == "lista" else ses["estado"], "reunion": None}
            cid = ses["captura_id"]
        c = con.execute("SELECT * FROM capturas WHERE id=? AND origen IN ('reunion', 'clase')", (cid,)).fetchone()
        if not c:
            return None
        its = items_de(con, c["id"])
        preguntas = con.execute("SELECT count(*) FROM chat_mensajes WHERE captura_id=? AND rol='yo'", (cid,)).fetchone()[0]
    ini = datetime.fromisoformat(c["inicio"])
    return {"ok": True, "estado": "lista", "chat": chat_activo(), "reunion": {
        "id": c["id"], "tipo": c["origen"], "titulo": c["titulo"] or TIPOS_SESION[c["origen"]],
        "fecha": fecha_larga(ini.date()), "hora": f"{ini:%H:%M}", "preguntas": preguntas,
        "transcripcion": bool(c["transcripcion"]),
        "duracion": c["duracion"], "lugar": c["lugar"], "resumen": c["resumen"] or "", "cronica": c["cronica"],
        "tareas": [{"texto": i["texto"], "cuando": _cuando_tarea(i), "hecho": bool(i["hecho"])}
                   for i in its if i["tipo"] == "tarea"],
        "datos": [i["texto"] for i in its if i["tipo"] == "dato"],
        "ideas": [i["texto"] for i in its if i["tipo"] == "idea"],
    }}


def api_estado(es_local: bool) -> dict:
    hoy = ahora().date().isoformat()
    with closing(db()) as con:
        momentos_hoy = con.execute("SELECT count(*) FROM capturas WHERE substr(inicio,1,10)=?", (hoy,)).fetchone()[0]
        pendientes_n = con.execute("SELECT count(*) FROM items WHERE tipo='tarea' AND hecho=0").fetchone()[0]
        prox = con.execute(
            "SELECT * FROM items WHERE tipo='tarea' AND hecho=0 AND fecha >= ? "
            "ORDER BY fecha, hora IS NULL, hora LIMIT 1", (hoy,)).fetchone()
    puerto = int(CFG["servidor"]["puerto"])
    fija = direccion_fija()
    ia = CFG["ia"]
    return {
        "ok": True, "inicio": ESTADO["inicio"], "ultimo_audio": ESTADO["ultimo_audio"],
        "procesando": ESTADO["procesando"], "en_cola": COLA.qsize(),
        "de_fondo": _fondo["n"],   # apuntes de Notion o respuestas del chat que se están haciendo aparte
        "procesador": ESTADO.get("procesador"),   # "mitad" mientras usas la laptop, "todo" cuando la dejas sola
        "direccion_fija": f"{fija}:{puerto}" if fija else None,
        "direccion_wifi": f"{ip_local()}:{puerto}",
        "ia": f"{ia['proveedor']} · " + {"ollama": modelo_chat, "gemini": lambda: ia["gemini_modelo"]}.get(
            ia["proveedor"], lambda: ia["claude_modelo"])(),
        "whisper": estado_whisper(), "whisper_cargado": bool(_modelos),
        "telefono": estado_telefono(), "alertas": [{"clave": k, "texto": t} for k, t in ALERTAS.items()],
        "semantica": estado_semantica() if es_local else None,
        "telegram": bool(CFG["telegram"].get("token") and CFG["telegram"].get("chat_id")),
        "telegram_bot": (bot_usuario() or True) if es_local and CFG["telegram"].get("token") else None,
        "momentos_hoy": momentos_hoy, "pendientes": pendientes_n,
        "proximo": _tarea_json(prox) if prox else None,
        "hoy": hoy, "es_local": es_local, "notas": str(NOTAS) if es_local else None,
        "sesiones": sesiones_en_curso(),
        "clase": CLASE.estado() if CLASE is not None else None,
        "clase_tipo": tipo_laptop() if CLASE is not None else None,
        "respaldo": estado_respaldo() if es_local else None,
        "notion": notion_activo() if es_local else None,
        "chat": chat_activo(),
        "google": estado_google() if es_local and google_activo() else None,
        "google_activo": google_activo(), "finanzas": fin_activo(),
        "app": estado_app() if es_local else None,
        "perfil": PERFIL or None, "nombre": str(CFG["usuario"].get("nombre") or ""),
        "telegram_enlace": enlace_telegram() if es_local and CFG["telegram"].get("token")
                           and not CFG["telegram"].get("chat_id") else None,
    }


def api_dias() -> list:
    with closing(db()) as con:
        filas = con.execute(
            "SELECT substr(inicio,1,10) AS dia, count(*) AS n FROM capturas "
            "GROUP BY dia ORDER BY dia DESC LIMIT 180").fetchall()
    return [{"fecha": f["dia"], "momentos": f["n"]} for f in filas]


def api_momentos(fecha: str | None, q: str | None) -> list:
    with closing(db()) as con:
        if q:
            patron = f"%{q}%"
            filas = con.execute(
                "SELECT DISTINCT c.* FROM capturas c LEFT JOIN items i ON i.captura_id=c.id "
                "WHERE c.titulo LIKE ? OR c.resumen LIKE ? OR c.transcripcion LIKE ? OR c.lugar LIKE ? "
                "OR i.texto LIKE ? ORDER BY c.inicio DESC LIMIT 60", (patron,) * 5).fetchall()
        else:
            dia = _fecha_valida(fecha) or ahora().date().isoformat()
            filas = con.execute("SELECT * FROM capturas WHERE substr(inicio,1,10)=? ORDER BY inicio",
                                (dia,)).fetchall()
        resultado = [_captura_json(con, c) for c in filas]
    if q and len(resultado) < 5:
        # Pocas coincidencias exactas: se suman las que hablan de lo mismo con otras palabras.
        try:
            ya = {m["id"] for m in resultado}
            extra = []
            for cid, _texto, _p in buscar_semantico(q, k=20, minimo=0.45):
                if cid not in ya:
                    ya.add(cid)
                    extra.append(cid)
            with closing(db()) as con:
                for cid in extra[:10]:
                    c = con.execute("SELECT * FROM capturas WHERE id=?", (cid,)).fetchone()
                    if c:
                        resultado.append({**_captura_json(con, c), "parecido": True})
        except Exception:
            pass
    return resultado


# Lo que dijiste tú (en un momento, nota, voz o foto). Lo de clases, reuniones y anuncios se queda
# en su momento: son muchos datos y no son recordatorios tuyos.
ORIGENES_PERSONALES = ("audio", "voz", "texto", "foto")


def api_pendientes() -> list:
    """Todo lo que tienes por hacer, de cualquier día, hasta que lo marques como hecho."""
    with closing(db()) as con:
        filas = con.execute(
            "SELECT i.*, c.titulo AS de, c.inicio AS de_inicio, g.evento AS en_calendar FROM items i "
            "LEFT JOIN capturas c ON c.id=i.captura_id LEFT JOIN google_eventos g ON g.item_id=i.id "
            "WHERE i.tipo='tarea' AND i.hecho=0 "
            "ORDER BY i.fecha IS NULL, i.fecha, i.hora IS NULL, i.hora, i.id LIMIT 200").fetchall()
    return [{**_tarea_json(f, f["de"]), "de_fecha": (f["de_inicio"] or "")[:10] or None,
             "en_calendar": bool(f["en_calendar"])} for f in filas]


def api_recordar() -> list:
    """Lo que dijiste para no olvidar (datos e ideas): se queda hasta que lo marques como listo."""
    marcas = ",".join("?" * len(ORIGENES_PERSONALES))
    with closing(db()) as con:
        filas = con.execute(
            "SELECT i.*, c.titulo AS de, c.inicio AS de_inicio FROM items i LEFT JOIN capturas c ON c.id=i.captura_id "
            f"WHERE i.tipo IN ('dato', 'idea') AND i.hecho=0 AND (i.captura_id IS NULL OR c.origen IN ({marcas})) "
            "ORDER BY coalesce(c.inicio, '') DESC, i.id DESC LIMIT 200", ORIGENES_PERSONALES).fetchall()
    return [{**_tarea_json(f, f["de"]), "tipo": f["tipo"], "de_fecha": (f["de_inicio"] or "")[:10] or None}
            for f in filas]


def api_marcar_tarea(item_id: int, hecho: bool) -> dict | None:
    """Marca como hecha una tarea, o como "listo" algo de Para recordar (no se borra: se archiva)."""
    with closing(db()) as con, con:
        fila = con.execute("SELECT i.*, c.inicio FROM items i LEFT JOIN capturas c ON c.id=i.captura_id "
                           "WHERE i.id=?", (item_id,)).fetchone()
        if not fila:
            return None
        con.execute("UPDATE items SET hecho=? WHERE id=?", (int(hecho), item_id))
    actualizar_notas(datetime.fromisoformat(fila["inicio"]).date() if fila["inicio"] else None)
    with closing(db()) as con:
        return _tarea_json(con.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone())


def api_nuevo_pendiente(datos: dict) -> dict | None:
    """Pendiente escrito a mano en el panel. Con fecha, va a tu Google Calendar."""
    texto = re.sub(r"\s+", " ", str(datos.get("texto") or "")).strip()[:300]
    if not texto:
        return None
    fecha = _fecha_valida(datos.get("fecha")) if datos.get("fecha") else None
    hora = _hora_valida(datos.get("hora")) if datos.get("hora") else None
    f, h, ts = calcular_recordatorio(fecha, hora, ahora())
    with closing(db()) as con, con:
        iid = con.execute("INSERT INTO items(captura_id, tipo, texto, fecha, hora, recordar_ts, origen) "
                          "VALUES(NULL, 'tarea', ?, ?, ?, ?, 'panel')", (texto, f, h, ts)).lastrowid
    actualizar_notas(None)
    log.info("Pendiente #%d agregado desde el panel", iid)
    with closing(db()) as con:
        return _tarea_json(con.execute("SELECT * FROM items WHERE id=?", (iid,)).fetchone())


def api_fecha_item(datos: dict) -> dict | None:
    """Ponerle (o quitarle) fecha y hora a algo. Lo de Para recordar pasa a ser tarea: así va al calendario."""
    item_id = int(datos["id"])
    fecha = _fecha_valida(datos.get("fecha")) if datos.get("fecha") else None
    hora = _hora_valida(datos.get("hora")) if datos.get("hora") and fecha else None
    with closing(db()) as con, con:
        fila = con.execute("SELECT i.*, c.inicio FROM items i LEFT JOIN capturas c ON c.id=i.captura_id "
                           "WHERE i.id=?", (item_id,)).fetchone()
        if not fila or fila["origen"] == "classroom":  # las fechas de Classroom las pone el profe
            return None
        f, h, ts = calcular_recordatorio(fecha, hora, ahora())
        con.execute("UPDATE items SET tipo='tarea', fecha=?, hora=?, recordar_ts=?, recordado=0 WHERE id=?",
                    (f, h, ts, item_id))
    actualizar_notas(datetime.fromisoformat(fila["inicio"]).date() if fila["inicio"] else None)
    with closing(db()) as con:
        return _tarea_json(con.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone())


def migrar_recordar() -> None:
    """Una sola vez: lo que ya habías guardado como "dato" pero es una deuda o algo por hacer
    pasa a Pendientes (por ejemplo, "Deudas con Steven")."""
    if estado_get("migracion_recordar") == "1":
        return
    marcas = ",".join("?" * len(ORIGENES_PERSONALES))
    with closing(db()) as con, con:
        filas = con.execute(
            "SELECT i.id, i.texto FROM items i JOIN capturas c ON c.id=i.captura_id "
            f"WHERE i.tipo IN ('dato', 'idea') AND i.hecho=0 AND c.origen IN ({marcas})",
            ORIGENES_PERSONALES).fetchall()
        movidas = [f["id"] for f in filas if parece_tarea(f["texto"])]
        for iid in movidas:
            con.execute("UPDATE items SET tipo='tarea' WHERE id=?", (iid,))
    estado_set("migracion_recordar", "1")
    if movidas:
        log.info("Pasé %d cosas de 'datos' a Pendientes (deudas y cosas por hacer)", len(movidas))
        try:
            render_pendientes()
        except OSError:
            pass


# ── Editar y borrar desde el panel ──

TIPOS_ITEM = ("tarea", "dato", "idea")


def api_guardar_momento(datos: dict) -> dict | None:
    """Guarda lo que editaste: título, resumen, importancia y la lista completa de tareas, datos e ideas.
    Lo que ya no viene en la lista se borra; lo nuevo (sin id) se agrega."""
    cid = int(datos["id"])
    with closing(db()) as con, con:
        c = con.execute("SELECT * FROM capturas WHERE id=?", (cid,)).fetchone()
        if not c:
            return None
        titulo = str(datos.get("titulo") or "").strip()[:90] or c["titulo"]
        resumen = str(datos["resumen"]).strip()[:1500] if datos.get("resumen") is not None else (c["resumen"] or "")
        try:
            importancia = max(1, min(5, int(datos.get("importancia") or c["importancia"] or 3)))
        except (TypeError, ValueError):
            importancia = c["importancia"] or 3
        transcripcion_vieja = (archivo_transcripcion(c) if c["origen"] in TIPOS_SESION
                               and (c["transcripcion"] or c["cronica"]) else None)
        con.execute("UPDATE capturas SET titulo=?, resumen=?, importancia=? WHERE id=?",
                    (titulo, resumen, importancia, cid))

        if isinstance(datos.get("items"), list):
            actuales = {i["id"]: i for i in items_de(con, cid)}
            quedan: set[int] = set()
            for it in datos["items"][:120]:
                if not isinstance(it, dict) or it.get("tipo") not in TIPOS_ITEM:
                    continue
                tipo = it["tipo"]
                texto = re.sub(r"\s+", " ", str(it.get("texto") or "")).strip()[:300]
                if not texto:
                    continue
                fecha = _fecha_valida(it.get("fecha")) if tipo == "tarea" and it.get("fecha") else None
                hora = _hora_valida(it.get("hora")) if tipo == "tarea" else None
                try:
                    previo = actuales.get(int(it["id"])) if it.get("id") is not None else None
                except (TypeError, ValueError):
                    previo = None
                if previo is None:
                    f, h, ts = calcular_recordatorio(fecha, hora, ahora()) if tipo == "tarea" else (None, None, None)
                    con.execute("INSERT INTO items(captura_id, tipo, texto, fecha, hora, recordar_ts) VALUES(?,?,?,?,?,?)",
                                (cid, tipo, texto, f, h, ts))
                    continue
                quedan.add(previo["id"])
                if tipo != "tarea":
                    con.execute("UPDATE items SET tipo=?, texto=?, fecha=NULL, hora=NULL, recordar_ts=NULL, "
                                "recordado=0, hecho=0 WHERE id=?", (tipo, texto, previo["id"]))
                elif previo["tipo"] != "tarea" or (fecha, hora) != (previo["fecha"], previo["hora"]):
                    f, h, ts = calcular_recordatorio(fecha, hora, ahora())  # nueva fecha → nuevo aviso
                    con.execute("UPDATE items SET tipo='tarea', texto=?, fecha=?, hora=?, recordar_ts=?, recordado=0 "
                                "WHERE id=?", (texto, f, h, ts, previo["id"]))
                else:
                    con.execute("UPDATE items SET texto=? WHERE id=?", (texto, previo["id"]))
            for iid in set(actuales) - quedan:
                con.execute("DELETE FROM items WHERE id=?", (iid,))

    indexar(cid)
    with closing(db()) as con:
        c = con.execute("SELECT * FROM capturas WHERE id=?", (cid,)).fetchone()
        respuesta = _captura_json(con, c)
    if transcripcion_vieja is not None:
        escribir_transcripcion(cid)
        if transcripcion_vieja != archivo_transcripcion(c):
            _limpiar(transcripcion_vieja)  # cambió el título: el archivo se renombra
    actualizar_notas(datetime.fromisoformat(c["inicio"]).date())
    log.info("Momento #%d editado desde el panel", cid)
    return respuesta


def api_borrar_momento(cid: int) -> bool:
    with closing(db()) as con, con:
        c = con.execute("SELECT * FROM capturas WHERE id=?", (cid,)).fetchone()
        if not c:
            return False
        con.execute("DELETE FROM items WHERE captura_id=?", (cid,))
        con.execute("DELETE FROM vectores WHERE captura_id=?", (cid,))
        con.execute("DELETE FROM chat_mensajes WHERE captura_id=?", (cid,))
        con.execute("UPDATE classroom_anuncios SET captura_id=NULL WHERE captura_id=?", (cid,))
        if HAY_INDICE:
            con.execute("DELETE FROM indice WHERE captura_id=?", (cid,))
        # La sesión queda marcada como lista (sin momento), así una parte que llegue tarde no la revive.
        for s in con.execute("SELECT id FROM sesiones WHERE captura_id=?", (cid,)).fetchall():
            con.execute("UPDATE sesiones SET captura_id=NULL, estado='lista' WHERE id=?", (s["id"],))
            con.execute("UPDATE sesion_partes SET texto='' WHERE sesion_id=?", (s["id"],))
        con.execute("DELETE FROM capturas WHERE id=?", (cid,))
    if c["origen"] in TIPOS_SESION and (c["transcripcion"] or c["cronica"]):
        _limpiar(archivo_transcripcion(c))
    if c["adjunto"]:
        _limpiar(NOTAS / c["adjunto"])
    _vec_version[0] += 1
    actualizar_notas(datetime.fromisoformat(c["inicio"]).date())
    log.info("Momento #%d borrado desde el panel", cid)
    return True


def ruta_foto(cid: int) -> Path | None:
    with closing(db()) as con:
        c = con.execute("SELECT adjunto FROM capturas WHERE id=?", (cid,)).fetchone()
    if not c or not c["adjunto"]:
        return None
    ruta = (NOTAS / c["adjunto"]).resolve()
    if NOTAS.resolve() not in ruta.parents or not ruta.is_file():
        return None
    return ruta


def datos_conexion() -> dict:
    """Lo que necesita el teléfono para conectarse, en un enlace que cabe en un código QR."""
    puerto = int(CFG["servidor"]["puerto"])
    fija = direccion_fija()
    wifi = f"{ip_local()}:{puerto}"
    principal = f"{fija}:{puerto}" if fija else wifi
    consulta = urllib.parse.urlencode({"v": 1, "d": principal, "w": wifi, "t": str(CFG["servidor"]["token"])})
    enlace = f"eco://conectar?{consulta}"
    # Para un teléfono lejos (otra casa): una página que se abre con Tailscale y deja instalar y conectar.
    instalar = f"http://{principal}/instalar?" + urllib.parse.urlencode({"t": str(CFG["servidor"]["token"])})
    svg = None
    try:
        import segno
        svg = segno.make(enlace, error="m", micro=False).svg_inline(
            scale=1, border=3, dark="#0A0A12", light="#FFFFFF", omitsize=True, svgclass="qr")
    except Exception as ex:  # segno sin instalar: el panel muestra los datos para escribirlos a mano
        log.warning("Sin código QR (%s); corre instalar_inicio.bat", ex)
    return {"direccion": principal, "fija": bool(fija), "svg": svg, "enlace": enlace, "instalar": instalar,
            "nombre": str(CFG["usuario"].get("nombre") or "")}


def pagina_instalar() -> bytes:
    """La página que abre el teléfono nuevo (con Tailscale encendido): bajar la app, conectarla y
    conectar Telegram, cada cosa con un solo botón. Solo se muestra con el token correcto."""
    c = datos_conexion()
    q = urllib.parse.urlencode({"t": str(CFG["servidor"]["token"])})
    nombre = str(CFG["usuario"].get("nombre") or "").strip()
    if nombre == DEFAULTS["usuario"]["nombre"]:
        nombre = ""
    app = info_app()
    pasos: list[str] = []
    if app:
        mb = f"{(app.get('tamano') or 0) / 1048576:.0f} MB"
        pasos.append(f"""<h2>Descarga la app</h2>
<a class="boton" href="/instalar/eco.apk?{html.escape(q)}" download="Eco.apk">Descargar Eco · {html.escape(mb)}</a>
<p>Cuando termine, toca el archivo y luego <b>Instalar</b>.</p>
<p class="nota">Si el teléfono pide permiso para <b>instalar apps desconocidas</b>, toca Configuración, activa
Permitir y regresa. Si Chrome avisa que el archivo puede ser dañino, toca <b>Descargar de todos modos</b>:
es la app de Eco y viene de la laptop.</p>""")
    else:
        pasos.append("""<h2>Descarga la app</h2>
<p>La app todavía no está lista en la laptop. Pídele a quien te mandó este enlace que te la envíe por
WhatsApp; ábrela y toca <b>Instalar</b>.</p>""")
    pasos.append(f"""<h2>Conéctala con la laptop</h2>
<a class="boton" href="{html.escape(c['enlace'])}">Conectar Eco</a>
<p>Se abre Eco y te pregunta si conectar: toca <b>Conectar</b>.</p>
<p class="nota">Deja <b>Tailscale</b> siempre encendido: es el camino entre tu teléfono y la laptop.</p>""")
    if CFG["telegram"].get("token"):
        if CFG["telegram"].get("chat_id"):
            pasos.append("""<h2>Avisos por Telegram</h2><p class="listo">Listo: Telegram ya está conectado.</p>""")
        else:
            enlace = enlace_telegram()
            pasos.append("""<h2>Recibe tus avisos en Telegram</h2>""" + (
                f"""<a class="boton secundario" href="{html.escape(enlace)}">Abrir Telegram</a>
<p>Toca <b>Iniciar</b> en el chat que se abre. Ahí te llegan tus recordatorios y te puedes escribir con Eco.</p>"""
                if enlace else "<p>La laptop no pudo hablar con Telegram ahora. Vuelve a abrir esta página en un rato.</p>"))
    pasos.append("""<h2>Enciéndela</h2>
<p>En Eco toca <b>Encender</b> y acepta los permisos: micrófono, notificaciones y ubicación.</p>
<p>Luego abre la sección <b>Emergencia</b> y agrega a las personas a las que Eco debe avisar si algo
te pasa. Nunca les manda nada sin que tú lo confirmes.</p>""")
    lista = "".join(f'<li><span class="n" aria-hidden="true">{i}</span><div>{p}</div></li>' for i, p in enumerate(pasos, 1))
    titulo = f"Eco de {html.escape(nombre)}" if nombre else "Instala Eco"
    cuerpo = f"""<!doctype html><html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><meta name="robots" content="noindex">
<meta name="color-scheme" content="dark"><title>{titulo}</title>
<style>
:root{{--fondo:#0A0A12;--sup:#14141F;--linea:#2A2A3D;--texto:#EEEEF6;--suave:#A3A3BA;--tenue:#8A8AA3;
--violeta:#6B5BF5;--violeta2:#4A3BD6;--lila:#B8AEFF;--ok:#3DDC97}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--fondo);color:var(--texto);
font:400 1.125rem/1.55 "Segoe UI Variable Text","Segoe UI",Roboto,system-ui,sans-serif;-webkit-text-size-adjust:100%}}
main{{max-width:560px;margin:0 auto;padding:32px 16px 48px}}
.marca{{display:flex;align-items:center;gap:12px}}
.marca svg{{width:44px;height:44px;flex:none}}
h1{{margin:0;font:650 clamp(1.75rem,1.4rem + 2vw,2.25rem)/1.15 Roboto,"Segoe UI Variable Display",system-ui,sans-serif;letter-spacing:-.01em}}
.sub{{margin:16px 0 32px;color:var(--suave)}}
ol{{list-style:none;margin:0;padding:0;display:grid;gap:16px}}
li{{display:flex;gap:16px;padding:24px 20px;border-radius:20px;background:var(--sup);border:1px solid var(--linea)}}
.n{{flex:none;width:36px;height:36px;border-radius:50%;display:grid;place-items:center;
background:rgba(107,91,245,.18);color:var(--lila);font-weight:700;font-variant-numeric:tabular-nums}}
li div{{min-width:0;flex:1}}
h2{{margin:4px 0 12px;font:600 1.25rem/1.3 Roboto,system-ui,sans-serif}}
p{{margin:12px 0 0;color:var(--suave)}} b{{color:var(--texto);font-weight:600}}
.nota{{font-size:1rem;color:var(--tenue)}}
.listo{{color:var(--ok)}}
.boton{{display:flex;align-items:center;justify-content:center;min-height:56px;padding:0 20px;border-radius:14px;
background:var(--violeta);color:#fff;font-weight:600;text-decoration:none;transition:background-color .15s,transform .1s}}
.boton:hover{{background:var(--violeta2)}} .boton:active{{transform:scale(.98)}}
.boton.secundario{{background:transparent;color:var(--lila);box-shadow:inset 0 0 0 1.5px var(--lila)}}
:focus-visible{{outline:3px solid var(--lila);outline-offset:3px}}
footer{{margin-top:32px;font-size:.9375rem;color:var(--tenue)}}
@media (prefers-reduced-motion:reduce){{*{{transition:none!important}}}}
</style></head><body><main>
<header class="marca"><svg viewBox="0 0 44 44" aria-hidden="true">
<circle cx="22" cy="22" r="21" fill="none" stroke="#6B5BF5" stroke-width="1.5"/>
<circle cx="22" cy="22" r="15" fill="none" stroke="#6B5BF5" stroke-opacity=".5" stroke-width="1.6"/>
<circle cx="22" cy="22" r="9.5" fill="none" stroke="#B8AEFF" stroke-width="2"/><circle cx="22" cy="22" r="4" fill="#fff"/></svg>
<h1>{titulo}</h1></header>
<p class="sub">Tu memoria de bolsillo. Haz estos pasos en orden, desde este teléfono.</p>
<ol>{lista}</ol>
<footer>Para guardar algo que acabas de oír: dos toques rápidos al botón de <b>subir volumen</b>.<br>
Este enlace es personal: no lo compartas.</footer>
</main></body></html>"""
    return cuerpo.encode()


def pagina_enlace_malo() -> bytes:
    return ("""<!doctype html><html lang="es"><head><meta charset="utf-8"><meta name="viewport"
content="width=device-width, initial-scale=1"><meta name="robots" content="noindex"><title>Eco</title>
<style>body{margin:0;min-height:100vh;display:grid;place-items:center;padding:16px;background:#0A0A12;color:#EEEEF6;
font:400 1.125rem/1.5 Roboto,"Segoe UI",system-ui,sans-serif}main{max-width:440px;padding:32px 24px;border-radius:20px;
background:#14141F;border:1px solid #2A2A3D}h1{margin:0 0 8px;font-size:1.5rem}p{margin:0;color:#A3A3BA}</style>
</head><body><main><h1>Este enlace ya no sirve</h1><p>Pídele a quien te lo mandó uno nuevo, sacado del panel de
Eco en la laptop.</p></main></body></html>""").encode()


_PANEL: bytes | None = None


def panel_html() -> bytes:
    global _PANEL
    if _PANEL is None:
        _PANEL = (BASE / "panel.html").read_bytes()
    return _PANEL


# ════════════════════════════ Finanzas ════════════════════════════
# Lo que ganas y lo que gastas, por cuenta (Personal, Empresa…). Aquí no hay bancos ni contraseñas: solo lo
# que tú anotas desde el panel, la app, Telegram o la voz. Los montos se guardan en centavos (enteros) para
# que las sumas nunca fallen por decimales.

# clave, nombre, color y palabras con las que Eco la reconoce cuando dictas o escribes un gasto
# (sin acentos; «_» = espacio). Los colores son ocho tonos que se distinguen bien sobre el fondo oscuro
# (también con daltonismo); por eso se repiten entre categorías que casi nunca van juntas, y el nombre
# siempre va escrito al lado.
FIN_CATEGORIAS: dict[str, list[tuple[str, str, str, str]]] = {
    "gasto": [
        ("comida", "Comida y súper", "#C98500",
         "super supermercado despensa mercado comida pan tortilla leche huevo verdura fruta selectos walmart tienda arroz frijol"),
        ("restaurantes", "Comer fuera", "#D95926",
         "almuerzo desayuno cena pupusa pizza hamburguesa cafe restaurante comedor pollo campero refresco soda gaseosa "
         "snack churro cafeteria chalet tacos helado sorbete licuado refrigerio"),
        ("transporte", "Transporte", "#3987E5",
         "bus buses pasaje uber taxi gasolina moto parqueo transporte microbus indrive coaster viaje"),
        ("educacion", "Educación", "#9085E9",
         "colegio colegiatura cuaderno libro lapiz lapicero copias fotocopia impresion curso matricula utiles uniforme "
         "examen cartulina tarea_de escuela universidad clase"),
        ("salud", "Salud", "#199E70",
         "medicina farmacia doctor medico dentista consulta pastilla clinica lentes hospital vitamina examen_de_sangre"),
        ("trabajo", "Trabajo y herramientas", "#008300",
         "dominio hosting servidor licencia herramienta proveedor plantilla freelance oficina"),
        ("tecnologia", "Tecnología", "#D55181",
         "celular telefono laptop cargador audifono cable mouse teclado memoria usb computadora pantalla funda protector"),
        ("suscripciones", "Suscripciones", "#E66767",
         "netflix spotify youtube premium suscripcion chatgpt claude canva figma icloud disney hbo prime mensualidad"),
        ("hogar", "Casa y servicios", "#3987E5",
         "luz agua internet renta alquiler gas recibo casa wifi cable_de_tv limpieza"),
        ("ropa", "Ropa y cuidado", "#C98500",
         "ropa zapato camisa pantalon corte barberia peluqueria tenis calcetin perfume desodorante"),
        ("ocio", "Ocio y salidas", "#D55181",
         "cine juego videojuego salida fiesta paseo concierto partido entrada boleto"),
        ("regalos", "Regalos y familia", "#E66767",
         "regalo cumpleanos mama papa abuelo abuela hermano hermana novia ofrenda diezmo"),
        ("recargas", "Saldo y recargas", "#199E70", "recarga saldo paquete datos tigo claro movistar digicel"),
        ("deudas", "Deudas y préstamos", "#9085E9", "deuda prestamo cuota le_debia le_pague_a abono"),
        ("publicidad", "Publicidad", "#D95926", "anuncio ads publicidad promocion pauta facebook instagram tiktok"),
        ("impuestos", "Impuestos y trámites", "#008300", "iva impuesto tramite dui nit multa comision banco"),
        ("otros", "Otros", "#8C8CA6", ""),
    ],
    "ingreso": [
        ("clientes", "Clientes y proyectos", "#199E70",
         "cliente proyecto pagina web sitio logo diseno landing anticipo factura tienda_en_linea"),
        ("sueldo", "Sueldo", "#3987E5", "sueldo salario quincena planilla"),
        ("mesada", "Mesada y familia", "#9085E9", "mesada mama papa abuelo abuela tio tia"),
        ("ventas", "Ventas", "#C98500", "vendi venta"),
        ("regalo", "Regalos", "#D55181", "regalo regalaron cumpleanos"),
        ("reembolso", "Reembolsos y cobros", "#D95926", "reembolso devolvieron devolvio me_debia vuelto"),
        ("otros_ingresos", "Otros ingresos", "#8C8CA6", ""),
    ],
}
FIN_CAT: dict[str, tuple[str, str, str]] = {"ahorro": ("Ahorro", "#199E70", "ahorro")}  # clave → nombre, color, tipo
_FIN_PALABRAS: dict[str, list[tuple[str, re.Pattern]]] = {"gasto": [], "ingreso": []}
for _tipo, _lista in FIN_CATEGORIAS.items():
    for _clave_cat, _nombre_cat, _color_cat, _palabras_cat in _lista:
        FIN_CAT[_clave_cat] = (_nombre_cat, _color_cat, _tipo)
        if _palabras_cat:
            _alternativas = "|".join(re.escape(p.replace("_", " ")) for p in _palabras_cat.split())
            _FIN_PALABRAS[_tipo].append((_clave_cat, re.compile(rf"\b(?:{_alternativas})")))
FIN_OTROS = {"gasto": "otros", "ingreso": "otros_ingresos", "ahorro": "ahorro"}
FIN_PERIODOS = ("dia", "semana", "mes", "anio")


def fin_activo() -> bool:
    return bool(CFG.get("finanzas", {}).get("activo", True))


def dinero(centavos: int) -> str:
    """1486 → "$14.86"."""
    signo = "-" if centavos < 0 else ""
    return f"{signo}{CFG.get('finanzas', {}).get('moneda') or '$'}{abs(centavos) / 100:,.2f}"


def _fin_centavos(valor) -> int | None:
    """"3.50", "3,5", "$1,200" o 12 → centavos. None si no es un monto válido (o es cero)."""
    if isinstance(valor, bool) or valor is None:
        return None
    if isinstance(valor, (int, float)):
        n = float(valor)
    else:
        t = re.sub(r"[^\d.,]", "", str(valor))
        if "," in t and "." in t:
            t = t.replace(",", "")                      # 1,234.50
        elif "," in t:
            entero, _, dec = t.rpartition(",")
            t = f"{entero.replace(',', '')}.{dec}" if len(dec) <= 2 else t.replace(",", "")   # 3,50 o 1,200
        try:
            n = float(t)
        except ValueError:
            return None
    if not math.isfinite(n):
        return None
    c = round(n * 100)
    return c if 0 < c <= 10_000_000_000 else None


def _fin_centavos_con_signo(valor) -> int | None:
    """Como _fin_centavos, pero acepta cero y negativos («-25», «−3.50»): un saldo puede estar en rojo."""
    if isinstance(valor, bool) or valor is None:
        return None
    t = str(valor).strip().replace("−", "-")
    negativo = t.startswith("-")
    t = t.lstrip("-").strip()
    if t and re.fullmatch(r"[$\s]*0+(?:[.,]0*)?", t):
        return 0
    c = _fin_centavos(t)
    return None if c is None else (-c if negativo else c)


def _mes_mas(d: date, n: int) -> date:
    """El día 1 del mes que está n meses después (o antes) del de d."""
    m = d.year * 12 + d.month - 1 + n
    return date(max(1, min(9999, m // 12)), m % 12 + 1, 1)


def _fin_de_mes(d: date) -> date:
    return _mes_mas(d, 1) - timedelta(days=1)


def fin_periodo(tipo: str, ref: date) -> tuple[date, date, str]:
    """Primer y último día del periodo que contiene a ref, y cómo se llama."""
    if tipo == "dia":
        return ref, ref, fecha_larga(ref).capitalize()
    if tipo == "semana":
        lunes = ref - timedelta(days=ref.weekday())
        dom = lunes + timedelta(days=6)
        if lunes.month == dom.month:
            titulo = f"Semana del {lunes.day} al {dom.day} de {MESES[dom.month - 1]}"
        else:
            titulo = f"Semana del {lunes.day} de {MESES[lunes.month - 1][:3]} al {dom.day} de {MESES[dom.month - 1][:3]}"
        return lunes, dom, titulo
    if tipo == "anio":
        return date(ref.year, 1, 1), date(ref.year, 12, 31), str(ref.year)
    return ref.replace(day=1), _fin_de_mes(ref), f"{MESES[ref.month - 1].capitalize()} de {ref.year}"


def _fin_mover(tipo: str, ref: date, n: int) -> date:
    try:
        if tipo == "dia":
            return ref + timedelta(days=n)
        if tipo == "semana":
            return ref + timedelta(days=7 * n)
        if tipo == "anio":
            return date(max(1, min(9999, ref.year + n)), 1, 1)
        return _mes_mas(ref, n)
    except OverflowError:
        return ref


def _fin_cuentas(con: sqlite3.Connection) -> list[sqlite3.Row]:
    filas = con.execute("SELECT * FROM fin_cuentas WHERE archivada=0 ORDER BY id").fetchall()
    if not filas:  # la primera vez: una cuenta para ti y otra para tu negocio (se pueden renombrar)
        creado = ahora().isoformat(timespec="seconds")
        con.executemany("INSERT INTO fin_cuentas(nombre, tipo, creado) VALUES(?,?,?)",
                        [("Personal", "personal", creado), ("Empresa", "empresa", creado)])
        con.commit()
        filas = con.execute("SELECT * FROM fin_cuentas WHERE archivada=0 ORDER BY id").fetchall()
    return filas


def _fin_cuenta(con: sqlite3.Connection, valor=None) -> sqlite3.Row:
    """La cuenta con ese id; si no existe, la de siempre (la que elegiste con /cuenta, o la primera)."""
    cuentas = _fin_cuentas(con)
    ids = []
    for v in (valor, (con.execute("SELECT valor FROM estado WHERE clave='fin_cuenta'").fetchone() or [None])[0]):
        try:
            ids.append(int(v))
        except (TypeError, ValueError):
            pass
    for cid in ids:
        for c in cuentas:
            if c["id"] == cid:
                return c
    return cuentas[0]


def _fin_totales(con: sqlite3.Connection, cuenta: int, desde: date, hasta: date) -> dict:
    """Lo que entró, salió y apartaste. Los ajustes de saldo (lo que corregiste a mano para que cuadre con lo que
    de verdad tienes) no son gasto ni ingreso: solo cuentan en lo que te queda."""
    t = {"ingreso": 0, "gasto": 0, "ahorro": 0, "ajuste": 0}
    for f in con.execute("SELECT tipo, COALESCE(SUM(monto), 0) AS s FROM fin_movimientos WHERE cuenta_id=? "
                         "AND fecha>=? AND fecha<=? GROUP BY tipo", (cuenta, desde.isoformat(), hasta.isoformat())):
        if f["tipo"] in t:
            t[f["tipo"]] = int(f["s"])
    t["queda"] = t["ingreso"] - t["gasto"] - t["ahorro"] + t["ajuste"]
    return t


def _fin_por_categoria(con: sqlite3.Connection, cuenta: int, desde: date, hasta: date,
                       tipo: str = "gasto") -> list[dict]:
    filas = con.execute("SELECT categoria, SUM(monto) AS s FROM fin_movimientos WHERE cuenta_id=? AND tipo=? "
                        "AND fecha>=? AND fecha<=? GROUP BY categoria ORDER BY s DESC",
                        (cuenta, tipo, desde.isoformat(), hasta.isoformat())).fetchall()
    total = sum(f["s"] for f in filas) or 1
    salida = []
    for f in filas:
        nombre, color, _ = FIN_CAT.get(f["categoria"], FIN_CAT["otros"])
        salida.append({"clave": f["categoria"], "nombre": nombre, "color": color, "total": int(f["s"]),
                       "pct": round(f["s"] * 100 / total)})
    return salida


def _fin_mov_json(m) -> dict:
    nombre, color, _ = (("Ajuste de saldo", "#8A8A93", "ajuste") if m["tipo"] == "ajuste"
                        else FIN_CAT.get(m["categoria"], FIN_CAT["otros"]))
    return {"id": m["id"], "cuenta": m["cuenta_id"], "tipo": m["tipo"], "monto": m["monto"],
            "categoria": m["categoria"], "nombre": nombre, "color": color, "nota": m["nota"] or "",
            "fecha": m["fecha"], "origen": m["origen"] or "", "meta": m["meta_id"]}


def _fin_serie(con: sqlite3.Connection, cuenta: int, tipo: str, ref: date) -> list[dict]:
    """Las barras: últimos 7 días, últimas 6 semanas, últimos 6 meses o los 12 meses del año."""
    tramos: list[tuple[date, date, str]] = []
    if tipo == "dia":
        for i in range(6, -1, -1):
            d = ref - timedelta(days=i)
            tramos.append((d, d, DIAS[d.weekday()][:3]))
    elif tipo == "semana":
        lunes = ref - timedelta(days=ref.weekday())
        for i in range(5, -1, -1):
            ini = lunes - timedelta(days=7 * i)
            tramos.append((ini, ini + timedelta(days=6), f"{ini.day}/{ini.month}"))
    elif tipo == "anio":
        for mes in range(1, 13):
            ini = date(ref.year, mes, 1)
            tramos.append((ini, _fin_de_mes(ini), MESES[mes - 1][:3]))
    else:
        for i in range(5, -1, -1):
            ini = _mes_mas(ref, -i)
            tramos.append((ini, _fin_de_mes(ini), MESES[ini.month - 1][:3]))
    salida = []
    for ini, fin, etiqueta in tramos:
        t = _fin_totales(con, cuenta, ini, fin)
        salida.append({"etiqueta": etiqueta, "gasto": t["gasto"], "ingreso": t["ingreso"], "actual": ini <= ref <= fin})
    return salida


def _fin_presupuestos(con: sqlite3.Connection, cuenta: int, ref: date) -> list[dict]:
    """Los presupuestos son por mes: cuánto llevas gastado en cada categoría en el mes de ref."""
    ini, fin = ref.replace(day=1), _fin_de_mes(ref)
    gastado = {c["clave"]: c["total"] for c in _fin_por_categoria(con, cuenta, ini, fin)}
    salida = []
    for p in con.execute("SELECT * FROM fin_presupuestos WHERE cuenta_id=? ORDER BY monto DESC", (cuenta,)):
        nombre, color, _ = FIN_CAT.get(p["categoria"], FIN_CAT["otros"])
        llevas = gastado.get(p["categoria"], 0)
        salida.append({"categoria": p["categoria"], "nombre": nombre, "color": color, "limite": p["monto"],
                       "gastado": llevas, "resta": p["monto"] - llevas})
    return salida


def _fin_metas(con: sqlite3.Connection, cuenta: int, hoy: date) -> list[dict]:
    salida = []
    for m in con.execute("SELECT * FROM fin_metas WHERE cuenta_id=? ORDER BY id", (cuenta,)).fetchall():
        ahorrado = int(con.execute("SELECT COALESCE(SUM(monto), 0) FROM fin_movimientos WHERE meta_id=? AND tipo='ahorro'",
                                   (m["id"],)).fetchone()[0])
        falta = max(0, m["objetivo"] - ahorrado)
        por_semana, dias = None, None
        if m["fecha"]:
            dias = (date.fromisoformat(m["fecha"]) - hoy).days
            if falta and dias >= 0:
                por_semana = math.ceil(falta / max(1, math.ceil(dias / 7)))
        salida.append({"id": m["id"], "nombre": m["nombre"], "objetivo": m["objetivo"], "ahorrado": ahorrado,
                       "falta": falta, "fecha": m["fecha"], "dias": dias, "por_semana": por_semana,
                       "pct": min(100, round(ahorrado * 100 / m["objetivo"])) if m["objetivo"] else 0})
    return salida


def _fin_vence(dia: int, mes: date) -> date:
    """El día de pago dentro de ese mes (el 31 en febrero es el 28)."""
    return mes.replace(day=min(dia, _fin_de_mes(mes).day))


def _fin_fijos(con: sqlite3.Connection, cuenta: int, hoy: date) -> list[dict]:
    salida = []
    mes = hoy.isoformat()[:7]
    for f in con.execute("SELECT * FROM fin_fijos WHERE cuenta_id=? ORDER BY dia, id", (cuenta,)):
        nombre, color, _ = FIN_CAT.get(f["categoria"], FIN_CAT["otros"])
        vence = _fin_vence(f["dia"], hoy)
        salida.append({"id": f["id"], "tipo": f["tipo"], "monto": f["monto"], "categoria": f["categoria"],
                       "nombre": nombre, "color": color, "nota": f["nota"], "dia": f["dia"],
                       "listo": f["registrado"] == mes, "vence": vence.isoformat(), "en_dias": (vence - hoy).days})
    return salida


def _fin_consejo(con: sqlite3.Connection, cuenta: int, hoy: date, metas: list[dict], fijos: list[dict]) -> dict:
    """La ayuda para ahorrar: cuánto puedes gastar por día y dos o tres observaciones de este mes."""
    ini, fin = hoy.replace(day=1), _fin_de_mes(hoy)
    t = _fin_totales(con, cuenta, ini, fin)
    por_pagar = sum(f["monto"] for f in fijos if f["tipo"] == "gasto" and not f["listo"])
    dias = (fin - hoy).days + 1
    libre = t["queda"] - por_pagar
    diario = max(0, libre // dias)
    textos: list[str] = []
    if not (t["ingreso"] or t["gasto"] or t["ahorro"]):
        textos.append("Anota lo que entra y lo que sale este mes. Con una semana de datos ya te puedo aconsejar.")
        return {"diario": 0, "dias": dias, "por_pagar": por_pagar, "libre": libre, "textos": textos}
    if t["ingreso"] and libre < 0:
        textos.append(f"Vas {dinero(-libre)} por encima de lo que entró este mes"
                      + (" contando tus pagos fijos" if por_pagar else "") + ". Frena lo que no sea necesario.")
    elif t["ingreso"]:
        textos.append(f"Puedes gastar hasta {dinero(diario)} por día y llegar bien a fin de mes"
                      + (f" (ya aparté {dinero(por_pagar)} de pagos fijos)." if por_pagar else "."))
    a_ini = _mes_mas(hoy, -1)
    antes = {c["clave"]: c["total"] for c in _fin_por_categoria(con, cuenta, a_ini, _fin_de_mes(a_ini))}
    ahora_cat = _fin_por_categoria(con, cuenta, ini, fin)
    sube = [(c["total"] - antes[c["clave"]], c) for c in ahora_cat
            if antes.get(c["clave"]) and c["total"] > antes[c["clave"]] * 1.2 and c["total"] - antes[c["clave"]] >= 500]
    if sube:
        extra, c = max(sube, key=lambda x: x[0])
        textos.append(f"En {c['nombre']} llevas {dinero(c['total'])}: {dinero(extra)} más que todo el mes pasado.")
    elif ahora_cat and t["gasto"]:
        c = ahora_cat[0]
        textos.append(f"Tu gasto más grande es {c['nombre']}: {dinero(c['total'])} ({c['pct']} % de lo que salió).")
    pct = int(CFG.get("finanzas", {}).get("ahorro_pct") or 0)
    if pct and t["ingreso"] and t["ahorro"] * 100 < t["ingreso"] * pct:
        meta = next((m for m in metas if m["falta"]), None)
        sugerido = t["ingreso"] * pct // 100 - t["ahorro"]
        if meta:
            textos.append(f"Para cumplir tu {pct} % de ahorro te falta apartar {dinero(sugerido)} este mes "
                          f"para «{meta['nombre']}».")
        else:
            textos.append(f"Aparta {dinero(sugerido)} ({pct} % de lo que entró) antes de gastarlo. "
                          "Crea una meta de ahorro y yo te llevo la cuenta.")
    elif pct and t["ingreso"] and t["ahorro"]:
        textos.append(f"Ya apartaste {dinero(t['ahorro'])} este mes ({t['ahorro'] * 100 // t['ingreso']} % de lo que entró). Bien.")
    return {"diario": diario, "dias": dias, "por_pagar": por_pagar, "libre": libre, "textos": textos[:3]}


def _fin_racha(con: sqlite3.Connection, cuenta: int, hoy: date, diario: int) -> dict:
    """Tu racha: cuántos días seguidos (contando hoy) no te pasaste de lo que puedes gastar al día ([diario]).
    Hoy cuenta mientras no te pases; no se cuentan los días antes de tu primer movimiento. Igual que en el teléfono."""
    desde = hoy - timedelta(days=366)
    por_dia = {f[0]: f[1] for f in con.execute(
        "SELECT fecha, sum(monto) FROM fin_movimientos WHERE cuenta_id=? AND tipo='gasto' AND fecha>=? AND fecha<=? "
        "GROUP BY fecha", (cuenta, desde.isoformat(), hoy.isoformat()))}
    primero = con.execute("SELECT min(fecha) FROM fin_movimientos WHERE cuenta_id=?", (cuenta,)).fetchone()[0]
    hoy_gasto = por_dia.get(hoy.isoformat(), 0)
    dias = 0
    if diario > 0 and primero:
        d = hoy
        while dias < 366 and d.isoformat() >= primero:
            if por_dia.get(d.isoformat(), 0) > diario:
                break
            dias += 1
            d -= timedelta(days=1)
    return {"dias": dias, "diario": diario, "hoy": hoy_gasto, "pasado": diario > 0 and hoy_gasto > diario}


def _fin_categorias_json(con: sqlite3.Connection, cuenta: int) -> dict:
    """Las categorías de gasto e ingreso; primero las que más usas en esa cuenta (últimos 4 meses), «Otros» al final."""
    desde = (ahora().date() - timedelta(days=120)).isoformat()
    usos = {f["categoria"]: f["n"] for f in con.execute(
        "SELECT categoria, count(*) AS n FROM fin_movimientos WHERE cuenta_id=? AND fecha>=? GROUP BY categoria",
        (cuenta, desde))}
    salida = {}
    for tipo, lista in FIN_CATEGORIAS.items():
        orden = sorted(lista, key=lambda c: (c[0] == FIN_OTROS[tipo], -usos.get(c[0], 0)))  # estable: empates como arriba
        salida[tipo] = [{"clave": k, "nombre": n, "color": col} for k, n, col, _ in orden]
    return salida


def api_finanzas(params: dict) -> dict:
    """Todo lo que pinta la pantalla de Finanzas (panel y teléfono) para una cuenta y un periodo."""
    if not fin_activo():
        return {"ok": False, "error": "apagado"}
    hoy = ahora().date()
    tipo = params.get("periodo") if params.get("periodo") in FIN_PERIODOS else "mes"
    ref = date.fromisoformat(_fecha_valida(params.get("ref")) or hoy.isoformat())
    desde, hasta, titulo = fin_periodo(tipo, ref)
    a_desde, a_hasta, _ = fin_periodo(tipo, _fin_mover(tipo, ref, -1))
    with closing(db()) as con:
        cuentas = _fin_cuentas(con)
        cuenta = _fin_cuenta(con, params.get("cuenta"))
        cid = cuenta["id"]
        movs = con.execute("SELECT * FROM fin_movimientos WHERE cuenta_id=? AND fecha>=? AND fecha<=? "
                           "ORDER BY fecha DESC, id DESC LIMIT 500", (cid, desde.isoformat(), hasta.isoformat())).fetchall()
        metas = _fin_metas(con, cid, hoy)
        fijos = _fin_fijos(con, cid, hoy)
        saldo = _fin_totales(con, cid, date(1, 1, 1), date(9999, 12, 31))["queda"]
        # Lo que traías de antes del periodo: «Te queda» (solo el periodo) + esto = lo que tienes al final.
        de_antes = _fin_totales(con, cid, date(1, 1, 1), desde - timedelta(days=1))["queda"]
        consejo = _fin_consejo(con, cid, hoy, metas, fijos)
        return {
            "ok": True, "hoy": hoy.isoformat(), "moneda": CFG.get("finanzas", {}).get("moneda") or "$",
            "cuentas": [{"id": c["id"], "nombre": c["nombre"], "tipo": c["tipo"]} for c in cuentas],
            "cuenta": cid,
            "categorias": _fin_categorias_json(con, cid),
            "periodo": {"tipo": tipo, "ref": ref.isoformat(), "desde": desde.isoformat(), "hasta": hasta.isoformat(),
                        "titulo": titulo, "anterior": _fin_mover(tipo, ref, -1).isoformat(),
                        "siguiente": _fin_mover(tipo, ref, 1).isoformat(), "es_actual": desde <= hoy <= hasta},
            "totales": _fin_totales(con, cid, desde, hasta),
            "antes": _fin_totales(con, cid, a_desde, a_hasta),
            "saldo": saldo, "de_antes": de_antes,
            "por_categoria":_fin_por_categoria(con, cid, desde, hasta),
            "por_categoria_ingreso": _fin_por_categoria(con, cid, desde, hasta, "ingreso"),
            "serie": _fin_serie(con, cid, tipo, ref),
            "presupuestos": _fin_presupuestos(con, cid, ref),
            "metas": metas, "fijos": fijos,
            "consejo": consejo,
            "racha": _fin_racha(con, cid, hoy, consejo["diario"]),
            "movimientos": [_fin_mov_json(m) for m in movs],
            "ahorro_pct": int(CFG.get("finanzas", {}).get("ahorro_pct") or 0),
        }


def api_finanzas_todo(params: dict) -> dict:
    """Todas tus finanzas de una sola vez, para que el teléfono guarde su copia y funcione sin la laptop.
    Lleva una «version» (la huella de los datos): si el teléfono ya tiene esa, solo se le dice que está al día."""
    if not fin_activo():
        return {"ok": False, "error": "apagado"}
    with closing(db()) as con:
        cuentas = _fin_cuentas(con)
        ids = {c["id"] for c in cuentas}   # lo de las cuentas quitadas no viaja
        datos = {
            "moneda": CFG.get("finanzas", {}).get("moneda") or "$",
            "ahorro_pct": int(CFG.get("finanzas", {}).get("ahorro_pct") or 0),
            "cuentas": [{"id": c["id"], "nombre": c["nombre"], "tipo": c["tipo"]} for c in cuentas],
            "cuenta_defecto": _fin_cuenta(con)["id"],
            "categorias": {tipo: [{"clave": k, "nombre": n, "color": col} for k, n, col, _ in lista]
                           for tipo, lista in FIN_CATEGORIAS.items()},
            "movimientos": [
                {"id": m["id"], "cuenta": m["cuenta_id"], "tipo": m["tipo"], "monto": m["monto"],
                 "categoria": m["categoria"], "nota": m["nota"] or "", "fecha": m["fecha"],
                 "origen": m["origen"] or "", "meta": m["meta_id"] or 0, "uid": m["uid"] or ""}
                for m in con.execute("SELECT * FROM fin_movimientos ORDER BY id") if m["cuenta_id"] in ids],
            "presupuestos": [{"cuenta": p["cuenta_id"], "categoria": p["categoria"], "monto": p["monto"]}
                             for p in con.execute("SELECT * FROM fin_presupuestos ORDER BY cuenta_id, categoria")
                             if p["cuenta_id"] in ids],
            "metas": [{"id": m["id"], "cuenta": m["cuenta_id"], "nombre": m["nombre"], "objetivo": m["objetivo"],
                       "fecha": m["fecha"] or ""}
                      for m in con.execute("SELECT * FROM fin_metas ORDER BY id") if m["cuenta_id"] in ids],
            "fijos": [{"id": f["id"], "cuenta": f["cuenta_id"], "tipo": f["tipo"], "monto": f["monto"],
                       "categoria": f["categoria"], "nota": f["nota"], "dia": f["dia"],
                       "registrado": f["registrado"] or ""}
                      for f in con.execute("SELECT * FROM fin_fijos ORDER BY dia, id") if f["cuenta_id"] in ids],
        }
    version = hashlib.sha1(json.dumps(datos, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]
    if params.get("v") == version:
        return {"ok": True, "igual": True, "version": version}
    return {"ok": True, "version": version, "hoy": ahora().date().isoformat(), **datos}


def _fin_aviso_presupuesto(cuenta_id: int, categoria: str, fecha: str) -> str | None:
    """Avisa una sola vez al llegar al 80 % y al 100 % del presupuesto del mes."""
    mes = fecha[:7]
    if mes != ahora().date().isoformat()[:7]:
        return None
    ini = date.fromisoformat(mes + "-01")
    with closing(db()) as con:
        p = con.execute("SELECT monto FROM fin_presupuestos WHERE cuenta_id=? AND categoria=?",
                        (cuenta_id, categoria)).fetchone()
        if not p or not p["monto"]:
            return None
        gastado = int(con.execute("SELECT COALESCE(SUM(monto), 0) FROM fin_movimientos WHERE cuenta_id=? AND tipo='gasto' "
                                  "AND categoria=? AND fecha>=? AND fecha<=?",
                                  (cuenta_id, categoria, ini.isoformat(), _fin_de_mes(ini).isoformat())).fetchone()[0])
        cuenta = con.execute("SELECT nombre FROM fin_cuentas WHERE id=?", (cuenta_id,)).fetchone()
    limite = p["monto"]
    nivel = 100 if gastado >= limite else 80 if gastado * 100 >= limite * 80 else 0
    clave = f"fin_presu:{cuenta_id}:{categoria}:{mes}"
    try:
        previo = int(estado_get(clave) or 0)
    except ValueError:
        previo = 0
    if nivel <= previo:
        if nivel < previo:
            estado_set(clave, nivel)  # borraste un gasto: el aviso puede volver a salir
        return None
    estado_set(clave, nivel)
    nombre = FIN_CAT.get(categoria, FIN_CAT["otros"])[0]
    de = f" ({cuenta['nombre']})" if cuenta else ""
    if gastado > limite:
        return f"⚠️ Te pasaste del presupuesto de {nombre}{de}: llevas {dinero(gastado)} de {dinero(limite)}."
    if nivel == 100:
        return f"⚠️ Llegaste al tope del presupuesto de {nombre}{de}: {dinero(limite)}."
    return (f"🟡 Ya usaste el {gastado * 100 // limite} % del presupuesto de {nombre}{de}: "
            f"te quedan {dinero(limite - gastado)} este mes.")


def _fin_sugerir_ahorro(cuenta_id: int, monto: int) -> str | None:
    pct = int(CFG.get("finanzas", {}).get("ahorro_pct") or 0)
    if pct <= 0 or monto * pct // 100 < 1:
        return None
    aparte = monto * pct // 100
    with closing(db()) as con:
        meta = next((m for m in _fin_metas(con, cuenta_id, ahora().date()) if m["falta"]), None)
    if meta:
        return (f"💡 Aparta {dinero(aparte)} ({pct} %) para «{meta['nombre']}» antes de gastarlo: "
                f"te faltarían {dinero(max(0, meta['falta'] - aparte))}.")
    return f"💡 Aparta {dinero(aparte)} ({pct} %) antes de gastarlo. Crea una meta de ahorro en Finanzas y te llevo la cuenta."


def _fin_meta_lograda(meta_id: int) -> str | None:
    with closing(db()) as con, con:
        m = con.execute("SELECT * FROM fin_metas WHERE id=?", (meta_id,)).fetchone()
        if not m or m["avisada"]:
            return None
        ahorrado = con.execute("SELECT COALESCE(SUM(monto), 0) FROM fin_movimientos WHERE meta_id=? AND tipo='ahorro'",
                               (meta_id,)).fetchone()[0]
        if ahorrado < m["objetivo"]:
            return None
        con.execute("UPDATE fin_metas SET avisada=1 WHERE id=?", (meta_id,))
    return f"🎉 ¡Meta cumplida! Juntaste {dinero(ahorrado)} para «{m['nombre']}»."


def fin_registrar(cuenta_id: int, tipo: str, monto: int, categoria: str, nota: str, fecha: str, origen: str,
                  uid: str | None = None, meta_id: int | None = None, captura_id: int | None = None,
                  por_telegram: bool = True) -> tuple[dict, list[str]]:
    """Guarda un movimiento. Devuelve el movimiento y los avisos que provocó (presupuesto, ahorro, meta).
    Con por_telegram, los avisos importantes también te llegan al chat."""
    with closing(db()) as con, con:
        if uid:  # el teléfono reintenta lo que anotaste sin conexión: no se duplica
            ya = con.execute("SELECT * FROM fin_movimientos WHERE uid=?", (uid,)).fetchone()
            if ya:
                return _fin_mov_json(ya), []
        cur = con.execute(
            "INSERT INTO fin_movimientos(cuenta_id, tipo, monto, categoria, nota, fecha, creado, origen, uid, meta_id, "
            "captura_id) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (cuenta_id, tipo, monto, categoria, nota[:120], fecha, ahora().isoformat(timespec="seconds"), origen,
             uid, meta_id, captura_id))
        fila = con.execute("SELECT * FROM fin_movimientos WHERE id=?", (cur.lastrowid,)).fetchone()
    importantes: list[str] = []
    consejos: list[str] = []
    if tipo == "gasto":
        importantes.append(_fin_aviso_presupuesto(cuenta_id, categoria, fecha))
    elif tipo == "ingreso":
        consejos.append(_fin_sugerir_ahorro(cuenta_id, monto))
    elif meta_id:
        importantes.append(_fin_meta_lograda(meta_id))
    importantes = [a for a in importantes if a]
    if por_telegram:
        for a in importantes:
            enviar_o_guardar(e(a))
    return _fin_mov_json(fila), importantes + [a for a in consejos if a]


def _fin_texto(valor, largo: int) -> str:
    return re.sub(r"\s+", " ", str(valor or "")).strip()[:largo]


def api_finanzas_cambio(accion: str, datos: dict) -> tuple[int, dict]:
    """Los cambios que mandan el panel y el teléfono. Devuelve el código HTTP y la respuesta."""
    if not fin_activo():
        return 404, {"ok": False, "error": "apagado"}
    mal = (400, {"ok": False})
    hoy = ahora().date()

    def entero(clave: str) -> int | None:
        try:
            return int(datos[clave])
        except (KeyError, TypeError, ValueError):
            return None

    if accion == "movimiento":
        tipo = datos.get("tipo")
        monto = _fin_centavos(datos.get("monto"))
        if tipo not in ("gasto", "ingreso") or monto is None:
            return 400, {"ok": False, "error": "Escribe un monto mayor que cero."}
        categoria = datos.get("categoria")
        if FIN_CAT.get(categoria, ("", "", ""))[2] != tipo:
            categoria = FIN_OTROS[tipo]
        fecha = _fecha_valida(datos.get("fecha")) or hoy.isoformat()
        nota = _fin_texto(datos.get("nota"), 120)
        mid = entero("id")
        with closing(db()) as con:
            cuenta = _fin_cuenta(con, datos.get("cuenta"))["id"]
        if mid:
            with closing(db()) as con, con:
                cur = con.execute("UPDATE fin_movimientos SET tipo=?, monto=?, categoria=?, nota=?, fecha=?, cuenta_id=? "
                                  "WHERE id=? AND tipo IN ('gasto', 'ingreso')",
                                  (tipo, monto, categoria, nota, fecha, cuenta, mid))
                fila = con.execute("SELECT * FROM fin_movimientos WHERE id=?", (mid,)).fetchone()
            if not cur.rowcount or not fila:
                return 404, {"ok": False}
            aviso = _fin_aviso_presupuesto(cuenta, categoria, fecha) if tipo == "gasto" else None
            return 200, {"ok": True, "movimiento": _fin_mov_json(fila), "avisos": [aviso] if aviso else []}
        origen = "app" if datos.get("origen") == "app" else "panel"
        mov, avisos = fin_registrar(cuenta, tipo, monto, categoria, nota, fecha, origen,
                                    uid=_fin_texto(datos.get("uid"), 64) or None)
        return 200, {"ok": True, "movimiento": mov, "avisos": avisos}

    if accion == "interpretar":
        # Lo que dictaste en la pantalla de Finanzas del teléfono: se entiende aquí, pero NO se guarda; el teléfono
        # te lo muestra para que lo confirmes. Si no dijiste «gasté…», se entiende como de la pestaña abierta.
        texto = _fin_texto(datos.get("texto"), 300)
        d = fin_interpretar(texto) if texto else None
        if not d and texto:
            d = fin_interpretar(("me pagaron " if datos.get("tipo") == "ingreso" else "gasté ") + texto)
        if not d or d["tipo"] not in ("gasto", "ingreso"):
            return 200, {"ok": True, "entendido": False}
        return 200, {"ok": True, "entendido": True, "tipo": d["tipo"], "monto": d["monto"],
                     "categoria": d["categoria"], "nombre": FIN_CAT.get(d["categoria"], FIN_CAT["otros"])[0],
                     "nota": d["nota"], "fecha": d["fecha"]}

    if accion == "ajuste":
        # «En realidad tengo $X»: se guarda la diferencia como un ajuste (no es gasto ni ingreso), y tus
        # movimientos se quedan como están. El panel manda el saldo de verdad; el teléfono, la diferencia que
        # calculó con lo que tenía guardado (así funciona igual aunque lo hayas hecho sin conexión).
        uid = _fin_texto(datos.get("uid"), 64) or None
        with closing(db()) as con, con:
            if uid:
                ya = con.execute("SELECT * FROM fin_movimientos WHERE uid=?", (uid,)).fetchone()
                if ya:
                    return 200, {"ok": True, "movimiento": _fin_mov_json(ya), "avisos": []}
            cuenta = _fin_cuenta(con, datos.get("cuenta"))["id"]
            if "saldo" in datos:
                objetivo = _fin_centavos_con_signo(datos.get("saldo"))
                if objetivo is None:
                    return 400, {"ok": False, "error": "Escribe cuánto tienes de verdad en esta cuenta."}
                diferencia = objetivo - _fin_totales(con, cuenta, date(1, 1, 1), date(9999, 12, 31))["queda"]
            else:
                diferencia = entero("diferencia")
                if diferencia is None or abs(diferencia) > 10_000_000_000:
                    return 400, {"ok": False, "error": "Escribe cuánto tienes de verdad en esta cuenta."}
            if diferencia == 0:
                return 200, {"ok": True, "igual": True, "avisos": []}
            cur = con.execute(
                "INSERT INTO fin_movimientos(cuenta_id, tipo, monto, categoria, nota, fecha, creado, origen, uid) "
                "VALUES(?,?,?,?,?,?,?,?,?)",
                (cuenta, "ajuste", diferencia, "ajuste", "Ajuste de saldo",
                 _fecha_valida(datos.get("fecha")) or hoy.isoformat(), ahora().isoformat(timespec="seconds"),
                 "app" if datos.get("origen") == "app" else "panel", uid))
            fila = con.execute("SELECT * FROM fin_movimientos WHERE id=?", (cur.lastrowid,)).fetchone()
        return 200, {"ok": True, "movimiento": _fin_mov_json(fila), "avisos": []}

    if accion == "movimiento/borrar":
        mid = entero("id")
        with closing(db()) as con, con:
            fila = con.execute("SELECT * FROM fin_movimientos WHERE id=?", (mid,)).fetchone()
            if not fila:
                return 404, {"ok": False}
            con.execute("DELETE FROM fin_movimientos WHERE id=?", (mid,))
            if fila["meta_id"]:
                con.execute("UPDATE fin_metas SET avisada=0 WHERE id=?", (fila["meta_id"],))
            if fila["origen"] == "fijo":  # se puede volver a registrar este mes
                con.execute("UPDATE fin_fijos SET registrado=NULL WHERE cuenta_id=? AND nota=? AND registrado=?",
                            (fila["cuenta_id"], fila["nota"] or "", fila["fecha"][:7]))
        if fila["tipo"] == "gasto":
            _fin_aviso_presupuesto(fila["cuenta_id"], fila["categoria"], fila["fecha"])
        return 200, {"ok": True}

    if accion == "cuenta":
        cid = entero("id")
        with closing(db()) as con, con:
            cuentas = _fin_cuentas(con)
            if datos.get("borrar"):
                if len(cuentas) < 2 or not any(c["id"] == cid for c in cuentas):
                    return 400, {"ok": False, "error": "Tiene que quedar al menos una cuenta."}
                con.execute("UPDATE fin_cuentas SET archivada=1 WHERE id=?", (cid,))  # sus movimientos no se borran
                return 200, {"ok": True}
            nombre = _fin_texto(datos.get("nombre"), 30)
            tipo = "empresa" if datos.get("tipo") == "empresa" else "personal"
            if not nombre:
                return 400, {"ok": False, "error": "Ponle un nombre a la cuenta."}
            if cid:
                if not any(c["id"] == cid for c in cuentas):
                    return 404, {"ok": False}
                con.execute("UPDATE fin_cuentas SET nombre=?, tipo=? WHERE id=?", (nombre, tipo, cid))
            else:
                if len(cuentas) >= 8:
                    return 400, {"ok": False, "error": "Ya tienes 8 cuentas. Quita una para crear otra."}
                cid = con.execute("INSERT INTO fin_cuentas(nombre, tipo, creado) VALUES(?,?,?)",
                                  (nombre, tipo, ahora().isoformat(timespec="seconds"))).lastrowid
        return 200, {"ok": True, "cuenta": cid}

    if accion == "presupuesto":
        categoria = datos.get("categoria")
        if FIN_CAT.get(categoria, ("", "", ""))[2] != "gasto":
            return mal
        monto = _fin_centavos(datos.get("monto"))
        with closing(db()) as con, con:
            cuenta = _fin_cuenta(con, datos.get("cuenta"))["id"]
            if monto is None:
                con.execute("DELETE FROM fin_presupuestos WHERE cuenta_id=? AND categoria=?", (cuenta, categoria))
            else:
                con.execute("INSERT INTO fin_presupuestos(cuenta_id, categoria, monto) VALUES(?,?,?) "
                            "ON CONFLICT(cuenta_id, categoria) DO UPDATE SET monto=excluded.monto", (cuenta, categoria, monto))
        return 200, {"ok": True}

    if accion == "meta":
        mid = entero("id")
        if mid and datos.get("borrar"):
            with closing(db()) as con, con:
                con.execute("DELETE FROM fin_metas WHERE id=?", (mid,))
                con.execute("UPDATE fin_movimientos SET meta_id=NULL WHERE meta_id=?", (mid,))  # lo ahorrado se queda
            return 200, {"ok": True}
        if mid and "aportar" in datos:
            monto = _fin_centavos(datos.get("aportar"))
            with closing(db()) as con:
                meta = con.execute("SELECT * FROM fin_metas WHERE id=?", (mid,)).fetchone()
            if not meta or monto is None:
                return 400, {"ok": False, "error": "Escribe cuánto vas a apartar."}
            origen = "app" if datos.get("origen") == "app" else "panel"
            mov, avisos = fin_registrar(meta["cuenta_id"], "ahorro", monto, "ahorro", meta["nombre"],
                                        _fecha_valida(datos.get("fecha")) or hoy.isoformat(), origen,
                                        uid=_fin_texto(datos.get("uid"), 64) or None, meta_id=mid)
            return 200, {"ok": True, "movimiento": mov, "avisos": avisos}
        nombre = _fin_texto(datos.get("nombre"), 40)
        objetivo = _fin_centavos(datos.get("objetivo"))
        if not nombre or objetivo is None:
            return 400, {"ok": False, "error": "Ponle nombre y cuánto quieres juntar."}
        fecha = _fecha_valida(datos.get("fecha"))
        with closing(db()) as con, con:
            if mid:
                con.execute("UPDATE fin_metas SET nombre=?, objetivo=?, fecha=?, avisada=0 WHERE id=?",
                            (nombre, objetivo, fecha, mid))
                con.execute("UPDATE fin_movimientos SET nota=? WHERE meta_id=?", (nombre, mid))
            else:
                cuenta = _fin_cuenta(con, datos.get("cuenta"))["id"]
                mid = con.execute("INSERT INTO fin_metas(cuenta_id, nombre, objetivo, fecha, creado) VALUES(?,?,?,?,?)",
                                  (cuenta, nombre, objetivo, fecha, ahora().isoformat(timespec="seconds"))).lastrowid
        return 200, {"ok": True, "meta": mid}

    if accion == "fijo":
        fid = entero("id")
        if fid and datos.get("borrar"):
            with closing(db()) as con, con:
                con.execute("DELETE FROM fin_fijos WHERE id=?", (fid,))
            return 200, {"ok": True}
        if fid and datos.get("registrar"):
            r = fin_registrar_fijo(fid, "app" if datos.get("origen") == "app" else "panel")
            return (200, {"ok": True, "movimiento": r[0], "avisos": r[1]}) if r else (404, {"ok": False})
        tipo = "ingreso" if datos.get("tipo") == "ingreso" else "gasto"
        monto = _fin_centavos(datos.get("monto"))
        nota = _fin_texto(datos.get("nota"), 60)
        dia = entero("dia")
        if monto is None or not nota or not dia or not 1 <= dia <= 31:
            return 400, {"ok": False, "error": "Ponle nombre, monto y el día del mes (1 a 31)."}
        categoria = datos.get("categoria")
        if FIN_CAT.get(categoria, ("", "", ""))[2] != tipo:
            categoria = fin_categoria(tipo, nota)
        with closing(db()) as con, con:
            if fid:
                con.execute("UPDATE fin_fijos SET tipo=?, monto=?, categoria=?, nota=?, dia=? WHERE id=?",
                            (tipo, monto, categoria, nota, dia, fid))
            else:
                cuenta = _fin_cuenta(con, datos.get("cuenta"))["id"]
                # Si el día ya pasó este mes, el primer aviso es el del mes que viene.
                ya = hoy.isoformat()[:7] if _fin_vence(dia, hoy) < hoy else None
                fid = con.execute("INSERT INTO fin_fijos(cuenta_id, tipo, monto, categoria, nota, dia, avisado_dia) "
                                  "VALUES(?,?,?,?,?,?,?)", (cuenta, tipo, monto, categoria, nota, dia, ya)).lastrowid
        return 200, {"ok": True, "fijo": fid}

    return 404, {"ok": False}


def fin_registrar_fijo(fid: int, origen: str, por_telegram: bool = True) -> tuple[dict, list[str]] | None:
    """Anota el pago fijo de este mes como un movimiento de hoy."""
    hoy = ahora().date()
    with closing(db()) as con, con:
        f = con.execute("SELECT * FROM fin_fijos WHERE id=?", (fid,)).fetchone()
        if not f:
            return None
        con.execute("UPDATE fin_fijos SET registrado=? WHERE id=?", (hoy.isoformat()[:7], fid))
    return fin_registrar(f["cuenta_id"], f["tipo"], f["monto"], f["categoria"], f["nota"], hoy.isoformat(), "fijo",
                         por_telegram=por_telegram)


# ── Anotar con palabras: «gasté 3.50 en almuerzo», «me pagaron 150 por el logo», «ahorré 10» ──

_FIN_NUM = {
    "cero": 0, "uno": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6, "siete": 7, "ocho": 8, "nueve": 9,
    "diez": 10, "once": 11, "doce": 12, "trece": 13, "catorce": 14, "quince": 15, "dieciseis": 16, "diecisiete": 17,
    "dieciocho": 18, "diecinueve": 19, "veinte": 20, "veintiuno": 21, "veintidos": 22, "veintitres": 23,
    "veinticuatro": 24, "veinticinco": 25, "veintiseis": 26, "veintisiete": 27, "veintiocho": 28, "veintinueve": 29,
    "treinta": 30, "cuarenta": 40, "cincuenta": 50, "sesenta": 60, "setenta": 70, "ochenta": 80, "noventa": 90,
    "cien": 100, "ciento": 100, "doscientos": 200, "trescientos": 300, "cuatrocientos": 400, "quinientos": 500,
    "seiscientos": 600, "setecientos": 700, "ochocientos": 800, "novecientos": 900, "mil": 1000,
}
_FIN_MONEDA = r"\$|d[oó]lares|d[oó]lar|usd|pesos|peso|varas|bolas|lucas"
_FIN_PREFIJO = (r"^\W*(?:eco\W+)?(?:(?:por favor\W+)?(?:an[oó]ta(?:me|r)?|ap[uú]nta(?:me|r)?|reg[ií]stra(?:me|r)?|"
                r"gu[aá]rda(?:me|r)?|agr[eé]ga(?:me|r)?|pon(?:me)?|recuerda)\s+(?:que\s+)?)?"
                r"(?:(?:hoy|ayer|anteayer|antier|ahorita|hace\s+rato)\s+)?")
_FIN_VERBOS = [
    ("ingreso", r"me\s+(?:pagaron|pag[oó]|dieron|di[oó]|depositaron|deposit[oó]|cayeron|cay[oó]|entraron|entr[oó]|"
                r"regalaron|regal[oó]|devolvieron|devolvi[oó]|transfirieron|transfiri[oó])|gan[eé]|cobr[eé]|recib[ií]|"
                r"vend[ií]|(?:un\s+)?ingreso\s+de|ingreso(?=\s+\$?\s*\d)"),
    ("ahorro", r"ahorr[eé]|apart[eé]|(?:un\s+)?ahorro\s+de"),
    ("gasto", r"(?:me\s+)?gast[eé]|pagu[eé]|(?:me\s+)?compr[eé]|invert[ií]|don[eé]|me\s+(?:cost[oó]|costaron|cobraron|"
              r"sali[oó]|salieron)|se\s+me\s+fueron|(?:un\s+)?gasto\s+de|gasto(?=\s+\$?\s*\d)|pago(?=\s+\$?\s*\d)"),
]
_FIN_INICIO = [(t, re.compile(_FIN_PREFIJO + rf"(?P<verbo>{v})\b", re.I)) for t, v in _FIN_VERBOS]
_FIN_MONTO = re.compile(rf"(?P<pre>\$\s*)?(?P<n>\d{{1,3}}(?:,\d{{3}})+(?:\.\d{{1,2}})?|\d+(?:[.,]\d{{1,2}})?)"
                        rf"(?P<post>\s*(?:{_FIN_MONEDA}|centavos|ctvs)\b|\s*\$)?", re.I)
_FIN_DIA = re.compile(r"\b(antes\s+de\s+ayer|anteayer|antier|ayer|hoy)\b", re.I)


def _fin_numeros(t: str) -> str:
    """«cinco dólares con cincuenta» → «5 dólares con 50» (solo si no escribiste ningún número)."""
    if re.search(r"\d", t):
        return t
    t = re.sub(r"\bun\s+(d[oó]lar|peso)\b", r"1 \1", t, flags=re.I)
    salida: list[str] = []
    acum, hay, cola = 0, False, []
    for pieza in re.findall(r"\w+|\W+", t):
        clave = _sin_acentos(pieza)
        if clave in _FIN_NUM:
            v = _FIN_NUM[clave]
            acum = max(acum, 1) * 1000 if v == 1000 else acum + v
            hay, cola = True, []
        elif hay and (clave == "y" or not clave.strip()):
            cola.append(pieza)
        else:
            if hay:
                salida.append(str(acum))
                salida.extend(cola)
                acum, hay, cola = 0, False, []
            salida.append(pieza)
    if hay:
        salida.append(str(acum))
        salida.extend(cola)
    return "".join(salida)


def fin_categoria(tipo: str, texto: str) -> str:
    plano = _sin_acentos(texto)
    mejor, puntos = FIN_OTROS.get(tipo, "otros"), 0
    for clave, patron in _FIN_PALABRAS.get(tipo, []):
        n = len(patron.findall(plano))
        if n > puntos:
            mejor, puntos = clave, n
    return mejor


def fin_interpretar(texto: str) -> dict | None:
    """Si el texto EMPIEZA contando un gasto, un ingreso o un ahorro con su monto, lo devuelve listo para guardar.
    «Pagar la luz el viernes» no entra aquí: eso sigue siendo un pendiente."""
    t = unicodedata.normalize("NFC", re.sub(r"\s+", " ", texto or "")).strip()
    if not t or len(t) > 300:
        return None
    t = _fin_numeros(t)
    t = re.sub(rf"(\d+)(\s*(?:{_FIN_MONEDA}))?\s+con\s+(\d{{1,2}})(?:\s+centavos)?\b",
               lambda m: f"{m.group(1)}.{int(m.group(3)):02d} dólares", t, flags=re.I)
    for tipo, patron in _FIN_INICIO:
        m = patron.match(t)
        if m:
            break
    else:
        return None
    verbo = _sin_acentos(m.group("verbo"))
    resto = t[m.end():]
    exigente = verbo.endswith(("compre", "vendi"))  # «compré 3 cuadernos» no dice cuánto costaron
    elegido = None
    for c in _FIN_MONTO.finditer(resto):
        con_moneda = bool(c.group("pre") or c.group("post"))
        tras_por = bool(re.search(r"\b(?:por|a|en|de)\s*$", resto[:c.start()], re.I))
        if con_moneda or (exigente and tras_por):
            elegido = c
            break
        if elegido is None and not exigente:
            elegido = c
    if elegido is None:
        return None
    monto = _fin_centavos(elegido.group("n"))
    if monto is None:
        return None
    if re.search(r"centavos|ctvs", elegido.group("post") or "", re.I):
        monto = max(1, monto // 100)
    hoy = ahora().date()
    donde = _sin_acentos(t)
    fecha = hoy - timedelta(days=2 if re.search(r"\b(antes de ayer|anteayer|antier)\b", donde) else
                            1 if re.search(r"\bayer\b", donde) else 0)
    concepto = _FIN_DIA.sub(" ", resto[:elegido.start()] + " " + resto[elegido.end():])
    concepto = re.sub(r"\s+", " ", concepto).strip(" .,;:!¡¿?-")
    concepto = re.sub(r"^(?:(?:como|unos|casi|solo|en|de|del|por|para|a|al|con|que)\s+)+", "", concepto, flags=re.I)
    concepto = re.sub(r"^(?:el|la|los|las|un|una|unos|unas)\s+", "", concepto, flags=re.I)
    concepto = re.sub(r"(?:\s+(?:por|a|de|en|con|y))+$", "", concepto, flags=re.I).strip(" .,;:!¡¿?-")
    concepto = (concepto[:1].upper() + concepto[1:])[:120]
    return {"tipo": tipo, "monto": monto, "nota": concepto, "fecha": fecha.isoformat(),
            "categoria": fin_categoria(tipo, f"{verbo} {concepto}") if tipo != "ahorro" else "ahorro",
            "texto": donde}


def _fin_cuenta_de_texto(con: sqlite3.Connection, d: dict) -> sqlite3.Row:
    """Si nombras la cuenta («…de la empresa»), va a esa; lo de clientes y publicidad va a la de empresa."""
    cuentas = _fin_cuentas(con)
    plano = d["texto"]
    for c in cuentas:
        nombres = {_sin_acentos(c["nombre"])} | ({"empresa", "negocio"} if c["tipo"] == "empresa" else set())
        if any(re.search(rf"\b{re.escape(n)}\b", plano) for n in nombres if n):
            return c
    if d["categoria"] in ("clientes", "publicidad"):
        for c in cuentas:
            if c["tipo"] == "empresa":
                return c
    return _fin_cuenta(con)


def _fin_confirmacion(mov: dict, cuenta: sqlite3.Row, avisos: list[str]) -> str:
    hoy = ahora().date()
    with closing(db()) as con:
        t = _fin_totales(con, cuenta["id"], hoy.replace(day=1), _fin_de_mes(hoy))
    titulo = {"gasto": "💸 <b>Gasto anotado</b>", "ingreso": "💰 <b>Ingreso anotado</b>",
              "ahorro": "🐖 <b>Ahorro anotado</b>"}[mov["tipo"]]
    cuando = fecha_corta(date.fromisoformat(mov["fecha"]))
    lineas = [f"{titulo}: <b>{e(dinero(mov['monto']))}</b> · {e(mov['nombre'])}",
              "<i>" + e(" · ".join(x for x in (mov["nota"], cuenta["nombre"], cuando) if x)) + "</i>",
              f"Este mes en {e(cuenta['nombre'])}: salieron {e(dinero(t['gasto']))} y "
              + (f"te quedan {e(dinero(t['queda']))}." if t["queda"] >= 0
                 else f"vas {e(dinero(-t['queda']))} por encima de lo que entró.")]
    lineas += ["", *[e(a) for a in avisos]] if avisos else []
    lineas += ["", "<code>/deshacer</code> si me equivoqué"]
    return "\n".join(lineas)


def fin_desde_texto(texto: str, origen: str, captura_id: int | None = None) -> str | None:
    """Anota el gasto, ingreso o ahorro que dice el texto y devuelve la confirmación para Telegram.
    None si el texto no era eso."""
    if not fin_activo():
        return None
    d = fin_interpretar(texto)
    if not d:
        return None
    with closing(db()) as con:
        cuenta = _fin_cuenta_de_texto(con, d)
        metas = _fin_metas(con, cuenta["id"], ahora().date()) if d["tipo"] == "ahorro" else []
    meta_id = None
    if d["tipo"] == "ahorro":
        if not metas:
            return ("🐖 Para llevarte la cuenta del ahorro, primero crea una <b>meta</b> en Finanzas "
                    "(panel o app): por ejemplo «Laptop nueva, $800».")
        plano = d["texto"]
        meta = next((m for m in metas if _sin_acentos(m["nombre"]) in plano), None) \
            or next((m for m in metas if m["falta"]), metas[0])
        meta_id, d["nota"] = meta["id"], meta["nombre"]
    mov, avisos = fin_registrar(cuenta["id"], d["tipo"], d["monto"], d["categoria"], d["nota"], d["fecha"], origen,
                                meta_id=meta_id, captura_id=captura_id, por_telegram=False)
    return _fin_confirmacion(mov, cuenta, avisos)


def fin_resumen(tipo: str, ref: date, encabezado: str = "💰 <b>Finanzas</b>") -> str | None:
    """El resumen de un periodo para Telegram, cuenta por cuenta. None si no hubo movimientos."""
    desde, hasta, titulo = fin_periodo(tipo, ref)
    a_desde, a_hasta, _ = fin_periodo(tipo, _fin_mover(tipo, ref, -1))
    antes_de = {"dia": "ayer", "semana": "la semana pasada", "mes": "el mes pasado", "anio": "el año pasado"}[tipo]
    partes = [f"{encabezado} · {e(titulo)}"]
    hoy = ahora().date()
    with closing(db()) as con:
        for c in _fin_cuentas(con):
            t = _fin_totales(con, c["id"], desde, hasta)
            if not (t["ingreso"] or t["gasto"] or t["ahorro"]):
                continue
            partes += ["", f"<b>{e(c['nombre'])}</b>",
                       f"Entró {e(dinero(t['ingreso']))} · Salió {e(dinero(t['gasto']))}"
                       + (f" · Ahorraste {e(dinero(t['ahorro']))}" if t["ahorro"] else "")
                       + f" · Te queda {e(dinero(t['queda']))}"]
            cats = _fin_por_categoria(con, c["id"], desde, hasta)[:3]
            if cats:
                partes.append("En qué se fue: " + ", ".join(f"{e(x['nombre'])} {e(dinero(x['total']))}" for x in cats))
            a = _fin_totales(con, c["id"], a_desde, a_hasta)
            if a["gasto"] and t["gasto"]:
                cambio = round((t["gasto"] - a["gasto"]) * 100 / a["gasto"])
                if cambio <= -5:
                    partes.append(f"Gastaste {-cambio} % menos que {antes_de}. 👏")
                elif cambio >= 5:
                    partes.append(f"Gastaste {cambio} % más que {antes_de}.")
            if desde <= hoy <= hasta:
                metas = _fin_metas(con, c["id"], hoy)
                consejo = _fin_consejo(con, c["id"], hoy, metas, _fin_fijos(con, c["id"], hoy))
                if consejo["textos"]:
                    partes.append("💡 " + e(consejo["textos"][0]))
                for m in metas:
                    if m["falta"]:
                        partes.append(f"🐖 {e(m['nombre'])}: {e(dinero(m['ahorrado']))} de {e(dinero(m['objetivo']))}"
                                      + (f" · aparta {e(dinero(m['por_semana']))} por semana" if m["por_semana"] else ""))
    return "\n".join(partes) if len(partes) > 1 else None


_FIN_PREGUNTA = re.compile(r"\b(cuanto|cuanta|cuantos|como)\b.*\b(gaste|gastado|gastando|gane|ganado|ingres\w+|ahorr\w+|"
                           r"me queda|me quedan|dinero|plata|pisto|finanzas|presupuesto)\b")


def fin_responder(pregunta: str) -> str | None:
    """«¿Cuánto gasté esta semana?» se responde con tus números, no buscando en las notas."""
    plano = _sin_acentos(pregunta)
    if not fin_activo() or not _FIN_PREGUNTA.search(plano):
        return None
    hoy = ahora().date()
    if re.search(r"\bayer\b", plano):
        tipo, ref = "dia", hoy - timedelta(days=1)
    elif re.search(r"\bhoy\b", plano):
        tipo, ref = "dia", hoy
    elif "semana pasada" in plano:
        tipo, ref = "semana", hoy - timedelta(days=7)
    elif "semana" in plano:
        tipo, ref = "semana", hoy
    elif "mes pasado" in plano:
        tipo, ref = "mes", _mes_mas(hoy, -1)
    elif re.search(r"\bano\b", plano):
        tipo, ref = "anio", hoy
    else:
        tipo, ref = "mes", hoy
    return fin_resumen(tipo, ref) or f"💰 No tienes nada anotado en {e(fin_periodo(tipo, ref)[2].lower())}."


def fin_telegram(comando: str, resto: str) -> str | None:
    """Los comandos de dinero del bot. None si el comando no es de finanzas."""
    if comando not in ("/gasto", "/ingreso", "/ahorrar", "/finanzas", "/dinero", "/deshacer", "/pagado", "/cuenta"):
        return None
    if not fin_activo():
        return "Las finanzas están apagadas en este Eco."
    hoy = ahora().date()
    if comando in ("/gasto", "/ingreso", "/ahorrar"):
        palabra = {"/gasto": "gasto de", "/ingreso": "ingreso de", "/ahorrar": "ahorro de"}[comando]
        return fin_desde_texto(f"{palabra} {resto}", "telegram") or {
            "/gasto": "Dime cuánto y en qué: <code>/gasto 3.50 almuerzo</code>",
            "/ingreso": "Dime cuánto y de qué: <code>/ingreso 150 logo para un cliente</code>",
            "/ahorrar": "Dime cuánto apartas: <code>/ahorrar 10</code>"}[comando]
    if comando in ("/finanzas", "/dinero"):
        plano = _sin_acentos(resto)
        tipo = "dia" if "hoy" in plano or "dia" in plano else "semana" if "semana" in plano else \
            "anio" if re.search(r"\bano\b", plano) else "mes"
        return fin_resumen(tipo, hoy) or (
            "💰 Todavía no hay nada anotado en este periodo.\nEscríbeme <i>gasté 3.50 en almuerzo</i> o "
            "<i>me pagaron 150 por el logo</i> y lo anoto.")
    if comando == "/deshacer":
        with closing(db()) as con:
            m = con.execute("SELECT * FROM fin_movimientos ORDER BY id DESC LIMIT 1").fetchone()
        if not m or m["creado"][:10] < (hoy - timedelta(days=1)).isoformat():
            return "No hay nada reciente que deshacer."
        api_finanzas_cambio("movimiento/borrar", {"id": m["id"]})
        return f"↩️ Borré: {e(m['tipo'])} de {e(dinero(m['monto']))}" + (f" ({e(m['nota'])})" if m["nota"] else "") + "."
    if comando == "/pagado":
        ids = re.findall(r"\d+", resto)
        r = fin_registrar_fijo(int(ids[0]), "telegram", por_telegram=False) if ids else None
        if not r:
            return "Dime cuál: <code>/pagado 3</code> (el número sale en el aviso del pago)."
        with closing(db()) as con:
            cuenta = _fin_cuenta(con, r[0]["cuenta"])
        return _fin_confirmacion(r[0], cuenta, r[1])
    # /cuenta: ver las cuentas o elegir a cuál van los gastos que no dicen cuenta
    with closing(db()) as con:
        cuentas = _fin_cuentas(con)
        plano = _sin_acentos(resto)
        elegida = next((c for c in cuentas if plano and (_sin_acentos(c["nombre"]) == plano or c["tipo"] == plano)), None)
        actual = _fin_cuenta(con)
    if elegida:
        estado_set("fin_cuenta", elegida["id"])
        return f"Listo: lo que anotes sin decir cuenta va a <b>{e(elegida['nombre'])}</b>."
    return ("Tus cuentas: " + ", ".join(f"<b>{e(c['nombre'])}</b>" if c["id"] == actual["id"] else e(c["nombre"])
                                        for c in cuentas)
            + f".\nAhora anoto en <b>{e(actual['nombre'])}</b>. Para cambiar: <code>/cuenta empresa</code>")


def revisar_finanzas() -> None:
    """Desde el reloj: pagos fijos, el recordatorio de anotar, y los resúmenes de la semana y del mes."""
    if not fin_activo():
        return
    cfg = CFG.get("finanzas", {})
    chat = bool(CFG["telegram"].get("chat_id"))
    actual = ahora()
    hoy = actual.date()
    mes = hoy.isoformat()[:7]
    ahora_hm = (actual.hour, actual.minute)

    # Pagos fijos: un día antes y el mismo día (después de la hora de los recordatorios).
    if ahora_hm >= _hhmm(CFG["notas"].get("hora_recordatorio"), (8, 0)):
        manana = hoy + timedelta(days=1)
        mes_manana = manana.isoformat()[:7]
        with closing(db()) as con:
            fijos = con.execute("SELECT f.*, c.nombre AS cuenta FROM fin_fijos f JOIN fin_cuentas c ON c.id=f.cuenta_id "
                                "WHERE c.archivada=0").fetchall()
        for f in fijos:
            que = "cobrar" if f["tipo"] == "ingreso" else "pagar"
            detalle = f"<b>{e(f['nota'])}</b> · {e(dinero(f['monto']))} <i>({e(f['cuenta'])})</i>"
            if (_fin_vence(f["dia"], manana) == manana and f["avisado_antes"] != mes_manana
                    and f["registrado"] != mes_manana):
                if enviar(f"🧾 <b>Mañana toca {que}</b>\n{detalle}") or not chat:
                    with closing(db()) as con, con:
                        con.execute("UPDATE fin_fijos SET avisado_antes=? WHERE id=?", (mes_manana, f["id"]))
            if _fin_vence(f["dia"], hoy) <= hoy and f["avisado_dia"] != mes and f["registrado"] != mes:
                cuando = "Hoy toca" if _fin_vence(f["dia"], hoy) == hoy else f"El día {f['dia']} tocaba"
                if enviar(f"🧾 <b>{cuando} {que}</b>\n{detalle}\n\nCuando lo hagas: <code>/pagado {f['id']}</code> "
                          "y lo anoto en tus finanzas.") or not chat:
                    with closing(db()) as con, con:
                        con.execute("UPDATE fin_fijos SET avisado_dia=? WHERE id=?", (mes, f["id"]))

    # ¿Anotaste algo hoy? Solo insiste si de verdad estás usando las finanzas (algo en los últimos 30 días).
    hora = str(cfg.get("hora_recordatorio") or "").strip()
    if hora and hora.lower() not in ("no", "off", "apagado") and ahora_hm >= _hhmm(hora, (20, 30)) \
            and estado_get("fin_recordatorio") != hoy.isoformat():
        with closing(db()) as con:
            de_hoy = con.execute("SELECT count(*) FROM fin_movimientos WHERE substr(creado,1,10)=? OR fecha=?",
                                 (hoy.isoformat(), hoy.isoformat())).fetchone()[0]
            recientes = con.execute("SELECT count(*) FROM fin_movimientos WHERE fecha>=?",
                                    ((hoy - timedelta(days=30)).isoformat(),)).fetchone()[0]
        if de_hoy or not recientes or not chat or enviar(
                "💸 <b>Hoy no anotaste ningún gasto ni ingreso.</b>\n¿Salió o entró algo? Escríbemelo así y listo:\n"
                "<i>gasté 3.50 en almuerzo</i> · <i>me pagaron 150 por el logo</i>\nSi hoy no hubo nada, ignora este mensaje."):
            estado_set("fin_recordatorio", hoy.isoformat())

    # Resumen de la semana (domingo) y del mes que terminó (día 1).
    h_semana = _hhmm(cfg.get("hora_semanal"), (18, 0))
    if cfg.get("resumen_semanal", True) and hoy.weekday() == 6 and ahora_hm >= h_semana \
            and estado_get("fin_semanal") != hoy.isoformat():
        texto = fin_resumen("semana", hoy, "📊 <b>Tu semana en dinero</b>")
        if texto is None or not chat or enviar(texto):
            estado_set("fin_semanal", hoy.isoformat())
    if cfg.get("resumen_mensual", True) and hoy.day == 1 and actual.hour >= 8 and estado_get("fin_mensual") != mes:
        texto = fin_resumen("mes", _mes_mas(hoy, -1), "📅 <b>Así cerró tu mes</b>")
        if texto is None or not chat or enviar(texto):
            estado_set("fin_mensual", mes)


class Manejador(BaseHTTPRequestHandler):
    server_version = "Eco/1.3"

    def setup(self):
        subir_hilo(2)   # el panel y el teléfono responden rápido aunque Whisper esté trabajando
        super().setup()

    # ── Permisos ──
    def _autorizado(self) -> bool:
        recibido = (self.headers.get("X-Eco-Token") or "").encode()
        return hmac.compare_digest(recibido, str(CFG["servidor"]["token"]).encode())

    def _es_local(self) -> bool:
        """Abierto desde la misma laptop (http://localhost:8765). El nombre del host se revisa
        para que una página web cualquiera no pueda hacerse pasar por local."""
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]").lower()
        return self.client_address[0] in ("127.0.0.1", "::1") and host in ("localhost", "127.0.0.1", "::1")

    def _token_en_enlace(self, params: dict) -> bool:
        """La página de instalación lleva el token en el enlace (se abre en el navegador del teléfono)."""
        return hmac.compare_digest(str(params.get("t") or "").encode(), str(CFG["servidor"]["token"]).encode())

    def _puede_ver_panel(self) -> bool:
        return self._es_local() or self._autorizado()

    # ── Respuestas ──
    def _json(self, codigo: int, datos) -> None:
        cuerpo = json.dumps(datos, ensure_ascii=False).encode()
        self.send_response(codigo)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(cuerpo)

    def _html(self, cuerpo: bytes, codigo: int = 200) -> None:
        self.send_response(codigo)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; "
                         "img-src 'self' data: blob:; connect-src 'self'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(cuerpo)

    def _redirigir(self, destino: str) -> None:
        self.send_response(302)
        self.send_header("Location", destino)
        self.send_header("Content-Length", "0")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()

    def _archivo(self, ruta: Path, tipo: str, descargar_como: str | None = None) -> None:
        tam = ruta.stat().st_size
        self.send_response(200)
        self.send_header("Content-Type", tipo)
        if descargar_como:
            self.send_header("Content-Disposition", f'attachment; filename="{descargar_como}"')
        self.send_header("Content-Length", str(tam))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        with open(ruta, "rb") as f:
            while bloque := f.read(1 << 16):
                self.wfile.write(bloque)

    def _pagina_google(self, ok: bool, mensaje: str) -> None:
        color = "#3DDC97" if ok else "#FFB547"
        cuerpo = f"""<!doctype html><html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Eco · Google</title>
{'<meta http-equiv="refresh" content="3; url=/#google">' if ok else ''}
<style>body{{margin:0;min-height:100vh;display:grid;place-items:center;background:#0A0A12;color:#EEEEF6;
font:400 1rem/1.5 "Segoe UI Variable Text","Segoe UI",system-ui,sans-serif;padding:16px}}
main{{max-width:440px;padding:32px;border-radius:20px;background:#14141F;border:1px solid #2A2A3D}}
h1{{margin:0 0 8px;font:600 1.5rem/1.2 "Segoe UI Variable Display","Segoe UI",system-ui,sans-serif;color:{color}}}
p{{margin:0;color:#A3A3BA}}a{{display:inline-block;margin-top:24px;color:#B8AEFF}}</style></head>
<body><main><h1>{'Conectado' if ok else 'No se pudo conectar'}</h1><p>{html.escape(mensaje)}</p>
<a href="/#google">Volver al panel</a></main></body></html>"""
        self._html(cuerpo.encode())

    # ── Rutas ──
    def do_GET(self) -> None:
        ruta, _, consulta = self.path.partition("?")
        params = {k: v[-1] for k, v in urllib.parse.parse_qs(consulta).items()}
        if ruta in ("/", "/panel"):
            if params.get("state") and ("code" in params or "error" in params) and self._es_local():
                return self._pagina_google(*google_callback(params))  # Google vuelve aquí al conectar
            return self._html(panel_html())
        if ruta == "/google/conectar":
            if not self._es_local():
                return self._json(403, {"ok": False, "error": "Solo desde la laptop"})
            try:
                return self._redirigir(google_url_conectar())
            except ValueError as ex:
                return self._pagina_google(False, str(ex))
        if ruta in ("/instalar", "/instalar/eco.apk"):  # teléfono nuevo: instalar y conectar con un enlace
            if not self._token_en_enlace(params):
                return self._html(pagina_enlace_malo(), 401)
            if ruta == "/instalar":
                return self._html(pagina_instalar())
            if not info_app():
                return self._html(pagina_enlace_malo(), 404)
            return self._archivo(_carpeta_app() / "eco.apk", "application/vnd.android.package-archive", "Eco.apk")
        if ruta == "/estado":  # lo usa la app del teléfono
            if not self._autorizado():
                return self._json(401, {"ok": False, "error": "token"})
            return self._json(200, {"ok": True, "nombre": "Eco", "en_cola": COLA.qsize()})
        if ruta == "/alerta":  # el teléfono pregunta si hay que mostrarte "¿estás bien?"
            if not self._autorizado():
                return self._json(401, {"ok": False, "error": "token"})
            return self._json(200, {"ok": True, "alerta": alerta_pendiente(), "nombre": CFG["usuario"]["nombre"]})
        if ruta in ("/reuniones", "/reunion"):  # el teléfono lee las reuniones y su crónica
            if not self._autorizado():
                return self._json(401, {"ok": False, "error": "token"})
            if ruta == "/reuniones":
                return self._json(200, api_reuniones((params.get("tipo") or "reunion")[:10]))
            try:
                cid = int(params["id"]) if params.get("id") else None
            except ValueError:
                return self._json(400, {"ok": False})
            r = api_reunion(cid, (params.get("clave") or "")[:80] or None)
            return self._json(200 if r else 404, r or {"ok": False})
        if ruta in ("/app/voz", "/app/voz.zip"):  # el modelo para "Eco, recuérdame…"
            if not self._autorizado():
                return self._json(401, {"ok": False, "error": "token"})
            if ruta == "/app/voz":
                return self._json(200, estado_voz(pedir=True))
            info = info_voz()
            if not info:
                return self._json(404, {"ok": False})
            return self._archivo(_carpeta_voz() / f"{info['modelo']}.zip", "application/zip")
        if ruta in ("/app/version", "/app/eco.apk"):  # la app del teléfono pregunta si hay versión nueva
            if not self._autorizado():
                return self._json(401, {"ok": False, "error": "token"})
            info = info_app()
            if not info:
                return self._json(404, {"ok": False})
            if ruta == "/app/version":
                return self._json(200, {"ok": True, **{k: info[k] for k in ("versionCode", "versionName", "tamano", "sha256")}})
            return self._archivo(_carpeta_app() / "eco.apk", "application/vnd.android.package-archive")
        if ruta.startswith("/api/"):
            if not self._puede_ver_panel():
                return self._json(401, {"ok": False, "error": "token"})
            if ruta == "/api/estado":
                return self._json(200, api_estado(self._es_local()))
            if ruta == "/api/fila":         # lo que la laptop está procesando y lo que espera (panel y app)
                return self._json(200, api_fila())
            if ruta == "/api/reuniones":   # el apartado Reuniones del panel (y la app)
                return self._json(200, api_reuniones((params.get("tipo") or "todas")[:10]))
            if ruta == "/api/chat":        # la conversación con una reunión o clase
                if not chat_activo():
                    return self._json(403, {"ok": False, "error": "El chat con reuniones está apagado en config.toml."})
                try:
                    conversacion = chat_conversacion(int(params.get("id") or 0))
                except ValueError:
                    return self._json(400, {"ok": False})
                return self._json(200 if conversacion else 404, conversacion or {"ok": False})
            if ruta == "/api/dias":
                return self._json(200, api_dias())
            if ruta == "/api/momentos":
                return self._json(200, api_momentos(params.get("fecha"), (params.get("q") or "").strip()[:80]))
            if ruta == "/api/pendientes":
                return self._json(200, api_pendientes())
            if ruta == "/api/recordar":
                return self._json(200, api_recordar())
            if ruta == "/api/finanzas":
                return self._json(200, api_finanzas(params))
            if ruta == "/api/finanzas/todo":  # la copia que el teléfono guarda para funcionar sin la laptop
                return self._json(200, api_finanzas_todo(params))
            if ruta == "/api/foto":
                try:
                    foto = ruta_foto(int(params.get("id") or 0))
                except ValueError:
                    foto = None
                if not foto:
                    return self._json(404, {"ok": False})
                tipo = {".png": "image/png", ".webp": "image/webp"}.get(foto.suffix.lower(), "image/jpeg")
                return self._archivo(foto, tipo)
            if ruta == "/api/conectar":
                if not self._es_local():  # el QR lleva tu token: solo se muestra en la pantalla de la laptop
                    return self._json(403, {"ok": False, "error": "Solo desde la laptop"})
                return self._json(200, datos_conexion())
        self._json(404, {"ok": False})

    def do_POST(self) -> None:
        ruta = self.path.split("?")[0]
        if ruta == "/subir":
            return self._subir()
        if ruta == "/alerta":  # el teléfono cuenta qué decidiste
            if not self._autorizado():
                return self._json(401, {"ok": False, "error": "token"})
            try:
                largo = min(int(self.headers.get("Content-Length") or 0), 4096)
                d = json.loads(self.rfile.read(largo) or b"{}")
                ok = responder_alerta(int(d["id"]), str(d.get("estado")),
                                      int(d["enviados"]) if d.get("enviados") is not None else None)
            except (ValueError, KeyError, TypeError, AttributeError):
                return self._json(400, {"ok": False})
            return self._json(200 if ok else 404, {"ok": ok})
        if ruta == "/latido":  # la app del teléfono avisa que sigue viva (cada 10 min)
            if not self._autorizado():
                return self._json(401, {"ok": False, "error": "token"})
            try:
                largo = min(int(self.headers.get("Content-Length") or 0), 4096)
                registrar_latido(json.loads(self.rfile.read(largo) or b"{}"))
            except (ValueError, AttributeError):
                return self._json(400, {"ok": False})
            return self._json(200, {"ok": True})
        if ruta.startswith("/api/"):
            # La cabecera propia impide que otra página web mande esto a tus espaldas.
            if self.headers.get("X-Eco-Panel") != "1" or not self._puede_ver_panel():
                return self._json(401, {"ok": False, "error": "token"})
            try:
                largo = min(int(self.headers.get("Content-Length") or 0), 256 * 1024)
                datos = json.loads(self.rfile.read(largo) or b"{}")
                if not isinstance(datos, dict):
                    raise ValueError
            except ValueError:
                return self._json(400, {"ok": False})
            if ruta == "/api/momento":
                try:
                    momento = api_guardar_momento(datos)
                except (KeyError, TypeError, ValueError):
                    return self._json(400, {"ok": False})
                return self._json(200 if momento else 404, {"ok": bool(momento), "momento": momento})
            if ruta == "/api/momento/borrar":
                try:
                    ok = api_borrar_momento(int(datos["id"]))
                except (KeyError, TypeError, ValueError):
                    return self._json(400, {"ok": False})
                return self._json(200 if ok else 404, {"ok": ok})
            if ruta == "/api/fila/primero":
                try:
                    return self._json(200, api_fila_primero(str(datos.get("grupo") or "")))
                except ValueError:
                    return self._json(400, {"ok": False})
            if ruta.startswith("/api/finanzas/"):
                try:
                    return self._json(*api_finanzas_cambio(ruta[len("/api/finanzas/"):], datos))
                except (KeyError, TypeError, ValueError):
                    return self._json(400, {"ok": False})
            if ruta.startswith(("/api/google", "/api/github", "/api/telegram")) and not self._es_local():
                return self._json(403, {"ok": False, "error": "Solo desde la laptop"})
            if ruta == "/api/google/cliente":
                try:
                    guardar_google_cliente(str(datos.get("contenido") or ""))
                except ValueError as ex:
                    return self._json(200, {"ok": False, "error": str(ex)})
                return self._json(200, {"ok": True, "google": estado_google()})
            if ruta == "/api/google":
                if datos.get("accion") == "desconectar":
                    google_desconectar()
                else:
                    avisar_google(classroom=True)
                return self._json(200, {"ok": True, "google": estado_google()})
            if ruta == "/api/telegram":
                try:
                    usuario = guardar_bot_token(str(datos.get("token") or ""))
                except ValueError as ex:
                    return self._json(200, {"ok": False, "error": str(ex)})
                return self._json(200, {"ok": True, "bot": usuario, "enlace": enlace_telegram()})
            if ruta == "/api/github":
                if datos.get("token"):
                    try:
                        guardar_github_token(str(datos["token"]))
                    except ValueError as ex:
                        return self._json(200, {"ok": False, "error": str(ex)})
                else:
                    _app_evento.set()
                return self._json(200, {"ok": True, "app": estado_app()})
            if ruta in ("/api/chat", "/api/chat/borrar"):
                if not chat_activo():
                    return self._json(403, {"ok": False, "error": "El chat con reuniones está apagado en config.toml."})
                try:
                    cid = int(datos.get("id") or 0)
                except (TypeError, ValueError):
                    return self._json(400, {"ok": False})
                if ruta == "/api/chat/borrar":
                    ok = chat_borrar(cid)
                    return self._json(200 if ok else 404, {"ok": ok})
                pregunta = re.sub(r"\s+", " ", str(datos.get("pregunta") or "")).strip()[:600]
                if not pregunta:
                    return self._json(400, {"ok": False, "error": "Escribe una pregunta."})
                try:
                    motor = str(datos.get("motor") or "") if datos.get("motor") in MOTORES_CHAT else None
                    return self._json(200, chat_preguntar(cid, pregunta, motor))
                except LookupError:
                    return self._json(404, {"ok": False, "error": "Esa grabación ya no existe."})
                except ChatOcupado:
                    return self._json(409, {"ok": False, "error": "Eco todavía está respondiendo la pregunta anterior."})
            if ruta == "/api/preguntar":
                pregunta = str(datos.get("pregunta") or "").strip()[:500]
                if not pregunta:
                    return self._json(400, {"ok": False, "error": "vacía"})
                try:
                    return self._json(200, {"ok": True, **responder_pregunta(pregunta)})
                except Exception as ex:
                    log.warning("No pude responder la pregunta del panel (%s)", ex)
                    return self._json(503, {"ok": False, "error": "La inteligencia no respondió. ¿Está encendido Ollama?"})
            if ruta in ("/api/clase", "/api/respaldo") and not self._es_local():
                return self._json(403, {"ok": False, "error": "Solo desde la laptop"})
            if ruta == "/api/clase":
                if CLASE is None:
                    return self._json(503, {"ok": False})
                if datos.get("accion") == "iniciar":
                    tipo = datos.get("tipo") if datos.get("tipo") in TIPOS_SESION else tipo_laptop()
                    estado_set("clase_tipo", tipo)  # el ícono de la bandeja usa lo último que elegiste
                    return self._json(200, {"ok": True, "clase": CLASE.iniciar(datos.get("nombre"), tipo)})
                CLASE.terminar(esperar=True)
                return self._json(200, {"ok": True, "clase": CLASE.estado()})
            if ruta == "/api/respaldo":
                try:
                    hecho = hacer_respaldo()
                    return self._json(200, {"ok": True, "archivo": str(hecho)})
                except Exception as ex:
                    estado_set("respaldo_error", str(ex))
                    return self._json(200, {"ok": False, "error": str(ex)})
        if ruta == "/api/tarea":
            try:
                tarea = api_marcar_tarea(int(datos["id"]), bool(datos.get("hecho", True)))
            except (ValueError, KeyError, TypeError):
                return self._json(400, {"ok": False})
            return self._json(200 if tarea else 404, {"ok": bool(tarea), "tarea": tarea})
        if ruta == "/api/pendiente":
            tarea = api_nuevo_pendiente(datos)
            return self._json(200 if tarea else 400, {"ok": bool(tarea), "tarea": tarea})
        if ruta == "/api/item/fecha":
            try:
                tarea = api_fecha_item(datos)
            except (ValueError, KeyError, TypeError):
                return self._json(400, {"ok": False})
            return self._json(200 if tarea else 404, {"ok": bool(tarea), "tarea": tarea})
        self._json(404, {"ok": False})

    def _subir(self) -> None:
        if not self._autorizado():
            return self._json(401, {"ok": False, "error": "token"})
        try:
            largo = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            largo = 0
        if largo <= 44 or largo > MAX_SUBIDA:
            return self._json(400, {"ok": False, "error": "tamaño"})

        archivo = _nombre_seguro(self.headers.get("X-Eco-Archivo") or "")
        destino = ENTRADA / archivo
        if ya_procesado(archivo) or destino.exists():
            self.rfile.read(largo)  # ya lo teníamos (reintento del teléfono)
            return self._json(200, {"ok": True, "repetido": True})

        meta = {}
        crudo = self.headers.get("X-Eco-Meta")
        if crudo:
            try:
                meta = json.loads(base64.b64decode(crudo).decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                meta = {}

        parcial = destino.with_suffix(".part")
        restante = largo
        with open(parcial, "wb") as f:
            while restante > 0:
                bloque = self.rfile.read(min(1 << 20, restante))
                if not bloque:
                    break
                f.write(bloque)
                restante -= len(bloque)
        if restante:
            _limpiar(parcial)
            return self._json(400, {"ok": False, "error": "incompleto"})
        destino.with_suffix(".json").write_text(json.dumps(meta), encoding="utf-8")
        parcial.replace(destino)
        if meta.get("primero"):   # lo elegiste en el teléfono para que fuera primero: también pasa al frente aquí
            COLA.adelantar(grupo_de(archivo))
        COLA.put(destino)
        ESTADO["ultimo_audio"] = ahora().isoformat(timespec="seconds")
        log.info("Llegó %s desde el teléfono", archivo)
        self._json(200, {"ok": True})

    def log_message(self, formato: str, *args) -> None:
        log.debug("%s - %s", self.address_string(), formato % args)


# ════════════════════════════ Arranque ════════════════════════════

def ip_local() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"


def ip_tailscale() -> str | None:
    """La dirección fija que Tailscale le da a esta laptop (100.x.y.z), si está instalado."""
    import ipaddress
    import subprocess
    red = ipaddress.ip_network("100.64.0.0/10")
    candidatos: list[str] = []
    try:
        r = subprocess.run(["tailscale", "ip", "-4"], capture_output=True, text=True, timeout=5,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        candidatos += r.stdout.split()
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        candidatos += [i[4][0] for i in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)]
    except OSError:
        pass
    for ip in candidatos:
        try:
            if ipaddress.ip_address(ip) in red:
                return ip
        except ValueError:
            continue
    return None


def preparar_logs(consola: bool = True) -> None:
    archivo = logging.FileHandler(DATOS / "eco.log", encoding="utf-8")
    archivo.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    manejadores: list[logging.Handler] = [archivo]
    if consola and sys.stdout is not None:
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
        pantalla = logging.StreamHandler(sys.stdout)
        pantalla.setFormatter(logging.Formatter("%(asctime)s  %(message)s", "%H:%M:%S"))
        manejadores.insert(0, pantalla)
    log.setLevel(logging.INFO)
    log.handlers[:] = manejadores


def diagnostico() -> None:
    print("\nRevisando Eco…\n")
    tok = str(CFG["servidor"]["token"])
    print(("✓" if tok != TOKEN_DE_EJEMPLO and len(tok) >= 12 else "✕"), "Token del servidor",
          "" if tok != TOKEN_DE_EJEMPLO else "(cámbialo en config.toml)")
    print("✓ Notas en", NOTAS)
    if CFG["telegram"].get("token"):
        try:
            yo = tg("getMe") or {}
            print("✓ Telegram:", "@" + yo.get("result", {}).get("username", "?"))
            print(("✓" if CFG["telegram"].get("chat_id") else "✕"), "chat_id",
                  "" if CFG["telegram"].get("chat_id") else "(escríbele /start a tu bot con Eco encendido)")
        except Exception as ex:
            print("✕ Telegram:", ex)
    else:
        print("– Telegram sin configurar (opcional)")
    try:
        prueba = extraer("Mañana a las 3 tengo que entregarle el proyecto de física al profe Ramírez, "
                         "y acordarme de comprar filamento negro.", ahora(), None, "texto")
        print(f"✓ IA ({CFG['ia']['proveedor']}):", json.dumps(prueba, ensure_ascii=False))
    except Exception as ex:
        print(f"✕ IA ({CFG['ia']['proveedor']}):", ex)
    try:
        import faster_whisper  # noqa: F401
        print("✓ Whisper instalado (el modelo se descarga la primera vez que llegue un audio)")
    except ImportError:
        print("✕ Whisper no está instalado: pip install -r requirements.txt")
    print()


class ServidorEco(ThreadingHTTPServer):
    daemon_threads = True
    # En Windows, reusar la dirección dejaría que dos Eco "compartan" el puerto sin avisar.
    allow_reuse_address = os.name != "nt"


class YaEncendido(Exception):
    pass


class ConfigIncompleta(Exception):
    pass


def puerto_ocupado(puerto: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", puerto), timeout=1):
            return True
    except OSError:
        return False


def eco_respondiendo(puerto: int) -> bool:
    """¿Hay un Eco que de verdad contesta? (uno trabado tiene el puerto pero no responde)."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{puerto}/", timeout=4) as r:
            return r.status == 200
    except Exception:
        return False


def _pids_escuchando(netstat: str, puerto: int) -> set[int]:
    """De la salida de `netstat -ano`, los procesos que escuchan en ese puerto (Windows en español o inglés)."""
    pids: set[int] = set()
    for linea in netstat.splitlines():
        partes = linea.split()
        if (len(partes) >= 5 and partes[0].upper() == "TCP" and partes[1].endswith(f":{puerto}")
                and partes[3].upper() in ("LISTENING", "ESCUCHANDO") and partes[4].isdigit()):
            pids.add(int(partes[4]))
    pids.discard(os.getpid())
    return pids


def liberar_puerto(puerto: int) -> bool:
    """Si un Eco anterior se quedó trabado con el puerto (por ejemplo, terminando una descarga después de
    apagarlo), lo cierra. Solo cierra procesos de Eco: nunca otro programa. Devuelve True si cerró alguno."""
    if os.name != "nt":
        return False
    import subprocess
    sin_ventana = 0x08000000  # CREATE_NO_WINDOW: que no parpadee una consola
    try:
        salida = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True,
                                timeout=15, creationflags=sin_ventana).stdout
    except Exception:
        return False
    cerrados = 0
    for pid in _pids_escuchando(salida, puerto):
        try:
            linea = subprocess.run(
                ["powershell", "-NoProfile", "-Command",
                 f"(Get-CimInstance Win32_Process -Filter 'ProcessId={pid}').CommandLine"],
                capture_output=True, text=True, timeout=20, creationflags=sin_ventana).stdout.lower()
        except Exception:
            continue
        if "eco_app" in linea or "eco_servidor" in linea:
            subprocess.run(["taskkill", "/PID", str(pid), "/F", "/T"], capture_output=True,
                           timeout=15, creationflags=sin_ventana)
            cerrados += 1
    return cerrados > 0


def _crear_servidor(puerto: int) -> "ServidorEco":
    try:
        return ServidorEco(("0.0.0.0", puerto), Manejador)
    except OSError as ex:
        ocupado = getattr(ex, "winerror", None) == 10048 or ex.errno in (48, 98, 10048)
        if not ocupado:
            raise
        if liberar_puerto(puerto):
            for _ in range(10):  # Windows tarda un poco en soltar el puerto
                time.sleep(1)
                try:
                    return ServidorEco(("0.0.0.0", puerto), Manejador)
                except OSError:
                    continue
        raise ConfigIncompleta(
            f"Otro programa está usando el puerto {puerto} de la laptop, así que Eco no puede encender.\n\n"
            "Reinicia la laptop. Si vuelve a pasar, cambia el puerto en config.toml ([servidor] puerto = 8766) "
            "y vuelve a conectar el teléfono con el QR.") from ex


PRIORIDAD_INACTIVA, PRIORIDAD_BAJA, PRIORIDAD_NORMAL = 0x40, 0x4000, 0x20   # clases de prioridad de Windows


def prioridad_baja() -> None:
    """Eco corre con prioridad "por debajo de lo normal": si Windows tiene que elegir, te elige a ti. Mientras usas la
    laptop, cuidar_procesador_hilo la baja todavía más. (Antes esto no funcionaba: sin declarar los tipos, ctypes le
    pasaba a Windows el identificador del proceso recortado a 32 bits y el cambio fallaba en silencio.)"""
    if os.name != "nt":
        return
    try:
        k32 = _kernel32()
        k32.SetPriorityClass(k32.GetCurrentProcess(), PRIORIDAD_BAJA)
    except Exception:
        pass


def subir_hilo(nivel: int = 2) -> None:
    """Sube la prioridad del hilo que llama, dentro de la de Eco: el panel, el bot y la grabación siguen respondiendo
    rápido aunque Whisper (que corre con la prioridad del proceso) esté trabajando. 2 = alta, 15 = tiempo real."""
    if os.name != "nt":
        return
    try:
        k32 = _kernel32()
        k32.SetThreadPriority(k32.GetCurrentThread(), nivel)
    except Exception:
        pass


# ════════════════════════════ Cuidar la laptop mientras la usas ════════════════════════════
# Whisper y la IA local ocupan todos los núcleos y la memoria (que en esta laptop es de un solo canal y además la usa
# la pantalla), y con un procesador de 15 W también se comen la energía y el calor que deja subir la velocidad.
# Por eso, mientras usas la laptop (o graba el modo clase, que suele ser una reunión que estás oyendo en ella), Eco:
#   · trabaja solo en la mitad de los núcleos: la otra mitad queda libre para ti;
#   · baja a prioridad «inactiva»: solo usa lo que tus programas dejan sin usar;
#   · se pone en «modo de eficiencia» (la hojita verde del Administrador de tareas): Windows lo corre más despacio y
#     con menos energía, y a tus núcleos les queda margen para subir la velocidad.
# A la IA local (Ollama, otro programa) le pone lo mismo, solo mientras le responde a Eco. Cuando dejas la laptop
# sola, todo vuelve a la normal: todos los núcleos, prioridad baja y sin modo de eficiencia, para terminar antes.

PROCESADOR_REVISAR_S = 5
_OLLAMA_EXE = "ollama.exe"
_OLLAMA_HIJOS = ("llama-server.exe", "ollama_llama_server.exe", "ollama.exe")   # donde corre el modelo
_ollama_prioridad: dict[int, int] = {}   # la prioridad que tenía cada proceso de Ollama antes de limitarlo
_nucleos_cache: list[int] = []
_ollama_limitado = {"si": True}   # True al encender: la primera vuelta le devuelve todo a Ollama (por si Eco se cerró
                                  # mientras lo tenía limitado)
_procesador_error = {"visto": False}
_win: dict = {}


def _cuidar_uso() -> bool:
    return os.name == "nt" and bool((CFG.get("procesador") or {}).get("cuidar_uso", True))


def _kernel32():
    """Una copia propia de kernel32 para declarar los tipos sin cambiar los de ctypes.windll que usa el resto."""
    if "k32" not in _win:
        import ctypes
        k32 = ctypes.WinDLL("kernel32")
        k32.GetCurrentProcess.restype = ctypes.c_void_p
        k32.SetProcessAffinityMask.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
        k32.SetProcessAffinityMask.restype = ctypes.c_int
        k32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
        k32.OpenProcess.restype = ctypes.c_void_p
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        k32.CreateToolhelp32Snapshot.argtypes = [ctypes.c_uint32, ctypes.c_uint32]
        k32.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
        k32.Process32FirstW.argtypes = k32.Process32NextW.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        k32.GetTickCount.restype = ctypes.c_uint32
        k32.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        k32.GetPriorityClass.argtypes = [ctypes.c_void_p]
        k32.GetPriorityClass.restype = ctypes.c_uint32
        k32.GetCurrentThread.restype = ctypes.c_void_p
        k32.SetThreadPriority.argtypes = [ctypes.c_void_p, ctypes.c_int]
        k32.SetProcessInformation.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
        k32.GetProcessInformation.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
        _win["k32"] = k32
    return _win["k32"]


def _eficiencia(proceso, encendida: bool | None) -> None:
    """El «modo de eficiencia» de Windows (EcoQoS) para un proceso: True = encendido, False = apagado (que Windows no
    lo frene por su cuenta, aunque no tenga ventana), None = que Windows decida, como estaba."""
    import ctypes

    class _Estado(ctypes.Structure):   # PROCESS_POWER_THROTTLING_STATE
        _fields_ = [("Version", ctypes.c_uint32), ("ControlMask", ctypes.c_uint32), ("StateMask", ctypes.c_uint32)]

    velocidad = 0x1   # PROCESS_POWER_THROTTLING_EXECUTION_SPEED
    e = _Estado(1, 0 if encendida is None else velocidad, velocidad if encendida else 0)
    _kernel32().SetProcessInformation(proceso, 4, ctypes.byref(e), ctypes.sizeof(e))   # 4 = ProcessPowerThrottling


def _modo(proceso, mascara: int, prioridad: int, eficiencia: bool | None) -> bool:
    k32 = _kernel32()
    ok = bool(k32.SetProcessAffinityMask(proceso, mascara))
    k32.SetPriorityClass(proceso, prioridad)
    _eficiencia(proceso, eficiencia)
    return ok


def _nucleos() -> list[int]:
    """La máscara de cada núcleo físico (con sus dos hilos, si los tiene). Si Windows no lo dice, cada hilo cuenta
    como un núcleo."""
    if _nucleos_cache:
        return _nucleos_cache
    mascaras: list[int] = []
    try:
        import ctypes

        class _Info(ctypes.Structure):   # SYSTEM_LOGICAL_PROCESSOR_INFORMATION
            _fields_ = [("mascara", ctypes.c_size_t), ("relacion", ctypes.c_int), ("_union", ctypes.c_ulonglong * 2)]

        k32 = ctypes.WinDLL("kernel32")
        largo = ctypes.c_uint32(0)
        k32.GetLogicalProcessorInformation(None, ctypes.byref(largo))
        n = largo.value // ctypes.sizeof(_Info)
        if n:
            datos = (_Info * n)()
            if k32.GetLogicalProcessorInformation(datos, ctypes.byref(largo)):
                mascaras = [d.mascara for d in datos if d.relacion == 0 and d.mascara]   # 0 = un núcleo físico
    except Exception:
        mascaras = []
    _nucleos_cache[:] = sorted(mascaras) or [1 << i for i in range(os.cpu_count() or 1)]
    return _nucleos_cache


def _unir(mascaras: list[int]) -> int:
    total = 0
    for m in mascaras:
        total |= m
    return total


def mascara_mitad() -> int:
    """Los núcleos de Eco mientras usas la laptop: la mitad de arriba. Los primeros (donde Windows atiende el teclado,
    el mouse y la pantalla) quedan para ti. En tu Ryzen: 2 de los 4 núcleos, con sus 4 hilos."""
    nucleos = _nucleos()
    return _unir(nucleos[len(nucleos) - max(1, len(nucleos) // 2):])


def mascara_todo() -> int:
    return _unir(_nucleos())


def hilos_mitad() -> int:
    return bin(mascara_mitad()).count("1")


def _segundos_sin_tocar() -> float | None:
    """Cuánto hace que tocaste el teclado o el mouse (None si Windows no lo dice)."""
    try:
        import ctypes

        class _Ultimo(ctypes.Structure):   # LASTINPUTINFO
            _fields_ = [("cbSize", ctypes.c_uint32), ("dwTime", ctypes.c_uint32)]

        u = _Ultimo(ctypes.sizeof(_Ultimo), 0)
        if not ctypes.WinDLL("user32").GetLastInputInfo(ctypes.byref(u)):
            return None
        return ((_kernel32().GetTickCount() - u.dwTime) & 0xFFFFFFFF) / 1000
    except Exception:
        return None


def _pantalla_ocupada() -> bool:
    """Un video, un juego o una presentación en pantalla completa: aunque no toques nada, la estás usando."""
    try:
        import ctypes
        estado = ctypes.c_int(0)
        if ctypes.WinDLL("shell32").SHQueryUserNotificationState(ctypes.byref(estado)) != 0:
            return False
        return estado.value in (2, 3, 4, 7)   # ocupada, juego, presentación, app a pantalla completa
    except Exception:
        return False


def laptop_en_uso() -> bool:
    if CLASE is not None and CLASE.activa():
        return True   # graba el modo clase: casi siempre es una reunión o clase que estás oyendo en la laptop
    if _pantalla_ocupada():
        return True
    quieta = _segundos_sin_tocar()
    limite = float((CFG.get("procesador") or {}).get("libre_tras_min") or 3) * 60
    return quieta is None or quieta < limite


def _procesos() -> list[tuple[int, int, str]]:
    """(pid, pid del padre, programa en minúsculas) de cada proceso de Windows."""
    import ctypes

    class _Proceso(ctypes.Structure):   # PROCESSENTRY32W
        _fields_ = [("dwSize", ctypes.c_uint32), ("cntUsage", ctypes.c_uint32), ("th32ProcessID", ctypes.c_uint32),
                    ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", ctypes.c_uint32),
                    ("cntThreads", ctypes.c_uint32), ("th32ParentProcessID", ctypes.c_uint32),
                    ("pcPriClassBase", ctypes.c_long), ("dwFlags", ctypes.c_uint32), ("szExeFile", ctypes.c_wchar * 260)]

    k32 = _kernel32()
    foto = k32.CreateToolhelp32Snapshot(0x2, 0)   # TH32CS_SNAPPROCESS
    if not foto or foto == ctypes.c_void_p(-1).value:
        return []
    salida = []
    try:
        p = _Proceso()
        p.dwSize = ctypes.sizeof(_Proceso)
        ok = k32.Process32FirstW(foto, ctypes.byref(p))
        while ok:
            salida.append((p.th32ProcessID, p.th32ParentProcessID, p.szExeFile.lower()))
            ok = k32.Process32NextW(foto, ctypes.byref(p))
    finally:
        k32.CloseHandle(foto)
    return salida


def _pids(exe: str) -> list[int]:
    return [pid for pid, _, nombre in _procesos() if nombre == exe]


def _pids_ollama() -> list[int]:
    """Ollama y el proceso donde de verdad corre el modelo: llama-server.exe (u ollama_llama_server.exe en versiones
    viejas), que Ollama abre como hijo. Solo los hijos de Ollama: otro llama-server que tengas no se toca."""
    procesos = _procesos()
    ollama = {pid for pid, _, nombre in procesos if nombre == _OLLAMA_EXE}
    return sorted(ollama | {pid for pid, padre, nombre in procesos if padre in ollama and nombre in _OLLAMA_HIJOS})


def _limitar_ollama(limitar: bool) -> None:
    """La IA local corre en Ollama, que es otro programa (y su modelo corre con prioridad «por encima de lo normal»,
    más alta que la de tus programas): se le pone el mismo cuidado que a Eco (mitad de los núcleos, prioridad inactiva
    y modo de eficiencia), solo mientras le está respondiendo a Eco. Al terminar se le devuelve como estaba: todos los
    núcleos, su prioridad de antes y que Windows decida el modo de eficiencia. Al encender Eco se arregla lo que haya
    quedado limitado si Eco se cerró a medias."""
    k32 = _kernel32()
    vivos = set()
    for pid in _pids_ollama():
        vivos.add(pid)
        h = k32.OpenProcess(0x0200 | 0x1000, 0, pid)   # PROCESS_SET_INFORMATION | PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            continue
        try:
            actual = k32.GetPriorityClass(h)
            if limitar:
                if pid not in _ollama_prioridad and actual and actual != PRIORIDAD_INACTIVA:
                    _ollama_prioridad[pid] = actual
                _modo(h, mascara_mitad(), PRIORIDAD_INACTIVA, True)
            else:
                antes = _ollama_prioridad.pop(pid, None)
                if antes is None and actual == PRIORIDAD_INACTIVA:   # quedó limitado de una vez anterior
                    antes = PRIORIDAD_NORMAL
                _modo(h, mascara_todo(), antes or actual, None)
        finally:
            k32.CloseHandle(h)
    for pid in set(_ollama_prioridad) - vivos:   # procesos que Ollama ya cerró
        _ollama_prioridad.pop(pid, None)


def cuidar_procesador_hilo() -> None:
    """Cada pocos segundos: ¿estás usando la laptop? Entonces Eco (y Ollama, si le está respondiendo a Eco) trabaja
    en la mitad de los núcleos, con prioridad inactiva y en modo de eficiencia. ¿La dejaste sola? Entonces con todo,
    para terminar antes."""
    if os.name != "nt":
        return
    actual = None
    while True:
        try:
            mitad = _cuidar_uso() and laptop_en_uso()
            if mitad != actual:
                k32 = _kernel32()
                yo = k32.GetCurrentProcess()
                if mitad:
                    ok = _modo(yo, mascara_mitad(), PRIORIDAD_INACTIVA, True)
                else:
                    ok = _modo(yo, mascara_todo(), PRIORIDAD_BAJA, False if _cuidar_uso() else None)
                if ok:
                    actual = mitad
                    ESTADO["procesador"] = "mitad" if mitad else "todo"
            ia_local = str(CFG["ia"].get("proveedor", "claude")).lower() == "ollama"
            if mitad and ia_local and _ia_ocupada["n"] > 0:
                _limitar_ollama(True)   # en cada vuelta: Ollama abre un proceso nuevo cuando carga otro modelo
                _ollama_limitado["si"] = True
            elif _ollama_limitado["si"]:
                _limitar_ollama(False)
                _ollama_limitado["si"] = False
        except Exception as ex:
            if not _procesador_error["visto"]:
                _procesador_error["visto"] = True
                log.warning("No pude repartir el procesador (%s); Eco sigue igual, con prioridad baja", ex)
        time.sleep(PROCESADOR_REVISAR_S)


def arrancar(consola: bool = True) -> ServidorEco:
    """Prepara todo y devuelve el servidor listo para serve_forever()."""
    elegir_perfil()
    configurar(config_actual(), RAIZ)
    preparar_logs(consola)
    for aviso_config in CONFIG_ARREGLADA:
        log.warning(aviso_config)
    if str(CFG["servidor"]["token"]) == TOKEN_DE_EJEMPLO:
        raise ConfigIncompleta("Cambia el token de ejemplo en config.toml antes de encender Eco.")
    puerto = int(CFG["servidor"]["puerto"])
    if puerto_ocupado(puerto):
        if eco_respondiendo(puerto):
            raise YaEncendido(puerto)
        # Tiene el puerto pero no contesta: un Eco viejo trabado. Se cierra y este toma su lugar.
        log.warning("Había un Eco anterior trabado en el puerto %d; lo cierro", puerto)
        liberar_puerto(puerto)
    servidor = _crear_servidor(puerto)
    ESTADO["inicio"] = ahora().isoformat(timespec="seconds")
    prioridad_baja()
    global CLASE
    if CFG["funciones"].get("clases", True):
        from clase import GrabadoraClase, recuperar_huerfanas
        CLASE = GrabadoraClase(ENTRADA, COLA.put, log,
                               minutos_silencio=int(CFG["sesiones"].get("clase_auto_terminar_min") or 20))
        try:  # una grabación que se cortó a medias (Windows se reinició) no se pierde: se rescata lo que alcanzó a grabar
            recuperar_huerfanas(ENTRADA, log)
        except Exception:
            log.exception("No pude rescatar grabaciones a medias")
    for f in sorted(ENTRADA.iterdir()):  # lo que quedó pendiente la última vez
        if f.suffix.lower() in EXT_AUDIO + EXT_IMAGEN:
            if _meta_de(f).get("primero"):   # lo habías elegido para que fuera primero: sigue primero
                COLA.adelantar(grupo_de(f.name))
            COLA.put(f)
    retomar_analisis_cortados()
    threading.Thread(target=reindexar_si_hace_falta, name="indice", daemon=True).start()
    migrar_recordar()
    encender_bot()
    for destino in (trabajador, reloj, google_hilo, actualizaciones_hilo, vectores_hilo, liberar_whisper_hilo,
                    cuidar_procesador_hilo):
        threading.Thread(target=destino, name=destino.__name__, daemon=True).start()
    log.info("Eco encendido (puerto %d)%s", puerto, f" · perfil {PERFIL}" if PERFIL else "")
    return servidor


def main() -> None:
    if "--probar" in sys.argv or "--descargar" in sys.argv:
        elegir_perfil()
        configurar(config_actual(), RAIZ)
        preparar_logs()
        diagnostico() if "--probar" in sys.argv else descargar_modelo()
        return
    try:
        servidor = arrancar()
    except ConfigIncompleta as ex:
        log.error(str(ex))
        sys.exit(1)
    except YaEncendido as ex:
        print(f"\n  Eco ya está encendido en segundo plano.\n  Panel: http://localhost:{ex.args[0]}\n")
        return

    puerto = int(CFG["servidor"]["puerto"])
    fija = direccion_fija()
    if fija:
        direcciones = (f"     Dirección para la app:  {fija}:{puerto}   (fija, funciona en cualquier red)\n"
                       f"     En tu Wi-Fi:            {ip_local()}:{puerto}\n")
    else:
        direcciones = (f"     Dirección para la app:  {ip_local()}:{puerto}   (cambia si cambias de red)\n"
                       "     Tip: con Tailscale tendrías una dirección fija. Mira el README.\n")
    print(
        "\n  ◉  Eco está encendido\n"
        + direcciones +
        f"     Panel:                  http://localhost:{puerto}\n"
        f"     Notas:                  {NOTAS}\n"
        f"     IA:                     {CFG['ia']['proveedor']}  ·  Whisper: {CFG['whisper']['modelo']}\n"
        "     (Ctrl + C para apagar)\n",
        flush=True,
    )
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        print("\nEco apagado.")


if __name__ == "__main__":
    main()
