package dev.action5.workbench

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class CloudCatalogTest {
    private val profile = "ac204-b4deabe-5.15.123-ab602"

    private fun catalog(vararg entries: Pair<String, String>): ByteArray {
        val packages = entries.joinToString(",") { (id, version) ->
            """{"id":"$id","version":"$version","requires":{"foundation":">=0.4.1,<0.5.0"},"url":"packages/a5-$id-$version-$profile.tar.gz","sha256":"${"a".repeat(64)}","signature":"${"A".repeat(86)}==","size":1000,"notes":"test"}"""
        }
        return """{"schema":1,"profile":"$profile","generated_at":"2026-12-02T00:00:00Z","packages":[$packages]}"""
            .toByteArray()
    }

    @Test
    fun `newer cloud package wins`() {
        val parsed = CloudCatalog.parse(catalog("photo-enhance" to "0.4.5"), profile)
        val selection = CloudCatalog.resolve(
            local = mapOf("photo-enhance" to "0.4.4"),
            installed = emptyMap(),
            catalog = parsed,
        ).getValue("photo-enhance")
        assertEquals(CloudCatalog.Source.CLOUD, selection.source)
        assertEquals("online-newer", selection.reason)
        assertEquals("0.4.5", selection.version)
    }

    @Test
    fun `equal version uses local`() {
        val parsed = CloudCatalog.parse(catalog("photo-enhance" to "0.4.4"), profile)
        val selection = CloudCatalog.resolve(
            local = mapOf("photo-enhance" to "0.4.4"),
            installed = emptyMap(),
            catalog = parsed,
        ).getValue("photo-enhance")
        assertEquals(CloudCatalog.Source.LOCAL, selection.source)
        assertEquals("same-version-local", selection.reason)
    }

    @Test
    fun `missing catalog falls back to local`() {
        val selection = CloudCatalog.resolve(
            local = mapOf("photo-enhance" to "0.4.4"),
            installed = emptyMap(),
            catalog = null,
        ).getValue("photo-enhance")
        assertEquals(CloudCatalog.Source.LOCAL, selection.source)
        assertEquals("online-missing", selection.reason)
    }

    @Test
    fun `older cloud never downgrades local or installed`() {
        val parsed = CloudCatalog.parse(catalog("photo-enhance" to "0.4.2"), profile)
        val selection = CloudCatalog.resolve(
            local = mapOf("photo-enhance" to "0.4.4"),
            installed = mapOf("photo-enhance" to "0.4.4"),
            catalog = parsed,
        ).getValue("photo-enhance")
        assertEquals(CloudCatalog.Source.LOCAL, selection.source)
        assertEquals("local-newer", selection.reason)
        assertEquals("0.4.4", selection.version)
    }

    @Test
    fun `catalog rejects wrong profile and unsafe url`() {
        val badProfile = catalog("photo-enhance" to "0.4.4")
            .toString(Charsets.UTF_8)
            .replace(profile, "other-profile")
            .toByteArray()
        try {
            CloudCatalog.parse(badProfile, profile)
            throw AssertionError("wrong profile accepted")
        } catch (expected: IllegalArgumentException) {
            assertTrue(expected.message!!.contains("当前设备"))
        }
        val unsafe = catalog("photo-enhance" to "0.4.4")
            .toString(Charsets.UTF_8)
            .replace("packages/a5-photo-enhance", "https://evil.example/a5-photo-enhance")
            .toByteArray()
        try {
            CloudCatalog.parse(unsafe, profile)
            throw AssertionError("absolute URL accepted")
        } catch (expected: IllegalArgumentException) {
            assertTrue(expected.message!!.contains("相对路径"))
        }
    }

    @Test
    fun `catalog rejects unknown and duplicate ids`() {
        val unknown = catalog("Bad_ID" to "1.0.0")
        try {
            CloudCatalog.parse(unknown, profile)
            throw AssertionError("unknown id accepted")
        } catch (expected: IllegalArgumentException) {
            assertTrue(expected.message!!.contains("id 无效"))
        }
        val duplicate = catalog("photo-enhance" to "0.4.4", "photo-enhance" to "0.4.5")
        try {
            CloudCatalog.parse(duplicate, profile)
            throw AssertionError("duplicate id accepted")
        } catch (expected: IllegalArgumentException) {
            assertTrue(expected.message!!.contains("重复"))
        }
    }

    @Test
    fun `empty online set leaves local untouched`() {
        val selection = CloudCatalog.resolve(
            local = emptyMap(),
            installed = emptyMap(),
            catalog = CloudCatalog.parse(catalog(), profile),
        )
        assertTrue(selection.isEmpty())
    }
}
