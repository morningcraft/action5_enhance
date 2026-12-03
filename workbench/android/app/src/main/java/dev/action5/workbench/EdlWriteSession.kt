package dev.action5.workbench

import java.io.File
import java.security.MessageDigest
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.TimeZone

/**
 * CP4 Android EDL **write** session: minimal-unlock `devinfo`, the candidate
 * ABL derived from this device's own stock slot, empty-write self-test,
 * read-back verification, rollback and a normal reset.
 *
 * The ordering, guards and receipts are a Kotlin port of the hardware-tested
 * `foundation/prep/edl.py` `run_unlock` minimal-unlock route:
 *
 * 1. Sahara loader upload, Firehose UFS `configure`, six primary GPTs;
 * 2. `boot_geometry` must place `devinfo` (1 sector), `abl_a` and `abl_b`
 *    (256 sectors) on LUN 4 — anything else aborts before a program command;
 * 3. every boot partition is read twice and compared, then persisted;
 * 4. the candidate ABL is derived **on this device** from the stock `abl_a`
 *    (fallback `abl_b`) backup through [AblPatcher]; a slot that is not the
 *    pinned stock image aborts before any program command;
 * 5. D1 (`devinfo-minimal-unlocked.bin`) is generated from this device's own
 *    backup and must change exactly the two unlock bytes `0x10`/`0x18`;
 *    already-unlocked `(1,1)` is accepted without writing devinfo;
 * 6. an empty-write self-test programs `abl_b` with its **own current bytes**
 *    and verifies the read-back digest — this proves the program path before
 *    any real change;
 * 7. devinfo (only when generated) and every ABL slot whose bytes differ from
 *    the derived candidate are programmed and read back; matching slots are
 *    skipped;
 * 8. success ends with `<power value="reset"/>`; a failure restores every
 *    attempted slot in reverse order, then devinfo if it was attempted.
 *
 * Safety properties:
 *
 *  * commands and attribute names are code constants ([FirehoseWriteXml]);
 *    HTTP input cannot pick a Firehose command or a partition coordinate;
 *  * the only packaged material is the Firehose loader; the candidate ABL is
 *    derived from this device's own stock backup and structurally verified by
 *    [AblPatcher] before any program command (no pre-built ABL in the APK);
 *  * no `erase`, `patch`, `write` or userdata operation exists in this flow;
 *  * a failed rollback keeps the loader running (`reset` is not sent) so the
 *    device can be recovered explicitly.
 *
 * Everything here is plain Kotlin/JVM; [AndroidEdlWriteRunner] supplies the USB
 * transport and the packaged Firehose loader, and the [AblDeriver] is
 * injectable so `EdlWriteSessionTest` can exercise the complete flow against a
 * virtual programmable Firehose without the proprietary stock ABL fixture.
 */
object EdlWriteMaterial {
    /**
     * `devinfo` magic and the only two bytes the minimal unlock may change.
     *
     * The candidate ABL is no longer a packaged asset: [EdlWriteSession]
     * derives it from this device's own stock `abl_a`/`abl_b` backup through
     * [AblPatcher] (see `release/ABL_SELF_DERIVE_2026-12-02.md`).
     */
    const val DEVINFO_MAGIC = "ANDROID-BOOT!"
    const val DEVINFO_FLAG_UNLOCKED = 0x10
    const val DEVINFO_FLAG_CRITICAL = 0x18
}

private const val ABL_SECTORS = 256L

/** SHA-256 helper shared by the write session and its plan objects. */
internal fun sha256Hex(data: ByteArray): String {
    val digest = MessageDigest.getInstance("SHA-256").digest(data)
    return digest.joinToString("") { byte -> "%02x".format(byte.toInt() and 0xFF) }
}

/** The D1 decision for one device's backed-up `devinfo`. */
data class DevinfoPlan(
    val generated: Boolean,
    val status: String,
    val beforeSha256: String,
    val afterSha256: String,
    val flagsBefore: Map<String, Int>,
    val flagsAfter: Map<String, Int>,
    val payload: ByteArray?,
)

/**
 * Minimal-unlock devinfo rules, exactly as
 * `foundation/prep/edl.py::_minimal_unlock_devinfo`:
 *
 *  * 4096 bytes and the `ANDROID-BOOT!` magic are mandatory;
 *  * flags `(0x10, 0x18)` = `(1,1)` means already unlocked — devinfo is not
 *    written and the original digest stays both before/after;
 *  * flags `(0,0)` produces a copy with **only** those two bytes set to 1;
 *    any other changed byte is a bug and aborts;
 *  * any other flag combination aborts.
 */
object MinimalUnlockDevinfo {
    fun plan(origin: ByteArray): DevinfoPlan {
        if (origin.size != EdlConstants.SECTOR) {
            throw EdlException(
                "devinfo 备份长度异常: ${origin.size} 字节（预期 ${EdlConstants.SECTOR}）；已中止",
                EdlException.CODE_WRITE_FAILED,
            )
        }
        val magic = String(origin, 0, EdlWriteMaterial.DEVINFO_MAGIC.length, Charsets.US_ASCII)
        if (magic != EdlWriteMaterial.DEVINFO_MAGIC) {
            throw EdlException(
                "devinfo 魔数不是 ${EdlWriteMaterial.DEVINFO_MAGIC}；已中止，未写任何分区",
                EdlException.CODE_WRITE_FAILED,
            )
        }
        val before = sha256Hex(origin)
        val flags = intArrayOf(
            origin[EdlWriteMaterial.DEVINFO_FLAG_UNLOCKED].toInt() and 0xFF,
            origin[EdlWriteMaterial.DEVINFO_FLAG_CRITICAL].toInt() and 0xFF,
        )
        val flagsBefore = linkedMapOf("0x10" to flags[0], "0x18" to flags[1])
        if (flags[0] == 1 && flags[1] == 1) {
            return DevinfoPlan(
                generated = false,
                status = "already-unlocked",
                beforeSha256 = before,
                afterSha256 = before,
                flagsBefore = flagsBefore,
                flagsAfter = linkedMapOf("0x10" to 1, "0x18" to 1),
                payload = null,
            )
        }
        if (flags[0] != 0 || flags[1] != 0) {
            throw EdlException(
                "devinfo 解锁标志组合异常: 0x10=${flags[0]} 0x18=${flags[1]}" +
                    "（只允许 0,0 或 1,1）；已中止，未写任何分区",
                EdlException.CODE_WRITE_FAILED,
            )
        }
        val generated = origin.copyOf()
        generated[EdlWriteMaterial.DEVINFO_FLAG_UNLOCKED] = 1
        generated[EdlWriteMaterial.DEVINFO_FLAG_CRITICAL] = 1
        val changed = origin.indices.filter { index -> origin[index] != generated[index] }
        if (changed != listOf(EdlWriteMaterial.DEVINFO_FLAG_UNLOCKED, EdlWriteMaterial.DEVINFO_FLAG_CRITICAL)) {
            throw EdlException(
                "devinfo 生成会改动解锁标志之外的字节（$changed）；已中止，未写任何分区",
                EdlException.CODE_WRITE_FAILED,
            )
        }
        return DevinfoPlan(
            generated = true,
            status = "generated",
            beforeSha256 = before,
            afterSha256 = sha256Hex(generated),
            flagsBefore = flagsBefore,
            flagsAfter = linkedMapOf("0x10" to 1, "0x18" to 1),
            payload = generated,
        )
    }
}

/** Which ABL slots differ from the candidate (deterministic `abl_a` first). */
data class AblSlotPlan(
    val slotsToWrite: List<String>,
    val slotsUnchanged: List<String>,
)

object AblWritePlan {
    val SLOT_ORDER: List<String> = listOf("abl_a", "abl_b")

    fun plan(currentA: ByteArray, currentB: ByteArray, candidate: ByteArray): AblSlotPlan {
        if (candidate.size != AblPatcher.PARTITION_SIZE) {
            throw EdlException(
                "派生 ABL 大小异常: ${candidate.size} 字节（预期 ${AblPatcher.PARTITION_SIZE}）",
                EdlException.CODE_WRITE_FAILED,
            )
        }
        val toWrite = ArrayList<String>()
        val unchanged = ArrayList<String>()
        val current = linkedMapOf("abl_a" to currentA, "abl_b" to currentB)
        for (slot in SLOT_ORDER) {
            val bytes = current.getValue(slot)
            if (bytes.size.toLong() != ABL_SECTORS * EdlConstants.SECTOR) {
                throw EdlException(
                    "备份 $slot 长度异常: ${bytes.size} 字节；已中止，未写任何分区",
                    EdlException.CODE_WRITE_FAILED,
                )
            }
            if (bytes.contentEquals(candidate)) unchanged.add(slot) else toWrite.add(slot)
        }
        return AblSlotPlan(slotsToWrite = toWrite, slotsUnchanged = unchanged)
    }
}

// ----------------------------------------------------------------- result model

data class EdlWriteBackupEntry(
    val name: String,
    val lun: Int,
    val first: Long,
    val sectors: Long,
    val bytes: Long,
    val sha256: String,
)

data class EdlWriteVerification(
    val name: String,
    val bytes: Long,
    val sha256: String,
    val verified: Boolean,
    val seconds: Double,
)

/**
 * The ABL half of one write result.
 *
 * [derived] is always true for CP4-after-self-derivation: the image written to
 * both slots was derived at write time from this device's own stock backup.
 * [sourceSha256] is the stock slot digest, [payloadSha256] the patched
 * decompressed UEFI payload digest, [derivedSha256] the final 1 MiB image
 * digest (also kept as [candidateSha256] for receipt/HTTP compatibility).
 */
data class EdlAblOutcome(
    val candidateSha256: String,
    val derived: Boolean,
    val sourceSha256: String,
    val sourceSlot: String?,
    val payloadSha256: String,
    val derivedSha256: String,
    val slotsWritten: List<String>,
    val slotsUnchanged: List<String>,
)

data class EdlRollbackInfo(
    val attempted: List<String>,
    val restored: List<String>,
    val errors: Map<String, String>,
)

data class EdlWriteResult(
    val session: String,
    val directory: String,
    val targetSerial: String,
    val sahara: EdlSaharaInfo,
    val configure: Map<String, String>,
    val backup: Map<String, EdlWriteBackupEntry>,
    val devinfo: DevinfoPlan,
    val abl: EdlAblOutcome,
    val writes: Map<String, EdlWriteVerification>,
    val rollback: EdlRollbackInfo?,
    val reset: Boolean,
    val complete: Boolean,
)

/** One `POST /api/edl/write` request after HTTP-side confirmation checks. */
data class EdlWriteRequest(val serial: String)

/** What one write attempt produced; [Failure.status] is the contract HTTP status. */
sealed class EdlWriteOutcome {
    data class Success(val result: EdlWriteResult) : EdlWriteOutcome()

    data class Failure(val status: Int, val code: String, val message: String) : EdlWriteOutcome()

    companion object {
        fun failure(code: String, message: String): Failure =
            Failure(statusFor(code), code, message)

        fun statusFor(code: String): Int = when (code) {
            EdlException.CODE_NOT_READY,
            EdlException.CODE_USB_PERMISSION,
            EdlException.CODE_BUSY,
            -> 409
            else -> 400
        }
    }
}

/**
 * Supplies one explicit write session to the loopback server.
 *
 * The Android implementation is [AndroidEdlWriteRunner]; JVM tests inject a
 * fake so the HTTP validation and error mapping can be checked without a
 * phone.
 */
fun interface EdlWriteRunner {
    fun run(request: EdlWriteRequest): EdlWriteOutcome
}

// --------------------------------------------------------------------- session

class EdlWriteSession(
    private val loader: ByteArray,
    private val transport: BulkTransport,
    private val firehoseTransport: () -> BulkTransport,
    private val writeRoot: File,
    private val expectedSerial: String? = null,
    private val logger: (String) -> Unit = {},
    private val now: () -> Date = { Date() },
    private val configureRetries: Int = 4,
    private val configureDelayMs: Long = 1500L,
    private val resetEnabled: Boolean = true,
    private val ablDeriver: AblDeriver = AblDeriver.DEFAULT,
) {

    /** Last session directory, exposed only for exporting the receipt after a failure. */
    @Volatile
    var currentDirectory: File? = null
        private set

    fun execute(): EdlWriteResult {
        assertMaterials()
        val sessionName = sessionName()
        val directory = createSessionDirectory(sessionName)
        currentDirectory = directory
        val startedAt = System.currentTimeMillis()
        var sahara = EdlSaharaInfo("", 0)
        var configure: Map<String, String> = emptyMap()
        val gpts = LinkedHashMap<Int, ByteArray>()
        val extents = LinkedHashMap<String, GptExtent>()
        val origin = LinkedHashMap<String, ByteArray>()
        val backup = LinkedHashMap<String, EdlWriteBackupEntry>()
        var devinfoPlan: DevinfoPlan? = null
        val writes = LinkedHashMap<String, EdlWriteVerification>()
        val selfTest = LinkedHashMap<String, EdlWriteVerification>()
        val rollbackWrites = LinkedHashMap<String, EdlWriteVerification>()
        val programAttempts = ArrayList<String>()
        var devinfoAttempted = false
        var ablOutcome: EdlAblOutcome? = null
        var rollback: EdlRollbackInfo? = null
        var reset = false
        var resetSkipped = false
        var derivation: AblPatcher.Derivation? = null
        var firehose: FirehoseWriteSession? = null
        var activeTransport: BulkTransport = transport
        val stages = ArrayList<Map<String, Any?>>()

        fun verificationMap(entry: EdlWriteVerification): Map<String, Any?> = linkedMapOf(
            "bytes" to entry.bytes,
            "sha256" to entry.sha256,
            "verified" to entry.verified,
            "seconds" to entry.seconds,
        )

        fun persist(ok: Boolean?, error: String?, complete: Boolean?, resetValue: Boolean) {
            val gptReport = try {
                Gpt.mergeForReport(gpts).mapValues { (_, extent) ->
                    linkedMapOf<String, Any?>(
                        "lun" to extent.lun,
                        "first" to extent.first,
                        "sectors" to extent.sectors,
                    )
                }
            } catch (_: Exception) {
                emptyMap<String, Any?>()
            }
            val geometry = extents.mapValues { (_, extent) ->
                listOf(extent.lun, extent.first, extent.sectors)
            }
            val plan = devinfoPlan
            val abl = ablOutcome
            val receipt = jsonObject(
                linkedMapOf(
                    "schema" to 2,
                    "mode" to "edl-write",
                    "session" to sessionName,
                    "directory" to directory.absolutePath,
                    "started_at" to iso(startedAt),
                    "finished_at" to if (complete != null) iso(System.currentTimeMillis()) else null,
                    "target" to linkedMapOf<String, Any?>(
                        "serial" to (sahara.serial.ifEmpty { expectedSerial.orEmpty() }),
                    ),
                    "candidate_abl" to derivation?.let { value ->
                        linkedMapOf<String, Any?>(
                            "derived" to true,
                            "source_slot" to value.sourceSlot,
                            "source_sha256" to value.sourceSha256,
                            "payload_sha256" to value.payloadSha256,
                            "derived_sha256" to value.derivedSha256,
                            "sha256" to value.derivedSha256,
                            "bytes" to value.bytes.size,
                            "lzma_stream_size" to value.lzmaStreamSize,
                            "fv_checksum" to value.fvChecksum,
                            "ffs_header_checksum" to value.ffsHeaderChecksum,
                            "sha384_ph1" to value.sha384Ph1,
                            "ph2_hash_entry_offsets" to value.ph2HashEntryOffsets,
                            "reference_image_sha256" to AblPatcher.REFERENCE_DERIVED_SHA256,
                            "matches_reference_image" to value.matchesReferenceImage,
                            "elapsed_ms" to value.elapsedMs,
                        )
                    },
                    "sahara" to linkedMapOf<String, Any?>(
                        "serial" to sahara.serial,
                        "version" to sahara.version,
                    ),
                    "configure" to configure,
                    "gpt" to linkedMapOf<String, Any?>(
                        "luns" to gpts.size,
                        "partitions" to gptReport,
                    ),
                    "geometry" to geometry,
                    "backup" to backup.mapValues { (_, entry) ->
                        linkedMapOf<String, Any?>(
                            "lun" to entry.lun,
                            "first" to entry.first,
                            "sectors" to entry.sectors,
                            "bytes" to entry.bytes,
                            "sha256" to entry.sha256,
                            "twice" to true,
                        )
                    },
                    "devinfo" to plan?.let { value ->
                        linkedMapOf<String, Any?>(
                            "before_sha256" to value.beforeSha256,
                            "after_sha256" to value.afterSha256,
                            "flags_before" to value.flagsBefore,
                            "flags_after" to value.flagsAfter,
                            "generated" to value.generated,
                            "status" to value.status,
                        )
                    },
                    "abl" to abl?.let { value ->
                        linkedMapOf<String, Any?>(
                            "derived" to value.derived,
                            "source_slot" to value.sourceSlot,
                            "source_sha256" to value.sourceSha256,
                            "payload_sha256" to value.payloadSha256,
                            "derived_sha256" to value.derivedSha256,
                            "candidate_sha256" to value.candidateSha256,
                            "slots_written" to value.slotsWritten,
                            "slots_unchanged" to value.slotsUnchanged,
                        )
                    },
                    "self_test" to selfTest.mapValues { (_, entry) -> verificationMap(entry) },
                    "writes" to writes.mapValues { (_, entry) -> verificationMap(entry) },
                    "rollback_writes" to rollbackWrites.mapValues { (_, entry) -> verificationMap(entry) },
                    "program_attempts" to programAttempts,
                    "devinfo_program_attempted" to devinfoAttempted,
                    "rollback" to rollback?.let { value ->
                        linkedMapOf<String, Any?>(
                            "attempted" to value.attempted,
                            "restored" to value.restored,
                            "errors" to value.errors,
                        )
                    },
                    "rollback_errors" to rollback?.errors,
                    "reset" to resetValue,
                    "reset_skipped" to resetSkipped,
                    "complete" to complete,
                    "ok" to ok,
                    "error" to error,
                    "stages" to stages,
                ),
            )
            runCatching {
                File(directory, "receipt.json").writeText(receipt.render(), Charsets.UTF_8)
            }
        }

        fun stage(name: String, detail: Any? = null) {
            val elapsed = (System.currentTimeMillis() - startedAt) / 1000.0
            stages.add(
                linkedMapOf(
                    "stage" to name,
                    "at" to String.format(Locale.US, "%.2f", elapsed),
                    "detail" to detail,
                ),
            )
            logger(
                String.format(
                    Locale.US,
                    "[%7.2fs] %s%s",
                    elapsed,
                    name,
                    if (detail != null) ": $detail" else "",
                ),
            )
            persist(ok = null, error = null, complete = null, resetValue = reset)
        }

        /**
         * Program [data], read the extent back and require [expectedSha256].
         *
         * The caller records the attempt **before** calling this so a transport
         * failure still triggers the rollback for that slot.
         */
        fun writeAndVerify(
            fh: FirehoseWriteSession,
            extent: GptExtent,
            data: ByteArray,
            expectedSha256: String,
            label: String,
            target: MutableMap<String, EdlWriteVerification>,
            fileLabel: String,
        ): EdlWriteVerification {
            val writeStarted = System.currentTimeMillis()
            fh.program(extent.lun, extent.first, extent.sectors, data, label)
            val written = fh.read(extent.lun, extent.first, extent.sectors)
            val actual = sha256Hex(written)
            if (actual != expectedSha256) {
                throw EdlException(
                    "回读校验失败: $label（期望 $expectedSha256，实际 $actual）；已中止",
                    EdlException.CODE_WRITE_FAILED,
                )
            }
            writeBytes(File(directory, "$fileLabel.after.bin"), written)
            val verification = EdlWriteVerification(
                name = label,
                bytes = written.size.toLong(),
                sha256 = expectedSha256,
                verified = true,
                seconds = (System.currentTimeMillis() - writeStarted) / 1000.0,
            )
            target[label] = verification
            stage("write-verified", "$label sha256=$expectedSha256")
            return verification
        }

        try {
            stage("write-start", "loader_bytes=${loader.size} candidate=derived-from-device")
            val identity = SaharaSession(BulkChannel(transport), loader, logger).run(expectedSerial)
            sahara = EdlSaharaInfo(
                serial = identity.serial.ifEmpty { expectedSerial.orEmpty() },
                version = identity.version,
            )
            stage("sahara-loader-uploaded", "serial=${sahara.serial} version=${sahara.version}")

            // 1. Firehose transport + UFS configure.
            stage("firehose-transport-wait")
            activeTransport = firehoseTransport()
            val fh = FirehoseWriteSession(BulkChannel(activeTransport), logger)
            firehose = fh
            stage("firehose-transport-ready")
            fh.drainStartup()
            stage("firehose-startup-drained")
            configure = fh.configure(retries = configureRetries, delayMs = configureDelayMs)
            stage("firehose-configured", configure)

            // 2. GPTs and geometry before anything is programmed.
            for ((lun, sectors) in EdlConstants.GPT_LUNS) {
                stage("gpt-read-start", "lun=$lun sectors=$sectors")
                val raw = fh.read(lun, 0, sectors)
                Gpt.parse(raw)
                gpts[lun] = raw
                writeBytes(File(directory, "gpt_main$lun.bin"), raw)
                stage("gpt-read-ok", "lun=$lun bytes=${raw.size}")
            }
            extents.putAll(Gpt.bootGeometry(gpts))
            stage(
                "geometry-validated",
                extents.entries.joinToString(", ") { (name, extent) ->
                    "$name=LUN${extent.lun}@${extent.first}+${extent.sectors}"
                },
            )

            // 3. Two reads per boot partition, compared and persisted.
            for (name in EdlConstants.BOOT_PARTITIONS.keys) {
                val extent = extents.getValue(name)
                stage("backup-read-first", "name=$name")
                val first = fh.read(extent.lun, extent.first, extent.sectors)
                stage("backup-read-second", "name=$name")
                val second = fh.read(extent.lun, extent.first, extent.sectors)
                if (!first.contentEquals(second)) {
                    throw EdlException("两次读取不一致，备份未落盘: $name；已中止")
                }
                writeBytes(File(directory, "$name.bin"), first)
                origin[name] = first
                backup[name] = EdlWriteBackupEntry(
                    name = name,
                    lun = extent.lun,
                    first = extent.first,
                    sectors = extent.sectors,
                    bytes = first.size.toLong(),
                    sha256 = sha256Hex(first),
                )
                stage("backup-verified", "$name sha256=${backup.getValue(name).sha256}")
            }

            // 4. Derive the candidate ABL from this device's own stock boot
            //    slot (abl_a preferred, then abl_b).  Fail-closed: a slot that
            //    is not the verified stock image aborts here, after the backup
            //    but before any program command.
            stage(
                "abl-derive-start",
                origin.entries.joinToString(", ") { (name, bytes) ->
                    "$name sha256=${sha256Hex(bytes)}"
                },
            )
            val derivedAbl = ablDeriver.derive(origin)
            derivation = derivedAbl
            writeBytes(File(directory, "abl-derived.bin"), derivedAbl.bytes)
            stage(
                "abl-derived",
                "source=${derivedAbl.sourceSlot} source_sha256=${derivedAbl.sourceSha256} " +
                    "payload_sha256=${derivedAbl.payloadSha256} " +
                    "derived_sha256=${derivedAbl.derivedSha256} " +
                    "lzma=${derivedAbl.lzmaStreamSize}B ${derivedAbl.elapsedMs}ms",
            )

            // 5. D1 from this device's own devinfo, before any program command.
            val plan = MinimalUnlockDevinfo.plan(origin.getValue("devinfo"))
            devinfoPlan = plan
            if (plan.generated) {
                writeBytes(File(directory, "devinfo-minimal-unlocked.bin"), plan.payload!!)
            }
            stage("devinfo-minimal-validated", plan.status)

            // 6. Empty-write self-test: program abl_b with its current bytes.
            programAttempts.add("abl_b")
            stage("abl-self-test-attempt", "abl_b")
            val self = writeAndVerify(
                fh = fh,
                extent = extents.getValue("abl_b"),
                data = origin.getValue("abl_b"),
                expectedSha256 = backup.getValue("abl_b").sha256,
                label = "abl_b",
                target = selfTest,
                fileLabel = "abl_b.self-test",
            )
            stage("program-self-test-verified", "abl_b sha256=${self.sha256}")

            // 7. devinfo (only when the D1 plan generated a payload).
            if (plan.generated) {
                devinfoAttempted = true
                stage("devinfo-program-attempt", plan.afterSha256)
                val devinfo = writeAndVerify(
                    fh = fh,
                    extent = extents.getValue("devinfo"),
                    data = plan.payload!!,
                    expectedSha256 = plan.afterSha256,
                    label = "devinfo",
                    target = writes,
                    fileLabel = "devinfo",
                )
                stage("devinfo-unlocked", devinfo.sha256)
            } else {
                stage("devinfo-already-unlocked", plan.beforeSha256)
            }

            // 8. Only ABL slots whose bytes differ from the derived candidate.
            val slotPlan = AblWritePlan.plan(
                origin.getValue("abl_a"),
                origin.getValue("abl_b"),
                derivedAbl.bytes,
            )
            ablOutcome = EdlAblOutcome(
                candidateSha256 = derivedAbl.derivedSha256,
                derived = true,
                sourceSha256 = derivedAbl.sourceSha256,
                sourceSlot = derivedAbl.sourceSlot,
                payloadSha256 = derivedAbl.payloadSha256,
                derivedSha256 = derivedAbl.derivedSha256,
                slotsWritten = slotPlan.slotsToWrite,
                slotsUnchanged = slotPlan.slotsUnchanged,
            )
            for (slot in AblWritePlan.SLOT_ORDER) {
                if (slot !in slotPlan.slotsToWrite) {
                    stage("abl-unchanged", slot)
                    continue
                }
                programAttempts.add(slot)
                stage("abl-program-attempt", slot)
                val verification = writeAndVerify(
                    fh = fh,
                    extent = extents.getValue(slot),
                    data = derivedAbl.bytes,
                    expectedSha256 = derivedAbl.derivedSha256,
                    label = slot,
                    target = writes,
                    fileLabel = slot,
                )
                stage("abl-written", "$slot sha256=${verification.sha256}")
            }

            // 9. Normal reset only after every write verified.
            if (resetEnabled) {
                try {
                    reset = fh.reset()
                    stage("reset-requested", "ack=$reset")
                } catch (error: Exception) {
                    reset = false
                    logger("Firehose power reset 失败（写入与回读已成功）：${error.message}")
                    stage("reset-failed", error.message)
                }
            } else {
                resetSkipped = true
                stage("reset-skipped", "no-reset requested")
            }

            val result = EdlWriteResult(
                session = sessionName,
                directory = directory.absolutePath,
                targetSerial = sahara.serial.ifEmpty { expectedSerial.orEmpty() },
                sahara = sahara,
                configure = configure,
                backup = backup,
                devinfo = plan,
                abl = ablOutcome,
                writes = writes,
                rollback = null,
                reset = reset,
                complete = true,
            )
            persist(ok = true, error = null, complete = true, resetValue = reset)
            logger("EDL 写入完成：${writes.keys} 已回读校验（reset=$reset）")
            return result
        } catch (error: Exception) {
            val failure = when (error) {
                is EdlException -> error
                is InterruptedException -> EdlException("EDL 写入会话被中断", EdlException.CODE_WRITE_FAILED)
                else -> EdlException(
                    "EDL 写入失败: ${error.message ?: error.javaClass.simpleName}",
                    EdlException.CODE_WRITE_FAILED,
                )
            }
            logger("EDL 写入失败：${failure.message}")
            stage("failed", failure.message)

            val fh = firehose
            if (fh != null) {
                // Restore every slot that received a program command, in reverse
                // last-touch order, then devinfo if it was attempted. Attempts
                // are recorded before the command, so a transport failure after
                // a partial write is still covered.
                val attemptedSlots = programAttempts.distinct().reversed()
                if (attemptedSlots.isNotEmpty() || devinfoAttempted) {
                    val attempted = ArrayList<String>()
                    val restored = ArrayList<String>()
                    val errors = LinkedHashMap<String, String>()
                    for (slot in attemptedSlots) {
                        attempted.add(slot)
                        try {
                            writeAndVerify(
                                fh = fh,
                                extent = extents.getValue(slot),
                                data = origin.getValue(slot),
                                expectedSha256 = backup.getValue(slot).sha256,
                                label = "${slot}_rollback",
                                target = rollbackWrites,
                                fileLabel = "$slot.rollback",
                            )
                            restored.add(slot)
                            stage("abl-rollback-ok", slot)
                        } catch (rollbackError: Exception) {
                            errors[slot] = rollbackError.message ?: rollbackError.javaClass.simpleName
                            stage(
                                "abl-rollback-failed",
                                linkedMapOf("slot" to slot, "error" to errors.getValue(slot)),
                            )
                        }
                    }
                    if (devinfoAttempted) {
                        attempted.add("devinfo")
                        try {
                            writeAndVerify(
                                fh = fh,
                                extent = extents.getValue("devinfo"),
                                data = origin.getValue("devinfo"),
                                expectedSha256 = backup.getValue("devinfo").sha256,
                                label = "devinfo_rollback",
                                target = rollbackWrites,
                                fileLabel = "devinfo.rollback",
                            )
                            restored.add("devinfo")
                            stage("devinfo-rollback-ok")
                        } catch (rollbackError: Exception) {
                            errors["devinfo"] = rollbackError.message
                                ?: rollbackError.javaClass.simpleName
                            stage(
                                "devinfo-rollback-failed",
                                linkedMapOf("error" to errors.getValue("devinfo")),
                            )
                        }
                    }
                    rollback = EdlRollbackInfo(
                        attempted = attempted,
                        restored = restored,
                        errors = errors,
                    )
                }

                val rollbackComplete = rollback == null || rollback!!.errors.isEmpty()
                val programmedSomething =
                    programAttempts.isNotEmpty() || devinfoAttempted || writes.isNotEmpty()
                if (!rollbackComplete) {
                    // Keep the loader for explicit recovery: a reset would hide
                    // that the device is in an unknown state.
                    resetSkipped = true
                    stage("loader-retained", "回滚失败；不发送 reset，保持 loader 便于恢复")
                } else if (resetEnabled && programmedSomething) {
                    // Mac semantics: after a successful rollback, reset only if
                    // something was actually programmed.
                    try {
                        reset = fh.reset()
                        stage("reset-requested", "ack=$reset")
                    } catch (resetError: Exception) {
                        reset = false
                        resetSkipped = true
                        logger("失败回滚后的 power reset 也失败：${resetError.message}")
                        stage("reset-failed", resetError.message)
                    }
                } else if (resetEnabled) {
                    // Nothing was programmed (failure during GPT/backup/D1):
                    // best-effort reset so the camera does not stay in 9008.
                    try {
                        reset = fh.reset()
                        stage("reset-requested", "ack=$reset")
                    } catch (resetError: Exception) {
                        reset = false
                        resetSkipped = true
                        logger("失败后的 power reset 也失败：${resetError.message}")
                        stage("reset-failed", resetError.message)
                    }
                }
            }

            val detail = when {
                rollback == null -> "；尚未执行任何 program 写入"
                rollback!!.errors.isEmpty() -> "；已回滚所有已尝试分区的原字节"
                else -> "；回滚失败，已保留 loader 等待恢复"
            }
            val message = "${failure.message}$detail"
            persist(ok = false, error = message, complete = false, resetValue = reset)
            val finalCode = when (failure.code) {
                EdlException.CODE_MATERIAL_MISSING,
                EdlException.CODE_STOCK_MISMATCH,
                -> failure.code
                else -> EdlException.CODE_WRITE_FAILED
            }
            throw EdlException(message, finalCode)
        } finally {
            runCatching { activeTransport.close() }
            if (activeTransport !== transport) runCatching { transport.close() }
        }
    }

    // ------------------------------------------------------------- material

    /**
     * Verify the only remaining packaged material (the Firehose loader) before
     * any USB access.  The candidate ABL is derived at write time from the
     * device's own backups and is validated by [AblPatcher] before any program
     * command (see `execute`).
     */
    private fun assertMaterials() {
        if (loader.isEmpty()) {
            throw EdlException(
                "应用内没有 Firehose loader；写入需要 RedMagicCommon_8Gen2_devprg 打包进 assets/edl/。",
                EdlException.CODE_MATERIAL_MISSING,
            )
        }
    }

    // ------------------------------------------------------------ filesystem

    private fun sessionName(): String = try {
        "edl-write-" + timestampFormat().format(now())
    } catch (_: Exception) {
        "edl-write-session"
    }

    private fun iso(milliseconds: Long): String =
        SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss'Z'", Locale.US).apply {
            timeZone = TimeZone.getTimeZone("UTC")
        }.format(Date(milliseconds))

    private fun timestampFormat(): SimpleDateFormat =
        SimpleDateFormat("yyyyMMdd-HHmmss", Locale.US).apply {
            timeZone = TimeZone.getTimeZone("UTC")
        }

    private fun createSessionDirectory(sessionName: String): File {
        if (!writeRoot.isDirectory && !writeRoot.mkdirs()) {
            throw EdlException(
                "无法创建 EDL 写入根目录: ${writeRoot.absolutePath}",
                EdlException.CODE_WRITE_FAILED,
            )
        }
        for (suffix in 1..99) {
            val name = if (suffix == 1) sessionName else "$sessionName-$suffix"
            val directory = File(writeRoot, name)
            if (directory.exists()) continue
            if (directory.mkdirs()) return directory
            throw EdlException(
                "无法创建 EDL 写入会话目录: ${directory.absolutePath}",
                EdlException.CODE_WRITE_FAILED,
            )
        }
        throw EdlException("EDL 写入会话目录重名过多: $sessionName", EdlException.CODE_WRITE_FAILED)
    }

    private fun writeBytes(file: File, data: ByteArray) {
        try {
            file.writeBytes(data)
        } catch (error: Exception) {
            throw EdlException(
                "写入会话文件失败 ${file.name}: ${error.message ?: error.javaClass.simpleName}",
                EdlException.CODE_WRITE_FAILED,
            )
        }
    }
}
