package dev.action5.workbench

import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.io.File
import java.nio.charset.StandardCharsets
import java.security.KeyFactory
import java.security.MessageDigest
import java.security.PublicKey
import java.security.Signature
import java.security.spec.X509EncodedKeySpec
import java.util.Base64
import java.util.zip.GZIPInputStream

/** SHA-256 helpers shared by import verification, staging and tests. */
object Digests {
    fun sha256Hex(data: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(data).joinToString("") {
            "%02x".format(it.toInt() and 0xFF)
        }

    fun sha256Hex(data: ByteArray, offset: Int, length: Int): String {
        val digest = MessageDigest.getInstance("SHA-256")
        digest.update(data, offset, length)
        return digest.digest().joinToString("") { "%02x".format(it.toInt() and 0xFF) }
    }
}

/**
 * Strict Ed25519 signature verification for capability archives.
 *
 * The desktop Workbench verifies `x-a5-signature` with Node's
 * `crypto.verify(null, contents, releasePublicKey, signature)`; this is the same
 * pure Ed25519 operation through the platform JCA.  When the runtime has no
 * Ed25519 provider the import is **rejected with a readable error**
 * ([Unavailable]) rather than silently skipped.
 */
object Ed25519Verification {
    class Unavailable : Exception("当前运行时没有 Ed25519 签名实现")

    /**
     * Verify one Ed25519 signature over [message].
     *
     * Preference order: the platform JCA `Ed25519` provider (desktop JVM and
     * Android versions that expose a usable key factory), then the built-in
     * [Ed25519Pure] verifier.  Verification is **never** skipped: if neither
     * path can be used the import fails with a readable error.
     */
    fun verify(pem: ByteArray, message: ByteArray, signature: ByteArray): Boolean {
        val raw = Ed25519Pure.rawPublicKeyFromPem(pem)
            ?: throw IllegalArgumentException("release-public.pem 不是有效的 Ed25519 公钥")
        if (signature.size != 64) return false
        try {
            val key = jcaPublicKey(pem)
            if (jcaVerify(key, message, signature)) return true
            // A JCA "false" is authoritative only when the same key material is
            // used; fall through to the independent pure implementation to guard
            // against provider quirks, then trust the pure result.
        } catch (_: Unavailable) {
            // Fall through to the pure verifier.
        } catch (_: IllegalArgumentException) {
            // AndroidKeyStore-backed Ed25519 rejects imported keys; fall through.
        }
        return Ed25519Pure.verify(raw, message, signature)
    }

    private fun jcaPublicKey(pem: ByteArray): PublicKey {
        val text = pem.toString(StandardCharsets.UTF_8)
        val match = Regex("-----BEGIN PUBLIC KEY-----([\\s\\S]*?)-----END PUBLIC KEY-----")
            .find(text)
            ?: throw IllegalArgumentException("release-public.pem 不是 PEM 公钥")
        val der = try {
            Base64.getMimeDecoder().decode(match.groupValues[1])
        } catch (error: IllegalArgumentException) {
            throw IllegalArgumentException("release-public.pem 的 Base64 内容无效")
        }
        val factory = try {
            KeyFactory.getInstance("Ed25519")
        } catch (error: java.security.NoSuchAlgorithmException) {
            throw Unavailable()
        }
        return try {
            factory.generatePublic(X509EncodedKeySpec(der))
        } catch (error: java.security.spec.InvalidKeySpecException) {
            throw IllegalArgumentException(
                "release-public.pem 不是 Ed25519 公钥（${error.javaClass.simpleName}: ${error.message}）",
            )
        }
    }

    private fun jcaVerify(publicKey: PublicKey, message: ByteArray, signature: ByteArray): Boolean {
        val verifier = try {
            Signature.getInstance("Ed25519")
        } catch (error: java.security.NoSuchAlgorithmException) {
            throw Unavailable()
        }
        return try {
            verifier.initVerify(publicKey)
            verifier.update(message)
            verifier.verify(signature)
        } catch (error: java.security.SignatureException) {
            false
        } catch (error: java.security.InvalidKeyException) {
            false
        }
    }
}

/** One tar member after the bounded USTAR/gzip parse. */
data class TarEntry(
    val name: String,
    val mode: Int,
    val size: Long,
    val typeFlag: Char,
    val data: ByteArray,
)

/**
 * Minimal, bounded USTAR reader for capability archives.
 *
 * `workbench/package_bridge.py` only needs `manifest.json` from the archive; the
 * camera-side `packages.py` still performs the complete layout/manifest
 * validation after the archive is uploaded.  The Android import therefore reads
 * the tar header itself (gzip + 512-byte USTAR blocks, no external tar library)
 * and enforces the same size/path/duplicate limits as `packages.load_archive`.
 */
object TarGzReader {
    const val MAX_ARCHIVE = 16 * 1024 * 1024
    const val MAX_MEMBER = 4 * 1024 * 1024
    const val MAX_MEMBERS = 1024
    private const val BLOCK = 512

    fun read(archive: ByteArray): List<TarEntry> {
        if (archive.size > MAX_ARCHIVE) {
            throw PackageImportException("能力包超过 ${MAX_ARCHIVE / 1024 / 1024} MB 上限。")
        }
        val entries = ArrayList<TarEntry>()
        val seen = HashSet<String>()
        GZIPInputStream(ByteArrayInputStream(archive)).use { gzip ->
            val header = ByteArray(BLOCK)
            while (true) {
                val read = readBlock(gzip, header)
                if (!read) break
                if (header.all { it == 0.toByte() }) break // end-of-archive marker
                if (!headerChecksumValid(header)) {
                    throw PackageImportException("能力包 tar 头部校验和无效。")
                }
                val name = nameOf(header)
                val size = octal(header, 124, 12)
                val mode = octal(header, 100, 8).toInt()
                val typeFlag = header[156].toInt().toChar()
                if (name.isEmpty()) throw PackageImportException("能力包包含空文件名。")
                if (!seen.add(name)) throw PackageImportException("能力包成员重复：$name")
                if (size < 0 || size > MAX_MEMBER) {
                    throw PackageImportException("能力包成员 $name 大小异常（$size 字节）。")
                }
                if (typeFlag != '0' && typeFlag != '\u0000') {
                    throw PackageImportException("能力包成员 $name 不是普通文件。")
                }
                val data = ByteArray(size.toInt())
                var filled = 0
                while (filled < data.size) {
                    val count = gzip.read(data, filled, data.size - filled)
                    if (count < 0) throw PackageImportException("能力包成员 $name 被截断。")
                    filled += count
                }
                val padding = (BLOCK - (size % BLOCK)) % BLOCK
                if (padding > 0) skip(gzip, padding.toInt())
                entries += TarEntry(name, mode, size, typeFlag, data)
                if (entries.size > MAX_MEMBERS) throw PackageImportException("能力包成员过多。")
            }
        }
        return entries
    }

    private fun readBlock(input: GZIPInputStream, header: ByteArray): Boolean {
        var filled = 0
        while (filled < BLOCK) {
            val count = input.read(header, filled, BLOCK - filled)
            if (count < 0) {
                if (filled == 0) return false
                throw PackageImportException("能力包头部被截断。")
            }
            filled += count
        }
        return true
    }

    private fun skip(input: GZIPInputStream, count: Int) {
        var remaining = count
        val buffer = ByteArray(minOf(count, BLOCK))
        while (remaining > 0) {
            val read = input.read(buffer, 0, minOf(remaining, buffer.size))
            if (read < 0) throw PackageImportException("能力包填充被截断。")
            remaining -= read
        }
    }

    /** USTAR checksum validation of one header block. */
    fun headerChecksumValid(header: ByteArray): Boolean {
        if (header.size < BLOCK) return false
        val expected = octalOrNull(header, 148, 8) ?: return false
        var sum = 0L
        for (index in 0 until BLOCK) {
            sum += if (index in 148 until 156) ' '.code else (header[index].toInt() and 0xFF)
        }
        return sum == expected
    }

    private fun nameOf(header: ByteArray): String {
        val base = stringOf(header, 0, 100)
        val prefix = stringOf(header, 345, 155)
        return if (prefix.isEmpty()) base else "$prefix/$base"
    }

    private fun stringOf(header: ByteArray, offset: Int, length: Int): String {
        var end = offset
        while (end < offset + length && header[end] != 0.toByte()) end += 1
        return String(header, offset, end - offset, StandardCharsets.UTF_8)
    }

    private fun octal(header: ByteArray, offset: Int, length: Int): Long =
        octalOrNull(header, offset, length) ?: throw PackageImportException("能力包头部数字字段无效。")

    private fun octalOrNull(header: ByteArray, offset: Int, length: Int): Long? {
        var value = 0L
        var digits = 0
        for (index in offset until offset + length) {
            val byte = header[index].toInt() and 0xFF
            when {
                byte == 0 || byte == ' '.code -> {
                    if (digits > 0) break else continue
                }
                byte in '0'.code..'7'.code -> {
                    value = value * 8 + (byte - '0'.code)
                    digits += 1
                }
                else -> return null
            }
        }
        return if (digits == 0) null else value
    }
}

/** One validated capability archive import. */
data class ImportedManifest(
    val id: String,
    val version: String,
    val requires: Map<String, String>,
    val profile: String,
    val sha256: String,
) {
    fun toJson(): JsonValue = jsonObject(
        linkedMapOf(
            "id" to id,
            "version" to version,
            "requires" to requires,
            "profile" to profile,
            "sha256" to sha256,
        ),
    )
}

/** Readable import rejection (mapped to HTTP 400 by the server). */
class PackageImportException(message: String) : Exception(message)

/**
 * Verify one signed capability archive and read its manifest.
 *
 * Mirrors `Workbench.import_archive` in `workbench/package_bridge.py`: the
 * signature is checked over the exact archive bytes before the archive is
 * parsed; only the two optional capability ids are importable here.
 */
class ArchiveImporter(
    private val releasePublicKeyPem: ByteArray,
    private val profile: TargetProfile,
    /** Optional 0.5 capability key; existing packages remain on the legacy key. */
    private val capabilityPublicKeyPem: ByteArray? = null,
) {

    fun import(archive: ByteArray, signatureBase64: String): ImportedManifest {
        if (archive.isEmpty()) throw PackageImportException("能力包为空。")
        val signature = decodeSignature(signatureBase64)
        verifySignature(archive, signature)
        val entries = TarGzReader.read(archive)
        val manifest = manifestOf(entries)
        return ImportedManifest(
            id = manifest.id,
            version = manifest.version,
            requires = manifest.requires,
            profile = manifest.profile,
            sha256 = Digests.sha256Hex(archive),
        )
    }

    fun verifySignature(archive: ByteArray, signature: ByteArray) {
        var authenticated = false
        var unavailable = false
        var primaryInvalid: String? = null
        val keys = buildList {
            add("release" to releasePublicKeyPem)
            capabilityPublicKeyPem?.let { add("capability" to it) }
        }
        for ((label, pem) in keys) {
            try {
                if (Ed25519Verification.verify(pem, archive, signature)) {
                    authenticated = true
                    break
                }
            } catch (_: Ed25519Verification.Unavailable) {
                unavailable = true
            } catch (error: IllegalArgumentException) {
                if (label == "release") primaryInvalid = error.message
            }
        }
        if (!authenticated) {
            if (unavailable) {
                throw PackageException(
                    400,
                    "ed25519_unavailable",
                    "当前运行时没有 Ed25519 签名实现，无法验签；已拒绝导入（不会跳过验签）。",
                )
            }
            if (primaryInvalid != null) {
                throw PackageException(500, "asset_invalid", "APK 内 release-public.pem 无效：$primaryInvalid")
            }
            throw PackageImportException("验签失败。请核对能力包、签名和受信公钥。")
        }
    }

    fun manifestOf(entries: List<TarEntry>): ImportedManifest {
        val manifestEntry = entries.firstOrNull { it.name == MANIFEST_NAME }
            ?: throw PackageImportException("能力包缺少 manifest.json。")
        if (manifestEntry.mode != 0x1A4) {
            throw PackageImportException("manifest.json 权限必须是 0644。")
        }
        val parsed = JsonParser.parse(manifestEntry.data.toString(StandardCharsets.UTF_8))
            as? JsonValue.Obj
            ?: throw PackageImportException("manifest.json 不是有效 JSON 对象。")
        val id = stringField(parsed, "id")
        val version = stringField(parsed, "version")
        if (id !in OPTIONAL_PACKAGES) {
            throw PackageImportException("这里只导入可选能力包（photo-enhance / devtools-ui）。")
        }
        if (!VERSION_PATTERN.matches(version)) {
            throw PackageImportException("能力包版本号无效：$version")
        }
        val profile = stringField(parsed, "profile")
        if (profile != this.profile.id) {
            throw PackageImportException("能力包 profile 与当前相机固件不一致（$profile）。")
        }
        if ((parsed.values["protocol"] as? JsonValue.Num)?.value?.toInt() != 2) {
            throw PackageImportException("能力包协议不是 protocol 2。")
        }
        if ((parsed.values["schema"] as? JsonValue.Num)?.value?.toInt() != 2) {
            throw PackageImportException("能力包 schema 不是 2。")
        }
        val requires = LinkedHashMap<String, String>()
        val requiresValue = parsed.values["requires"] as? JsonValue.Obj
            ?: throw PackageImportException("manifest.json 缺少 requires。")
        for ((key, value) in requiresValue.values) {
            if (key != "foundation") throw PackageImportException("能力包依赖了未知组件：$key")
            requires[key] = (value as? JsonValue.Str)?.value
                ?: throw PackageImportException("能力包 requires 声明无效。")
        }
        validateMembers(entries)
        return ImportedManifest(
            id = id,
            version = version,
            requires = requires,
            profile = profile,
            sha256 = Digests.sha256Hex(manifestEntry.data),
        )
    }

    /**
     * Reject anything the camera-side `packages.load_archive` would reject:
     * unexpected/duplicate members, non package paths, unsafe names, bad modes.
     * The exact per-package layout stays camera-side.
     */
    private fun validateMembers(entries: List<TarEntry>) {
        for (entry in entries) {
            if (entry.name == MANIFEST_NAME) {
                if (entry.mode != 0x1A4) throw PackageImportException("manifest.json 权限必须是 0644。")
                continue
            }
            val allowedRoot = entry.name.startsWith("data/local/a5-2x/") ||
                entry.name.startsWith("usr/lib/systemd/system/")
            if (!allowedRoot) throw PackageImportException("能力包包含不允许的路径：${entry.name}")
            if (entry.name.startsWith("/") || entry.name.contains("..") ||
                entry.name.contains('\\') || entry.name.contains('\u0000')
            ) {
                throw PackageImportException("能力包路径不安全：${entry.name}")
            }
            if (entry.mode != 0x1A4 && entry.mode != 0x1ED) {
                throw PackageImportException("能力包成员 ${entry.name} 权限必须是 0644/0755。")
            }
        }
    }

    private fun stringField(parsed: JsonValue.Obj, name: String): String =
        (parsed.values[name] as? JsonValue.Str)?.value
            ?: throw PackageImportException("manifest.json 缺少 $name。")

    companion object {
        const val MANIFEST_NAME = "manifest.json"
        val OPTIONAL_PACKAGES = setOf("photo-enhance", "devtools-ui")
        private val VERSION_PATTERN =
            Regex("(?:0|[1-9][0-9]{0,5})\\.(?:0|[1-9][0-9]{0,5})\\.(?:0|[1-9][0-9]{0,5})")

        fun decodeSignature(base64: String): ByteArray {
            if (!Regex("^[A-Za-z0-9+/]{86}==$").matches(base64)) {
                throw PackageImportException("需要选择与能力包配套的 Ed25519 签名文件（64 字节 base64）。")
            }
            val decoded = try {
                Base64.getDecoder().decode(base64)
            } catch (error: IllegalArgumentException) {
                throw PackageImportException("签名不是有效 base64。")
            }
            if (decoded.size != 64) throw PackageImportException("签名长度不是 64 字节。")
            return decoded
        }
    }
}

/** Persisted import: archive + signature + index record. */
data class StoredImport(
    val manifest: ImportedManifest,
    val archive: ByteArray,
    val signature: ByteArray,
)

/**
 * App-private import store (`files/imports`), same role as the macOS
 * `--imports` directory: `<sha256>.tar.gz`, `<sha256>.tar.gz.sig` and
 * `<id>.json` index files.
 */
class ImportsStore(private val directory: File) {
    fun load(): Map<String, StoredImport> {
        val result = LinkedHashMap<String, StoredImport>()
        val files = directory.listFiles() ?: return result
        for (index in files.filter { it.isFile && it.name.endsWith(".json") }) {
            val parsed = try {
                JsonParser.parse(index.readText(StandardCharsets.UTF_8)) as? JsonValue.Obj
            } catch (_: Exception) {
                null
            } ?: continue
            val id = (parsed.values["id"] as? JsonValue.Str)?.value ?: continue
            val sha256 = (parsed.values["sha256"] as? JsonValue.Str)?.value ?: continue
            if (!SHA256_PATTERN.matches(sha256)) continue
            val archiveFile = File(directory, "$sha256.tar.gz")
            val signatureFile = File(directory, "$sha256.tar.gz.sig")
            if (!archiveFile.isFile || !signatureFile.isFile) continue
            val archive = archiveFile.readBytes()
            if (Digests.sha256Hex(archive) != sha256) continue
            val version = (parsed.values["version"] as? JsonValue.Str)?.value ?: continue
            val profile = (parsed.values["profile"] as? JsonValue.Str)?.value ?: ""
            val requires = LinkedHashMap<String, String>()
            (parsed.values["requires"] as? JsonValue.Obj)?.values?.forEach { (key, value) ->
                (value as? JsonValue.Str)?.let { requires[key] = it.value }
            }
            result[id] = StoredImport(
                manifest = ImportedManifest(id, version, requires, profile, sha256),
                archive = archive,
                signature = signatureFile.readBytes(),
            )
        }
        return result
    }

    fun save(manifest: ImportedManifest, archive: ByteArray, signature: ByteArray) {
        if (!directory.isDirectory && !directory.mkdirs()) {
            throw PackageException(500, "import_store_failed", "无法创建导入目录。")
        }
        writeAtomically(File(directory, "${manifest.sha256}.tar.gz"), archive)
        writeAtomically(File(directory, "${manifest.sha256}.tar.gz.sig"), signature)
        writeAtomically(
            File(directory, "${manifest.id}.json"),
            manifest.toJson().render().toByteArray(StandardCharsets.UTF_8),
        )
    }

    private fun writeAtomically(target: File, bytes: ByteArray) {
        val temporary = File(target.parentFile, target.name + ".tmp")
        temporary.writeBytes(bytes)
        if (!temporary.renameTo(target)) {
            temporary.delete()
            throw PackageException(500, "import_store_failed", "无法保存导入文件。")
        }
    }

    private companion object {
        val SHA256_PATTERN = Regex("^[a-f0-9]{64}$")
    }
}

/** The packaged package catalog read from `assets/a5-packages`. */
class PackageCatalog(
    private val assets: (String) -> ByteArray,
    private val profile: TargetProfile,
) {
    data class Entry(
        val id: String,
        val version: String,
        val requires: Map<String, String>,
        val profile: String,
        val sha256: String,
        val archive: ByteArray,
        val signature: ByteArray?,
        val bundled: Boolean,
    )

    private val buildJson: JsonValue.Obj by lazy {
        val parsed = try {
            JsonParser.parse(assets("a5-packages/build.json").toString(StandardCharsets.UTF_8))
        } catch (error: Exception) {
            throw PackageException(500, "asset_invalid", "APK 内缺少包清单 assets/a5-packages/build.json。")
        }
        val obj = parsed as? JsonValue.Obj
            ?: throw PackageException(500, "asset_invalid", "APK 内包清单不是 JSON 对象。")
        val protocol = (obj.values["protocol"] as? JsonValue.Num)?.value?.toInt()
        if (protocol != 2) {
            throw PackageException(500, "asset_invalid", "APK 内包清单 protocol 不是 2：$protocol")
        }
        obj
    }

    private val artifacts: Map<String, String> by lazy {
        val value = buildJson.values["artifacts"] as? JsonValue.Obj
            ?: throw PackageException(500, "asset_invalid", "APK 内包清单缺少 artifacts。")
        LinkedHashMap<String, String>().apply {
            for ((name, digest) in value.values) {
                put(name, (digest as? JsonValue.Str)?.value.orEmpty())
            }
        }
    }

    /** Bundled default packages (`foundation`, `a5CLI`) — integrity by build.json SHA. */
    fun defaults(): Map<String, Entry> {
        val entries = loadEntries { name ->
            (name.startsWith("a5-foundation-") || name.startsWith("a5CLI-")) && name.endsWith(".a5pkg")
        }
        val missing = PackagePlanner.DEFAULT_PACKAGES.filterNot { it in entries }
        if (missing.isNotEmpty()) {
            val missingText = missing.joinToString(", ")
            throw PackageException(500, "asset_invalid", "APK 内默认能力包缺失：$missingText")
        }
        return entries
    }

    /** Bundled optional capabilities (photo-enhance, devtools-ui) with signatures. */
    fun bundledOptional(): Map<String, Entry> = loadEntries { name ->
        (name.startsWith("a5-photo-enhance-") || name.startsWith("a5-devtools-ui-")) &&
            name.endsWith(".a5pkg")
    }

    private fun loadEntries(selector: (String) -> Boolean): Map<String, Entry> {
        val result = LinkedHashMap<String, Entry>()
        for ((name, digest) in artifacts) {
            if (!selector(name)) continue
            if (!SHA256_PATTERN.matches(digest)) {
                throw PackageException(500, "asset_invalid", "APK 内包清单的 SHA-256 无效：$name")
            }
            val optional = name.startsWith("a5-photo-enhance-") ||
                name.startsWith("a5-devtools-ui-")
            val assetPath = if (optional) "a5-packages/optional/$name" else "a5-packages/$name"
            val archive = try {
                assets(assetPath)
            } catch (error: Exception) {
                throw PackageException(500, "asset_invalid", "APK 内缺少能力包：$assetPath")
            }
            if (Digests.sha256Hex(archive) != digest) {
                throw PackageException(500, "asset_invalid", "APK 内能力包 SHA-256 与清单不一致：$name")
            }
            val entries = TarGzReader.read(archive)
            val manifestEntry = entries.firstOrNull { it.name == "manifest.json" }
                ?: throw PackageException(500, "asset_invalid", "APK 内能力包缺少 manifest.json：$name")
            val parsed = JsonParser.parse(manifestEntry.data.toString(StandardCharsets.UTF_8))
                as? JsonValue.Obj
                ?: throw PackageException(500, "asset_invalid", "APK 内能力包 manifest 无效：$name")
            val id = (parsed.values["id"] as? JsonValue.Str)?.value
                ?: throw PackageException(500, "asset_invalid", "APK 内能力包缺少 id：$name")
            val version = (parsed.values["version"] as? JsonValue.Str)?.value
                ?: throw PackageException(500, "asset_invalid", "APK 内能力包缺少 version：$name")
            val profileValue = (parsed.values["profile"] as? JsonValue.Str)?.value.orEmpty()
            if (profileValue != profile.id) continue
            val requires = LinkedHashMap<String, String>()
            (parsed.values["requires"] as? JsonValue.Obj)?.values?.forEach { (key, value) ->
                (value as? JsonValue.Str)?.let { requires[key] = it.value }
            }
            val signature = if (optional) {
                try {
                    assets("a5-packages/optional/$name.sig")
                } catch (error: Exception) {
                    throw PackageException(500, "asset_invalid", "APK 内缺少能力包签名：$name")
                }
            } else {
                null
            }
            result[id] = Entry(id, version, requires, profileValue, digest, archive, signature, true)
        }
        return result
    }

    companion object {
        private val SHA256_PATTERN = Regex("^[a-f0-9]{64}$")
    }
}
