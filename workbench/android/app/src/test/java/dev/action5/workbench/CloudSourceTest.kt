package dev.action5.workbench

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File
import java.nio.file.Files
import java.security.KeyPairGenerator
import java.security.Signature
import java.util.Base64

class CloudSourceTest {
    private val profile = TargetProfile(
        id = "ac204-b4deabe-5.15.123-ab602",
        model = "qcs8550_ac204",
        kernel = "5.15.123-ab602",
        architecture = "aarch64",
    )
    private val pair = KeyPairGenerator.getInstance("Ed25519").generateKeyPair()
    private val publicPem = pair.public.encoded.let { der ->
        ("-----BEGIN PUBLIC KEY-----\n" + Base64.getMimeEncoder(64, byteArrayOf('\n'.code.toByte()))
            .encodeToString(der) + "\n-----END PUBLIC KEY-----\n").toByteArray()
    }
    private val packageBytes = "package-bytes".toByteArray()
    private val packageUrl = "https://github.com/a/releases/download/v/photo.tar.gz"
    private val catalogUrl = "https://github.com/a/releases/latest/download/catalog.json"

    private fun sign(bytes: ByteArray): ByteArray =
        Signature.getInstance("Ed25519").run {
            initSign(pair.private)
            update(bytes)
            sign()
        }

    private fun catalog(expires: String = "2027-01-04T00:00:00Z"): Pair<ByteArray, ByteArray> {
        val json = """{"schema":1,"profile":"${profile.id}","generated_at":"2026-12-05T00:00:00Z","expires_at":"$expires","packages":[{"id":"photo-enhance","version":"0.4.5","requires":{"foundation":">=0.4.1,<0.6.0"},"urls":["$packageUrl"],"sha256":"${Digests.sha256Hex(packageBytes)}","signature":"${Base64.getEncoder().encodeToString(sign(packageBytes))}","size":${packageBytes.size}}]}"""
        val bytes = json.toByteArray()
        return bytes to sign(bytes)
    }

    private fun source(cache: File, packages: PackageApi, transport: CloudTransport): CloudSource =
        CloudSource(profile, publicPem, cache, packages, transport, catalogUrls = listOf(catalogUrl))

    private fun fakeTransport(): CloudTransport {
        val catalogPair = catalog()
        val responses = mapOf(
            catalogUrl to CloudHttpResponse(200, catalogPair.first, null),
            "$catalogUrl.sig" to CloudHttpResponse(200, catalogPair.second, null),
            packageUrl to CloudHttpResponse(200, packageBytes, null),
        )
        return CloudTransport { url -> responses[url] ?: CloudHttpResponse(404, ByteArray(0), null) }
    }

    private class FakePackages : PackageApi {
        var imported: ByteArray? = null
        var state: JsonValue = jsonObject(
            "available" to mapOf("photo-enhance" to mapOf("version" to "0.4.4")),
            "installed" to emptyMap<String, String>(),
        )
        override fun statePayload(): JsonValue = state
        override fun plan(action: String, packages: List<String>): PackagePlan = error("unused")
        override fun apply(action: String, packages: List<String>, token: String): JsonValue = error("unused")
        override fun importArchive(archive: ByteArray, signatureBase64: String): JsonValue {
            imported = archive
            return jsonObject("id" to "photo-enhance", "version" to "0.4.5")
        }
        override fun importBundled(id: String): JsonValue = error("unused")
        override fun engineering(enabled: Boolean): JsonValue = error("unused")
        override fun recover(): JsonValue = error("unused")
    }

    @Test
    fun `check resolves a newer package and imports it`() {
        val packages = FakePackages()
        val cache = Files.createTempDirectory("a5-cloud-android-").toFile()
        val source = source(cache, packages, fakeTransport())
        val checked = source.check() as JsonValue.Obj
        assertEquals(true, (checked.values["ok"] as JsonValue.Bool).value)
        val updates = (checked.values["updates"] as JsonValue.Arr).values
        assertEquals(1, updates.size)
        val imported = source.importPackage("photo-enhance") as JsonValue.Obj
        assertEquals(true, (imported.values["ok"] as JsonValue.Bool).value)
        assertTrue(packages.imported!!.contentEquals(packageBytes))
        cache.deleteRecursively()
    }

    @Test
    fun `tampered catalog signature is rejected`() {
        val good = catalog()
        val bad = good.second.copyOf()
        bad[0] = (bad[0].toInt() xor 1).toByte()
        val transport = CloudTransport { url ->
            when (url) {
                catalogUrl -> CloudHttpResponse(200, good.first, null)
                "$catalogUrl.sig" -> CloudHttpResponse(200, bad, null)
                else -> CloudHttpResponse(404, ByteArray(0), null)
            }
        }
        val cache = Files.createTempDirectory("a5-cloud-android-").toFile()
        val source = source(cache, FakePackages(), transport)
        val result = source.check() as JsonValue.Obj
        assertEquals(false, (result.values["ok"] as JsonValue.Bool).value)
        assertTrue((result.values["error"] as JsonValue.Str).value.contains("signature"))
        cache.deleteRecursively()
    }

    @Test
    fun `cache works without transport`() {
        val cache = Files.createTempDirectory("a5-cloud-android-").toFile()
        val first = source(cache, FakePackages(), fakeTransport())
        assertTrue((first.check() as JsonValue.Obj).values["ok"] == JsonValue.Bool(true))
        val offline = CloudTransport { CloudHttpResponse(503, ByteArray(0), null) }
        val cached = source(cache, FakePackages(), offline)
        val result = cached.status() as JsonValue.Obj
        assertEquals(true, (result.values["ok"] as JsonValue.Bool).value)
        assertEquals("cache", (result.values["source"] as JsonValue.Str).value)
        cache.deleteRecursively()
    }

    @Test
    fun `redirect to evil host is rejected`() {
        val catalogPair = catalog()
        val transport = CloudTransport { url ->
            when (url) {
                catalogUrl -> CloudHttpResponse(302, ByteArray(0), "https://evil.example/catalog.json")
                "$catalogUrl.sig" -> CloudHttpResponse(200, catalogPair.second, null)
                else -> CloudHttpResponse(404, ByteArray(0), null)
            }
        }
        val cache = Files.createTempDirectory("a5-cloud-android-").toFile()
        val result = source(cache, FakePackages(), transport).check() as JsonValue.Obj
        assertEquals(false, (result.values["ok"] as JsonValue.Bool).value)
        cache.deleteRecursively()
    }
}
