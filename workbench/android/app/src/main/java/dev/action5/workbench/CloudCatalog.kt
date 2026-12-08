package dev.action5.workbench

import java.net.URI
import java.nio.charset.StandardCharsets
import java.time.Instant

/**
 * Protocol-2 capability catalog used by the online package source.
 *
 * This is intentionally a pure parser/resolver: it performs no network I/O and
 * no installation. Catalog trust is separate from package trust: the catalog
 * itself is signed by the project Ed25519 key, and every selected package is
 * still verified by the existing package importer before it can be installed.
 */
object CloudCatalog {
    const val SCHEMA = 1
    const val DEFAULT_URL =
        "https://github.com/morningcraft/action5_enhance/releases/latest/download/catalog.json"
    const val DEFAULT_CLOUDFLARE_URL =
        "https://download.morningcraft.cc/action_enhance/catalog/v1/catalog.json"
    const val DEFAULT_FALLBACK_URL =
        "https://raw.githubusercontent.com/morningcraft/action5_enhance/main/capability-catalog/v1/catalog.json"

    private val VERSION = Regex("^[0-9]+\\.[0-9]+\\.[0-9]+$")
    private val SHA256 = Regex("^[a-f0-9]{64}$")
    private val ID = Regex("^[A-Za-z][A-Za-z0-9-]{0,63}$")
    private val HAS_SCHEME = Regex("^[A-Za-z][A-Za-z0-9+.-]*:")
    private val ALLOWED_HOSTS = setOf(
        "github.com",
        "objects.githubusercontent.com",
        "release-assets.githubusercontent.com",
        "raw.githubusercontent.com",
        "download.morningcraft.cc",
    )
    private const val MAX_URLS = 4
    private const val MAX_URL_LENGTH = 2048

    data class Package(
        val id: String,
        val version: String,
        val requires: Map<String, String>,
        val profile: String,
        val url: String,
        val urls: List<String>,
        val sha256: String,
        val signature: String?,
        val size: Long?,
        val notes: String?,
    )

    data class Catalog(
        val schema: Int,
        val profile: String,
        val generatedAt: String?,
        val expiresAt: String?,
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

    /**
     * Parse and validate one catalog document against the active camera profile.
     * Production catalogs use absolute HTTPS URLs; relative paths are only for
     * legacy/local fixtures and require [allowRelative] explicitly.
     */
    fun parse(bytes: ByteArray, expectedProfile: String, allowRelative: Boolean = false): Catalog {
        if (bytes.isEmpty()) throw IllegalArgumentException("能力包目录为空")
        val root = JsonParser.parse(bytes.toString(StandardCharsets.UTF_8)) as? JsonValue.Obj
            ?: throw IllegalArgumentException("能力包目录不是 JSON 对象")
        val schema = number(root, "schema") ?: throw IllegalArgumentException("能力包目录缺少 schema")
        if (schema != SCHEMA) throw IllegalArgumentException("能力包目录 schema 不是 $SCHEMA")
        val profile = string(root, "profile") ?: throw IllegalArgumentException("能力包目录缺少 profile")
        if (profile != expectedProfile) {
            throw IllegalArgumentException("能力包目录属于 $profile，当前设备是 $expectedProfile")
        }
        val expiresAt = timestamp(string(root, "expires_at"), "catalog.expires_at")
        val generatedAt = timestamp(string(root, "generated_at"), "catalog.generated_at")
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
            val urls = packageUrls(item, id, allowRelative)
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
                url = urls.first(),
                urls = urls,
                sha256 = sha,
                signature = string(item, "signature"),
                size = size,
                notes = string(item, "notes"),
            )
        }
        return Catalog(schema, profile, generatedAt, expiresAt, packages)
    }

    fun catalogIsExpired(catalog: Catalog, now: Instant = Instant.now()): Boolean {
        val expiry = catalog.expiresAt ?: return false
        return !Instant.parse(expiry).isAfter(now)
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

    private fun packageUrls(item: JsonValue.Obj, id: String, allowRelative: Boolean): List<String> {
        val urlsValue = item.values["urls"] as? JsonValue.Arr
        val urls = if (urlsValue != null) {
            if (urlsValue.values.size !in 1..MAX_URLS) {
                throw IllegalArgumentException("$id.urls 必须包含 1..$MAX_URLS 个地址")
            }
            urlsValue.values.mapIndexed { index, value ->
                val raw = (value as? JsonValue.Str)?.value
                    ?: throw IllegalArgumentException("$id.urls[$index] 必须是字符串")
                validateUrl(raw, "$id.urls[$index]", allowRelative)
            }
        } else {
            listOf(validateUrl(
                string(item, "url") ?: throw IllegalArgumentException("$id 缺少 url/urls"),
                "$id.url", allowRelative,
            ))
        }
        if (urlsValue != null && item.values["url"] != null) {
            validateUrl(string(item, "url")!!, "$id.url", allowRelative)
        }
        if (urls.toSet().size != urls.size) throw IllegalArgumentException("$id.urls 存在重复地址")
        return urls
    }

    internal fun validateUrl(value: String, label: String, allowRelative: Boolean): String {
        if (value.length > MAX_URL_LENGTH) throw IllegalArgumentException("$label 过长")
        if (value.contains("..") || value.contains("\\")) {
            throw IllegalArgumentException("$label 路径不安全")
        }
        if (!HAS_SCHEME.containsMatchIn(value)) {
            if (!allowRelative || value.startsWith("/") || value.startsWith("?") || value.startsWith("#")) {
                throw IllegalArgumentException("$label 必须是绝对 https URL")
            }
            return value
        }
        val uri = try { URI(value) } catch (error: Exception) {
            throw IllegalArgumentException("$label 不是合法 URL")
        }
        if (!uri.scheme.equals("https", ignoreCase = true)) {
            throw IllegalArgumentException("$label 必须使用 https")
        }
        if (uri.userInfo != null) throw IllegalArgumentException("$label 不能包含 userinfo")
        if (uri.fragment != null) throw IllegalArgumentException("$label 不能包含 fragment")
        if (uri.port != -1 && uri.port != 443) throw IllegalArgumentException("$label 必须使用 443 端口")
        val host = uri.host?.lowercase()
        if (host !in ALLOWED_HOSTS) throw IllegalArgumentException("$label host 不允许：$host")
        if (uri.path?.split("/")?.any { it == ".." } == true) {
            throw IllegalArgumentException("$label 路径不安全")
        }
        return value
    }

    private fun timestamp(value: String?, label: String): String? {
        if (value == null) return null
        return try { Instant.parse(value).toString() } catch (_: Exception) {
            throw IllegalArgumentException("$label 必须是 ISO-8601 时间")
        }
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
