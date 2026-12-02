package dev.action5.workbench

import java.nio.charset.StandardCharsets

/**
 * Protocol-2 capability catalog used by the online package source.
 *
 * This is intentionally a pure parser/resolver: it performs no network I/O and
 * no installation.  The 0.5 first stage needs a stable, testable source policy
 * before the UI or the downloader is wired in.
 *
 * Catalog trust is separate from package trust: the catalog itself is signed by
 * the project Ed25519 key, and every selected package is still verified by the
 * existing package importer before it can be installed.
 */
object CloudCatalog {
    const val SCHEMA = 1
    const val DEFAULT_URL = "https://packages.morningcraft.cc/action5/v1/catalog.json"
    private val VERSION = Regex("^[0-9]+\\.[0-9]+\\.[0-9]+$")
    private val SHA256 = Regex("^[a-f0-9]{64}$")
    private val ID = Regex("^[a-z][a-z0-9-]{0,63}$")

    data class Package(
        val id: String,
        val version: String,
        val requires: Map<String, String>,
        val profile: String,
        val url: String,
        val sha256: String,
        val signature: String?,
        val size: Long?,
        val notes: String?,
    )

    data class Catalog(
        val schema: Int,
        val profile: String,
        val generatedAt: String?,
        val packages: List<Package>,
    )

    enum class Source { CLOUD, LOCAL }

    data class Selection(
        val id: String,
        val version: String,
        val source: Source,
        val reason: String,
        val packageInfo: Package?,
    )

    /** Verify the detached Ed25519 signature over the exact catalog bytes. */
    fun verify(bytes: ByteArray, signature: ByteArray, publicKeyPem: ByteArray): Boolean =
        Ed25519Verification.verify(publicKeyPem, bytes, signature)

    /** Parse and validate one catalog document against the active camera profile. */
    fun parse(bytes: ByteArray, expectedProfile: String): Catalog {
        if (bytes.isEmpty()) throw IllegalArgumentException("能力包目录为空")
        val root = JsonParser.parse(bytes.toString(StandardCharsets.UTF_8)) as? JsonValue.Obj
            ?: throw IllegalArgumentException("能力包目录不是 JSON 对象")
        val schema = number(root, "schema") ?: throw IllegalArgumentException("能力包目录缺少 schema")
        if (schema != SCHEMA) throw IllegalArgumentException("能力包目录 schema 不是 $SCHEMA")
        val profile = string(root, "profile") ?: throw IllegalArgumentException("能力包目录缺少 profile")
        if (profile != expectedProfile) {
            throw IllegalArgumentException("能力包目录属于 $profile，当前设备是 $expectedProfile")
        }
        val packagesValue = root.values["packages"] as? JsonValue.Arr
            ?: throw IllegalArgumentException("能力包目录缺少 packages")
        val seen = HashSet<String>()
        val packages = packagesValue.values.map { value ->
            val item = value as? JsonValue.Obj
                ?: throw IllegalArgumentException("packages 成员必须是对象")
            val id = string(item, "id") ?: throw IllegalArgumentException("能力包缺少 id")
            if (!ID.matches(id)) throw IllegalArgumentException("能力包 id 无效：$id")
            if (!seen.add(id)) throw IllegalArgumentException("能力包目录重复：$id")
            val version = string(item, "version") ?: throw IllegalArgumentException("$id 缺少 version")
            if (!VERSION.matches(version)) throw IllegalArgumentException("$id 版本号无效：$version")
            val url = string(item, "url") ?: throw IllegalArgumentException("$id 缺少 url")
            if (url.startsWith("http://") || url.startsWith("https://") || url.startsWith("/") ||
                url.contains("..") || url.contains("\\") || url.isBlank()
            ) {
                throw IllegalArgumentException("$id 的 url 必须是 catalog 相对路径")
            }
            val sha = string(item, "sha256") ?: throw IllegalArgumentException("$id 缺少 sha256")
            if (!SHA256.matches(sha)) throw IllegalArgumentException("$id 的 sha256 无效")
            val requires = LinkedHashMap<String, String>()
            (item.values["requires"] as? JsonValue.Obj)?.values?.forEach { (key, value) ->
                if (key != "foundation") throw IllegalArgumentException("$id 依赖了未知组件：$key")
                requires[key] = (value as? JsonValue.Str)?.value
                    ?: throw IllegalArgumentException("$id 的 requires 无效")
            }
            val size = (item.values["size"] as? JsonValue.Num)?.value?.toLong()
            if (size != null && size <= 0) throw IllegalArgumentException("$id 的 size 无效")
            Package(
                id = id,
                version = version,
                requires = requires,
                profile = profile,
                url = url,
                sha256 = sha,
                signature = string(item, "signature"),
                size = size,
                notes = string(item, "notes"),
            )
        }
        return Catalog(schema, profile, string(root, "generated_at"), packages)
    }

    /**
     * Apply the 0.5 source policy.
     *
     * - online newer than local -> online
     * - online equal to local -> local
     * - online missing/invalid -> local
     * - online older than local -> local (never silently downgrade)
     * - never downgrade below an already-installed version
     */
    fun resolve(
        local: Map<String, String>,
        installed: Map<String, String>,
        catalog: Catalog?,
    ): Map<String, Selection> {
        val result = LinkedHashMap<String, Selection>()
        val online = catalog?.packages?.associateBy { it.id }.orEmpty()
        for (id in (local.keys + online.keys + installed.keys).toSortedSet()) {
            val localVersion = local[id]
            val installedVersion = installed[id]
            val candidate = online[id]
            val floor = maxVersion(localVersion, installedVersion)
            when {
                candidate == null -> {
                    if (localVersion != null) {
                        result[id] = Selection(id, localVersion, Source.LOCAL, "online-missing", null)
                    }
                }
                floor == null || compareVersions(candidate.version, floor) > 0 -> {
                    result[id] = Selection(id, candidate.version, Source.CLOUD, "online-newer", candidate)
                }
                compareVersions(candidate.version, floor) == 0 -> {
                    result[id] = Selection(id, floor, Source.LOCAL, "same-version-local", candidate)
                }
                else -> {
                    result[id] = Selection(id, floor, Source.LOCAL, "local-newer", candidate)
                }
            }
        }
        return result
    }

    fun compareVersions(left: String, right: String): Int {
        val a = left.split('.').map { it.toIntOrNull() ?: -1 }
        val b = right.split('.').map { it.toIntOrNull() ?: -1 }
        for (index in 0 until maxOf(a.size, b.size)) {
            val difference = (a.getOrElse(index) { 0 }) - (b.getOrElse(index) { 0 })
            if (difference != 0) return difference
        }
        return 0
    }

    private fun maxVersion(left: String?, right: String?): String? {
        if (left == null) return right
        if (right == null) return left
        return if (compareVersions(left, right) >= 0) left else right
    }

    private fun string(objectValue: JsonValue.Obj, key: String): String? =
        (objectValue.values[key] as? JsonValue.Str)?.value?.takeIf { it.isNotBlank() }

    private fun number(objectValue: JsonValue.Obj, key: String): Int? =
        (objectValue.values[key] as? JsonValue.Num)?.value?.toInt()
}
