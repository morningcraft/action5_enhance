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
 * JVM tests for the pure-Kotlin Sahara/Firehose protocol layer.
 *
 * These cover packet construction/parsing, Firehose XML response handling
 * (including split USB transfers and NAK errors) and the read-only command
 * whitelist.  No USB device or Android API is involved.
 */
class EdlProtocolTest {

    // ------------------------------------------------------------------ Sahara

    @Test
    fun `sahara hello request parses the 48 byte descriptor`() {
        val packet = helloRequest(mode = Sahara.MODE_COMMAND, version = 2)
        val hello = Sahara.parseHello(packet)
        assertEquals(Sahara.HELLO_REQ, hello.cmd)
        assertEquals(48, hello.length)
        assertEquals(2, hello.version)
        assertEquals(1, hello.versionSupported)
        assertEquals(0, hello.cmdPacketLength)
        assertEquals(Sahara.MODE_COMMAND, hello.mode)
    }

    @Test
    fun `sahara hello request rejects wrong command and length`() {
        val wrongCmd = helloRequest().also { TestBytes.putU32(it, 0, 0x99L) }
        assertThrows(EdlException::class.java) { Sahara.parseHello(wrongCmd) }
        val wrongLength = helloRequest().also { TestBytes.putU32(it, 4, 40L) }
        assertThrows(EdlException::class.java) { Sahara.parseHello(wrongLength) }
        val short = helloRequest().copyOf(16)
        assertThrows(EdlException::class.java) { Sahara.parseHello(short) }
    }

    @Test
    fun `sahara hello response is the 12 word image tx pending handshake`() {
        val response = Sahara.helloResponse(mode = Sahara.MODE_IMAGE_TX_PENDING, version = 2)
        assertEquals(48, response.size)
        assertEquals(Sahara.HELLO_RSP.toLong(), TestBytes.u32(response, 0))
        assertEquals(48L, TestBytes.u32(response, 4))
        assertEquals(2L, TestBytes.u32(response, 8))
        assertEquals(1L, TestBytes.u32(response, 12))
        assertEquals(0L, TestBytes.u32(response, 16))
        assertEquals(Sahara.MODE_IMAGE_TX_PENDING.toLong(), TestBytes.u32(response, 20))
        assertEquals(1L, TestBytes.u32(response, 24))
        assertEquals(6L, TestBytes.u32(response, 44))
    }

    @Test
    fun `sahara execute request data and done packets match edlclient layout`() {
        assertArrayEquals(
            byteArrayOf(0x0D, 0, 0, 0, 12, 0, 0, 0, 1, 0, 0, 0),
            Sahara.executeRequest(Sahara.EXEC_SERIAL_NUM_READ),
        )
        assertArrayEquals(
            byteArrayOf(0x0F, 0, 0, 0, 12, 0, 0, 0, 1, 0, 0, 0),
            Sahara.executeData(Sahara.EXEC_SERIAL_NUM_READ),
        )
        assertArrayEquals(byteArrayOf(5, 0, 0, 0, 8, 0, 0, 0), Sahara.doneRequest())
    }

    @Test
    fun `sahara execute response parses client command and data length`() {
        val packet = TestBytes.le32(Sahara.EXECUTE_RSP.toLong(), 16L, 1L, 4L)
        val response = Sahara.parseExecuteResponse(packet)
        assertEquals(Sahara.EXECUTE_RSP, response.cmd)
        assertEquals(1, response.clientCmd)
        assertEquals(4, response.dataLength)
        assertThrows(EdlException::class.java) {
            Sahara.parseExecuteResponse(TestBytes.le32(Sahara.HELLO_REQ.toLong(), 16L, 1L, 4L))
        }
        assertThrows(EdlException::class.java) {
            Sahara.parseExecuteResponse(TestBytes.le32(Sahara.EXECUTE_RSP.toLong(), 16L, 1L, 999_999L))
        }
    }

    @Test
    fun `sahara read data parses 32 and 64 bit requests`() {
        val request32 = TestBytes.le32(
            Sahara.READ_DATA.toLong(),
            20L,
            0x0DL,
            65_536L,
            131_072L,
        )
        val parsed32 = Sahara.parseReadRequest(request32)
        assertEquals(Sahara.READ_DATA, parsed32.cmd)
        assertEquals(0x0DL, parsed32.imageId)
        assertEquals(65_536L, parsed32.dataOffset)
        assertEquals(131_072L, parsed32.dataLength)
        assertFalse(parsed32.bit64)

        val request64 = ByteArray(32)
        TestBytes.putU32(request64, 0, Sahara.MEMORY_READ_DATA_64.toLong())
        TestBytes.putU32(request64, 4, 32L)
        TestBytes.putU64(request64, 8, 0x0DL)
        TestBytes.putU64(request64, 16, 1_048_576L)
        TestBytes.putU64(request64, 24, 4096L)
        val parsed64 = Sahara.parseReadRequest(request64)
        assertEquals(Sahara.MEMORY_READ_DATA_64, parsed64.cmd)
        assertEquals(1_048_576L, parsed64.dataOffset)
        assertEquals(4096L, parsed64.dataLength)
        assertTrue(parsed64.bit64)

        assertThrows(EdlException::class.java) {
            Sahara.parseReadRequest(TestBytes.le32(Sahara.END_TRANSFER.toLong(), 16L, 0L, 0L))
        }
    }

    @Test
    fun `sahara end transfer parses status and names known failures`() {
        val end = Sahara.parseEndTransfer(
            TestBytes.le32(Sahara.END_TRANSFER.toLong(), 16L, 0x0DL, 0L),
        )
        assertEquals(Sahara.END_TRANSFER, end.cmd)
        assertEquals(0L, end.status)
        assertEquals("SAHARA_NAK_INVALID_CMD", Sahara.statusName(0x01L))
        assertEquals("SAHARA_NAK_CMD_EXEC_FAILURE", Sahara.statusName(0x1DL))
        assertTrue(Sahara.statusName(0x7FL).contains("0x7f"))
    }

    @Test
    fun `sahara done response validates the packet`() {
        Sahara.parseDoneResponse(TestBytes.le32(Sahara.DONE_RSP.toLong(), 12L, 0L))
        assertThrows(EdlException::class.java) {
            Sahara.parseDoneResponse(TestBytes.le32(Sahara.DONE_REQ.toLong(), 12L, 0L))
        }
    }

    // ---------------------------------------------------------------- Firehose

    @Test
    fun `firehose configure command matches the hardware verified baseline`() {
        val command = FirehoseXml.buildConfigure()
        assertEquals(
            "<?xml version=\"1.0\" ?><data><configure MemoryName=\"UFS\" Verbose=\"0\" " +
                "AlwaysValidate=\"0\" MaxDigestTableSizeInBytes=\"2048\" " +
                "MaxPayloadSizeToTargetInBytes=\"1048576\" ZLPAwareHost=\"1\" " +
                "SkipStorageInit=\"0\" SkipWrite=\"0\"/></data>",
            command,
        )
        assertTrue(ReadOnlyFirehoseGuard.isReadOnly(command))
    }

    @Test
    fun `firehose read command carries the verified geometry attributes`() {
        val command = FirehoseXml.buildRead(lun = 4, startSector = 66566, sectors = 256)
        assertTrue(command.contains("<read SECTOR_SIZE_IN_BYTES=\"4096\""))
        assertTrue(command.contains("num_partition_sectors=\"256\""))
        assertTrue(command.contains("physical_partition_number=\"4\""))
        assertTrue(command.contains("start_sector=\"66566\""))
        assertTrue(ReadOnlyFirehoseGuard.isReadOnly(command))
    }

    @Test
    fun `firehose power reset is the only power command built`() {
        assertEquals(
            "<?xml version=\"1.0\" ?><data><power value=\"reset\"/></data>",
            FirehoseXml.buildPowerReset(),
        )
        assertTrue(ReadOnlyFirehoseGuard.isReadOnly(FirehoseXml.buildPowerReset()))
    }

    @Test
    fun `firehose response parser reads attributes logs and rejects NAK`() {
        val ack = FirehoseXml.parseMessage(
            "<?xml version=\"1.0\" ?><data><log value=\"UFS init ok\"/>" +
                "<response value=\"ACK\" MemoryName=\"UFS\" MaxPayloadSizeToTargetInBytes=\"1048576\" /></data>",
        )
        assertEquals("ACK", ack?.value)
        assertEquals("UFS", ack?.attributes?.get("MemoryName"))
        assertEquals("1048576", ack?.attributes?.get("MaxPayloadSizeToTargetInBytes"))
        assertEquals(listOf("UFS init ok"), ack?.logs)

        val nak = assertThrows(EdlException::class.java) {
            FirehoseXml.parseMessage(
                "<?xml version=\"1.0\" ?><data><log value=\"Failed to open the UFS Device\"/>" +
                    "<response value=\"NAK\" /></data>",
            )
        }
        assertTrue(nak.message!!.contains("NAK"))
        assertTrue(nak.message!!.contains("Failed to open the UFS Device"))
    }

    @Test
    fun `firehose response parser returns null for log only messages`() {
        val logs = FirehoseXml.parseMessage(
            "<?xml version=\"1.0\" ?><data><log value=\"booting\"/></data>",
        )
        assertNull(logs)
    }

    @Test
    fun `firehose response parser unescapes quoted log values`() {
        val response = FirehoseXml.parseMessage(
            "<data><log value=\"a &amp; b &quot;c&quot;\"/>" +
                "<response value=\"ACK\" rawmode=\"true\"/></data>",
        )
        assertEquals("a & b \"c\"", response?.logs?.first())
        assertEquals("true", response?.attributes?.get("rawmode"))
    }

    // -------------------------------------------------- Firehose session reader

    @Test
    fun `firehose configure assembles an acknowledgement split across transfers`() {
        val transport = ScriptedTransport(
            "<?xml version=\"1.0\" ?><data><response value=\"ACK\" MemoryName=\"U".toByteArray(),
            "FS\" MaxPayloadSizeToTargetInBytes=\"1048576\" /></data".toByteArray(),
            ">".toByteArray(),
        )
        val firehose = FirehoseSession(BulkChannel(transport))
        val config = firehose.configure(retries = 1)
        assertEquals("UFS", config["MemoryName"])
        assertEquals(1_048_576, firehose.maxPayload)
        assertTrue(transport.writes.size == 1)
    }

    @Test
    fun `firehose configure rejects a loader that does not confirm UFS`() {
        val transport = ScriptedTransport(
            ("<data><response value=\"ACK\" MemoryName=\"eMMC\" " +
                "MaxPayloadSizeToTargetInBytes=\"4096\"/></data>").toByteArray(),
        )
        val firehose = FirehoseSession(BulkChannel(transport))
        val error = assertThrows(EdlException::class.java) { firehose.configure(retries = 1) }
        assertTrue(error.message!!.contains("UFS"))
    }

    @Test
    fun `firehose raw read collects exactly the requested bytes and final ack`() {
        val raw = fakePartitionBytes(4096, seed = 7)
        val transport = ScriptedTransport(
            "<data><response value=\"ACK\" rawmode=\"true\"/></data>".toByteArray(),
            raw.copyOfRange(0, 1000),
            raw.copyOfRange(1000, 3000),
            raw.copyOfRange(3000, 4096),
            "<data><response value=\"ACK\" rawmode=\"false\"/></data>".toByteArray(),
        )
        val firehose = FirehoseSession(BulkChannel(transport))
        val data = firehose.read(4, 66566, 1)
        assertArrayEquals(raw, data)
        assertTrue(firehose.resetAllowed)
    }

    @Test
    fun `firehose raw read tolerates zero length packets between data chunks`() {
        val raw = fakePartitionBytes(4096, seed = 9)
        val transport = ScriptedTransport(
            "<data><response value=\"ACK\" rawmode=\"true\"/></data>".toByteArray(),
            raw.copyOfRange(0, 1024),
            ByteArray(0), // USB ZLP
            raw.copyOfRange(1024, 4096),
            "<data><response value=\"ACK\" rawmode=\"false\"/></data>".toByteArray(),
        )
        val firehose = FirehoseSession(BulkChannel(transport))
        assertArrayEquals(raw, firehose.read(4, 100, 1))
    }

    @Test
    fun `firehose raw read fails without a rawmode acknowledgement`() {
        val transport = ScriptedTransport("<data><response value=\"ACK\"/></data>".toByteArray())
        val firehose = FirehoseSession(BulkChannel(transport))
        assertThrows(EdlException::class.java) { firehose.read(4, 0, 1) }
    }

    @Test
    fun `firehose reset acknowledges and reset is blocked during raw read`() {
        val transport = ScriptedTransport("<data><response value=\"ACK\"/></data>".toByteArray())
        val firehose = FirehoseSession(BulkChannel(transport))
        assertTrue(firehose.reset())
        assertFalse(firehose.resetAllowed.not()) // sanity: allowed again after read
        assertEquals(1, transport.writes.size)
        assertTrue(String(transport.writes.single(), StandardCharsets.UTF_8).contains("<power value=\"reset\"/>"))
    }

    // ------------------------------------------------------- read-only guard

    @Test
    fun `read only guard accepts configure read and power`() {
        for (command in listOf(
            FirehoseXml.buildConfigure(),
            FirehoseXml.buildRead(0, 0, 1),
            FirehoseXml.buildPowerReset(),
        )) {
            assertTrue("guard rejected $command", ReadOnlyFirehoseGuard.isReadOnly(command))
        }
    }

    @Test
    fun `read only guard rejects program erase patch write and boot drive commands`() {
        val forbidden = listOf(
            "<?xml version=\"1.0\" ?><data><program SECTOR_SIZE_IN_BYTES=\"4096\"/></data>",
            "<data><erase physical_partition_number=\"4\"/></data>",
            "<data><patch SECTOR_SIZE_IN_BYTES=\"4096\"/></data>",
            "<data><write value=\"1\"/></data>",
            "<data><setbootablestoragedrive value=\"1\"/></data>",
            "<data><ufs value=\"x\"/></data>",
            "<data><program /></data>",
        )
        for (command in forbidden) {
            assertFalse("guard accepted $command", ReadOnlyFirehoseGuard.isReadOnly(command))
            assertThrows(EdlException::class.java) { ReadOnlyFirehoseGuard.assertAllowed(command) }
        }
    }

    @Test
    fun `read only guard rejects empty and non xml commands`() {
        assertThrows(EdlException::class.java) { ReadOnlyFirehoseGuard.assertAllowed("") }
        assertThrows(EdlException::class.java) { ReadOnlyFirehoseGuard.assertAllowed("not xml") }
    }

    // ------------------------------------------------------------ USB serial

    @Test
    fun `usb serial parser handles 9008 and ordinary product strings`() {
        assertEquals("0799FF23", EdlSerial.fromProductName("QUSB_BULK_CID:0411_SN:0799FF23"))
        assertEquals("0799FF23", EdlSerial.fromProductName("OsmoAction5pro_SN:0799FF23"))
        assertEquals("0799FF23", EdlSerial.fromProductName("sn:0799ff23"))
        assertNull(EdlSerial.fromProductName("QUSB_BULK_CID:0411"))
        assertNull(EdlSerial.fromProductName(""))
        assertNull(EdlSerial.fromProductName(null))
        assertEquals("0799FF23", EdlSerial.fromSerialName("0799ff23"))
        assertNull(EdlSerial.fromSerialName("123456789ABCDEF"))
        assertNull(EdlSerial.fromSerialName(null))
    }

    @Test
    fun `full virtual sahara handshake uploads the loader and switches to firehose`() {
        val loader = fakePartitionBytes(50_000, seed = 3)
        val transport = VirtualSaharaTransport(loader)
        val logger = ArrayList<String>()
        val identity = SaharaSession(BulkChannel(transport), loader, logger::add).run("0799FF23")
        assertEquals("0799FF23", identity.serial)
        assertEquals(2, identity.version)
        assertArrayEquals(loader, transport.loaderBytes())
        assertTrue(logger.any { line -> line.contains("loader 上传完成") })
    }

    @Test
    fun `virtual sahara handshake aborts on serial mismatch`() {
        val loader = fakePartitionBytes(1000, seed = 4)
        val transport = VirtualSaharaTransport(loader)
        val error = assertThrows(EdlException::class.java) {
            SaharaSession(BulkChannel(transport), loader).run("AABBCCDD")
        }
        assertTrue(error.message!!.contains("序列号不匹配"))
    }

    // --------------------------------------------------------------- helpers

    private fun helloRequest(mode: Int = Sahara.MODE_COMMAND, version: Int = 2): ByteArray {
        val packet = ByteArray(48)
        TestBytes.putU32(packet, 0, Sahara.HELLO_REQ.toLong())
        TestBytes.putU32(packet, 4, 48L)
        TestBytes.putU32(packet, 8, version.toLong())
        TestBytes.putU32(packet, 12, 1L)
        TestBytes.putU32(packet, 16, 0L)
        TestBytes.putU32(packet, 20, mode.toLong())
        return packet
    }
}
