package dev.action5.workbench

import android.content.Context
import android.util.Log

/**
 * [ShellTransport] over one connected [AdbClient].
 *
 * File staging uses a chunked base64 shell upload instead of the ADB `sync:`
 * service: the camera's engineering `adbd` accepts `sync:` and answers `STAT`,
 * but does not acknowledge `SEND`/`DATA` (verified on 0799FF23 2026-12-02), so
 * the pure [AdbClient.push] implementation is not usable on this target yet.
 * The support payload and capability archives are small (state script ~2 KiB,
 * support ~94 KiB, local-review packages <= 200 KiB), so 2 KiB chunks finish in
 * a few seconds; larger user imports are bounded by the same 16 MiB archive
 * limit and reported honestly if they take too long.
 */
class AdbShellTransport(private val client: AdbClient) : ShellTransport {
    override fun shell(command: String, timeoutMs: Int): AdbShellResult {
        Log.i(TAG, "CP5B shell(${timeoutMs}ms): ${command.take(200)}")
        val result = client.shell(command, timeoutMs)
        Log.i(
            TAG,
            "CP5B shell 完成 exit=${result.exitCode} timedOut=${result.timedOut} " +
                "stdout=${result.stdout.length}B stderr=${result.stderr.take(200)}",
        )
        return result
    }

    override fun push(remotePath: String, data: ByteArray) {
        Log.i(TAG, "CP5B push ${data.size}B -> $remotePath（分块 shell 上传）")
        var offset = 0
        var chunkIndex = 0
        while (offset < data.size || (data.isEmpty() && chunkIndex == 0)) {
            val length = minOf(PUSH_CHUNK_BYTES, data.size - offset)
            val chunk = data.copyOfRange(offset, offset + length)
            val mode = if (chunkIndex == 0) "wb" else "ab"
            val command = RemoteProtocol.uploadChunkCommand(remotePath, chunk, mode)
            val result = client.shell(command, PUSH_CHUNK_TIMEOUT_MS)
            if (result.timedOut || (result.exitCode != null && result.exitCode != 0)) {
                val detail = (result.stderr.ifEmpty { result.stdout }).trim().take(200)
                throw AdbException(
                    "上传 $remotePath 分块 ${chunkIndex + 1} 失败" +
                        "（exit=${result.exitCode} timedOut=${result.timedOut}" +
                        (if (detail.isEmpty()) "）" else "：$detail）"),
                )
            }
            offset += length
            chunkIndex += 1
        }
        Log.i(TAG, "CP5B push 完成 $remotePath（${chunkIndex} 个分块）")
    }

    private companion object {
        const val TAG = "Action5Workbench"
        const val PUSH_CHUNK_BYTES = 2048
        const val PUSH_CHUNK_TIMEOUT_MS = 20_000
    }
}

/**
 * Android implementation of [DeviceConnector]: one ADB session per HTTP request.
 *
 * The connection wait is shorter than the CP5A verification wait because the
 * shared page calls `/api/state` during load; the Root ADB interface is usually
 * already enumerated by then, and a clear `Root ADB` 409 keeps the page in its
 * "wait for camera" state instead of hanging.
 */
class AndroidPackageConnector(
    private val context: Context,
    private val usbMonitor: UsbMonitor,
    private val profile: TargetProfile,
    private val support: SupportAssets,
    private val waitMillis: Long = 8_000,
) : DeviceConnector {
    override fun <T> withDevice(block: (RemotePackageDevice) -> T): T {
        val link = AndroidAdbLink(context, usbMonitor)
        val connection = link.open(waitMillis = waitMillis)
        return connection.use { opened ->
            block(
                RemotePackageDevice(
                    transport = AdbShellTransport(opened.client),
                    profile = profile,
                    support = support,
                ),
            )
        }
    }
}

/**
 * Software display wake for the camera's AOD/off state.
 *
 * A package transaction is refused by the camera-side safety gate while either
 * panel reports `AOD_Status :ON` (`device_services.prepare_idle_aod_exit`).  The
 * operator normally touches the rear screen; this runner performs the same
 * local-only wake without physical access by:
 *  - writing `OFF` to both `display_aod_ctr` control nodes (writable sysfs
 *    status/control, verified on 0799FF23), and
 *  - restoring both panel backlights (`bl_power=0`, `brightness=max`).
 *
 * Commands are fixed constants; no HTTP input reaches the shell.  It never
 * touches the camera media path, a partition or a camera capture API.
 */
class AndroidDisplayWake(
    private val context: Context,
    private val usbMonitor: UsbMonitor,
) : () -> JsonValue {
    override fun invoke(): JsonValue {
        val link = AndroidAdbLink(context, usbMonitor)
        link.open(waitMillis = 8_000).use { connection ->
            val before = connection.client.shell(READ_AOD_COMMAND, 15_000)
            val write = connection.client.shell(WAKE_COMMAND, 20_000)
            if (write.timedOut || (write.exitCode != null && write.exitCode != 0)) {
                val detail = (write.stderr.ifEmpty { write.stdout }).trim().take(200)
                throw AdbException("无法唤醒相机显示：$detail", 400)
            }
            val after = connection.client.shell(READ_AOD_COMMAND, 15_000)
            Log.i(TAG, "CP5B wake: before=${before.stdout.trim()} after=${after.stdout.trim()}")
            return jsonObject(
                linkedMapOf(
                    "ok" to true,
                    "action" to "display-wake",
                    "before" to before.stdout.trim(),
                    "after" to after.stdout.trim(),
                    "backlight" to "max",
                ),
            )
        }
    }

    private companion object {
        const val TAG = "Action5Workbench"
        const val PANELS = "primary secondary"
        const val READ_AOD_COMMAND =
            "for p in $PANELS; do printf \"%s=\" \$p; " +
                "cat /sys/devices/platform/soc/soc:qcom,dsi-display-\$p/ebi_display/display_aod_ctr " +
                "2>/dev/null; done"
        const val WAKE_COMMAND =
            "for p in $PANELS; do echo -n OFF > " +
                "/sys/devices/platform/soc/soc:qcom,dsi-display-\$p/ebi_display/display_aod_ctr; done; " +
                "for b in /sys/class/backlight/*; do max=\$(cat \$b/max_brightness 2>/dev/null); " +
                "[ -n \"\$max\" ] && echo \$max > \$b/brightness; echo 0 > \$b/bl_power; done; " +
                "echo wake-ok"
    }
}

/**
 * Builds the CP5B package service from the APK assets created by `build.sh`.
 *
 * Asset layout (all generated; see `build.sh`):
 * `assets/a5-host/<camera-side support>.py`, `target-profile.json`,
 * `warm_launch.py`, `liba5_warm_reload.so`, `release-public.pem`;
 * `assets/a5-packages/build.json`, the default `foundation`/`a5CLI` archives and
 * the signed optional archives under `a5-packages/optional/`.
 */
object AndroidPackageRuntime {
    private const val TAG = "Action5Workbench"
    private const val HOST_ASSET_DIR = "a5-host"

    fun create(context: Context, usbMonitor: UsbMonitor): PackageService {
        val reader: (String) -> ByteArray = { path ->
            context.assets.open(path).use { stream -> stream.readBytes() }
        }
        val support = loadSupport(reader)
        val profileBytes = reader("$HOST_ASSET_DIR/target-profile.json")
        val profile = TargetProfile.parse(profileBytes)
        val releasePem = reader("$HOST_ASSET_DIR/release-public.pem")
        val capabilityPem = try { reader("$HOST_ASSET_DIR/capability-release-public.pem") } catch (_: Exception) { null }
        val imports = ImportsStore(java.io.File(context.filesDir, "imports"))
        val catalog = PackageCatalog(reader, profile)
        val importer = ArchiveImporter(releasePem, profile, capabilityPem)
        Log.i(
            TAG,
            "CP5B: 扩展包服务已加载 profile=${profile.id} support=${support.files.size} 个文件",
        )
        return PackageService(
            profile = profile,
            support = support,
            catalog = catalog,
            imports = imports,
            importer = importer,
            connector = AndroidPackageConnector(context, usbMonitor, profile, support),
        )
    }

    private fun loadSupport(reader: (String) -> ByteArray): SupportAssets {
        val files = LinkedHashMap<String, ByteArray>()
        for (name in RemoteProtocol.SUPPORT_FILES) {
            files[name] = reader("$HOST_ASSET_DIR/$name")
        }
        return SupportAssets(
            files = files,
            profileBytes = reader("$HOST_ASSET_DIR/target-profile.json"),
            warmLaunch = reader("$HOST_ASSET_DIR/warm_launch.py"),
            warmLibrary = reader("$HOST_ASSET_DIR/liba5_warm_reload.so"),
        ).also { it.validate() }
    }
}
