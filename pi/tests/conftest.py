"""Pruebas del robot sin hardware.

pi_robot.py hace cosas al importarse (abre GPIO, busca el GPS, carga el token).
En CI no hay GPIO ni GPS, y el script ya lo tolera; solo fijamos el token por
variable de entorno para que no escriba pi/kaax_token.txt.
"""
import os
import sys

import pytest

TOKEN = "token-de-prueba"
os.environ["KAAX_TOKEN"] = TOKEN
os.environ.pop("KAAX_ORIGINS", None)
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pi_robot  # noqa: E402


@pytest.fixture
def pulses(monkeypatch):
    """Sustituye la salida PWM por una lista: cada pulso queda registrado."""
    sent = []
    monkeypatch.setattr(pi_robot, "pulse", lambda pin, us: sent.append((pin, us)))
    return sent


@pytest.fixture(autouse=True)
def reset_state(monkeypatch):
    monkeypatch.setattr(pi_robot, "pulse", lambda pin, us: None)
    pi_robot.all_stop()
    pi_robot.state["last_cmd"] = 0.0
    pi_robot.clients.clear()
    yield
    pi_robot.all_stop()


@pytest.fixture
async def client(aiohttp_client):
    return await aiohttp_client(pi_robot.build_app("01", tls=True))
