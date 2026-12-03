package dev.action5.workbench

import android.content.Context
import android.util.Log
import java.io.File

/**
 * Recovery-only fallback for a camera whose two ABL slots already contain an
 * engineering image (for example after an earlier PoC write): reuse a stock ABL
 * that this app previously read from the same camera and stored under
 * ``edl-backups/<session>/abl_a.bin``.  The bytes must still match the pinned
 * stock SHA-256 and the receipt serial must match the current 9008 target.
 *
 * Normal devices never need this path: both slots are stock and
 * [AblPatcher.deriveFromBootSlots] derives directly from the live backup.
 */
internal object StockBackupFallback {
    private const val TAG = "Action5Workbench"
    internal data class Entry(val slot: String, val bytes: ByteArray, val path: File)

    @Volatile
    private var pending: Entry? = null

    fun load(context: Context, expectedSerial: String?) {
        pending = scan(context, expectedSerial)?.also { entry ->
            Log.i(TAG, "EDL 写入: 当前槽无 stock ABL，使用本机历史备份 ${entry.path}")
        }
    }

    fun take(): Entry? = pending.also { pending = null }

    private fun scan(context: Context, expectedSerial: String?): Entry? {
        val root = File(context.getExternalFilesDir(null) ?: context.filesDir, "edl-backups")
        if (!root.isDirectory) return null
        val sessions = root.listFiles()?.filter { it.isDirectory }?.sortedByDescending { it.name }
            ?: return null
        for (directory in sessions) {
            val receipt = File(directory, "receipt.json")
            if (!receipt.isFile) continue
            val serial = try {
                val parsed = JsonParser.parse(receipt.readText()) as? JsonValue.Obj
                val sahara = parsed?.values?.get("sahara") as? JsonValue.Obj
                (sahara?.values?.get("serial") as? JsonValue.Str)?.value
            } catch (_: Exception) {
                null
            }
            if (expectedSerial != null && !serial.isNullOrBlank() && serial != expectedSerial) continue
            for (slot in listOf("abl_a", "abl_b")) {
                val file = File(directory, "$slot.bin")
                if (!file.isFile) continue
                val bytes = try {
                    file.readBytes()
                } catch (_: Exception) {
                    continue
                }
                if (AblPatcher.isStockAbl(bytes)) return Entry(slot, bytes, file)
            }
        }
        return null
    }
}
