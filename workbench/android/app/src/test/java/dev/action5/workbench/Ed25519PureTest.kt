package dev.action5.workbench

import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

/**
 * Cross-checks the pure-Kotlin Ed25519 fallback against the JDK's own Ed25519
 * implementation and the real signed capability archive.
 *
 * Android's only platform Ed25519 `KeyFactory` is the AndroidKeyStore one, which
 * rejects imported X.509 keys; this verifier is what actually validates imports
 * on a phone, so it must be proven against independent signatures.
 */
class Ed25519PureTest {

    @Test
    fun `pure verifier accepts a JDK generated signature`() {
        val keyPair = TestArchives.ed25519KeyPair()
        val message = "Action 5 Workbench capability archive".toByteArray()
        val signature = TestArchives.sign(keyPair, message)
        val raw = keyPair.public.encoded.copyOfRange(12, 44)

        assertTrue(Ed25519Pure.verify(raw, message, signature))
    }

    @Test
    fun `pure verifier rejects tampered messages and signatures`() {
        val keyPair = TestArchives.ed25519KeyPair()
        val message = "archive bytes".toByteArray()
        val signature = TestArchives.sign(keyPair, message)
        val raw = keyPair.public.encoded.copyOfRange(12, 44)

        assertFalse(Ed25519Pure.verify(raw, "archive bytes!".toByteArray(), signature))
        val tampered = signature.copyOf().also { it[0] = (it[0].toInt() xor 1).toByte() }
        assertFalse(Ed25519Pure.verify(raw, message, tampered))
        assertFalse(Ed25519Pure.verify(ByteArray(32) { 1 }, message, signature))
        assertFalse(Ed25519Pure.verify(raw, message, ByteArray(63)))
    }

    @Test
    fun `raw public key extraction understands the shipped PEM`() {
        val pem = "-----BEGIN PUBLIC KEY-----\n" +
            "MCowBQYDK2VwAyEAVmBxs7uAfOwOukctkUYNhhg4PD55yASvt2NMoZRoWEU=\n" +
            "-----END PUBLIC KEY-----\n"
        val raw = Ed25519Pure.rawPublicKeyFromPem(pem.toByteArray())
        assertNotNull(raw)
        assertTrue(raw!!.contentEquals(hexToBytes(
            "566071b3bb807cec0eba472d91460d8618383c3e79c804afb7634ca194685845",
        )))
    }

    @Test
    fun `shipped release key verifies the real optional package signature`() {
        val releasePem = File("src/main/assets/a5-host/release-public.pem")
        val optional = File("src/main/assets/a5-packages/optional")
        if (!releasePem.isFile || !optional.isDirectory) return
        val archive = optional.listFiles()
            ?.firstOrNull { it.name.startsWith("a5-devtools-ui-") && it.name.endsWith(".a5pkg") }
            ?: return
        val signature = File(optional, archive.name + ".sig").readBytes()
        assertTrue(
            "随包 devtools-ui 的 Ed25519 签名应通过纯 Kotlin 验签",
            Ed25519Verification.verify(releasePem.readBytes(), archive.readBytes(), signature),
        )
    }

    @Test
    fun `pure verifier is fast enough for interactive import`() {
        val keyPair = TestArchives.ed25519KeyPair()
        val message = ByteArray(200_000) { it.toByte() }
        val signature = TestArchives.sign(keyPair, message)
        val raw = keyPair.public.encoded.copyOfRange(12, 44)
        val started = System.currentTimeMillis()
        assertTrue(Ed25519Pure.verify(raw, message, signature))
        val elapsed = System.currentTimeMillis() - started
        assertTrue("pure Ed25519 验签耗时 ${elapsed}ms 过长", elapsed < 3_000)
    }
}

private fun hexToBytes(hex: String): ByteArray = ByteArray(hex.length / 2) { index ->
    hex.substring(index * 2, index * 2 + 2).toInt(16).toByte()
}
