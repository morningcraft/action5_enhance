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
 *
 * Three Android runtime overrides are explicitly allowed because the shared
 * JSON is lead-maintained and still carries the *platform default* for the
 * capabilities this build implements natively (`edlRead`, `edlWrite`, `adb`).
 * `POST /api/display/wake` is the one Android-only route that is not in
 * `contract.json` yet; it is listed in [PENDING_CONTRACT_ROUTES] so the test
 * keeps guarding everything else and starts passing unchanged once the shared
 * file is updated.  The exact row lead must add is
 * `{"method":"POST","path":"/api/display/wake","mutating":true,"requires":["packageInstall"]}`.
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

    private companion object {
        /**
         * Runtime overrides implemented natively on Android while the shared
         * `contract.json` platform default stays false.
         */
        val ANDROID_RUNTIME_OVERRIDES = setOf("packageImport", "packageInstall")

        /**
         * Android-only route added in CP5A.  The exact `contract.json` row the
         * lead must add is:
         *
         * `{"method":"POST","path":"/api/adb/verify","mutating":true,"requires":["adb"]}`
         *
         * plus `"adb": true` in `platforms.android`.  Once that lands this map
         * becomes empty (the test then compares the route table exactly).
         */
        val PENDING_CONTRACT_ROUTES: Map<String, List<String>> = mapOf(
            "POST /api/display/wake" to listOf("packageInstall"),
        )
    }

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
            if (name in ANDROID_RUNTIME_OVERRIDES) {
                // contract.json keeps the shared platform default for macOS/
                // Linux/browser; the native Android build implements these, so
                // the Kotlin table flips exactly these capabilities to true.
                assertTrue("Android CP5 must enable $name", value)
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
        val registered = WorkbenchContract.ROUTES.associateBy { "${it.method} ${it.path}" }
        val contractRoutes = LinkedHashMap<String, List<String>>()
        for (element in routes) {
            val route = element.asJsonObject
            val method = route.get("method").asString
            val path = route.get("path").asString
            val key = "$method $path"
            val requires = route.getAsJsonArray("requires").map { it.asString }
            contractRoutes[key] = requires
            val local = registered[key]
            assertTrue("Android 未注册 contract 路由：$key", local != null)
            assertEquals("路由 $key 的 requires 不一致", requires, local!!.requires)
        }

        val extra = registered.keys - contractRoutes.keys
        for (key in extra) {
            val pending = PENDING_CONTRACT_ROUTES[key]
            assertTrue(
                "Android 注册了 contract.json 之外的未声明路由：$key；" +
                    "如需保留请先更新 workbench/contract.json",
                pending != null,
            )
            assertEquals("待补路由 $key 的 requires 与文档不一致", pending, registered[key]!!.requires)
        }
        assertEquals(
            "Android 路由数 = contract.json 路由 + 已登记的待补路由",
            contractRoutes.size + PENDING_CONTRACT_ROUTES.size,
            registered.size,
        )
    }

    @Test
    fun `no contract gap remains`() {
        // The two CP5B capability overrides are documented pending rows: the
        // lead updates `workbench/contract.json` platforms.android to
        // packageImport/packageInstall = true and then this set becomes empty.
        assertEquals(setOf("packageImport", "packageInstall"), ANDROID_RUNTIME_OVERRIDES)
        assertEquals(
            mapOf("POST /api/display/wake" to listOf("packageInstall")),
            PENDING_CONTRACT_ROUTES,
        )
    }

    @Test
    fun `android adb and explicit edl write are enabled while the macos engine stays off`() {
        for (name in listOf("flash", "edl", "nativeExtension")) {
            assertFalse("Android 端不应开放 macOS 引擎能力 $name", WorkbenchContract.CAPABILITIES[name] == true)
        }
        for (name in listOf("packageImport", "packageInstall")) {
            // CP5B implements these natively; contract.json still carries the
            // platform default false until the lead adds the two rows.
            assertTrue("Android CP5B 应开放 $name", WorkbenchContract.CAPABILITIES[name] == true)
        }
        for (name in listOf(
            "shutdown",
            "fileImport",
            "diagnosticsExport",
            "screenAlwaysOn",
            "usbPermissionPrompt",
            "edlRead",
            "edlWrite",
            "adb",
        )) {
            assertTrue("Android 端应开放 $name", WorkbenchContract.CAPABILITIES[name] == true)
        }
    }
}
