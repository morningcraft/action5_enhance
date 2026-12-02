package dev.action5.workbench

import android.content.Context
import android.hardware.usb.UsbConstants
import android.hardware.usb.UsbDevice
import android.hardware.usb.UsbDeviceConnection
import android.hardware.usb.UsbEndpoint
import android.hardware.usb.UsbInterface
import android.hardware.usb.UsbManager
import android.util.Log
import java.io.File
import java.util.Locale

/**
 * Android USB Host implementation of the CP4 write session.
 *
 * Everything that needs Android APIs lives here, mirroring the
 * hardware-verified CP3 [AndroidEdlReadRunner]:
 *
 *  * find the single 9008 device / ask for USB permission;
 *  * verify the request serial against the USB descriptor serial (`SN:...`);
 *  * load the packaged Firehose loader from APK assets (the candidate ABL is
 *    derived at write time by [AblPatcher] from the device's own stock slot);
 *  * open the first interface with bulk IN + OUT endpoints and claim it;
 *  * after the Sahara loader handoff, reuse the connection or poll
 *    `UsbManager` for up to 15 s for the new 9008 device;
 *  * run [EdlWriteSession] and map its outcome to the contract error shape.
 *
 * The class never builds a Firehose command itself and cannot bypass
 * [FirehoseWriteGuard]; the protocol/guard/rollback logic is pure Kotlin in
 * `EdlWriteProtocol.kt` / `EdlWriteSession.kt` and is unit-tested on the JVM.
 *
 * Safety boundary: this runner only exists on the Android platform and is only
 * wired to `POST /api/edl/write`.  The CP3 read route keeps
 * [AndroidEdlReadRunner] and its permanent [ReadOnlyFirehoseGuard].
 */
class AndroidEdlWriteRunner(
    private val context: Context,
    private val usbMonitor: UsbMonitor,
    private val loaderProvider: () -> ByteArray?,
) : EdlWriteRunner {

    override fun run(request: EdlWriteRequest): EdlWriteOutcome = try {
        executeInternal(request)
    } catch (error: EdlException) {
        Log.w(TAG, "EDL 写入被拒绝: ${error.code}: ${error.message}")
        EdlWriteOutcome.failure(error.code, error.message ?: "EDL 写入失败。")
    } catch (error: Exception) {
        Log.e(TAG, "EDL 写入异常终止", error)
        EdlWriteOutcome.failure(
            EdlException.CODE_WRITE_FAILED,
            "EDL 写入失败: ${error.message ?: error.javaClass.simpleName}",
        )
    }

    private fun executeInternal(request: EdlWriteRequest): EdlWriteOutcome {
        val serial = request.serial.trim().uppercase(Locale.US)
        if (!SERIAL_REGEX.matches(serial)) {
            return EdlWriteOutcome.failure(
                EdlException.CODE_SERIAL_MISMATCH,
                "写入目标序列号格式无效；请求体应包含 8 位十六进制 serial。",
            )
        }
        val manager = context.getSystemService(Context.USB_SERVICE) as? UsbManager
            ?: return EdlWriteOutcome.failure(
                EdlException.CODE_NOT_READY,
                "USB Host 不可用；无法枚举 USB 设备。",
            )
        val devices = manager.deviceList.values.toList()
        val edlDevices = devices.filter { candidate -> isEdlDevice(candidate) }
        if (edlDevices.isEmpty()) {
            val stuck900e = devices.any {
                it.vendorId == EdlConstants.VID && it.productId == PRODUCT_QDL_900E
            }
            val message = if (stuck900e) {
                "相机停在 900e 中间态；请重新进入 9008 深刷模式后再试。"
            } else {
                "未检测到 9008/EDL 设备；请先让相机进入 9008 深刷模式，并在系统弹窗允许 USB 访问。"
            }
            return EdlWriteOutcome.failure(EdlException.CODE_NOT_READY, message)
        }
        if (edlDevices.size > 1) {
            return EdlWriteOutcome.failure(
                EdlException.CODE_NOT_READY,
                "检测到 ${edlDevices.size} 台 9008 设备；只允许连接一台相机。",
            )
        }
        val device = edlDevices.single()
        if (!manager.hasPermission(device)) {
            usbMonitor.requestAccess(device)
            Log.i(TAG, "EDL 写入: 9008 设备尚未授权，已请求 USB 访问权限")
            return EdlWriteOutcome.failure(
                EdlException.CODE_USB_PERMISSION,
                "尚未授予 USB 访问权限；请在系统弹窗允许访问 9008 设备后重新点击写入。",
            )
        }
        val usbSerial = productNameOrNull(device)?.let(EdlSerial::fromProductName)
            ?: EdlSerial.fromSerialName(serialNameOrNull(device))
        if (usbSerial == null) {
            return EdlWriteOutcome.failure(
                EdlException.CODE_SERIAL_MISMATCH,
                "无法从 USB 描述符读取相机序列号；请重新插拔 9008 相机后再试。",
            )
        }
        if (usbSerial != serial) {
            return EdlWriteOutcome.failure(
                EdlException.CODE_SERIAL_MISMATCH,
                "请求序列号 $serial 与 USB 相机序列号 $usbSerial 不一致；已拒绝写入。",
            )
        }
        val loader = loaderProvider()
            ?: return EdlWriteOutcome.failure(
                EdlException.CODE_MATERIAL_MISSING,
                "应用内没有 Firehose loader；写入需要在构建时把 " +
                    "RedMagicCommon_8Gen2_devprg 打包进 assets/edl/。",
            )
        Log.i(
            TAG,
            "EDL 写入: 设备已授权 product=${productNameOrNull(device)} serial=$usbSerial " +
                "loaderBytes=${loader.size} candidate=derived-from-device",
        )
        val opened = openTransport(manager, device)
            ?: return EdlWriteOutcome.failure(
                EdlException.CODE_WRITE_FAILED,
                "无法打开 9008 USB 设备接口（可能被其它应用占用或权限已失效）。",
            )
        val writeRoot = File(
            context.getExternalFilesDir(null) ?: context.filesDir,
            WRITE_DIRECTORY,
        )
        val reconnector = FirehoseReconnector(manager, device, opened)
        StockBackupFallback.load(context, usbSerial)
        val session = EdlWriteSession(
            loader = loader,
            transport = opened.transport,
            firehoseTransport = { reconnector.connect() },
            writeRoot = writeRoot,
            expectedSerial = usbSerial,
            logger = { line -> Log.i(TAG, line) },
        )
        Log.i(TAG, "EDL 写入: 开始写入会话，回执根目录=${writeRoot.absolutePath}")
        val result = try {
            session.execute()
        } catch (error: Exception) {
            val exported = session.currentDirectory?.let { directory ->
                PublicDownloads.exportDirectory(context, directory, "backups")
            }
            if (exported != null) {
                Log.i(TAG, "EDL 写入失败，回执已导出到 ${exported.displayPath}")
                throw EdlException(
                    "${error.message}；备份/回执已导出到 ${exported.displayPath}",
                    (error as? EdlException)?.code ?: EdlException.CODE_WRITE_FAILED,
                )
            }
            throw error
        }
        val exported = PublicDownloads.exportDirectory(
            context,
            File(writeRoot, result.session),
            "backups",
        )
        if (exported != null) Log.i(TAG, "EDL 写入: 回执已导出到 ${exported.displayPath}")
        return EdlWriteOutcome.Success(
            if (exported == null) result else result.copy(directory = exported.displayPath),
        )
    }

    // ------------------------------------------------------------------- USB

    private fun isEdlDevice(device: UsbDevice): Boolean =
        device.vendorId == EdlConstants.VID && device.productId == EdlConstants.PID

    private fun productNameOrNull(device: UsbDevice): String? = try {
        device.productName
    } catch (_: Exception) {
        null
    }

    @Suppress("DEPRECATION")
    private fun serialNameOrNull(device: UsbDevice): String? = try {
        device.serialNumber
    } catch (_: Exception) {
        null
    }

    /**
     * Open the device and claim the first interface that exposes a bulk IN and
     * a bulk OUT endpoint (interface 0 first, then the remaining interfaces).
     * Kept in parity with [AndroidEdlReadRunner] (hardware-verified in CP3).
     */
    private fun openTransport(manager: UsbManager, device: UsbDevice): OpenedTransport? {
        val connection = manager.openDevice(device) ?: return null
        val interfaces = ArrayList<UsbInterface>(device.interfaceCount)
        for (index in 0 until device.interfaceCount) interfaces.add(device.getInterface(index))
        interfaces.sortBy { candidate -> if (candidate.id == 0) 0 else 1 }
        for (usbInterface in interfaces) {
            val endpoints = bulkEndpoints(usbInterface) ?: continue
            if (!connection.claimInterface(usbInterface, true)) {
                Log.w(TAG, "EDL 写入: claimInterface(${usbInterface.id}) 失败，尝试下一个接口")
                continue
            }
            Log.i(
                TAG,
                "EDL 写入: 已占用 interface=${usbInterface.id} " +
                    "epIn=0x%02x epOut=0x%02x".format(
                        endpoints.first.address,
                        endpoints.second.address,
                    ),
            )
            return OpenedTransport(
                device = device,
                transport = AndroidBulkTransport(connection, usbInterface, endpoints.first, endpoints.second),
            )
        }
        runCatching { connection.close() }
        return null
    }

    private fun bulkEndpoints(usbInterface: UsbInterface): Pair<UsbEndpoint, UsbEndpoint>? {
        var endpointIn: UsbEndpoint? = null
        var endpointOut: UsbEndpoint? = null
        for (index in 0 until usbInterface.endpointCount) {
            val endpoint = usbInterface.getEndpoint(index)
            if (endpoint.type != UsbConstants.USB_ENDPOINT_XFER_BULK) continue
            if (endpoint.direction == UsbConstants.USB_DIR_IN && endpointIn == null) {
                endpointIn = endpoint
            } else if (endpoint.direction == UsbConstants.USB_DIR_OUT && endpointOut == null) {
                endpointOut = endpoint
            }
        }
        val input = endpointIn ?: return null
        val output = endpointOut ?: return null
        return input to output
    }

    /** The Sahara transport plus the device it belongs to. */
    private class OpenedTransport(val device: UsbDevice, val transport: AndroidBulkTransport)

    /**
     * Tracks the second half of the session: the loader switches the device to
     * Firehose, which either keeps the same USB connection or re-enumerates.
     * Kept in parity with [AndroidEdlReadRunner] and hardware-verified in CP3.
     */
    private inner class FirehoseReconnector(
        private val manager: UsbManager,
        private val originalDevice: UsbDevice,
        private val original: OpenedTransport,
    ) {
        private var consumed = false

        fun connect(): BulkTransport {
            if (consumed) throw EdlException("Firehose 重连只允许发生一次")
            consumed = true
            Thread.sleep(HANDOFF_SETTLE_MS)
            val stillAttached = manager.deviceList.values.any { candidate ->
                candidate.deviceId == originalDevice.deviceId && isEdlDevice(candidate)
            }
            if (stillAttached) {
                Log.i(TAG, "EDL 写入: 9008 设备未重新枚举，复用原 USB 连接进入 Firehose")
                return original.transport
            }
            Log.i(
                TAG,
                "EDL 写入: 9008 设备重新枚举，等待新的 USB 连接（最多 ${RECONNECT_TIMEOUT_MS / 1000}s）",
            )
            original.transport.close()
            val deadline = System.currentTimeMillis() + RECONNECT_TIMEOUT_MS
            var permissionRequested = false
            var permissionBlocked = false
            while (System.currentTimeMillis() < deadline) {
                val device = manager.deviceList.values.firstOrNull { candidate -> isEdlDevice(candidate) }
                if (device != null) {
                    if (!manager.hasPermission(device)) {
                        permissionBlocked = true
                        if (!permissionRequested && !usbMonitor.hasRequestedAccess(device.deviceId)) {
                            Log.i(TAG, "EDL 写入: 重新枚举后的 9008 设备需要 USB 权限，已请求系统授权")
                            usbMonitor.requestAccess(device)
                            permissionRequested = true
                        }
                    } else {
                        val opened = openTransport(manager, device)
                        if (opened != null) {
                            Log.i(TAG, "EDL 写入: 已在新 9008 连接上恢复 Firehose 会话")
                            return opened.transport
                        }
                    }
                }
                Thread.sleep(RECONNECT_POLL_MS)
            }
            if (permissionBlocked) {
                throw EdlException(
                    "loader 上传后相机重新枚举，需要重新允许 USB 访问；请允许系统弹窗后重试。" +
                        "若相机仍停在 9008，请重新插拔或重新进入 9008。",
                    EdlException.CODE_USB_PERMISSION,
                )
            }
            throw EdlException(
                "loader 上传后 ${RECONNECT_TIMEOUT_MS / 1000} 秒内未能重新打开 9008/USB 连接；" +
                    "若相机仍停在 9008，请重新插拔后再试。",
            )
        }
    }

    /**
     * `UsbDeviceConnection.bulkTransfer` bridge.
     *
     * Read/write caps are 16 KiB per USB request; a short write continues from
     * the returned count.  A zero-length write is sent as `bulkTransfer` with
     * length 0 and is the raw-batch ZLP the loader requires after every
     * `program` batch (same semantics as `edl.py` `write_raw`).  A negative read
     * result is a timeout/ZLP and returns an empty array.
     */
    private class AndroidBulkTransport(
        private val connection: UsbDeviceConnection,
        private val usbInterface: UsbInterface,
        private val endpointIn: UsbEndpoint,
        private val endpointOut: UsbEndpoint,
    ) : BulkTransport {
        private var closed = false

        override fun write(data: ByteArray, timeoutMs: Int): Boolean {
            if (closed) return false
            if (data.isEmpty()) {
                // Zero-length packet closing one raw program batch.
                return runCatching {
                    connection.bulkTransfer(endpointOut, data, 0, timeoutMs) >= 0
                }.getOrDefault(false)
            }
            var offset = 0
            while (offset < data.size) {
                val length = minOf(EdlConstants.BULK_CHUNK, data.size - offset)
                val written = runCatching {
                    connection.bulkTransfer(endpointOut, data, offset, length, timeoutMs)
                }.getOrDefault(-1)
                if (written <= 0) return false
                offset += written
            }
            return true
        }

        override fun read(maxBytes: Int, timeoutMs: Int): ByteArray {
            if (closed || maxBytes <= 0) return ByteArray(0)
            val size = minOf(maxBytes, EdlConstants.BULK_CHUNK)
            val buffer = ByteArray(size)
            val read = runCatching {
                connection.bulkTransfer(endpointIn, buffer, size, timeoutMs)
            }.getOrDefault(-1)
            return if (read > 0) buffer.copyOf(read) else ByteArray(0)
        }

        override fun close() {
            if (closed) return
            closed = true
            runCatching { connection.releaseInterface(usbInterface) }
            runCatching { connection.close() }
            Log.i(TAG, "EDL 写入: USB 连接已关闭")
        }
    }

    companion object {
        const val TAG = "Action5Workbench"

        private const val PRODUCT_QDL_900E = 0x900E
        private const val WRITE_DIRECTORY = "edl-writes"
        private const val HANDOFF_SETTLE_MS = 600L
        private const val RECONNECT_TIMEOUT_MS = 15_000L
        private const val RECONNECT_POLL_MS = 250L
        private val SERIAL_REGEX = Regex("^[0-9A-F]{8}$")
    }
}
