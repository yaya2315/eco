# Diseño de Eco (panel)

Una habitación oscura con una sola brasa. El panel vive en negros por capas; el rojo casi nunca es relleno: es luz que sale de detrás del logo y del bloque que importa en cada apartado. Lo demás se queda callado.

## Color

| Token | Valor | Para qué |
|---|---|---|
| `--void` | `#070708` | Fondo de la página |
| `--surface` | `#0E0E10` | Columnas y tarjetas |
| `--surface-2` | `#151518` | Controles, filas al pasar el mouse |
| `--surface-3` | `#1C1C20` | Lo elegido (pestaña, filtro, reunión abierta) |
| `--line` | `#212126` | Líneas finas; al pasar el mouse, `#3E3E46` |
| `--text` / `--muted` / `--faint` | `#EDEDEF` / `#A1A1A8` / `#8A8A93` | Texto principal, secundario y de apoyo |
| `--acento` | `#E2343B` | La brasa: humo, foco, cursor, barra del periodo actual, momentos importantes |
| `--acento-hondo` | `#8E141B` | La parte oscura del humo |
| `--acento-suave` | `#F2797D` | Rojo que se lee sobre negro (enlaces, foco) |
| `--claro` / `--tinta` | `#ECECEE` / `#0A0A0B` | Botones principales (claros con letra negra) |
| `--live` / `--warn` / `--rec` | `#3DDC97` / `#FFB547` / `#FF5A5F` | Solo estados: funciona, atención, error o grabando |

Reglas:

- **Una brasa por apartado.** Memoria: «Clase o reunión» (en la computadora el humo sale de detrás de la columna derecha). Reuniones: la conversación. Finanzas: «Te queda». Más el humo fijo detrás del logo.
- La brasa se hace con la clase `.brasa`: el humo va en `::before` (degradados radiales rojos con desenfoque, se mueven despacio) y el fondo de la tarjeta en `::after`, así solo se ve la luz que escapa por los bordes. Una tarjeta con `.brasa` no puede tener `overflow` que la recorte.
- Mientras graba, la tarjeta lleva `.encendida`: el humo respira más rápido y más vivo.
- Los botones principales son claros, no rojos: el rojo queda para la luz y para el peligro.
- Lo secundario (resúmenes, enlaces de origen, marcadores) va en gris, no en color.
- Los colores de categoría de Finanzas vienen del servidor; el panel los apaga un 35 % hacia el gris con `tono()` para que convivan con los negros.
- Con «reducir movimiento» del sistema, el humo se queda quieto.

## Telarañas

Tres telarañas finas (`#telarana`, un solo `<symbol>` reutilizado) en las esquinas: arriba a la derecha (7.5 %), abajo a la izquierda (6 %) y abajo a la derecha (5 %, se oculta en el teléfono). Fijas, detrás de todo, nunca tapan texto. No agregar más.

## Espacio

- Escala: 4, 8, 12, 16, 24, 32, 48 px (`--s1` a `--s7`).
- Entre columnas y bloques: `--hueco` = `clamp(16px, 1.4vw, 24px)`.
- Encabezado a columnas: 24 px. Relleno de columnas y tarjetas: 24 px (Finanzas 16 × 24).
- Radios: 8 / 12 / 16 px; botones y filtros en píldora.

## Letra

Segoe UI Variable (sistema). Títulos de columna 22–28 px («Hoy», «Pendientes»), títulos de tarjeta 17–19 px, texto 16 px, apoyo 13–14 px. Las etiquetas en mayúsculas pequeñas (Finanzas) van en `--faint` para no competir con los números.

## Superficies

Planas: negro sobre negro con una línea fina. Sin degradados en las tarjetas y sin sombras de color sin desplazamiento. Barras de desplazamiento, selección de texto y cursor usan la paleta.
