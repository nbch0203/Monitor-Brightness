"""Comprobaciones rápidas: python test_brillo.py"""
import os
import subprocess
import sys

import brillo

# Ubicación: Madrid si falta o está vacía, se respeta la guardada y solo se aceptan válidas.
madrid = (40.4168, -3.7038)
for guardada, esperada in (({}, madrid), ({"lat": None, "lon": None}, madrid), ({"lat": 0, "lon": 2.5}, (0, 2.5))):
    t = brillo._defaults_trabajo({"trabajo": guardada})["trabajo"]
    assert (t["lat"], t["lon"]) == esperada, t
for texto in ("40.4, -3.7", " 40.4,-3.7 ", "40.4 -3.7"):
    assert brillo.leer_coordenadas(texto) == (40.4, -3.7), texto
for texto in ("", "Madrid", "40.4", "40,4, -3,7", "91, 0", "0, 181"):
    assert brillo.leer_coordenadas(texto) is None, texto
assert 0 <= brillo.brillo_trabajo(brillo.TRABAJO_DEFAULT)[0] <= 100

# Segunda apertura: no arranca y avisa a la primera.
brillo.APP_ID = f"ControlBrillo.Test{os.getpid()}"
evento = brillo.instancia_unica()
assert evento
segunda = subprocess.run([sys.executable, "-c",
    f"import brillo; brillo.APP_ID = {brillo.APP_ID!r}; assert brillo.instancia_unica() is None"])
assert segunda.returncode == 0


class Avisado(Exception):
    pass


def avisar():
    raise Avisado


try:
    brillo.esperar_avisos(evento, avisar)
except Avisado:
    print("OK")
