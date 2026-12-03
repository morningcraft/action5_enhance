package dev.action5.workbench

/**
 * Minimal JSON value model, writer and validator.
 *
 * The loopback backend only needs to *emit* small contract objects and to
 * validate one incoming diagnostics object.  A tiny dependency-free
 * implementation keeps the APK free of extra libraries and, unlike Android's
 * `org.json` stubs, lets the whole server run in a plain JVM unit test.
 *
 * Strings are emitted as UTF-8 JSON (Chinese text is not escaped), arrays and
 * objects preserve insertion order.
 */
sealed class JsonValue {
    object Null : JsonValue()
    data class Bool(val value: Boolean) : JsonValue()
    data class Num(val value: Number) : JsonValue()
    data class Str(val value: String) : JsonValue()
    data class Arr(val values: List<JsonValue>) : JsonValue()
    data class Obj(val values: Map<String, JsonValue>) : JsonValue()

    fun render(): String = StringBuilder().also { writeTo(it) }.toString()

    internal fun writeTo(out: StringBuilder) {
        when (this) {
            is Null -> out.append("null")
            is Bool -> out.append(if (value) "true" else "false")
            is Num -> out.append(
                when (value) {
                    is Int, is Long, is Short, is Byte -> value.toString()
                    is Float -> if (value.isFinite()) value.toString() else "null"
                    is Double -> if (value.isFinite()) value.toString() else "null"
                    else -> value.toString()
                },
            )
            is Str -> writeString(value, out)
            is Arr -> {
                out.append('[')
                values.forEachIndexed { index, element ->
                    if (index > 0) out.append(',')
                    element.writeTo(out)
                }
                out.append(']')
            }
            is Obj -> {
                out.append('{')
                var first = true
                for ((key, element) in values) {
                    if (!first) out.append(',')
                    first = false
                    writeString(key, out)
                    out.append(':')
                    element.writeTo(out)
                }
                out.append('}')
            }
        }
    }

    private fun writeString(text: String, out: StringBuilder) {
        out.append('"')
        for (character in text) {
            when (character) {
                '"' -> out.append("\\\"")
                '\\' -> out.append("\\\\")
                '\n' -> out.append("\\n")
                '\r' -> out.append("\\r")
                '\t' -> out.append("\\t")
                '\b' -> out.append("\\b")
                '\u000C' -> out.append("\\f")
                else -> if (character < ' ') {
                    out.append("\\u").append(character.code.toString(16).padStart(4, '0'))
                } else {
                    out.append(character)
                }
            }
        }
        out.append('"')
    }
}

/** Convert plain Kotlin values (maps, lists, primitives, strings) to [JsonValue]. */
fun json(value: Any?): JsonValue = when (value) {
    null -> JsonValue.Null
    is JsonValue -> value
    is Boolean -> JsonValue.Bool(value)
    is Int -> JsonValue.Num(value)
    is Long -> JsonValue.Num(value)
    is Double -> JsonValue.Num(value)
    is Float -> JsonValue.Num(value)
    is String -> JsonValue.Str(value)
    is Map<*, *> -> JsonValue.Obj(
        LinkedHashMap<String, JsonValue>().apply {
            for ((key, element) in value) put(key.toString(), json(element))
        },
    )
    is Iterable<*> -> JsonValue.Arr(value.map(::json))
    is Array<*> -> JsonValue.Arr(value.map(::json))
    else -> JsonValue.Str(value.toString())
}

fun jsonObject(fields: Map<String, Any?>): JsonValue.Obj = JsonValue.Obj(
    LinkedHashMap<String, JsonValue>().apply {
        for ((key, value) in fields) put(key, json(value))
    },
)

fun jsonObject(vararg fields: Pair<String, Any?>): JsonValue.Obj = jsonObject(linkedMapOf(*fields))

fun jsonArray(values: Iterable<Any?>): JsonValue.Arr = JsonValue.Arr(values.map(::json))

/**
 * Strict JSON parser used to validate the diagnostics request body.
 *
 * Returns `null` for anything that is not a complete, valid JSON document.
 */
object JsonParser {
    fun parse(text: String): JsonValue? = try {
        val parser = Parser(text)
        val value = parser.parseValue()
        parser.skipWhitespace()
        if (parser.atEnd()) value else null
    } catch (_: IllegalArgumentException) {
        null
    }

    private class Parser(private val text: String) {
        private var index = 0

        fun atEnd(): Boolean = index >= text.length

        private fun peek(): Char {
            require(!atEnd()) { "unexpected end of input" }
            return text[index]
        }

        private fun next(): Char {
            val character = peek()
            index += 1
            return character
        }

        fun skipWhitespace() {
            while (!atEnd() && text[index].let { it == ' ' || it == '\t' || it == '\n' || it == '\r' }) index += 1
        }

        fun parseValue(): JsonValue {
            skipWhitespace()
            return when (val character = peek()) {
                '{' -> parseObject()
                '[' -> parseArray()
                '"' -> JsonValue.Str(parseString())
                't' -> {
                    expectLiteral("true")
                    JsonValue.Bool(true)
                }
                'f' -> {
                    expectLiteral("false")
                    JsonValue.Bool(false)
                }
                'n' -> {
                    expectLiteral("null")
                    JsonValue.Null
                }
                else -> if (character == '-' || character.isDigit()) parseNumber() else {
                    throw IllegalArgumentException("unexpected character: $character")
                }
            }
        }

        private fun parseObject(): JsonValue.Obj {
            require(next() == '{') { "expected object" }
            val values = LinkedHashMap<String, JsonValue>()
            skipWhitespace()
            if (peek() == '}') {
                next()
                return JsonValue.Obj(values)
            }
            while (true) {
                skipWhitespace()
                val key = parseString()
                skipWhitespace()
                require(next() == ':') { "expected ':'" }
                values[key] = parseValue()
                skipWhitespace()
                when (next()) {
                    ',' -> continue
                    '}' -> return JsonValue.Obj(values)
                    else -> throw IllegalArgumentException("expected ',' or '}'")
                }
            }
        }

        private fun parseArray(): JsonValue.Arr {
            require(next() == '[') { "expected array" }
            val values = ArrayList<JsonValue>()
            skipWhitespace()
            if (peek() == ']') {
                next()
                return JsonValue.Arr(values)
            }
            while (true) {
                values.add(parseValue())
                skipWhitespace()
                when (next()) {
                    ',' -> continue
                    ']' -> return JsonValue.Arr(values)
                    else -> throw IllegalArgumentException("expected ',' or ']'")
                }
            }
        }

        private fun parseString(): String {
            require(next() == '"') { "expected string" }
            val out = StringBuilder()
            while (true) {
                when (val character = next()) {
                    '"' -> return out.toString()
                    '\\' -> when (val escaped = next()) {
                        '"' -> out.append('"')
                        '\\' -> out.append('\\')
                        '/' -> out.append('/')
                        'b' -> out.append('\b')
                        'f' -> out.append('\u000C')
                        'n' -> out.append('\n')
                        'r' -> out.append('\r')
                        't' -> out.append('\t')
                        'u' -> {
                            require(index + 4 <= text.length) { "truncated unicode escape" }
                            val hex = text.substring(index, index + 4)
                            index += 4
                            out.append(hex.toInt(16).toChar())
                        }
                        else -> throw IllegalArgumentException("invalid escape: $escaped")
                    }
                    else -> {
                        require(character >= ' ') { "control character in string" }
                        out.append(character)
                    }
                }
            }
        }

        private fun parseNumber(): JsonValue.Num {
            val start = index
            if (!atEnd() && text[index] == '-') index += 1
            val digitsStart = index
            while (!atEnd() && text[index].isDigit()) index += 1
            require(index > digitsStart) { "expected digits" }
            if (!atEnd() && text[index] == '.') {
                index += 1
                val fractionStart = index
                while (!atEnd() && text[index].isDigit()) index += 1
                require(index > fractionStart) { "expected fraction digits" }
            }
            if (!atEnd() && (text[index] == 'e' || text[index] == 'E')) {
                index += 1
                if (!atEnd() && (text[index] == '+' || text[index] == '-')) index += 1
                val exponentStart = index
                while (!atEnd() && text[index].isDigit()) index += 1
                require(index > exponentStart) { "expected exponent digits" }
            }
            val literal = text.substring(start, index)
            val number: Number = literal.toIntOrNull()
                ?: literal.toLongOrNull()
                ?: literal.toDouble()
            return JsonValue.Num(number)
        }

        private fun expectLiteral(literal: String) {
            require(index + literal.length <= text.length) { "truncated literal" }
            require(text.regionMatches(index, literal, 0, literal.length)) { "expected $literal" }
            index += literal.length
        }
    }
}
