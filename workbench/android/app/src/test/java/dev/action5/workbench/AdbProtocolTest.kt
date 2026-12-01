package dev.action5.workbench

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File
import java.math.BigInteger
import java.nio.charset.StandardCharsets
import java.nio.file.Files
import java.util.Base64

/**
 * JVM tests for the pure-Kotlin ADB client: packet framing, CRC/magic, RSA
 * authentication, the CNXN/AUTH/OPEN/WRTE/OKAY/CLSE state machine and shell
 * output handling.  No phone, emulator or USB device is involved.
 */
class AdbProtocolTest {

    // ------------------------------------------------------------ framing

    @Test
    fun `crc32 matches the standard ieee vector`() {
        assertEquals(0xCBF43926.toInt(), AdbCrc32.of("123456789".toByteArray(StandardCharsets.UTF_8)))
        assertEquals(0, AdbCrc32.of(ByteArray(0)))
    }

    @Test
    fun `packet header is little endian with the inverted command magic`() {
        val payload = "host::features=cmd".toByteArray(StandardCharsets.UTF_8)
        val packet = AdbPacket(AdbConstants.CNXN, 0x01000001, 0x40000, payload)
        val encoded = packet.encode()
        assertEquals(AdbConstants.HEADER_SIZE + payload.size, encoded.size)

        fun u32(offset: Int): Long {
            var value = 0L
            for (byte in 0 until 4) value = value or ((encoded[offset + byte].toLong() and 0xFF) shl (8 * byte))
            return value
        }
        assertEquals(AdbConstants.CNXN.toLong() and 0xFFFFFFFFL, u32(0))
        assertEquals(0x01000001L, u32(4))
        assertEquals(0x40000L, u32(8))
        assertEquals(payload.size.toLong(), u32(12))
        assertEquals(AdbChecksum.sum(payload).toLong(), u32(16))
        assertEquals((AdbConstants.CNXN xor 0xFFFFFFFF.toInt()).toLong() and 0xFFFFFFFFL, u32(20))
        assertTrue(encoded.copyOfRange(AdbConstants.HEADER_SIZE, encoded.size).contentEquals(payload))
    }

    @Test
    fun `packet decode roundtrips and preserves payload bytes`() {
        val payload = ByteArray(1024) { (it * 31).toByte() }
        val original = AdbPacket(AdbConstants.WRTE, 7, 9, payload)
        val decoded = AdbPacketCodec.decode(original.encode())
        assertEquals(original.command, decoded.command)
        assertEquals(original.arg0, decoded.arg0)
        assertEquals(original.arg1, decoded.arg1)
        assertTrue(payload.contentEquals(decoded.payload))
    }

    @Test
    fun `cnxn advertises the pinned host feature string and 1 mib maxdata`() {
        val cnxn = AdbPacketCodec.cnxn()
        assertEquals(AdbConstants.CNXN, cnxn.command)
        assertEquals(AdbConstants.VERSION, cnxn.arg0)
        assertEquals(AdbConstants.HOST_MAX_DATA, cnxn.arg1)
        assertEquals(
            "host::features=shell_v2,cmd,stat_v2,ls_v2,apex,abb,fixed_push_symlink_timestamp," +
                "abb_exec,remount_shell,track_app,sendrecv_v2,sendrecv_v2_brotli," +
                "sendrecv_v2_lz4,sendrecv_v2_zstd,sendrecv_v2_dry_run_send," +
                "devicetracker_proto_format,devraw,delayed_ack,openscreen_mdns,app_info,server_status",
            cnxn.banner(),
        )
    }

    @Test
    fun `decode rejects a corrupt magic`() {
        val encoded = AdbPacketCodec.cnxn().encode()
        encoded[20] = (encoded[20] + 1).toByte()
        assertThrows(IllegalArgumentException::class.java) { AdbPacketCodec.decode(encoded) }
    }

    @Test
    fun `decode accepts zero and legacy byte-sum checksums`() {
        val packet = AdbPacket(AdbConstants.WRTE, 1, 2, "hello".toByteArray())
        val zero = packet.encode()
        assertTrue(packet.payload.contentEquals(AdbPacketCodec.decode(zero).payload))
        val legacy = packet.encode()
        AdbWire.putU32(legacy, 16, AdbChecksum.sum(packet.payload).toLong())
        assertTrue(packet.payload.contentEquals(AdbPacketCodec.decode(legacy).payload))
    }

    @Test
    fun `decode rejects a truncated packet and an oversized declared payload`() {
        val encoded = AdbPacketCodec.cnxn().encode()
        assertThrows(IllegalArgumentException::class.java) {
            AdbPacketCodec.decode(encoded.copyOfRange(0, 10))
        }
        assertThrows(IllegalArgumentException::class.java) {
            AdbPacketCodec.decode(encoded.copyOfRange(0, encoded.size - 1))
        }
        val headerOnly = ByteArray(AdbConstants.HEADER_SIZE)
        AdbWire.putU32(headerOnly, 0, AdbConstants.WRTE.toLong())
        AdbWire.putU32(headerOnly, 12, (AdbConstants.MAX_DATA + 1).toLong())
        AdbWire.putU32(headerOnly, 20, (AdbConstants.WRTE xor 0xFFFFFFFF.toInt()).toLong() and 0xFFFFFFFFL)
        assertThrows(IllegalArgumentException::class.java) { AdbPacketCodec.decode(headerOnly) }
    }

    // ------------------------------------------------------------------ auth

    @Test
    fun `auth signature is pkcs1 v1 5 over the sha1 digestinfo`() {
        val keyPair = AdbTestKeys.newKeyPair()
        val auth = RsaAdbAuth.fromKeyPair(keyPair)
        val token = ByteArray(20) { (it + 1).toByte() }
        val signature = auth.signToken(token)
        assertEquals(256, signature.size)
        assertTrue(AdbTestKeys.verifySignature(keyPair.public as java.security.interfaces.RSAPublicKey, token, signature))
        assertFalse(
            AdbTestKeys.verifySignature(
                keyPair.public as java.security.interfaces.RSAPublicKey,
                ByteArray(20) { 9 },
                signature,
            ),
        )
    }

    @Test
    fun `adb public key uses the 524 byte rsapublickey layout`() {
        val keyPair = AdbTestKeys.newKeyPair()
        val rsa = keyPair.public as java.security.interfaces.RSAPublicKey
        val encoded = AdbPublicKeyFormat.encode(rsa)
        assertEquals(524, encoded.size)
        assertEquals(524L, AdbWire.u32(encoded, 0))
        assertEquals(rsa.publicExponent.toLong(), AdbWire.u32(encoded, 520))

        val modulusBytes = encoded.copyOfRange(8, 264)
        val modulus = BigInteger(1, modulusBytes.reversedArray())
        assertEquals(rsa.modulus, modulus)

        val n0 = rsa.modulus.mod(BigInteger.ONE.shiftLeft(32))
        val n0inv = AdbWire.u32(encoded, 4)
        val product = n0.multiply(BigInteger.valueOf(n0inv))
            .mod(BigInteger.ONE.shiftLeft(32))
            .toLong()
        assertEquals(0xFFFFFFFFL, product)

        val rrBytes = encoded.copyOfRange(264, 520)
        val rr = BigInteger(1, rrBytes.reversedArray())
        assertEquals(BigInteger.ONE.shiftLeft(4096).mod(rsa.modulus), rr)
    }

    @Test
    fun `rsa identity persists as a pem file and reloads the same public key`() {
        val directory = Files.createTempDirectory("a5-adb-key").toFile()
        try {
            val keyFile = File(directory, "adbkey")
            val first = RsaAdbAuth.loadOrCreate(keyFile)
            assertTrue(keyFile.isFile)
            assertTrue(keyFile.readText().startsWith("-----BEGIN PRIVATE KEY-----"))
            val second = RsaAdbAuth.loadOrCreate(keyFile)
            assertTrue(first.publicKey().contentEquals(second.publicKey()))
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun `loadOrCreate imports a desktop pem adb key`() {
        val directory = Files.createTempDirectory("a5-adb-import").toFile()
        try {
            val keyPair = AdbTestKeys.newKeyPair()
            val body = Base64.getEncoder().encodeToString(keyPair.private.encoded).chunked(64).joinToString("\n")
            val imported = File(directory, "adbkey")
            imported.writeText("-----BEGIN PRIVATE KEY-----\n$body\n-----END PRIVATE KEY-----\n")
            val auth = RsaAdbAuth.loadOrCreate(imported)
            val expected = RsaAdbAuth.fromKeyPair(keyPair).publicKey()
            assertTrue(expected.contentEquals(auth.publicKey()))
        } finally {
            directory.deleteRecursively()
        }
    }

    // ------------------------------------------------------------ handshake

    @Test
    fun `connect completes the cnxn handshake with the device banner features`() {
        val device = FakeAdbDevice(features = listOf("shell_v2", "cmd", "stat_v2"))
        val (client, _) = connectedClient(device)
        assertTrue(client.isConnected)
        assertTrue(client.deviceBanner.startsWith("device::"))
        assertEquals(setOf("shell_v2", "cmd", "stat_v2"), client.deviceFeatures)
        assertFalse(client.authUsed)
        assertTrue(client.connectMillis >= 0)
        client.close()
    }

    @Test
    fun `connect signs the auth token and reaches cnxn`() {
        val keyPair = AdbTestKeys.newKeyPair()
        val device = FakeAdbDevice(
            requireAuth = true,
            publicKey = keyPair.public as java.security.interfaces.RSAPublicKey,
        )
        val (client, transport) = connectedClient(device, RsaAdbAuth.fromKeyPair(keyPair))
        assertTrue(client.isConnected)
        assertTrue(client.authUsed)
        assertEquals(1, device.authSignatureRounds)
        val authPackets = transport.hostPackets.filter { it.command == AdbConstants.AUTH }
        assertEquals(1, authPackets.size)
        assertEquals(AdbConstants.AUTH_SIGNATURE, authPackets.single().arg0)
        assertEquals(256, authPackets.single().payload.size)
        client.close()
    }

    @Test
    fun `connect fails with a readable error when the device asks for auth but no key exists`() {
        val device = FakeAdbDevice(requireAuth = true)
        val transport = FakeAdbTransport(device)
        val client = AdbClient(transport, auth = null, connectTimeoutMs = 500, readTimeoutMs = 10)
        val error = assertThrows(AdbException::class.java) { client.connect() }
        assertTrue(error.message!!.contains("授权"))
        client.close()
    }

    @Test
    fun `connect fails after repeated auth rejection`() {
        val keyPair = AdbTestKeys.newKeyPair()
        val device = FakeAdbDevice(
            requireAuth = true,
            publicKey = keyPair.public as java.security.interfaces.RSAPublicKey,
        ).apply { denySignature = true }
        val (client, _) = run {
            val transport = FakeAdbTransport(device)
            val client = AdbClient(
                transport,
                auth = RsaAdbAuth.fromKeyPair(AdbTestKeys.newKeyPair()),
                connectTimeoutMs = 1_000,
                readTimeoutMs = 10,
            )
            client to transport
        }
        val error = assertThrows(AdbException::class.java) { client.connect() }
        assertTrue(error.message!!.contains("拒绝"))
        assertEquals(AdbConstants.MAX_AUTH_ATTEMPTS, device.authSignatureRounds)
        client.close()
    }

    @Test
    fun `connect times out when the device never answers cnxn`() {
        val silentDevice = object : FakeAdbDevice() {
            override fun handle(packet: AdbPacket): List<AdbPacket> = emptyList()
        }
        val transport = FakeAdbTransport(silentDevice)
        val client = AdbClient(transport, connectTimeoutMs = 100, readTimeoutMs = 10)
        val error = assertThrows(AdbException::class.java) { client.connect() }
        assertTrue(error.message!!.contains("超时"))
        client.close()
    }

    // ---------------------------------------------------------------- shell

    @Test
    fun `shell v2 collects stdout stderr and the exit code`() {
        val device = FakeAdbDevice().apply {
            outputFor = { command ->
                if (command == "id") {
                    FakeShellOutput(stdout = "uid=0(root)\n", stderr = "warning\n", exitCode = 0)
                } else {
                    FakeShellOutput(stdout = "ok\n")
                }
            }
        }
        val (client, transport) = connectedClient(device)
        val result = client.shell("id")
        assertEquals("uid=0(root)\n", result.stdout)
        assertEquals("warning\n", result.stderr)
        assertEquals(0, result.exitCode)
        assertFalse(result.timedOut)
        assertFalse(result.truncated)
        assertEquals(listOf("id"), device.shellRequests)
        assertEquals(
            "shell,v2,raw:id",
            String(transport.hostPackets.first { it.command == AdbConstants.OPEN }.payload).trimEnd('\u0000'),
        )
        val wrteAcks = transport.hostPackets.filter { it.command == AdbConstants.OKAY }
        assertTrue("host must ack every WRTE", wrteAcks.isNotEmpty())
        assertTrue(transport.hostPackets.any { it.command == AdbConstants.CLSE })
        client.close()
    }

    @Test
    fun `shell falls back to the raw merged stream without shell_v2`() {
        val device = FakeAdbDevice(features = listOf("cmd")).apply {
            outputFor = { _ -> FakeShellOutput(stdout = "merged-out\n", stderr = "merged-err\n", exitCode = 7) }
        }
        val (client, _) = connectedClient(device)
        val result = client.shell("id")
        assertTrue(result.stdout.contains("merged-out"))
        assertTrue(result.stdout.contains("merged-err"))
        assertNull("raw shell has no exit packet", result.exitCode)
        client.close()
    }

    @Test
    fun `shell falls back to the legacy service when the device rejects shell v2`() {
        val device = FakeAdbDevice().apply {
            rejectShellV2 = true
            outputFor = { _ -> FakeShellOutput(stdout = "legacy-out\n", stderr = "legacy-err\n") }
        }
        val (client, transport) = connectedClient(device)
        val result = client.shell("id")
        assertTrue(result.stdout.contains("legacy-out"))
        assertTrue(result.stdout.contains("legacy-err"))
        assertNull("legacy shell has no exit packet", result.exitCode)
        val opens = transport.hostPackets.filter { it.command == AdbConstants.OPEN }
            .map { String(it.payload).trimEnd('\u0000') }
        assertEquals(listOf("shell,v2,raw:id", "shell:id"), opens)
        client.close()
    }

    @Test
    fun `shell output is capped at one mib and drained`() {
        val big = "x".repeat(AdbConstants.SHELL_MAX_OUTPUT + 64 * 1024)
        val device = FakeAdbDevice().apply { outputFor = { _ -> FakeShellOutput(stdout = big) } }
        val (client, _) = connectedClient(device, shellTimeoutMs = 5_000)
        val result = client.shell("id")
        assertTrue(result.truncated)
        assertTrue(result.stdout.length <= AdbConstants.SHELL_MAX_OUTPUT)
        client.close()
    }

    @Test
    fun `shell records a timeout with a partial result`() {
        val device = FakeAdbDevice().apply { silentShell = true }
        val (client, _) = connectedClient(device, shellTimeoutMs = 100)
        val result = client.shell("id")
        assertTrue(result.timedOut)
        assertEquals("", result.stdout)
        client.close()
    }

    @Test
    fun `shell rejects a device that closes the service before okay`() {
        val device = object : FakeAdbDevice() {
            override fun handle(packet: AdbPacket): List<AdbPacket> {
                if (packet.command == AdbConstants.OPEN) {
                    return listOf(AdbPacketCodec.clse(64, packet.arg0))
                }
                return super.handle(packet)
            }
        }
        val (client, _) = connectedClient(device)
        val error = assertThrows(AdbException::class.java) { client.shell("id") }
        assertTrue(error.message!!.contains("打开失败"))
        client.close()
    }
}
