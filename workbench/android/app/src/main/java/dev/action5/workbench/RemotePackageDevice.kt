package dev.action5.workbench

import java.nio.charset.StandardCharsets
import java.security.MessageDigest
import java.security.SecureRandom

/**
 * Remote package protocol against a rooted camera over native USB ADB.
 *
 * This is the Android counterpart of `workbench/device_host.py` +
 * `foundation/host/workbench_device.py`: the exact same camera-side support
 * files are staged into `/data/local/a5-workbench-protocol2/run-<token>`,
 * verified with `sha256sum`, and executed by `systemd-run`; the result is read
 * back from the unit's one `receipt.json`.  No shell command is built from HTTP
 * input: only fixed paths, a generated hex token, the packaged profile id and
 * the fixed support-file names appear on the command line.  Package names,
 * actions, versions and history travel inside `request.json`.
 *
 * The actual USB/ADB access is abstracted as [ShellTransport] so the staging,
 * digest verification, receipt polling and JSON validation run in plain JVM
 * tests.
 */
interface ShellTransport {
    fun shell(command: String, timeoutMs: Int): AdbShellResult

    /** Upload one file to an absolute device path; throws [AdbException]. */
    fun push(remotePath: String, data: ByteArray)
}

/** One `POST /api/...` package failure with the HTTP status the route uses. */
class PackageException(
    val status: Int,
    val code: String,
    message: String,
) : Exception(message)

/** Result of the camera-side state script (`DeviceHost.state` shape). */
data class DeviceState(
    val installed: Map<String, String>,
    val pending: Boolean,
    val engineeringEnabled: Boolean,
    val dataTotalBytes: Long,
    val dataFreeBytes: Long,
    val dataFreeInodes: Long,
    val dataInstalledBytes: Long,
    val dataRecoveryTempBytes: Long,
    val kernel: String,
    val architecture: String,
)

/** The packaged camera profile (`foundation/runtime/profile.json`). */
data class TargetProfile(
    val id: String,
    val model: String,
    val kernel: String,
    val architecture: String,
) {
    companion object {
        private val ID_PATTERN = Regex("^[A-Za-z0-9._-]{1,128}$")

        fun parse(bytes: ByteArray): TargetProfile {
            val parsed = JsonParser.parse(bytes.toString(StandardCharsets.UTF_8))
                as? JsonValue.Obj
                ?: throw PackageException(500, "asset_invalid", "APK 内 target-profile.json 不是 JSON 对象。")
            fun text(name: String): String =
                (parsed.values[name] as? JsonValue.Str)?.value
                    ?: throw PackageException(500, "asset_invalid", "APK 内 target-profile.json 缺少 $name。")
            val id = text("id")
            if (!ID_PATTERN.matches(id)) {
                throw PackageException(500, "asset_invalid", "APK 内 target-profile.json 的 id 无效。")
            }
            return TargetProfile(
                id = id,
                model = text("model"),
                kernel = text("kernel"),
                architecture = text("architecture"),
            )
        }
    }
}

/** The fixed camera-side support payload packaged into the APK by `build.sh`. */
class SupportAssets(
    val files: Map<String, ByteArray>,
    val profileBytes: ByteArray,
    val warmLaunch: ByteArray,
    val warmLibrary: ByteArray,
    val stateScript: ByteArray = RemoteProtocol.STATE_SCRIPT.toByteArray(StandardCharsets.UTF_8),
) {
    fun validate() {
        val missing = RemoteProtocol.SUPPORT_FILES.filter { files[it] == null }
        if (missing.isNotEmpty()) {
            throw PackageException(
                500,
                "asset_invalid",
                "APK 内缺少相机侧支持文件：${missing.joinToString(", ")}",
            )
        }
        if (profileBytes.isEmpty() || warmLaunch.isEmpty() || warmLibrary.isEmpty()) {
            throw PackageException(500, "asset_invalid", "APK 内相机侧支持资产为空。")
        }
    }
}

/**
 * One remote operation protocol implementation.
 *
 * A [RemotePackageDevice] is bound to one open ADB session; the HTTP layer
 * opens/closes it per request (see `PackageService`).
 */
class RemotePackageDevice(
    private val transport: ShellTransport,
    private val profile: TargetProfile,
    private val support: SupportAssets,
) {
    /** Cached state for `/api/state` (the HTTP layer decides when to refresh). */
    fun state(): DeviceState {
        ensureStageDirectory(RemoteProtocol.STAGE_HOST)
        transport.push("${RemoteProtocol.STAGE_HOST}/${RemoteProtocol.STATE_SCRIPT_NAME}", support.stateScript)
        val command = RemoteProtocol.stateCommand(profile)
        val result = transport.shell(command, STATE_TIMEOUT_MS)
        val text = result.stdout.trim()
        if (result.timedOut) {
            throw PackageException(409, "adb_timeout", "读取扩展包状态超时；请确认相机仍连接后重试。")
        }
        if (text.isEmpty()) {
            val detail = (result.stderr.ifEmpty { result.stdout }).trim().take(400)
            throw PackageException(
                400,
                "state_failed",
                "无法读取扩展包状态${if (detail.isEmpty()) "。" else "：$detail"}",
            )
        }
        val parsed = JsonParser.parse(text) as? JsonValue.Obj
            ?: throw PackageException(400, "state_failed", "扩展包状态不是有效 JSON：${text.take(300)}")
        fun long(name: String): Long = when (val value = parsed.values[name]) {
            is JsonValue.Num -> value.value.toLong()
            else -> throw PackageException(400, "state_failed", "扩展包状态缺少 $name。")
        }
        val installed = LinkedHashMap<String, String>()
        val packages = parsed.values["installed"] as? JsonValue.Obj
            ?: throw PackageException(400, "state_failed", "扩展包状态缺少 installed。")
        for ((id, value) in packages.values) {
            installed[id] = (value as? JsonValue.Str)?.value
                ?: throw PackageException(400, "state_failed", "扩展包状态 installed.$id 不是字符串。")
        }
        val kernel = (parsed.values["kernel"] as? JsonValue.Str)?.value.orEmpty()
        val architecture = (parsed.values["architecture"] as? JsonValue.Str)?.value.orEmpty()
        if (kernel != profile.kernel || architecture != profile.architecture) {
            throw PackageException(
                400,
                "profile_mismatch",
                "相机固件与工作台 profile 不一致（kernel=$kernel arch=$architecture）。",
            )
        }
        return DeviceState(
            installed = installed,
            pending = (parsed.values["pending"] as? JsonValue.Bool)?.value ?: false,
            engineeringEnabled = (parsed.values["engineeringEnabled"] as? JsonValue.Bool)?.value ?: false,
            dataTotalBytes = long("data_total_bytes"),
            dataFreeBytes = long("data_free_bytes"),
            dataFreeInodes = long("data_free_inodes"),
            dataInstalledBytes = long("data_installed_bytes"),
            dataRecoveryTempBytes = long("data_recovery_temp_bytes"),
            kernel = kernel,
            architecture = architecture,
        )
    }

    /** Read the rollback target/history for [packages] from the camera journals. */
    fun rollbackPlan(packages: List<String>, expected: Map<String, String>): JsonValue {
        val result = operation(
            action = "rollback-plan",
            expected = expected,
            packages = packages,
        )
        val obj = result as? JsonValue.Obj
            ?: throw PackageException(400, "rollback_plan_failed", "相机返回的回退方案不是对象。")
        fun versionMap(name: String): Map<String, String> {
            val values = obj.values[name] as? JsonValue.Obj
                ?: throw PackageException(400, "rollback_plan_failed", "回退方案缺少 $name。")
            return LinkedHashMap<String, String>().apply {
                for ((id, version) in values.values) {
                    put(id, (version as? JsonValue.Str)?.value ?: "")
                }
            }
        }
        val before = versionMap("before")
        if (before != expected) {
            throw PackageException(409, "state_changed", "已安装版本在读取回退方案时发生变化，请重新读取状态。")
        }
        return jsonObject(
            linkedMapOf(
                "before" to json(before),
                "after" to json(versionMap("after")),
                "history" to json(versionMap("history")),
            ),
        )
    }

    /**
     * Stage support files plus the optional package archives, run the camera
     * lifecycle unit and return `receipt.result`.
     *
     * @param enabled engineering toggle value (`action == "engineering"` only).
     * @param history rollback history map from [rollbackPlan].
     */
    fun operation(
        action: String,
        expected: Map<String, String>,
        packages: List<String> = emptyList(),
        archives: List<ByteArray> = emptyList(),
        enabled: Boolean? = null,
        history: Map<String, String>? = null,
    ): JsonValue {
        require(action in RemoteProtocol.ACTIONS) { "unknown package action" }
        val token = RemoteProtocol.newToken()
        val stage = "${RemoteProtocol.STAGE}/run-$token"
        val stageCommand = transport.shell(
            "mkdir -p $stage && chmod 700 ${RemoteProtocol.STAGE} $stage",
            PREPARE_TIMEOUT_MS,
        )
        if (stageCommand.exitCode != 0 && stageCommand.exitCode != null) {
            val detail = (stageCommand.stderr.ifEmpty { stageCommand.stdout }).trim().take(300)
            throw PackageException(
                400,
                "stage_failed",
                "无法创建相机侧暂存目录${if (detail.isEmpty()) "。" else "：$detail"}",
            )
        }
        if (stageCommand.timedOut) {
            throw PackageException(409, "adb_timeout", "创建相机侧暂存目录超时。")
        }

        val staged = LinkedHashMap<String, ByteArray>()
        for ((name, bytes) in support.files) staged[name] = bytes
        staged["target-profile.json"] = support.profileBytes
        staged["warm_launch.py"] = support.warmLaunch
        staged["liba5_warm_reload.so"] = support.warmLibrary
        staged[RemoteProtocol.REQUEST_NAME] = RemoteProtocol.requestJson(
            action = action,
            expected = expected,
            packages = packages,
            enabled = enabled,
            history = history,
        ).toByteArray(StandardCharsets.UTF_8)
        archives.forEachIndexed { index, bytes -> staged["package-$index.tar.gz"] = bytes }

        for ((name, bytes) in staged) {
            transport.push("$stage/$name", bytes)
        }
        val digestCommand = staged.keys.joinToString(" ") { "$stage/$it" }
        val digestResult = transport.shell("sha256sum $digestCommand", PREPARE_TIMEOUT_MS)
        if (digestResult.exitCode == null || digestResult.exitCode != 0) {
            val detail = (digestResult.stderr.ifEmpty { digestResult.stdout }).trim().take(300)
            throw PackageException(400, "stage_verify_failed", "无法校验相机侧暂存文件：$detail")
        }
        val observed = RemoteProtocol.parseSha256(digestResult.stdout)
        for ((name, bytes) in staged) {
            val expectedDigest = sha256Hex(bytes)
            if (observed["$stage/$name"] != expectedDigest) {
                throw PackageException(
                    400,
                    "stage_verify_failed",
                    "暂存文件 $name 的 SHA-256 与主机不一致（设备可能截断或连接已中断）。",
                )
            }
        }

        val run = transport.shell(RemoteProtocol.systemdRunCommand(token, stage), LAUNCH_TIMEOUT_MS)
        if (run.exitCode == 127) {
            throw PackageException(400, "systemd_run_unavailable", "相机上没有 systemd-run，无法执行包操作。")
        }
        if (run.timedOut) {
            // The camera-side unit can outlive this shell; the receipt poll below
            // is authoritative, exactly like the macOS DeviceHost.operation.
        }

        val deadline = System.currentTimeMillis() + RECEIPT_WAIT_MS
        var lastProblem = "等待相机回执超时（190 秒）。"
        while (System.currentTimeMillis() < deadline) {
            val cat = try {
                transport.shell("cat $stage/${RemoteProtocol.RECEIPT_NAME}", CAT_TIMEOUT_MS)
            } catch (error: AdbException) {
                lastProblem = "相机连接中断：${error.message}"
                Thread.sleep(RECEIPT_POLL_MS)
                continue
            }
            if (cat.timedOut) {
                Thread.sleep(RECEIPT_POLL_MS)
                continue
            }
            val text = cat.stdout.trim()
            if (text.isEmpty()) {
                val detail = cat.stderr.trim()
                if (detail.isNotEmpty()) lastProblem = "读取相机回执失败：${detail.take(300)}"
                Thread.sleep(RECEIPT_POLL_MS)
                continue
            }
            val parsed = JsonParser.parse(text) as? JsonValue.Obj
            if (parsed == null) {
                lastProblem = "相机回执不是有效 JSON。"
                Thread.sleep(RECEIPT_POLL_MS)
                continue
            }
            val ok = (parsed.values["ok"] as? JsonValue.Bool)?.value
                ?: throw PackageException(400, "receipt_invalid", "相机回执缺少 ok 字段。")
            if (!ok) {
                val error = (parsed.values["error"] as? JsonValue.Str)?.value.orEmpty()
                throw PackageException(400, "device_operation_failed", error.ifEmpty { "相机端包操作失败。" })
            }
            return parsed.values["result"]
                ?: throw PackageException(400, "receipt_invalid", "相机回执缺少 result 字段。")
        }
        throw PackageException(
            400,
            "receipt_timeout",
            "$lastProblem 请确认相机仍连接；若中断，请先执行“恢复中断操作”。",
        )
    }

    /**
     * Verify the ADB shell really is the engineering Root shell before any
     * package work.  The state script also checks `geteuid() == 0`; this earlier
     * check turns an authorization gap into a readable 409 instead of a late
     * staging failure.
     */
    fun ensureRoot() {
        val result = transport.shell(AdbRootVerification.CMD_ID, PREPARE_TIMEOUT_MS)
        if (result.timedOut) {
            throw PackageException(409, "adb_timeout", "读取相机 shell 超时；请重新插拔相机 USB 后重试。")
        }
        if (!Regex("""(^|\s)uid=0\(root\)""").containsMatchIn(result.stdout.trim())) {
            throw PackageException(
                409,
                "root_required",
                "相机 ADB shell 不是 Root（id 输出：${result.stdout.trim().take(160)}）；" +
                    "扩展包操作需要 engineering Root ADB。",
            )
        }
    }

    private fun ensureStageDirectory(path: String) {
        val prepare = transport.shell(
            "mkdir -p $path && chmod 700 ${RemoteProtocol.STAGE} $path",
            PREPARE_TIMEOUT_MS,
        )
        if (prepare.timedOut || (prepare.exitCode != null && prepare.exitCode != 0)) {
            throw PackageException(400, "stage_failed", "无法创建相机侧状态目录。")
        }
    }

    private companion object {
        const val PREPARE_TIMEOUT_MS = 30_000
        const val STATE_TIMEOUT_MS = 30_000
        const val LAUNCH_TIMEOUT_MS = 30_000
        const val CAT_TIMEOUT_MS = 6_000
        const val RECEIPT_WAIT_MS = 190_000L
        const val RECEIPT_POLL_MS = 1_500L

        fun sha256Hex(bytes: ByteArray): String =
            MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") {
                "%02x".format(it.toInt() and 0xFF)
            }
    }
}

/** Fixed protocol constants, command builders and JSON shapes. */
object RemoteProtocol {
    const val STAGE = "/data/local/a5-workbench-protocol2"
    const val STAGE_HOST = "$STAGE/host"
    const val STATE_SCRIPT_NAME = "a5_state.py"
    const val REQUEST_NAME = "request.json"
    const val RECEIPT_NAME = "receipt.json"

    /** Camera side of `DeviceHost.SUPPORT`, byte-for-byte from the APK assets. */
    val SUPPORT_FILES = listOf(
        "camera_lifecycle.py",
        "file_transaction.py",
        "lifecycle.py",
        "packages.py",
        "device_services.py",
        "workbench_device.py",
        "warm_reload.py",
    )

    val ACTIONS = setOf("install", "uninstall", "rollback", "engineering", "recover", "rollback-plan")

    private val PROFILE_PATTERN = Regex("^[A-Za-z0-9._-]{1,128}$")

    /** True when an argument may be embedded in a fixed shell command verbatim. */
    fun safeArgument(value: String): Boolean = PROFILE_PATTERN.matches(value)

    fun stateCommand(profile: TargetProfile): String {
        if (!safeArgument(profile.id)) {
            throw PackageException(500, "asset_invalid", "target-profile.json 的 profile id 含有不安全字符。")
        }
        return "/usr/bin/python3 -B $STAGE_HOST/$STATE_SCRIPT_NAME /data/local/a5-2x ${profile.id} $STAGE"
    }

    fun systemdRunCommand(token: String, stage: String): String =
        "systemd-run --no-block --collect --unit=a5-workbench-$token " +
            "--property=RuntimeMaxSec=180s /usr/bin/python3 -B $stage/workbench_device.py"

    /** Parse `sha256sum <files…>` output into an absolute path -> digest map. */
    fun parseSha256(output: String): Map<String, String> {
        val result = LinkedHashMap<String, String>()
        for (line in output.lineSequence()) {
            val trimmed = line.trim()
            if (trimmed.isEmpty()) continue
            val fields = trimmed.split(Regex("\\s+"), limit = 2)
            if (fields.size != 2 || fields[0].length != 64) continue
            if (fields[0].any { it !in "0123456789abcdef" }) continue
            result[fields[1].trim()] = fields[0]
        }
        return result
    }

    fun requestJson(
        action: String,
        expected: Map<String, String>,
        packages: List<String>,
        enabled: Boolean?,
        history: Map<String, String>?,
    ): String = jsonObject(
        linkedMapOf(
            "action" to action,
            "expected" to expected,
            "packages" to packages,
            "enabled" to enabled,
            "history" to history,
        ),
    ).render()

    private const val UPLOAD_CODE =
        "import base64,sys;open(sys.argv[1],sys.argv[3]).write(base64.b64decode(sys.argv[2]))"

    /**
     * One chunked upload shell command.
     *
     * `sys.argv` values are single-quote shell-quoted (the path and code are
     * internal constants, the base64 payload only contains `A-Za-z0-9+/=`).
     */
    fun uploadChunkCommand(remotePath: String, chunk: ByteArray, mode: String): String {
        val base64 = java.util.Base64.getEncoder().encodeToString(chunk)
        return "/usr/bin/python3 -B -c ${shellQuote(UPLOAD_CODE)} " +
            "${shellQuote(remotePath)} $base64 ${shellQuote(mode)}"
    }

    /** POSIX single-quote one argument (paths/constants only). */
    fun shellQuote(value: String): String = "'" + value.replace("'", "'\\''") + "'"

    fun newToken(): String {
        val bytes = ByteArray(8)
        SecureRandom().nextBytes(bytes)
        return bytes.joinToString("") { "%02x".format(it.toInt() and 0xFF) }
    }

    /**
     * Camera-side state script: the exact snippet `DeviceHost.state` runs
     * (`workbench/device_host.py`), taking BASE / PROFILE / STAGE as arguments.
     * It is read-only: `statvfs`, the package marker, package file sizes and the
     * devtools-ui preference file.  It fails when the shell is not Root.
     */
    val STATE_SCRIPT: String = """
import json,os,sys
from pathlib import Path
base=Path(sys.argv[1]); stage=Path(sys.argv[3])
if os.geteuid()!=0: raise RuntimeError("Root ADB is required")
vfs=os.statvfs('/data')
if min(vfs.f_frsize,vfs.f_blocks,vfs.f_bavail,vfs.f_favail)<0: raise RuntimeError("/data storage counters are unavailable")
state=base/'active-packages.json'
data=json.loads(state.read_bytes()) if state.is_file() else {}
if data and (data.get("protocol"),data.get("profile"))!=(2,sys.argv[2]):
    raise RuntimeError("Unsupported installed package state")
if not data and (base/'installed.enabled').exists():
    raise RuntimeError("Earlier extension detected; package review requires a clean protocol 2 target")
owned_bytes=0
for pkg in data.get('packages',{}).values():
 for row in pkg.get('files',[]):
  name=Path(row['path'])
  if name.is_absolute() or '..' in name.parts:raise RuntimeError('invalid installed ownership')
  item=Path('/')/name
  if item.is_file() and not item.is_symlink():owned_bytes+=item.stat().st_size
recovery_temp=0
pending_dir=stage/'journal/pending'
if pending_dir.exists() and not pending_dir.is_symlink():
 for snapshot in pending_dir.iterdir():
  if snapshot.is_file() and not snapshot.is_symlink() and snapshot.suffix in ('.before','.after'):recovery_temp=max(recovery_temp,snapshot.stat().st_size)
prefs=base/'devtools-ui/show-engineering-ui'
print(json.dumps({"installed":{k:v["version"] for k,v in data.get("packages",{}).items()},
                  "data_recovery_temp_bytes":recovery_temp,"data_installed_bytes":owned_bytes,"engineeringEnabled":prefs.is_file() and not prefs.is_symlink() and prefs.read_bytes()==b"1\n",
                  "pending":(stage/"journal/pending").exists(),
                  "data_total_bytes":vfs.f_frsize*vfs.f_blocks,"data_free_bytes":vfs.f_frsize*vfs.f_bavail,
                  "data_free_inodes":vfs.f_favail,
                  "kernel":os.uname().release,"architecture":os.uname().machine}))
""".trimIndent()

    /** True when [RemoteProtocol.stateCommand] can run this profile safely. */
    fun profileArgumentSafe(profile: TargetProfile): Boolean = safeArgument(profile.id)
}
