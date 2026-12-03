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

/**
 * Android USB Host implementation of the read-only EDL session.
 *
 * Responsibilities kept in this file (everything that needs Android APIs):
 *
 *  * find the single 9008 device / ask for USB permission;
 *  * open the first interface with bulk IN + OUT endpoints and claim it;
 *  * wrap `UsbDeviceConnection.bulkTransfer` as a [BulkTransport];
 *  * after the Sahara loader handoff, reuse the connection when the device did
 *    not re-enumerate, or poll `UsbManager` for up to 15 s for the new 9008
 *    device (re-requesting USB permission if Android asks again);
 *  * read the packaged Firehose loader from the APK assets.
 *
 * All protocol logic lives in the pure-Kotlin [EdlProtocol] / [EdlReadSession]
 * files; this class never builds a Firehose command and cannot bypass
 * [ReadOnlyFirehoseGuard].
 */
class AndroidEdlReadRunner(
    private val context: Context,
    private val usbMonitor: UsbMonitor,
    private val loaderProvider: () -> ByteArray?,
) : EdlReadRunner {

    override fun run(): EdlReadOutcome = try {
        executeInternal()
    } catch (error: EdlException) {
        Log.w(TAG, "EDL 只读读取被拒绝: ${error.code}: ${error.message}")
        EdlReadOutcome.failure(error.code, error.message ?: "EDL 只读读取失败。")
    } catch (error: Exception) {
        Log.e(TAG, "EDL 只读读取异常终止", error)
        EdlReadOutcome.failure(
            EdlException.CODE_READ_FAILED,
            "EDL 只读读取失败: ${error.message ?: error.javaClass.simpleName}",
        )
    }

    private fun executeInternal(): EdlReadOutcome {
        val manager = context.getSystemService(Context.USB_SERVICE) as? UsbManager
            ?: return EdlReadOutcome.failure(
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
            return EdlReadOutcome.failure(EdlException.CODE_NOT_READY, message)
        }
        if (edlDevices.size > 1) {
            return EdlReadOutcome.failure(
                EdlException.CODE_NOT_READY,
                "检测到 ${edlDevices.size} 台 9008 设备；只允许连接一台相机。",
            )
        }
        val device = edlDevices.single()
        if (!manager.hasPermission(device)) {
            usbMonitor.requestAccess(device)
            Log.i(TAG, "EDL: 9008 设备尚未授权，已请求 USB 访问权限")
            return EdlReadOutcome.failure(
                EdlException.CODE_USB_PERMISSION,
                "尚未授予 USB 访问权限；请在系统弹窗允许访问 9008 设备后重新点击读取。",
            )
        }
        val loader = loaderProvider()
            ?: return EdlReadOutcome.failure(
                EdlException.CODE_READ_FAILED,
                "应用内没有 Firehose loader；本只读 PoC 需要在构建时把 " +
                    "RedMagicCommon_8Gen2_devprg 打包进 assets/edl/。",
            )
        val expectedSerial = productNameOrNull(device)?.let(EdlSerial::fromProductName)
            ?: EdlSerial.fromSerialName(serialNameOrNull(device))
        Log.i(
            TAG,
            "EDL: 9008 设备已授权 product=${productNameOrNull(device)} " +
                "expectedSerial=${expectedSerial ?: "unknown"} loaderBytes=${loader.size}",
        )
        val opened = openTransport(manager, device)
            ?: return EdlReadOutcome.failure(
                EdlException.CODE_READ_FAILED,
                "无法打开 9008 USB 设备接口（可能被其它应用占用或权限已失效）。",
            )
        val backupRoot = File(context.getExternalFilesDir(null) ?: context.filesDir, BACKUP_DIRECTORY)
        val reconnector = FirehoseReconnector(manager, device, opened)
        val session = EdlReadSession(
            loader = loader,
            transport = opened.transport,
            firehoseTransport = { reconnector.connect() },
            backupRoot = backupRoot,
            expectedSerial = expectedSerial,
            logger = { line -> Log.i(TAG, line) },
        )
        Log.i(TAG, "EDL: 开始只读会话，备份根目录=${backupRoot.absolutePath}")
        val result = session.execute()
        val exported = PublicDownloads.exportDirectory(
            context,
            File(backupRoot, result.session),
            "backups",
        )
        if (exported != null) Log.i(TAG, "EDL: 备份已导出到 ${exported.displayPath}")
        return EdlReadOutcome.Success(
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
     */
    private fun openTransport(manager: UsbManager, device: UsbDevice): OpenedTransport? {
        val connection = manager.openDevice(device) ?: return null
        val interfaces = ArrayList<UsbInterface>(device.interfaceCount)
        for (index in 0 until device.interfaceCount) interfaces.add(device.getInterface(index))
        interfaces.sortBy { candidate -> if (candidate.id == 0) 0 else 1 }
        for (usbInterface in interfaces) {
            val endpoints = bulkEndpoints(usbInterface) ?: continue
            if (!connection.claimInterface(usbInterface, true)) {
                Log.w(TAG, "EDL: claimInterface(${usbInterface.id}) 失败，尝试下一个接口")
                continue
            }
            Log.i(
                TAG,
                "EDL: 已占用 interface=${usbInterface.id} " +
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
                Log.i(TAG, "EDL: 9008 设备未重新枚举，复用原 USB 连接进入 Firehose")
                return original.transport
            }
            Log.i(TAG, "EDL: 9008 设备重新枚举，等待新的 USB 连接（最多 ${RECONNECT_TIMEOUT_MS / 1000}s）")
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
                            Log.i(TAG, "EDL: 重新枚举后的 9008 设备需要 USB 权限，已请求系统授权")
                            usbMonitor.requestAccess(device)
                            permissionRequested = true
                        }
                    } else {
                        val opened = openTransport(manager, device)
                        if (opened != null) {
                            Log.i(TAG, "EDL: 已在新 9008 连接上恢复 Firehose 会话")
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
     * Reads/writes are capped at 16 KiB per USB request (the usbdevfs URB limit
     * on Android); a short write continues from the returned count.  A negative
     * read result is treated as a timeout/ZLP and returns an empty array, which
     * the protocol layer handles (Sahara retries/fails, Firehose counts ZLPs).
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
            Log.i(TAG, "EDL: USB 连接已关闭")
        }
    }

    companion object {
        const val TAG = "Action5Workbench"

        /** APK asset copied by `workbench/android/build.sh` (gitignored). */
        const val LOADER_ASSET = "edl/RedMagicCommon_8Gen2_devprg"

        private const val PRODUCT_QDL_900E = 0x900E
        private const val BACKUP_DIRECTORY = "edl-backups"
        private const val HANDOFF_SETTLE_MS = 600L
        private const val RECONNECT_TIMEOUT_MS = 15_000L
        private const val RECONNECT_POLL_MS = 250L
    }
}
