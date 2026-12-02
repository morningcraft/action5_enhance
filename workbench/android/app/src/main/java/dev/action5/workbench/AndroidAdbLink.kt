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
 * One opened, connected native ADB session over Android USB Host.
 *
 * [AndroidAdbLink] owns the Android-specific parts of reaching the camera's
 * `adbd`: poll for the standard FF/42/01 ADB interface, ask for USB permission
 * when needed, claim the interface, reset alt setting/endpoint halts, adopt the
 * App RSA adb identity and complete the CNXN/AUTH handshake.  CP5A's
 * `/api/adb/verify` and CP5B's package lifecycle both use this one
 * implementation, so the USB quirks (`data_check` byte sum, split
 * header/payload writes, NUL-terminated OPEN service) stay in one place.
 */
class AndroidAdbLink(
    private val context: Context,
    private val usbMonitor: UsbMonitor,
    private val keyFile: File = File(File(context.filesDir, AndroidAdbRunner.ADB_DIRECTORY), AndroidAdbRunner.PRIVATE_KEY_NAME),
) {
    /** Open and handshake one ADB session; the caller must [AdbConnection.close]. */
    fun open(waitMillis: Long = ADB_WAIT_TIMEOUT_MS, connectTimeoutMs: Int = 10_000): AdbConnection {
        val manager = context.getSystemService(Context.USB_SERVICE) as? UsbManager
            ?: throw AdbException("USB Host 不可用；无法枚举 USB 设备。", 409)
        val deadline = System.currentTimeMillis() + waitMillis
        var permissionRequestedFor = -1
        var permissionBlocked = false
        while (System.currentTimeMillis() < deadline) {
            usbMonitor.refresh()
            val candidates = manager.deviceList.values
                .filter { device -> UsbClassifier.isAdbCandidate(infoOf(device, manager)) }
            if (candidates.size > 1) {
                throw AdbException("检测到 ${candidates.size} 台 Root ADB 设备；只允许连接一台相机。", 409)
            }
            val device = candidates.firstOrNull()
            if (device != null) {
                if (!manager.hasPermission(device)) {
                    permissionBlocked = true
                    if (permissionRequestedFor != device.deviceId) {
                        permissionRequestedFor = device.deviceId
                        Log.i(AndroidAdbRunner.TAG, "ADB: 检测到 Root ADB 接口但尚未授权，已请求 USB 访问权限")
                        usbMonitor.requestAccess(device)
                    }
                    Thread.sleep(ADB_POLL_MS)
                    continue
                }
                return connect(manager, device, connectTimeoutMs)
            }
            Thread.sleep(ADB_POLL_MS)
        }
        if (permissionBlocked) {
            throw AdbException(
                "${UsbClassifier.PERMISSION_HINT}（已检测到 Root ADB 接口，但 USB 权限未授予；允许后重试）",
                409,
            )
        }
        throw AdbException(notReadyMessage(manager), 409)
    }

    private fun connect(manager: UsbManager, device: UsbDevice, connectTimeoutMs: Int): AdbConnection {
        val info = infoOf(device, manager)
        val opened = openAdbTransport(manager, device)
            ?: throw AdbException(
                "已检测到 Root ADB 接口，但无法打开/占用 USB 接口（可能被其它应用占用，或设备已断开）。",
                409,
            )
        val credentials = loadCredentials()
        val client = AdbClient(
            transport = opened.transport,
            auth = credentials,
            connectTimeoutMs = connectTimeoutMs,
        ) { line -> Log.i(AndroidAdbRunner.TAG, line) }
        return try {
            client.connect()
            val serial = UsbClassifier.serialForAdb(info).ifBlank { info.deviceName }
            Log.i(AndroidAdbRunner.TAG, "ADB: 已连接 serial=$serial banner=${client.deviceBanner.take(160)}")
            AdbConnection(client, serial)
        } catch (error: Exception) {
            client.close()
            throw error
        }
    }

    private fun notReadyMessage(manager: UsbManager): String {
        val devices = manager.deviceList.values.toList()
        val hasEdl = devices.any { it.vendorId == EdlConstants.VID && it.productId == EdlConstants.PID }
        if (hasEdl) {
            return "相机仍在 9008/EDL；请先完成写入并让相机正常启动后再操作扩展包。"
        }
        val ordinaryDji = devices.any {
            it.vendorId == UsbClassifier.DJI_VENDOR_ID && !UsbClassifier.isAdbCandidate(infoOf(it, manager))
        }
        return if (ordinaryDji) {
            "相机以普通 DJI USB 枚举，${ADB_WAIT_TIMEOUT_MS / 1000} 秒内没有出现 Root ADB 接口；" +
                "可能尚未 Root 启动，或 adbd 未就绪。请确认 cmdline 含 engineering/secure_debug 后重试。"
        } else {
            "未检测到 Root ADB 设备；请先用数据线连接已 Root 的相机，并在系统弹窗允许 USB 访问。"
        }
    }

    private fun infoOf(device: UsbDevice, manager: UsbManager): UsbDeviceInfo {
        val granted = try {
            manager.hasPermission(device)
        } catch (_: Exception) {
            false
        }
        return UsbDeviceInfo(
            vendorId = device.vendorId,
            productId = device.productId,
            productName = runCatching { device.productName }.getOrNull().orEmpty(),
            serialName = runCatching {
                @Suppress("DEPRECATION")
                device.serialNumber.orEmpty()
            }.getOrNull().orEmpty(),
            deviceName = runCatching { device.deviceName }.getOrNull().orEmpty(),
            hasPermission = granted,
            interfaces = interfacesOf(device),
        )
    }

    private fun interfacesOf(device: UsbDevice): List<UsbInterfaceInfo> = try {
        (0 until device.interfaceCount).map { index ->
            val usbInterface = device.getInterface(index)
            UsbInterfaceInfo(
                id = usbInterface.id,
                interfaceClass = usbInterface.interfaceClass,
                interfaceSubclass = usbInterface.interfaceSubclass,
                interfaceProtocol = usbInterface.interfaceProtocol,
            )
        }
    } catch (_: Exception) {
        emptyList()
    }

    private fun loadCredentials(): AdbAuth? = try {
        RsaAdbAuth.loadOrCreate(keyFile).also { credentials ->
            val base64 = android.util.Base64.encodeToString(
                credentials.publicKey(),
                android.util.Base64.NO_WRAP,
            )
            Log.i(AndroidAdbRunner.TAG, "ADB: adb 公钥 $base64 action5-workbench@android")
        }
    } catch (error: Exception) {
        Log.w(AndroidAdbRunner.TAG, "ADB: 无法加载/生成 RSA adb 私钥，工程 adbd 若免授权仍可继续", error)
        null
    }

    private fun openAdbTransport(manager: UsbManager, device: UsbDevice): OpenedTransport? {
        val connection = manager.openDevice(device) ?: return null
        val candidates = ArrayList<UsbInterface>(device.interfaceCount)
        for (index in 0 until device.interfaceCount) candidates.add(device.getInterface(index))
        // Some USB 2 re-enumerations leave the host configuration unselected
        // even though the device descriptor is readable; select configuration 1
        // explicitly before claiming the ADB interface.
        val configured = runCatching {
            connection.controlTransfer(0x00, 0x09, 1, 0, null, 0, 200)
        }.getOrDefault(-1)
        Log.i(AndroidAdbRunner.TAG, "ADB: SET_CONFIGURATION(1) => $configured")
        for (usbInterface in candidates) {
            if (usbInterface.interfaceClass != AdbConstants.ADB_INTERFACE_CLASS ||
                usbInterface.interfaceSubclass != AdbConstants.ADB_INTERFACE_SUBCLASS ||
                usbInterface.interfaceProtocol != AdbConstants.ADB_INTERFACE_PROTOCOL
            ) {
                continue
            }
            val endpoints = bulkEndpoints(usbInterface) ?: continue
            if (!connection.claimInterface(usbInterface, true)) {
                Log.w(AndroidAdbRunner.TAG, "ADB: claimInterface(${usbInterface.id}) 失败，尝试下一个接口")
                continue
            }
            val selected = runCatching { connection.setInterface(usbInterface) }.getOrDefault(false)
            val clearOut = runCatching {
                connection.controlTransfer(0x02, 0x01, 0, endpoints.second.address, null, 0, 0)
            }.getOrDefault(-1)
            val clearIn = runCatching {
                connection.controlTransfer(0x02, 0x01, 0, endpoints.first.address, null, 0, 0)
            }.getOrDefault(-1)
            Log.i(
                AndroidAdbRunner.TAG,
                "ADB: 已占用 interface=${usbInterface.id} " +
                    "epIn=0x%02x epOut=0x%02x setInterface=$selected clearOut=$clearOut clearIn=$clearIn".format(
                        endpoints.first.address,
                        endpoints.second.address,
                    ),
            )
            return OpenedTransport(
                AndroidAdbBulkTransport(connection, usbInterface, endpoints.first, endpoints.second),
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

    private class OpenedTransport(val transport: BulkTransport)

    /**
     * `UsbDeviceConnection.bulkTransfer` bridge: 16 KiB per USB request, split
     * header/payload writes at the [AdbClient] level (CP5A hardware finding).
     */
    private class AndroidAdbBulkTransport(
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
                val length = minOf(BULK_CHUNK, data.size - offset)
                val written = runCatching {
                    connection.bulkTransfer(endpointOut, data, offset, length, timeoutMs)
                }.getOrDefault(-1)
                if (written <= 0) return false
                offset += written
            }
            Log.i(AndroidAdbRunner.TAG, "ADB: USB bulk OUT ${data.size} 字节已发送")
            return true
        }

        override fun read(maxBytes: Int, timeoutMs: Int): ByteArray {
            if (closed || maxBytes <= 0) return ByteArray(0)
            val size = minOf(maxBytes, BULK_CHUNK)
            val buffer = ByteArray(size)
            val read = runCatching {
                connection.bulkTransfer(endpointIn, buffer, size, timeoutMs)
            }.getOrDefault(-1)
            if (read > 0) Log.i(AndroidAdbRunner.TAG, "ADB: USB bulk IN $read 字节")
            return if (read > 0) buffer.copyOf(read) else ByteArray(0)
        }

        override fun close() {
            if (closed) return
            closed = true
            runCatching { connection.releaseInterface(usbInterface) }
            runCatching { connection.close() }
            Log.i(AndroidAdbRunner.TAG, "ADB: USB 连接已关闭")
        }
    }

    companion object {
        const val ADB_WAIT_TIMEOUT_MS = 20_000L
        const val ADB_POLL_MS = 250L
        private const val BULK_CHUNK = 16 * 1024
    }
}

/** One open ADB session; [close] releases the USB interface. */
class AdbConnection(
    val client: AdbClient,
    val serial: String,
) : AutoCloseable {
    override fun close() = client.close()
}
