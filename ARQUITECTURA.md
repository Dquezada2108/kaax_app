# Kaax · Arquitectura de servidores

Propuesta de arquitectura para los dos componentes del proyecto: **el Robot** (Raspberry Pi 5) y **la Web**, que evolucionará a **App con React Native**. Incluye la integración obligatoria de **SonarQube** en el flujo de CI/CD.

**Resumen:** Firebase es el único backend (monolito modular, sin servidores propios que parchear). La Raspberry Pi es el único servidor físico. SonarQube Cloud funciona como puerta obligatoria dentro de GitHub Actions: nada llega a la web, a Firebase ni a los robots sin pasarla.

---

## Contenido

1. [Contexto actual](#1-contexto-actual)
2. [Principios de diseño](#2-principios-de-diseño)
3. [Diagrama lógico](#3-diagrama-lógico)
4. [Desglose de servidores](#4-desglose-de-servidores)
5. [Estructura del repositorio](#5-estructura-del-repositorio)
6. [Flujo de seguridad con SonarQube](#6-flujo-de-seguridad-con-sonarqube)
7. [Esqueleto del pipeline](#7-esqueleto-del-pipeline)
8. [Hallazgos que la arquitectura corrige](#8-hallazgos-que-la-arquitectura-corrige)
9. [Hoja de ruta](#9-hoja-de-ruta)

---

## 1. Contexto actual

| Pieza | Hoy |
|---|---|
| **Robot** | Raspberry Pi 5 con hotspot WiFi `Kaax` (10.42.0.1, alcance 50–80 m). Servicio `kaax` (`pi/pi_robot.py`, aiohttp) que arranca solo. HTTPS en 8443 con CA propia; el 8080 sirve la misma API sin cifrar. |
| **Protocolo** | WebSocket: entra `CMD`, `ROL`, `STOP`; sale telemetría cada 1 s (posición, fix, velocidad, rumbo). Paro automático si en 1.5 s no llega ninguna orden. |
| **Otros servicios de la Pi** | Video MJPEG y fotos, diagnóstico GPS, administración remota (estado, logs, cambio de red con regreso al hotspot, reiniciar, apagar, actualizar con `git pull`). |
| **Web** | Sitio estático en GitHub Pages desde `docs/`, HTML + JS sin framework, PWA instalable que abre sin internet. Solo Chrome/Edge. |
| **Datos** | Firebase Auth (Google y correo) + Firestore (`users`, `teams`, `teams/{id}/sessions`) con reglas en `firestore.rules`. |
| **Servicios externos** | Open-Meteo (clima), tiles de OpenStreetMap, Teachable Machine (visión en el navegador), Ollama Cloud (análisis con IA). |
| **CI/CD** | No existe. Lo que entra a `main` se publica al instante en Pages, y el botón *Actualizar* de la Pi hace `git pull` de `main`. |

**Requisito nuevo:** la web debe pasar a **React** y después a **App con React Native**.

---

## 2. Principios de diseño

- **El robot no depende de la nube.** En el agua no hay internet. El dispositivo del operador es el puente: habla con la Pi por el hotspot y sincroniza con Firestore cuando vuelve la red (*offline-first*).
- **Sin servidores que mantener.** Nada de VMs, Kubernetes, microservicios ni API REST propia entre la app y la base de datos. Todo es servicio administrado, salvo la Pi.
- **Un repo, un núcleo compartido.** La web (React) y la app (React Native) comparten un paquete TypeScript con la lógica: protocolo, cálculos de sesión, acceso a datos.
- **Nada se despliega sin Quality Gate verde.** Web, reglas de Firestore, funciones y código del robot pasan por la misma puerta.

**Lo que no se propone, y por qué:** microservicios (un equipo pequeño no puede operarlos), SonarQube autoalojado (requiere VM + PostgreSQL y la edición gratuita no analiza PRs), conexión directa robot → nube (en campo no hay red).

---

## 3. Diagrama lógico

> En VS Code, el diagrama se ve con la extensión *Markdown Preview Mermaid Support*. En GitHub se ve directo.

```mermaid
flowchart LR
  subgraph CAMPO["Campo · sin internet"]
    OP["Web PWA (React) / App (Expo)<br/>teléfono o laptop del operador"]
    subgraph ROBOT["Robot · Raspberry Pi 5"]
      PI["Servidor de borde<br/>pi_robot.py · aiohttp<br/>hotspot Kaax · :8443"]
      HW["ESC · rodillos · GPS · cámara"]
    end
  end

  subgraph FB["Backend · Firebase"]
    AUTH["Firebase Auth"]
    FS[("Cloud Firestore<br/>users · teams · sessions")]
    FN["Cloud Functions<br/>proxy IA · roles"]
    HOST["Firebase Hosting · CDN"]
  end

  subgraph EXT["Servicios externos"]
    OLL["Ollama Cloud"]
    MAP["Open-Meteo · tiles OSM"]
  end

  subgraph SDLC["Entrega y seguridad"]
    GH["GitHub · repo y PRs"]
    GHA["GitHub Actions · CI/CD"]
    SQ["SonarQube Cloud<br/>SAST + Quality Gate"]
    EAS["Expo EAS · builds móviles"]
  end

  OP <-->|"WSS: CMD · ROL · STOP / telemetría 1 s<br/>HTTPS: video MJPEG, admin con token"| PI
  PI --- HW
  OP -->|"login"| AUTH
  OP <-->|"sesiones, sync al volver la red"| FS
  OP -->|"análisis IA"| FN
  FN --> OLL
  OP -.->|"con internet"| MAP
  HOST -->|"PWA cacheada"| OP

  GH -->|"PR / push"| GHA
  GHA <-->|"análisis y veredicto"| SQ
  GHA -->|"solo con gate verde"| HOST
  GHA -->|"reglas"| FS
  GHA -->|"funciones"| FN
  GHA -->|"mueve robot-stable"| GH
  GHA -->|"tag app-v*"| EAS
  PI -.->|"git pull de robot-stable"| GH
```

**Cómo leerlo:**

- **Campo:** el operador controla el robot por WSS dentro del hotspot. No hace falta internet.
- **Backend:** el operador inicia sesión y sus jornadas se guardan en Firestore. Sin red, Firestore las guarda en cola y las sube al volver.
- **Entrega:** cada cambio pasa por GitHub Actions → SonarQube. Solo con el Quality Gate en verde se publica la web, se despliegan reglas y funciones, y se mueve la rama que siguen los robots.

---

## 4. Desglose de servidores

### 4.1 Servidor de borde (Robot)

| | |
|---|---|
| **Nombre** | Raspberry Pi 5 · servicio `kaax` |
| **Función** | Control en tiempo real (WSS), telemetría cada 1 s, paro automático a 1.5 s, video MJPEG, administración remota, hotspot WiFi. |
| **Stack** | Python 3.11 + aiohttp, systemd, NetworkManager, OpenCV, lgpio. TLS con CA local (`pi/setup_tls.sh`). |
| **Justificación** | El control debe ser local, de baja latencia y funcionar sin internet. Ya existe y es el único servidor propio. |

### 4.2 Servidor web / CDN

| | |
|---|---|
| **Nombre** | Firebase Hosting |
| **Función** | Sirve la PWA en React por HTTPS. Crea una URL de vista previa por cada PR. |
| **Stack** | React 18 + TypeScript + Vite + `vite-plugin-pwa` (Workbox), `react-leaflet`, TensorFlow.js. |
| **Justificación** | La web es estática y no necesita servidor de aplicaciones. HTTPS es obligatorio para PWA y para hablar con la Pi por WSS. Las vistas previas permiten revisar antes de publicar. *GitHub Pages también sirve, siempre que despliegue desde Actions y no directo desde `docs/`.* |

### 4.3 Autenticación

| | |
|---|---|
| **Nombre** | Firebase Auth |
| **Función** | Login con Google o correo. Roles `admin` y `tecnico` (perfil en Firestore). |
| **Stack** | Firebase Auth (ya en uso). |
| **Justificación** | Evita guardar contraseñas propias. Ya funciona. |

### 4.4 Servidor de base de datos

| | |
|---|---|
| **Nombre** | Cloud Firestore |
| **Función** | Usuarios, equipos y sesiones de limpieza. Las reglas son la capa de autorización. Caché offline en el cliente. |
| **Stack** | Firestore + `firestore.rules`, probadas con el emulador en CI. |
| **Justificación** | Ya existe, sincroniza sola al volver la red y no requiere administrador de base de datos. |

### 4.5 Servidor de aplicaciones

| | |
|---|---|
| **Nombre** | Cloud Functions for Firebase (2.ª generación) |
| **Función** | Solo lo que no puede vivir en el cliente: proxy de IA con la clave de Ollama en Secret Manager; asignar roles (*custom claims*) al aprobar técnicos; respaldo programado de Firestore (opcional). |
| **Stack** | Node 20 + TypeScript, un solo codebase `functions/` (monolito modular). |
| **Justificación** | Hoy la clave de IA vive en el `localStorage` del navegador y el proxy corre en la Pi, que en campo no tiene internet. **Requiere el plan Blaze** (pago por uso). Con este volumen debería quedar dentro de la cuota gratuita; conviene poner una alerta de presupuesto. |

### 4.6 Servidor de CI/CD

| | |
|---|---|
| **Nombre** | GitHub Actions |
| **Función** | Lint, pruebas, auditoría de dependencias, búsqueda de secretos, análisis Sonar y despliegues. |
| **Stack** | Runners `ubuntu-latest`. Entorno `production`. Dependabot. |
| **Justificación** | El repo ya está en GitHub. No hay Jenkins ni servidor de builds que mantener. |

### 4.7 Servidor de análisis de código

| | |
|---|---|
| **Nombre** | SonarQube Cloud (antes SonarCloud) |
| **Función** | SAST, bugs, *code smells*, duplicación, cobertura, revisión de *Security Hotspots*, comentarios en el PR y **Quality Gate** que bloquea el merge. |
| **Stack** | SaaS + `SonarSource/sonarqube-scan-action`. SonarQube for IDE (antes SonarLint) en VS Code, en modo conectado. |
| **Justificación** | Requisito obligatorio. La versión en la nube analiza ramas y PRs. SonarQube Community autoalojado solo analiza la rama principal y exige una VM con PostgreSQL. Gratis para repos públicos. |

### 4.8 Servidor de builds móviles (fase 2)

| | |
|---|---|
| **Nombre** | Expo EAS |
| **Función** | Compila APK/AAB/IPA, publica en las tiendas (EAS Submit) y envía actualizaciones OTA de JavaScript (EAS Update). |
| **Stack** | Expo SDK (React Native) + TypeScript, compartiendo `packages/core` con la web. |
| **Justificación** | Compila iOS sin tener una Mac. En Android, la app puede traer integrada la CA de Kaax, así los operadores ya no instalan certificados a mano. Lo que depende del navegador (USB por Web Serial, Teachable Machine) se queda en la web o pasa a la Pi. |

### Resumen

| Servidor | Servicio | ¿Propio? | Costo esperado |
|---|---|---|---|
| Borde (Robot) | Raspberry Pi 5 | Sí | Hardware ya comprado |
| Web / CDN | Firebase Hosting | No | Cuota gratuita |
| Autenticación | Firebase Auth | No | Cuota gratuita |
| Base de datos | Cloud Firestore | No | Cuota gratuita |
| Aplicaciones | Cloud Functions | No | Plan Blaze, uso dentro de la cuota gratuita |
| CI/CD | GitHub Actions | No | Gratis (repo público) |
| Análisis de código | SonarQube Cloud | No | Gratis (repo público) |
| Builds móviles | Expo EAS | No | Plan gratuito (fase 2) |

---

## 5. Estructura del repositorio

Monorepo con npm workspaces:

```
kaax_app/
├─ apps/
│  ├─ web/           React + Vite (PWA)  ← reemplaza docs/
│  └─ mobile/        Expo (fase 2)
├─ packages/
│  └─ core/          TypeScript sin UI: protocolo KAAX, cálculos de sesión
│                    y cuadrícula, acceso a Firestore
├─ functions/        Cloud Functions
├─ pi/               robot (Python)
│  └─ tests/         pruebas sin hardware (GPIO, serie y cámara simulados)
├─ firmware/         Heltec (fuera de Sonar al inicio: C/C++ requiere
│                    base de compilación)
├─ firestore.rules   + pruebas en el emulador
├─ sonar-project.properties
└─ .github/workflows/ci.yml
```

---

## 6. Flujo de seguridad con SonarQube

### 6.1 Configuración (una sola vez)

1. Importar el repo en **SonarQube Cloud** y **desactivar el análisis automático**. Si queda encendido, choca con el análisis desde CI.
2. Crear el secreto `SONAR_TOKEN` en GitHub (Settings → Secrets → Actions).
3. **Quality Gate** "Sonar way" sobre código nuevo:
   - 0 bugs nuevos
   - 0 vulnerabilidades nuevas
   - 100 % de Security Hotspots revisados
   - Duplicación ≤ 3 %
   - Cobertura ≥ 60 % al inicio, subir a 80 %
4. **Proteger `main`**: PR obligatorio, 1 aprobación, checks requeridos `quality` y el de Sonar, sin push directo y sin force push.
5. Activar **Dependabot** (alertas y PRs de actualización).

### 6.2 Recorrido de cada cambio (Robot y Web/App)

```
 Programar ──► PR ──► CI: pruebas, auditorías, secretos ──► SonarQube ──► Revisión ──► Merge ──► Despliegue
   (IDE)                                                    Quality Gate   humana                 (gated)
```

1. **Local.** SonarQube for IDE en modo conectado (las mismas reglas que el servidor). Hook *pre-commit* con `gitleaks`, `ruff` y `eslint`.
2. **Rama y PR** hacia `main`.
3. **CI, job `quality`:**
   - **Robot:** `ruff`, `pytest` con cobertura y `pip-audit`. Debe incluir una prueba de que el **paro automático de 1.5 s** detiene motores y rodillos, y otra de que los endpoints de administración **rechazan peticiones sin token**.
   - **Web/App/Functions:** `eslint`, `tsc`, `vitest` con cobertura, `npm audit` y build.
   - **Reglas de Firestore:** pruebas en el emulador. Sonar no analiza las reglas, y son el control de acceso de todo el sistema.
   - **Secretos:** `gitleaks` sobre el diff.
4. **Análisis Sonar.** El scanner sube el código y la cobertura, analiza Python y TS/JS, comenta los problemas en el PR y evalúa el Quality Gate. Con `sonar.qualitygate.wait=true`, el job **falla** si el gate sale en rojo.
5. **Revisión humana.** Quien revisa marca cada Security Hotspot como *Safe* (con justificación) o *Fixed*, y aprueba el código. El merge solo es posible con todo en verde.
6. **Merge a `main`.** El pipeline vuelve a correr sobre `main` (fija la línea base de Sonar) y, solo si pasa, despliega:

| Destino | Cómo | Tipo |
|---|---|---|
| **Web** | Firebase Hosting, canal `live` | Push |
| **Firebase** | `firestore.rules` + funciones | Push |
| **Robot** | CI mueve la rama `robot-stable` a ese commit. Cada Pi la instala con el botón *Actualizar* cuando tiene internet. Para volver atrás, se regresa `robot-stable` al commit anterior. | Pull |
| **App (fase 2)** | Tag `app-v*` → EAS Build + Submit al canal de pruebas internas. Cambios solo de JS: EAS Update. | Push |

**Por qué el robot es *pull*:** los robots no son accesibles desde internet y en campo no tienen red. La puerta de seguridad se aplica sobre la rama que siguen (`robot-stable`), que solo CI puede mover. Para eso, `install.sh` debe dejar la Pi en esa rama (`git checkout robot-stable`); el botón *Actualizar* sigue haciendo `git pull --ff-only` sin cambios.

### 6.3 Qué cubre cada herramienta

| Riesgo | Herramienta |
|---|---|
| Vulnerabilidades en el código (SAST), bugs, calidad | SonarQube Cloud |
| Dependencias vulnerables | Dependabot, `npm audit`, `pip-audit` |
| Secretos en commits | `gitleaks` (pre-commit y CI) |
| Permisos de datos | Pruebas de `firestore.rules` en el emulador |
| Comportamiento de seguridad del robot (paro automático, token) | `pytest` |
| Fallas de diseño (endpoints abiertos, contraseñas por defecto) | Revisión humana; ninguna herramienta SAST las detecta |

---

## 7. Esqueleto del pipeline

### `.github/workflows/ci.yml`

```yaml
name: ci
on:
  pull_request:
  push:
    branches: [main]

jobs:
  quality:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with: { fetch-depth: 0 }                # Sonar necesita historial para "código nuevo"
      - uses: gitleaks/gitleaks-action@v2
        env: { GITHUB_TOKEN: "${{ secrets.GITHUB_TOKEN }}" }

      # Robot
      - uses: actions/setup-python@v5
        with: { python-version: "3.11" }        # la de Raspberry Pi OS Bookworm
      - run: pip install -r pi/requirements.txt -r pi/requirements-dev.txt
      - run: ruff check pi
      - run: pytest pi/tests --cov=pi --cov-report=xml:pi/coverage.xml
      - run: pip-audit -r pi/requirements.txt

      # Web / App / Functions
      - uses: actions/setup-node@v4
        with: { node-version: 20, cache: npm }
      - run: npm ci
      - run: npm run lint && npm run typecheck
      - run: npm test -- --coverage             # vitest → coverage/lcov.info
      - run: npm audit --audit-level=high
      - run: npx firebase-tools emulators:exec --only firestore "npm run test:rules"

      # Puerta de seguridad
      - uses: SonarSource/sonarqube-scan-action@v5
        env: { SONAR_TOKEN: "${{ secrets.SONAR_TOKEN }}" }
        with: { args: -Dsonar.qualitygate.wait=true }   # falla si el gate está en rojo

  deploy:
    needs: quality                              # sin gate verde no hay despliegue
    if: github.event_name == 'push' && github.ref == 'refs/heads/main'
    runs-on: ubuntu-latest
    environment: production
    permissions: { contents: write }
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-node@v4
        with: { node-version: 20, cache: npm }
      - run: npm ci && npm run build -w apps/web
      - uses: google-github-actions/auth@v2
        with: { credentials_json: "${{ secrets.FIREBASE_SA }}" }
      - run: npx firebase-tools deploy --only hosting,firestore:rules,functions --project kaax-cf8da
      - run: git push origin HEAD:robot-stable  # los robots solo siguen esta rama
```

### `sonar-project.properties`

```properties
sonar.organization=<org>
sonar.projectKey=<org>_kaax_app

sonar.sources=apps,packages,functions,pi
sonar.tests=apps,packages,functions,pi
sonar.test.inclusions=**/*.test.ts,**/*.test.tsx,pi/tests/**
sonar.exclusions=**/*.test.ts,**/*.test.tsx,pi/tests/**,**/dist/**,firmware/**

sonar.javascript.lcov.reportPaths=apps/web/coverage/lcov.info,packages/core/coverage/lcov.info,functions/coverage/lcov.info
sonar.python.coverage.reportPaths=pi/coverage.xml
sonar.python.version=3.11
```

> Sonar se puede activar **hoy** sobre el código actual (`sonar.sources=docs,pi`) sin esperar la migración a React. Después solo cambian las rutas.

---

## 8. Hallazgos que la arquitectura corrige

Encontrados al revisar el código. Algunos los marcará Sonar como hotspots; otros son de diseño y hay que corregirlos a mano.

| # | Hallazgo | Riesgo | Corrección |
|---|---|---|---|
| 0 | Token personal de GitHub (`ghp_…`) escrito en la URL del `origin`, en `.git/config` de un equipo de desarrollo. | Cualquiera que copie la carpeta `.git` obtiene acceso al repo. | Revocarlo, cambiar el remote a la URL sin token y autenticar con `gh auth login`. Revisar que las Pi no se hayan clonado con esa URL. |
| 1 | `/ws` (motores y rodillos), cámara, GPS y logs **no piden token**. El hotspot usa por defecto `kaax2026`, publicado en `install.sh`. | Cualquiera conectado al hotspot puede mover el robot y ver la cámara. | Exigir token en el WebSocket y la cámara (por query o primer mensaje). Contraseña de hotspot distinta en cada instalación. |
| 2 | [pi_robot.py:557](pi/pi_robot.py#L557) imprime el token de administración en el journal, y `/api/system/logs` ([pi_robot.py:396](pi/pi_robot.py#L396)) lo entrega sin pedir token. | Cualquiera en el hotspot obtiene el token y puede reiniciar, apagar, actualizar o cambiar de red la Pi. | Dejar de imprimir el token y exigir token en `/api/system/logs`. |
| 3 | CORS refleja cualquier `Origin` ([pi_robot.py:218](pi/pi_robot.py#L218)). | Cualquier página abierta en el navegador del operador puede llamar a la API de la Pi. | Aceptar solo los orígenes de la app. |
| 4 | El puerto 8080 sirve **toda** la API sin cifrar, aunque el README diga que solo sirve para descargar el certificado. | Token y órdenes viajan en claro. | Limitar el 8080 a `/ca.crt`. |
| 5 | Despliegues sin filtro: Pages publica `main` al instante y la Pi hace `git pull` de `main`. | Un error o código malicioso llega directo a producción y a los robots. | Desplegar desde Actions y que los robots sigan `robot-stable`. |
| 6 | Clave de Ollama guardada en `localStorage` y proxy en la Pi. | La clave queda expuesta en cada navegador; el proxy no funciona sin internet. | Moverla a Cloud Functions con Secret Manager. |
| 7 | Login local con SHA-256 sin sal y contraseña por defecto documentada en el `config.js` público. | Las contraseñas se rompen por fuerza bruta en segundos. | Quitar el modo local en producción; usar solo Firebase Auth. |
| 8 | `apiKey` de Firebase en `config.js`. | Es pública por diseño, pero sin restricciones se puede abusar de la cuota. | Restringirla por dominio en Google Cloud y activar App Check. Si Sonar la marca, cerrarla como *Safe* con esta justificación. |

---

## 9. Hoja de ruta

| Fase | Qué | Resultado |
|---|---|---|
| **0 · Urgente** | Revocar el token de GitHub. Corregir hallazgos 1–4 en la Pi. | El robot deja de estar abierto a cualquiera en el hotspot. |
| **1 · Puerta de seguridad** | `ci.yml` + SonarQube Cloud sobre el código actual (`docs/`, `pi/`). Protección de `main`. Rama `robot-stable`. Primeras pruebas del robot (paro automático, token). | Nada se despliega sin Quality Gate verde. |
| **2 · Web en React** | Monorepo, `packages/core`, `apps/web` con Vite + PWA. Firebase Hosting. Cloud Functions para IA y roles. Pruebas de reglas. | Web nueva, clave de IA fuera del navegador. |
| **3 · App móvil** | `apps/mobile` con Expo, reutilizando `packages/core`. EAS Build/Submit/Update. | App Android (y iOS) con la CA de Kaax integrada en Android. |
