# Guía paso a paso: Agentic AI aplicada a QA Automation

Esta guía explica, desde cero, qué es un agente de IA aplicado a QA, cómo está construido
este proyecto y cómo defenderlo en una entrevista.

---

## Paso 1. Qué está pidiendo la vacante

> *"Hands-on experience working in an agentic AI setting applied to QA, leveraging autonomous
> or semi-autonomous AI agents to support test generation, execution, or analysis."*

Por partes:

| Frase | Significado | Dónde está en este proyecto |
|---|---|---|
| **agentic AI setting** | Un modelo de IA que no solo responde texto: **toma decisiones y ejecuta acciones** con herramientas, en un ciclo, hasta cumplir un objetivo | `ai_agents/agents/base.py` |
| **autonomous** | El agente actúa sin pedir permiso | `--auto-approve` |
| **semi-autonomous** | El agente propone y un humano aprueba (*human in the loop*) | modo por defecto: cada archivo se aprueba con `y/N` |
| **test generation** | El agente escribe pruebas | Test Generation Agent |
| **execution** | El agente ejecuta las pruebas y reacciona al resultado | herramienta `run_behave` |
| **analysis** | El agente analiza fallos y clasifica la causa | Failure Analysis Agent |

Este proyecto cubre las tres cosas: generación, ejecución y análisis.

---

## Paso 2. Chatbot vs. agente: la diferencia clave

**Usar ChatGPT/Claude en el chat** = tú le pegas un Swagger, te devuelve un `.feature`, tú lo copias,
lo ejecutas, ves que falla, le pegas el error... **Tú eres el ciclo.**

**Un agente** = el modelo hace ese ciclo solo, porque le das **herramientas**:

```
          ┌──────────────────────────────────────────────┐
          │  1. Claude recibe: tarea + reglas + tools     │
          │  2. Claude decide: "llamar run_behave(@store)"│
          │  3. Tu código Python ejecuta la herramienta   │◄── el modelo NUNCA ejecuta nada:
          │  4. El resultado vuelve a Claude              │    solo PIDE; tu código decide si
          │  5. Claude decide el siguiente paso...        │    lo ejecuta (guardrails)
          └──────────── se repite hasta terminar ─────────┘
```

Un agente = **modelo + system prompt + herramientas + ciclo**. Nada más. Todo lo demás
(guardrails, aprobación humana, trazas, límite de costo) es ingeniería para que sea confiable.

---

## Paso 3. Las herramientas (tools): funciones Python normales

Abre `ai_agents/agents/test_generator.py`. Cada herramienta es un método Python:

```python
def run_behave(self, tags: str) -> str:
    """Run Behave scenarios and get a summary: totals, failed steps with their errors, undefined steps.

    Args:
        tags: Behave tag expression, e.g. "@store" or "@ai_generated and @store".
    """
    return json.dumps(behave_tools.run_behave(tags), indent=1, ensure_ascii=False)
```

`beta_tool(...)` del SDK de Anthropic convierte la firma y el docstring en una definición JSON
que el modelo lee. **El docstring es una instrucción para el modelo**: si está mal escrito,
el agente usa mal la herramienta. Escribir buenos docstrings de herramientas es parte del trabajo.

Herramientas del generador:

| Herramienta | Para qué |
|---|---|
| `get_api_spec` | Leer el contrato Swagger del recurso |
| `list_project_files` / `read_project_file` | Entender la arquitectura existente (igual que un QA nuevo en el equipo) |
| `list_step_definitions` | Reutilizar steps existentes en lugar de duplicarlos |
| `send_http_request` | **Pruebas exploratorias**: ver cómo se comporta la API real (no siempre igual que Swagger) |
| `write_project_file` | Escribir código (con guardrails + aprobación humana) |
| `run_behave` | Ejecutar sus pruebas y leer los fallos (ciclo de auto-corrección) |
| `record_finding` | Registrar diferencias Swagger vs. realidad (posibles bugs) |

**Detalle importante:** `run_behave` NO devuelve las miles de líneas de la salida de behave, sino un
resumen (totales, step fallido, error). Menos texto = menos costo y el modelo razona mejor.

---

## Paso 4. Guardrails: lo que el agente NO puede hacer

Un agente autónomo con acceso al disco es peligroso si no se limita. `ai_agents/tools/sandbox.py`:

- Solo escribe `.py`, `.feature`, `.json` dentro de `features/` y `src/`.
- No puede modificar archivos existentes escritos por humanos (excepto `src/enums/endpoint.py`).
- No puede leer `.env` (secretos) ni salir de la carpeta del proyecto (`../../`).

Cuando el agente viola una regla, la herramienta lanza `GuardrailError`; el SDK devuelve ese mensaje
al modelo como error y **el agente cambia de plan** (por ejemplo, crea un módulo nuevo en vez de editar
`base_client.py`).

Los guardrails son código determinista, así que **tienen pruebas unitarias** (`tests/test_sandbox.py`).
Esto es un gran punto de entrevista: *"no confío en el prompt para la seguridad; la garantizo en código y la pruebo"*.

---

## Paso 5. Human in the loop (semi-autónomo)

`ai_agents/tools/approval.py`: antes de escribir, se muestra el diff y se pregunta:

```
The agent wants to CREATE: features/store/place_order.feature
+@ai_generated @store
+Feature: Place an order
...
Approve write of features/store/place_order.feature? [y/N]:
```

Si respondes `N`, el agente recibe "REJECTED" y debe adaptarse. Con `--auto-approve` pasa a autónomo
(útil en CI, donde no hay nadie para aprobar). Saber explicar **cuándo usar cada modo** es exactamente
lo que pide la vacante.

---

## Paso 6. El system prompt: tu conocimiento de QA convertido en reglas

`ai_agents/prompts/test_generator.md` es la "descripción del cargo" del agente. Contiene tu experiencia:

- La regla de capas (`features -> steps -> interactors -> requests`).
- Un step de validación consolidado por operación.
- Datos únicos por ejecución (servidor compartido).
- **Nunca debilitar una aserción para que pase**: si la API viola Swagger, se registra un hallazgo.

Esta última regla es clave: un agente al que le dices "haz que las pruebas pasen" puede "hacer trampa"
cambiando `404` por `200`. Un QA sabe que eso oculta un bug. Ese criterio es tu valor agregado como QA
frente a un desarrollador que solo usa IA.

---

## Paso 7. El ciclo del agente (`ai_agents/agents/base.py`)

```python
runner = client.beta.messages.tool_runner(
    model="claude-opus-5-5",
    system=system_prompt,                 # rol y reglas
    tools=tools,                          # lo que puede hacer
    messages=[{"role": "user", "content": task}],
    max_iterations=40,                    # control de costo
    cache_control={"type": "ephemeral"},  # prompt caching: turnos más baratos
    output_config={"effort": "high"},     # cuánto razona
)
for message in runner:   # cada vuelta = un turno del agente
    ...                  # registramos texto, herramientas llamadas, tokens
```

El *tool runner* del SDK hace el ciclo: llama al modelo, ejecuta las herramientas que pide,
le devuelve los resultados y repite. Nosotros añadimos:

- **Traza** (`reports/ai-agents/*-trace.md`): qué pensó y qué hizo en cada paso. Auditable.
- **Métricas**: turnos, llamadas a herramientas, tokens (costo).
- **Stop reasons**: `refusal` (el modelo se negó), `max_tokens` (respuesta cortada), límite de iteraciones.

---

## Paso 8. El agente de análisis de fallos y Allure

1. `ai_agents/tools/allure_tools.py` lee `reports/allure-results/*-result.json`: cada prueba fallida con
   sus steps, sub-steps y los **adjuntos HTTP** (request/response) que ya genera tu `base_client.py`.
   Tu buen diseño de reportes en PetStore es lo que le da evidencia a la IA.
2. El agente investiga: lee el feature y los validadores, lee Swagger, reproduce la llamada.
3. Llama a `submit_test_analysis` con una categoría **de una lista cerrada** (enum en el esquema JSON):
   así la salida es estructurada y procesable por código, no texto libre.
4. El código escribe el diagnóstico **dentro del reporte de Allure**:
   - adjunto HTML "AI failure analysis" en la prueba,
   - tag `ai:product_bug`,
   - mensaje con prefijo `[AI: PRODUCT_BUG]` + `categories.json` → pestaña *Categories* agrupada por causa.

### Demo con bugs reales

`features/user/known_issues.feature` tiene 2 escenarios que verifican lo que dice Swagger y que la API
real **no cumple** (lo descubriste tú en PetStore, ver `conclusions.txt`):

- `PUT /user/{username}` de un usuario inexistente → Swagger dice 404, la API responde **200**.
- `DELETE /user/{username}` inexistente → 404 pero con **cuerpo vacío** (no un ApiResponse JSON).

Están excluidos de la ejecución normal (`default_tags` en `behave.ini`). Para la demo:

```powershell
.\.venv\Scripts\python -m ai_agents run --tags=@known_issue
.\.venv\Scripts\python -m ai_agents analyze
allure open reports/allure-report
```

---

## Paso 9. Ejecutarlo

1. Crea una API key en https://platform.claude.com (requiere cargar crédito; unos pocos dólares alcanzan
   para practicar).
2. Ponla en `.env`: `ANTHROPIC_API_KEY=...`. **Nunca la subas a git** (`.env` está en `.gitignore`).
3. Para practicar barato: `AI_MODEL=claude-haiku-5-5` en `.env`. Para el mejor resultado: `claude-opus-5-5`.
4. Orden recomendado:
   1. `python -m pytest` (sin IA, gratis)
   2. Demo del analizador (paso 8): una ejecución corta.
   3. `python -m ai_agents generate --resource store` y aprueba/rechaza cada archivo leyendo el diff.
   4. Revisa la traza en `reports/ai-agents/` para entender cómo razonó.

---

## Paso 10. Ejercicios para aprender (hazlos tú)

1. **Rechaza un archivo** durante `generate` y mira en la traza cómo el agente se adapta.
2. **Cambia una regla del prompt** (por ejemplo, "máximo 3 escenarios") y compara resultados.
3. **Agrega una herramienta**: `get_last_allure_summary` o `delete_test_data`. Recuerda: docstring claro + prueba unitaria.
4. **Rompe un test a propósito** (cambia un valor esperado en un validador) y verifica que el analizador lo
   clasifique como `TEST_BUG` y no como `PRODUCT_BUG`.
5. **Mide**: corre el analizador 3 veces sobre los mismos fallos. ¿Da siempre la misma categoría?
   (Esto es evaluar la consistencia de un agente; se llama *eval*.)
6. Ejecuta `generate --resource pet` (más complejo: categorías, tags, imágenes).

---

## Paso 11. Limitaciones (dilo con honestidad en la entrevista)

- El agente puede equivocarse: por eso el modo por defecto pide aprobación y el análisis dice "review before acting".
- Cuesta dinero por ejecución: por eso hay límite de iteraciones, caching y salidas resumidas.
- No es determinista: dos ejecuciones pueden generar código distinto. Las pruebas generadas se revisan como un PR.
- La API pública de PetStore es inestable (servidor compartido): parte de los fallos son del entorno, y el analizador
  tiene una categoría para eso.

---

## Paso 12. Cómo contarlo en una entrevista (1 minuto)

> "Construí una capa de agentes de IA sobre mi framework de automatización de APIs en Python, Behave y Allure.
> Un agente genera pruebas: lee el Swagger, explora la API real, escribe features y steps siguiendo la arquitectura
> por capas del proyecto, las ejecuta y corrige sus propios errores hasta que pasan; cuando la API no cumple
> el contrato, en vez de debilitar la aserción registra el hallazgo. Otro agente hace triage de fallos: lee la
> evidencia HTTP de Allure, reproduce la llamada y clasifica cada fallo como bug de producto, bug del test,
> entorno o flaky, y escribe el diagnóstico dentro del reporte de Allure. Funciona en modo semi-autónomo con
> aprobación humana de cada archivo, o autónomo para CI, y tiene guardrails en código con pruebas unitarias
> que limitan qué puede leer y escribir."
