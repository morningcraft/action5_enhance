package dev.action5.workbench

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** Round-trip and rejection tests for the dependency-free JSON helper. */
class JsonTest {

    @Test
    fun `renders the contract objects with stable field order`() {
        val value = jsonObject(
            linkedMapOf(
                "contract_version" to 1,
                "platform" to "android",
                "capabilities" to linkedMapOf("edl" to false, "shutdown" to true),
                "extensions_installed" to null,
                "routes" to emptyList<Any?>(),
            ),
        )
        assertEquals(
            "{\"contract_version\":1,\"platform\":\"android\",\"capabilities\":{\"edl\":false,\"shutdown\":true}," +
                "\"extensions_installed\":null,\"routes\":[]}",
            value.render(),
        )
    }

    @Test
    fun `escapes strings so the output parses back unchanged`() {
        val text = "引号\" 反斜杠\\ 换行\n 制表\t 控制\u0001 中文"
        val rendered = jsonObject(mapOf("message" to text)).render()
        val parsed = JsonParser.parse(rendered)
        assertTrue(parsed is JsonValue.Obj)
        assertEquals(text, ((parsed as JsonValue.Obj).values["message"] as JsonValue.Str).value)
    }

    @Test
    fun `round trips nested arrays objects numbers booleans and null`() {
        val value = json(
            linkedMapOf(
                "list" to listOf(1, -2, 3.5, true, false, null, "x"),
                "nested" to linkedMapOf("a" to listOf(linkedMapOf("b" to "c"))),
            ),
        )
        val parsed = JsonParser.parse(value.render())
        assertEquals(value, parsed)
    }

    @Test
    fun `rejects malformed documents`() {
        for (bad in listOf("", "{", "{\"a\":}", "[1,]", "{\"a\" 1}", "true false", "nul", "\"unterminated")) {
            assertNull("expected parse failure for: $bad", JsonParser.parse(bad))
        }
    }

    @Test
    fun `accepts a complete diagnostics object`() {
        val parsed = JsonParser.parse("""{"schema":1,"state":{"mode":"android"},"items":[1,2,3]}""")
        assertTrue(parsed is JsonValue.Obj)
        assertEquals(3, ((parsed as JsonValue.Obj).values["items"] as JsonValue.Arr).values.size)
    }
}
