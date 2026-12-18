#!/usr/bin/env python3
"""
ETL de limpieza, estandarización y migración histórica 2026 - InnoLab Jamundí.
Lee Cifras Ciudadanos Capacitadas_2026.xlsx, aplica reglas de calidad ISO/IEC 25012,
genera bitácora de auditoría y opcionalmente carga los registros en PostgreSQL 16.

Uso:
  python 02_etl_migracion_2026.py --input "Cifras Ciudadanos Capacitadas_2026.xlsx" --dry-run
  python 02_etl_migracion_2026.py --input "Cifras Ciudadanos Capacitadas_2026.xlsx" --load-db --db-url "postgresql://innolab_admin:CambiarClaveSegura2026!@localhost:5432/innolab_jamundi"
"""

import argparse
import json
import re
import unicodedata
from datetime import date
from pathlib import Path

import pandas as pd

MESES_ES = {
    "enero": 1, "febrero": 2, "marzo": 3, "abril": 4,
    "mayo": 5, "junio": 6, "julio": 7, "agosto": 8,
    "septiembre": 9, "octubre": 10, "noviembre": 11, "diciembre": 12
}

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")


def limpiar_texto(val) -> str | None:
    if pd.isna(val):
        return None
    s = re.sub(r"\s+", " ", str(val).replace("\n", " ").replace("\r", " ")).strip()
    return s if s else None


def normalizar_nombre(val) -> str | None:
    s = limpiar_texto(val)
    if not s:
        return None
    return " ".join(w.capitalize() if len(w) > 2 else w.lower() for w in s.split(" "))


def normalizar_correo(val) -> tuple[str | None, bool]:
    s = limpiar_texto(val)
    if not s:
        return None, False
    s_low = s.lower()
    if EMAIL_RE.match(s_low):
        return s_low, False
    return None, True  # Correo inválido descartado y registrado en auditoría


def normalizar_telefono(val) -> tuple[str | None, bool]:
    if pd.isna(val):
        return None, False
    s = limpiar_texto(val)
    if not s:
        return None, False
    if s.endswith(".0"):
        s = s[:-2]
    digits = re.sub(r"\D", "", s)
    if len(digits) == 10 and digits.startswith("3"):
        return digits, (digits != s)
    return None, True  # Teléfono inválido


def normalizar_sexo(val) -> str:
    s = limpiar_texto(val)
    if not s:
        return "No informa"
    low = s.lower()
    if low in ("hombre", "masculino"):
        return "Hombre"
    if low in ("mujer", "femenino"):
        return "Mujer"
    if "trans" in low and "mujer" in low:
        return "Mujer transgénero"
    if "trans" in low and "hombre" in low:
        return "Hombre transgénero"
    return "No informa"


def normalizar_rango_edad(val) -> str:
    s = limpiar_texto(val)
    if not s:
        return "No informa"
    low = s.lower()
    if "menor" in low or "9" in low:
        return "Menores de 9 años"
    if "10" in low and "13" in low:
        return "10 a 13 años"
    if ("14" in low or "16" in low) and "18" in low:
        return "14 a 18 años"
    if ("19" in low or "20" in low) and "30" in low:
        return "19 a 30 años"
    if "31" in low and "45" in low:
        return "31 a 45 años"
    if "46" in low and "55" in low:
        return "46 a 55 años"
    if "56" in low or "55 en adelante" in low or "adelante" in low:
        return "56 años en adelante"
    return "No informa"


def normalizar_grupo(val) -> str:
    s = limpiar_texto(val)
    if not s:
        return "Otro / No informa"
    low = s.lower()
    if "ningun" in low:
        return "Ninguna de las anteriores"
    if "negra" in low or "afro" in low or "raizal" in low:
        return "Comunidades Negras, Afrocolombiana, Raizal y Palenquera"
    if "indígena" in low or "indigena" in low:
        return "Comunidades Indígenas"
    if "victima" in low or "víctima" in low or "desplazad" in low:
        return "Población víctima del conflicto armado"
    if "líder" in low or "lider" in low or "junta" in low:
        return "Líderes sociales y/o Juntas de Acción Comunal"
    if "emprendedor" in low:
        return "Emprendedores"
    if "campesin" in low:
        return "Grupos Campesinos"
    if "artístic" in low or "artistic" in low:
        return "Grupos artísticos"
    if "madre" in low:
        return "Madre cabeza de familia / comunitaria"
    return "Otro / No informa"


def parsear_fecha_mes_dia(mes_val, dia_val, anio: int = 2026) -> str:
    m_str = (limpiar_texto(mes_val) or "").lower()
    mes = MESES_ES.get(m_str, 1)
    try:
        dia = int(float(dia_val))
        if not (1 <= dia <= 31):
            dia = 1
    except (ValueError, TypeError):
        dia = 1
    while dia > 28:
        try:
            return date(anio, mes, dia).isoformat()
        except ValueError:
            dia -= 1
    return date(anio, mes, dia).isoformat()


def parsear_fecha_libre(fecha_val, anio: int = 2026) -> str:
    s = (limpiar_texto(fecha_val) or "").lower()
    mes = 1
    for nombre_mes, num_mes in MESES_ES.items():
        if nombre_mes in s:
            mes = num_mes
            break
    m_dia = re.search(r"\b(\d{1,2})\b", s)
    dia = int(m_dia.group(1)) if m_dia else 1
    while dia > 28:
        try:
            return date(anio, mes, dia).isoformat()
        except ValueError:
            dia -= 1
    return date(anio, mes, dia).isoformat()


def quitar_tildes(s: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c)
    )


def ejecutar_etl(input_path: str, out_dir: str = "etl_salida") -> dict:
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    auditoria = {
        "archivo_origen": input_path,
        "filas_vacias_descartadas": 0,
        "correos_invalidos_nulificados": 0,
        "telefonos_invalidos_nulificados": 0,
        "duplicados_bloqueados": 0,
        "registros_pendientes_completar": 0,
        "hojas_nominales": {},
        "hojas_agregadas": {},
    }

    sheet_config = [
        ("SENA", "SENA", "Profe SENA", "Unnamed: 12", "Teléfono", None),
        ("Cifras LAB", "CIFRAS_LAB", None, "¿A cuál comunidad y/o grupo perteneces?", "Teléfono", None),
        ("Rumbo Joven", "RUMBO_JOVEN", None, None, "Unnamed: 9", None),
        ("Dependencias", "DEPENDENCIAS", None, None, "Unnamed: 8", "Dependencia"),
    ]

    registros_nominales = []
    claves_curso_persona = set()

    for hoja, cod_prog, col_prof, col_grupo, col_tel, col_dep in sheet_config:
        df_raw = pd.read_excel(input_path, sheet_name=hoja)
        vacias = int(df_raw.isna().all(axis=1).sum())
        auditoria["filas_vacias_descartadas"] += vacias
        df = df_raw.dropna(how="all").copy()

        cargados = 0
        dups_hoja = 0

        for _, row in df.iterrows():
            curso = limpiar_texto(row.get("CURSO"))
            nombre = normalizar_nombre(row.get("Nombre completo"))
            if not curso or not nombre:
                continue

            correo, bad_email = normalizar_correo(row.get("Correo electrónico"))
            if bad_email:
                auditoria["correos_invalidos_nulificados"] += 1

            tel, bad_tel = normalizar_telefono(row.get(col_tel)) if col_tel and col_tel in df.columns else (None, False)
            if bad_tel:
                auditoria["telefonos_invalidos_nulificados"] += 1

            clave_persona = correo if correo else quitar_tildes(nombre).lower()
            clave_asistencia = (cod_prog, quitar_tildes(curso).lower(), clave_persona)

            if clave_asistencia in claves_curso_persona:
                auditoria["duplicados_bloqueados"] += 1
                dups_hoja += 1
                continue
            claves_curso_persona.add(clave_asistencia)

            sede = limpiar_texto(row.get("LAB")) or "Externo"
            fecha = parsear_fecha_mes_dia(row.get("Mes"), row.get("Día"))
            horas = float(row.get("Horas")) if pd.notna(row.get("Horas")) and float(row.get("Horas")) > 0 else 2.0
            instructor = limpiar_texto(row.get(col_prof)) if col_prof and col_prof in df.columns else None
            barrio = normalizar_nombre(row.get("Barrio")) if "Barrio" in df.columns else None
            dep = limpiar_texto(row.get(col_dep)) if col_dep and col_dep in df.columns else None
            sexo = normalizar_sexo(row.get("SEXO")) if "SEXO" in df.columns else "No informa"
            rango = normalizar_rango_edad(row.get("Rango de edad")) if "Rango de edad" in df.columns else "No informa"
            grupo = normalizar_grupo(row.get(col_grupo)) if col_grupo and col_grupo in df.columns else "Otro / No informa"

            # Si falta correo o teléfono en programas ciudadanos, se marca como pendiente de completar
            completo = bool(correo and (tel or cod_prog == "DEPENDENCIAS"))
            estado = "completo" if completo else "pendiente_completar"
            if not completo:
                auditoria["registros_pendientes_completar"] += 1

            registros_nominales.append({
                "programa_codigo": cod_prog,
                "nombre_curso": curso,
                "sede": sede,
                "instructor": instructor,
                "fecha_inicio": fecha,
                "horas": horas,
                "clave_dedup": clave_persona,
                "nombre_completo": nombre,
                "correo": correo,
                "telefono": tel,
                "barrio": barrio,
                "dependencia": dep,
                "sexo": sexo,
                "rango_edad": rango,
                "grupo_poblacional": grupo,
                "estado_registro": estado,
            })
            cargados += 1

        auditoria["hojas_nominales"][hoja] = {
            "filas_leidas": len(df),
            "cargados_limpios": cargados,
            "duplicados_bloqueados": dups_hoja,
        }

    # Hojas agregadas: Itinerante y Actividades_Promoción
    registros_agregados = []
    for hoja, cod_prog, col_titulo in [
        ("Itinerante", "ITINERANTE", "Capacitación"),
        ("Actividades_Promoción", "PROMOCION", "Actividad"),
    ]:
        df = pd.read_excel(input_path, sheet_name=hoja).dropna(how="all")
        total_imp = 0
        for _, row in df.iterrows():
            titulo = limpiar_texto(row.get(col_titulo))
            cant = int(row.get("Cantidad Impactada", 0))
            if not titulo or cant <= 0:
                continue
            registros_agregados.append({
                "programa_codigo": cod_prog,
                "nombre_curso": titulo,
                "sede": "Externo",
                "instructor": limpiar_texto(row.get("Gestor Digital")),
                "fecha_inicio": parsear_fecha_libre(row.get("Fecha")),
                "jornada": limpiar_texto(row.get("Hora")),
                "lugar_detalle": limpiar_texto(row.get("Lugar")),
                "horas": float(row.get("Horas", 2)),
                "cantidad_impactada": cant,
            })
            total_imp += cant
        auditoria["hojas_agregadas"][hoja] = {
            "jornadas": len(df),
            "personas_impactadas": total_imp,
        }

    df_nom = pd.DataFrame(registros_nominales)
    df_agg = pd.DataFrame(registros_agregados)

    df_nom.to_csv(Path(out_dir) / "nominales_limpios_2026.csv", index=False, encoding="utf-8-sig")
    df_agg.to_csv(Path(out_dir) / "agregados_limpios_2026.csv", index=False, encoding="utf-8-sig")

    auditoria["resumen_final_conciliado"] = {
        "total_asistencias_nominales_limpias": len(df_nom),
        "total_ciudadanos_nominales": int((df_nom["programa_codigo"] != "DEPENDENCIAS").sum()),
        "total_funcionarios_nominales": int((df_nom["programa_codigo"] == "DEPENDENCIAS").sum()),
        "total_ciudadanos_agregados": int(df_agg["cantidad_impactada"].sum()),
        "gran_total_ciudadanos_2026": int((df_nom["programa_codigo"] != "DEPENDENCIAS").sum() + df_agg["cantidad_impactada"].sum()),
        "gran_total_general_2026": int(len(df_nom) + df_agg["cantidad_impactada"].sum()),
    }

    with open(Path(out_dir) / "auditoria_etl_2026.json", "w", encoding="utf-8") as f:
        json.dump(auditoria, f, ensure_ascii=False, indent=2)

    return auditoria


def cargar_en_postgresql(db_url: str, out_dir: str = "etl_salida") -> None:
    import psycopg2

    df_nom = pd.read_csv(Path(out_dir) / "nominales_limpios_2026.csv")
    df_agg = pd.read_csv(Path(out_dir) / "agregados_limpios_2026.csv")

    conn = psycopg2.connect(db_url)
    cur = conn.cursor()
    try:
        # Mapas de catálogos
        cur.execute("SELECT codigo, id_programa FROM cat_programas_linea")
        prog_map = dict(cur.fetchall())
        cur.execute("SELECT nombre, id_sede FROM cat_sedes")
        sede_map = dict(cur.fetchall())
        cur.execute("SELECT nombre, id_sexo FROM cat_sexo")
        sexo_map = dict(cur.fetchall())
        cur.execute("SELECT etiqueta, id_rango_edad FROM cat_rangos_edad")
        edad_map = dict(cur.fetchall())
        cur.execute("SELECT nombre, id_grupo FROM cat_grupos_poblacionales")
        grupo_map = dict(cur.fetchall())

        for _, r in df_nom.iterrows():
            id_prog = prog_map[r["programa_codigo"]]
            id_sede = sede_map.get(r["sede"], sede_map["Externo"])
            lugar = r["sede"]

            cur.execute("""
                INSERT INTO cursos_jornadas (id_programa, id_sede, nombre_curso, instructor, fecha_inicio, jornada, lugar_detalle, horas)
                VALUES (%s, %s, %s, %s, %s, 'Única', %s, %s)
                ON CONFLICT (id_programa, nombre_curso, fecha_inicio, jornada, lugar_detalle)
                DO UPDATE SET horas = EXCLUDED.horas
                RETURNING id_curso
            """, (id_prog, id_sede, r["nombre_curso"], None if pd.isna(r["instructor"]) else r["instructor"],
                  r["fecha_inicio"], lugar, r["horas"]))
            id_curso = cur.fetchone()[0]

            cur.execute("""
                INSERT INTO participantes (
                    nombre_completo, correo, telefono, barrio, dependencia,
                    id_sexo, id_rango_edad, id_grupo_poblacional, clave_dedup, datos_completos
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (clave_dedup)
                DO UPDATE SET actualizado_en = NOW()
                RETURNING id_participante
            """, (
                r["nombre_completo"],
                None if pd.isna(r["correo"]) else r["correo"],
                None if pd.isna(r["telefono"]) else str(int(r["telefono"])) if isinstance(r["telefono"], float) else str(r["telefono"]),
                None if pd.isna(r["barrio"]) else r["barrio"],
                None if pd.isna(r["dependencia"]) else r["dependencia"],
                sexo_map.get(r["sexo"], sexo_map["No informa"]),
                edad_map.get(r["rango_edad"], edad_map["No informa"]),
                grupo_map.get(r["grupo_poblacional"], grupo_map["Otro / No informa"]),
                r["clave_dedup"],
                r["estado_registro"] == "completo",
            ))
            id_part = cur.fetchone()[0]

            cur.execute("""
                INSERT INTO asistencias (id_curso, id_participante, tipo_ingreso, estado_registro)
                VALUES (%s, %s, 'inscripcion_previa', %s)
                ON CONFLICT (id_curso, id_participante) DO NOTHING
            """, (id_curso, id_part, r["estado_registro"]))

        for _, r in df_agg.iterrows():
            id_prog = prog_map[r["programa_codigo"]]
            id_sede = sede_map["Externo"]
            cur.execute("""
                INSERT INTO cursos_jornadas (id_programa, id_sede, nombre_curso, instructor, fecha_inicio, jornada, lugar_detalle, horas)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (id_programa, nombre_curso, fecha_inicio, jornada, lugar_detalle)
                DO UPDATE SET horas = EXCLUDED.horas
                RETURNING id_curso
            """, (id_prog, id_sede, r["nombre_curso"], None if pd.isna(r["instructor"]) else r["instructor"],
                  r["fecha_inicio"], 'Única' if pd.isna(r["jornada"]) else r["jornada"],
                  None if pd.isna(r["lugar_detalle"]) else r["lugar_detalle"], r["horas"]))
            id_curso = cur.fetchone()[0]

            cur.execute("""
                INSERT INTO reportes_agregados (id_curso, cantidad_impactada)
                VALUES (%s, %s)
                ON CONFLICT (id_curso) DO UPDATE SET cantidad_impactada = EXCLUDED.cantidad_impactada
            """, (id_curso, int(r["cantidad_impactada"])))

        conn.commit()
        print("Carga en PostgreSQL completada con éxito.")
    finally:
        cur.close()
        conn.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="ETL InnoLab Jamundí 2026")
    parser.add_argument("--input", required=True, help="Ruta del archivo Excel de 2026")
    parser.add_argument("--out-dir", default="etl_salida", help="Directorio de salida CSV/JSON")
    parser.add_argument("--dry-run", action="store_true", help="Solo limpia y genera auditoría sin conectar a BD")
    parser.add_argument("--load-db", action="store_true", help="Carga los datos limpios en PostgreSQL")
    parser.add_argument("--db-url", help="Cadena de conexión PostgreSQL (psycopg2)")
    args = parser.parse_args()

    res = ejecutar_etl(args.input, args.out_dir)
    print(json.dumps(res, ensure_ascii=False, indent=2))

    if args.load_db and not args.dry_run:
        if not args.db_url:
            raise ValueError("Debe especificar --db-url al usar --load-db")
        cargar_en_postgresql(args.db_url, args.out_dir)
