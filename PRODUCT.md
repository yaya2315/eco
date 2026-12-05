# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

Leonardo Vega (Black Hole Code, El Salvador): estudiante y emprendedor que usa Eco a diario. Abre el panel en su laptop para revisar lo que Eco guardó, sus pendientes, sus clases y reuniones, y sus finanzas. También puede haber perfiles para otra persona (por ejemplo, un abuelo) en la misma laptop.

## Product Purpose

Eco es una memoria de bolsillo: el teléfono escucha en modo dashcam y guarda solo los momentos que el usuario pide. La laptop los convierte en notas, tareas, recordatorios y respuestas. El panel es donde se revisa y se usa todo eso. Tiene éxito cuando el usuario encuentra rápido lo que necesita y confía en lo que ve.

## Positioning

Todo corre en la laptop del usuario, con IA local y gratuita: nada sale a la nube salvo Telegram y Google cuando él lo conecta. Guarda momentos a pedido, no graba todo el día.

## Operating Context

- Panel web de un solo archivo (`servidor/panel.html`) servido por el servidor en Python en `localhost:8765`.
- Pestañas: Memoria (hoy, pendientes, clase o reunión, Classroom y Calendar), Reuniones (preguntar a reuniones y clases) y Finanzas (cuentas, periodos, movimientos, presupuestos, metas, pagos fijos).
- Se usa también desde el teléfono por Tailscale o Wi-Fi.
- App Android en Kotlin y bot de Telegram como compañeros.

## Capabilities and Constraints

- Sin librerías ni build: HTML, CSS y JavaScript a mano en un solo archivo.
- Todo en español sencillo; nombres y comentarios del código en español.
- No romper lo que funciona: el panel ya hace muchas cosas y todas deben seguir.
- Cambios en el panel requieren reiniciar Eco porque el servidor guarda el archivo en memoria.

## Brand Commitments

- Nombre: Eco. Empresa: Black Hole Code.
- Pedido explícito del usuario (diciembre de 2026): estilo muy minimalista, tonos de negro, rojo difuminado como humo o luz detrás del logo y de los bloques clave, y algunas telarañas sueltas en las esquinas del fondo, pocas, para que no molesten. Él delegó el resto de las decisiones de color.

## Evidence on Hand

Datos reales del usuario en `servidor/datos/eco.db` (no se tocan para probar: se usa una copia). No hay testimonios ni clientes: no inventar.

## Product Principles

1. Lo importante se ve primero; lo demás se queda callado.
2. Funciona sin la nube y sin pagar.
3. Español claro, sin tecnicismos.
4. Nunca perder un dato del usuario.
