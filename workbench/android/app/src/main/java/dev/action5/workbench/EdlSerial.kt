package dev.action5.workbench

import java.util.Locale

/**
 * Extracts the eight-hex-digit Sahara/USB serial from the descriptor strings
 * the camera uses in EDL mode.
 *
 * The hardware-verified host side (`foundation/prep/usb_devices.py`) recognises:
 *
 *  * 9008: `QUSB_BULK_CID:0411_SN:0799FF23`
 *  * normal USB: `OsmoAction5pro_SN:0799FF23`
 *
 * Android may hide the product string until USB permission is granted, so the
 * caller can also fall back to `UsbDevice.getSerialNumber()` when it is exactly
 * eight hex digits.  A missing/placeholder serial simply skips the cross-check;
 * the Sahara serial is still reported in the API response.
 */
object EdlSerial {
    private val QUSB_PRODUCT = Regex("QUSB_BULK_CID:[0-9A-Fa-f]{4}_SN:([0-9A-Fa-f]{8})")
    private val GENERIC_PRODUCT = Regex("(?i)SN:([0-9a-f]{8})\\b")
    private val PLAIN_SERIAL = Regex("^[0-9A-Fa-f]{8}$")

    fun fromProductName(productName: String?): String? {
        val text = productName?.trim().orEmpty()
        if (text.isEmpty()) return null
        QUSB_PRODUCT.find(text)?.let { return it.groupValues[1].uppercase(Locale.US) }
        GENERIC_PRODUCT.find(text)?.let { return it.groupValues[1].uppercase(Locale.US) }
        return null
    }

    fun fromSerialName(serialName: String?): String? {
        val text = serialName?.trim().orEmpty()
        if (text.isEmpty()) return null
        return if (PLAIN_SERIAL.matches(text)) text.uppercase(Locale.US) else null
    }
}
