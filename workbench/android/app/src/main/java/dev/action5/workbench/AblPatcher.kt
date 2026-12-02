package dev.action5.workbench

import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.security.MessageDigest
import org.tukaani.xz.LZMA2Options
import org.tukaani.xz.LZMAInputStream
import org.tukaani.xz.LZMAOutputStream

/**
 * Derive the CP4 engineering ABL from the device's **own** read-back stock ABL
 * partition (instead of shipping a pre-built candidate ABL inside the APK).
 *
 * The implementation is a strict, host-side port of the verified Python
 * reference pipeline (`action5/work/2026-11-30_abl_reverse/tools/`):
 *
 *  1 MiB partition image
 *    [0x00000 .. 0x33F38)  ELF32 LE (EM_ARM, 3 program headers); tail 0x00
 *    ELF phdrs
 *      PH0  [0x00000 .. 0x00094)  ELF header + phdrs (covered by PH2 hash 0x120)
 *      PH1  [0x01000 .. 0x33000)  UEFI firmware volume (FV, 0x32000 bytes)
 *      PH2  [0x33000 .. 0x33F38)  Qualcomm hash/signature segment (0xF38 bytes)
 *    FV (0x32000 bytes)
 *      [0x000 .. 0x048)  FV header (`_FVH` @0x28, checksum @0x32)
 *      [0x048 .. 0x26740) one FFS file, type 0x0B, state 0xF8 (0xFF erased tail)
 *        FFS data = one GUIDed section (GUID ee4e5898-3914-4259-9d6e-dc7bd79403cf)
 *        payload = raw LZMA1 `.lzma` stream (props 0x5D, dict 16 MiB)
 *    decompressed payload (528584 bytes)
 *      opaque 8-byte prefix + inner FV (528576 bytes) + ARM64 PE32+ (0x81000)
 *
 *  The two minimal instruction patches (PE RVA -> payload offset) are:
 *
 *    RVA 0x4a5e4: `36 01 08 2a` -> `36 00 80 52`   (mov w22, #1)
 *    RVA 0x4a5f4: `a8 01 00 34` -> `1f 20 03 d5`   (NOP)
 *
 *  The rebuilt image must keep every structural invariant of the stock one:
 *  GUID section size, FFS header (24 B) size/checksum/state, FV (16-bit)
 *  header checksum, and the PH2 SHA-384(PH1) hash entry (offset 0x150 = 336,
 *  48 bytes).  The PH2 ECDSA P-384 signature is **not** re-signed (the private
 *  key is not available); the rest of PH2 is preserved verbatim.
 *
 * Safety:
 *
 *  * the input must be exactly 1,048,576 bytes with SHA-256
 *    [STOCK_SHA256]; any other image (another firmware build, a patched slot,
 *    a truncated read) fails closed with `abl_stock_mismatch` - there is no
 *    "best effort" cross-firmware guessing;
 *  * every structural field is re-derived from the bytes and cross-checked
 *    against the verified stock layout; the parser does not trust hardcoded
 *    offsets blindly (it validates them after deriving them);
 *  * the patched payload digest must be [PAYLOAD_PATCHED_SHA256], the
 *    recompressed stream is decompressed again and compared, and the rebuilt
 *    image is re-parsed and verified before it is returned;
 *  * all failures throw [EdlException] with a readable Chinese message; no
 *    device is touched here (this object is pure Kotlin/JVM).
 *
 * LZMA: [org.tukaani.xz] 1.10 (public domain) is bundled as `app/libs/xz-1.10.jar`.
 * The encoder options match the reference (dict 16 MiB, lc=3/lp=0/pb=2,
 * MODE_NORMAL, nice_len=32, MF_BT4, depth 0).  The resulting stream is a valid
 * LZMA1 `.lzma` stream but is *not* byte-identical to the vendor encoder; see
 * `release/ABL_SELF_DERIVE_2026-12-02.md`.
 */
/**
 * Source of the candidate ABL for one write session.  Production uses
 * [AblDeriver.DEFAULT] (derive from the device's own stock backup); JVM tests
 * inject a deterministic fake so the write/rollback orchestration can be
 * exercised without the proprietary stock ABL fixture.
 */
fun interface AblDeriver {
    fun derive(backupSlots: Map<String, ByteArray>): AblPatcher.Derivation

    companion object {
        val DEFAULT: AblDeriver = AblDeriver { slots ->
            try {
                AblPatcher.deriveFromBootSlots(slots)
            } catch (error: EdlException) {
                if (error.code != EdlException.CODE_STOCK_MISMATCH) throw error
                val backup = StockBackupFallback.take() ?: throw error
                AblPatcher.derive(backup.bytes, backup.slot)
            }
        }
    }
}

object AblPatcher {
    /** Partition size of one ABL slot (256 sectors * 4096). */
    const val PARTITION_SIZE = 0x100000

    /** Only this exact stock image may be used as the derivation source. */
    const val STOCK_SHA256 = "c7e1b5c33a4ef860e5f8085cba5340694c93f1a56b79b25a667a5a1a296cb469"

    /** Decompressed UEFI payload (stock and patched sizes are identical). */
    const val PAYLOAD_SIZE = 528584
    const val PAYLOAD_ORIGINAL_SHA256 =
        "19e7e3c2f9ff464a3896d0747cc188d5b82171c8e8e171e12adf289d558a1f70"
    const val PAYLOAD_PATCHED_SHA256 =
        "70d1263682c7c2c3bc0792132b1375c0e4c609fb058e4e867d3544044cb940ec"

    /** ARM64 PE32+ image inside the payload. */
    const val PE_SHA256 = "05e84783bbb0ed29b9dce68d5be8bf0a2505f447e1b611573c94e28362756068"
    const val PE_SIZE = 0x81000
    const val PE_OFFSET_IN_PAYLOAD = 0xB8

    /**
     * Reference candidate built with the Python/liblzma reference pipeline.
     * Not required for byte-equality (the LZMA encoders differ); recorded so
     * the derivation can report whether it reproduced the reference exactly.
     */
    const val REFERENCE_DERIVED_SHA256 =
        "b5c0cebac4b685184f04387e462776d74bdabcc37e5d4793cf1f3ff1f1280734"
    const val REFERENCE_SHA384_PH1 =
        "23ef3ddf7d92c8df093e1d8ddbb3760614a09eb31a7e6f41d4210ecce520ef29401939050cf993595ae9edf3b67522d0"

    // ---------------------------------------------------------------- layout

    internal const val ELF_PH1_OFFSET = 0x1000
    internal const val ELF_PH1_SIZE = 0x32000
    internal const val ELF_PH2_OFFSET = 0x33000
    internal const val ELF_PH2_SIZE = 0xF38
    internal const val ELF_EXTENT = ELF_PH2_OFFSET + ELF_PH2_SIZE // 212792

    internal const val FV_HEADER_LENGTH = 0x48
    internal const val FV_CHECKSUM_OFFSET = 0x32
    internal const val FFS_OFFSET_IN_FV = 0x48
    internal const val FFS_HEADER_SIZE = 24
    internal const val FFS_TYPE_FV_IMAGE = 0x0B
    internal const val FFS_TYPE_PAD = 0xF0
    internal const val FFS_FILE_CHECKSUM = 0xAA
    internal const val FFS_STATE = 0xF8
    internal const val GUIDED_SECTION_TYPE = 0x02
    internal const val GUIDED_SECTION_HEADER_SIZE = 24
    internal const val GUIDED_SECTION_DATA_OFFSET = 0x18
    internal const val GUIDED_SECTION_ATTRIBUTES = 0x0001
    internal const val LZMA_PROPS = 0x5D
    internal const val LZMA_DICT_SIZE = 1 shl 24
    internal const val LZMA_OFFSET = ELF_PH1_OFFSET + FFS_OFFSET_IN_FV +
        FFS_HEADER_SIZE + GUIDED_SECTION_HEADER_SIZE // 0x1078 = 4216

    internal const val INNER_PREFIX_SIZE = 8
    internal const val INNER_FV_LENGTH = 528576
    internal const val INNER_FV_HEADER_LENGTH = 0x48
    internal const val PE_SECTION_TYPE = 0x10

    /** On-disk bytes of GUID ee4e5898-3914-4259-9d6e-dc7bd79403cf. */
    internal val LZMA_SECTION_GUID = hexToBytes("98584eee143959429d6edc7bd79403cf")
    internal const val LZMA_SECTION_GUID_TEXT = "ee4e5898-3914-4259-9d6e-dc7bd79403cf"

    /** FV file-system GUID 8c8ce578-8a3d-4f1c-9935-896185c32dd3. */
    internal val FV_FS_GUID = hexToBytes("78e58c8c3d8a1c4f9935896185c32dd3")

    /** PH2 hash entry for SHA-384(PH1). */
    internal const val PH2_HASH_ENTRY_OFFSET = 0x150
    internal const val SHA384_SIZE = 48

    /** The two minimal instruction patches, in PE RVA space. */
    internal data class InstructionPatch(
        val rva: Long,
        val expectedPayloadOffset: Int,
        val oldBytes: ByteArray,
        val newBytes: ByteArray,
        val comment: String,
    )

    internal val PATCHES: List<InstructionPatch> = listOf(
        InstructionPatch(
            rva = 0x4a5e4L,
            expectedPayloadOffset = 0x4A69C, // 304796
            oldBytes = hexToBytes("3601082a"),
            newBytes = hexToBytes("36008052"),
            comment = "orr w22, w9, w8 -> mov w22, #1",
        ),
        InstructionPatch(
            rva = 0x4a5f4L,
            expectedPayloadOffset = 0x4A6AC, // 304812
            oldBytes = hexToBytes("a8010034"),
            newBytes = hexToBytes("1f2003d5"),
            comment = "cbz w8, #0x4a628 -> NOP",
        ),
    )

    // ------------------------------------------------------------- result API

    /** Structural self-check of one derived 1 MiB image. */
    data class DerivedVerification(
        val size: Int,
        val payloadSize: Int,
        val payloadSha256: String,
        val fvChecksumValid: Boolean,
        val ffsHeaderChecksumValid: Boolean,
        val lzmaHeaderValid: Boolean,
        val payloadRoundtripOk: Boolean,
        val patchedInstructionBytesPresent: Boolean,
        val sha384Ph1: String,
        val ph2HashEntryOffsets: List<Int>,
        val ph2HashMatchesPh1: Boolean,
        val ph2OtherBytesPreserved: Boolean,
        val tailZeroPadded: Boolean,
        val referenceImageMatched: Boolean,
        val referenceSha384Ph1Matched: Boolean,
    ) {
        /** True only when every structural invariant of the rebuild holds. */
        val ok: Boolean
            get() = size == PARTITION_SIZE &&
                payloadSize == PAYLOAD_SIZE &&
                payloadSha256 == PAYLOAD_PATCHED_SHA256 &&
                fvChecksumValid &&
                ffsHeaderChecksumValid &&
                lzmaHeaderValid &&
                payloadRoundtripOk &&
                patchedInstructionBytesPresent &&
                ph2HashEntryOffsets == listOf(PH2_HASH_ENTRY_OFFSET) &&
                ph2HashMatchesPh1 &&
                ph2OtherBytesPreserved &&
                tailZeroPadded
    }

    /**
     * One successfully derived candidate ABL.
     *
     * [bytes] is the 1 MiB image that is written to both boot slots; the
     * digests are recorded in the HTTP response and `receipt.json`.
     */
    data class Derivation(
        val bytes: ByteArray,
        val sourceSlot: String?,
        val sourceSha256: String,
        val payloadSha256: String,
        val derivedSha256: String = sha256Hex(bytes),
        val payloadOriginalSha256: String = PAYLOAD_ORIGINAL_SHA256,
        val lzmaStreamSize: Int = 0,
        val fvChecksum: Int = 0,
        val ffsHeaderChecksum: Int = 0,
        val sha384Ph1: String = "",
        val ph2HashEntryOffsets: List<Int> = emptyList(),
        val elapsedMs: Long = 0L,
        val verification: DerivedVerification? = null,
    ) {
        /** True when this derivation reproduced the Python/liblzma reference exactly. */
        val matchesReferenceImage: Boolean
            get() = derivedSha256 == REFERENCE_DERIVED_SHA256
    }

    // ----------------------------------------------------------- entry points

    /** True when [image] is exactly the pinned stock ABL partition read-back. */
    fun isStockAbl(image: ByteArray): Boolean =
        image.size == PARTITION_SIZE && sha256Hex(image) == STOCK_SHA256

    /**
     * Pick the stock slot from this device's own backups (`abl_a` first, then
     * `abl_b`) and derive the engineering ABL from it.
     *
     * Fails closed with `abl_stock_mismatch` when neither slot is the verified
     * stock image: no cross-firmware guesses, no writing an unverified image.
     */
    fun deriveFromBootSlots(backupSlots: Map<String, ByteArray>): Derivation {
        val present = listOf("abl_a", "abl_b").mapNotNull { name ->
            backupSlots[name]?.let { bytes -> name to bytes }
        }
        if (present.isEmpty()) {
            throw EdlException(
                "本机备份中没有 abl_a/abl_b，无法派生候选 ABL；已中止，未写任何分区。",
                EdlException.CODE_STOCK_MISMATCH,
            )
        }
        val slot = present.firstOrNull { (_, bytes) -> isStockAbl(bytes) }
        if (slot != null) return derive(slot.second, slot.first)
        val seen = present.joinToString("；") { (name, bytes) ->
            "$name ${bytes.size}B sha256=${sha256Hex(bytes)}"
        }
        throw EdlException(
            "本机 ABL 不是已知 stock 基线（$seen；预期 $STOCK_SHA256）。" +
                "为避免跨固件/跨版本猜测，拒绝派生候选 ABL；已中止，未写任何分区。",
            EdlException.CODE_STOCK_MISMATCH,
        )
    }

    /**
     * Derive the engineering ABL from one 1 MiB stock `abl_a`/`abl_b` image.
     *
     * @param stockImage exactly [PARTITION_SIZE] bytes with SHA-256 [STOCK_SHA256].
     * @param sourceSlot slot name for the receipt (`abl_a`/`abl_b`), optional.
     */
    fun derive(stockImage: ByteArray, sourceSlot: String? = null): Derivation {
        val started = System.currentTimeMillis()
        if (stockImage.size != PARTITION_SIZE) {
            throw EdlException(
                "stock ABL 大小异常: ${stockImage.size} 字节（预期 $PARTITION_SIZE）；" +
                    "拒绝派生候选 ABL。",
                EdlException.CODE_STOCK_MISMATCH,
            )
        }
        val actualSha = sha256Hex(stockImage)
        if (actualSha != STOCK_SHA256) {
            throw EdlException(
                "stock ABL SHA-256 与已知基线不一致: $actualSha（预期 $STOCK_SHA256）；" +
                    "不做跨固件猜测，拒绝派生候选 ABL。",
                EdlException.CODE_STOCK_MISMATCH,
            )
        }
        val layout = try {
            parseImage(stockImage).also { parsed -> validateStockLayout(parsed) }
        } catch (error: AblParseError) {
            throw EdlException(
                "stock ABL 结构校验失败: ${error.message}；拒绝派生候选 ABL。",
                EdlException.CODE_STOCK_MISMATCH,
            )
        } catch (error: AblException) {
            throw EdlException(
                "stock ABL 结构校验失败: ${error.message}；拒绝派生候选 ABL。",
                EdlException.CODE_STOCK_MISMATCH,
            )
        }
        val patchedPayload = applyPatches(layout.payload)
        val patchedSha = sha256Hex(patchedPayload)
        if (patchedSha != PAYLOAD_PATCHED_SHA256) {
            throw EdlException(
                "补丁后 payload SHA-256 异常: $patchedSha（预期 $PAYLOAD_PATCHED_SHA256）；" +
                    "已中止，未写任何分区。",
                EdlException.CODE_WRITE_FAILED,
            )
        }
        val stream = compressPayload(patchedPayload)
        val derived = try {
            rebuild(layout, stream)
        } catch (error: AblException) {
            throw EdlException(
                "派生 ABL 重建失败: ${error.message}；已中止，未写任何分区。",
                EdlException.CODE_WRITE_FAILED,
            )
        }
        val verification = try {
            verifyDerived(derived, layout.ph2)
        } catch (error: AblParseError) {
            throw EdlException(
                "派生 ABL 重建自检失败: ${error.message}；已中止，未写任何分区。",
                EdlException.CODE_WRITE_FAILED,
            )
        } catch (error: AblException) {
            throw EdlException(
                "派生 ABL 重建自检失败: ${error.message}；已中止，未写任何分区。",
                EdlException.CODE_WRITE_FAILED,
            )
        }
        if (!verification.ok) {
            throw EdlException(
                "派生 ABL 结构自检未通过（FV/FFS/PH2/payload 校验）；已中止，未写任何分区。",
                EdlException.CODE_WRITE_FAILED,
            )
        }
        val derivedSha = sha256Hex(derived)
        return Derivation(
            bytes = derived,
            sourceSlot = sourceSlot,
            sourceSha256 = actualSha,
            payloadSha256 = patchedSha,
            derivedSha256 = derivedSha,
            lzmaStreamSize = stream.size,
            fvChecksum = readU16(derived, ELF_PH1_OFFSET + FV_CHECKSUM_OFFSET),
            ffsHeaderChecksum = derived[
                ELF_PH1_OFFSET + FFS_OFFSET_IN_FV + 16
            ].toInt() and 0xFF,
            sha384Ph1 = verification.sha384Ph1,
            ph2HashEntryOffsets = verification.ph2HashEntryOffsets,
            elapsedMs = System.currentTimeMillis() - started,
            verification = verification,
        )
    }

    // -------------------------------------------------------- test helpers

    /** Decompress the UEFI payload from one stock/derived image (tests only). */
    internal fun extractPayload(image: ByteArray): ByteArray = parseImage(image).payload

    /** Extract the raw LZMA stream from one stock/derived image (tests only). */
    internal fun extractLzmaStream(image: ByteArray): ByteArray = parseImage(image).lzmaStream

    // --------------------------------------------------------------- patching

    /** Apply the two fixed instruction patches after verifying every old byte. */
    internal fun applyPatches(payload: ByteArray): ByteArray {
        val pe = parsePe(payload)
        val patched = payload.copyOf()
        for (patch in PATCHES) {
            val offset = peRvaToPayloadOffset(pe, patch.rva)
            if (offset != patch.expectedPayloadOffset) {
                throw AblParseError(
                    "PE RVA ${hex(patch.rva)} 映射到 payload 0x${offset.toString(16)}，" +
                        "预期 0x${patch.expectedPayloadOffset.toString(16)}",
                )
            }
            val original = patched.copyOfRange(offset, offset + patch.oldBytes.size)
            if (!original.contentEquals(patch.oldBytes)) {
                throw AblParseError(
                    "补丁位置 0x${offset.toString(16)} 原字节不符: ${hex(original)}" +
                        "（预期 ${hex(patch.oldBytes)}）",
                )
            }
            System.arraycopy(patch.newBytes, 0, patched, offset, patch.newBytes.size)
        }
        return patched
    }

    // -------------------------------------------------------------- LZMA I/O

    /** Compress [payload] into the 13-byte `.lzma` header + raw LZMA1 stream. */
    internal fun compressPayload(payload: ByteArray): ByteArray {
        val options = lzmaOptions()
        val neededBytes = options.encoderMemoryUsage.toLong() * 1024L
        val maxHeap = Runtime.getRuntime().maxMemory()
        if (neededBytes > maxHeap * 3 / 4) {
            throw EdlException(
                "ABL 派生需要约 ${neededBytes / (1024 * 1024)} MiB 内存压缩固件，" +
                    "超过当前可用堆上限（${maxHeap / (1024 * 1024)} MiB）；已中止，未写任何分区。",
                EdlException.CODE_WRITE_FAILED,
            )
        }
        val output = ByteArrayOutputStream(payload.size / 2 + 4096)
        try {
            val stream = LZMAOutputStream(output, options, payload.size.toLong())
            stream.write(payload)
            stream.finish()
            stream.close()
        } catch (error: IOException) {
            throw EdlException(
                "LZMA 压缩失败: ${error.message ?: error.javaClass.simpleName}；已中止，未写任何分区。",
                EdlException.CODE_WRITE_FAILED,
            )
        }
        val encoded = output.toByteArray()
        if (encoded.size <= 13) {
            throw EdlException(
                "LZMA 压缩输出异常（${encoded.size} 字节）；已中止，未写任何分区。",
                EdlException.CODE_WRITE_FAILED,
            )
        }
        val headerValid = (encoded[0].toInt() and 0xFF) == LZMA_PROPS &&
            readU32(encoded, 1) == LZMA_DICT_SIZE.toLong() &&
            readU64(encoded, 5) == payload.size.toLong()
        if (!headerValid) {
            throw EdlException(
                "LZMA 压缩输出头异常（props=0x%02x，期望 0x5D/16MiB/usize）".format(
                    encoded[0].toInt() and 0xFF,
                ) +
                    "已中止，未写任何分区。",
                EdlException.CODE_WRITE_FAILED,
            )
        }
        val roundtrip = try {
            decompressPayload(encoded)
        } catch (error: AblException) {
            throw EdlException(
                "LZMA 压缩自检失败: ${error.message}；已中止，未写任何分区。",
                EdlException.CODE_WRITE_FAILED,
            )
        }
        if (!roundtrip.contentEquals(payload)) {
            throw EdlException(
                "LZMA 压缩自检失败：重新解压的 payload 与原 payload 不一致；已中止，未写任何分区。",
                EdlException.CODE_WRITE_FAILED,
            )
        }
        return encoded
    }

    /** Decompress one `.lzma` stream (13-byte header + raw LZMA1). */
    internal fun decompressPayload(stream: ByteArray): ByteArray = try {
        LZMAInputStream(ByteArrayInputStream(stream)).use { input -> input.readBytes() }
    } catch (error: IOException) {
        throw AblException(
            "LZMA 解压失败: ${error.message ?: error.javaClass.simpleName}",
        )
    }

    internal fun lzmaHeaderInfo(stream: ByteArray): LzmaHeader {
        if (stream.size < 13) {
            throw AblParseError("LZMA 流长度异常: ${stream.size} 字节")
        }
        val props = stream[0].toInt() and 0xFF
        val lc = props % 9
        val rest = props / 9
        val lp = rest % 5
        val pb = rest / 5
        return LzmaHeader(
            propsByte = props,
            lc = lc,
            lp = lp,
            pb = pb,
            dictSize = readU32(stream, 1),
            uncompressedSize = readU64(stream, 5),
            streamSize = stream.size,
        )
    }

    private fun lzmaOptions(): LZMA2Options {
        val options = LZMA2Options()
        options.setDictSize(LZMA_DICT_SIZE)
        options.setLc(3)
        options.setLp(0)
        options.setPb(2)
        options.setMode(LZMA2Options.MODE_NORMAL)
        options.setNiceLen(32)
        options.setMatchFinder(LZMA2Options.MF_BT4)
        options.setDepthLimit(0)
        return options
    }

    internal data class LzmaHeader(
        val propsByte: Int,
        val lc: Int,
        val lp: Int,
        val pb: Int,
        val dictSize: Long,
        val uncompressedSize: Long,
        val streamSize: Int,
    )

    // --------------------------------------------------------------- rebuild

    private fun rebuild(layout: Layout, stream: ByteArray): ByteArray {
        val sectionSize = GUIDED_SECTION_HEADER_SIZE + stream.size
        if (sectionSize > 0xFFFFFF) {
            throw AblException("GUID section 过大: $sectionSize")
        }
        val section = ByteArray(sectionSize)
        writeU24(section, 0, sectionSize)
        section[3] = GUIDED_SECTION_TYPE.toByte()
        System.arraycopy(LZMA_SECTION_GUID, 0, section, 4, 16)
        writeU16(section, 20, GUIDED_SECTION_DATA_OFFSET)
        writeU16(section, 22, GUIDED_SECTION_ATTRIBUTES)
        System.arraycopy(stream, 0, section, GUIDED_SECTION_HEADER_SIZE, stream.size)

        val fileSize = FFS_HEADER_SIZE + sectionSize
        if (FFS_OFFSET_IN_FV + fileSize > layout.fvLength) {
            throw AblException(
                "压缩后的 FFS 文件放不进 FV: file=0x${fileSize.toString(16)} " +
                    "space=0x${(layout.fvLength - FFS_OFFSET_IN_FV).toString(16)}",
            )
        }
        val ffsHeader = layout.fvBytes.copyOfRange(
            FFS_OFFSET_IN_FV,
            FFS_OFFSET_IN_FV + FFS_HEADER_SIZE,
        )
        // Wipe both checksum bytes, then write the new size and recompute.
        ffsHeader[16] = 0
        ffsHeader[17] = 0
        writeU24(ffsHeader, 20, fileSize)
        ffsHeader[16] = ffsHeaderChecksum(ffsHeader).toByte()
        ffsHeader[17] = FFS_FILE_CHECKSUM.toByte()

        val newFv = ByteArray(layout.fvLength) { 0xFF.toByte() }
        System.arraycopy(
            layout.fvTemplateHeader,
            0,
            newFv,
            0,
            layout.fvHeaderLength,
        )
        System.arraycopy(ffsHeader, 0, newFv, FFS_OFFSET_IN_FV, FFS_HEADER_SIZE)
        System.arraycopy(
            section,
            0,
            newFv,
            FFS_OFFSET_IN_FV + FFS_HEADER_SIZE,
            section.size,
        )
        val fvChecksum = fvChecksum(newFv, layout.fvHeaderLength)
        writeU16(newFv, FV_CHECKSUM_OFFSET, fvChecksum)

        val image = layout.image.copyOf(PARTITION_SIZE)
        System.arraycopy(newFv, 0, image, layout.fvOffset, newFv.size)

        // Update the PH2 SHA-384(PH1) hash entry; keep every other PH2 byte.
        val oldHash = sha384(layout.fvBytes)
        val newHash = sha384(newFv)
        val ph2 = layout.ph2.copyOf()
        val positions = findAll(ph2, oldHash)
        if (positions.isEmpty()) {
            throw AblException("PH2 中找不到 SHA-384(PH1) 哈希条目")
        }
        for (position in positions) {
            System.arraycopy(newHash, 0, ph2, position, SHA384_SIZE)
        }
        System.arraycopy(
            ph2,
            0,
            image,
            layout.ph2Offset,
            ph2.size,
        )
        // The tail after the ELF extent must stay zero padding.
        for (index in layout.elfExtent until PARTITION_SIZE) {
            if (image[index].toInt() != 0) {
                throw AblException("派生镜像尾部 0x${index.toString(16)} 不是 0x00")
            }
        }
        return image
    }

    // -------------------------------------------------------------- verification

    /**
     * Re-parse [derived] with the same parser and verify every rebuild
     * invariant.  [templatePh2] (stock PH2 bytes) enables the "PH2 other bytes
     * are preserved" check.
     */
    internal fun verifyDerived(
        derived: ByteArray,
        templatePh2: ByteArray? = null,
    ): DerivedVerification {
        val layout = parseImage(derived)
        val patchedOk = PATCHES.all { patch ->
            val offset = patch.expectedPayloadOffset
            derivedPayloadSlice(layout.payload, offset, patch.newBytes.size)
                .contentEquals(patch.newBytes)
        }
        val expectedHash = sha384(layout.fvBytes)
        val ph2HashEntries = findAll(layout.ph2, expectedHash)
        val ph2OtherPreserved = templatePh2 == null || ph2OtherBytesPreserved(
            templatePh2,
            layout.ph2,
            listOf(PH2_HASH_ENTRY_OFFSET),
        )
        return DerivedVerification(
            size = derived.size,
            payloadSize = layout.payload.size,
            payloadSha256 = sha256Hex(layout.payload),
            fvChecksumValid = layout.fvChecksumValid,
            ffsHeaderChecksumValid = layout.ffsHeaderChecksumValid,
            lzmaHeaderValid = layout.lzmaHeaderValid,
            payloadRoundtripOk = layout.payloadRoundtripOk,
            patchedInstructionBytesPresent = patchedOk,
            sha384Ph1 = hexSha384(expectedHash),
            ph2HashEntryOffsets = ph2HashEntries,
            ph2HashMatchesPh1 = ph2HashEntries == listOf(PH2_HASH_ENTRY_OFFSET),
            ph2OtherBytesPreserved = ph2OtherPreserved,
            tailZeroPadded = isZeroRange(derived, layout.elfExtent, derived.size),
            referenceImageMatched = sha256Hex(derived) == REFERENCE_DERIVED_SHA256,
            referenceSha384Ph1Matched =
                hexSha384(expectedHash) == REFERENCE_SHA384_PH1,
        )
    }

    private fun derivedPayloadSlice(payload: ByteArray, offset: Int, size: Int): ByteArray {
        if (offset < 0 || offset + size > payload.size) {
            throw AblParseError("派生 payload 补丁位置越界: 0x${offset.toString(16)}")
        }
        return payload.copyOfRange(offset, offset + size)
    }

    private fun ph2OtherBytesPreserved(
        template: ByteArray,
        actual: ByteArray,
        hashOffsets: List<Int>,
    ): Boolean {
        if (template.size != actual.size) return false
        for (index in template.indices) {
            if (hashOffsetCovers(hashOffsets, index)) continue
            if (template[index] != actual[index]) return false
        }
        return true
    }

    private fun hashOffsetCovers(offsets: List<Int>, index: Int): Boolean =
        offsets.any { offset -> index >= offset && index < offset + SHA384_SIZE }

    // ----------------------------------------------------------------- parsing

    /**
     * Parsed stock/derived image layout.  All offsets are derived from the
     * image bytes and then cross-checked against the verified stock constants
     * by [parseImage]/[validateStockLayout].
     */
    private class Layout(
        val image: ByteArray,
        val fvOffset: Int,
        val fvLength: Int,
        val fvHeaderLength: Int,
        val fvTemplateHeader: ByteArray,
        val fvBytes: ByteArray,
        val ffsOffsetInFv: Int,
        val ffsSize: Int,
        val ffsHeaderChecksumValid: Boolean,
        val sectionSize: Int,
        val lzmaOffset: Int,
        val lzmaStream: ByteArray,
        val payload: ByteArray,
        val pe: PeInfo,
        val ph2Offset: Int,
        val ph2: ByteArray,
        val fvChecksumValid: Boolean,
        val lzmaHeaderValid: Boolean,
        val payloadRoundtripOk: Boolean,
        val elfExtent: Int,
    )

    private fun parseImage(image: ByteArray): Layout {
        requireAbl(image.size == PARTITION_SIZE) {
            "镜像大小 ${image.size} 字节（预期 $PARTITION_SIZE）"
        }
        val (ph1Offset, ph1Size, ph2Offset, ph2Size) = parseElf(image)
        if (ph1Offset != ELF_PH1_OFFSET || ph1Size != ELF_PH1_SIZE) {
            throw AblParseError(
                "PH1 段位置异常: offset=0x${ph1Offset.toString(16)} size=0x${ph1Size.toString(16)}",
            )
        }
        if (ph2Offset != ELF_PH2_OFFSET || ph2Size != ELF_PH2_SIZE) {
            throw AblParseError(
                "PH2 段位置异常: offset=0x${ph2Offset.toString(16)} size=0x${ph2Size.toString(16)}",
            )
        }
        val fvOffset = ph1Offset
        val fvLength = ph1Size
        val fvBytes = image.copyOfRange(fvOffset, fvOffset + fvLength)
        val fvHeaderInfo = parseFvHeader(fvBytes, "FV")
        val fvHeaderLength = fvHeaderInfo.headerLength
        val fvChecksumValid = fvHeaderInfo.checksumValid
        if (!fvChecksumValid) {
            throw AblParseError("FV header 校验和无效")
        }
        if (fvHeaderInfo.fvLength != fvLength.toLong()) {
            throw AblParseError(
                "FV 长度字段 ${fvHeaderInfo.fvLength} 与实际 $fvLength 不一致",
            )
        }
        if (fvHeaderLength != FV_HEADER_LENGTH) {
            throw AblParseError("FV header 长度 $fvHeaderLength（预期 $FV_HEADER_LENGTH）")
        }
        if (!fvHeaderInfo.fsGuid.contentEquals(FV_FS_GUID)) {
            throw AblParseError("FV 文件系统 GUID 不是 ${hex(FV_FS_GUID)}")
        }
        if (fvHeaderInfo.extHeaderOffset != 0 || fvHeaderInfo.revision != 2) {
            throw AblParseError(
                "FV 扩展头/版本字段异常: ext=0x${fvHeaderInfo.extHeaderOffset.toString(16)} " +
                    "revision=${fvHeaderInfo.revision}",
            )
        }
        if (fvHeaderInfo.blocks.size != 1 ||
            fvHeaderInfo.blocks[0].numBlocks.toLong() * fvHeaderInfo.blocks[0].blockLength !=
            fvLength.toLong()
        ) {
            throw AblParseError("FV block map 与长度不一致: ${fvHeaderInfo.blocks}")
        }

        val ffsOffset = FFS_OFFSET_IN_FV
        val ffsHeader = fvBytes.copyOfRange(ffsOffset, ffsOffset + FFS_HEADER_SIZE)
        if (ffsHeader.all { byte -> byte.toInt() and 0xFF == 0xFF }) {
            throw AblParseError("FV 在 0x48 处没有 FFS 文件")
        }
        val ffsSize = readU24(ffsHeader, 20)
        val ffsType = ffsHeader[18].toInt() and 0xFF
        val ffsState = ffsHeader[23].toInt() and 0xFF
        val ffsFileChecksum = ffsHeader[17].toInt() and 0xFF
        if (ffsType != FFS_TYPE_FV_IMAGE) {
            throw AblParseError("FFS 类型 0x${ffsType.toString(16)}（预期 0x0B）")
        }
        if (ffsState != FFS_STATE) {
            throw AblParseError("FFS state 0x${ffsState.toString(16)}（预期 0xF8）")
        }
        if (ffsFileChecksum != FFS_FILE_CHECKSUM) {
            throw AblParseError("FFS file checksum 0x${ffsFileChecksum.toString(16)}（预期 0xAA）")
        }
        val ffsChecksumValid = ffsHeader[16].toInt() and 0xFF == ffsHeaderChecksum(ffsHeader)
        if (!ffsChecksumValid) {
            throw AblParseError("FFS header 校验和无效")
        }
        if (ffsSize < FFS_HEADER_SIZE || ffsOffset + ffsSize > fvLength) {
            throw AblParseError("FFS 文件大小异常: $ffsSize")
        }
        val ffsData = fvBytes.copyOfRange(
            ffsOffset + FFS_HEADER_SIZE,
            ffsOffset + ffsSize,
        )
        if (ffsData.size < GUIDED_SECTION_HEADER_SIZE) {
            throw AblParseError("FFS 数据不足以容纳 GUID section")
        }
        val sectionSize = readU24(ffsData, 0)
        if (sectionSize != ffsData.size) {
            throw AblParseError(
                "GUID section 大小 0x${sectionSize.toString(16)} 与 FFS 数据 " +
                    "0x${ffsData.size.toString(16)} 不一致（可能是多 section）",
            )
        }
        if (ffsData[3].toInt() and 0xFF != GUIDED_SECTION_TYPE) {
            throw AblParseError("section 类型不是 GUID_DEFINED(0x02)")
        }
        val sectionGuid = ffsData.copyOfRange(4, 20)
        if (!sectionGuid.contentEquals(LZMA_SECTION_GUID)) {
            throw AblParseError("GUID section 不是 LZMA 段（${hex(sectionGuid)}）")
        }
        val dataOffset = readU16(ffsData, 20)
        val attributes = readU16(ffsData, 22)
        if (dataOffset != GUIDED_SECTION_DATA_OFFSET) {
            throw AblParseError("GUID section data offset $dataOffset（预期 24）")
        }
        if (attributes != GUIDED_SECTION_ATTRIBUTES) {
            throw AblParseError("GUID section attributes 0x${attributes.toString(16)}（预期 1）")
        }
        val lzmaOffset = fvOffset + ffsOffset + FFS_HEADER_SIZE + dataOffset
        if (lzmaOffset != LZMA_OFFSET) {
            throw AblParseError(
                "LZMA 流位置 0x${lzmaOffset.toString(16)}（预期 0x${LZMA_OFFSET.toString(16)}）",
            )
        }
        val lzmaStream = image.copyOfRange(
            lzmaOffset,
            lzmaOffset + (sectionSize - dataOffset),
        )
        val header = lzmaHeaderInfo(lzmaStream)
        val lzmaHeaderValid = header.propsByte == LZMA_PROPS &&
            header.lc == 3 && header.lp == 0 && header.pb == 2 &&
            header.dictSize == LZMA_DICT_SIZE.toLong()
        if (!lzmaHeaderValid) {
            throw AblParseError(
                "LZMA 头异常: props=0x${header.propsByte.toString(16)} " +
                    "lc/lp/pb=${header.lc}/${header.lp}/${header.pb} dict=${header.dictSize}",
            )
        }
        if (header.uncompressedSize != PAYLOAD_SIZE.toLong()) {
            throw AblParseError(
                "LZMA usize=${header.uncompressedSize}（预期 $PAYLOAD_SIZE）",
            )
        }
        val payload = decompressPayload(lzmaStream)
        val payloadRoundtripOk = payload.size == PAYLOAD_SIZE
        if (!payloadRoundtripOk) {
            throw AblParseError("解压 payload 大小 ${payload.size}（预期 $PAYLOAD_SIZE）")
        }
        // Free space after the FFS file must be 0xFF erased flash.
        val freeStart = alignUp(ffsOffset + ffsSize, 8)
        if (freeStart < fvLength) {
            for (index in freeStart until fvLength) {
                if (fvBytes[index].toInt() and 0xFF != 0xFF) {
                    throw AblParseError("FV 空闲区 0x${index.toString(16)} 不是 0xFF")
                }
            }
        }
        val pe = parsePe(payload)
        val ph2 = image.copyOfRange(ph2Offset, ph2Offset + ph2Size)
        return Layout(
            image = image,
            fvOffset = fvOffset,
            fvLength = fvLength,
            fvHeaderLength = fvHeaderLength,
            fvTemplateHeader = fvBytes.copyOfRange(0, fvHeaderLength),
            fvBytes = fvBytes,
            ffsOffsetInFv = ffsOffset,
            ffsSize = ffsSize,
            ffsHeaderChecksumValid = ffsChecksumValid,
            sectionSize = sectionSize,
            lzmaOffset = lzmaOffset,
            lzmaStream = lzmaStream,
            payload = payload,
            pe = pe,
            ph2Offset = ph2Offset,
            ph2 = ph2,
            fvChecksumValid = fvChecksumValid,
            lzmaHeaderValid = lzmaHeaderValid,
            payloadRoundtripOk = payloadRoundtripOk,
            elfExtent = ph2Offset + ph2Size,
        )
    }

    private fun validateStockLayout(layout: Layout) {
        if (sha256Hex(layout.payload) != PAYLOAD_ORIGINAL_SHA256) {
            throw AblException(
                "stock payload SHA-256 异常: ${sha256Hex(layout.payload)}",
            )
        }
        if (sha256Hex(layout.pe.bytes) != PE_SHA256) {
            throw AblException("stock PE SHA-256 异常: ${sha256Hex(layout.pe.bytes)}")
        }
        if (layout.pe.offset != PE_OFFSET_IN_PAYLOAD || layout.pe.bytes.size != PE_SIZE) {
            throw AblException(
                "stock PE 位置/大小异常: offset=${layout.pe.offset} size=${layout.pe.bytes.size}",
            )
        }
        if (layout.lzmaStream.size != 157378) {
            throw AblException("stock LZMA 流大小 ${layout.lzmaStream.size}（预期 157378）")
        }
        if (layout.ffsSize != 157426 || layout.sectionSize != 157402) {
            throw AblException(
                "stock FFS/section 大小异常: ffs=${layout.ffsSize} section=${layout.sectionSize}",
            )
        }
        if (layout.ph2.size != ELF_PH2_SIZE) {
            throw AblException("stock PH2 大小 ${layout.ph2.size}（预期 $ELF_PH2_SIZE）")
        }
        val oldHash = sha384(layout.fvBytes)
        val positions = findAll(layout.ph2, oldHash)
        if (positions != listOf(PH2_HASH_ENTRY_OFFSET)) {
            throw AblException(
                "stock PH2 SHA-384(PH1) 哈希条目位置异常: $positions（预期 [336]）",
            )
        }
        if (!isZeroRange(layout.image, layout.elfExtent, layout.image.size)) {
            throw AblException("stock 镜像 ELF 尾部的 0x00 padding 不全是 0x00")
        }
    }

    // ------------------------------------------------------------------- ELF

    private data class ElfSegments(
        val ph1Offset: Int,
        val ph1Size: Int,
        val ph2Offset: Int,
        val ph2Size: Int,
    )

    private fun parseElf(image: ByteArray): ElfSegments {
        val magic = byteArrayOf(0x7F, 'E'.code.toByte(), 'L'.code.toByte(), 'F'.code.toByte())
        requireAbl(image.copyOfRange(0, 4).contentEquals(magic)) { "不是 ELF 镜像" }
        if (image[4].toInt() != 1) throw AblParseError("ELF class 不是 ELF32")
        if (image[5].toInt() != 1) throw AblParseError("ELF 不是 little-endian")
        if (image[6].toInt() != 1) throw AblParseError("ELF version 不是 1")
        val type = readU16(image, 16)
        val machine = readU16(image, 18)
        val version = readU32(image, 20)
        val phoff = readU32(image, 28)
        val ehsize = readU16(image, 40)
        val phentsize = readU16(image, 42)
        val phnum = readU16(image, 44)
        if (type != 2) throw AblParseError("ELF e_type=$type（预期 ET_EXEC=2）")
        if (machine != 40) throw AblParseError("ELF e_machine=$machine（预期 EM_ARM=40）")
        if (version != 1L) throw AblParseError("ELF e_version=$version")
        if (phoff != 52L) throw AblParseError("ELF e_phoff=$phoff（预期 52）")
        if (ehsize != 52) throw AblParseError("ELF e_ehsize=$ehsize（预期 52）")
        if (phentsize != 32) throw AblParseError("ELF e_phentsize=$phentsize（预期 32）")
        if (phnum != 3) throw AblParseError("ELF e_phnum=$phnum（预期 3）")
        if (readU32(image, 32) != 0L) throw AblParseError("ELF e_shoff 非 0")
        if (readU16(image, 46) != 0 || readU16(image, 48) != 0 ||
            readU16(image, 50) != 0
        ) {
            throw AblParseError("ELF section header 字段非 0（预期无 section table）")
        }
        if (readU32(image, 36) != 0L) throw AblParseError("ELF e_flags 非 0")
        if (readU32(image, 24) != 0x9FA00000L) {
            throw AblParseError("ELF e_entry 不是 0x9FA00000")
        }
        data class Header(
            val type: Long,
            val offset: Long,
            val vaddr: Long,
            val paddr: Long,
            val filesz: Long,
            val memsz: Long,
            val flags: Long,
            val align: Long,
        )
        val headers = (0 until 3).map { index ->
            val base = 52 + index * 32
            Header(
                type = readU32(image, base),
                offset = readU32(image, base + 4),
                vaddr = readU32(image, base + 8),
                paddr = readU32(image, base + 12),
                filesz = readU32(image, base + 16),
                memsz = readU32(image, base + 20),
                flags = readU32(image, base + 24),
                align = readU32(image, base + 28),
            )
        }
        val ph0 = headers[0]
        val ph1 = headers[1]
        val ph2 = headers[2]
        if (ph0.type != 0L || ph0.offset != 0L || ph0.filesz != 148L ||
            ph0.memsz != 0L || ph0.flags != 0x07000000L || ph0.align != 0L
        ) {
            throw AblParseError("PH0（ELF header 段）字段异常: $ph0")
        }
        if (ph1.type != 1L || ph1.offset != ELF_PH1_OFFSET.toLong() ||
            ph1.filesz != ELF_PH1_SIZE.toLong() ||
            ph1.memsz != ELF_PH1_SIZE.toLong() ||
            ph1.paddr != 0x9FA00000L || ph1.flags != 7L || ph1.align != 0x1000L
        ) {
            throw AblParseError("PH1（FV 代码段）字段异常: $ph1")
        }
        if (ph2.type != 0L || ph2.offset != ELF_PH2_OFFSET.toLong() ||
            ph2.filesz != ELF_PH2_SIZE.toLong() ||
            ph2.memsz != ELF_PH2_SIZE.toLong() ||
            ph2.paddr != 0L || ph2.flags != 0x02000000L || ph2.align != 0x1000L
        ) {
            throw AblParseError("PH2（Qualcomm 认证段）字段异常: $ph2")
        }
        val extent = maxOf(ph1.offset + ph1.filesz, ph2.offset + ph2.filesz)
        if (extent.toInt() != ELF_EXTENT) {
            throw AblParseError("ELF 逻辑长度 $extent（预期 $ELF_EXTENT）")
        }
        return ElfSegments(
            ph1Offset = ph1.offset.toInt(),
            ph1Size = ph1.filesz.toInt(),
            ph2Offset = ph2.offset.toInt(),
            ph2Size = ph2.filesz.toInt(),
        )
    }

    // -------------------------------------------------------------------- FV

    private data class FvBlock(val numBlocks: Long, val blockLength: Long)

    private data class FvHeader(
        val fvLength: Long,
        val headerLength: Int,
        val checksumValid: Boolean,
        val extHeaderOffset: Int,
        val revision: Int,
        val fsGuid: ByteArray,
        val blocks: List<FvBlock>,
    )

    private fun parseFvHeader(fv: ByteArray, label: String): FvHeader {
        if (fv.size < FV_HEADER_LENGTH) {
            throw AblParseError("$label 小于 0x48 字节")
        }
        val signature = byteArrayOf('_'.code.toByte(), 'F'.code.toByte(), 'V'.code.toByte(), 'H'.code.toByte())
        if (!fv.copyOfRange(0x28, 0x2C).contentEquals(signature)) {
            throw AblParseError("$label 缺少 _FVH signature")
        }
        val fvLength = readU64(fv, 0x20)
        val headerLength = readU16(fv, 0x30)
        if (headerLength < 0x38 || headerLength > fv.size) {
            throw AblParseError("$label HeaderLength=0x${headerLength.toString(16)} 异常")
        }
        val storedChecksum = readU16(fv, FV_CHECKSUM_OFFSET)
        val checksumValid = fvChecksumVerify(fv, headerLength, storedChecksum)
        val extHeaderOffset = readU16(fv, 0x34)
        val revision = fv[0x37].toInt() and 0xFF
        val fsGuid = fv.copyOfRange(0x10, 0x20)
        val blocks = ArrayList<FvBlock>()
        var offset = 0x38
        while (offset + 8 <= headerLength) {
            val num = readU32(fv, offset)
            val length = readU32(fv, offset + 4)
            if (num == 0L && length == 0L) break
            blocks.add(FvBlock(num, length))
            offset += 8
        }
        return FvHeader(
            fvLength = fvLength,
            headerLength = headerLength,
            checksumValid = checksumValid,
            extHeaderOffset = extHeaderOffset,
            revision = revision,
            fsGuid = fsGuid,
            blocks = blocks,
        )
    }

    // --------------------------------------------------------------- inner FV

    private data class PeSection(
        val name: String,
        val virtualSize: Int,
        val virtualAddress: Int,
        val rawSize: Int,
        val rawOffset: Int,
    )

    private class PeInfo(
        val offset: Int,
        val bytes: ByteArray,
        val sections: List<PeSection>,
    )

    private fun parsePe(payload: ByteArray): PeInfo {
        val innerStart = INNER_PREFIX_SIZE
        if (payload.size < innerStart + INNER_FV_HEADER_LENGTH) {
            throw AblParseError("payload 太小，放不下 inner FV")
        }
        val innerFv = payload.copyOfRange(innerStart, payload.size)
        val innerHeader = parseFvHeader(innerFv, "inner FV")
        if (!innerHeader.checksumValid) {
            throw AblParseError("inner FV header 校验和无效")
        }
        if (innerHeader.fvLength != INNER_FV_LENGTH.toLong()) {
            throw AblParseError(
                "inner FV 长度 ${innerHeader.fvLength}（预期 $INNER_FV_LENGTH）",
            )
        }
        if (innerHeader.headerLength != INNER_FV_HEADER_LENGTH) {
            throw AblParseError("inner FV header 长度 ${innerHeader.headerLength}")
        }
        // Walk the inner FFS file list and find the PE32 section.
        var offset = innerHeader.headerLength
        val innerLength = innerHeader.fvLength.toInt()
        while (offset + FFS_HEADER_SIZE <= innerLength) {
            val header = innerFv.copyOfRange(offset, offset + FFS_HEADER_SIZE)
            if (header.all { byte -> byte.toInt() and 0xFF == 0xFF }) break
            val size = readU24(header, 20)
            if (size < FFS_HEADER_SIZE || offset + size > innerLength) {
                throw AblParseError("inner FFS 文件大小异常: $size")
            }
            val ffsType = header[18].toInt() and 0xFF
            val dataOffset = offset + FFS_HEADER_SIZE
            val dataSize = size - FFS_HEADER_SIZE
            // PAD files (type 0xF0) carry opaque bytes instead of sections.
            var sectionOffset = 0
            while (ffsType != FFS_TYPE_PAD && sectionOffset + 4 <= dataSize) {
                val sectionSize = readU24(innerFv, dataOffset + sectionOffset)
                if (sectionSize == 0) break
                if (sectionOffset + sectionSize > dataSize) {
                    // Tolerate non-section payload bytes in inner files: the
                    // PE32 section is the only structure we need.
                    break
                }
                val sectionType = innerFv[dataOffset + sectionOffset + 3].toInt() and 0xFF
                if (sectionType == PE_SECTION_TYPE) {
                    val peOffset = innerStart + dataOffset + sectionOffset + 4
                    val peSize = sectionSize - 4
                    if (peOffset != PE_OFFSET_IN_PAYLOAD || peSize != PE_SIZE) {
                        throw AblParseError(
                            "PE32 section 位置异常: payload offset=$peOffset size=$peSize",
                        )
                    }
                    return parsePeAt(payload, peOffset, peSize)
                }
                sectionOffset = alignUp(sectionOffset + sectionSize, 4)
            }
            offset = alignUp(offset + size, 8)
        }
        throw AblParseError("inner FV 中没有 PE32 section")
    }

    private fun parsePeAt(payload: ByteArray, peOffset: Int, peSize: Int): PeInfo {
        if (peOffset < 0 || peOffset + peSize > payload.size) {
            throw AblParseError("PE 范围越界")
        }
        if (payload[peOffset].toInt() != 'M'.code || payload[peOffset + 1].toInt() != 'Z'.code) {
            throw AblParseError("PE 偏移处没有 MZ")
        }
        val eLfanew = readU32(payload, peOffset + 0x3C).toInt()
        if (eLfanew != 0xE58) {
            throw AblParseError("PE e_lfanew=0x${eLfanew.toString(16)}（预期 0xE58）")
        }
        val signatureOffset = peOffset + eLfanew
        if (!payload.copyOfRange(signatureOffset, signatureOffset + 4)
                .contentEquals(byteArrayOf('P'.code.toByte(), 'E'.code.toByte(), 0, 0))
        ) {
            throw AblParseError("PE signature 缺失")
        }
        val coff = signatureOffset + 4
        val machine = readU16(payload, coff)
        val numberOfSections = readU16(payload, coff + 2)
        val optionalHeaderSize = readU16(payload, coff + 16)
        if (machine != 0xAA64) throw AblParseError("PE machine=0x${machine.toString(16)}（预期 ARM64）")
        val options = coff + 20
        val magic = readU16(payload, options)
        if (magic != 0x20B) throw AblParseError("PE optional header magic=0x${magic.toString(16)}")
        if (readU64(payload, options + 24) != 0L) throw AblParseError("PE ImageBase 非 0")
        if (readU32(payload, options + 32) != 0x1000L ||
            readU32(payload, options + 36) != 0x1000L
        ) {
            throw AblParseError("PE section/file alignment 不是 0x1000")
        }
        if (readU32(payload, options + 56) != PE_SIZE.toLong()) {
            throw AblParseError("PE SizeOfImage 不是 0x81000")
        }
        if (readU32(payload, options + 16) != 0x1000L) {
            throw AblParseError("PE EntryPoint 不是 0x1000")
        }
        val sectionsOffset = options + optionalHeaderSize
        val sections = ArrayList<PeSection>(numberOfSections)
        for (index in 0 until numberOfSections) {
            val base = sectionsOffset + index * 40
            if (base + 40 > payload.size) throw AblParseError("PE section table 越界")
            val name = String(payload, base, 8, Charsets.US_ASCII).trimEnd('\u0000')
            sections.add(
                PeSection(
                    name = name,
                    virtualSize = readU32(payload, base + 8).toInt(),
                    virtualAddress = readU32(payload, base + 12).toInt(),
                    rawSize = readU32(payload, base + 16).toInt(),
                    rawOffset = readU32(payload, base + 20).toInt(),
                ),
            )
        }
        val expected = listOf(
            ".text" to Triple(0x61000, 0x1000, 0x1000),
            ".data" to Triple(0x1E000, 0x62000, 0x62000),
            ".reloc" to Triple(0x1000, 0x80000, 0x80000),
        )
        if (sections.size != expected.size) {
            throw AblParseError("PE section 数量 ${sections.size}（预期 3）")
        }
        for (index in expected.indices) {
            val (expectedName, values) = expected[index]
            val section = sections[index]
            if (section.name != expectedName ||
                section.virtualSize != values.first ||
                section.virtualAddress != values.second ||
                section.rawSize != values.first ||
                section.rawOffset != values.third
            ) {
                throw AblParseError("PE section ${index}（${section.name}）字段异常: $section")
            }
        }
        // The PE digest is pinned only for the stock image (validateStockLayout);
        // the derived payload intentionally changes two instructions inside it.
        return PeInfo(
            offset = peOffset,
            bytes = payload.copyOfRange(peOffset, peOffset + peSize),
            sections = sections,
        )
    }

    private fun peRvaToPayloadOffset(pe: PeInfo, rva: Long): Int {
        for (section in pe.sections) {
            val virtualAddress = section.virtualAddress.toLong()
            val extent = maxOf(section.virtualSize, section.rawSize).toLong()
            if (rva >= virtualAddress && rva < virtualAddress + extent) {
                val delta = (rva - virtualAddress).toInt()
                if (delta >= section.rawSize) {
                    throw AblParseError(
                        "PE RVA 0x${rva.toString(16)} 落在未初始化节 ${section.name}",
                    )
                }
                return pe.offset + section.rawOffset + delta
            }
        }
        throw AblParseError("PE RVA 0x${rva.toString(16)} 未被任何 section 映射")
    }

    // -------------------------------------------------------------- checksums

    /** FV header 16-bit checksum over HeaderLength bytes (checksum field zeroed). */
    internal fun fvChecksum(fv: ByteArray, headerLength: Int): Int {
        if (headerLength < 0 || headerLength > fv.size) {
            throw AblException("FV HeaderLength 越界: $headerLength")
        }
        var total = 0L
        var index = 0
        while (index + 1 < headerLength) {
            val word = if (index == FV_CHECKSUM_OFFSET || index == FV_CHECKSUM_OFFSET + 1) {
                0
            } else {
                (fv[index].toInt() and 0xFF) or ((fv[index + 1].toInt() and 0xFF) shl 8)
            }
            total += word.toLong()
            index += 2
        }
        if (headerLength and 1 == 1) total += fv[headerLength - 1].toInt() and 0xFF
        return ((0x10000 - (total and 0xFFFF)) and 0xFFFF).toInt()
    }

    internal fun fvChecksumVerify(
        fv: ByteArray,
        headerLength: Int,
        storedChecksum: Int,
    ): Boolean {
        var total = 0L
        var index = 0
        while (index + 1 < headerLength) {
            val word = if (index == FV_CHECKSUM_OFFSET || index == FV_CHECKSUM_OFFSET + 1) {
                0
            } else {
                (fv[index].toInt() and 0xFF) or ((fv[index + 1].toInt() and 0xFF) shl 8)
            }
            total += word.toLong()
            index += 2
        }
        if (headerLength and 1 == 1) total += fv[headerLength - 1].toInt() and 0xFF
        return ((total + storedChecksum) and 0xFFFF) == 0L
    }

    /** FFS header checksum byte: `(0x100 - sum(bytes[0:23], cs=0)) & 0xFF`. */
    internal fun ffsHeaderChecksum(header: ByteArray): Int {
        if (header.size < FFS_HEADER_SIZE) {
            throw AblException("FFS header 长度不足: ${header.size}")
        }
        var total = 0
        for (index in 0 until 23) {
            total += if (index == 16 || index == 17) 0 else header[index].toInt() and 0xFF
        }
        return (0x100 - (total and 0xFF)) and 0xFF
    }

    // ------------------------------------------------------------ byte helpers

    private fun findAll(haystack: ByteArray, needle: ByteArray): List<Int> {
        if (needle.isEmpty() || needle.size > haystack.size) return emptyList()
        val positions = ArrayList<Int>()
        var index = 0
        val last = haystack.size - needle.size
        while (index <= last) {
            var matched = true
            for (offset in needle.indices) {
                if (haystack[index + offset] != needle[offset]) {
                    matched = false
                    break
                }
            }
            if (matched) positions.add(index)
            index += 1
        }
        return positions
    }

    private fun isZeroRange(data: ByteArray, from: Int, to: Int): Boolean {
        for (index in from until to) {
            if (data[index].toInt() != 0) return false
        }
        return true
    }

    private fun alignUp(value: Int, alignment: Int): Int =
        (value + alignment - 1) and (alignment - 1).inv()

    private fun readU16(data: ByteArray, offset: Int): Int {
        requireAbl(offset >= 0 && offset + 2 <= data.size) {
            "读 u16 越界: 0x${offset.toString(16)}"
        }
        return (data[offset].toInt() and 0xFF) or
            ((data[offset + 1].toInt() and 0xFF) shl 8)
    }

    internal fun readU24(data: ByteArray, offset: Int): Int {
        requireAbl(offset >= 0 && offset + 3 <= data.size) {
            "读 u24 越界: 0x${offset.toString(16)}"
        }
        return (data[offset].toInt() and 0xFF) or
            ((data[offset + 1].toInt() and 0xFF) shl 8) or
            ((data[offset + 2].toInt() and 0xFF) shl 16)
    }

    internal fun readU32(data: ByteArray, offset: Int): Long {
        requireAbl(offset >= 0 && offset + 4 <= data.size) {
            "读 u32 越界: 0x${offset.toString(16)}"
        }
        var value = 0L
        for (index in 0 until 4) {
            value = value or ((data[offset + index].toLong() and 0xFF) shl (8 * index))
        }
        return value
    }

    internal fun readU64(data: ByteArray, offset: Int): Long {
        requireAbl(offset >= 0 && offset + 8 <= data.size) {
            "读 u64 越界: 0x${offset.toString(16)}"
        }
        var value = 0L
        for (index in 0 until 8) {
            value = value or ((data[offset + index].toLong() and 0xFF) shl (8 * index))
        }
        return value
    }

    private fun writeU16(data: ByteArray, offset: Int, value: Int) {
        data[offset] = (value and 0xFF).toByte()
        data[offset + 1] = ((value ushr 8) and 0xFF).toByte()
    }

    private fun writeU24(data: ByteArray, offset: Int, value: Int) {
        data[offset] = (value and 0xFF).toByte()
        data[offset + 1] = ((value ushr 8) and 0xFF).toByte()
        data[offset + 2] = ((value ushr 16) and 0xFF).toByte()
    }

    internal fun hex(bytes: ByteArray): String =
        bytes.joinToString("") { byte -> "%02x".format(byte.toInt() and 0xFF) }

    internal fun hex(value: Long): String = "0x" + value.toString(16)

    internal fun hexToBytes(text: String): ByteArray =
        ByteArray(text.length / 2) { index ->
            text.substring(index * 2, index * 2 + 2).toInt(16).toByte()
        }

    private fun sha384(data: ByteArray): ByteArray =
        MessageDigest.getInstance("SHA-384").digest(data)

    private fun hexSha384(data: ByteArray): String = hex(data)

    private fun requireAbl(condition: Boolean, message: () -> String) {
        if (!condition) throw AblParseError(message())
    }

    /** Internal structure/parse failure; mapped to a readable [EdlException] by callers. */
    internal class AblParseError(message: String) : Exception(message)

    /** Internal rebuild failure; mapped to a readable [EdlException] by callers. */
    internal class AblException(message: String) : Exception(message)
}
