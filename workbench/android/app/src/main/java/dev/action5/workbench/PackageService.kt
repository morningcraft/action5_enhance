package dev.action5.workbench

import java.io.File

/** The `/api` package surface; [PackageService] is the production implementation. */
interface PackageApi {
    fun statePayload(): JsonValue
    fun plan(action: String, packages: List<String>): PackagePlan
    fun apply(action: String, packages: List<String>, token: String): JsonValue
    fun importArchive(archive: ByteArray, signatureBase64: String): JsonValue
    fun importBundled(id: String): JsonValue
    fun engineering(enabled: Boolean): JsonValue
    fun recover(): JsonValue
}

/** Supplies one authenticated ADB session per HTTP request. */
interface DeviceConnector {
    fun <T> withDevice(block: (RemotePackageDevice) -> T): T
}

/**
 * Package lifecycle orchestration for the loopback `/api` routes.
 *
 * Everything device-independent is injected ([PackageCatalog], [ImportsStore],
 * [ArchiveImporter], [DeviceConnector], [SupportAssets]). Pure policy helpers
 * (signature selection, catalog, planner) are unit-tested; the device-bound
 * apply()/engineering()/recover() paths still require a scripted transport and
 * are covered by release/manual acceptance, not by the current JVM suite. The
 * Android build wires the real USB ADB connector in [AndroidPackageRuntime].
 */
class PackageService(
    val profile: TargetProfile,
    val support: SupportAssets,
    val catalog: PackageCatalog,
    private val imports: ImportsStore,
    private val importer: ArchiveImporter,
    private val connector: DeviceConnector,
    private val clock: () -> Long = { System.currentTimeMillis() },
    private val stateTtlMillis: Long = 2_000,
    private val errorTtlMillis: Long = 5_000,
) : PackageApi {
    private val lock = Any()
    private var cachedState: Pair<DeviceState, Long>? = null
    private var cachedError: Pair<PackageException, Long>? = null
    private val defaultEntries: Map<String, PackageCatalog.Entry> by lazy { catalog.defaults() }
    private val bundledEntries: Map<String, PackageCatalog.Entry> by lazy { catalog.bundledOptional() }

    // ------------------------------------------------------------------ state

    /** Camera-side installed state; cached briefly to keep page polls cheap. */
    fun state(force: Boolean = false): DeviceState {
        val now = clock()
        synchronized(lock) {
            if (!force) {
                cachedState?.takeIf { now - it.second < stateTtlMillis }?.let { return it.first }
                cachedError?.takeIf { now - it.second < errorTtlMillis }?.let { throw it.first }
            }
        }
        val fresh = try {
            onDevice { device -> device.state() }
        } catch (error: PackageException) {
            synchronized(lock) { cachedError = error to clock() }
            throw error
        }
        synchronized(lock) {
            cachedState = fresh to clock()
            cachedError = null
        }
        return fresh
    }

    fun invalidateState() {
        synchronized(lock) {
            cachedState = null
            cachedError = null
        }
    }

    fun available(): Map<String, PackageCatalog.Entry> {
        val result = LinkedHashMap<String, PackageCatalog.Entry>()
        result.putAll(defaultEntries)
        for ((id, stored) in imports.load()) {
            if (id !in PackagePlanner.OPTIONAL_PACKAGES) continue
            if (stored.manifest.profile != profile.id) continue
            result[id] = PackageCatalog.Entry(
                id = id,
                version = stored.manifest.version,
                requires = stored.manifest.requires,
                profile = stored.manifest.profile,
                sha256 = stored.manifest.sha256,
                archive = stored.archive,
                signature = stored.signature,
                bundled = false,
            )
        }
        // The APK already carries photo-enhance and devtools-ui. They are
        // directly selectable/installable; the old "import bundled" detour made
        // the checkbox look broken even though the signed archive was present.
        // An explicit import still wins above (so a user can replace it).
        for ((id, entry) in bundledEntries) {
            result.putIfAbsent(id, entry)
        }
        return result
    }

    override fun statePayload(): JsonValue {
        val state = state()
        val available = LinkedHashMap<String, Any?>()
        for ((id, entry) in available()) {
            available[id] = linkedMapOf(
                "id" to id,
                "version" to entry.version,
                "requires" to entry.requires,
                "profile" to entry.profile,
                "sha256" to entry.sha256,
            )
        }
        return jsonObject(
            linkedMapOf(
                "contract_version" to WorkbenchContract.VERSION,
                "mode" to "android",
                "root_adb" to true,
                "installed" to state.installed,
                "available" to available,
                "pending" to state.pending,
                "engineeringEnabled" to state.engineeringEnabled,
                "data_total_bytes" to state.dataTotalBytes,
                "data_free_bytes" to state.dataFreeBytes,
                "data_free_inodes" to state.dataFreeInodes,
                "data_installed_bytes" to state.dataInstalledBytes,
                "data_recovery_temp_bytes" to state.dataRecoveryTempBytes,
                "kernel" to state.kernel,
                "architecture" to state.architecture,
                "native" to linkedMapOf(
                    "supported" to false,
                    "available" to emptyMap<String, Any?>(),
                    "installed" to emptyMap<String, Any?>(),
                ),
            ),
        )
    }

    // ----------------------------------------------------------------- import

    override fun importArchive(archive: ByteArray, signatureBase64: String): JsonValue {
        val manifest = try {
            importer.import(archive, signatureBase64)
        } catch (error: PackageImportException) {
            throw PackageException(400, "import_invalid", error.message ?: "能力包无效。")
        }
        val signature = try {
            ArchiveImporter.decodeSignature(signatureBase64)
        } catch (error: PackageImportException) {
            throw PackageException(400, "import_invalid", error.message ?: "签名无效。")
        }
        imports.save(manifest, archive, signature)
        return jsonObject(
            linkedMapOf(
                "ok" to true,
                "domain" to "legacy",
                "id" to manifest.id,
                "version" to manifest.version,
                "requires" to manifest.requires,
                "profile" to manifest.profile,
                "sha256" to manifest.sha256,
            ),
        )
    }

    override fun importBundled(id: String): JsonValue {
        if (id !in PackagePlanner.OPTIONAL_PACKAGES) {
            throw PackageException(400, "invalid_selection", "Unsupported bundled optional capability")
        }
        val entry = bundledEntries[id]
            ?: throw PackageException(
                404,
                "not_bundled",
                "APK 内没有随包可选能力包：$id（构建时 dist/workbench-acceptance/optional 缺失）。",
            )
        val signature = entry.signature
            ?: throw PackageException(404, "not_bundled", "APK 内随包能力包缺少签名：$id")
        try {
            importer.verifySignature(entry.archive, signature)
        } catch (error: PackageImportException) {
            throw PackageException(400, "import_invalid", error.message ?: "随包能力包验签失败。")
        }
        val manifest = try {
            importer.manifestOf(TarGzReader.read(entry.archive))
        } catch (error: PackageImportException) {
            throw PackageException(400, "import_invalid", error.message ?: "随包能力包无效。")
        }
        val imported = manifest.copy(sha256 = Digests.sha256Hex(entry.archive))
        imports.save(imported, entry.archive, signature)
        return jsonObject(
            linkedMapOf(
                "ok" to true,
                "domain" to "legacy",
                "id" to imported.id,
                "version" to imported.version,
                "requires" to imported.requires,
                "profile" to imported.profile,
                "sha256" to imported.sha256,
                "bundled" to true,
            ),
        )
    }

    // ------------------------------------------------------------------- plan

    override fun plan(action: String, packages: List<String>): PackagePlan {
        if (action !in PackagePlanner.ACTIONS) {
            throw PackageException(400, "invalid_action", "Unsupported package action: $action")
        }
        val selected = normalizeSelection(packages)
        val current = state(force = true)
        if (current.pending) {
            throw PackageException(
                409,
                "recovery_required",
                "上一次扩展包操作未完成；请先执行“恢复中断操作”。",
            )
        }
        val currentAvailable = available()
        val availableVersions = currentAvailable.mapValues { (_, entry) -> entry.version }
        val result = when (action) {
            "install" -> {
                val (chosen, proposed) =
                    PackagePlanner.installTarget(current.installed, selected, availableVersions)
                planOf(
                    action = action,
                    packages = chosen,
                    before = current.installed,
                    after = proposed,
                    fingerprints = chosen.associateWith { id ->
                        currentAvailable[id]?.sha256
                            ?: throw PackageException(400, "not_imported", "请先导入所选能力包：$id")
                    },
                    history = null,
                    state = current,
                    archivesSize = chosen.sumOf { currentAvailable.getValue(it).archive.size.toLong() },
                )
            }
            "uninstall" -> {
                val proposed = PackagePlanner.uninstallTarget(current.installed, selected)
                planOf(
                    action = action,
                    packages = selected,
                    before = current.installed,
                    after = proposed,
                    fingerprints = emptyMap(),
                    history = null,
                    state = current,
                    archivesSize = 0,
                )
            }
            else -> {
                val rollback = onDevice { device -> device.rollbackPlan(selected, current.installed) }
                val after = versionMap(rollback, "after")
                val history = versionMap(rollback, "history")
                PackagePlanner.checkDependencies(after)
                planOf(
                    action = action,
                    packages = selected,
                    before = current.installed,
                    after = after,
                    fingerprints = emptyMap(),
                    history = history,
                    state = current,
                    archivesSize = 0,
                )
            }
        }
        return result
    }

    private fun normalizeSelection(packages: List<String>): List<String> {
        if (packages.isEmpty() || packages.size != packages.toSet().size ||
            packages.any { it !in PackagePlanner.KNOWN_PACKAGES }
        ) {
            throw PackageException(400, "invalid_selection", "请至少选择一个已知的能力包。")
        }
        return packages
    }

    private fun planOf(
        action: String,
        packages: List<String>,
        before: Map<String, String>,
        after: Map<String, String>,
        fingerprints: Map<String, String>,
        history: Map<String, String>?,
        state: DeviceState,
        archivesSize: Long,
    ): PackagePlan {
        val stagingBytes = archivesSize + supportBytes()
        val storage = PackagePlanner.estimateStorage(
            state = state,
            stagedBytes = stagingBytes,
            stagedFiles = RemoteProtocol.SUPPORT_FILES.size + 8 + (archivesSize / (4 * 1024 * 1024)).toInt(),
        )
        if (!storage.ok) {
            throw PackageException(
                400,
                "storage_failed",
                "相机 /data 余量不足：free=${storage.freeBytes} required=${storage.requiredBytes} " +
                    "inodes=${storage.freeInodes}/${storage.requiredInodes} pending=${storage.pending}。" +
                    "请先恢复中断操作，或只清理项目自己的暂存目录。",
            )
        }
        val token = PackagePlanner.token(action, packages, before, after, fingerprints, history)
        return PackagePlan(action, packages, before, after, fingerprints, history, storage, token)
    }

    // ------------------------------------------------------------------ apply

    override fun apply(action: String, packages: List<String>, token: String): JsonValue {
        val plan = plan(action, packages)
        if (plan.token != token) {
            throw PackageException(400, "stale_plan", "安装方案已变化，请重新确认。")
        }
        val result = when (action) {
            "install" -> {
                val currentAvailable = available()
                val imported = imports.load()
                val archives = plan.packages.map { id ->
                    val entry = currentAvailable[id]
                        ?: throw PackageException(400, "not_imported", "请先导入所选能力包：$id")
                    val stored = imported[id]
                    val signature = installSignature(id, entry, stored)
                    // macOS applyPlan re-verifies every archive right before
                    // apply. Bundled optional packages are signed assets too;
                    // never install one just because it is in the APK.
                    if (signature != null) {
                        try {
                            importer.verifySignature(entry.archive, signature)
                        } catch (error: PackageImportException) {
                            throw PackageException(
                                400,
                                "import_invalid",
                                if (entry.bundled) "随包能力包验签失败。" else "安装前验签失败。请重新导入能力包。",
                            )
                        }
                    }
                    entry.archive
                }
                onDevice { device ->
                    device.operation("install", plan.before, archives = archives)
                }
            }
            "uninstall" -> onDevice { device ->
                device.operation("uninstall", plan.before, packages = plan.packages)
            }
            "rollback" -> onDevice { device ->
                device.operation(
                    "rollback",
                    plan.before,
                    packages = plan.packages,
                    history = plan.history,
                )
            }
            else -> throw PackageException(400, "invalid_action", "Unsupported package action: $action")
        }
        invalidateState()
        return withStatus(result, action)
    }

    override fun engineering(enabled: Boolean): JsonValue {
        val current = state(force = true)
        val result = onDevice { device ->
            device.operation("engineering", current.installed, enabled = enabled)
        }
        invalidateState()
        return withStatus(result, "engineering")
    }

    override fun recover(): JsonValue {
        val current = state(force = true)
        val result = onDevice { device ->
            device.operation("recover", current.installed)
        }
        invalidateState()
        return withStatus(result, "recover")
    }

    // --------------------------------------------------------------- helpers

    private fun withStatus(result: JsonValue, action: String): JsonValue {
        val fields = LinkedHashMap<String, Any?>()
        (result as? JsonValue.Obj)?.values?.forEach { (key, value) -> fields[key] = value }
        fields["ok"] = true
        fields["domain"] = "legacy"
        fields["action"] = action
        return jsonObject(fields)
    }

    private fun versionMap(result: JsonValue, name: String): Map<String, String> {
        val obj = result as? JsonValue.Obj
            ?: throw PackageException(400, "rollback_plan_failed", "相机返回的回退方案不是对象。")
        val values = obj.values[name] as? JsonValue.Obj
            ?: throw PackageException(400, "rollback_plan_failed", "回退方案缺少 $name。")
        return LinkedHashMap<String, String>().apply {
            for ((id, version) in values.values) {
                put(id, (version as? JsonValue.Str)?.value ?: "")
            }
        }
    }

    companion object {
        /**
         * Signature to verify before installing [id], or `null` for a bundled default.
         *
         * The APK carries `foundation`/`a5CLI` as bundled defaults; their integrity
         * is pinned by `assets/a5-packages/build.json` SHA-256 when
         * [PackageCatalog] loads them, and they are not individually signed (the
         * packaging host has no release private key). Every other package must
         * carry a signature before it may be installed.
         */
        internal fun installSignature(
            id: String,
            entry: PackageCatalog.Entry,
            stored: StoredImport?,
        ): ByteArray? {
            // The signature that belongs to entry.archive always wins: a stale
            // app-private import record from another profile must never be
            // paired with the bundled archive (it would fail verification and
            // block reinstalling the bundled optional package forever).
            val bundledDefault = entry.bundled && id in PackagePlanner.DEFAULT_PACKAGES
            val signature = entry.signature ?: if (bundledDefault) null else stored?.signature
            if (signature != null) return signature
            if (!bundledDefault) {
                throw PackageException(400, "import_invalid", "能力包缺少签名：$id")
            }
            return null
        }
    }

    private fun supportBytes(): Long =
        support.files.values.sumOf { it.size.toLong() } +
            support.profileBytes.size + support.warmLaunch.size + support.warmLibrary.size +
            support.stateScript.size

    private fun <T> onDevice(block: (RemotePackageDevice) -> T): T = try {
        connector.withDevice(block)
    } catch (error: PackageException) {
        throw error
    } catch (error: AdbException) {
        throw PackageException(
            error.status,
            "adb_failed",
            error.message ?: "相机 ADB 操作失败。",
        )
    } catch (error: PackageImportException) {
        throw PackageException(400, "import_invalid", error.message ?: "能力包无效。")
    } catch (error: RuntimeException) {
        throw PackageException(400, "device_operation_failed", error.message ?: "相机端操作失败。")
    }
}
