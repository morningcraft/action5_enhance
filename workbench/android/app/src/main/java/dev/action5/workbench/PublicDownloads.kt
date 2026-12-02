package dev.action5.workbench

import android.content.ContentValues
import android.content.Context
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import java.io.File
import java.io.IOException

/**
 * Writes user-facing artifacts under the phone's public Downloads folder:
 *
 *   Download/Action5Workbench/diagnostics/<name>.json
 *   Download/Action5Workbench/backups/<session>/<file>
 *
 * Android 10+ uses MediaStore, so no storage permission is required and the
 * files remain visible in the system Files app. Android 8/9 falls back to the
 * legacy public Downloads directory; the Activity requests the maxSdk-28
 * WRITE_EXTERNAL_STORAGE permission before this path is used.
 */
object PublicDownloads {
    const val ROOT = "Action5Workbench"

    data class Saved(val displayPath: String, val uri: Uri? = null)

    fun saveText(context: Context, subdirectory: String, name: String, text: String): Saved =
        saveBytes(context, subdirectory, name, text.toByteArray(Charsets.UTF_8), "application/json")

    fun saveBytes(
        context: Context,
        subdirectory: String,
        name: String,
        bytes: ByteArray,
        mimeType: String = "application/octet-stream",
    ): Saved {
        require(name.isNotBlank() && !name.contains('/') && !name.contains('\\')) { "invalid file name" }
        return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            saveWithMediaStore(context, subdirectory, name, bytes, mimeType)
        } else {
            saveLegacy(subdirectory, name, bytes)
        }
    }

    /**
     * Copy one EDL session directory to Downloads. Returns null when there is
     * nothing to copy; individual unreadable files are skipped.
     *
     * The app-private session directory stays the working source so EDL code
     * keeps its existing crash/recovery semantics; this is a user-visible
     * export, not a replacement for the internal receipt.
     */
    fun exportDirectory(context: Context, source: File, subdirectory: String): Saved? {
        if (!source.isDirectory) return null
        val files = source.walkTopDown().filter { it.isFile }.toList()
        if (files.isEmpty()) return null
        var exported = false
        for (file in files) {
            val relative = file.relativeTo(source).invariantSeparatorsPath
            val leaf = File(relative).name
            val parent = File(relative).parentFile?.invariantSeparatorsPath
            val target = listOfNotNull(subdirectory.takeIf { it.isNotBlank() }, source.name, parent)
                .joinToString("/")
            try {
                saveBytes(
                    context = context,
                    subdirectory = target,
                    name = leaf,
                    bytes = file.readBytes(),
                    mimeType = mimeFor(leaf),
                )
                exported = true
            } catch (_: Exception) {
                continue
            }
        }
        return if (!exported) null else Saved(
            "下载/$ROOT/${listOfNotNull(subdirectory.takeIf { it.isNotBlank() }, source.name).joinToString("/")}",
        )
    }

    private fun saveWithMediaStore(
        context: Context,
        subdirectory: String,
        name: String,
        bytes: ByteArray,
        mimeType: String,
    ): Saved {
        val resolver = context.contentResolver
        val relative = listOf(
            Environment.DIRECTORY_DOWNLOADS,
            ROOT,
            subdirectory.trim('/'),
        ).filter { it.isNotEmpty() }.joinToString("/")
        val values = ContentValues().apply {
            put(MediaStore.MediaColumns.DISPLAY_NAME, name)
            put(MediaStore.MediaColumns.MIME_TYPE, mimeType)
            put(MediaStore.MediaColumns.RELATIVE_PATH, relative)
            put(MediaStore.MediaColumns.IS_PENDING, 1)
        }
        val uri = resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values)
            ?: throw IOException("无法在下载目录创建文件")
        try {
            resolver.openOutputStream(uri)?.use { output -> output.write(bytes) }
                ?: throw IOException("无法打开下载文件")
            values.clear()
            values.put(MediaStore.MediaColumns.IS_PENDING, 0)
            resolver.update(uri, values, null, null)
            return Saved("下载/$ROOT/${subdirectory.trim('/')}/$name".replace("//", "/"), uri)
        } catch (error: Exception) {
            runCatching { resolver.delete(uri, null, null) }
            throw error
        }
    }

    @Suppress("DEPRECATION")
    private fun saveLegacy(subdirectory: String, name: String, bytes: ByteArray): Saved {
        val directory = File(
            Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS),
            "$ROOT/${subdirectory.trim('/')}",
        )
        if (!directory.isDirectory && !directory.mkdirs()) {
            throw IOException("无法创建下载目录: ${directory.absolutePath}")
        }
        val file = File(directory, name)
        file.writeBytes(bytes)
        return Saved("下载/$ROOT/${subdirectory.trim('/')}/$name".replace("//", "/"))
    }

    private fun mimeFor(name: String): String = when (File(name).extension.lowercase()) {
        "json" -> "application/json"
        "txt", "log" -> "text/plain"
        "bin" -> "application/octet-stream"
        else -> "application/octet-stream"
    }
}
