package dev.action5.workbench

import java.io.ByteArrayOutputStream
import java.security.KeyPair
import java.security.KeyPairGenerator
import java.security.interfaces.RSAPublicKey
import javax.crypto.Cipher

/**
 * Shared JVM fakes for the ADB protocol tests: a scripted `adbd` (CNXN/AUTH/
 * OPEN/WRTE/OKAY/CLSE) plus the [BulkTransport] bridge.
 *
 * No Android class is touched; the fake device reacts to the exact host packets
 * the pure-Kotlin [AdbClient] writes.
 */
internal data class FakeShellOutput(
    val stdout: String = "",
    val stderr: String = "",
    val exitCode: Int = 0,
)

internal object AdbTestKeys {
    fun newKeyPair(): KeyPair {
        val generator = KeyPairGenerator.getInstance("RSA")
        generator.initialize(2048)
        return generator.generateKeyPair()
    }

    private val SHA1_DIGEST_INFO_PREFIX = byteArrayOf(
        0x30, 0x21, 0x30, 0x09, 0x06, 0x05, 0x2B, 0x0E, 0x03, 0x02, 0x1A,
        0x05, 0x00, 0x04, 0x14,
    )

    /** `RSA_verify(NID_sha1, token, sig)` equivalent: decrypt + compare DigestInfo. */
    fun verifySignature(publicKey: RSAPublicKey, token: ByteArray, signature: ByteArray): Boolean = try {
        val cipher = Cipher.getInstance("RSA/ECB/PKCS1Padding")
        cipher.init(Cipher.DECRYPT_MODE, publicKey)
        val expected = SHA1_DIGEST_INFO_PREFIX + token
        cipher.doFinal(signature).contentEquals(expected)
    } catch (_: Exception) {
        false
    }
}

/** Default Root acceptance command output (matches a rooted 0799FF23 boot). */
internal fun defaultShellOutput(command: String): FakeShellOutput = when (command) {
    AdbRootVerification.CMD_ID ->
        FakeShellOutput(stdout = "uid=0(root) gid=0(root) groups=0(root) context=u:r:su:s0\n")
    AdbRootVerification.CMD_CMDLINE ->
        FakeShellOutput(
            stdout = "console=ttyMSM0,115200n8 earlycon=msm_geni_serial,0x99c000 " +
                "androidboot.hardware=qcom androidboot.baseband=apq " +
                "mp_state=engineering androidboot.secure_debug=1 " +
                "androidboot.access_control=1 boot_hsusb_comp=8008\n",
        )
    AdbRootVerification.CMD_BOOT_ID ->
        FakeShellOutput(stdout = "bdfd1d09-e8b2-46b4-9514-02e9a1f4ba19\n")
    AdbRootVerification.CMD_SERVICES ->
        FakeShellOutput(
            stdout = "dji_system=active\ndji_camera3=active\nadbd=active\n",
        )
    else -> FakeShellOutput(stdout = "")
}

/** Builds one shell protocol v2 frame: 1-byte id, u32 LE length, payload. */
internal fun shellFrame(id: Int, data: ByteArray): ByteArray {
    val out = ByteArray(5 + data.size)
    out[0] = id.toByte()
    AdbWire.putU32(out, 1, data.size.toLong())
    System.arraycopy(data, 0, out, 5, data.size)
    return out
}

/**
 * A scripted `adbd`.  [handle] returns the device packets to queue after each
 * host packet; the transport turns them into readable bytes.
 */
internal open class FakeAdbDevice(
    val features: List<String> = listOf("shell_v2", "cmd", "stat_v2"),
    private val requireAuth: Boolean = false,
    private val publicKey: RSAPublicKey? = null,
    var outputFor: (String) -> FakeShellOutput = ::defaultShellOutput,
) {
    val authToken = ByteArray(20) { (it + 1).toByte() }
    val shellRequests = ArrayList<String>()
    var authSignatureRounds = 0
    var denySignature = false
    var publicKeyReceived: ByteArray? = null

    /** When true the device answers OPEN with OKAY and then sends nothing. */
    var silentShell = false

    /** When true the device rejects `shell,v2,raw:` with CLSE (legacy adbd shape). */
    var rejectShellV2 = false

    /** Commands for which the device answers OKAY and then stalls. */
    val silentCommands = HashSet<String>()

    /** Virtual files created through the `sync:` service, keyed by device path. */
    val syncFiles = LinkedHashMap<String, ByteArray>()

    /** Paths for which the device answers a sync FAIL instead of accepting SEND. */
    val syncFailPaths = HashSet<String>()

    /** DATA chunk sizes observed by the fake sync service, in order. */
    val syncDataChunks = ArrayList<Int>()

    private var syncOpen = false
    private var syncPath: String? = null
    private var syncBuffer = java.io.ByteArrayOutputStream()

    private var bannerReplies = 0
    private var openCount = 0

    open fun handle(packet: AdbPacket): List<AdbPacket> = when (packet.command) {
        AdbConstants.CNXN -> {
            bannerReplies += 1
            if (requireAuth && bannerReplies == 1) {
                listOf(AdbPacketCodec.auth(AdbConstants.AUTH_TOKEN, authToken))
            } else {
                listOf(deviceCnxn())
            }
        }
        AdbConstants.AUTH -> handleAuth(packet)
        AdbConstants.OPEN -> handleOpen(packet)
        AdbConstants.WRTE -> handleSyncWrite(packet)
        else -> emptyList()
    }

    /**
     * Minimal legacy `sync:` service: understands one request per WRTE payload
     * (SEND / DATA / DONE / QUIT) and replies with the same sync response ids the
     * real adbd uses.  This is what [AdbClient.push] must speak.
     */
    private fun handleSyncWrite(packet: AdbPacket): List<AdbPacket> {
        if (!syncOpen) return emptyList()
        val payload = packet.payload
        if (payload.size < 8) return emptyList()
        val id = AdbWire.u32(payload, 0).toInt()
        val length = AdbWire.u32(payload, 4).toInt()
        val deviceId = syncDeviceId
        fun response(body: ByteArray) = listOf(
            AdbPacketCodec.wrte(deviceId, packet.arg0, body),
        )
        return when (id) {
            AdbSync.SEND -> {
                val target = String(payload, 8, length, Charsets.UTF_8)
                val path = target.substringBeforeLast(',')
                if (path in syncFailPaths) {
                    val message = "open failed: Permission denied".toByteArray(Charsets.UTF_8)
                    response(
                        "FAIL".toByteArray(Charsets.UTF_8) +
                            AdbWire.le32(message.size) + message,
                    )
                } else {
                    syncPath = path
                    syncBuffer = java.io.ByteArrayOutputStream()
                    response("OKAY".toByteArray(Charsets.UTF_8))
                }
            }
            AdbSync.DATA -> {
                syncDataChunks += length
                syncBuffer.write(payload, 8, length)
                response("OKAY".toByteArray(Charsets.UTF_8))
            }
            AdbSync.DONE -> {
                val path = syncPath
                if (path != null) {
                    syncFiles[path] = syncBuffer.toByteArray()
                }
                response("OKAY".toByteArray(Charsets.UTF_8))
            }
            AdbSync.QUIT -> {
                syncOpen = false
                listOf(AdbPacketCodec.clse(deviceId, packet.arg0))
            }
            else -> response("OKAY".toByteArray(Charsets.UTF_8))
        }
    }

    private fun deviceCnxn(): AdbPacket {
        val banner = "device::ro.product.name=qcs8550_ac204;ro.product.model=AC004;" +
            "features=${features.joinToString(",")}"
        return AdbPacket(
            AdbConstants.CNXN,
            AdbConstants.VERSION,
            AdbConstants.MAX_DATA,
            banner.toByteArray(Charsets.UTF_8),
        )
    }

    private fun handleAuth(packet: AdbPacket): List<AdbPacket> = when (packet.arg0) {
        AdbConstants.AUTH_SIGNATURE -> {
            authSignatureRounds += 1
            val key = publicKey
            val accepted = !denySignature && key != null &&
                AdbTestKeys.verifySignature(key, authToken, packet.payload)
            if (accepted) listOf(deviceCnxn()) else listOf(AdbPacketCodec.auth(AdbConstants.AUTH_TOKEN, authToken))
        }
        AdbConstants.AUTH_RSAPUBLICKEY -> {
            publicKeyReceived = packet.payload
            listOf(deviceCnxn())
        }
        else -> emptyList()
    }

    private var syncDeviceId = 0

    private fun handleOpen(packet: AdbPacket): List<AdbPacket> {
        val service = String(packet.payload, Charsets.UTF_8).trimEnd('\u0000')
        if (service == "sync:") {
            syncOpen = true
            syncDeviceId = 700 + openCount
            openCount += 1
            return listOf(AdbPacketCodec.okay(syncDeviceId, packet.arg0))
        }
        val v2Prefix = "shell,v2,raw:"
        val legacyPrefix = "shell:"
        val useShellProtocol: Boolean
        val command: String
        when {
            service.startsWith(v2Prefix) -> {
                useShellProtocol = true
                command = service.removePrefix(v2Prefix)
            }
            service.startsWith(legacyPrefix) -> {
                useShellProtocol = false
                command = service.removePrefix(legacyPrefix)
            }
            else -> return listOf(AdbPacketCodec.clse(64, packet.arg0))
        }
        shellRequests += command
        val hostLocalId = packet.arg0
        val deviceLocalId = 64 + shellRequests.size
        openCount += 1
        val okay = AdbPacketCodec.okay(deviceLocalId, hostLocalId)
        if (useShellProtocol && rejectShellV2) {
            return listOf(AdbPacketCodec.clse(deviceLocalId, hostLocalId))
        }
        if (silentShell || command in silentCommands) return listOf(okay)
        val output = outputFor(command)
        val stream = if (useShellProtocol) {
            shellFrame(AdbConstants.SHELL_ID_STDOUT, output.stdout.toByteArray(Charsets.UTF_8)) +
                shellFrame(AdbConstants.SHELL_ID_STDERR, output.stderr.toByteArray(Charsets.UTF_8)) +
                shellFrame(AdbConstants.SHELL_ID_EXIT, byteArrayOf(output.exitCode.toByte()))
        } else {
            (output.stdout + output.stderr).toByteArray(Charsets.UTF_8)
        }
        val chunks = stream.toList().chunked(WRTE_CHUNK).map { it.toByteArray() }
        val replies = ArrayList<AdbPacket>()
        replies += okay
        for (chunk in chunks) {
            replies += AdbPacketCodec.wrte(deviceLocalId, hostLocalId, chunk)
        }
        replies += AdbPacketCodec.clse(deviceLocalId, hostLocalId)
        return replies
    }

    private companion object {
        const val WRTE_CHUNK = 64 * 1024
    }
}

/** [BulkTransport] that pumps packets between the test and a [FakeAdbDevice]. */
internal class FakeAdbTransport(private val device: FakeAdbDevice) : BulkTransport {
    private val pending = ArrayDeque<ByteArray>()
    private val inbound = ByteArrayOutputStream()
    val hostPackets = ArrayList<AdbPacket>()
    var closed = false
        private set

    override fun write(data: ByteArray, timeoutMs: Int): Boolean {
        inbound.write(data)
        while (inbound.size() >= AdbConstants.HEADER_SIZE) {
            val bytes = inbound.toByteArray()
            val length = AdbWire.u32(bytes, 12).toInt()
            val total = AdbConstants.HEADER_SIZE + length
            if (bytes.size < total) break
            val packet = AdbPacketCodec.decode(bytes.copyOfRange(0, total))
            inbound.reset()
            if (bytes.size > total) inbound.write(bytes, total, bytes.size - total)
            hostPackets.add(packet)
            for (reply in device.handle(packet)) enqueue(reply.encode())
        }
        return true
    }

    override fun read(maxBytes: Int, timeoutMs: Int): ByteArray {
        if (pending.isEmpty()) return ByteArray(0)
        val first = pending.removeFirst()
        if (first.size <= maxBytes) return first
        pending.addFirst(first.copyOfRange(maxBytes, first.size))
        return first.copyOfRange(0, maxBytes)
    }

    override fun close() {
        closed = true
    }

    fun enqueue(bytes: ByteArray) {
        pending.addLast(bytes)
    }
}

/** Create a connected client over a fake device, or fail the test. */
internal fun connectedClient(
    device: FakeAdbDevice,
    auth: AdbAuth? = null,
    connectTimeoutMs: Int = 1_000,
    shellTimeoutMs: Int = 1_000,
): Pair<AdbClient, FakeAdbTransport> {
    val transport = FakeAdbTransport(device)
    val client = AdbClient(
        transport = transport,
        auth = auth,
        connectTimeoutMs = connectTimeoutMs,
        shellTimeoutMs = shellTimeoutMs,
        readTimeoutMs = 10,
    )
    client.connect()
    return client to transport
}
