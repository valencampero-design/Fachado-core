"""Los casos nuevos del handoff del 25/09, con el resultado esperado.

    python -m tests.test_casos

No son mensajes del corpus (el corpus es real y no se toca): son los ejemplos con los que el
proyecto definió cada regla. Corren contra el maestro del snapshot, sin LLM y sin escribir en
ningún Sheet. Donde un caso necesita etapas cargadas, se agregan al maestro en memoria.
"""
import contextlib
import os
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    os.environ["MAESTROS_SNAPSHOT"] = str(RAIZ / "maestros_snapshot.json")
    os.environ["LLM_HABILITADO"] = "false"
    os.environ["LEER_ADJUNTOS"] = "false"

    from app.filtros import para_conciliacion, para_iva
    from app.interpretar import interpretar as _interpretar
    from app.maestros import Etapa
    from app.obligatorios import sin_pregunta

    # §5.7 (v1.7): cada ficha de cada caso de este archivo pasa por el invariante «ningún
    # obligatorio vacío sin su pregunta». Se junta todo y se chequea al final.
    rotas_invariante: list[tuple[str, list]] = []
    obra_repreguntada: list[str] = []  # 21/10: una ficha con obra no vuelve a preguntar la obra

    def interpretar(req, *a, **kw):
        r = _interpretar(req, *a, **kw)
        rotas = sin_pregunta(r.model_dump())
        if rotas:
            rotas_invariante.append((req.texto or "(adjunto)", rotas))
        if any(f.campos.get("obra") for f in r.fichas) and any(p.campo == "obra" for p in r.preguntas) and len(r.fichas) == 1:
            obra_repreguntada.append(req.texto or "(adjunto)")
        return r
    from app.models import InterpretarIn
    from app.saldos import saldo_estudio, saldo_obra

    # Los casos dan por hecho la caja de Lennon en pesos; los de G la pasan a dólares adentro.
    # Así no dependen de en qué moneda esté el snapshot (la migración del 9/10 la pasa a USD).
    from tests.dobles import cuenta_en_moneda as _moneda
    pila = contextlib.ExitStack()
    m = pila.enter_context(_moneda("Caja obra Lennon", "ARS"))
    fallas: list[str] = []

    def check(descripcion, condicion, detalle=""):
        ok = bool(condicion)
        print(f"  {'PASA ' if ok else 'FALLA'}  {descripcion}{'' if ok else '  → ' + str(detalle)}")
        if not ok:
            fallas.append(descripcion)

    def leer(texto):
        r = interpretar(InterpretarIn(texto=texto, fecha_mensaje="2026-09-25T12:00:00Z"))
        f = r.fichas[0]
        return r, f, f.campos

    @contextlib.contextmanager
    def con_etapas(*pares):
        """Mientras dura el caso, esas obras tienen exactamente estas etapas, todas en curso
        (las del snapshot de esas obras se sacan y después vuelven)."""
        obras = {obra for obra, _ in pares}
        antes = list(m.etapas)
        m.etapas[:] = [e for e in m.etapas if e.obra not in obras] + [Etapa(obra, etapa, "", "en curso") for obra, etapa in pares]
        try:
            yield
        finally:
            m.etapas[:] = antes

    def campos_de(r, *nombres):
        return [p.campo for p in r.preguntas if p.campo in nombres]

    # ── Tanda 2 · el token de obra ────────────────────────────────────────────
    print("\nTanda 2 · <obra>[<etapa>][C] (§5.15, §5.8)")
    with con_etapas(("Lennon", "1")):
        r, f, c = leer("Barba/Lennon1C")
        check("Barba/Lennon1C → Lennon, etapa 1, Caja obra Lennon",
              c["obra"] == "Lennon" and c["etapa"] == "1" and c["cuenta"] == "Caja obra Lennon", c)
    r, f, c = leer("Barba/LennonC")
    check("Barba/LennonC → Lennon, Caja obra Lennon, y la etapa 1 del maestro (única en curso, v1.7)",
          c["obra"] == "Lennon" and c["etapa"] == "1" and f.origen_campo.get("etapa") == "maestro"
          and c["cuenta"] == "Caja obra Lennon", (c, f.origen_campo.get("etapa")))
    r, f, c = leer("Barba/Hua Huan1")
    check("una etapa en una obra sin etapas (Hua Huan) → etapa vacía y advertencia",
          c["obra"] == "Hua Huan" and not c["etapa"] and any("no tiene etapas" in a for a in f.extras.get("advertencias", [])),
          (c["etapa"], f.extras.get("advertencias")))
    r, f, c = leer("barba/lennon1c")
    check("mayúsculas y minúsculas dan igual", c["obra"] == "Lennon" and c["cuenta"] == "Caja obra Lennon", c)
    r, f, c = leer("Barba/Lennon/caja")
    check("la palabra suelta «caja» equivale a la C", c["cuenta"] == "Caja obra Lennon", c["cuenta"])
    r, f, c = leer("Barba/Hua HuanC")
    check("C en una obra sin caja (Hua Huan): no inventa la cuenta, pregunta y avisa",
          not c["cuenta"] and campos_de(r, "cuenta") and any("no tiene caja" in a for a in f.extras.get("advertencias", [])),
          (c["cuenta"], [p.texto for p in r.preguntas]))
    with con_etapas(("Lennon", "1"), ("Lennon", "2")):
        r, f, c = leer("Barba/Lennon")
        preg = [p for p in r.preguntas if p.campo == "etapa"]
        check("obra con etapas y el mensaje no dice cuál: pregunta con una opción por etapa",
              preg and preg[0].opciones == ["1", "2"], [(p.campo, p.opciones) for p in r.preguntas])
    r, f, c = leer("Barba/Hua Huan")
    check("obra sin etapas: nunca pregunta la etapa", not campos_de(r, "etapa"), [p.campo for p in r.preguntas])

    print("\nTanda 2 · ingresos de obras administradas (§5.8)")
    r, f, c = leer("Ingreso Moreno/cert. 4/efectivo $2.600.000")
    check("Ingreso Moreno/cert. 4/efectivo → INGRESO, Caja obra Moreno, certificado 4",
          c["tipo"] == "INGRESO" and c["cuenta"] == "Caja obra Moreno" and f.extras.get("certificado") == "4"
          and c["medio_pago"] == "Efectivo", (c["tipo"], c["cuenta"], c["medio_pago"], f.extras.get("certificado")))
    r, f, c = leer("Ingreso Moreno/honorarios $500.000")
    check("Ingreso Moreno/honorarios → INGRESO a la caja del estudio, sin preguntar el concepto",
          c["tipo"] == "INGRESO" and (not c["cuenta"] or m.cuenta(c["cuenta"]).suma_al_saldo_del_estudio)
          and not campos_de(r, "concepto"), (c["cuenta"], [p.campo for p in r.preguntas]))
    r, f, c = leer("Ingreso Moreno $1.000.000")
    check("ingreso en obra administrada que no dice certificado ni honorarios: pregunta",
          campos_de(r, "concepto") and c["cuenta"] != "Caja obra Moreno", [p.campo for p in r.preguntas])

    print("\nTanda 2 · depósitos en negro (§5.17)")
    r, f, c = leer("Deposito Marcelo/Moreno $300.000")
    check("Deposito Marcelo/Moreno → PASANTE, informal = VERDADERO, Moreno",
          c["tipo"] == "PASANTE" and c["informal"] == "VERDADERO" and c["obra"] == "Moreno", (c["tipo"], c["informal"], c["obra"]))
    r, f, c = leer("Depósito Felipe J/Lennon $150.000")
    check("con tilde también, en «Pagado por el comitente», sin conciliar (§5.17 v1.6)",
          c["tipo"] == "PASANTE" and c["cuenta"] == "Pagado por el comitente" and c["concilia"] == "FALSO",
          (c["tipo"], c["cuenta"], c["concilia"]))
    r, f, c = leer("Depósito Felipe J/Lennon/Banco $150.000")
    check("aunque el texto diga otra cuenta: la fija el motor y avisa",
          c["cuenta"] == "Pagado por el comitente" and any("Pagado por el comitente" in a for a in f.extras.get("advertencias", [])),
          (c["cuenta"], f.extras.get("advertencias")))
    pasante = {"id_mov": "M-X", "tipo": "PASANTE", "obra": "Moreno", "importe_ars": 300000, "informal": "VERDADERO",
               "cuenta": "Pagado por el comitente"}
    normal = {"id_mov": "M-Y", "tipo": "EGRESO", "obra": "Moreno", "importe_ars": 1000, "informal": "", "cuenta": "Banco"}
    antes, _ = saldo_obra([normal], "Moreno", m)
    despues, _ = saldo_obra([normal, pasante], "Moreno", m)
    check("el pasante suma como pago del comitente, y el saldo de la obra no se mueve",
          despues.pagado_por_el_comitente - antes.pagado_por_el_comitente == 300000
          and despues.adelantado == antes.adelantado and despues.saldo == antes.saldo, (antes, despues))
    check("no toca el saldo del estudio",
          saldo_estudio([normal], m)["total"] == saldo_estudio([normal, pasante], m)["total"])
    check("queda fuera del IVA y de la conciliación",
          para_iva([normal, pasante]) == [normal] and para_conciliacion([normal, pasante]) == [normal])

    # ── Tanda 3 · duplicados entre usuarios y período de prueba ──────────────
    import json

    from app import comprobante
    from app.maestros import Usuario
    from app.models import Adjunto
    from tests.dobles import LibroMemoria

    encabezado = json.loads((RAIZ / "maestros_snapshot.json").read_text(encoding="utf-8"))["MOVIMIENTOS"][0]
    titular = next(u for u in m.usuarios if u.rol == "titular")

    def libro(*filas):
        lib = LibroMemoria(encabezado)
        for f in filas:
            lib.sembrar(**f)
        return lib

    def lector_con(**leido):
        """Un comprobante «leído» sin bajar nada: nombre de archivo real más los datos dados."""
        def lector(adj):
            d = comprobante.DatosComprobante(url=adj.url, nombre_archivo=adj.nombre or "", sha256=adj.sha256)
            d.completar(comprobante.parsear_nombre(adj.nombre or ""), "nombre_archivo")
            d.completar(leido, "pdf_texto")
            return d
        return lector

    def leer_con(texto, estudio=None, personal=None, telefono=None, adjuntos=(), lector=None):
        r = interpretar(InterpretarIn(texto=texto, fecha_mensaje="2026-09-25T12:00:00Z",
                                      telefono=telefono or titular.telefono, adjuntos=list(adjuntos)),
                        libros={"estudio": estudio or libro(), "personal": personal}, lector=lector)
        return r, r.fichas[0]

    transferencia_eco = dict(id_mov="M-000001", fecha="2026-08-27", tipo="EGRESO", importe=4032391.7,
                             obra="Lennon", contratista="Eco Aislación SRL", cargado_por="Gabriel Fachado",
                             ref_comprobante="op:LR8S9fk909")
    cheque_510 = Adjunto(url="https://drive.google.com/file/d/CHEQUE510xxxxxxxxxxxxxxxx/view", mime="application/pdf",
                         nombre="Cheque510_ECO AISLACION SRL_30715065157.pdf")

    print("\nTanda 3 · el mismo hecho cargado dos veces (§5.16)")
    r, f = leer_con("Ecoaislaciones/Lennon", estudio=libro(transferencia_eco), adjuntos=[cheque_510],
                    lector=lector_con(importe=4032391.7, fecha="2026-08-27"))
    dup = f.posible_duplicado
    check("cheque 510 vs transferencia a Eco Aislación: probable, pregunta y NO se fusiona",
          dup and dup.fuerza == "probable" and dup.id_mov == "M-000001" and f.campos["importe"] == 4032391.7
          and any(p.campo == "duplicado" and p.motivo == "posible_duplicado" for p in r.preguntas),
          (dup, [p.campo for p in r.preguntas]))
    check("la ficha nueva guarda su propia referencia (el cheque), distinta de la del libro",
          "cheque:510" in (f.campos["ref_comprobante"] or ""), f.campos["ref_comprobante"])

    austral_1 = dict(id_mov="M-000010", fecha="2026-09-04", tipo="EGRESO", importe=150000, obra="Austral",
                     cargado_por="Gabriel Fachado")
    r, f = leer_con("AUSTRAL/IVA $150.000 04/09/26", estudio=libro(austral_1))
    check("el segundo AUSTRAL/IVA del 4/9: probable, pregunta",
          f.posible_duplicado and f.posible_duplicado.fuerza == "probable", f.posible_duplicado)
    check("el texto dice quién lo cargó y cuándo",
          any("Ya cargaste un pago igual el 4/9" in p.texto for p in r.preguntas), [p.texto for p in r.preguntas])

    de_petrus = dict(transferencia_eco, cargado_por="Petrus", ref_comprobante="sha256:abc123")
    r, f = leer_con("Ecoaislaciones/Lennon", estudio=libro(de_petrus),
                    adjuntos=[Adjunto(url="https://drive.google.com/file/d/OTROxxxxxxxxxxxxxxxxxxxxx/view", sha256="abc123")],
                    lector=lector_con(importe=999, fecha="2026-09-20"))
    check("mismo archivo (sha256), aunque cambie todo lo demás: fuerte",
          f.posible_duplicado and f.posible_duplicado.fuerza == "fuerte", f.posible_duplicado)
    check("«Petrus ya cargó un pago igual el 27/8»",
          any(p.texto.startswith("Petrus ya cargó un pago igual el 27/8") for p in r.preguntas), [p.texto for p in r.preguntas])

    r, f = leer_con("AUSTRAL/IVA $999.999 04/09/26", estudio=libro(austral_1))
    check("otro importe: no es duplicado", f.posible_duplicado is None, f.posible_duplicado)

    sin_personal = Usuario("5490000000001", "Reemplazo de prueba", "colaborador", True, ve_personal=False)
    m.usuarios.append(sin_personal)
    try:
        personal = libro(dict(austral_1, id_mov="P-000001"))
        r, f = leer_con("AUSTRAL/IVA $150.000 04/09/26", personal=personal, telefono=sin_personal.telefono)
        check("quien no ve lo personal no recibe duplicados del libro personal", f.posible_duplicado is None, f.posible_duplicado)
        r, f = leer_con("AUSTRAL/IVA $150.000 04/09/26", personal=personal)
        check("quien lo ve, sí", f.posible_duplicado and f.posible_duplicado.libro == "personal", f.posible_duplicado)
    finally:
        m.usuarios.remove(sin_personal)

    print("\nTanda 3 · período de prueba (§5.12)")
    felipe = Adjunto(url="https://drive.google.com/file/d/FELIPExxxxxxxxxxxxxxxxxxx/view", mime="application/pdf")
    claro = lector_con(importe=300000, fecha="2026-09-02", cuit="20-40613900-0")
    r, f = leer_con("Felipe J/Lennon", adjuntos=[felipe], lector=claro)
    check("auto_confirmar = no (los dos usuarios hoy): siempre requiere confirmación",
          f.requiere_confirmacion and r.requiere_confirmacion)
    auto = Usuario("5490000000002", "Usuario con alta", "colaborador", True, ve_personal=True, auto_confirmar=True)
    m.usuarios.append(auto)
    try:
        r, f = leer_con("Felipe J/Lennon", adjuntos=[felipe], lector=claro, telefono=auto.telefono)
        check("auto_confirmar = sí y todo claro: no requiere confirmación",
              not f.requiere_confirmacion and not r.requiere_confirmacion,
              (f.origen_campo.get("importe"), [p.campo for p in r.preguntas], f.conflictos))
        r, f = leer_con("Felipe J/Lennon", adjuntos=[felipe], lector=claro, telefono=auto.telefono,
                        estudio=libro(dict(id_mov="M-000003", fecha="2026-09-02", tipo="EGRESO", importe=300000,
                                           obra="Lennon", contratista="Felipe Andrés Scherer", cargado_por="Petrus")))
        check("… pero con posible duplicado, sí requiere", f.requiere_confirmacion, f.posible_duplicado)
        r, f = leer_con("Barba/Lennon", telefono=auto.telefono)
        check("… y sin comprobante, también", f.requiere_confirmacion)
    finally:
        m.usuarios.remove(auto)

    # ── Tanda 5 · certificados ────────────────────────────────────────────────
    from app import certificados
    from tests.dobles import ENCABEZADO_CERTIFICADOS

    print("\nTanda 5 · el certificado por texto: documento, no gasto (§5.11)")
    with con_etapas(("Moreno", "1")):
        r, f, c = leer("Certificado 5 Moreno1 $3.200.000")
        check("Certificado 5 Moreno1 $3.200.000 → CERTIFICADO, Moreno, etapa 1, número 5, $3.200.000",
              (c["tipo"], c["obra"], c["etapa"], c["numero"], c["saldo_a_cobrar"]) == ("CERTIFICADO", "Moreno", "1", "5", 3200000), c)
        check("… con fuente TEXTO, la fecha del mensaje y sin preguntas",
              c["fuente"] == "TEXTO" and c["fecha"] == "2026-09-25" and not r.preguntas, (c, r.preguntas))
        check("… y sin columnas de gasto: no tiene cuenta, contratista ni rubro",
              not {"cuenta", "contratista", "rubro_1", "importe"} & set(c), sorted(c))
    with con_etapas(("Lennon", "1")):
        r, f, c = leer("cert 2 etapa 1 Lennon 1.500.000 del 20/9")
        check("cert 2 etapa 1 Lennon 1.500.000 del 20/9 → Lennon, etapa 1, número 2, fecha 2026-09-20",
              (c["tipo"], c["obra"], c["etapa"], c["numero"], c["saldo_a_cobrar"], c["fecha"])
              == ("CERTIFICADO", "Lennon", "1", "2", 1500000, "2026-09-20"), c)
    r, f, c = leer("Ingreso Moreno/cert. 4/efectivo $2.600.000")
    check("«Ingreso Moreno/cert. 4» sigue siendo el cobro, no un certificado",
          c["tipo"] == "INGRESO" and c["cuenta"] == "Caja obra Moreno" and f.extras.get("certificado") == "4", c)
    r, f, c = leer("Cert. 4 extras")
    check("«Cert. 4 extras» suelto: CERTIFICADO número «4 extras», pregunta la obra",
          c["tipo"] == "CERTIFICADO" and c["numero"] == "4 extras" and campos_de(r, "obra"), (c, r.preguntas))
    previo = interpretar(InterpretarIn(texto="Ingreso Moreno/cert 4 $566.596", fecha_mensaje="2026-09-25T12:00:00Z")).fichas[0]
    r = interpretar(InterpretarIn(texto="Cert. 4 extras", fecha_mensaje="2026-09-25T12:00:00Z",
                                  contexto_previo=previo.model_dump()))
    c = r.fichas[0].campos
    check("… pero como corrección de un cobro (corpus fila 77) sigue siendo el cobro: certificado 4 de la etapa "
          "extras (§5.11 v1.7)",
          c["tipo"] == "INGRESO" and c["obra"] == "Moreno" and r.fichas[0].extras.get("certificado") == "4"
          and c["etapa"] == "extras", (c, r.fichas[0].extras.get("certificado")))
    r, f, c = leer("Certificado 3 Austral $100.000")
    check("«Austral» en un certificado nunca es la obra de indirectos: pregunta la obra",
          not c["obra"] and campos_de(r, "obra"), (c["obra"], f.extras.get("advertencias")))
    r, f, c = leer("Certificado Moreno $500.000")
    check("sin número: lo pregunta", c["obra"] == "Moreno" and campos_de(r, "numero"), [p.campo for p in r.preguntas])

    print("\nTanda 5 · el PDF de ejemplo (tests/fixtures/cert_loguercio_etapa3.pdf)")
    pdf = (RAIZ / "fixtures" / "cert_loguercio_etapa3.pdf").read_bytes()
    adj_cert = Adjunto(url="https://drive.google.com/file/d/CERTLOGUERCIOxxxxxxxxxxxx/view", mime="application/pdf",
                       nombre="cert_loguercio_etapa3.pdf")

    def lector_pdf(adj):
        d = comprobante.DatosComprobante(url=adj.url, nombre_archivo=adj.nombre or "", sha256=adj.sha256)
        return comprobante.leer_bytes(pdf, adj.nombre, "application/pdf", d)

    r, f = leer_con("", adjuntos=[adj_cert], lector=lector_pdf)
    c = f.campos
    check("sin texto → ficha CERTIFICADO con fuente PDF", c["tipo"] == "CERTIFICADO" and c["fuente"] == "PDF", c)
    check("saldo_a_cobrar 3.402.032,64 (el punto 7, anclado en el rótulo)", c["saldo_a_cobrar"] == 3402032.64, c["saldo_a_cobrar"])
    check("número 1 y fecha 2024-02-19 (día y mes sin cero)", c["numero"] == "1" and c["fecha"] == "2024-02-19", c)
    check("la obra pregunta: Lo Guercio no es comitente de ninguna obra",
          not c["obra"] and any(p.campo == "obra" and "Lo Guercio" in p.texto for p in r.preguntas), [p.texto for p in r.preguntas])
    check("… y no toma «Austral» (la constructora) ni «tres cerros» (la ubicación) como obra",
          c["obra"] not in ("Austral", "Tres Cerros"), c["obra"])
    check("la etapa pregunta: el cuerpo dice 2 y el archivo 3, no elige",
          not c["etapa"] and any(k.campo == "etapa" for k in f.conflictos)
          and any(p.campo == "etapa" and set(p.opciones) == {"2", "3"} for p in r.preguntas), (f.conflictos, r.preguntas))
    ctrl = f.extras["certificado_pdf"]["control"]
    check("control 5 + 6 = 7: pasa por $0,01 de redondeo, sin advertencia",
          ctrl["diferencia"] <= 1 and not any("suma" in a for a in f.extras.get("advertencias", [])), ctrl)
    check("el punto 6 sin separador de miles (348143,38) se lee bien", ctrl["incremento"] == 348143.38, ctrl)
    check("ningún otro monto del documento va a la ficha",
          set(c) == set(("tipo", "obra", "etapa", "numero", "fecha", "saldo_a_cobrar", "fuente", "comprobante_url")), sorted(c))
    check("el certificado no se toma como comprobante de pago: sin importe ni LLM",
          f.extras["comprobante"].get("importe") is None and not r.diagnostico["uso_llm"], f.extras["comprobante"])

    r, f = leer_con("Moreno etapa 2", adjuntos=[adj_cert], lector=lector_pdf)
    check("si el texto dice obra y etapa, manda el texto: Moreno etapa 2, y como es futura pregunta si la activa",
          (f.campos["obra"], f.campos["etapa"]) == ("Moreno", "2") and campos_de(r, "activar_etapa"),
          (f.campos, [p.campo for p in r.preguntas]))
    with con_etapas(("Moreno", "2"), ("Moreno", "3")):
        r, f = leer_con("Moreno2", adjuntos=[adj_cert], lector=lector_pdf)
        check("… con etapas cargadas: Moreno etapa 2, sin conflicto de etapa",
              (f.campos["obra"], f.campos["etapa"]) == ("Moreno", "2") and not f.conflictos, (f.campos, f.conflictos))
    r, f = leer_con("Certificado 7 Moreno", adjuntos=[adj_cert], lector=lector_pdf)
    check("número del texto contra número del PDF: conflicto, pregunta",
          any(k.campo == "numero" for k in f.conflictos) and not f.campos["numero"], f.conflictos)

    texto_mal = "Sr. Juan\nOBRA: Casa\n5 Sub. Total de certificación de obra (2-3-4): 1.000,00\n" \
                "6 Incremento CAC 10% 100,00\n7 Saldo a cancelar en la presente certificación (5+6): 1.200,00\n" \
                "CERTIFICADO AUSTRAL Nº: 3 FECHA: 1/3/2025"
    d = certificados.parsear(texto_mal)
    check("control 5 + 6 ≠ 7 por más de $1 → advertencia", any("suma" in a for a in d.advertencias), d.advertencias)

    print("\nTanda 5 · el mismo certificado cargado dos veces")
    estudio = libro()
    estudio.certificados.append([dict(obra="Moreno", numero="5", fecha="2026-09-20", saldo_a_cobrar=3200000,
                                      cargado_por="Petrus").get(k, "") for k in ENCABEZADO_CERTIFICADOS])
    r, f = leer_con("Certificado 5 Moreno $3.200.000", estudio=estudio)
    check("misma obra, etapa y número → posible_duplicado fuerte y pregunta, sin descartar",
          f.posible_duplicado and f.posible_duplicado.libro == "certificados"
          and any(p.motivo == "posible_duplicado" and "Petrus" in p.texto for p in r.preguntas), (f.posible_duplicado, r.preguntas))
    r, f = leer_con("Certificado 5 extras Moreno $3.200.000", estudio=estudio)
    check("«5 extras» es otra serie: no es el mismo", f.posible_duplicado is None, f.posible_duplicado)

    # ── Tanda 6.2 · traspasos ─────────────────────────────────────────────────
    print("\nTanda 6.2 · traspasos: origen y destino (§5.18)")
    for texto, esperado in [
        ("saqué efectivo $50.000", ("Banco", "Efectivo")),
        ("Extracción 100.000", ("Banco", "Efectivo")),
        ("retiro de efectivo 30.000", ("Banco", "Efectivo")),
        ("repuse la caja de LennonC con efectivo 80.000", ("Efectivo", "Caja obra Lennon")),
        ("pasé de la caja de obra Moreno al banco 1.000.000", ("Caja obra Moreno", "Banco")),
    ]:
        r, f, c = leer(texto)
        check(f"«{texto}» → {esperado[0]} → {esperado[1]}",
              c["tipo"] == "TRASPASO" and (c["cuenta_origen"], c["cuenta_destino"]) == esperado and not r.preguntas,
              (c.get("cuenta_origen"), c.get("cuenta_destino"), [p.campo for p in r.preguntas]))
    r, f, c = leer("repuse la caja de LennonC $80.000")
    check("«repuse la caja de LennonC»: destino la caja (la C es la caja, §5.8), pregunta de dónde sale",
          c["cuenta_destino"] == "Caja obra Lennon" and c["obra"] == "Lennon" and campos_de(r, "cuenta_origen")
          and not campos_de(r, "obra", "contratista", "rubro"), (c, [p.campo for p in r.preguntas]))
    r, f, c = leer("pasé a la caja 20.000")
    check("«pasé a la caja»: «la caja» sola no se adivina, pregunta las dos cuentas",
          set(campos_de(r, "cuenta_origen", "cuenta_destino")) == {"cuenta_origen", "cuenta_destino"}, [p.campo for p in r.preguntas])
    r, f, c = leer("traspaso Banco/Efectivo $5.000")
    check("«traspaso Banco/Efectivo»: nombra las dos sin dirección, pregunta de cuál sale con esas dos",
          any(p.campo == "cuenta_origen" and set(p.opciones) == {"Banco", "Efectivo"} for p in r.preguntas), r.preguntas)
    r, f, c = leer("Barba/LennonC")
    check("un pago con la caja chica sigue siendo un EGRESO, no un traspaso", c["tipo"] == "EGRESO", c["tipo"])

    # ── Tanda 6.4 · intención, respuestas, texto compartido ───────────────────
    from app.models import Respuesta

    def responder(r_previa, *pares, ficha=0, **kw):
        previa = r_previa.fichas[ficha].model_dump()
        return interpretar(InterpretarIn(fecha_mensaje="2026-09-25T12:00:00Z", telefono=titular.telefono, contexto_previo=previa,
                                         respuestas=[Respuesta(ficha=ficha, campo=cp, valor=v) for cp, v in pares]), **kw)

    print("\nTanda 6.4 · intencion: movimiento, consulta u otro (§5.12)")
    for texto, esperada in [
        ("¿Cuánto le pagué a Felipe J?", "consulta"),
        ("¿Cuántos pagos se le hicieron a Marcelo por la obra Moreno?", "consulta"),
        ("¿El comitente pagó todas las certificaciones?", "consulta"),
        ("después te paso el ticket", "otro"),
        ("gracias", "otro"),
        ("Pago Moreno", "movimiento"),
        ("Luis", "movimiento"),               # una palabra suelta puede ser un contratista nuevo: ante la duda
        ("Felipe J/Lennon", "movimiento"),
    ]:
        r = interpretar(InterpretarIn(texto=texto, fecha_mensaje="2026-09-25T12:00:00Z"))
        check(f"«{texto}» → {esperada}", r.intencion == esperada and (esperada == "movimiento" or (not r.fichas and not r.preguntas)),
              (r.intencion, len(r.fichas), [p.campo for p in r.preguntas]))
    foto = Adjunto(url="https://drive.google.com/file/d/FOTOOBRAxxxxxxxxxxxxxxxxxx/view", mime="image/jpeg", nombre="IMG_2031.jpg")
    r = interpretar(InterpretarIn(texto="", adjuntos=[foto]), lector=lector_con())
    check("una foto sin texto y sin nada de un comprobante (una foto de obra) → otro", r.intencion == "otro" and not r.fichas, r.intencion)

    def no_leido(adj):
        d = comprobante.DatosComprobante(url=adj.url, nombre_archivo=adj.nombre or "")
        d.error = "adjunto_no_leido"
        return d
    r = interpretar(InterpretarIn(texto="", adjuntos=[foto]), lector=no_leido)
    check("… pero si no se pudo leer, no se sabe: movimiento", r.intencion == "movimiento" and r.fichas, r.intencion)

    print("\nTanda 6.4 · comprobante solo, sin texto")
    transf = Adjunto(url="https://drive.google.com/file/d/TRANSFSOLAxxxxxxxxxxxxxxxxx/view", mime="application/pdf",
                     nombre="comprobante.pdf")
    r, f = leer_con("", adjuntos=[transf], lector=lector_con(importe=300000, fecha="2026-09-02", cuit="20-40613900-0"))
    check("importe, fecha y contratista (por CUIT) del comprobante; pregunta la obra",
          r.intencion == "movimiento" and (f.campos["importe"], f.campos["fecha"], f.campos["contratista"])
          == (300000, "2026-09-02", "Felipe Andrés Scherer")
          and f.origen_campo["importe"] == "comprobante" and campos_de(r, "obra"), (f.campos, [p.campo for p in r.preguntas]))

    print("\nTanda 6.4 · respuestas: el valor se aplica y la cascada vuelve a correr")
    r0 = interpretar(InterpretarIn(texto="Marce/Moreno", fecha_mensaje="2026-09-25T12:00:00Z"))
    r1 = responder(r0, ("contratista", "Marcelo Maragaño"))
    c1 = r1.fichas[0].campos
    check("«Marce/Moreno» + contratista = Marcelo Maragaño → sin preguntar el apodo, rubro inferido, obra",
          c1["contratista"] == "Marcelo Maragaño" and c1["tipo_gasto"] == "obra" and c1["rubro_2"]
          and not campos_de(r1, "contratista"), (c1, [p.campo for p in r1.preguntas]))
    r0 = interpretar(InterpretarIn(texto="Felipe J", fecha_mensaje="2026-09-25T12:00:00Z"))
    r1 = responder(r0, ("obra", "Lennon"))
    check("sin obra + obra = Lennon → tipo_gasto obra, comitente del maestro, sin preguntas",
          (r1.fichas[0].campos["obra"], r1.fichas[0].campos["tipo_gasto"], r1.fichas[0].campos["comitente"])
          == ("Lennon", "obra", "Lucas Mariano Lennon") and not campos_de(r1, "obra"), r1.fichas[0].campos)
    r2 = responder(r1, ("obra", "Sur"))
    check("cambiar la obra a un inmueble personal (Sur) cambia tipo_gasto a personal: corre la cascada",
          r2.fichas[0].campos["tipo_gasto"] == "personal", (r2.fichas[0].campos["tipo_gasto"], r2.fichas[0].regla))
    r3 = responder(r0, ("obra", "lenon"))
    check("texto libre en vez de una opción: se resuelve con el diccionario («lenon» → Lennon)",
          r3.fichas[0].campos["obra"] == "Lennon", r3.fichas[0].campos["obra"])
    # v1.10: Sofía Cervera ya no es dual (§7); el dual que queda es Juan Manuel.
    r0 = interpretar(InterpretarIn(texto="Austral/Juanma", fecha_mensaje="2026-09-25T12:00:00Z"))
    check("dual con obra: pregunta clasificación", campos_de(r0, "clasificacion"), [p.campo for p in r0.preguntas])
    rp, ro = responder(r0, ("clasificacion", "Personal")), responder(r0, ("clasificacion", "Obra"))
    check("… «Personal» → personal; «Obra» → el tipo de Austral (estructura)",
          rp.fichas[0].campos["tipo_gasto"] == "personal" and ro.fichas[0].campos["tipo_gasto"] == "estructura"
          and not campos_de(ro, "clasificacion"), (rp.fichas[0].campos["tipo_gasto"], ro.fichas[0].campos["tipo_gasto"]))
    ro2 = responder(ro, ("importe", "$120.000"))
    check("… y la respuesta queda para la ronda siguiente (no vuelve a preguntar clasificación)",
          not campos_de(ro2, "clasificacion") and ro2.fichas[0].campos["importe"] == 120000, [p.campo for p in ro2.preguntas])
    r0, f0 = leer_con("Ecoaislaciones/Lennon $999", adjuntos=[cheque_510], lector=lector_con(importe=4032391.7, fecha="2026-08-27"))
    r1 = responder(r0, ("importe", "$4.032.391,70"))
    f1 = r1.fichas[0]
    check("conflicto de importe + respuesta → se usa, y la fecha sigue siendo «del comprobante»",
          f1.campos["importe"] == 4032391.7 and not campos_de(r1, "importe") and f1.origen_campo.get("fecha") == "comprobante",
          (f1.campos["importe"], f1.origen_campo))
    estudio = libro(transferencia_eco)
    r0, f0 = leer_con("Ecoaislaciones/Lennon", estudio=estudio, adjuntos=[cheque_510],
                      lector=lector_con(importe=4032391.7, fecha="2026-08-27"))
    r1 = responder(r0, ("duplicado", "Es otro"), libros={"estudio": estudio, "personal": None})
    check("duplicado + «Es otro» → no vuelve a preguntar", campos_de(r0, "duplicado") and not campos_de(r1, "duplicado"),
          [p.campo for p in r1.preguntas])
    r0 = interpretar(InterpretarIn(texto="traspaso Banco/Efectivo $5.000", fecha_mensaje="2026-09-25T12:00:00Z"))
    r1 = responder(r0, ("cuenta_origen", "Efectivo"))
    check("traspaso con dos cuentas sin dirección + origen = Efectivo → destino Banco",
          (r1.fichas[0].campos["cuenta_origen"], r1.fichas[0].campos["cuenta_destino"]) == ("Efectivo", "Banco")
          and not r1.preguntas, (r1.fichas[0].campos, r1.preguntas))
    with con_etapas(("Lennon", "1"), ("Lennon", "2")):
        r0 = interpretar(InterpretarIn(texto="Barba/Lennon", fecha_mensaje="2026-09-25T12:00:00Z"))
        r1 = responder(r0, ("etapa", "2"))
        check("etapa: pregunta y respuesta", campos_de(r0, "etapa") and r1.fichas[0].campos["etapa"] == "2"
              and not campos_de(r1, "etapa"), r1.fichas[0].campos["etapa"])

    print("\nTanda 6.4 · texto_compartido: N comprobantes, un texto")
    r, f = leer_con("Felipe J/Lennon $500.000", adjuntos=[transf], lector=lector_con(importe=300000, fecha="2026-09-02"))
    check("con N = 1, importe del texto contra el del comprobante es conflicto", any(k.campo == "importe" for k in f.conflictos))
    r = interpretar(InterpretarIn(texto="Felipe J/Lennon $500.000", fecha_mensaje="2026-09-25T12:00:00Z", adjuntos=[transf],
                                  texto_compartido=2), lector=lector_con(importe=300000, fecha="2026-09-02"))
    f = r.fichas[0]
    check("con N = 2, importe y fecha del comprobante, sin conflicto; obra y contratista del texto",
          (f.campos["importe"], f.campos["fecha"], f.campos["obra"], f.campos["contratista"])
          == (300000, "2026-09-02", "Lennon", "Felipe Andrés Scherer") and not f.conflictos, (f.campos, f.conflictos))
    r = interpretar(InterpretarIn(texto="Felipe J/Lennon $500.000", fecha_mensaje="2026-09-25T12:00:00Z", adjuntos=[transf],
                                  texto_compartido=2), lector=lector_con(fecha="2026-09-02"))
    check("… y si ese comprobante no trae importe, pregunta (no usa el del texto)",
          r.fichas[0].campos["importe"] is None and campos_de(r, "importe"), (r.fichas[0].campos["importe"], r.preguntas))

    # ── Tanda 6.5 · contratistas inactivos ────────────────────────────────────
    from app import resolver as res_mod
    from app.interpretar import _validar

    print("\nTanda 6.5 · contratistas inactivos (§5.6)")
    r, f, c = leer("Mercado Libre/Moreno")
    check("nombre exacto de un inactivo: se reconoce y pregunta «¿lo reactivo?»",
          c["contratista"] == "Mercado Libre" and any(p.motivo == "inactivo" and p.opciones == ["Reactivar", "Es otro"]
                                                      for p in r.preguntas), (c["contratista"], r.preguntas))
    for texto in ("Mercado/Moreno", "Mercadolibre/Moreno"):
        r, f, c = leer(texto)
        check(f"«{texto}»: por palabra única o por parecido, un inactivo no se propone", c["contratista"] != "Mercado Libre",
              c["contratista"])
    check("el LLM tampoco puede devolverlo", _validar("contratista", "Mercado Libre", m) is None)
    check("ni aparece como opción de una pregunta", "Mercado Libre" not in res_mod.candidatos("mercado", m, "contratista", 20))
    check("con el flag de históricos, sí se reconoce por parecido («mercadolibre»)",
          any(x.valor == "Mercado Libre" for x in res_mod.resolver_token("mercadolibre", m, incluir_inactivos=True))
          and not res_mod.resolver_token("mercadolibre", m))
    r0 = interpretar(InterpretarIn(texto="Mercado Libre/Moreno", fecha_mensaje="2026-09-25T12:00:00Z"))
    r1 = responder(r0, ("inactivo", "Reactivar"))
    check("«Reactivar» → extras.reactivar, sin volver a preguntar",
          r1.fichas[0].extras.get("reactivar") is True and not any(p.motivo == "inactivo" for p in r1.preguntas), r1.preguntas)
    r2 = responder(r0, ("inactivo", "Es otro"))
    check("«Es otro» → se descarta y pregunta a quién se le pagó",
          r2.fichas[0].campos["contratista"] is None and campos_de(r2, "contratista")
          and not any(p.motivo == "inactivo" for p in r2.preguntas), (r2.fichas[0].campos["contratista"], r2.preguntas))

    # ── Tanda 6.7 · el LLM sabe quién escribe ─────────────────────────────────
    from app import llm

    print("\nTanda 6.7 · el prompt nombra a quien escribe (§5.13)")
    petrus = next((u for u in m.usuarios if u.rol != "titular" and u.activo), None)
    capturado: dict = {}

    def llamar_falso(system, content, schema, tipo=None, modelo=None, max_tokens=4000):
        capturado["system"], capturado["content"] = system[0]["text"], content
        return {"tokens": [], "rubro_sugerido": None}, {}

    disponible_real, llamar_real = llm.disponible, llm._llamar
    llm.disponible, llm._llamar = (lambda: True), llamar_falso
    try:
        interpretar(InterpretarIn(texto="Pepito Gomez/Lennon", telefono=petrus.telefono, fecha_mensaje="2026-09-25T12:00:00Z"))
    finally:
        llm.disponible, llm._llamar = disponible_real, llamar_real
    check(f"si escribe {petrus.nombre}, el mensaje al LLM lo nombra (de USUARIOS) y dice que «pagué» es el estudio",
          f"Escribe: {petrus.nombre}." in capturado.get("content", "") and "pagó el estudio" in capturado["content"],
          capturado.get("content"))
    check(f"«Retiro» sigue siendo lo personal del titular ({titular.nombre})",
          f"lo personal de {titular.nombre}" in capturado["content"], capturado["content"])
    check("el system (cacheado, igual para todos) ya no dice «el arquitecto»", "arquitecto" not in capturado["system"].split("OBRAS")[0])

    # ── Fix del arranque (30/09) · 1.1 a 1.3: la cuenta ───────────────────────
    print("\nFix del arranque · 1.1 de qué cuenta salió (§5.7 v1.7)")
    transf_gonzalo = Adjunto(url="https://drive.google.com/file/d/TRANSFGONZALOxxxxxxxxxxxxx/view", mime="application/pdf",
                             nombre="comprobante.pdf")
    r, f = leer_con("Maragaño/Gonzalo", adjuntos=[transf_gonzalo],
                    lector=lector_con(importe=30000, fecha="2026-09-29", medio_pago="Transferencia"))
    check("comprobante de transferencia + «Maragaño/Gonzalo» → cuenta Banco, del comprobante, sin faltantes",
          (f.campos["cuenta"], f.origen_campo.get("cuenta"), f.campos["medio_pago"]) == ("Banco", "comprobante", "Transferencia")
          and not f.faltantes and not r.preguntas, (f.campos["cuenta"], f.origen_campo.get("cuenta"), f.faltantes, r.preguntas))
    r, f, c = leer("Metro Gas/Grigera Galpón 11.750")
    check("«Metro Gas/Grigera Galpón 11.750», sin comprobante → Banco / transferencia «supuesto», sin preguntar",
          (c["cuenta"], f.origen_campo.get("cuenta"), c["medio_pago"], f.origen_campo.get("medio_pago"))
          == ("Banco", "supuesto", "Transferencia", "supuesto")
          and not f.faltantes and not r.preguntas and "Cuenta asumida: Banco" in f.extras.get("advertencias", []),
          (c["cuenta"], f.origen_campo, f.faltantes, r.preguntas))
    r, f, c = leer("Barba/Hua Huan/efectivo $20.000")
    check("«/efectivo» en el texto manda: Efectivo, no el supuesto",
          c["cuenta"] == "Efectivo" and f.origen_campo.get("cuenta") != "supuesto", (c["cuenta"], f.origen_campo.get("cuenta")))
    for medio, esperada in (("Cheque", "Chequera"), ("Mercado Pago", "Mercado Pago"), ("Débito automático", "Banco")):
        r, f = leer_con("Barba/Hua Huan", adjuntos=[transf_gonzalo],
                        lector=lector_con(importe=5000, fecha="2026-09-29", medio_pago=medio))
        check(f"comprobante de {medio} → {esperada}", (f.campos["cuenta"], f.origen_campo.get("cuenta")) == (esperada, "comprobante"),
              (f.campos["cuenta"], f.origen_campo.get("cuenta")))
    r, f = leer_con("Barba/Hua Huan", adjuntos=[transf_gonzalo],
                    lector=lector_con(importe=500, fecha="2026-09-29", medio_pago="Transferencia", moneda="USD"))
    check("transferencia en dólares → Banco USD", f.campos["cuenta"] == "Banco USD", f.campos["cuenta"])
    r, f = leer_con("Felipe J/Lennon", adjuntos=[transf_gonzalo],
                    lector=lector_con(importe=300000, fecha="2026-09-02", medio_pago="Transferencia", cuit_originante="20-13851988-1"))
    check("Lennon, comprobante pagado por el comitente (su CUIT es el originante) → «Pagado por el comitente»",
          (f.campos["cuenta"], f.origen_campo.get("cuenta")) == ("Pagado por el comitente", "comprobante"), f.campos["cuenta"])
    r, f, c = leer("Felipe J/Lennon $300.000")
    check("Lennon sin comprobante → «Pagado por el comitente» por la obra (OBRAS.cuenta_habitual), no el supuesto",
          (c["cuenta"], f.origen_campo.get("cuenta")) == ("Pagado por el comitente", "maestro") and not f.faltantes,
          (c["cuenta"], f.origen_campo.get("cuenta"), f.faltantes))
    r, f, c = leer("Barba/LennonC $10.000")
    check("la C de la caja sigue mandando", c["cuenta"] == "Caja obra Lennon", c["cuenta"])
    r, f, c = leer("Deposito Marcelo Maragaño/Moreno $300.000")
    check("un depósito no se toca: «Pagado por el comitente»", c["cuenta"] == "Pagado por el comitente", c["cuenta"])

    # ── Fix del arranque · 2 etapas (§5.15 v1.7) ──────────────────────────────
    print("\nFix del arranque · 2 etapas: Lennon 1 en curso; Moreno 1 y extras en curso")
    r, f, c = leer("Barba/Lennon $10.000")
    check("Lennon sin etapa → etapa 1 (la única en curso), origen maestro, sin preguntar",
          c["etapa"] == "1" and f.origen_campo.get("etapa") == "maestro" and not campos_de(r, "etapa"), (c["etapa"], r.preguntas))
    r, f, c = leer("Marcelo Maragaño/Moreno $10.000")
    etapa_p = [p for p in r.preguntas if p.campo == "etapa"]
    check("Moreno sin etapa → pregunta «¿Etapa 1 o extras?» con las dos en curso",
          not c["etapa"] and etapa_p and etapa_p[0].opciones == ["1", "extras"], [(p.campo, p.opciones) for p in r.preguntas])
    for texto in ("Marcelo Maragaño/Moreno extras $1", "Marcelo Maragaño/Morenoextras $1", "Marcelo Maragaño/Moreno ext $1",
                  "Marcelo Maragaño/Moreno/extras $1"):
        r, f, c = leer(texto)
        check(f"«{texto.split('$')[0].strip()}» → etapa extras", c["etapa"] == "extras" and not campos_de(r, "etapa"), c["etapa"])
    for texto in ("Marcelo Maragaño/MorenoC extras $1", "Marcelo Maragaño/Moreno extras C $1"):
        r, f, c = leer(texto)
        check(f"«{texto.split('$')[0].strip()}» → etapa extras y la caja de Moreno",
              (c["etapa"], c["cuenta"]) == ("extras", "Caja obra Moreno"), (c["etapa"], c["cuenta"]))
    r, f, c = leer("Barba/Lennon2 $10.000")
    activar = [p for p in r.preguntas if p.campo == "activar_etapa"]
    check("«Lennon2» (futura) → pregunta «La etapa 2 de Lennon figura como futura, ¿la paso a en curso?»",
          c["etapa"] == "2" and activar and "futura" in activar[0].texto and activar[0].opciones == ["Sí", "No"],
          [(p.campo, p.texto) for p in r.preguntas])
    r_si = responder(r, ("activar_etapa", "Sí"))
    check("… «Sí» → extras.activar_etapa = 2, sin más preguntas de etapa",
          r_si.fichas[0].extras.get("activar_etapa") == "2" and r_si.fichas[0].campos["etapa"] == "2"
          and not campos_de(r_si, "etapa", "activar_etapa"), (r_si.fichas[0].extras, r_si.preguntas))
    r_no = responder(r, ("activar_etapa", "No"))
    check("… «No» → vuelve a la etapa en curso (1)", r_no.fichas[0].campos["etapa"] == "1", r_no.fichas[0].campos["etapa"])
    r, f, c = leer("Ingreso Moreno/cert 4 extras $500.000")
    check("«cert 4 extras» → certificado 4 de la etapa extras (§5.11 v1.7)",
          (f.extras.get("certificado"), c["etapa"]) == ("4", "extras"), (f.extras.get("certificado"), c["etapa"]))
    r, f, c = leer("Ingreso Moreno/cert 4 $500.000")
    check("«cert 4» en Moreno → pregunta la etapa (dos en curso)", campos_de(r, "etapa") and not c["etapa"], r.preguntas)
    r, f, c = leer("Certificado 5 Moreno extras $3.200.000")
    check("certificado por texto: «Certificado 5 Moreno extras» → etapa extras, número 5",
          (c["tipo"], c["numero"], c["etapa"]) == ("CERTIFICADO", "5", "extras"), c)

    # ── Fix del arranque · 3 dólares (§5.7 v1.7) ──────────────────────────────
    print("\nFix del arranque · 3 dólares: siempre se pregunta el tipo de cambio")
    r0 = interpretar(InterpretarIn(texto="Barba/Hua Huan u$s 500", fecha_mensaje="2026-09-29T15:00:00Z"))
    tc_p = [p for p in r0.preguntas if p.campo == "tipo_cambio"]
    check("egreso en dólares → pregunta «¿A qué tipo de cambio?», texto libre (sin botones), cuenta Banco USD",
          tc_p and not tc_p[0].opciones and r0.fichas[0].campos["cuenta"] == "Banco USD", (r0.preguntas, r0.fichas[0].campos["cuenta"]))
    for valor, esperado in (("1.450", 1450.0), ("1450", 1450.0), ("1450,50", 1450.5)):
        r1 = responder(r0, ("tipo_cambio", valor))
        c1 = r1.fichas[0].campos
        check(f"… «{valor}» → tc {esperado}, importe_ars = 500 × tc", (c1["tc"], c1["importe_ars"]) == (esperado, round(500 * esperado, 2))
              and not campos_de(r1, "tipo_cambio"), (c1["tc"], c1["importe_ars"]))
    r1 = responder(r0, ("tipo_cambio", "mil cuatrocientos"))
    check("… una respuesta que no es un número no se usa: vuelve a preguntar", campos_de(r1, "tipo_cambio")
          and not r1.fichas[0].campos["tc"], (r1.fichas[0].campos["tc"], r1.diagnostico["advertencias"]))
    r, f, c = leer("pasé 1.000 dólares del banco usd al banco")
    check("traspaso Banco USD → Banco: pregunta el tipo de cambio (antes era un 422)",
          (c["cuenta_origen"], c["cuenta_destino"], c["moneda"]) == ("Banco USD", "Banco", "USD") and campos_de(r, "tipo_cambio"), c)
    r, f, c = leer("pasé $1.450.000 del banco al banco usd")
    check("«banco usd» es el nombre de la cuenta: el importe sigue en pesos", c["moneda"] == "ARS", c["moneda"])

    # ── Fix del arranque · 4 maestro ──────────────────────────────────────────
    print("\nFix del arranque · 4 Gessel y «belleli» (§6 v1.7; obras propias desde el 6/11, §6 v1.14)")
    for texto, obra in (("Edesur/Gessel", "Gessel"), ("Edesur/gessel", "Gessel"), ("Metrogas/Belleli", "Belelli")):
        r, f, c = leer(texto + " $10.000")
        check(f"«{texto}» → {obra}, obra propia desde el 6/11: va al estudio (R4)",
              (c["obra"], c["tipo_gasto"]) == (obra, "obra"), (c["obra"], c["tipo_gasto"], f.regla))

    # ── Conversación (9/10) · D: pocas preguntas (§5.12 v1.8) ─────────────────
    print("\nConversación · D «Lennon/Miguel» + comprobante = cero preguntas (§5.12 v1.8)")
    recibo_miguel = Adjunto(url="https://drive.google.com/file/d/RECIBOMIGUELxxxxxxxxxxxxx/view", mime="image/jpeg",
                            nombre="recibo.jpg")
    leido_miguel = dict(importe=7084000, fecha="2026-10-03", razon_social="Miguel Soto", medio_pago="Efectivo",
                        tipo_comprobante="Recibo")
    con_historia = libro(dict(id_mov="M-000010", fecha="2026-10-07", tipo="EGRESO", importe=3070000, obra="Lennon",
                              contratista="Miguel Soto", rubro_1="Mano de obra", rubro_2="Contratistas",
                              cuenta="Efectivo", tipo_gasto="obra", cargado_por="Gabriel Fachado"))
    r, f = leer_con("Lennon/Miguel", estudio=con_historia, adjuntos=[recibo_miguel], lector=lector_con(**leido_miguel))
    c = f.campos
    check("«Lennon/Miguel» + el recibo → cero preguntas (el criterio de aceptación)", not r.preguntas,
          [(p.campo, p.texto) for p in r.preguntas])
    check("… Miguel Soto, importe y fecha del recibo, rubro el último usado con él (supuesto), traducido a la lista "
          "del 27/10 (Mano de obra › Contratistas → 2.1 Contratista principal)",
          (c["contratista"], c["importe"], c["fecha"], c["rubro_2"], f.origen_campo.get("rubro_2"))
          == ("Miguel Soto", 7084000, "2026-10-03", "Contratista principal", "supuesto"), (c, f.origen_campo))
    r, f = leer_con("Lennon/Miguel", estudio=libro(), adjuntos=[recibo_miguel], lector=lector_con(**leido_miguel))
    rubro_p = [p for p in r.preguntas if p.campo == "rubro"]
    primeros_de_rubros = [x.rubro_2 for x in m.rubros if x.afecta == "obra"][:10]
    check("sin historia ni rubro habitual: solo se pregunta el rubro, con las opciones más usadas (no los primeros 10 de "
          "RUBROS)", rubro_p and [p.campo for p in r.preguntas] == ["rubro"] and "Contratista principal" in rubro_p[0].opciones[:3]
          and rubro_p[0].opciones != primeros_de_rubros, [(p.campo, p.opciones[:5]) for p in r.preguntas])

    r = interpretar(InterpretarIn(texto="INGRRSO/28 de septiembre,  Lennon me paso us$20.000 Para ingresar a caja chica, "
                                        "efectivo", fecha_mensaje="2026-10-05T03:19:00Z"))  # la hora real del mensaje
    f, c = r.fichas[0], r.fichas[0].campos
    check("captura 4: INGRESO (typo), Lennon (del texto libre), USD 20.000, fecha 28/9, caja de Lennon, sin preguntar "
          "a quién se le pagó",
          (c["tipo"], c["obra"], c["moneda"], c["importe"], c["fecha"]) == ("INGRESO", "Lennon", "USD", 20000, "2026-09-28")
          and c["cuenta"] and c["cuenta"].startswith("Caja obra Lennon") and not campos_de(r, "contratista", "obra", "concepto"),
          (c, [p.campo for p in r.preguntas]))
    for texto, tipo in (("ingrso Moreno/cert 4 $1.000", "INGRESO"), ("Egreso Barba/Hua Huan $1.000", "EGRESO"),
                        ("INGRESO Lennon $1.000", "INGRESO")):
        r, f, c = leer(texto)
        check(f"«{texto.split()[0]}» → {tipo}", c["tipo"] == tipo, c["tipo"])
    r, f, c = leer("Ingreso Lennon $100.000")
    concepto = [p for p in r.preguntas if p.campo == "concepto"]
    check("un ingreso en Lennon sin decir qué es: la pregunta incluye «Adelanto para la caja de obra», y nunca a quién se "
          "le pagó", concepto and "Adelanto para la caja de obra" in concepto[0].opciones and not campos_de(r, "contratista"),
          [(p.campo, p.opciones) for p in r.preguntas])
    r1 = responder(r, ("concepto", "Adelanto para la caja de obra"))
    check("… «Adelanto para la caja de obra» → entra a la caja de Lennon",
          (r1.fichas[0].campos["cuenta"] or "").startswith("Caja obra Lennon"), r1.fichas[0].campos["cuenta"])

    transf_sofi = Adjunto(url="https://drive.google.com/file/d/TRANSFSOFIxxxxxxxxxxxxxxx/view", mime="image/jpeg",
                          nombre="t.jpg")
    r, f = leer_con("Retiro/Sofi", adjuntos=[transf_sofi],
                    lector=lector_con(importe=184000, fecha="2026-09-30", medio_pago="Transferencia"))
    c = f.campos
    check("captura 1: «Retiro/Sofi» + comprobante → Sofía Fachado (§7 v1.10), personal, sin obra, rubro Familia "
          "(su habitual), cero preguntas",
          (c["contratista"], c["tipo_gasto"], c["obra"], c["rubro_2"]) == ("Sofía Fachado", "personal", None, "Familia")
          and not r.preguntas, (c, [p.campo for p in r.preguntas]))
    r0 = interpretar(InterpretarIn(texto="Retiro/Sofi", fecha_mensaje="2026-09-30T19:17:00Z"))
    r1 = responder(r0, ("importe", "184000"))
    check("… y si se pregunta algo (el importe), la respuesta no hace aparecer la obra: lo personal se mantiene",
          r1.fichas[0].campos["tipo_gasto"] == "personal" and not campos_de(r1, "obra", "clasificacion"),
          (r1.fichas[0].campos["tipo_gasto"], [p.campo for p in r1.preguntas]))
    r, f, c = leer("Retiro/Sofi/Moreno $1.000")
    check("un personal no lleva la obra de un tercero (P-000001): la obra se descarta y se avisa",
          c["tipo_gasto"] == "personal" and c["obra"] is None and any("personal" in a for a in f.extras.get("advertencias", [])),
          (c["obra"], f.extras.get("advertencias")))
    r, f, c = leer("Retiro/Edesur/Abucoque $1.000")
    check("… pero un inmueble personal sí (Abucoque)", (c["obra"], c["tipo_gasto"]) == ("Abucoque", "personal"),
          (c["obra"], c["tipo_gasto"]))

    print("\nConversación · F «efectivo» en una obra con caja = esa caja (§5.8 v1.8)")
    caja_lennon = m.caja_de_obra("Lennon")
    r, f, c = leer("Lennon/Miguel efectivo $500.000")
    check("«Lennon/Miguel efectivo» (sin la C, como escribe Gabriel) → Miguel Soto, sale de la caja de Lennon",
          (c["contratista"], c["cuenta"], c["medio_pago"]) == ("Miguel Soto", caja_lennon.nombre, "Efectivo"),
          (c["contratista"], c["cuenta"], c["medio_pago"], [p.campo for p in r.preguntas]))
    r, f, c = leer("Lennon/Miguel/efectivo del estudio $500.000")
    check("«efectivo del estudio» → la cuenta Efectivo, no la caja", c["cuenta"] == "Efectivo", c["cuenta"])
    r, f = leer_con("Lennon/Miguel", estudio=con_historia, adjuntos=[recibo_miguel], lector=lector_con(**leido_miguel))
    check("«Lennon/Miguel» + un recibo en efectivo → la caja de Lennon, cero preguntas (test 2 del handoff)",
          f.campos["cuenta"] == caja_lennon.nombre and not r.preguntas,
          (f.campos["cuenta"], [(p.campo, p.texto) for p in r.preguntas]))
    sin_caja = next(o.nombre for o in m.obras if o.estado != "cerrada" and o.tipo in ("obra_terceros", "obra_propia")
                    and m.caja_de_obra(o.nombre) is None)
    r, f, c = leer(f"{sin_caja}/Miguel efectivo $500.000")
    check(f"una obra sin caja ({sin_caja}): «efectivo» sigue siendo el Efectivo del estudio", c["cuenta"] == "Efectivo",
          (c["obra"], c["cuenta"]))
    r, f, c = leer("Lennon/Juan Perez $1.000")
    check("«Juan Perez» no se parte en palabras: es un contratista nuevo (§5.6 v1.9), no Miguel ni otro",
          c["contratista"] == "Juan Perez" and f.extras.get("contratista_nuevo", {}).get("nombre") == "Juan Perez"
          and not campos_de(r, "contratista"), (c["contratista"], [p.campo for p in r.preguntas]))

    print("\nConversación · G caja de obra en dólares (§5.8 v1.8)")
    from app.maestros import numero
    from tests.dobles import cuenta_en_moneda
    with cuenta_en_moneda("Caja obra Lennon", "USD"):
        r = interpretar(InterpretarIn(texto="INGRRSO/28 de septiembre,  Lennon me paso us$20.000 Para ingresar a caja "
                                            "chica, efectivo", fecha_mensaje="2026-10-05T03:19:00Z"))
        c = r.fichas[0].campos
        check("captura 4 con la caja en dólares → USD 20.000 a la caja, sin tipo de cambio, cero preguntas (test 3)",
              (c["cuenta"], c["moneda"], c["importe"]) == ("Caja obra Lennon", "USD", 20000) and not r.preguntas,
              (c["cuenta"], c["moneda"], c["tc"], [(p.campo, p.texto) for p in r.preguntas]))
        r, f = leer_con("Lennon/Miguel efectivo $1.450.000", estudio=con_historia)  # el rubro, del libro
        tc_p = [p for p in r.preguntas if p.campo == "tipo_cambio"]
        check("primer pago en pesos del día desde la caja en dólares → solo se pregunta el tc, diciendo por qué",
              [p.campo for p in r.preguntas] == ["tipo_cambio"] and "dólares" in tc_p[0].texto,
              [(p.campo, p.texto) for p in r.preguntas])
        hoy = libro(dict(id_mov="M-000020", fecha="2026-09-25", tipo="EGRESO", importe=725000, moneda="ARS", tc=1450,
                         importe_ars=725000, obra="Lennon", contratista="Miguel Soto", rubro_1="Mano de obra",
                         rubro_2="Contratistas", cuenta="Caja obra Lennon", tipo_gasto="obra",
                         cargado_por="Gabriel Fachado", ts="2026-09-25 10:00:00"))
        r, f = leer_con("Lennon/Miguel efectivo $1.450.000", estudio=hoy)
        check("el segundo pago del día reusa el tc del libro: «TC 1.450 (de hoy)», cero preguntas",
              numero(f.campos["tc"]) == 1450 and not r.preguntas
              and "TC 1.450 (de hoy)" in f.extras.get("advertencias", []),
              (f.campos["tc"], f.extras.get("advertencias"), [p.campo for p in r.preguntas]))
        r0 = interpretar(InterpretarIn(texto="Ingreso Lennon caja $20.000", fecha_mensaje="2026-09-28T12:00:00Z"))
        r1 = responder(r0, ("tipo_cambio", "Lo dejamos en dólares"))
        check("«Lo dejamos en dólares» a la pregunta del tc, con la caja en dólares → moneda USD, sin más preguntas",
              "tipo_cambio" in [p.campo for p in r0.preguntas] and r1.fichas[0].campos["moneda"] == "USD"
              and not campos_de(r1, "tipo_cambio"),
              ([p.campo for p in r0.preguntas], r1.fichas[0].campos["moneda"], [p.campo for p in r1.preguntas]))
    print("\nLa moneda que dice el texto (M-000005, 3/10: «400 dólares» quedó en pesos)")
    r0 = interpretar(InterpretarIn(texto="Austral/ Valentín", fecha_mensaje="2026-10-03T18:12:38Z",
                                   telefono=titular.telefono))
    r1 = responder(r0, ("importe", "400 dólares"))
    c = r1.fichas[0].campos
    check("«Austral/ Valentín» y después «400 dólares» como respuesta al importe → USD 400, y pregunta el tc",
          "importe" in [p.campo for p in r0.preguntas] and (c["importe"], c["moneda"]) == (400, "USD")
          and campos_de(r1, "tipo_cambio"), (c["importe"], c["moneda"], [p.campo for p in r1.preguntas]))
    for texto in ("Austral/ Valentín 400 dólares", "Austral/Valentín u$d 400", "Austral/Valentín 400 usd",
                  "Austral/Valentín US$400"):
        r, f, c = leer(texto)
        check(f"«{texto}» → USD 400", (c["importe"], c["moneda"]) == (400, "USD"), (c["importe"], c["moneda"]))
    r, f = leer_con("Austral/Valentín 400 dólares", adjuntos=[transf_sofi],
                    lector=lector_con(importe=400, fecha="2026-10-03", moneda="ARS", medio_pago="Transferencia"))
    check("… y el texto le gana a un comprobante que dice pesos", f.campos["moneda"] == "USD", f.campos["moneda"])
    r1 = responder(r0, ("importe", "$ 400.000"))
    check("«$ 400.000» como respuesta al importe sigue en pesos", r1.fichas[0].campos["moneda"] == "ARS",
          r1.fichas[0].campos["moneda"])

    print("\nLa ñ y las razones sociales (handoff del 30/09)")
    recibo_marcelo = Adjunto(url="https://drive.google.com/file/d/RECIBOMARCELOxxxxxxxxxxxx/view", mime="image/jpeg",
                             nombre="r.jpg")
    for razon in ("Marcelo Alfredo Maragano Guerr", "MARAGANO GUERRERO MARCELO ALFREDO"):
        r, f = leer_con("Pago Moreno", adjuntos=[recibo_marcelo],
                        lector=lector_con(importe=50000, fecha="2026-09-20", razon_social=razon, medio_pago="Transferencia"))
        check(f"«Pago Moreno» + comprobante a nombre de «{razon}» → Marcelo Maragaño, sin preguntar a quién",
              f.campos["contratista"] == "Marcelo Maragaño" and not campos_de(r, "contratista"),
              (f.campos["contratista"], [p.campo for p in r.preguntas]))

    r0 = interpretar(InterpretarIn(texto="Ingreso Moreno/cert 4 us$1.000", fecha_mensaje="2026-09-28T12:00:00Z"))
    r1 = responder(r0, ("tipo_cambio", "no hay tipo de cambio"))
    check("… pero si la cuenta está en pesos, «no hay tipo de cambio» no vale: se vuelve a preguntar",
          campos_de(r1, "tipo_cambio"), [p.campo for p in r1.preguntas])

    # ── Después de la reunión 6 (handoff post-reunión 6, v1.9) ─────────────────
    print("\nPost-reunión 6 · M1 contratista nuevo (§5.6 v1.9, captura 1)")
    pdf_galicia = Adjunto(url="https://drive.google.com/file/d/LR7DGWQ530xxxxxxxxxxxxxxxx/view", mime="application/pdf",
                          nombre="LR7DGWQ530.pdf")
    leido_elias = dict(importe=350000, fecha="2026-10-09", razon_social="PEREZ, TEODORO DANIEL", cuit="20-28123456-7",
                       medio_pago="Transferencia", tipo_comprobante="Transferencia")
    r, f = leer_con("Lennon/teodoro/zingueria", adjuntos=[pdf_galicia], lector=lector_con(**leido_elias))
    c, nuevo = f.campos, f.extras.get("contratista_nuevo") or {}
    check("captura 1: PDF + «Lennon/teodoro/zingueria» → contratista nuevo con nombre y CUIT del comprobante, rubro "
          "Zinguería, alias «teodoro», cero preguntas",
          (nuevo.get("nombre"), nuevo.get("cuit"), nuevo.get("rubro_habitual_2"), nuevo.get("alias"))
          == ("Teodoro Daniel Perez", "20-28123456-7", "Zinguería", "teodoro")
          and c["contratista"] == "Teodoro Daniel Perez" and c["rubro_2"] == "Zinguería" and not r.preguntas,
          (nuevo, c["contratista"], [(p.campo, p.texto, p.opciones) for p in r.preguntas]))
    check("… la ficha lo avisa: «Teodoro Daniel Perez es nuevo: lo agrego como contratista · Zinguería»",
          "Teodoro Daniel Perez es nuevo: lo agrego como contratista · Zinguería" in f.extras.get("advertencias", []),
          f.extras.get("advertencias"))
    check("… y nunca propone parecidos lejanos (Ibañez, Mathias Flores, Mariela Escribana)",
          not any("Ibañez" in o or "Mathias" in o for p in r.preguntas for o in p.opciones), [p.opciones for p in r.preguntas])
    r, f, c = leer("Lennon/teodoro/zingueria $50.000")
    check("sin comprobante: el nombre como lo escribió, capitalizado («Teodoro»), y sin alias (es el mismo)",
          (f.extras.get("contratista_nuevo") or {}).get("nombre") == "Teodoro" and c["contratista"] == "Teodoro"
          and not (f.extras.get("contratista_nuevo") or {}).get("alias") and not r.preguntas,
          (f.extras.get("contratista_nuevo"), [p.campo for p in r.preguntas]))
    r0, f0, _ = leer("Lennon/teodoro $50.000")
    r1 = responder(r0, ("rubro", "Zinguería"))
    f1 = r1.fichas[0]
    check("sin rubro en el texto: una sola pregunta (el rubro); contestada, el alta lleva ese rubro habitual",
          [p.campo for p in r0.preguntas] == ["rubro"] and not r1.preguntas
          and (f1.extras.get("contratista_nuevo") or {}).get("rubro_habitual_2") == "Zinguería"
          and f1.campos["contratista"] == "Teodoro",
          ([p.campo for p in r0.preguntas], [p.campo for p in r1.preguntas], f1.extras.get("contratista_nuevo")))
    r1 = responder(r0, ("contratista", "Miguel Soto"))
    check("… y si el usuario dice que es otro (Miguel Soto), ya no hay alta",
          r1.fichas[0].campos["contratista"] == "Miguel Soto" and "contratista_nuevo" not in r1.fichas[0].extras,
          (r1.fichas[0].campos["contratista"], r1.fichas[0].extras.get("contratista_nuevo")))
    r, f, c = leer("Lennon/marce $1.000")
    check("un apodo ambiguo de verdad («marce») sigue preguntando, con sus candidatos", campos_de(r, "contratista")
          and c["contratista"] is None and "contratista_nuevo" not in f.extras, [(p.campo, p.opciones) for p in r.preguntas])

    print("\nPost-reunión 6 · M2 consulta del saldo de caja (captura 3)")
    ficha_pendiente = interpretar(InterpretarIn(texto="Lennon/Miguel", fecha_mensaje="2026-10-09T20:13:00Z",
                                                telefono=titular.telefono)).fichas[0].model_dump()
    for texto in ("En cuanto esta el saldo de la caja chica de lennon", "Quieto saber el saldo actual de la caja chica",
                  "¿cuánto hay en la caja chica de Lennon?"):
        for previa in (None, ficha_pendiente):
            r = interpretar(InterpretarIn(texto=texto, fecha_mensaje="2026-10-09T20:15:00Z", telefono=titular.telefono,
                                          contexto_previo=previa))
            check(f"«{texto}»{' con una pregunta pendiente' if previa else ''} → consulta, nunca «¿A quién se le pagó?»",
                  r.intencion == "consulta" and not r.preguntas, (r.intencion, [p.texto for p in r.preguntas]))
    from app.consultas import inferir_consulta
    check("… y /consultar la reconoce como «caja»; «¿cuánto le pagué a Miguel de la caja?» sigue siendo de pagos",
          inferir_consulta("En cuanto esta el saldo de la caja chica de lennon") == "caja"
          and inferir_consulta("Quieto saber el saldo actual de la caja chica") == "caja"
          and inferir_consulta("¿cuánto le pagué a Miguel de la caja?") == "pagos",
          [inferir_consulta(t) for t in ("saldo de la caja chica", "¿cuánto le pagué a Miguel de la caja?")])

    print("\nPost-reunión 6 · M3 pagos en dólares desde la caja en dólares (§5.8 v1.9)")
    with cuenta_en_moneda("Caja obra Lennon", "USD"):
        for texto in ("Lennon/Miguel caja USD 2.000", "Lennon/Miguel 2000 dólares de la caja"):
            r, f = leer_con(texto, estudio=con_historia)
            c = f.campos
            check(f"«{texto}» → egreso US$ 2.000 de Caja obra Lennon, sin tc, cero preguntas (test 6)",
                  (c["tipo"], c["importe"], c["moneda"], c["cuenta"]) == ("EGRESO", 2000, "USD", "Caja obra Lennon")
                  and c["tc"] in (None, "") and not r.preguntas,
                  ({k: c[k] for k in ("tipo", "importe", "moneda", "cuenta", "tc")}, [p.campo for p in r.preguntas]))

    print("\nPost-reunión 6 · M4 «eliminar M 0014» no es un movimiento (captura 3)")
    for texto, intencion in (("A nadie' el M 0014 ESTA MAL HAY QUE ELIMINARLO", "anular"),
                             ("borrá el M-0014", "anular"), ("anular m14", "anular"), ("eliminar P-000003", "anular"),
                             ("el M 0014 está mal", "corregir")):
        for previa in (None, ficha_pendiente):
            r = interpretar(InterpretarIn(texto=texto, fecha_mensaje="2026-10-09T20:14:00Z", telefono=titular.telefono,
                                          contexto_previo=previa))
            esperado = "P-000003" if "P-" in texto else "M-000014"
            check(f"«{texto}»{' con una pregunta pendiente' if previa else ''} → {intencion} {esperado}, sin preguntas",
                  (r.intencion, r.id_mov) == (intencion, esperado) and not r.preguntas and not r.fichas,
                  (r.intencion, r.id_mov, [p.texto for p in r.preguntas]))

    for texto, intencion in (("el pago de Miguel de ayer está mal, borralo", "otro"), ("anulá el de Marcelo", "otro"),
                             ("Lennon/Miguel sacá 2.000 de la caja", "movimiento")):
        r = interpretar(InterpretarIn(texto=texto, fecha_mensaje="2026-10-09T20:14:00Z", telefono=titular.telefono))
        check(f"«{texto}» → {intencion} (borrar sin id no inventa un id; «sacá» de la caja es un pago)",
              r.intencion == intencion and r.id_mov is None, (r.intencion, r.id_mov))

    print("\nPost-reunión 6 · M5 la moneda en una corrección (captura 4)")
    with cuenta_en_moneda("Caja obra Lennon", "USD"):
        r0 = interpretar(InterpretarIn(texto="Ingreso Lennon caja $15.000", fecha_mensaje="2026-10-09T20:00:00Z",
                                       telefono=titular.telefono))
        for texto in ("15000 dólares", "15000 usd"):
            r1 = interpretar(InterpretarIn(texto=texto, fecha_mensaje="2026-10-09T20:04:00Z", telefono=titular.telefono,
                                           contexto_previo=r0.fichas[0].model_dump()))
            c = r1.fichas[0].campos
            check(f"«{texto}» como corrección de «¿Qué cambio?» → US$ 15.000 en la caja de Lennon, sin tc ni preguntas",
                  (c["importe"], c["moneda"], c["cuenta"]) == (15000, "USD", "Caja obra Lennon") and not r1.preguntas,
                  ({k: c[k] for k in ("importe", "moneda", "cuenta", "tc")}, [p.campo for p in r1.preguntas]))

    # ── Cierre de la propuesta (handoff del 15/10, v1.10) ──────────────────────
    print("\n15/10 · M1.1 las dos «Sofi» (§7 v1.10)")
    r, f, c = leer("Retiro/sofi $80.000")
    check("«Retiro/sofi» → Sofía Fachado, personal, Personal › Familia, cero preguntas",
          (c["contratista"], c["tipo_gasto"], c["rubro_2"]) == ("Sofía Fachado", "personal", "Familia") and not r.preguntas,
          (c["contratista"], c["tipo_gasto"], c["rubro_2"], [p.campo for p in r.preguntas]))
    r, f, c = leer("Sofi/Austral $300.000")
    check("«Sofi/Austral» → Sofía Cervera, estructura, sin preguntar obra o personal (ya no es dual)",
          (c["contratista"], c["tipo_gasto"]) == ("Sofia Cervera", "estructura") and not r.preguntas,
          (c["contratista"], c["tipo_gasto"], [p.campo for p in r.preguntas]))
    r, f, c = leer("sofi $1.000")
    sofi_p = [p for p in r.preguntas if p.motivo == "apodo_ambiguo"]
    check("«sofi» sin ninguna señal → pregunta con las dos",
          sofi_p and set(sofi_p[0].opciones) == {"Sofia Cervera", "Sofía Fachado"}, [(p.campo, p.opciones) for p in r.preguntas])
    r, f = leer_con("Lennon/Sofi", adjuntos=[transf_sofi],
                    lector=lector_con(importe=184000, fecha="2026-09-30", medio_pago="Transferencia",
                                      razon_social="FACHADO, SOFIA", cuit="27-47181632-4"))
    check("el CUIT del comprobante manda: «FACHADO, SOFIA» (27-47181632-4) es Sofía Fachado, sin preguntar cuál",
          f.campos["contratista"] == "Sofía Fachado" and not any(p.motivo == "apodo_ambiguo" for p in r.preguntas),
          (f.campos["contratista"], [(p.campo, p.motivo) for p in r.preguntas]))

    print("\n15/10 · M1.2 «Es nuevo» y M1.3 personal desconocido (§5.6 v1.10)")
    r0, f0, _ = leer("Lennon/Rodri $1.000")
    p0 = next((p for p in r0.preguntas if p.campo == "contratista"), None)
    check("«Rodri» con parecidos cercanos (Rodrigo Sanitarista…) → la pregunta suma «__nuevo__» al final",
          p0 and p0.opciones[0] == "Rodrigo Sanitarista" and p0.opciones[-1] == "__nuevo__", p0 and p0.opciones)
    r1 = responder(r0, ("contratista", "__nuevo__"))
    f1 = r1.fichas[0]
    check("… respondida «__nuevo__» → contratista nuevo «Rodri», con el nombre como lo escribió",
          f1.campos["contratista"] == "Rodri" and (f1.extras.get("contratista_nuevo") or {}).get("nombre") == "Rodri"
          and not any(p.campo == "contratista" for p in r1.preguntas),
          (f1.campos["contratista"], f1.extras.get("contratista_nuevo"), [p.campo for p in r1.preguntas]))
    r1 = responder(r0, ("contratista", "Rodrigo Sanitarista"))
    check("… y si elige el parecido, es ese, sin alta", r1.fichas[0].campos["contratista"] == "Rodrigo Sanitarista"
          and "contratista_nuevo" not in r1.fichas[0].extras, r1.fichas[0].campos["contratista"])
    r, f, c = leer("Retiro/Fulano $5.000")
    check("«Retiro/Fulano» → personal, sin alta: «Fulano» va a la descripción",
          c["tipo_gasto"] == "personal" and c["contratista"] is None and "contratista_nuevo" not in f.extras
          and "Fulano" in (c["descripcion"] or ""), (c["contratista"], c["descripcion"], f.extras.get("contratista_nuevo")))

    print("\n15/10 · M1.4 el tc del recibo (§5.8 v1.10)")
    from app.comprobante import tipo_de_cambio
    for texto, tc in (("US$ 2000 x $1535 = 3.070.000", 1535), ("USD 6.600 × 1515 ≈ 10.000.000", 1515),
                      ("U$S 400 x 1425", 1425), ("Total $ 1.000", None)):
        check(f"tipo_de_cambio({texto!r}) → {tc}", tipo_de_cambio(texto) == tc, tipo_de_cambio(texto))
    recibo_usd = Adjunto(url="https://drive.google.com/file/d/RECIBO1535xxxxxxxxxxxxxxx/view", mime="image/jpeg",
                         nombre="r.jpg")
    with cuenta_en_moneda("Caja obra Lennon", "USD"):
        r, f = leer_con("Lennon/Miguel", estudio=con_historia, adjuntos=[recibo_usd],
                        lector=lector_con(importe=2302500, moneda="ARS", tc=1535, fecha="2026-10-14",
                                          razon_social="Miguel Soto", medio_pago="Efectivo", tipo_comprobante="Recibo"))
        c = f.campos
        check("un recibo de Miguel (US$ 1.500 × 1535) → pago en pesos desde la caja en dólares con tc 1535 del "
              "comprobante, sin preguntar el tc",
              (c["cuenta"], c["moneda"], numero(c["tc"]), f.origen_campo.get("tc")) == ("Caja obra Lennon", "ARS", 1535,
                                                                                        "comprobante")
              and not r.preguntas, ({k: c[k] for k in ("cuenta", "moneda", "tc")}, f.origen_campo.get("tc"),
                                    [p.campo for p in r.preguntas]))

    print("\n15/10 · M1.5 la consulta «obra»")
    for texto in ("¿cómo está Lennon?", "saldo de la obra Moreno"):
        r = interpretar(InterpretarIn(texto=texto, fecha_mensaje="2026-10-15T12:00:00Z", telefono=titular.telefono))
        check(f"«{texto}» → consulta, y /consultar la reconoce como «obra»",
              r.intencion == "consulta" and inferir_consulta(texto) == "obra", (r.intencion, inferir_consulta(texto)))

    # ── 21/10 · el fix de la carga (handoff-fix-carga-2026-10-21.md) ──────────
    print("\n21/10 · M1 los rubros salen del destino (capturas 03-06)")
    petrus = next(u for u in m.usuarios if "petrus" in u.nombre.lower())
    estructura = {x.rubro_2 for x in m.rubros if x.afecta in ("estructura", "otro")}
    # «Servicios» es un rubro de Austral y también de Mano de obra (2.17): solo los que son únicamente de obra.
    de_obra = {x.rubro_2 for x in m.rubros if x.afecta == "obra"} - estructura
    ticket = Adjunto(url="https://drive.google.com/file/d/TICKETYPFxxxxxxxxxxxxxxxx/view", mime="image/jpeg", nombre="IMG_ypf.jpg")
    r = interpretar(InterpretarIn(texto="", fecha_mensaje="2026-10-20T23:08:00Z", telefono=petrus.telefono, adjuntos=[ticket]),
                    libros={"estudio": libro(), "personal": None},
                    lector=lector_con(importe=77000, fecha="2026-10-18", razon_social="YPF NORTE", tipo_comprobante="Ticket"))
    c = r.fichas[0].campos
    check("captura 03-04: el ticket de YPF de Petrus, sin texto → Estructura del estudio › Combustible sin preguntar; "
          "la única pregunta es «¿A qué obra?», con Austral primero",
          (c["rubro_1"], c["rubro_2"]) == ("Estructura del estudio", "Combustible")
          and [p.campo for p in r.preguntas] == ["obra"] and r.preguntas[0].opciones[0] == "Austral",
          ((c["rubro_1"], c["rubro_2"]), [(p.campo, p.opciones[:3]) for p in r.preguntas]))
    r2 = responder(r, ("obra", "Austral"), libros={"estudio": libro(), "personal": None})
    c2 = r2.fichas[0].campos
    check("… contesta Austral → estructura, con el combustible, sin más preguntas",
          (c2["obra"], c2["tipo_gasto"], c2["rubro_2"]) == ("Austral", "estructura", "Combustible") and not r2.preguntas,
          ((c2["obra"], c2["tipo_gasto"], c2["rubro_2"]), [p.campo for p in r2.preguntas]))
    r3 = responder(r, ("obra", "Lennon"), libros={"estudio": libro(), "personal": None})
    c3 = r3.fichas[0].campos
    check("… si contesta una obra (Lennon), el combustible del estudio no queda: pregunta a quién se le pagó (en una "
          "obra hace falta) y el rubro después",
          c3["rubro_1"] is None and [p.campo for p in r3.preguntas] == ["contratista"],
          ((c3["rubro_1"], c3["rubro_2"]), [(p.campo, p.opciones[:4]) for p in r3.preguntas]))
    r4 = responder(r3, ("contratista", "Tucu"), libros={"estudio": libro(), "personal": None})
    rubro4 = next((p for p in r4.preguntas if p.campo == "rubro"), None)
    check("… y con el contratista, el rubro de obra (el habitual o la pregunta con los de obra), nunca el combustible",
          r4.fichas[0].campos["rubro_2"] != "Combustible"
          and (r4.fichas[0].campos["rubro_1"] is not None or (rubro4 is not None and set(rubro4.opciones) <= de_obra)),
          (r4.fichas[0].campos["rubro_2"], [(p.campo, p.opciones[:4]) for p in r4.preguntas]))
    mp_mathias = Adjunto(url="https://drive.google.com/file/d/MPMATHIASxxxxxxxxxxxxxxxx/view", mime="image/jpeg", nombre="mp.jpg")
    r, f = leer_con("Austral/Mathias", adjuntos=[mp_mathias],
                    lector=lector_con(importe=67706, fecha="2026-10-20", razon_social="Mathias Agustin Flores",
                                      cuit="20-40136334-4", medio_pago="Transferencia", tipo_comprobante="Comprobante Mercado Pago"))
    rubro = next((p for p in r.preguntas if p.campo == "rubro"), None)
    check("captura 05-06: «Austral/Mathias» + comprobante de MP → «¿Qué rubro?» con los de estructura (Gastos "
          "generales, Movilidad, Servicios…), ninguno de obra",
          rubro is not None and set(rubro.opciones) <= estructura and "Internet" in rubro.opciones  # la lista del 27/10
          and not set(rubro.opciones) & de_obra, rubro and rubro.opciones)
    r, f = leer_con("Austral/combustible 77000")
    c = f.campos
    check("«Austral/combustible 77000» → Austral, Combustible, $ 77.000, sin preguntas",
          (c["obra"], c["rubro_2"], c["importe"]) == ("Austral", "Combustible", 77000) and not r.preguntas,
          ((c["obra"], c["rubro_2"], c["importe"]), [p.campo for p in r.preguntas]))
    for texto in ("Austral/nafta $ 45.000", "Austral/gasoil $ 45.000", "Austral/gastos generales $ 12.000"):
        r, f = leer_con(texto)
        check(f"«{texto}» → el rubro por su alias, sin preguntar",
              f.campos["rubro_2"] in ("Combustible", "Gastos generales") and not r.preguntas,
              (f.campos["rubro_2"], [p.campo for p in r.preguntas]))
    r, f = leer_con("Sofia/Austral $ 100.000")
    check("«Sofia/Austral» → Sofía Cervera, estructura, Sueldos fijos (27/10: antes «Sueldos y cargas sociales»), sin preguntas",
          (f.campos["contratista"], f.campos["tipo_gasto"], f.campos["rubro_2"]) == ("Sofia Cervera", "estructura",
                                                                                     "Sueldos fijos")
          and not r.preguntas, (f.campos["contratista"], f.campos["rubro_2"], [p.campo for p in r.preguntas]))
    r, f = leer_con("Lennon/Miguel/nafta $ 30.000")
    check("«nafta» dicha en una obra queda como la dijo (lo que escribe el usuario no se cambia)",
          f.campos["rubro_2"] == "Combustible" and f.campos["obra"] == "Lennon", (f.campos["obra"], f.campos["rubro_2"]))
    con_otro = libro(dict(id_mov="M-000001", fecha="2026-10-01", tipo="EGRESO", importe=1000, obra="Lennon",
                          contratista="Mathias Flores", rubro_1="Mano de obra", rubro_2="Contratistas"))
    r, f = leer_con("Austral/Mathias $ 5.000", estudio=con_otro)
    check("la última vez se le pagó a Mathias en una obra (Contratistas): en Austral ese rubro no se propone",
          f.campos["rubro_2"] is None and any(p.campo == "rubro" and set(p.opciones) <= estructura for p in r.preguntas),
          (f.campos["rubro_2"], [(p.campo, p.opciones[:3]) for p in r.preguntas]))
    r, f = leer_con("Electricidad Angostura/Retiro $ 9.000")
    rubro = next((p for p in r.preguntas if p.campo == "rubro"), None)
    check("en un gasto personal, el rubro habitual de obra del proveedor no se propone: pregunta los personales",
          f.campos["rubro_1"] is None and rubro is not None and {x.afecta for x in m.rubros if x.rubro_2 in rubro.opciones}
          == {"personal"}, (f.campos["rubro_2"], rubro and rubro.opciones))

    print("\n21/10 · M2 «¿A qué obra?» completa y un destino dicho no se repregunta (capturas 07-09)")
    r, f = leer_con("Pago $ 5.000")
    obra_p = next((p for p in r.preguntas if p.campo == "obra"), None)
    check("las opciones de «¿A qué obra?»: todas las activas y Austral (con Tres Cerros, Gessel y Belelli, obras propias "
          "desde el 6/11); Jardín Maternal no (cerrada), los inmuebles personales no",
          obra_p is not None and {"Austral", "Tres Cerros", "Gessel", "Belelli"} <= set(obra_p.opciones)
          and "Jardín Maternal" not in obra_p.opciones
          and not {"Sur", "Abucoque"} & set(obra_p.opciones) and len(obra_p.opciones) == 14,
          obra_p and obra_p.opciones)
    usada = libro(dict(id_mov="M-000001", fecha="2026-10-19", tipo="EGRESO", importe=1000, obra="Tonga", contratista="Tucu",
                       ts="2026-10-19 10:00:00"))
    r, f = leer_con("Pago $ 5.000", estudio=usada)
    check("… ordenadas por uso: la última obra usada primero", next(p for p in r.preguntas if p.campo == "obra").opciones[0]
          == "Tonga", next(p for p in r.preguntas if p.campo == "obra").opciones[:3])
    mp_livio = Adjunto(url="https://drive.google.com/file/d/MPLIVIOxxxxxxxxxxxxxxxxxx/view", mime="image/jpeg", nombre="mp2.jpg")
    leido_livio = dict(importe=50000, fecha="2026-10-20", razon_social="Natalia Gisel Livio", cuit="27-37949469-8",
                       medio_pago="Transferencia", tipo_comprobante="Comprobante Mercado Pago", id_operacion="184185142161")
    r, f = leer_con("Retiro/Abucoque", adjuntos=[mp_livio], lector=lector_con(**leido_livio))
    check("captura 07-08: «Retiro/Abucoque» + MP $ 50.000 → personal, obra Abucoque, una sola pregunta: el rubro personal",
          (f.campos["tipo_gasto"], f.campos["obra"]) == ("personal", "Abucoque") and [p.campo for p in r.preguntas] == ["rubro"]
          and "Club y deporte" in r.preguntas[0].opciones, (f.campos["obra"], [(p.campo, p.opciones) for p in r.preguntas]))
    r2 = responder(r, ("rubro", "Club y deporte"))
    c2 = r2.fichas[0].campos
    check("captura 09: contesta «4» (Club y deporte) con la ficha → conserva Abucoque y no pregunta «¿A qué obra?»",
          (c2["obra"], c2["tipo_gasto"], c2["rubro_2"]) == ("Abucoque", "personal", "Club y deporte") and not r2.preguntas,
          ((c2["obra"], c2["rubro_2"]), [p.campo for p in r2.preguntas]))
    r = interpretar(InterpretarIn(texto="4", fecha_mensaje="2026-10-20T21:56:00Z", telefono=titular.telefono))
    check("captura 09, lo que pasó: el «4» llegó solo, sin la ficha → ya no es un movimiento («otro»), en vez de "
          "«¿A qué obra?»", r.intencion == "otro" and not r.fichas and not r.preguntas, (r.intencion, [p.campo for p in r.preguntas]))

    print("\n21/10 · M3 la obra nueva (captura 10, Minas)")
    comp_minas = Adjunto(url="https://drive.google.com/file/d/MINASxxxxxxxxxxxxxxxxxxxx/view", mime="image/jpeg", nombre="minas.jpg")
    r, f = leer_con("Minas", adjuntos=[comp_minas],
                    lector=lector_con(importe=1000000, fecha="2026-10-20", razon_social="Juan Pérez", medio_pago="Transferencia"))
    check("captura 10: un comprobante de $ 1.000.000 con «Minas» → su propia ficha, con la pregunta «nuevo» (no «¿A qué "
          "obra?», no mezclado con nada)", f.campos["importe"] == 1000000 and f.campos["obra"] is None
          and [p.campo for p in r.preguntas] == ["nuevo"] and f.extras.get("nuevo_escrito") == "Minas",
          (f.campos["importe"], [(p.campo, p.texto) for p in r.preguntas]))
    r, f = leer_con("Lennon/Minas $ 50.000")
    check("«Lennon/Minas»: con obra en el mensaje, Minas es un contratista nuevo, sin la pregunta «nuevo»",
          f.campos["contratista"] == "Minas" and f.extras.get("contratista_nuevo") and not any(p.campo == "nuevo" for p in r.preguntas),
          (f.campos["contratista"], [p.campo for p in r.preguntas]))
    r, f = leer_con("Retiro/Natalia $ 5.000")
    check("«Retiro/Natalia» (personal): un desconocido no es ni obra ni contratista nuevo; queda en la descripción",
          not any(p.campo in ("nuevo", "obra") for p in r.preguntas) and "Natalia" in (f.campos["descripcion"] or ""),
          ([p.campo for p in r.preguntas], f.campos["descripcion"]))

    print("\n21/10 · M4 comprobante de Mercado Pago pagado con tarjeta (§5.7 v1.12)")
    comp_epen = Adjunto(url="https://drive.google.com/file/d/EPENxxxxxxxxxxxxxxxxxxxxx/view", mime="image/jpeg", nombre="epen.jpg")
    for pagado, cuenta_esperada, medio_esperado in (("débito", "Banco", "Tarjeta de débito"),
                                                    ("dinero en cuenta", "Mercado Pago", None),
                                                    ("crédito", "Mercado Pago", None)):
        r, f = leer_con("Gonzalo/Epen", adjuntos=[comp_epen],
                        lector=lector_con(importe=291338.4, fecha="2026-10-15", razon_social="EPEN", medio_pago="Tarjeta",
                                          tipo_comprobante="Comprobante de Mercado Pago", id_operacion="182976292559",
                                          pagado_con=pagado))
        c = f.campos
        avisos = f.extras.get("advertencias") or []
        check(f"comprobante de MP pagado con «{pagado}» → cuenta {cuenta_esperada}"
              + (f", medio «{medio_esperado}», origen comprobante" if medio_esperado else "")
              + (", con el aviso de tarjeta de crédito (P-34)" if pagado == "crédito" else ""),
              c["cuenta"] == cuenta_esperada and f.origen_campo.get("cuenta") == "comprobante"
              and (medio_esperado is None or c["medio_pago"] == medio_esperado)
              and (pagado != "crédito" or any("tarjeta de crédito" in a for a in avisos)),
              (c["cuenta"], c["medio_pago"], f.origen_campo.get("cuenta"), avisos))
    check("el lector lee «pagado_con» del texto de un comprobante de Mercado Pago, y solo de Mercado Pago",
          comprobante.pagado_con("Mercado Pago · Pagaste con Tarjeta de débito Visa ****1234") == "débito"
          and comprobante.pagado_con("Mercado Pago · Medio de pago: Visa crédito, 3 cuotas") == "crédito"
          and comprobante.pagado_con("Mercado Pago · Pagaste con dinero disponible") == "dinero en cuenta"
          and comprobante.pagado_con("Banco Patagonia · Débito inmediato (DEBIN) · tarjeta de débito") is None
          and comprobante.parsear_texto("Comprobante de pago Mercado Pago\nTarjeta de débito Maestro").get("pagado_con")
          == "débito")

    print("\n27/10 · los rubros del estudio (§5.4 v1.13)")
    inactivos = {x.rubro_2 for x in m.rubros if not x.activo}
    r, f = leer_con("Austral/contador $ 150.000")
    check("«Austral/contador» → Asesorías externas › Contador (A4.1), sin preguntas",
          (f.campos["rubro_1"], f.campos["rubro_2"]) == ("Asesorías externas", "Contador") and not r.preguntas,
          ((f.campos["rubro_1"], f.campos["rubro_2"]), [p.campo for p in r.preguntas]))
    r, f = leer_con("Moreno/Tucu zinguería $ 80.000")
    rz = m.rubro(f.campos["rubro_1"], f.campos["rubro_2"])
    check("«Moreno/Tucu zinguería» → el rubro de obra (Materiales › Zinguería, 1.15), no uno inactivo",
          rz is not None and rz.afecta == "obra" and rz.activo and "Zingu" in rz.rubro_2,
          (f.campos["rubro_1"], f.campos["rubro_2"]))
    r, f = leer_con("Retiro/súper $ 45.000")
    check("«Retiro/súper» → Personal › Súper (R7)", (f.campos["tipo_gasto"], f.campos["rubro_1"], f.campos["rubro_2"])
          == ("personal", "Personal", "Súper"), (f.campos["tipo_gasto"], f.campos["rubro_1"], f.campos["rubro_2"]))
    opciones_todas = []
    for texto in ("Lennon/Fulano Mengano $ 1.000", "Austral/Mathias $ 1.000", "Retiro/Abucoque $ 1.000"):
        r, f = leer_con(texto)
        opciones_todas += [o for p in r.preguntas if p.campo == "rubro" for o in p.opciones]
    check("un rubro inactivo no se ofrece nunca (en obra, en Austral ni en lo personal)",
          opciones_todas and not set(opciones_todas) & (inactivos - {x.rubro_2 for x in m.rubros_activos}),
          set(opciones_todas) & inactivos)
    check("un nombre viejo (el de un alias o del LLM) se traduce: «Supermercado» → Súper, «Mano de obra / Contratistas» → "
          "Contratista principal", m.rubro_por_nombre("Supermercado").rubro_2 == "Súper"
          and m.rubro_por_nombre("Mano de obra / Contratistas").rubro_2 == "Contratista principal",
          (m.rubro_por_nombre("Supermercado"), m.rubro_por_nombre("Mano de obra / Contratistas")))
    con_viejo = libro(dict(id_mov="M-000001", fecha="2026-10-01", tipo="EGRESO", importe=1000, obra="Lennon",
                           contratista="Mathias Flores", rubro_1="Personal", rubro_2="Supermercado", tipo_gasto="personal"))
    r, f = leer_con("Retiro/Mathias $ 2.000", estudio=con_viejo)
    check("la última vez con un rubro viejo (Personal › Supermercado): se propone el nuevo (Súper), nunca el viejo",
          f.campos["rubro_2"] in (None, "Súper") and "Supermercado" not in [o for p in r.preguntas for o in p.opciones],
          (f.campos["rubro_2"], [(p.campo, p.opciones[:4]) for p in r.preguntas]))
    r = interpretar(InterpretarIn(fecha_mensaje="2026-10-27T12:00:00Z", telefono=titular.telefono,
                                  contexto_previo={"campos": {"tipo": "EGRESO", "obra": "Lennon", "contratista": "Miguel Soto",
                                                              "rubro_1": "Mano de obra", "rubro_2": "Contratistas",
                                                              "importe": 1000, "fecha": "2026-10-27"},
                                                   "origen_campo": {}, "extras": {}},
                                  respuestas=[Respuesta(ficha=0, campo="importe", valor="1000")]),
                    libros={"estudio": libro(), "personal": None})
    check("una ficha anterior con un rubro viejo (Contratistas) vuelve con el nuevo (Contratista principal)",
          r.fichas[0].campos["rubro_2"] == "Contratista principal", r.fichas[0].campos["rubro_2"])

    # ── Reunión del 6/11 (v1.14) ──────────────────────────────────────────────
    print("\n6/11 · R1 v1.14: una obra propia le gana a «Retiro» (Gessel y Belelli, §5.4 y §6)")
    r, f = leer_con("Retiro/Gessel 50000")
    check("«Retiro/Gessel 50000» → Gessel, obra (no personal), con la advertencia «Gessel es una obra propia: lo cargo en "
          "el estudio» y sin preguntar obra ni clasificación",
          (f.campos["obra"], f.campos["tipo_gasto"], f.campos["importe"]) == ("Gessel", "obra", 50000)
          and "Gessel es una obra propia: lo cargo en el estudio" in f.extras.get("advertencias", [])
          and not campos_de(r, "obra", "clasificacion") and f.regla.startswith("R1"),
          (f.campos["obra"], f.campos["tipo_gasto"], f.regla, f.extras.get("advertencias"), [p.campo for p in r.preguntas]))
    check("… y la cuenta no es la personal (CA 48): es del estudio", f.campos["cuenta"] == "Banco", f.campos["cuenta"])
    granjeri = Adjunto(url="https://drive.google.com/file/d/GRANJERIxxxxxxxxxxxxxxxxx/view", mime="image/jpeg", nombre="t.jpg")
    r, f = leer_con("Gesell/Granjeri", adjuntos=[granjeri],
                    lector=lector_con(importe=1440740, fecha="2026-08-31", razon_social="GRANJERI ROBERTO OSCAR",
                                      medio_pago="Transferencia", tipo_comprobante="Transferencia",
                                      cuenta_origen="CA $ 048-069556582-001"))
    check("«Gesell/Granjeri» + comprobante → Gessel (alias «gesell»), obra, importe del comprobante; nunca personal",
          (f.campos["obra"], f.campos["tipo_gasto"], f.campos["importe"]) == ("Gessel", "obra", 1440740)
          and f.campos["cuenta"] == "Banco", (f.campos["obra"], f.campos["tipo_gasto"], f.campos["importe"], f.campos["cuenta"]))
    r, f = leer_con("Belleli/Metrogas")
    check("«Belleli/Metrogas» → Belelli, obra (con el rubro de obra, no uno personal)",
          (f.campos["obra"], f.campos["tipo_gasto"]) == ("Belelli", "obra")
          and (f.campos["rubro_1"] or "") != "Personal", (f.campos["obra"], f.campos["tipo_gasto"], f.campos["rubro_1"]))
    r, f = leer_con("Retiro/Belleli/Metrogas")
    check("«Retiro/Belleli/Metrogas» → Belelli, obra: la obra propia le gana a «Retiro»",
          (f.campos["obra"], f.campos["tipo_gasto"]) == ("Belelli", "obra"), (f.campos["obra"], f.campos["tipo_gasto"]))
    r, f = leer_con("Retiro/Sofi/Lennon $1.000")
    check("una obra de TERCEROS no le gana a «Retiro» (§5.12 v1.8 sigue): personal, sin obra",
          f.campos["tipo_gasto"] == "personal" and f.campos["obra"] is None, (f.campos["tipo_gasto"], f.campos["obra"]))

    print("\n6/11 · M2.3 P-000001: una ficha con obra del estudio nunca va al libro personal (§5.14 v1.14)")
    # Así pasó el 30/09: «Sofi/Varios» + la transferencia a FACHADO, SOFIA ($ 184.000) quedó como ficha
    # personal (Sofía Fachado, Personal › Familia); después llegó «Tucu/Moreno» (el texto de OTRO
    # comprobante, el de Orellana) y se aplicó como corrección de esa ficha. Ganó R3 (rubro Familia)
    # antes de mirar la obra y se escribió P-000001 personal con obra Moreno.
    sofia = Adjunto(url="https://drive.google.com/file/d/SOFIAVARIOSxxxxxxxxxxxxxx/view", mime="image/jpeg", nombre="s.jpg")
    r0, f0 = leer_con("Retiro/Sofi", adjuntos=[sofia],
                      lector=lector_con(importe=184000, fecha="2026-09-30", razon_social="FACHADO, SOFIA",
                                        cuit="27-47181632-4", medio_pago="Transferencia", tipo_comprobante="Transferencia",
                                        cuenta_origen="CA $ 048-069556582-001"))
    check("«Retiro/Sofi» + la transferencia a FACHADO, SOFIA → Sofía Fachado, personal (Familia)",
          (f0.campos["contratista"], f0.campos["tipo_gasto"], f0.campos["rubro_2"]) == ("Sofía Fachado", "personal", "Familia"),
          (f0.campos["contratista"], f0.campos["tipo_gasto"], f0.campos["rubro_2"]))
    r1 = interpretar(InterpretarIn(texto="Tucu/Moreno", fecha_mensaje="2026-09-30T19:19:36Z", telefono=titular.telefono,
                                   contexto_previo=f0.model_dump()), libros={"estudio": libro(), "personal": None})
    f1 = r1.fichas[0]
    check("«Tucu/Moreno» aplicado a esa ficha (lo que pasó el 30/09): con obra Moreno ya NO es personal (antes ganaba R3)",
          f1.campos["obra"] == "Moreno" and f1.campos["tipo_gasto"] == "obra" and f1.campos["rubro_1"] != "Personal",
          (f1.campos["obra"], f1.campos["tipo_gasto"], f1.campos["rubro_1"], f1.campos["rubro_2"], f1.regla))
    from app import clasificador
    familia = next(x for x in m.rubros if x.afecta == "personal" and x.rubro_2 == "Familia")
    for obra in (o for o in m.obras if o.tipo != "personal" and o.estado != "cerrada"):
        res = clasificador.clasificar(m, "EGRESO", obra, None, familia, False)
        if res.clasificacion == "personal":
            check(f"la cascada con obra {obra.nombre} ({obra.tipo}) y rubro Familia no da personal", False, res)
            break
    else:
        check("la cascada: ninguna obra del estudio con un rubro personal da «personal» (solo un inmueble personal)", True)
    res = clasificador.clasificar(m, "EGRESO", m.obra("Abucoque"), None, familia, False)
    check("… y un inmueble personal sí (Abucoque + Familia → personal)", res.clasificacion == "personal", res)

    print("\n6/11 · M3.2 la caja de ahorro 48 es la cuenta personal de Gabriel (§5.7 v1.14)")
    petrus = next(u for u in m.usuarios if u.rol != "titular" and u.activo)
    personal_48 = m.cuentas_personales()
    check("CUENTAS: «Banco personal (CA 48)», tipo personal, no concilia, corte 2026-11-01, la CA 48 en cuentas_banco; "
          "Banco ya no la tiene",
          [(c.nombre, c.concilia_contra_banco, c.fecha_apertura) for c in personal_48]
          == [("Banco personal (CA 48)", False, "2026-11-01")]
          and personal_48[0].es_cuenta_del_banco("CA $ 048-069556582-001")
          and not m.cuenta("Banco").es_cuenta_del_banco("CA $ 48-69556582-001")
          and not personal_48[0].suma_al_saldo_del_estudio,
          [(c.nombre, c.tipo, c.cuentas_banco) for c in m.cuentas if c.tipo in ("banco", "personal")])
    transf = Adjunto(url="https://drive.google.com/file/d/TRANSF48xxxxxxxxxxxxxxxxx/view", mime="image/jpeg", nombre="t.jpg")

    def retiro(origen_cta, telefono, fecha):
        leido = dict(importe=80000, fecha=fecha, razon_social="FACHADO, SOFIA", cuit="27-47181632-4",
                     medio_pago="Transferencia", tipo_comprobante="Transferencia")
        if origen_cta:
            leido["cuenta_origen"] = origen_cta
        r = interpretar(InterpretarIn(texto="Retiro/Sofi", fecha_mensaje=f"{fecha}T15:00:00Z", telefono=telefono,
                                      adjuntos=[transf]),
                        libros={"estudio": libro(), "personal": None}, lector=lector_con(**leido))
        return r.fichas[0]
    f = retiro("CA $ 048-069556582-001", titular.telefono, "2026-11-03")
    check("un retiro con comprobante de la CA 48 → «Banco personal (CA 48)», del comprobante",
          (f.campos["cuenta"], f.origen_campo.get("cuenta")) == ("Banco personal (CA 48)", "comprobante")
          and f.campos["concilia"] == "FALSO", (f.campos["cuenta"], f.origen_campo.get("cuenta"), f.campos["concilia"]))
    f = retiro("CA $ 273-125852351-000", titular.telefono, "2026-11-03")
    check("… desde la 273 → Banco (del estudio)", f.campos["cuenta"] == "Banco", f.campos["cuenta"])
    f = retiro(None, titular.telefono, "2026-11-03")
    check("… sin cuenta de origen, cargado por Gabriel desde el 1/11 → la 48 como supuesto, con el aviso",
          (f.campos["cuenta"], f.origen_campo.get("cuenta")) == ("Banco personal (CA 48)", "supuesto")
          and "Cuenta asumida: Banco personal (CA 48)" in f.extras.get("advertencias", [])
          and "Cuenta asumida: Banco" not in f.extras.get("advertencias", []),
          (f.campos["cuenta"], f.origen_campo.get("cuenta"), f.extras.get("advertencias")))
    f = retiro(None, titular.telefono, "2026-10-30")
    check("… antes del 1/11 (la fecha de corte de CUENTAS) → Banco, como antes", f.campos["cuenta"] == "Banco", f.campos["cuenta"])
    f = retiro(None, petrus.telefono, "2026-11-03")
    check(f"… cargado por {petrus.nombre} → Banco, como hoy (supuesto anotado para Valen)", f.campos["cuenta"] == "Banco",
          f.campos["cuenta"])
    r, f = leer_con("Retiro/Sofi/efectivo $ 5.000")
    check("… un retiro en efectivo no se toca", f.campos["cuenta"] == "Efectivo", f.campos["cuenta"])
    texto_cp = "Origen\n\nFACHADO, GABRIEL FEDERICO CA $ 048-069556582-001\n\nDestino\n\nFACHADO, SOFIA /\n\n" \
               "Número de cuenta\n\n273125859895000\n\nCBU/CVU: 0340273508125859895008"
    check("el lector saca la cuenta de origen del texto del comprobante (no la del destino)",
          comprobante.parsear_texto(texto_cp).get("cuenta_origen") == "CA $ 048-069556582-001"
          and comprobante.cuenta_origen("Destino: CA $ 273-125852351-000") is None,
          comprobante.parsear_texto(texto_cp).get("cuenta_origen"))

    # ── 16/11 · el rubro depende del destino (bug de Petrus, «Austral/varios») ─────────────────
    print("\n16/11 · un rubro que se repite entre destinos («varios») se elige por el destino (§5.12 v1.12)")
    from app.interpretar import _en_el_destino
    varios_obra, varios_austral = m.rubro("Materiales", "Varios"), m.rubro("Varios", "Varios")
    check("el maestro tiene los dos «Varios»: Materiales › Varios (obra, 1.28) y Varios › Varios (estructura, A12.1)",
          varios_obra and varios_austral and (varios_obra.afecta, varios_austral.afecta) == ("obra", "estructura"),
          (varios_obra, varios_austral))
    orellana = Adjunto(url="https://drive.google.com/file/d/ORELLANAVARIOSxxxxxxxxxxx/view", mime="image/jpeg", nombre="o.jpg")
    r, f = leer_con("Austral/varios", adjuntos=[orellana],
                    lector=lector_con(importe=300000, fecha="2026-11-16", razon_social="ORELLANA, MARCELO",
                                      medio_pago="Transferencia", tipo_comprobante="Transferencia"))
    check("«Austral/varios» + la transferencia a ORELLANA, MARCELO ($ 300.000) → Varios › Varios (Austral), no Materiales",
          (f.campos["obra"], f.campos["rubro_1"], f.campos["rubro_2"], f.campos["importe"]) == ("Austral", "Varios", "Varios", 300000)
          and not campos_de(r, "rubro"),
          (f.campos["obra"], f.campos["contratista"], f.campos["rubro_1"], f.campos["rubro_2"], [p.campo for p in r.preguntas]))
    r, f = leer_con("Austral/varios $ 300.000")
    check("«Austral/varios $ 300.000» sin comprobante → Varios › Varios, sin preguntar el rubro",
          (f.campos["rubro_1"], f.campos["rubro_2"]) == ("Varios", "Varios") and not campos_de(r, "rubro"),
          (f.campos["rubro_1"], f.campos["rubro_2"], [(p.campo, p.opciones[:3]) for p in r.preguntas]))
    r, f = leer_con("Moreno/Tucu varios $ 50.000")
    check("«Moreno/Tucu varios» → Materiales › Varios (obra)",
          (f.campos["obra"], f.campos["contratista"], f.campos["rubro_1"], f.campos["rubro_2"])
          == ("Moreno", "Tucu", "Materiales", "Varios"),
          (f.campos["obra"], f.campos["contratista"], f.campos["rubro_1"], f.campos["rubro_2"]))
    original = {"campos": {"tipo": "EGRESO", "obra": "Austral", "contratista": "Marcelo Orellana", "rubro_1": "Materiales",
                           "rubro_2": "Varios", "importe": 300000, "fecha": "2026-11-16", "cuenta": "Banco"},
                "origen_campo": {}, "extras": {}}
    r = interpretar(InterpretarIn(texto="varios", fecha_mensaje="2026-11-17T12:00:00Z", telefono=titular.telefono,
                                  contexto_previo=original), libros={"estudio": libro(), "personal": None})
    f = r.fichas[0]
    check("«corregir M-…» + «varios» en un movimiento de Austral (cargado con Materiales › Varios) → Varios › Varios",
          (f.campos["obra"], f.campos["rubro_1"], f.campos["rubro_2"]) == ("Austral", "Varios", "Varios")
          and not campos_de(r, "rubro"), (f.campos["obra"], f.campos["rubro_1"], f.campos["rubro_2"]))
    r = interpretar(InterpretarIn(fecha_mensaje="2026-11-17T12:00:00Z", telefono=titular.telefono, contexto_previo=original,
                                  respuestas=[Respuesta(ficha=0, campo="rubro", valor="Varios")]),
                    libros={"estudio": libro(), "personal": None})
    check("… y «Varios» como respuesta a «¿Qué rubro?» en esa ficha → Varios › Varios",
          (r.fichas[0].campos["rubro_1"], r.fichas[0].campos["rubro_2"]) == ("Varios", "Varios"),
          (r.fichas[0].campos["rubro_1"], r.fichas[0].campos["rubro_2"]))
    r = interpretar(InterpretarIn(texto="Austral", fecha_mensaje="2026-11-17T12:00:00Z", telefono=titular.telefono,
                                  contexto_previo={**original, "campos": {**original["campos"], "obra": "Moreno"}}),
                    libros={"estudio": libro(), "personal": None})
    check("la ficha anterior con Materiales › Varios en Moreno, corregida a Austral → Varios › Varios",
          (r.fichas[0].campos["obra"], r.fichas[0].campos["rubro_1"], r.fichas[0].campos["rubro_2"])
          == ("Austral", "Varios", "Varios"), (r.fichas[0].campos["obra"], r.fichas[0].campos["rubro_2"]))
    from app import maestros as _maestros
    tucu = _maestros.cargar().contratista("Tucu")  # el que usa interpretar (la caché pudo renovarse en la corrida)
    habitual_antes = (tucu.rubro_1, tucu.rubro_2)
    tucu.rubro_1, tucu.rubro_2 = "Materiales", "Varios"
    try:
        r, f = leer_con("Austral/Tucu $ 1.000")
        check("el habitual de obra (Tucu, Materiales › Varios) pagado en Austral → Varios › Varios",
              (f.campos["rubro_1"], f.campos["rubro_2"]) == ("Varios", "Varios"), (f.campos["rubro_1"], f.campos["rubro_2"]))
    finally:
        tucu.rubro_1, tucu.rubro_2 = habitual_antes
    con_varios = libro(dict(id_mov="M-000001", fecha="2026-11-01", tipo="EGRESO", importe=1000, obra="Moreno",
                            contratista="Tucu", rubro_1="Materiales", rubro_2="Varios", tipo_gasto="obra"))
    r, f = leer_con("Austral/Tucu $ 2.000", estudio=con_varios)
    check("la última vez (Tucu en Moreno, Materiales › Varios), ahora en Austral → Varios › Varios",
          (f.campos["rubro_1"], f.campos["rubro_2"]) == ("Varios", "Varios"), (f.campos["rubro_1"], f.campos["rubro_2"]))
    check("lo que sugiera el LLM pasa por el mismo filtro: Materiales › Varios en Austral → Varios › Varios; en una obra, igual",
          _en_el_destino(varios_obra, "estructura", m) is varios_austral and _en_el_destino(varios_obra, "obra", m) is varios_obra
          and _en_el_destino(m.rubro("Materiales", "Riego"), "estructura", m) is None)
    r, f = leer_con("Moreno/Tucu riego $ 50.000")
    check("«riego» en una obra (Materiales › Riego y Mano de obra › Riego, los dos de obra) → se pregunta con esos dos",
          f.campos["rubro_1"] is None and any(p.campo == "rubro" and sorted(p.opciones) == ["Mano de obra / Riego", "Materiales / Riego"]
                                              for p in r.preguntas),
          (f.campos["rubro_1"], f.campos["rubro_2"], [(p.campo, p.opciones) for p in r.preguntas]))
    r, f = leer_con("Austral/Mathias $ 1.000")
    opciones_austral = [o for p in r.preguntas if p.campo == "rubro" for o in p.opciones]
    check("en Austral, las opciones de «¿Qué rubro?» nunca traen un rubro de obra",
          not any((x := m.rubro_por_nombre(o)) is not None and x.afecta == "obra" for o in opciones_austral), opciones_austral)

    print("\n7/12 · «adelanto» no es parte del nombre (Antilhue, 20/11)")
    r, f = leer_con("Ingreso Antilhue $975000 adelanto")
    check("«Ingreso Antilhue $975000 adelanto» → pregunta por «Antilhue» (no «Antilhue adelanto») y «adelanto» va a la descripción",
          f.extras.get("nuevo_escrito") == "Antilhue" and "adelanto" in (f.campos["descripcion"] or "")
          and any(p.campo == "nuevo" and "«Antilhue»" in p.texto for p in r.preguntas),
          (f.extras.get("nuevo_escrito"), f.campos["descripcion"], [p.texto for p in r.preguntas]))
    r2 = responder(r, ("nuevo", "__obra_nueva__"))
    f2 = r2.fichas[0]
    check("«Obra nueva» → la obra que se da de alta se llama «Antilhue»",
          f2.campos["obra"] == "Antilhue" and (f2.extras.get("obra_nueva") or {}).get("nombre") == "Antilhue",
          (f2.campos["obra"], f2.extras.get("obra_nueva")))
    r, f = leer_con("Ingreso Lennon $500000 anticipo")
    check("con una obra conocida, «Lennon anticipo» ya no es un desconocido: la obra es Lennon y «anticipo» la descripción",
          f.campos["obra"] == "Lennon" and "anticipo" in (f.campos["descripcion"] or "") and not any(p.campo == "nuevo" for p in r.preguntas),
          (f.campos["obra"], f.campos["descripcion"], [p.campo for p in r.preguntas]))
    r, f = leer_con("Moreno/Juan Perez seña $5000")
    check("«Moreno/Juan Perez seña» → el contratista nuevo es «Juan Perez», sin la seña",
          f.campos["contratista"] == "Juan Perez" and "seña" in (f.campos["descripcion"] or ""),
          (f.campos["contratista"], f.campos["descripcion"]))
    r, f = leer_con("Obra Antilhue/ concepto Adelanto $ 1.000")
    check("«Obra Antilhue/ concepto Adelanto» (como lo corrigió Petrus) → «Antilhue», sin rótulos, y la descripción «Adelanto»",
          f.extras.get("nuevo_escrito") == "Antilhue" and f.campos["contratista"] is None and f.campos["descripcion"] == "Adelanto",
          (f.extras.get("nuevo_escrito"), f.campos["contratista"], f.campos["descripcion"]))

    print("\n7/12 · sin comprobante, ¿banco o efectivo? (Petrus, 2/12)")
    r, f = leer_con("Austral/combustible 77000", telefono=petrus.telefono)
    pc = next((p for p in r.preguntas if p.campo == "cuenta"), None)
    check("Petrus, con el importe escrito y sin foto → «¿Salió del banco o en efectivo?», Banco o Efectivo, sin suponer",
          f.campos["cuenta"] is None and pc is not None and pc.opciones == ["Banco", "Efectivo"] and "efectivo" in pc.texto,
          (f.campos["cuenta"], pc))
    r2 = responder(r, ("cuenta", "Efectivo"))
    f2 = r2.fichas[0]
    check("… «Efectivo» → Efectivo / Efectivo, sin más preguntas",
          (f2.campos["cuenta"], f2.campos["medio_pago"]) == ("Efectivo", "Efectivo") and not r2.preguntas and not f2.faltantes,
          (f2.campos["cuenta"], f2.campos["medio_pago"], [p.campo for p in r2.preguntas], f2.faltantes))
    r2 = responder(r, ("cuenta", "Banco"))
    f2 = r2.fichas[0]
    check("… «Banco» → Banco / Transferencia, sin más preguntas",
          (f2.campos["cuenta"], f2.campos["medio_pago"]) == ("Banco", "Transferencia") and not r2.preguntas,
          (f2.campos["cuenta"], f2.campos["medio_pago"], [p.campo for p in r2.preguntas]))
    r, f = leer_con("Ingreso Grigera Galpón $100000", telefono=petrus.telefono)
    check("un ingreso → «¿Entró al banco o en efectivo?»",
          any(p.campo == "cuenta" and p.texto.startswith("¿Entró") for p in r.preguntas), [p.texto for p in r.preguntas])
    r, f = leer_con("Austral/combustible", telefono=petrus.telefono)
    check("sin importe en el texto (la foto viene en camino) → no se pregunta la cuenta: Banco supuesto, como antes",
          f.campos["cuenta"] == "Banco" and not any(p.campo == "cuenta" for p in r.preguntas), (f.campos["cuenta"], [p.campo for p in r.preguntas]))
    r, f = leer_con("Austral/combustible 77000 efectivo", telefono=petrus.telefono)
    check("si lo dice el texto («efectivo») → Efectivo, sin preguntar",
          f.campos["cuenta"] == "Efectivo" and not any(p.campo == "cuenta" for p in r.preguntas), (f.campos["cuenta"], [p.campo for p in r.preguntas]))
    r, f = leer_con("Felipe J/Lennon $70000", telefono=petrus.telefono)
    check("una obra con cuenta habitual (Lennon) → esa, sin preguntar",
          f.campos["cuenta"] == "Pagado por el comitente" and not any(p.campo == "cuenta" for p in r.preguntas), (f.campos["cuenta"], [p.campo for p in r.preguntas]))
    r, f = leer_con("Felipe J/Grigera Galpón", telefono=petrus.telefono, adjuntos=[felipe], lector=claro)
    check("con comprobante → no se pregunta la cuenta", not any(p.campo == "cuenta" for p in r.preguntas), [p.campo for p in r.preguntas])
    r, f = leer_con("Austral/combustible 77000")
    check("Gabriel (el titular) sigue como estaba: Banco supuesto, sin preguntar",
          f.campos["cuenta"] == "Banco" and f.origen_campo.get("cuenta") == "supuesto" and not r.preguntas, (f.campos["cuenta"], [p.campo for p in r.preguntas]))

    print("\nFix del arranque · 1.2 el invariante, sobre todos los casos de este archivo")
    check(f"21/10 · ninguna ficha con la obra resuelta trae la pregunta «obra» ({len(obra_repreguntada)} con problemas)",
          not obra_repreguntada, obra_repreguntada)
    check(f"ninguna ficha devolvió un faltante sin su pregunta ({len(rotas_invariante)} con problemas)",
          not rotas_invariante, rotas_invariante)

    print(f"\n{'TODO OK' if not fallas else str(len(fallas)) + ' FALLAS'}")
    return 1 if fallas else 0


if __name__ == "__main__":
    sys.exit(main())
