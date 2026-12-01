package dev.action5.workbench

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test
import java.nio.charset.StandardCharsets

/**
 * CP5B remote protocol tests: staging, sha256 verification, systemd-run command
 * shape and receipt polling, against a scripted camera shell (no USB).
 */
class RemotePackageDeviceTest {

    private val profile = TargetProfile(
        id = "ac204-b4deabe-5.15.123-ab602",
        model = "qcs8550_ac204",
        kernel = "5.15.123-ab602",
        architecture = "aarch64",
    )

    private val support = SupportAssets(
        files = RemoteProtocol.SUPPORT_FILES.associateWith { name ->
            ("# $name\n".toByteArray(StandardCharsets.UTF_8))
        },
        profileBytes = "{\"id\":\"ac204-b4deabe-5.15.123-ab602\"}".toByteArray(),
        warmLaunch = "print('warm')\n".toByteArray(),
        warmLibrary = byteArrayOf(0x7F, 0x45, 0x4C, 0x46),
    )

    private val healthyState = """
        {"installed":{"foundation":"0.4.2","a5CLI":"0.4.0"},
         "data_recovery_temp_bytes":0,"data_installed_bytes":12345,
         "engineeringEnabled":false,"pending":false,
         "data_total_bytes":100000000,"data_free_bytes":50000000,
         "data_free_inodes":9000,"kernel":"5.15.123-ab602","architecture":"aarch64"}
    """.trimIndent()

    private class FakeShellTransport(var stateOutput: String) : ShellTransport {
        val pushed = LinkedHashMap<String, ByteArray>()
        val commands = ArrayList<String>()
        var receipt: String? = null
        var receiptError: String? = null
        var launchCommand: String? = null
        var corruptDigests = false
        var stateShellStderr = ""
        var stateShellExit = 0
        var idOutput = "uid=0(root) gid=0(root) groups=0(root)\n"

        override fun shell(command: String, timeoutMs: Int): AdbShellResult {
            commands += command
            return when {
                command.startsWith("id") ->
                    AdbShellResult(stdout = idOutput, stderr = "", exitCode = 0)
                command.startsWith("mkdir") ->
                    AdbShellResult(stdout = "", stderr = "", exitCode = 0)
                command.contains("a5_state.py") -> {
                    AdbShellResult(
                        stdout = if (stateShellExit == 0) stateOutput else "",
                        stderr = stateShellStderr,
                        exitCode = stateShellExit,
                    )
                }
                command.startsWith("sha256sum") -> {
                    val out = StringBuilder()
                    for (path in command.removePrefix("sha256sum ").split(' ')) {
                        val digest = if (corruptDigests) {
                            "0".repeat(64)
                        } else {
                            Digests.sha256Hex(pushed[path] ?: ByteArray(0))
                        }
                        out.append(digest).append("  ").append(path).append('\n')
                    }
                    AdbShellResult(stdout = out.toString(), stderr = "", exitCode = 0)
                }
                command.startsWith("systemd-run") -> {
                    launchCommand = command
                    receipt = receiptError
                        ?: """{"ok":true,"result":{"phase":"committed","packages":{"foundation":"0.4.2"}}}"""
                    AdbShellResult(stdout = "", stderr = "", exitCode = 0)
                }
                command.startsWith("cat ") && command.contains("receipt.json") -> {
                    val value = receipt
                    AdbShellResult(
                        stdout = value ?: "",
                        stderr = if (value == null) "No such file" else "",
                        exitCode = if (value == null) 1 else 0,
                    )
                }
                else -> AdbShellResult(stdout = "", stderr = "", exitCode = 0)
            }
        }

        override fun push(remotePath: String, data: ByteArray) {
            pushed[remotePath] = data
        }
    }

    private fun device(transport: FakeShellTransport) =
        RemotePackageDevice(transport, profile, support)

    @Test
    fun `state parses camera state and verifies the packaged profile`() {
        val transport = FakeShellTransport(healthyState)
        val state = device(transport).state()

        assertEquals(mapOf("foundation" to "0.4.2", "a5CLI" to "0.4.0"), state.installed)
        assertEquals(50_000_000L, state.dataFreeBytes)
        assertEquals(9_000L, state.dataFreeInodes)
        assertEquals(12_345L, state.dataInstalledBytes)
        assertEquals("5.15.123-ab602", state.kernel)
        assertTrue(transport.pushed.keys.any { it.endsWith("/a5_state.py") })
        assertTrue(transport.commands.any { it.contains("/usr/bin/python3 -B") })
    }

    @Test
    fun `state rejects a camera with a different firmware profile`() {
        val wrong = healthyState.replace("5.15.123-ab602", "5.10.0-other")
        try {
            device(FakeShellTransport(wrong)).state()
            fail("profile 不一致应被拒绝")
        } catch (error: PackageException) {
            assertEquals("profile_mismatch", error.code)
        }
    }

    @Test
    fun `state surfaces the root requirement error`() {
        val transport = FakeShellTransport(healthyState).apply {
            stateShellExit = 1
            stateShellStderr = "RuntimeError: Root ADB is required"
        }
        try {
            device(transport).state()
            fail("非 Root 应被拒绝")
        } catch (error: PackageException) {
            assertEquals("state_failed", error.code)
            assertTrue(error.message.orEmpty().contains("Root ADB is required"))
        }
    }

    @Test
    fun `ensureRoot rejects a non root shell`() {
        val transport = FakeShellTransport(healthyState).apply {
            idOutput = "uid=2000(shell) gid=2000(shell)\n"
        }
        try {
            device(transport).ensureRoot()
            fail("非 root 应被拒绝")
        } catch (error: PackageException) {
            assertEquals("root_required", error.code)
        }
        device(FakeShellTransport(healthyState)).ensureRoot()
    }

    @Test
    fun `operation stages support plus request and returns receipt result`() {
        val transport = FakeShellTransport(healthyState)
        val result = device(transport).operation(
            action = "install",
            expected = mapOf("foundation" to "0.4.2"),
            packages = listOf("foundation", "a5CLI"),
            archives = listOf(byteArrayOf(1, 2, 3), byteArrayOf(4, 5)),
        ) as JsonValue.Obj

        val stage = transport.launchCommand!!.substringAfter("--unit=").substringBefore(' ')
        assertTrue("unit 名应包含 run token: $stage", Regex("^a5-workbench-[a-f0-9]{16}$").matches(stage))
        assertTrue(transport.launchCommand!!.contains("RuntimeMaxSec=180s"))
        assertTrue(transport.launchCommand!!.contains("/workbench_device.py"))
        assertTrue(transport.launchCommand!!.contains("/usr/bin/python3 -B"))

        val stagedNames = transport.pushed.keys.map { it.substringAfterLast('/') }.toSet()
        for (name in RemoteProtocol.SUPPORT_FILES) assertTrue("缺少 $name", name in stagedNames)
        assertTrue("target-profile.json" in stagedNames)
        assertTrue("warm_launch.py" in stagedNames)
        assertTrue("liba5_warm_reload.so" in stagedNames)
        assertTrue("request.json" in stagedNames)
        assertTrue("package-0.tar.gz" in stagedNames)
        assertTrue("package-1.tar.gz" in stagedNames)

        val request = JsonParser.parse(
            transport.pushed.entries.first { it.key.endsWith("/request.json") }.value
                .toString(StandardCharsets.UTF_8),
        ) as JsonValue.Obj
        assertEquals("install", (request.values["action"] as JsonValue.Str).value)
        assertEquals(
            listOf("foundation", "a5CLI"),
            (request.values["packages"] as JsonValue.Arr).values.map { (it as JsonValue.Str).value },
        )
        assertEquals(
            "0.4.2",
            ((request.values["expected"] as JsonValue.Obj).values["foundation"] as JsonValue.Str).value,
        )
        assertEquals("committed", (result.values["phase"] as JsonValue.Str).value)
    }

    @Test
    fun `operation refuses to run when a staged digest differs`() {
        val transport = FakeShellTransport(healthyState)
        transport.corruptDigests = true
        val device = device(transport)
        try {
            device.operation("install", mapOf("foundation" to "0.4.2"), listOf("foundation"))
            fail("digest 不一致应被拒绝")
        } catch (error: PackageException) {
            assertEquals("stage_verify_failed", error.code)
        }
    }

    @Test
    fun `operation surfaces a camera receipt error`() {
        val transport = FakeShellTransport(healthyState).apply {
            receiptError = """{"ok":false,"error":"Unsupported camera firmware profile"}"""
        }
        try {
            device(transport).operation("uninstall", emptyMap(), listOf("foundation"))
            fail("receipt.ok=false 应被拒绝")
        } catch (error: PackageException) {
            assertEquals("device_operation_failed", error.code)
            assertEquals("Unsupported camera firmware profile", error.message)
        }
    }

    @Test
    fun `engineering and rollback plan requests carry the right JSON`() {
        val transport = FakeShellTransport(healthyState)
        device(transport).operation(
            "engineering",
            mapOf("foundation" to "0.4.2", "devtools-ui" to "0.4.0"),
            enabled = true,
        )
        val request = JsonParser.parse(
            transport.pushed.entries.first { it.key.endsWith("/request.json") }.value
                .toString(StandardCharsets.UTF_8),
        ) as JsonValue.Obj
        assertEquals("engineering", (request.values["action"] as JsonValue.Str).value)
        assertEquals(true, (request.values["enabled"] as JsonValue.Bool).value)

        val rollbackTransport = FakeShellTransport(healthyState).apply {
            receipt = """{"ok":true,"result":{"phase":"committed","packages":{}}}"""
        }
        device(rollbackTransport).operation(
            "rollback",
            emptyMap(),
            packages = listOf("a5CLI"),
            history = mapOf("a5CLI" to "committed-abc"),
        )
        val rollbackRequest = JsonParser.parse(
            rollbackTransport.pushed.entries.first { it.key.endsWith("/request.json") }.value
                .toString(StandardCharsets.UTF_8),
        ) as JsonValue.Obj
        assertEquals(
            "committed-abc",
            ((rollbackRequest.values["history"] as JsonValue.Obj).values["a5CLI"] as JsonValue.Str).value,
        )
    }

    @Test
    fun `sha256sum output parsing ignores noise`() {
        val digest = "a".repeat(64)
        val parsed = RemoteProtocol.parseSha256(
            "noise line\n$digest  /data/local/a5-workbench-protocol2/run-01/a.py\n" +
                "zz  /not/a/digest\n",
        )
        assertEquals(mapOf("/data/local/a5-workbench-protocol2/run-01/a.py" to digest), parsed)
    }

    @Test
    fun `request json omits null fields and keeps a stable shape`() {
        val json = RemoteProtocol.requestJson(
            action = "uninstall",
            expected = mapOf("a5CLI" to "0.4.0"),
            packages = listOf("a5CLI"),
            enabled = null,
            history = null,
        )
        assertNotNull(JsonParser.parse(json))
        assertTrue(json.contains("\"enabled\":null"))
        assertTrue(json.contains("\"history\":null"))
    }
}
