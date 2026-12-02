package dev.action5.workbench

import java.io.File
import java.security.MessageDigest
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.TimeZone

/**
 * Result models for the Android read-only EDL session and the small interface
 * the loopback server consumes.
 *
 * Everything in this file is plain Kotlin/JVM: the Android USB Host bridge
 * ([AndroidEdlReadRunner]) only supplies a [BulkTransport] factory and the
 * backup directory, so the full session can be exercised with scripted USB
 * transports in `EdlReadSessionTest`.
 */
data class EdlSaharaInfo(val serial: String, val version: Int)

data class EdlGptPartitionInfo(val lun: Int, val first: Long, val sectors: Long)

data class EdlPartitionBackup(
    val name: String,
    val lun: Int,
    val first: Long,
    val sectors: Long,
    val bytes: Long,
    val sha256: String,
)

data class EdlReadResult(
    val session: String,
    val sahara: EdlSaharaInfo,
    val configure: Map<String, String>,
    val directory: String,
    val lunCount: Int,
    val gptPartitions: Map<String, EdlGptPartitionInfo>,
    val partitions: List<EdlPartitionBackup>,
    val reset: Boolean,
)

/** What one `POST /api/edl/read` attempt produced. */
sealed class EdlReadOutcome {
    data class Success(val result: EdlReadResult) : EdlReadOutcome()

    data class Failure(val status: Int, val code: String, val message: String) : EdlReadOutcome()

    companion object {
        fun failure(code: String, message: String): Failure =
            Failure(statusFor(code), code, message)

        /** Contract-facing HTTP status: state conflicts are 409, protocol failures 400. */
        fun statusFor(code: String): Int = when (code) {
            EdlException.CODE_NOT_READY, EdlException.CODE_USB_PERMISSION -> 409
            else -> 400
        }
    }
}

/**
 * Supplies one read-only EDL session to the loopback server.
 *
 * The Android implementation is [AndroidEdlReadRunner]; JVM tests inject a fake
 * so the HTTP shape and error mapping can be checked without a phone.
 */
fun interface EdlReadRunner {
    fun run(): EdlReadOutcome
}

/**
 * One complete read-only Sahara/Firehose session.
 *
 * Sequence (the hardware-verified `foundation/prep/edl.py` flow, minus every
 * write step):
 *
 * 1. Sahara HELLO -> COMMAND mode -> serial -> second HELLO -> loader upload;
 * 2. wait for the Firehose transport ([firehoseTransport]);
 * 3. startup drain -> `configure` (must confirm UFS) -> six primary GPTs;
 * 4. validate `devinfo`/`abl_a`/`abl_b` geometry on LUN 4;
 * 5. read each boot partition **twice**, compare, then persist and SHA-256;
 * 6. `<power value="reset"/>` so the camera leaves 9008.
 *
 * No Firehose write/program command exists in this class's call graph; the
 * transport is only reachable through [FirehoseSession], which re-checks a
 * read-only command whitelist on every write.
 */
class EdlReadSession(
    private val loader: ByteArray,
    private val transport: BulkTransport,
    private val firehoseTransport: () -> BulkTransport,
    private val backupRoot: File,
    private val expectedSerial: String? = null,
    private val logger: (String) -> Unit = {},
    private val now: () -> Date = { Date() },
    private val configureRetries: Int = 4,
    private val configureDelayMs: Long = 1500L,
) {
    private val stages = ArrayList<Map<String, Any?>>()
    private val startedAt = System.currentTimeMillis()

    fun execute(): EdlReadResult {
        val sessionName = sessionName()
        val directory = createSessionDirectory(sessionName)
        var sahara = EdlSaharaInfo("", 0)
        var configure: Map<String, String> = emptyMap()
        var gpts = LinkedHashMap<Int, ByteArray>()
        val partitions = ArrayList<EdlPartitionBackup>()
        var firehose: FirehoseSession? = null
        var activeTransport: BulkTransport = transport
        var reset = false

        fun stage(name: String, detail: Any? = null) {
            val elapsed = (System.currentTimeMillis() - startedAt) / 1000.0
            stages.add(
                linkedMapOf(
                    "stage" to name,
                    "at" to String.format(Locale.US, "%.2f", elapsed),
                    "detail" to detail,
                ),
            )
            logger(String.format(Locale.US, "[%7.2fs] %s%s", elapsed, name, if (detail != null) ": $detail" else ""))
            writeReceipt(
                directory = directory,
                sessionName = sessionName,
                sahara = sahara,
                configure = configure,
                gpts = gpts,
                partitions = partitions,
                reset = reset,
                ok = null,
                error = null,
            )
        }

        try {
            stage("sahara-start")
            val identity = SaharaSession(BulkChannel(transport), loader, logger).run(expectedSerial)
            sahara = EdlSaharaInfo(serial = identity.serial, version = identity.version)
            stage("sahara-loader-uploaded", "serial=${identity.serial} version=${identity.version}")

            stage("firehose-transport-wait")
            activeTransport = firehoseTransport()
            firehose = FirehoseSession(BulkChannel(activeTransport), logger)
            stage("firehose-transport-ready")

            firehose.drainStartup()
            stage("firehose-startup-drained")

            configure = firehose.configure(retries = configureRetries, delayMs = configureDelayMs)
            stage("firehose-configured", configure)

            gpts = LinkedHashMap()
            for ((lun, sectors) in EdlConstants.GPT_LUNS) {
                stage("gpt-read-start", "lun=$lun sectors=$sectors")
                val raw = firehose.read(lun, 0, sectors)
                Gpt.parse(raw)
                gpts[lun] = raw
                writeBytes(File(directory, "gpt_main$lun.bin"), raw)
                stage("gpt-read-ok", "lun=$lun bytes=${raw.size}")
            }

            val extents = Gpt.bootGeometry(gpts)
            stage(
                "geometry-validated",
                extents.entries.joinToString(", ") { (name, extent) ->
                    "$name=LUN${extent.lun}@${extent.first}+${extent.sectors}"
                },
            )

            for (name in EdlConstants.BOOT_PARTITIONS.keys) {
                val extent = extents.getValue(name)
                stage("backup-read-first", "name=$name")
                val first = firehose.read(extent.lun, extent.first, extent.sectors)
                stage("backup-read-second", "name=$name")
                val second = firehose.read(extent.lun, extent.first, extent.sectors)
                if (!first.contentEquals(second)) {
                    throw EdlException("两次读取不一致，备份未落盘: $name")
                }
                val file = File(directory, "$name.bin")
                writeBytes(file, first)
                val digest = sha256(first)
                partitions.add(
                    EdlPartitionBackup(
                        name = name,
                        lun = extent.lun,
                        first = extent.first,
                        sectors = extent.sectors,
                        bytes = first.size.toLong(),
                        sha256 = digest,
                    ),
                )
                stage("backup-verified", "$name sha256=$digest bytes=${first.size}")
            }

            try {
                reset = firehose.reset()
                stage("reset-requested", "ack=$reset")
            } catch (error: Exception) {
                // A failed reset is not a failed read.
                reset = false
                logger("Firehose power reset 失败（读取结果仍有效）：${error.message}")
                stage("reset-failed", error.message)
            }

            val result = EdlReadResult(
                session = sessionName,
                sahara = sahara,
                configure = configure,
                directory = directory.absolutePath,
                lunCount = gpts.size,
                gptPartitions = Gpt.mergeForReport(gpts).mapValues { (_, extent) ->
                    EdlGptPartitionInfo(lun = extent.lun, first = extent.first, sectors = extent.sectors)
                },
                partitions = partitions,
                reset = reset,
            )
            writeReceipt(
                directory = directory,
                sessionName = sessionName,
                sahara = sahara,
                configure = configure,
                gpts = gpts,
                partitions = partitions,
                reset = reset,
                ok = true,
                error = null,
            )
            logger("EDL 只读读取完成（reset=$reset）")
            return result
        } catch (error: Exception) {
            val failure = when (error) {
                is EdlException -> error
                is InterruptedException -> EdlException("EDL 会话被中断")
                else -> EdlException("EDL 只读读取失败: ${error.message ?: error.javaClass.simpleName}")
            }
            logger("EDL 只读读取失败：${failure.message}")
            // Best effort: send the normal reset if the loader is still responsive
            // and no raw read is in flight, so the camera is not left in 9008.
            val current = firehose
            if (current != null && current.resetAllowed) {
                try {
                    val ack = current.reset()
                    logger("失败后 power reset: ack=$ack")
                } catch (resetError: Exception) {
                    logger("失败后 power reset 也失败：${resetError.message}")
                }
            }
            writeReceipt(
                directory = directory,
                sessionName = sessionName,
                sahara = sahara,
                configure = configure,
                gpts = gpts,
                partitions = partitions,
                reset = reset,
                ok = false,
                error = failure.message,
            )
            throw failure
        } finally {
            runCatching { activeTransport.close() }
            // When the Firehose handoff re-enumerates, the factory replaces the
            // initial Sahara transport; close both exactly once.
            if (activeTransport !== transport) runCatching { transport.close() }
        }
    }

    // ------------------------------------------------------------- filesystem

    private fun sessionName(): String = try {
        "edl-read-" + timestampFormat().format(now())
    } catch (_: Exception) {
        "edl-read-session"
    }

    private fun timestampFormat(): SimpleDateFormat =
        SimpleDateFormat("yyyyMMdd-HHmmss", Locale.US).apply {
            timeZone = TimeZone.getTimeZone("UTC")
        }

    private fun createSessionDirectory(sessionName: String): File {
        if (!backupRoot.isDirectory && !backupRoot.mkdirs()) {
            throw EdlException("无法创建 EDL 备份根目录: ${backupRoot.absolutePath}")
        }
        for (suffix in 1..99) {
            val name = if (suffix == 1) sessionName else "$sessionName-$suffix"
            val directory = File(backupRoot, name)
            if (directory.exists()) continue
            if (directory.mkdirs()) return directory
            throw EdlException("无法创建 EDL 会话目录: ${directory.absolutePath}")
        }
        throw EdlException("EDL 会话目录重名过多: $sessionName")
    }

    private fun writeBytes(file: File, data: ByteArray) {
        try {
            file.writeBytes(data)
        } catch (error: Exception) {
            throw EdlException("备份写入失败 ${file.name}: ${error.message ?: error.javaClass.simpleName}")
        }
    }

    private fun sha256(data: ByteArray): String {
        val digest = MessageDigest.getInstance("SHA-256").digest(data)
        return digest.joinToString("") { byte -> "%02x".format(byte.toInt() and 0xFF) }
    }

    private fun writeReceipt(
        directory: File,
        sessionName: String,
        sahara: EdlSaharaInfo,
        configure: Map<String, String>,
        gpts: Map<Int, ByteArray>,
        partitions: List<EdlPartitionBackup>,
        reset: Boolean,
        ok: Boolean?,
        error: String?,
    ) {
        val geometry = linkedMapOf<String, Any?>()
        try {
            for ((name, extent) in Gpt.bootGeometry(gpts)) {
                geometry[name] = listOf(extent.lun, extent.first, extent.sectors)
            }
        } catch (_: Exception) {
            // Geometry is not valid yet; the receipt just omits it.
        }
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
        val receipt = jsonObject(
            linkedMapOf(
                "schema" to 1,
                "mode" to "edl-read",
                "session" to sessionName,
                "directory" to directory.absolutePath,
                "sahara" to linkedMapOf<String, Any?>("serial" to sahara.serial, "version" to sahara.version),
                "configure" to configure,
                "gpt" to linkedMapOf<String, Any?>("luns" to gpts.size, "partitions" to gptReport),
                "geometry" to geometry,
                "partitions" to partitions.map { backup ->
                    linkedMapOf<String, Any?>(
                        "name" to backup.name,
                        "lun" to backup.lun,
                        "first" to backup.first,
                        "sectors" to backup.sectors,
                        "bytes" to backup.bytes,
                        "sha256" to backup.sha256,
                    )
                },
                "reset" to reset,
                "ok" to ok,
                "error" to error,
                "stages" to stages,
            ),
        )
        runCatching { File(directory, "receipt.json").writeText(receipt.render(), Charsets.UTF_8) }
    }
}
