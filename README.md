# InnoLab Jamundí - Sistema de Gestión de Asistencia y Reportes Estadísticos

Aplicación web interna respaldada por **PostgreSQL 16** y **Python (FastAPI)** para centralizar el registro de asistencia, validar la calidad de los datos en origen y automatizar la generación de reportes estadísticos del laboratorio de innovación digital **InnoLab**, adscrito a la Oficina de las TIC de la Alcaldía Municipal de Jamundí (Valle del Cauca).

Proyecto desarrollado en el marco de la práctica profesional (modalidad validación de experiencia laboral) del programa de Ingeniería de Sistemas de la Corporación Unificada Nacional de Educación Superior (CUN).

## Problema resuelto

Antes de esta implementación, el seguimiento de capacitaciones operaba en hojas de cálculo compartidas de Google Sheets sin validaciones de esquema ni control de versiones. La auditoría sobre el archivo operativo de 2026 (1.569 registros nominales y 1.307 participaciones agregadas) identificó:

- **78,3 %** de registros nominales con al menos una anomalía de calidad (espacios sobrantes, campos vacíos, formatos inválidos de correo/teléfono y categorías abiertas).
- **56** registros duplicados por curso y asistente.
- Descuadre en la conciliación anual (2.419 reportados frente a 2.661 ciudadanos reales tras la depuración, más 158 funcionarios).
- Tiempos de emisión de reportes mensuales de 1 a 2 horas adicionales a la construcción manual de tablas dinámicas, y de 2 a 3 días laborales para requerimientos de entes de control.

## Arquitectura y stack tecnológico

| Capa | Tecnología | Responsabilidad |
| :--- | :--- | :--- |
| Frontend | HTML5, Tailwind CSS, JavaScript (`index.html`) | Interfaz web institucional (panel de KPIs, registro de asistencia, creación de cursos, gestión de pendientes y descarga de Excel). |
| Backend | Python 3.12, FastAPI, Pydantic v2 (`main.py`) | API REST, validaciones estrictas de correo y celular colombiano, control de acceso por roles (RBAC) y bitácora de auditoría. |
| Base de datos | PostgreSQL 16 (`01_schema_innolab_postgresql-v2.sql`) | Esquema normalizado en 3FN con 5 catálogos cerrados, restricciones `CHECK`/`UNIQUE` y 2 vistas SQL analíticas. |
| ETL y reportes | Pandas, OpenPyXL (`02_etl_migracion_2026-v2.py`) | Depuración del histórico 2026 y exportación instantánea de reportes conciliados en formato `.xlsx`. |
| Despliegue | Docker Engine y Docker Compose (`docker-compose-v2.yml`) | Contenerización reproducible sin costo de licencias comerciales. |

## Estructura del repositorio

```text
.
├── 01_schema_innolab_postgresql-v2.sql   # DDL: catálogos, tablas, restricciones y vistas SQL
├── 02_etl_migracion_2026-v2.py           # Script ETL de limpieza y migración histórica 2026
├── main.py                               # Backend FastAPI + servidor de interfaz web
├── index.html                            # Interfaz web institucional Alcaldía de Jamundí
├── requirements.txt                      # Dependencias de Python
├── Dockerfile                            # Imagen del servicio API + Frontend
├── docker-compose-v2.yml                 # Orquestación de PostgreSQL 16 y FastAPI
├── .gitignore                            # Exclusión de datos personales (Ley 1581 de 2012)
└── README.md
```

## Requisitos previos

- Docker Engine y Docker Compose v2
- Python 3.12 (opcional para ejecutar el ETL desde el host)

## Instalación y despliegue rápido

1. Clonar el repositorio y entrar al directorio del proyecto:

```bash
git clone <URL_DE_TU_REPOSITORIO>
cd <NOMBRE_DEL_REPOSITORIO>
```

2. Construir y levantar los contenedores de PostgreSQL 16 y FastAPI:

```bash
docker compose -f docker-compose-v2.yml up --build -d
```

3. Verificar que ambos servicios estén activos:

```bash
docker compose -f docker-compose-v2.yml ps
```

4. Abrir la aplicación en el navegador:

- **Interfaz web institucional:** `http://localhost:8000/`
- **Documentación técnica OpenAPI (Swagger):** `http://localhost:8000/docs`

## Migración de datos históricos (ETL)

Por cumplimiento de la **Ley Estatutaria 1581 de 2012**, los archivos Excel con datos personales de ciudadanos no se incluyen en este repositorio. Para migrar un archivo operativo local hacia PostgreSQL:

```bash
# Modo auditoría sin escribir en base de datos
python3 02_etl_migracion_2026-v2.py   --input "Cifras Ciudadanos Capacitadas_2026.xlsx"   --dry-run

# Carga directa en PostgreSQL (usar comillas simples en Zsh)
python3 02_etl_migracion_2026-v2.py   --input "Cifras Ciudadanos Capacitadas_2026.xlsx"   --load-db   --db-url 'postgresql://innolab_admin:CambiarClaveSegura2026!@localhost:5432/innolab_jamundi'
```

## Control de roles (RBAC) y endpoints principales

El acceso a operaciones de escritura se controla mediante la cabecera `X-User-Role` (`coordinador`, `gestor_digital`, `consulta`):

- `GET /` - Interfaz web institucional.
- `GET /health` - Verificación de estado y conexión con PostgreSQL 16.
- `GET /catalogos` - Listas cerradas de programas, sedes, sexo, rangos de edad y grupos poblacionales.
- `GET /cursos` y `POST /cursos` - Consulta y creación de cursos o jornadas (bloqueado para rol `consulta` con `HTTP 403`).
- `POST /asistencias/registro-rapido` - Registro validado con bloqueo de duplicados (`HTTP 409`) y marcado automático de `pendiente_completar` para asistentes presenciales sin correo o celular.
- `GET /asistencias/pendientes` y `PATCH /participantes/{id}/completar` - Cola de depuración semanal.
- `GET /reportes/mensual` y `GET /reportes/exportar-excel` - Consulta conciliada y descarga instantánea del reporte oficial en `.xlsx`.

## Respaldo y restauración

```bash
# Respaldo diario comprimido
docker exec innolab_postgres pg_dump -U innolab_admin -d innolab_jamundi -Fc > backup_innolab_$(date +%Y%m%d).dump

# Restauración
docker exec -i innolab_postgres pg_restore -U innolab_admin -d innolab_jamundi --clean < backup_innolab_YYYYMMDD.dump
```

## Marco normativo y autoría

- **Normativa aplicada:** Ley 1581 de 2012 (Protección de Datos Personales), Ley 1712 de 2014 (Transparencia), Decreto 767 de 2022 (Política de Gobierno Digital) e ISO/IEC 25012 (Calidad de Datos).
- **Autor:** Jhon Harold Hincapie Marulanda - Oficina TIC, Alcaldía Municipal de Jamundí.
- **Docente tutor (CUN):** Jorge Eduardo Peñuela Herrera.
