package dev.action5.workbench

import java.io.ByteArrayOutputStream
import java.security.KeyPair
import java.security.KeyPairGenerator
import java.security.Signature
import java.util.Base64
import java.util.zip.GZIPOutputStream

/**
 * Test-only builders for capability archives: a minimal USTAR writer plus
 * Ed25519 key generation/signing, mirroring `packages.build_archive` and the
 * release signing flow.
 */
internal object TestArchives {
    private const val BLOCK = 512

    fun manifest(
        id: String = "photo-enhance",
        version: String = "0.4.1",
        profile: String = "ac204-b4deabe-5.15.123-ab602",
        requires: String = "{\"foundation\":\">=0.4.1,<0.5.0\"}",
    ): ByteArray = (
        "{\"id\":\"$id\",\"version\":\"$version\",\"schema\":2,\"protocol\":2," +
            "\"profile\":\"$profile\",\"kind\":\"capability\",\"requires\":$requires," +
            "\"channel\":\"local-review\",\"files\":[]}"
        ).toByteArray(Charsets.UTF_8)

    /** Build a deterministic gzip USTAR archive from `(name, mode, data)` entries. */
    fun tarGz(entries: List<Triple<String, Int, ByteArray>>): ByteArray {
        val tar = ByteArrayOutputStream()
        for ((name, mode, data) in entries) {
            tar.write(header(name, mode, data.size))
            tar.write(data)
            val padding = (BLOCK - (data.size % BLOCK)) % BLOCK
            if (padding > 0) tar.write(ByteArray(padding))
        }
        tar.write(ByteArray(BLOCK * 2))
        val gzip = ByteArrayOutputStream()
        GZIPOutputStream(gzip).use { it.write(tar.toByteArray()) }
        return gzip.toByteArray()
    }

    private fun header(name: String, mode: Int, size: Int): ByteArray {
        val header = ByteArray(BLOCK)
        val nameBytes = name.toByteArray(Charsets.UTF_8)
        require(nameBytes.size < 100) { "test tar name too long" }
        System.arraycopy(nameBytes, 0, header, 0, nameBytes.size)
        writeOctal(header, 100, 8, mode.toLong())
        writeOctal(header, 108, 8, 0)
        writeOctal(header, 116, 8, 0)
        writeOctal(header, 124, 12, size.toLong())
        writeOctal(header, 136, 12, 0)
        for (index in 148 until 156) header[index] = ' '.code.toByte()
        header[156] = '0'.code.toByte()
        "ustar".toByteArray(Charsets.UTF_8).copyInto(header, 257)
        header[262] = 0
        "00".toByteArray(Charsets.UTF_8).copyInto(header, 263)
        var checksum = 0L
        for (byte in header) checksum += (byte.toInt() and 0xFF)
        writeOctal(header, 148, 7, checksum)
        header[154] = 0
        header[155] = ' '.code.toByte()
        return header
    }

    private fun writeOctal(target: ByteArray, offset: Int, length: Int, value: Long) {
        val text = value.toString(8).padStart(length - 1, '0') + "\u0000"
        val bytes = text.toByteArray(Charsets.US_ASCII)
        System.arraycopy(bytes, 0, target, offset, minOf(bytes.size, length))
    }

    fun ed25519KeyPair(): KeyPair {
        val generator = KeyPairGenerator.getInstance("Ed25519")
        return generator.generateKeyPair()
    }

    fun publicKeyPem(keyPair: KeyPair): ByteArray {
        val body = Base64.getEncoder().encodeToString(keyPair.public.encoded)
        val lines = body.chunked(64).joinToString("\n")
        return "-----BEGIN PUBLIC KEY-----\n$lines\n-----END PUBLIC KEY-----\n"
            .toByteArray(Charsets.US_ASCII)
    }

    fun sign(keyPair: KeyPair, message: ByteArray): ByteArray {
        val signer = Signature.getInstance("Ed25519")
        signer.initSign(keyPair.private)
        signer.update(message)
        return signer.sign()
    }

    fun signatureBase64(keyPair: KeyPair, message: ByteArray): String =
        Base64.getEncoder().encodeToString(sign(keyPair, message))

    /** A complete signed optional archive plus its base64 signature. */
    fun signedOptional(
        keyPair: KeyPair,
        id: String = "photo-enhance",
        version: String = "0.4.1",
        extraEntries: List<Triple<String, Int, ByteArray>> = listOf(
            Triple("data/local/a5-2x/photo_lut/compile_cube.py", 0x1A4, "print('ok')\n".toByteArray()),
        ),
    ): Pair<ByteArray, String> {
        val archive = tarGz(
            listOf(Triple("manifest.json", 0x1A4, manifest(id = id, version = version))) +
                extraEntries,
        )
        return archive to signatureBase64(keyPair, archive)
    }
}
