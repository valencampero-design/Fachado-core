"""La obra «Antilhue Adelanto» se llama «Antilhue» (Valen, 7/12).

El 20/11 Petrus escribió «Ingreso Antilhue $975000 adelanto», eligió «Obra nueva» y el bot dio
de alta «Antilhue Adelanto»: tomó la palabra «adelanto» como parte del nombre (arreglado en
`resolver._separar_concepto`). Desde entonces se cargaron 6 movimientos con ese nombre.

1. OBRAS: la fila «Antilhue Adelanto» pasa a «Antilhue» (obra y código). Es un maestro, se
   edita en el lugar. No hay alias ni etapas con ese nombre (revisado el 7/12).
2. MOVIMIENTOS: cada movimiento, por contraasiento (§5.19), con la obra «Antilhue», con las
   mismas funciones que las correcciones del 9/10. M-000064 lleva además la descripción
   «Adelanto», que es lo que había escrito.

Simulacro por defecto, sobre una copia en memoria del libro del estudio y con la obra
renombrada solo en memoria. Idempotente: msg_id fijo y el renombre solo si todavía está el
nombre viejo.

    python scripts/migraciones/2026_12_07_antilhue.py
    python scripts/migraciones/2026_12_07_antilhue.py --aplicar
"""
import argparse
import asyncio
import importlib.util
import sys
from pathlib import Path

sys.path.insert(0, ".")
from app import maestros, sheets  # noqa: E402
from app.libro import LibroSheets  # noqa: E402
from app.maestros import normalizar  # noqa: E402

_ruta = Path(__file__).with_name("2026_10_09_correcciones.py")
_spec = importlib.util.spec_from_file_location("correcciones_9_10", _ruta)
nueve = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(nueve)

VIEJO, NUEVO = "Antilhue Adelanto", "Antilhue"
POR_QUE = "La obra es «Antilhue»: «adelanto» era el concepto del ingreso, no parte del nombre (Valen, 7/12)"
CORRECCIONES = [nueve.Correccion("M-000064", {"obra": NUEVO, "descripcion": "Adelanto"}, POR_QUE)] + [
    nueve.Correccion(id_mov, {"obra": NUEVO}, POR_QUE)
    for id_mov in ("M-000065", "M-000070", "M-000071", "M-000072", "M-000073")]


def renombrar_obra(sheet_id: str, aplicar: bool) -> None:
    filas = sheets.leer_rango(sheet_id, "OBRAS!A:Z", formato="FORMATTED_VALUE")
    encabezado = [normalizar(x) for x in filas[0]]
    co, cc, cn = encabezado.index("obra"), encabezado.index("codigo"), encabezado.index("notas")
    for n, fila in enumerate(filas[1:], start=2):
        if len(fila) > co and fila[co] == VIEJO:
            notas = (fila[cn] if len(fila) > cn else "") + f" · Renombrada de «{VIEJO}» el 7/12"
            print(f"  OBRAS fila {n}: «{VIEJO}» → «{NUEVO}»")
            if aplicar:
                for col, valor in ((co, NUEVO), (cc, NUEVO), (cn, notas)):
                    sheets.escribir_rango(sheet_id, f"OBRAS!{sheets.columna_a_letra(col + 1)}{n}", [[valor]])
            return
    print(f"  OBRAS: ya no está «{VIEJO}»" + ("" if any(len(f) > co and f[co] == NUEVO for f in filas[1:])
                                                else f" y tampoco «{NUEVO}»: revisar"))


async def correr(args) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    nueve.PREFIJO = "correccion-2026-12-07"
    real = LibroSheets()
    print(f"{'APLICANDO' if args.aplicar else 'SIMULACRO'} · «{VIEJO}» → «{NUEVO}»")
    renombrar_obra(real.sheet_id, args.aplicar)
    if args.aplicar:
        from app.main import obtener_archivador
        m = maestros.cargar(forzar=True)
        estudio, archivador = real, obtener_archivador()
    else:
        from tests.dobles import ArchivadorFalso, LibroMemoria
        m = maestros.cargar(forzar=True)
        for o in m.obras:  # el renombre, solo en memoria
            if o.nombre == VIEJO:
                o.nombre = o.codigo = NUEVO
        filas = real.leer_movimientos()
        estudio = LibroMemoria(filas[0])
        estudio.filas = [list(f) for f in filas]
        archivador = ArchivadorFalso()
    if m.obra(NUEVO) is None:
        print(f"  ✗ «{NUEVO}» no está en OBRAS: no se recarga nada")
        return 1
    errores = 0
    for c in CORRECCIONES:
        errores += await nueve.corregir(c, estudio, None, archivador, m)
    if not args.aplicar:
        print("\n(simulacro: no se escribió nada. Correr con --aplicar)")
    return 1 if errores else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--aplicar", action="store_true", help="escribir en el libro real (sin esto, simulacro)")
    return asyncio.run(correr(ap.parse_args()))


if __name__ == "__main__":
    sys.exit(main())
