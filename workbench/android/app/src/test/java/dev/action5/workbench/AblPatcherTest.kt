package dev.action5.workbench

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Test
import java.io.File
import java.security.MessageDigest

/**
 * Offline tests for [AblPatcher] - the CP4 ABL self-derivation pipeline.
 *
 * The proprietary stock ABL is **not** committed to git.  `build.sh` copies the
 * verified 1 MiB `abl_a` read-back to `app/build/test-fixtures/abl-stock.bin`;
 * when that fixture is absent these tests are skipped (JUnit assumption) instead
 * of failing, so a clean clone still builds and tests.
 *
 * The reference candidate (`self-built-abl-2026-11-30.img`, SHA-256 `b5c0ce...`)
 * was produced by the Python/liblzma pipeline.  This Android build uses XZ for
 * Java instead, so the derived LZMA stream - and therefore the derived image
 * digest and PH2 SHA-384 value - differ from the reference.  The tests pin the
 * deterministic XZ-for-Java result (`0c1f0f68...`) and independently verify the
 * structural invariants; `reference python candidate is structurally
 * equivalent` cross-checks the reference when its local file is present.
 */
class AblPatcherTest {

    private companion object {
        const val EXPECTED_DERIVED_SHA256 =
            "0c1f0f68d49755fc75315bf319af424dfa1875c7de4cd1a367e43d3154b11125"
        const val EXPECTED_JAVA_LZMA_SIZE = 157474
        const val EXPECTED_JAVA_SHA384_PH1 =
            "6ec4bd3a4db47f59d89b553fea61bccd2579f217c9852bc04595278d40cac3637f1de01a82742e03cce8cc4b215337fe"
        const val EXPECTED_FFS_HEADER_CHECKSUM = 7
        const val EXPECTED_FV_CHECKSUM = 54077

        val REFERENCE_CANDIDATE: File = File(
            System.getenv("A5_REFERENCE_ABL")
                ?: System.getProperty("user.home") + "/Library/Application Support/Action5 Workbench/Images/" +
                "self-built-abl-2026-11-30.img",
        )

        fun fixture(): File? {
            val userDir = File(System.getProperty("user.dir") ?: ".").canonicalFile
            val candidates = listOf(
                File(userDir, "build/test-fixtures/abl-stock.bin"),
                File(userDir.parentFile ?: userDir, "build/test-fixtures/abl-stock.bin"),
                File(userDir, "../build/test-fixtures/abl-stock.bin"),
            )
            return candidates.firstOrNull { file -> file.isFile }
        }

        fun requireFixture(): ByteArray {
            val file = fixture()
            assumeTrue(
                "缺少 stock ABL fixture（build.sh 会从本机 stock abl_a 复制到 " +
                    "app/build/test-fixtures/abl-stock.bin）；跳过 AblPatcher 测试",
                file != null,
            )
            return file!!.readBytes()
        }

        /** Derive once per test JVM; the LZMA encoder needs ~190 MiB. */
        val derived: AblPatcher.Derivation by lazy {
            AblPatcher.derive(requireFixture(), "abl_a")
        }
    }

    // ---------------------------------------------------------------- fixture

    @Test
    fun `stock fixture is the pinned baseline`() {
        val stock = requireFixture()
        assertEquals(AblPatcher.PARTITION_SIZE, stock.size)
        assertEquals(AblPatcher.STOCK_SHA256, sha256Hex(stock))
        assertTrue(AblPatcher.isStockAbl(stock))
        assertFalse(AblPatcher.isStockAbl(ByteArray(AblPatcher.PARTITION_SIZE)))
    }

    // ------------------------------------------------------------------- LZMA

    @Test
    fun `stock LZMA stream decompresses and recompresses in memory`() {
        val stock = requireFixture()
        val stream = AblPatcher.extractLzmaStream(stock)
        val header = AblPatcher.lzmaHeaderInfo(stream)
        assertEquals(0x5D, header.propsByte)
        assertEquals(3, header.lc)
        assertEquals(0, header.lp)
        assertEquals(2, header.pb)
        assertEquals(16L * 1024 * 1024, header.dictSize)
        assertEquals(AblPatcher.PAYLOAD_SIZE.toLong(), header.uncompressedSize)
        assertEquals(157378, stream.size)

        val payload = AblPatcher.decompressPayload(stream)
        assertEquals(AblPatcher.PAYLOAD_SIZE, payload.size)
        assertEquals(AblPatcher.PAYLOAD_ORIGINAL_SHA256, sha256Hex(payload))

        val compressed = AblPatcher.compressPayload(payload)
        assertEquals(0x5D, compressed[0].toInt() and 0xFF)
        assertEquals(16L * 1024 * 1024, AblPatcher.readU32(compressed, 1))
        assertEquals(payload.size.toLong(), AblPatcher.readU64(compressed, 5))
        assertArrayEquals(payload, AblPatcher.decompressPayload(compressed))
    }

    // ---------------------------------------------------------------- patches

    @Test
    fun `two instruction patches produce the pinned payload digest`() {
        val stock = requireFixture()
        val original = AblPatcher.extractPayload(stock)
        val patched = AblPatcher.applyPatches(original)

        assertEquals(AblPatcher.PAYLOAD_PATCHED_SHA256, sha256Hex(patched))
        // Only the two 4-byte instructions changed.
        val changed = original.indices.filter { index -> original[index] != patched[index] }
        // 7 of the 8 touched bytes differ: patch #1 keeps 0x36, patch #2 differs fully.
        assertEquals(7, changed.size)
        assertEquals(0x4A69D, changed.first())
        assertEquals(0x4A6AF, changed.last())
        assertArrayEquals(
            AblPatcher.hexToBytes("36008052"),
            patched.copyOfRange(0x4A69C, 0x4A6A0),
        )
        assertArrayEquals(
            AblPatcher.hexToBytes("1f2003d5"),
            patched.copyOfRange(0x4A6AC, 0x4A6B0),
        )
    }

    // ---------------------------------------------------------------- derive

    @Test
    fun `derive produces the verified one megabyte engineering image`() {
        val stock = requireFixture()
        val result = derived

        assertEquals(AblPatcher.PARTITION_SIZE, result.bytes.size)
        assertEquals(AblPatcher.STOCK_SHA256, result.sourceSha256)
        assertEquals("abl_a", result.sourceSlot)
        assertEquals(AblPatcher.PAYLOAD_PATCHED_SHA256, result.payloadSha256)
        assertEquals(sha256Hex(result.bytes), result.derivedSha256)
        assertNotNull(result.verification)
        assertTrue("派生镜像结构自检必须全部通过", result.verification!!.ok)

        // Deterministic XZ-for-Java rebuild (pinned encoder options + jar).
        assertEquals(EXPECTED_DERIVED_SHA256, result.derivedSha256)
        assertEquals(EXPECTED_JAVA_LZMA_SIZE, result.lzmaStreamSize)
        assertEquals(EXPECTED_FV_CHECKSUM, result.fvChecksum)
        assertEquals(EXPECTED_FFS_HEADER_CHECKSUM, result.ffsHeaderChecksum)
        assertEquals(listOf(0x150), result.ph2HashEntryOffsets)

        // The LZMA encoder differs from liblzma, so this is expected to differ
        // from the Python-built reference candidate.
        assertNotEquals(AblPatcher.REFERENCE_DERIVED_SHA256, result.derivedSha256)
        assertFalse(result.matchesReferenceImage)
        assertEquals(AblPatcher.STOCK_SHA256, sha256Hex(stock))
    }

    @Test
    fun `PH2 hash equals SHA-384 of the rebuilt PH1 and other PH2 bytes are preserved`() {
        val stock = requireFixture()
        val result = derived
        val derivedBytes = result.bytes

        val rebuiltFv = derivedBytes.copyOfRange(
            AblPatcher.ELF_PH1_OFFSET,
            AblPatcher.ELF_PH1_OFFSET + AblPatcher.ELF_PH1_SIZE,
        )
        val sha384 = MessageDigest.getInstance("SHA-384").digest(rebuiltFv)
        assertEquals(hex(sha384), result.sha384Ph1)
        assertEquals(EXPECTED_JAVA_SHA384_PH1, result.sha384Ph1)
        assertNotEquals(AblPatcher.REFERENCE_SHA384_PH1, result.sha384Ph1)

        // PH2 is byte-identical to the stock segment except the 48-byte
        // SHA-384(PH1) entry at 0x150; signature/certificates are unchanged.
        val stockPh2 = stock.copyOfRange(
            AblPatcher.ELF_PH2_OFFSET,
            AblPatcher.ELF_PH2_OFFSET + AblPatcher.ELF_PH2_SIZE,
        )
        val derivedPh2 = derivedBytes.copyOfRange(
            AblPatcher.ELF_PH2_OFFSET,
            AblPatcher.ELF_PH2_OFFSET + AblPatcher.ELF_PH2_SIZE,
        )
        val differing = stockPh2.indices.filter { index -> stockPh2[index] != derivedPh2[index] }
        assertEquals((0x150 until 0x150 + 48).toList(), differing)
        assertTrue(result.verification!!.ph2OtherBytesPreserved)
        assertTrue(result.verification!!.ph2HashMatchesPh1)
    }

    @Test
    fun `derived image keeps the ELF extent, free space and zero tail`() {
        val stock = requireFixture()
        val result = derived
        val derivedBytes = result.bytes

        // ELF header + program headers are untouched.
        assertArrayEquals(
            stock.copyOfRange(0, AblPatcher.ELF_PH1_OFFSET),
            derivedBytes.copyOfRange(0, AblPatcher.ELF_PH1_OFFSET),
        )
        assertEquals(AblPatcher.ELF_EXTENT, 212792)
        assertEquals(
            0,
            derivedBytes.copyOfRange(
                AblPatcher.ELF_EXTENT,
                AblPatcher.PARTITION_SIZE,
            ).count { byte -> byte.toInt() != 0 },
        )

        // FV free space stays 0xFF erased flash after the (bigger) FFS file.
        val fv = derivedBytes.copyOfRange(
            AblPatcher.ELF_PH1_OFFSET,
            AblPatcher.ELF_PH1_OFFSET + AblPatcher.ELF_PH1_SIZE,
        )
        val ffsSize = AblPatcher.readU24(fv, AblPatcher.FFS_OFFSET_IN_FV + 20)
        val freeStart = (AblPatcher.FFS_OFFSET_IN_FV + ffsSize + 7) and 7.inv()
        assertTrue(freeStart < AblPatcher.ELF_PH1_SIZE)
        assertEquals(
            0,
            fv.copyOfRange(freeStart, AblPatcher.ELF_PH1_SIZE).count { byte ->
                byte.toInt() and 0xFF != 0xFF
            },
        )
    }

    @Test
    fun `derived image re-parses with valid FV and FFS checksums and payload roundtrip`() {
        val stock = requireFixture()
        val result = derived
        val stockPh2 = stock.copyOfRange(
            AblPatcher.ELF_PH2_OFFSET,
            AblPatcher.ELF_PH2_OFFSET + AblPatcher.ELF_PH2_SIZE,
        )

        val verification = AblPatcher.verifyDerived(result.bytes, stockPh2)
        assertEquals(AblPatcher.PARTITION_SIZE, verification.size)
        assertEquals(AblPatcher.PAYLOAD_SIZE, verification.payloadSize)
        assertEquals(AblPatcher.PAYLOAD_PATCHED_SHA256, verification.payloadSha256)
        assertTrue(verification.fvChecksumValid)
        assertTrue(verification.ffsHeaderChecksumValid)
        assertTrue(verification.lzmaHeaderValid)
        assertTrue(verification.payloadRoundtripOk)
        assertTrue(verification.patchedInstructionBytesPresent)
        assertEquals(listOf(0x150), verification.ph2HashEntryOffsets)
        assertTrue(verification.ph2HashMatchesPh1)
        assertTrue(verification.ph2OtherBytesPreserved)
        assertTrue(verification.tailZeroPadded)
        assertTrue(verification.ok)
        assertFalse(verification.referenceImageMatched)

        // Re-parsing must decompress back to exactly the patched payload.
        val payload = AblPatcher.extractPayload(result.bytes)
        assertEquals(AblPatcher.PAYLOAD_PATCHED_SHA256, sha256Hex(payload))
        assertArrayEquals(AblPatcher.hexToBytes("36008052"), payload.copyOfRange(0x4A69C, 0x4A6A0))
        assertArrayEquals(AblPatcher.hexToBytes("1f2003d5"), payload.copyOfRange(0x4A6AC, 0x4A6B0))
    }

    @Test
    fun `derivation is deterministic`() {
        val stock = requireFixture()
        val first = derived
        val second = AblPatcher.derive(stock, "abl_a")
        assertArrayEquals(first.bytes, second.bytes)
        assertEquals(first.derivedSha256, second.derivedSha256)
        assertEquals(first.sha384Ph1, second.sha384Ph1)
        assertEquals(first.lzmaStreamSize, second.lzmaStreamSize)
    }

    // ---------------------------------------------------------- fail-closed

    @Test
    fun `corrupted or foreign stock ABL fails closed with abl_stock_mismatch`() {
        val stock = requireFixture()

        val corrupted = stock.copyOf()
        corrupted[5000] = (corrupted[5000].toInt() xor 0x01).toByte()
        val corruptedError = assertThrows(EdlException::class.java) {
            AblPatcher.derive(corrupted)
        }
        assertEquals(EdlException.CODE_STOCK_MISMATCH, corruptedError.code)
        assertTrue(corruptedError.message!!.contains("SHA-256"))

        val short = stock.copyOf(AblPatcher.PARTITION_SIZE - 1)
        val shortError = assertThrows(EdlException::class.java) {
            AblPatcher.derive(short)
        }
        assertEquals(EdlException.CODE_STOCK_MISMATCH, shortError.code)
        assertTrue(shortError.message!!.contains("大小"))

        val foreign = ByteArray(AblPatcher.PARTITION_SIZE)
        val foreignError = assertThrows(EdlException::class.java) {
            AblPatcher.derive(foreign)
        }
        assertEquals(EdlException.CODE_STOCK_MISMATCH, foreignError.code)
        assertTrue(foreignError.message!!.contains("不做跨固件猜测"))
    }

    @Test
    fun `deriveFromBootSlots picks the stock slot and rejects two non-stock slots`() {
        val stock = requireFixture()
        val random = fakePartitionBytes(AblPatcher.PARTITION_SIZE, seed = 41)

        val fromB = AblPatcher.deriveFromBootSlots(
            linkedMapOf("abl_a" to random, "abl_b" to stock),
        )
        assertEquals("abl_b", fromB.sourceSlot)
        assertEquals(AblPatcher.STOCK_SHA256, fromB.sourceSha256)

        val fromA = AblPatcher.deriveFromBootSlots(
            linkedMapOf("abl_a" to stock, "abl_b" to stock),
        )
        assertEquals("abl_a", fromA.sourceSlot)

        val error = assertThrows(EdlException::class.java) {
            AblPatcher.deriveFromBootSlots(
                linkedMapOf("abl_a" to random, "abl_b" to fakePartitionBytes(AblPatcher.PARTITION_SIZE, 42)),
            )
        }
        assertEquals(EdlException.CODE_STOCK_MISMATCH, error.code)
        assertTrue(error.message!!.contains("不是已知 stock 基线"))

        val missing = assertThrows(EdlException::class.java) {
            AblPatcher.deriveFromBootSlots(linkedMapOf("devinfo" to ByteArray(4096)))
        }
        assertEquals(EdlException.CODE_STOCK_MISMATCH, missing.code)
    }

    // ------------------------------------------------- reference cross-check

    @Test
    fun `reference python candidate is structurally equivalent`() {
        val stock = requireFixture()
        assumeTrue(
            "缺少 Python/liblzma 参考候选（${REFERENCE_CANDIDATE.absolutePath}）；跳过交叉校验",
            REFERENCE_CANDIDATE.isFile,
        )
        val reference = REFERENCE_CANDIDATE.readBytes()
        assertEquals(AblPatcher.PARTITION_SIZE, reference.size)
        assertEquals(AblPatcher.REFERENCE_DERIVED_SHA256, sha256Hex(reference))

        val referenceVerification = AblPatcher.verifyDerived(
            reference,
            stock.copyOfRange(
                AblPatcher.ELF_PH2_OFFSET,
                AblPatcher.ELF_PH2_OFFSET + AblPatcher.ELF_PH2_SIZE,
            ),
        )
        assertTrue("Python 参考候选结构自检", referenceVerification.ok)
        assertTrue(referenceVerification.referenceImageMatched)
        assertTrue(referenceVerification.referenceSha384Ph1Matched)
        assertEquals(AblPatcher.PAYLOAD_PATCHED_SHA256, referenceVerification.payloadSha256)
        assertEquals(listOf(0x150), referenceVerification.ph2HashEntryOffsets)

        // Both encoders produce the same payload / PE / FV layout semantics.
        val derivedLayout = AblPatcher.verifyDerived(derived.bytes)
        assertEquals(derivedLayout.payloadSha256, referenceVerification.payloadSha256)
        assertEquals(derivedLayout.fvChecksumValid, referenceVerification.fvChecksumValid)
        assertEquals(
            derivedLayout.ffsHeaderChecksumValid,
            referenceVerification.ffsHeaderChecksumValid,
        )
        assertEquals(derivedLayout.ph2HashEntryOffsets, referenceVerification.ph2HashEntryOffsets)
        assertEquals(derivedLayout.size, referenceVerification.size)
        // ... but the compressed stream (and therefore PH1/PH2 hash) differs.
        assertNotEquals(derivedLayout.sha384Ph1, referenceVerification.sha384Ph1)
    }

    // ----------------------------------------------------------------- helpers

    private fun hex(bytes: ByteArray): String =
        bytes.joinToString("") { byte -> "%02x".format(byte.toInt() and 0xFF) }
}
