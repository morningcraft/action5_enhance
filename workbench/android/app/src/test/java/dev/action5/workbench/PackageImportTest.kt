package dev.action5.workbench

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test
import java.io.File
import java.nio.charset.StandardCharsets

/**
 * CP5B import tests: Ed25519 verification, bounded USTAR manifest parsing and
 * the app-private import store, all without Android or a camera.
 */
class PackageImportTest {

    private val profile = TargetProfile(
        id = "ac204-b4deabe-5.15.123-ab602",
        model = "qcs8550_ac204",
        kernel = "5.15.123-ab602",
        architecture = "aarch64",
    )

    private fun importer(keyPair: java.security.KeyPair) =
        ArchiveImporter(TestArchives.publicKeyPem(keyPair), profile)

    @Test
    fun `valid signed optional archive imports and reports manifest`() {
        val keyPair = TestArchives.ed25519KeyPair()
        val (archive, signature) = TestArchives.signedOptional(keyPair)
        val manifest = importer(keyPair).import(archive, signature)

        assertEquals("photo-enhance", manifest.id)
        assertEquals("0.4.1", manifest.version)
        assertEquals(profile.id, manifest.profile)
        assertEquals(Digests.sha256Hex(archive), manifest.sha256)
        assertEquals(">=0.4.1,<0.5.0", manifest.requires["foundation"])
    }

    @Test
    fun `signature from another key is rejected`() {
        val signing = TestArchives.ed25519KeyPair()
        val other = TestArchives.ed25519KeyPair()
        val (archive, _) = TestArchives.signedOptional(signing)
        val wrongSignature = TestArchives.signatureBase64(other, archive)
        try {
            importer(signing).import(archive, wrongSignature)
            fail("预期验签失败")
        } catch (error: PackageImportException) {
            assertTrue(error.message.orEmpty().contains("验签失败"))
        }
    }

    @Test
    fun `tampered archive bytes are rejected`() {
        val keyPair = TestArchives.ed25519KeyPair()
        val (archive, signature) = TestArchives.signedOptional(keyPair)
        val tampered = archive.copyOf()
        tampered[tampered.size - 3] = (tampered[tampered.size - 3].toInt() xor 0x5A).toByte()
        try {
            importer(keyPair).import(tampered, signature)
            fail("预期验签失败")
        } catch (error: PackageImportException) {
            assertTrue(error.message.orEmpty().contains("验签失败"))
        }
    }

    @Test
    fun `signature header length and alphabet are enforced`() {
        for (bad in listOf("", "not-base64", "AAAA")) {
            try {
                ArchiveImporter.decodeSignature(bad)
                fail("签名格式 $bad 应被拒绝")
            } catch (_: PackageImportException) {
            }
        }
    }

    @Test
    fun `non optional package id is rejected`() {
        val keyPair = TestArchives.ed25519KeyPair()
        val archive = TestArchives.tarGz(
            listOf(Triple("manifest.json", 0x1A4, TestArchives.manifest(id = "foundation"))),
        )
        val signature = TestArchives.signatureBase64(keyPair, archive)
        try {
            importer(keyPair).import(archive, signature)
            fail("foundation 不应通过 /api/import")
        } catch (error: PackageImportException) {
            assertTrue(error.message.orEmpty().contains("可选能力包"))
        }
    }

    @Test
    fun `profile mismatch is rejected`() {
        val keyPair = TestArchives.ed25519KeyPair()
        val signatureKey = keyPair
        val archive = TestArchives.tarGz(
            listOf(
                Triple(
                    "manifest.json",
                    0x1A4,
                    TestArchives.manifest(profile = "ac204-otheros-1.0"),
                ),
            ),
        )
        val signature = TestArchives.signatureBase64(signatureKey, archive)
        try {
            importer(keyPair).import(archive, signature)
            fail("profile 不一致应被拒绝")
        } catch (error: PackageImportException) {
            assertTrue(error.message.orEmpty().contains("profile"))
        }
    }

    @Test
    fun `unsafe or unexpected archive members are rejected`() {
        val keyPair = TestArchives.ed25519KeyPair()
        val cases = listOf(
            Triple("etc/passwd", 0x1A4, "x".toByteArray()),
            Triple("data/local/a5-2x/../escape", 0x1A4, "x".toByteArray()),
            Triple("data/local/a5-2x/file", 0x180, "x".toByteArray()),
        )
        for (bad in cases) {
            val archive = TestArchives.tarGz(
                listOf(Triple("manifest.json", 0x1A4, TestArchives.manifest())) + bad,
            )
            val signature = TestArchives.signatureBase64(keyPair, archive)
            try {
                importer(keyPair).import(archive, signature)
                fail("成员 ${bad.first} 应被拒绝")
            } catch (_: PackageImportException) {
            }
        }
    }

    @Test
    fun `non gzip bytes are rejected`() {
        try {
            TarGzReader.read("not a gzip".toByteArray())
            fail("非 gzip 应被拒绝")
        } catch (_: Exception) {
        }
    }

    @Test
    fun `imports store round trips archive signature and index`() {
        val keyPair = TestArchives.ed25519KeyPair()
        val (archive, signatureBase64) = TestArchives.signedOptional(keyPair)
        val manifest = importer(keyPair).import(archive, signatureBase64)
        val directory = java.nio.file.Files.createTempDirectory("a5-imports").toFile()
        try {
            val store = ImportsStore(directory)
            store.save(manifest, archive, TestArchives.sign(keyPair, archive))
            val loaded = store.load()
            assertEquals(setOf("photo-enhance"), loaded.keys)
            val entry = loaded.getValue("photo-enhance")
            assertEquals(manifest.sha256, entry.manifest.sha256)
            assertTrue(archive.contentEquals(entry.archive))
            assertEquals(64, entry.signature.size)
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun `real catalog assets parse when build sh ran`() {
        val assets = File("src/main/assets")
        val buildJson = File(assets, "a5-packages/build.json")
        if (!buildJson.isFile) return
        val catalog = PackageCatalog(
            assets = { path -> File(assets, path).readBytes() },
            profile = profile,
        )
        val defaults = catalog.defaults()
        assertEquals(setOf("foundation", "a5CLI"), defaults.keys)
        assertEquals("0.4.2", defaults.getValue("foundation").version)
        assertEquals("0.4.0", defaults.getValue("a5CLI").version)
        val optional = catalog.bundledOptional()
        assertTrue("应包含随包 devtools-ui: ${optional.keys}", "devtools-ui" in optional)
        assertTrue("应包含随包 photo-enhance", "photo-enhance" in optional)
        assertEquals("0.4.0", optional.getValue("devtools-ui").version)
        assertNotNull(optional.getValue("photo-enhance").signature)
    }

    @Test
    fun `real optional package verifies with the shipped release key`() {
        val releasePem = File("src/main/assets/a5-host/release-public.pem")
        val optionalDirectory = File("src/main/assets/a5-packages/optional")
        if (!releasePem.isFile || !optionalDirectory.isDirectory) return
        val archive = optionalDirectory.listFiles()
            ?.firstOrNull { it.name.startsWith("a5-devtools-ui-") && it.name.endsWith(".tar.gz") }
            ?: return
        val signature = File(optionalDirectory, archive.name + ".sig").readBytes()
        val verifier = ArchiveImporter(releasePem.readBytes(), profile)
        val manifest = verifier.helperReadManifest(archive.readBytes(), signature)
        assertEquals("devtools-ui", manifest.id)
        assertEquals("0.4.0", manifest.version)
        assertTrue(manifest.profile.isNotEmpty())
    }

    @Test
    fun `real photo package verifies with the capability key`() {
        val legacyPem = File("src/main/assets/a5-host/release-public.pem")
        val capabilityPem = File("src/main/assets/a5-host/capability-release-public.pem")
        val optionalDirectory = File("src/main/assets/a5-packages/optional")
        if (!legacyPem.isFile || !capabilityPem.isFile || !optionalDirectory.isDirectory) return
        val archive = optionalDirectory.listFiles()
            ?.firstOrNull { it.name.startsWith("a5-photo-enhance-") && it.name.endsWith(".tar.gz") }
            ?: return
        val signature = File(optionalDirectory, archive.name + ".sig").readBytes()
        val verifier = ArchiveImporter(legacyPem.readBytes(), profile, capabilityPem.readBytes())
        val manifest = verifier.helperReadManifest(archive.readBytes(), signature)
        assertEquals("photo-enhance", manifest.id)
        assertEquals("0.4.4", manifest.version)
    }

    private fun ArchiveImporter.helperReadManifest(
        archive: ByteArray,
        signature: ByteArray,
    ): ImportedManifest {
        // The stored signature files are raw 64-byte signatures; route them
        // through the same verification path as an imported base64 header.
        val base64 = java.util.Base64.getEncoder().encodeToString(signature)
        return import(archive, base64)
    }

    @Test
    fun `tar reader enforces member size limits`() {
        val huge = TestArchives.tarGz(
            listOf(
                Triple("manifest.json", 0x1A4, TestArchives.manifest()),
                Triple("data/local/a5-2x/big.bin", 0x1A4, ByteArray(TarGzReader.MAX_MEMBER + 1)),
            ),
        )
        try {
            TarGzReader.read(huge)
            fail("超限成员应被拒绝")
        } catch (error: PackageImportException) {
            assertTrue(error.message.orEmpty().contains("大小异常"))
        }
    }

    @Test
    fun `state script is a read only device_host equivalent`() {
        val script = RemoteProtocol.STATE_SCRIPT
        for (expected in listOf(
            "geteuid()!=0",
            "active-packages.json",
            "data_recovery_temp_bytes",
            "engineeringEnabled",
            "data_free_inodes",
            "os.uname().release",
        )) {
            assertTrue("state 脚本缺少 $expected", script.contains(expected))
        }
        assertTrue(script.toByteArray(StandardCharsets.UTF_8).size > 512)
    }
}
