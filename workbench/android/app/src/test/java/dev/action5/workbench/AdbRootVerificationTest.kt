package dev.action5.workbench

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * JVM tests for the fixed Root acceptance command set and its parsing: the
 * `uid=0(root)` check, the engineering cmdline requirements, the three systemd
 * units and the boot_id.  Everything runs against the fake `adbd`.
 */
class AdbRootVerificationTest {

    private fun verifyWith(output: (String) -> FakeShellOutput): AdbVerifyResult {
        val device = FakeAdbDevice().apply { outputFor = output }
        val (client, _) = connectedClient(device)
        try {
            return AdbRootVerification.verify(client, "0123ABCD")
        } finally {
            client.close()
        }
    }

    @Test
    fun `rooted engineering boot passes every acceptance check`() {
        val result = verifyWith(::defaultShellOutput)
        assertTrue(result.ok)
        assertTrue(result.root)
        assertTrue(result.cmdlineOk)
        assertTrue(result.servicesOk)
        assertEquals("0123ABCD", result.serial)
        assertEquals("uid=0(root) gid=0(root) groups=0(root) context=u:r:su:s0", result.idOutput)
        assertTrue(result.cmdline.contains("mp_state=engineering"))
        assertTrue(result.cmdline.contains("androidboot.secure_debug=1"))
        assertEquals("bdfd1d09-e8b2-46b4-9514-02e9a1f4ba19", result.bootId)
        assertEquals(
            linkedMapOf("dji_system" to "active", "dji_camera3" to "active", "adbd" to "active"),
            result.services,
        )
        assertTrue(result.timings.containsKey("connect_ms"))
        assertTrue(result.timings.containsKey("shell_ms"))
        assertTrue(result.authorized)
        assertEquals("", result.failureReason())
    }

    @Test
    fun `non root shell is a negative acceptance`() {
        val result = verifyWith { command ->
            if (command == AdbRootVerification.CMD_ID) {
                FakeShellOutput(stdout = "uid=2000(shell) gid=2000(shell) groups=2000(shell)\n")
            } else {
                defaultShellOutput(command)
            }
        }
        assertFalse(result.ok)
        assertFalse(result.root)
        assertTrue(result.failureReason().contains("uid=0(root)"))
    }

    @Test
    fun `cmdline missing either engineering token fails the check`() {
        for (cmdline in listOf(
            "androidboot.secure_debug=1 only\n",
            "mp_state=engineering only\n",
            "mp_state=normal androidboot.secure_debug=0\n",
        )) {
            val result = verifyWith { command ->
                if (command == AdbRootVerification.CMD_CMDLINE) FakeShellOutput(stdout = cmdline)
                else defaultShellOutput(command)
            }
            assertFalse("cmdline should fail: $cmdline", result.ok)
            assertFalse(result.cmdlineOk)
            assertTrue(result.failureReason().contains("cmdline"))
        }
    }

    @Test
    fun `an inactive or missing key service fails the check`() {
        val inactive = verifyWith { command ->
            if (command == AdbRootVerification.CMD_SERVICES) {
                FakeShellOutput(stdout = "dji_system=active\ndji_camera3=inactive\nadbd=active\n")
            } else {
                defaultShellOutput(command)
            }
        }
        assertFalse(inactive.ok)
        assertFalse(inactive.servicesOk)
        assertTrue(inactive.failureReason().contains("dji_camera3"))

        val missing = verifyWith { command ->
            if (command == AdbRootVerification.CMD_SERVICES) {
                FakeShellOutput(stdout = "dji_system=active\n")
            } else {
                defaultShellOutput(command)
            }
        }
        assertFalse(missing.servicesOk)
        assertEquals("unknown", missing.services["dji_camera3"])
        assertEquals("unknown", missing.services["adbd"])
    }

    @Test
    fun `missing boot id fails the check`() {
        val result = verifyWith { command ->
            if (command == AdbRootVerification.CMD_BOOT_ID) FakeShellOutput(stdout = "\n")
            else defaultShellOutput(command)
        }
        assertFalse(result.ok)
        assertTrue(result.failureReason().contains("boot_id"))
    }

    @Test
    fun `parse services tolerates crlf trailing spaces and unknown lines`() {
        val parsed = AdbRootVerification.parseServices(
            "dji_system=active  \r\nnoise line\r\ndji_camera3=activating\r\nadbd=failed\r\n",
        )
        assertEquals("active", parsed["dji_system"])
        assertEquals("activating", parsed["dji_camera3"])
        assertEquals("failed", parsed["adbd"])
        assertEquals(
            listOf("dji_system", "dji_camera3", "adbd"),
            parsed.keys.toList(),
        )
    }

    @Test
    fun `a shell timeout fails verification with a readable error`() {
        val device = FakeAdbDevice()
        device.silentCommands += AdbRootVerification.CMD_BOOT_ID
        val (client, _) = connectedClient(device, shellTimeoutMs = 100)
        try {
            val error = assertThrows(AdbException::class.java) {
                AdbRootVerification.verify(client, "0123ABCD")
            }
            assertTrue(error.message!!.contains("超时"))
            assertTrue(error.message!!.contains(AdbRootVerification.CMD_BOOT_ID))
        } finally {
            client.close()
        }
    }

    @Test
    fun `fixed command set contains only the four read-only commands`() {
        assertEquals("id", AdbRootVerification.CMD_ID)
        assertEquals("cat /proc/cmdline", AdbRootVerification.CMD_CMDLINE)
        assertEquals("cat /proc/sys/kernel/random/boot_id", AdbRootVerification.CMD_BOOT_ID)
        assertEquals(
            "for s in dji_system dji_camera3 adbd; do printf \"%s=\" \$s; " +
                "systemctl is-active \$s 2>/dev/null; done",
            AdbRootVerification.CMD_SERVICES,
        )
        // Guard against accidental write/reboot/package commands creeping in.
        val forbidden = listOf("write", "reboot", "rm ", "install", "pm ", "dd ", "mount", "setprop")
        for (command in listOf(
            AdbRootVerification.CMD_ID,
            AdbRootVerification.CMD_CMDLINE,
            AdbRootVerification.CMD_BOOT_ID,
            AdbRootVerification.CMD_SERVICES,
        )) {
            for (word in forbidden) {
                assertFalse("固定命令不应包含 $word: $command", command.contains(word))
            }
        }
    }
}
