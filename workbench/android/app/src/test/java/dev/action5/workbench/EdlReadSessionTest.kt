package dev.action5.workbench

import org.junit.After
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import java.io.File
import java.nio.file.Files
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.TimeZone

/**
 * End-to-end JVM test for [EdlReadSession].
 *
 * The "device" is entirely virtual: [VirtualSaharaTransport] answers the
 * hardware-verified handshake, records the uploaded loader and then hands over
 * to [VirtualFirehoseTransport], which serves synthetic GPTs and partition
 * bytes for `configure`/`read`/`power`.  The session therefore exercises the
 * real production orchestration (backup twice + compare, SHA-256, directory
 * layout, receipt, reset) without a phone or camera.
 */
class EdlReadSessionTest {

    private lateinit var root: File

    @Before
    fun setUp() {
        root = Files.createTempDirectory("a5-edl-read-test").toFile()
    }

    @After
    fun tearDown() {
        root.deleteRecursively()
    }

    private fun fixedClock(): Date = SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss", Locale.US).apply {
        timeZone = TimeZone.getTimeZone("UTC")
    }.parse("2026-12-02T01:02:03")!!

    private fun loader(): ByteArray = fakePartitionBytes(50_000, seed = 3)

    private fun partitions(): Map<String, ByteArray> = linkedMapOf(
        "devinfo" to fakePartitionBytes(4096, seed = 11),
        "abl_a" to fakePartitionBytes(256 * 4096, seed = 12),
        "abl_b" to fakePartitionBytes(256 * 4096, seed = 13),
    )

    private fun session(
        loader: ByteArray = loader(),
        sahara: VirtualSaharaTransport = VirtualSaharaTransport(loader),
        firehose: VirtualFirehoseTransport = VirtualFirehoseTransport(
            GptFixtures.buildPrimaryGpts(),
            partitions(),
        ),
        expectedSerial: String? = "0799FF23",
        logs: MutableList<String>? = null,
        clock: () -> Date = ::fixedClock,
    ): EdlReadSession = EdlReadSession(
        loader = loader,
        transport = sahara,
        firehoseTransport = { firehose },
        backupRoot = root,
        expectedSerial = expectedSerial,
        logger = { line -> logs?.add(line) },
        now = clock,
    )

    @Test
    fun `read only session writes both GPTs and twice verified backups`() {
        val loader = loader()
        val parts = partitions()
        val gpts = GptFixtures.buildPrimaryGpts()
        val sahara = VirtualSaharaTransport(loader)
        val firehose = VirtualFirehoseTransport(gpts, parts)
        val logs = ArrayList<String>()

        val result = session(loader, sahara, firehose, logs = logs).execute()

        assertEquals("edl-read-20261202-010203", result.session)
        assertEquals("0799FF23", result.sahara.serial)
        assertEquals(2, result.sahara.version)
        assertEquals("UFS", result.configure["MemoryName"])
        assertEquals("1048576", result.configure["MaxPayloadSizeToTargetInBytes"])
        assertEquals(6, result.lunCount)
        assertEquals(EdlGptPartitionInfo(4, 239752, 1), result.gptPartitions["devinfo"])
        assertEquals(EdlGptPartitionInfo(4, 66566, 256), result.gptPartitions["abl_a"])
        assertEquals(EdlGptPartitionInfo(4, 190279, 256), result.gptPartitions["abl_b"])
        assertTrue(result.reset)

        assertEquals(3, result.partitions.size)
        val devinfo = result.partitions.first { it.name == "devinfo" }
        assertEquals(4, devinfo.lun)
        assertEquals(239752L, devinfo.first)
        assertEquals(1L, devinfo.sectors)
        assertEquals(4096L, devinfo.bytes)
        assertEquals(sha256(parts.getValue("devinfo")), devinfo.sha256)
        val ablA = result.partitions.first { it.name == "abl_a" }
        assertEquals(1_048_576L, ablA.bytes)
        assertEquals(sha256(parts.getValue("abl_a")), ablA.sha256)

        val directory = File(result.directory)
        assertEquals(File(root, "edl-read-20261202-010203").absolutePath, directory.absolutePath)
        for ((lun, raw) in gpts) {
            assertArrayEquals(raw, File(directory, "gpt_main$lun.bin").readBytes())
        }
        for ((name, raw) in parts) {
            assertArrayEquals("backup $name differs", raw, File(directory, "$name.bin").readBytes())
        }

        val receipt = JsonParser.parse(File(directory, "receipt.json").readText()) as JsonValue.Obj
        assertTrue((receipt.values.getValue("ok") as JsonValue.Bool).value)
        assertEquals("edl-read", (receipt.values.getValue("mode") as JsonValue.Str).value)
        assertEquals(3, (receipt.values.getValue("partitions") as JsonValue.Arr).values.size)
        assertTrue((receipt.values.getValue("stages") as JsonValue.Arr).values.size >= 8)

        assertArrayEquals(loader, sahara.loaderBytes())
        assertTrue(sahara.closed)
        assertTrue(firehose.closed)

        // Every Firehose write went through the read-only whitelist and the
        // exact command set is configure + 12 reads + power reset.
        assertTrue(firehose.commands.all { ReadOnlyFirehoseGuard.isReadOnly(it) })
        assertEquals(1, firehose.commands.count { it.contains("<configure") })
        assertEquals(12, firehose.commands.count { it.contains("<read ") })
        assertEquals(1, firehose.commands.count { it.contains("<power value=\"reset\"") })
        assertTrue(firehose.commands.none { it.contains("program") })

        assertTrue(logs.any { it.contains("loader 上传完成") })
        assertTrue(logs.any { it.contains("firehose-configured") })
        assertTrue(logs.any { it.contains("backup-verified") })
    }

    @Test
    fun `mismatched second read aborts before writing the backup file`() {
        val firehose = VirtualFirehoseTransport(
            GptFixtures.buildPrimaryGpts(),
            partitions(),
            corruptSecondReadOf = "devinfo",
        )
        val error = assertThrows(EdlException::class.java) {
            session(firehose = firehose).execute()
        }
        assertTrue(error.message!!.contains("两次读取不一致"))
        val sessionDirectory = root.listFiles()!!.single { it.isDirectory }
        assertFalse(File(sessionDirectory, "devinfo.bin").exists())
        assertFalse(File(sessionDirectory, "abl_a.bin").exists())
        val receipt = JsonParser.parse(File(sessionDirectory, "receipt.json").readText()) as JsonValue.Obj
        assertFalse((receipt.values.getValue("ok") as JsonValue.Bool).value)
        assertNotNull((receipt.values.getValue("error") as JsonValue.Str).value)
        // A failure after a successful read still attempts the normal reset.
        assertTrue(firehose.commands.any { it.contains("<power value=\"reset\"") })
    }

    @Test
    fun `reset failure is reported but does not fail the read`() {
        val firehose = VirtualFirehoseTransport(
            GptFixtures.buildPrimaryGpts(),
            partitions(),
            answerPower = false,
        )
        val result = session(firehose = firehose).execute()
        assertFalse(result.reset)
        assertEquals(3, result.partitions.size)
    }

    @Test
    fun `firehose handoff failure surfaces as a readable EDL error`() {
        val session = EdlReadSession(
            loader = loader(),
            transport = VirtualSaharaTransport(loader()),
            firehoseTransport = { throw EdlException("模拟重连失败") },
            backupRoot = root,
            expectedSerial = "0799FF23",
            now = ::fixedClock,
        )
        val error = assertThrows(EdlException::class.java) { session.execute() }
        assertEquals(EdlException.CODE_READ_FAILED, error.code)
        assertTrue(error.message!!.contains("模拟重连失败"))
        val sessionDirectory = root.listFiles()!!.single { it.isDirectory }
        val receipt = JsonParser.parse(File(sessionDirectory, "receipt.json").readText()) as JsonValue.Obj
        assertFalse((receipt.values.getValue("ok") as JsonValue.Bool).value)
    }

    @Test
    fun `serial mismatch aborts the session before any loader upload`() {
        val sahara = VirtualSaharaTransport(loader())
        val error = assertThrows(EdlException::class.java) {
            session(sahara = sahara, expectedSerial = "AABBCCDD").execute()
        }
        assertTrue(error.message!!.contains("序列号不匹配"))
        assertTrue(sahara.loaderBytes().isEmpty())
    }

    private fun sha256(data: ByteArray): String =
        java.security.MessageDigest.getInstance("SHA-256").digest(data)
            .joinToString("") { byte -> "%02x".format(byte.toInt() and 0xFF) }
}
