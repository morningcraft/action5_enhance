package dev.action5.workbench

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test

/**
 * CP5B upload tests: the pure ADB `sync:` SEND/DATA/DONE state machine against a
 * scripted adbd.  The fake device records the exact bytes it received, so a
 * silent truncation/checksum bug fails the test instead of passing on packet
 * counts alone.
 */
class AdbSyncTest {

    private fun connected(
        device: FakeAdbDevice = FakeAdbDevice(),
    ): Pair<AdbClient, FakeAdbTransport> = connectedClient(device)

    @Test
    fun `push uploads exact bytes with send data done`() {
        val device = FakeAdbDevice()
        val (client, _) = connected(device)
        val data = ByteArray(1024) { (it * 7).toByte() }
        client.push("/data/local/a5-workbench-protocol2/run-01/a.bin", data)

        val received = device.syncFiles["/data/local/a5-workbench-protocol2/run-01/a.bin"]
        assertNotNull("设备没有收到 SEND 的文件", received)
        assertArrayEquals(data, received)
        client.close()
    }

    @Test
    fun `push splits a large payload into 64 KiB data chunks`() {
        val device = FakeAdbDevice()
        val (client, _) = connected(device)
        val data = ByteArray(150_000) { (it * 13).toByte() }
        client.push("/data/local/tmp/large.bin", data)

        assertEquals(150_000, device.syncDataChunks.sum())
        assertEquals(3, device.syncDataChunks.size)
        assertTrue("DATA 分块超过 64 KiB", device.syncDataChunks.all { it <= 64 * 1024 })
        assertArrayEquals(data, device.syncFiles.getValue("/data/local/tmp/large.bin"))
        client.close()
    }

    @Test
    fun `push empty file sends no data chunk`() {
        val device = FakeAdbDevice()
        val (client, _) = connected(device)
        client.push("/data/local/tmp/empty.bin", ByteArray(0))

        assertTrue(device.syncDataChunks.isEmpty())
        assertArrayEquals(ByteArray(0), device.syncFiles.getValue("/data/local/tmp/empty.bin"))
        client.close()
    }

    @Test
    fun `send request carries path comma mode like desktop adb v1`() {
        val device = FakeAdbDevice()
        val (client, transport) = connected(device)
        client.push("/data/local/tmp/mode.bin", byteArrayOf(1, 2, 3))

        val send = transport.hostPackets.firstOrNull {
            it.command == AdbConstants.WRTE && it.payload.size >= 4 &&
                AdbWire.u32(it.payload, 0).toInt() == AdbSync.SEND
        }
        assertNotNull("没有发出 SEND 请求", send)
        val length = AdbWire.u32(send!!.payload, 4).toInt()
        val body = String(send.payload, 8, length, Charsets.UTF_8)
        assertEquals("/data/local/tmp/mode.bin,33188", body)
        // The mode must be the packed S_IFREG | 0644 the device expects.
        assertEquals(0x81A4, body.substringAfterLast(',').toInt())
        client.close()
    }

    @Test
    fun `device FAIL response surfaces the device message`() {
        val device = FakeAdbDevice()
        device.syncFailPaths += "/readonly/x.bin"
        val (client, _) = connected(device)
        try {
            client.push("/readonly/x.bin", byteArrayOf(1))
            fail("预期 AdbException")
        } catch (error: AdbException) {
            assertTrue(
                "错误信息应包含设备原因: ${error.message}",
                error.message.orEmpty().contains("Permission denied"),
            )
        }
        client.close()
    }

    @Test
    fun `push rejects relative and oversized paths before any packet`() {
        val device = FakeAdbDevice()
        val (client, transport) = connected(device)
        val before = transport.hostPackets.size
        try {
            client.push("relative/path.bin", byteArrayOf(1))
            fail("预期参数错误")
        } catch (_: IllegalArgumentException) {
        }
        try {
            client.push("/" + "x".repeat(AdbConstants.SYNC_PATH_MAX), byteArrayOf(1))
            fail("预期参数错误")
        } catch (_: IllegalArgumentException) {
        }
        assertEquals("参数错误不应发出任何 ADB 包", before, transport.hostPackets.size)
        client.close()
    }

    @Test
    fun `shell still works after a sync push on the same connection`() {
        val device = FakeAdbDevice()
        val (client, _) = connected(device)
        client.push("/data/local/tmp/one.bin", byteArrayOf(9, 8, 7))
        val result = client.shell(AdbRootVerification.CMD_ID)
        assertTrue("push 后 shell 流被污染: ${result.stdout}", result.stdout.contains("uid=0(root)"))
        client.close()
    }
}
