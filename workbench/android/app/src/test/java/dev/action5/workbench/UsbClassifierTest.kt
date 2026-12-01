package dev.action5.workbench

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * JVM tests for the pure USB classification rules.
 *
 * They run with `gradle testDebugUnitTest` and need no emulator or camera.
 */
class UsbClassifierTest {

    private fun device(
        vendorId: Int,
        productId: Int,
        serial: String = "",
        name: String = "",
        granted: Boolean = true,
    ) = UsbDeviceInfo(
        vendorId = vendorId,
        productId = productId,
        productName = "Action 5 Pro",
        serialName = serial,
        deviceName = name,
        hasPermission = granted,
    )

    @Test
    fun `classifies the three known identities`() {
        assertEquals(UsbKind.DJI_NORMAL, UsbClassifier.classify(0x2CA3, 0x0025))
        assertEquals(UsbKind.EDL_9008, UsbClassifier.classify(0x05C6, 0x9008))
        assertEquals(UsbKind.QDL_900E, UsbClassifier.classify(0x05C6, 0x900E))
        assertEquals(UsbKind.OTHER, UsbClassifier.classify(0x2CA3, 0x0026))
        assertEquals(UsbKind.OTHER, UsbClassifier.classify(0x1234, 0x5678))
        assertTrue(UsbClassifier.isTarget(0x2CA3, 0x0025))
        assertFalse(UsbClassifier.isTarget(0x1234, 0x5678))
    }

    @Test
    fun `no usb device means absent`() {
        val status = UsbClassifier.evaluate(emptyList())
        assertEquals("absent", status.state)
        assertEquals("absent", status.phase)
        assertEquals("", status.serial)
        assertFalse(status.multiple)
    }

    @Test
    fun `other usb devices are not mistaken for the camera`() {
        val status = UsbClassifier.evaluate(listOf(device(0x1234, 0x5678)))
        assertEquals("usb-other", status.state)
        assertEquals("absent", status.phase)
        assertTrue(status.message.isNotEmpty())
        assertFalse(status.multiple)
    }

    @Test
    fun `ordinary dji usb is phase ordinary without a serial claim`() {
        val status = UsbClassifier.evaluate(listOf(device(0x2CA3, 0x0025, serial = "A535E1B8")))
        assertEquals("dji-normal-no-adb", status.state)
        assertEquals("ordinary", status.phase)
        assertEquals("", status.serial)
        assertEquals("", status.authorizationHint)
        assertFalse(status.multiple)
    }

    @Test
    fun `9008 uses the serial name and falls back to the device name`() {
        val withSerial = UsbClassifier.evaluate(
            listOf(device(0x05C6, 0x9008, serial = "0799FF23", name = "/dev/bus/usb/001/002")),
        )
        assertEquals("edl-9008", withSerial.state)
        assertEquals("edl", withSerial.phase)
        assertEquals("0799FF23", withSerial.serial)

        val withoutSerial = UsbClassifier.evaluate(
            listOf(device(0x05C6, 0x9008, name = "/dev/bus/usb/001/003")),
        )
        assertEquals("/dev/bus/usb/001/003", withoutSerial.serial)
    }

    @Test
    fun `900e is an edl-family intermediate state`() {
        val status = UsbClassifier.evaluate(listOf(device(0x05C6, 0x900E)))
        assertEquals("qdl-900e", status.state)
        assertEquals("edl", status.phase)
    }

    @Test
    fun `missing usb permission is surfaced in message and hint`() {
        val status = UsbClassifier.evaluate(
            listOf(device(0x2CA3, 0x0025, granted = false)),
        )
        assertEquals("dji-normal-no-adb", status.state)
        assertEquals(UsbClassifier.PERMISSION_HINT, status.message)
        assertEquals(UsbClassifier.PERMISSION_HINT, status.authorizationHint)

        val authorized = UsbClassifier.evaluate(
            listOf(device(0x2CA3, 0x0025, granted = true)),
        )
        assertEquals("", authorized.authorizationHint)
    }

    @Test
    fun `two targets switch the phase to multiple without claiming a serial`() {
        val status = UsbClassifier.evaluate(
            listOf(
                device(0x2CA3, 0x0025, serial = "A535E1B8"),
                device(0x05C6, 0x9008, serial = "0799FF23"),
            ),
        )
        assertEquals("multiple", status.phase)
        assertTrue(status.multiple)
        assertEquals("", status.serial)
        assertTrue(status.message.contains("多台"))
    }

    @Test
    fun `one target plus unrelated usb devices is not multiple`() {
        val status = UsbClassifier.evaluate(
            listOf(
                device(0x2CA3, 0x0025),
                device(0x1234, 0x5678),
            ),
        )
        assertEquals("dji-normal-no-adb", status.state)
        assertEquals("ordinary", status.phase)
        assertFalse(status.multiple)
    }
}
