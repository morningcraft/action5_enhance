package dev.action5.workbench

/**
 * Pure Kotlin copy of the platform-independent Workbench contract tables.
 *
 * `workbench/contract.json` stays the single source of truth; the JVM test
 * [WorkbenchContractTest] parses that file and fails when this table drifts.
 * Keeping the copy here means the Android backend can be reasoned about (and
 * route-gated) without bundling a JSON parser at runtime.
 */
data class ContractRoute(
    val method: String,
    val path: String,
    val requires: List<String>,
)

object WorkbenchContract {
    const val VERSION = 1

    /** `workbench/contract.json` → `platforms.android`. */
    val CAPABILITIES: Map<String, Boolean> = linkedMapOf(
        "flash" to false,
        "edl" to false,
        // CP3: read-only EDL (Sahara + Firehose GPT/ABL/devinfo backup) is
        // implemented natively.  CP4: the explicit minimal-unlock write session
        // (`POST /api/edl/write`) is implemented natively too; `edl` (the
        // macOS-style prepare/unlock/restore engine) stays false.
        "edlRead" to true,
        "edlWrite" to true,
        // CP5: a rooted camera exposes the standard Android ADB interface; the
        // App implements the ADB client natively over USB Host.  CP5A added
        // Root verification; CP5B adds the package lifecycle over the same
        // connection (sync push + fixed remote commands + receipt polling).
        "adb" to true,
        // CP5B: package import (Ed25519-signed capability archives), plan and
        // apply (install/uninstall/rollback against the camera lifecycle), plus
        // the engineering toggle and interrupted-operation recovery.
        "packageImport" to true,
        "packageInstall" to true,
        "nativeExtension" to false,
        "shutdown" to true,
        "fileImport" to true,
        "diagnosticsExport" to true,
        "download" to false,
        // 0.5 online catalog is shared with macOS; the native fetch/import
        // implementation lands in the next Android phase. Keep it false until
        // the route has a real handler, so the UI never exposes a dead button.
        "cloud" to false,
        "clipboard" to false,
        "screenAlwaysOn" to true,
        "usbPermissionPrompt" to true,
    )

    /**
     * Contract v1 route table.  A route stays registered even when this
     * platform cannot serve it: the page then receives a clean
     * `404 capability_unavailable` instead of a missing-route error.
     */
    val ROUTES: List<ContractRoute> = listOf(
        ContractRoute("GET", "/api/capabilities", emptyList()),
        ContractRoute("GET", "/api/state", emptyList()),
        ContractRoute("GET", "/api/prepare", emptyList()),
        ContractRoute("GET", "/api/prepare/usb-state", emptyList()),
        ContractRoute("POST", "/api/prepare/identify", listOf("edl")),
        ContractRoute("POST", "/api/prepare/unlock", listOf("edl")),
        ContractRoute("POST", "/api/prepare/verify-boot", listOf("edl")),
        ContractRoute("POST", "/api/prepare/repair", listOf("edl")),
        ContractRoute("POST", "/api/prepare/restore", listOf("edl")),
        ContractRoute("POST", "/api/prepare/reset", listOf("edl")),
        ContractRoute("POST", "/api/prepare/route", listOf("edl")),
        ContractRoute("POST", "/api/edl/read", listOf("edlRead")),
        ContractRoute("POST", "/api/edl/write", listOf("edlWrite")),
        // Android-only CP5 route.  `workbench/contract.json` is lead-maintained
        // and does not list it yet; the contract drift test treats it as a
        // documented pending route until the shared file is updated.
        ContractRoute("POST", "/api/adb/verify", listOf("adb")),
        ContractRoute("POST", "/api/plan", listOf("packageInstall")),
        ContractRoute("POST", "/api/apply", listOf("packageInstall")),
        ContractRoute("GET", "/api/cloud/status", listOf("cloud")),
        ContractRoute("POST", "/api/cloud/check", listOf("cloud")),
        ContractRoute("POST", "/api/cloud/import", listOf("cloud", "packageImport")),
        ContractRoute("POST", "/api/cloud/clear-cache", listOf("cloud")),
        ContractRoute("POST", "/api/import", listOf("packageImport")),
        ContractRoute("POST", "/api/import-bundled", listOf("packageImport")),
        ContractRoute("POST", "/api/engineering", listOf("packageInstall")),
        ContractRoute("POST", "/api/recover", listOf("packageInstall")),
        // Android-only CP5B route: software display wake (writes the AOD control
        // nodes and raises both panel backlights to max) before a package
        // transaction when the camera is in AOD.  `workbench/contract.json` does
        // not list it yet; the contract drift test treats it as a documented
        // pending row like /api/adb/verify was in CP5A.
        ContractRoute("POST", "/api/display/wake", listOf("packageInstall")),
        ContractRoute("POST", "/api/native-log", listOf("nativeExtension")),
        ContractRoute("POST", "/api/diagnostics", listOf("diagnosticsExport")),
        ContractRoute("POST", "/api/shutdown", listOf("shutdown")),
    )
}
