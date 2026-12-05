package dev.action5.workbench

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.Instant

class CloudCatalogTest {
    private val profile = "ac204-b4deabe-5.15.123-ab602"
    private val release = "https://github.com/morningcraft/action5_enhance/releases/download/v0.5.0"
    private val mirror = "https://download.morningcraft.cc/action_enhance/0.5.0"

    private fun catalog(
        vararg entries: Pair<String, String>,
        expiresAt: String = "2027-01-04T00:00:00Z",
    ): ByteArray {
        val packages = entries.joinToString(",") { (id, version) ->
            val name = "a5-$id-$version-$profile.tar.gz"
            """{"id":"$id","version":"$version","requires":{"foundation":">=0.4.1,<0.6.0"},"urls":["$release/$name","$mirror/$name"],"url":"$release/$name","sha256":"${"a".repeat(64)}","signature":"${"A".repeat(86)}==","size":1000,"notes":"test"}"""
        }
        return """{"schema":1,"profile":"$profile","generated_at":"2026-12-05T00:00:00Z","expires_at":"$expiresAt","packages":[$packages]}"""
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
        assertEquals(2, selection.packageInfo!!.urls.size)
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
    fun `a5CLI keeps exact mixed case id`() {
        val parsed = CloudCatalog.parse(catalog("a5CLI" to "0.4.1"), profile)
        assertEquals("a5CLI", parsed.packages[0].id)
        val selection = CloudCatalog.resolve(
            local = mapOf("a5CLI" to "0.4.0"),
            installed = emptyMap(),
            catalog = parsed,
        ).getValue("a5CLI")
        assertEquals(CloudCatalog.Source.CLOUD, selection.source)
    }

    @Test
    fun `catalog rejects wrong profile and relative url by default`() {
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
        val relative = catalog("photo-enhance" to "0.4.4")
            .toString(Charsets.UTF_8)
            .replace("$release/a5-photo-enhance", "packages/a5-photo-enhance")
            .toByteArray()
        try {
            CloudCatalog.parse(relative, profile)
            throw AssertionError("relative URL accepted")
        } catch (expected: IllegalArgumentException) {
            assertTrue(expected.message!!.contains("绝对 https"))
        }
        assertTrue(CloudCatalog.parse(relative, profile, allowRelative = true).packages.isNotEmpty())
    }

    @Test
    fun `catalog rejects unsafe urls`() {
        for (url in listOf(
            "http://github.com/a",
            "https://evil.example/a",
            "https://user:pass@github.com/a",
            "https://github.com:8443/a",
            "https://github.com/a/../b",
        )) {
            val bytes = """{"schema":1,"profile":"$profile","packages":[{"id":"photo-enhance","version":"0.4.4","requires":{},"urls":["$url"],"sha256":"${"a".repeat(64)}"}]}"""
                .toByteArray()
            try {
                CloudCatalog.parse(bytes, profile)
                throw AssertionError("unsafe URL accepted: $url")
            } catch (_: IllegalArgumentException) {
                // expected
            }
        }
    }

    @Test
    fun `expiry is parsed and checked`() {
        val parsed = CloudCatalog.parse(catalog("photo-enhance" to "0.4.4"), profile)
        assertTrue(!CloudCatalog.catalogIsExpired(parsed, Instant.parse("2026-12-05T00:00:00Z")))
        assertTrue(CloudCatalog.catalogIsExpired(parsed, Instant.parse("2027-01-05T00:00:00Z")))
        val expired = CloudCatalog.parse(
            catalog("photo-enhance" to "0.4.4", expiresAt = "2026-01-01T00:00:00Z"),
            profile,
        )
        assertTrue(CloudCatalog.catalogIsExpired(expired, Instant.parse("2026-12-05T00:00:00Z")))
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
