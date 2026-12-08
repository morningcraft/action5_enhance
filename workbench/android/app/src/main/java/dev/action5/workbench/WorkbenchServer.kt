package dev.action5.workbench

import java.io.BufferedInputStream
import java.io.BufferedOutputStream
import java.io.ByteArrayOutputStream
import java.io.File
import java.io.IOException
import java.io.InputStream
import java.io.OutputStream
import java.net.InetAddress
import java.net.ServerSocket
import java.net.Socket
import java.nio.charset.StandardCharsets
import java.security.MessageDigest
import java.security.SecureRandom
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.TimeZone
import java.util.concurrent.ExecutorService
import java.util.concurrent.Executors
import java.util.concurrent.RejectedExecutionException
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean

/**
 * The Android workbench backend.
 *
 * A deliberately small HTTP/1.1 server bound to a random loopback port:
 *
 * - serves the same `web/` frontend assets the macOS workbench serves,
 * - injects a fresh random session token into `index.html` on every start,
 * - answers the shared `/api` contract v1 routes that the Android platform can
 *   actually provide (`capabilities`, `state`, `prepare`, `prepare/usb-state`,
 *   `edl/read` (read-only backup), `edl/write` (explicit minimal-unlock write),
 *   `adb/verify` (post-Root ADB acceptance), `diagnostics`, `shutdown`),
 * - returns `404 capability_unavailable` for contract routes this build cannot
 *   serve yet, so the shared page shows a platform note instead of breaking.
 *
 * No external network listener, no Internet access beyond loopback and no Root
 * request.  USB data transfer happens only inside the three explicit native
 * sessions (EDL read, EDL write, ADB Root verification).  Only the Activity
 * lifecycle owns this server.
 *
 * The server takes its assets, USB source and diagnostics directory as plain
 * parameters instead of an Android `Context`, so the full HTTP surface can be
 * exercised by JVM unit tests ([WorkbenchServerTest]).
 */
class WorkbenchServer(
    private val assets: Assets,
    private val usbDevices: UsbSnapshotSource,
    private val diagnosticsDirectory: File,
    /** Optional Android public-Downloads exporter; JVM tests keep the file fallback. */
    private val diagnosticsExport: ((String, String) -> String)? = null,
    private val edlRead: EdlReadRunner? = null,
    private val edlWrite: EdlWriteRunner? = null,
    private val adbVerify: AdbVerifyRunner? = null,
    private val packages: PackageApi? = null,
    private val cloud: CloudApi? = null,
    private val displayWake: (() -> JsonValue)? = null,
    private val onShutdownRequested: () -> Unit,
) {
    /**
     * Read-only access to the packaged shared frontend (`web/index.html`,
     * `web/app.js`, `web/style.css`, optional `web/manifest.json`).
     *
     * The Activity backs this with `AssetManager`; JVM tests back it with an
     * in-memory map.
     */
    fun interface Assets {
        fun read(path: String): ByteArray
    }

    private val sessionToken: String = newSessionToken()
    private val running = AtomicBoolean(false)
    /**
     * Exactly one EDL session (read or explicit write) may own the USB pipe at
     * a time; `/api/edl/read` and `/api/edl/write` share this lock.
     */
    private val edlBusy = AtomicBoolean(false)
    /**
     * ADB Root verification owns its own USB pipe and busy flag; it must never
     * take the EDL lock (CP5A verification runs while no EDL session exists).
     */
    private val adbBusy = AtomicBoolean(false)
    private val clients: ExecutorService = Executors.newFixedThreadPool(CLIENT_THREADS) { runnable ->
        Thread(runnable, "a5-workbench-http").apply { isDaemon = true }
    }

    private var serverSocket: ServerSocket? = null
    private var boundPort: Int = 0

    /** Loopback port chosen at start; the Activity needs it for the WebView URL. */
    val port: Int get() = boundPort

    private var indexHtml: String = ""
    private var appJs: ByteArray = ByteArray(0)
    private var i18nJs: ByteArray = ByteArray(0)
    private var styleCss: ByteArray = ByteArray(0)
    private var webDistSha256: String? = null

    /**
     * Bind `127.0.0.1:<random>` and start serving.  Returns the chosen port.
     * Throws when the packaged frontend assets are missing or incomplete.
     */
    fun start(): Int {
        if (!running.compareAndSet(false, true)) return boundPort
        try {
            loadAssets()
            val socket = ServerSocket(0, ACCEPT_BACKLOG, InetAddress.getByName(LOOPBACK))
            serverSocket = socket
            boundPort = socket.localPort
            Thread({ acceptLoop(socket) }, "a5-workbench-accept").apply {
                isDaemon = true
                start()
            }
            return boundPort
        } catch (error: Exception) {
            running.set(false)
            stop()
            throw error
        }
    }

    /** Close the listener and stop accepting clients.  Safe to call twice. */
    fun stop() {
        running.set(false)
        val socket = serverSocket
        serverSocket = null
        try {
            socket?.close()
        } catch (_: IOException) {
            // Already closed.
        }
        clients.shutdownNow()
        try {
            clients.awaitTermination(STOP_WAIT_MS, TimeUnit.MILLISECONDS)
        } catch (_: InterruptedException) {
            Thread.currentThread().interrupt()
        }
    }

    // ------------------------------------------------------------------ assets

    private fun loadAssets() {
        val html = readAssetText("web/index.html")
        val withSession = html.replace(SESSION_PLACEHOLDER, sessionToken)
        check(withSession.contains(sessionToken)) {
            "共享前端 index.html 缺少 $SESSION_PLACEHOLDER 占位符；无法注入工作台会话。"
        }
        indexHtml = withSession.replace(LABEL_PLACEHOLDER, WorkbenchBuild.LABEL)
        appJs = assets.read("web/app.js")
        i18nJs = assets.read("web/i18n.js")
        styleCss = assets.read("web/style.css")
        webDistSha256 = readAssetTextOrNull("web/manifest.json")?.let { manifest ->
            JsonParser.parse(manifest)
                ?.let { parsed -> parsed as? JsonValue.Obj }
                ?.values?.get("web_dist_sha256")
                ?.let { value -> (value as? JsonValue.Str)?.value }
                ?.takeIf { value -> SHA256_REGEX.matches(value) }
        }
    }

    private fun readAssetText(path: String): String =
        assets.read(path).toString(StandardCharsets.UTF_8)

    private fun readAssetTextOrNull(path: String): String? = try {
        readAssetText(path)
    } catch (_: IOException) {
        null
    }

    // ----------------------------------------------------------------- serving

    private fun acceptLoop(socket: ServerSocket) {
        while (running.get()) {
            val client = try {
                socket.accept()
            } catch (_: IOException) {
                if (!running.get()) break else continue
            }
            try {
                clients.execute { serveClient(client) }
            } catch (_: RejectedExecutionException) {
                closeQuietly(client)
            }
        }
    }

    private fun serveClient(socket: Socket) {
        socket.use { client ->
            try {
                client.soTimeout = SOCKET_TIMEOUT_MS
                val request = readRequest(client.getInputStream())
                val reply = dispatch(request)
                writeReply(client.getOutputStream(), reply)
                if (reply.shutdownAfter) requestShutdown()
            } catch (error: HttpError) {
                runCatching { writeReply(client.getOutputStream(), errorReply(error.status, error.code, error.message ?: "")) }
            } catch (_: IOException) {
                // The page or WebView disappeared mid-request; nothing to report.
            } catch (_: Exception) {
                runCatching {
                    writeReply(client.getOutputStream(), errorReply(500, "operation_failed", "内部错误。"))
                }
            }
        }
    }

    private fun dispatch(request: HttpRequest): HttpReply {
        val authority = "$LOOPBACK:$boundPort"
        if (request.headers["host"] != authority) {
            return errorReply(403, "invalid_loopback", "Invalid loopback request")
        }
        val origin = request.headers["origin"]
        if (!origin.isNullOrEmpty() && origin != "http://$authority") {
            return errorReply(403, "invalid_loopback", "Invalid loopback request")
        }
        if (!request.path.startsWith("/") || request.path.startsWith("//")) {
            return errorReply(400, "invalid_path", "Invalid path")
        }
        if (request.method == "GET") {
            when (request.path) {
                "/", "/index.html" -> return HttpReply(200, HTML_TYPE, indexHtml.toByteArray(StandardCharsets.UTF_8))
                "/app.js" -> return HttpReply(200, JAVASCRIPT_TYPE, appJs)
                "/i18n.js" -> return HttpReply(200, JAVASCRIPT_TYPE, i18nJs)
                "/style.css" -> return HttpReply(200, CSS_TYPE, styleCss)
                "/favicon.ico" -> return HttpReply(204, TEXT_TYPE, ByteArray(0))
            }
        }
        if (!request.path.startsWith("/api/")) {
            return errorReply(404, "route_unavailable", "This Workbench resource is unavailable")
        }
        // Every /api route requires the per-launch session token, like macOS.
        if (!constantTimeEquals(request.headers["x-a5-session"].orEmpty(), sessionToken)) {
            return errorReply(403, "invalid_session", "Invalid Workbench session")
        }
        val route = WorkbenchContract.ROUTES.firstOrNull { it.method == request.method && it.path == request.path }
            ?: return errorReply(404, "route_unavailable", "This Workbench route is unavailable")
        val missing = route.requires.filter { name -> WorkbenchContract.CAPABILITIES[name] != true }
        if (missing.isNotEmpty()) {
            return errorReply(
                status = 404,
                code = "capability_unavailable",
                message = "This platform does not provide: ${missing.joinToString(", ")}",
                missing = missing,
            )
        }
        return when (request.path) {
            "/api/capabilities" -> jsonReply(capabilitiesPayload())
            "/api/state" -> packageReply { statePayload() }
            "/api/prepare" -> jsonReply(preparePayload(usbDevices.refresh()))
            "/api/prepare/usb-state" -> {
                val snapshot = usbDevices.refresh()
                jsonReply(
                    jsonObject(
                        linkedMapOf(
                            "contract_version" to WorkbenchContract.VERSION,
                            "usb_state" to usbStatePayload(
                                snapshot.status,
                                writeTargetSerial(snapshot),
                            ),
                        ),
                    ),
                )
            }
            "/api/edl/read" -> edlReadReply(request)
            "/api/edl/write" -> edlWriteReply(request)
            "/api/adb/verify" -> adbVerifyReply(request)
            "/api/plan" -> planReply(request)
            "/api/apply" -> applyReply(request)
            "/api/cloud/status" -> jsonReply(requireCloud().status())
            "/api/cloud/check" -> jsonReply(requireCloud().check())
            "/api/cloud/import" -> cloudImportReply(request)
            "/api/cloud/clear-cache" -> {
                requireCloud().clearCache()
                jsonReply(jsonObject("ok" to true))
            }
            "/api/import" -> importReply(request)
            "/api/import-bundled" -> importBundledReply(request)
            "/api/engineering" -> engineeringReply(request)
            "/api/recover" -> recoverReply(request)
            "/api/display/wake" -> displayWakeReply()
            "/api/diagnostics" -> diagnosticsReply(request)
            "/api/shutdown" -> HttpReply(
                status = 200,
                contentType = JSON_TYPE,
                body = shutdownPayload().render().toByteArray(StandardCharsets.UTF_8),
                shutdownAfter = true,
            )
            else -> errorReply(404, "route_unavailable", "This Workbench route is unavailable")
        }
    }

    // ----------------------------------------------------------------- payloads

    private fun capabilitiesPayload(): JsonValue {
        val fields = LinkedHashMap<String, Any?>()
        fields["contract_version"] = WorkbenchContract.VERSION
        fields["platform"] = "android"
        fields["app_version"] = WorkbenchBuild.VERSION
        fields["capabilities"] = WorkbenchContract.CAPABILITIES
        webDistSha256?.let { digest -> fields["web_dist_sha256"] = digest }
        return jsonObject(fields)
    }

    private fun statePayload(): JsonValue {
        val service = packages ?: return staticStatePayload()
        return withAdbOperation { service.statePayload() }
    }

    /** Pre-CP5B shape; only used by tests that do not inject a package service. */
    private fun staticStatePayload(): JsonValue = jsonObject(
        linkedMapOf(
            "contract_version" to WorkbenchContract.VERSION,
            "mode" to "android",
            "installed" to emptyMap<String, Any?>(),
            "available" to emptyMap<String, Any?>(),
            "pending" to false,
            "native" to linkedMapOf(
                "supported" to false,
                "available" to emptyMap<String, Any?>(),
                "installed" to emptyMap<String, Any?>(),
            ),
        ),
    )

    /**
     * `/api/prepare` for the shared page.
     *
     * ADB presence is reported only after a real ADB USB interface is seen
     * (`phase = root_adb`, `usb_state.state = adb-ready`); the `adb` object is
     * JSON null otherwise so the shared page keeps its ordinary-USB branch.
     * Root acceptance itself is an explicit `POST /api/adb/verify`, never a
     * side effect of this polled route.  `restore_pending`, `boot_session` and
     * `boot_verification` are intentionally absent so the page does not enter
     * the macOS restore-wait state.  `inventory.mode` is `android`, not `edl`,
     * so preparation actions stay disabled.
     */
    private fun preparePayload(snapshot: UsbSnapshot): JsonValue {
        val adbReady = snapshot.status.state == UsbClassifier.STATE_ADB_READY
        val adbDevice = snapshot.devices.firstOrNull {
            UsbClassifier.classifyDevice(it) == UsbKind.ADB_READY
        }
        val adbSerial = adbDevice?.let(UsbClassifier::serialForAdb) ?: snapshot.status.serial
        val usb = jsonArray(
            snapshot.devices.map { device ->
                jsonObject(
                    linkedMapOf(
                        "vid" to device.vendorId,
                        "pid" to device.productId,
                        "product" to device.productName,
                        "serial" to UsbClassifier.serialFor(device),
                    ),
                )
            },
        )
        return jsonObject(
            linkedMapOf(
                "contract_version" to WorkbenchContract.VERSION,
                "inventory" to linkedMapOf(
                    "mode" to "android",
                    "usb" to usb,
                    "edl" to emptyList<Any?>(),
                ),
                "state" to linkedMapOf(
                    "phase" to snapshot.status.phase,
                    "serial" to snapshot.status.serial,
                ),
                "usb_state" to usbStatePayload(snapshot.status, writeTargetSerial(snapshot)),
                "materials" to linkedMapOf(
                    "ready" to false,
                    "ready_for_default" to false,
                    "ready_for_full" to false,
                ),
                "dependencies" to linkedMapOf(
                    "pyusb" to false,
                    "edlclient" to false,
                    // Android-provided flag: the App itself is the ADB client,
                    // so this flips true only when a Root ADB USB device exists.
                    "adb" to adbReady,
                ),
                "restore" to linkedMapOf("available" to false),
                "routes" to emptyList<Any?>(),
                "route_change_allowed" to false,
                "data_guard" to linkedMapOf(
                    "status" to "unknown",
                    "message" to if (adbReady) {
                        "已连接 Root ADB；可读取/安装扩展包，默认不写 userdata。"
                    } else {
                        "Android 端尚未连接 Root ADB，扩展包状态不可读取。"
                    },
                ),
                // The shared page only needs a truthy `prepare.adb` when the
                // Root ADB transport is actually live; JSON null keeps the
                // ordinary-USB branch (`!!prepare.adb === false`).
                "adb" to if (adbReady) {
                    linkedMapOf(
                        "ready" to true,
                        "state" to UsbClassifier.STATE_ADB_READY,
                        "serial" to adbSerial,
                    )
                } else {
                    null
                },
                "extensions_installed" to null,
            ),
        )
    }

    private fun usbStatePayload(status: UsbStatus, targetSerial: String?): JsonValue = jsonObject(
        linkedMapOf(
            "state" to status.state,
            "message" to status.message,
            "authorization_hint" to status.authorizationHint,
            // For 9008 this is the only value the web page may use as the
            // write confirmation target. The USB device name/iSerial may be a
            // path rather than the eight-hex camera serial.
            "target_serial" to targetSerial,
        ),
    )

    /**
     * Derive the eight-hex target serial with the same parser the write route
     * uses. This keeps the web page from guessing from a product string that
     * Android may hide until permission is granted, or from a device path.
     */
    private fun writeTargetSerial(snapshot: UsbSnapshot): String? {
        val device = snapshot.devices.firstOrNull {
            it.vendorId == EdlConstants.VID && it.productId == EdlConstants.PID
        } ?: return null
        return EdlSerial.fromProductName(device.productName)
            ?: EdlSerial.fromSerialName(device.serialName)
    }

    /**
     * `POST /api/edl/read`: one read-only Sahara + Firehose session.
     *
     * The shared page already renders exactly this shape.  An empty body and
     * `{}` are both accepted; anything else must be a JSON object.  Failures
     * use the contract error shape `{error, code, contract_version}` with
     * `409` for USB state conflicts (not ready / no permission / busy) and
     * `400` for a protocol/session failure.
     */
    private fun edlReadReply(request: HttpRequest): HttpReply {
        val bodyText = request.body.toString(StandardCharsets.UTF_8).trim()
        if (bodyText.isNotEmpty()) {
            val parsed = JsonParser.parse(bodyText)
            if (parsed !is JsonValue.Obj) {
                throw HttpError(400, "operation_failed", "请求体必须是 JSON 对象或空。")
            }
        }
        val runner = edlRead
            ?: return errorReply(
                status = 404,
                code = "capability_unavailable",
                message = "This platform does not provide: edlRead",
                missing = listOf("edlRead"),
            )
        if (!edlBusy.compareAndSet(false, true)) {
            return errorReply(409, "operation_busy", "已有 EDL 会话正在进行，请等待完成。")
        }
        return try {
            val outcome = try {
                runner.run()
            } catch (error: EdlException) {
                EdlReadOutcome.failure(error.code, error.message ?: "EDL 只读读取失败。")
            }
            when (outcome) {
                is EdlReadOutcome.Success -> jsonReply(edlReadPayload(outcome.result))
                is EdlReadOutcome.Failure -> errorReply(outcome.status, outcome.code, outcome.message)
            }
        } finally {
            edlBusy.set(false)
        }
    }

    private fun edlReadPayload(result: EdlReadResult): JsonValue = jsonObject(
        linkedMapOf(
            "ok" to true,
            "session" to result.session,
            "sahara" to linkedMapOf(
                "serial" to result.sahara.serial,
                "version" to result.sahara.version,
            ),
            "configure" to result.configure,
            "directory" to result.directory,
            "gpt" to linkedMapOf(
                "luns" to result.lunCount,
                "partitions" to result.gptPartitions.mapValues { (_, partition) ->
                    linkedMapOf(
                        "lun" to partition.lun,
                        "first" to partition.first,
                        "sectors" to partition.sectors,
                    )
                },
            ),
            "partitions" to result.partitions.map { backup ->
                linkedMapOf(
                    "name" to backup.name,
                    "lun" to backup.lun,
                    "first" to backup.first,
                    "sectors" to backup.sectors,
                    "bytes" to backup.bytes,
                    "sha256" to backup.sha256,
                )
            },
            "reset" to result.reset,
        ),
    )

    /**
     * `POST /api/edl/write`: the only route that may program the camera.
     *
     * Request body (both fields are mandatory and checked here, before any USB
     * transfer): `{"confirm":"WRITE","serial":"0799FF23"}`.  The serial must be
     * exactly the SN in the camera's USB product string, the USB state must be
     * `edl-9008` and the device must be authorized.  The route shares one EDL
     * lock with `/api/edl/read`, so two sessions can never own the USB pipe.
     *
     * Failures use the contract error shape `{error, code, contract_version}`:
     * `400` for confirmation/serial/material/protocol failures and `409` for
     * USB state conflicts / a session already running.
     */
    private fun edlWriteReply(request: HttpRequest): HttpReply {
        val parsed = JsonParser.parse(request.body.toString(StandardCharsets.UTF_8).trim())
        if (parsed !is JsonValue.Obj) {
            throw HttpError(400, "operation_failed", "写入请求体必须是 JSON 对象。")
        }
        val confirm = (parsed.values["confirm"] as? JsonValue.Str)?.value
        if (confirm != WRITE_CONFIRMATION) {
            return errorReply(
                400,
                EdlException.CODE_CONFIRM_MISMATCH,
                "写入确认无效：请求体必须包含 \"confirm\":\"WRITE\"。",
            )
        }
        val serial = (parsed.values["serial"] as? JsonValue.Str)?.value
            ?.trim()
            ?.uppercase(Locale.US)
        if (serial.isNullOrEmpty() || !SERIAL_PATTERN.matches(serial)) {
            return errorReply(
                400,
                EdlException.CODE_SERIAL_MISMATCH,
                "写入目标序列号无效：请求体必须包含 8 位十六进制 serial。",
            )
        }
        val runner = edlWrite
            ?: return errorReply(
                status = 404,
                code = "capability_unavailable",
                message = "This platform does not provide: edlWrite",
                missing = listOf("edlWrite"),
            )
        // One EDL session owns the USB pipe.  Check the shared lock *before*
        // reading USB state so a concurrent read/write always reports busy,
        // even while the device is between re-enumerations.
        if (!edlBusy.compareAndSet(false, true)) {
            return errorReply(409, "operation_busy", "已有 EDL 会话正在进行，请等待完成。")
        }
        return try {
            val snapshot = usbDevices.refresh()
            if (snapshot.status.state != UsbClassifier.STATE_EDL_9008) {
                val message = snapshot.status.message.ifEmpty {
                    "未检测到 9008/EDL 设备；请先让相机进入 9008 深刷模式。"
                }
                return errorReply(409, EdlException.CODE_NOT_READY, message)
            }
            val edlDevice = snapshot.devices.firstOrNull {
                it.vendorId == EdlConstants.VID && it.productId == EdlConstants.PID
            }
            if (edlDevice == null) {
                return errorReply(
                    409,
                    EdlException.CODE_NOT_READY,
                    "未检测到 9008/EDL 设备；请先让相机进入 9008 深刷模式。",
                )
            }
            if (!edlDevice.hasPermission) {
                return errorReply(
                    409,
                    EdlException.CODE_USB_PERMISSION,
                    "尚未授予 USB 访问权限；请在系统弹窗允许访问 9008 设备后重新点击写入。",
                )
            }
            val usbSerial = EdlSerial.fromProductName(edlDevice.productName)
                ?: EdlSerial.fromSerialName(edlDevice.serialName)
            if (usbSerial == null) {
                return errorReply(
                    400,
                    EdlException.CODE_SERIAL_MISMATCH,
                    "无法从 USB 描述符确认相机序列号；请重新插拔 9008 相机后再试。",
                )
            }
            if (usbSerial != serial) {
                return errorReply(
                    400,
                    EdlException.CODE_SERIAL_MISMATCH,
                    "请求序列号 $serial 与 USB 相机序列号 $usbSerial 不一致；已拒绝写入。",
                )
            }
            val outcome = try {
                runner.run(EdlWriteRequest(serial = serial))
            } catch (error: EdlException) {
                EdlWriteOutcome.failure(error.code, error.message ?: "EDL 写入失败。")
            }
            when (outcome) {
                is EdlWriteOutcome.Success -> jsonReply(edlWritePayload(outcome.result))
                is EdlWriteOutcome.Failure -> errorReply(outcome.status, outcome.code, outcome.message)
            }
        } finally {
            edlBusy.set(false)
        }
    }

    private fun edlWritePayload(result: EdlWriteResult): JsonValue = jsonObject(
        linkedMapOf(
            "ok" to true,
            "session" to result.session,
            "directory" to result.directory,
            "target" to linkedMapOf("serial" to result.targetSerial),
            "sahara" to linkedMapOf(
                "serial" to result.sahara.serial,
                "version" to result.sahara.version,
            ),
            "configure" to result.configure,
            "backup" to result.backup.mapValues { (_, backup) ->
                linkedMapOf<String, Any?>(
                    "lun" to backup.lun,
                    "first" to backup.first,
                    "sectors" to backup.sectors,
                    "bytes" to backup.bytes,
                    "sha256" to backup.sha256,
                )
            },
            "devinfo" to linkedMapOf<String, Any?>(
                "before_sha256" to result.devinfo.beforeSha256,
                "after_sha256" to result.devinfo.afterSha256,
                "flags_before" to result.devinfo.flagsBefore,
                "flags_after" to result.devinfo.flagsAfter,
                "generated" to result.devinfo.generated,
                "status" to result.devinfo.status,
            ),
            "abl" to linkedMapOf<String, Any?>(
                // CP4-after-self-derivation: the candidate was derived on this
                // device from its own stock ABL backup, not loaded from an APK
                // asset.  The web page ignores these extra fields.
                "derived" to result.abl.derived,
                "source_slot" to result.abl.sourceSlot,
                "source_sha256" to result.abl.sourceSha256,
                "payload_sha256" to result.abl.payloadSha256,
                "derived_sha256" to result.abl.derivedSha256,
                "candidate_sha256" to result.abl.candidateSha256,
                "slots_written" to result.abl.slotsWritten,
                "slots_unchanged" to result.abl.slotsUnchanged,
            ),
            "writes" to result.writes.mapValues { (_, write) ->
                linkedMapOf<String, Any?>(
                    "bytes" to write.bytes,
                    "sha256" to write.sha256,
                    "verified" to write.verified,
                )
            },
            "rollback" to result.rollback?.let { rollback ->
                linkedMapOf<String, Any?>(
                    "attempted" to rollback.attempted,
                    "restored" to rollback.restored,
                    "errors" to rollback.errors,
                )
            },
            "reset" to result.reset,
            "complete" to result.complete,
        ),
    )

    /**
     * `POST /api/adb/verify`: post-Root acceptance over the native ADB client.
     *
     * The request body is optional `{}`; no command, path or package name is
     * accepted from HTTP - the protocol layer can only run the fixed read-only
     * commands in [AdbRootVerification].  Failures use the shared error shape
     * with `code = "adb_verify_failed"`: `409` when no Root ADB device exists /
     * USB access was not granted / a verification is already running, and
     * `400` for protocol, authorization or acceptance failures.
     *
     * ADB verification deliberately uses a **separate** busy flag from the EDL
     * read/write sessions; it never acquires [edlBusy].
     */
    private fun adbVerifyReply(request: HttpRequest): HttpReply {
        val bodyText = request.body.toString(StandardCharsets.UTF_8).trim()
        if (bodyText.isNotEmpty()) {
            val parsed = JsonParser.parse(bodyText)
            if (parsed !is JsonValue.Obj) {
                throw HttpError(400, "operation_failed", "ADB 验证请求体必须是 JSON 对象或空。")
            }
        }
        val runner = adbVerify
            ?: return errorReply(
                status = 404,
                code = "capability_unavailable",
                message = "This platform does not provide: adb",
                missing = listOf("adb"),
            )
        if (!adbBusy.compareAndSet(false, true)) {
            return errorReply(409, ADB_VERIFY_FAILED, "已有 ADB Root 验证正在进行，请等待完成。")
        }
        return try {
            val outcome = try {
                runner.run()
            } catch (error: AdbException) {
                AdbVerifyOutcome.Failure(error.status, error.message ?: "ADB Root 验证失败。")
            }
            when (outcome) {
                is AdbVerifyOutcome.Success -> jsonReply(adbVerifyPayload(outcome.result))
                is AdbVerifyOutcome.Failure -> errorReply(
                    outcome.status,
                    ADB_VERIFY_FAILED,
                    outcome.message,
                )
            }
        } finally {
            adbBusy.set(false)
        }
    }

    private fun adbVerifyPayload(result: AdbVerifyResult): JsonValue = jsonObject(
        linkedMapOf(
            "ok" to result.ok,
            "contract_version" to WorkbenchContract.VERSION,
            "serial" to result.serial,
            "root" to result.root,
            "id" to result.idOutput,
            "cmdline_ok" to result.cmdlineOk,
            "cmdline" to result.cmdline,
            "services" to result.services,
            "boot_id" to result.bootId,
            "timings" to result.timings,
            "authorized" to result.authorized,
        ),
    )

    // ------------------------------------------------------- package lifecycle

    private fun requireCloud(): CloudApi = cloud
        ?: throw HttpError(
            503,
            "capability_unavailable",
            "在线能力包服务未初始化（APK 内缺少能力包目录或公钥）。",
        )

    private fun cloudImportReply(request: HttpRequest): HttpReply {
        val id = stringField(jsonBody(request), "id")
        return try {
            jsonReply(requireCloud().importPackage(id))
        } catch (error: HttpError) {
            throw error
        } catch (error: Exception) {
            // Turn network/import failures into a readable API error instead of
            // the generic "内部错误" response.
            throw HttpError(400, "cloud_import_failed", error.message ?: "在线能力包导入失败。")
        }
    }

    private fun requirePackages(): PackageApi = packages
        ?: throw HttpError(
            404,
            "capability_unavailable",
            "扩展包服务未初始化（APK 内 assets/a5-host 或 a5-packages 缺失）。",
        )

    /**
     * One exclusive ADB pipe for verification and the whole package lifecycle.
     * A concurrent `/api/state`, plan or apply gets a clean 409 instead of
     * interleaving two sessions on the same USB endpoint.
     */
    private fun withAdbOperation(block: () -> JsonValue): JsonValue {
        if (!adbBusy.compareAndSet(false, true)) {
            throw HttpError(409, "operation_busy", "已有 ADB 操作正在进行，请等待完成。")
        }
        return try {
            block()
        } finally {
            adbBusy.set(false)
        }
    }

    private fun packageReply(block: () -> JsonValue): HttpReply = try {
        jsonReply(block())
    } catch (error: HttpError) {
        throw error
    } catch (error: PackageException) {
        errorReply(error.status, error.code, error.message ?: "扩展包操作失败。")
    } catch (error: AdbException) {
        errorReply(error.status, "adb_failed", error.message ?: "ADB 操作失败。")
    } catch (error: Exception) {
        errorReply(400, "operation_failed", error.message ?: "扩展包操作失败。")
    }

    private fun jsonBody(request: HttpRequest): JsonValue.Obj {
        val text = request.body.toString(StandardCharsets.UTF_8).trim()
        if (text.isEmpty()) throw HttpError(400, "operation_failed", "请求体必须是 JSON 对象。")
        return JsonParser.parse(text) as? JsonValue.Obj
            ?: throw HttpError(400, "operation_failed", "请求体必须是 JSON 对象。")
    }

    private fun stringField(body: JsonValue.Obj, name: String): String =
        (body.values[name] as? JsonValue.Str)?.value
            ?: throw HttpError(400, "operation_failed", "请求体缺少字符串字段 $name。")

    private fun packageList(body: JsonValue.Obj): List<String> {
        val value = body.values["packages"] as? JsonValue.Arr
            ?: throw HttpError(400, "operation_failed", "请求体缺少 packages 数组。")
        return value.values.map { element ->
            (element as? JsonValue.Str)?.value
                ?: throw HttpError(400, "operation_failed", "packages 必须是字符串数组。")
        }
    }

    private fun planReply(request: HttpRequest): HttpReply {
        val body = jsonBody(request)
        val action = stringField(body, "action")
        val selected = packageList(body)
        val service = requirePackages()
        return packageReply { withAdbOperation { service.plan(action, selected).toJson() } }
    }

    private fun applyReply(request: HttpRequest): HttpReply {
        val body = jsonBody(request)
        val action = stringField(body, "action")
        val selected = packageList(body)
        val token = stringField(body, "token")
        val service = requirePackages()
        return packageReply {
            withAdbOperation { service.apply(action, selected, token) }
        }
    }

    private fun engineeringReply(request: HttpRequest): HttpReply {
        val body = jsonBody(request)
        val enabled = (body.values["enabled"] as? JsonValue.Bool)?.value
            ?: throw HttpError(400, "operation_failed", "请求体必须包含布尔字段 enabled。")
        val service = requirePackages()
        return packageReply { withAdbOperation { service.engineering(enabled) } }
    }

    private fun recoverReply(request: HttpRequest): HttpReply {
        val text = request.body.toString(StandardCharsets.UTF_8).trim()
        if (text.isNotEmpty()) {
            JsonParser.parse(text) as? JsonValue.Obj
                ?: throw HttpError(400, "operation_failed", "恢复请求体必须是 JSON 对象或空。")
        }
        val service = requirePackages()
        return packageReply { withAdbOperation { service.recover() } }
    }

    /**
     * `POST /api/import`: raw octet-stream capability archive plus the
     * `x-a5-signature` 64-byte base64 Ed25519 signature, exactly like the shared
     * page sends it.  Signature verification never reads query/body JSON.
     */
    private fun importReply(request: HttpRequest): HttpReply {
        val contentType = request.headers["content-type"]
            ?.substringBefore(';')
            ?.trim()
            ?.lowercase(Locale.US)
            .orEmpty()
        if (contentType != "application/octet-stream") {
            throw HttpError(400, "operation_failed", "Choose a local capability archive")
        }
        val signature = request.headers["x-a5-signature"]
            ?: throw HttpError(400, "operation_failed", "需要选择与能力包配套的 Ed25519 签名文件。")
        val service = requirePackages()
        return packageReply { service.importArchive(request.body, signature) }
    }

    private fun importBundledReply(request: HttpRequest): HttpReply {
        val body = jsonBody(request)
        val id = stringField(body, "id")
        val service = requirePackages()
        return packageReply { service.importBundled(id) }
    }

    /** `POST /api/display/wake`: fixed-command software wake before a plan/apply. */
    private fun displayWakeReply(): HttpReply {
        val runner = displayWake
            ?: throw HttpError(
                404,
                "capability_unavailable",
                "此构建未提供显示唤醒（APK 资产/代码缺失）。",
            )
        return packageReply { withAdbOperation { runner.invoke() } }
    }

    private fun diagnosticsReply(request: HttpRequest): HttpReply {
        val contentType = request.headers["content-type"]
            ?.substringBefore(';')
            ?.trim()
            ?.lowercase(Locale.US)
            .orEmpty()
        if (contentType != "application/json") {
            throw HttpError(400, "operation_failed", "Expected JSON request")
        }
        val text = request.body.toString(StandardCharsets.UTF_8)
        val parsed = JsonParser.parse(text)
        if (parsed !is JsonValue.Obj) {
            throw HttpError(400, "operation_failed", "诊断内容不是有效的 JSON 对象。")
        }
        val name = "action5-workbench-diagnostics-${diagnosticsStamp()}.json"
        val path = try {
            diagnosticsExport?.invoke(name, parsed.render())
                ?: run {
                    val directory = diagnosticsDirectory
                    if (!directory.isDirectory && !directory.mkdirs()) {
                        throw HttpError(500, "operation_failed", "无法创建诊断目录。")
                    }
                    File(directory, name).also { it.writeText(parsed.render(), StandardCharsets.UTF_8) }
                        .absolutePath
                }
        } catch (_: Exception) {
            throw HttpError(500, "operation_failed", "诊断文件写入失败。")
        }
        return jsonReply(
            jsonObject(
                linkedMapOf(
                    "ok" to true,
                    "name" to name,
                    "path" to path,
                    "contract_version" to WorkbenchContract.VERSION,
                ),
            ),
        )
    }

    private fun shutdownPayload(): JsonValue = jsonObject(
        linkedMapOf(
            "ok" to true,
            "message" to "工作台已退出。",
            "contract_version" to WorkbenchContract.VERSION,
        ),
    )

    private fun diagnosticsStamp(): String = SimpleDateFormat("yyyy-MM-dd'T'HH-mm-ss-SSS'Z'", Locale.US).apply {
        timeZone = TimeZone.getTimeZone("UTC")
    }.format(Date())

    // ----------------------------------------------------------------- shutdown

    private fun requestShutdown() {
        Thread({
            try {
                Thread.sleep(SHUTDOWN_DELAY_MS)
            } catch (_: InterruptedException) {
                Thread.currentThread().interrupt()
            }
            stop()
            onShutdownRequested()
        }, "a5-workbench-shutdown").apply {
            isDaemon = true
            start()
        }
    }

    // -------------------------------------------------------------- HTTP plumbing

    private fun readRequest(input: InputStream): HttpRequest {
        val stream = BufferedInputStream(input)
        val requestLine = readLine(stream) ?: throw HttpError(400, "operation_failed", "空请求。")
        val parts = requestLine.split(' ')
        if (parts.size < 3) throw HttpError(400, "operation_failed", "无效的 HTTP 请求行。")
        val method = parts[0].uppercase(Locale.US)
        val target = parts[1]
        val headers = LinkedHashMap<String, String>()
        var headerCount = 0
        while (true) {
            val line = readLine(stream) ?: throw HttpError(400, "operation_failed", "请求头不完整。")
            if (line.isEmpty()) break
            headerCount += 1
            if (headerCount > MAX_HEADERS) throw HttpError(400, "operation_failed", "请求头过多。")
            val colon = line.indexOf(':')
            if (colon <= 0) throw HttpError(400, "operation_failed", "无效的请求头。")
            val name = line.substring(0, colon).trim().lowercase(Locale.US)
            val value = line.substring(colon + 1).trim()
            headers[name] = if (headers.containsKey(name)) headers.getValue(name) + ", " + value else value
        }
        // Capability imports are the one raw-upload route: the macOS Workbench
        // accepts up to 16 MiB; everything else stays at the 1 MiB JSON cap.
        val importRoute = target.startsWith("/api/import")
        val maxBody = if (importRoute) MAX_IMPORT_BODY_BYTES else MAX_BODY_BYTES
        val contentLength = headers["content-length"]?.let { raw ->
            raw.toLongOrNull()?.takeIf { it >= 0 }
                ?: throw HttpError(400, "operation_failed", "无效的 Content-Length。")
        } ?: 0L
        if (contentLength > maxBody) {
            val limit = if (importRoute) "16 MB" else "1 MB"
            throw HttpError(400, "operation_failed", "请求体超过 $limit 上限。")
        }
        val body = if (contentLength > 0) readExactly(stream, contentLength.toInt()) else ByteArray(0)
        val path = target.substringBefore('?').substringBefore('#')
        return HttpRequest(method, path, headers, body)
    }

    private fun readLine(input: InputStream): String? {
        val out = ByteArrayOutputStream()
        var byte = input.read()
        if (byte == -1) return null
        while (byte != -1 && byte != '\n'.code) {
            out.write(byte)
            if (out.size() > MAX_LINE_BYTES) throw HttpError(400, "operation_failed", "请求头过长。")
            byte = input.read()
        }
        val bytes = out.toByteArray()
        val length = if (bytes.isNotEmpty() && bytes[bytes.size - 1] == '\r'.code.toByte()) bytes.size - 1 else bytes.size
        return String(bytes, 0, length, StandardCharsets.UTF_8)
    }

    private fun readExactly(input: InputStream, length: Int): ByteArray {
        val buffer = ByteArray(length)
        var offset = 0
        while (offset < length) {
            val read = input.read(buffer, offset, length - offset)
            if (read < 0) throw HttpError(400, "operation_failed", "请求体不完整。")
            offset += read
        }
        return buffer
    }

    private fun writeReply(output: OutputStream, reply: HttpReply) {
        val header = buildString {
            append("HTTP/1.1 ").append(reply.status).append(' ').append(reasonPhrase(reply.status)).append("\r\n")
            append("Content-Type: ").append(reply.contentType).append("\r\n")
            append("Content-Length: ").append(reply.body.size).append("\r\n")
            append("Cache-Control: no-store\r\n")
            append("X-Content-Type-Options: nosniff\r\n")
            append("Referrer-Policy: no-referrer\r\n")
            append("Content-Security-Policy: default-src 'self'; base-uri 'none'; frame-ancestors 'none'\r\n")
            append("Connection: close\r\n")
            append("\r\n")
        }
        val stream = BufferedOutputStream(output)
        stream.write(header.toByteArray(StandardCharsets.ISO_8859_1))
        stream.write(reply.body)
        stream.flush()
    }

    private fun reasonPhrase(status: Int): String = when (status) {
        200 -> "OK"
        204 -> "No Content"
        400 -> "Bad Request"
        403 -> "Forbidden"
        404 -> "Not Found"
        409 -> "Conflict"
        500 -> "Internal Server Error"
        else -> "Workbench"
    }

    private fun jsonReply(payload: JsonValue, status: Int = 200): HttpReply =
        HttpReply(status, JSON_TYPE, payload.render().toByteArray(StandardCharsets.UTF_8))

    private fun errorReply(
        status: Int,
        code: String,
        message: String,
        missing: List<String> = emptyList(),
    ): HttpReply {
        val fields = LinkedHashMap<String, Any?>()
        fields["error"] = message
        fields["code"] = code
        fields["contract_version"] = WorkbenchContract.VERSION
        if (missing.isNotEmpty()) fields["missing_capabilities"] = missing
        return jsonReply(jsonObject(fields), status)
    }

    private fun constantTimeEquals(provided: String, expected: String): Boolean = MessageDigest.isEqual(
        provided.toByteArray(StandardCharsets.UTF_8),
        expected.toByteArray(StandardCharsets.UTF_8),
    )

    private fun closeQuietly(socket: Socket) {
        try {
            socket.close()
        } catch (_: IOException) {
            // Already closed.
        }
    }

    private fun newSessionToken(): String {
        val bytes = ByteArray(SESSION_BYTES)
        SecureRandom().nextBytes(bytes)
        return bytes.joinToString("") { byte -> "%02x".format(byte.toInt() and 0xFF) }
    }

    private class HttpRequest(
        val method: String,
        val path: String,
        val headers: Map<String, String>,
        val body: ByteArray,
    )

    private class HttpReply(
        val status: Int,
        val contentType: String,
        val body: ByteArray,
        val shutdownAfter: Boolean = false,
    )

    private class HttpError(
        val status: Int,
        val code: String,
        message: String,
    ) : Exception(message)

    private companion object {
        const val LOOPBACK = "127.0.0.1"
        const val ACCEPT_BACKLOG = 16
        const val CLIENT_THREADS = 4
        const val SOCKET_TIMEOUT_MS = 10_000
        const val STOP_WAIT_MS = 500L
        const val SHUTDOWN_DELAY_MS = 200L
        const val MAX_BODY_BYTES = 1024L * 1024L
        const val MAX_IMPORT_BODY_BYTES = 17L * 1024L * 1024L
        const val MAX_LINE_BYTES = 8 * 1024
        const val MAX_HEADERS = 64
        const val SESSION_BYTES = 24

        const val HTML_TYPE = "text/html; charset=utf-8"
        const val JAVASCRIPT_TYPE = "text/javascript; charset=utf-8"
        const val CSS_TYPE = "text/css; charset=utf-8"
        const val JSON_TYPE = "application/json; charset=utf-8"
        const val TEXT_TYPE = "text/plain; charset=utf-8"

        const val WRITE_CONFIRMATION = "WRITE"
        const val ADB_VERIFY_FAILED = "adb_verify_failed"
        val SERIAL_PATTERN = Regex("^[0-9A-F]{8}$")

        const val SESSION_PLACEHOLDER = "WORKBENCH_SESSION"
        const val LABEL_PLACEHOLDER = "WORKBENCH_BUILD_LABEL"

        val SHA256_REGEX = Regex("^[a-f0-9]{64}$")
    }
}
