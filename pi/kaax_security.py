"""
KAAX — seguridad compartida por pi_robot.py y pi_bridge.py.

Dos reglas:
  1. Solo los orígenes de la lista blanca (la GUI publicada y la propia Pi)
     reciben cabeceras CORS y pueden abrir el WebSocket. Antes se reflejaba
     cualquier Origin, así que cualquier página que abrieras estando en el
     hotspot podía leer la cámara, el GPS y los logs, y mover los motores.
  2. Todo lo que mueve el robot o expone datos pide el token, por cabecera
     X-Kaax-Token o, donde el navegador no deja poner cabeceras (WebSocket,
     <img> de la cámara), por ?token= en la URL.

Orígenes extra:  KAAX_ORIGINS="https://mi-dominio.com,https://otro.org"
"""
import json, os, re, secrets
from urllib.parse import urlsplit

from aiohttp import web

HERE = os.path.dirname(os.path.abspath(__file__))
TOKEN_FILE = os.path.join(HERE, "kaax_token.txt")

DEFAULT_ORIGINS = ["https://dquezada2108.github.io"]
ALLOWED_ORIGINS = {
    o.strip().rstrip("/")
    for o in (os.environ.get("KAAX_ORIGINS", "").split(",") + DEFAULT_ORIGINS)
    if o.strip()
}

# Rutas que piden token (y origen permitido). La página, sus archivos y /ca.crt quedan libres.
PROTECTED_PREFIXES = ("/api/", "/ws", "/camera/")


def load_token():
    t = os.environ.get("KAAX_TOKEN", "").strip()
    if t:
        return t
    if os.path.exists(TOKEN_FILE):
        t = open(TOKEN_FILE).read().strip()
        if t:
            return t
    t = secrets.token_urlsafe(24)
    try:
        # 0o600 desde el primer byte, no después de escribirlo.
        fd = os.open(TOKEN_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(t)
        # Nunca imprimimos el token: stdout va a journalctl.
        print("Token de administración generado en", TOKEN_FILE)
    except Exception as e:
        print("No se pudo guardar el token:", e)
    return t


TOKEN = load_token()


def origin_ok(request):
    """Sin Origin (curl, scripts) pasa; el token sigue siendo obligatorio.
    Con Origin: tiene que estar en la lista o ser la propia Pi."""
    origin = request.headers.get("Origin")
    if not origin:
        return True
    origin = origin.rstrip("/")
    if origin in ALLOWED_ORIGINS:
        return True
    return urlsplit(origin).netloc.lower() == (request.host or "").lower()


def cors(request, extra=None):
    h = {"Vary": "Origin"}
    origin = request.headers.get("Origin")
    if origin and origin_ok(request):
        h.update({
            "Access-Control-Allow-Origin": origin,
            "Access-Control-Allow-Headers": "Content-Type, X-Kaax-Token, X-Ollama-Key",
            "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
            "Access-Control-Max-Age": "600",
        })
    h.update(extra or {})
    return h


def _deny(request, status, msg):
    cls = web.HTTPForbidden if status == 403 else web.HTTPUnauthorized
    return cls(text=json.dumps({"error": msg}), content_type="application/json",
               headers=cors(request))


def need_token(request):
    """Compara en tiempo constante: un == normal filtra el token por timing."""
    got = request.headers.get("X-Kaax-Token") or request.query.get("token", "")
    if not secrets.compare_digest(got.encode(), TOKEN.encode()):
        raise _deny(request, 401, "Token incorrecto. Pégalo en Ajustes → Raspberry (está en pi/kaax_token.txt).")


def protected(path):
    return path.startswith(PROTECTED_PREFIXES)


@web.middleware
async def security_mw(request, handler):
    if protected(request.path) and not origin_ok(request):
        raise _deny(request, 403, "Origen no permitido. Agrégalo a KAAX_ORIGINS en la Pi.")
    if request.method == "OPTIONS":
        return web.Response(status=204, headers=cors(request))
    if protected(request.path):
        need_token(request)
    resp = await handler(request)
    for k, v in cors(request).items():
        resp.headers.setdefault(k, v)
    return resp


_TOKEN_RE = None


def redact(text):
    """Quita el token de cualquier texto (p. ej. logs viejos que lo imprimieron)."""
    global _TOKEN_RE
    if _TOKEN_RE is None:
        _TOKEN_RE = re.compile(re.escape(TOKEN))
    return _TOKEN_RE.sub("[token]", text)
