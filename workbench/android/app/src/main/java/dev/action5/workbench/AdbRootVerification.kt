package dev.action5.workbench

/**
 * Root acceptance for the Action 5 Pro engineering boot.
 *
 * CP4 writes the minimal two-byte `devinfo` unlock + the engineering ABL.  When
 * the camera boots that image the kernel command line must contain
 * `mp_state=engineering` and `androidboot.secure_debug=1`, `adbd` must be
 * running as root, and the three key systemd units must be active.  This file
 * owns that fixed command set and its parsing; nothing here accepts a command
 * from HTTP input.
 *
 * The commands are deliberately read-only: `id`, `/proc/cmdline`,
 * `/proc/sys/kernel/random/boot_id` and `systemctl is-active`.  No write
 * command, no reboot, no package operation.
 */
data class AdbVerifyResult(
    val serial: String,
    val root: Boolean,
    val idOutput: String,
    val cmdline: String,
    val cmdlineOk: Boolean,
    val services: Map<String, String>,
    val bootId: String,
    val timings: Map<String, Long>,
    val authorized: Boolean,
    val deviceBanner: String = "",
) {
    val servicesOk: Boolean get() = services.isNotEmpty() && services.values.all { it == "active" }

    val ok: Boolean get() = root && cmdlineOk && servicesOk && bootId.isNotEmpty()

    /** Human-readable reason when [ok] is false; empty when the checks passed. */
    fun failureReason(): String {
        val problems = ArrayList<String>()
        if (!root) problems += "adb shell id 不是 uid=0(root)"
        if (!cmdlineOk) {
            problems += "内核 cmdline 不同时包含 ${AdbRootVerification.REQUIRED_CMDLINE.joinToString(" / ")}"
        }
        if (!servicesOk) {
            val bad = AdbRootVerification.REQUIRED_SERVICES.filter { services[it] != "active" }
            problems += "关键服务未 active: ${bad.joinToString(", ")}" +
                "（实际: ${services.entries.joinToString(", ") { "${it.key}=${it.value}" }}）"
        }
        if (bootId.isEmpty()) problems += "无法读取 boot_id"
        return problems.joinToString("；")
    }
}

/** What one `POST /api/adb/verify` attempt produced. */
sealed class AdbVerifyOutcome {
    data class Success(val result: AdbVerifyResult) : AdbVerifyOutcome()

    data class Failure(val status: Int, val message: String) : AdbVerifyOutcome()
}

/**
 * Supplies one ADB Root verification to the loopback server.
 *
 * The Android implementation is [AndroidAdbRunner]; JVM tests inject a fake so
 * the HTTP shape and error mapping can be checked without a phone.
 */
fun interface AdbVerifyRunner {
    fun run(): AdbVerifyOutcome
}

object AdbRootVerification {
    /** Fixed, read-only command set.  Never built from HTTP input. */
    const val CMD_ID = "id"
    const val CMD_CMDLINE = "cat /proc/cmdline"
    const val CMD_BOOT_ID = "cat /proc/sys/kernel/random/boot_id"
    const val CMD_SERVICES =
        "for s in dji_system dji_camera3 adbd; do printf \"%s=\" \$s; systemctl is-active \$s 2>/dev/null; done"

    val REQUIRED_CMDLINE = listOf("mp_state=engineering", "androidboot.secure_debug=1")
    val REQUIRED_SERVICES = listOf("dji_system", "dji_camera3", "adbd")

    private val ROOT_PATTERN = Regex("""(^|\s)uid=0\(root\)""")

    /**
     * Run the fixed commands on an already connected ADB client and evaluate
     * the Root acceptance criteria.  Throws [AdbException] when a command
     * times out or the shell transport fails; a *negative* acceptance result is
     * returned as `ok = false` with [AdbVerifyResult.failureReason].
     */
    fun verify(client: AdbClient, serial: String): AdbVerifyResult {
        val shellStarted = System.currentTimeMillis()
        val id = client.shell(CMD_ID)
        val cmdline = client.shell(CMD_CMDLINE)
        val bootId = client.shell(CMD_BOOT_ID)
        val services = client.shell(CMD_SERVICES)
        val shellMillis = System.currentTimeMillis() - shellStarted

        for ((name, result) in listOf(
            CMD_ID to id,
            CMD_CMDLINE to cmdline,
            CMD_BOOT_ID to bootId,
            CMD_SERVICES to services,
        )) {
            if (result.timedOut) {
                throw AdbException("ADB shell 命令超时: $name")
            }
        }

        val idText = id.stdout.trim()
        val cmdlineText = cmdline.stdout.trim()
        val bootIdText = bootId.stdout.trim()
        val serviceStates = parseServices(services.stdout)
        return AdbVerifyResult(
            serial = serial,
            root = ROOT_PATTERN.containsMatchIn(idText),
            idOutput = idText,
            cmdline = cmdlineText,
            cmdlineOk = REQUIRED_CMDLINE.all { cmdlineText.contains(it) },
            services = serviceStates,
            bootId = bootIdText,
            timings = linkedMapOf(
                "connect_ms" to client.connectMillis,
                "shell_ms" to shellMillis,
            ),
            authorized = true,
            deviceBanner = client.deviceBanner,
        )
    }

    /**
     * Parse `for s in …; do printf "%s=" $s; systemctl is-active $s; done`
     * output into an ordered name -> state map.
     *
     * Lines that do not look like `name=state` are ignored.  Missing services
     * are reported as `unknown` so a broken unit list cannot look healthy.
     */
    fun parseServices(output: String): Map<String, String> {
        val states = LinkedHashMap<String, String>()
        for (raw in output.lineSequence()) {
            val line = raw.trim()
            if (line.isEmpty()) continue
            val equals = line.indexOf('=')
            if (equals <= 0) continue
            val name = line.substring(0, equals).trim()
            val state = line.substring(equals + 1).trim()
            if (name !in REQUIRED_SERVICES) continue
            states[name] = state.ifEmpty { "unknown" }
        }
        return LinkedHashMap<String, String>().apply {
            for (name in REQUIRED_SERVICES) put(name, states[name] ?: "unknown")
        }
    }
}
