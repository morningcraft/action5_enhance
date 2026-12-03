package dev.action5.workbench

/**
 * Write half of the Android native Firehose protocol (CP4).
 *
 * This file is the **only** place that can build and send a `<program>`
 * command.  It is deliberately separate from [EdlProtocol] so the read-only
 * path keeps its permanent guard:
 *
 *  * [EdlProtocol]'s [FirehoseSession] defaults to [ReadOnlyFirehoseGuard]
 *    (`configure`/`read`/`power`) and has no `program` method at all;
 *  * [FirehoseWriteGuard] allows one additional tag, `program`, and rejects
 *    `erase`/`patch`/`write`/`setbootablestoragedrive`/`ufs`/`sparse`;
 *  * [FirehoseWriteSession] is the only class that constructs a program
 *    command.  It is only instantiated by the explicit CP4 write session
 *    (`EdlWriteSession`), which is only reachable through `POST /api/edl/write`.
 *
 * Command tags and attributes are Kotlin constants in [FirehoseWriteXml]; no
 * HTTP input can choose a Firehose command or an attribute name.
 *
 * The wire semantics ported from the hardware-tested
 * `foundation/prep/edl.py` (`Firehose.cmd_program`):
 *
 * 1. send `<program SECTOR_SIZE_IN_BYTES="4096" num_partition_sectors="N"
 *    physical_partition_number="LUN" start_sector="S"/>`, read the ACK;
 * 2. write the padded data in `maxPayload` batches, each batch followed by a
 *    zero-length USB packet (ZLP) via `bulkTransfer` with an empty array;
 * 3. read the final ACK.
 */
object FirehoseWriteXml {
    /** Exact command shape from `foundation/prep/edl.py` `cmd_program`. */
    fun buildProgram(lun: Int, startSector: Long, sectors: Long): String = buildString {
        append("<?xml version=\"1.0\" ?><data>")
        append("<program SECTOR_SIZE_IN_BYTES=\"").append(EdlConstants.SECTOR).append('"')
        append(" num_partition_sectors=\"").append(sectors).append('"')
        append(" physical_partition_number=\"").append(lun).append('"')
        append(" start_sector=\"").append(startSector).append('"')
        append("/></data>")
    }
}

/**
 * Command whitelist of a write session.
 *
 * It is a superset of [ReadOnlyFirehoseGuard] (adds `program`) and keeps every
 * other read-only guarantee: unknown tags are rejected before USB, and the
 * destructive Firehose commands that are not part of this flow are explicitly
 * refused even if a future edit accidentally constructs one.
 */
object FirehoseWriteGuard : FirehoseCommandGuard {
    val ALLOWED_TAGS: Set<String> = setOf("data", "configure", "read", "program", "power")
    val FORBIDDEN_TAGS: List<String> = listOf(
        "erase",
        "patch",
        "write",
        "setbootablestoragedrive",
        "ufs",
        "sparse",
    )

    override fun assertAllowed(commandXml: String) {
        val tags = Regex("<([A-Za-z_][A-Za-z0-9_]*)").findAll(commandXml)
            .map { match -> match.groupValues[1] }
            .toList()
        if (tags.isEmpty()) throw EdlException("写入保护：拒绝空的 Firehose 命令")
        for (tag in tags) {
            if (tag !in ALLOWED_TAGS) {
                throw EdlException(
                    "写入保护：拒绝 Firehose 命令 <$tag>（写入会话仅允许 configure/read/program/power）",
                )
            }
        }
        for (forbidden in FORBIDDEN_TAGS) {
            if (commandXml.contains("<$forbidden", ignoreCase = true)) {
                throw EdlException("写入保护：拒绝含 <$forbidden> 的 Firehose 命令")
            }
        }
        if (tags.count { tag -> tag == "program" } > 1) {
            throw EdlException("写入保护：单个命令中不允许出现多个 <program>")
        }
    }

    fun isWriteAllowed(commandXml: String): Boolean = try {
        assertAllowed(commandXml)
        true
    } catch (_: EdlException) {
        false
    }
}

/**
 * Firehose session that can additionally `program` raw sectors.
 *
 * It still owns the normal read/configure/reset primitives (inherited) so one
 * session can back up, program and read back without a second Sahara upload.
 * The safety rules are layered:
 *
 *  * command XML is built only by [FirehoseWriteXml] and must pass
 *    [FirehoseWriteGuard] before every USB write;
 *  * raw data writes are accepted only after the loader acknowledged the
 *    `<program>` command; each batch is closed with an explicit ZLP;
 *  * target size is bounded (one ABL slot / devinfo at a time in this PoC).
 */
class FirehoseWriteSession(
    channel: BulkChannel,
    logger: (String) -> Unit = {},
) : FirehoseSession(channel, logger, FirehoseWriteGuard) {

    /**
     * Program [sectors] sectors at [startSector] on [lun] with [data].
     *
     * [data] is zero-padded to the partition length (the same rule as
     * `edl.py` `cmd_program`).  Every `maxPayload`-sized batch is followed by a
     * zero-length USB packet, then the final ACK is required.
     */
    fun program(lun: Int, startSector: Long, sectors: Long, data: ByteArray, label: String) {
        if (lun < 0 || lun > MAX_LUN) throw EdlException("非法写入 LUN: $lun")
        if (startSector < 0 || sectors <= 0) {
            throw EdlException("非法写入范围: LUN$lun start=$startSector sectors=$sectors")
        }
        val total = sectors * EdlConstants.SECTOR
        if (total <= 0 || total > MAX_PROGRAM_BYTES) {
            throw EdlException("写入长度超出 CP4 上限: $total 字节")
        }
        if (data.size > total) {
            throw EdlException("待写数据 $label（${data.size} 字节）大于分区长度 $total 字节")
        }
        val padded = if (data.size.toLong() == total) data else data.copyOf(total.toInt())
        resetAllowed = false
        try {
            logger(
                "Firehose: program $label LUN$lun start=$startSector sectors=$sectors " +
                    "bytes=${padded.size}",
            )
            sendCommand(FirehoseWriteXml.buildProgram(lun, startSector, sectors))
            val ack = receiveResponse()
            if (!ack["value"].equals("ACK", ignoreCase = true)) {
                throw EdlException("program 命令未被确认: $label")
            }
            var offset = 0
            var batches = 0
            while (offset < padded.size) {
                val length = minOf(maxPayload, padded.size - offset)
                channel.writeAll(
                    padded.copyOfRange(offset, offset + length),
                    EdlConstants.FIREHOSE_WRITE_TIMEOUT_MS,
                )
                // The loader expects a zero-length packet to close each raw batch.
                channel.writeAll(ByteArray(0), EdlConstants.FIREHOSE_WRITE_TIMEOUT_MS)
                offset += length
                batches += 1
            }
            val completion = receiveResponse()
            if (!completion["value"].equals("ACK", ignoreCase = true)) {
                throw EdlException("program 完成未被确认: $label")
            }
            logger("Firehose: program $label 完成（$batches 批，${padded.size} 字节）")
        } finally {
            resetAllowed = true
        }
    }

    companion object {
        /** UFS LUNs are 0-5 on this platform; geometry is validated again by GPT. */
        const val MAX_LUN = 5

        /** Hard ceiling for one program call (an ABL slot is 1 MiB). */
        const val MAX_PROGRAM_BYTES = 16L * 1024 * 1024
    }
}
