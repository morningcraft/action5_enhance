package dev.action5.workbench

import java.io.File
import java.math.BigInteger
import java.nio.charset.StandardCharsets
import java.security.KeyFactory
import java.security.KeyPair
import java.security.KeyPairGenerator
import java.security.PrivateKey
import java.security.PublicKey
import java.security.interfaces.RSAPrivateCrtKey
import java.security.interfaces.RSAPublicKey
import java.security.spec.PKCS8EncodedKeySpec
import java.security.spec.RSAPublicKeySpec
import java.util.Base64
import javax.crypto.Cipher

/**
 * Pure-Kotlin ADB client protocol (no Android imports).
 *
 * The Action 5 Workbench Android build cannot shell out to `adb`: it is the USB
 * *host*, the camera is the USB *device*.  This file implements the wire
 * protocol the desktop adb client speaks over a raw USB bulk pipe:
 *
 *  * 24 byte packet header (`command`, `arg0`, `arg1`, `data_length`,
 *    `data_crc32`, `magic = command ^ 0xFFFFFFFF`) in little-endian order;
 *  * CNXN / AUTH / OPEN / OKAY / WRTE / CLSE handshake;
 *  * RSA-2048 host authentication (`AUTH` type 1 token -> type 2 signature),
 *    using the same 524-byte public-key format the Android `adbd` expects;
 *  * one `shell:<command>` service per command, with both the shell protocol
 *    v2 framing (`shell_v2` feature) and the legacy raw merged stream.
 *
 * Everything is driven by a [BulkTransport], which the Android USB Host layer
 * implements with `UsbDeviceConnection.bulkTransfer` and JVM tests implement
 * with a scripted/fake device.  No HTTP input reaches this file: the shell
 * commands are fixed constants in [AdbRootVerification].
 */
object AdbConstants {
    /** ADB protocol version sent in CNXN: high 16 bits protocol, low 16 host version. */
    const val VERSION = 0x01000001

    /** Largest ADB data payload this host advertises (CNXN `maxdata`). */
    const val MAX_DATA = 256 * 1024

    /** 24 byte packet header. */
    const val HEADER_SIZE = 24

    const val CNXN = 0x4e584e43
    const val AUTH = 0x48545541
    const val OPEN = 0x4e45504f
    const val OKAY = 0x59414b4f
    const val WRTE = 0x45545257
    const val CLSE = 0x45534c43

    /** AUTH sub-types. */
    const val AUTH_TOKEN = 1
    const val AUTH_SIGNATURE = 2
    const val AUTH_RSAPUBLICKEY = 3

    /** How many AUTH rounds are attempted before declaring the key untrusted. */
    const val MAX_AUTH_ATTEMPTS = 3

    /** USB interface descriptor of the ADB function: FF/42/01. */
    const val ADB_INTERFACE_CLASS = 0xFF
    const val ADB_INTERFACE_SUBCLASS = 0x42
    const val ADB_INTERFACE_PROTOCOL = 0x01

    /** Fastboot shares FF/42 but uses protocol 03; never treated as ADB. */
    const val FASTBOOT_INTERFACE_PROTOCOL = 0x03

    /**
     * CNXN banner.  `shell_v2` makes the device frame shell output with the
     * shell protocol; the rest are harmless capability flags copied from the
     * desktop adb client so the engineering `adbd` does not downgrade the
     * transport.
     */
    const val HOST_FEATURES =
        "shell_v2,cmd,stat_v2,ls_v2,apex,abb,fixed_push_symlink_timestamp,abb_exec," +
            "remount_shell,track_app,sendrecv_v2,sendrecv_v2_brotli,sendrecv_v2_lz4," +
            "sendrecv_v2_zstd,sendrecv_v2_dry_run_send,devicetracker_proto_format,devraw," +
            "delayed_ack,openscreen_mdns,app_info,server_status"

    /** adb 37 advertises 1 MiB in CNXN; the reader keeps the 256 KiB cap. */
    const val HOST_MAX_DATA = 1024 * 1024

    const val HOST_BANNER = "host::features=$HOST_FEATURES"

    /** Shell protocol v2 packet ids (see AOSP `shell_protocol.h`). */
    const val SHELL_ID_STDIN = 0
    const val SHELL_ID_STDOUT = 1
    const val SHELL_ID_STDERR = 2
    const val SHELL_ID_EXIT = 3
    const val SHELL_ID_CLOSE_STDIN = 4

    /** Shell output retained per command; large output is drained but not kept. */
    const val SHELL_MAX_OUTPUT = 1024 * 1024

    /** The legacy `sync:` file transfer service (AOSP file_sync_service). */
    const val SYNC_SERVICE = "sync:"

    /** `SYNC_DATA_MAX` from AOSP `file_sync_protocol.h`. */
    const val SYNC_DATA_MAX = 64 * 1024

    /** `SYNC_PATH_MAX` from AOSP `file_sync_protocol.h`. */
    const val SYNC_PATH_MAX = 1024
}

/**
 * Legacy ADB `sync:` file transfer encoding (AOSP `file_sync_protocol.h`).
 *
 * The wire ids are four ASCII bytes stored as a little-endian u32
 * (`MKID('S','E','N','D')`).  The v1 upload sequence is:
 *
 *   SEND -> OKAY
 *   (DATA -> OKAY) *   with each chunk <= [AdbConstants.SYNC_DATA_MAX]
 *   DONE -> OKAY
 *   QUIT -> (the device closes the service)
 *
 * `SEND` carries `<path>,<mode>` as its body; `DATA` carries raw file bytes;
 * `DONE` carries the mtime.  CP5B uses v1 (no compression, no stat round trip)
 * because every adbd, including the engineering one on the camera, still
 * implements it; the desktop adb client only prefers the v2 `SND2` variant when
 * the device advertises compression features.  This encodes requests only; the
 * transport/service state machine lives in [AdbClient.push].
 */
object AdbSync {
    private fun id(a: Char, b: Char, c: Char, d: Char): Int =
        a.code or (b.code shl 8) or (c.code shl 16) or (d.code shl 24)

    val SEND: Int = id('S', 'E', 'N', 'D')
    val DATA: Int = id('D', 'A', 'T', 'A')
    val DONE: Int = id('D', 'O', 'N', 'E')
    val OKAY: Int = id('O', 'K', 'A', 'Y')
    val FAIL: Int = id('F', 'A', 'I', 'L')
    val QUIT: Int = id('Q', 'U', 'I', 'T')

    /** Regular file, mode 0644 (`S_IFREG | 0644`). */
    const val MODE_REGULAR_0644 = 0x81A4

    /** Regular file, mode 0755. */
    const val MODE_REGULAR_0755 = 0x81ED

    private fun request(command: Int, body: ByteArray = ByteArray(0)): ByteArray {
        val out = ByteArray(8 + body.size)
        AdbWire.putU32(out, 0, command.toLong() and 0xFFFFFFFFL)
        AdbWire.putU32(out, 4, body.size.toLong())
        System.arraycopy(body, 0, out, 8, body.size)
        return out
    }

    val STAT: Int = id('S', 'T', 'A', 'T')

    /** `SEND` request body: `<absolute path>,<decimal mode>` (AOSP v1 layout). */
    fun send(path: String, mode: Int = MODE_REGULAR_0644): ByteArray =
        request(SEND, "$path,$mode".toByteArray(StandardCharsets.UTF_8))

    fun stat(path: ByteArray): ByteArray = request(STAT, path)

    fun data(bytes: ByteArray, offset: Int, length: Int): ByteArray {
        require(offset >= 0 && length >= 0 && offset + length <= bytes.size) { "sync DATA 范围无效" }
        require(length <= AdbConstants.SYNC_DATA_MAX) {
            "sync DATA 分块 $length 字节超过 ${AdbConstants.SYNC_DATA_MAX} 字节上限"
        }
        val out = ByteArray(8 + length)
        AdbWire.putU32(out, 0, DATA.toLong() and 0xFFFFFFFFL)
        AdbWire.putU32(out, 4, length.toLong())
        System.arraycopy(bytes, offset, out, 8, length)
        return out
    }

    fun done(mtimeSeconds: Int = 0): ByteArray = request(DONE, AdbWire.le32(mtimeSeconds))

    fun quit(): ByteArray = request(QUIT)

    /** The four-byte id of a sync response payload, or `-1` when truncated. */
    fun responseId(payload: ByteArray): Int =
        if (payload.size < 4) -1 else AdbWire.u32(payload, 0).toInt()

    /** Decode a `FAIL` response body (`u32 length` + UTF-8 message). */
    fun failureMessage(payload: ByteArray): String {
        if (payload.size < 8) return ""
        val length = AdbWire.u32(payload, 4)
        if (length <= 0 || 8 + length > payload.size) return ""
        return String(payload, 8, length.toInt(), StandardCharsets.UTF_8).trim()
    }
}

/**
 * Incremental decoder for the byte stream of `sync:` responses.
 *
 * The device writes sync responses into its service socket and the ADB
 * transport may coalesce several responses into one WRTE payload, so responses
 * are buffered and consumed one at a time instead of assuming one payload ==
 * one response.
 */
internal class AdbSyncResponseDecoder {
    private var pending: ByteArray = ByteArray(0)

    fun feed(payload: ByteArray) {
        pending += payload
    }

    /** One decoded response, or `null` when more bytes are needed. */
    fun take(): AdbSyncStatus? {
        if (pending.size < 4) return null
        val id = AdbSync.responseId(pending)
        if (id == AdbSync.OKAY) {
            pending = pending.copyOfRange(4, pending.size)
            return AdbSyncStatus.Okay
        }
        if (id != AdbSync.FAIL) {
            throw AdbException("ADB sync 响应无效（id=0x${id.toString(16)}）。")
        }
        if (pending.size < 8) return null
        val length = AdbWire.u32(pending, 4)
        if (length > MAX_MESSAGE) {
            throw AdbException("ADB sync FAIL 消息长度 $length 超过上限。")
        }
        if (pending.size < 8 + length) return null
        val message = String(pending, 8, length.toInt(), StandardCharsets.UTF_8).trim()
        pending = pending.copyOfRange(8 + length.toInt(), pending.size)
        return AdbSyncStatus.Failed(message.ifEmpty { "设备未提供原因" })
    }

    private companion object {
        const val MAX_MESSAGE = 64 * 1024
    }
}

internal sealed class AdbSyncStatus {
    object Okay : AdbSyncStatus()

    data class Failed(val message: String) : AdbSyncStatus()
}

/** One typed ADB failure; [status] is the HTTP status the route should use. */
class AdbException(
    message: String,
    val status: Int = 400,
) : Exception(message)

/** One ADB packet. Payload length is limited to [AdbConstants.MAX_DATA]. */
data class AdbPacket(
    val command: Int,
    val arg0: Int,
    val arg1: Int,
    val payload: ByteArray = ByteArray(0),
) {
    fun encode(): ByteArray = AdbPacketCodec.encode(this)

    /** Banner text for CNXN packets (host or device), trimming C terminators. */
    fun banner(): String = String(payload, StandardCharsets.UTF_8).trimEnd('\u0000')
}

/** Little-endian helpers shared by the packet codec and the tests. */
internal object AdbWire {
    fun le32(value: Int): ByteArray {
        val out = ByteArray(4)
        putU32(out, 0, value.toLong() and 0xFFFFFFFFL)
        return out
    }

    fun putU32(target: ByteArray, offset: Int, value: Long) {
        for (byte in 0 until 4) target[offset + byte] = ((value ushr (8 * byte)) and 0xFF).toByte()
    }

    fun u32(source: ByteArray, offset: Int): Long {
        var value = 0L
        for (byte in 0 until 4) value = value or ((source[offset + byte].toLong() and 0xFF) shl (8 * byte))
        return value
    }
}

/** Standard CRC-32 (IEEE 802.3) of the packet payload. */
object AdbCrc32 {
    private val table = IntArray(256).also { table ->
        for (index in 0 until 256) {
            var value = index
            repeat(8) {
                value = if (value and 1 != 0) (value ushr 1) xor 0xEDB88320.toInt() else value ushr 1
            }
            table[index] = value
        }
    }

    fun of(data: ByteArray): Int {
        var crc = 0xFFFFFFFF.toInt()
        for (byte in data) {
            crc = (crc ushr 8) xor table[(crc xor byte.toInt()) and 0xFF]
        }
        return crc.inv()
    }
}

/**
 * Legacy ADB `data_check` is a byte sum, not a CRC.  Protocol versions at or
 * above `A_VERSION_SKIP_CHECKSUM` (0x01000001) send 0 and receivers ignore the
 * field; accept all three forms on decode for compatibility with older
 * devices and test fixtures.
 */
object AdbChecksum {
    fun sum(data: ByteArray): Int {
        var total = 0
        for (byte in data) total += byte.toInt() and 0xFF
        return total
    }
}

/**
 * Encode/decode one ADB packet.
 *
 * [encode] writes the 24-byte header (command, arg0, arg1, data_length,
 * data_crc32, `command ^ 0xFFFFFFFF`) followed by the payload.
 */
object AdbPacketCodec {
    fun encode(packet: AdbPacket): ByteArray {
        require(packet.payload.size <= AdbConstants.MAX_DATA) {
            "ADB 数据负载 ${packet.payload.size} 字节超过 256 KiB 上限"
        }
        val out = ByteArray(AdbConstants.HEADER_SIZE + packet.payload.size)
        AdbWire.putU32(out, 0, packet.command.toLong() and 0xFFFFFFFFL)
        AdbWire.putU32(out, 4, packet.arg0.toLong() and 0xFFFFFFFFL)
        AdbWire.putU32(out, 8, packet.arg1.toLong() and 0xFFFFFFFFL)
        AdbWire.putU32(out, 12, packet.payload.size.toLong())
        // CNXN/AUTH are sent before the peer version is known, so use the
        // legacy byte-sum checksum (AOSP calculate_apacket_checksum); modern
        // adbd ignores it after A_VERSION_SKIP_CHECKSUM.
        AdbWire.putU32(out, 16, AdbChecksum.sum(packet.payload).toLong())
        val magic = packet.command xor 0xFFFFFFFF.toInt()
        AdbWire.putU32(out, 20, magic.toLong() and 0xFFFFFFFFL)
        System.arraycopy(packet.payload, 0, out, AdbConstants.HEADER_SIZE, packet.payload.size)
        return out
    }

    /** Decode exactly one complete packet (header + payload). */
    fun decode(data: ByteArray): AdbPacket {
        require(data.size >= AdbConstants.HEADER_SIZE) {
            "ADB 数据包不完整：${data.size} 字节少于 24 字节包头"
        }
        val command = AdbWire.u32(data, 0).toInt()
        val arg0 = AdbWire.u32(data, 4).toInt()
        val arg1 = AdbWire.u32(data, 8).toInt()
        val length = AdbWire.u32(data, 12)
        require(length <= AdbConstants.MAX_DATA.toLong()) {
            "ADB 数据包负载 $length 字节超过 256 KiB 上限"
        }
        require(data.size.toLong() == AdbConstants.HEADER_SIZE + length) {
            "ADB 数据包长度不一致：头声明 $length 字节，实际 ${data.size - AdbConstants.HEADER_SIZE} 字节"
        }
        val expectedCrc = AdbWire.u32(data, 16)
        val magic = AdbWire.u32(data, 20)
        val expectedMagic = (command xor 0xFFFFFFFF.toInt()).toLong() and 0xFFFFFFFFL
        require(magic == expectedMagic) {
            "ADB 数据包 magic 校验失败：0x${magic.toString(16)} != 0x${expectedMagic.toString(16)}"
        }
        val payload = ByteArray(length.toInt())
        System.arraycopy(data, AdbConstants.HEADER_SIZE, payload, 0, payload.size)
        val legacySum = AdbChecksum.sum(payload).toLong() and 0xFFFFFFFFL
        val crc = AdbCrc32.of(payload).toLong() and 0xFFFFFFFFL
        require(expectedCrc == 0L || expectedCrc == legacySum || expectedCrc == crc) {
            "ADB 数据包校验失败（checksum=0x${expectedCrc.toString(16)}）"
        }
        return AdbPacket(command, arg0, arg1, payload)
    }

    fun cnxn(version: Int = AdbConstants.VERSION, maxData: Int = AdbConstants.HOST_MAX_DATA): AdbPacket =
        AdbPacket(AdbConstants.CNXN, version, maxData, AdbConstants.HOST_BANNER.toByteArray(StandardCharsets.UTF_8))

    fun auth(type: Int, data: ByteArray): AdbPacket = AdbPacket(AdbConstants.AUTH, type, 0, data)

    fun open(localId: Int, service: String): AdbPacket =
        AdbPacket(
            AdbConstants.OPEN,
            localId,
            0,
            service.toByteArray(StandardCharsets.UTF_8) + byteArrayOf(0),
        )

    fun okay(localId: Int, remoteId: Int): AdbPacket = AdbPacket(AdbConstants.OKAY, localId, remoteId)

    fun wrte(localId: Int, remoteId: Int, data: ByteArray): AdbPacket =
        AdbPacket(AdbConstants.WRTE, localId, remoteId, data)

    fun clse(localId: Int, remoteId: Int): AdbPacket = AdbPacket(AdbConstants.CLSE, localId, remoteId)
}

/**
 * Buffered packet reader over a [BulkTransport].
 *
 * `UsbDeviceConnection.bulkTransfer` returns arbitrary chunk sizes and may
 * return an empty array on timeout, so the reader accumulates bytes and
 * exposes whole packets with one absolute deadline.
 */
internal class AdbPacketReader(
    private val transport: BulkTransport,
    private val readTimeoutMs: Int,
) {
    private var chunk: ByteArray = ByteArray(0)
    private var offset = 0

    fun readPacket(deadline: Long): AdbPacket? {
        val header = readExactly(AdbConstants.HEADER_SIZE, deadline) ?: return null
        val command = AdbWire.u32(header, 0).toInt()
        val arg0 = AdbWire.u32(header, 4).toInt()
        val arg1 = AdbWire.u32(header, 8).toInt()
        val length = AdbWire.u32(header, 12)
        if (length > AdbConstants.MAX_DATA.toLong()) {
            throw AdbException("ADB 数据包负载 ${length} 字节超过 256 KiB 上限；连接可能已串包。")
        }
        val expectedCrc = AdbWire.u32(header, 16)
        val magic = AdbWire.u32(header, 20)
        val expectedMagic = (command xor 0xFFFFFFFF.toInt()).toLong() and 0xFFFFFFFFL
        if (magic != expectedMagic) {
            throw AdbException("ADB 数据包 magic 校验失败；连接可能已串包或设备不是 adbd。")
        }
        val payload = if (length > 0) {
            readExactly(length.toInt(), deadline)
                ?: throw AdbException("ADB 数据包负载读取超时（$length 字节）。")
        } else {
            ByteArray(0)
        }
        val legacySum = AdbChecksum.sum(payload).toLong() and 0xFFFFFFFFL
        val crc = AdbCrc32.of(payload).toLong() and 0xFFFFFFFFL
        if (expectedCrc != 0L && expectedCrc != legacySum && expectedCrc != crc) {
            throw AdbException("ADB 数据包校验失败；连接可能已串包。")
        }
        return AdbPacket(command, arg0, arg1, payload)
    }

    private fun readExactly(count: Int, deadline: Long): ByteArray? {
        if (count == 0) return ByteArray(0)
        val out = ByteArray(count)
        var filled = 0
        while (filled < count) {
            if (offset < chunk.size) {
                val take = minOf(chunk.size - offset, count - filled)
                System.arraycopy(chunk, offset, out, filled, take)
                offset += take
                filled += take
                continue
            }
            val now = System.currentTimeMillis()
            if (now >= deadline) return null
            val wait = minOf(readTimeoutMs.toLong(), deadline - now).coerceAtLeast(1L).toInt()
            chunk = transport.read(READ_CHUNK, wait)
            offset = 0
            if (chunk.isEmpty()) {
                // Transport timeout tick: loop so the caller deadline stays authoritative.
                continue
            }
        }
        return out
    }

    private companion object {
        const val READ_CHUNK = 64 * 1024
    }
}

/** One `shell:<command>` result. */
data class AdbShellResult(
    val stdout: String,
    val stderr: String,
    val exitCode: Int?,
    val timedOut: Boolean = false,
    val truncated: Boolean = false,
)

/**
 * ADB connection state machine over one bulk transport.
 *
 * Usage: `AdbClient(transport, auth).connect().shell("id")`, then [close].
 * One instance owns one USB pipe; the server serialises verification calls.
 */
class AdbClient(
    private val transport: BulkTransport,
    private val auth: AdbAuth? = null,
    private val connectTimeoutMs: Int = 10_000,
    private val shellTimeoutMs: Int = 30_000,
    private val syncTimeoutMs: Int = 120_000,
    private val readTimeoutMs: Int = 500,
    private val logger: (String) -> Unit = {},
) {
    private val reader = AdbPacketReader(transport, readTimeoutMs)
    private var nextLocalId = 1
    private var connected = false
    private var authRounds = 0

    var deviceBanner: String = ""
        private set
    var deviceFeatures: Set<String> = emptySet()
        private set
    var authUsed: Boolean = false
        private set
    var connectMillis: Long = 0
        private set
    val isConnected: Boolean get() = connected

    /** Send CNXN, answer AUTH if asked, and wait for the device CNXN banner. */
    fun connect(): AdbClient {
        check(!connected) { "ADB 连接已建立" }
        val started = System.currentTimeMillis()
        send(AdbPacketCodec.cnxn())
        logger("ADB: 已发送 CNXN 握手")
        val deadline = started + connectTimeoutMs
        var nextResend = started + 1000
        while (true) {
            val now = System.currentTimeMillis()
            if (now >= deadline) {
                throw AdbException(
                    "ADB 连接超时：${connectTimeoutMs / 1000} 秒内没有收到设备 CNXN 响应。" +
                        "请确认相机已 Root 启动、adbd 已运行，并重新插拔 USB。",
                )
            }
            val packet = reader.readPacket(minOf(deadline, nextResend))
            if (packet == null) {
                // Some gadget adbd implementations ignore the first CNXN while
                // the USB function is still settling; resend the idempotent
                // handshake once per second until the deadline.
                if (System.currentTimeMillis() >= nextResend) {
                    send(AdbPacketCodec.cnxn())
                    nextResend += 1000
                    logger("ADB: 重发 CNXN 握手")
                }
                continue
            }
            when (packet.command) {
                AdbConstants.CNXN -> {
                    val banner = packet.banner()
                    if (!banner.startsWith("device::")) {
                        throw AdbException("ADB 握手失败：设备 banner 不是 device:: 开头。")
                    }
                    deviceBanner = banner
                    deviceFeatures = parseFeatures(banner)
                    connectMillis = System.currentTimeMillis() - started
                    connected = true
                    logger(
                        "ADB: CNXN 握手完成 version=0x%08x maxdata=%d features=%s".format(
                            packet.arg0,
                            packet.arg1,
                            deviceFeatures.joinToString(","),
                        ),
                    )
                    return this
                }
                AdbConstants.AUTH -> handleAuth(packet)
                else -> throw AdbException(
                    "ADB 握手失败：收到未知命令 0x%08x。".format(packet.command),
                )
            }
        }
    }

    /**
     * Run one fixed shell command over the ADB `shell` service.
     *
     * When the device advertises `shell_v2` the request uses the modern
     * `shell,v2,raw:<command>` form (shell protocol framing, separate
     * stdout/stderr and an exit packet).  If that service is rejected the
     * client falls back to the legacy `shell:<command>` raw merged stream.
     *
     * The command string is passed verbatim; callers must only pass constants
     * from [AdbRootVerification] (never HTTP/user input).
     */
    fun shell(command: String, timeoutMs: Int = shellTimeoutMs): AdbShellResult {
        check(connected) { "ADB 连接尚未建立" }
        if (deviceFeatures.contains("shell_v2")) {
            try {
                return shellService(command, timeoutMs, useShellProtocol = true)
            } catch (_: ShellServiceUnavailable) {
                logger("ADB: 设备拒绝 shell,v2 服务，回退到传统 shell 流")
            }
        }
        return try {
            shellService(command, timeoutMs, useShellProtocol = false)
        } catch (_: ShellServiceUnavailable) {
            throw AdbException("ADB shell 服务打开失败（设备直接关闭了连接）。")
        }
    }

    private fun shellService(
        command: String,
        timeoutMs: Int,
        useShellProtocol: Boolean,
    ): AdbShellResult {
        val localId = nextLocalId
        nextLocalId += 1
        var remoteId = 0
        var opening = true
        val deadline = System.currentTimeMillis() + timeoutMs
        val service = if (useShellProtocol) "shell,v2,raw:$command" else "shell:$command"
        send(AdbPacketCodec.open(localId, service))

        val collector = ShellOutputCollector(AdbConstants.SHELL_MAX_OUTPUT)
        val decoder = if (useShellProtocol) ShellProtocolDecoder(collector) else null
        while (true) {
            val packet = reader.readPacket(deadline)
            if (packet == null) {
                // Timeout: best-effort teardown, then report what was collected.
                runCatching { send(AdbPacketCodec.clse(localId, remoteId)) }
                return collector.result(timedOut = true)
            }
            when (packet.command) {
                AdbConstants.OKAY -> {
                    if (opening) {
                        if (packet.arg1 != localId) {
                            throw AdbException("ADB shell 打开失败：OKAY 目标连接号不匹配。")
                        }
                        remoteId = packet.arg0
                        opening = false
                    }
                }
                AdbConstants.WRTE -> {
                    if (opening || packet.arg1 != localId) {
                        // Not addressed to this connection; ignore stray data.
                        continue
                    }
                    if (decoder != null) decoder.feed(packet.payload) else collector.feedRaw(packet.payload)
                    send(AdbPacketCodec.okay(localId, remoteId))
                }
                AdbConstants.CLSE -> {
                    if (opening) throw ShellServiceUnavailable()
                    if (packet.arg1 != localId) continue
                    runCatching { send(AdbPacketCodec.clse(localId, remoteId)) }
                    if (decoder != null && decoder.hasIncompletePacket()) collector.markTruncated()
                    return collector.result(timedOut = false)
                }
                AdbConstants.AUTH -> handleAuth(packet)
                else -> throw AdbException(
                    "ADB shell 失败：收到未知命令 0x%08x。".format(packet.command),
                )
            }
        }
    }

    fun close() {
        connected = false
        runCatching { transport.close() }
    }

    // ---------------------------------------------------------------- sync push

    /**
     * Upload one file with the legacy `sync:` service.
     *
     * The caller verifies the result with `sha256sum` over a shell afterwards
     * (device-host staging in [RemotePackageDevice]); this method only ensures
     * every sync request was acknowledged by the device.  It encodes no HTTP
     * or user input: paths are built by [RemotePackageDevice] from fixed
     * constants plus a generated token.
     */
    fun push(
        remotePath: String,
        data: ByteArray,
        mode: Int = AdbSync.MODE_REGULAR_0644,
        timeoutMs: Int = syncTimeoutMs,
    ) {
        check(connected) { "ADB 连接尚未建立" }
        require(remotePath.startsWith("/")) { "ADB sync 目标必须是绝对路径" }
        require(!remotePath.contains('\u0000')) { "ADB sync 目标路径不能包含 NUL" }
        val pathBytes = remotePath.toByteArray(StandardCharsets.UTF_8)
        require(pathBytes.size <= AdbConstants.SYNC_PATH_MAX) {
            "ADB sync 目标路径 ${pathBytes.size} 字节超过 ${AdbConstants.SYNC_PATH_MAX} 字节上限"
        }
        val localId = nextLocalId
        nextLocalId += 1
        var remoteId = 0
        val deadline = System.currentTimeMillis() + timeoutMs
        send(AdbPacketCodec.open(localId, AdbConstants.SYNC_SERVICE))
        logger("ADB sync: 已打开 sync: 服务，等待设备 OKAY")
        remoteId = waitForSyncOkay(localId, deadline)
        logger("ADB sync: 服务已就绪 remoteId=$remoteId，先发送 STAT")
        try {
            // Desktop adb v1 always stats the target first; mirror that exactly.
            val stat = syncRequestPayload(
                localId,
                remoteId,
                AdbSync.stat(pathBytes),
                deadline,
                expectStatusOnly = false,
            )
            logger("ADB sync: STAT 响应 ${stat.size} 字节: ${stat.joinToString("") { "%02x".format(it) }}")
            logger("ADB sync: 发送 SEND")
            // Some engineering adbd builds accept SEND without emitting its OKAY
            // response until DATA arrives; tolerance is logged and bounded.
            try {
                syncRequest(
                    localId,
                    remoteId,
                    AdbSync.send(remotePath, mode),
                    minOf(deadline, System.currentTimeMillis() + SEND_ACK_TIMEOUT_MS),
                )
            } catch (error: AdbException) {
                // Only an ack *timeout* is tolerated; a device FAIL is a real
                // rejection and must surface to the caller.
                if (error.message.orEmpty().contains("超时")) {
                    logger("ADB sync: SEND 未收到 OKAY（${error.message}），继续发送 DATA")
                } else {
                    throw error
                }
            }
            logger("ADB sync: SEND 已确认，开始发送 ${data.size} 字节")
            var offset = 0
            while (offset < data.size) {
                val length = minOf(AdbConstants.SYNC_DATA_MAX, data.size - offset)
                syncRequest(localId, remoteId, AdbSync.data(data, offset, length), deadline)
                offset += length
            }
            syncRequest(localId, remoteId, AdbSync.done(), deadline)
            logger("ADB sync: 已上传 $remotePath（${data.size} 字节）")
        } finally {
            closeSyncService(localId, remoteId)
        }
    }

    private fun waitForSyncOkay(localId: Int, deadline: Long): Int {
        while (true) {
            val packet = reader.readPacket(deadline)
                ?: throw AdbException("ADB sync 服务打开超时（设备没有响应）。")
            when (packet.command) {
                AdbConstants.OKAY -> {
                    if (packet.arg1 != localId) continue
                    return packet.arg0
                }
                AdbConstants.CLSE -> {
                    if (packet.arg1 != localId) continue
                    throw AdbException("ADB sync 服务被设备拒绝（设备可能不支持 sync 传输）。")
                }
                AdbConstants.AUTH -> handleAuth(packet)
                AdbConstants.WRTE -> continue // stray data from an earlier closed service
                else -> throw AdbException("ADB sync 失败：收到未知命令 0x%08x。".format(packet.command))
            }
        }
    }

    /**
     * Like [syncRequest] but returns the raw response payload.  Used for the
     * `STAT` probe where the response is a 16-byte stat struct, not a status.
     */
    private fun syncRequestPayload(
        localId: Int,
        remoteId: Int,
        payload: ByteArray,
        deadline: Long,
        expectStatusOnly: Boolean,
    ): ByteArray {
        send(AdbPacketCodec.wrte(localId, remoteId, payload))
        while (true) {
            val packet = reader.readPacket(deadline)
                ?: throw AdbException("ADB sync 响应超时（设备没有确认上传分块）。")
            logger(
                "ADB sync: 收到包 cmd=0x%08x arg0=%d arg1=%d len=%d".format(
                    packet.command,
                    packet.arg0,
                    packet.arg1,
                    packet.payload.size,
                ),
            )
            when (packet.command) {
                AdbConstants.WRTE -> {
                    if (packet.arg1 != localId) continue
                    send(AdbPacketCodec.okay(localId, remoteId))
                    return packet.payload
                }
                AdbConstants.CLSE -> {
                    if (packet.arg1 != localId) continue
                    throw AdbException("ADB sync 服务在传输过程中被设备关闭。")
                }
                AdbConstants.AUTH -> handleAuth(packet)
                AdbConstants.OKAY -> continue
                else -> throw AdbException("ADB sync 失败：收到未知命令 0x%08x。".format(packet.command))
            }
        }
    }

    /** Send one sync request and consume exactly one sync response. */
    private fun syncRequest(localId: Int, remoteId: Int, payload: ByteArray, deadline: Long) {
        send(AdbPacketCodec.wrte(localId, remoteId, payload))
        val decoder = AdbSyncResponseDecoder()
        while (true) {
            val packet = reader.readPacket(deadline)
                ?: throw AdbException("ADB sync 响应超时（设备没有确认上传分块）。")
            logger(
                "ADB sync: 收到包 cmd=0x%08x arg0=%d arg1=%d len=%d".format(
                    packet.command,
                    packet.arg0,
                    packet.arg1,
                    packet.payload.size,
                ),
            )
            when (packet.command) {
                AdbConstants.WRTE -> {
                    if (packet.arg1 != localId) continue
                    send(AdbPacketCodec.okay(localId, remoteId))
                    decoder.feed(packet.payload)
                    logger(
                        "ADB sync: 响应 payload ${packet.payload.size}B hex=" +
                            packet.payload.take(64).joinToString("") { "%02x".format(it) },
                    )
                    when (val status = decoder.take()) {
                        null -> continue
                        is AdbSyncStatus.Okay -> return
                        is AdbSyncStatus.Failed -> throw AdbException(
                            "ADB sync 被设备拒绝：${status.message}",
                        )
                    }
                }
                AdbConstants.CLSE -> {
                    if (packet.arg1 != localId) continue
                    throw AdbException("ADB sync 服务在传输过程中被设备关闭。")
                }
                AdbConstants.AUTH -> handleAuth(packet)
                AdbConstants.OKAY -> continue
                else -> throw AdbException("ADB sync 失败：收到未知命令 0x%08x。".format(packet.command))
            }
        }
    }

    /**
     * Send `QUIT` and drain the device `CLSE` so the next service starts on a
     * clean stream.  Best effort: a timeout here never hides a push failure.
     */
    private fun closeSyncService(localId: Int, remoteId: Int) {
        if (remoteId == 0) return
        runCatching {
            send(AdbPacketCodec.wrte(localId, remoteId, AdbSync.quit()))
            val deadline = System.currentTimeMillis() + SYNC_CLOSE_TIMEOUT_MS
            while (true) {
                val packet = reader.readPacket(deadline) ?: break
                when (packet.command) {
                    AdbConstants.CLSE -> {
                        if (packet.arg1 == localId) {
                            runCatching { send(AdbPacketCodec.clse(localId, remoteId)) }
                            break
                        }
                    }
                    AdbConstants.WRTE -> runCatching { send(AdbPacketCodec.okay(localId, remoteId)) }
                    AdbConstants.OKAY, AdbConstants.AUTH -> Unit
                    else -> break
                }
            }
        }
        runCatching { send(AdbPacketCodec.clse(localId, remoteId)) }
    }

    // ------------------------------------------------------------- internals

    private fun send(packet: AdbPacket) {
        // Desktop adb writes the 24-byte header and the payload as two
        // separate USB transfers (transport_usb.cpp).  Some gadget adbd
        // implementations behave differently when both are coalesced, so
        // follow the desktop framing exactly.
        val encoded = packet.encode()
        if (!transport.write(encoded.copyOfRange(0, AdbConstants.HEADER_SIZE), WRITE_TIMEOUT_MS)) {
            throw AdbException("ADB 写入失败：USB 包头传输被拒绝（设备可能已断开）。")
        }
        if (encoded.size > AdbConstants.HEADER_SIZE) {
            if (!transport.write(
                    encoded.copyOfRange(AdbConstants.HEADER_SIZE, encoded.size),
                    WRITE_TIMEOUT_MS,
                )) {
                throw AdbException("ADB 写入失败：USB 负载传输被拒绝（设备可能已断开）。")
            }
        }
    }

    private fun handleAuth(packet: AdbPacket) {
        val type = packet.arg0
        if (type != AdbConstants.AUTH_TOKEN) {
            throw AdbException("ADB 授权失败：设备发送了不支持的 AUTH 类型 $type。")
        }
        val credentials = auth
            ?: throw AdbException(
                "设备要求 ADB RSA 授权，但应用内没有可用的 adb 私钥，无法完成授权；" +
                    "需要 App 的 adb 私钥（files/adb/adbkey）或工程 adbd 免授权模式。",
            )
        if (authRounds >= AdbConstants.MAX_AUTH_ATTEMPTS) {
            throw AdbException(
                "ADB 授权被拒绝：相机未信任本机 adb 公钥。请在相机上允许调试授权，" +
                    "或把已授权的 adb 私钥放到 App 私有目录 files/adb/adbkey 后重试。",
            )
        }
        authRounds += 1
        authUsed = true
        val token = packet.payload
        val response = if (token.isEmpty()) {
            logger("ADB: 设备请求公钥（AUTH type 3）")
            AdbPacketCodec.auth(AdbConstants.AUTH_RSAPUBLICKEY, credentials.publicKey())
        } else {
            logger("ADB: 对设备 AUTH token 签名（第 $authRounds 轮）")
            AdbPacketCodec.auth(AdbConstants.AUTH_SIGNATURE, credentials.signToken(token))
        }
        send(response)
    }

    private fun parseFeatures(banner: String): Set<String> {
        val features = banner.substringAfter("features=", "")
        return features.split(',')
            .map { it.trim() }
            .filter { it.isNotEmpty() }
            .toSet()
    }

    /** Internal signal: the device closed the shell service before OKAY. */
    private class ShellServiceUnavailable : Exception()

    private companion object {
        const val WRITE_TIMEOUT_MS = 5_000
        const val SYNC_CLOSE_TIMEOUT_MS = 2_000L
        const val SEND_ACK_TIMEOUT_MS = 2_000L
    }
}

/** Host RSA identity used to answer ADB AUTH tokens. */
interface AdbAuth {
    /** Sign the 20-byte SHA-1 token with RSASSA-PKCS1-v1_5 (SHA-1 DigestInfo). */
    fun signToken(token: ByteArray): ByteArray

    /** The `adb` 524-byte RSAPublicKey binary layout. */
    fun publicKey(): ByteArray
}

/** Convert an RSA public key to the Android `adbd` RSAPublicKey wire format. */
object AdbPublicKeyFormat {
    const val LENGTH = 524

    /**
     * Little-endian `struct RSAPublicKey`:
     * `u32 len(524)`, `u32 n0inv`, `u8 n[256]`, `u8 rr[256]`, `u32 exponent`.
     *
     * `n0inv = -1 / n[0] mod 2^32`, `rr = 2^4096 mod n`; both are the Montgomery
     * helpers `adbd` reconstructs the key with.
     */
    fun encode(publicKey: PublicKey): ByteArray {
        val rsa = publicKey as? RSAPublicKey
            ?: throw IllegalArgumentException("ADB 授权公钥必须是 RSA 公钥")
        val modulus = rsa.modulus
        if (modulus.bitLength() > 2048) {
            throw IllegalArgumentException("ADB 授权公钥超过 RSA-2048")
        }
        val n = leFixed(modulus, 256)
        val rr = leFixed(BigInteger.ONE.shiftLeft(4096).mod(modulus), 256)
        val n0 = modulus.and(MASK32)
        val inverse = n0.modInverse(TWO_POW_32)
        val n0inv = TWO_POW_32.subtract(inverse)
        val out = ByteArray(LENGTH)
        AdbWire.putU32(out, 0, LENGTH.toLong())
        AdbWire.putU32(out, 4, n0inv.toLong())
        System.arraycopy(n, 0, out, 8, 256)
        System.arraycopy(rr, 0, out, 264, 256)
        AdbWire.putU32(out, 520, rsa.publicExponent.toLong())
        return out
    }

    private fun leFixed(value: BigInteger, size: Int): ByteArray {
        val raw = value.toByteArray() // big-endian, may carry a leading 0x00
        val out = ByteArray(size)
        var source = raw.size - 1
        var target = 0
        while (source >= 0 && target < size) {
            out[target] = raw[source]
            target += 1
            source -= 1
        }
        return out
    }

    private val MASK32: BigInteger = BigInteger.ONE.shiftLeft(32).subtract(BigInteger.ONE)
    private val TWO_POW_32: BigInteger = BigInteger.ONE.shiftLeft(32)
}

/**
 * RSA-2048 implementation of [AdbAuth].
 *
 * The token from `adbd` already IS a SHA-1 digest, so the signature is a raw
 * PKCS#1 v1.5 signature over `DigestInfo(SHA-1) || token`; hashing the token
 * again (e.g. Java `SHA1withRSA`) would produce a signature `adbd` rejects.
 * `Cipher RSA/ECB/PKCS1Padding` with the private key performs exactly that raw
 * operation on Android and on a plain JVM.
 */
class RsaAdbAuth private constructor(private val keyPair: KeyPair) : AdbAuth {

    override fun signToken(token: ByteArray): ByteArray {
        require(token.size == SHA1_TOKEN_SIZE) {
            "ADB AUTH token 应为 20 字节 SHA-1，实际 ${token.size} 字节"
        }
        val digestInfo = ByteArray(SHA1_DIGEST_INFO_PREFIX.size + token.size)
        System.arraycopy(SHA1_DIGEST_INFO_PREFIX, 0, digestInfo, 0, SHA1_DIGEST_INFO_PREFIX.size)
        System.arraycopy(token, 0, digestInfo, SHA1_DIGEST_INFO_PREFIX.size, token.size)
        val cipher = Cipher.getInstance("RSA/ECB/PKCS1Padding")
        cipher.init(Cipher.ENCRYPT_MODE, keyPair.private)
        return cipher.doFinal(digestInfo)
    }

    override fun publicKey(): ByteArray = AdbPublicKeyFormat.encode(keyPair.public)

    companion object {
        private const val SHA1_TOKEN_SIZE = 20

        /** DER prefix of `DigestInfo(SHA-1, …)` (15 bytes). */
        private val SHA1_DIGEST_INFO_PREFIX = byteArrayOf(
            0x30, 0x21, 0x30, 0x09, 0x06, 0x05, 0x2B, 0x0E, 0x03, 0x02, 0x1A,
            0x05, 0x00, 0x04, 0x14,
        )

        fun generate(): RsaAdbAuth {
            val generator = KeyPairGenerator.getInstance("RSA")
            generator.initialize(2048)
            return RsaAdbAuth(generator.generateKeyPair())
        }

        fun fromKeyPair(keyPair: KeyPair): RsaAdbAuth = RsaAdbAuth(keyPair)

        fun fromPrivateKey(privateKey: PrivateKey): RsaAdbAuth {
            val crt = privateKey as? RSAPrivateCrtKey
                ?: throw IllegalArgumentException("adb 私钥必须是带 CRT 参数的 RSA 私钥")
            val publicKey = KeyFactory.getInstance("RSA")
                .generatePublic(RSAPublicKeySpec(crt.modulus, crt.publicExponent))
            return RsaAdbAuth(KeyPair(publicKey, privateKey))
        }

        /**
         * Load the app's adb identity from [file], or generate and persist it.
         *
         * The file may be either the App-generated PKCS#8 PEM (like
         * `~/.android/adbkey`) or raw PKCS#8 DER.  A pre-authorized desktop
         * `adbkey` can therefore be copied into the App private directory and
         * reused when the engineering `adbd` demands an already-trusted key.
         */
        fun loadOrCreate(file: File): RsaAdbAuth {
            if (file.isFile) {
                val key = runCatching { parsePrivateKey(file.readBytes()) }.getOrNull()
                if (key != null) return fromPrivateKey(key)
            }
            val generated = generate()
            runCatching {
                file.parentFile?.mkdirs()
                file.writeText(generated.toPem(), StandardCharsets.UTF_8)
                file.setReadable(false, false)
                file.setReadable(true, true)
                file.setWritable(false, false)
                file.setWritable(true, true)
            }
            return generated
        }

        private fun parsePrivateKey(bytes: ByteArray): PrivateKey {
            val text = String(bytes, StandardCharsets.UTF_8)
            val der = if (text.contains("-----BEGIN")) {
                val base64 = text.lineSequence()
                    .filter { !it.contains("-----") }
                    .joinToString("")
                    .replace(Regex("\\s"), "")
                Base64.getDecoder().decode(base64)
            } else {
                bytes
            }
            return KeyFactory.getInstance("RSA").generatePrivate(PKCS8EncodedKeySpec(der))
        }
    }

    private fun toPem(): String {
        val encoded = Base64.getEncoder().encodeToString(keyPair.private.encoded)
        val body = encoded.chunked(64).joinToString("\n")
        return "-----BEGIN PRIVATE KEY-----\n$body\n-----END PRIVATE KEY-----\n"
    }
}

/**
 * Accumulates shell output with a hard memory cap.
 *
 * The cap applies to retained bytes (stdout + stderr); beyond it the stream is
 * drained but discarded and [AdbShellResult.truncated] is set.
 */
internal class ShellOutputCollector(private val maxBytes: Int) {
    private val stdout = StringBuilder()
    private val stderr = StringBuilder()
    private var retained = 0
    var truncated = false
        private set
    var exitCode: Int? = null
        private set
    var exited = false
        private set

    fun feedStdout(data: ByteArray) = feed(stdout, data)

    fun feedStderr(data: ByteArray) = feed(stderr, data)

    fun feedExit(code: Int) {
        exitCode = code
        exited = true
    }

    fun feedRaw(data: ByteArray) = feed(stdout, data)

    fun markTruncated() {
        truncated = true
    }

    private fun feed(target: StringBuilder, data: ByteArray) {
        if (retained >= maxBytes) {
            truncated = true
            return
        }
        val room = maxBytes - retained
        val take = minOf(room, data.size)
        if (take < data.size) truncated = true
        if (take > 0) {
            target.append(String(data, 0, take, StandardCharsets.UTF_8))
            retained += take
        }
    }

    fun result(timedOut: Boolean): AdbShellResult = AdbShellResult(
        stdout = stdout.toString(),
        stderr = stderr.toString(),
        exitCode = exitCode,
        timedOut = timedOut,
        truncated = truncated,
    )
}

/** Incremental decoder for the AOSP shell protocol v2 framing. */
internal class ShellProtocolDecoder(private val collector: ShellOutputCollector) {
    private var pending: ByteArray = ByteArray(0)
    private var failed = false

    fun feed(chunk: ByteArray) {
        if (failed) return
        pending = pending + chunk
        while (pending.size >= 5) {
            val id = pending[0].toInt() and 0xFF
            val length = AdbWire.u32(pending, 1)
            if (length > MAX_PACKET) {
                failed = true
                throw AdbException("ADB shell 协议包长度 $length 超过上限。")
            }
            if (pending.size < 5 + length.toInt()) return
            val data = pending.copyOfRange(5, 5 + length.toInt())
            pending = pending.copyOfRange(5 + length.toInt(), pending.size)
            when (id) {
                AdbConstants.SHELL_ID_STDOUT -> collector.feedStdout(data)
                AdbConstants.SHELL_ID_STDERR -> collector.feedStderr(data)
                AdbConstants.SHELL_ID_EXIT -> collector.feedExit(data.firstOrNull()?.toInt()?.and(0xFF) ?: 0)
                AdbConstants.SHELL_ID_CLOSE_STDIN, AdbConstants.SHELL_ID_STDIN -> Unit
                else -> {
                    // Unknown id: ignore the payload to stay forward compatible.
                }
            }
        }
    }

    /** True when the device closed the stream in the middle of a shell packet. */
    fun hasIncompletePacket(): Boolean = pending.isNotEmpty()

    private companion object {
        const val MAX_PACKET = 2 * 1024 * 1024
    }
}
