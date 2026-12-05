"""`make train`: walk-forward, selección de campeones, holdout, ajuste final, registro y promoción.

    python -m modelo.entrenar [--inicio-validacion 2010] [--force]
"""
import argparse
import sys
from datetime import datetime

import numpy as np
import pandas as pd
from loguru import logger

from modelo import datos, registro
from modelo import features as F
from modelo import modelos as M
from modelo import validacion as V
from modelo.config import Settings, get_settings

TOL_COBERTURA_95 = 0.05  # compuerta: |cobertura 95% en holdout − 0.95| ≤ 5 pp (promedio de h)


def _panel(s: Settings) -> tuple[pd.DataFrame, pd.Series]:
    pce = datos.load_pce(s.data_dir, s.deflactor)
    df = datos.deflactar(datos.load_entrenamiento(s.data_dir, s.fuente), pce)
    return F.agregar_objetivos(F.construir(df), s.horizontes), pce


# Predicciones del holdout del campeón con intervalos (log-rendimiento); alimenta el monitoreo.
def tabla_holdout(pred: pd.DataFrame, centro: str, vol: str, cal: dict) -> pd.DataFrame:
    d = pred[["symbol", "ts", "h", "y"]].copy()
    d["mu"] = pred[f"mu_{centro}"]
    d["sigma"] = np.sqrt(np.maximum(pred[f"var_{vol}"], M.PISO_VAR))
    for nivel in V.NIVELES:
        q = d["h"].astype(str).map(lambda h, n=nivel: cal[h][n])
        d[f"lo{nivel}"] = d["mu"] + d["sigma"] * q.str[0]
        d[f"hi{nivel}"] = d["mu"] + d["sigma"] * q.str[1]
        d[f"dentro{nivel}"] = (d["y"] >= d[f"lo{nivel}"]) & (d["y"] <= d[f"hi{nivel}"])
    return d


# Compuertas de promoción; devuelve {nombre: (ok, detalle)}.
def compuertas(met_hold: dict, cob_hold: dict, vol: str) -> dict:
    c95 = float(np.mean([v["95"]["cobertura"] for v in cob_hold.values()]))
    dq = met_hold["promedio_h"]["volatilidad"][vol]["qlike_vs_vol21"]
    return {
        "cobertura_95": (abs(c95 - 0.95) <= TOL_COBERTURA_95, f"{c95:.1%} (meta 95% ± 5 pp)"),
        "volatilidad_vs_ingenua": (dq <= 0, f"ΔQLIKE {vol} − Vol21 = {dq:+.4f} (≤ 0)"),
    }


def _tabla(met: dict, grupo: str, cols: list[str]) -> str:
    filas = [f"| Modelo | {' | '.join(cols)} |", "|---" * (len(cols) + 1) + "|"]
    for m, v in met["promedio_h"][grupo].items():
        filas.append(f"| {m} | " + " | ".join(f"{v[c]:.4f}" for c in cols) + " |")
    return "\n".join(filas)


def reporte(art: registro.Artefacto, gates: dict, promovido: bool) -> str:
    m, md = art.metricas, art.metadata
    cob = "\n".join(f"| {h} | " + " | ".join(
        f"{m['cobertura_' + e][h][n]['cobertura']:.1%}" for e in ("validacion", "holdout") for n in ("80", "95"))
        + " |" for h in m["cobertura_holdout"])
    emis = "\n".join(f"| {s} | {v['theil_u']:.4f} | {v['qlike_vs_vol21']:+.4f} | {v['n']:,} |"
                     for s, v in m["por_emisora_holdout"].items())
    gt = "\n".join(f"| {k} | {'✅' if ok else '❌'} | {det} |" for k, (ok, det) in gates.items())
    return f"""# Modelo {art.version}

Entrenado {md['entrenado']} · git `{md['git_sha']}` · datos {md['datos']['desde']} → {md['datos']['hasta']}
({md['datos']['filas']:,} filas) · holdout desde {md['inicio_holdout']} · horizontes 1–{md['horizontes']}.

**Campeones:** centro = **{md['campeones']['centro']}**, volatilidad = **{md['campeones']['volatilidad']}**.
**Promovido a producción:** {'sí' if promovido else 'no'}.

## Compuertas
| Compuerta | OK | Detalle |
|---|---|---|
{gt}

## Centro (rendimiento log real), promedio de h — validación walk-forward {md['folds'][0]}–{md['folds'][-1]}
{_tabla(m['validacion'], 'centro', ['mae', 'rmse', 'theil_u', 'direccion'])}

## Centro — holdout
{_tabla(m['holdout'], 'centro', ['mae', 'rmse', 'theil_u', 'direccion'])}

## Volatilidad, promedio de h — validación
{_tabla(m['validacion'], 'volatilidad', ['qlike', 'qlike_vs_vol21', 'rmse_vol'])}

## Volatilidad — holdout
{_tabla(m['holdout'], 'volatilidad', ['qlike', 'qlike_vs_vol21', 'rmse_vol'])}

## Cobertura de intervalos calibrados
| h | Val. 80% | Val. 95% | Holdout 80% | Holdout 95% |
|---|---|---|---|---|
{cob}

## Por emisora (holdout, h = 1, campeones)
| Emisora | Theil's U vs RW | ΔQLIKE vs Vol21 | n |
|---|---|---|---|
{emis}
"""


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--inicio-validacion", type=int, help="primer año de prueba del walk-forward")
    ap.add_argument("--force", action="store_true", help="promover aunque fallen las compuertas")
    args = ap.parse_args(argv)
    s = get_settings()
    H, ini_val = s.horizontes, args.inicio_validacion or s.inicio_validacion
    crear = lambda n: M.crear(n, s.semilla, s.garch_anios)  # noqa: E731

    panel, pce = _panel(s)
    logger.info("Panel: {:,} filas, {} emisoras, {} → {}", len(panel), panel["symbol"].nunique(),
                panel["ts"].min().date(), panel["ts"].max().date())

    fs = V.folds(ini_val, s.inicio_holdout)
    pred_val = pd.concat([V.evaluar_fold(panel, f, H, crear) for f in fs], ignore_index=True)
    met_val = V.metricas(pred_val)
    centro, vol = V.campeones(met_val)
    cal = V.calibrar(pred_val, centro, vol)
    logger.info("Campeones: centro={}, volatilidad={}", centro, vol)

    fin = panel["ts"].max() + pd.Timedelta(days=1)
    pred_hold = V.evaluar_fold(panel, V.Fold("holdout", pd.Timestamp(s.inicio_holdout), fin), H, crear)
    if pred_hold.empty:
        logger.error("Holdout vacío: no hay datos desde {}", s.inicio_holdout)
        return 1
    met_hold = V.metricas(pred_hold)
    cob_hold = V.cobertura(pred_hold, centro, vol, cal)
    gates = compuertas(met_hold, cob_hold, vol)

    logger.info("Ajuste final con todo el panel")
    final_c, final_v = crear(centro).fit(panel, H), crear(vol).fit(panel, H)

    archivo = s.data_dir / "interim" / f"{s.fuente}_daily.csv"
    art = registro.Artefacto(
        version=registro.nueva_version(), centro=final_c, vol=final_v, calibracion=cal,
        metadata={
            "entrenado": datetime.now().isoformat(timespec="seconds"), "git_sha": registro.git_sha(),
            "horizontes": H, "inicio_holdout": s.inicio_holdout, "folds": [f.nombre for f in fs],
            "campeones": {"centro": centro, "volatilidad": vol}, "features": F.FEATURES,
            "semilla": s.semilla, "garch_anios": s.garch_anios, "fuente": s.fuente,
            "deflactor": s.deflactor, "mes_base_pce": f"{pce.index.max():%Y-%m}",
            "datos": {"archivo": archivo.name, "sha256": registro.sha256(archivo),
                      "desde": panel["ts"].min().date(), "hasta": panel["ts"].max().date(),
                      "filas": len(panel)},
            "librerias": registro.versiones_librerias(),
            "compuertas": {k: {"ok": ok, "detalle": d} for k, (ok, d) in gates.items()},
        },
        metricas={"validacion": met_val, "holdout": met_hold,
                  "cobertura_validacion": V.cobertura(pred_val, centro, vol, cal),
                  "cobertura_holdout": cob_hold,
                  "por_emisora_holdout": V.por_emisora(pred_hold, centro, vol)},
        holdout=tabla_holdout(pred_hold, centro, vol, cal),
    )
    pasa = all(ok for ok, _ in gates.values())
    promover = pasa or args.force
    d = registro.guardar(art, s.modelos_dir, reporte(art, gates, promover))
    for k, (ok, det) in gates.items():
        (logger.info if ok else logger.warning)("Compuerta {}: {} — {}", k, "OK" if ok else "FALLA", det)
    if promover:
        registro.promover(s.modelos_dir, art.version)
        logger.info("Modelo {} promovido a producción ({})", art.version, d)
    else:
        logger.warning("Modelo {} guardado sin promover (usa --force para promoverlo)", art.version)
    return 0


if __name__ == "__main__":
    sys.exit(main())
