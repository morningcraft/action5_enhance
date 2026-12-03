package dev.action5.workbench

import java.util.Locale

/**
 * Pure USB classification rules for the Action 5 Workbench Android backend.
 *
 * This file intentionally has no Android imports: the USB Host layer
 * ([UsbMonitor]) converts `android.hardware.usb.UsbDevice` objects into
 * [UsbDeviceInfo] and the resulting status is unit tested on the JVM, where an
 * emulator or physical camera is not available.
 *
 * Contract: `GET /api/prepare` reports `state.phase` as one of
 * `ordinary | edl | root_adb | absent | multiple`, and `usb_state.state` as one
 * of `adb-ready | dji-normal-no-adb | edl-9008 | qdl-900e | usb-other | absent`.
 *
 * `adb-ready` is decided from the USB *interface descriptors*, not from the
 * VID/PID alone: after the CP4 root boot the DJI composite device may add the
 * standard ADB function (class 0xFF, subclass 0x42, protocol 0x01) while a
 * non-rooted camera exposes only its private DJI interfaces (0xFF/0x43/0x01).
 * A device that merely *looks like* the camera must therefore never be reported
 * as Root ADB.
 */
enum class UsbKind(val state: String, val isTarget: Boolean) {
    /** DJI Action 5 Pro on its private ordinary-USB interface (no ADB). */
    DJI_NORMAL("dji-normal-no-adb", true),

    /** Qualcomm EDL / 9008 deep-flash mode. */
    EDL_9008("edl-9008", true),

    /** Qualcomm 900E intermediate state (must not be re-entered blindly). */
    QDL_900E("qdl-900e", true),

    /**
     * Rooted camera exposing the standard Android ADB interface.  This is the
     * only state that enables the CP5 Root verification route.
     */
    ADB_READY("adb-ready", true),

    /** Any other attached USB device (hub, mouse, phone, ...). */
    OTHER("usb-other", false),
}

/** One USB interface descriptor (pure data; filled by [UsbMonitor]). */
data class UsbInterfaceInfo(
    val id: Int,
    val interfaceClass: Int,
    val interfaceSubclass: Int,
    val interfaceProtocol: Int,
)

/** A USB device snapshot that does not depend on Android classes. */
data class UsbDeviceInfo(
    val vendorId: Int,
    val productId: Int,
    val productName: String = "",
    val serialName: String = "",
    val deviceName: String = "",
    val hasPermission: Boolean = false,
    val interfaces: List<UsbInterfaceInfo> = emptyList(),
)

/**
 * Device-preparation status derived from the attached USB devices.
 *
 * [phase] mirrors the macOS backend's `state.phase` vocabulary so the shared
 * frontend can render both without branching on the platform name.
 */
data class UsbStatus(
    val state: String,
    val phase: String,
    val serial: String,
    val message: String,
    val authorizationHint: String,
    val multiple: Boolean,
)

/** Raw USB state plus the page-visible status derived from it. */
data class UsbSnapshot(
    val status: UsbStatus,
    val devices: List<UsbDeviceInfo>,
) {
    companion object {
        fun absent(message: String = ""): UsbSnapshot = UsbSnapshot(
            status = UsbStatus(
                state = UsbClassifier.STATE_ABSENT,
                phase = UsbClassifier.PHASE_ABSENT,
                serial = "",
                message = message,
                authorizationHint = "",
                multiple = false,
            ),
            devices = emptyList(),
        )
    }
}

/**
 * Supplies the current USB snapshot to the loopback server.
 *
 * The Android implementation is [UsbMonitor]; JVM tests use a fake source so
 * the whole HTTP/JSON contract can be exercised without a phone.
 */
fun interface UsbSnapshotSource {
    fun refresh(): UsbSnapshot
}

object UsbClassifier {
    /** DJI Action 5 Pro, ordinary USB. */
    const val DJI_VENDOR_ID = 0x2CA3
    const val DJI_PRODUCT_ID = 0x0025

    /** Qualcomm EDL / QDL modes. */
    const val QUALCOMM_VENDOR_ID = 0x05C6
    const val EDL_PRODUCT_ID = 0x9008
    const val QDL_PRODUCT_ID = 0x900E

    const val PHASE_ORDINARY = "ordinary"
    const val PHASE_EDL = "edl"
    const val PHASE_ROOT_ADB = "root_adb"
    const val PHASE_ABSENT = "absent"
    const val PHASE_MULTIPLE = "multiple"

    const val STATE_ABSENT = "absent"
    const val STATE_OTHER = "usb-other"
    const val STATE_DJI_NORMAL = "dji-normal-no-adb"
    const val STATE_EDL_9008 = "edl-9008"
    const val STATE_QDL_900E = "qdl-900e"
    const val STATE_ADB_READY = "adb-ready"

    /** ADB function descriptor: class FF / subclass 42 / protocol 01. */
    fun isAdbInterface(info: UsbInterfaceInfo): Boolean =
        info.interfaceClass == AdbConstants.ADB_INTERFACE_CLASS &&
            info.interfaceSubclass == AdbConstants.ADB_INTERFACE_SUBCLASS &&
            info.interfaceProtocol == AdbConstants.ADB_INTERFACE_PROTOCOL

    fun hasAdbInterface(device: UsbDeviceInfo): Boolean = device.interfaces.any(::isAdbInterface)

    /**
     * A rooted Action 5 camera is expected to enumerate under the DJI vendor
     * (0x2CA3, composite USB with the ADB function added) or under Qualcomm
     * (0x05C6, Android gadget).  Detection still requires a real ADB interface:
     * a plain DJI private-port enumeration is *not* Root ADB.
     */
    fun isAdbCandidate(device: UsbDeviceInfo): Boolean =
        hasAdbInterface(device) &&
            (device.vendorId == DJI_VENDOR_ID || device.vendorId == QUALCOMM_VENDOR_ID)

    /** Shown when a target device is present but USB access is not granted yet. */
    const val PERMISSION_HINT = "请在系统弹窗允许访问 USB 设备"

    fun classify(vendorId: Int, productId: Int): UsbKind = when {
        vendorId == DJI_VENDOR_ID && productId == DJI_PRODUCT_ID -> UsbKind.DJI_NORMAL
        vendorId == QUALCOMM_VENDOR_ID && productId == EDL_PRODUCT_ID -> UsbKind.EDL_9008
        vendorId == QUALCOMM_VENDOR_ID && productId == QDL_PRODUCT_ID -> UsbKind.QDL_900E
        else -> UsbKind.OTHER
    }

    /** Interface-aware classification; ADB wins over the VID/PID table. */
    fun classifyDevice(device: UsbDeviceInfo): UsbKind =
        if (isAdbCandidate(device)) UsbKind.ADB_READY else classify(device.vendorId, device.productId)

    fun isTarget(vendorId: Int, productId: Int): Boolean = classify(vendorId, productId).isTarget

    /** Interface-aware target test used by [UsbMonitor] for permission prompts. */
    fun isTarget(device: UsbDeviceInfo): Boolean = classifyDevice(device).isTarget

    /**
     * 9008 devices may or may not expose an iSerial; `deviceName` is the
     * fallback so the page can still show a stable identity.
     */
    fun serialFor(device: UsbDeviceInfo): String =
        device.serialName.ifBlank { device.deviceName }

    /**
     * Root ADB serial: the camera SN embedded in the USB product string
     * (`..._SN:0799FF23`) is the authoritative identity; fall back to the USB
     * iSerial and finally to the device name so the page can still show a
     * stable identity on engineering builds that omit the SN.
     */
    fun serialForAdb(device: UsbDeviceInfo): String {
        PRODUCT_SN.find(device.productName)?.groupValues?.get(1)?.let { return it.uppercase(Locale.US) }
        val serial = device.serialName.trim()
        if (serial.isNotEmpty()) return serial
        return device.deviceName
    }

    /**
     * Derive the page-visible status from the attached devices.
     *
     * - no target and no other device -> `absent` / phase `absent`
     * - no target but another USB device -> `usb-other` / phase `absent`
     * - exactly one target -> its own state, phase `ordinary` (DJI normal) or
     *   `edl` (9008 and 900E)
     * - two or more targets -> phase `multiple`; no serial is claimed
     *
     * A target without USB permission keeps its detected state, but the
     * message and the authorization hint point at the system permission dialog.
     */
    fun evaluate(devices: List<UsbDeviceInfo>): UsbStatus {
        val classified = devices.map { device -> device to classifyDevice(device) }
        val targets = classified.filter { (_, kind) -> kind.isTarget }
        val others = classified.filter { (_, kind) -> !kind.isTarget }

        if (targets.isEmpty()) {
            return if (others.isEmpty()) {
                UsbStatus(
                    state = STATE_ABSENT,
                    phase = PHASE_ABSENT,
                    serial = "",
                    message = "",
                    authorizationHint = "",
                    multiple = false,
                )
            } else {
                UsbStatus(
                    state = STATE_OTHER,
                    phase = PHASE_ABSENT,
                    serial = "",
                    message = "未检测到 Action 5 Pro；发现其它 USB 设备。",
                    authorizationHint = "",
                    multiple = false,
                )
            }
        }

        val multiple = targets.size > 1
        val unauthorized = targets.any { (device, _) -> !device.hasPermission }
        val firstKind = targets.map { (_, kind) -> kind }.minBy { it.ordinal }
        val phase = when {
            multiple -> PHASE_MULTIPLE
            firstKind == UsbKind.EDL_9008 || firstKind == UsbKind.QDL_900E -> PHASE_EDL
            firstKind == UsbKind.ADB_READY -> PHASE_ROOT_ADB
            else -> PHASE_ORDINARY
        }
        val state = firstKind.state
        val serial = if (!multiple) {
            when (firstKind) {
                UsbKind.EDL_9008 -> serialFor(targets.first().first)
                UsbKind.ADB_READY -> serialForAdb(targets.first().first)
                else -> ""
            }
        } else {
            ""
        }
        val baseMessage = when {
            multiple -> "检测到多台目标设备（普通 USB / 9008 / Root ADB）；请只连接一台相机。"
            state == STATE_EDL_9008 ->
                "9008/EDL 已连接；可只读备份，也可在显式确认后写入解锁" +
                    "（先备份、写入后回读校验、失败自动回滚；不写 userdata）。"
            state == STATE_QDL_900E -> "相机停在 900e 中间态；请重新进入 9008。"
            state == STATE_ADB_READY -> "Root ADB 已连接；可验证 Root 状态（id / cmdline / 关键服务）。"
            else -> ""
        }
        return UsbStatus(
            state = state,
            phase = phase,
            serial = serial,
            message = if (unauthorized) PERMISSION_HINT else baseMessage,
            authorizationHint = if (unauthorized) PERMISSION_HINT else "",
            multiple = multiple,
        )
    }

    /** `OsmoAction5pro_SN:0799FF23` / `QUSB_BULK_CID:0411_SN:0799FF23`. */
    private val PRODUCT_SN = Regex("""SN:([0-9A-Fa-f]{8})""")
}
