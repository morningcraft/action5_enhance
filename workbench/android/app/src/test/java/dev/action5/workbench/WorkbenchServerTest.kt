package dev.action5.workbench

import com.google.gson.JsonObject
import com.google.gson.JsonParser
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File
import java.net.HttpURLConnection
import java.net.Socket
import java.net.URI
import java.nio.charset.StandardCharsets
import java.nio.file.Files

/**
 * End-to-end JVM tests for the loopback backend: the real [WorkbenchServer]
 * listens on 127.0.0.1, the shared frontend bytes are served from an in-memory
 * asset map, and HTTP requests assert the contract v1 shapes the shared
 * `workbench/web/app.js` depends on.
 *
 * No phone, emulator, camera or USB access is involved; USB state comes from a
 * fake [UsbSnapshotSource].
 */
class WorkbenchServerTest {

    private var server: WorkbenchServer? = null
    private var diagnosticsRoot: File? = null
    private var shutdownCount = 0

    private val webDistSha256 = "e7a6511a412f41c36a0c4ac4702d9a839402f2011242bc50977e5362d6ee2850"

    private val indexHtml = """
        <!doctype html>
        <html lang="zh-CN"><head>
        <meta charset="utf-8">
        <meta name="a5-session" content="WORKBENCH_SESSION">
        <title>Action 5 工作台</title>
        <link rel="stylesheet" href="/style.css">
        <script type="module" src="/app.js"></script>
        </head><body><span class="build-label">WORKBENCH_BUILD_LABEL</span></body></html>
    """.trimIndent()

    private val appJs = "console.log('a5-workbench');"
    private val styleCss = "body{margin:0}"

    @After
    fun tearDown() {
        server?.stop()
        server = null
        diagnosticsRoot?.deleteRecursively()
        diagnosticsRoot = null
        shutdownCount = 0
    }

    // ------------------------------------------------------------- fixtures

    private data class Started(val port: Int, val token: String)

    private fun start(
        snapshot: UsbSnapshot = UsbSnapshot.absent(),
        edlRead: EdlReadRunner? = null,
    ): Started {
        server?.stop()
        shutdownCount = 0
        val root = Files.createTempDirectory("a5-workbench-server-test").toFile()
        diagnosticsRoot = root
        val assets = WorkbenchServer.Assets { path ->
            when (path) {
                "web/index.html" -> indexHtml.toByteArray(StandardCharsets.UTF_8)
                "web/app.js" -> appJs.toByteArray(StandardCharsets.UTF_8)
                "web/style.css" -> styleCss.toByteArray(StandardCharsets.UTF_8)
                "web/manifest.json" ->
                    "{\"web_dist_sha256\":\"$webDistSha256\"}".toByteArray(StandardCharsets.UTF_8)
                else -> throw java.io.FileNotFoundException(path)
            }
        }
        val workbench = WorkbenchServer(
            assets = assets,
            usbDevices = UsbSnapshotSource { snapshot },
            diagnosticsDirectory = File(root, "diagnostics"),
            edlRead = edlRead,
        ) {
            shutdownCount += 1
        }
        server = workbench
        val port = workbench.start()
        val page = call(port, "GET", "/", token = null)
        val token = Regex("""name="a5-session" content="([0-9a-f]{48})"""")
            .find(page.body)?.groupValues?.get(1)
            ?: error("index.html did not receive a session token: ${page.body}")
        return Started(port, token)
    }

    private fun usbSnapshot(vararg devices: UsbDeviceInfo): UsbSnapshot =
        UsbSnapshot(status = UsbClassifier.evaluate(devices.toList()), devices = devices.toList())

    private data class Reply(val status: Int, val body: String, val contentType: String)

    private fun call(port: Int, method: String, path: String, token: String?, body: String? = null): Reply {
        val connection = URI("http://127.0.0.1:$port$path").toURL().openConnection() as HttpURLConnection
        connection.requestMethod = method
        connection.connectTimeout = 5_000
        connection.readTimeout = 5_000
        connection.instanceFollowRedirects = false
        if (token != null) connection.setRequestProperty("x-a5-session", token)
        if (body != null) {
            connection.doOutput = true
            connection.setRequestProperty("content-type", "application/json")
            val bytes = body.toByteArray(StandardCharsets.UTF_8)
            connection.setFixedLengthStreamingMode(bytes.size)
            connection.outputStream.use { it.write(bytes) }
        }
        val status = connection.responseCode
        val stream = if (status >= 400) connection.errorStream else connection.inputStream
        val text = stream?.bufferedReader(StandardCharsets.UTF_8)?.use { it.readText() }.orEmpty()
        val contentType = connection.contentType.orEmpty()
        connection.disconnect()
        return Reply(status, text, contentType)
    }

    private fun rawExchange(port: Int, request: String): String = Socket("127.0.0.1", port).use { socket ->
        socket.soTimeout = 5_000
        socket.getOutputStream().apply {
            write(request.toByteArray(StandardCharsets.ISO_8859_1))
            flush()
        }
        socket.getInputStream().readBytes().toString(StandardCharsets.UTF_8)
    }

    private fun JSON(body: String): JsonObject = JsonParser.parseString(body).asJsonObject

    // ---------------------------------------------------------------- tests

    @Test
    fun `serves the shared frontend with a fresh session token and build label`() {
        val started = start()

        val page = call(started.port, "GET", "/", token = null)
        assertEquals(200, page.status)
        assertTrue(page.contentType.startsWith("text/html"))
        assertTrue("session token not injected", page.body.contains("content=\"${started.token}\""))
        assertTrue("build label not injected", page.body.contains(WorkbenchBuild.LABEL))
        assertFalse("session placeholder left in page", page.body.contains("WORKBENCH_SESSION"))
        assertEquals(48, started.token.length)

        val script = call(started.port, "GET", "/app.js", token = null)
        assertEquals(200, script.status)
        assertTrue(script.contentType.startsWith("text/javascript"))

        val style = call(started.port, "GET", "/style.css", token = null)
        assertEquals(200, style.status)
        assertTrue(style.contentType.startsWith("text/css"))
    }

    @Test
    fun `capabilities report all fourteen android flags from contract v1`() {
        val started = start()
        val reply = call(started.port, "GET", "/api/capabilities", started.token)
        assertEquals(200, reply.status)

        val json = JSON(reply.body)
        assertEquals(1, json.get("contract_version").asInt)
        assertEquals("android", json.get("platform").asString)
        assertEquals(WorkbenchBuild.VERSION, json.get("app_version").asString)
        assertEquals(webDistSha256, json.get("web_dist_sha256").asString)

        val expected = mapOf(
            "flash" to false,
            "edl" to false,
            "edlRead" to true,
            "adb" to false,
            "packageImport" to false,
            "packageInstall" to false,
            "nativeExtension" to false,
            "shutdown" to true,
            "fileImport" to true,
            "diagnosticsExport" to true,
            "download" to false,
            "clipboard" to false,
            "screenAlwaysOn" to true,
            "usbPermissionPrompt" to true,
        )
        val capabilities = json.getAsJsonObject("capabilities")
        assertEquals(14, capabilities.size())
        for ((name, value) in expected) {
            assertEquals("capability $name", value, capabilities.get(name).asBoolean)
        }
        for (name in capabilities.keySet()) {
            assertTrue("unexpected capability $name", expected.containsKey(name))
        }
    }

    @Test
    fun `state reports an android shell with no package ledger`() {
        val started = start()
        val json = JSON(call(started.port, "GET", "/api/state", started.token).body)
        assertEquals(1, json.get("contract_version").asInt)
        assertEquals("android", json.get("mode").asString)
        assertEquals(0, json.getAsJsonObject("installed").size())
        assertEquals(0, json.getAsJsonObject("available").size())
        assertFalse(json.get("pending").asBoolean)
        assertFalse(json.getAsJsonObject("native").get("supported").asBoolean)
    }

    @Test
    fun `prepare reports a connected 9008 camera without restore or boot claims`() {
        val started = start(
            usbSnapshot(
                UsbDeviceInfo(
                    vendorId = 0x05C6,
                    productId = 0x9008,
                    productName = "QUSB_BULK_CID:0411_SN:0799FF23",
                    serialName = "0799FF23",
                    deviceName = "/dev/bus/usb/001/002",
                    hasPermission = true,
                ),
            ),
        )
        val json = JSON(call(started.port, "GET", "/api/prepare", started.token).body)
        assertEquals(1, json.get("contract_version").asInt)

        val inventory = json.getAsJsonObject("inventory")
        assertEquals("android", inventory.get("mode").asString)
        assertEquals(0, inventory.getAsJsonArray("edl").size())
        val usb = inventory.getAsJsonArray("usb")
        assertEquals(1, usb.size())
        val entry = usb[0].asJsonObject
        assertEquals(0x05C6, entry.get("vid").asInt)
        assertEquals(0x9008, entry.get("pid").asInt)
        assertEquals("QUSB_BULK_CID:0411_SN:0799FF23", entry.get("product").asString)
        assertEquals("0799FF23", entry.get("serial").asString)

        val state = json.getAsJsonObject("state")
        assertEquals("edl", state.get("phase").asString)
        assertEquals("0799FF23", state.get("serial").asString)

        val usbState = json.getAsJsonObject("usb_state")
        assertEquals("edl-9008", usbState.get("state").asString)
        assertTrue(usbState.has("message"))
        assertTrue(usbState.has("authorization_hint"))

        val materials = json.getAsJsonObject("materials")
        assertFalse(materials.get("ready").asBoolean)
        assertFalse(materials.get("ready_for_default").asBoolean)
        assertFalse(materials.get("ready_for_full").asBoolean)

        val dependencies = json.getAsJsonObject("dependencies")
        assertFalse(dependencies.get("pyusb").asBoolean)
        assertFalse(dependencies.get("edlclient").asBoolean)
        assertFalse(dependencies.get("adb").asBoolean)
        assertFalse(json.getAsJsonObject("restore").get("available").asBoolean)
        assertEquals(0, json.getAsJsonArray("routes").size())
        assertFalse(json.get("route_change_allowed").asBoolean)
        assertEquals("unknown", json.getAsJsonObject("data_guard").get("status").asString)
        assertTrue(json.get("extensions_installed").isJsonNull)

        // The shared page treats these as the macOS restore-wait state.
        for (forbidden in listOf("restore_pending", "boot_session", "boot_verification", "preparation_result")) {
            assertFalse("prepare must not contain $forbidden", json.has(forbidden))
        }
    }

    @Test
    fun `prepare reports absent and multiple usb phases`() {
        val absent = start()
        val absentJson = JSON(call(absent.port, "GET", "/api/prepare", absent.token).body)
        assertEquals("absent", absentJson.getAsJsonObject("state").get("phase").asString)
        assertEquals("absent", absentJson.getAsJsonObject("usb_state").get("state").asString)
        assertEquals(0, absentJson.getAsJsonObject("inventory").getAsJsonArray("usb").size())

        val multiple = start(
            usbSnapshot(
                UsbDeviceInfo(vendorId = 0x2CA3, productId = 0x0025, productName = "Action 5 Pro", hasPermission = true),
                UsbDeviceInfo(vendorId = 0x05C6, productId = 0x9008, serialName = "0799FF23", hasPermission = true),
            ),
        )
        val multipleJson = JSON(call(multiple.port, "GET", "/api/prepare", multiple.token).body)
        assertEquals("multiple", multipleJson.getAsJsonObject("state").get("phase").asString)
        assertEquals("", multipleJson.getAsJsonObject("state").get("serial").asString)
        assertTrue(multipleJson.getAsJsonObject("usb_state").get("message").asString.contains("多台"))
    }

    @Test
    fun `prepare usb state endpoint returns the same usb state shape`() {
        val started = start(
            usbSnapshot(
                UsbDeviceInfo(
                    vendorId = 0x2CA3,
                    productId = 0x0025,
                    productName = "Action 5 Pro",
                    hasPermission = false,
                ),
            ),
        )
        val json = JSON(call(started.port, "GET", "/api/prepare/usb-state", started.token).body)
        assertEquals(1, json.get("contract_version").asInt)
        val usbState = json.getAsJsonObject("usb_state")
        assertEquals("dji-normal-no-adb", usbState.get("state").asString)
        assertEquals(UsbClassifier.PERMISSION_HINT, usbState.get("message").asString)
        assertEquals(UsbClassifier.PERMISSION_HINT, usbState.get("authorization_hint").asString)
    }

    @Test
    fun `missing or stale session is rejected with the shared error shape`() {
        val started = start()
        val staleToken = "0".repeat(48)

        val stale = call(started.port, "GET", "/api/capabilities", staleToken)
        assertEquals(403, stale.status)
        val staleJson = JSON(stale.body)
        assertEquals("Invalid Workbench session", staleJson.get("error").asString)
        assertEquals("invalid_session", staleJson.get("code").asString)
        assertEquals(1, staleJson.get("contract_version").asInt)

        val missing = call(started.port, "GET", "/api/capabilities", token = null)
        assertEquals(403, missing.status)
        assertEquals("invalid_session", JSON(missing.body).get("code").asString)
    }

    @Test
    fun `registered routes without android capability answer capability_unavailable`() {
        val started = start()

        val unlock = call(started.port, "POST", "/api/prepare/unlock", started.token, body = "{}")
        assertEquals(404, unlock.status)
        val unlockJson = JSON(unlock.body)
        assertEquals("capability_unavailable", unlockJson.get("code").asString)
        assertEquals(1, unlockJson.get("contract_version").asInt)
        assertTrue(unlockJson.getAsJsonArray("missing_capabilities").toString().contains("edl"))

        val plan = call(started.port, "POST", "/api/plan", started.token, body = "{}")
        assertEquals(404, plan.status)
        assertEquals("capability_unavailable", JSON(plan.body).get("code").asString)

        // Unknown path and wrong method stay route errors, not capability errors.
        val unknown = call(started.port, "GET", "/api/no-such-route", started.token)
        assertEquals(404, unknown.status)
        assertEquals("route_unavailable", JSON(unknown.body).get("code").asString)

        val wrongMethod = call(started.port, "GET", "/api/prepare/unlock", started.token)
        assertEquals(404, wrongMethod.status)
        assertEquals("route_unavailable", JSON(wrongMethod.body).get("code").asString)
    }

    @Test
    fun `non loopback host and oversized bodies are rejected`() {
        val started = start()

        val badHost = rawExchange(
            started.port,
            "GET /api/capabilities HTTP/1.1\r\nHost: evil.example\r\nx-a5-session: ${started.token}\r\n\r\n",
        )
        assertTrue("expected 403 for foreign Host, got: $badHost", badHost.startsWith("HTTP/1.1 403"))
        assertTrue(badHost.contains("invalid_loopback"))

        val oversized = rawExchange(
            started.port,
            "POST /api/diagnostics HTTP/1.1\r\nHost: 127.0.0.1:${started.port}\r\n" +
                "x-a5-session: ${started.token}\r\ncontent-type: application/json\r\n" +
                "content-length: 2000000\r\n\r\n",
        )
        assertTrue("expected 400 for oversized body, got: $oversized", oversized.startsWith("HTTP/1.1 400"))
        assertTrue(oversized.contains("operation_failed"))
    }

    @Test
    fun `diagnostics writes a timestamped json file and rejects a non object body`() {
        val started = start()
        val reply = call(
            started.port,
            "POST",
            "/api/diagnostics",
            started.token,
            body = "{\"schema\":1,\"note\":\"unit-test\"}",
        )
        assertEquals(200, reply.status)
        val json = JSON(reply.body)
        assertTrue(json.get("ok").asBoolean)
        assertEquals(1, json.get("contract_version").asInt)
        val name = json.get("name").asString
        assertTrue(name.startsWith("action5-workbench-diagnostics-"))
        assertTrue(name.endsWith(".json"))
        val path = File(json.get("path").asString)
        assertTrue("diagnostics file missing: $path", path.isFile)
        assertTrue(
            "diagnostics file outside test directory: $path",
            path.canonicalPath.startsWith(diagnosticsRoot!!.canonicalPath),
        )
        assertEquals(1, JSON(path.readText()).get("schema").asInt)

        val notObject = call(started.port, "POST", "/api/diagnostics", started.token, body = "[]")
        assertEquals(400, notObject.status)
        assertEquals("operation_failed", JSON(notObject.body).get("code").asString)

        val notJson = call(started.port, "POST", "/api/diagnostics", started.token, body = "not json")
        assertEquals(400, notJson.status)
        assertEquals("operation_failed", JSON(notJson.body).get("code").asString)
    }

    @Test
    fun `edl read returns the shape the shared page renders`() {
        val result = EdlReadResult(
            session = "edl-read-20261202-010203",
            sahara = EdlSaharaInfo(serial = "0799FF23", version = 2),
            configure = linkedMapOf(
                "MemoryName" to "UFS",
                "MaxPayloadSizeToTargetInBytes" to "1048576",
            ),
            directory = "/storage/emulated/0/Android/data/dev.action5.workbench/files/" +
                "edl-backups/edl-read-20261202-010203",
            lunCount = 6,
            gptPartitions = linkedMapOf(
                "devinfo" to EdlGptPartitionInfo(4, 239752, 1),
                "abl_a" to EdlGptPartitionInfo(4, 66566, 256),
                "abl_b" to EdlGptPartitionInfo(4, 190279, 256),
            ),
            partitions = listOf(
                EdlPartitionBackup("devinfo", 4, 239752, 1, 4096, "a".repeat(64)),
                EdlPartitionBackup("abl_a", 4, 66566, 256, 1048576, "b".repeat(64)),
                EdlPartitionBackup("abl_b", 4, 190279, 256, 1048576, "c".repeat(64)),
            ),
            reset = true,
        )
        val started = start(edlRead = EdlReadRunner { EdlReadOutcome.Success(result) })
        val reply = call(started.port, "POST", "/api/edl/read", started.token, body = "{}")
        assertEquals(200, reply.status)
        val json = JSON(reply.body)
        assertTrue(json.get("ok").asBoolean)
        assertEquals("edl-read-20261202-010203", json.get("session").asString)
        assertEquals("0799FF23", json.getAsJsonObject("sahara").get("serial").asString)
        assertEquals(2, json.getAsJsonObject("sahara").get("version").asInt)
        assertEquals("UFS", json.getAsJsonObject("configure").get("MemoryName").asString)
        assertEquals(
            "1048576",
            json.getAsJsonObject("configure").get("MaxPayloadSizeToTargetInBytes").asString,
        )
        assertTrue(json.get("directory").asString.endsWith("edl-read-20261202-010203"))
        assertEquals(6, json.getAsJsonObject("gpt").get("luns").asInt)
        val gptPartitions = json.getAsJsonObject("gpt").getAsJsonObject("partitions")
        assertEquals(4, gptPartitions.getAsJsonObject("abl_a").get("lun").asInt)
        assertEquals(66566L, gptPartitions.getAsJsonObject("abl_a").get("first").asLong)
        assertEquals(256L, gptPartitions.getAsJsonObject("abl_a").get("sectors").asLong)

        val partitions = json.getAsJsonArray("partitions")
        assertEquals(3, partitions.size())
        val devinfo = partitions[0].asJsonObject
        assertEquals("devinfo", devinfo.get("name").asString)
        assertEquals(4, devinfo.get("lun").asInt)
        assertEquals(239752L, devinfo.get("first").asLong)
        assertEquals(1L, devinfo.get("sectors").asLong)
        assertEquals(4096L, devinfo.get("bytes").asLong)
        assertEquals("a".repeat(64), devinfo.get("sha256").asString)
        assertTrue(json.get("reset").asBoolean)

        // Empty body is accepted too (the shared page sends {}, but the route
        // is documented as "no body or {}").
        val emptyBody = call(started.port, "POST", "/api/edl/read", started.token, body = "")
        assertEquals(200, emptyBody.status)
    }

    @Test
    fun `edl read maps usb permission and protocol failures to contract errors`() {
        val started = start(
            edlRead = EdlReadRunner {
                EdlReadOutcome.failure(
                    EdlException.CODE_USB_PERMISSION,
                    "尚未授予 USB 访问权限；请在系统弹窗允许访问 9008 设备后重新点击读取。",
                )
            },
        )
        val reply = call(started.port, "POST", "/api/edl/read", started.token, body = "{}")
        assertEquals(409, reply.status)
        val json = JSON(reply.body)
        assertEquals("edl_usb_permission", json.get("code").asString)
        assertEquals(1, json.get("contract_version").asInt)
        assertTrue(json.get("error").asString.contains("USB"))
        assertFalse(json.has("ok"))

        val notReady = start(edlRead = EdlReadRunner {
            EdlReadOutcome.failure(EdlException.CODE_NOT_READY, "未检测到 9008/EDL 设备")
        })
        val notReadyReply = call(notReady.port, "POST", "/api/edl/read", notReady.token, body = "{}")
        assertEquals(409, notReadyReply.status)
        assertEquals("edl_not_ready", JSON(notReadyReply.body).get("code").asString)

        val failed = start(edlRead = EdlReadRunner {
            EdlReadOutcome.failure(EdlException.CODE_READ_FAILED, "Firehose configure 失败")
        })
        val failedReply = call(failed.port, "POST", "/api/edl/read", failed.token, body = "{}")
        assertEquals(400, failedReply.status)
        assertEquals("edl_read_failed", JSON(failedReply.body).get("code").asString)
    }

    @Test
    fun `edl read rejects invalid bodies and reports a busy session`() {
        var runs = 0
        val started = start(edlRead = EdlReadRunner {
            runs += 1
            EdlReadOutcome.failure(EdlException.CODE_READ_FAILED, "fake")
        })
        val invalidJson = call(started.port, "POST", "/api/edl/read", started.token, body = "not json")
        assertEquals(400, invalidJson.status)
        assertEquals("operation_failed", JSON(invalidJson.body).get("code").asString)
        val arrayBody = call(started.port, "POST", "/api/edl/read", started.token, body = "[]")
        assertEquals(400, arrayBody.status)
        assertEquals("operation_failed", JSON(arrayBody.body).get("code").asString)
        assertEquals(0, runs)

        // Without an injected runner the route stays registered but unavailable.
        val noRunner = start()
        val unavailable = call(noRunner.port, "POST", "/api/edl/read", noRunner.token, body = "{}")
        assertEquals(404, unavailable.status)
        assertEquals("capability_unavailable", JSON(unavailable.body).get("code").asString)
        assertTrue(JSON(unavailable.body).getAsJsonArray("missing_capabilities").toString().contains("edlRead"))
    }

    @Test
    fun `edl read uses the contract error shape when the runner throws`() {
        val started = start(edlRead = EdlReadRunner {
            throw EdlException("模拟会话异常", EdlException.CODE_READ_FAILED)
        })
        val reply = call(started.port, "POST", "/api/edl/read", started.token, body = "{}")
        assertEquals(400, reply.status)
        val json = JSON(reply.body)
        assertEquals("edl_read_failed", json.get("code").asString)
        assertTrue(json.get("error").asString.contains("模拟会话异常"))
        assertEquals(1, json.get("contract_version").asInt)
    }

    @Test
    fun `shutdown answers first and then invokes the shutdown callback`() {
        val started = start()
        val reply = call(started.port, "POST", "/api/shutdown", started.token)
        assertEquals(200, reply.status)
        val json = JSON(reply.body)
        assertTrue(json.get("ok").asBoolean)
        assertEquals("工作台已退出。", json.get("message").asString)

        val deadline = System.currentTimeMillis() + 3_000
        while (shutdownCount == 0 && System.currentTimeMillis() < deadline) {
            Thread.sleep(25)
        }
        assertEquals("shutdown callback was not invoked", 1, shutdownCount)
    }
}
