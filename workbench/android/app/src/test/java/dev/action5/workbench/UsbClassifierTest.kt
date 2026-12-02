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
        product: String = "Action 5 Pro",
        interfaces: List<UsbInterfaceInfo> = emptyList(),
    ) = UsbDeviceInfo(
        vendorId = vendorId,
        productId = productId,
        productName = product,
        serialName = serial,
        deviceName = name,
        hasPermission = granted,
        interfaces = interfaces,
    )

    /** The rooted camera composite: DJI private port(s) plus the ADB function. */
    private val adbInterfaces = listOf(
        UsbInterfaceInfo(0, 0xFF, 0xFF, 0x30),
        UsbInterfaceInfo(1, 0xFF, 0x42, 0x01),
    )

    /** Non-rooted DJI private interfaces: FF/FF/30 and FF/43/01, never FF/42/01. */
    private val privateDjiInterfaces = listOf(
        UsbInterfaceInfo(0, 0xFF, 0xFF, 0x30),
        UsbInterfaceInfo(1, 0xFF, 0x43, 0x01),
        UsbInterfaceInfo(2, 0xFF, 0x43, 0x01),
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
        val status = UsbClassifier.evaluate(listOf(device(0x2CA3, 0x0025, serial = "4567CDEF")))
        assertEquals("dji-normal-no-adb", status.state)
        assertEquals("ordinary", status.phase)
        assertEquals("", status.serial)
        assertEquals("", status.authorizationHint)
        assertFalse(status.multiple)
    }

    @Test
    fun `9008 uses the serial name and falls back to the device name`() {
        val withSerial = UsbClassifier.evaluate(
            listOf(device(0x05C6, 0x9008, serial = "0123ABCD", name = "/dev/bus/usb/001/002")),
        )
        assertEquals("edl-9008", withSerial.state)
        assertEquals("edl", withSerial.phase)
        assertEquals("0123ABCD", withSerial.serial)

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
                device(0x2CA3, 0x0025, serial = "4567CDEF"),
                device(0x05C6, 0x9008, serial = "0123ABCD"),
            ),
        )
        assertEquals("multiple", status.phase)
        assertTrue(status.multiple)
        assertEquals("", status.serial)
        assertTrue(status.message.contains("多台"))
    }

    @Test
    fun `a dji composite with the adb interface is root adb ready`() {
        val status = UsbClassifier.evaluate(
            listOf(
                device(
                    vendorId = 0x2CA3,
                    productId = 0x0025,
                    product = "qcs8550_ac204_SN:0123ABCD",
                    interfaces = adbInterfaces,
                ),
            ),
        )
        assertEquals("adb-ready", status.state)
        assertEquals("root_adb", status.phase)
        assertEquals("0123ABCD", status.serial)
        assertTrue(status.message.contains("Root ADB"))
        assertEquals("", status.authorizationHint)
        assertFalse(status.multiple)
    }

    @Test
    fun `a plain dji private port is never mistaken for root adb`() {
        val status = UsbClassifier.evaluate(
            listOf(
                device(
                    vendorId = 0x2CA3,
                    productId = 0x0025,
                    product = "OsmoAction5pro_SN:4567CDEF",
                    interfaces = privateDjiInterfaces,
                ),
            ),
        )
        assertEquals("dji-normal-no-adb", status.state)
        assertEquals("ordinary", status.phase)
        assertEquals("", status.serial)
        assertFalse(status.message.contains("Root"))
    }

    @Test
    fun `a qualcomm gadget with the adb interface is root adb ready`() {
        val status = UsbClassifier.evaluate(
            listOf(
                device(
                    vendorId = 0x05C6,
                    productId = 0x901D,
                    name = "/dev/bus/usb/001/004",
                    product = "qcs8550_ac204",
                    interfaces = adbInterfaces,
                ),
            ),
        )
        assertEquals("adb-ready", status.state)
        assertEquals("root_adb", status.phase)
        assertEquals("/dev/bus/usb/001/004", status.serial)
    }

    @Test
    fun `an adb interface on an unrelated vendor is not a target`() {
        val status = UsbClassifier.evaluate(
            listOf(
                device(
                    vendorId = 0x18D1,
                    productId = 0x4EE7,
                    interfaces = listOf(UsbInterfaceInfo(0, 0xFF, 0x42, 0x01)),
                ),
            ),
        )
        assertEquals("usb-other", status.state)
        assertEquals("absent", status.phase)
        assertFalse(UsbClassifier.isAdbCandidate(
            device(vendorId = 0x18D1, productId = 0x4EE7, interfaces = adbInterfaces),
        ))
    }

    @Test
    fun `unauthorized root adb is still detected and asks for permission`() {
        val status = UsbClassifier.evaluate(
            listOf(
                device(
                    vendorId = 0x2CA3,
                    productId = 0x0025,
                    granted = false,
                    product = "qcs8550_ac204_SN:0123ABCD",
                    interfaces = adbInterfaces,
                ),
            ),
        )
        assertEquals("adb-ready", status.state)
        assertEquals("root_adb", status.phase)
        assertEquals(UsbClassifier.PERMISSION_HINT, status.message)
        assertEquals(UsbClassifier.PERMISSION_HINT, status.authorizationHint)
    }

    @Test
    fun `root adb plus edl is multiple and claims no serial`() {
        val status = UsbClassifier.evaluate(
            listOf(
                device(
                    vendorId = 0x2CA3,
                    productId = 0x0025,
                    product = "qcs8550_ac204_SN:0123ABCD",
                    interfaces = adbInterfaces,
                ),
                device(vendorId = 0x05C6, productId = 0x9008, serial = "0123ABCD"),
            ),
        )
        assertEquals("multiple", status.phase)
        assertTrue(status.multiple)
        assertEquals("", status.serial)
    }

    @Test
    fun `adb serial prefers the product sn and falls back to the usb serial`() {
        assertEquals(
            "0123ABCD",
            UsbClassifier.serialForAdb(
                device(
                    vendorId = 0x2CA3,
                    productId = 0x0025,
                    product = "something_SN:0799ff23",
                    serial = "123456789ABCDEF",
                    interfaces = adbInterfaces,
                ),
            ),
        )
        assertEquals(
            "123456789ABCDEF",
            UsbClassifier.serialForAdb(
                device(
                    vendorId = 0x2CA3,
                    productId = 0x0025,
                    product = "no serial here",
                    serial = "123456789ABCDEF",
                    interfaces = adbInterfaces,
                ),
            ),
        )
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
