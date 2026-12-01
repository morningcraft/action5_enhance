package dev.action5.workbench

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test

/** CP5B dependency/planning/token rules (pure; no device, no assets). */
class PackagePlannerTest {

    private val available = mapOf(
        "foundation" to "0.4.2",
        "a5CLI" to "0.4.0",
        "photo-enhance" to "0.4.1",
        "devtools-ui" to "0.4.0",
    )

    @Test
    fun `install adds foundation automatically when a capability needs it`() {
        val (selected, proposed) = PackagePlanner.installTarget(
            installed = emptyMap(),
            selected = listOf("photo-enhance"),
            available = available,
        )
        assertEquals(listOf("foundation", "photo-enhance"), selected)
        assertEquals("0.4.2", proposed["foundation"])
        assertEquals("0.4.1", proposed["photo-enhance"])
    }

    @Test
    fun `install of both default packages succeeds from empty`() {
        val (selected, proposed) = PackagePlanner.installTarget(
            installed = emptyMap(),
            selected = listOf("foundation", "a5CLI"),
            available = available,
        )
        assertEquals(listOf("foundation", "a5CLI"), selected)
        assertEquals(mapOf("foundation" to "0.4.2", "a5CLI" to "0.4.0"), proposed)
    }

    @Test
    fun `install unknown package is rejected`() {
        try {
            PackagePlanner.installTarget(emptyMap(), listOf("mystery"), available)
            fail("未知包应被拒绝")
        } catch (error: PackageException) {
            assertEquals("invalid_selection", error.code)
        }
    }

    @Test
    fun `install not imported capability is rejected`() {
        val partial = available - "photo-enhance"
        try {
            PackagePlanner.installTarget(emptyMap(), listOf("foundation", "photo-enhance"), partial)
            fail("未导入的能力包应被拒绝")
        } catch (error: PackageException) {
            assertEquals("not_imported", error.code)
        }
    }

    @Test
    fun `devtools-ui pulls photo-enhance 0_4_1`() {
        val (selected, proposed) = PackagePlanner.installTarget(
            installed = mapOf("foundation" to "0.4.2", "photo-enhance" to "0.4.0"),
            selected = listOf("devtools-ui"),
            available = available,
        )
        assertTrue("photo-enhance" in selected)
        assertEquals("0.4.1", proposed["photo-enhance"])
    }

    @Test
    fun `uninstall foundation with dependents is rejected`() {
        try {
            PackagePlanner.uninstallTarget(
                mapOf("foundation" to "0.4.2", "a5CLI" to "0.4.0"),
                listOf("foundation"),
            )
            fail("仍有能力包依赖 Foundation")
        } catch (error: PackageException) {
            assertEquals("dependency_failed", error.code)
            assertTrue(error.message.orEmpty().contains("Foundation"))
        }
    }

    @Test
    fun `uninstall all four packages yields empty state`() {
        val installed = mapOf(
            "foundation" to "0.4.2",
            "a5CLI" to "0.4.0",
            "photo-enhance" to "0.4.1",
            "devtools-ui" to "0.4.0",
        )
        val after = PackagePlanner.uninstallTarget(installed, installed.keys.toList())
        assertTrue(after.isEmpty())
    }

    @Test
    fun `dependency error text matches the camera side`() {
        // 0.4.0 Foundation + a5CLI 0.4.0 is the compatible legacy cohort.
        PackagePlanner.checkDependencies(
            mapOf("foundation" to "0.4.0", "a5CLI" to "0.4.0"),
        )
        try {
            PackagePlanner.checkDependencies(
                mapOf("foundation" to "0.3.0", "devtools-ui" to "0.4.0"),
            )
            fail("devtools-ui 需要 foundation >= 0.4.2")
        } catch (error: PackageException) {
            assertEquals(
                "devtools-ui requires Foundation >=0.4.2,<0.5.0",
                error.message,
            )
        }
    }

    @Test
    fun `version tuple parsing rejects malformed versions`() {
        for (version in listOf("", "1", "1.2", "1.2.3.4", "01.2.3", "1.2.x")) {
            try {
                PackagePlanner.versionTuple(version)
                fail("版本 $version 应被拒绝")
            } catch (_: PackageException) {
            }
        }
        assertEquals(Version(0, 5, 2), PackagePlanner.versionTuple("0.5.2"))
        assertTrue(Version(0, 5, 10) > Version(0, 5, 2))
    }

    @Test
    fun `plan token is deterministic and covers action packages and state`() {
        val before = mapOf("foundation" to "0.4.2", "a5CLI" to "0.4.0")
        val after = before + mapOf("photo-enhance" to "0.4.1")
        val fingerprints = mapOf("photo-enhance" to "a".repeat(64))
        val first = PackagePlanner.token("install", listOf("photo-enhance"), before, after, fingerprints, null)
        val second = PackagePlanner.token("install", listOf("photo-enhance"), before, after, fingerprints, null)
        assertEquals(first, second)
        assertTrue(Regex("^[a-f0-9]{64}$").matches(first))
        assertNotEquals(
            first,
            PackagePlanner.token("uninstall", listOf("photo-enhance"), before, after, fingerprints, null),
        )
        assertNotEquals(
            first,
            PackagePlanner.token(
                "install",
                listOf("photo-enhance"),
                before,
                after + mapOf("a5CLI" to "0.4.1"),
                fingerprints,
                null,
            ),
        )
    }

    @Test
    fun `canonical json sorts keys recursively like python sort_keys`() {
        val value = json(
            linkedMapOf(
                "b" to 2,
                "a" to linkedMapOf("z" to listOf(1, true, null), "y" to "text"),
            ),
        )
        assertEquals("""{"a":{"y":"text","z":[1,true,null]},"b":2}""", PackagePlanner.canonicalJson(value))
    }

    @Test
    fun `storage estimate fails closed on pending or full data`() {
        val healthy = DeviceState(
            installed = emptyMap(),
            pending = false,
            engineeringEnabled = false,
            dataTotalBytes = 100L * 1024 * 1024,
            dataFreeBytes = 50L * 1024 * 1024,
            dataFreeInodes = 10_000,
            dataInstalledBytes = 0,
            dataRecoveryTempBytes = 0,
            kernel = "5.15.123-ab602",
            architecture = "aarch64",
        )
        assertTrue(PackagePlanner.estimateStorage(healthy, 300_000, 20).ok)
        assertTrue(
            !PackagePlanner.estimateStorage(healthy.copy(pending = true), 300_000, 20).ok,
        )
        assertTrue(
            !PackagePlanner.estimateStorage(healthy.copy(dataFreeBytes = 1024), 2_000_000, 20).ok,
        )
    }
}
