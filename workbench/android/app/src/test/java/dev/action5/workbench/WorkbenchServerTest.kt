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
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit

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
        edlWrite: EdlWriteRunner? = null,
        adbVerify: AdbVerifyRunner? = null,
        packages: PackageApi? = null,
        displayWake: (() -> JsonValue)? = null,
    ): Started {
        server?.stop()
        shutdownCount = 0
        val root = Files.createTempDirectory("a5-workbench-server-test").toFile()
        diagnosticsRoot = root
        val assets = WorkbenchServer.Assets { path ->
            when (path) {
                "web/index.html" -> indexHtml.toByteArray(StandardCharsets.UTF_8)
                "web/app.js" -> appJs.toByteArray(StandardCharsets.UTF_8)
                "web/i18n.js" -> "export function initI18n() { return 'en'; }\n".toByteArray(StandardCharsets.UTF_8)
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
            edlWrite = edlWrite,
            adbVerify = adbVerify,
            packages = packages,
            displayWake = displayWake,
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
    fun `capabilities report all fifteen android flags from contract v1`() {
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
            "edlWrite" to true,
            "adb" to true,
            "packageImport" to true,
            "packageInstall" to true,
            "nativeExtension" to false,
            "shutdown" to true,
            "fileImport" to true,
            "diagnosticsExport" to true,
            "download" to false,
            "clipboard" to false,
            "screenAlwaysOn" to true,
            "usbPermissionPrompt" to true,
            "cloud" to true,
        )
        val capabilities = json.getAsJsonObject("capabilities")
        assertEquals(16, capabilities.size())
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

        // CP5B enables packageImport/packageInstall, so /api/plan is a live
        // route now; the server (without an injected package service in this
        // test) answers a readable 404 only after body validation.
        val plan = call(started.port, "POST", "/api/plan", started.token, body = "{}")
        assertEquals(400, plan.status)
        assertEquals("operation_failed", JSON(plan.body).get("code").asString)

        // A route whose capability is still false stays capability-gated.
        val nativeLog = call(started.port, "POST", "/api/native-log", started.token, body = "{}")
        assertEquals(404, nativeLog.status)
        assertEquals("capability_unavailable", JSON(nativeLog.body).get("code").asString)

        // Unknown path and wrong method stay route errors, not capability errors.
        val unknown = call(started.port, "GET", "/api/no-such-route", started.token)
        assertEquals(404, unknown.status)
        assertEquals("route_unavailable", JSON(unknown.body).get("code").asString)

        val wrongMethod = call(started.port, "GET", "/api/prepare/unlock", started.token)
        assertEquals(404, wrongMethod.status)
        assertEquals("route_unavailable", JSON(wrongMethod.body).get("code").asString)
    }

    // ------------------------------------------------- CP5B package lifecycle

    private class FakePackageApi : PackageApi {
        var stateCalls = 0
        var lastPlanAction: String? = null
        var lastPlanPackages: List<String>? = null
        var lastApplyAction: String? = null
        var lastApplyToken: String? = null
        var lastImportArchive: ByteArray? = null
        var lastImportSignature: String? = null
        var lastBundledId: String? = null
        var lastEngineering: Boolean? = null
        var recoverCalls = 0
        var failure: PackageException? = null
        var applyLatch: CountDownLatch? = null
        val applyStarted = CountDownLatch(1)

        override fun statePayload(): JsonValue {
            stateCalls += 1
            failure?.let { throw it }
            return jsonObject(
                linkedMapOf(
                    "contract_version" to 1,
                    "mode" to "android",
                    "root_adb" to true,
                    "installed" to linkedMapOf("foundation" to "0.4.2"),
                    "available" to linkedMapOf("a5CLI" to linkedMapOf("version" to "0.4.0")),
                    "pending" to false,
                    "engineeringEnabled" to false,
                    "data_total_bytes" to 1000,
                    "data_free_bytes" to 900,
                    "data_free_inodes" to 100,
                    "data_installed_bytes" to 10,
                    "data_recovery_temp_bytes" to 0,
                    "native" to linkedMapOf(
                        "supported" to false,
                        "available" to emptyMap<String, Any?>(),
                        "installed" to emptyMap<String, Any?>(),
                    ),
                ),
            )
        }

        override fun plan(action: String, packages: List<String>): PackagePlan {
            failure?.let { throw it }
            lastPlanAction = action
            lastPlanPackages = packages
            return PackagePlan(
                action = action,
                packages = packages,
                before = mapOf("foundation" to "0.4.2"),
                after = mapOf("foundation" to "0.4.2", "a5CLI" to "0.4.0"),
                fingerprints = mapOf("a5CLI" to "b".repeat(64)),
                history = null,
                storage = StorageEstimate(true, 900, 100, 100, 10, false),
                token = "plan-token",
            )
        }

        override fun apply(action: String, packages: List<String>, token: String): JsonValue {
            failure?.let { throw it }
            lastApplyAction = action
            lastApplyToken = token
            applyStarted.countDown()
            applyLatch?.await(5, TimeUnit.SECONDS)
            return jsonObject(
                linkedMapOf(
                    "ok" to true,
                    "domain" to "legacy",
                    "action" to action,
                    "phase" to "committed",
                ),
            )
        }

        override fun importArchive(archive: ByteArray, signatureBase64: String): JsonValue {
            failure?.let { throw it }
            lastImportArchive = archive
            lastImportSignature = signatureBase64
            return jsonObject(linkedMapOf("ok" to true, "id" to "photo-enhance", "version" to "0.4.1"))
        }

        override fun importBundled(id: String): JsonValue {
            failure?.let { throw it }
            lastBundledId = id
            return jsonObject(linkedMapOf("ok" to true, "id" to id, "version" to "0.4.0", "bundled" to true))
        }

        override fun engineering(enabled: Boolean): JsonValue {
            failure?.let { throw it }
            lastEngineering = enabled
            return jsonObject(linkedMapOf("ok" to true, "enabled" to enabled))
        }

        override fun recover(): JsonValue {
            failure?.let { throw it }
            recoverCalls += 1
            return jsonObject(linkedMapOf("ok" to true, "phase" to "committed"))
        }
    }

    private fun callRaw(
        port: Int,
        path: String,
        token: String,
        body: ByteArray,
        contentType: String,
        signature: String? = null,
    ): Reply {
        val connection = URI("http://127.0.0.1:$port$path").toURL().openConnection() as HttpURLConnection
        connection.requestMethod = "POST"
        connection.connectTimeout = 5_000
        connection.readTimeout = 5_000
        connection.setRequestProperty("x-a5-session", token)
        connection.setRequestProperty("content-type", contentType)
        if (signature != null) connection.setRequestProperty("x-a5-signature", signature)
        connection.doOutput = true
        connection.setFixedLengthStreamingMode(body.size)
        connection.outputStream.use { it.write(body) }
        val status = connection.responseCode
        val stream = if (status >= 400) connection.errorStream else connection.inputStream
        val text = stream?.bufferedReader(StandardCharsets.UTF_8)?.use { it.readText() }.orEmpty()
        connection.disconnect()
        return Reply(status, text, connection.contentType.orEmpty())
    }

    @Test
    fun `state uses the package service shape when injected`() {
        val api = FakePackageApi()
        val started = start(packages = api)
        val json = JSON(call(started.port, "GET", "/api/state", started.token).body)
        assertEquals("android", json.get("mode").asString)
        assertTrue(json.get("root_adb").asBoolean)
        assertEquals("0.4.2", json.getAsJsonObject("installed").get("foundation").asString)
        assertEquals("0.4.0", json.getAsJsonObject("available").getAsJsonObject("a5CLI").get("version").asString)
        assertEquals(900L, json.get("data_free_bytes").asLong)
        assertEquals(100L, json.get("data_free_inodes").asLong)
        assertEquals(1, api.stateCalls)
    }

    @Test
    fun `state maps a missing root adb to the contract error shape`() {
        val api = FakePackageApi().apply {
            failure = PackageException(409, "root_adb_unavailable", "未检测到 Root ADB 设备；请连接相机。")
        }
        val started = start(packages = api)
        val reply = call(started.port, "GET", "/api/state", started.token)
        assertEquals(409, reply.status)
        val json = JSON(reply.body)
        assertEquals("root_adb_unavailable", json.get("code").asString)
        assertTrue(json.get("error").asString.contains("Root ADB"))
        assertEquals(1, json.get("contract_version").asInt)
    }

    @Test
    fun `plan forwards action and packages and returns plan shape`() {
        val api = FakePackageApi()
        val started = start(packages = api)
        val reply = call(
            started.port,
            "POST",
            "/api/plan",
            started.token,
            body = """{"action":"install","packages":["foundation","a5CLI"]}""",
        )
        assertEquals(200, reply.status)
        val json = JSON(reply.body)
        assertEquals("legacy", json.get("domain").asString)
        assertEquals("install", json.get("action").asString)
        assertEquals("plan-token", json.get("token").asString)
        assertEquals(900L, json.getAsJsonObject("storage").get("free_bytes").asLong)
        assertEquals(listOf("foundation", "a5CLI"), api.lastPlanPackages)
    }

    @Test
    fun `plan token mismatch surfaces stale_plan as 400`() {
        val api = FakePackageApi().apply {
            failure = PackageException(400, "stale_plan", "安装方案已变化，请重新确认。")
        }
        val started = start(packages = api)
        val reply = call(
            started.port,
            "POST",
            "/api/plan",
            started.token,
            body = """{"action":"install","packages":["a5CLI"]}""",
        )
        assertEquals(400, reply.status)
        assertEquals("stale_plan", JSON(reply.body).get("code").asString)
    }

    @Test
    fun `apply forwards token and returns receipt result`() {
        val api = FakePackageApi()
        val started = start(packages = api)
        val reply = call(
            started.port,
            "POST",
            "/api/apply",
            started.token,
            body = """{"action":"install","packages":["foundation"],"token":"plan-token"}""",
        )
        assertEquals(200, reply.status)
        val json = JSON(reply.body)
        assertTrue(json.get("ok").asBoolean)
        assertEquals("committed", json.get("phase").asString)
        assertEquals("plan-token", api.lastApplyToken)
        assertEquals("install", api.lastApplyAction)
    }

    @Test
    fun `a second ADB operation during apply answers 409 busy`() {
        val api = FakePackageApi().apply { applyLatch = CountDownLatch(1) }
        val started = start(packages = api)
        val executor = Executors.newSingleThreadExecutor()
        val applyFuture = executor.submit<Reply> {
            call(
                started.port,
                "POST",
                "/api/apply",
                started.token,
                body = """{"action":"install","packages":["foundation"],"token":"t"}""",
            )
        }
        assertTrue("apply 未开始", api.applyStarted.await(5, TimeUnit.SECONDS))
        val second = call(started.port, "GET", "/api/state", started.token)
        assertEquals(409, second.status)
        assertEquals("operation_busy", JSON(second.body).get("code").asString)
        api.applyLatch!!.countDown()
        assertEquals(200, applyFuture.get(5, TimeUnit.SECONDS).status)
        executor.shutdownNow()
    }

    @Test
    fun `import accepts raw octet stream with signature header`() {
        val api = FakePackageApi()
        val started = start(packages = api)
        val archive = ByteArray(2048) { it.toByte() }
        val signature = "A".repeat(86) + "=="
        val reply = callRaw(
            started.port,
            "/api/import",
            started.token,
            archive,
            "application/octet-stream",
            signature,
        )
        assertEquals(200, reply.status)
        assertEquals("photo-enhance", JSON(reply.body).get("id").asString)
        assertTrue(archive.contentEquals(api.lastImportArchive))
        assertEquals(signature, api.lastImportSignature)
    }

    @Test
    fun `import rejects a missing signature or wrong content type`() {
        val api = FakePackageApi()
        val started = start(packages = api)
        val wrongType = callRaw(
            started.port,
            "/api/import",
            started.token,
            ByteArray(3),
            "application/json",
            "A".repeat(86) + "==",
        )
        assertEquals(400, wrongType.status)
        assertEquals("operation_failed", JSON(wrongType.body).get("code").asString)
        val missingSignature = callRaw(
            started.port,
            "/api/import",
            started.token,
            ByteArray(3),
            "application/octet-stream",
            null,
        )
        assertEquals(400, missingSignature.status)
        assertEquals("operation_failed", JSON(missingSignature.body).get("code").asString)
    }

    @Test
    fun `import-bundled engineering and recover routes forward requests`() {
        val api = FakePackageApi()
        val started = start(packages = api)
        val bundled = call(
            started.port,
            "POST",
            "/api/import-bundled",
            started.token,
            body = """{"id":"devtools-ui"}""",
        )
        assertEquals(200, bundled.status)
        assertEquals("devtools-ui", api.lastBundledId)

        val engineering = call(
            started.port,
            "POST",
            "/api/engineering",
            started.token,
            body = """{"enabled":true}""",
        )
        assertEquals(200, engineering.status)
        assertEquals(true, api.lastEngineering)

        val recover = call(started.port, "POST", "/api/recover", started.token, body = "")
        assertEquals(200, recover.status)
        assertEquals(1, api.recoverCalls)

        val badEngineering = call(
            started.port,
            "POST",
            "/api/engineering",
            started.token,
            body = """{"enabled":"yes"}""",
        )
        assertEquals(400, badEngineering.status)
    }

    @Test
    fun `display wake route reports before and after aod state`() {
        val started = start(
            displayWake = {
                jsonObject(
                    linkedMapOf(
                        "ok" to true,
                        "action" to "display-wake",
                        "before" to "primary=AOD_Status :ON",
                        "after" to "primary=AOD_Status :OFF",
                    ),
                )
            },
        )
        val reply = call(started.port, "POST", "/api/display/wake", started.token, body = "{}")
        assertEquals(200, reply.status)
        val json = JSON(reply.body)
        assertTrue(json.get("ok").asBoolean)
        assertTrue(json.get("after").asString.contains("OFF"))
    }

    @Test
    fun `display wake reports unavailable when not wired`() {
        val started = start()
        val reply = call(started.port, "POST", "/api/display/wake", started.token, body = "{}")
        assertEquals(404, reply.status)
        assertEquals("capability_unavailable", JSON(reply.body).get("code").asString)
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

    // ------------------------------------------------------------- EDL write

    private fun edl9008Device(
        serial: String = "0799FF23",
        permission: Boolean = true,
    ): UsbDeviceInfo = UsbDeviceInfo(
        vendorId = 0x05C6,
        productId = 0x9008,
        productName = "QUSB_BULK_CID:0411_SN:$serial",
        serialName = serial,
        deviceName = "/dev/bus/usb/001/002",
        hasPermission = permission,
    )

    private fun fakeWriteResult(): EdlWriteResult = EdlWriteResult(
        session = "edl-write-20261202-010203",
        directory = "/storage/emulated/0/Android/data/dev.action5.workbench/files/" +
            "edl-writes/edl-write-20261202-010203",
        targetSerial = "0799FF23",
        sahara = EdlSaharaInfo(serial = "0799FF23", version = 3),
        configure = linkedMapOf(
            "MemoryName" to "UFS",
            "MaxPayloadSizeToTargetInBytes" to "1048576",
        ),
        backup = linkedMapOf(
            "devinfo" to EdlWriteBackupEntry("devinfo", 4, 239752, 1, 4096, "a".repeat(64)),
            "abl_a" to EdlWriteBackupEntry("abl_a", 4, 66566, 256, 1048576, "b".repeat(64)),
            "abl_b" to EdlWriteBackupEntry("abl_b", 4, 190279, 256, 1048576, "c".repeat(64)),
        ),
        devinfo = DevinfoPlan(
            generated = true,
            status = "generated",
            beforeSha256 = "d".repeat(64),
            afterSha256 = "e".repeat(64),
            flagsBefore = linkedMapOf("0x10" to 0, "0x18" to 0),
            flagsAfter = linkedMapOf("0x10" to 1, "0x18" to 1),
            payload = ByteArray(0),
        ),
        abl = EdlAblOutcome(
            candidateSha256 = "f".repeat(64),
            derived = true,
            sourceSha256 = "b".repeat(64),
            sourceSlot = "abl_a",
            payloadSha256 = "9".repeat(64),
            derivedSha256 = "f".repeat(64),
            slotsWritten = listOf("abl_a", "abl_b"),
            slotsUnchanged = emptyList(),
        ),
        writes = linkedMapOf(
            "devinfo" to EdlWriteVerification("devinfo", 4096, "e".repeat(64), true, 0.2),
            "abl_a" to EdlWriteVerification(
                "abl_a",
                1048576,
                "f".repeat(64),
                true,
                1.1,
            ),
            "abl_b" to EdlWriteVerification(
                "abl_b",
                1048576,
                "f".repeat(64),
                true,
                1.2,
            ),
        ),
        rollback = null,
        reset = true,
        complete = true,
    )

    // ------------------------------------------------------------ CP5 adb fixtures

    private fun adbDevice(
        vendorId: Int = 0x2CA3,
        productId: Int = 0x0025,
        product: String = "qcs8550_ac204_SN:0799FF23",
        serial: String = "",
        permission: Boolean = true,
        withAdbInterface: Boolean = true,
    ) = UsbDeviceInfo(
        vendorId = vendorId,
        productId = productId,
        productName = product,
        serialName = serial,
        deviceName = "/dev/bus/usb/001/007",
        hasPermission = permission,
        interfaces = if (withAdbInterface) {
            listOf(
                UsbInterfaceInfo(0, 0xFF, 0xFF, 0x30),
                UsbInterfaceInfo(1, 0xFF, 0x42, 0x01),
            )
        } else {
            listOf(UsbInterfaceInfo(0, 0xFF, 0xFF, 0x30), UsbInterfaceInfo(1, 0xFF, 0x43, 0x01))
        },
    )

    private fun fakeAdbResult(): AdbVerifyResult = AdbVerifyResult(
        serial = "0799FF23",
        root = true,
        idOutput = "uid=0(root) gid=0(root) groups=0(root) context=u:r:su:s0",
        cmdline = "console=ttyMSM0 mp_state=engineering androidboot.secure_debug=1 boot_hsusb_comp=8008",
        cmdlineOk = true,
        services = linkedMapOf("dji_system" to "active", "dji_camera3" to "active", "adbd" to "active"),
        bootId = "bdfd1d09-e8b2-46b4-9514-02e9a1f4ba19",
        timings = linkedMapOf("connect_ms" to 123L, "shell_ms" to 45L),
        authorized = true,
        deviceBanner = "device::ro.product.name=qcs8550_ac204;features=shell_v2,cmd",
    )

    private fun fakeReadResult(): EdlReadResult = EdlReadResult(
        session = "edl-read-20261202-010203",
        sahara = EdlSaharaInfo("0799FF23", 3),
        configure = linkedMapOf("MemoryName" to "UFS"),
        directory = "/tmp/edl-read",
        lunCount = 6,
        gptPartitions = emptyMap(),
        partitions = emptyList(),
        reset = true,
    )

    private val validWriteBody = "{\"confirm\":\"WRITE\",\"serial\":\"0799FF23\"}"

    @Test
    fun `edl write rejects invalid confirmation and body`() {
        var runs = 0
        val started = start(
            snapshot = usbSnapshot(edl9008Device()),
            edlWrite = EdlWriteRunner {
                runs += 1
                EdlWriteOutcome.Success(fakeWriteResult())
            },
        )
        for (body in listOf(
            "{\"serial\":\"0799FF23\"}",
            "{\"confirm\":\"write\",\"serial\":\"0799FF23\"}",
            "{\"confirm\":\"WRITE!\"}",
        )) {
            val reply = call(started.port, "POST", "/api/edl/write", started.token, body = body)
            assertEquals(400, reply.status)
            assertEquals("edl_confirm_mismatch", JSON(reply.body).get("code").asString)
            assertEquals(1, JSON(reply.body).get("contract_version").asInt)
        }
        for (body in listOf("not json", "[]", "")) {
            val reply = call(started.port, "POST", "/api/edl/write", started.token, body = body)
            assertEquals(400, reply.status)
            assertEquals("operation_failed", JSON(reply.body).get("code").asString)
        }
        assertEquals(0, runs)
    }

    @Test
    fun `edl write requires an authorized matching 9008 camera`() {
        var runs = 0
        val runner = EdlWriteRunner {
            runs += 1
            EdlWriteOutcome.Success(fakeWriteResult())
        }

        val absent = start(edlWrite = runner)
        val notReady = call(absent.port, "POST", "/api/edl/write", absent.token, body = validWriteBody)
        assertEquals(409, notReady.status)
        assertEquals("edl_not_ready", JSON(notReady.body).get("code").asString)

        val unauthorized = start(
            snapshot = usbSnapshot(edl9008Device(permission = false)),
            edlWrite = runner,
        )
        val permission = call(
            unauthorized.port,
            "POST",
            "/api/edl/write",
            unauthorized.token,
            body = validWriteBody,
        )
        assertEquals(409, permission.status)
        assertEquals("edl_usb_permission", JSON(permission.body).get("code").asString)

        val otherSerial = start(
            snapshot = usbSnapshot(edl9008Device(serial = "AABBCCDD")),
            edlWrite = runner,
        )
        val mismatch = call(otherSerial.port, "POST", "/api/edl/write", otherSerial.token, body = validWriteBody)
        assertEquals(400, mismatch.status)
        assertEquals("edl_serial_mismatch", JSON(mismatch.body).get("code").asString)

        val invalidSerial = call(
            otherSerial.port,
            "POST",
            "/api/edl/write",
            otherSerial.token,
            body = "{\"confirm\":\"WRITE\",\"serial\":\"nope\"}",
        )
        assertEquals(400, invalidSerial.status)
        assertEquals("edl_serial_mismatch", JSON(invalidSerial.body).get("code").asString)

        val noSerialProduct = start(
            snapshot = usbSnapshot(
                UsbDeviceInfo(
                    vendorId = 0x05C6,
                    productId = 0x9008,
                    productName = "QUSB_BULK_CID:0411",
                    serialName = "",
                    deviceName = "/dev/bus/usb/001/009",
                    hasPermission = true,
                ),
            ),
            edlWrite = runner,
        )
        val unknown = call(
            noSerialProduct.port,
            "POST",
            "/api/edl/write",
            noSerialProduct.token,
            body = validWriteBody,
        )
        assertEquals(400, unknown.status)
        assertEquals("edl_serial_mismatch", JSON(unknown.body).get("code").asString)
        assertEquals(0, runs)
    }

    @Test
    fun `edl write returns the shape the shared page renders`() {
        val started = start(
            snapshot = usbSnapshot(edl9008Device()),
            edlWrite = EdlWriteRunner { request ->
                assertEquals("0799FF23", request.serial)
                EdlWriteOutcome.Success(fakeWriteResult())
            },
        )
        val reply = call(started.port, "POST", "/api/edl/write", started.token, body = validWriteBody)
        assertEquals(200, reply.status)
        val json = JSON(reply.body)
        assertTrue(json.get("ok").asBoolean)
        assertEquals("edl-write-20261202-010203", json.get("session").asString)
        assertTrue(json.get("directory").asString.endsWith("edl-write-20261202-010203"))
        assertEquals("0799FF23", json.getAsJsonObject("target").get("serial").asString)
        assertEquals(3, json.getAsJsonObject("sahara").get("version").asInt)
        assertEquals("UFS", json.getAsJsonObject("configure").get("MemoryName").asString)
        assertEquals(
            "a".repeat(64),
            json.getAsJsonObject("backup").getAsJsonObject("devinfo").get("sha256").asString,
        )
        val devinfo = json.getAsJsonObject("devinfo")
        assertEquals("d".repeat(64), devinfo.get("before_sha256").asString)
        assertEquals("e".repeat(64), devinfo.get("after_sha256").asString)
        assertEquals(0, devinfo.getAsJsonObject("flags_before").get("0x10").asInt)
        assertEquals(1, devinfo.getAsJsonObject("flags_after").get("0x18").asInt)
        assertTrue(devinfo.get("generated").asBoolean)
        val abl = json.getAsJsonObject("abl")
        assertTrue(abl.get("derived").asBoolean)
        assertEquals("abl_a", abl.get("source_slot").asString)
        assertEquals("b".repeat(64), abl.get("source_sha256").asString)
        assertEquals("9".repeat(64), abl.get("payload_sha256").asString)
        assertEquals("f".repeat(64), abl.get("derived_sha256").asString)
        assertEquals("f".repeat(64), abl.get("candidate_sha256").asString)
        assertEquals(2, abl.getAsJsonArray("slots_written").size())
        val writes = json.getAsJsonObject("writes")
        assertEquals(3, writes.size())
        assertTrue(writes.getAsJsonObject("abl_a").get("verified").asBoolean)
        assertTrue(writes.getAsJsonObject("devinfo").get("verified").asBoolean)
        assertTrue(json.get("rollback").isJsonNull)
        assertTrue(json.get("reset").asBoolean)
        assertTrue(json.get("complete").asBoolean)
    }

    @Test
    fun `edl write maps runner failures and missing capability`() {
        val material = start(
            snapshot = usbSnapshot(edl9008Device()),
            edlWrite = EdlWriteRunner {
                EdlWriteOutcome.failure(
                    EdlException.CODE_MATERIAL_MISSING,
                    "应用内没有候选 ABL",
                )
            },
        )
        val materialReply = call(material.port, "POST", "/api/edl/write", material.token, body = validWriteBody)
        assertEquals(400, materialReply.status)
        val materialJson = JSON(materialReply.body)
        assertEquals("edl_material_missing", materialJson.get("code").asString)
        assertTrue(materialJson.get("error").asString.contains("候选 ABL"))
        assertFalse(materialJson.has("ok"))

        val failed = start(
            snapshot = usbSnapshot(edl9008Device()),
            edlWrite = EdlWriteRunner {
                EdlWriteOutcome.failure(
                    EdlException.CODE_WRITE_FAILED,
                    "回读校验失败；已回滚所有已尝试分区的原字节",
                )
            },
        )
        val failedReply = call(failed.port, "POST", "/api/edl/write", failed.token, body = validWriteBody)
        assertEquals(400, failedReply.status)
        assertEquals("edl_write_failed", JSON(failedReply.body).get("code").asString)

        val permission = start(
            snapshot = usbSnapshot(edl9008Device()),
            edlWrite = EdlWriteRunner {
                EdlWriteOutcome.failure(
                    EdlException.CODE_USB_PERMISSION,
                    "尚未授予 USB 访问权限",
                )
            },
        )
        val permissionReply = call(permission.port, "POST", "/api/edl/write", permission.token, body = validWriteBody)
        assertEquals(409, permissionReply.status)
        assertEquals("edl_usb_permission", JSON(permissionReply.body).get("code").asString)

        val thrown = start(
            snapshot = usbSnapshot(edl9008Device()),
            edlWrite = EdlWriteRunner {
                throw EdlException("模拟写入会话异常", EdlException.CODE_WRITE_FAILED)
            },
        )
        val thrownReply = call(thrown.port, "POST", "/api/edl/write", thrown.token, body = validWriteBody)
        assertEquals(400, thrownReply.status)
        assertEquals("edl_write_failed", JSON(thrownReply.body).get("code").asString)
        assertTrue(JSON(thrownReply.body).get("error").asString.contains("模拟写入会话异常"))

        // Registered route without an injected runner stays capability-gated.
        val noRunner = start(snapshot = usbSnapshot(edl9008Device()))
        val unavailable = call(noRunner.port, "POST", "/api/edl/write", noRunner.token, body = validWriteBody)
        assertEquals(404, unavailable.status)
        assertEquals("capability_unavailable", JSON(unavailable.body).get("code").asString)
        assertTrue(
            JSON(unavailable.body).getAsJsonArray("missing_capabilities").toString().contains("edlWrite"),
        )
    }

    @Test
    fun `edl read and write share one session lock`() {
        val entered = CountDownLatch(1)
        val release = CountDownLatch(1)
        val started = start(
            snapshot = usbSnapshot(edl9008Device()),
            edlRead = EdlReadRunner { EdlReadOutcome.Success(fakeReadResult()) },
            edlWrite = EdlWriteRunner {
                entered.countDown()
                if (!release.await(5, TimeUnit.SECONDS)) {
                    throw EdlException("lock test timeout", EdlException.CODE_WRITE_FAILED)
                }
                EdlWriteOutcome.Success(fakeWriteResult())
            },
        )
        val executor = Executors.newSingleThreadExecutor()
        var readStartedLatch: CountDownLatch? = null
        var readReleaseLatch: CountDownLatch? = null
        try {
            val write = executor.submit<Reply> {
                call(started.port, "POST", "/api/edl/write", started.token, body = validWriteBody)
            }
            assertTrue(entered.await(5, TimeUnit.SECONDS))
            val busyRead = call(started.port, "POST", "/api/edl/read", started.token, body = "{}")
            assertEquals(409, busyRead.status)
            assertEquals("operation_busy", JSON(busyRead.body).get("code").asString)
            release.countDown()
            assertEquals(200, write.get(10, TimeUnit.SECONDS).status)

            // Reverse direction: a blocking read makes a write return 409.
            val readStarted = CountDownLatch(1)
            val readRelease = CountDownLatch(1)
            readStartedLatch = readStarted
            readReleaseLatch = readRelease
            val blocked = start(
                snapshot = usbSnapshot(edl9008Device()),
                edlRead = EdlReadRunner {
                    readStarted.countDown()
                    if (!readRelease.await(5, TimeUnit.SECONDS)) {
                        throw EdlException("lock test timeout", EdlException.CODE_READ_FAILED)
                    }
                    EdlReadOutcome.Success(fakeReadResult())
                },
                edlWrite = EdlWriteRunner { EdlWriteOutcome.Success(fakeWriteResult()) },
            )
            val read = executor.submit<Reply> {
                call(blocked.port, "POST", "/api/edl/read", blocked.token, body = "{}")
            }
            assertTrue(readStarted.await(5, TimeUnit.SECONDS))
            val busyWrite = call(blocked.port, "POST", "/api/edl/write", blocked.token, body = validWriteBody)
            assertEquals(409, busyWrite.status)
            assertEquals("operation_busy", JSON(busyWrite.body).get("code").asString)
            readRelease.countDown()
            assertEquals(200, read.get(10, TimeUnit.SECONDS).status)
        } finally {
            release.countDown()
            readReleaseLatch?.countDown()
            executor.shutdownNow()
        }
    }

    // ---------------------------------------------------------------- CP5 adb

    @Test
    fun `prepare reports root adb without restore or boot claims`() {
        val started = start(snapshot = usbSnapshot(adbDevice()))
        val json = JSON(call(started.port, "GET", "/api/prepare", started.token).body)
        assertEquals(1, json.get("contract_version").asInt)

        val state = json.getAsJsonObject("state")
        assertEquals("root_adb", state.get("phase").asString)
        assertEquals("0799FF23", state.get("serial").asString)

        val usbState = json.getAsJsonObject("usb_state")
        assertEquals("adb-ready", usbState.get("state").asString)
        assertTrue(usbState.get("message").asString.contains("Root ADB"))
        assertEquals("", usbState.get("authorization_hint").asString)

        val adb = json.getAsJsonObject("adb")
        assertTrue(adb.get("ready").asBoolean)
        assertEquals("adb-ready", adb.get("state").asString)
        assertEquals("0799FF23", adb.get("serial").asString)
        assertTrue(json.getAsJsonObject("dependencies").get("adb").asBoolean)
        assertTrue(
            json.getAsJsonObject("data_guard").get("message").asString.contains("Root ADB"),
        )

        // The shared page treats these as the macOS restore-wait state.
        for (forbidden in listOf("restore_pending", "boot_session", "boot_verification", "preparation_result")) {
            assertFalse("prepare must not contain $forbidden", json.has(forbidden))
        }
    }

    @Test
    fun `prepare keeps an ordinary dji camera out of root adb`() {
        val started = start(
            snapshot = usbSnapshot(
                adbDevice(
                    product = "OsmoAction5pro_SN:A535E1B8",
                    withAdbInterface = false,
                ),
            ),
        )
        val json = JSON(call(started.port, "GET", "/api/prepare", started.token).body)
        val state = json.getAsJsonObject("state")
        assertEquals("ordinary", state.get("phase").asString)
        assertEquals("", state.get("serial").asString)
        assertEquals("dji-normal-no-adb", json.getAsJsonObject("usb_state").get("state").asString)
        assertTrue(json.get("adb").isJsonNull)
        assertFalse(json.getAsJsonObject("dependencies").get("adb").asBoolean)
    }

    @Test
    fun `adb verify returns the shape the shared page and lead curl expect`() {
        var runs = 0
        val started = start(
            snapshot = usbSnapshot(adbDevice()),
            adbVerify = AdbVerifyRunner {
                runs += 1
                AdbVerifyOutcome.Success(fakeAdbResult())
            },
        )
        val reply = call(started.port, "POST", "/api/adb/verify", started.token, body = "{}")
        assertEquals(200, reply.status)
        assertTrue(reply.contentType.startsWith("application/json"))
        val json = JSON(reply.body)
        assertEquals(1, json.get("contract_version").asInt)
        assertTrue(json.get("ok").asBoolean)
        assertEquals("0799FF23", json.get("serial").asString)
        assertTrue(json.get("root").asBoolean)
        assertTrue(json.get("id").asString.contains("uid=0(root)"))
        assertTrue(json.get("cmdline_ok").asBoolean)
        assertTrue(json.get("cmdline").asString.contains("mp_state=engineering"))
        assertTrue(json.get("cmdline").asString.contains("androidboot.secure_debug=1"))
        val services = json.getAsJsonObject("services")
        assertEquals("active", services.get("dji_system").asString)
        assertEquals("active", services.get("dji_camera3").asString)
        assertEquals("active", services.get("adbd").asString)
        assertEquals("bdfd1d09-e8b2-46b4-9514-02e9a1f4ba19", json.get("boot_id").asString)
        val timings = json.getAsJsonObject("timings")
        assertEquals(123L, timings.get("connect_ms").asLong)
        assertEquals(45L, timings.get("shell_ms").asLong)
        assertTrue(json.get("authorized").asBoolean)
        assertEquals(1, runs)
    }

    @Test
    fun `adb verify maps failures to the shared adb_verify_failed error`() {
        val failed = start(
            snapshot = usbSnapshot(adbDevice()),
            adbVerify = AdbVerifyRunner {
                AdbVerifyOutcome.Failure(400, "Root 验收未通过：adb shell id 不是 uid=0(root)")
            },
        )
        val failedReply = call(failed.port, "POST", "/api/adb/verify", failed.token, body = "{}")
        assertEquals(400, failedReply.status)
        val failedJson = JSON(failedReply.body)
        assertEquals("adb_verify_failed", failedJson.get("code").asString)
        assertEquals(1, failedJson.get("contract_version").asInt)
        assertTrue(failedJson.get("error").asString.contains("uid=0(root)"))
        assertFalse(failedJson.has("ok"))

        val notReady = start(
            adbVerify = AdbVerifyRunner {
                AdbVerifyOutcome.Failure(409, "未检测到 Root ADB 设备")
            },
        )
        val notReadyReply = call(notReady.port, "POST", "/api/adb/verify", notReady.token, body = "{}")
        assertEquals(409, notReadyReply.status)
        assertEquals("adb_verify_failed", JSON(notReadyReply.body).get("code").asString)

        val thrown = start(
            snapshot = usbSnapshot(adbDevice()),
            adbVerify = AdbVerifyRunner { throw AdbException("模拟 ADB 协议异常") },
        )
        val thrownReply = call(thrown.port, "POST", "/api/adb/verify", thrown.token, body = "{}")
        assertEquals(400, thrownReply.status)
        assertEquals("adb_verify_failed", JSON(thrownReply.body).get("code").asString)
        assertTrue(JSON(thrownReply.body).get("error").asString.contains("模拟 ADB 协议异常"))

        // The body is optional, but if present it must be a JSON object.
        val invalid = call(thrown.port, "POST", "/api/adb/verify", thrown.token, body = "not json")
        assertEquals(400, invalid.status)
        assertEquals("operation_failed", JSON(invalid.body).get("code").asString)
        val array = call(thrown.port, "POST", "/api/adb/verify", thrown.token, body = "[]")
        assertEquals(400, array.status)
        assertEquals("operation_failed", JSON(array.body).get("code").asString)

        // Registered route without an injected runner stays capability-gated.
        val noRunner = start(snapshot = usbSnapshot(adbDevice()))
        val unavailable = call(noRunner.port, "POST", "/api/adb/verify", noRunner.token, body = "{}")
        assertEquals(404, unavailable.status)
        assertEquals("capability_unavailable", JSON(unavailable.body).get("code").asString)

        val wrongMethod = call(noRunner.port, "GET", "/api/adb/verify", noRunner.token)
        assertEquals(404, wrongMethod.status)
        assertEquals("route_unavailable", JSON(wrongMethod.body).get("code").asString)
    }

    @Test
    fun `adb verify does not take the edl session lock`() {
        val entered = CountDownLatch(1)
        val release = CountDownLatch(1)
        val started = start(
            snapshot = usbSnapshot(adbDevice()),
            edlRead = EdlReadRunner { EdlReadOutcome.Success(fakeReadResult()) },
            adbVerify = AdbVerifyRunner {
                entered.countDown()
                if (!release.await(5, TimeUnit.SECONDS)) {
                    throw AdbException("adb lock test timeout")
                }
                AdbVerifyOutcome.Success(fakeAdbResult())
            },
        )
        val executor = Executors.newSingleThreadExecutor()
        try {
            val adb = executor.submit<Reply> {
                call(started.port, "POST", "/api/adb/verify", started.token, body = "{}")
            }
            assertTrue(entered.await(5, TimeUnit.SECONDS))

            // A second ADB verification is rejected by the *ADB* busy flag ...
            val second = call(started.port, "POST", "/api/adb/verify", started.token, body = "{}")
            assertEquals(409, second.status)
            assertEquals("adb_verify_failed", JSON(second.body).get("code").asString)

            // ... while the EDL read route is independent and still succeeds.
            val edl = call(started.port, "POST", "/api/edl/read", started.token, body = "{}")
            assertEquals(200, edl.status)

            release.countDown()
            assertEquals(200, adb.get(10, TimeUnit.SECONDS).status)
        } finally {
            release.countDown()
            executor.shutdownNow()
        }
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
