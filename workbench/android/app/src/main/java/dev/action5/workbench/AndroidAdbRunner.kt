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
 * Android USB Host implementation of the CP5 Root ADB verification.
 *
 * Responsibilities kept in this file (everything that needs Android APIs):
 *
 *  * poll `UsbManager` for up to 20 s until the rooted camera exposes the
 *    standard ADB interface (FF/42/01), because the camera first enumerates its
 *    ordinary DJI private port and only later brings `adbd` up;
 *  * ask for the USB permission dialog when the ADB device is not authorized;
 *  * claim the ADB interface and wrap `UsbDeviceConnection.bulkTransfer` as a
 *    [BulkTransport];
 *  * load (or generate) the App RSA-2048 adb identity and hand it to the pure
 *    Kotlin [AdbClient];
 *  * run the fixed Root acceptance commands ([AdbRootVerification]).
 *
 * No EDL/U 盘 route is touched here: ADB verification uses its own USB pipe and
 * the server keeps a separate busy flag, so it never blocks or corrupts an EDL
 * read/write session.  This runner cannot write a partition: the only commands
 * it can execute are the read-only constants in [AdbRootVerification].
 */
class AndroidAdbRunner(
    private val context: Context,
    private val usbMonitor: UsbMonitor,
    private val keyFile: File = File(File(context.filesDir, ADB_DIRECTORY), PRIVATE_KEY_NAME),
) : AdbVerifyRunner {

    override fun run(): AdbVerifyOutcome = try {
        executeInternal()
    } catch (error: AdbException) {
        Log.w(TAG, "ADB Root 验证被拒绝: ${error.message}")
        AdbVerifyOutcome.Failure(error.status, error.message ?: "ADB Root 验证失败。")
    } catch (error: Exception) {
        Log.e(TAG, "ADB Root 验证异常终止", error)
        AdbVerifyOutcome.Failure(
            status = 400,
            message = "ADB Root 验证失败: ${error.message ?: error.javaClass.simpleName}",
        )
    }

    private fun executeInternal(): AdbVerifyOutcome {
        val manager = context.getSystemService(Context.USB_SERVICE) as? UsbManager
            ?: return AdbVerifyOutcome.Failure(409, "USB Host 不可用；无法枚举 USB 设备。")

        val deadline = System.currentTimeMillis() + ADB_WAIT_TIMEOUT_MS
        var permissionRequestedFor = -1
        var permissionBlocked = false
        while (System.currentTimeMillis() < deadline) {
            // Also refreshes the page-visible USB status and asks for access to
            // ordinary/EDL target devices.
            usbMonitor.refresh()
            val candidates = manager.deviceList.values
                .filter { device -> UsbClassifier.isAdbCandidate(infoOf(device)) }
            if (candidates.size > 1) {
                return AdbVerifyOutcome.Failure(
                    409,
                    "检测到 ${candidates.size} 台 Root ADB 设备；只允许连接一台相机。",
                )
            }
            val device = candidates.firstOrNull()
            if (device != null) {
                if (!manager.hasPermission(device)) {
                    permissionBlocked = true
                    if (permissionRequestedFor != device.deviceId) {
                        permissionRequestedFor = device.deviceId
                        Log.i(TAG, "ADB: 检测到 Root ADB 接口但尚未授权，已请求 USB 访问权限")
                        usbMonitor.requestAccess(device)
                    }
                    // Give the user time to accept the system dialog before retrying.
                    Thread.sleep(ADB_POLL_MS)
                    continue
                }
                return verifyOnDevice(manager, device)
            }
            Thread.sleep(ADB_POLL_MS)
        }
        if (permissionBlocked) {
            return AdbVerifyOutcome.Failure(
                409,
                "${UsbClassifier.PERMISSION_HINT}（已检测到 Root ADB 接口，但 USB 权限未授予；" +
                    "允许后重新点击验证）",
            )
        }
        return AdbVerifyOutcome.Failure(409, notReadyMessage(manager))
    }

    private fun notReadyMessage(manager: UsbManager): String {
        val devices = manager.deviceList.values.toList()
        val hasEdl = devices.any { it.vendorId == EdlConstants.VID && it.productId == EdlConstants.PID }
        if (hasEdl) {
            return "相机仍在 9008/EDL；请先完成写入并让相机正常启动后再验证 Root ADB。"
        }
        val ordinaryDji = devices.any {
            it.vendorId == UsbClassifier.DJI_VENDOR_ID && !UsbClassifier.isAdbCandidate(infoOf(it))
        }
        return if (ordinaryDji) {
            "相机以普通 DJI USB 枚举，${ADB_WAIT_TIMEOUT_MS / 1000} 秒内没有出现 ADB 接口；" +
                "可能尚未 Root 启动，或 adbd 未就绪。请确认 cmdline 含 engineering/secure_debug 后重试。"
        } else {
            "未检测到 Root ADB 设备；请先用数据线连接已 Root 的相机，并在系统弹窗允许 USB 访问。"
        }
    }

    // ------------------------------------------------------------------- USB

    private fun infoOf(device: UsbDevice): UsbDeviceInfo {
        val granted = try {
            (context.getSystemService(Context.USB_SERVICE) as? UsbManager)?.hasPermission(device) ?: false
        } catch (_: Exception) {
            false
        }
        return UsbDeviceInfo(
            vendorId = device.vendorId,
            productId = device.productId,
            productName = runCatching { device.productName }.getOrNull().orEmpty(),
            serialName = serialNameOf(device),
            deviceName = runCatching { device.deviceName }.getOrNull().orEmpty(),
            hasPermission = granted,
            interfaces = interfacesOf(device),
        )
    }

    private fun serialNameOf(device: UsbDevice): String = try {
        @Suppress("DEPRECATION")
        device.serialNumber.orEmpty()
    } catch (_: Exception) {
        ""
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

    private fun verifyOnDevice(manager: UsbManager, device: UsbDevice): AdbVerifyOutcome {
        val info = infoOf(device)
        val opened = openAdbTransport(manager, device)
            ?: return AdbVerifyOutcome.Failure(
                400,
                "已检测到 ADB 接口，但无法打开/占用 USB 接口（可能被其它应用占用，或设备已断开）。",
            )
        val credentials = loadCredentials()
        val client = AdbClient(opened.transport, credentials) { line -> Log.i(TAG, line) }
        return try {
            client.connect()
            val serial = UsbClassifier.serialForAdb(info).ifBlank { info.deviceName }
            Log.i(
                TAG,
                "ADB: 已连接 serial=$serial banner=${client.deviceBanner.take(160)}",
            )
            val result = AdbRootVerification.verify(client, serial)
            if (result.ok) {
                Log.i(
                    TAG,
                    "ADB: Root 验收通过 boot_id=${result.bootId} " +
                        "connect=${result.timings["connect_ms"]}ms shell=${result.timings["shell_ms"]}ms",
                )
                AdbVerifyOutcome.Success(result)
            } else {
                Log.w(TAG, "ADB: Root 验收未通过: ${result.failureReason()}")
                AdbVerifyOutcome.Failure(400, "Root 验收未通过：${result.failureReason()}")
            }
        } catch (error: AdbException) {
            Log.w(TAG, "ADB: 协议/授权失败: ${error.message}")
            AdbVerifyOutcome.Failure(error.status, error.message ?: "ADB Root 验证失败。")
        } finally {
            client.close()
        }
    }

    /** Load the App adb identity, or `null` when it cannot be created. */
    private fun loadCredentials(): AdbAuth? = try {
        RsaAdbAuth.loadOrCreate(keyFile).also { credentials ->
            // Public key only (never the private key): lets the operator
            // pre-authorize the App on the camera by appending this line to
            // /data/misc/adb/adb_keys when the engineering adbd still enforces
            // the key whitelist.
            val base64 = android.util.Base64.encodeToString(
                credentials.publicKey(),
                android.util.Base64.NO_WRAP,
            )
            Log.i(TAG, "ADB: adb 公钥 $base64 action5-workbench@android")
        }
    } catch (error: Exception) {
        Log.w(TAG, "ADB: 无法加载/生成 RSA adb 私钥，工程 adbd 若免授权仍可继续", error)
        null
    }

    private fun openAdbTransport(manager: UsbManager, device: UsbDevice): OpenedTransport? {
        val connection = manager.openDevice(device) ?: return null
        val candidates = ArrayList<UsbInterface>(device.interfaceCount)
        for (index in 0 until device.interfaceCount) candidates.add(device.getInterface(index))
        for (usbInterface in candidates) {
            if (usbInterface.interfaceClass != AdbConstants.ADB_INTERFACE_CLASS ||
                usbInterface.interfaceSubclass != AdbConstants.ADB_INTERFACE_SUBCLASS ||
                usbInterface.interfaceProtocol != AdbConstants.ADB_INTERFACE_PROTOCOL
            ) {
                continue
            }
            val endpoints = bulkEndpoints(usbInterface) ?: continue
            if (!connection.claimInterface(usbInterface, true)) {
                Log.w(TAG, "ADB: claimInterface(${usbInterface.id}) 失败，尝试下一个接口")
                continue
            }
            // Android does not always reset the interface/endpoint toggles on
            // claim (especially after the camera was previously used by
            // another host).  Explicitly select alt setting 0 and clear any
            // endpoint halt before the first CNXN writes.
            val selected = runCatching { connection.setInterface(usbInterface) }.getOrDefault(false)
            val clearOut = runCatching {
                connection.controlTransfer(0x02, 0x01, 0, endpoints.second.address, null, 0, 0)
            }.getOrDefault(-1)
            val clearIn = runCatching {
                connection.controlTransfer(0x02, 0x01, 0, endpoints.first.address, null, 0, 0)
            }.getOrDefault(-1)
            Log.i(
                TAG,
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
     * `UsbDeviceConnection.bulkTransfer` bridge (same chunking rules as the EDL
     * runner: 16 KiB per USB request, short writes continue from the count).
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
            Log.i(TAG, "ADB: USB bulk OUT ${data.size} 字节已发送")
            return true
        }

        override fun read(maxBytes: Int, timeoutMs: Int): ByteArray {
            if (closed || maxBytes <= 0) return ByteArray(0)
            val size = minOf(maxBytes, BULK_CHUNK)
            val buffer = ByteArray(size)
            val read = runCatching {
                connection.bulkTransfer(endpointIn, buffer, size, timeoutMs)
            }.getOrDefault(-1)
            if (read > 0) {
                Log.i(TAG, "ADB: USB bulk IN $read 字节")
            }
            return if (read > 0) buffer.copyOf(read) else ByteArray(0)
        }

        override fun close() {
            if (closed) return
            closed = true
            runCatching { connection.releaseInterface(usbInterface) }
            runCatching { connection.close() }
            Log.i(TAG, "ADB: USB 连接已关闭")
        }
    }

    companion object {
        const val TAG = "Action5Workbench"
        const val ADB_DIRECTORY = "adb"
        const val PRIVATE_KEY_NAME = "adbkey"

        private const val ADB_WAIT_TIMEOUT_MS = 20_000L
        private const val ADB_POLL_MS = 250L
        private const val BULK_CHUNK = 16 * 1024
    }
}
