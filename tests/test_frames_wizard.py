import py_compile
from pathlib import Path


# El script ejecuta el asistente al importarlo, así que solo se comprueba que compila.
# Sus autotests (seconds, plan) son asserts que corren al lanzarlo.
def test_frames_wizard_compiles():
    py_compile.compile(str(Path(__file__).parents[1] / "frames-wizard.py"), doraise=True)
