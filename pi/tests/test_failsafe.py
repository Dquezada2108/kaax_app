"""El paro automático: si se pierde el enlace, motores y rodillos se detienen."""
import pi_robot as r

PINS = {r.PIN_ESC_R, r.PIN_ESC_L, r.PIN_ROL_R, r.PIN_ROL_L}


def last_pulse_per_pin(pulses):
    out = {}
    for pin, us in pulses:
        out[pin] = us
    return out


def test_failsafe_para_motores_y_rodillos_tras_1_5_s(pulses, monkeypatch):
    monkeypatch.setattr(r.time, "time", lambda: 1000.0)
    r.handle("CMD,01,1800,1800", "01")
    r.handle("ROL,01,1700,1700", "01")
    assert r.moving()

    assert r.failsafe(now=1000.0 + 1.0) is False          # todavía dentro del margen
    assert r.state["R"] == 1800

    pulses.clear()
    assert r.failsafe(now=1000.0 + r.FAILSAFE_S + 0.1) is True
    assert not r.moving()
    final = last_pulse_per_pin(pulses)
    assert set(final) == PINS
    assert final[r.PIN_ESC_R] == r.NEUTRAL and final[r.PIN_ESC_L] == r.NEUTRAL
    assert final[r.PIN_ROL_R] == r.ROL_STOP and final[r.PIN_ROL_L] == r.ROL_STOP


def test_solo_rodillos_encendidos_tambien_se_paran(pulses):
    # Un servo de 360° sigue girando para siempre: es justo el caso a cubrir.
    r.handle("ROL,01,1700,1300", "01")
    t0 = r.state["last_cmd"]
    assert r.failsafe(now=t0 + r.FAILSAFE_S + 0.1) is True
    assert r.state["rolR"] == r.ROL_STOP and r.state["rolL"] == r.ROL_STOP


def test_ordenes_seguidas_mantienen_vivo_el_enlace():
    r.handle("CMD,01,1700,1700", "01")
    t0 = r.state["last_cmd"]
    assert r.failsafe(now=t0 + 1.0) is False
    assert r.state["R"] == 1700


def test_quieto_no_dispara_failsafe():
    assert r.failsafe(now=10_000.0) is False


def test_stop_es_inmediato():
    r.handle("CMD,01,1900,1100", "01")
    r.handle("ROL,01,2000,1000", "01")
    r.handle("STOP,01", "01")
    assert not r.moving()


def test_cmd_se_limita_al_rango_seguro():
    r.handle("CMD,01,5000,-20", "01")
    assert r.state["R"] == r.MAX_US and r.state["L"] == r.MIN_US
    r.handle("ROL,01,9999,0", "01")
    assert r.state["rolR"] == r.ROL_MAX and r.state["rolL"] == r.ROL_MIN


def test_orden_para_otro_robot_se_ignora():
    r.handle("CMD,02,1800,1800", "01")
    assert not r.moving()


def test_orden_mal_formada_no_mueve_nada():
    r.handle("CMD,01,abc,1800", "01")
    r.handle("CMD,01", "01")
    assert not r.moving()


def test_difusion_00_llega_a_todos():
    r.handle("CMD,00,1600,1600", "01")
    assert r.state["R"] == 1600
