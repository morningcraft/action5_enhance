package dev.action5.workbench

import java.io.ByteArrayOutputStream
import java.io.File
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URI
import java.nio.charset.StandardCharsets
import java.time.Instant
import java.util.Base64

/** One raw HTTP response; redirects are handled by [CloudSource], not the transport. */
data class CloudHttpResponse(val status: Int, val body: ByteArray, val location: String?)

/** Injectable transport so the catalog/download policy is testable without a network. */
fun interface CloudTransport {
    fun get(url: String): CloudHttpResponse
}

/** The production transport: loopback-independent HTTPS with manual redirects disabled. */
class HttpCloudTransport(
    private val connectTimeoutMs: Int = 5_000,
    private val readTimeoutMs: Int = 15_000,
) : CloudTransport {
    override fun get(url: String): CloudHttpResponse {
        val connection = URI(url).toURL().openConnection() as HttpURLConnection
        connection.requestMethod = "GET"
        connection.instanceFollowRedirects = false
        connection.connectTimeout = connectTimeoutMs
        connection.readTimeout = readTimeoutMs
        connection.useCaches = false
        connection.setRequestProperty("Accept", "application/json, application/octet-stream;q=0.9")
        try {
            val status = connection.responseCode
            val stream = if (status in 200..299) connection.inputStream else connection.errorStream
            val body = stream?.use { readLimited(it, MAX_RESPONSE_BYTES) } ?: ByteArray(0)
            return CloudHttpResponse(status, body, connection.getHeaderField("Location"))
        } catch (error: IOException) {
            throw IOException("network request failed: ${error.message}", error)
        } finally {
            connection.disconnect()
        }
    }

    private fun readLimited(stream: java.io.InputStream, limit: Int): ByteArray {
        val out = ByteArrayOutputStream()
        val buffer = ByteArray(16 * 1024)
        var total = 0
        while (true) {
            val count = stream.read(buffer)
            if (count < 0) break
            total += count
            if (total > limit) throw IOException("response exceeds size limit")
            out.write(buffer, 0, count)
        }
        return out.toByteArray()
    }

    private companion object {
        const val MAX_RESPONSE_BYTES = 16 * 1024 * 1024
    }
}

/** Native Android implementation of the 0.5 online capability catalog. */
interface CloudApi {
    fun status(): JsonValue
    fun check(): JsonValue
    fun importPackage(id: String): JsonValue
    fun clearCache()
}

class CloudSource(
    private val profile: TargetProfile,
    private val publicKeyPem: ByteArray,
    private val cacheDir: File,
    private val packageApi: PackageApi,
    private val transport: CloudTransport = HttpCloudTransport(),
    private val now: () -> Long = { System.currentTimeMillis() },
    private val catalogUrls: List<String> = listOf(CloudCatalog.DEFAULT_URL, CloudCatalog.DEFAULT_CLOUDFLARE_URL, CloudCatalog.DEFAULT_FALLBACK_URL),
    private val cacheTtlMs: Long = 24 * 60 * 60 * 1000,
) : CloudApi {
    private data class Cached(
        val catalog: CloudCatalog.Catalog,
        val bytes: ByteArray,
        val signature: ByteArray,
        val source: String,
        val fetchedAt: Long,
    )

    private val lock = Any()
    private var memory: Cached? = null

    override fun status(): JsonValue = synchronized(lock) {
        val cache = loadCache() ?: return jsonObject("ok" to false, "error" to "还没有可用的在线能力包目录")
        return payload(cache)
    }

    override fun check(): JsonValue = synchronized(lock) {
        val cache = loadCache()
        val fresh = cache?.takeIf { now() - it.fetchedAt < cacheTtlMs && !CloudCatalog.catalogIsExpired(it.catalog) }
        if (fresh != null) return payload(fresh)
        val errors = ArrayList<String>()
        for (base in catalogUrls) {
            try {
                val bytes = fetchBytes(base, CATALOG_LIMIT)
                val signature = fetchBytes("$base.sig", 64)
                if (!CloudCatalog.verify(bytes, signature, publicKeyPem)) {
                    throw IllegalArgumentException("catalog signature verification failed")
                }
                val catalog = CloudCatalog.parse(bytes, profile.id)
                if (CloudCatalog.catalogIsExpired(catalog)) throw IllegalArgumentException("catalog has expired")
                saveCache(catalog, bytes, signature, URI(base).host)
                return payload(memory!!)
            } catch (error: Exception) {
                errors += "${URI(base).host}: ${safe(error)}"
            }
        }
        val message = errors.joinToString("; ").ifBlank { "在线能力包目录不可用" }
        if (cache != null) return payload(cache, stale = true, error = message)
        return jsonObject("ok" to false, "error" to message)
    }

    override fun importPackage(id: String): JsonValue = synchronized(lock) {
        var cache = loadCache()
        if (cache == null) {
            val checked = check()
            val ok = (checked as? JsonValue.Obj)?.values?.get("ok") as? JsonValue.Bool
            if (ok?.value != true) {
                throw IllegalArgumentException((checked as? JsonValue.Obj)?.values?.get("error")
                    ?.let { (it as? JsonValue.Str)?.value } ?: "还没有可用的在线能力包目录")
            }
            cache = loadCache()
        }
        val current = cache ?: throw IllegalArgumentException("还没有可用的在线能力包目录")
        if (CloudCatalog.catalogIsExpired(current.catalog)) throw IllegalArgumentException("在线能力包目录已过期，请先刷新")
        val entry = current.catalog.packages.firstOrNull { it.id == id }
            ?: throw IllegalArgumentException("能力包目录中没有 $id")
        val signature = entry.signature ?: throw IllegalArgumentException("$id 缺少包签名，不能在线安装")
        val selection = CloudCatalog.resolve(localVersions(), installedVersions(), current.catalog)[id]
        if (selection?.source != CloudCatalog.Source.CLOUD) {
            throw IllegalArgumentException("$id 没有可用的在线版本")
        }
        val errors = ArrayList<String>()
        for (url in entry.urls) {
            try {
                val contents = fetchBytes(url, PACKAGE_LIMIT)
                if (contents.size.toLong() != entry.size) throw IllegalArgumentException("package size differs")
                if (Digests.sha256Hex(contents) != entry.sha256) throw IllegalArgumentException("package SHA-256 differs")
                val imported = packageApi.importArchive(contents, signature)
                return jsonObject(
                    "ok" to true,
                    "id" to entry.id,
                    "version" to entry.version,
                    "source" to URI(url).host,
                    "result" to imported,
                )
            } catch (error: Exception) {
                errors += "${URI(url).host}: ${safe(error)}"
            }
        }
        throw IllegalArgumentException(errors.joinToString("; ").ifBlank { "无法下载 $id" })
    }

    override fun clearCache() {
        synchronized(lock) {
            memory = null
            File(cacheDir, "catalog.json").delete()
            File(cacheDir, "catalog.json.sig").delete()
        }
    }

    private fun loadCache(): Cached? {
        memory?.let { return it }
        return try {
            val bytes = File(cacheDir, "catalog.json").readBytes()
            val signature = File(cacheDir, "catalog.json.sig").readBytes()
            if (!CloudCatalog.verify(bytes, signature, publicKeyPem)) return null
            val catalog = CloudCatalog.parse(bytes, profile.id)
            Cached(catalog, bytes, signature, "cache", now()).also { memory = it }
        } catch (_: Exception) {
            null
        }
    }

    private fun saveCache(catalog: CloudCatalog.Catalog, bytes: ByteArray, signature: ByteArray, source: String) {
        cacheDir.mkdirs()
        val suffix = "${android.os.Process.myPid()}-${System.nanoTime()}"
        val jsonTemp = File(cacheDir, "catalog-$suffix.json")
        val sigTemp = File(cacheDir, "catalog-$suffix.sig")
        jsonTemp.writeBytes(bytes)
        sigTemp.writeBytes(signature)
        if (!jsonTemp.renameTo(File(cacheDir, "catalog.json"))) {
            jsonTemp.delete()
            throw IOException("cannot replace catalog cache")
        }
        if (!sigTemp.renameTo(File(cacheDir, "catalog.json.sig"))) {
            sigTemp.delete()
            throw IOException("cannot replace catalog signature cache")
        }
        memory = Cached(catalog, bytes, signature, source, now())
    }

    private fun fetchBytes(url: String, limit: Int): ByteArray {
        var current = url
        repeat(MAX_REDIRECTS + 1) {
            CloudCatalog.validateUrl(current, "URL", allowRelative = false)
            val response = transport.get(current)
            if (response.status in 300..399) {
                val location = response.location ?: throw IllegalArgumentException("catalog redirect has no Location")
                current = URI(current).resolve(location).toString()
            } else {
                if (response.status !in 200..299) throw IllegalArgumentException("HTTP ${response.status}")
                if (response.body.size > limit) throw IllegalArgumentException("response is too large")
                return response.body
            }
        }
        throw IllegalArgumentException("redirected too many times")
    }

    private fun localVersions(): Map<String, String> = try {
        val root = packageApi.statePayload() as? JsonValue.Obj
        val available = root?.values?.get("available") as? JsonValue.Obj
        val result = LinkedHashMap<String, String>()
        available?.values?.forEach { (id, value) ->
            val version = ((value as? JsonValue.Obj)?.values?.get("version") as? JsonValue.Str)?.value
            if (version != null) result[id] = version
        }
        result
    } catch (_: Exception) {
        // Catalog checks must still work while the camera is disconnected or
        // root ADB is temporarily unavailable; local packages remain valid.
        emptyMap()
    }

    private fun installedVersions(): Map<String, String> = try {
        val root = packageApi.statePayload() as? JsonValue.Obj
        val installed = root?.values?.get("installed") as? JsonValue.Obj
        val result = LinkedHashMap<String, String>()
        installed?.values?.forEach { (id, value) ->
            (value as? JsonValue.Str)?.value?.let { result[id] = it }
        }
        result
    } catch (_: Exception) {
        emptyMap()
    }

    private fun payload(cache: Cached, stale: Boolean = false, error: String? = null): JsonValue {
        val selection = CloudCatalog.resolve(localVersions(), installedVersions(), cache.catalog)
        val updates = selection.values.filter { it.source == CloudCatalog.Source.CLOUD }
        return jsonObject(
            "ok" to true,
            "source" to cache.source,
            "fetched_at" to Instant.ofEpochMilli(cache.fetchedAt).toString(),
            "expires_at" to cache.catalog.expiresAt,
            "expired" to CloudCatalog.catalogIsExpired(cache.catalog),
            "stale" to stale,
            "packages" to cache.catalog.packages.map(::packageJson),
            "selection" to selection.mapValues { (_, value) -> selectionJson(value) },
            "updates" to updates.map(::selectionJson),
            *if (error == null) emptyArray() else arrayOf("error" to error),
        )
    }

    private fun packageJson(entry: CloudCatalog.Package): Map<String, Any?> = linkedMapOf(
        "id" to entry.id,
        "version" to entry.version,
        "requires" to entry.requires,
        "profile" to entry.profile,
        "urls" to entry.urls,
        "sha256" to entry.sha256,
        "signature" to entry.signature,
        "size" to entry.size,
        "notes" to entry.notes,
    )

    private fun selectionJson(entry: CloudCatalog.Selection): Map<String, Any?> = linkedMapOf(
        "id" to entry.id,
        "version" to entry.version,
        "source" to if (entry.source == CloudCatalog.Source.CLOUD) "cloud" else "local",
        "reason" to entry.reason,
        "package" to entry.packageInfo?.let(::packageJson),
    )

    private fun safe(error: Throwable): String = (error.message ?: error.toString()).take(200)

    private companion object {
        const val CATALOG_LIMIT = 256 * 1024
        const val PACKAGE_LIMIT = 16 * 1024 * 1024
        const val MAX_REDIRECTS = 3
    }
}
