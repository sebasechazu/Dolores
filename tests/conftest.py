"""Asegura que pytest corra con el cwd en la raíz de Dolores para que Chainlit no cree .chainlit/ afuera."""
from pathlib import Path
import os

ROOT = Path(__file__).resolve().parent.parent
os.chdir(ROOT)
