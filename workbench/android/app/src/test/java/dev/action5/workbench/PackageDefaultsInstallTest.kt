package dev.action5.workbench

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test

/**
 * Regression for the 0.5.0 Android install path: bundled defaults
 * (foundation/a5CLI) carry no Ed25519 signature by design, so the pre-apply
 * signature requirement must allow exactly those and reject everything else.
 */
class PackageDefaultsInstallTest {

    private val profile = "ac204-b4deabe-5.15.123-ab602"
    private val digest = "0".repeat(64)

    private fun entry(id: String, signature: ByteArray?, bundled: Boolean = true) =
        PackageCatalog.Entry(
            id = id,
            version = "0.4.2",
            requires = emptyMap(),
            profile = profile,
            sha256 = digest,
            archive = byteArrayOf(1, 2, 3),
            signature = signature,
            bundled = bundled,
        )

    private fun stored(signature: ByteArray) = StoredImport(
        manifest = ImportedManifest("photo-enhance", "0.4.4", emptyMap(), profile, digest),
        archive = byteArrayOf(1, 2, 3),
        signature = signature,
    )

    @Test
    fun `bundled default without signature is allowed`() {
        assertNull(PackageService.installSignature("foundation", entry("foundation", null), null))
        assertNull(PackageService.installSignature("a5CLI", entry("a5CLI", null), null))
    }

    @Test
    fun `bundled optional package without signature is rejected`() {
        try {
            PackageService.installSignature("photo-enhance", entry("photo-enhance", null), null)
            fail("缺少签名应被拒绝")
        } catch (error: PackageException) {
            assertTrue(error.message.orEmpty().contains("缺少签名"))
        }
    }

    @Test
    fun `non bundled entry without signature is rejected`() {
        try {
            PackageService.installSignature("foundation", entry("foundation", null, bundled = false), null)
            fail("非随包条目缺少签名应被拒绝")
        } catch (error: PackageException) {
            assertTrue(error.message.orEmpty().contains("缺少签名"))
        }
    }

    @Test
    fun `bundled entry signature wins over a stale stored import`() {
        val bundled = ByteArray(64) { 3 }
        val stale = ByteArray(64) { 7 }
        assertArrayEquals(
            bundled,
            PackageService.installSignature("photo-enhance", entry("photo-enhance", bundled), stored(stale)),
        )
    }

    @Test
    fun `bundled default ignores a stale stored import signature`() {
        // A manipulated/stale app-private import record must never be paired
        // with the bundled foundation archive (that would hard-fail forever).
        assertNull(
            PackageService.installSignature("foundation", entry("foundation", null), stored(ByteArray(64) { 7 })),
        )
    }

    @Test
    fun `signed bundled optional package returns its signature`() {
        val signature = ByteArray(64) { 3 }
        assertArrayEquals(
            signature,
            PackageService.installSignature("photo-enhance", entry("photo-enhance", signature), null),
        )
    }
}
