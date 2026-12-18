
# 🏙️ Donosti_AI

### Inteligencia artificial aplicada a la movilidad urbana de San Sebastián

Donosti_AI es un proyecto de ciudad inteligente (*Smart City*) que utiliza inteligencia artificial y análisis de datos para optimizar la movilidad urbana en una simulación de San Sebastián (Donostia).

El sistema actúa como un gestor autónomo capaz de recopilar información, analizar patrones de movilidad, predecir situaciones futuras y tomar decisiones para mejorar la eficiencia del transporte urbano.

Su objetivo principal es **reducir la congestión del tráfico y optimizar los recursos de movilidad mediante decisiones inteligentes basadas en datos**.

---

## 🎯 Objetivos del proyecto

- 🚗 **Optimización del tráfico:** analizar el estado de la circulación y anticipar posibles congestiones.
- 🚌 **Gestión inteligente del transporte público:** adaptar los recursos de transporte a la demanda estimada.
- 🚲 **Movilidad sostenible:** optimizar la disponibilidad y distribución de bicicletas.
- 🚦 **Control inteligente de semáforos:** ajustar su funcionamiento según las condiciones del tráfico.
- 🤖 **Automatización mediante IA:** utilizar modelos predictivos para apoyar la toma de decisiones.
- 📊 **Monitorización:** centralizar los datos y facilitar el seguimiento del comportamiento de la ciudad.

## ⚙️ Funcionamiento

Donosti_AI sigue un flujo de trabajo basado en la recopilación, transformación, análisis y utilización de datos.

1. **Recopilación de datos:** obtiene información de movilidad mediante servicios REST API.
2. **Procesamiento (ETL):** organiza y transforma los datos para su posterior análisis.
3. **Análisis y predicción:** los modelos de inteligencia artificial identifican patrones y estiman la evolución del tráfico y la demanda.
4. **Toma de decisiones:** el gestor utiliza las predicciones para determinar posibles ajustes en los recursos urbanos.
5. **Visualización:** los resultados pueden consultarse mediante herramientas de monitorización.

## 🏗️ Arquitectura del proyecto

El repositorio está organizado en diferentes módulos, cada uno con una responsabilidad específica.

| Directorio | Responsabilidad |
|---|---|
| `chatbot/` | Interfaz conversacional e interacción con el sistema. |
| `collector/` | Recopilación de información mediante APIs. |
| `config/` | Configuración general del proyecto. |
| `dashboard/` | Visualización y monitorización de datos. |
| `data/` | Almacenamiento y organización de datos. |
| `docs/` | Documentación del proyecto. |
| `etl/` | Procesamiento y transformación de datos. |
| `manager/` | Gestión y coordinación de las decisiones del sistema. |
| `models/` | Modelos de inteligencia artificial y predicción. |
| `notebooks/` | Experimentación y análisis de datos. |

### Flujo general

```mermaid
flowchart TD
    A["Fuentes de datos / REST APIs"] --> B["Collector"]
    B --> C["ETL"]
    C --> D["Data"]
    D --> E["Models - IA"]
    E --> F["Manager"]
    F --> G["Gestión del tráfico"]
    F --> H["Transporte público"]
    F --> I["Bicicletas"]
    F --> J["Semáforos"]
    E --> K["Dashboard"]
    F --> K
    L["Chatbot"] <--> F
```

## 🧠 Inteligencia artificial

La inteligencia artificial constituye el núcleo del proyecto.

Los modelos predictivos permiten analizar los datos históricos y actuales para estimar:

- Evolución del tráfico.
- Demanda de transporte público.
- Necesidades de movilidad.
- Posibles situaciones de congestión.

A partir de estas estimaciones, el módulo de gestión puede utilizar la información para proponer o ejecutar ajustes en los diferentes recursos de movilidad.

## 🚀 Instalación

Clona el repositorio:

```bash
git clone https://github.com/K4iserDev/Donosti_AI.git
```

Accede al directorio:

```bash
cd Donosti_AI
```

Arranca todo (necesita Docker y acceso a la red del simulador):

```bash
docker compose up -d --build
```

El dashboard queda en `http://localhost:8501`.

## 🗄️ Flujo de datos

| Capa | Dónde | Contenido |
|---|---|---|
| Bronze | MongoDB (`trafikoa`, `autobusak`...) | Datos tal como llegan de la API |
| Silver | MongoDB (`*_garbia`) y `data/processed/` | Datos limpios |
| Gold | MongoDB (`gold_*`) y `data/gold/` | Medias por zona, día y hora |
| Calidad | MongoDB (`*_warnings`, `*_rejected`, `etl_quality_logs`) | Problemas detectados |

El collector y el ETL se ejecutan cada 60 segundos. Las bicis se publican cada 15 minutos; el resto, cada 5.

**Reprocesar el histórico** (tras cambiar la limpieza o el catálogo de sensores):

```bash
docker compose stop etl
docker compose build etl
docker compose run --rm etl python -u -m etl.reprocesar
docker compose up -d etl
```

**Recalcular rechazos y avisos** (no cambia los datos, solo el registro de problemas):

```bash
docker compose stop etl
docker compose run --rm etl python -u -m etl.incidencias
docker compose up -d etl
```

**Copias de seguridad:** el servicio `backup` guarda una al día en `../datos/backups` y conserva 7 días.

```bash
# Hacer una copia ahora
docker compose exec backup bash /backup.sh once
# Restaurar en una base aparte, sin tocar la actual
docker compose exec backup mongorestore --host mongodb --gzip --archive=/backups/ARCHIVO.gz \
  --nsFrom='smartcity_donostia.*' --nsTo='prueba_restauracion.*'
```

**Tests:**

```bash
pip install -r requirements.txt pytest
python -m pytest tests
```

## 📁 Estructura del repositorio

```text
Donosti_AI/
│
├── chatbot/
├── collector/
├── config/
├── dashboard/
├── data/
├── docs/
├── etl/
├── manager/
├── models/
└── notebooks/
```

## 🌍 Visión del proyecto

Donosti_AI busca explorar cómo la inteligencia artificial puede contribuir a construir ciudades más eficientes, conectadas y sostenibles.

Mediante la simulación de un entorno urbano inteligente, el proyecto plantea un sistema capaz de pasar de una gestión reactiva del tráfico a una gestión predictiva y automatizada.

La iniciativa toma como referencia San Sebastián (Donostia), utilizando su contexto urbano como escenario para experimentar con nuevas soluciones de movilidad inteligente.

## 🔮 Posibles líneas de evolución

- Incorporación de nuevas fuentes de datos urbanos.
- Mejora de los modelos predictivos mediante aprendizaje automático.
- Optimización de rutas y frecuencias del transporte público.
- Simulación de diferentes escenarios de movilidad.
- Integración de métricas de sostenibilidad y emisiones.
- Evaluación del impacto de las decisiones automatizadas.

## 👨‍💻 Autores

**K4iserDev**·**Goiko18**·**Izaniatx**

- GitHub: [@K4iserDev](https://github.com/K4iserDev)
- Repositorio: [Donosti_AI](https://github.com/K4iserDev/Donosti_AI)

---

<p align="center">
  <b>Donosti_AI — Hacia una movilidad urbana más inteligente.</b>
  <br>
  Construyendo el futuro de las Smart Cities con inteligencia artificial.
</p>
