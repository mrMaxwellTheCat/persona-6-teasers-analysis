# Feature Specification: Pipeline de análisis de teasers

**Feature Branch**: `001-frame-analysis-pipeline`

**Created**: 2026-12-11

**Status**: Draft

**Input**: User description: "source links are in @sources.yml . Check the yml and figure out how to handle it with the scripts. @RUNME.sh should be the only script to run in this machine. The scripts must show the progress, be colorful, be smart and skip what was already downloaded, etc. I want it to have animations and be pretty. There should be an agent skill for an agent to use subagents to check the extracted frames (only after they have been reduced, cleaned and improved using the scripts). After the subagents have checked the frames, the important ones should be more relevant (i.e. copying to another dir), and then even creating a document (presentation?) with the most relevant images, with all the relevant information noted clearly. For example, if there is text in a sign, the slide should extract the text, and also translate it if its in another language. It should make use of subagents to save on tokens wherever the agent can."

## Clarifications

### Session 2026-12-11

- Q: ¿Qué significa "mejorar" los fotogramas? → A: Nitidez y reducción de ruido, sin IA.
- Q: ¿Quién lanza la revisión con subagentes? → A: Lauren, pidiéndosela a su agente; `RUNME.sh` no gasta tokens.
- Q: ¿En qué formato va el documento final? → A: Presentación en PDF.
- Q: Si dos fuentes de un evento son el mismo vídeo (p. ej. el tráiler subido por Atlus y por PlayStation), ¿cuál se usa? → A: La de más detalle (mayor bitrate o resolución); la otra no se revisa.
- Q: ¿Cómo miran los subagentes los fotogramas para ahorrar tokens? → A: Primera pasada con mosaicos de miniaturas para marcar candidatos; segunda pasada a resolución completa solo de los candidatos, para leer el texto.
- Q: ¿Cómo se decide si un fotograma es relevante? → A: Nota de 1 a 5 según texto legible, personajes, lugares, logos o fechas y detalles de lore; entra desde 4.
- Q: ¿Qué parte del resultado de la revisión entra en git? → A: El registro de notas y el PDF; las imágenes relevantes quedan solo en disco.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Preparar los fotogramas de todas las fuentes con un solo comando (Priority: P1)

Lauren apunta en `sources.yml` los eventos donde salió Persona 6 y los vídeos de cada uno, con un tramo opcional. Lanza `RUNME.sh` y, sin más preguntas, el sistema baja cada vídeo (o solo su tramo), saca sus fotogramas, quita los repetidos, limpia los que no sirven y mejora los que quedan. Mientras trabaja, la terminal enseña en color y con animaciones en qué evento, vídeo y paso va, cuánto lleva y cuánto falta. Al terminar, un resumen dice qué se hizo, qué se saltó y qué falló.

**Why this priority**: sin fotogramas preparados no hay nada que revisar ni que presentar. Esta historia sola ya sustituye al asistente interactivo actual y procesa todas las fuentes de golpe.

**Independent Test**: con un `sources.yml` de una fuente corta, `RUNME.sh` deja una carpeta por vídeo con fotogramas preparados y un resumen final, sin hacer ninguna pregunta.

**Acceptance Scenarios**:

1. **Given** un `sources.yml` con dos eventos y tres vídeos, **When** Lauren lanza `RUNME.sh`, **Then** cada vídeo acaba con su carpeta de fotogramas preparados, ordenada por evento, y el resumen lista los tres.
2. **Given** una fuente con `start: 2:10` y sin final, **When** se procesa, **Then** solo se baja y extrae desde el minuto 2:10 hasta el final del vídeo.
3. **Given** una fuente escrita solo como URL, sin `link` ni `start`, **When** se procesa, **Then** se trata como el vídeo entero.
4. **Given** una terminal interactiva, **When** corre el proceso, **Then** se ven barras de progreso, animaciones de espera y colores por estado (en curso, hecho, saltado, error).

---

### User Story 2 - Repetir sin rehacer lo que ya está hecho (Priority: P1)

Lauren añade un vídeo nuevo a `sources.yml` o corta la ejecución a medias, y vuelve a lanzar `RUNME.sh`. El sistema detecta qué fuentes y qué pasos ya están completos, los marca como saltados y solo trabaja en lo que falta.

**Why this priority**: los vídeos pesan cientos de MB y la extracción tarda minutos por vídeo. Rehacerlo todo cada vez haría inútil el flujo de "añado una fuente y relanzo".

**Independent Test**: lanzar `RUNME.sh` dos veces seguidas con el mismo `sources.yml`. La segunda vez no baja ni extrae nada y termina en segundos.

**Acceptance Scenarios**:

1. **Given** todas las fuentes ya procesadas, **When** se relanza `RUNME.sh`, **Then** cada paso de cada fuente sale como saltado y no se baja ningún byte de vídeo.
2. **Given** una ejecución cortada durante la extracción de un vídeo, **When** se relanza, **Then** ese vídeo se retoma o rehace desde el paso incompleto, sin dar por buena una carpeta a medias.
3. **Given** que se cambia el tramo de una fuente ya procesada, **When** se relanza, **Then** esa fuente se trata como nueva y no se mezcla con los fotogramas del tramo anterior.

---

### User Story 3 - Revisión de los fotogramas por un agente con subagentes (Priority: P2)

Con los fotogramas ya preparados, Lauren pide a su agente de código que los analice usando una skill del proyecto. El agente reparte los fotogramas en lotes entre subagentes. Cada subagente mira su lote y devuelve, por fotograma, una nota breve: qué se ve, el texto que aparece (transcrito tal cual), su traducción si está en otro idioma y una puntuación de relevancia con su motivo. El agente principal junta las notas sin cargar las imágenes él mismo y copia los fotogramas relevantes a una carpeta aparte.

**Why this priority**: es el valor central del análisis, pero depende de la historia 1 y puede probarse con cualquier carpeta de fotogramas ya preparada.

**Independent Test**: con una carpeta de fotogramas preparados, invocar la skill y comprobar que aparece la carpeta de relevantes y un registro de notas por fotograma revisado.

**Acceptance Scenarios**:

1. **Given** fotogramas preparados de un vídeo, **When** el agente usa la skill, **Then** cada fotograma tiene una nota en el registro y los marcados como relevantes están copiados en la carpeta de relevantes.
2. **Given** un fotograma con un cartel en japonés, **When** un subagente lo revisa, **Then** la nota incluye el texto original transcrito y su traducción.
3. **Given** un vídeo cuyos fotogramas aún no pasaron por el paso de preparación, **When** el agente intenta revisarlo, **Then** la skill se niega y dice qué falta ejecutar.
4. **Given** una revisión ya hecha y un vídeo nuevo añadido, **When** el agente vuelve a usar la skill, **Then** solo revisa los fotogramas que no tienen nota.

---

### User Story 4 - Documento final con lo relevante (Priority: P3)

A partir de los fotogramas relevantes y sus notas, el agente genera una presentación en PDF ordenada por evento y por momento del vídeo. Cada diapositiva muestra la imagen y, junto a ella, la información clave: qué se ve, el texto extraído, su traducción y de qué vídeo y minuto sale.

**Why this priority**: es el entregable que Lauren comparte o consulta, pero solo tiene sentido cuando ya existen las notas de la historia 3.

**Independent Test**: con una carpeta de relevantes y sus notas, generar el documento y comprobar que cada imagen aparece con su texto, traducción y referencia temporal.

**Acceptance Scenarios**:

1. **Given** fotogramas relevantes con notas, **When** se genera el documento, **Then** cada uno ocupa su propia diapositiva con imagen, descripción, texto original, traducción, evento, vídeo y marca de tiempo.
2. **Given** un fotograma relevante sin texto visible, **When** se genera el documento, **Then** la diapositiva omite los apartados de texto en vez de mostrarlos vacíos.

---

### Edge Cases

- `sources.yml` mezcla fuentes escritas como URL suelta y como objeto con `link` y `start`. Ambas formas son válidas.
- Un tiempo como `2:10` puede leerse como número en vez de como texto. El sistema debe interpretarlo siempre como minutos y segundos.
- La sangría de las listas cambia de un evento a otro en el archivo actual. Un `sources.yml` mal formado se rechaza antes de bajar nada, con la línea del error.
- Un vídeo que ya no existe, es privado o tiene restricción de edad: esa fuente sale como error en el resumen y las demás siguen.
- La misma URL aparece en dos eventos: se baja una sola vez.
- Dos URL distintas de un mismo evento son el mismo vídeo subido por canales diferentes: se usa la versión de más detalle y la otra sale en el resumen como duplicada, sin pasar a la revisión.
- `frames/` y `video/` ya tienen vídeos y fotogramas de otra URL que no figura en `sources.yml`: no se tocan ni se borran.
- Sin espacio en disco, sin red o sin GPU disponible a mitad del proceso: el sistema para esa fuente con un mensaje claro y no deja carpetas a medias marcadas como completas.
- La salida no es una terminal (redirigida a un archivo o a un log): se escribe texto plano, sin códigos de color ni animaciones.
- Un vídeo HDR en formato HLG, que la preparación actual no sabe pasar a SDR: la fuente sale como error explicado.
- Fotogramas con texto en varios idiomas a la vez, o texto que el subagente no lee con seguridad: la nota lo indica en vez de inventar.

## Requirements *(mandatory)*

### Functional Requirements

**Fuentes**

- **FR-001**: El sistema MUST leer `sources.yml` como una lista de eventos con nombre, fecha y fuentes.
- **FR-002**: El sistema MUST aceptar cada fuente como URL suelta o como objeto con `link`, `start` opcional y `end` opcional.
- **FR-003**: El sistema MUST interpretar `start` y `end` como marcas de tiempo (`s`, `m:ss` o `h:mm:ss`). Sin `start` empieza al principio y sin `end` llega al final.
- **FR-003a**: Cuando dos fuentes de un mismo evento son el mismo vídeo, el sistema MUST elegir la de más detalle (mayor bitrate o, a igualdad, mayor resolución), marcar la otra como duplicada de la elegida y dejarla fuera de la revisión y del documento final.
- **FR-004**: El sistema MUST validar el archivo entero antes de empezar y, si algo está mal, decir qué evento, fuente y campo fallan.

**Ejecución y progreso**

- **FR-005**: `RUNME.sh` MUST ser el único punto de entrada que Lauren ejecuta, y MUST procesar todas las fuentes sin preguntas por defecto.
- **FR-006**: El sistema MUST mostrar en todo momento el evento, el vídeo, el paso actual y el progreso del paso (cantidad hecha sobre total).
- **FR-007**: El sistema MUST usar colores por estado y animaciones de espera cuando escribe en una terminal, y texto plano sin códigos de escape cuando no.
- **FR-008**: El sistema MUST terminar con un resumen por fuente: procesada, saltada o con error, con el motivo del error.
- **FR-009**: Un error en una fuente MUST NOT detener las demás.
- **FR-010**: El trabajo pesado MUST ir en la GPU cuando sea posible y con la prioridad de proceso más baja, como ya hace el asistente actual.

**Reanudación**

- **FR-011**: El sistema MUST saltar cada paso ya completado de cada fuente (descarga, extracción, deduplicado, limpieza, mejora) y decir que lo salta.
- **FR-012**: El sistema MUST identificar cada fuente por su vídeo y su tramo, de modo que cambiar el tramo genere una salida distinta.
- **FR-013**: Un paso cortado a medias MUST quedar marcado como incompleto y repetirse en la siguiente ejecución.

**Preparación de fotogramas**

- **FR-014**: El sistema MUST extraer los fotogramas de cada fuente y quitar los repetidos con el criterio del asistente actual (duplicados exactos y casi iguales, conservando los I-frames).
- **FR-015**: El sistema MUST limpiar los fotogramas sin contenido útil (negros, blancos o de fundido total) antes de la revisión.
- **FR-016**: El sistema MUST mejorar los fotogramas que quedan con un realce ligero de nitidez y una reducción de ruido que no inventen detalle. El reescalado con IA queda fuera.
- **FR-017**: Nada de lo que el sistema descarta MUST borrarse de forma definitiva: va a la papelera, como hoy.
- **FR-018**: El sistema MUST dejar marcado qué fuentes tienen la preparación completa, para que la revisión sepa cuáles puede usar.

**Revisión con agentes**

- **FR-019**: El proyecto MUST incluir una skill de agente, disponible para Claude Code y para los agentes que leen `.agents/skills/`, que guíe la revisión de fotogramas.
- **FR-020**: La skill MUST revisar solo fuentes con la preparación completa (FR-018).
- **FR-021**: La skill MUST repartir los fotogramas en lotes entre subagentes, y el agente principal MUST trabajar solo con las notas de texto que devuelven, sin abrir él las imágenes.
- **FR-021a**: La revisión MUST hacerse en dos pasadas. En la primera, los subagentes miran mosaicos de miniaturas y marcan los fotogramas candidatos. En la segunda, otros subagentes miran solo los candidatos a resolución completa y escriben su nota.
- **FR-021b**: Los fotogramas que la primera pasada no marca MUST quedar en el registro con una nota mínima (vistos, no candidatos), para que una repetición no vuelva a revisarlos.
- **FR-022**: Cada nota MUST incluir: fotograma, fuente, marca de tiempo, descripción breve, texto visible transcrito tal cual, idioma del texto, traducción al español si el texto no está en español, puntuación de relevancia de 1 a 5 y motivo. La puntuación sube con el texto legible, los personajes, los lugares, los logos o fechas y los detalles de lore.
- **FR-023**: La skill MUST copiar los fotogramas con relevancia igual o mayor que el umbral (4 por defecto) a una carpeta de relevantes, sin mover ni alterar los originales.
- **FR-024**: La skill MUST guardar las notas en un registro persistente y, al repetirse, revisar solo los fotogramas sin nota.
- **FR-025**: La ejecución de la revisión MUST lanzarse solo cuando Lauren se lo pida a su agente. `RUNME.sh` no gasta tokens: al terminar, dice qué fuentes están listas y qué pedirle al agente.

**Documento final**

- **FR-026**: El sistema MUST generar un documento con los fotogramas relevantes como presentación en PDF, con una diapositiva por fotograma relevante.
- **FR-027**: El documento MUST ordenar los fotogramas por evento y, dentro de cada vídeo, por marca de tiempo.
- **FR-028**: Cada fotograma del documento MUST mostrar imagen, descripción, texto original, traducción, evento, vídeo y marca de tiempo, y omitir los apartados vacíos.
- **FR-029**: La generación del documento MUST usar subagentes para redactar las diapositivas cuando reduzca el gasto de tokens del agente principal.

### Key Entities

- **Evento**: presentación donde salió el juego (nombre, fecha). Agrupa fuentes.
- **Fuente**: vídeo concreto de un evento, con tramo opcional. Se identifica por vídeo y tramo. Puede estar marcada como duplicada de otra fuente del mismo evento.
- **Vídeo descargado**: archivo local de una fuente. Se reutiliza si ya existe.
- **Fotograma preparado**: imagen que sobrevivió a deduplicado, limpieza y mejora. Conserva su número y su marca de tiempo en la fuente.
- **Estado de fuente**: qué pasos de una fuente están completos. Permite saltar y reanudar.
- **Nota de revisión**: lo que un subagente dice de un fotograma (FR-022), o la marca de visto y no candidato (FR-021b).
- **Fotograma relevante**: copia de un fotograma preparado cuya relevancia llega al umbral (4 de 5 por defecto).
- **Documento final**: recopilación ordenada de fotogramas relevantes con sus notas.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: Lauren pasa de un `sources.yml` editado a fotogramas preparados de todas las fuentes ejecutando un único comando y respondiendo cero preguntas.
- **SC-002**: Una segunda ejecución sin cambios en `sources.yml` termina en menos de 30 segundos y no descarga ni extrae nada.
- **SC-003**: En todo momento de la ejecución, Lauren ve en pantalla qué fuente y qué paso se están procesando y cuánto falta del paso.
- **SC-004**: El 100 % de los fotogramas preparados de las fuentes revisadas tiene una nota en el registro.
- **SC-005**: Todo texto legible que aparece en un fotograma relevante figura en el documento final transcrito y, si no está en español, traducido.
- **SC-006**: El agente principal revisa un vídeo entero sin cargar en su contexto ninguna imagen de fotograma.
- **SC-007**: Ninguna ejecución borra de forma definitiva un vídeo ni un fotograma: todo lo descartado se puede recuperar de la papelera.

## Assumptions

- La máquina es la actual: Linux con GPU NVIDIA, `uv`, `ffmpeg` con aceleración por hardware, `yt-dlp` y papelera de escritorio. `RUNME.sh` no instala dependencias del sistema; si falta alguna, lo dice y para.
- La preparación parte del asistente `frames-wizard.py` actual: su extracción, su deduplicado y sus umbrales por defecto (distancia 5.0) se reutilizan sin la parte interactiva.
- Las traducciones van al español, el idioma de trabajo de Lauren. El texto original se conserva siempre.
- La revisión la hace el agente de código de Lauren con sus subagentes. No se usan servicios externos de OCR ni de traducción.
- El umbral de relevancia es 4 sobre 5 por defecto. Lauren puede cambiarlo al invocar la skill.
- Las fechas de `sources.yml` usan el formato `AAAA/MM/DD` del archivo actual.
- Los vídeos, los fotogramas y la carpeta de relevantes quedan fuera de git. El registro de notas y la presentación PDF entran en git.
- Las carpetas existentes en `frames/` y `video/` de vídeos que no están en `sources.yml` se dejan como están.
