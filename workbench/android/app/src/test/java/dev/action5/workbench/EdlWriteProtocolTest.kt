package dev.action5.workbench

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import java.nio.charset.StandardCharsets

/**
 * JVM tests for the CP4 write protocol layer: the write guard, the `<program>`
 * command, [FirehoseWriteSession], the D1 rules and the ABL slot plan.
 *
 * No Android API, phone or camera is involved.  The zero-length USB packet
 * (ZLP) is asserted explicitly because the hardware loader needs it to close
 * every raw program batch.
 */
class EdlWriteProtocolTest {

    // ---------------------------------------------------------------- guard

    @Test
    fun `write guard accepts configure read power and program`() {
        val allowed = listOf(
            FirehoseXml.buildConfigure(),
            FirehoseXml.buildRead(4, 66566, 256),
            FirehoseXml.buildPowerReset(),
            FirehoseWriteXml.buildProgram(4, 66566, 256),
        )
        for (command in allowed) {
            assertTrue("write guard rejected $command", FirehoseWriteGuard.isWriteAllowed(command))
        }
    }

    @Test
    fun `write guard rejects erase patch write boot drive and unknown tags`() {
        val forbidden = listOf(
            "<data><erase physical_partition_number=\"4\"/></data>",
            "<data><patch SECTOR_SIZE_IN_BYTES=\"4096\"/></data>",
            "<data><write value=\"1\"/></data>",
            "<data><setbootablestoragedrive value=\"1\"/></data>",
            "<data><ufs value=\"x\"/></data>",
            "<data><sparse value=\"1\"/></data>",
            "<data><oops value=\"1\"/></data>",
        )
        for (command in forbidden) {
            assertFalse("write guard accepted $command", FirehoseWriteGuard.isWriteAllowed(command))
            assertThrows(EdlException::class.java) { FirehoseWriteGuard.assertAllowed(command) }
        }
    }

    @Test
    fun `write guard rejects empty and non xml commands`() {
        assertThrows(EdlException::class.java) { FirehoseWriteGuard.assertAllowed("") }
        assertThrows(EdlException::class.java) { FirehoseWriteGuard.assertAllowed("not xml") }
    }

    @Test
    fun `read only guard still rejects the program command`() {
        val program = FirehoseWriteXml.buildProgram(4, 239752, 1)
        assertFalse(ReadOnlyFirehoseGuard.isReadOnly(program))
        assertThrows(EdlException::class.java) { ReadOnlyFirehoseGuard.assertAllowed(program) }
    }

    @Test
    fun `read only session type exposes no program method`() {
        val names = FirehoseSession::class.java.methods.map { method -> method.name }
        assertFalse("FirehoseSession must stay read-only", names.contains("program"))
        assertTrue(
            "the write subclass is the only program entry point",
            FirehoseWriteSession::class.java.methods.any { method -> method.name == "program" },
        )
    }

    // -------------------------------------------------------------- program

    @Test
    fun `program command uses the exact code constant attribute order`() {
        assertEquals(
            "<?xml version=\"1.0\" ?><data><program SECTOR_SIZE_IN_BYTES=\"4096\" " +
                "num_partition_sectors=\"256\" physical_partition_number=\"4\" " +
                "start_sector=\"66566\"/></data>",
            FirehoseWriteXml.buildProgram(lun = 4, startSector = 66566, sectors = 256),
        )
    }

    @Test
    fun `program pads data sends one zlp and requires the final ack`() {
        val transport = ScriptedTransport(ack(), ack())
        val session = FirehoseWriteSession(BulkChannel(transport))

        session.program(4, 239752, 1, ByteArray(100) { 0x11 }, "devinfo")

        // command + one data chunk + explicit zero-length packet (ZLP)
        assertEquals(3, transport.writes.size)
        val command = String(transport.writes[0], StandardCharsets.UTF_8)
        assertEquals(FirehoseWriteXml.buildProgram(4, 239752, 1), command)
        val data = transport.writes[1]
        assertEquals(4096, data.size)
        assertEquals(0x11.toByte(), data[0])
        assertEquals(0x11.toByte(), data[99])
        assertEquals(0, data[100].toInt())
        assertEquals(0, data[4095].toInt())
        assertTrue("the batch must be closed with a zero-length packet", transport.writes[2].isEmpty())
    }

    @Test
    fun `program splits payload batches and appends a zlp after each`() {
        val transport = ScriptedTransport(ack(), ack())
        val session = FirehoseWriteSession(BulkChannel(transport))
        val twoMiB = ByteArray(2 * 1024 * 1024) { index -> (index and 0xFF).toByte() }

        // Default maxPayload is 1 MiB -> two batches, two ZLPs.
        session.program(4, 0, 512, twoMiB, "abl_a")

        assertEquals(2, transport.writes.count { it.isEmpty() })
        // 2 MiB of data are split into 128 USB writes of 16 KiB.
        assertEquals(1 + 128, transport.writes.count { it.isNotEmpty() })
        val written = transport.writes.filter { it.isNotEmpty() }.drop(1).sumOf { it.size }
        assertEquals(twoMiB.size, written)
        assertArrayEquals(twoMiB, transport.writes.filter { it.isNotEmpty() }.drop(1).let { chunks ->
            val out = ByteArray(twoMiB.size)
            var offset = 0
            for (chunk in chunks) {
                chunk.copyInto(out, offset)
                offset += chunk.size
            }
            out
        })
    }

    @Test
    fun `program reports a nak on the final ack`() {
        val transport = ScriptedTransport(ack(), nak("write failed"))
        val session = FirehoseWriteSession(BulkChannel(transport))
        val error = assertThrows(EdlException::class.java) {
            session.program(4, 239752, 1, ByteArray(4096), "devinfo")
        }
        assertTrue(error.message!!.contains("NAK"))
        assertTrue(error.message!!.contains("write failed"))
        assertTrue(session.resetAllowed)
    }

    @Test
    fun `program rejects data larger than the extent before touching usb`() {
        val transport = ScriptedTransport()
        val session = FirehoseWriteSession(BulkChannel(transport))
        val error = assertThrows(EdlException::class.java) {
            session.program(4, 239752, 1, ByteArray(4097), "devinfo")
        }
        assertTrue(error.message!!.contains("大于分区长度"))
        assertTrue(transport.writes.isEmpty())
    }

    @Test
    fun `program rejects an impossible extent`() {
        val session = FirehoseWriteSession(BulkChannel(ScriptedTransport()))
        assertThrows(EdlException::class.java) { session.program(6, 0, 1, ByteArray(1), "x") }
        assertThrows(EdlException::class.java) { session.program(4, 0, 0, ByteArray(1), "x") }
        assertThrows(EdlException::class.java) { session.program(-1, 0, 1, ByteArray(1), "x") }
    }

    // ------------------------------------------------------------------- D1

    @Test
    fun `minimal unlock devinfo flips only the two flags`() {
        val origin = devinfo(flags = 0 to 0)
        val plan = MinimalUnlockDevinfo.plan(origin)

        assertTrue(plan.generated)
        assertEquals("generated", plan.status)
        assertEquals(sha256Hex(origin), plan.beforeSha256)
        val payload = requireNotNull(plan.payload)
        assertEquals(4096, payload.size)
        assertEquals(plan.afterSha256, sha256Hex(payload))
        assertEquals(mapOf("0x10" to 0, "0x18" to 0), plan.flagsBefore)
        assertEquals(mapOf("0x10" to 1, "0x18" to 1), plan.flagsAfter)
        val changed = origin.indices.filter { index -> origin[index] != payload[index] }
        assertEquals(listOf(0x10, 0x18), changed)
        assertEquals(1, payload[0x10].toInt())
        assertEquals(1, payload[0x18].toInt())
    }

    @Test
    fun `minimal unlock devinfo keeps an already unlocked device untouched`() {
        val origin = devinfo(flags = 1 to 1)
        val plan = MinimalUnlockDevinfo.plan(origin)

        assertFalse(plan.generated)
        assertEquals("already-unlocked", plan.status)
        assertNull(plan.payload)
        assertEquals(plan.beforeSha256, plan.afterSha256)
        assertEquals(mapOf("0x10" to 1, "0x18" to 1), plan.flagsBefore)
        assertEquals(mapOf("0x10" to 1, "0x18" to 1), plan.flagsAfter)
    }

    @Test
    fun `minimal unlock devinfo rejects every mixed flag combination`() {
        for (flags in listOf(1 to 0, 0 to 1, 2 to 0, 0 to 2, 1 to 2)) {
            val error = assertThrows(EdlException::class.java) {
                MinimalUnlockDevinfo.plan(devinfo(flags = flags))
            }
            assertTrue("flags $flags: ${error.message}", error.message!!.contains("解锁标志组合异常"))
            assertEquals(EdlException.CODE_WRITE_FAILED, error.code)
        }
    }

    @Test
    fun `minimal unlock devinfo rejects magic and length drift`() {
        val badMagic = assertThrows(EdlException::class.java) {
            MinimalUnlockDevinfo.plan(devinfo(flags = 0 to 0, magic = "NOT-ANDROID!!"))
        }
        assertTrue(badMagic.message!!.contains("魔数"))
        val short = assertThrows(EdlException::class.java) {
            MinimalUnlockDevinfo.plan(devinfo(flags = 0 to 0, size = 4095))
        }
        assertTrue(short.message!!.contains("长度异常"))
    }

    // --------------------------------------------------------------- ABL plan

    @Test
    fun `abl plan writes only slots that differ`() {
        val candidate = fakePartitionBytes(1_048_576, seed = 40)
        val same = AblWritePlan.plan(candidate, candidate.copyOf(), candidate)
        assertEquals(emptyList<String>(), same.slotsToWrite)
        assertEquals(listOf("abl_a", "abl_b"), same.slotsUnchanged)

        val other = fakePartitionBytes(1_048_576, seed = 41)
        val oneSlot = AblWritePlan.plan(candidate, other, candidate)
        assertEquals(listOf("abl_b"), oneSlot.slotsToWrite)
        assertEquals(listOf("abl_a"), oneSlot.slotsUnchanged)

        val both = AblWritePlan.plan(other, fakePartitionBytes(1_048_576, seed = 42), candidate)
        assertEquals(listOf("abl_a", "abl_b"), both.slotsToWrite)
        assertEquals(emptyList<String>(), both.slotsUnchanged)
    }

    @Test
    fun `abl plan rejects malformed material before any write`() {
        val candidate = fakePartitionBytes(1_048_576, seed = 40)
        assertThrows(EdlException::class.java) {
            AblWritePlan.plan(ByteArray(100), candidate, candidate)
        }
        assertThrows(EdlException::class.java) {
            AblWritePlan.plan(candidate, candidate, ByteArray(100))
        }
    }

    // --------------------------------------------------------------- helpers

    private fun devinfo(
        flags: Pair<Int, Int>,
        magic: String = "ANDROID-BOOT!",
        size: Int = 4096,
    ): ByteArray {
        val data = fakePartitionBytes(size, seed = 21)
        if (size > 0) data[0x10] = flags.first.toByte()
        if (size > 0x18) data[0x18] = flags.second.toByte()
        if (size >= 13) magic.toByteArray(StandardCharsets.US_ASCII).copyInto(data, 0)
        return data
    }

    private fun ack(): ByteArray =
        "<?xml version=\"1.0\" ?><data><response value=\"ACK\" /></data>"
            .toByteArray(StandardCharsets.UTF_8)

    private fun nak(reason: String): ByteArray =
        ("<?xml version=\"1.0\" ?><data><log value=\"$reason\"/>" +
            "<response value=\"NAK\" /></data>").toByteArray(StandardCharsets.UTF_8)
}
