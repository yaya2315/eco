package com.blackholecode.eco

import java.text.Normalizer
import java.time.LocalDate
import java.util.Locale

/**
 * Entiende una frase dictada como «gasté 3 dólares en pupusas» cuando la laptop no está al alcance.
 * La laptop lo hace mejor (acción "interpretar"); esto es el plan B para no quedarse sin anotar.
 * Saca el monto (el primer número), la fecha («ayer», «anteayer»), la categoría por palabras clave
 * y deja el resto como nota.
 */
internal object VozFinanzas {

    /** Lo que se entendió de la frase. [monto] va en centavos. */
    class Entendido(
        val tipo: String,
        val monto: Long,
        val categoria: String,
        val nota: String,
        val fecha: String,
    )

    /** Palabras que delatan cada categoría (sin tildes y en minúsculas). La primera que aparezca gana. */
    private val PALABRAS_GASTO: List<Pair<String, List<String>>> = listOf(
        "restaurantes" to listOf("pupusa", "restaurante", "almuerzo", "cena", "desayuno", "pizza", "hamburguesa", "pollo", "tacos", "cafe", "comida rapida", "chucherias", "helado", "refresco", "soda"),
        "comida" to listOf("super", "supermercado", "mercado", "despensa", "tienda", "verdura", "fruta", "pan", "leche", "huevos", "arroz", "frijoles"),
        "transporte" to listOf("bus", "buseta", "microbus", "uber", "taxi", "gasolina", "combustible", "pasaje", "parqueo", "metro", "indrive"),
        "educacion" to listOf("universidad", "cuota", "colegiatura", "libro", "curso", "copias", "fotocopias", "cuaderno", "matricula"),
        "salud" to listOf("farmacia", "medicina", "pastillas", "doctor", "consulta", "clinica", "dentista", "hospital"),
        "tecnologia" to listOf("cargador", "audifonos", "celular", "telefono nuevo", "laptop", "computadora", "teclado", "mouse", "memoria"),
        "suscripciones" to listOf("netflix", "spotify", "suscripcion", "youtube premium", "disney", "icloud", "google one", "chatgpt", "claude"),
        "hogar" to listOf("luz", "agua", "internet", "alquiler", "renta", "cable", "gas"),
        "ropa" to listOf("ropa", "zapatos", "camisa", "pantalon", "barberia", "corte de pelo", "perfume", "desodorante"),
        "ocio" to listOf("cine", "juego", "videojuego", "fiesta", "salida", "concierto", "boliche", "steam", "playa"),
        "regalos" to listOf("regalo", "cumpleanos", "mama", "papa", "hermano", "hermana", "novia", "novio"),
        "recargas" to listOf("recarga", "saldo", "paquete", "megas", "datos"),
        "deudas" to listOf("deuda", "prestamo", "tarjeta", "cuota del banco"),
        "publicidad" to listOf("publicidad", "anuncio", "facebook ads", "instagram ads", "promocion"),
        "impuestos" to listOf("impuesto", "tramite", "dui", "pasaporte", "multa", "alcaldia"),
        "trabajo" to listOf("hosting", "dominio", "herramienta", "licencia", "material de trabajo"),
    )
    private val PALABRAS_INGRESO: List<Pair<String, List<String>>> = listOf(
        "clientes" to listOf("cliente", "proyecto", "pagina web", "diseno", "freelance", "trabajo"),
        "sueldo" to listOf("sueldo", "salario", "quincena", "planilla"),
        "mesada" to listOf("mesada", "mama", "papa", "familia", "abuela", "abuelo"),
        "ventas" to listOf("vendi", "venta", "ventas"),
        "regalo" to listOf("regalo", "regalaron", "cumpleanos"),
        "reembolso" to listOf("reembolso", "devolvieron", "me pagaron lo que", "cobre"),
    )
    private val DICE_INGRESO = listOf("me pagaron", "me dieron", "recibi", "cobre", "gane", "vendi", "me depositaron", "ingreso", "me regalaron", "me devolvieron")

    /** Números dichos con palabras, por si el dictado no los pone en cifras. */
    private val NUMEROS = mapOf(
        "un" to 1, "uno" to 1, "una" to 1, "dos" to 2, "tres" to 3, "cuatro" to 4, "cinco" to 5, "seis" to 6,
        "siete" to 7, "ocho" to 8, "nueve" to 9, "diez" to 10, "once" to 11, "doce" to 12, "quince" to 15,
        "veinte" to 20, "treinta" to 30, "cuarenta" to 40, "cincuenta" to 50, "cien" to 100, "mil" to 1000,
    )

    /** Palabras que no aportan a la nota («gasté 3 dólares en pupusas» → «Pupusas»). */
    private val RELLENO = setOf(
        "gaste", "pague", "compre", "me", "costo", "costaron", "en", "de", "del", "por", "para", "el", "la", "los", "las",
        "un", "una", "unos", "unas", "dolar", "dolares", "dolaritos", "pesos", "centavos", "ctvs", "y", "con", "hoy", "ayer",
        "anteayer", "antier", "pagaron", "dieron", "recibi", "cobre", "gane", "vendi", "depositaron", "al", "a", "mi", "mis",
        "que", "fue", "fueron", "son", "es", "lo", "cuesta", "salio", "salieron", "$", "usd",
    )

    /** ¿Aparece [clave] como palabra completa (o en plural) en [texto]? Así «gas» no cuenta dentro de «gasté». */
    private fun tiene(texto: String, clave: String): Boolean =
        Regex("(?<![a-z])" + Regex.escape(clave) + "(s|es)?(?![a-z])").containsMatchIn(texto)

    private fun limpio(s: String): String =
        Normalizer.normalize(s.lowercase(Locale.ROOT), Normalizer.Form.NFD).replace(Regex("\\p{M}+"), "")

    /** Devuelve null si en la frase no hay un monto. [tipoPestana] decide cuando la frase no dice si es gasto o ingreso. */
    fun entender(frase: String, tipoPestana: String): Entendido? {
        val texto = limpio(frase).replace(',', '.')
        val tipo = when {
            DICE_INGRESO.any { tiene(texto, it) } -> "ingreso"
            Regex("\\b(gaste|pague|compre)\\b").containsMatchIn(texto) -> "gasto"
            else -> if (tipoPestana == "ingreso") "ingreso" else "gasto"
        }

        // El monto: «3», «3.50», «3 con 50», o con palabras («tres dólares»).
        var centavos = 0L
        val cifra = Regex("(\\d+(?:\\.\\d{1,2})?)(?:\\s*(?:con|y)\\s*(\\d{1,2})\\s*(?:centavos|ctvs)?)?").find(texto)
        if (cifra != null) {
            val base = cifra.groupValues[1].toDoubleOrNull() ?: 0.0
            centavos = Math.round(base * 100)
            val extra = cifra.groupValues[2]
            if (extra.isNotEmpty() && !cifra.groupValues[1].contains('.')) centavos += extra.toLong()
        } else {
            var suma = 0
            for (palabra in texto.split(Regex("[^a-z]+"))) {
                val n = NUMEROS[palabra] ?: continue
                suma = if (n == 1000) maxOf(suma, 1) * 1000 else suma + n
            }
            centavos = suma * 100L
        }
        if (centavos <= 0L) return null

        val hoy = LocalDate.now()
        val fecha = when {
            Regex("\\b(anteayer|antier)\\b").containsMatchIn(texto) -> hoy.minusDays(2)
            Regex("\\bayer\\b").containsMatchIn(texto) -> hoy.minusDays(1)
            else -> hoy
        }.toString()

        val tabla = if (tipo == "ingreso") PALABRAS_INGRESO else PALABRAS_GASTO
        val categoria = tabla.firstOrNull { (_, palabras) -> palabras.any { tiene(texto, it) } }?.first
            ?: if (tipo == "ingreso") "otros_ingresos" else "otros"

        // La nota: las palabras de la frase original que no son relleno ni el número.
        val nota = frase.split(Regex("\\s+"))
            .filter { p ->
                val l = limpio(p).trim('.', ',', '¡', '!', '¿', '?', '«', '»', '"')
                l.isNotEmpty() && l !in RELLENO && l !in NUMEROS && !l.any { it.isDigit() }
            }
            .joinToString(" ") { it.trim('.', ',', '¡', '!', '¿', '?', '«', '»', '"') }
            .take(80)
            .replaceFirstChar { it.titlecase(Locale.getDefault()) }

        return Entendido(tipo, centavos, categoria, nota, fecha)
    }
}
