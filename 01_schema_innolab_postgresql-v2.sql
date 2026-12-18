-- =============================================================================
-- SISTEMA INTERNO DE GESTIÓN DE ASISTENCIA Y REPORTES - INNOLAB JAMUNDÍ
-- Motor: PostgreSQL 16
-- Autor: Jhon Harold Hincapie Marulanda - Oficina TIC Alcaldía de Jamundí
-- Estándares: Integridad referencial (ACID), Ley 1581 de 2012, ISO/IEC 25012
-- =============================================================================

CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

-- -----------------------------------------------------------------------------
-- 1. CATÁLOGOS CONTROLADOS (Eliminan heterogeneidad de texto libre)
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS cat_programas_linea (
    id_programa     SERIAL PRIMARY KEY,
    codigo          VARCHAR(30) NOT NULL UNIQUE,
    nombre          VARCHAR(100) NOT NULL UNIQUE,
    tipo_registro   VARCHAR(20) NOT NULL CHECK (tipo_registro IN ('nominal', 'agregado')),
    poblacion_meta  VARCHAR(20) NOT NULL CHECK (poblacion_meta IN ('ciudadanos', 'funcionarios')),
    activo          BOOLEAN NOT NULL DEFAULT TRUE
);

INSERT INTO cat_programas_linea (codigo, nombre, tipo_registro, poblacion_meta) VALUES
    ('SENA', 'Convenio SENA', 'nominal', 'ciudadanos'),
    ('CIFRAS_LAB', 'Cifras LAB (InnoLab)', 'nominal', 'ciudadanos'),
    ('RUMBO_JOVEN', 'Rumbo Joven', 'nominal', 'ciudadanos'),
    ('DEPENDENCIAS', 'Capacitación a Dependencias', 'nominal', 'funcionarios'),
    ('ITINERANTE', 'InnoLab Itinerante', 'agregado', 'ciudadanos'),
    ('PROMOCION', 'Actividades de Promoción', 'agregado', 'ciudadanos')
ON CONFLICT (codigo) DO NOTHING;

CREATE TABLE IF NOT EXISTS cat_sedes (
    id_sede         SERIAL PRIMARY KEY,
    nombre          VARCHAR(80) NOT NULL UNIQUE,
    modalidad       VARCHAR(20) NOT NULL CHECK (modalidad IN ('presencial', 'virtual', 'externo'))
);

INSERT INTO cat_sedes (nombre, modalidad) VALUES
    ('LAB San Pedro', 'presencial'),
    ('LAB Ciro Velasco', 'presencial'),
    ('Virtual', 'virtual'),
    ('Externo', 'externo')
ON CONFLICT (nombre) DO NOTHING;

CREATE TABLE IF NOT EXISTS cat_sexo (
    id_sexo         SMALLSERIAL PRIMARY KEY,
    nombre          VARCHAR(40) NOT NULL UNIQUE
);

INSERT INTO cat_sexo (nombre) VALUES
    ('Hombre'),
    ('Mujer'),
    ('Mujer transgénero'),
    ('Hombre transgénero'),
    ('No binario'),
    ('No informa')
ON CONFLICT (nombre) DO NOTHING;

CREATE TABLE IF NOT EXISTS cat_rangos_edad (
    id_rango_edad   SMALLSERIAL PRIMARY KEY,
    etiqueta        VARCHAR(40) NOT NULL UNIQUE,
    orden           SMALLINT NOT NULL UNIQUE
);

INSERT INTO cat_rangos_edad (etiqueta, orden) VALUES
    ('Menores de 9 años', 1),
    ('10 a 13 años', 2),
    ('14 a 18 años', 3),
    ('19 a 30 años', 4),
    ('31 a 45 años', 5),
    ('46 a 55 años', 6),
    ('56 años en adelante', 7),
    ('No informa', 8)
ON CONFLICT (etiqueta) DO NOTHING;

CREATE TABLE IF NOT EXISTS cat_grupos_poblacionales (
    id_grupo        SMALLSERIAL PRIMARY KEY,
    nombre          VARCHAR(100) NOT NULL UNIQUE
);

INSERT INTO cat_grupos_poblacionales (nombre) VALUES
    ('Ninguna de las anteriores'),
    ('Comunidades Negras, Afrocolombiana, Raizal y Palenquera'),
    ('Comunidades Indígenas'),
    ('Población víctima del conflicto armado'),
    ('Líderes sociales y/o Juntas de Acción Comunal'),
    ('Emprendedores'),
    ('Grupos Campesinos'),
    ('Grupos artísticos'),
    ('Madre cabeza de familia / comunitaria'),
    ('Otro / No informa')
ON CONFLICT (nombre) DO NOTHING;

-- -----------------------------------------------------------------------------
-- 2. USUARIOS Y CONTROL DE ACCESO POR ROLES (RBAC)
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS usuarios (
    id_usuario      UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    nombre_completo VARCHAR(120) NOT NULL,
    correo          VARCHAR(150) NOT NULL UNIQUE,
    password_hash   VARCHAR(255) NOT NULL,
    rol             VARCHAR(30) NOT NULL CHECK (rol IN ('coordinador', 'gestor_digital', 'consulta')),
    activo          BOOLEAN NOT NULL DEFAULT TRUE,
    creado_en       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- -----------------------------------------------------------------------------
-- 3. CURSOS Y JORNADAS DE CAPACITACIÓN
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS cursos_jornadas (
    id_curso        BIGSERIAL PRIMARY KEY,
    id_programa     INT NOT NULL REFERENCES cat_programas_linea(id_programa),
    id_sede         INT REFERENCES cat_sedes(id_sede),
    nombre_curso    VARCHAR(200) NOT NULL,
    instructor      VARCHAR(120),
    fecha_inicio    DATE NOT NULL,
    jornada         VARCHAR(40) NOT NULL DEFAULT 'Única',
    lugar_detalle   VARCHAR(200),
    horas           NUMERIC(5,1) NOT NULL CHECK (horas > 0),
    vigencia_anio   SMALLINT NOT NULL GENERATED ALWAYS AS (EXTRACT(YEAR FROM fecha_inicio)::SMALLINT) STORED,
    creado_por      UUID REFERENCES usuarios(id_usuario),
    creado_en       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_curso_programa_fecha UNIQUE (id_programa, nombre_curso, fecha_inicio, jornada, lugar_detalle)
);

-- -----------------------------------------------------------------------------
-- 4. PARTICIPANTES (Personas naturales normalizadas)
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS participantes (
    id_participante     BIGSERIAL PRIMARY KEY,
    nombre_completo     VARCHAR(160) NOT NULL,
    correo              VARCHAR(150),
    telefono            VARCHAR(10),
    barrio              VARCHAR(120),
    dependencia         VARCHAR(150),
    id_sexo             SMALLINT REFERENCES cat_sexo(id_sexo),
    id_rango_edad       SMALLINT REFERENCES cat_rangos_edad(id_rango_edad),
    id_grupo_poblacional SMALLINT REFERENCES cat_grupos_poblacionales(id_grupo),
    clave_dedup         VARCHAR(220) NOT NULL UNIQUE,
    datos_completos     BOOLEAN NOT NULL DEFAULT FALSE,
    creado_en           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    actualizado_en      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_correo_valido CHECK (
        correo IS NULL OR correo ~* '^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$'
    ),
    CONSTRAINT chk_telefono_colombia CHECK (
        telefono IS NULL OR telefono ~ '^3[0-9]{9}$'
    )
);

-- -----------------------------------------------------------------------------
-- 5. ASISTENCIAS NOMINALES (Bloqueo físico de duplicados curso-participante)
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS asistencias (
    id_asistencia       BIGSERIAL PRIMARY KEY,
    id_curso            BIGINT NOT NULL REFERENCES cursos_jornadas(id_curso) ON DELETE RESTRICT,
    id_participante     BIGINT NOT NULL REFERENCES participantes(id_participante) ON DELETE RESTRICT,
    tipo_ingreso        VARCHAR(25) NOT NULL DEFAULT 'inscripcion_previa'
                        CHECK (tipo_ingreso IN ('inscripcion_previa', 'presencial_rapido')),
    estado_registro     VARCHAR(25) NOT NULL DEFAULT 'completo'
                        CHECK (estado_registro IN ('completo', 'pendiente_completar')),
    registrado_por      UUID REFERENCES usuarios(id_usuario),
    registrado_en       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_asistencia_curso_participante UNIQUE (id_curso, id_participante)
);

-- -----------------------------------------------------------------------------
-- 6. REPORTES AGREGADOS (Itinerante y Actividades de Promoción)
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS reportes_agregados (
    id_reporte_agg      BIGSERIAL PRIMARY KEY,
    id_curso            BIGINT NOT NULL UNIQUE REFERENCES cursos_jornadas(id_curso) ON DELETE RESTRICT,
    cantidad_impactada  INT NOT NULL CHECK (cantidad_impactada > 0),
    observaciones       TEXT,
    registrado_por      UUID REFERENCES usuarios(id_usuario),
    registrado_en       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- -----------------------------------------------------------------------------
-- 7. BITÁCORA DE AUDITORÍA (Trazabilidad Ley 1581 de 2012 y entes de control)
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS auditoria_cambios (
    id_auditoria    BIGSERIAL PRIMARY KEY,
    tabla_afectada  VARCHAR(60) NOT NULL,
    id_registro     VARCHAR(60) NOT NULL,
    accion          VARCHAR(20) NOT NULL CHECK (accion IN ('INSERT', 'UPDATE', 'DELETE')),
    id_usuario      UUID REFERENCES usuarios(id_usuario),
    detalle_json    JSONB,
    fecha_evento    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Índices para consultas rápidas de reportes mensuales y por demanda
CREATE INDEX IF NOT EXISTS idx_cursos_fecha ON cursos_jornadas(fecha_inicio);
CREATE INDEX IF NOT EXISTS idx_cursos_programa ON cursos_jornadas(id_programa);
CREATE INDEX IF NOT EXISTS idx_asistencias_estado ON asistencias(estado_registro);
CREATE INDEX IF NOT EXISTS idx_participantes_correo ON participantes(correo);

-- -----------------------------------------------------------------------------
-- 8. VISTAS AUTOMATIZADAS PARA REPORTES MENSUALES Y ENTES DE CONTROL
-- -----------------------------------------------------------------------------
CREATE OR REPLACE VIEW vw_resumen_mensual_innolab AS
SELECT
    c.vigencia_anio AS anio,
    EXTRACT(MONTH FROM c.fecha_inicio)::INT AS mes,
    p.codigo AS linea_programa,
    p.poblacion_meta,
    COUNT(DISTINCT c.id_curso) AS total_cursos_jornadas,
    SUM(c.horas) AS total_horas,
    CASE
        WHEN p.tipo_registro = 'nominal' THEN COUNT(a.id_asistencia)
        ELSE COALESCE(SUM(ra.cantidad_impactada), 0)
    END AS total_asistentes_impactados,
    COUNT(a.id_asistencia) FILTER (WHERE a.estado_registro = 'pendiente_completar') AS registros_pendientes
FROM cursos_jornadas c
JOIN cat_programas_linea p ON p.id_programa = c.id_programa
LEFT JOIN asistencias a ON a.id_curso = c.id_curso
LEFT JOIN reportes_agregados ra ON ra.id_curso = c.id_curso
GROUP BY c.vigencia_anio, EXTRACT(MONTH FROM c.fecha_inicio), p.codigo, p.poblacion_meta, p.tipo_registro;

CREATE OR REPLACE VIEW vw_cumplimiento_metas_anual AS
SELECT
    anio,
    poblacion_meta,
    SUM(total_asistentes_impactados) AS total_capacitados
FROM vw_resumen_mensual_innolab
GROUP BY anio, poblacion_meta;
