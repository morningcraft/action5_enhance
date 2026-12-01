package dev.action5.workbench

import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.hardware.usb.UsbDevice
import android.hardware.usb.UsbManager
import android.os.Build

/**
 * USB Host adapter: enumerates attached devices, asks for access to the three
 * known Action 5 identities and hands a plain snapshot to the loopback server.
 *
 * This class does not transfer any USB data.  It only reads descriptors and
 * requests permission, which is the whole scope of this build.
 */
class UsbMonitor(private val context: Context) : UsbSnapshotSource {

    private val manager: UsbManager? =
        context.getSystemService(Context.USB_SERVICE) as? UsbManager

    /** Devices we already raised a system permission dialog for, to avoid loops. */
    private val requestedDeviceIds = HashSet<Int>()
    private val lock = Any()

    /**
     * Re-enumerate the bus and request access for new target devices.
     *
     * Called from the loopback server for every `/api/prepare*` request and by
     * the USB broadcast receiver on attach/detach/permission events.
     */
    override fun refresh(): UsbSnapshot = synchronized(lock) {
        val usbManager = manager
            ?: return@synchronized UsbSnapshot.absent("USB Host 不可用；无法枚举 USB 设备。")
        val devices = usbManager.deviceList.values.toList()
        val infos = devices.map { device -> inspect(usbManager, device) }
        UsbSnapshot(status = UsbClassifier.evaluate(infos), devices = infos)
    }

    /** A detached device may ask again on the next plug-in. */
    fun forgetDevice(deviceId: Int) = synchronized(lock) {
        requestedDeviceIds.remove(deviceId)
    }

    /** True when a permission dialog was already requested for [deviceId]. */
    fun hasRequestedAccess(deviceId: Int): Boolean = synchronized(lock) {
        requestedDeviceIds.contains(deviceId)
    }

    /**
     * Ask the system for access to [device] right now, bypassing the per-device
     * de-duplication used by the 5 second status polling.
     *
     * The EDL read flow uses this when the camera re-enumerates after the
     * Firehose loader handoff and Android asks for USB permission again
     * mid-session.  The grant still arrives through the same permission
     * broadcast; the caller polls [UsbManager.hasPermission] afterwards.
     */
    fun requestAccess(device: UsbDevice): Boolean {
        val usbManager = manager ?: return false
        return try {
            usbManager.requestPermission(device, permissionIntent())
            true
        } catch (_: Exception) {
            false
        }
    }

    private fun inspect(usbManager: UsbManager, device: UsbDevice): UsbDeviceInfo {
        val granted = usbManager.hasPermission(device)
        val info = UsbDeviceInfo(
            vendorId = device.vendorId,
            productId = device.productId,
            productName = safe { device.productName }.orEmpty(),
            serialName = serialNameOf(device),
            deviceName = safe { device.deviceName }.orEmpty(),
            hasPermission = granted,
            interfaces = interfacesOf(device),
        )
        // Root ADB detection needs the interface descriptors, so the permission
        // decision is made on the full snapshot (a rooted camera adds the
        // FF/42/01 ADB function to the DJI composite device).
        if (UsbClassifier.isTarget(info) && !granted && requestedDeviceIds.add(device.deviceId)) {
            requestPermission(usbManager, device)
        }
        return info
    }

    /**
     * Read every interface descriptor.  This does not need USB permission and
     * is what distinguishes the standard ADB function (FF/42/01) from the DJI
     * private image interfaces (FF/43/01).
     */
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
        // Device detached mid-enumeration: report no interfaces rather than lie.
        emptyList()
    }

    /**
     * The pinned `android-36` stub SDK on this build machine exposes only the
     * legacy `getSerialNumber()` (deprecated in API 29, still callable on
     * Android 10+).  Reading it needs USB permission on newer versions, so any
     * failure falls back to an empty serial and the page shows `deviceName`.
     */
    @Suppress("DEPRECATION")
    private fun serialNameOf(device: UsbDevice): String = try {
        device.serialNumber.orEmpty()
    } catch (_: Exception) {
        ""
    }

    private fun requestPermission(usbManager: UsbManager, device: UsbDevice) {
        try {
            usbManager.requestPermission(device, permissionIntent())
        } catch (_: Exception) {
            // The system refused to show a dialog; allow a later refresh to retry.
            requestedDeviceIds.remove(device.deviceId)
        }
    }

    /**
     * USB permission result PendingIntent.
     *
     * The Intent is explicit (`setPackage`) and mutable on Android 12+: the
     * system writes `EXTRA_DEVICE` / `EXTRA_PERMISSION_GRANTED` into the result
     * intent, and Android 14+ only rejects *implicit* mutable PendingIntents.
     * Using FLAG_IMMUTABLE here is a known cause of the USB grant never
     * reaching the app on recent releases.
     */
    private fun permissionIntent(): PendingIntent {
        val intent = Intent(ACTION_USB_PERMISSION).setPackage(context.packageName)
        val flags = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            PendingIntent.FLAG_MUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
        } else {
            PendingIntent.FLAG_UPDATE_CURRENT
        }
        return PendingIntent.getBroadcast(context, 0, intent, flags)
    }

    private inline fun <T> safe(read: () -> T): T? = try {
        read()
    } catch (_: Exception) {
        // Some descriptor getters require USB permission on newer Android versions.
        null
    }

    companion object {
        const val ACTION_USB_PERMISSION = "dev.action5.workbench.USB_PERMISSION"
    }
}
