package dev.action5.workbench

import java.io.ByteArrayOutputStream
import java.nio.charset.StandardCharsets
import java.util.Locale

/**
 * Wire-level Sahara + Firehose protocol for the Android **read-only** EDL PoC.
 *
 * This file has no Android imports so the complete protocol model can run in
 * plain JVM unit tests.  The Android USB Host bridge only supplies a
 * [BulkTransport]; everything above it (Sahara handshake, loader upload,
 * Firehose XML, raw read assembly) is exercised by `EdlProtocolTest`.
 *
 * The semantics are a Kotlin port of the hardware-verified
 * `foundation/prep/edl.py` flow and the `edlclient` reference implementation:
 *
 *  * fresh Sahara HELLO -> COMMAND mode HELLO_RSP -> serial EXECUTE ->
 *    second HELLO -> IMAGE_TX_PENDING -> loader upload -> DONE;
 *  * Firehose startup drain, `configure` with UFS confirmation and retries;
 *  * raw-mode `read` and a final confirming XML response;
 *  * `<power value="reset"/>` at the end.
 *
 * **Safety boundary:** this file can build only `configure`, `read` and
 * `power` Firehose commands.  [ReadOnlyFirehoseGuard] re-checks every command
 * before it reaches the transport and rejects anything outside that whitelist,
 * so no `program`/`erase`/`patch`/`write` command can enter the send path even
 * if a future edit accidentally adds one.  [FirehoseSession] defaults to that
 * guard and has no `program` method; the only write-capable subclass is
 * `FirehoseWriteSession` in `EdlWriteProtocol.kt`, reachable only from the
 * explicit `POST /api/edl/write` session.
 */

/** Constants copied from `foundation/prep/edl.py` and the edlclient tables. */
object EdlConstants {
    const val VID = 0x05C6
    const val PID = 0x9008
    const val SECTOR = 4096
    const val MAX_PAYLOAD = 16 * 1024 * 1024
    const val DEFAULT_PAYLOAD = 1024 * 1024
    const val MAX_PARTITION_READ_BYTES = 64L * 1024 * 1024

    /** USB bulk transfer chunk used by the Android transport (USBFS limit). */
    const val BULK_CHUNK = 16 * 1024

    const val SAHARA_TIMEOUT_MS = 1500
    /** The first HELLO can take a moment after the USB open; retried twice. */
    const val SAHARA_FIRST_HELLO_TIMEOUT_MS = 5000
    const val SAHARA_SECOND_HELLO_TIMEOUT_MS = 5000
    const val SAHARA_WRITE_TIMEOUT_MS = 5000
    const val FIREHOSE_WRITE_TIMEOUT_MS = 2000
    const val FIREHOSE_READ_TIMEOUT_MS = 2000
    const val FIREHOSE_STARTUP_TIMEOUT_MS = 600
    const val RAW_READ_TIMEOUT_MS = 2500

    /** Boot partitions and their expected sector counts (hardware-verified). */
    val BOOT_PARTITIONS: Map<String, Long> = linkedMapOf(
        "devinfo" to 1L,
        "abl_a" to 256L,
        "abl_b" to 256L,
    )

    /** Primary GPT sectors per UFS LUN (hardware-verified). */
    val GPT_LUNS: Map<Int, Long> = linkedMapOf(
        0 to 3L,
        1 to 3L,
        2 to 3L,
        3 to 3L,
        4 to 5L,
        5 to 3L,
    )
}

/** A readable EDL failure. [code] is one of the contract-facing error codes. */
class EdlException(
    message: String,
    val code: String = CODE_READ_FAILED,
) : Exception(message) {
    companion object {
        const val CODE_READ_FAILED = "edl_read_failed"
        const val CODE_USB_PERMISSION = "edl_usb_permission"
        const val CODE_NOT_READY = "edl_not_ready"

        // CP4 write session.
        const val CODE_WRITE_FAILED = "edl_write_failed"
        const val CODE_MATERIAL_MISSING = "edl_material_missing"

        /** The device's own ABL is not the pinned stock baseline (fail-closed). */
        const val CODE_STOCK_MISMATCH = "abl_stock_mismatch"
        const val CODE_CONFIRM_MISMATCH = "edl_confirm_mismatch"
        const val CODE_SERIAL_MISMATCH = "edl_serial_mismatch"
        const val CODE_BUSY = "operation_busy"
    }
}

/**
 * One opened USB bulk pipe (the Android implementation wraps
 * `UsbDeviceConnection.bulkTransfer`; JVM tests use scripted fakes).
 */
interface BulkTransport {
    /** Write every byte; returns false when the pipe refused the transfer. */
    fun write(data: ByteArray, timeoutMs: Int): Boolean

    /** Read up to [maxBytes]. Returns an empty array on timeout or a ZLP. */
    fun read(maxBytes: Int, timeoutMs: Int): ByteArray

    fun close()
}

/**
 * Command whitelist enforced before a Firehose command reaches the USB pipe.
 *
 * Two implementations exist:
 *
 *  * [ReadOnlyFirehoseGuard] — the permanent default for every read session
 *    (`configure`/`read`/`power` only; CP3 `/api/edl/read` can never program);
 *  * `FirehoseWriteGuard` (`EdlWriteProtocol.kt`) — only constructed by
 *    `FirehoseWriteSession`, which is only reachable from the explicit
 *    `/api/edl/write` session.
 */
fun interface FirehoseCommandGuard {
    /** Throw [EdlException] and drop the command when it is not allowed. */
    fun assertAllowed(commandXml: String)
}

/** Thin helpers shared by Sahara and Firehose. */
class BulkChannel(private val transport: BulkTransport) {

    fun writeAll(data: ByteArray, timeoutMs: Int) {
        if (data.isEmpty()) {
            if (!transport.write(data, timeoutMs)) throw EdlException("USB 写入失败（零长度包）")
            return
        }
        var offset = 0
        while (offset < data.size) {
            val length = minOf(EdlConstants.BULK_CHUNK, data.size - offset)
            val chunk = data.copyOfRange(offset, offset + length)
            if (!transport.write(chunk, timeoutMs)) {
                throw EdlException("USB 写入失败（已发送 $offset/${data.size} 字节）")
            }
            offset += length
        }
    }

    fun readUpTo(maxBytes: Int, timeoutMs: Int): ByteArray {
        if (maxBytes <= 0) return ByteArray(0)
        return transport.read(maxBytes, timeoutMs)
    }

    fun readExact(count: Int, timeoutMs: Int): ByteArray {
        if (count < 0) throw EdlException("非法读取长度: $count")
        val out = ByteArrayOutputStream(count)
        while (out.size() < count) {
            val chunk = readUpTo(minOf(EdlConstants.BULK_CHUNK, count - out.size()), timeoutMs)
            if (chunk.isEmpty()) throw EdlException("USB 读取超时（已读取 ${out.size()}/$count 字节）")
            out.write(chunk)
        }
        return out.toByteArray()
    }
}

// ---------------------------------------------------------------- little endian

internal fun ByteArray.u32(offset: Int): Long {
    var value = 0L
    for (index in 0 until 4) value = value or ((this[offset + index].toLong() and 0xFFL) shl (8 * index))
    return value
}

internal fun ByteArray.u64(offset: Int): Long {
    var value = 0L
    for (index in 0 until 8) value = value or ((this[offset + index].toLong() and 0xFFL) shl (8 * index))
    return value
}

internal fun le32(vararg values: Long): ByteArray {
    val out = ByteArray(values.size * 4)
    values.forEachIndexed { index, value ->
        for (byte in 0 until 4) {
            out[index * 4 + byte] = ((value shr (8 * byte)) and 0xFFL).toByte()
        }
    }
    return out
}

internal fun hex32(value: Long): String = String.format(Locale.US, "%08x", value and 0xFFFFFFFFL)

// --------------------------------------------------------------------- Sahara

/**
 * Sahara packet encoding/decoding.
 *
 * Packet layout follows `edlclient/Library/sahara_defs.py`: every multi-byte
 * field is little endian; the first two words are `cmd` and `len`.
 */
object Sahara {
    const val HELLO_REQ = 0x1
    const val HELLO_RSP = 0x2
    const val READ_DATA = 0x3
    const val END_TRANSFER = 0x4
    const val DONE_REQ = 0x5
    const val DONE_RSP = 0x6
    const val MEMORY_DEBUG = 0x9
    const val CMD_READY = 0xB
    const val SWITCH_MODE = 0xC
    const val EXECUTE_REQ = 0xD
    const val EXECUTE_RSP = 0xE
    const val EXECUTE_DATA = 0xF
    const val MEMORY_DEBUG_64 = 0x10
    const val MEMORY_READ_DATA_64 = 0x12

    const val MODE_IMAGE_TX_PENDING = 0x0
    const val MODE_IMAGE_TX_COMPLETE = 0x1
    const val MODE_MEMORY_DEBUG = 0x2
    const val MODE_COMMAND = 0x3

    const val EXEC_SERIAL_NUM_READ = 0x1
    const val EXEC_MSM_HWID_READ = 0x2
    const val EXEC_OEM_PK_HASH_READ = 0x3

    /** Largest Sahara packet accepted from the device (loader requests are small). */
    const val PACKET_MAX = 64 * 1024
    const val HELLO_LENGTH = 48
    const val HELLO_RSP_LENGTH = 48

    data class Hello(
        val cmd: Int,
        val length: Int,
        val version: Int,
        val versionSupported: Int,
        val cmdPacketLength: Int,
        val mode: Int,
    )

    data class ExecuteResponse(
        val cmd: Int,
        val length: Int,
        val clientCmd: Int,
        val dataLength: Int,
    )

    data class ReadRequest(
        val cmd: Int,
        val imageId: Long,
        val dataOffset: Long,
        val dataLength: Long,
        val bit64: Boolean,
    )

    data class EndTransfer(
        val cmd: Int,
        val imageId: Long,
        val status: Long,
    )

    fun parseHello(packet: ByteArray): Hello {
        if (packet.size < HELLO_LENGTH) throw EdlException("Sahara HELLO 长度不足: ${packet.size}")
        val hello = Hello(
            cmd = packet.u32(0).toInt(),
            length = packet.u32(4).toInt(),
            version = packet.u32(8).toInt(),
            versionSupported = packet.u32(12).toInt(),
            cmdPacketLength = packet.u32(16).toInt(),
            mode = packet.u32(20).toInt(),
        )
        if (hello.cmd != HELLO_REQ) throw EdlException("Sahara 期待 HELLO_REQ，收到 0x%02x".format(hello.cmd))
        if (hello.length != HELLO_LENGTH) throw EdlException("Sahara HELLO 长度异常: ${hello.length}")
        return hello
    }

    /** HELLO_RSP as sent by `edlclient.sahara.cmd_hello` (12 x u32). */
    fun helloResponse(
        mode: Int,
        version: Int,
        versionMin: Int = 1,
        maxCmdLen: Int = 0,
    ): ByteArray = le32(
        HELLO_RSP.toLong(),
        HELLO_RSP_LENGTH.toLong(),
        version.toLong(),
        versionMin.toLong(),
        maxCmdLen.toLong(),
        mode.toLong(),
        1, 2, 3, 4, 5, 6,
    )

    fun executeRequest(clientCmd: Int): ByteArray = le32(EXECUTE_REQ.toLong(), 12L, clientCmd.toLong())

    fun executeData(clientCmd: Int): ByteArray = le32(EXECUTE_DATA.toLong(), 12L, clientCmd.toLong())

    fun doneRequest(): ByteArray = le32(DONE_REQ.toLong(), 8L)

    fun parseExecuteResponse(packet: ByteArray): ExecuteResponse {
        if (packet.size < 16) throw EdlException("Sahara EXECUTE_RSP 长度不足: ${packet.size}")
        val response = ExecuteResponse(
            cmd = packet.u32(0).toInt(),
            length = packet.u32(4).toInt(),
            clientCmd = packet.u32(8).toInt(),
            dataLength = packet.u32(12).toInt(),
        )
        if (response.cmd != EXECUTE_RSP) {
            throw EdlException("Sahara 期待 EXECUTE_RSP，收到 0x%02x".format(response.cmd))
        }
        if (response.dataLength < 0 || response.dataLength > PACKET_MAX) {
            throw EdlException("Sahara EXECUTE_RSP 数据长度异常: ${response.dataLength}")
        }
        return response
    }

    fun parseReadRequest(packet: ByteArray): ReadRequest {
        if (packet.size < 8) throw EdlException("Sahara READ_DATA 长度不足: ${packet.size}")
        val cmd = packet.u32(0).toInt()
        return when (cmd) {
            READ_DATA -> {
                if (packet.size < 20) throw EdlException("Sahara READ_DATA 长度不足: ${packet.size}")
                ReadRequest(
                    cmd = cmd,
                    imageId = packet.u32(8),
                    dataOffset = packet.u32(12),
                    dataLength = packet.u32(16),
                    bit64 = false,
                )
            }
            MEMORY_READ_DATA_64 -> {
                if (packet.size < 32) throw EdlException("Sahara 64 位 READ_DATA 长度不足: ${packet.size}")
                ReadRequest(
                    cmd = cmd,
                    imageId = packet.u64(8),
                    dataOffset = packet.u64(16),
                    dataLength = packet.u64(24),
                    bit64 = true,
                )
            }
            else -> throw EdlException("Sahara 期待 READ_DATA，收到 0x%02x".format(cmd))
        }
    }

    fun parseEndTransfer(packet: ByteArray): EndTransfer {
        if (packet.size < 16) throw EdlException("Sahara END_TRANSFER 长度不足: ${packet.size}")
        val end = EndTransfer(
            cmd = packet.u32(0).toInt(),
            imageId = packet.u32(8),
            status = packet.u32(12),
        )
        if (end.cmd != END_TRANSFER) {
            throw EdlException("Sahara 期待 END_TRANSFER，收到 0x%02x".format(end.cmd))
        }
        return end
    }

    fun parseDoneResponse(packet: ByteArray) {
        if (packet.size < 12) throw EdlException("Sahara DONE_RSP 长度不足: ${packet.size}")
        val cmd = packet.u32(0).toInt()
        if (cmd != DONE_RSP) throw EdlException("Sahara 期待 DONE_RSP，收到 0x%02x".format(cmd))
    }

    fun statusName(status: Long): String = STATUS_NAMES[status] ?: "未知 Sahara status 0x%02x".format(status)

    /** `sahara_defs.status_t` names (the Python `ErrorDesc` table). */
    private val STATUS_NAMES: Map<Long, String> = mapOf(
        0x00L to "SAHARA_STATUS_SUCCESS",
        0x01L to "SAHARA_NAK_INVALID_CMD",
        0x02L to "SAHARA_NAK_PROTOCOL_MISMATCH",
        0x03L to "SAHARA_NAK_INVALID_TARGET_PROTOCOL",
        0x04L to "SAHARA_NAK_INVALID_HOST_PROTOCOL",
        0x05L to "SAHARA_NAK_INVALID_PACKET_SIZE",
        0x06L to "SAHARA_NAK_UNEXPECTED_IMAGE_ID",
        0x07L to "SAHARA_NAK_INVALID_HEADER_SIZE",
        0x08L to "SAHARA_NAK_INVALID_DATA_SIZE",
        0x09L to "SAHARA_NAK_INVALID_IMAGE_TYPE",
        0x0AL to "SAHARA_NAK_INVALID_TX_LENGTH",
        0x0BL to "SAHARA_NAK_INVALID_RX_LENGTH",
        0x0CL to "SAHARA_NAK_GENERAL_TX_RX_ERROR",
        0x0DL to "SAHARA_NAK_READ_DATA_ERROR",
        0x0EL to "SAHARA_NAK_UNSUPPORTED_NUM_PHDRS",
        0x0FL to "SAHARA_NAK_INVALID_PDHR_SIZE",
        0x10L to "SAHARA_NAK_MULTIPLE_SHARED_SEG",
        0x11L to "SAHARA_NAK_UNINIT_PHDR_LOC",
        0x12L to "SAHARA_NAK_INVALID_DEST_ADDR",
        0x13L to "SAHARA_NAK_INVALID_IMG_HDR_DATA_SIZE",
        0x14L to "SAHARA_NAK_INVALID_ELF_HDR",
        0x15L to "SAHARA_NAK_UNKNOWN_HOST_ERROR",
        0x16L to "SAHARA_NAK_TIMEOUT_RX",
        0x17L to "SAHARA_NAK_TIMEOUT_TX",
        0x18L to "SAHARA_NAK_INVALID_HOST_MODE",
        0x19L to "SAHARA_NAK_INVALID_MEMORY_READ",
        0x1AL to "SAHARA_NAK_INVALID_DATA_SIZE_REQUEST",
        0x1BL to "SAHARA_NAK_MEMORY_DEBUG_NOT_SUPPORTED",
        0x1CL to "SAHARA_NAK_INVALID_MODE_SWITCH",
        0x1DL to "SAHARA_NAK_CMD_EXEC_FAILURE",
        0x1EL to "SAHARA_NAK_EXEC_CMD_INVALID_PARAM",
        0x1FL to "SAHARA_NAK_EXEC_CMD_UNSUPPORTED",
        0x20L to "SAHARA_NAK_EXEC_DATA_INVALID_CLIENT_CMD",
        0x21L to "SAHARA_NAK_HASH_TABLE_AUTH_FAILURE",
        0x22L to "SAHARA_NAK_HASH_VERIFICATION_FAILURE",
        0x23L to "SAHARA_NAK_HASH_TABLE_NOT_FOUND",
        0x24L to "SAHARA_NAK_TARGET_INIT_FAILURE",
        0x25L to "SAHARA_NAK_IMAGE_AUTH_FAILURE",
        0x26L to "SAHARA_NAK_INVALID_IMG_HASH_TABLE_SIZE",
        0x27L to "SAHARA_NAK_ENUMERATION_FAILURE",
        0x28L to "SAHARA_NAK_HW_BULK_TRANSFER_ERROR",
    )
}

/**
 * Runs the hardware-verified Sahara sequence and uploads [loader].
 *
 * Order matches `foundation/prep/edl.py` + `edlclient.Library.sahara`:
 * HELLO -> COMMAND mode -> serial EXECUTE -> second HELLO -> IMAGE_TX_PENDING
 * -> READ_DATA loop -> END_TRANSFER -> DONE_REQ/DONE_RSP.
 */
class SaharaSession(
    private val channel: BulkChannel,
    private val loader: ByteArray,
    private val logger: (String) -> Unit = {},
) {
    data class Identity(val serial: String, val version: Int)

    private var pending = ByteArray(0)

    fun run(expectedSerial: String?): Identity {
        val identity = handshake(expectedSerial)
        uploadLoader(identity.version)
        return identity
    }

    private fun handshake(expectedSerial: String?): Identity {
        logger("Sahara: 等待 HELLO_REQ")
        var hello: Sahara.Hello? = null
        var helloError: Exception? = null
        for (attempt in 1..2) {
            try {
                hello = Sahara.parseHello(readPacket(EdlConstants.SAHARA_FIRST_HELLO_TIMEOUT_MS))
                break
            } catch (error: EdlException) {
                helloError = error
                logger("Sahara: 第 $attempt 次等待 HELLO 失败：${error.message}")
                if (attempt == 1) Thread.sleep(500)
            }
        }
        val firstHello = hello ?: throw EdlException(
            "等待 Sahara HELLO 失败: ${helloError?.message ?: "unknown"}",
        )
        logger(
            "Sahara: HELLO version=${firstHello.version} version_supported=${firstHello.versionSupported} " +
                "mode=${firstHello.mode}",
        )
        if (firstHello.mode == Sahara.MODE_IMAGE_TX_PENDING) {
            // Standard Sahara flow: the device is already asking for the
            // programmer. The command-mode identity detour is optional; skip
            // it and let the image-transfer handshake run. Identity safety is
            // provided by the USB descriptor/SN check in the caller.
            if (!expectedSerial.isNullOrBlank()) {
                logger("Sahara: 设备直接请求镜像传输，跳过命令模式；USB 描述符 SN=$expectedSerial")
            }
            return Identity(
                serial = expectedSerial?.trim()?.uppercase(Locale.US).orEmpty(),
                version = firstHello.version,
            )
        }
        channel.writeAll(
            Sahara.helloResponse(mode = Sahara.MODE_COMMAND, version = firstHello.version),
            EdlConstants.SAHARA_WRITE_TIMEOUT_MS,
        )
        val ready = readPacket(EdlConstants.SAHARA_TIMEOUT_MS)
        val readyCmd = ready.u32(0).toInt()
        if (readyCmd == Sahara.END_TRANSFER) {
            val end = Sahara.parseEndTransfer(ready)
            throw EdlException("Sahara 进入命令模式失败: ${Sahara.statusName(end.status)}")
        }
        if (readyCmd != Sahara.CMD_READY) {
            throw EdlException("Sahara 进入命令模式失败: 收到 0x%02x".format(readyCmd))
        }

        val serialBytes = executeRead(Sahara.EXEC_SERIAL_NUM_READ)
        if (serialBytes.size < 4) throw EdlException("Sahara 未返回可用的设备序列号")
        val serialValue = serialBytes.u32(0)
        val serialHex = hex32(serialValue).uppercase(Locale.US)
        if (!expectedSerial.isNullOrBlank()) {
            val expected = expectedSerial.trim().toLongOrNull(16)
                ?: throw EdlException("USB 描述符中的序列号不是十六进制: $expectedSerial")
            if (expected and 0xFFFFFFFFL != serialValue and 0xFFFFFFFFL) {
                throw EdlException(
                    "Sahara 序列号不匹配：设备 0x$serialHex，USB 描述符 0x${hex32(expected).uppercase(Locale.US)}",
                )
            }
            logger("Sahara: 序列号 $serialHex 与 USB 描述符一致")
        } else {
            logger("Sahara: 序列号 $serialHex（USB 描述符未提供可比较序列号，跳过一致性校验）")
        }

        // `edlclient.sahara.cmd_info` also performs the HW-ID and PK-hash
        // executes before the second HELLO. Some Sahara ROMs only return to
        // image-transfer state after the full command-mode sequence, so match
        // the hardware-tested Python order and discard the values.
        executeRead(Sahara.EXEC_MSM_HWID_READ)
        executeRead(Sahara.EXEC_OEM_PK_HASH_READ)

        val second = try {
            Sahara.parseHello(readPacket(EdlConstants.SAHARA_SECOND_HELLO_TIMEOUT_MS))
        } catch (timeout: EdlException) {
            // The second HELLO is not part of the base Sahara state machine;
            // keep going and let the image-transfer HELLO_RSP below decide.
            logger("Sahara: 未收到第二个 HELLO（${timeout.message}），直接发送 IMAGE_TX_PENDING 继续")
            null
        }
        if (second != null) {
            if (second.mode != Sahara.MODE_IMAGE_TX_PENDING) {
                logger("Sahara: 第二个 HELLO 模式 ${second.mode}")
            }
            logger("Sahara: 第二次 HELLO 已收到，准备上传 loader")
        }
        return Identity(serial = serialHex, version = firstHello.version)
    }

    private fun executeRead(clientCmd: Int): ByteArray {
        channel.writeAll(
            Sahara.executeRequest(clientCmd),
            EdlConstants.SAHARA_WRITE_TIMEOUT_MS,
        )
        val response = Sahara.parseExecuteResponse(readPacket(EdlConstants.SAHARA_TIMEOUT_MS))
        if (response.clientCmd != clientCmd) {
            throw EdlException("Sahara 命令回显不一致: 期望 $clientCmd，收到 ${response.clientCmd}")
        }
        channel.writeAll(
            Sahara.executeData(clientCmd),
            EdlConstants.SAHARA_WRITE_TIMEOUT_MS,
        )
        return if (response.dataLength > 0) {
            channel.readExact(response.dataLength, EdlConstants.SAHARA_TIMEOUT_MS)
        } else {
            ByteArray(0)
        }
    }

    private fun uploadLoader(version: Int) {
        logger("Sahara: 上传 Firehose loader（${loader.size} 字节）")
        channel.writeAll(
            Sahara.helloResponse(mode = Sahara.MODE_IMAGE_TX_PENDING, version = version),
            EdlConstants.SAHARA_WRITE_TIMEOUT_MS,
        )
        var sent = 0L
        var packets = 0
        while (true) {
            val packet = readPacket(EdlConstants.SAHARA_TIMEOUT_MS)
            val cmd = packet.u32(0).toInt()
            when (cmd) {
                Sahara.HELLO_REQ -> {
                    // Some devices re-handshake once between loader stages; reply again.
                    logger("Sahara: 上传阶段收到重复 HELLO，重新确认 IMAGE_TX_PENDING")
                    channel.writeAll(
                        Sahara.helloResponse(mode = Sahara.MODE_IMAGE_TX_PENDING, version = version),
                        EdlConstants.SAHARA_WRITE_TIMEOUT_MS,
                    )
                }
                Sahara.READ_DATA, Sahara.MEMORY_READ_DATA_64 -> {
                    val request = Sahara.parseReadRequest(packet)
                    if (request.dataLength <= 0 || request.dataLength > EdlConstants.MAX_PAYLOAD) {
                        throw EdlException("Sahara 请求的 loader 分段长度异常: ${request.dataLength}")
                    }
                    val chunk = ByteArray(request.dataLength.toInt())
                    for (index in chunk.indices) {
                        val position = request.dataOffset + index
                        chunk[index] = if (position < loader.size) loader[position.toInt()] else 0xFF.toByte()
                    }
                    channel.writeAll(chunk, EdlConstants.SAHARA_WRITE_TIMEOUT_MS)
                    sent += chunk.size
                    packets += 1
                    if (packets == 1 || packets % 16 == 0) {
                        logger("Sahara: 已发送 loader 分段 $packets（$sent 字节）")
                    }
                    if (packets > 100_000) throw EdlException("Sahara loader 分段数量异常")
                }
                Sahara.END_TRANSFER -> {
                    val end = Sahara.parseEndTransfer(packet)
                    if (end.status != 0L) {
                        throw EdlException("Sahara loader 上传失败: ${Sahara.statusName(end.status)}")
                    }
                    channel.writeAll(Sahara.doneRequest(), EdlConstants.SAHARA_WRITE_TIMEOUT_MS)
                    Sahara.parseDoneResponse(readPacket(EdlConstants.SAHARA_TIMEOUT_MS))
                    logger("Sahara: loader 上传完成（共 $sent 字节），设备切换到 Firehose")
                    Thread.sleep(LOADER_HANDOFF_DELAY_MS)
                    return
                }
                else -> throw EdlException("Sahara 上传阶段收到未知命令 0x%02x".format(cmd))
            }
        }
    }

    /** Extract one complete Sahara packet from [pending] + new USB reads. */
    private fun readPacket(timeoutMs: Int): ByteArray {
        while (true) {
            if (pending.size >= 8) {
                val length = pending.u32(4).toInt()
                if (length < 8 || length > Sahara.PACKET_MAX) {
                    throw EdlException("Sahara 包长度异常: $length")
                }
                if (pending.size >= length) {
                    val packet = pending.copyOfRange(0, length)
                    pending = pending.copyOfRange(length, pending.size)
                    return packet
                }
            }
            val chunk = channel.readUpTo(Sahara.PACKET_MAX, timeoutMs)
            if (chunk.isEmpty()) {
                throw EdlException("等待 Sahara 数据包超时（已缓冲 ${pending.size} 字节）")
            }
            pending = pending + chunk
        }
    }

    private companion object {
        const val LOADER_HANDOFF_DELAY_MS = 300L
    }
}

// ------------------------------------------------------------------ Firehose

/**
 * Firehose XML command builder.  Only the three read-only commands exist here.
 * [ReadOnlyFirehoseGuard] is applied by [FirehoseSession] before every write.
 */
object FirehoseXml {
    data class Response(val value: String, val attributes: Map<String, String>, val logs: List<String>)

    fun buildConfigure(
        memoryName: String = "UFS",
        maxPayload: Int = EdlConstants.DEFAULT_PAYLOAD,
    ): String = buildString {
        append("<?xml version=\"1.0\" ?><data>")
        append("<configure MemoryName=\"").append(memoryName).append('"')
        append(" Verbose=\"0\"")
        append(" AlwaysValidate=\"0\"")
        append(" MaxDigestTableSizeInBytes=\"2048\"")
        append(" MaxPayloadSizeToTargetInBytes=\"").append(maxPayload).append('"')
        append(" ZLPAwareHost=\"1\"")
        append(" SkipStorageInit=\"0\"")
        append(" SkipWrite=\"0\"")
        append("/></data>")
    }

    fun buildRead(lun: Int, startSector: Long, sectors: Long): String = buildString {
        append("<?xml version=\"1.0\" ?><data>")
        append("<read SECTOR_SIZE_IN_BYTES=\"").append(EdlConstants.SECTOR).append('"')
        append(" num_partition_sectors=\"").append(sectors).append('"')
        append(" physical_partition_number=\"").append(lun).append('"')
        append(" start_sector=\"").append(startSector).append('"')
        append("/></data>")
    }

    fun buildPowerReset(): String = "<?xml version=\"1.0\" ?><data><power value=\"reset\"/></data>"

    /**
     * Parse one complete `<data>...</data>` Firehose message.
     *
     * Returns `null` when the message only carries `<log>` lines (startup
     * chatter); throws [EdlException] on `value != ACK` with the last log lines.
     */
    fun parseMessage(message: String, recentLogs: List<String> = emptyList()): Response? {
        val logs = parseLogs(message)
        val tag = RESPONSE_TAG.find(message)
        if (tag == null) {
            if (logs.isEmpty()) throw EdlException("Firehose 应答缺少 <response> 元素")
            return null
        }
        val attributes = parseAttributes(tag.groupValues[1])
        val value = attributes["value"].orEmpty()
        if (!value.equals("ACK", ignoreCase = true)) {
            val context = (recentLogs + logs).takeLast(3).joinToString(" | ")
            throw EdlException(
                "Firehose NAK" + if (context.isNotEmpty()) ": $context" else "（设备拒绝命令）",
            )
        }
        return Response(value = value, attributes = attributes, logs = logs)
    }

    fun parseLogs(message: String): List<String> =
        LOG_TAG.findAll(message).map { match ->
            unescape(match.groupValues[1]).take(240)
        }.toList()

    private fun parseAttributes(source: String): Map<String, String> {
        val attributes = LinkedHashMap<String, String>()
        for (match in ATTRIBUTE.findAll(source)) {
            attributes[match.groupValues[1]] = unescape(match.groupValues[2])
        }
        return attributes
    }

    private fun unescape(text: String): String {
        if (!text.contains('&')) return text
        return text
            .replace("&lt;", "<")
            .replace("&gt;", ">")
            .replace("&quot;", "\"")
            .replace("&apos;", "'")
            .let { value ->
                NUMERIC_ENTITY.replace(value) { match ->
                    if (match.groupValues[1].isNotEmpty()) {
                        match.groupValues[1].toInt(16).toChar().toString()
                    } else {
                        match.groupValues[2].toInt().toChar().toString()
                    }
                }
            }
            .replace("&amp;", "&")
    }

    private val RESPONSE_TAG = Regex("<response\\b([^>]*)>")
    private val LOG_TAG = Regex("<log\\b[^>]*\\bvalue\\s*=\\s*\"([^\"]*)\"")
    private val ATTRIBUTE = Regex("([A-Za-z0-9_]+)\\s*=\\s*\"([^\"]*)\"")
    private val NUMERIC_ENTITY = Regex("&#x([0-9A-Fa-f]+);|&#([0-9]+);")
}

/**
 * Read-only command whitelist enforced on every Firehose write.
 *
 * This is defence in depth on top of the fact that [FirehoseSession] has no
 * write/program API at all: if a command string ever contained any other
 * element (for example a future copy-paste accident adding `<program ...>`),
 * the command is dropped before it can reach the USB pipe.
 */
object ReadOnlyFirehoseGuard : FirehoseCommandGuard {
    val ALLOWED_TAGS: Set<String> = setOf("data", "configure", "read", "power")
    val FORBIDDEN_TAGS: List<String> = listOf(
        "program",
        "erase",
        "patch",
        "write",
        "setbootablestoragedrive",
        "ufs",
        "sparse",
    )

    override fun assertAllowed(commandXml: String) {
        val tags = Regex("<([A-Za-z_][A-Za-z0-9_]*)").findAll(commandXml)
            .map { it.groupValues[1] }
            .toList()
        if (tags.isEmpty()) throw EdlException("只读保护：拒绝空的 Firehose 命令")
        for (tag in tags) {
            if (tag !in ALLOWED_TAGS) {
                throw EdlException("只读保护：拒绝 Firehose 命令 <$tag>（仅允许 configure/read/power）")
            }
        }
        for (forbidden in FORBIDDEN_TAGS) {
            if (commandXml.contains("<$forbidden", ignoreCase = true)) {
                throw EdlException("只读保护：拒绝含 <$forbidden> 的 Firehose 命令")
            }
        }
        if (commandXml.contains("program", ignoreCase = true)) {
            throw EdlException("只读保护：命令不是只读读取")
        }
    }

    fun isReadOnly(commandXml: String): Boolean = try {
        assertAllowed(commandXml)
        true
    } catch (_: EdlException) {
        false
    }
}

/**
 * Firehose session: startup drain, UFS `configure`, raw-mode `read`, `reset`.
 *
 * The response reader keeps a byte buffer so an XML acknowledgement split over
 * several USB transfers is assembled correctly; any bytes received after the
 * raw-mode ACK are treated as the beginning of the raw payload (the Python
 * baseline rejects them, but tolerating them is strictly safer for Android's
 * different bulk-transfer chunking).
 *
 * The class is `open` and its wire primitives are `protected` so the single
 * write-capable subclass `FirehoseWriteSession` (`EdlWriteProtocol.kt`) can add
 * `<program>` without duplicating the transport logic.  The default guard is
 * [ReadOnlyFirehoseGuard], so this class (and therefore `/api/edl/read`) can
 * only ever send `configure`/`read`/`power`.
 */
open class FirehoseSession(
    protected val channel: BulkChannel,
    protected val logger: (String) -> Unit = {},
    private val guard: FirehoseCommandGuard = ReadOnlyFirehoseGuard,
) {
    private var pending = ByteArray(0)
    private val logs = ArrayDeque<String>()

    /** Payload ceiling reported by `configure` (never larger than 16 MiB). */
    var maxPayload: Int = EdlConstants.DEFAULT_PAYLOAD
        private set

    /**
     * False while a raw read or a program data phase is in flight.  A
     * `power reset` must not be sent while the loader is still streaming raw
     * sectors (the byte stream would desynchronise).
     */
    var resetAllowed: Boolean = true
        protected set

    /**
     * Drain the loader's startup logs: read with a short timeout until no more
     * data arrives.  Nothing is required from these messages.
     */
    fun drainStartup(timeoutMs: Int = EdlConstants.FIREHOSE_STARTUP_TIMEOUT_MS): Int {
        var packets = 0
        repeat(STARTUP_READS) {
            val chunk = channel.readUpTo(EdlConstants.BULK_CHUNK, timeoutMs)
            if (chunk.isEmpty()) return packets
            packets += 1
            val text = String(chunk, StandardCharsets.ISO_8859_1)
            for (line in FirehoseXml.parseLogs(text)) logger("Firehose 启动日志: $line")
        }
        throw EdlException("Firehose 启动日志未在 $STARTUP_READS 次读取内排空")
    }

    /** Negotiate UFS, retrying the first `configure` like the Python baseline. */
    fun configure(
        retries: Int = CONFIGURE_RETRIES,
        delayMs: Long = CONFIGURE_DELAY_MS,
    ): Map<String, String> {
        var lastError: Exception? = null
        for (attempt in 1..retries) {
            try {
                sendCommand(FirehoseXml.buildConfigure())
                val response = receiveResponse()
                val memory = response["MemoryName"].orEmpty()
                if (!memory.equals("UFS", ignoreCase = true)) {
                    throw EdlException("Firehose loader 未确认 UFS（MemoryName=\"$memory\"）")
                }
                val payload = response["MaxPayloadSizeToTargetInBytes"]?.trim()?.toIntOrNull()
                    ?: EdlConstants.DEFAULT_PAYLOAD
                if (payload <= 0 || payload > EdlConstants.MAX_PAYLOAD) {
                    throw EdlException("Firehose loader 返回的 payload 上限异常: $payload")
                }
                maxPayload = payload
                logger(
                    "Firehose: configure 成功（MemoryName=$memory, " +
                        "MaxPayloadSizeToTargetInBytes=$payload）",
                )
                return response
            } catch (error: Exception) {
                lastError = error
                logger("Firehose: configure 第 $attempt/$retries 次失败：${error.message}")
                if (attempt < retries) sleep(delayMs)
            }
        }
        throw EdlException(
            "Firehose configure 失败（UFS 未确认）: ${lastError?.message ?: "unknown"}",
        )
    }

    /**
     * Read [sectors] sectors starting at [startSector] on [lun].
     *
     * The device must acknowledge with `rawmode="true"`, then stream exactly
     * `sectors * 4096` raw bytes (an empty USB packet is a ZLP and may repeat),
     * then send a final XML acknowledgement.
     */
    fun read(lun: Int, startSector: Long, sectors: Long): ByteArray {
        if (lun < 0 || sectors <= 0) throw EdlException("非法读取范围: LUN$lun $startSector+$sectors")
        val total = sectors * EdlConstants.SECTOR
        if (total <= 0 || total > EdlConstants.MAX_PARTITION_READ_BYTES) {
            throw EdlException("读取长度超出只读 PoC 上限: $total 字节")
        }
        resetAllowed = false
        try {
            logger("Firehose: read LUN$lun start=$startSector sectors=$sectors")
            sendCommand(FirehoseXml.buildRead(lun, startSector, sectors))
            val ack = receiveResponse()
            logger("Firehose: read ack=$ack")
            if (ack["rawmode"] != "true") {
                throw EdlException("read 未收到 rawmode=\"true\" 确认: $ack")
            }
            val output = ByteArrayOutputStream(total.toInt())
            if (pending.isNotEmpty()) {
                if (pending.size > total) {
                    throw EdlException("read 确认后残留 ${pending.size} 字节，超过预期 $total 字节")
                }
                output.write(pending)
                pending = ByteArray(0)
            }
            var left = total - output.size()
            var emptyPackets = 0
            while (left > 0) {
                val chunk = channel.readUpTo(minOf(EdlConstants.BULK_CHUNK.toLong(), left).toInt(), EdlConstants.RAW_READ_TIMEOUT_MS)
                if (chunk.isEmpty()) {
                    // This loader terminates aligned batches with a USB ZLP.
                    emptyPackets += 1
                    if (emptyPackets > MAX_EMPTY_PACKETS) {
                        throw EdlException("UFS 原始读取无进展（连续 $MAX_EMPTY_PACKETS 个空包）")
                    }
                    continue
                }
                emptyPackets = 0
                if (chunk.size > left) throw EdlException("UFS 原始读取超出预期长度")
                output.write(chunk)
                left -= chunk.size
            }
            val finalAck = receiveResponse()
            if (finalAck["rawmode"] == "true") {
                throw EdlException("read 最终确认仍处于 rawmode")
            }
            return output.toByteArray()
        } finally {
            resetAllowed = true
        }
    }

    /** Send `<power value="reset"/>` and read its acknowledgement. */
    fun reset(): Boolean {
        if (!resetAllowed) throw EdlException("原始读取尚未结束，禁止发送 reset")
        sendCommand(FirehoseXml.buildPowerReset())
        val response = receiveResponse()
        return response["value"].equals("ACK", ignoreCase = true)
    }

    protected fun sendCommand(commandXml: String) {
        guard.assertAllowed(commandXml)
        channel.writeAll(commandXml.toByteArray(StandardCharsets.US_ASCII), EdlConstants.FIREHOSE_WRITE_TIMEOUT_MS)
    }

    /** Read complete `<data>...</data>` messages until one carries `<response>`. */
    protected fun receiveResponse(): Map<String, String> {
        var emptyReads = 0
        repeat(MAX_RESPONSE_MESSAGES) {
            trimLeading()
            val boundary = indexOf(pending, CLOSE_DATA)
            if (boundary >= 0) {
                val messageBytes = pending.copyOfRange(0, boundary + CLOSE_DATA.size)
                pending = pending.copyOfRange(boundary + CLOSE_DATA.size, pending.size)
                val text = String(messageBytes, StandardCharsets.UTF_8)
                if (!text.startsWith("<?xml") && !text.startsWith("<data")) {
                    throw EdlException("Firehose 应答不是 XML 消息")
                }
                val response = FirehoseXml.parseMessage(text, logs.toList())
                response?.let {
                    logs.addAll(it.logs)
                    while (logs.size > MAX_LOGS) logs.removeFirst()
                    return it.attributes
                }
                logs.addAll(FirehoseXml.parseLogs(text))
                while (logs.size > MAX_LOGS) logs.removeFirst()
            } else {
                if (pending.size > MAX_RESPONSE_BUFFER) {
                    throw EdlException("Firehose 应答超过 $MAX_RESPONSE_BUFFER 字节仍未结束")
                }
                val chunk = channel.readUpTo(EdlConstants.BULK_CHUNK, EdlConstants.FIREHOSE_READ_TIMEOUT_MS)
                if (chunk.isEmpty()) {
                    // The loader ends aligned batches with a USB ZLP; an empty
                    // transfer is not fatal, only a run of empty reads is.
                    emptyReads += 1
                    if (emptyReads == 1 || emptyReads % 8 == 0) {
                        logger("Firehose: 收到空包（ZLP）第 $emptyReads 个，等待应答")
                    }
                    if (emptyReads > MAX_EMPTY_RESPONSE_READS) {
                        throw EdlException("等待 Firehose 应答超时（连续 $MAX_EMPTY_RESPONSE_READS 个空包）")
                    }
                    return@repeat
                }
                emptyReads = 0
                pending = pending + chunk
            }
        }
        throw EdlException("Firehose 应答未在 $MAX_RESPONSE_MESSAGES 条消息内出现 <response>")
    }

    private fun trimLeading() {
        var index = 0
        while (index < pending.size) {
            val byte = pending[index].toInt() and 0xFF
            if (byte == 0x00 || byte == 0x20 || byte == 0x09 || byte == 0x0A || byte == 0x0D) index++ else break
        }
        if (index > 0) pending = pending.copyOfRange(index, pending.size)
    }

    private fun indexOf(haystack: ByteArray, needle: ByteArray): Int {
        if (needle.isEmpty() || haystack.size < needle.size) return -1
        outer@ for (index in 0..haystack.size - needle.size) {
            for (offset in needle.indices) {
                if (haystack[index + offset] != needle[offset]) continue@outer
            }
            return index
        }
        return -1
    }

    private fun sleep(milliseconds: Long) {
        try {
            Thread.sleep(milliseconds)
        } catch (_: InterruptedException) {
            Thread.currentThread().interrupt()
            throw EdlException("EDL 会话被中断")
        }
    }

    private companion object {
        val CLOSE_DATA = "</data>".toByteArray(StandardCharsets.US_ASCII)
        const val STARTUP_READS = 30
        const val CONFIGURE_RETRIES = 4
        const val CONFIGURE_DELAY_MS = 1500L
        const val MAX_EMPTY_PACKETS = 8
        const val MAX_EMPTY_RESPONSE_READS = 32
        const val MAX_RESPONSE_MESSAGES = 32
        const val MAX_RESPONSE_BUFFER = 1024 * 1024
        const val MAX_LOGS = 32
    }
}
