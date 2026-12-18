"""Selección supervisada de filas SNCZI, independiente de la interfaz QGIS.
No modifica la tabla de referencia ni asigna automáticamente datos desconocidos.
"""
def opciones(resultado, filas_snczi, pendiente, laboreo=None):
    import math
    if not math.isfinite(pendiente) or pendiente < 0:
        raise ValueError("Pendiente inválida")
    if laboreo not in (None, "R", "N"):
        raise ValueError("Laboreo inválido")
    ids=set(resultado.get("filas", []))
    banda="<3%" if pendiente < 3 else "≥3%"
    return [dict(f) for f in filas_snczi if f["id"] in ids
            and f["pendiente"] in ("Toda", banda)
            and (laboreo is None or f["laboreo"] in ("—","R/N",laboreo))]

def confirmar(resultado, filas_snczi, pendiente, fila_id, justificacion, laboreo=None):
    if not justificacion.strip():
        raise ValueError("Indique la justificación de la clasificación")
    candidatas=opciones(resultado, filas_snczi, pendiente, laboreo)
    elegidas=[f for f in candidatas if f["id"]==fila_id]
    if len(elegidas)!=1:
        raise ValueError("Fila no admisible para esta cobertura y condiciones")
    f=elegidas[0]
    return dict(resultado, estado="supervisada", p0=list(f["p0"]),
                filas=[f["id"]], clc=[f["clc"]],
                justificacion=justificacion, alternativas=[x["id"] for x in candidatas],
                intervalo_previo=resultado.get("intervalo"),
                intervalo=[[v,v] for v in f["p0"]])

def guardar_decision(proyecto, clave, decision):
    import json
    if decision.get("estado")!="supervisada":
        raise ValueError("Solo se guardan decisiones confirmadas")
    if not clave:
        raise ValueError("Se requiere clave de cuenca y cobertura")
    if not proyecto.writeEntry("HidroCAUMAX/SIOSE", clave, json.dumps(decision,ensure_ascii=False)):
        raise RuntimeError("No se pudo guardar la decisión en el proyecto")

def leer_decision(proyecto, clave):
    import json
    valor, ok=proyecto.readEntry("HidroCAUMAX/SIOSE",clave,"")
    return json.loads(valor) if ok and valor else None
