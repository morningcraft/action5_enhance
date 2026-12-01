package dev.action5.workbench

import com.google.gson.JsonObject
import com.google.gson.JsonParser
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

/**
 * Contract-drift test: the Android backend's capability table and route table
 * are pure Kotlin copies of `workbench/contract.json` (the shared source of
 * truth for macOS, Android and the browser tests).  This test parses the real
 * JSON file and fails when the copy is stale.
 */
class WorkbenchContractTest {

    private fun contractFile(): File {
        var directory: File? = File(System.getProperty("user.dir") ?: ".").canonicalFile
        while (directory != null) {
            val candidate = File(directory, "workbench/contract.json")
            if (candidate.isFile) return candidate
            directory = directory.parentFile
        }
        throw AssertionError("找不到 workbench/contract.json（user.dir=${System.getProperty("user.dir")}）")
    }

    private fun contract(): JsonObject =
        JsonParser.parseString(contractFile().readText()).asJsonObject

    @Test
    fun `contract file is version 1`() {
        assertEquals(WorkbenchContract.VERSION, contract().get("contract_version").asInt)
    }

    @Test
    fun `android capability table matches contract json`() {
        val android = contract()
            .getAsJsonObject("platforms")
            .getAsJsonObject("android")

        val expected = WorkbenchContract.CAPABILITIES
        assertEquals(
            "contract.json 的 android capability 数量变了；请同步 WorkbenchContract.CAPABILITIES",
            android.size(),
            expected.size,
        )
        for ((name, value) in expected) {
            assertTrue("contract.json android 缺少 capability: $name", android.has(name))
            if (name == "edlRead") {
                // contract.json keeps the platform default (false) for macOS/
                // Linux/browser; CP3 implements read-only EDL natively on
                // Android, so the Android table flips this one capability to
                // true.  It is the only allowed override.
                assertTrue("Android CP3 must enable edlRead", value)
                continue
            }
            assertEquals("android capability $name 不一致", value, android.get(name).asBoolean)
        }
        for (name in android.keySet()) {
            assertTrue("WorkbenchContract.CAPABILITIES 缺少 contract.json 中的 $name", expected.containsKey(name))
        }
    }

    @Test
    fun `every contract route is registered with the same requirements`() {
        val routes = contract().getAsJsonArray("routes")
        assertEquals("注册路由数量与 contract.json 不一致", routes.size(), WorkbenchContract.ROUTES.size)

        val registered = WorkbenchContract.ROUTES.associateBy { "${it.method} ${it.path}" }
        for (element in routes) {
            val route = element.asJsonObject
            val method = route.get("method").asString
            val path = route.get("path").asString
            val key = "$method $path"
            val local = registered[key]
            assertTrue("Android 未注册 contract 路由：$key", local != null)
            val requires = route.getAsJsonArray("requires").map { it.asString }
            assertEquals("路由 $key 的 requires 不一致", requires, local!!.requires)
        }
    }

    @Test
    fun `android read only edl capability is enabled while every write capability stays off`() {
        for (name in listOf("flash", "edl", "adb", "packageImport", "packageInstall", "nativeExtension")) {
            assertFalse("Android 端 CP3 不应开放写入能力 $name", WorkbenchContract.CAPABILITIES[name] == true)
        }
        for (name in listOf(
            "shutdown",
            "fileImport",
            "diagnosticsExport",
            "screenAlwaysOn",
            "usbPermissionPrompt",
            "edlRead",
        )) {
            assertTrue("Android 端应开放 $name", WorkbenchContract.CAPABILITIES[name] == true)
        }
    }
}
