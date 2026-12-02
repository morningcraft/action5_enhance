package dev.action5.workbench

import com.google.gson.JsonObject
import com.google.gson.JsonParser
import org.junit.After
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import java.io.File
import java.nio.charset.StandardCharsets
import java.nio.file.Files
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.TimeZone

/**
 * End-to-end JVM tests for the CP4 write session.
 *
 * The "device" is entirely virtual: [VirtualSaharaTransport] answers the
 * hardware-verified Sahara handshake and [VirtualFirehoseTransport] serves the
 * synthetic GPTs/partitions and accepts `<program>` commands.  The session
 * therefore exercises the real production orchestration — two-read backups,
 * D1 generation, empty-write self-test, read-back verification, ordered writes,
 * rollback and reset — without a phone or camera.
 */
class EdlWriteSessionTest {

    private lateinit var root: File

    @Before
    fun setUp() {
        root = Files.createTempDirectory("a5-edl-write-test").toFile()
    }

    @After
    fun tearDown() {
        root.deleteRecursively()
    }

    private fun fixedClock(): Date = SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss", Locale.US).apply {
        timeZone = TimeZone.getTimeZone("UTC")
    }.parse("2026-12-02T01:02:03")!!

    private fun loader(): ByteArray = fakePartitionBytes(50_000, seed = 3)

    private fun candidateAbl(): ByteArray = fakePartitionBytes(1_048_576, seed = 99)

    /**
     * Deterministic fake derivation for the orchestration tests: returns
     * [candidate] without needing the proprietary stock ABL fixture.  The real
     * [AblPatcher] derivation is covered by `AblPatcherTest`.
     */
    private fun fakeDeriver(
        candidate: ByteArray = candidateAbl(),
        sourceSlot: String = "abl_a",
    ): AblDeriver = AblDeriver { slots ->
        AblPatcher.Derivation(
            bytes = candidate,
            sourceSlot = sourceSlot,
            sourceSha256 = sha256Hex(slots[sourceSlot] ?: candidate),
            payloadSha256 = "7".repeat(64),
        )
    }

    private fun devinfo(flags: Pair<Int, Int>): ByteArray {
        val data = fakePartitionBytes(4096, seed = 11)
        "ANDROID-BOOT!".toByteArray(StandardCharsets.US_ASCII).copyInto(data, 0)
        data[0x10] = flags.first.toByte()
        data[0x18] = flags.second.toByte()
        return data
    }

    private fun partitions(
        devinfoFlags: Pair<Int, Int> = 0 to 0,
        ablA: ByteArray = candidateAbl(),
        ablB: ByteArray = fakePartitionBytes(1_048_576, seed = 13),
    ): LinkedHashMap<String, ByteArray> = linkedMapOf(
        "devinfo" to devinfo(devinfoFlags),
        "abl_a" to ablA,
        "abl_b" to ablB,
    )

    private fun session(
        firehose: VirtualFirehoseTransport,
        sahara: VirtualSaharaTransport = VirtualSaharaTransport(loader()),
        deriver: AblDeriver = fakeDeriver(),
        loader: ByteArray = loader(),
        expectedSerial: String? = "0123ABCD",
        resetEnabled: Boolean = true,
        logs: MutableList<String>? = null,
    ): EdlWriteSession = EdlWriteSession(
        loader = loader,
        transport = sahara,
        firehoseTransport = { firehose },
        writeRoot = root,
        expectedSerial = expectedSerial,
        logger = { line -> logs?.add(line) },
        now = ::fixedClock,
        resetEnabled = resetEnabled,
        ablDeriver = deriver,
    )

    private fun receiptOf(directory: String): JsonObject =
        JsonParser.parseString(File(directory, "receipt.json").readText()).asJsonObject

    private fun sessionDirectory(): File =
        root.listFiles()!!.single { file -> file.isDirectory }

    // -------------------------------------------------------------- full flow

    @Test
    fun `full write session backs up programs self-tests readback and resets`() {
        val candidate = candidateAbl()
        val parts = partitions(devinfoFlags = 0 to 0, ablA = candidate)
        val gpts = GptFixtures.buildPrimaryGpts()
        val sahara = VirtualSaharaTransport(loader())
        val firehose = VirtualFirehoseTransport(gpts, parts, programmable = true)
        val logs = ArrayList<String>()

        val result = session(firehose = firehose, sahara = sahara, logs = logs).execute()

        assertEquals("edl-write-20261202-010203", result.session)
        assertEquals(File(root, "edl-write-20261202-010203").absolutePath, result.directory)
        assertEquals("0123ABCD", result.targetSerial)
        assertEquals("0123ABCD", result.sahara.serial)
        assertEquals(2, result.sahara.version)
        assertEquals("UFS", result.configure["MemoryName"])
        assertEquals("1048576", result.configure["MaxPayloadSizeToTargetInBytes"])
        assertTrue(result.complete)
        assertTrue(result.reset)
        assertNull(result.rollback)

        // Backups are the twice-read original bytes.
        assertEquals(setOf("devinfo", "abl_a", "abl_b"), result.backup.keys)
        for ((name, origin) in parts) {
            assertEquals(origin.size.toLong(), result.backup.getValue(name).bytes)
            assertEquals(sha256Hex(origin), result.backup.getValue(name).sha256)
            assertEquals(4, result.backup.getValue(name).lun)
        }

        // D1 changed exactly the two unlock bytes.
        assertTrue(result.devinfo.generated)
        assertEquals("generated", result.devinfo.status)
        assertEquals(sha256Hex(parts.getValue("devinfo")), result.devinfo.beforeSha256)
        assertEquals(mapOf("0x10" to 0, "0x18" to 0), result.devinfo.flagsBefore)
        assertEquals(mapOf("0x10" to 1, "0x18" to 1), result.devinfo.flagsAfter)
        val generated = File(result.directory, "devinfo-minimal-unlocked.bin").readBytes()
        assertEquals(result.devinfo.afterSha256, sha256Hex(generated))
        assertEquals(generated.size, 4096)
        assertEquals(1, generated[0x10].toInt())
        assertEquals(1, generated[0x18].toInt())

        // The slot identical to the candidate is skipped.
        assertEquals(sha256Hex(candidate), result.abl.candidateSha256)
        assertTrue(result.abl.derived)
        assertEquals("abl_a", result.abl.sourceSlot)
        assertEquals(sha256Hex(parts.getValue("abl_a")), result.abl.sourceSha256)
        assertEquals("7".repeat(64), result.abl.payloadSha256)
        assertEquals(sha256Hex(candidate), result.abl.derivedSha256)
        assertEquals(listOf("abl_b"), result.abl.slotsWritten)
        assertEquals(listOf("abl_a"), result.abl.slotsUnchanged)

        // Every real write was read back.
        assertEquals(setOf("devinfo", "abl_b"), result.writes.keys)
        assertTrue(result.writes.values.all { write -> write.verified })
        assertEquals(result.devinfo.afterSha256, result.writes.getValue("devinfo").sha256)
        assertEquals(sha256Hex(candidate), result.writes.getValue("abl_b").sha256)

        // Virtual device now holds the written bytes; abl_a was never touched.
        assertArrayEquals(generated, firehose.currentBytes("devinfo"))
        assertArrayEquals(candidate, firehose.currentBytes("abl_b"))
        assertArrayEquals(parts.getValue("abl_a"), firehose.currentBytes("abl_a"))

        // Evidence files.
        val directory = File(result.directory)
        for (name in listOf("devinfo", "abl_a", "abl_b")) {
            assertArrayEquals(parts.getValue(name), File(directory, "$name.bin").readBytes())
        }
        for ((lun, raw) in gpts) {
            assertArrayEquals(raw, File(directory, "gpt_main$lun.bin").readBytes())
        }
        assertTrue(File(directory, "abl_b.self-test.after.bin").isFile)
        assertTrue(File(directory, "devinfo.after.bin").isFile)
        assertTrue(File(directory, "abl_b.after.bin").isFile)

        // Command sequence: configure, 6 GPT + 6 backup + 3 read-back reads,
        // 3 programs (self-test abl_b, devinfo, abl_b), one power reset.
        assertTrue(firehose.commands.all { FirehoseWriteGuard.isWriteAllowed(it) })
        assertEquals(1, firehose.commands.count { it.contains("<configure") })
        assertEquals(15, firehose.commands.count { it.contains("<read ") })
        assertEquals(3, firehose.commands.count { it.contains("<program ") })
        assertEquals(1, firehose.commands.count { it.contains("<power value=\"reset\"") })
        assertFalse(firehose.commands.any { it.contains("<erase") || it.contains("<patch") })

        val programStarts = firehose.commands
            .filter { it.contains("<program ") }
            .map { command -> Regex("start_sector=\"([0-9]+)\"").find(command)!!.groupValues[1].toLong() }
        // Empty-write self-test on abl_b, then devinfo, then the real abl_b write.
        assertEquals(listOf(190279L, 239752L, 190279L), programStarts)

        // Receipt mirrors the session state.
        val receipt = receiptOf(result.directory)
        assertTrue(receipt.get("ok").asBoolean)
        assertEquals("edl-write", receipt.get("mode").asString)
        val derivationReceipt = receipt.getAsJsonObject("candidate_abl")
        assertTrue(derivationReceipt.get("derived").asBoolean)
        assertEquals("abl_a", derivationReceipt.get("source_slot").asString)
        assertEquals(sha256Hex(parts.getValue("abl_a")), derivationReceipt.get("source_sha256").asString)
        assertEquals("7".repeat(64), derivationReceipt.get("payload_sha256").asString)
        assertEquals(sha256Hex(candidate), derivationReceipt.get("sha256").asString)
        assertEquals(sha256Hex(candidate), derivationReceipt.get("derived_sha256").asString)
        assertTrue(File(result.directory, "abl-derived.bin").isFile)
        assertArrayEquals(candidate, File(result.directory, "abl-derived.bin").readBytes())
        assertEquals(3, receipt.getAsJsonObject("backup").size())
        assertEquals(2, receipt.getAsJsonObject("writes").size())
        assertEquals(1, receipt.getAsJsonObject("self_test").size())
        val abl = receipt.getAsJsonObject("abl")
        assertEquals(1, abl.getAsJsonArray("slots_written").size())
        assertEquals("abl_b", abl.getAsJsonArray("slots_written")[0].asString)
        assertTrue(receipt.get("complete").asBoolean)
        assertTrue(receipt.get("reset").asBoolean)
        assertTrue(receipt.get("rollback").isJsonNull)

        assertTrue(logs.any { line -> line.contains("program-self-test-verified") })
        assertTrue(logs.any { line -> line.contains("EDL 写入完成") })

        // Sahara uploaded the exact loader; both transports are closed.
        assertArrayEquals(loader(), sahara.loaderBytes())
        assertTrue(sahara.closed)
        assertTrue(firehose.closed)
    }

    @Test
    fun `already unlocked devinfo is not written and no slot changes`() {
        val candidate = candidateAbl()
        val parts = partitions(
            devinfoFlags = 1 to 1,
            ablA = candidate,
            ablB = candidate,
        )
        val firehose = VirtualFirehoseTransport(
            GptFixtures.buildPrimaryGpts(),
            parts,
            programmable = true,
        )

        val result = session(firehose = firehose).execute()

        assertFalse(result.devinfo.generated)
        assertEquals("already-unlocked", result.devinfo.status)
        assertEquals(result.devinfo.beforeSha256, result.devinfo.afterSha256)
        assertEquals(emptyMap<String, EdlWriteVerification>(), result.writes)
        assertEquals(emptyList<String>(), result.abl.slotsWritten)
        assertEquals(listOf("abl_a", "abl_b"), result.abl.slotsUnchanged)
        assertTrue(result.complete)
        assertTrue(result.reset)

        // Only the empty-write self-test programmed abl_b.
        assertEquals(1, firehose.programCommands)
        assertArrayEquals(parts.getValue("devinfo"), firehose.currentBytes("devinfo"))
        assertFalse(File(result.directory, "devinfo-minimal-unlocked.bin").exists())
        val receipt = receiptOf(result.directory)
        assertFalse(receipt.getAsJsonObject("devinfo").get("generated").asBoolean)
        assertEquals(0, receipt.getAsJsonObject("writes").size())
    }

    @Test
    fun `mixed devinfo flags abort before any program command`() {
        val parts = partitions(devinfoFlags = 1 to 0)
        val firehose = VirtualFirehoseTransport(
            GptFixtures.buildPrimaryGpts(),
            parts,
            programmable = true,
        )

        val error = assertThrows(EdlException::class.java) {
            session(firehose = firehose).execute()
        }
        assertEquals(EdlException.CODE_WRITE_FAILED, error.code)
        assertTrue(error.message!!.contains("解锁标志组合异常"))
        assertEquals(0, firehose.programCommands)
        assertEquals(0, firehose.commands.count { it.contains("<program ") })
        // Nothing was programmed, but the loader is released with a best-effort reset.
        assertEquals(1, firehose.commands.count { it.contains("<power value=\"reset\"") })
        assertArrayEquals(parts.getValue("devinfo"), firehose.currentBytes("devinfo"))
        val receipt = receiptOf(sessionDirectory().absolutePath)
        assertFalse(receipt.get("ok").asBoolean)
        assertTrue(receipt.get("error").asString.contains("尚未执行任何 program 写入"))
        assertEquals(0, receipt.getAsJsonArray("program_attempts").size())
    }

    @Test
    fun `readback mismatch rolls back every attempted slot and marks the receipt`() {
        val parts = partitions(devinfoFlags = 1 to 1)
        val firehose = VirtualFirehoseTransport(
            GptFixtures.buildPrimaryGpts(),
            parts,
            programmable = true,
            corruptProgramAt = 2, // program #1 is the self-test, #2 the real abl_b
        )

        val error = assertThrows(EdlException::class.java) {
            session(firehose = firehose).execute()
        }
        assertTrue(error.message!!.contains("已回滚"))
        assertEquals(3, firehose.programCommands)
        assertArrayEquals(parts.getValue("abl_b"), firehose.currentBytes("abl_b"))
        assertArrayEquals(parts.getValue("abl_a"), firehose.currentBytes("abl_a"))

        val receipt = receiptOf(sessionDirectory().absolutePath)
        assertFalse(receipt.get("ok").asBoolean)
        assertTrue(receipt.get("error").asString.contains("已回滚"))
        val rollback = receipt.getAsJsonObject("rollback")
        assertEquals("abl_b", rollback.getAsJsonArray("restored")[0].asString)
        assertEquals(0, rollback.getAsJsonObject("errors").size())
        assertTrue(receipt.getAsJsonObject("rollback_writes").has("abl_b_rollback"))
        assertEquals(0, receipt.getAsJsonObject("writes").size())
        // The rollback succeeded, so Mac semantics still reset the loader.
        assertEquals(1, firehose.commands.count { it.contains("<power value=\"reset\"") })
        assertTrue(receipt.get("reset").asBoolean)
    }

    @Test
    fun `failed rollback keeps the loader and reports it`() {
        val parts = partitions(devinfoFlags = 1 to 1)
        val firehose = VirtualFirehoseTransport(
            GptFixtures.buildPrimaryGpts(),
            parts,
            programmable = true,
            failProgramFrom = 2, // the real write and every rollback attempt NAK
        )

        val error = assertThrows(EdlException::class.java) {
            session(firehose = firehose).execute()
        }
        assertTrue(error.message!!.contains("回滚失败"))
        assertTrue(error.message!!.contains("已保留 loader"))
        assertEquals(0, firehose.commands.count { it.contains("<power value=\"reset\"") })

        val receipt = receiptOf(sessionDirectory().absolutePath)
        assertFalse(receipt.get("ok").asBoolean)
        assertTrue(receipt.getAsJsonObject("rollback_errors").has("abl_b"))
        assertTrue(receipt.get("reset_skipped").asBoolean)
        assertFalse(receipt.get("reset").asBoolean)
        assertTrue(receipt.get("error").asString.contains("回滚失败"))
    }

    @Test
    fun `failed empty write self-test aborts before any real change`() {
        val parts = partitions(devinfoFlags = 0 to 0)
        val firehose = VirtualFirehoseTransport(
            GptFixtures.buildPrimaryGpts(),
            parts,
            programmable = true,
            failProgramAt = 1, // the self-test itself fails
        )

        val error = assertThrows(EdlException::class.java) {
            session(firehose = firehose).execute()
        }
        assertTrue(error.message!!.contains("已回滚"))
        assertEquals(2, firehose.programCommands) // self-test + its rollback
        assertArrayEquals(parts.getValue("devinfo"), firehose.currentBytes("devinfo"))
        assertArrayEquals(parts.getValue("abl_b"), firehose.currentBytes("abl_b"))

        val receipt = receiptOf(sessionDirectory().absolutePath)
        assertFalse(receipt.get("ok").asBoolean)
        assertEquals(0, receipt.getAsJsonObject("writes").size())
        assertEquals(0, receipt.getAsJsonObject("self_test").size())
        assertFalse(receipt.get("devinfo_program_attempted").asBoolean)
        // The D1 payload was generated locally but never sent to the device.
        assertTrue(File(sessionDirectory(), "devinfo-minimal-unlocked.bin").isFile)
    }

    @Test
    fun `reset failure after a verified write returns complete with reset false`() {
        val candidate = candidateAbl()
        val parts = partitions(devinfoFlags = 1 to 1, ablA = candidate, ablB = candidate)
        val firehose = VirtualFirehoseTransport(
            GptFixtures.buildPrimaryGpts(),
            parts,
            programmable = true,
            answerPower = false,
        )

        val result = session(firehose = firehose).execute()

        assertTrue(result.complete)
        assertFalse(result.reset)
        assertEquals(1, firehose.programCommands) // only the self-test
        val receipt = receiptOf(result.directory)
        assertTrue(receipt.get("ok").asBoolean)
        assertFalse(receipt.get("reset").asBoolean)
    }

    @Test
    fun `geometry violation aborts before any program command`() {
        // Move abl_b to LUN 3: boot geometry requires LUN 4.
        val gpts = GptFixtures.buildPrimaryGpts().toMutableMap()
        gpts[3] = GptFixtures.build(
            3,
            listOf(TestPartition("raw_a", 10, 50), TestPartition("abl_b", 190279, 256)),
        )
        gpts[4] = GptFixtures.build(
            5,
            listOf(
                TestPartition("boot_a", 1000, 512),
                TestPartition("devinfo", 239752, 1),
                TestPartition("abl_a", 66566, 256),
                TestPartition("xbl_a", 500, 64),
            ),
        )
        val firehose = VirtualFirehoseTransport(gpts, partitions(), programmable = true)

        val error = assertThrows(EdlException::class.java) {
            session(firehose = firehose).execute()
        }
        assertTrue(error.message!!.contains("不在 LUN 4"))
        assertEquals(0, firehose.programCommands)
        val receipt = receiptOf(sessionDirectory().absolutePath)
        assertFalse(receipt.get("ok").asBoolean)
        assertTrue(receipt.get("error").asString.contains("LUN 4"))
    }

    @Test
    fun `empty loader aborts before opening the device`() {
        val engine = session(
            firehose = VirtualFirehoseTransport(GptFixtures.buildPrimaryGpts(), partitions()),
            loader = ByteArray(0),
        )
        val error = assertThrows(EdlException::class.java) { engine.execute() }
        assertEquals(EdlException.CODE_MATERIAL_MISSING, error.code)
        assertTrue(error.message!!.contains("Firehose loader"))
        assertFalse(root.listFiles().orEmpty().any { file -> file.isDirectory })
    }

    @Test
    fun `non-stock ABL fails closed after backup without programming`() {
        // The real AblPatcher only accepts the pinned stock slot digest; the
        // synthetic partitions are not that image, so the session must abort
        // after the backup (read-only) and before any program command.
        val parts = partitions()
        val firehose = VirtualFirehoseTransport(
            GptFixtures.buildPrimaryGpts(),
            parts,
            programmable = true,
        )

        val error = assertThrows(EdlException::class.java) {
            session(
                firehose = firehose,
                deriver = AblDeriver { slots -> AblPatcher.deriveFromBootSlots(slots) },
            ).execute()
        }
        assertEquals(EdlException.CODE_STOCK_MISMATCH, error.code)
        assertTrue(error.message!!.contains("不是已知 stock 基线"))
        assertTrue(error.message!!.contains("尚未执行任何 program 写入"))
        assertEquals(0, firehose.programCommands)
        assertEquals(0, firehose.commands.count { it.contains("<program ") })
        // Backups were persisted before the derivation was attempted.
        val directory = sessionDirectory()
        for (name in listOf("devinfo", "abl_a", "abl_b")) {
            assertArrayEquals(parts.getValue(name), File(directory, "$name.bin").readBytes())
        }
        assertFalse(File(directory, "abl-derived.bin").exists())
        val receipt = receiptOf(directory.absolutePath)
        assertFalse(receipt.get("ok").asBoolean)
        assertTrue(receipt.get("error").asString.contains("stock 基线"))
        assertTrue(receipt.get("candidate_abl").isJsonNull)
        // Nothing was programmed, so the loader is released best-effort.
        assertEquals(1, firehose.commands.count { it.contains("<power value=\"reset\"") })
    }

    @Test
    fun `serial mismatch aborts before firehose`() {
        val firehose = VirtualFirehoseTransport(GptFixtures.buildPrimaryGpts(), partitions())
        val sahara = VirtualSaharaTransport(loader())
        val error = assertThrows(EdlException::class.java) {
            session(firehose = firehose, sahara = sahara, expectedSerial = "AABBCCDD").execute()
        }
        assertTrue(error.message!!.contains("序列号不匹配"))
        assertTrue(sahara.loaderBytes().isEmpty())
        assertTrue(firehose.commands.isEmpty())
    }
}
