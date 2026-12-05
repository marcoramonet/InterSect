"""Registro de modelos en disco: modelos/<version>/ + puntero modelos/PRODUCCION."""
import hashlib
import json
import os
import platform
import subprocess
from dataclasses import dataclass, field
from datetime import datetime
from importlib.metadata import version as pkg_version
from pathlib import Path

import joblib
import pandas as pd

PUNTERO = "PRODUCCION"


@dataclass
class Artefacto:
    version: str
    centro: object           # modelo de centro ajustado (interfaz de modelo.modelos)
    vol: object              # modelo de volatilidad ajustado
    calibracion: dict        # {h: {"80": [qlo, qhi], "95": [...]}} sobre z = (y − μ)/σ
    metadata: dict
    metricas: dict
    holdout: pd.DataFrame = field(default_factory=pd.DataFrame)  # predicciones del holdout (monitoreo)

    @property
    def horizontes(self) -> int:
        return int(self.metadata["horizontes"])


# SHA corto de git (GIT_SHA en Docker, donde no hay .git).
def git_sha() -> str:
    if os.environ.get("GIT_SHA"):
        return os.environ["GIT_SHA"]
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True,
                              text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "nogit"


def nueva_version(ahora: datetime | None = None) -> str:
    return f"{(ahora or datetime.now()):%Y%m%d-%H%M%S}-{git_sha()}"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for bloque in iter(lambda: f.read(1 << 20), b""):
            h.update(bloque)
    return h.hexdigest()


def versiones_librerias() -> dict:
    libs = ["pandas", "numpy", "scikit-learn", "arch", "statsmodels"]
    return {"python": platform.python_version(), **{lib: pkg_version(lib) for lib in libs}}


def _json(path: Path, obj) -> None:
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False, default=str))


# Escribe el artefacto en <dir>/<version>/ y devuelve la carpeta.
def guardar(art: Artefacto, dir_modelos: Path, reporte: str = "") -> Path:
    d = Path(dir_modelos) / art.version
    d.mkdir(parents=True, exist_ok=False)
    joblib.dump({"centro": art.centro, "vol": art.vol}, d / "modelos.joblib")
    _json(d / "calibracion.json", art.calibracion)
    _json(d / "metadata.json", art.metadata)
    _json(d / "metricas.json", art.metricas)
    if hasattr(art.vol, "params"):  # GARCH: parámetros legibles por emisora
        _json(d / "garch_params.json", art.vol.params)
    art.holdout.to_csv(d / "holdout.csv", index=False)
    if reporte:
        (d / "reporte.md").write_text(reporte)
    return d


def cargar(dir_modelos: Path, version: str) -> Artefacto:
    d = Path(dir_modelos) / version
    m = joblib.load(d / "modelos.joblib")
    lee = lambda n: json.loads((d / n).read_text())  # noqa: E731
    hold = d / "holdout.csv"
    return Artefacto(version, m["centro"], m["vol"], lee("calibracion.json"), lee("metadata.json"),
                     lee("metricas.json"),
                     pd.read_csv(hold, parse_dates=["ts"]) if hold.exists() else pd.DataFrame())


def promover(dir_modelos: Path, version: str) -> None:
    (Path(dir_modelos) / PUNTERO).write_text(version + "\n")


def version_produccion(dir_modelos: Path) -> str | None:
    p = Path(dir_modelos) / PUNTERO
    return p.read_text().strip() or None if p.exists() else None


def cargar_produccion(dir_modelos: Path) -> Artefacto | None:
    v = version_produccion(dir_modelos)
    return cargar(dir_modelos, v) if v else None
