package dev.action5.workbench

import java.io.ByteArrayOutputStream
import java.nio.charset.StandardCharsets
import java.util.zip.CRC32

/**
 * Shared JVM test fixtures: a generic scripted USB bulk transport plus
 * synthetic GPT / virtual Sahara / virtual Firehose devices.
 *
 * No Android class is touched here; the fakes implement the same
 * [BulkTransport] interface the Android USB Host bridge implements.
 */
internal object TestBytes {
    const val SECTOR = 4096

    fun le32(vararg values: Long): ByteArray {
        val out = ByteArray(values.size * 4)
        values.forEachIndexed { index, value ->
            for (byte in 0 until 4) out[index * 4 + byte] = ((value shr (8 * byte)) and 0xFF).toByte()
        }
        return out
    }

    fun le64(value: Long): ByteArray {
        val out = ByteArray(8)
        for (byte in 0 until 8) out[byte] = ((value shr (8 * byte)) and 0xFF).toByte()
        return out
    }

    fun putU32(target: ByteArray, offset: Int, value: Long) {
        for (byte in 0 until 4) target[offset + byte] = ((value shr (8 * byte)) and 0xFF).toByte()
    }

    fun putU64(target: ByteArray, offset: Int, value: Long) {
        for (byte in 0 until 8) target[offset + byte] = ((value shr (8 * byte)) and 0xFF).toByte()
    }

    fun u32(source: ByteArray, offset: Int): Long {
        var value = 0L
        for (byte in 0 until 4) value = value or ((source[offset + byte].toLong() and 0xFF) shl (8 * byte))
        return value
    }

    fun u64(source: ByteArray, offset: Int): Long {
        var value = 0L
        for (byte in 0 until 8) value = value or ((source[offset + byte].toLong() and 0xFF) shl (8 * byte))
        return value
    }

    fun crc32(bytes: ByteArray): Long {
        val crc = CRC32()
        crc.update(bytes)
        return crc.value
    }
}

/** Deterministic pseudo-random payload so hashes are stable and obvious. */
internal fun fakePartitionBytes(size: Int, seed: Int): ByteArray {
    val out = ByteArray(size)
    var state = seed.toLong() * 2654435761L + 1
    for (index in out.indices) {
        state = state * 6364136223846793005L + 1442695040888963407L
        out[index] = ((state ushr 33) and 0xFF).toByte()
    }
    return out
}

/** A scripted [BulkTransport]: queued read chunks, recorded writes. */
internal class ScriptedTransport(vararg initialReads: ByteArray) : BulkTransport {
    private val reads = ArrayDeque<ByteArray>()
    val writes = ArrayList<ByteArray>()
    var closed = false

    init {
        initialReads.forEach { reads.addLast(it) }
    }

    fun queue(chunk: ByteArray) {
        reads.addLast(chunk)
    }

    fun queueText(text: String) {
        queue(text.toByteArray(StandardCharsets.UTF_8))
    }

    override fun write(data: ByteArray, timeoutMs: Int): Boolean {
        writes.add(data.copyOf())
        return true
    }

    override fun read(maxBytes: Int, timeoutMs: Int): ByteArray {
        if (reads.isEmpty()) return ByteArray(0)
        val next = reads.removeFirst()
        if (maxBytes <= 0) return ByteArray(0)
        if (next.size <= maxBytes) return next
        reads.addFirst(next.copyOfRange(maxBytes, next.size))
        return next.copyOfRange(0, maxBytes)
    }

    override fun close() {
        closed = true
    }
}

internal data class TestPartition(val name: String, val first: Long, val sectors: Long)

/** Builds a valid primary GPT image that [Gpt.parse] accepts. */
internal object GptFixtures {
    const val SECTOR = 4096

    fun build(
        sectorCount: Int,
        partitions: List<TestPartition>,
        entriesOffset: Int = 2,
        entryCount: Int = maxOf(partitions.size, 4),
        entryWidth: Int = 128,
    ): ByteArray {
        check(sectorCount >= entriesOffset + 1) { "sectorCount too small" }
        val data = ByteArray(sectorCount * SECTOR)
        val header = ByteArray(SECTOR)
        "EFI PART".toByteArray(StandardCharsets.US_ASCII).copyInto(header, 0)
        TestBytes.putU32(header, 8, 0x00010000L) // revision 1.0
        TestBytes.putU32(header, 12, 92L) // header size
        TestBytes.putU32(header, 16, 0L) // CRC filled below
        TestBytes.putU32(header, 20, 0L) // reserved
        TestBytes.putU64(header, 24, 1L) // current LBA
        TestBytes.putU64(header, 32, (sectorCount - 1).toLong()) // backup LBA
        TestBytes.putU64(header, 40, 2L) // first usable
        TestBytes.putU64(header, 48, (sectorCount - 2).toLong()) // last usable
        for (index in 0 until 16) header[56 + index] = (0x40 + index).toByte() // disk GUID
        TestBytes.putU64(header, 72, entriesOffset.toLong())
        TestBytes.putU32(header, 80, entryCount.toLong())
        TestBytes.putU32(header, 84, entryWidth.toLong())

        val table = ByteArray(entryCount * entryWidth)
        partitions.forEachIndexed { index, partition ->
            val row = index * entryWidth
            for (byte in 0 until 16) table[row + byte] = (0x10 + byte).toByte() // type GUID
            for (byte in 0 until 16) table[row + 16 + byte] = (0x20 + index + byte).toByte() // unique GUID
            TestBytes.putU64(table, row + 32, partition.first)
            TestBytes.putU64(table, row + 40, partition.first + partition.sectors - 1)
            val name = partition.name.toByteArray(StandardCharsets.UTF_16LE)
            require(name.size <= 72) { "partition name too long" }
            name.copyInto(table, row + 56)
        }
        val tableCrc = TestBytes.crc32(table)
        TestBytes.putU32(header, 88, tableCrc)
        val crcHeader = header.copyOf(92)
        for (byte in 16 until 20) crcHeader[byte] = 0
        TestBytes.putU32(header, 16, TestBytes.crc32(crcHeader))
        header.copyInto(data, SECTOR) // sector 1
        table.copyInto(data, entriesOffset * SECTOR)
        return data
    }

    /** Recompute the GPT table CRC and write it into the header. */
    fun rewriteTableCrc(gpt: ByteArray) {
        val headerOffset = SECTOR
        val entriesOffset = TestBytes.u64(gpt, headerOffset + 72).toInt()
        val entryCount = TestBytes.u32(gpt, headerOffset + 80).toInt()
        val entryWidth = TestBytes.u32(gpt, headerOffset + 84).toInt()
        val table = gpt.copyOfRange(entriesOffset * SECTOR, entriesOffset * SECTOR + entryCount * entryWidth)
        TestBytes.putU32(gpt, headerOffset + 88, TestBytes.crc32(table))
    }

    /** Recompute the GPT header CRC after [rewriteTableCrc] or any header edit. */
    fun rewriteHeaderCrc(gpt: ByteArray) {
        val headerOffset = SECTOR
        for (byte in 16 until 20) gpt[headerOffset + byte] = 0
        val headerSize = TestBytes.u32(gpt, headerOffset + 12).toInt()
        val crcHeader = gpt.copyOfRange(headerOffset, headerOffset + headerSize)
        TestBytes.putU32(gpt, headerOffset + 16, TestBytes.crc32(crcHeader))
    }

    fun buildPrimaryGpts(): Map<Int, ByteArray> = linkedMapOf(
        0 to build(3, listOf(TestPartition("userdata", 100, 400), TestPartition("meta", 600, 20))),
        1 to build(3, listOf(TestPartition("modem_a", 10, 100))),
        2 to build(3, listOf(TestPartition("modem_b", 10, 100))),
        3 to build(3, listOf(TestPartition("raw_a", 10, 50))),
        4 to build(
            5,
            listOf(
                TestPartition("boot_a", 1000, 512),
                TestPartition("devinfo", 239752, 1),
                TestPartition("abl_a", 66566, 256),
                TestPartition("abl_b", 190279, 256),
                TestPartition("xbl_a", 500, 64),
            ),
        ),
        5 to build(3, listOf(TestPartition("raw_b", 10, 50))),
    )
}

/**
 * Virtual 9008 target for the Sahara phase: answers the exact packet sequence
 * [SaharaSession] expects and records every loader byte it received.
 */
internal class VirtualSaharaTransport(
    private val loader: ByteArray,
    private val firstHelloMode: Int = Sahara.MODE_COMMAND,
) : BulkTransport {
    private val reads = ArrayDeque<ByteArray>()
    val writes = ArrayList<ByteArray>()
    private val loaderReceived = ByteArrayOutputStream()
    private var state = 0
    var closed = false

    init {
        // Fresh HELLO_REQ (48 bytes, mode 3 = command).
        queue(hello(mode = firstHelloMode, version = 2))
    }

    fun loaderBytes(): ByteArray = loaderReceived.toByteArray()

    private val execQueue = ArrayDeque<Pair<Int, ByteArray>>().apply {
        addLast(Sahara.EXEC_SERIAL_NUM_READ to TestBytes.le32(0x0123ABCDL))
        addLast(Sahara.EXEC_MSM_HWID_READ to TestBytes.le32(0x12345678L, 0x9ABCDEF0L))
        addLast(Sahara.EXEC_OEM_PK_HASH_READ to ByteArray(32) { (it + 1).toByte() })
    }
    private var currentExec: Pair<Int, ByteArray>? = null

    override fun write(data: ByteArray, timeoutMs: Int): Boolean {
        writes.add(data.copyOf())
        when (state) {
            0 -> {
                require(data.size == 48 && TestBytes.u32(data, 0) == 2L)
                if (firstHelloMode == Sahara.MODE_IMAGE_TX_PENDING) {
                    require(TestBytes.u32(data, 20) == Sahara.MODE_IMAGE_TX_PENDING.toLong()) {
                        "expected IMAGE_TX_PENDING hello"
                    }
                    queueLoaderRequests()
                    state = 4
                } else {
                    // HELLO_RSP mode=COMMAND -> CMD_READY
                    require(TestBytes.u32(data, 20) == Sahara.MODE_COMMAND.toLong()) { "expected COMMAND hello" }
                    queue(TestBytes.le32(Sahara.CMD_READY.toLong(), 8L))
                    state = 1
                }
            }
            1 -> {
                require(data.size == 12 && TestBytes.u32(data, 0) == Sahara.EXECUTE_REQ.toLong())
                val next = execQueue.removeFirst()
                currentExec = next
                queue(TestBytes.le32(Sahara.EXECUTE_RSP.toLong(), 16L, next.first.toLong(), next.second.size.toLong()))
                state = 2
            }
            2 -> {
                require(data.size == 12 && TestBytes.u32(data, 0) == Sahara.EXECUTE_DATA.toLong())
                val next = requireNotNull(currentExec)
                require(TestBytes.u32(data, 8) == next.first.toLong()) { "execute data command echo" }
                queue(next.second)
                currentExec = null
                if (execQueue.isNotEmpty()) {
                    state = 1
                } else {
                    queue(hello(mode = Sahara.MODE_IMAGE_TX_PENDING, version = 2)) // second HELLO
                    state = 3
                }
            }
            3 -> {
                require(data.size == 48 && TestBytes.u32(data, 0) == 2L)
                require(TestBytes.u32(data, 20) == Sahara.MODE_IMAGE_TX_PENDING.toLong())
                queueLoaderRequests()
                state = 4
            }
            4 -> {
                if (data.size == 8 && TestBytes.u32(data, 0) == Sahara.DONE_REQ.toLong()) {
                    queue(TestBytes.le32(Sahara.DONE_RSP.toLong(), 12L, 0L))
                    state = 5
                } else {
                    loaderReceived.write(data)
                }
            }
            else -> error("unexpected Sahara write in state $state")
        }
        return true
    }

    override fun read(maxBytes: Int, timeoutMs: Int): ByteArray {
        if (reads.isEmpty()) return ByteArray(0)
        val next = reads.removeFirst()
        if (maxBytes <= 0) return ByteArray(0)
        if (next.size <= maxBytes) return next
        reads.addFirst(next.copyOfRange(maxBytes, next.size))
        return next.copyOfRange(0, maxBytes)
    }

    override fun close() {
        closed = true
    }

    private fun queueLoaderRequests() {
        var offset = 0
        while (offset < loader.size) {
            val length = minOf(16_384, loader.size - offset)
            queue(TestBytes.le32(Sahara.READ_DATA.toLong(), 20L, 0x0DL, offset.toLong(), length.toLong()))
            offset += length
        }
        queue(TestBytes.le32(Sahara.END_TRANSFER.toLong(), 16L, 0x0DL, 0L))
    }

    private fun hello(mode: Int, version: Int): ByteArray {
        val packet = ByteArray(48)
        TestBytes.putU32(packet, 0, Sahara.HELLO_REQ.toLong())
        TestBytes.putU32(packet, 4, 48L)
        TestBytes.putU32(packet, 8, version.toLong())
        TestBytes.putU32(packet, 12, 1L)
        TestBytes.putU32(packet, 16, 0L)
        TestBytes.putU32(packet, 20, mode.toLong())
        return packet
    }

    private fun queue(bytes: ByteArray) {
        reads.addLast(bytes)
    }
}

/**
 * Virtual Firehose target: answers `configure`/`read`/`power` and serves data
 * from the synthetic GPTs and partitions.
 *
 * With `programmable = true` it also accepts `<program>` commands and the raw
 * data/ZLP batches that follow them, so the complete CP4 write flow (including
 * read-back and rollback) can run against a virtual device:
 *
 *  * `corruptProgramAt` stores one flipped byte on the N-th program command so
 *    the read-back comparison fails and the session has to roll back;
 *  * `failProgramAt` / `failProgramFrom` answer NAK for the N-th / N-th-and-
 *    later program command, which also makes a rollback attempt fail.
 */
internal class VirtualFirehoseTransport(
    private val gpts: Map<Int, ByteArray>,
    partitions: Map<String, ByteArray>,
    private val corruptSecondReadOf: String? = null,
    private val answerPower: Boolean = true,
    private val programmable: Boolean = false,
    private val corruptProgramAt: Int? = null,
    private val failProgramAt: Int? = null,
    private val failProgramFrom: Int? = null,
) : BulkTransport {
    private val reads = ArrayDeque<ByteArray>()
    private val readCounts = HashMap<String, Int>()
    private val storage = LinkedHashMap(partitions)
    val commands = ArrayList<String>()
    var programCommands = 0
        private set
    var programDataWrites = 0
        private set
    var zlpCount = 0
        private set
    private var rawData: ByteArray? = null
    private var rawOffset = 0
    private var programState: ProgramState? = null
    var closed = false

    init {
        queueText("<?xml version=\"1.0\" ?><data><log value=\"UFS: startup\"/></data>")
        queueText("<?xml version=\"1.0\" ?><data><log value=\"Firehose loader ready\"/></data>")
    }

    /** Current bytes of a named partition (after any virtual program). */
    fun currentBytes(name: String): ByteArray = storage.getValue(name).copyOf()

    override fun write(data: ByteArray, timeoutMs: Int): Boolean {
        if (data.isEmpty()) {
            // Zero-length packet: closes one raw program batch.
            zlpCount += 1
            val state = programState ?: return true
            if (state.buffer.size() >= state.total) finalizeProgram(state)
            return true
        }
        val state = programState
        if (state != null) {
            if (state.buffer.size() + data.size > state.total) {
                error("virtual program data exceeds the extent length")
            }
            state.buffer.write(data)
            programDataWrites += 1
            return true
        }
        val text = String(data, StandardCharsets.UTF_8)
        commands.add(text)
        when {
            text.contains("<configure") -> {
                queueText(
                    "<?xml version=\"1.0\" ?><data><response value=\"ACK\" MemoryName=\"UFS\" " +
                        "MaxPayloadSizeToTargetInBytes=\"1048576\" " +
                        "MaxPayloadSizeToTargetInBytesSupported=\"1048576\" /></data>",
                )
            }
            text.contains("<program") -> handleProgram(text)
            text.contains("<read ") -> handleRead(text)
            text.contains("<power") -> {
                if (answerPower) {
                    queueText("<?xml version=\"1.0\" ?><data><response value=\"ACK\" /></data>")
                }
            }
            else -> error("virtual Firehose received an unsupported command: $text")
        }
        return true
    }

    override fun read(maxBytes: Int, timeoutMs: Int): ByteArray {
        if (reads.isNotEmpty()) {
            val next = reads.removeFirst()
            if (maxBytes <= 0) return ByteArray(0)
            if (next.size <= maxBytes) return next
            reads.addFirst(next.copyOfRange(maxBytes, next.size))
            return next.copyOfRange(0, maxBytes)
        }
        val data = rawData
        if (data != null) {
            val remaining = data.size - rawOffset
            if (remaining <= 0) {
                rawData = null
                return finalAck()
            }
            val size = minOf(maxBytes, remaining, 7000)
            val chunk = data.copyOfRange(rawOffset, rawOffset + size)
            rawOffset += size
            return chunk
        }
        return ByteArray(0)
    }

    override fun close() {
        closed = true
    }

    private fun handleProgram(text: String) {
        if (!programmable) {
            error("virtual Firehose received a non read-only command: $text")
        }
        programCommands += 1
        val command = programCommands
        val fail = failProgramAt == command ||
            (failProgramFrom != null && command >= failProgramFrom)
        if (fail) {
            queueText("<?xml version=\"1.0\" ?><data><response value=\"NAK\"/></data>")
            return
        }
        val lun = attribute(text, "physical_partition_number").toInt()
        val start = attribute(text, "start_sector").toLong()
        val sectors = attribute(text, "num_partition_sectors").toLong()
        val target = PARTITION_EXTENTS.entries.firstOrNull { (_, extent) ->
            extent.lun == lun && extent.first == start && extent.sectors == sectors
        } ?: error("virtual Firehose asked to program unknown extent: $text")
        val total = (sectors * 4096).toInt()
        programState = ProgramState(
            name = target.key,
            total = total,
            commandIndex = command,
        )
        queueText("<?xml version=\"1.0\" ?><data><response value=\"ACK\" /></data>")
    }

    private fun finalizeProgram(state: ProgramState) {
        require(state.buffer.size() == state.total) {
            "virtual program received ${state.buffer.size()} of ${state.total} bytes"
        }
        val bytes = state.buffer.toByteArray()
        if (corruptProgramAt == state.commandIndex) {
            bytes[0] = (bytes[0].toInt() xor 0xFF).toByte()
        }
        storage[state.name] = bytes
        programState = null
        queueText("<?xml version=\"1.0\" ?><data><response value=\"ACK\" /></data>")
    }

    private fun handleRead(text: String) {
        val lun = attribute(text, "physical_partition_number").toInt()
        val start = attribute(text, "start_sector").toLong()
        val sectors = attribute(text, "num_partition_sectors").toLong()
        val key = "$lun/$start/$sectors"
        val count = (readCounts[key] ?: 0) + 1
        readCounts[key] = count
        var payload = when {
            start == 0L && gpts.containsKey(lun) -> gpts.getValue(lun)
            else -> PARTITION_EXTENTS.entries.firstOrNull { (_, extent) ->
                extent.lun == lun && extent.first == start && extent.sectors == sectors
            }?.let { (name, _) -> storage.getValue(name) }
        }
        if (payload == null) error("virtual Firehose asked for unknown extent $key")
        if (corruptSecondReadOf != null && count == 2 && key == partitionKeyFor(corruptSecondReadOf)) {
            payload = payload.copyOf()
            payload[0] = (payload[0].toInt() xor 0xFF).toByte()
        }
        queueText(
            "<?xml version=\"1.0\" ?><data><response value=\"ACK\" rawmode=\"true\" /></data>",
        )
        rawData = payload
        rawOffset = 0
    }

    private fun finalAck(): ByteArray = finalAckXml().toByteArray(StandardCharsets.UTF_8)

    private fun finalAckXml(): String =
        "<?xml version=\"1.0\" ?><data><response value=\"ACK\" rawmode=\"false\" /></data>"

    private fun queueText(text: String) {
        reads.addLast(text.toByteArray(StandardCharsets.UTF_8))
    }

    private fun attribute(text: String, name: String): String =
        Regex("$name\\s*=\\s*\"([^\"]*)\"").find(text)?.groupValues?.get(1)
            ?: error("attribute $name missing in $text")

    /** Maps a partition name to the extent coordinates used by the virtual device. */
    private fun partitionKeyFor(name: String): String {
        val extent = PARTITION_EXTENTS.getValue(name)
        return "${extent.lun}/${extent.first}/${extent.sectors}"
    }

    private class ProgramState(val name: String, val total: Int, val commandIndex: Int) {
        val buffer = ByteArrayOutputStream(total)
    }

    companion object {
        data class Extent(val lun: Int, val first: Long, val sectors: Long)

        val PARTITION_EXTENTS: Map<String, Extent> = linkedMapOf(
            "devinfo" to Extent(4, 239752, 1),
            "abl_a" to Extent(4, 66566, 256),
            "abl_b" to Extent(4, 190279, 256),
        )
    }
}
