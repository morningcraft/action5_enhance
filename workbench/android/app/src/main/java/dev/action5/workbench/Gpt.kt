package dev.action5.workbench

import java.nio.charset.StandardCharsets
import java.util.zip.CRC32

/**
 * Primary-GPT validation and boot-partition geometry for the read-only EDL PoC.
 *
 * Faithful port of `foundation/prep/edl.py` (`gpt_partitions` /
 * `boot_geometry`), which was hardware-verified against the Action 5 Pro:
 *
 *  * header at sector 1, magic `EFI PART`, header-size and header-CRC checks;
 *  * entry-array offset/count/width checks plus table CRC;
 *  * UTF-16LE partition names;
 *  * `devinfo`/`abl_a`/`abl_b` must appear exactly once, on LUN 4, with
 *    1/256/256 sectors respectively.
 *
 * The parser is pure Kotlin/JVM so synthetic GPTs can be tested without a
 * phone, a camera or a USB connection.
 */
data class GptEntry(val first: Long, val sectors: Long)

data class GptExtent(val lun: Int, val first: Long, val sectors: Long)

object Gpt {
    private const val HEADER_MAGIC = "EFI PART"
    private const val MIN_HEADER_SIZE = 92
    private const val MIN_ENTRY_SIZE = 128
    private const val MAX_ENTRIES = 1024
    private const val NAME_FIELD_START = 56
    private const val NAME_FIELD_END = 128

    /**
     * Validate the primary GPT inside one LUN read and return its live
     * partitions in on-disk order.
     */
    fun parse(data: ByteArray, sectorSize: Int = EdlConstants.SECTOR): LinkedHashMap<String, GptEntry> {
        require(sectorSize > 0) { "sector size must be positive" }
        if (data.size < 2 * sectorSize) throw EdlException("GPT 读取长度不足两个扇区: ${data.size}")
        val header = data.copyOfRange(sectorSize, 2 * sectorSize)
        val magic = String(header, 0, 8, StandardCharsets.US_ASCII)
        if (magic != HEADER_MAGIC) throw EdlException("GPT 头缺少 \"EFI PART\" 魔数")
        val headerSize = header.u32(12).toInt()
        val headerCrc = header.u32(16)
        if (headerSize < MIN_HEADER_SIZE || headerSize > sectorSize) {
            throw EdlException("GPT 头长度异常: $headerSize")
        }
        val crcInput = ByteArray(headerSize)
        System.arraycopy(header, 0, crcInput, 0, headerSize)
        // CRC is computed with the CRC field (offset 16) zeroed.
        crcInput[16] = 0
        crcInput[17] = 0
        crcInput[18] = 0
        crcInput[19] = 0
        if (crc32(crcInput, 0, headerSize) != headerCrc) {
            throw EdlException("GPT 头 CRC 校验失败")
        }
        val entriesOffset = header.u64(72)
        val entryCount = header.u32(80).toInt()
        val entryWidth = header.u32(84).toInt()
        val tableCrc = header.u32(88)
        if (entryWidth < MIN_ENTRY_SIZE || entryWidth % 8 != 0 || entryCount <= 0 || entryCount > MAX_ENTRIES) {
            throw EdlException("GPT 分区表维度异常: count=$entryCount width=$entryWidth")
        }
        val start = entriesOffset * sectorSize
        val tableLength = entryCount.toLong() * entryWidth
        if (entriesOffset < 0 || start < 0 || start + tableLength > data.size || tableLength <= 0) {
            throw EdlException("GPT 分区表超出读取范围: offset=$entriesOffset count=$entryCount width=$entryWidth")
        }
        val table = data.copyOfRange(start.toInt(), (start + tableLength).toInt())
        if (crc32(table, 0, table.size) != tableCrc) throw EdlException("GPT 分区表 CRC 校验失败")

        val partitions = LinkedHashMap<String, GptEntry>()
        for (index in 0 until entryCount) {
            val rowOffset = index * entryWidth
            var empty = true
            for (byte in 0 until 16) {
                if (table[rowOffset + byte].toInt() != 0) {
                    empty = false
                    break
                }
            }
            if (empty) continue
            val nameBytes = table.copyOfRange(rowOffset + NAME_FIELD_START, rowOffset + NAME_FIELD_END)
            val name = decodeName(nameBytes)
            if (name.isEmpty()) throw EdlException("GPT 第 $index 项没有分区名")
            val first = table.u64(rowOffset + 32)
            val last = table.u64(rowOffset + 40)
            if (first > last) throw EdlException("GPT 分区布局异常: $name first=$first last=$last")
            if (partitions.containsKey(name)) throw EdlException("GPT 分区名重复: $name")
            partitions[name] = GptEntry(first = first, sectors = last - first + 1)
        }
        return partitions
    }

    /**
     * Resolve the three boot partitions from all six primary GPTs.
     *
     * Every expected name must appear exactly once, on LUN 4, with the
     * hardware-verified sector count.  Anything else is a geometry violation.
     */
    fun bootGeometry(
        gpts: Map<Int, ByteArray>,
        expected: Map<String, Long> = EdlConstants.BOOT_PARTITIONS,
        expectedLun: Int = 4,
        sectorSize: Int = EdlConstants.SECTOR,
    ): LinkedHashMap<String, GptExtent> {
        val extents = LinkedHashMap<String, GptExtent>()
        for (lun in gpts.keys.sorted()) {
            val raw = gpts.getValue(lun)
            for ((name, entry) in parse(raw, sectorSize)) {
                if (!expected.containsKey(name)) continue
                if (extents.containsKey(name)) {
                    throw EdlException("GPT 中分区重复出现，无法确定目标: $name")
                }
                extents[name] = GptExtent(lun = lun, first = entry.first, sectors = entry.sectors)
            }
        }
        val missing = expected.keys.filter { !extents.containsKey(it) }
        if (missing.isNotEmpty()) {
            throw EdlException("GPT 中缺少启动分区: ${missing.joinToString(", ")}")
        }
        for ((name, sectors) in expected) {
            val extent = extents.getValue(name)
            if (extent.lun != expectedLun) {
                throw EdlException("启动分区 $name 不在 LUN $expectedLun（实际 LUN ${extent.lun}）")
            }
            if (extent.sectors != sectors) {
                throw EdlException("启动分区 $name 扇区数异常: ${extent.sectors}（预期 $sectors）")
            }
        }
        return extents
    }

    /**
     * Merge every validated GPT into one name -> extent map for the API.
     *
     * Duplicate names across LUNs keep the first (lowest LUN) occurrence; the
     * boot-partition duplicate check is [bootGeometry]'s job.
     */
    fun mergeForReport(
        gpts: Map<Int, ByteArray>,
        sectorSize: Int = EdlConstants.SECTOR,
    ): LinkedHashMap<String, GptExtent> {
        val merged = LinkedHashMap<String, GptExtent>()
        for (lun in gpts.keys.sorted()) {
            for ((name, entry) in parse(gpts.getValue(lun), sectorSize)) {
                if (merged.containsKey(name)) continue
                merged[name] = GptExtent(lun = lun, first = entry.first, sectors = entry.sectors)
            }
        }
        return merged
    }

    private fun decodeName(bytes: ByteArray): String {
        val decoded = String(bytes, StandardCharsets.UTF_16LE)
        val end = decoded.indexOf('\u0000')
        return if (end >= 0) decoded.substring(0, end) else decoded
    }

    private fun crc32(bytes: ByteArray, offset: Int, length: Int): Long {
        val crc = CRC32()
        crc.update(bytes, offset, length)
        return crc.value
    }
}
