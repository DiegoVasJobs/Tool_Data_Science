# Guía técnica de la infraestructura

Describe lo que rodea al código de `backend/` y `frontend/`: repositorio y ramas, hook de pre-commit, `.gitignore` y `.gitattributes`, integración continua (CI), Dependabot, contenedores y scripts de prueba, datos de ejemplo, el spike y cómo se prepara un equipo nuevo. Todo se comprobó contra los archivos de la rama `feat/fase-5-exportar`; no se citan números de línea.

Documentos relacionados: las reglas del proyecto y el registro de trabajo (archivos locales, no versionados), `docs/guia/tecnica-backend.md`, `docs/guia/tecnica-frontend.md` y los ADR de `docs/decisiones/`.

## Índice

1. [Repositorio y ramas](#1-repositorio-y-ramas)
2. [Hook de pre-commit](#2-hook-de-pre-commit)
3. [.gitignore, .gitattributes y .gitleaksignore](#3-gitignore-gitattributes-y-gitleaksignore)
4. [Integración continua (CI)](#4-integración-continua-ci)
5. [Dependabot y dependencias fijadas](#5-dependabot-y-dependencias-fijadas)
6. [Contenedores de bases de datos de prueba](#6-contenedores-de-bases-de-datos-de-prueba)
7. [Scripts](#7-scripts)
8. [Datos de ejemplo y fixtures](#8-datos-de-ejemplo-y-fixtures)
9. [Spike 01: motor de datos](#9-spike-01-motor-de-datos)
10. [Preparar un equipo nuevo](#10-preparar-un-equipo-nuevo)

---

## 1. Repositorio y ramas

`origin` = `https://github.com/DiegoVasJobs/Tool_Data_Science`, **público** (portafolio): todo lo que se sube lo ve cualquiera. Por eso el hook, el `.gitignore` y el CI buscan activamente datos reales, claves y nombres.

### Ramas

| Rama | Papel | Datos |
|---|---|---|
| `main` | Versión instalada y usada por el autor | Reales, solo en `datos/` local o en bases a las que se conecta |
| `dev` | Versión de pruebas; recibe las ramas de trabajo por PR | Ficticios |
| `feat/<tema>`, `fix/`, `docs/`, `chore/`, `seg/`, `test/`, `ci/` | Una rama por acción o fase, creada desde `dev` actualizada | Ficticios (local) |

No hay entorno en la nube: el programa no se despliega en ningún servidor. Los entornos de las reglas del proyecto son: local de desarrollo, pruebas (CI de GitHub Actions sobre `dev` y PR) y uso real (`main` instalada en la computadora del autor).

### Flujo de PR

1. Rama de trabajo desde `dev` -> commits (Conventional Commits en español, sin firma de IA en este proyecto; las instrucciones globales mandan sobre cualquier atribución automática).
2. Verificaciones locales: lint, tipos, pruebas, build y E2E; revisión de `git diff --cached --name-only`; el hook corre solo al hacer `git commit`.
3. `/preparar-pr`: lanza `revisor-codigo` siempre; `auditor-seguridad` si se tocó base, autenticación, cabeceras, CI, dependencias o secretos; `auditor-accesibilidad` y `auditor-rendimiento` si se tocó la interfaz.
4. `git push -u origin <rama>` y `gh pr create` hacia `dev` con la plantilla de `.github/pull_request_template.md`.
5. CI en verde. Squash and merge hacia `dev`. Después se actualiza `dev` en local y se borra la rama.
6. `dev` -> `main` solo con instrucción explícita del autor, con «Create a merge commit» (nunca squash, para que `main` no se separe de `dev`) y título `release: vX.Y.Z — <resumen>`.

### Excepciones al método global (decididas el 2026-12-22)

Tienen prioridad sobre el método general de trabajo en este proyecto:

1. **Un PR por fase** o por bloque grande, en vez de uno por cada cambio chico; la rama de la fase acumula sus commits.
2. **Los PR hacia `dev` se unen sin una revisión manual aparte** cuando se cumplen las cuatro condiciones: verificaciones locales (pruebas, lint, tipos y hook), CI en verde, revisores de `/preparar-pr` sin hallazgos bloqueantes y descripción del PR completa con datos reales. Se une con `gh pr merge --squash`, sin `--admin` y sin saltar revisiones ni la regla de protección; después se deja el enlace en el registro de trabajo.
3. **Sin cambios:** el PR de `dev` a `main` se abre y se une solo con instrucción explícita del autor.

### Ruleset y configuración del repositorio

Configurado el 2026-12-22 (según las reglas del proyecto):

- Ruleset «Proteger main y dev» (id 30229673): todo cambio por PR, con 0 aprobaciones porque GitHub no deja aprobar el PR propio; sin force-push ni borrado; sin excepciones.
- Checks obligatorios: `backend`, `frontend`, `e2e` y `secretos`, sin exigir la rama al día.
- Merge: squash (rama -> `dev`) y merge commit (`dev` -> `main`); rebase desactivado; la rama se borra al unir.
- Dependabot: alertas y actualizaciones de seguridad activas. Escaneo de secretos con protección de push activo (GitHub).
- Plantilla de PR: `.github/pull_request_template.md`, con las secciones Resumen, Motivo, Cambios, Cómo se verificó (casillas), Seguridad (casillas), Riesgos y cómo revertir, Pendientes y Referencias. Las casillas solo se marcan si se verificaron.

---

## 2. Hook de pre-commit

Archivo: `.githooks/pre-commit` (bash). Se activa **una vez por clon**:

```bash
git config core.hooksPath .githooks
```

Revisa solo lo que está en el índice (`git diff --cached`) y rechaza el commit si encuentra algo prohibido; imprime qué archivo y por qué, pero **nunca imprime el contenido ni el nombre real que coincidió**. Sus pruebas están en `backend/tests/test_hook.py` (crean un repositorio temporal, agregan archivos con `git add -f` y ejecutan el hook con `timeout=60`).

### Estructura

1. `set -euo pipefail`. Dos temporales con `mktemp`: `lista` (archivos del índice) y `agregado` (líneas agregadas). `trap '...rm -f...' EXIT` los borra siempre; `trap 'exit 1' INT TERM HUP` hace que una señal de terminar corte el hook **con error**.
2. La lista de archivos viene de `git -c core.quotepath=false diff --cached --name-only -z --diff-filter=ACMR`, leída con `read -r -d ''`. Si no hay archivos, sale con 0.
3. **Rutas prohibidas** (secciones 1, 2 y 3 del hook), con el nombre pasado a minúsculas (`${f,,}`): los patrones van todos en minúsculas.
4. **Contenido agregado**: claves secretas y cadenas de conexión con contraseña.
5. **Nombres reales**: patrones locales comparados con Python.
6. Si algo falló (`fallo=1`), imprime «Commit cancelado» y sale con 1.

### Qué bloquea (rutas)

| Qué | Ejemplos | Notas |
|---|---|---|
| Carpetas y archivos con datos reales o secretos | `datos/*`, `privado/*`, `credenciales.md`, `.env`, `*.env`, `.env.*` (también en subcarpetas) | `*.env.example` pasa |
| Claves y certificados | `*.pem`, `*.key`, `*.pfx`, `*.p12`, `id_rsa*` | |
| Locales de la herramienta | `.tds/*`, `.tmp_duckdb*/*` (en cualquier nivel) | Se comprueban **antes** de la excepción de `datos_ejemplo/`, porque pueden estar dentro de esa carpeta |
| Generados | `spikes/*/archivos/*`, `*.bin`, `*.log` | |
| Archivos de datos fuera de lo permitido | `*.csv`, `*.tsv`, `*.xlsx`, `*.xlsm`, `*.xls`, `*.ods`, `*.parquet`, `*.feather`, `*.arrow`, `*.db`, `*.sqlite`, `*.sqlite3`, `*.duckdb`, `*.sav`, `*.dta`, `*.sas7bdat`, `*.pkl`, `*.pickle`, `*.jsonl`, `*.ndjson` | Pasan solo dentro de `datos_ejemplo/`, `backend/tests/fixtures/`, `frontend/tests/fixtures/`, `frontend/public/` y `docs/capturas/` |
| JSON grandes | `*.json` de más de `MAX_JSON_BYTES` = 1 MiB | El tamaño se lee con `git cat-file -s ":$f"` (el nombre exacto del índice) |
| Imágenes y videos | `*.png`, `*.jpg`, `*.jpeg`, `*.webp`, `*.gif`, `*.bmp`, `*.tif`, `*.tiff`, `*.mp4`, `*.mov` | Pueden mostrar datos reales en pantalla; pasan solo en `frontend/public/` y `docs/capturas/` |

El orden de las ramas del `case` importa: las prohibiciones de claves y de locales van antes de la lista de excepciones, y la lista de excepciones (que no hace nada) va antes de las extensiones de datos.

### Qué bloquea (contenido agregado)

El contenido agregado se obtiene con `git diff --cached -U0 --diff-filter=ACMR` y un `awk` que se salta **solo** los encabezados de cada archivo (desde `diff --git` hasta el primer `@@`) y deja pasar las líneas que empiezan con `+`. Se guarda en el temporal `agregado`.

- Formas de clave secreta: `-----BEGIN ... PRIVATE KEY-----`, tokens de GitHub (`gh[pousr]_...` y `github_pat_...`), `AKIA...` (AWS), `sk-...` y `xox[abprs]-...` (Slack).
- Cadena de conexión con usuario y contraseña (esquema, `://`, usuario, `:`, clave, `@`).

### Nombres reales

Si existe `privado/patrones-nombres.txt` (local, nunca versionado; una expresión regular de Python por línea, `#` para comentarios), el hook:

1. Busca un intérprete de Python 3 entre `python3`, `python` y `py`, aceptando **solo rutas absolutas y fuera del repositorio** (un `python` dentro del repo, con `.` en el `PATH`, podría saltarse la revisión).
2. Ejecuta `python -I -c <programa>` con `timeout 30` si existe `timeout`. El programa pliega con `casefold` y NFKD (quita tildes) tanto el texto como los patrones, sin tocar los escapes de regex del patrón (`\D`, `\S`), y busca cada patrón con `re.MULTILINE`.
3. Códigos: 0 = sin coincidencias; 1 = coincidencia (el hook dice «no se muestra cuál»); cualquier otro (patrón inválido, tiempo agotado, Python roto) cancela el commit: **falla cerrado**, nunca deja pasar sin revisar. Si falta Python con patrones presentes, también cancela.
4. Sin el archivo de patrones: imprime «AVISO: falta privado/patrones-nombres.txt; no se revisaron nombres reales» y no bloquea.

### Por qué es así (lecciones)

| Lección | Qué pasó | Cómo se refleja en el hook |
|---|---|---|
| E-001 | El hook se bloqueó a sí mismo: su comentario traía un ejemplo literal de cadena de conexión | Los comentarios describen el formato sin escribir un ejemplo literal; regla: los ejemplos de secretos van partidos o generados en tiempo de ejecución |
| E-022 | Con `<<<` de entre 65.536 y unos 66.000 bytes, el bash de Git para Windows se cuelga | El contenido agregado se escribe a un archivo (`mktemp`) y `grep` lo lee de ahí; la lista de archivos usa archivo temporal y `read -d ''`. `test_hook.py` prueba esos tamaños con límite de 60 s y con la salida en archivos (con tuberías, un proceso nieto colgado bloquea la espera) |
| E-026 | Git escribe `datos/año.csv` como `"datos/a\303\261o.csv"` y los patrones no coincidían; además `grep -v '^+++'` descartaba líneas agregadas que empiezan con `++` | `git -c core.quotepath=false ... -z` y `awk` que salta solo los encabezados |
| E-028 | `grep -i` no pliega letras no ASCII en Git Bash (`ÑANDÚ` no coincidía con `Ñandú`) ni ignora tildes | Comparación en Python con `casefold` y NFKD |
| E-029 | Una variable reutilizada con `trap` (`lista` guardaba un temporal y luego los patrones; el `trap` borraba el texto del patrón y dejaba el temporal); el `trap` de señales no terminaba el hook y salía con 0 sin revisar | Variables distintas para cada cosa (`lista`, `agregado`, `patrones`, `comparar`); `trap 'exit 1' INT TERM HUP`. Regla: las variables con temporales no se reutilizan y un `trap` de señales siempre termina con `exit` distinto de 0 |
| (grep con tubería) | `printf | grep -q` con `pipefail`: `grep -q` corta en la primera coincidencia, `printf` recibe SIGPIPE y la tubería devuelve 141 | Se usa archivo temporal y `grep -qE ... "$agregado"` |

---

## 3. .gitignore, .gitattributes y .gitleaksignore

### `.gitignore`

Organizado por secciones (en orden):

| Sección | Qué ignora | Excepciones |
|---|---|---|
| Documentación interna | `*.md` | `README.md` (raíz y de cada carpeta), `.github/pull_request_template.md` y `docs/decisiones/*.md` (los ADR se versionan: son parte del portafolio) |
| Mapa local | `docs/mapa/` | |
| Datos reales | `datos/`, `privado/`, `CREDENCIALES.md` | |
| Archivos de datos | `*.csv`, `*.tsv`, `*.xlsx`, `*.xlsm`, `*.xls`, `*.ods`, `*.parquet`, `*.feather`, `*.arrow`, `*.db`, `*.sqlite`, `*.sqlite3`, `*.duckdb` (y `.wal`), `*.sav`, `*.dta`, `*.sas7bdat`, `*.pkl`, `*.pickle`, `*.jsonl`, `*.ndjson`; cada letra como `[cC][sS][vV]` para que no dependa de mayúsculas | `!datos_ejemplo/**`, `!backend/tests/fixtures/**`, `!frontend/tests/fixtures/**`. El `.json` no se ignora (lo usan las configuraciones); el hook bloquea los de más de 1 MiB |
| Variables de entorno | `.env`, `.env.*` | `!.env.example` |
| Spikes | `spikes/*/archivos/`, `*.bin`, `*.tmp` | Los resultados (`resultados/*.json`) sí se versionan: son mediciones de datos ficticios |
| Python | `__pycache__/`, `*.pyc`, `.venv/`, `venv/`, `.pytest_cache/`, `.mypy_cache/`, `.ruff_cache/`, `.coverage`, `htmlcov/` | |
| Node y builds | `node_modules/`, `dist/`, `coverage/`, `playwright-report/`, `test-results/`, `*.tsbuildinfo` | |
| Capturas E2E | `frontend/tests/e2e/capturas/` | Las del README van en `docs/capturas/` |
| Editor y sistema | `.vscode/*`, `.idea/`, `.DS_Store`, `Thumbs.db`, `*.log` | `!.vscode/extensions.json` |
| Ajustes locales de herramientas | `.claude/settings.local.json` | |
| Imágenes y videos | `*.png`, `*.jpg`, ..., `*.mov` en minúsculas y mayúsculas | `!frontend/public/**`, `!docs/capturas/**` |
| Playwright MCP | `.playwright-mcp/` | |
| Temporales de DuckDB | `.tmp_duckdb/`, `.tmp_duckdb_desechable/` | |
| Locales de la herramienta | `.tds/` y `.tmp_duckdb*/` **al final** | Van al final porque `!datos_ejemplo/**` re-incluiría esas carpetas si estuvieran antes; una prueba (`test_el_gitignore_ignora_lo_local_aunque_este_en_datos_ejemplo`) lo comprueba |

Por qué el orden importa: en `.gitignore` gana la última regla que coincide. Las excepciones `!` de los fixtures y de `datos_ejemplo/` re-incluyen todo lo que hay debajo; por eso las carpetas locales (`.tds/` guarda las conexiones y los certificados exportados; `.tmp_duckdb*/` los temporales de DuckDB) se vuelven a ignorar al final, y el hook las bloquea aparte aunque estén dentro de `datos_ejemplo/`.

Los PNG de `frontend/tests/e2e/capturas/` y `test-results/` quedan fuera del repositorio por dos reglas: su carpeta y la regla de imágenes.

### `.gitattributes`

- `* text=auto eol=lf`: todo texto con fin de línea LF (el hook y los scripts de bash se rompen con CRLF).
- Binarios explícitos: `*.xlsx`, `*.xls`, `*.parquet`, `*.feather`, `*.db`, `*.sqlite`, `*.duckdb`, `*.png`, `*.jpg`, `*.jpeg`, `*.webp`, `*.ico`, `*.woff2`. Evita que Git intente convertir saltos de línea en archivos binarios y dañe los fixtures.

### `.gitleaksignore`

Una sola entrada, con el comentario que la explica: `692a9e89...:backend/tests/integracion_bd/test_semillas.py:generic-api-key:42`. Es una contraseña **incorrecta e inventada** para probar que el servidor la rechaza. Los commits siguientes la generan al azar en cada corrida. La entrada se conserva porque el commit puede seguir en las referencias de PR del remoto (por ejemplo `refs/pull/*`), que no se borran al borrar la rama. Formato: `<commit>:<archivo>:<regla>:<línea>`.

---

## 4. Integración continua (CI)

Archivo: `.github/workflows/ci.yml`. Nombre `CI`.

### Reglas generales

| Elemento | Valor y motivo |
|---|---|
| Disparadores | `push` a `dev` y `main`, y `pull_request` |
| `permissions` | `contents: read` para todos los jobs (mínimo privilegio) |
| `concurrency` | Grupo `ci-<workflow>-<ref>` con `cancel-in-progress: true`: un push nuevo cancela la corrida anterior de la misma rama |
| `env.UV_VERSION` | `0.11.29` (versión de `uv` fijada) |
| `env.NODE_VERSION` | `24` |
| Acciones | **Fijadas por SHA de commit** con la versión en un comentario: `actions/checkout` (v7.0.1), `astral-sh/setup-uv` (v10.4.2), `actions/setup-node` (v7.2.0), `actions/upload-artifact` (v7.0.2). Un SHA no cambia aunque alguien mueva la etiqueta; Dependabot (`github-actions`) propone las actualizaciones |
| `persist-credentials: false` | En cada `checkout`: el token no queda guardado en `.git/config` |
| Ejecución | `ubuntu-latest`, con `timeout-minutes` por job |

### Jobs

Los jobs `backend`, `bases-datos` y `frontend` corren en paralelo; `e2e` espera a `backend` y `frontend` (`needs`); `secretos` corre aparte.

**`backend`** (15 min, carpeta `backend/`)

| Paso | Qué hace y por qué |
|---|---|
| `uv sync --locked` | Instala exactamente lo de `uv.lock`; falla si el lockfile no coincide con `pyproject.toml` |
| `uv run python -m app.preparar` | Instala la extensión `excel` de DuckDB (la única descarga del programa; la ejecución normal no autoinstala nada) |
| `ruff check .` y `ruff format --check .` | Lint y formato |
| `mypy app tests` | Tipos |
| `pytest` | Todas las pruebas; las del marcador `bd` se saltan sin contraseña de prueba |
| `uv export --locked --no-hashes --no-emit-project -o $RUNNER_TEMP/requirements-audit.txt` | Exporta las dependencias del lockfile (incluidas las de desarrollo) para auditarlas |
| `uv venv $RUNNER_TEMP/venv-audit --python 3.11` | Entorno aparte para `pip-audit` |
| `uv pip install --require-hashes --only-binary :all: -r ../.github/auditoria/pip-audit.txt` | Instala `pip-audit` y **todas sus dependencias con hashes verificados**: `pip-audit.in` tiene solo `pip-audit==2.10.1` y `pip-audit.txt` se genera con `uv pip compile ... --generate-hashes --universal --python-version 3.11` (comando escrito en el workflow). Así la herramienta de auditoría no es un eslabón sin verificar de la cadena |
| `pip-audit --no-deps --disable-pip --strict -r requirements-audit.txt` | Falla ante **cualquier** vulnerabilidad conocida (no solo altas y críticas) |

Los dos pasos de `pip-audit` están en bloques `run: |` por E-014: `--only-binary :all: --python` en una sola línea se lee como una clave de YAML (`: `), y un `run:` que empieza con comillas termina el texto en la comilla de cierre; el workflow fue inválido y el CI falló en 0 s. Regla: tras tocar `.github/*.yml`, validarlo en local antes del push (`uv run --with pyyaml python -c "import yaml; yaml.safe_load(open(...))"`).

**`bases-datos`** (20 min, carpeta `backend/`)

1. Igual que `backend`: checkout, `setup-uv`, `uv sync --locked`, `uv run python -m app.preparar`.
2. «Generar la contraseña de las bases de prueba»: `P="$(python3 -c "import secrets; print('Aa1-' + secrets.token_hex(12))")"`; `echo "::add-mask::$P"` (GitHub la oculta en los logs **antes** de guardarla) y `echo "TDS_PRUEBA_CONTRASENA=$P" >> "$GITHUB_ENV"`. El prefijo `Aa1-` cumple la complejidad que exige SQL Server (mayúscula, minúscula, número y símbolo). La contraseña es distinta en cada corrida y no existe en ningún archivo.
3. «Levantar PostgreSQL, MariaDB y SQL Server»: `docker compose -f docker/compose.bd-pruebas.yml up -d --wait --wait-timeout 600` (espera a que los tres estén sanos).
4. `uv run pytest -m bd -v`: las pruebas de integración con bases reales (`backend/tests/integracion_bd/`). Si la contraseña existe pero un motor no responde, la prueba **falla** en vez de saltarse (así un job en verde siempre probó algo).
5. «Bajar los contenedores» con `if: always()`: `docker compose ... down -v --remove-orphans`.

**`frontend`** (15 min, carpeta `frontend/`)

`npm ci --ignore-scripts` (instala del lockfile y no ejecuta scripts de instalación de paquetes), `npm run lint`, `npm run typecheck`, `npm test`, `npm run build`, «Presupuesto de peso» (`npm run presupuesto`: mide en gzip el JS y CSS que carga `index.html` y el trozo de `zrender`, y falla si pasan 150 KB y 70 KB) y `npm audit --audit-level=moderate` (falla con vulnerabilidades moderadas o peores; es más estricto que «altas y críticas»). `setup-node` usa la caché de npm con `frontend/package-lock.json`.

**`e2e`** (25 min; `needs: [backend, frontend]`)

1. Instala `uv` y Node; `uv sync --locked` y `uv run python -m app.preparar` en `backend/`; `npm ci --ignore-scripts` y `npm run build` en `frontend/` (el E2E corre contra el build real).
2. `npx playwright install --with-deps chromium`.
3. Genera la contraseña al azar de PostgreSQL (igual que en `bases-datos`) y levanta **solo** PostgreSQL (`... up -d --wait --wait-timeout 600 postgres`).
4. `npm run e2e` con `CI: "true"`: reintentos 1, `forbidOnly`, y `global-setup.ts` **falla** si no puede preparar PostgreSQL (en el CI las 6 pruebas de bases de datos no se saltan nunca).
5. «Bajar PostgreSQL de prueba» (`if: always()`).
6. Si falló, sube `frontend/playwright-report/` como artefacto (`retention-days: 3`, `if-no-files-found: ignore`).

**`secretos`** (10 min)

1. `actions/checkout` con `fetch-depth: 0` (todo el historial) y `persist-credentials: false`.
2. Descarga `gitleaks_8.30.1_linux_x64.tar.gz` del release oficial con `curl --fail`, comprueba su **SHA256** (`551f6fc8...470eb`, tomado de `gitleaks_8.30.1_checksums.txt` del release oficial) con `sha256sum --check --strict` y extrae solo el binario. La versión y el hash son variables de entorno del job (`GITLEAKS_VERSION`, `GITLEAKS_SHA256`).
3. `gitleaks git --redact --no-banner --verbose .`: escanea todo el historial; `--redact` evita que un hallazgo imprima el secreto en el log del CI. Lee `.gitleaksignore` de la raíz.

### Cómo mantenerlo

- Cambiar una versión de acción: reemplazar el SHA **y** el comentario de versión.
- Actualizar `pip-audit`: editar `.github/auditoria/pip-audit.in` y regenerar `pip-audit.txt` con el comando del workflow. **Dependabot no actualiza ese archivo** (lo dice las reglas del proyecto).
- Actualizar gitleaks: nueva versión y su SHA256 del archivo de sumas del release oficial.
- Validar el YAML en local antes de cada push (E-014).

---

## 5. Dependabot y dependencias fijadas

Archivo: `.github/dependabot.yml` (versión 2).

| Ecosistema | Directorio | Notas |
|---|---|---|
| `uv` | `/backend` | Grupo `python-menores-y-parches` (minor y patch en un solo PR). **Ignora `duckdb` 2.0.1**: Smart App Control de Windows bloquea su binario (E-002); se mantiene 2.0.0 hasta comprobar a mano que una versión nueva carga |
| `npm` | `/frontend` | Grupo `npm-menores-y-parches` |
| `github-actions` | `/` | Grupo `actions-menores-y-parches`; actualiza los SHA de las acciones |
| `docker-compose` | `/docker` | Actualiza los digest de las imágenes de `compose.bd-pruebas.yml` (Dependabot lee los archivos que coinciden con `(docker-)?compose(-x)?(.x)?.ya?ml`; el nombre `compose.bd-pruebas.yml` coincide). Sin grupo |

Todos: `target-branch: "dev"`, `schedule.interval: "weekly"`, `open-pull-requests-limit: 5` y **`cooldown.default-days: 7`**: una versión nueva se propone recién 7 días después de publicada (no aplica a las de seguridad). Motivo: reducir el riesgo de adoptar una versión publicada hace poco y retirada o comprometida (por eso pyarrow quedó en 26.0.1: la 27.0.0 tenía un día).

### El `overrides` de zustand

`@xyflow/react` 13.1.0 depende de `zustand`. En la Fase 4 la versión más nueva (5.1.1, publicada el 2026-12-22) tenía un día, así que `frontend/package.json` fija `"overrides": {"zustand": "5.1.0"}`. Dependabot **no actualiza los `overrides`**, de modo que nada recordaría quitarlo. Lo hace una prueba:

- `backend/tests/test_dependencias.py::test_el_override_temporal_de_zustand_no_sigue_despues_de_la_fecha_limite` lee `frontend/package.json` y falla si `overrides.zustand` sigue existiendo desde `FECHA_LIMITE_OVERRIDE_ZUSTAND` = **2026-12-30** (7 días de cumplidos de la 5.1.1 el 2026-12-29, más un día). El mensaje dice qué hacer: quitar `overrides.zustand` de `package.json` y regenerar `package-lock.json`.
- `test_el_override_de_zustand_se_considera_vencido_desde_la_fecha_limite` prueba la función `_override_vencido` con fechas fijas (29 de diciembre no vence; 30 de diciembre y después, sí; sin `overrides` o con otro paquete, no).

Referencia: ADR 0005, «Consecuencias». Cuando se quite el `overrides`, se debe borrar también la prueba y la mención en las reglas del proyecto y `frontend/README.md`.

### Versiones fijadas y comprobaciones nativas

- Python: `==` en `backend/pyproject.toml` y `uv.lock`. Node: versiones exactas (sin `^`) en `frontend/package.json` y `package-lock.json`.
- Después de cada `uv sync` o actualización de Dependabot hay que comprobar que cargan las librerías con binarios nativos: `uv run python -c "import duckdb, python_calamine"` (E-002, Smart App Control). Si una versión queda bloqueada, se fija la anterior que carga y se registra.
- DuckDB 2.0 cambió su API; consultar la documentación antes de usarla.

---

## 6. Contenedores de bases de datos de prueba

Archivo: `docker/compose.bd-pruebas.yml`, proyecto `tds-bd-pruebas`. Sirve a las pruebas de integración del backend (marcador `bd`) y a las E2E de bases de datos. **Datos ficticios**; nada de esto contiene ni usa datos reales.

| Servicio | Imagen (fijada por digest) | Puerto (solo `127.0.0.1`) | Usuario y base | Almacenamiento |
|---|---|---|---|---|
| `postgres` | `postgres:17@sha256:00bac32e...` | 55432 -> 5432 | `tds_prueba` / `tds_prueba` | `tmpfs` en `/var/lib/postgresql` |
| `mariadb` | `mariadb:11.8@sha256:2b25eed0...` | 53306 -> 3306 | `tds_prueba` / `tds_prueba` (más `root` con la misma contraseña) | `tmpfs` en `/var/lib/mysql` |
| `sqlserver` | `mcr.microsoft.com/mssql/server:2022-latest@sha256:aa8b3d8c...` (`ACCEPT_EULA=Y`, `MSSQL_PID=Developer`) | 51433 -> 1433 | `sa` (la base la crea la siembra) | Sin `tmpfs` |

Decisiones:

- **La contraseña viene solo de `TDS_PRUEBA_CONTRASENA`** (`${TDS_PRUEBA_CONTRASENA:?falta TDS_PRUEBA_CONTRASENA}`): sin la variable, Compose se niega a arrancar. No hay contraseña escrita en ningún archivo; la genera al azar el CI o `scripts/bd_pruebas.py`.
- **Puertos no estándar y solo en `127.0.0.1`**: no chocan con bases propias y no se exponen a la red.
- **Imágenes por digest** (obtenido con `docker buildx imagetools inspect`, 2026-12-22), con la etiqueta en un comentario. Dependabot (`docker-compose`) propone los cambios de digest.
- **`tmpfs` para PostgreSQL y MariaDB**: los datos viven en memoria y desaparecen al bajar el contenedor.
- **`healthcheck`** en cada servicio, que `--wait` usa: `pg_isready`, `healthcheck.sh --connect --innodb_initialized` y `sqlcmd ... SELECT 1`. En SQL Server el `$$MSSQL_SA_PASSWORD` evita que Compose interprete la variable (la expande el shell del contenedor). SQL Server tiene `start_period` de 20 s.
- Se baja con `down -v --remove-orphans` (borra también los volúmenes).

Por qué una contraseña con mayúscula, minúscula, número y símbolo: SQL Server rechaza contraseñas más simples. Los generadores (`bd_pruebas.py::generar_contrasena` y el `python3 -c` del CI) lo cumplen.

Relacionado: E-015 (la contraseña de los contenedores salió en el `repr` de un objeto en el informe de fallos de pytest; todo objeto que guarde una contraseña la excluye del `repr`, también en pruebas) y E-018 (una prueba de «no se filtra X» debe provocar primero el caso en que X sí aparecería).

---

## 7. Scripts

### `scripts/bd_pruebas.py`

Maneja los contenedores. Se corre **desde `backend/`**: `uv run python ../scripts/bd_pruebas.py <modo>`.

| Modo | Qué hace |
|---|---|
| `arriba` | Sube los tres contenedores y espera a que estén sanos (`up -d --wait --wait-timeout 600`, luego `ps`). **Exige** `TDS_PRUEBA_CONTRASENA` definida (si no, la contraseña se perdería al terminar) |
| `pruebas [args de pytest]` | Corre `pytest -m bd -v` en `backend/`. Sin la variable: genera una contraseña, sube, prueba y **baja siempre** (ciclo completo). Con la variable definida: usa esa y no baja los contenedores |
| `abajo` | `down -v --remove-orphans`. Compose pide la variable aunque baje: usa la definida o una al azar |
| `e2e [args de Playwright]` | Comprueba que exista `frontend/dist/index.html` (si no: «corra `npm run build`»), sube solo PostgreSQL, corre `npm run e2e` en `frontend/` con la variable en el entorno y baja al terminar (salvo que la variable ya venía definida). Las semillas las carga `frontend/tests/e2e/global-setup.ts` |

Funciones: `generar_contrasena(largo = 24)` (alfabeto de letras, dígitos, `-` y `_`: sin caracteres que Compose, el shell o una URL interpreten; repite hasta que haya mayúscula, minúscula, dígito y símbolo), `_compose(entorno, *args)`, `_entorno(contrasena)`, `arriba`, `abajo`, `pruebas`, `e2e` y `main`. La contraseña **nunca se imprime ni se escribe en un archivo**. Constantes: `RAIZ`, `COMPOSE`, `BACKEND`, `FRONTEND`, `VARIABLE`.

Variante manual: `export TDS_PRUEBA_CONTRASENA="$(python -c "import secrets; print('Aa1-' + secrets.token_urlsafe(18))")"`, luego `arriba`, `pruebas` y `abajo` por separado.

### `scripts/generar_ejemplos.py`

Genera los datos ficticios. Desde `backend/`: `uv run python ../scripts/generar_ejemplos.py`.

- **Semilla fija** (`SEMILLA = 20241222`; cada archivo usa `SEMILLA + n`) con `numpy.random.default_rng`: cada corrida produce el mismo contenido.
- **Se comprueba solo**: `main()` genera dos veces y compara el SHA-256 de cada archivo (`hash_archivo`; para `.xlsx` hashea los miembros del zip sin su metadata, que cambia con la fecha). Si difiere, termina con «No es determinista». Imprime los 16 primeros caracteres de cada huella.
- Funciones: `generar_ventas`, `escribir_csv`, `escribir_parquet` (vía DuckDB) y `fijar_marcas_de_tiempo` (para que Parquet sea determinista), `libro`, `hojas_inventario`, `hojas_libro_chico`, `nombre_ficticio` (sílabas al azar: no corresponde a nadie), `escribir_sqlite`, `filas_eventos`, `escribir_jsonl`, `escribir_json`, `escribir_feather`, `escribir_ancho`, `generar`, `main`.
- Usa `duckdb`, `numpy`, `pyarrow` y `openpyxl` del entorno del backend. Lleva `# ruff: noqa: S608` con la justificación (el SQL solo incluye constantes del script; las rutas van como parámetros).

---

## 8. Datos de ejemplo y fixtures

Todo es **ficticio**. Dos carpetas versionadas (excepciones del `.gitignore` y del hook):

### `datos_ejemplo/` (demo y README)

| Archivo | Contenido |
|---|---|
| `ventas.csv`, `ventas.parquet`, `ventas.feather` | Las mismas 5.000 filas de ventas: `fecha`, `region`, `canal`, `producto`, `unidades`, `precio_unitario`, `total`, `devuelto`. Un 2 % de `canal` y de `precio_unitario` están vacíos (y `total` vacío cuando falta el precio) |
| `inventario.xlsx` | Hojas `Stock` (60 filas de datos; la primera fila de datos con celdas vacías, para probar la inferencia de tipos de Excel) y `Proveedores` (12 filas) |
| `tienda.sqlite` | Tablas `clientes` (400) y `pedidos` (3.000, con clave foránea a `clientes`) |
| `eventos.jsonl` | 2.000 filas con un campo anidado `dispositivo` |

Si faltan, se regeneran con el script. La herramienta no los lista por defecto (la carpeta permitida por defecto es `datos/`); para verlos se inicia el servidor con `--datos ../datos_ejemplo`. Dentro pueden aparecer `.tds/` y `.tmp_duckdb/` (ignorados por git y bloqueados por el hook).

### `frontend/tests/fixtures/` (E2E)

| Archivo | Contenido |
|---|---|
| `ventas_mini.csv` | 200 filas con las columnas de ventas |
| `libro_dos_hojas.xlsx` | Hojas `Ventas` (8 filas) y `Regiones` (4 filas) |
| `mal_formado.csv` | Solo el encabezado, sin filas de datos (la herramienta responde 422 «no tiene filas de datos») |
| `mini.json` | 20 filas con un campo anidado |
| `mini.sqlite` | Tablas `clientes` (15) y `pedidos` (60) |
| `mini.feather` | Las 200 filas de `ventas_mini.csv` |
| `ancho_300.csv` | 300 columnas × 200 filas |

`playwright.config.ts` copia estos archivos a una carpeta temporal que el backend de pruebas usa como carpeta de datos.

### `backend/tests/fixtures/`

Los datos de las pruebas del backend se crean en cada prueba (`backend/tests/datos.py`); ver la guía del backend.

---

## 9. Spike 01: motor de datos

`spikes/01-motor-datos/` (README con resultados, generador, medición y pruebas propias; entorno `uv` aparte con `pyproject.toml` y `uv.lock` propios). Respondió dos preguntas antes de elegir tecnología: qué motor de datos usar para que la herramienta funcione igual con 100 mil y con 10 millones de filas, y si conviene subir los archivos o abrirlos por ruta.

Método: datos ficticios (6 columnas con 5 % de nulos) en CSV, Parquet y Excel de 100 mil, 1 millón y 10 millones de filas (Excel hasta 1 millón); seis variantes de motor (`pandas_c`, `pandas_arrow`, `polars_lazy`, `polars_memoria`, `duckdb_archivo`, `duckdb_tabla`) con la misma interfaz y el mismo algoritmo en cada operación (abrir, perfil, página de 100 filas ordenada, agrupar y muestra); 720 casos, cada uno en un proceso nuevo, 3 repeticiones y mediana; límite de 2.000 MB de memoria pico real del proceso. Criterios fijados antes de medir: con 1 millón de filas, perfil en menos de 3 s, página en menos de 300 ms y memoria bajo 2 GB; con 10 millones, completar todo.

Resultado: **DuckDB cargando el archivo en una tabla (`duckdb_tabla`) fue el único que cumplió todos los criterios** (página en 0,01 s y perfil en 0,26–0,40 s con 1 millón; pico máximo de 1.616 MB con 10 millones). pandas no completó el perfil con 10 millones en ninguna de las 12 repeticiones; Polars lazy quedó en el límite (superó los 2.000 MB en 1 de 3 repeticiones); `duckdb_archivo` falló los criterios con Excel. Decisión: ADR 0002 (motor) y ADR 0003. Subir un archivo de 1 GB tarda 2,5–19,3 s según el modo y deja una copia en `%TEMP%` (Starlette copia en disco todo archivo de más de 1 MiB); abrirlo por ruta tarda 0,4 s y no copia: se eligió abrir por ruta desde carpetas permitidas (ADR 0003). La cifra «por ruta» es optimista (el archivo estaba en caché del sistema).

Archivos: `generar.py`, `medir.py`, `motores/` (una variante por archivo y `comun.py`), `subida/` (`servidor.py`, `medir_subida.py`), `tests/` (`test_coinciden.py`, `test_generar.py`, `test_medir.py`, `test_subida.py`), `resultados/` (`resultados.json`, `subida.json` y `resumen.txt` están versionados; `medicion.log` existe en disco pero `.gitignore` ignora `*.log`). Los archivos generados (`archivos/`) se ignoran. Comandos en las reglas del proyecto: `uv sync`, `uv run pytest && uv run ruff check . && uv run ruff format --check . && uv run mypy .` desde `spikes/01-motor-datos/`.

---

## 10. Preparar un equipo nuevo

Requisitos: Windows 11, Git, Python 3.11, [`uv`](https://docs.astral.sh/uv/), Node 24 y, para las pruebas de bases de datos, Docker. Chrome del sistema o el Chromium de Playwright para las E2E.

```bash
# 1. Clonar y activar el hook (una vez por clon)
git clone https://github.com/DiegoVasJobs/Tool_Data_Science.git
cd Tool_Data_Science
git config core.hooksPath .githooks
git checkout dev
```

2. (Opcional, solo el autor) Crear `privado/patrones-nombres.txt` con un patrón de nombre real por línea (se ignora y nunca se versiona). Sin él el hook avisa y no revisa nombres.

```bash
# 3. Backend (desde backend/)
cd backend
uv sync                                  # entorno y dependencias del lockfile
uv run python -m app.preparar            # extensiones excel y sqlite de DuckDB (necesita internet, una vez)
uv run python -c "import duckdb, python_calamine"   # E-002: comprueba que Smart App Control no bloquea los binarios
uv run pytest                            # sin Docker se saltan las pruebas con marcador bd
uv run ruff check . && uv run ruff format --check . && uv run mypy app tests

# 4. Frontend (desde frontend/; en Git Bash use cd "D:/ruta/del/proyecto/frontend" (no /d/...): E-019)
cd ../frontend
npm ci
npm run build
npm run lint && npm run typecheck && npm test

# 5. Datos de ejemplo (si faltan; desde backend/)
uv run python ../scripts/generar_ejemplos.py

# 6. Usar la herramienta (desde backend/; reiniciar después de cada npm run build: E-008)
uv run python -m app --datos ../datos_ejemplo --abrir      # http://127.0.0.1:8765
```

```bash
# 7. E2E (desde frontend/, con el build hecho)
npm run e2e
# Con PostgreSQL real en Docker (desde backend/):
uv run python ../scripts/bd_pruebas.py e2e
# Pruebas de las tres bases de datos (desde backend/):
uv run python ../scripts/bd_pruebas.py pruebas
```

Si falta el Chromium de Playwright: `npx playwright install chromium`, o `E2E_CANAL=chrome npm run e2e` para usar el Chrome del sistema.

Variables del backend: `TDS_CARPETAS_EXTRA` (carpetas extra, separadas por `;`), `TDS_MEMORIA_DUCKDB` (2GB) y `TDS_MAX_TEMP_DUCKDB` (20GB); más los tiempos y topes de `config.py` (ver la guía del backend). La carpeta `datos/` (datos reales) se crea al iniciar y está ignorada y bloqueada por el hook.

El resto de la configuración de GitHub (ruleset, alertas, protección de push) vive en el repositorio remoto, no en el clon.

---
