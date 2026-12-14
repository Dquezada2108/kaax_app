"""Hallazgos 1–4 de ARQUITECTURA.md §8: nada sensible sin token, CORS cerrado,
el token no se imprime y el puerto http solo entrega la CA.

La protección vive en kaax_security.security_mw (todo /api/, /ws y /camera/);
estas pruebas fijan ese comportamiento para que un cambio no lo abra sin querer."""
import inspect

import aiohttp
import pytest

import pi_robot as r
from conftest import TOKEN

GOOD_ORIGIN = "https://dquezada2108.github.io"
EVIL_ORIGIN = "https://evil.example"

PROTECTED_GET = [
    "/ws",
    "/api/system",
    "/camera/stream",
    "/camera/snapshot",
    "/api/gps",
    "/api/system/logs",
    "/api/system/wifi",
]


@pytest.fixture(autouse=True)
def no_system_calls(monkeypatch):
    """Ni nmcli ni journalctl ni cámara real durante las pruebas."""
    monkeypatch.setattr(r, "run", lambda cmd, timeout=15: (True, "línea 1\nlínea 2"))
    monkeypatch.setattr(r, "open_camera", lambda: (lambda: b"\xff\xd8jpeg"))


# ---- hallazgo 1 y 2: token -------------------------------------------------

@pytest.mark.parametrize("path", PROTECTED_GET)
async def test_sin_token_responde_401(client, path):
    resp = await client.get(path)
    assert resp.status == 401


@pytest.mark.parametrize("path", PROTECTED_GET)
async def test_token_incorrecto_responde_401(client, path):
    resp = await client.get(path, headers={"X-Kaax-Token": "no-es"})
    assert resp.status == 401


@pytest.mark.parametrize("path", ["/api/system/action", "/api/ai"])
async def test_post_sin_token_responde_401(client, path):
    resp = await client.post(path, json={"action": "reboot"})
    assert resp.status == 401


async def test_websocket_sin_token_no_mueve_el_robot(client):
    with pytest.raises(aiohttp.WSServerHandshakeError) as e:
        await client.ws_connect("/ws")
    assert e.value.status == 401
    assert not r.moving()


async def test_websocket_con_token_en_query_controla_el_robot(client):
    ws = await client.ws_connect(f"/ws?token={TOKEN}", headers={"Origin": GOOD_ORIGIN})
    await ws.send_str("CMD,01,1700,1700")
    await ws.close()
    assert r.state["R"] == 1700


async def test_websocket_desde_origen_ajeno_se_rechaza_aun_con_token(client):
    with pytest.raises(aiohttp.WSServerHandshakeError) as e:
        await client.ws_connect(f"/ws?token={TOKEN}", headers={"Origin": EVIL_ORIGIN})
    assert e.value.status == 403


async def test_camara_con_token_en_query(client):
    resp = await client.get(f"/camera/snapshot?token={TOKEN}")
    assert resp.status == 200
    assert resp.content_type == "image/jpeg"


async def test_logs_con_token_en_cabecera(client):
    resp = await client.get("/api/system/logs?lines=5", headers={"X-Kaax-Token": TOKEN})
    assert resp.status == 200
    assert (await resp.json())["lines"]


async def test_logs_con_lines_invalido_no_truena(client):
    resp = await client.get("/api/system/logs?lines=abc", headers={"X-Kaax-Token": TOKEN})
    assert resp.status == 200


def test_el_token_no_se_imprime_al_arrancar():
    # El journal lo puede leer el grupo adm y antes los logs salían sin token.
    src = inspect.getsource(r.run_servers)
    assert "{TOKEN}" not in src


# ---- hallazgo 3: CORS -------------------------------------------------------

async def test_cors_refleja_solo_origenes_permitidos(client):
    auth = {"X-Kaax-Token": TOKEN}
    resp = await client.get("/api/system/logs", headers={"Origin": GOOD_ORIGIN, **auth})
    assert resp.status == 200
    assert resp.headers.get("Access-Control-Allow-Origin") == GOOD_ORIGIN

    # Origen ajeno: ni con el token se le contesta, ni recibe cabeceras CORS.
    resp = await client.get("/api/system/logs", headers={"Origin": EVIL_ORIGIN, **auth})
    assert resp.status == 403
    assert "Access-Control-Allow-Origin" not in resp.headers


async def test_preflight_de_origen_ajeno_se_rechaza(client):
    resp = await client.options("/api/system/action", headers={
        "Origin": EVIL_ORIGIN, "Access-Control-Request-Method": "POST"})
    assert resp.status == 403
    assert "Access-Control-Allow-Origin" not in resp.headers


async def test_preflight_de_la_app_se_acepta(client):
    resp = await client.options("/api/system/action", headers={
        "Origin": GOOD_ORIGIN, "Access-Control-Request-Method": "POST"})
    assert resp.status == 204
    assert resp.headers["Access-Control-Allow-Origin"] == GOOD_ORIGIN


async def test_la_propia_pi_es_mismo_origen(client):
    origin = f"http://{client.server.host}:{client.server.port}"
    resp = await client.get("/api/system/logs", headers={"Origin": origin, "X-Kaax-Token": TOKEN})
    assert resp.status == 200
    assert resp.headers.get("Access-Control-Allow-Origin") == origin


# ---- hallazgo 4: el puerto http solo entrega la CA --------------------------

@pytest.fixture
async def ca_client(aiohttp_client, tmp_path, monkeypatch):
    (tmp_path / "kaax-ca.crt").write_text("-----BEGIN CERTIFICATE-----\n")
    monkeypatch.setattr(r, "CERT_DIR", str(tmp_path))
    return await aiohttp_client(r.build_ca_app())


async def test_puerto_http_entrega_la_ca(ca_client):
    resp = await ca_client.get("/ca.crt")
    assert resp.status == 200


@pytest.mark.parametrize("path", ["/ws", "/api/system", "/api/system/logs",
                                  "/camera/stream", "/api/ai"])
async def test_puerto_http_no_expone_la_api(ca_client, path):
    resp = await ca_client.get(path, headers={"X-Kaax-Token": TOKEN})
    assert resp.status in (404, 405)
