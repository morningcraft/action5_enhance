package dev.action5.workbench

import android.content.Context
import android.util.Log
import java.io.File

/**
 * Android implementation of the CP5A Root ADB acceptance.
 *
 * The USB enumeration/claim/handshake quirks live in [AndroidAdbLink] (shared
 * with the CP5B package lifecycle); this runner only runs the fixed read-only
 * acceptance commands from [AdbRootVerification] and maps failures to the
 * `/api/adb/verify` contract error shape.
 *
 * No EDL/U 盘 route is touched here: ADB verification uses its own USB pipe and
 * the server keeps a separate busy flag, so it never blocks or corrupts an EDL
 * read/write session.  It also cannot write a partition: the only commands it
 * can execute are the read-only constants in [AdbRootVerification].
 */
class AndroidAdbRunner(
    context: Context,
    usbMonitor: UsbMonitor,
    private val keyFile: File = File(
        File(context.filesDir, ADB_DIRECTORY),
        PRIVATE_KEY_NAME,
    ),
) : AdbVerifyRunner {

    private val link = AndroidAdbLink(context, usbMonitor, keyFile)

    override fun run(): AdbVerifyOutcome = try {
        executeInternal()
    } catch (error: AdbException) {
        Log.w(TAG, "ADB Root 验证被拒绝: ${error.message}")
        AdbVerifyOutcome.Failure(error.status, error.message ?: "ADB Root 验证失败。")
    } catch (error: Exception) {
        Log.e(TAG, "ADB Root 验证异常终止", error)
        AdbVerifyOutcome.Failure(
            status = 400,
            message = "ADB Root 验证失败: ${error.message ?: error.javaClass.simpleName}",
        )
    }

    private fun executeInternal(): AdbVerifyOutcome {
        val connection = link.open()
        return connection.use { opened ->
            try {
                val result = AdbRootVerification.verify(opened.client, opened.serial)
                if (result.ok) {
                    Log.i(
                        TAG,
                        "ADB: Root 验收通过 boot_id=${result.bootId} " +
                            "connect=${result.timings["connect_ms"]}ms shell=${result.timings["shell_ms"]}ms",
                    )
                    AdbVerifyOutcome.Success(result)
                } else {
                    Log.w(TAG, "ADB: Root 验收未通过: ${result.failureReason()}")
                    AdbVerifyOutcome.Failure(400, "Root 验收未通过：${result.failureReason()}")
                }
            } catch (error: AdbException) {
                Log.w(TAG, "ADB: 协议/授权失败: ${error.message}")
                AdbVerifyOutcome.Failure(error.status, error.message ?: "ADB Root 验证失败。")
            }
        }
    }

    companion object {
        const val TAG = "Action5Workbench"
        const val ADB_DIRECTORY = "adb"
        const val PRIVATE_KEY_NAME = "adbkey"
    }
}
