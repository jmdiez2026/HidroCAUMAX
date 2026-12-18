"""Motor central provisional, basado en candidatos v8 y CSV SNCZI.
No utiliza CN. Las alternativas ambiguas requieren supervisión por defecto.
"""
import csv, math
from pathlib import Path
with Path(__file__).with_name("snczi_p0.csv").open(encoding="utf-8",newline="") as f:
    FILAS=[dict(r,p0=[float(r[g]) for g in "ABCD"]) for r in csv.DictReader(f,delimiter=";")]
if len(FILAS)!=178 or len({r["id"] for r in FILAS})!=178:
    raise ValueError("Tabla SNCZI incompleta o duplicada")
if any(not math.isfinite(v) or v<0 for r in FILAS for v in r["p0"]):
    raise ValueError("P0 inválido")
MAPA={
"101":"11100 11210 11220 12110 12120","102":"14100","104":"12200 12100 11200","105":"14220 11220","106":"51220 51210","111":"12100 12120","112":"14220 14200","121":"13300 11200","122":"14100 33300","132":"13100","133":"13200","140":"12200","141":"12210","142":"12200","143":"12200 11100 11200","144":"12200 33300","145":"12220","200":"21100 21200 24100","210":"21100 21210 21300","222":"22221 22210","223":"22210 22222 22223","224":"22210 22223","231":"22100","232":"22300","241":"22200 24100","280":"21100 21210 21220","290":"23100","300":"32100 32110 32111 32112 32121","301":"32122 23100 32100 32311 32312 32400","302":"23100 24400 24410 24420","310":"31100 31200 31300 32400","312":"31120 31140 31150","313":"31110 31140 31160","316":"31200 31210 31220","320":"32210 32220 32311 32312 32320","330":"33120 33200 33220 33300 33310","331":"33320 33330 33110","335":"33500","351":"33200 33210","354":"33230","400":"41100 41200 42100 42300","412":"41200","421":"42100","423":"42200","500":"51100 51210 51220 52100 52200","511":"51110","513":"51210 52100","514":"51220","515":"51120","522":"52200","523":"52300","999":""}
MAPA.update({str(i):"24212 24222 24230" for i in range(251,261)})
AGRICOLAS={"200","210","222","223","224","241","280"}|{str(i) for i in range(251,261)}
PREFERENTES_V6={"111":[6],"112":[19],"143":[10],"300":[118,119],"301":[132,133],"302":[67,68],"320":[137],"330":[155,156]}
REGLAS_V4={
"111":{"industrial":[6,9],"granja":[7]},"112":{"deportivo_general":[19],"deportivo_otro":[21]},"122":{"verde":[18],"vegetacion_escasa":[155,156]},"143":{"pavimentado":[10]},"144":{"pavimentado":[10],"vegetacion_escasa":[155,156]},
"200":{"cereal":[22,23,24],"hortaliza":[26,27,28],"regadio_herbaceo":[34,35,36]},"210":{"cereal":[22,23,24],"hortaliza":[26,27,28],"regadio_herbaceo":[34,35,36],"arroz":[38]},
"241":{"frutal":[45,46],"asociacion_anual_permanente":[69,70]},"300":{"natural":[118,119],"alpino":[120,121],"mediterraneo":[132,133],"oceanico":[130,131]},"301":{"pastizal_mediterraneo":[132,133],"matorral_denso":[138],"matorral_poco_denso":[139]},"302":{"prado_arbolado":[67,68],"dehesa":[102,103]},"320":{"brezal":[135],"fayal_brezal":[136],"denso":[138],"poco_denso":[139],"xerofilo_macaronesico":[140]},"330":{"rambla":[148],"roquedo":[149],"afloramiento":[151,152],"vegetacion_escasa":[155,156]},"400":{"humedal":[164],"turbera":[165],"marisma":[166],"intermareal":[168]}}
PREFERENTES={"200":"24230","210":"21210","222":"22221","223":"22223","224":"22210","241":"24120","280":"21210"}
def resolver(codigo,pendiente,laboreo=None,atributos=(),usos=(),incendio_confirmado=False,componente_sellado=False,bosque_ordinario=False,regimen_asociacion=None,contexto=None,subsidiaria=False):
    c=str(codigo); a=set(map(int,atributos)); u=set(map(int,usos))
    if not math.isfinite(pendiente) or pendiente<0: raise ValueError("Pendiente inválida")
    if laboreo not in (None,"R","N"): raise ValueError("Laboreo inválido")
    if regimen_asociacion not in (None,"secano","regadio","mixto"): raise ValueError("Régimen inválido")
    def revision(m): return dict(estado="revision",motivo=m,p0=None,filas=[],clc=[],intervalo=None)
    if c not in MAPA or c=="999": return revision("Cobertura desconocida")
    codes=MAPA[c].split(); ids=None; regla="Candidatos v8"; fallback=False
    reg=regimen_asociacion or ("secano" if 31 in a else "regadio" if 32 in a else None)
    if {31,32}<=a or (31 in a and reg!="secano") or (32 in a and reg!="regadio"): return revision("Régimen contradictorio")
    if 47 in a:
        if not incendio_confirmado: return revision("Confirmar incendio")
        codes=["33400"]; regla="Incendio confirmado"
    elif len(a & {28,38,40,41,42,45})>1: return revision("Atributos especiales simultáneos")
    elif (42 in a or 1600 in u) and c in {"290","300","301","302","310","312","313","316"}: codes=["24400","24410","24420"]; regla="Dehesa"
    elif 41 in a and c in {"310","312","313"}: codes=["31150"]; regla="Ribera"
    elif 40 in a and c in {"312","313"}: codes=["31130"]; regla="Plantación"
    elif 38 in a: ids=[29,30,65,66]; regla="Abandono candidato"
    elif 45 in a and c in {"310","312","313","316","320","330"}: ids=[142]; regla="Claras de bosque"
    elif 28 in a and c.startswith("1"): codes=["13300"]; regla="Construcción"
    elif a & {28,29,37,38,40,41,42,45}: return revision("Atributo especial requiere supervisión")
    elif contexto is not None:
        if contexto not in REGLAS_V4.get(c,{}): raise ValueError("Contexto no admitido")
        if (reg=="secano" and contexto in {"regadio_herbaceo","arroz"}) or (reg=="regadio" and contexto in {"cereal","hortaliza"}): return revision("Contexto contradictorio")
        ids=REGLAS_V4[c][contexto]; regla="Contexto confirmado"
    elif c in {"101","104","105","331"}: codes=[{"101":"11100","104":"12200","105":"51210","331":"33110"}[c]]; regla="Analogía hidrológica provisional"
    elif c in {"310","312"} and not a and not u: codes=["31100","31200","31300"] if c=="310" else ["31120","31140"]; regla="Bosque ordinario provisional"
    elif bosque_ordinario and c in {"313","316"}: codes=["31110" if c=="313" else "31200"]
    elif componente_sellado and c=="143": codes=["12200"]
    elif c=="290": ids=[63,64]
    elif c in AGRICOLAS:
        if 251<=int(c)<=260:
            if reg: codes=[{"secano":"24212","regadio":"24222","mixto":"24230"}[reg]]
            elif subsidiaria: codes=["24212"]; fallback=True
        elif c in {"222","223","224"} and reg in {"secano","regadio"}: codes=["22210" if reg=="secano" else {"222":"22221","223":"22223","224":"22220"}[c]]
        elif c in {"200","210","280"} and reg=="regadio": codes=["21210"]
        elif c in {"200","210","280"} and reg=="secano": ids=[26,27,28] if c=="280" else [22,23,24,26,27,28]
        elif not reg and subsidiaria: codes=[PREFERENTES[c]]; fallback=True
    banda="<3%" if pendiente<3 else "≥3%"
    def seleccionar(codes,ids):
        return [r for r in FILAS if (int(r["id"].split("-")[-1]) in ids if ids is not None else r["clc"] in codes) and r["pendiente"] in ("Toda",banda) and (laboreo is None or r["laboreo"] in ("—","R/N",laboreo))]
    rows=seleccionar(codes,ids)
    vs={tuple(r["p0"]) for r in rows}
    intervalo=[[min(v[i] for v in vs),max(v[i] for v in vs)] for i in range(4)] if vs else None
    alternativas=[r["id"] for r in rows]
    if len(vs)>1 and subsidiaria and c in PREFERENTES_V6 and not a and not u and contexto is None:
        rows=seleccionar([],PREFERENTES_V6[c]); fallback=True
    if len({tuple(r["p0"]) for r in rows})>1 and subsidiaria and c in AGRICOLAS and rows and not a & {28,38,40,41,42,45,47}:
        rows=[min(rows,key=lambda r:(sum(r["p0"]),r["id"]))]; fallback=True
    vectors={tuple(r["p0"]) for r in rows}
    p=list(next(iter(vectors))) if len(vectors)==1 else None
    return dict(estado=("subsidiaria" if fallback else "p0_univoco_provisional") if p is not None else "revision",p0=p,filas=[r["id"] for r in rows],clc=sorted({r["clc"] for r in rows}),intervalo=intervalo,alternativas=alternativas,regla=regla)
