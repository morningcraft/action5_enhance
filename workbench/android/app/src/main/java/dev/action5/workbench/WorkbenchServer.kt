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
 *   `edl/read` (read-only backup), `diagnostics`, `shutdown`),
 * - returns `404 capability_unavailable` for contract routes this build cannot
 *   serve yet, so the shared page shows a platform note instead of breaking.
 *
 * No external network listener, no Internet access beyond loopback, no Root and
 * no USB data transfer.  Only the Activity lifecycle owns this server.
 *
 * The server takes its assets, USB source and diagnostics directory as plain
 * parameters instead of an Android `Context`, so the full HTTP surface can be
 * exercised by JVM unit tests ([WorkbenchServerTest]).
 */
class WorkbenchServer(
    private val assets: Assets,
    private val usbDevices: UsbSnapshotSource,
    private val diagnosticsDirectory: File,
    private val edlRead: EdlReadRunner? = null,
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
    /** Only one read-only EDL session may own the USB pipe at a time. */
    private val edlReadBusy = AtomicBoolean(false)
    private val clients: ExecutorService = Executors.newFixedThreadPool(CLIENT_THREADS) { runnable ->
        Thread(runnable, "a5-workbench-http").apply { isDaemon = true }
    }

    private var serverSocket: ServerSocket? = null
    private var boundPort: Int = 0

    /** Loopback port chosen at start; the Activity needs it for the WebView URL. */
    val port: Int get() = boundPort

    private var indexHtml: String = ""
    private var appJs: ByteArray = ByteArray(0)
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
            "/api/state" -> jsonReply(statePayload())
            "/api/prepare" -> jsonReply(preparePayload(usbDevices.refresh()))
            "/api/prepare/usb-state" -> jsonReply(
                jsonObject(
                    linkedMapOf(
                        "contract_version" to WorkbenchContract.VERSION,
                        "usb_state" to usbStatePayload(usbDevices.refresh().status),
                    ),
                ),
            )
            "/api/edl/read" -> edlReadReply(request)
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

    private fun statePayload(): JsonValue = jsonObject(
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
     * Nothing here claims EDL/ADB/restore progress: this build only reports USB
     * presence.  `restore_pending`, `boot_session` and `boot_verification` are
     * intentionally absent so the page does not enter the macOS restore-wait
     * state.  `inventory.mode` is `android`, not `edl`, so preparation actions
     * stay disabled.
     */
    private fun preparePayload(snapshot: UsbSnapshot): JsonValue {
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
                "usb_state" to usbStatePayload(snapshot.status),
                "materials" to linkedMapOf(
                    "ready" to false,
                    "ready_for_default" to false,
                    "ready_for_full" to false,
                ),
                "dependencies" to linkedMapOf(
                    "pyusb" to false,
                    "edlclient" to false,
                    "adb" to false,
                ),
                "restore" to linkedMapOf("available" to false),
                "routes" to emptyList<Any?>(),
                "route_change_allowed" to false,
                "data_guard" to linkedMapOf(
                    "status" to "unknown",
                    "message" to "Android 端尚未实现 ADB，扩展包状态不可读取",
                ),
                "extensions_installed" to null,
            ),
        )
    }

    private fun usbStatePayload(status: UsbStatus): JsonValue = jsonObject(
        linkedMapOf(
            "state" to status.state,
            "message" to status.message,
            "authorization_hint" to status.authorizationHint,
        ),
    )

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
        if (!edlReadBusy.compareAndSet(false, true)) {
            return errorReply(409, "operation_busy", "已有只读 EDL 读取正在进行，请等待完成。")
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
            edlReadBusy.set(false)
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
        val directory = diagnosticsDirectory
        if (!directory.isDirectory && !directory.mkdirs()) {
            throw HttpError(500, "operation_failed", "无法创建诊断目录。")
        }
        val name = "action5-workbench-diagnostics-${diagnosticsStamp()}.json"
        val file = File(directory, name)
        try {
            file.writeText(parsed.render(), StandardCharsets.UTF_8)
        } catch (_: Exception) {
            throw HttpError(500, "operation_failed", "诊断文件写入失败。")
        }
        return jsonReply(
            jsonObject(
                linkedMapOf(
                    "ok" to true,
                    "name" to name,
                    "path" to file.absolutePath,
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
        val contentLength = headers["content-length"]?.let { raw ->
            raw.toLongOrNull()?.takeIf { it >= 0 }
                ?: throw HttpError(400, "operation_failed", "无效的 Content-Length。")
        } ?: 0L
        if (contentLength > MAX_BODY_BYTES) {
            throw HttpError(400, "operation_failed", "请求体超过 1 MB 上限。")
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
        const val MAX_LINE_BYTES = 8 * 1024
        const val MAX_HEADERS = 64
        const val SESSION_BYTES = 24

        const val HTML_TYPE = "text/html; charset=utf-8"
        const val JAVASCRIPT_TYPE = "text/javascript; charset=utf-8"
        const val CSS_TYPE = "text/css; charset=utf-8"
        const val JSON_TYPE = "application/json; charset=utf-8"
        const val TEXT_TYPE = "text/plain; charset=utf-8"

        const val SESSION_PLACEHOLDER = "WORKBENCH_SESSION"
        const val LABEL_PLACEHOLDER = "WORKBENCH_BUILD_LABEL"

        val SHA256_REGEX = Regex("^[a-f0-9]{64}$")
    }
}
