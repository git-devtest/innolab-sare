"""
API Interna de Gestión de Asistencia y Reportes Estadísticos - InnoLab Jamundí
Stack: Python 3.12 + FastAPI + Pydantic v2 + PostgreSQL 16 + Pandas/OpenPyXL
Autor: Jhon Harold Hincapie Marulanda - Oficina TIC Alcaldía Municipal de Jamundí
"""

import io
import json
import os
import re
import unicodedata
from datetime import date, datetime
from typing import Literal, Optional

import pandas as pd
import psycopg2
from fastapi import Depends, FastAPI, Header, HTTPException, Query, status
from pathlib import Path
from fastapi.responses import FileResponse, StreamingResponse
from psycopg2.extras import RealDictCursor
from pydantic import BaseModel, Field, field_validator

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql://innolab_admin:CambiarClaveSegura2026!@localhost:5432/innolab_jamundi",
)

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
PHONE_RE = re.compile(r"^3\d{9}$")

app = FastAPI(
    title="API InnoLab Jamundí - Gestión de Asistencia y Reportes",
    description=(
        "Sistema interno de la Oficina TIC de la Alcaldía Municipal de Jamundí para "
        "centralizar cursos, validar asistencias en origen y emitir reportes mensuales "
        "y requerimientos de entes de control."
    ),
    version="1.0.0",
)


# ------------------------------------------------------------------------------
# Utilidades de conexión, limpieza y auditoría
# ------------------------------------------------------------------------------
def get_db():
    conn = psycopg2.connect(DATABASE_URL, cursor_factory=RealDictCursor)
    try:
        yield conn
    finally:
        conn.close()


def exigir_rol(roles_permitidos: tuple[str, ...]):
    """Control de acceso por rol vía cabecera (en producción integrar con JWT)."""
    def _checker(x_user_role: str = Header(default="coordinador", alias="X-User-Role")):
        if x_user_role not in roles_permitidos:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Rol '{x_user_role}' no autorizado. Se requiere: {roles_permitidos}",
            )
        return x_user_role
    return _checker


def quitar_tildes(texto: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFKD", texto) if not unicodedata.combining(c)
    )


def normalizar_nombre(texto: str) -> str:
    limpio = re.sub(r"\s+", " ", texto).strip()
    return " ".join(w.capitalize() if len(w) > 2 else w.lower() for w in limpio.split(" "))


def registrar_auditoria(cur, tabla: str, id_reg: str, accion: str, detalle: dict):
    cur.execute(
        """
        INSERT INTO auditoria_cambios (tabla_afectada, id_registro, accion, detalle_json)
        VALUES (%s, %s, %s, %s::jsonb)
        """,
        (tabla, str(id_reg), accion, json.dumps(detalle, ensure_ascii=False, default=str)),
    )


# ------------------------------------------------------------------------------
# Esquemas Pydantic v2 (Validación estricta en origen - ISO/IEC 25012)
# ------------------------------------------------------------------------------
class CursoCreate(BaseModel):
    programa_codigo: Literal["SENA", "CIFRAS_LAB", "RUMBO_JOVEN", "DEPENDENCIAS", "ITINERANTE", "PROMOCION"]
    sede_nombre: Literal["LAB San Pedro", "LAB Ciro Velasco", "Virtual", "Externo"] = "LAB San Pedro"
    nombre_curso: str = Field(..., min_length=4, max_length=200)
    instructor: Optional[str] = Field(default=None, max_length=120)
    fecha_inicio: date
    jornada: Optional[str] = Field(default=None, max_length=40)
    lugar_detalle: Optional[str] = Field(default=None, max_length=200)
    horas: float = Field(..., gt=0, le=500)

    @field_validator("nombre_curso", "instructor", "jornada", "lugar_detalle", mode="before")
    @classmethod
    def strip_text(cls, v):
        if v is None:
            return None
        v_clean = re.sub(r"\s+", " ", str(v)).strip()
        return v_clean or None


class AsistenciaRegistroIn(BaseModel):
    id_curso: int = Field(..., gt=0)
    nombre_completo: str = Field(..., min_length=4, max_length=160)
    correo: Optional[str] = Field(default=None, max_length=150)
    telefono: Optional[str] = Field(default=None, max_length=15)
    barrio: Optional[str] = Field(default=None, max_length=120)
    dependencia: Optional[str] = Field(default=None, max_length=150)
    sexo: Literal[
        "Hombre", "Mujer", "Mujer transgénero", "Hombre transgénero", "No binario", "No informa"
    ] = "No informa"
    rango_edad: Literal[
        "Menores de 9 años", "10 a 13 años", "14 a 18 años", "19 a 30 años",
        "31 a 45 años", "46 a 55 años", "56 años en adelante", "No informa"
    ] = "No informa"
    grupo_poblacional: str = "Otro / No informa"
    tipo_ingreso: Literal["inscripcion_previa", "presencial_rapido"] = "inscripcion_previa"

    @field_validator("nombre_completo")
    @classmethod
    def validar_nombre(cls, v: str) -> str:
        return normalizar_nombre(v)

    @field_validator("correo", mode="before")
    @classmethod
    def validar_correo(cls, v):
        if v is None or str(v).strip() == "":
            return None
        s = str(v).strip().lower()
        if not EMAIL_RE.match(s):
            raise ValueError("Formato de correo electrónico inválido.")
        return s

    @field_validator("telefono", mode="before")
    @classmethod
    def validar_telefono(cls, v):
        if v is None or str(v).strip() == "":
            return None
        digits = re.sub(r"\D", "", str(v))
        if not PHONE_RE.match(digits):
            raise ValueError("El teléfono debe ser un celular colombiano válido de 10 dígitos (inicia en 3).")
        return digits


class CompletarParticipanteIn(BaseModel):
    correo: Optional[str] = Field(default=None, max_length=150)
    telefono: Optional[str] = Field(default=None, max_length=15)
    barrio: Optional[str] = Field(default=None, max_length=120)
    sexo: Optional[str] = None
    rango_edad: Optional[str] = None
    grupo_poblacional: Optional[str] = None

    @field_validator("correo", mode="before")
    @classmethod
    def check_email(cls, v):
        if v is None or str(v).strip() == "":
            return None
        s = str(v).strip().lower()
        if not EMAIL_RE.match(s):
            raise ValueError("Formato de correo electrónico inválido.")
        return s

    @field_validator("telefono", mode="before")
    @classmethod
    def check_phone(cls, v):
        if v is None or str(v).strip() == "":
            return None
        digits = re.sub(r"\D", "", str(v))
        if not PHONE_RE.match(digits):
            raise ValueError("El teléfono debe tener 10 dígitos e iniciar en 3.")
        return digits


# ------------------------------------------------------------------------------
# Endpoints operativos
# ------------------------------------------------------------------------------
@app.get("/", include_in_schema=False)
def servir_frontend():
    index_path = Path(__file__).parent / "index.html"
    if not index_path.exists():
        raise HTTPException(status_code=404, detail="Archivo index.html no encontrado.")
    return FileResponse(index_path)


@app.get("/cursos", tags=["Cursos"])
def listar_cursos(
    limite: int = Query(default=100, ge=1, le=500),
    conn=Depends(get_db),
):
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT c.id_curso, c.nombre_curso, c.fecha_inicio, c.horas,
                   p.codigo AS linea_programa, s.nombre AS sede
            FROM cursos_jornadas c
            JOIN cat_programas_linea p ON p.id_programa = c.id_programa
            LEFT JOIN cat_sedes s ON s.id_sede = c.id_sede
            WHERE p.tipo_registro = 'nominal'
            ORDER BY c.fecha_inicio DESC, c.id_curso DESC
            LIMIT %s
            """,
            (limite,),
        )
        rows = cur.fetchall()
    return {"total": len(rows), "cursos": rows}


@app.get("/health", tags=["Sistema"])
def health_check(conn=Depends(get_db)):
    with conn.cursor() as cur:
        cur.execute("SELECT NOW() AS hora_servidor")
        row = cur.fetchone()
    return {"estado": "ok", "servicio": "innolab-api", "hora_bd": row["hora_servidor"]}


@app.get("/catalogos", tags=["Catálogos"])
def obtener_catalogos(conn=Depends(get_db)):
    with conn.cursor() as cur:
        cur.execute("SELECT id_programa, codigo, nombre, tipo_registro, poblacion_meta FROM cat_programas_linea WHERE activo = TRUE")
        programas = cur.fetchall()
        cur.execute("SELECT id_sede, nombre, modalidad FROM cat_sedes")
        sedes = cur.fetchall()
        cur.execute("SELECT id_sexo, nombre FROM cat_sexo")
        sexos = cur.fetchall()
        cur.execute("SELECT id_rango_edad, etiqueta FROM cat_rangos_edad ORDER BY orden")
        edades = cur.fetchall()
        cur.execute("SELECT id_grupo, nombre FROM cat_grupos_poblacionales")
        grupos = cur.fetchall()
    return {
        "programas": programas,
        "sedes": sedes,
        "sexos": sexos,
        "rangos_edad": edades,
        "grupos_poblacionales": grupos,
    }


@app.post("/cursos", status_code=status.HTTP_201_CREATED, tags=["Cursos"])
def crear_curso(
    payload: CursoCreate,
    rol: str = Depends(exigir_rol(("coordinador", "gestor_digital"))),
    conn=Depends(get_db),
):
    with conn.cursor() as cur:
        cur.execute("SELECT id_programa FROM cat_programas_linea WHERE codigo = %s", (payload.programa_codigo,))
        prog = cur.fetchone()
        cur.execute("SELECT id_sede FROM cat_sedes WHERE nombre = %s", (payload.sede_nombre,))
        sede = cur.fetchone()
        lugar = payload.lugar_detalle or payload.sede_nombre

        try:
            cur.execute(
                """
                INSERT INTO cursos_jornadas (id_programa, id_sede, nombre_curso, instructor, fecha_inicio, jornada, lugar_detalle, horas)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id_curso, vigencia_anio
                """,
                (
                    prog["id_programa"], sede["id_sede"], payload.nombre_curso,
                    payload.instructor, payload.fecha_inicio, payload.jornada, lugar, payload.horas,
                ),
            )
            nuevo = cur.fetchone()
            registrar_auditoria(cur, "cursos_jornadas", nuevo["id_curso"], "INSERT", {"rol": rol, "curso": payload.nombre_curso})
            conn.commit()
        except psycopg2.errors.UniqueViolation:
            conn.rollback()
            raise HTTPException(status_code=409, detail="Ya existe un curso idéntico registrado para esa fecha y lugar.")
    return {"id_curso": nuevo["id_curso"], "vigencia_anio": nuevo["vigencia_anio"], "mensaje": "Curso registrado correctamente."}


@app.post("/asistencias/registro-rapido", status_code=status.HTTP_201_CREATED, tags=["Asistencias"])
def registrar_asistencia(
    payload: AsistenciaRegistroIn,
    rol: str = Depends(exigir_rol(("coordinador", "gestor_digital"))),
    conn=Depends(get_db),
):
    """
    Registra asistencia validada (inscripción previa o presencial sin registro previo).
    Bloquea duplicados por curso y marca automáticamente estado 'pendiente_completar' si faltan correo o teléfono.
    """
    clave_dedup = payload.correo if payload.correo else quitar_tildes(payload.nombre_completo).lower()
    datos_completos = bool(payload.correo and payload.telefono)
    estado_reg = "completo" if datos_completos else "pendiente_completar"

    with conn.cursor() as cur:
        cur.execute("SELECT id_curso FROM cursos_jornadas WHERE id_curso = %s", (payload.id_curso,))
        if not cur.fetchone():
            raise HTTPException(status_code=404, detail="El curso especificado no existe.")

        cur.execute("SELECT id_sexo FROM cat_sexo WHERE nombre = %s", (payload.sexo,))
        id_sexo = cur.fetchone()["id_sexo"]
        cur.execute("SELECT id_rango_edad FROM cat_rangos_edad WHERE etiqueta = %s", (payload.rango_edad,))
        id_edad = cur.fetchone()["id_rango_edad"]
        cur.execute("SELECT id_grupo FROM cat_grupos_poblacionales WHERE nombre = %s", (payload.grupo_poblacional,))
        g_row = cur.fetchone()
        id_grupo = g_row["id_grupo"] if g_row else 10

        cur.execute(
            """
            INSERT INTO participantes (
                nombre_completo, correo, telefono, barrio, dependencia,
                id_sexo, id_rango_edad, id_grupo_poblacional, clave_dedup, datos_completos
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (clave_dedup) DO UPDATE
                SET telefono = COALESCE(EXCLUDED.telefono, participantes.telefono),
                    barrio = COALESCE(EXCLUDED.barrio, participantes.barrio),
                    datos_completos = (participantes.correo IS NOT NULL AND COALESCE(EXCLUDED.telefono, participantes.telefono) IS NOT NULL),
                    actualizado_en = NOW()
            RETURNING id_participante, datos_completos
            """,
            (
                payload.nombre_completo, payload.correo, payload.telefono,
                payload.barrio, payload.dependencia, id_sexo, id_edad, id_grupo,
                clave_dedup, datos_completos,
            ),
        )
        part = cur.fetchone()
        estado_final = "completo" if part["datos_completos"] else estado_reg

        try:
            cur.execute(
                """
                INSERT INTO asistencias (id_curso, id_participante, tipo_ingreso, estado_registro)
                VALUES (%s, %s, %s, %s)
                RETURNING id_asistencia
                """,
                (payload.id_curso, part["id_participante"], payload.tipo_ingreso, estado_final),
            )
            asist = cur.fetchone()
            registrar_auditoria(
                cur, "asistencias", asist["id_asistencia"], "INSERT",
                {"rol": rol, "id_curso": payload.id_curso, "tipo_ingreso": payload.tipo_ingreso, "estado": estado_final},
            )
            conn.commit()
        except psycopg2.errors.UniqueViolation:
            conn.rollback()
            raise HTTPException(
                status_code=409,
                detail="Duplicado bloqueado: el participante ya registra asistencia en este curso.",
            )

    return {
        "id_asistencia": asist["id_asistencia"],
        "id_participante": part["id_participante"],
        "estado_registro": estado_final,
        "mensaje": "Asistencia registrada correctamente."
        if estado_final == "completo"
        else "Asistencia registrada en modo rápido. Marcada como pendiente por completar datos.",
    }


@app.get("/asistencias/pendientes", tags=["Asistencias"])
def listar_pendientes(
    limite: int = Query(default=50, ge=1, le=500),
    conn=Depends(get_db),
):
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT a.id_asistencia, c.nombre_curso, c.fecha_inicio,
                   p.id_participante, p.nombre_completo, p.correo, p.telefono, a.tipo_ingreso
            FROM asistencias a
            JOIN cursos_jornadas c ON c.id_curso = a.id_curso
            JOIN participantes p ON p.id_participante = a.id_participante
            WHERE a.estado_registro = 'pendiente_completar'
            ORDER BY c.fecha_inicio DESC
            LIMIT %s
            """,
            (limite,),
        )
        rows = cur.fetchall()
    return {"total_pendientes_mostrados": len(rows), "registros": rows}


@app.patch("/participantes/{id_participante}/completar", tags=["Asistencias"])
def completar_participante(
    id_participante: int,
    payload: CompletarParticipanteIn,
    rol: str = Depends(exigir_rol(("coordinador", "gestor_digital"))),
    conn=Depends(get_db),
):
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE participantes
            SET correo = COALESCE(%s, correo),
                telefono = COALESCE(%s, telefono),
                barrio = COALESCE(%s, barrio),
                datos_completos = (COALESCE(%s, correo) IS NOT NULL AND COALESCE(%s, telefono) IS NOT NULL),
                actualizado_en = NOW()
            WHERE id_participante = %s
            RETURNING id_participante, correo, telefono, datos_completos
            """,
            (payload.correo, payload.telefono, payload.barrio, payload.correo, payload.telefono, id_participante),
        )
        updated = cur.fetchone()
        if not updated:
            raise HTTPException(status_code=404, detail="Participante no encontrado.")

        if updated["datos_completos"]:
            cur.execute(
                """
                UPDATE asistencias
                SET estado_registro = 'completo'
                WHERE id_participante = %s AND estado_registro = 'pendiente_completar'
                """,
                (id_participante,),
            )
        registrar_auditoria(cur, "participantes", id_participante, "UPDATE", {"rol": rol, "datos_completos": updated["datos_completos"]})
        conn.commit()
    return {"participante": updated, "mensaje": "Datos actualizados correctamente."}


@app.get("/reportes/mensual", tags=["Reportes"])
def reporte_mensual(
    anio: int = Query(default=2026, ge=2024, le=2030),
    mes: Optional[int] = Query(default=None, ge=1, le=12),
    conn=Depends(get_db),
):
    with conn.cursor() as cur:
        if mes:
            cur.execute(
                "SELECT * FROM vw_resumen_mensual_innolab WHERE anio = %s AND mes = %s ORDER BY linea_programa",
                (anio, mes),
            )
        else:
            cur.execute(
                "SELECT * FROM vw_resumen_mensual_innolab WHERE anio = %s ORDER BY mes, linea_programa",
                (anio,),
            )
        detalle = cur.fetchall()
        cur.execute("SELECT * FROM vw_cumplimiento_metas_anual WHERE anio = %s", (anio,))
        metas = cur.fetchall()
    return {"anio": anio, "mes": mes, "cumplimiento_metas": metas, "detalle_mensual": detalle}


@app.get("/reportes/exportar-excel", tags=["Reportes"])
def exportar_reporte_excel(
    anio: int = Query(default=2026, ge=2024, le=2030),
    mes: Optional[int] = Query(default=None, ge=1, le=12),
    conn=Depends(get_db),
):
    """Genera y descarga el reporte oficial conciliado en Excel listo para la Alcaldía o entes de control."""
    with conn.cursor() as cur:
        if mes:
            cur.execute(
                "SELECT * FROM vw_resumen_mensual_innolab WHERE anio = %s AND mes = %s ORDER BY linea_programa",
                (anio, mes),
            )
        else:
            cur.execute(
                "SELECT * FROM vw_resumen_mensual_innolab WHERE anio = %s ORDER BY mes, linea_programa",
                (anio,),
            )
        df_mensual = pd.DataFrame(cur.fetchall())

        cur.execute("SELECT * FROM vw_cumplimiento_metas_anual WHERE anio = %s", (anio,))
        df_metas = pd.DataFrame(cur.fetchall())

    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        df_metas.to_excel(writer, sheet_name="Cumplimiento_Metas", index=False)
        df_mensual.to_excel(writer, sheet_name="Resumen_Mensual", index=False)
    buffer.seek(0)

    sufijo = f"{anio}_{mes:02d}" if mes else f"{anio}_anual"
    filename = f"Reporte_InnoLab_Jamundi_{sufijo}.xlsx"
    return StreamingResponse(
        buffer,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
