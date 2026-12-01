package dev.action5.workbench

/**
 * Pure USB classification rules for the Action 5 Workbench Android backend.
 *
 * This file intentionally has no Android imports: the USB Host layer
 * ([UsbMonitor]) converts `android.hardware.usb.UsbDevice` objects into
 * [UsbDeviceInfo] and the resulting status is unit tested on the JVM, where an
 * emulator or physical camera is not available.
 *
 * Contract: `GET /api/prepare` reports `state.phase` as one of
 * `ordinary | edl | absent | multiple`, and `usb_state.state` as one of
 * `dji-normal-no-adb | edl-9008 | qdl-900e | usb-other | absent`.
 */
enum class UsbKind(val state: String, val isTarget: Boolean) {
    /** DJI Action 5 Pro on its private ordinary-USB interface (no ADB). */
    DJI_NORMAL("dji-normal-no-adb", true),

    /** Qualcomm EDL / 9008 deep-flash mode. */
    EDL_9008("edl-9008", true),

    /** Qualcomm 900E intermediate state (must not be re-entered blindly). */
    QDL_900E("qdl-900e", true),

    /** Any other attached USB device (hub, mouse, phone, ...). */
    OTHER("usb-other", false),
}

/** A USB device snapshot that does not depend on Android classes. */
data class UsbDeviceInfo(
    val vendorId: Int,
    val productId: Int,
    val productName: String = "",
    val serialName: String = "",
    val deviceName: String = "",
    val hasPermission: Boolean = false,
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
    const val PHASE_ABSENT = "absent"
    const val PHASE_MULTIPLE = "multiple"

    const val STATE_ABSENT = "absent"
    const val STATE_OTHER = "usb-other"
    const val STATE_DJI_NORMAL = "dji-normal-no-adb"
    const val STATE_EDL_9008 = "edl-9008"
    const val STATE_QDL_900E = "qdl-900e"

    /** Shown when a target device is present but USB access is not granted yet. */
    const val PERMISSION_HINT = "请在系统弹窗允许访问 USB 设备"

    fun classify(vendorId: Int, productId: Int): UsbKind = when {
        vendorId == DJI_VENDOR_ID && productId == DJI_PRODUCT_ID -> UsbKind.DJI_NORMAL
        vendorId == QUALCOMM_VENDOR_ID && productId == EDL_PRODUCT_ID -> UsbKind.EDL_9008
        vendorId == QUALCOMM_VENDOR_ID && productId == QDL_PRODUCT_ID -> UsbKind.QDL_900E
        else -> UsbKind.OTHER
    }

    fun isTarget(vendorId: Int, productId: Int): Boolean = classify(vendorId, productId).isTarget

    /**
     * 9008 devices may or may not expose an iSerial; `deviceName` is the
     * fallback so the page can still show a stable identity.
     */
    fun serialFor(device: UsbDeviceInfo): String =
        device.serialName.ifBlank { device.deviceName }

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
        val classified = devices.map { device -> device to classify(device.vendorId, device.productId) }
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
            else -> PHASE_ORDINARY
        }
        val state = firstKind.state
        val serial = if (!multiple && firstKind == UsbKind.EDL_9008) {
            serialFor(targets.first().first)
        } else {
            ""
        }
        val baseMessage = when {
            multiple -> "检测到多台目标设备（普通 USB / 9008）；请只连接一台相机。"
            state == STATE_EDL_9008 -> "9008/EDL 已连接；可执行只读读取（GPT/ABL/devinfo 备份），不会写入任何分区。"
            state == STATE_QDL_900E -> "相机停在 900e 中间态；请重新进入 9008。"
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
}
